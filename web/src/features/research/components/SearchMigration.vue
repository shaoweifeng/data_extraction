<template>
  <section class="migration step-wrap">
    <div class="migration-header step-head">
      <div class="migration-heading"><div class="step-head-icon search-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 7h15m-4-4 4 4-4 4M20 17H5m4-4-4 4 4 4" /></svg></div><div><h2 class="step-title">检索式迁移</h2><p class="step-subtitle">复用当前策略，生成其他数据库的检索草案</p></div></div>
      <div class="migration-tools"><SearchModelSelect v-if="assistance" :ai="assistance" /><button @click="emit('edit')">返回设计检索式</button></div>
    </div>
    <div v-if="!draft" class="migration-empty" role="status"><strong>尚未准备好检索策略</strong><p>请先在设计页确认概念组，再生成各数据库的检索式。</p><button class="primary" @click="emit('edit')">前往设计检索式</button></div>
    <div>
      <div v-if="draft" class="translation-toolbar">
        <p class="guidance">中文库需翻译检索词；字段、主题词和研究类型请在目标数据库核对。</p>
        <button v-if="draft" :disabled="translating || !assistance?.ready.value || !!assistance?.pending.value || assistance?.busy.value" @click="generateChinese">{{ translating ? '正在翻译检索词…' : '生成中文库检索式' }}</button>
      </div>
      <p v-if="translationError" role="alert">{{ translationError }}</p>
      <p v-if="draft?.study_types?.some(type => draft.custom_study_types?.[type])" class="guidance">自定义研究类型按检索词生成迁移草案；PubMed 的 MeSH、文献类型字段需在目标数据库重新核对。</p>
      <p v-if="draft?.date_range?.from || draft?.date_range?.to" class="date-migration-note" role="note">发表日期：{{ draft.date_range.from || '不限开始' }} 至 {{ draft.date_range.to || '不限结束' }}。以下迁移草案未包含日期语法，请在目标数据库设置相同的发表日期范围。</p>
      <div v-if="draft" class="migration-grid">
        <article v-for="item in results" :key="item.key" :class="{ 'entry-only': !item.query && !item.error }">
          <div class="migration-header">
            <h3><span class="database-mark" aria-hidden="true">{{ item.label.slice(0, 1).toUpperCase() }}</span>{{ item.label }}</h3>
            <div v-if="item.query" class="copy-control">
              <button @click="copy(item)">复制检索式</button>
              <span v-if="copiedKey === item.key" class="copy-toast" role="status">已复制</span>
            </div>
          </div>
          <div class="links">
            <a :href="item.searchUrl" target="_blank" rel="noopener noreferrer">打开{{ item.label }}检索入口 ↗</a>
            <a v-if="item.help !== item.searchUrl" :href="item.help" target="_blank" rel="noopener noreferrer">检索说明</a>
          </div>
          <pre v-if="item.query" :id="`migration-query-${item.key}`" tabindex="0">{{ item.query }}</pre>
          <p v-else-if="item.error" role="alert">{{ item.error }}</p>
          <p v-if="copyErrorKey === item.key" role="status">浏览器禁止自动复制，已选中检索式。请按 ⌘C 或 Ctrl+C。</p>
        </article>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue'
import { dateFields, migrationTargets, translateQuery } from '../strategy'
import SearchModelSelect from './SearchModelSelect.vue'

const assistance = inject('researchAssistance', null)
let disposed = false
onBeforeUnmount(() => { disposed = true })
const props = defineProps({ draft: { type: Object, default: null }, projectId: Number })
const translatedGroups = new Map()
const translations = ref(null), translating = ref(false), translationError = ref('')
watch(() => props.draft, () => { translations.value = null; translationError.value = '' })
async function generateChinese() {
  if (translating.value || !props.draft) return
  const draft = props.draft
  translating.value = true
  translationError.value = ''
  try {
    const result = {}
    for (const [index, group] of draft.groups.entries()) {
      if (!group.enabled) continue
      const terms = [...new Set(group.terms.filter(term => !dateFields.has(group.free_field || term.field) || term.field === 'Mesh')
        .map(term => term.text.trim()).filter(text => !/[\u3400-\u9fff]/.test(text)))]
      if (!terms.length) continue
      const cacheKey = JSON.stringify([group.definition, terms, assistance?.modelId.value])
      if (translatedGroups.has(cacheKey)) { result[group.group_id || `G${index + 1}`] = translatedGroups.get(cacheKey); continue }
      if (disposed || draft !== props.draft) return
      if (!assistance) throw Error('AI 设置尚未就绪。')
      const response = await assistance.call('strategies/translate-terms/', {
        project_id: props.projectId, definition: group.definition || '', terms,
      })
      translatedGroups.set(cacheKey, response.translations)
      result[group.group_id || `G${index + 1}`] = response.translations
    }
    if (!disposed && draft === props.draft) translations.value = result
  } catch (cause) {
    if (!disposed && draft === props.draft) translationError.value = cause.response?.data?.error || '中文检索词翻译失败，请重试。'
  } finally {
    translating.value = false
  }
}
const emit = defineEmits(['edit', 'copied'])
const copiedKey = ref(''), copyErrorKey = ref('')
let copyTimer
function copied(key) {
  if (disposed) return
  clearTimeout(copyTimer)
  copiedKey.value = key
  emit('copied')
  copyTimer = setTimeout(() => { copiedKey.value = '' }, 1200)
}
onBeforeUnmount(() => clearTimeout(copyTimer))
const results = computed(() => props.draft ? migrationTargets.map(item => {
  if (item.chinese && !translations.value) return item
  try {
    return { ...item, query: translateQuery(props.draft, item.key, translations.value || {}) }
  } catch (cause) {
    return { ...item, error: cause.message }
  }
}) : migrationTargets)
function copyWithSelection(text) {
  const input = document.createElement('textarea')
  input.value = text
  input.readOnly = true
  input.style.cssText = 'position:fixed;left:0;top:0;opacity:0;pointer-events:none'
  const trigger = document.activeElement
  document.body.appendChild(input)
  try {
    input.select()
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    input.remove()
    trigger?.focus()
  }
}
async function copy(item) {
  clearTimeout(copyTimer)
  copiedKey.value = ''
  copyErrorKey.value = ''
  try {
    await navigator.clipboard.writeText(item.query)
    copied(item.key)
    return
  } catch {
    if (copyWithSelection(item.query)) {
      copied(item.key)
      return
    }
  }
  if (disposed) return
  const query = document.getElementById(`migration-query-${item.key}`)
  query.focus()
  const range = document.createRange()
  range.selectNodeContents(query)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
  copyErrorKey.value = item.key
}
</script>

<style scoped>
.copy-control { position:relative; flex-shrink:0; }
.copy-toast { position:absolute; right:0; top:calc(100% + 6px); z-index:10; padding:5px 10px; background:#1e293b; color:#fff; border-radius:6px; font-size:.75rem; white-space:nowrap; pointer-events:none; box-shadow:0 2px 8px #0f172a20; }
.date-migration-note { padding:10px 12px; margin:12px 0; background:#fffbeb; color:#92400e; border:1px solid #fde68a; border-radius:8px; font-size:.8rem; }
.migration-tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }

.migration { padding: 22px; background: white; border: 1px solid #e2e8f0; border-radius: 12px; }
.migration-header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
h2, h3 { font-weight: 700; }
.migration-header p, .guidance { color: #64748b; font-size: .875rem; }
.guidance { margin: 14px 0; }
.migration-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
article { min-width: 0; border: 1px solid #e2e8f0; padding: 14px; border-radius: 9px; }
.links { display: flex; flex-wrap: wrap; gap: 12px; }
a { color: #5746bb; font-size: .8rem; }
pre { background: #f8f9fc; padding: 10px; margin-top: 8px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 250px; overflow: auto; font-size: .8rem; }
button { border: 1px solid #dfe3ee; border-radius: 8px; padding: 6px 10px; font-size: .85rem; }
@media (max-width: 700px) { .migration-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
