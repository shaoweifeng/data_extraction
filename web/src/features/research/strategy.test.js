import { describe, it, expect } from 'vitest'
import { renumberGroups, buildQuery, migrationTargets, translateQuery } from './strategy'
describe('concept strategy preview', () => {
  const draft = () => ({operator:'AND', study_types:[], groups:[{enabled:true, terms:[{text:'Exercise',field:'Mesh'},{text:'exercise',field:'tiab'}]}, {enabled:true,terms:[{text:'cognition',field:'tiab'}]}]})
  it('combines Mesh and free terms without requiring Mesh for each concept', () => {
    expect(buildQuery(draft())).toBe('("Exercise"[Mesh] OR "exercise"[tiab]) AND ("cognition"[tiab])')
  })
  it('adds study type only after the full topic and excludes disabled groups', () => {
    const d=draft(); d.groups[1].enabled=false; d.study_types=['rct','cohort']
    expect(buildQuery(d,{rct:{query:'RCT'},cohort:{query:'COHORT'}})).toBe('(("Exercise"[Mesh] OR "exercise"[tiab])) AND (RCT OR COHORT)')
  })
})

describe('custom boolean expressions', () => {
  const draft = {operator:'AND',expression:'G1 AND (G2 OR G3)',study_types:[],groups:['a','b','c'].map(text=>({enabled:true,terms:[{text,field:'tiab'}]}))}
  it('supports mixed relations with explicit parentheses', () => {
    expect(buildQuery(draft)).toBe('(("a"[tiab]) AND (("b"[tiab]) OR ("c"[tiab])))')
  })
  it('rejects malformed or omitted group references', () => {
    for (const expression of ['G1 AND','G1 AND G4','G1','G1 G2','G1 OR all[sb]']) expect(()=>buildQuery({...draft,expression})).toThrow()
  })
})

it('migrates the current term logic to all eight databases and uses only dedicated translations for Chinese targets', () => {
  const draft = {
    operator: 'AND', expression: 'G1 NOT G2', study_types: ['rct'],
    groups: [
      { enabled: true, group_id: 'G1', terms: [{ text: 'Exercise', field: 'Mesh', mesh_uri: 'https://id.nlm.nih.gov/mesh/D015444', annotation_zh: '运动' }] },
      { enabled: true, group_id: 'G2', free_field: 'ti', terms: [{ text: 'mouse', field: 'tiab', annotation_zh: '小鼠' }] },
    ],
  }
  expect(migrationTargets).toHaveLength(8)
  for (const entry of migrationTargets) {
    const result = translateQuery(draft, entry.key, { G1: { Exercise: '身体锻炼' }, G2: { mouse: '小鼠' } })
    expect(result).toContain('NOT')
    expect(result).toContain(entry.chinese ? '随机对照试验' : 'randomized controlled trial')
    expect(result.includes('身体锻炼')).toBe(!!entry.chinese)
    expect(result).not.toContain('运动')
    if (entry.chinese) expect(result).not.toMatch(/Exercise|mouse/)
  }
  expect(translateQuery(draft, 'cochrane')).toContain('[mh "Exercise"]')
  expect(translateQuery(draft, 'scopus')).toContain('AND NOT (TITLE("mouse"))')
})

describe('topic-local group numbering', () => {
  it('renumbers identifiers and Boolean references together without changing the query', () => {
    const draft = { operator:'AND', expression:'G7 AND (G12 OR G21)', study_types:[], groups:['G7','G12','G21'].map((group_id, i)=>({ group_id, enabled:true, terms:[{text:`term${i}`,field:'tiab'}] })) }
    const result = renumberGroups(draft)
    expect(result.groups.map(g=>g.group_id)).toEqual(['G1','G2','G3'])
    expect(result.expression).toBe('G1 AND (G2 OR G3)')
    expect(buildQuery(result)).toBe(buildQuery(draft))
    expect(draft.groups[0].group_id).toBe('G7')
  })
  it('keeps invalid local expressions untouched rather than redirecting an unknown reference', () => {
    const draft = { expression:'G1 OR G2', groups:[{group_id:'G2'}] }
    expect(renumberGroups(draft)).toBe(draft)
  })
})

it('combines selected custom types with presets using OR inside the topic AND group', () => {
  const d={groups:[{enabled:true,terms:[{text:'asthma',field:'tiab'}]}],operator:'AND',study_types:['cohort','custom_1'],custom_study_types:{custom_1:{label:'回顾性研究',terms:[{text:'retrospective',field:'tiab'},{text:'',field:'tiab'}]}}}
  expect(buildQuery(d,{cohort:{query:'COHORT'}})).toBe('(("asthma"[tiab])) AND (COHORT OR ("retrospective"[tiab]))')
  expect(translateQuery(d,'scopus')).toContain('retrospective')
  d.study_operator='NOT'
  expect(buildQuery(d,{cohort:{query:'COHORT'}})).toContain(') NOT (')
})
