# 스킬모아

Claude Code, Codex, Cursor에서 쓰는 SKILL.md 기반 AI 에이전트 스킬을 한국어로 정리하고 추천하는 사이트입니다.

GitHub에서 스킬을 3시간마다 수집하고, Claude API로 한국어 설명을 새로 쓰고, 정적 사이트로 배포합니다. 상시 서버와 DB 없이 동작합니다.

- 둘러보기: 50개씩 펼치는 순위 목록, 카테고리 필터, 대표·스타·업데이트·신규 정렬, 키워드 검색, 목록/카드 보기
- 상세: GitHub 기록과 AI 판단을 나눈 설치 판단 근거, 라이선스에 따른 에이전트별 설치 명령, 원본 링크
- AI 찾기: 별도 페이지에서 하고 싶은 일을 문장으로 적으면, 스킬 전체에서 뜻이 가까운 30개를 임베딩으로 찾고 Claude가 그중에서 골라 이유와 함께 제시 (RAG)
- 맞춤 추천: 네 가지 질문을 브라우저에서 계산하고 결과를 URL로 공유

## 아키텍처

```mermaid
flowchart LR
    subgraph actions["GitHub Actions (3시간마다)"]
        direction TB
        sources["발견<br/>큐레이션 · topic · 스타순 저장소 검색"]
        scan["git trees로 SKILL.md 스캔"]
        filter["품질 필터 · 순위"]
        summarize["Claude 한국어 요약"]
        sources --> scan --> filter --> summarize
    end

    repo[("Git 저장소<br/>collector/state<br/>skills.json")]
    summarize -- 커밋 --> repo
    repo -- 다음 실행의 상태 --> sources
    repo -- 자동 빌드 --> cloudflare

    subgraph cloudflare["Cloudflare Workers"]
        direction TB
        pages["정적 페이지"]
        api["/api/recommend"]
        kv[("Workers KV<br/>캐시 · 요청 제한")]
        api --> kv
    end

    user(["사용자"]) --> pages
    user --> api
    api --> claude["Claude API"]
```

단계별 흐름과 파일 소유자는 [docs/data-flow.md](docs/data-flow.md)에 있습니다.

## 구조

```
collector/   Python 배치 (uv, httpx, tenacity, pydantic, anthropic)
  src/collector/domain/      외부 의존이 없는 모델과 규칙
  src/collector/sources/     GitHub와 큐레이션 목록 어댑터
  src/collector/pipeline/    수집·요약 흐름
  src/collector/summarize/   Claude API, 프롬프트, mock
  src/collector/export/      skills.json 계약과 출력
  state/                     커밋되는 수집 상태
site/        Astro + Cloudflare Workers
docs/adr/    설계 결정 기록
.github/     수집 워크플로 (스킬 3시간마다, 도구 소식 6시간마다)
```

## 설계 결정

| 결정 | 이유 | 기록 |
|---|---|---|
| 상시 서버 없이 Actions + Workers로 구성 | 읽기 위주 서비스라 고정비와 운영 부담을 없앨 수 있다. 어댑터의 Pages 지원 중단도 반영했다 | [ADR-0001](docs/adr/0001-serverless-architecture.md) |
| 상태와 결과를 JSON으로 커밋 | 러너가 초기화되어도 증분 수집이 이어지고, 데이터 변경이 커밋으로 추적된다 | [ADR-0002](docs/adr/0002-json-commit-and-state-files.md) |
| 저장소 스타를 감쇠와 상한으로 순위화 | 스타는 저장소 단위라, 큰 모음 저장소가 상위를 독점하는 것을 막아야 한다 | [ADR-0003](docs/adr/0003-ranking-with-repository-stars.md) |
| AI 찾기를 RAG로 전환 | 같은 조건의 기준선(상위 300개) 26.7%에 비해 정답 포함률 78.3%, 블라인드 재판정 포함 96.7%. Claude 입력 약 8분의 1 | [ADR-0026](docs/adr/0026-rag-for-ai-search.md), [ADR-0027](docs/adr/0027-skill-query-instruction-and-fair-evaluation.md) |
| AI 표시마다 원문 근거 구절을 요구 | 요약 10개를 원문과 대조하니 2개만 통과했다. 근거가 원문에 없으면 다시 요청한다 | [ADR-0010](docs/adr/0010-evidence-backed-flags.md) |
| 분류를 요약과 다른 호출로 분리 | 요약 978개 검수에서 분류의 9%가 틀렸다. 기준을 고쳐도 요약을 다시 만들지 않는다 | [ADR-0018](docs/adr/0018-classify-separately-from-summary.md) |
| 실행 전체에 마감을 두고 코드 검색 전수 조회를 중단 | SKILL.md 722만 개는 분당 10회 한도로 읽을 수 없어 수집이 6회 연속 실패했다 | [ADR-0013](docs/adr/0013-frequent-collection.md) |
| 새 저장소를 스타순 저장소 검색으로 발견 | 상위 19,000개만 싣으므로 전부 훑을 필요가 없다. 실측 15.5분에 22,661개를 찾았다 | [ADR-0023](docs/adr/0023-discover-by-repository-search.md) |

전체 27개와 쓰는 규칙은 [docs/adr/README.md](docs/adr/README.md)에 있습니다.

구현에서 특히 신경 쓴 부분은 다음과 같습니다.

- git tree의 blob SHA를 SKILL.md 해시로 써서, 본문을 받지 않고 변경과 중복을 판단합니다.
- 저장소마다 스캔한 `pushed_at`을 기록해, 레이트 리밋으로 멈춰도 다음 실행에서 이어집니다.
- 같은 입력은 같은 바이트의 파일을 만듭니다. 변경이 없으면 커밋도 없습니다.
- SKILL.md는 신뢰할 수 없는 외부 입력으로 다룹니다. 프롬프트에서 데이터로 분리하고, 출력은 스키마로 검증하고, 복사 여부를 검사하고, 설치 명령의 경로는 셸 인용합니다.

## 로컬 실행

필요한 도구: uv, Node.js 22.12 이상

```bash
# collector: 스킬 10개를 build/ 안에서만 처리한다
cd collector
uv sync
uv run pytest
uv run python -m collector --limit 10 --mock-summary

# site: 샘플 데이터로 실행한다
cd site
npm install
npm test
npm run check
npm run dev:sample
```

자연어 추천은 Worker 런타임이 필요합니다.

```bash
cd site
npm run build:sample
npx wrangler dev --var ANTHROPIC_API_KEY:<키>
```

## 운영 준비

1. GitHub Secrets에 `GH_SEARCH_TOKEN`(공개 저장소 읽기 전용 fine-grained PAT)과 `ANTHROPIC_API_KEY`를 등록합니다.
2. KV 네임스페이스 `RECOMMEND_KV`는 만들어져 있고 `site/wrangler.jsonc`에 연결되어 있습니다. 새 계정에 배포할 때만 다시 만듭니다.
3. `npx wrangler secret put ANTHROPIC_API_KEY`로 Worker에 키를 등록합니다.
4. Cloudflare Workers Builds에 저장소를 연결합니다. Root directory는 `site`, Build는 `npm run build`, Deploy는 `npx wrangler deploy`입니다. 도메인 `skillmoa.com`은 `site/wrangler.jsonc`의 `routes`로 연결됩니다.
5. Actions에서 `Collect skills`를 `bootstrap` 모드로 한 번 실행합니다.

## 운영 지표

2026-11-02에 첫 수집을 했습니다. 아래는 2026-11-27 기준 실측값입니다.

| 지표 | 값 |
|---|---|
| 공개 스킬 수 | 19,000개 (상한, ADR-0011). 저장소 7,175개 |
| 추적 중인 저장소 | 24,979개. 기록한 SKILL.md 119,008개 |
| 검색엔진 색인 대상 페이지 | 16,997개 (저장소 스타 50개 이상) |
| 수집 실행 | 최근 15일 40회 모두 성공. 하루 평균 2.6회 |
| 수집 실행 시간 | 중앙값 39분 (26~61분) |

- 예약은 3시간마다지만 GitHub가 예약 실행을 늦추거나 건너뛰어 실제로는 하루 2~3회 돕니다.
- 11월 7~9일에 수집이 6회 연속 실패했습니다. 원인과 조치는 [ADR-0013](docs/adr/0013-frequent-collection.md)의 2026-11-09 추가 결정과 [ADR-0023](docs/adr/0023-discover-by-repository-search.md)에 있습니다. 그 뒤로 실패한 실행은 없습니다.
- 실행마다 발견·신규·제외·요약 수, 소요 시간, 토큰 사용량이 Actions 요약과 `run-metrics` 아티팩트에 남습니다.

## AI 활용 개발 방식

이 프로젝트는 Claude Code와 함께 만들었고, 그 작업 방식도 저장소에 코드로 남겼습니다.

- `CLAUDE.md`: 구조, 원칙, 비밀값 규칙을 담은 작업 지침
- `.claude/settings.json`: 허용·차단 명령과 Python 파일 수정 후 ruff 검사 훅
- `.claude/skills/`: 소규모 검증과 소스 추가 절차
- `.claude/agents/summary-reviewer.md`: 요약을 원문과 대조하는 독립 리뷰 에이전트

사람은 범위와 설계 기준을 정하고 결과를 검토했습니다. AI가 쓴 코드는 fixture 기반 테스트, 타입 검사, 실제 브라우저 점검으로 검증했습니다.
