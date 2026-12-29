import http from '@/shared/api/http'

export const fetchBalance = () => http.get('/billing/balance/')

export const estimateUsage = (refCount, modelIds, feature = 'ai_screen', options = {}) =>
  http.get('/billing/estimate/', {
    params: {
      ref_count: refCount,
      model_ids: Array.isArray(modelIds) ? modelIds.join(',') : modelIds,
      feature,
      ...options,
    },
  })

export const redeemCode = (code) => http.post('/billing/redeem/', { code })

export const fetchTransactions = (params = {}) => http.get('/billing/transactions/', { params })

export const fetchPlans = () => http.get('/billing/plans/')

export const fetchCreditBatches = (params = {}) => http.get('/billing/batches/', { params })

export const fetchServiceContact = () => http.get('/billing/service-contact/')

export const paymentOrders = () => http.get('/payments/orders/')
export const createPaymentOrder = (payload, key) => http.post('/payments/orders/', payload, { headers: { 'Idempotency-Key': key } })
export const checkPaymentOrder = number => http.post(`/payments/orders/${encodeURIComponent(number)}/check/`)
