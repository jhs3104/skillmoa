import type { APIRoute } from 'astro';
import { env } from 'cloudflare:workers';
import { ClaudeRecommender } from '../../recommend/claude';
import { vectorizeSearch, workersAiEmbedder } from '../../recommend/cloudflare';
import { SKILL_QUERY_INSTRUCTION, retrieveCandidates } from '../../recommend/retrieve';
import {
  answerQuestion,
  isValidQuestion,
  MAX_QUESTION_CHARS,
  normalizeQuestion,
} from '../../recommend/service';
import type { CatalogEntry } from '../../recommend/types';

export const prerender = false;

function json(body: object, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' },
  });
}

async function loadTopCatalog(url: URL): Promise<CatalogEntry[]> {
  const response = await env.ASSETS.fetch(new URL('/catalog-ai.json', url));
  if (!response.ok) throw new Error(`catalog: ${response.status}`);
  return (await response.json()) as CatalogEntry[];
}

/** 질문과 가까운 스킬 30개를 찾는다. 검색이 실패하거나 비면 순위 상위 300개로 돌아간다. */
async function loadCatalog(question: string, url: URL): Promise<CatalogEntry[]> {
  const { RECOMMEND_RETRIEVAL: retrieval, AI: ai, SKILL_INDEX: index, EMBEDDING_MODEL: model } = env;
  if (retrieval === 'vector' && ai && index && model) {
    try {
      const candidates = await retrieveCandidates(question, workersAiEmbedder(ai, model, SKILL_QUERY_INSTRUCTION), vectorizeSearch(index));
      if (candidates.length > 0) return candidates;
    } catch (error) {
      console.error('vector retrieval failed', error);
    }
  }
  return loadTopCatalog(url);
}

export const POST: APIRoute = async ({ request, url }) => {
  const origin = request.headers.get('origin');
  if (origin !== url.origin) return json({ error: 'forbidden' }, 403);

  const body = (await request.json().catch(() => null)) as { question?: unknown } | null;
  const question = typeof body?.question === 'string' ? body.question.slice(0, MAX_QUESTION_CHARS + 1) : '';
  if (!isValidQuestion(normalizeQuestion(question))) {
    return json({ error: 'invalid_question' }, 400);
  }

  const { ANTHROPIC_API_KEY: apiKey, RECOMMEND_KV: store, RECOMMEND_MODEL: model } = env;
  if (!apiKey || !store || !model) return json({ error: 'unavailable' }, 503);

  try {
    const answer = await answerQuestion(question, request.headers.get('cf-connecting-ip') ?? 'unknown', {
      // 후보에 번호를 붙여 번호로 답하게 한다. slug로 답하게 하면 후보 30개에서 Claude가
      // 이름 칸을 옮겨 적어 60문항 중 33문항이 빈 답이 됐다 (ADR-0026).
      recommender: new ClaudeRecommender({
        apiKey,
        model,
        baseURL: env.ANTHROPIC_BASE_URL,
        idStyle: env.RECOMMEND_RETRIEVAL === 'vector' ? 'number' : 'slug',
      }),
      store,
      loadCatalog: () => loadCatalog(normalizeQuestion(question), url),
      today: new Date().toISOString().slice(0, 10),
    });
    if (answer.status === 'ip_limited') return json({ error: 'rate_limited' }, 429);
    if (answer.status === 'budget_exhausted') return json({ error: 'budget_exhausted' }, 503);
    return json({ suggestions: answer.suggestions, cached: answer.cached });
  } catch (error) {
    console.error('recommend failed', error);
    return json({ error: 'unavailable' }, 503);
  }
};
