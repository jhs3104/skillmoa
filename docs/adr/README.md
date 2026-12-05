# 설계 결정 기록 (ADR)

이 프로젝트에서 내린 설계 결정과 그때 포기한 대안을 남긴다. 형식은 Michael Nygard의 ADR을 따른다.

## 먼저 읽을 기록

| 기록 | 무슨 일이 있었나 |
|---|---|
| [ADR-0013, 2026-11-09 추가 결정](0013-frequent-collection.md#추가-결정-2026-11-09-코드-검색을-여러-실행에-나눠-이어서-읽는다) | 수집이 6회 연속 실패했다. 원인을 좁혀 가다 GitHub의 SKILL.md가 722만 개라는 것을 실측했고, 코드 검색 전수 조회를 그만두고 실행 전체에 285분 마감을 두었다 |
| [ADR-0023](0023-discover-by-repository-search.md) | 사이트는 스타순 상위 19,000개만 싣는다. 그래서 전부 훑는 대신 스타순 저장소 검색으로 바꿨다. 실측 15.5분에 22,661개를 찾았고 그중 21,893개가 모르던 저장소였다 |
| [ADR-0010](0010-evidence-backed-flags.md) | 요약 10개를 원문과 대조하니 2개만 통과했다. 코드 실행·네트워크 표시마다 원문 근거 구절을 받고, 코드로 근거가 원문에 있는지 확인한다 |
| [ADR-0018](0018-classify-separately-from-summary.md) | 요약 978개를 검수하니 분류의 9%가 틀렸다. 분류를 요약과 다른 호출로 나눠, 기준을 고쳐도 요약을 다시 만들지 않게 했다 |
| [ADR-0026](0026-rag-for-ai-search.md), [ADR-0027](0027-skill-query-instruction-and-fair-evaluation.md) | AI 찾기를 RAG로 바꿨다. 평가 세트를 직접 만들고, 기준선도 같은 조건으로 재고, 정답 목록 밖의 추천은 블라인드로 재판정했다. 같은 조건의 기준선 26.7%(후보 범위가 상한)에 비해 78.3%, 재판정 포함 96.7%. Claude 입력은 호출당 약 8분의 1. 숨은 버그 두 개(LLM이 긴 ID를 잘못 옮김, 질문의 '스킬'이라는 말에 검색이 끌려감)를 측정으로 찾아 고쳤다 |
| [ADR-0004](0004-natural-language-recommendation.md) | 자연어 추천을 임베딩 없이 시작했다. 300개 규모에는 과하다고 보고, 교체할 자리만 인터페이스로 만들어 두었다. ADR-0026이 그 자리를 채웠다 |

## 전체 목록

### 인프라와 데이터 저장

| 번호 | 결정 | 상태 |
|---|---|---|
| [0001](0001-serverless-architecture.md) | 상시 서버 없이 GitHub Actions와 Cloudflare Workers로 구성한다 | 채택 |
| [0002](0002-json-commit-and-state-files.md) | 결과와 수집 상태를 JSON으로 Git에 커밋한다 | 채택. 상태 파일 배치와 lastSeenAt 갱신은 ADR-0024로 대체 |
| [0024](0024-shard-state-and-stop-rewriting-unchanged-data.md) | 상태 파일을 나누고, 바뀌지 않은 내용은 다시 쓰지 않는다 | 채택 |

### 수집과 순위

| 번호 | 결정 | 상태 |
|---|---|---|
| [0003](0003-ranking-with-repository-stars.md) | 저장소 단위 스타는 저장소 내 감쇠와 상한으로 스킬 순위에 반영한다 | 채택 |
| [0011](0011-catalog-ceiling.md) | 사이트에 싣는 스킬 수에 상한을 둔다 | 채택 |
| [0013](0013-frequent-collection.md) | 3시간마다 실행해 상한까지 빠르게 채운다 | 채택. 새 저장소를 찾는 방식은 ADR-0023으로 대체 |
| [0023](0023-discover-by-repository-search.md) | 새 저장소는 스타순 저장소 검색으로 찾는다 | 채택 |

### 싣는 스킬의 범위

| 번호 | 결정 | 상태 |
|---|---|---|
| [0006](0006-license-aware-install-and-no-logos.md) | 라이선스에 따라 설치 안내를 나누고 저장소 로고를 쓰지 않는다 | 채택 |
| [0017](0017-exclude-chinese-and-japanese-skills.md) | 본문이 중국어·일본어 위주인 스킬은 싣지 않는다 | 채택 |
| [0021](0021-drop-skills-for-one-foreign-country.md) | 한국 밖 한 나라 전용 스킬과 유럽 언어 본문을 뺀다 | 채택 |
| [0028](0028-exclude-generated-mirror-repositories.md) | 이름 규칙으로 찍어 낸 미러 저장소 묶음을 사이트에서 뺀다 | 채택. 제외 패턴은 ADR-0029로 대체 |
| [0029](0029-match-the-mirror-network-by-its-signature.md) | 미러 저장소 묶음을 이름 접두어가 아니라 묶음의 공통 특징으로 뺀다 | 채택 |

### Claude 요약과 분류

| 번호 | 결정 | 상태 |
|---|---|---|
| [0010](0010-evidence-backed-flags.md) | AI 표시에 원문 근거를 요구하고 외부 계정 필요 여부를 더한다 | 채택 |
| [0015](0015-split-unflagged-skills-by-folder-files.md) | 표시가 없는 스킬은 폴더의 파일로 한 번 더 나눈다 | 채택 |
| [0016](0016-two-level-categories.md) | 카테고리를 대분류 13개와 세부 분류 60개의 2단계로 나눈다 | 채택 |
| [0018](0018-classify-separately-from-summary.md) | 세부 분류는 요약과 따로 정한다 | 채택 |
| [0020](0020-split-other-and-drop-placeholders.md) | 기타에서 네 카테고리를 꺼내고 빈 스킬과 예제를 뺀다 | 채택 |

### 추천

| 번호 | 결정 | 상태 |
|---|---|---|
| [0004](0004-natural-language-recommendation.md) | 자연어 추천은 전체 목록을 Claude에 넘기고, KV로 비용을 묶는다 | ADR-0026으로 대체 |
| [0005](0005-separate-ai-search-page.md) | AI 찾기를 홈 맨 위에서 별도 페이지로 옮긴다 | 채택. 초록 띠 유지는 ADR-0009로 대체 |
| [0025](0025-embed-skills-in-the-collector.md) | 스킬 임베딩을 수집기에서 만들어 상태에 커밋하고 Vectorize에 맞춘다 | 채택 |
| [0026](0026-rag-for-ai-search.md) | AI 찾기는 질문과 가까운 스킬 30개를 찾아 Claude가 번호로 고르게 한다 | 채택 |
| [0027](0027-skill-query-instruction-and-fair-evaluation.md) | 질문 임베딩에 스킬 검색용 과제 설명을 붙이고, 평가를 공정한 기준선과 재판정으로 다시 잰다 | 채택 |

### 화면

| 번호 | 결정 | 상태 |
|---|---|---|
| [0007](0007-site-name-skillmoa.md) | 사이트 이름을 스킬모아로 정한다 | 채택 |
| [0008](0008-list-paging-with-hidden-rows.md) | 목록은 50개씩 펼치고 나머지 행은 숨겨 둔다 | ADR-0012로 대체 |
| [0009](0009-category-label-visual-system.md) | 초록 띠를 버리고 카테고리 색 라벨로 화면을 다시 짠다 | 채택 |
| [0012](0012-load-list-rows-on-demand.md) | 목록 행을 필요할 때 불러와 그린다 | 채택. 더 보기와 펼친 개수 보관은 ADR-0014로 대체 |
| [0014](0014-numbered-list-pages.md) | 목록은 더 보기 대신 쪽 번호로 넘긴다 | 채택 |
| [0019](0019-list-shows-only-account-badge.md) | 목록에는 계정·API 키 배지만 둔다 | 채택 |
| [0022](0022-news-page.md) | 소식 페이지에 도구 업데이트와 스킬 동향을 나눠 싣는다 | 채택 |

## 쓰는 규칙

- 형식: 제목, 상태, 맥락, 결정, 결과. Nygard 형식에 `검토한 대안` 표를 더했다. 새 기록은 [template.md](template.md)에서 시작한다.
- 제목은 결정을 한 문장으로 쓴다. "~한다"로 끝낸다.
- 상태는 `제안`, `채택`, `폐기`, `ADR-NNNN으로 대체` 중 하나다. 일부만 바뀌었으면 `채택. ~은 ADR-NNNN으로 대체`로 쓴다.
- 채택된 기록의 본문은 고치지 않는다. 결정이 바뀌면 새 기록을 쓰고, 옛 기록은 상태 줄만 바꾼다.
- 맥락과 결과에는 잰 숫자를 쓴다. 재지 않은 값은 예상이라고 밝힌다.
- 결과에는 감수하는 단점도 쓴다.

ADR-0013에는 이 규칙을 정하기 전에 덧붙인 "추가 결정"이 네 개 있다. 기록을 옮기지 않고 그대로 둔다. ADR-0024부터는 결정이 바뀔 때마다 새 기록을 쓴다.
