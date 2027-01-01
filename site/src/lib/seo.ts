import searchSlugs from './search-skills.json';
import type { Skill } from './types';

/**
 * 검색엔진에 내보낼 스킬. 사람이 확인한 목록이다 (ADR-0045).
 * 목록에서 빠진 스킬은 사이트에는 그대로 있고 검색엔진 색인에서만 빠진다.
 */
const searchable = new Set<string>(searchSlugs);

export function isIndexable(skill: Pick<Skill, 'slug'>): boolean {
  return searchable.has(skill.slug);
}

/** 이름이 같은 스킬이 여러 저장소에 있어 저장소까지 적는다. 제목이 같으면 검색엔진이 중복으로 본다. */
export function skillTitle(skill: Pick<Skill, 'name' | 'repository'>): string {
  return `${skill.name} 스킬 (${skill.repository})`;
}

export function truncate(text: string, maxLength: number): string {
  return text.length <= maxLength ? text : `${text.slice(0, maxLength - 1).trimEnd()}…`;
}
