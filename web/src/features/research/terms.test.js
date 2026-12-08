import {describe,it,expect} from 'vitest'
import {mergeTerms,replaceTerm} from './terms'
describe('term editing transactions',()=>{
 it('preserves manual terms, deduplicates per field, and allows Mesh plus free text',()=>{
  const current=[{text:'Health',field:'tiab'}]
  const r=mergeTerms(current,[{text:'health',field:'tiab'},{text:'Health',field:'Mesh'}])
  expect(r.added).toBe(1);expect(r.duplicates).toBe(1);expect(r.terms).toHaveLength(2);expect(current).toHaveLength(1)
 })
 it('rejects an invalid batch atomically and never inserts empty placeholder rows',()=>{
  const current=[{text:'health',field:'tiab'}]
  for(const text of ['', '"health"[Mesh]', 'a AND (b)'])expect(()=>mergeTerms(current,[{text:'new',field:'tiab'},{text,field:'tiab'}])).toThrow()
  expect(current).toEqual([{text:'health',field:'tiab'}])
 })
 it('requires unique valid edits without changing the original list',()=>{
  const current=[{text:'health',field:'tiab'},{text:'wellness',field:'tiab'}]
  expect(()=>replaceTerm(current,1,{text:'HEALTH',field:'tiab'})).toThrow()
  expect(replaceTerm(current,1,{text:'wellbeing',field:'tiab'})[1].text).toBe('wellbeing')
  expect(current[1].text).toBe('wellness')
 })
 it('does not exceed group capacity',()=>{
  const current=Array.from({length:80},(_,i)=>({text:`term ${i}`,field:'tiab'}))
  expect(()=>mergeTerms(current,[{text:'one more',field:'Mesh'}])).toThrow()
 })
})
