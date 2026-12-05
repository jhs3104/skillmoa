import type { CatalogEntry } from './types';

/**
 * 질문과 뜻이 가까운 스킬을 Vectorize에서 찾는다 (ADR-0026).
 *
 * 스킬 벡터는 수집기가 만든다(ADR-0025). 질문도 같은 모델로 임베딩하고,
 * 수집기와 똑같이 앞 256차원만 남겨 길이를 1로 맞춰야 같은 공간에서 비교된다.
 */
export const EMBEDDING_DIMENSIONS = 256;
/** Claude에 넘길 후보 수. 300개를 통째로 넘기던 것보다 입력이 열 배 작다. */
export const CANDIDATE_COUNT = 30;
/**
 * Qwen3 임베딩은 질의 앞에 과제 설명(instruction)을 붙여 쓴다. 기본값은 웹 검색용이라
 * "~하는 스킬"처럼 스킬이라는 말이 들어간 질문이 스킬 만들기 스킬로 끌려갔다 (ADR-0026).
 */
export const SKILL_QUERY_INSTRUCTION =
  'Given a request describing a task a user wants an AI agent to do, retrieve the agent skills that perform that task';

export interface QuestionEmbedder {
  /** 모델이 돌려준 벡터를 그대로 돌려준다. 자르기와 정규화는 retrieveCandidates가 한다. */
  embed(question: string): Promise<number[]>;
}

export interface VectorMatch {
  id: string;
  score: number;
  metadata?: Record<string, unknown>;
}

export interface SkillSearch {
  search(vector: number[], topK: number): Promise<VectorMatch[]>;
}

export function shorten(vector: number[], dimensions: number): number[] {
  if (vector.length < dimensions) {
    throw new Error(`벡터가 ${vector.length}차원이라 ${dimensions}차원으로 줄일 수 없습니다`);
  }
  const head = vector.slice(0, dimensions);
  const norm = Math.sqrt(head.reduce((sum, value) => sum + value * value, 0));
  if (norm === 0) throw new Error('길이가 0인 벡터입니다');
  return head.map((value) => value / norm);
}

export async function retrieveCandidates(
  question: string,
  embedder: QuestionEmbedder,
  index: SkillSearch,
  topK: number = CANDIDATE_COUNT,
): Promise<CatalogEntry[]> {
  const vector = shorten(await embedder.embed(question), EMBEDDING_DIMENSIONS);
  const matches = await index.search(vector, topK);
  return matches.flatMap(({ metadata }) => {
    const slug = metadata?.slug;
    const name = metadata?.name;
    const summary = metadata?.summary;
    if (typeof slug !== 'string' || typeof name !== 'string' || typeof summary !== 'string') return [];
    return [{ slug, name, summary }];
  });
}
