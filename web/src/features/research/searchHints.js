// Turn upstream diagnostic categories into actionable, non-blocking guidance.
const messages = value => (Array.isArray(value) ? value : [value])
  .filter(item => typeof item === 'string' && item.trim()).map(item => item.trim())

export function hintTermLabel(value) {
  return value.replace(/\[[^\]]+\]\s*$/, '').trim().replace(/^["“]|["”]$/g, '').trim()
}

export function buildSearchHints(warnings) {
  if (!warnings || typeof warnings !== 'object' || Array.isArray(warnings)) return []
  const termKey = term => `${term.text.toLowerCase()}:${term.field}`
  const terms = key => [...new Map(messages(warnings[key]).map(value => ({
    text: hintTermLabel(value), field: value.match(/\[([^\]]+)\]\s*$/)?.[1].trim().toLowerCase() || '',
  })).filter(term => term.text).map(term => [termKey(term), term])).values()]
  const phrases = terms('quotedphrasesnotfound')
  const ignored = terms('phrasesignored').filter(term => !phrases.some(phrase => termKey(phrase) === termKey(term)))
  const hints = []
  if (phrases.length) hints.push({
    kind: 'phrase', title: '检索词优化建议',
    description: '以下短语未被按完整词组识别，建议核对表达方式，调整后可重新检索。', terms: phrases,
  })
  if (ignored.length) hints.push({
    kind: 'ignored', title: '建议检查部分词条',
    description: '以下词条未参与本次检索，可检查拼写或调整表达后再试。', terms: ignored,
  })
  const otherMessages = Object.entries(warnings).flatMap(([key, value]) =>
    ['quotedphrasesnotfound', 'phrasesignored'].includes(key) ? [] : messages(value))
    // Zero hits already appear in the search summary; avoid duplicate guidance.
    .filter(message => !/^no items found\.?$/i.test(message))
  if (otherMessages.length) hints.push({
    kind: 'general', title: '检索条件检查提示',
    description: '部分检索条件需要再确认，建议检查词条及组合方式后重新检索。', terms: [],
  })
  return hints
}
