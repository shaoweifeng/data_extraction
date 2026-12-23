export function normalizeDateRange(value = {}) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(key => !['from','to'].includes(key))) throw Error('发表日期范围格式无效。')
  const dates = {}
  for (const key of ['from', 'to']) {
    const raw = value[key] === undefined ? '' : value[key]
    if (typeof raw !== 'string') throw Error('发表日期须为 YYYY-MM-DD 格式。')
    if (!raw) continue
    const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw)
    const parsed = parts && new Date(Date.UTC(+parts[1], +parts[2] - 1, +parts[3]))
    if (!parts || +parts[1] < 1000 || +parts[1] > 3000 || parsed.toISOString().slice(0, 10) !== raw) throw Error('请填写有效发表日期（1000–3000 年）。')
    dates[key] = raw
  }
  if ((dates.from || '') > (dates.to || '9999-12-31')) throw Error('开始日期不能晚于结束日期。')
  return dates
}
export function applyDateRange(query, value) {
  const dates = normalizeDateRange(value)
  if (!query.trim() || !Object.keys(dates).length) return query.trim()
  const start = (dates.from || '1000-01-01').replaceAll('-', '/')
  const end = (dates.to || '3000-12-31').replaceAll('-', '/')
  const result = `(${query.trim()}) AND ("${start}"[dp] : "${end}"[dp])`
  if (result.length > 5000) throw Error('添加日期后的检索式超过5000字符。')
  return result
}
export function dateRangeLabel(value) {
  if (!value?.from && !value?.to) return '不限发表日期'
  return `${value.from || '不限开始'} 至 ${value.to || '不限结束'}`
}
export function recentYears(years, today = new Date()) {
  const year = today.getFullYear() - years, month = today.getMonth()
  const day = Math.min(today.getDate(), new Date(year, month + 1, 0).getDate())
  const iso = (y,m,d) => `${y}-${String(m+1).padStart(2,'0')}-${String(d).padStart(2,'0')}`
  return { from: iso(year,month,day), to: iso(today.getFullYear(),month,today.getDate()) }
}
