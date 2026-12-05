/**
 * AI 찾기 평가 (ADR-0026). GitHub Actions에서 기존 Secrets로 돌린다.
 *
 * 세 방식을 collector/eval/recommend_queries.json의 같은 질문으로 비교한다.
 * - top300: 지금 방식. 순위 상위 300개를 통째로 Claude에 넘긴다.
 * - vector: 질문 임베딩으로 Vectorize에서 가까운 5개를 그대로 쓴다. Claude를 부르지 않는다.
 * - vector+claude: 가까운 30개를 찾아 Claude가 slug로 5개를 고른다 (RAG).
 * - vector+claude#number: 같은 후보에 번호를 붙여 Claude가 번호로 고른다.
 *
 * EVAL_METHODS(쉼표로 구분)로 돌릴 방식을 고른다. 없으면 모두 돌린다.
 *
 * Worker와 같은 코드(ClaudeRecommender, retrieveCandidates)를 써서, 배포될 동작을 그대로 잰다.
 */
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { ClaudeRecommender, type ClaudeResponseInfo, type IdStyle } from '../src/recommend/claude';
import {
  CANDIDATE_COUNT,
  SKILL_QUERY_INSTRUCTION,
  retrieveCandidates,
  type QuestionEmbedder,
  type SkillSearch,
} from '../src/recommend/retrieve';
import type { CatalogEntry } from '../src/recommend/types';
import { rankedSkills } from '../src/lib/site-data';
import type { SiteData } from '../src/lib/types';

const TOP_CATALOG_SIZE = 300;
const SHOWN = 5;
const CONCURRENCY = 4;
const API = 'https://api.cloudflare.com/client/v4';
// 카탈로그에 맞는 스킬이 거의 없는 질문. 점수를 따로 본다 (collector/eval/README.md).
const CATALOG_GAPS = new Set(['q38', 'q47', 'q48', 'q50']);

interface Labeled {
  slug: string;
}
interface Query {
  id: string;
  question: string;
  answers: Labeled[];
  also_correct: Labeled[];
  partial: Labeled[];
}
/**
 * 방식 이름: 후보를 고르는 법 + Claude가 답하는 형식.
 * - top300 / top300#number: 순위 상위 300개, slug로 답 / 번호로 답
 * - vector / vector@task: 질문 임베딩 검색. @task는 스킬 검색용 과제 설명을 붙인다. Claude 없음
 * - vector+claude / vector+claude#number / vector@task+claude#number: 검색 30개 중 Claude가 고름
 */
type Method =
  | 'top300'
  | 'top300#number'
  | 'vector'
  | 'vector@task'
  | 'vector+claude'
  | 'vector+claude#number'
  | 'vector@task+claude#number';
interface Outcome {
  id: string;
  method: Method;
  shown: string[];
  hit: boolean;
  hitWithPartial: boolean;
  reciprocalRank: number;
  /** vector 계열에서 후보 30개 안에 정답이 있었는지 */
  recalled?: boolean;
  /** 후보 50개 안에 정답이 있었는지 */
  recalled50?: boolean;
  inputTokens?: number;
  outputTokens?: number;
  stopReason?: string | null;
  /** 목록과 대조하기 전의 Claude 답 */
  raw?: unknown[];
  error?: string;
}

const ALL_METHODS: Method[] = [
  'top300',
  'top300#number',
  'vector',
  'vector@task',
  'vector+claude',
  'vector+claude#number',
  'vector@task+claude#number',
];
const WIDE_CANDIDATES = 50;
const selected = new Set(
  (process.env.EVAL_METHODS ?? ALL_METHODS.join(','))
    .split(',')
    .map((method) => method.trim())
    .filter(Boolean) as Method[],
);

function required(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name}이 없습니다`);
  return value;
}

const root = new URL('../../', import.meta.url);
const wrangler = readFileSync(new URL('site/wrangler.jsonc', root), 'utf8');
const model = /"RECOMMEND_MODEL":\s*"([^"]+)"/.exec(wrangler)?.[1] ?? required('RECOMMEND_MODEL');
const embeddingModel = /"EMBEDDING_MODEL":\s*"([^"]+)"/.exec(wrangler)?.[1] ?? '';
const indexName = /"index_name":\s*"([^"]+)"/.exec(wrangler)?.[1] ?? '';
const queries = JSON.parse(readFileSync(new URL('collector/eval/recommend_queries.json', root), 'utf8')) as Query[];
const site = JSON.parse(readFileSync(new URL('site/src/data/skills.json', root), 'utf8')) as SiteData;

const onSite = new Set(site.skills.map((skill) => skill.slug));
const firstSentence = (text: string) => /^.+?[.!?](?=\s|$)/.exec(text)?.[0] ?? text;
// catalog-ai.json.ts와 같은 목록
const topCatalog: CatalogEntry[] = rankedSkills(site)
  .slice(0, TOP_CATALOG_SIZE)
  .map(({ slug, name, summary }) => ({ slug, name, summary: firstSentence(summary) }));

const account = required('CF_ACCOUNT_ID');
const token = required('CF_API_TOKEN');

async function cloudflare(path: string, body: unknown): Promise<any> {
  for (let attempt = 1; ; attempt += 1) {
    const response = await fetch(`${API}/accounts/${account}/${path}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if ((response.status === 429 || response.status >= 500) && attempt < 4) {
      await new Promise((resolve) => setTimeout(resolve, 2000 * attempt));
      continue;
    }
    const json = (await response.json()) as { success: boolean; errors: unknown; result: any };
    if (!json.success) throw new Error(`${path}: ${response.status} ${JSON.stringify(json.errors)}`);
    return json.result;
  }
}

function restEmbedder(instruction?: string): QuestionEmbedder {
  return {
    async embed(question) {
      const input = instruction ? { queries: question, instruction } : { queries: question };
      const result = await cloudflare(`ai/run/${embeddingModel}`, input);
      return result.data[0];
    },
  };
}
const embedders = { '': restEmbedder(), '@task': restEmbedder(SKILL_QUERY_INSTRUCTION) };
const search: SkillSearch = {
  async search(vector, topK) {
    const result = await cloudflare(`vectorize/v2/indexes/${indexName}/query`, {
      vector,
      topK,
      returnMetadata: 'all',
    });
    return result.matches;
  },
};

function score(query: Query, method: Method, shown: string[], extra: Partial<Outcome> = {}): Outcome {
  const correct = new Set([...query.answers, ...query.also_correct].map(({ slug }) => slug));
  const partial = new Set(query.partial.map(({ slug }) => slug));
  const firstHit = shown.findIndex((slug) => correct.has(slug));
  return {
    id: query.id,
    method,
    shown,
    hit: firstHit >= 0,
    hitWithPartial: shown.some((slug) => correct.has(slug) || partial.has(slug)),
    reciprocalRank: firstHit >= 0 ? 1 / (firstHit + 1) : 0,
    ...extra,
  };
}

async function ask(
  question: string,
  catalog: CatalogEntry[],
  idStyle: IdStyle,
): Promise<{ slugs: string[]; info: ClaudeResponseInfo | undefined }> {
  let info: ClaudeResponseInfo | undefined;
  const recommender = new ClaudeRecommender({
    apiKey: required('ANTHROPIC_API_KEY'),
    model,
    idStyle,
    onResponse: (value) => (info = value),
  });
  const known = new Set(catalog.map(({ slug }) => slug));
  // 사이트의 service.ts처럼 목록에 없는 slug는 버린다.
  const slugs = (await recommender.recommend(question, catalog))
    .map(({ slug }) => slug)
    .filter((slug) => known.has(slug))
    .slice(0, SHOWN);
  return { slugs, info };
}

function claudeFields(info: ClaudeResponseInfo | undefined): Partial<Outcome> {
  return info
    ? { inputTokens: info.inputTokens, outputTokens: info.outputTokens, stopReason: info.stopReason, raw: info.raw }
    : {};
}

async function evaluate(query: Query): Promise<Outcome[]> {
  const outcomes: Outcome[] = [];
  const correct = new Set([...query.answers, ...query.also_correct].map(({ slug }) => slug));

  for (const [method, idStyle] of [
    ['top300', 'slug'],
    ['top300#number', 'number'],
  ] as const) {
    if (!selected.has(method)) continue;
    try {
      const { slugs, info } = await ask(query.question, topCatalog, idStyle);
      outcomes.push(score(query, method, slugs, claudeFields(info)));
    } catch (error) {
      outcomes.push(score(query, method, [], { error: String(error) }));
    }
  }

  for (const variant of ['', '@task'] as const) {
    const methods = ALL_METHODS.filter(
      (method) => selected.has(method) && method.startsWith(`vector${variant}`) && (variant || !method.startsWith('vector@')),
    );
    if (methods.length === 0) continue;
    let wide: CatalogEntry[];
    try {
      wide = await retrieveCandidates(query.question, embedders[variant], search, WIDE_CANDIDATES);
    } catch (error) {
      outcomes.push(...methods.map((method) => score(query, method, [], { error: String(error) })));
      continue;
    }
    const candidates = wide.slice(0, CANDIDATE_COUNT);
    const recalled = candidates.some(({ slug }) => correct.has(slug));
    const recalled50 = wide.some(({ slug }) => correct.has(slug));
    for (const method of methods) {
      try {
        if (!method.includes('+claude')) {
          outcomes.push(score(query, method, candidates.slice(0, SHOWN).map(({ slug }) => slug), { recalled, recalled50 }));
          continue;
        }
        const idStyle: IdStyle = method.endsWith('#number') ? 'number' : 'slug';
        const { slugs, info } = await ask(query.question, candidates, idStyle);
        outcomes.push(score(query, method, slugs, { recalled, recalled50, ...claudeFields(info) }));
      } catch (error) {
        outcomes.push(score(query, method, [], { recalled, recalled50, error: String(error) }));
      }
    }
  }
  return outcomes;
}

async function pool<T extends { id: string }, R>(items: T[], size: number, work: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = new Array(items.length);
  let next = 0;
  await Promise.all(
    Array.from({ length: size }, async () => {
      while (next < items.length) {
        const index = next++;
        results[index] = await work(items[index]);
        console.log(`${index + 1}/${items.length} ${items[index].id}`);
      }
    }),
  );
  return results;
}

// 정답이 하나도 사이트에 없는 질문은 채점할 수 없다. 카탈로그가 바뀌면 생긴다.
const scorable = queries.filter((query) =>
  [...query.answers, ...query.also_correct].some(({ slug }) => onSite.has(slug)),
);
const outcomes = (await pool(scorable, CONCURRENCY, evaluate)).flat();

const methods = ALL_METHODS.filter((method) => selected.has(method));
function summarize(filter: (outcome: Outcome) => boolean) {
  return methods.map((method) => {
    const rows = outcomes.filter((outcome) => outcome.method === method && filter(outcome));
    const mean = (values: number[]) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0);
    const withTokens = rows.filter((row) => row.inputTokens !== undefined);
    return {
      method,
      questions: rows.length,
      hitAt5: mean(rows.map((row) => Number(row.hit))),
      hitAt5WithPartial: mean(rows.map((row) => Number(row.hitWithPartial))),
      mrrAt5: mean(rows.map((row) => row.reciprocalRank)),
      recallAt30: method.startsWith('top300') ? null : mean(rows.map((row) => Number(row.recalled ?? false))),
      recallAt50: method.startsWith('top300') ? null : mean(rows.map((row) => Number(row.recalled50 ?? false))),
      meanInputTokens: withTokens.length ? Math.round(mean(withTokens.map((row) => row.inputTokens ?? 0))) : null,
      errors: rows.filter((row) => row.error).length,
      emptyAnswers: rows.filter((row) => row.shown.length === 0).length,
    };
  });
}

const report = {
  date: new Date().toISOString(),
  model,
  embeddingModel,
  candidates: CANDIDATE_COUNT,
  questions: queries.length,
  scorable: scorable.length,
  all: summarize(() => true),
  withoutCatalogGaps: summarize((outcome) => !CATALOG_GAPS.has(outcome.id)),
  outcomes,
};

const output = new URL('site/eval-results/', root);
mkdirSync(output, { recursive: true });
writeFileSync(new URL('recommend.json', output), JSON.stringify(report, null, 2) + '\n');

const percent = (value: number | null) => (value === null ? '-' : `${(value * 100).toFixed(1)}%`);
const table = (rows: ReturnType<typeof summarize>) =>
  [
    '| 방식 | 질문 | 정답 포함 @5 | 부분 포함 @5 | MRR@5 | 후보 30개 안 정답 | 후보 50개 안 정답 | 호출당 입력 토큰 | 빈 답 | 오류 |',
    '|---|---|---|---|---|---|---|---|---|---|',
    ...rows.map(
      (row) =>
        `| ${row.method} | ${row.questions} | ${percent(row.hitAt5)} | ${percent(row.hitAt5WithPartial)} | ${row.mrrAt5.toFixed(3)} | ${percent(row.recallAt30)} | ${percent(row.recallAt50)} | ${row.meanInputTokens ?? '-'} | ${row.emptyAnswers} | ${row.errors} |`,
    ),
  ].join('\n');
const markdown = `## AI 찾기 평가\n\n모델 ${model}, 임베딩 ${embeddingModel}, 채점 가능한 질문 ${scorable.length}/${queries.length}\n\n### 전체\n\n${table(report.all)}\n\n### 카탈로그에 없는 질문 4개 제외\n\n${table(report.withoutCatalogGaps)}\n`;
console.log(markdown);
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, markdown);
