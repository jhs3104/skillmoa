import type { SiteData, SiteSkill } from './types';

export type RankedSkill = SiteSkill & { rank: number };

/**
 * 스킬 레코드를 순위 순서로 돌려준다. 목록, AI 찾기, 관련 스킬이 이 순서를 그대로 쓴다.
 *
 * 스키마 2부터 레코드는 slug 순서이고 순위는 `ranking`에 따로 있다 (ADR-0024).
 * 스키마 1은 레코드마다 `rank`가 있다. 수집이 새 형식으로 한 번 돌 때까지만 읽는다.
 */
export function rankedSkills(data: SiteData): RankedSkill[] {
  if (!data.ranking) {
    return data.skills
      .map((skill) => ({ ...skill, rank: skill.rank ?? Number.MAX_SAFE_INTEGER }))
      .sort((a, b) => a.rank - b.rank);
  }
  const bySlug = new Map(data.skills.map((skill) => [skill.slug, skill]));
  const ranked = data.ranking.flatMap((slug) => {
    const skill = bySlug.get(slug);
    return skill ? [skill] : [];
  });
  if (ranked.length !== data.skills.length) {
    const listed = new Set(data.ranking);
    const missing = data.skills.filter((skill) => !listed.has(skill.slug)).map((skill) => skill.slug);
    throw new Error(`순위 목록에 없는 스킬이 있습니다: ${missing.slice(0, 5).join(', ')}`);
  }
  return ranked.map((skill, index) => ({ ...skill, rank: index + 1 }));
}
