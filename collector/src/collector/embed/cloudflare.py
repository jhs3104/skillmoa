"""Workers AI 임베딩과 Vectorize REST 호출.

토큰 권한은 Workers AI Read와 Vectorize Write(대시보드의 Vectorize: Edit)면 된다.
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any

import httpx
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from collector.config import EmbeddingSettings
from collector.embed.base import EmbeddingUnavailableError, IndexedVector

logger = logging.getLogger(__name__)

API_URL = "https://api.cloudflare.com/client/v4"
MAX_ATTEMPTS = 4


class _Retryable(Exception):
    """한도 초과나 서버 오류. 잠시 뒤 다시 보낸다."""


class _CloudflareClient:
    def __init__(
        self,
        account_id: str,
        token: str,
        settings: EmbeddingSettings,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._account = f"{API_URL}/accounts/{account_id}"
        self._settings = settings
        self._sleep = sleep
        self._http = httpx.Client(
            headers={"Authorization": f"Bearer {token}"},
            timeout=settings.timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _post(self, path: str, **request: Any) -> Any:
        retrying = Retrying(
            stop=stop_after_attempt(MAX_ATTEMPTS),
            wait=wait_exponential(multiplier=2, max=60),
            retry=retry_if_exception_type((_Retryable, httpx.TransportError)),
            sleep=self._sleep,
            before_sleep=_log_retry,
            reraise=True,
        )
        try:
            return retrying(self._attempt, path, request)
        except (_Retryable, httpx.TransportError) as error:
            raise EmbeddingUnavailableError(f"{path}: {error}") from error

    def _attempt(self, path: str, request: dict[str, Any]) -> Any:
        response = self._http.post(f"{self._account}/{path}", **request)
        if response.status_code == 429 or response.status_code >= 500:
            raise _Retryable(f"HTTP {response.status_code}")
        body = _json(response)
        if response.is_error or not body.get("success", False):
            raise EmbeddingUnavailableError(f"{path}: HTTP {response.status_code} {_errors(body)}")
        return body.get("result")


class CloudflareEmbedder(_CloudflareClient):
    def embed(self, texts: list[str]) -> list[list[float]]:
        result = self._post(f"ai/run/{self._settings.model}", json={"documents": texts})
        data = (result or {}).get("data")
        if not isinstance(data, list) or len(data) != len(texts):
            raise EmbeddingUnavailableError(
                f"임베딩 {len(texts)}개를 보냈는데 응답 형식이 다릅니다"
            )
        return [[float(value) for value in vector] for vector in data]


class CloudflareVectorIndex(_CloudflareClient):
    def upsert(self, vectors: list[IndexedVector]) -> None:
        lines = (
            json.dumps(
                {"id": vector.id, "values": list(vector.values), "metadata": vector.metadata},
                ensure_ascii=False,
            )
            for vector in vectors
        )
        # 문서의 HTTP 예시와 wrangler는 NDJSON을 vectors 파일 필드로 보낸다. 본문에 그대로 넣으면
        # 성공으로 응답하고도 벡터가 들어가지 않았다 (2026-12-05).
        ndjson = "\n".join(lines).encode("utf-8")
        result = self._post(
            self._index_path("upsert"),
            files={"vectors": ("vectors.ndjson", ndjson, "application/x-ndjson")},
        )
        logger.info(
            "Vectorize 넣기 %d개, mutation %s", len(vectors), (result or {}).get("mutationId")
        )

    def delete(self, ids: list[str]) -> None:
        self._post(self._index_path("delete_by_ids"), json={"ids": ids})

    def existing(self, ids: list[str]) -> set[str]:
        result = self._post(self._index_path("get_by_ids"), json={"ids": ids})
        return {
            vector["id"] for vector in result or [] if isinstance(vector, dict) and "id" in vector
        }

    def _index_path(self, action: str) -> str:
        return f"vectorize/v2/indexes/{self._settings.index_name}/{action}"


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _errors(body: dict[str, Any]) -> str:
    errors = body.get("errors") or []
    return "; ".join(
        str(error.get("message", error)) for error in errors if isinstance(error, dict)
    )


def _log_retry(state: RetryCallState) -> None:
    logger.warning("Cloudflare 재시도 %d회차: %s", state.attempt_number, state.outcome.exception())
