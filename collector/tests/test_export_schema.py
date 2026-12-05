import json
from pathlib import Path

from collector.export.schema import (
    SCHEMA_PATH,
    TAXONOMY_PATH,
    SiteData,
    SiteNews,
    SiteToolUpdates,
    render_schema,
    render_taxonomy,
)

SITE_DATA_DIR = Path(__file__).resolve().parents[2] / "site/src/data"


def test_committed_schema_matches_models() -> None:
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_schema()


def test_committed_taxonomy_matches_models() -> None:
    assert TAXONOMY_PATH.read_text(encoding="utf-8") == render_taxonomy()


def test_committed_site_data_matches_contract() -> None:
    raw = json.loads((SITE_DATA_DIR / "skills.json").read_text(encoding="utf-8"))
    data = SiteData.model_validate(raw)
    slugs = [skill.slug for skill in data.skills]
    assert "rank" not in raw["skills"][0]
    assert slugs == sorted(slugs)
    assert sorted(data.ranking) == slugs


def test_sample_site_data_matches_contract() -> None:
    raw = (SITE_DATA_DIR / "skills.sample.json").read_text(encoding="utf-8")
    assert SiteData.model_validate(json.loads(raw)).skills


def test_committed_news_matches_contract() -> None:
    raw = (SITE_DATA_DIR / "news.json").read_text(encoding="utf-8")
    SiteNews.model_validate(json.loads(raw))


def test_committed_tool_updates_match_contract() -> None:
    raw = (SITE_DATA_DIR / "tool-updates.json").read_text(encoding="utf-8")
    SiteToolUpdates.model_validate(json.loads(raw))


def test_site_data_serializes_as_camel_case() -> None:
    assert "schemaVersion" in SiteData().model_dump(by_alias=True)
