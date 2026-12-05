# 데이터 흐름

```mermaid
flowchart TD
    subgraph sources["발견 소스"]
        curated["큐레이션<br/>anthropics/skills, awesome, marketplace.json"]
        topics["저장소 검색<br/>topic + sort=stars"]
        search["저장소 검색<br/>skill 키워드, 스타 10 이상, 스타 구간 분할 (ADR-0023)"]
        code["코드 검색 (수동)<br/>filename:SKILL.md + size 분할"]
    end
    state[("collector/state/")]
    sources --> metadata["저장소 메타데이터 정규화"]
    metadata --> gate{"pushed_at이<br/>바뀌었나?"}
    state --> gate
    gate -- 예 --> tree["git trees로 SKILL.md 탐색<br/>blob SHA, 크기"]
    gate -- 아니오 --> rank
    tree --> filter["품질 필터<br/>포크, 테스트, 빈 내용, 중복, 외국어 본문 (ADR-0017·0021)"]
    filter --> rank["순위 계산<br/>ADR-0003"]
    rank --> summarize["Claude 한국어 요약<br/>해시가 바뀐 스킬만, 4개씩 동시에"]
    summarize --> classify["세부 분류와 제외 판단<br/>요약문만 읽음, ADR-0018·0020"]
    classify --> state
    classify --> embed["임베딩<br/>Workers AI Qwen, 256차원, 바뀐 스킬만, ADR-0025"]
    embed --> state
    embed --> vectorize[("Vectorize<br/>skillmoa-skills")]
    metadata --> stars["스타 기록<br/>하루 한 번, 35일 보관, ADR-0022"]
    stars --> state
    state --> export["skills.json export"]
    export --> site["Astro 빌드"]
    state --> news["news.json export<br/>급상승 저장소"]
    news --> site
    site --> workers["Cloudflare Workers"]
```

## 실행 모드

| 모드 | 언제 | 발견 범위 |
|---|---|---|
| `bootstrap` | 최초 1회 | 큐레이션 + topic 검색, `catalog_limit`을 채우면 중단 |
| `daily` | 3시간마다 | topic 검색 + 키워드 저장소 검색 + 검색에 안 잡힌 알려진 저장소 갱신 |
| `weekly` | 수동 실행만 (`--mode weekly`). `[discovery] auto_full_scan`을 켜면 7일 간격이나 남은 범위가 있을 때 자동으로 고른다 | `daily` + 코드 검색. 실행당 90분씩 나눠 읽는다 |

`--limit N`을 주면 `collector/build/small/`에 격리된 상태로 N개만 처리하고, 샘플을 `collector/build/samples/`에 남긴다. 커밋 대상 파일은 건드리지 않는다.

## 파일과 소유자

| 경로 | 쓰는 쪽 | 읽는 쪽 | 커밋 |
|---|---|---|---|
| `collector/state/*.json`, `collector/state/skills/`, `collector/state/summaries/`, `collector/state/embeddings/` | collector | collector | O |
| Vectorize `skillmoa-skills` | collector (넣기·지우기) | AI 찾기 (질문과 가까운 30개, ADR-0026) | X |
| `site/src/data/skills.json` | collector export | site | O |
| `site/src/data/news.json` | collector export | site | O |
| `collector/state/tool_updates.json` | 도구 소식 워크플로 | 도구 소식 워크플로 | O |
| `site/src/data/tool-updates.json` | 도구 소식 워크플로 | site | O |
| `site/src/data/skills.schema.json` | `python -m collector.export.schema` | 사람, 테스트 | O |
| `site/src/data/taxonomy.json` | `python -m collector.export.schema` | site, 테스트 | O |
| `site/src/data/skills.sample.json` | 사람 | 개발용 site | O |
| `collector/build/` | collector | 사람, `summary-reviewer` | X |

## 계약

- `skills.json`은 `Repository`와 `Skill`을 정규화해서 담는다. 스킬은 `repository`로 저장소를 참조한다.
- 스킬 레코드는 slug 순서이고, 순위는 1위부터 나열한 `ranking`에 따로 있다. 순위가 바뀌어도 레코드가 움직이지 않게 하려는 것이다 (ADR-0024).
- 요약이 없는 스킬은 내보내지 않는다.
- `config.toml`의 `[exclude]` 목록과, 분류가 빈 페이지·예제로 판단한 스킬은 내보내지 않는다 (ADR-0020). `keep`에 있으면 판단과 상관없이 내보낸다.
- `collector/state/summaries/`의 `summary_redo`는 검수에서 걸린 요약 목록이다. 다음 실행이 먼저 다시 만들고, 그때까지는 기존 요약을 보여 준다. 다시 만들지 못하면 기존 요약을 두고 목록에서 뺀다.
- 모델을 바꾸면 `skills.schema.json`을 재생성한다. 테스트가 불일치를 잡는다.

## 도구 소식 (ADR-0022)

스킬 수집과 다른 워크플로(`.github/workflows/tool-news.yml`, 6시간마다)가 `python -m collector --tool-news`로 돈다.

```mermaid
flowchart LR
    releases["Claude Code·Codex GitHub Releases<br/>Cursor RSS"] --> group["도구·날짜별 묶음<br/>최근 30일"]
    group --> write["Claude 한국어 1~3줄<br/>원문이 바뀐 묶음만"]
    write --> state[("collector/state/tool_updates.json")]
    state --> export["site/src/data/tool-updates.json"]
```

두 워크플로는 서로 다른 파일만 커밋한다. 스킬 수집은 `tool_updates.json`을 읽기만 하고, 도구 소식은 다른 상태 파일을 바꾸지 않는다. 그래서 동시에 끝나도 rebase가 충돌하지 않는다.
