<template>
  <article v-for="record in records.items" :key="record.id" class="record">
    <h3>{{ record.title }}</h3>
    <p>{{ record.authors.join(', ') }} · {{ record.year }} · {{ record.journal }}</p>
    <p>{{ record.doi ? `DOI: ${record.doi}` : record.pmid ? `PMID: ${record.pmid}` : record.identifier }}</p>
    <details><summary>摘要</summary><p>{{ record.abstract || '未提供摘要' }}</p></details>
  </article>
  <div v-if="records.pages > 1" class="pager">
    <button :disabled="busy || page <= 1" @click="emit('page', page - 1)">上一页</button>
    <span>{{ page }} / {{ records.pages }}</span>
    <button :disabled="busy || page >= records.pages" @click="emit('page', page + 1)">下一页</button>
  </div>
</template>

<script setup>
defineProps({ records: { type: Object, required: true }, page: { type: Number, required: true }, busy: Boolean })
const emit = defineEmits(['page'])
</script>

<style scoped>
.record { padding: 14px 0; border-bottom: 1px solid #e2e8f0; }
h3 { font-size: 1rem; font-weight: 650; }
p { margin: 6px 0; overflow-wrap: anywhere; }
details p { white-space: pre-wrap; }
.pager { display: flex; justify-content: center; align-items: center; gap: 10px; margin-top: 12px; }
button { border: 1px solid #cbd5e1; border-radius: 7px; padding: 7px 12px; }
button:disabled { opacity: .5; }
</style>
