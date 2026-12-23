import { applyDateRange } from './dateRange'
// Mirrors the server grammar; the server is authoritative before save or search.
export function compileLogic(expression, groups, target) {
  const source = expression.trim().toUpperCase()
  const tokens = source.match(/G[1-9]\d*|AND\b|OR\b|NOT\b|[()]/g) || []
  if (!source || source.replace(/\s+/g, '') !== tokens.join('')) throw Error('仅支持组编号、AND / OR / NOT 和括号')
  let pos = 0
  const used = new Set()
  function atom() {
    const token = tokens[pos++]
    if (token === '(') { const result = expr(); if (tokens[pos++] !== ')') throw Error('括号未闭合'); return result }
    if (!groups[token]) throw Error(`无效引用 ${token || ''}，请检查组编号和参与勾选`)
    used.add(token)
    return groups[token]
  }
  function expr() {
    let left = atom()
    while (['AND','OR','NOT'].includes(tokens[pos])) { const op = tokens[pos++]; left = `(${left} ${op === 'NOT' && target === 'scopus' ? 'AND NOT' : op} ${atom()})` }
    return left
  }
  const result = expr()
  if (pos !== tokens.length) throw Error('缺少运算符或存在多余括号')
  if (used.size !== Object.keys(groups).length) throw Error('有参与检索的概念组未写入逻辑')
  return result
}
export const dateFields = new Set(['dcom', 'crdt', 'edat', 'mhda', 'lr', 'dp'])
export function formatTerm(text, field) {
  if (dateFields.has(field)) {
    if (!/^\d{4}(?:\/\d{1,2}(?:\/\d{1,2})?)?(?::\d{4}(?:\/\d{1,2}(?:\/\d{1,2})?)?)?$/.test(text)) {
      throw Error('日期字段请输入 YYYY、YYYY/MM 或 YYYY/MM/DD。日期范围用冒号连接。')
    }
    return `${text}[${field}]`
  }
  return `"${text}"[${field}]`
}

export function buildQuery(draft, filters = {}) {
  const references = {}
  draft.groups.forEach((g, index) => {
    if (!g.enabled) return
    const terms = [...new Set(g.terms.filter(t => t.text.trim()).map(t => formatTerm(t.text.trim(), t.field === 'Mesh' ? t.field : g.free_field || t.field)))]
    if (terms.length) references[g.group_id || `G${index + 1}`] = `(${terms.join(' OR ')})`
  })
  let base = ''
  const parts = Object.values(references)
  if (draft.expression?.trim()) base = compileLogic(draft.expression, references)
  else if (draft.groups.some(group => group.connector)) {
    const enabled = draft.groups.filter(group => group.enabled && group.terms.some(term => term.text.trim()))
    base = parts.reduce((left, right, index) =>
      left ? `(${left} ${enabled[index].connector || draft.operator} ${right})` : right, '')
  } else base = parts.join(` ${draft.operator} `)
  const types = draft.study_types.map(type => {
    const custom = draft.custom_study_types?.[type]
    const filter = custom ? { label: custom.label, candidates: [...new Set(custom.terms.filter(term => term.text.trim()).map(term => formatTerm(term.text.trim(), term.field)))] } : filters[type]
    if (!filter) return ''
    const selected = draft.study_candidates?.[type]
    if (custom && (custom.label.length > 60 || custom.terms.filter(term => term.text.trim()).length > 50 || custom.terms.some(term => term.text.trim().length > 200 || [...term.text].some(char => char.charCodeAt(0) < 32 || char.charCodeAt(0) === 92 || '"[]()'.includes(char)) || !['tiab','ti','tw','Mesh','pt'].includes(term.field)))) throw Error('自定义类型名称最多60字、检索词最多50个，每词最多200字；词条请勿包含引号、括号或字段标签。')
    if (custom && (!custom.label.trim() || !custom.terms.some(term => term.text.trim()))) throw Error('请填写自定义研究类型名称和检索词。')
    if (!selected) return filter.query || '(' + filter.candidates.join(' OR ') + ')'
    if (!selected.length) throw Error(`「${filter.label}」至少勾选一个候选词，或取消该研究类型。`)
    const candidates = filter.candidates || filter.query.slice(1, -1).split(' OR ')
    return '(' + candidates.filter(word => selected.includes(word)).join(' OR ') + ')'
  }).filter(Boolean)
  return applyDateRange(base && types.length ? `(${base}) ${draft.study_operator || 'AND'} (${types.join(' OR ')})` : base, draft.date_range)
}

export const migrationTargets = [
  { key: 'cochrane', label: 'Cochrane Library', entry: 'Search Manager', searchUrl: 'https://www.cochranelibrary.com/advanced-search/search-manager', help: 'https://www.cochrane.org/authors/handbooks-and-manuals/handbook/chapter04-tech-supplonlinepdfv65270924' },
  { key: 'wos', label: 'Web of Science', entry: 'Advanced Search', searchUrl: 'https://www.webofscience.com/wos/woscc/advanced-search', help: 'https://browse.welch.jhmi.edu/searching/field-tags' },
  { key: 'embase', label: 'Embase', entry: 'Embase.com Advanced Search', searchUrl: 'https://www.embase.com/search/advanced', help: 'https://www.elsevier.support/embase/answer/embase-study-type-filters' },
  { key: 'scopus', label: 'Scopus', entry: 'Advanced document search', searchUrl: 'https://www.scopus.com/search/form.uri?display=advanced', help: 'https://www.elsevier.support/scopus/answer/how-can-i-best-use-the-advanced-search' },
  { key: 'cnki', label: '中国知网', entry: '专业检索', chinese: true, searchUrl: 'https://kns.cnki.net/kns8s/AdvSearch', help: 'https://piccache.cnki.net/index/helper/manuals.html#frame2-1-2' },
  { key: 'wanfang', label: '万方', entry: '专业检索', chinese: true, searchUrl: 'https://s.wanfangdata.com.cn/advanced-search/paper', help: 'https://lib.jsut.edu.cn/_upload/article/files/67/aa/6dcdf6264ce8a1f2ccd79f0f6828/f0005fa2-55fb-43a6-bc19-662396486c74.pdf' },
  { key: 'sinomed', label: 'SinoMed', entry: '高级检索 · 检索表达式', chinese: true, searchUrl: 'https://www.sinomed.ac.cn/', help: 'https://www.sinomed.ac.cn/help/content/2.1.3.html' },
  { key: 'vip', label: '维普', entry: '专业检索', chinese: true, searchUrl: 'https://www.cqvip.com/advancesearch', help: 'https://www.cqvip.com/helpcenter/advancesearch' },
]

const targetFields = {
  cochrane: (phrase, title) => `(${phrase}):${title ? 'ti' : 'ti,ab,kw'}`,
  wos: (phrase, title) => `${title ? 'TI' : 'TS'}=(${phrase})`,
  embase: (phrase, title) => `${phrase}:${title ? 'ti' : 'ti,ab,kw'}`,
  scopus: (phrase, title) => `${title ? 'TITLE' : 'TITLE-ABS-KEY'}(${phrase})`,
  cnki: (phrase, title) => `${title ? 'TI' : 'SU'}=${phrase}`,
  wanfang: (phrase, title) => `${title ? '题名' : '主题'}:(${phrase})`,
  sinomed: (phrase, title) => `${phrase}[${title ? '中文标题' : '常用字段'}:智能]`,
  vip: (phrase, title) => title ? `T=${phrase}` : `(M=${phrase} OR A=${phrase})`,
}
const studyTerms = {
  rct: ['randomized controlled trial', 'randomised controlled trial', '随机对照试验'],
  cohort: ['cohort study', 'cohort studies', '队列研究'],
  case_control: ['case-control study', 'case-control studies', '病例对照研究'],
  cross_sectional: ['cross-sectional study', '横断面研究'],
  systematic_review: ['systematic review', 'meta-analysis', '系统综述', '荟萃分析'],
}

export function translateQuery(draft, target, translations = {}) {
  const field = targetFields[target]
  const usesChinese = migrationTargets.some(database => database.key === target && database.chinese)
  const references = {}
  let combined = ''
  draft.groups.forEach((group, index) => {
    if (!group.enabled) return
    const parts = group.terms.flatMap(term => {
      const text = term.text.trim()
      const tag = term.field === 'Mesh' ? 'Mesh' : group.free_field || term.field
      if (!text || /["[\]()<>{}\\]/.test(text)) throw Error('请检查词条中的空值或特殊字符。')
      if (dateFields.has(tag)) return []
      if (target === 'cochrane' && tag === 'Mesh' && term.mesh_uri) return [`[mh "${text}"]`]
      if (!usesChinese) return [field(`"${text}"`, tag === 'ti')]
      const translated = translations[group.group_id || `G${index + 1}`]
      const zh = /[\u3400-\u9fff]/.test(text) ? text :
        Object.hasOwn(translated || {}, text) ? translated[text]?.trim() : ''
      const identifier = zh === text && /^[A-Z0-9][A-Z0-9-]{1,19}$/.test(text)
      if (!zh || (!identifier && !/[\u3400-\u9fff]/.test(zh)) || /["[\]()<>{}\\，。；：、？！\n\r]/.test(zh)) {
        throw Error(`缺少可用的中文检索词译名：${text}`)
      }
      return [field(`"${zh}"`, tag === 'ti')]
    })
    if (!parts.length) throw Error(`「${group.name || '概念组'}」没有可迁移的词条，请在目标库单独设置字段。`)
    const value = `(${(usesChinese ? parts : [...new Set(parts)]).join(' OR ')})`
    references[group.group_id || `G${index + 1}`] = value
    const connector = group.connector || draft.operator
    const operator = connector === 'NOT' && target === 'scopus' ? 'AND NOT' : connector
    combined = combined ? `(${combined} ${operator} ${value})` : value
  })
  const query = draft.expression?.trim() ? compileLogic(draft.expression, references, target) : combined
  const study = (draft.study_types || []).flatMap(type => {
    const custom = draft.custom_study_types?.[type]
    if (!custom) return studyTerms[type] || []
    const terms = custom.terms.filter(term => term.text.trim() && (!draft.study_candidates?.[type] || draft.study_candidates[type].includes(formatTerm(term.text.trim(), term.field)))).map(term => term.text.trim()).filter(text => usesChinese === /[\u3400-\u9fff]/.test(text))
    if (!terms.length) throw Error(`自定义研究类型「${custom.label}」需在目标数据库补充对应语言检索词。`)
    return terms
  })
    .filter(text => usesChinese === /[\u3400-\u9fff]/.test(text))
    .map(text => field(`"${text}"`, false))
  const operator = draft.study_operator === 'NOT' && target === 'scopus' ? 'AND NOT' : draft.study_operator || 'AND'
  return query && study.length ? `(${query}) ${operator} (${study.join(' OR ')})` : query
}

// Rename references together so loading legacy G7/G12 drafts never changes Boolean meaning.
export function renumberGroups(draft) {
  const ids = draft.groups.map((group, index) => group.group_id || `G${index + 1}`)
  const mapping = new Map(ids.map((id, index) => [id, `G${index + 1}`]))
  const expression = draft.expression || ''
  if (mapping.size !== ids.length || (expression.match(/\bG[1-9]\d*\b/gi) || []).some(id => !mapping.has(id.toUpperCase()))) return draft
  return { ...draft, groups: draft.groups.map((group, index) => ({ ...group, group_id: `G${index + 1}` })),
    expression: expression.replace(/\bG[1-9]\d*\b/gi, id => mapping.get(id.toUpperCase())) }
}
