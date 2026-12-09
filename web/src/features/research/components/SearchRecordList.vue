<template>
  <p v-if="!records.items?.length" class="empty">{{ records.total ? '本页暂无题录，请返回上一页。' : '暂无已保存题录。' }}</p>
  <article v-for="record in records.items" :key="record.id" class="record">
    <div class="record-heading"><span class="record-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M7 3h7l4 4v14H7zM14 3v5h4M10 12h5m-5 4h5" /></svg></span><h3 :title="record.title">{{ record.title || '来源未提供题名' }}</h3></div>
    <p v-if="citation(record)" class="citation" :title="citation(record)">{{ citation(record) }}</p>
    <p class="identifier">{{ record.doi ? `DOI: ${record.doi}` : record.pmid ? `PMID: ${record.pmid}` : record.identifier }}</p>
    <details><summary>查看摘要</summary><p class="abstract">{{ record.abstract || '来源未提供摘要' }}</p></details>
  </article>
  <div v-if="records.pages > 1" class="pager">
    <button :disabled="busy || page <= 1" @click="emit('page', page - 1)">上一页</button>
    <span>第 {{ page }} / {{ records.pages }} 页 · 共 {{ records.total.toLocaleString('zh-CN') }} 条</span>
    <button :disabled="busy || page >= records.pages" @click="emit('page', page + 1)">下一页</button>
  </div>
</template>
<script setup>
defineProps({ records: { type: Object, required: true }, page: { type: Number, required: true }, busy: Boolean })
const emit = defineEmits(['page'])
const citation = record => [Array.isArray(record.authors) ? record.authors.join(', ') : '', record.year, record.journal].filter(Boolean).join(' · ')
</script>
<style scoped>
.record-heading { display: flex; align-items: flex-start; gap: 9px; }
.record-icon { display: grid; place-items: center; flex-shrink: 0; width: 26px; height: 26px; color: #818cf8; background: #eef2ff; border-radius: 6px; }
.record-icon svg { width: 18px; height: 18px; }
.record-heading h3 { flex: 1; min-width: 0; line-height: 1.7; }
.record > p, .record > details { margin-left: 35px; }
.record > details[open] { padding: 10px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; }
.record{padding:14px 0;border-bottom:1px solid #e2e8f0;min-width:0}h3{font-size:.9rem;font-weight:650;margin:0;color:#334155;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}p{margin:7px 0;overflow-wrap:anywhere;line-height:1.7;font-size:.8rem}.citation{color:#64748b;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.identifier{color:#64748b;font-size:.75rem}.abstract{white-space:pre-wrap;max-height:320px;overflow:auto}.empty{text-align:center;color:#94a3b8;padding:20px}summary{color:#6366f1;cursor:pointer;font-size:.75rem}.pager{display:flex;justify-content:center;align-items:center;flex-wrap:wrap;gap:10px;margin-top:12px;font-size:.8rem}button{border:1px solid #dce1ee;border-radius:8px;background:white;color:#475569;padding:7px 12px;cursor:pointer}button:disabled{opacity:.5;cursor:default}
</style>
