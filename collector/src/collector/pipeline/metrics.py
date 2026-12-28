"""실행 지표. 커밋하지 않고 로그와 collector/build/metrics/에 남긴다."""

from collections import Counter

from pydantic import BaseModel, Field


class RunMetrics(BaseModel):
    mode: str
    discovered_repositories: int = 0
    searched_repositories: int = 0
    code_search_complete: bool = False
    code_search_failed_ranges: int = 0
    code_search_remaining_ranges: int = 0
    refreshed_repositories: int = 0
    scanned_repositories: int = 0
    scan_deferred_repositories: int = 0
    failed_repositories: int = 0
    truncated_trees: int = 0
    new_skills: int = 0
    updated_skills: int = 0
    removed_skills: int = 0
    excluded: Counter[str] = Field(default_factory=Counter)
    summarized: int = 0
    summary_failed: int = 0
    summary_source_unavailable: int = 0
    summary_unverified: int = 0
    summary_skipped_by_cap: int = 0
    summary_aborted: bool = False
    classified: int = 0
    classify_failed: int = 0
    classify_skipped_by_cap: int = 0
    classify_changed: int = 0
    classify_excluded: int = 0
    embedded: int = 0
    embedding_skipped_by_cap: int = 0
    vectors_upserted: int = 0
    vectors_deleted: int = 0
    vectors_resynced: int = 0
    embedding_unavailable: bool = False
    news_summarized: int = 0
    news_failed: int = 0
    stopped_by_rate_limit: bool = False
    stopped_by_time: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    duration_seconds: float = 0.0
