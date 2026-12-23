<template>
  <div class="suggestions-grid">
    <div v-for="category in categories" :key="category.key" class="suggestion-row">
      <strong>{{ category.label }}</strong>
      <div class="suggestion-items">
        <span v-if="!row[category.key].length" class="suggestion-status">{{ category.empty }}</span>
        <div v-for="term in row[category.key]" :key="term.text" class="suggestion-chip" :data-status="term.verification">
          <label>
            <input v-model="term.selected" type="checkbox" :disabled="!term.selectable" />
            {{ term.text }} <small v-if="term.annotation_zh" class="suggestion-status">{{ term.annotation_zh }}</small>
            <small v-if="term.status" class="suggestion-status">{{ term.status }}</small>
          </label>
          <a v-if="term.mesh_uri" :href="term.mesh_uri" target="_blank" rel="noopener noreferrer">官方记录</a>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
defineProps({ row: { type: Object, required: true } })
const categories = [
  { key: 'mesh', label: 'MeSH 词', empty: '暂无 MeSH 候选' },
  { key: 'free', label: '自由词', empty: '暂无自由词建议' },
]
</script>

<style scoped>
.suggestion-row { display: grid; grid-template-columns: 65px minmax(0, 1fr); gap: 10px; margin-top: 8px; }
.suggestion-items { display: flex; flex-wrap: wrap; gap: 6px; }
.suggestion-items, .suggestion-chip, .suggestion-chip label { min-width:0; max-width:100%; }
.suggestion-chip label { white-space:normal; overflow-wrap:anywhere; }
.suggestion-chip input { flex-shrink:0; }
.suggestion-chip { display: inline-flex; flex-wrap: wrap; gap: 6px; align-items: center; border: 1px solid #e2e6f1; border-radius: 6px; padding: 3px 6px; overflow-wrap: anywhere; }
.suggestion-chip[data-status="matched"] { background: #eff8f3; border-color: #d2ebdd; color: #285f48; }
.suggestion-chip[data-status="unmatched"], .suggestion-chip[data-status="unavailable"] { background: #f8f8fc; }
.suggestion-status, a { font-size: 12px; }
</style>
