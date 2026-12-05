/**
 * AI 찾기 평가 (ADR-0026). GitHub Actions에서 기존 Secrets로 돌린다.
 *
 * 세 방식을 collector/eval/recommend_queries.json의 같은 질문으로 비교한다.
 * - top300: 지금 방식. 순위 상위 300개를 통째로 Claude에 넘긴다.
 * - vector: 질문 임베딩으로 Vectorize에서 가까운 5개를 그대로 쓴다. Claude를 부르지 않는다.
 * - vector+claude: 가까운 30개를 찾아 Claude가 5개를 고른다 (RAG).
 *
 * Worker와 같은 코드(ClaudeRecommender, retrieveCandidates)를 써서, 배포될 동작을 그대로 잰다.
 */
import { appendFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { ClaudeRecommender } from '../src/recommend/claude';
import { CANDIDATE_COUNT, retrieveCandidates, type QuestionEmbedder, type SkillSearch } from '../src/recommend/retrieve';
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
type Method = 'top300' | 'vector' | 'vector+claude';
interface Outcome {
  id: string;
  method: Method;
  shown: string[];
  hit: boolean;
  hitWithPartial: boolean;
  reciprocalRank: number;
  /** vector 계열에서 후보 30개 안에 정답이 있었는지 */
  recalled?: boolean;
  inputTokens?: number;
  outputTokens?: number;
  error?: string;
}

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

const embedder: QuestionEmbedder = {
  async embed(question) {
    const result = await cloudflare(`ai/run/${embeddingModel}`, { queries: question });
    return result.data[0];
  },
};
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

async function evaluate(query: Query): Promise<Outcome[]> {
  const outcomes: Outcome[] = [];
  let usage = { inputTokens: 0, outputTokens: 0 };
  const recommender = new ClaudeRecommender({
    apiKey: required('ANTHROPIC_API_KEY'),
    model,
    onUsage: (value) => (usage = value),
  });
  const correct = new Set([...query.answers, ...query.also_correct].map(({ slug }) => slug));

  try {
    const picked = await recommender.recommend(query.question, topCatalog);
    outcomes.push(score(query, 'top300', picked.slice(0, SHOWN).map(({ slug }) => slug), { ...usage }));
  } catch (error) {
    outcomes.push(score(query, 'top300', [], { error: String(error) }));
  }

  try {
    const candidates = await retrieveCandidates(query.question, embedder, search, CANDIDATE_COUNT);
    const recalled = candidates.some(({ slug }) => correct.has(slug));
    outcomes.push(score(query, 'vector', candidates.slice(0, SHOWN).map(({ slug }) => slug), { recalled }));
    const picked = await recommender.recommend(query.question, candidates);
    const known = new Set(candidates.map(({ slug }) => slug));
    const shown = picked.map(({ slug }) => slug).filter((slug) => known.has(slug)).slice(0, SHOWN);
    outcomes.push(score(query, 'vector+claude', shown, { recalled, ...usage }));
  } catch (error) {
    outcomes.push(score(query, 'vector', [], { error: String(error) }));
    outcomes.push(score(query, 'vector+claude', [], { error: String(error) }));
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

const methods: Method[] = ['top300', 'vector', 'vector+claude'];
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
      recallAt30: method === 'top300' ? null : mean(rows.map((row) => Number(row.recalled ?? false))),
      meanInputTokens: withTokens.length ? Math.round(mean(withTokens.map((row) => row.inputTokens ?? 0))) : null,
      errors: rows.filter((row) => row.error).length,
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
    '| 방식 | 질문 | 정답 포함 @5 | 부분 포함 @5 | MRR@5 | 후보 30개 안 정답 | 호출당 입력 토큰 | 오류 |',
    '|---|---|---|---|---|---|---|---|',
    ...rows.map(
      (row) =>
        `| ${row.method} | ${row.questions} | ${percent(row.hitAt5)} | ${percent(row.hitAt5WithPartial)} | ${row.mrrAt5.toFixed(3)} | ${percent(row.recallAt30)} | ${row.meanInputTokens ?? '-'} | ${row.errors} |`,
    ),
  ].join('\n');
const markdown = `## AI 찾기 평가\n\n모델 ${model}, 임베딩 ${embeddingModel}, 채점 가능한 질문 ${scorable.length}/${queries.length}\n\n### 전체\n\n${table(report.all)}\n\n### 카탈로그에 없는 질문 4개 제외\n\n${table(report.withoutCatalogGaps)}\n`;
console.log(markdown);
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, markdown);
