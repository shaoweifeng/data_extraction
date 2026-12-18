<template>
  <component :is="inline ? 'section' : 'dialog'" ref="dialog" :class="[inline ? 'service-contact-card' : 'service-contact-dialog', { 'email-only': emailOnly }]" :aria-labelledby="titleId" @cancel.prevent="close" @click.self="!inline && close()">
    <div class="contact-heading"><span class="contact-icon"><i class="fas fa-comments" /></span><div><h2 :id="titleId">{{ inline ? '联系我们' : '我有疑问' }}</h2><p v-if="!emailOnly">使用咨询、套餐选择或订单问题，都可以联系 {{ contact.display_name || 'MetaFlow 服务助手' }}。</p></div><button v-if="!inline" class="contact-close" type="button" aria-label="关闭联系窗口" @click="close"><i class="fas fa-times" /></button></div>
    <p v-if="loading" class="contact-empty" role="status">正在加载联系方式…</p>
    <div v-else-if="failed" class="contact-empty">联系方式加载失败，请稍后重试。<button type="button" @click="load">重试</button></div>
    <p v-else-if="contact.enabled === false || !hasMethods" class="contact-empty">暂无公开联系方式，请通过工作台反馈入口提交问题。</p>
    <div v-else class="contact-content">
      <div class="contact-layout" :class="{ 'without-qr': emailOnly || !contact.qr_available }">
        <div v-if="!emailOnly && contact.qr_available" class="contact-qr">
          <p v-if="qrFailed">二维码暂时无法加载，可通过微信号或邮箱联系。</p>
          <button v-else type="button" class="contact-qr-trigger" aria-label="点击放大微信二维码" @click="qrDialog.showModal()"><img :src="contact.qr_url" alt="服务联系微信二维码" @error="qrFailed = true"></button>
          <small>微信扫一扫 · 点击放大</small>
        </div>
        <div class="contact-methods">
          <div v-if="!emailOnly && contact.wechat_id" class="contact-method"><span class="contact-method-label"><i class="fab fa-weixin" />微信号</span><strong>{{ contact.wechat_id }}</strong><button type="button" @click="copy(contact.wechat_id, 'wechat')">{{ copied === 'wechat' ? '已复制' : '复制' }}</button></div>
          <div v-if="contact.contact_email" class="contact-method"><span class="contact-method-label"><i class="fas fa-envelope" />联系邮箱</span><strong>{{ contact.contact_email }}</strong><button type="button" @click="copy(contact.contact_email, 'email')">{{ copied === 'email' ? '已复制' : '复制' }}</button></div>
          <div v-if="!emailOnly && contact.service_hours" class="contact-method"><span class="contact-method-label"><i class="fas fa-clock" />服务时间</span><strong>{{ contact.service_hours }}</strong></div>
        </div>
      </div>
      <p v-if="copyFailed" class="contact-copy-status" role="status">复制失败，请手动选择联系方式复制。</p>
      <p v-if="!emailOnly && contact.security_notice" class="contact-security"><i class="fas fa-shield-halved" />{{ contact.security_notice }}</p>
    </div>
  </component>
  <dialog v-if="!emailOnly" ref="qrDialog" class="contact-qr-dialog" aria-label="微信二维码放大预览" @click.self="qrDialog.close()">
    <button class="contact-close" type="button" aria-label="关闭二维码预览" @click="qrDialog.close()"><i class="fas fa-times" /></button>
    <img v-if="contact.enabled !== false && contact.qr_available" :src="contact.qr_url" alt="放大的服务联系微信二维码">
    <p>使用微信扫一扫添加 {{ contact.display_name || 'MetaFlow 服务助手' }}</p>
  </dialog>
</template>
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { fetchServiceContact } from '@/features/billing/api'
const props = defineProps({ inline: Boolean, emailOnly: Boolean, contact: { type: Object, default: null } })
const emit = defineEmits(['close'])
const titleId = useId()
const loaded = ref(null)
const contact = computed(() => props.contact || loaded.value || {})
const hasMethods = computed(() => Boolean(contact.value.contact_email || (!props.emailOnly && (contact.value.qr_available || contact.value.wechat_id))))
const loading = ref(!props.contact)
const failed = ref(false)
const qrFailed = ref(false)
const copied = ref('')
const copyFailed = ref(false)
const dialog = ref(null)
const qrDialog = ref(null)
let copyTimer
function close() { if (!props.inline) { dialog.value?.close(); emit('close') } }
async function load() {
  loading.value = true
  failed.value = false
  try { loaded.value = (await fetchServiceContact()).data }
  catch { failed.value = true }
  finally { loading.value = false }
}
async function copy(value, key) {
  copyFailed.value = false
  try {
    if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(value)
    else {
      const input = document.createElement('textarea')
      input.value = value
      input.style.cssText = 'position:fixed;opacity:0'
      document.body.appendChild(input)
      try { input.select(); if (!document.execCommand('copy')) throw new Error('copy_failed') }
      finally { input.remove() }
    }
    copied.value = key
    clearTimeout(copyTimer)
    copyTimer = setTimeout(() => { copied.value = '' }, 1800)
  } catch { copyFailed.value = true }
}
onMounted(() => { if (!props.contact) load(); if (!props.inline) dialog.value.showModal() })
onBeforeUnmount(() => clearTimeout(copyTimer))
</script>
<style scoped>
.service-contact-card,.service-contact-dialog { color:#334155;background:#fff;border:1px solid #e2e8f0;border-radius:18px;padding:28px;box-sizing:border-box; }
.service-contact-dialog { width:min(650px,calc(100vw - 32px));max-height:calc(100dvh - 48px);margin:auto;box-shadow:0 24px 70px #0f172a33; }
.service-contact-dialog::backdrop,.contact-qr-dialog::backdrop { background:#0f172a80;backdrop-filter:blur(4px); }
:is(.service-contact-card,.service-contact-dialog) .contact-heading { display:flex;align-items:center;gap:14px;margin-bottom:24px; }
:is(.service-contact-card,.service-contact-dialog) .contact-heading>div { flex:1;min-width:0; }
:is(.service-contact-card,.service-contact-dialog) .contact-heading h2 { margin:0;color:#1e293b;font-size:1.2rem;font-weight:750; }
:is(.service-contact-card,.service-contact-dialog) .contact-heading p { margin:6px 0 0;font-size:.8rem;color:#64748b;line-height:1.7; }
.contact-icon { display:grid;place-items:center;width:44px;height:44px;flex:none;border-radius:12px;color:#6366f1;background:#eef2ff; }
.contact-close { display:grid;place-items:center;width:32px;height:32px;flex:none;border:0;border-radius:8px;background:#f1f5f9;color:#64748b;cursor:pointer; }
:is(.service-contact-card,.service-contact-dialog) .contact-layout { display:grid;grid-template-columns:160px minmax(0,1fr);gap:24px;align-items:center; }
:is(.service-contact-card,.service-contact-dialog) .contact-layout.without-qr { grid-template-columns:1fr; }
.contact-qr { padding:10px;background:#f8fafc;border:1px solid #eef2f7;border-radius:12px;text-align:center; }
.contact-qr-trigger { width:100%;padding:0;border:0;background:#fff;cursor:zoom-in; }
.contact-qr img { display:block;width:100%;height:150px;object-fit:contain; }
.contact-qr small { display:block;margin-top:8px;font-size:.65rem;color:#94a3b8; }
.contact-qr p { font-size:.75rem;color:#64748b; }
.contact-methods { display:grid;gap:10px;min-width:0; }
.contact-method { display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px 12px;padding:12px 14px;border:1px solid #e9edf5;border-radius:10px;background:#fafbff; }
.contact-method-label { grid-column:1;font-size:.7rem;color:#94a3b8; }
.contact-method-label i { margin-right:6px; }
.contact-method strong { grid-column:1;font-size:.83rem;font-weight:600;overflow-wrap:anywhere; }
.contact-method button,.contact-empty button { grid-column:2;grid-row:1/3;align-self:center;padding:5px 9px;border:0;border-radius:6px;color:#6366f1;background:#eef2ff;font-size:.72rem;cursor:pointer; }
.contact-security { display:flex;gap:7px;margin:18px 0 0;color:#94a3b8;font-size:.7rem;line-height:1.6; }
.contact-security i { margin-top:3px; }
.contact-empty { padding:20px 0;color:#94a3b8;font-size:.8rem;line-height:1.7; }
.contact-empty button { margin-left:10px; }
.contact-copy-status { color:#b45309;font-size:.75rem; }
.contact-qr-dialog { position:relative;width:min(540px,calc(100vw - 32px));max-height:calc(100dvh - 32px);padding:24px;border:0;border-radius:18px;margin:auto;box-sizing:border-box; }
.contact-qr-dialog .contact-close { margin:0 0 8px auto; }
.contact-qr-dialog img { display:block;width:100%;max-height:65dvh;object-fit:contain; }
.contact-qr-dialog p { text-align:center;color:#64748b;font-size:.8rem; }
@media(max-width:560px) { .service-contact-card,.service-contact-dialog { padding:20px; } :is(.service-contact-card,.service-contact-dialog) .contact-layout { grid-template-columns:1fr;gap:16px; } .contact-qr { width:170px;margin:auto; } }
.service-contact-card.email-only { display:grid;grid-template-columns:1fr minmax(260px, 1fr);gap:24px;align-items:center; }
.service-contact-card.email-only .contact-heading { margin-bottom:0; }
@media(max-width:560px) { .service-contact-card.email-only { grid-template-columns:1fr;gap:16px; } }
</style>
