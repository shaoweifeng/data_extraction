import {describe,it,expect} from 'vitest'
import {buildSearchHints} from './searchHints'

describe('search term guidance',()=>{
 it('identifies phrases without showing raw category names or field syntax',()=>{
  const hints=buildSearchHints({quotedphrasesnotfound:['"step count per day"[tiab]','"step count per day"[tiab]'],phrasesignored:[],outputmessages:[]})
  expect(hints).toHaveLength(1)
  expect(hints[0].title).toBe('检索词优化建议')
  expect(hints[0].description).toContain('核对表达方式')
  expect(hints[0].terms).toEqual([{text:'step count per day',field:'tiab'}])
 })
 it('keeps field distinctions and deduplicates ignored terms already covered by a phrase hint',()=>{
  const hints=buildSearchHints({quotedphrasesnotfound:['"a long phrase"[ti]','"a long phrase"[tiab]'],phrasesignored:['"a long phrase"[ti]','other term']})
  expect(hints[0].terms).toHaveLength(2)
  expect(hints[1].terms).toEqual([{text:'other term',field:''}])
  expect(hints[1].description).toContain('未参与本次检索')
 })
 it('does not duplicate the zero-result summary but preserves other conditions as a neutral hint',()=>{
  expect(buildSearchHints({phrasesignored:[],quotedphrasesnotfound:[],outputmessages:['No items found.']})).toEqual([])
  expect(buildSearchHints({outputmessages:['An unrecognized upstream condition']})).toEqual([
   {kind:'general',title:'检索条件检查提示',description:'部分检索条件需要再确认，建议检查词条及组合方式后重新检索。',terms:[]},
  ])
 })
 it('handles absent and empty diagnostics without adding a notice',()=>{
  for(const value of [null,undefined,{},[],{quotedphrasesnotfound:[],outputmessages:[]}])expect(buildSearchHints(value)).toEqual([])
 })
})
