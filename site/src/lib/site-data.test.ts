import { describe, expect, it } from 'vitest';
import { rankedSkills } from './site-data';
import type { SiteData, SiteSkill } from './types';

function record(slug: string, extra: Partial<SiteSkill> = {}): SiteSkill {
  return {
    slug,
    name: slug,
    repository: `acme/${slug}`,
    path: 'SKILL.md',
    license: 'MIT',
    firstSeenAt: '2026-12-01',
    summary: '요약',
    useWhen: '이럴 때',
    category: 'development',
    subcategory: null,
    tags: { roles: [], useCases: [], difficulty: 'beginner' },
    runsExternalCode: false,
    accessesNetwork: false,
    requiresExternalAccount: false,
    scriptFiles: 'none',
    promptVersion: 'v6',
    ...extra,
  };
}

function data(skills: SiteSkill[], ranking?: string[]): SiteData {
  return { schemaVersion: ranking ? 2 : 1, bootstrappedOn: '2026-11-02', repositories: [], skills, ranking };
}

describe('rankedSkills', () => {
  it('orders slug-sorted records by the ranking list', () => {
    const skills = rankedSkills(data([record('alpha'), record('mid'), record('zeta')], ['zeta', 'alpha', 'mid']));

    expect(skills.map((skill) => [skill.slug, skill.rank])).toEqual([
      ['zeta', 1],
      ['alpha', 2],
      ['mid', 3],
    ]);
  });

  it('still reads the old format with a rank on each record', () => {
    const skills = rankedSkills(data([record('b', { rank: 2 }), record('a', { rank: 1 })]));

    expect(skills.map((skill) => [skill.slug, skill.rank])).toEqual([
      ['a', 1],
      ['b', 2],
    ]);
  });

  it('drops a ranked slug that has no record instead of inventing one', () => {
    const skills = rankedSkills(data([record('a')], ['ghost', 'a']));

    expect(skills.map((skill) => [skill.slug, skill.rank])).toEqual([['a', 1]]);
  });

  it('fails loudly when a record is missing from the ranking', () => {
    expect(() => rankedSkills(data([record('a'), record('b')], ['a']))).toThrow(/b/);
  });
});
