import {describe,it,expect} from 'vitest'
import {normalizeDateRange,applyDateRange,recentYears} from './dateRange'
import {buildQuery} from './strategy'
import {matchesPreview} from './searchState'
describe('publication date range',()=>{
 it('adds an outer AND without changing the study NOT expression',()=>{
  const d={operator:'AND',groups:[{enabled:true,terms:[{text:'asthma',field:'tiab'}]}],study_types:['rct'],study_operator:'NOT',date_range:{from:'2020-01-01',to:'2024-02-29'}}
  expect(buildQuery(d,{rct:{query:'RCT'}})).toBe('((("asthma"[tiab])) NOT (RCT)) AND ("2020/01/01"[dp] : "2024/02/29"[dp])')
 })
 it('rejects impossible and reversed dates and supports one-sided boundaries',()=>{
  for(const value of [{from:'2023-02-29'},{from:'2025-02-01',to:'2024-01-01'},[],{to:'bad'}])expect(()=>normalizeDateRange(value)).toThrow()
  expect(applyDateRange('asthma',{to:'2020-12-31'})).toContain('1000/01/01')
  expect(applyDateRange('asthma',{from:'2020-01-01'})).toContain('3000/12/31')
 })
 it('freezes recent-year presets as absolute dates and handles leap days',()=>{
  expect(recentYears(1,new Date(2024,1,29))).toEqual({from:'2023-02-28',to:'2024-02-29'})
 })
 it('invalidates a preview after only its date range changes',()=>{
  const form={source:'pubmed',query:'asthma',limit:50,date_range:{from:'2020-01-01'}}
  const run={source:'pubmed',query:applyDateRange(form.query,form.date_range),limit:50,provenance:{purpose:'preview'}}
  expect(matchesPreview(run,form)).toBe(true)
  expect(matchesPreview(run,{...form,date_range:{from:'2021-01-01'}})).toBe(false)
 })
})
