/** Read DRF validation/permission responses without exposing HTML gateway errors. */
export function projectErrorMessage(error, fallback = '操作失败，请稍后重试。') {
  const status = error.response?.status
  if (status >= 500) return `服务器暂时无法完成请求（HTTP ${status}），请联系管理员查看对应时间的服务日志。`
  const data = error.response?.data
  const message = value => typeof value === 'string' ? value : Array.isArray(value) ? value.filter(v => typeof v === 'string').join('；') : ''
  if (data && typeof data === 'object') {
    const general = message(data.error) || message(data.detail) || message(data.non_field_errors)
    if (general) return general
    for (const [field, label] of [['name', '项目名称'], ['description', '项目描述']]) {
      if (message(data[field])) return `${label}：${message(data[field])}`
    }
  }
  if (['ECONNABORTED', 'ETIMEDOUT'].includes(error.code)) return '请求超时，结果尚未确认，请刷新项目列表核对后再试。'
  if (!error.response) return '网络连接中断，结果尚未确认，请检查网络并刷新项目列表核对。'
  if (status === 403) return '当前请求被拒绝，请检查账号权限或登录状态。'
  return fallback
}
