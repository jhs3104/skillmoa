import { describe, expect, it } from 'vitest';
import searchSlugs from './search-skills.json';
import { isIndexable, skillTitle, truncate } from './seo';

describe('isIndexable', () => {
  it('follows the picked list', () => {
    expect(isIndexable({ slug: searchSlugs[0]! })).toBe(true);
    expect(isIndexable({ slug: 'not-in-the-list' })).toBe(false);
  });

  it('has no repeated slugs in the list', () => {
    expect(new Set(searchSlugs).size).toBe(searchSlugs.length);
  });
});

describe('skillTitle', () => {
  it('tells apart skills that share a name', () => {
    const titles = ['a/x', 'b/x'].map((repository) => skillTitle({ name: 'code-review', repository }));
    expect(new Set(titles).size).toBe(2);
  });
});

describe('truncate', () => {
  it('keeps short text unchanged', () => {
    expect(truncate('짧은 글', 10)).toBe('짧은 글');
  });

  it('stays within the limit', () => {
    expect(truncate('가'.repeat(200), 150)).toHaveLength(150);
  });
});
