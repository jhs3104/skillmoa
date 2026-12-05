"""스킬 임베딩의 순수 로직 (ADR-0025). 외부 호출은 collector.embed가 한다."""

import base64
import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from collector.domain.models import EmbeddingRecord

# Vectorize의 벡터 ID는 64바이트까지다. 스킬 키는 경로가 길면 이를 넘는다.
VECTOR_ID_LENGTH = 32
_QUANT_SCALE = 127

_FIRST_SENTENCE = re.compile(r"^.+?[.!?](?=\s|$)")


def embedding_text(name: str, summary: str, use_when: str, use_cases: Sequence[str]) -> str:
    """스킬을 찾는 질문과 같은 말(한국어)로 쓰인 부분만 넣는다."""
    lines = [name, summary, f"이럴 때: {use_when}"]
    if use_cases:
        lines.append("용도: " + ", ".join(use_cases))
    return "\n".join(lines)


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def vector_id(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:VECTOR_ID_LENGTH]


def shorten(vector: Sequence[float], dimensions: int) -> list[float]:
    """앞 차원만 남기고 길이를 1로 맞춘다. Qwen3 임베딩은 앞부분만 잘라 써도 되게 학습되었다."""
    if len(vector) < dimensions:
        raise ValueError(f"벡터가 {len(vector)}차원이라 {dimensions}차원으로 줄일 수 없습니다")
    head = [float(value) for value in vector[:dimensions]]
    norm = math.sqrt(sum(value * value for value in head))
    if norm == 0:
        raise ValueError("길이가 0인 벡터입니다")
    return [value / norm for value in head]


def quantize(vector: Sequence[float]) -> str:
    """길이 1인 벡터를 8비트 정수로 줄인다. 256차원이 약 340자가 되어 상태에 커밋할 만하다."""
    levels = [
        max(-_QUANT_SCALE, min(_QUANT_SCALE, round(value * _QUANT_SCALE))) for value in vector
    ]
    return base64.b64encode(bytes(level & 0xFF for level in levels)).decode("ascii")


def dequantize(encoded: str) -> list[float]:
    raw = base64.b64decode(encoded)
    return [(byte - 256 if byte > 127 else byte) / _QUANT_SCALE for byte in raw]


def first_sentence(text: str) -> str:
    match = _FIRST_SENTENCE.match(text)
    return match.group(0) if match else text


@dataclass(frozen=True)
class EmbeddingPlan:
    # 순위 순서. 상한에 걸리면 순위가 높은 스킬이 먼저 임베딩된다.
    embed: list[str]
    # 벡터는 그대로인데 Vectorize에 아직 반영하지 못한 스킬
    upsert: list[str]
    # 사이트에서 빠져 Vectorize에서도 지울 스킬
    delete: list[str]


def plan_embeddings(
    wanted: Mapping[str, str], records: Mapping[str, EmbeddingRecord], version: str
) -> EmbeddingPlan:
    """wanted는 사이트에 실린 스킬 키와 입력 해시를 순위 순서로 담는다."""
    embed: list[str] = []
    upsert: list[str] = []
    for key, digest in wanted.items():
        record = records.get(key)
        if record is None or record.text_hash != digest or record.version != version:
            embed.append(key)
        elif not record.synced:
            upsert.append(key)
    delete = [key for key in records if key not in wanted]
    return EmbeddingPlan(embed=embed, upsert=upsert, delete=delete)
