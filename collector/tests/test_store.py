from datetime import date
from pathlib import Path

import pytest

from collector.domain.models import CollectorState, SkillRecord
from collector.store import (
    SHARD_NAMES,
    StateError,
    load_state,
    save_state,
    write_json,
)

DAY = date(2026, 12, 1)


def skill(repository: str, path: str) -> SkillRecord:
    return SkillRecord(
        repository=repository,
        path=path,
        name=path.split("/")[0],
        skill_md_hash="a" * 40,
        first_seen_at=DAY,
    )


def populated(count: int = 40) -> CollectorState:
    state = CollectorState(bootstrapped_on=DAY)
    for index in range(count):
        key = f"acme/kit:s{index}/SKILL.md"
        state.skills[key] = skill("acme/kit", f"s{index}/SKILL.md")
        state.summary_redo[key] = "재검수"
    return state


def test_sharded_state_round_trips(tmp_path: Path) -> None:
    state = populated()

    save_state(state, tmp_path)

    assert load_state(tmp_path) == state


def test_save_writes_every_shard_and_no_single_file(tmp_path: Path) -> None:
    save_state(populated(), tmp_path)

    for table in ("skills", "summaries"):
        assert sorted(path.stem for path in (tmp_path / table).iterdir()) == list(SHARD_NAMES)
        assert not (tmp_path / f"{table}.json").exists()


def test_legacy_single_files_are_migrated_without_loss(tmp_path: Path) -> None:
    state = populated()
    legacy_skills = {
        key: record.model_dump(mode="json") | {"last_seen_at": "2026-12-04"}
        for key, record in state.skills.items()
    }
    write_json(tmp_path / "skills.json", {"skills": legacy_skills})
    write_json(
        tmp_path / "summaries.json",
        {"summaries": {}, "summary_failures": {}, "summary_redo": dict(state.summary_redo)},
    )
    write_json(tmp_path / "meta.json", {"bootstrapped_on": "2026-12-01", "schema_version": 1})

    migrated = load_state(tmp_path)
    save_state(migrated, tmp_path)

    assert migrated == state
    assert load_state(tmp_path) == state
    assert not (tmp_path / "skills.json").exists()
    assert not (tmp_path / "summaries.json").exists()


def test_missing_shard_fails_instead_of_loading_a_partial_state(tmp_path: Path) -> None:
    save_state(populated(), tmp_path)
    (tmp_path / "skills" / f"{SHARD_NAMES[3]}.json").unlink()

    with pytest.raises(StateError):
        load_state(tmp_path)


def test_save_refuses_a_state_that_lost_most_skills(tmp_path: Path) -> None:
    state = populated()
    save_state(state, tmp_path)
    shrunk = state.model_copy(update={"skills": dict(list(state.skills.items())[:5])})

    with pytest.raises(StateError):
        save_state(shrunk, tmp_path, min_skills=len(state.skills) // 2)

    assert load_state(tmp_path) == state


def test_saving_one_file_leaves_shards_untouched(tmp_path: Path) -> None:
    save_state(populated(), tmp_path)
    before = {path: path.read_bytes() for path in (tmp_path / "skills").iterdir()}

    save_state(CollectorState(), tmp_path, only=("tool_updates.json",))

    assert {path: path.read_bytes() for path in (tmp_path / "skills").iterdir()} == before
