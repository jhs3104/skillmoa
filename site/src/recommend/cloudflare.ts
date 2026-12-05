import type { QuestionEmbedder, SkillSearch, VectorMatch } from './retrieve';

/** Worker 바인딩 중 이 기능이 쓰는 부분만 정의한다. 테스트에서 가짜로 바꿔 끼운다. */
export interface AiBinding {
  run(model: string, input: { queries: string; instruction?: string }): Promise<unknown>;
}

export interface VectorizeBinding {
  query(
    vector: number[],
    options: { topK: number; returnMetadata: 'all' },
  ): Promise<{ matches: VectorMatch[] }>;
}

export function workersAiEmbedder(ai: AiBinding, model: string, instruction?: string): QuestionEmbedder {
  return {
    async embed(question) {
      const input = instruction ? { queries: question, instruction } : { queries: question };
      const output = (await ai.run(model, input)) as { data?: number[][] };
      const vector = output.data?.[0];
      if (!vector) throw new Error('임베딩 응답에 벡터가 없습니다');
      return vector;
    },
  };
}

export function vectorizeSearch(index: VectorizeBinding): SkillSearch {
  return {
    async search(vector, topK) {
      const result = await index.query(vector, { topK, returnMetadata: 'all' });
      return result.matches;
    },
  };
}
