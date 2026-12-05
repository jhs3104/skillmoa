import { describe, expect, it } from 'vitest';
import { fromNumbered, renderCatalog } from './claude';

const catalog = [
  { slug: 'anthropics--skills--skills--pdf', name: 'pdf', summary: 'PDF를 다룹니다.' },
  { slug: 'acme--kit--long-name-620e7a76', name: 'docx', summary: 'Word를 다룹니다.' },
];

describe('numbered catalog', () => {
  it('shows numbers instead of slugs so the model does not have to copy long ids', () => {
    expect(renderCatalog(catalog, 'number')).toBe('1 | pdf | PDF를 다룹니다.\n2 | docx | Word를 다룹니다.');
  });

  it('maps numbers back to slugs and drops numbers outside the list', () => {
    expect(
      fromNumbered(
        [
          { id: 2, reason: '워드' },
          { id: 7, reason: '없는 번호' },
          { id: 1, reason: 'pdf' },
        ],
        catalog,
      ),
    ).toEqual([
      { slug: 'acme--kit--long-name-620e7a76', reason: '워드' },
      { slug: 'anthropics--skills--skills--pdf', reason: 'pdf' },
    ]);
  });
});
