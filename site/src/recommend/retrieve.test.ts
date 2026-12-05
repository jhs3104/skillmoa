import { describe, expect, it, vi } from 'vitest';
import { EMBEDDING_DIMENSIONS, retrieveCandidates, shorten, type VectorMatch } from './retrieve';

describe('shorten', () => {
  it('keeps the leading dimensions and renormalizes like the collector', () => {
    expect(shorten([3, 4, 100, 100], 2)).toEqual([0.6, 0.8]);
  });

  it('rejects vectors it cannot use', () => {
    expect(() => shorten([1], 2)).toThrow();
    expect(() => shorten([0, 0, 1], 2)).toThrow();
  });
});

describe('retrieveCandidates', () => {
  function match(slug: string, extra: Record<string, unknown> = {}): VectorMatch {
    return { id: `id-${slug}`, score: 0.5, metadata: { slug, name: slug, summary: `${slug} 요약.`, ...extra } };
  }

  it('embeds the question, searches the index, and returns catalog entries in score order', async () => {
    const embed = vi.fn().mockResolvedValue(Array.from({ length: 1024 }, (_, i) => (i === 0 ? 1 : 0)));
    const search = vi.fn().mockResolvedValue([match('pdf'), match('docx')]);

    const candidates = await retrieveCandidates('PDF 합치기', { embed }, { search }, 30);

    expect(embed).toHaveBeenCalledWith('PDF 합치기');
    const [vector, topK] = search.mock.calls[0];
    expect(vector).toHaveLength(EMBEDDING_DIMENSIONS);
    expect(topK).toBe(30);
    expect(candidates).toEqual([
      { slug: 'pdf', name: 'pdf', summary: 'pdf 요약.' },
      { slug: 'docx', name: 'docx', summary: 'docx 요약.' },
    ]);
  });

  it('skips matches without usable metadata', async () => {
    const embed = vi.fn().mockResolvedValue(Array.from({ length: 256 }, () => 1));
    const search = vi.fn().mockResolvedValue([
      match('pdf'),
      { id: 'x', score: 0.4, metadata: { name: 'no slug' } },
      { id: 'y', score: 0.3 },
    ]);

    const candidates = await retrieveCandidates('질문', { embed }, { search }, 30);

    expect(candidates.map(({ slug }) => slug)).toEqual(['pdf']);
  });
});
