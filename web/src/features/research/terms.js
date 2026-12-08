export function validateTerm(text) {
  if (typeof text !== 'string' || !text.trim() || text.trim().length > 200) throw Error('词条需为 1–200 字符')
  if (/["[\]()\\]/.test(text) || [...text].some(char => char.charCodeAt(0) < 32)) throw Error('只填写词语，不要加入引号、括号、布尔表达式或字段标签')
  return text.trim()
}
export const termKey = term => `${term.field}:${term.text.trim().toLowerCase()}`
const defaultFields = ['Mesh', 'tiab', 'ti', 'tw']
function normalizedTerm(term, allowedFields) {
  const item = { text: validateTerm(term.text), field: term.field }
  if (!allowedFields.includes(item.field)) throw Error('请选择有效的检索字段')
  if (typeof term.annotation_zh === 'string' && term.annotation_zh.trim()) item.annotation_zh = term.annotation_zh.trim().slice(0, 160)
  if (['manual', 'ai'].includes(term.origin)) item.origin = term.origin
  if (item.field === 'Mesh' && /^https?:\/\/id\.nlm\.nih\.gov\/mesh\/D\d+$/.test(term.mesh_uri || '')) item.mesh_uri = term.mesh_uri
  return item
}
export function mergeTerms(current, incoming, allowedFields = defaultFields) {
  const result = current.map(t => ({...t}))
  const seen = new Set(current.map(termKey))
  let added = 0, duplicates = 0
  for (const term of incoming) {
    const item = normalizedTerm(term, allowedFields)
    if (seen.has(termKey(item))) {
      const prior = result.find(term => termKey(term) === termKey(item))
      if (item.mesh_uri && !prior.mesh_uri) prior.mesh_uri = item.mesh_uri
      if (item.annotation_zh && !prior.annotation_zh) prior.annotation_zh = item.annotation_zh
      duplicates++
      continue
    }
    seen.add(termKey(item)); result.push(item); added++
  }
  if (result.length > 80) throw Error('每组最多 80 个词条，请先精简已有词')
  return {terms:result, added, duplicates}
}
export function replaceTerm(current, index, replacement, allowedFields = defaultFields) {
  const item = normalizedTerm(replacement, allowedFields)
  if (current.some((t,i)=>i!==index && termKey(t)===termKey(item))) throw Error('该词及字段已存在，请修改或取消编辑')
  return current.map((t,i)=>i===index ? item : {...t})
}
