"""사이트에 실린 스킬의 임베딩을 만들고 Vectorize를 사이트와 맞춘다 (ADR-0025).

순서는 지우기 → 임베딩 → 넣기다. Vectorize 무료 저장 한도에 여유가 3%뿐이라
빠진 스킬을 먼저 지워야 새 스킬이 들어갈 자리가 생긴다.
"""

import logging
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from collector.domain.embedding import (
    dequantize,
    plan_embeddings,
    quantize,
    shorten,
    text_hash,
    vector_id,
)
from collector.domain.models import EmbeddingRecord
from collector.embed.base import Embedder, EmbeddingUnavailableError, IndexedVector, VectorIndex
from collector.pipeline.collect import CollectContext

logger = logging.getLogger(__name__)

# 한 요청에 담는 벡터 수. Vectorize HTTP API 한도보다 작게 잡았다.
INDEX_BATCH_SIZE = 500
CHECKPOINT_EVERY_EMBEDDINGS = 1000
# 반영했다고 기록된 벡터 중 실제로 있는지 확인하는 표본 수
SYNC_SAMPLE_SIZE = 20


@dataclass(frozen=True)
class EmbeddingItem:
    key: str
    text: str
    metadata: dict[str, str]


def sync_embeddings(
    context: CollectContext,
    items: Sequence[EmbeddingItem],
    embedder: Embedder,
    index: VectorIndex,
) -> None:
    """items는 사이트에 실린 스킬이고 순위 순서다."""
    state = context.state
    settings = context.settings.embedding
    metrics = context.metrics
    state.usage.roll_over(context.today)

    by_key = {item.key: item for item in items}
    try:
        _resync_if_missing(context, index)
    except EmbeddingUnavailableError as error:
        logger.warning("Vectorize 확인을 건너뜁니다: %s", error)
    plan = plan_embeddings(
        {item.key: text_hash(item.text) for item in items}, state.embeddings, settings.version
    )
    fresh: dict[str, list[float]] = {}

    try:
        if plan.delete and len(by_key) < len(state.embeddings) // 2:
            # 사이트 목록이 절반 아래로 줄 일은 없다. 그렇다면 목록을 잘못 만든 것이다.
            logger.error(
                "사이트 스킬이 %d개뿐이라 벡터 %d개를 지우지 않습니다",
                len(by_key),
                len(plan.delete),
            )
        else:
            _delete(context, index, plan.delete)

        budget = min(settings.max_per_run, settings.max_per_day - state.usage.embedding_texts)
        targets = plan.embed[: max(budget, 0)]
        metrics.embedding_skipped_by_cap = len(plan.embed) - len(targets)
        for batch in _chunks(targets, settings.batch_size):
            if context.out_of_time():
                metrics.stopped_by_time = True
                logger.warning("실행 마감, 임베딩 %d개는 다음 실행으로", len(targets) - len(fresh))
                break
            vectors = embedder.embed([by_key[key].text for key in batch])
            state.usage.embedding_texts += len(batch)
            for key, vector in zip(batch, vectors, strict=True):
                short = shorten(vector, settings.dimensions)
                fresh[key] = short
                state.embeddings[key] = EmbeddingRecord(
                    text_hash=text_hash(by_key[key].text),
                    version=settings.version,
                    vector=quantize(short),
                )
            metrics.embedded += len(batch)
            if metrics.embedded % CHECKPOINT_EVERY_EMBEDDINGS < settings.batch_size:
                context.checkpoint()

        pending = plan.upsert + list(fresh)
        for batch in _chunks(pending, INDEX_BATCH_SIZE):
            index.upsert([_indexed(key, by_key[key], fresh, state.embeddings) for key in batch])
            for key in batch:
                state.embeddings[key] = state.embeddings[key].model_copy(update={"synced": True})
            metrics.vectors_upserted += len(batch)
    except EmbeddingUnavailableError as error:
        logger.warning("임베딩을 멈춥니다. 다음 실행이 이어서 합니다: %s", error)
        metrics.embedding_unavailable = True
    context.checkpoint()


def _resync_if_missing(context: CollectContext, index: VectorIndex) -> None:
    """반영했다고 기록된 벡터를 표본으로 확인한다. 절반 넘게 없으면 모두 다시 보낸다.

    Vectorize 넣기는 비동기라 성공 응답이 반영을 보장하지 않는다. 요청 형식이 틀렸을 때
    성공으로 응답하고도 아무것도 넣지 않은 일이 있었다 (ADR-0025).
    """
    embeddings = context.state.embeddings
    synced = sorted(key for key, record in embeddings.items() if record.synced)
    if not synced:
        return
    step = max(len(synced) // SYNC_SAMPLE_SIZE, 1)
    sample = synced[::step][:SYNC_SAMPLE_SIZE]
    found = index.existing([vector_id(key) for key in sample])
    if len(found) * 2 >= len(sample):
        return
    logger.warning(
        "반영했다고 기록된 벡터 표본 %d개 중 %d개만 있습니다. %d개를 다시 보냅니다",
        len(sample),
        len(found),
        len(synced),
    )
    for key in synced:
        embeddings[key] = embeddings[key].model_copy(update={"synced": False})
    context.metrics.vectors_resynced = len(synced)


def _delete(context: CollectContext, index: VectorIndex, keys: list[str]) -> None:
    for batch in _chunks(keys, INDEX_BATCH_SIZE):
        index.delete([vector_id(key) for key in batch])
        for key in batch:
            del context.state.embeddings[key]
        context.metrics.vectors_deleted += len(batch)


def _indexed(
    key: str,
    item: EmbeddingItem,
    fresh: dict[str, list[float]],
    records: dict[str, EmbeddingRecord],
) -> IndexedVector:
    values = fresh.get(key) or dequantize(records[key].vector)
    return IndexedVector(id=vector_id(key), values=tuple(values), metadata=item.metadata)


def _chunks(keys: Sequence[str], size: int) -> Iterator[list[str]]:
    for start in range(0, len(keys), size):
        yield list(keys[start : start + size])
