"""임베딩 인터페이스. 파이프라인은 Cloudflare와 테스트용 가짜를 구분하지 않는다."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class IndexedVector:
    id: str
    values: tuple[float, ...]
    metadata: dict[str, str]


class EmbeddingUnavailableError(Exception):
    """서비스나 권한 문제다. 이번 실행의 임베딩만 멈추고 다음 실행이 이어서 한다."""


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorIndex(Protocol):
    def upsert(self, vectors: list[IndexedVector]) -> None: ...

    def delete(self, ids: list[str]) -> None: ...

    def existing(self, ids: list[str]) -> set[str]: ...
