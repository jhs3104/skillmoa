/// <reference types="astro/client" />

interface ImportMetaEnv {
  readonly PUBLIC_USE_SAMPLE_DATA?: string;
  readonly PUBLIC_ADS_ENABLED?: string;
}

declare module 'cloudflare:workers' {
  export const env: {
    ANTHROPIC_API_KEY?: string;
    ANTHROPIC_BASE_URL?: string;
    RECOMMEND_MODEL?: string;
    RECOMMEND_KV?: import('./recommend/types').KeyValueStore;
    /** top300(기본) 또는 vector. vector는 질문과 가까운 스킬을 찾아 넘긴다 (ADR-0026). */
    RECOMMEND_RETRIEVAL?: string;
    EMBEDDING_MODEL?: string;
    AI?: import('./recommend/cloudflare').AiBinding;
    SKILL_INDEX?: import('./recommend/cloudflare').VectorizeBinding;
    ASSETS: { fetch(input: string | URL | Request): Promise<Response> };
  };
}
