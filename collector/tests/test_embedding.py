import json
import math
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest

from collector.config import EmbeddingSettings
from collector.domain.embedding import (
    dequantize,
    embedding_text,
    first_sentence,
    plan_embeddings,
    quantize,
    shorten,
    text_hash,
    vector_id,
)
from collector.domain.models import Category, EmbeddingRecord
from collector.embed.base import EmbeddingUnavailableError, IndexedVector
from collector.embed.cloudflare import CloudflareEmbedder, CloudflareVectorIndex
from collector.pipeline.collect import CollectContext
from collector.pipeline.embed import EmbeddingItem, sync_embeddings

SETTINGS = EmbeddingSettings(
    model="@cf/qwen/qwen3-embedding-0.6b",
    dimensions=4,
    version="e1",
    index_name="skillmoa-skills",
    batch_size=2,
    max_per_run=100,
    max_per_day=100,
    timeout_seconds=10,
)
TODAY = date(2026, 12, 5)


# --- 순수 로직 ---


def test_embedding_text_uses_name_summary_use_when_and_use_cases() -> None:
    text = embedding_text("pdf", "PDF를 합칩니다.", "PDF를 합칠 때", ("병합", "분할"))
    assert text == "pdf\nPDF를 합칩니다.\n이럴 때: PDF를 합칠 때\n용도: 병합, 분할"


def test_text_hash_changes_with_text_only() -> None:
    assert text_hash("a") == text_hash("a")
    assert text_hash("a") != text_hash("b")


def test_vector_id_fits_vectorize_limit_and_is_stable() -> None:
    key = "acme/kit:" + "deep/" * 40 + "SKILL.md"
    assert vector_id(key) == vector_id(key)
    assert len(vector_id(key)) == 32


def test_shorten_keeps_leading_dimensions_and_renormalizes() -> None:
    short = shorten([3.0, 4.0, 100.0, 100.0], 2)
    assert short == pytest.approx([0.6, 0.8])


def test_shorten_rejects_vectors_it_cannot_use() -> None:
    with pytest.raises(ValueError):
        shorten([1.0], 2)
    with pytest.raises(ValueError):
        shorten([0.0, 0.0, 1.0], 2)


def test_quantized_vectors_keep_their_similarity() -> None:
    a = shorten([0.9, 0.1, -0.3, 0.2], 4)
    b = shorten([0.8, 0.2, -0.2, 0.1], 4)
    exact = sum(x * y for x, y in zip(a, b, strict=True))
    qa, qb = dequantize(quantize(a)), dequantize(quantize(b))
    approx = sum(x * y for x, y in zip(qa, qb, strict=True))
    assert approx == pytest.approx(exact, abs=0.02)
    assert len(quantize(shorten([1.0] * 256, 256))) < 400


def test_first_sentence() -> None:
    assert first_sentence("PDF를 합칩니다. 나눌 수도 있습니다.") == "PDF를 합칩니다."
    assert first_sentence("마침표 없음") == "마침표 없음"


def record(text: str, *, synced: bool = True, version: str = "e1") -> EmbeddingRecord:
    return EmbeddingRecord(
        text_hash=text_hash(text), version=version, vector=quantize([1.0, 0, 0, 0]), synced=synced
    )


def test_plan_embeds_new_changed_and_outdated_skills_in_rank_order() -> None:
    wanted = {
        "new": text_hash("n"),
        "changed": text_hash("c2"),
        "old": text_hash("o"),
        "same": text_hash("s"),
    }
    records = {
        "changed": record("c1"),
        "old": record("o", version="e0"),
        "same": record("s"),
    }

    plan = plan_embeddings(wanted, records, "e1")

    assert plan.embed == ["new", "changed", "old"]
    assert plan.upsert == []
    assert plan.delete == []


def test_plan_resends_unsynced_and_deletes_skills_that_left_the_site() -> None:
    wanted = {"pending": text_hash("p")}
    records = {"pending": record("p", synced=False), "gone": record("g")}

    plan = plan_embeddings(wanted, records, "e1")

    assert plan.embed == []
    assert plan.upsert == ["pending"]
    assert plan.delete == ["gone"]


# --- 파이프라인 ---


class FakeEmbedder:
    def __init__(self, fail_after: int | None = None) -> None:
        self.batches: list[list[str]] = []
        self.fail_after = fail_after

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.fail_after is not None and len(self.batches) >= self.fail_after:
            raise EmbeddingUnavailableError("down")
        self.batches.append(texts)
        return [[1.0, float(len(text)), 0.5, 0.25, 9.0] for text in texts]


class FakeIndex:
    def __init__(self, fail: bool = False) -> None:
        self.vectors: dict[str, IndexedVector] = {}
        self.deleted: list[str] = []
        self.fail = fail

    def upsert(self, vectors: list[IndexedVector]) -> None:
        if self.fail:
            raise EmbeddingUnavailableError("down")
        self.vectors |= {vector.id: vector for vector in vectors}

    def delete(self, ids: list[str]) -> None:
        if self.fail:
            raise EmbeddingUnavailableError("down")
        self.deleted += ids
        for vector in ids:
            self.vectors.pop(vector, None)

    def existing(self, ids: list[str]) -> set[str]:
        if self.fail:
            raise EmbeddingUnavailableError("down")
        return {vector for vector in ids if vector in self.vectors}


def items(*names: str) -> list[EmbeddingItem]:
    return [
        EmbeddingItem(
            key=f"acme/kit:{name}/SKILL.md",
            text=f"{name} 요약",
            metadata={
                "slug": f"acme--kit--{name}",
                "name": name,
                "summary": "요약.",
                "category": "development",
            },
        )
        for name in names
    ]


@pytest.fixture
def context(make_context: Callable[..., CollectContext]) -> CollectContext:
    from tests.conftest import make_client

    built = make_context(make_client(lambda _: httpx.Response(404)))
    built.settings = built.settings.model_copy(update={"embedding": SETTINGS})
    return built


def test_first_run_embeds_and_syncs_every_skill(context: CollectContext) -> None:
    embedder, index = FakeEmbedder(), FakeIndex()

    sync_embeddings(context, items("a", "b", "c"), embedder, index)

    assert [len(batch) for batch in embedder.batches] == [2, 1]
    assert len(index.vectors) == 3
    assert all(record.synced for record in context.state.embeddings.values())
    vector = index.vectors[vector_id("acme/kit:a/SKILL.md")]
    assert len(vector.values) == 4
    assert math.isclose(sum(v * v for v in vector.values), 1.0)
    assert vector.metadata["slug"] == "acme--kit--a"
    assert context.metrics.embedded == 3
    assert context.metrics.vectors_upserted == 3


def test_second_run_with_nothing_changed_calls_nothing(context: CollectContext) -> None:
    index = FakeIndex()
    sync_embeddings(context, items("a", "b"), FakeEmbedder(), index)
    before = dict(index.vectors)
    embedder = FakeEmbedder()

    sync_embeddings(context, items("a", "b"), embedder, index)

    assert embedder.batches == []
    assert index.vectors == before
    assert index.deleted == []
    assert context.metrics.vectors_upserted == 2


def test_skill_leaving_the_site_is_deleted_before_new_ones_are_added(
    context: CollectContext,
) -> None:
    index = FakeIndex()
    sync_embeddings(context, items("a", "b"), FakeEmbedder(), index)

    sync_embeddings(context, items("a", "c"), FakeEmbedder(), index)

    assert index.deleted == [vector_id("acme/kit:b/SKILL.md")]
    assert set(index.vectors) == {
        vector_id("acme/kit:a/SKILL.md"),
        vector_id("acme/kit:c/SKILL.md"),
    }
    assert set(context.state.embeddings) == {"acme/kit:a/SKILL.md", "acme/kit:c/SKILL.md"}


def test_daily_cap_defers_the_rest_to_later_runs(context: CollectContext) -> None:
    context.settings = context.settings.model_copy(
        update={"embedding": SETTINGS.model_copy(update={"max_per_day": 2})}
    )
    embedder = FakeEmbedder()

    sync_embeddings(context, items("a", "b", "c"), embedder, FakeIndex())
    sync_embeddings(context, items("a", "b", "c"), embedder, FakeIndex())

    assert sum(len(batch) for batch in embedder.batches) == 2
    assert context.metrics.embedding_skipped_by_cap == 1


def test_index_outage_keeps_vectors_and_retries_next_run(context: CollectContext) -> None:
    sync_embeddings(context, items("a"), FakeEmbedder(), FakeIndex(fail=True))

    assert context.state.embeddings["acme/kit:a/SKILL.md"].synced is False
    assert context.metrics.embedding_unavailable

    embedder, index = FakeEmbedder(), FakeIndex()
    sync_embeddings(context, items("a"), embedder, index)

    assert embedder.batches == []
    assert list(index.vectors) == [vector_id("acme/kit:a/SKILL.md")]
    assert context.state.embeddings["acme/kit:a/SKILL.md"].synced


def test_embedding_outage_stops_the_step_without_failing_the_run(context: CollectContext) -> None:
    sync_embeddings(context, items("a", "b", "c"), FakeEmbedder(fail_after=1), FakeIndex())

    assert set(context.state.embeddings) == {"acme/kit:a/SKILL.md", "acme/kit:b/SKILL.md"}
    assert context.metrics.embedding_unavailable


def test_refuses_to_delete_most_vectors_at_once(context: CollectContext) -> None:
    index = FakeIndex()
    sync_embeddings(context, items("a", "b", "c", "d"), FakeEmbedder(), index)

    sync_embeddings(context, items("a"), FakeEmbedder(), index)

    assert index.deleted == []
    assert len(context.state.embeddings) == 4


def test_stops_at_the_run_deadline(context: CollectContext) -> None:
    context.deadline = 0.0
    embedder = FakeEmbedder()

    sync_embeddings(context, items("a", "b", "c"), embedder, FakeIndex())

    assert embedder.batches == []
    assert context.metrics.stopped_by_time


# --- Cloudflare 클라이언트 ---


def cloudflare(
    handler: Callable[[httpx.Request], httpx.Response],
) -> tuple[CloudflareEmbedder, CloudflareVectorIndex]:
    transport = httpx.MockTransport(handler)
    embedder = CloudflareEmbedder(
        "acct", "token", SETTINGS, transport=transport, sleep=lambda _: None
    )
    index = CloudflareVectorIndex(
        "acct", "token", SETTINGS, transport=transport, sleep=lambda _: None
    )
    return embedder, index


def ok(result: Any) -> httpx.Response:
    return httpx.Response(
        200, json={"success": True, "errors": [], "messages": [], "result": result}
    )


def test_embedder_sends_documents_to_workers_ai() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok({"shape": [2, 3], "data": [[1, 2, 3], [4, 5, 6]]})

    embedder, _ = cloudflare(handler)

    assert embedder.embed(["가", "나"]) == [[1, 2, 3], [4, 5, 6]]
    assert seen[0].url.path == "/client/v4/accounts/acct/ai/run/@cf/qwen/qwen3-embedding-0.6b"
    assert seen[0].headers["authorization"] == "Bearer token"
    assert json.loads(seen[0].content) == {"documents": ["가", "나"]}


def test_index_upserts_ndjson_and_deletes_by_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok({"mutationId": "m"})

    _, index = cloudflare(handler)
    index.upsert([IndexedVector(id="v1", values=(0.6, 0.8), metadata={"slug": "s"})])
    index.delete(["v2"])

    upsert, delete = seen
    assert upsert.url.path.endswith("/vectorize/v2/indexes/skillmoa-skills/upsert")
    # 문서의 예시와 wrangler처럼 NDJSON을 vectors 파일 필드로 보낸다.
    assert upsert.headers["content-type"].startswith("multipart/form-data")
    body = upsert.content.decode()
    assert 'name="vectors"' in body
    line = next(line for line in body.splitlines() if line.startswith("{"))
    assert json.loads(line) == {"id": "v1", "values": [0.6, 0.8], "metadata": {"slug": "s"}}
    assert delete.url.path.endswith("/vectorize/v2/indexes/skillmoa-skills/delete_by_ids")
    assert json.loads(delete.content) == {"ids": ["v2"]}


def test_client_retries_rate_limits_then_succeeds() -> None:
    responses = [httpx.Response(429), ok({"data": [[1.0]]})]
    embedder, _ = cloudflare(lambda _: responses.pop(0))
    assert embedder.embed(["가"]) == [[1.0]]


def test_client_reports_permission_errors_as_unavailable() -> None:
    embedder, _ = cloudflare(
        lambda _: httpx.Response(
            403,
            json={"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]},
        )
    )
    with pytest.raises(EmbeddingUnavailableError, match="Authentication error"):
        embedder.embed(["가"])


def test_run_embeddings_sends_exactly_the_skills_on_the_site(context: CollectContext) -> None:
    from collector.pipeline.run import run_embeddings
    from tests.test_classify import site_state

    context.state = site_state()
    index = FakeIndex()

    run_embeddings(context, FakeEmbedder(), index)

    (vector,) = index.vectors.values()
    assert vector.id == vector_id("acme/kit:a/SKILL.md")
    assert set(vector.metadata) == {"slug", "name", "summary", "category"}
    assert vector.metadata["slug"] == "acme--kit--a"
    assert vector.metadata["category"] in {category.value for category in Category}


def test_index_reports_which_ids_exist() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok([{"id": "v1", "values": [0.6, 0.8]}])

    _, index = cloudflare(handler)

    assert index.existing(["v1", "v2"]) == {"v1"}
    assert seen[0].url.path.endswith("/vectorize/v2/indexes/skillmoa-skills/get_by_ids")
    assert json.loads(seen[0].content) == {"ids": ["v1", "v2"]}


def test_vectors_recorded_as_synced_but_missing_are_sent_again(context: CollectContext) -> None:
    sync_embeddings(context, items("a", "b", "c"), FakeEmbedder(), FakeIndex())
    empty = FakeIndex()  # 넣기가 성공으로 응답했지만 실제로는 들어가지 않은 경우
    embedder = FakeEmbedder()

    sync_embeddings(context, items("a", "b", "c"), embedder, empty)

    assert embedder.batches == []
    assert len(empty.vectors) == 3
    assert context.metrics.vectors_resynced == 3
    assert all(record.synced for record in context.state.embeddings.values())
