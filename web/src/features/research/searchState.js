import { applyDateRange } from './dateRange'
export const active = status => ['pending', 'running'].includes(status)
export const retryable = run => ['partial', 'failed', 'cancelled', 'expired'].includes(run.status)
export const statusLabel = value => ({ pending: '排队中', running: '运行中', completed: '已完成', partial: '部分结果', failed: '失败', cancelled: '已停止', expired: '已过期' }[value] || value)
export const isPreview = run => run?.provenance?.purpose === 'preview'
export function progressTarget(run) {
  const cap = run.limits_snapshot?.max_records || run.total
  return Math.min(run.total, run.limit || cap)
}
export function matchesPreview(run, form) {
  try { return !!run && isPreview(run) && run.source === form.source && run.query === applyDateRange(form.query, form.date_range) && run.limit === form.limit } catch { return false }
}
export function readSession(key, fallback) {
  try { return JSON.parse(sessionStorage.getItem(key)) || fallback } catch { return fallback }
}
export function writeSession(key, value) {
  try { sessionStorage.setItem(key, JSON.stringify(value)) } catch { /* Private mode may disable storage. */ }
}
