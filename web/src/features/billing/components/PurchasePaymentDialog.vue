<template>
  <div class="purchase-backdrop" @click.self="$emit('close')">
    <section class="purchase-dialog" role="dialog" aria-modal="true" aria-labelledby="purchase-title">
      <button ref="closeButton" class="close" aria-label="关闭购买窗口" @click="$emit('close')">×</button>
      <p class="eyebrow">支付宝安全收银台</p>
      <h2 id="purchase-title">{{ order?.product?.name || item.name }}</h2>
      <div class="summary">
        <span>支付金额</span><strong>¥{{ order?.amount || previewPrice }}</strong>
        <p v-if="!order">创建订单后以服务器确认的金额为准。</p>
        <p v-if="!order">{{ item.kind === 'CONCURRENCY' ? `提升至 ${item.target_slots} 并发` : `${Number(item.kind ? item.credits : item.included_credits).toLocaleString('zh-CN')} 积分` }} · {{ item.valid_months || 1 }} 个月</p>
        <p>购买账号：{{ account }}</p>
        <p v-if="order">订单号：{{ order.number }}</p>
        <p v-if="order">{{ order.product.months }} 个月 · {{ order.product.kind === 'plan' ? '个人套餐' : '加购商品' }}</p>
      </div>
      <p v-if="!order" class="hint">确认商品和账号后创建订单，进入支付宝收银台扫码付款。付款确认后自动发放权益，无需兑换码。套餐续订或变更沿用当前生效与排期规则，不会自动扣费续订。</p>
      <p v-else class="status" role="status">{{ statusText }}</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button v-if="!order" class="primary" :disabled="busy" @click="create">{{ busy ? '正在创建订单…' : '确认订单' }}</button>
        <template v-else-if="order.status === 'pending'">
          <a v-if="order.payment_url" class="primary" :href="order.payment_url" target="_blank" rel="noopener noreferrer">前往支付宝支付</a>
          <button :disabled="busy" @click="check(false)">{{ busy ? '正在确认…' : '我已支付，查询结果' }}</button>
        </template>
        <button v-if="order?.status === 'fulfilled'" class="primary" @click="$emit('close')">完成</button>
        <button v-if="order?.status === 'paid'" :disabled="busy" @click="check(false)">重试到账查询</button>
        <button v-if="order?.status === 'closed'" @click="$emit('close')">返回商城</button>
        <button class="secondary" @click="$emit('contact')">联系客服</button>
      </div>
      <p class="hint">请在支付宝收银台核对收款方和金额。付款结果以服务器验签通知或查单为准；关闭窗口不影响后台到账。退款及发票请联系客服。</p>
    </section>
  </div>
</template>
<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import * as api from '../api'
const props = defineProps({ item: { type: Object, required: true }, account: { type: String, required: true }, initialOrder: { type: Object, default: null } })
const emit = defineEmits(['close', 'contact', 'paid'])
const order = ref(props.initialOrder)
const busy = ref(false)
const error = ref('')
const closeButton = ref(null)
let previousFocus, timer, disposed = false, notified = false
const key = windowSafeKey()
function windowSafeKey() { return typeof window === 'undefined' ? 'server-render-only' : window.crypto.randomUUID?.() || Array.from(window.crypto.getRandomValues(new Uint32Array(8)), value => value.toString(16).padStart(8, '0')).join('') }
const previewPrice = computed(() => Number(props.item.kind ? props.item.reference_price_cny : Number(props.item.monthly_price_cny) * (props.item.valid_months || 1)).toLocaleString('zh-CN', { maximumFractionDigits: 2 }))
const statusText = computed(() => ({ pending: order.value?.payment_url ? '等待付款，支付完成后系统会自动确认。' : '订单已到付款截止时间，正在确认交易，请勿重复付款。', paid: order.value?.message || '已确认付款，权益发放处理中，请勿重复付款。', fulfilled: '付款成功，权益已到账。套餐如有排期，可在商城查看生效时间。', closed: '订单已关闭，请返回商城重新选择商品。' })[order.value?.status] || '')
function schedule() { clearTimeout(timer); if (!disposed && order.value && ['pending','paid'].includes(order.value.status)) timer = setTimeout(() => check(true), 6000) }
async function create() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try {
    const result = await api.createPaymentOrder({ kind: props.item.kind ? 'addon' : 'plan', version_id: props.item.id }, key)
    if (disposed) return
    order.value = result.data; schedule()
  } catch (exc) { if (!disposed) error.value = exc.response?.data?.error || '创建订单失败，请稍后重试。' }
  finally { busy.value = false }
}
async function check(automatic = false) {
  if (busy.value || !order.value || disposed) return
  busy.value = true
  try {
    const result = await api.checkPaymentOrder(order.value.number)
    if (disposed) return
    order.value = result.data; error.value = ''
    if (order.value.status === 'fulfilled' && !notified) { notified = true; emit('paid') }
  } catch (exc) { if (!disposed && !automatic) error.value = exc.response?.data?.error || '暂时无法确认支付结果，请勿重复付款，稍后重试。' }
  finally { busy.value = false; schedule() }
}
function onKey(event) {
  if (event.key === 'Escape') { event.stopImmediatePropagation(); emit('close') }
  if (event.key !== 'Tab') return
  const controls = [...(closeButton.value?.closest('section')?.querySelectorAll('button:not(:disabled),a[href]') || [])].filter(el => el.offsetParent !== null)
  const first = controls[0], last = controls[controls.length-1]
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
}
onMounted(() => { previousFocus = document.activeElement; closeButton.value?.focus(); window.addEventListener('keydown',onKey,true); if (order.value) void check() })
onBeforeUnmount(() => { disposed = true; clearTimeout(timer); window.removeEventListener('keydown',onKey,true); previousFocus?.focus?.() })
</script>
<style scoped>
.purchase-backdrop{position:fixed;inset:0;z-index:1250;padding:20px;display:grid;place-items:center;background:#0f172a99;backdrop-filter:blur(4px)}.purchase-dialog{position:relative;width:min(560px,100%);max-height:calc(100dvh - 40px);overflow:auto;background:#fff;border-radius:20px;padding:28px;color:#334155;box-shadow:0 24px 70px #0f172a40}.close{position:absolute;top:12px;right:14px;border:0;background:#f1f5f9;border-radius:9px;width:34px;height:34px;cursor:pointer;font-size:24px;color:#64748b}.eyebrow{color:#6366f1;font-size:12px;margin:0;font-weight:700}h2{margin:9px 34px 18px 0;font-size:23px}.summary{background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:18px}.summary span{font-size:13px;color:#64748b;margin-right:14px}.summary strong{font-size:30px;color:#4f46e5}.summary p{font-size:12px;margin:8px 0 0;overflow-wrap:anywhere}.hint{color:#64748b;font-size:12px;line-height:1.8;margin:16px 0}.status{margin:16px 0;background:#eef2ff;color:#4338ca;border-radius:10px;padding:13px;font-size:13px;line-height:1.7}.error{color:#b91c1c;font-size:13px}.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:18px}.actions button,.actions a{padding:11px 15px;border:1px solid #c7d2fe;border-radius:9px;color:#4f46e5;background:white;font-size:13px;font-weight:600;cursor:pointer;text-decoration:none;text-align:center}.actions .primary{background:#4f46e5;color:#fff}.actions :disabled{opacity:.5;cursor:wait}
</style>
