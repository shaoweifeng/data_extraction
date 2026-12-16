export function selectAddonProducts(products, tab, current = {}) {
  if (tab === 'storage') return products.filter(item => item.kind === 'STORAGE')
  const rows = products.filter(item => tab === 'concurrency'
    ? item.kind === 'CONCURRENCY'
    : item.kind === 'CREDIT' || item.kind === 'TRIAL')
  if (tab === 'credits') {
    const subscribed = !['FREE', 'ADMIN', undefined].includes(current.plan_code)
    return [...rows].sort((a, b) => Number(a.kind === (subscribed ? 'TRIAL' : 'CREDIT')) - Number(b.kind === (subscribed ? 'TRIAL' : 'CREDIT')))
  }
  return rows
}

export function addonBenefit(item) {
  if (item.kind === 'STORAGE') return '+' + item.storage_gb + ' GB 存储空间'
  if (item.kind === 'CONCURRENCY') return '提升至 ' + item.target_slots + ' 并发'
  return Number(item.credits ?? item.included_credits).toLocaleString('zh-CN') + ' 积分'
}

export function addonConsultationDetails(item) {
  if (!item?.kind) return ''
  if (item.kind === 'plan') return `\n套餐周期：${item.months} 个月`
  const benefit = addonBenefit(item)
  return `\n商品权益：${benefit}\n有效期：兑换后 ${item.valid_months} 个自然月`
}
