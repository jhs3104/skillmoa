"""수집 상태 저장. 키를 정렬해 쓰므로 같은 상태는 항상 같은 바이트가 된다.

스킬 키로 찾는 큰 표는 키의 해시 앞자리로 16개 파일에 나눠 쓴다 (ADR-0024).
GitHub는 100MB가 넘는 파일의 push를 거부하는데, 스킬 상태 하나가 70MB를 넘었다.
"""

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from collector.domain.models import CollectorState

_FILES = {
    "repositories.json": ("repositories",),
    "classifications.json": ("classifications",),
    "star_history.json": ("star_history",),
    # 도구 소식 워크플로만 고치는 파일. 스킬 수집과 커밋이 겹쳐도 충돌하지 않게 나눈다.
    "tool_updates.json": ("tool_updates", "tool_news_usage"),
    "meta.json": (
        "schema_version",
        "bootstrapped_on",
        "last_full_scan_on",
        "code_search_pending",
        "usage",
    ),
}

# 디렉터리 이름: 그 안에 나눠 담는 필드. 필드는 모두 스킬 키를 키로 쓰는 dict다.
_SHARDED = {
    "skills": ("skills",),
    "summaries": ("summaries", "summary_failures", "summary_redo"),
    "embeddings": ("embeddings",),
}

SHARD_NAMES = tuple("0123456789abcdef")

TOOL_NEWS_FILE = "tool_updates.json"


class StateError(Exception):
    """상태를 믿을 수 없다. 덮어쓰면 데이터를 잃으므로 실행을 멈춘다."""


def write_json(path: Path, content: Any) -> None:
    """중간에 멈춰도 이전 파일이 남도록 임시 파일을 쓴 뒤 교체한다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as file:
        file.write(text)
    os.replace(file.name, path)


def shard_of(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[0]


def load_state(directory: Path) -> CollectorState:
    fields: dict[str, Any] = {}
    for filename in _FILES:
        path = directory / filename
        if path.exists():
            fields |= _read(path)
    for table, field_names in _SHARDED.items():
        fields |= _load_table(directory, table, field_names)
    return CollectorState.model_validate(fields)


def save_state(
    state: CollectorState,
    directory: Path,
    only: tuple[str, ...] | None = None,
    *,
    min_skills: int = 0,
) -> None:
    """only를 주면 그 파일이나 표만 쓴다. 다른 워크플로가 맡은 파일을 다시 쓰지 않기 위해서다.

    필드가 늘어난 모델로 저장하면 내용이 같아도 바이트가 달라진다. 도구 소식 워크플로가
    스킬 상태 파일을 다시 쓰면 커밋하지 않은 변경이 남아 rebase가 멈춘다.

    min_skills보다 스킬이 적으면 아무것도 쓰지 않고 멈춘다. 읽기가 잘못되어 상태가 비었을 때
    그대로 덮어써 커밋하는 일을 막는다.
    """
    writes_skills = only is None or "skills" in only
    if writes_skills and len(state.skills) < min_skills:
        raise StateError(f"스킬이 {len(state.skills)}개로 줄었습니다. 최소 {min_skills}개")
    for filename, field_names in _FILES.items():
        if only is None or filename in only:
            write_json(directory / filename, _dump(state, field_names))
    for table, field_names in _SHARDED.items():
        if only is None or table in only:
            _save_table(state, directory, table, field_names)


def _load_table(directory: Path, table: str, field_names: tuple[str, ...]) -> dict[str, Any]:
    """조각이 모두 있어야 읽는다. 조각 하나라도 빠지면 그 몫이 사라진 채 저장되기 때문이다.

    조각과 옛 단일 파일이 함께 있으면 조각을 쓴다. 조각을 다 쓴 뒤 옛 파일을 지우므로,
    둘 다 있다면 옛 파일을 지우기 직전에 멈춘 것이다.
    """
    shard_dir = directory / table
    if shard_dir.exists():
        missing = [name for name in SHARD_NAMES if not (shard_dir / f"{name}.json").exists()]
        if missing:
            raise StateError(f"{table} 조각이 없습니다: {', '.join(missing)}")
        merged: dict[str, dict[str, Any]] = {name: {} for name in field_names}
        for name in SHARD_NAMES:
            content = _read(shard_dir / f"{name}.json")
            for field_name in field_names:
                part = content.get(field_name, {})
                if merged[field_name].keys() & part.keys():
                    raise StateError(f"{table}/{name}.json에 다른 조각과 겹치는 키가 있습니다")
                merged[field_name] |= part
        return merged
    legacy = directory / f"{table}.json"
    if legacy.exists():
        return _read(legacy)
    return {}


def _save_table(
    state: CollectorState, directory: Path, table: str, field_names: tuple[str, ...]
) -> None:
    dumped = _dump(state, field_names)
    shards: dict[str, dict[str, dict[str, Any]]] = {
        name: {field_name: {} for field_name in field_names} for name in SHARD_NAMES
    }
    for field_name in field_names:
        for key, value in dumped[field_name].items():
            shards[shard_of(key)][field_name][key] = value
    for name, content in shards.items():
        write_json(directory / table / f"{name}.json", content)
    (directory / f"{table}.json").unlink(missing_ok=True)


def _read(path: Path) -> dict[str, Any]:
    content: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return content


def _dump(model: BaseModel, field_names: tuple[str, ...]) -> dict[str, Any]:
    return model.model_dump(mode="json", include=set(field_names))
