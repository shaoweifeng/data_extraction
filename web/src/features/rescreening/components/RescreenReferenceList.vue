<template>
  <section class="reference-list" :class="'reference-list--' + variant">
    <form
      class="list-tools"
      :class="{ 'ai-list-tools': variant === 'ai' }"
      @submit.prevent="search"
    >
      <div class="search-box">
        <i v-if="variant !== 'ai'" class="fas fa-search"></i><input
          v-model="query"
          type="search"
          maxlength="200"
          placeholder="搜索文献标题或 DOI"
          aria-label="搜索复筛文献"
        />
      </div>
      <select
        v-if="variant !== 'ai'"
        v-model="status"
        aria-label="筛选文献状态"
        @change="search"
      >
        <option value="">全部文献</option>
        <option value="ready">全文可用于 AI</option>
        <option value="missing">未绑定全文</option>
        <option value="unreviewed">待审核 / 待定</option>
        <option value="reconfirm">需要重新确认</option>
        <option value="included">已纳入</option>
        <option value="excluded">已排除</option>
        <option value="not_retrieved">全文未获取</option>
      </select>
      <template v-if="variant === 'ai'">
        <button
          type="submit"
          class="ai-tool-btn"
          :disabled="ws.state.working"
          aria-label="搜索"
          title="搜索"
        >
          <i class="fas fa-search" aria-hidden="true"></i>
        </button>
        <button
          v-if="selectable"
          type="button"
          class="ai-page-selection"
          :disabled="ws.state.working || (!canSelectPage && !canDeselectPage)"
          :title="
            canDeselectPage
              ? '只取消本页，保留其他页的选择'
              : '选中本页全文已就绪的文献，不影响其他页'
          "
          @click="togglePageSelection"
        >
          {{ canDeselectPage ? '取消本页' : '选本页' }}
        </button>
      </template>
      <button v-else type="submit" :disabled="ws.state.working">搜索</button>
      <div v-if="selectable && variant !== 'ai'" class="selection-tools">
        <button
          type="button"
          title="全选当前页，其他页的选择会保留"
          :disabled="ws.state.working"
          @click="ws.selectPage(readyOnly)"
        >
          全选
        </button>
        <button
          type="button"
          :disabled="ws.state.working || !ws.state.selected.length"
          @click="clearSelection"
        >
          清空
        </button>
        <slot name="selection-actions" />
        <span title="选择会跨页保留">已选 {{ ws.state.selected.length }} 篇</span>
      </div>
    </form>
    <ul v-if="variant === 'ai'" class="ai-reference-items">
      <li
        v-for="row in ws.state.refs.items"
        :key="row.id"
        class="ai-reference-row"
      >
        <input
          v-if="selectable"
          type="checkbox"
          :checked="ws.state.selected.includes(row.id)"
          :disabled="
            ws.state.working ||
              (readyOnly && !row.ai_ready && !ws.state.selected.includes(row.id))
          "
          :aria-label="`选择 ${row.title}`"
          @change="ws.toggle(row.id)"
        />
        <div class="ai-reference-title">
          <div class="ref-title-text" :title="row.title">{{ row.title }}</div>
          <small v-if="!row.ai_ready">{{ fulltextLabel(row.fulltext_status) }} · 全文未就绪</small>
        </div>
        <button class="btn-link" @click="$emit('open', row)">
          {{ actionLabel }}
        </button>
      </li>
      <li v-if="!ws.state.refs.items.length" class="rs-empty">
        没有符合条件的文献
      </li>
    </ul>
    <div v-else class="ref-table-wrap">
      <table class="ref-table">
        <thead>
          <tr>
            <th>文献</th>
            <th v-if="variant === 'upload'" class="center">来源</th>
            <th v-else class="center">全文状态</th>
            <th class="center">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in ws.state.refs.items"
            :key="row.id"
            :class="{ selected: ws.state.detail?.id === row.id }"
          >
            <td>
              <div class="ref-title-row">
                <input
                  v-if="selectable"
                  type="checkbox"
                  :checked="ws.state.selected.includes(row.id)"
                  :disabled="
                    ws.state.working ||
                      (readyOnly &&
                        !row.ai_ready &&
                        !ws.state.selected.includes(row.id))
                  "
                  :aria-label="`选择 ${row.title}`"
                  @change="ws.toggle(row.id)"
                />
                <div class="ref-title-text" :title="row.title">
                  {{ row.title }}
                </div>
              </div>
              <div class="ref-meta">
                {{ row.authors?.slice(0, 2).join('，') || '作者未提供' }} ·
                {{ row.publication_year || '年份未提供' }} ·
                {{ row.journal || '期刊未提供'
                }}<template v-if="row.doi"> · {{ row.doi }}</template>
              </div>
              <small v-if="row.needs_reconfirmation" class="rs-warning">审核需要重新确认</small>
            </td>
            <td class="center">
              <span
                class="tag"
                :class="
                  row.fulltext_status === 'ready'
                    ? 'tag-green'
                    : ['failed', 'rejected'].includes(row.fulltext_status)
                      ? 'tag-red'
                      : 'tag-gray'
                "
              >{{
                variant === 'upload'
                  ? sourceLabels[row.source_type] || '文献导入'
                  : fulltextLabel(row.fulltext_status)
              }}</span>
            </td>
            <td class="center op-cell">
              <template v-if="variant === 'fulltext'">
                <div class="fulltext-row-actions">
                  <button
                    v-if="row.asset_id"
                    class="btn-link"
                    @click="$emit('open', row)"
                  >
                    阅读全文
                  </button>
                  <button
                    v-else
                    class="btn-link"
                    :disabled="ws.state.working || ws.state.info.busy"
                    @click="
                      $emit('lookup', row, downloadChoices[row.id] !== false)
                    "
                  >
                    查找全文
                  </button>
                  <button
                    v-if="!row.asset_id"
                    class="btn-link"
                    :disabled="ws.state.working || ws.state.info.busy"
                    @click="$emit('replace', row)"
                  >
                    上传 PDF
                  </button>
                  <details class="fulltext-more">
                    <summary>更多</summary>
                    <div class="fulltext-more-actions">
                      <button
                        v-if="row.asset_id"
                        class="btn-link"
                        :disabled="ws.state.working || ws.state.info.busy"
                        @click="$emit('replace', row)"
                      >
                        更换 PDF
                      </button>
                      <button
                        v-if="row.asset_id"
                        class="btn-link"
                        :disabled="ws.state.working || ws.state.info.busy"
                        @click="
                          $emit(
                            'lookup',
                            row,
                            downloadChoices[row.id] !== false,
                          )
                        "
                      >
                        重新查找全文
                      </button>
                      <button
                        class="btn-link"
                        :disabled="ws.state.working || ws.state.info.busy"
                        @click="$emit('choose', row)"
                      >
                        选择已有全文
                      </button>
                      <button
                        class="btn-link"
                        :disabled="ws.state.working || ws.state.info.busy"
                        @click="$emit('local', row)"
                      >
                        本地匹配
                      </button>
                      <button class="btn-link" @click="$emit('results', row)">
                        查找记录
                      </button>
                      <label class="row-download"
                        ><input
                          type="checkbox"
                          :checked="downloadChoices[row.id] !== false"
                          :disabled="ws.state.working || ws.state.info.busy"
                          @change="
                            downloadChoices[row.id] = $event.target.checked
                          "
                        /><span>查找后自动下载</span></label
                      >
                    </div>
                  </details>
                </div>
              </template>
              <button
                v-else
                class="btn-link"
                :disabled="
                  variant === 'upload' &&
                    (ws.state.working || ws.state.info.busy)
                "
                @click="$emit('open', row)"
              >
                {{ actionLabel }}
              </button>
            </td>
          </tr>
          <tr v-if="!ws.state.refs.items.length">
            <td colspan="3" class="rs-empty">没有符合条件的文献</td>
          </tr>
        </tbody>
      </table>
    </div>
    <RescreenPagination
      :page="ws.state.refs"
      :disabled="ws.state.working"
      @change="(p, s) => ws.read(() => ws.loadReferences(p, s))"
    />
  </section>
</template>
<script setup>
import { computed, inject, ref } from 'vue'
import { fulltextLabel } from '../state'
import RescreenPagination from './RescreenPagination.vue'
const downloadChoices = ref({})
const props = defineProps({
  variant: { type: String, default: 'default' },
  selectable: Boolean,
  readyOnly: Boolean,
  aiStatus: { type: String, default: 'ai_pending' },
  actionLabel: { type: String, default: '查看' },
})
defineEmits(['open', 'replace', 'lookup', 'choose', 'local', 'results'])
const ws = inject('rescreen')
const sourceLabels = {
  screening: '初筛导入',
  bibliography: '题录上传',
  pdf: 'PDF 上传',
}
const query = ref(ws.state.filters.q)
const status = ref(ws.state.filters.status)
const readyPageIds = computed(() =>
  ws.state.refs.items.filter((row) => row.ai_ready).map((row) => row.id),
)
const pageIds = computed(
  () => new Set(ws.state.refs.items.map((row) => row.id)),
)
const selectedIds = computed(() => new Set(ws.state.selected))
const canSelectPage = computed(
  () =>
    ws.state.selected.length < (ws.state.info.capabilities.max_run || 1000) &&
    readyPageIds.value.some((id) => !selectedIds.value.has(id)),
)
const canDeselectPage = computed(
  () =>
    !canSelectPage.value &&
    ws.state.selected.some((id) => pageIds.value.has(id)),
)
function togglePageSelection() {
  if (canDeselectPage.value) {
    ws.state.selected = ws.state.selected.filter((id) => !pageIds.value.has(id))
    ws.state.estimate = null
  } else if (canSelectPage.value) {
    ws.selectPage(true)
  }
}
function clearSelection() {
  ws.state.selected = []
  ws.state.estimate = null
}
function search() {
  ws.state.filters = {
    q: query.value,
    status: props.variant === 'ai' ? props.aiStatus : status.value,
  }
  ws.read(() => ws.loadReferences(1))
}
</script>
<style scoped>
.reference-list {
  container-type: inline-size;
  min-width: 0;
}
.list-tools.ai-list-tools {
  flex-wrap: nowrap;
  gap: 6px;
  padding: 8px 12px;
}
.ai-list-tools .search-box {
  min-width: 0;
}
.ai-list-tools .search-box input,
.ai-list-tools .ai-tool-btn {
  height: 32px;
}
.ai-list-tools .ai-page-selection {
  height: 32px;
  padding: 0 8px;
  white-space: nowrap;
}
.ai-list-tools .ai-tool-btn {
  width: 32px;
  padding: 0;
}
.ai-reference-items {
  margin: 0;
  padding: 0;
  list-style: none;
  max-height: 420px;
  overflow: auto;
}
.ai-reference-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid #e2e8f0;
  background: #fff;
}
.ai-reference-title {
  flex: 1;
  min-width: 0;
}
.ref-table-wrap {
  overflow-x: auto;
  max-height: 360px;
  overflow-y: auto;
}
.ref-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.8rem;
}
.ref-table th {
  padding: 8px 12px;
  background: #f8fafc;
  color: #64748b;
  font-weight: 500;
  text-align: left;
  border-bottom: 1px solid #e2e8f0;
  position: sticky;
  top: 0;
}
.ref-table td {
  padding: 9px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  vertical-align: middle;
}
.ref-table tr.selected td {
  background: #f8f7ff;
}
.center {
  text-align: center !important;
}
.ref-title-text {
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-weight: 600;
  color: #334155;
}
.ref-meta {
  font-size: 0.72rem;
  color: #94a3b8;
  margin-top: 3px;
}
.tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 0.72rem;
  font-weight: 500;
}
.tag-green {
  background: #d1fae5;
  color: #065f46;
}
.tag-gray {
  background: #f1f5f9;
  color: #64748b;
}
.tag-red {
  background: #fee2e2;
  color: #991b1b;
}
.op-cell {
  white-space: nowrap;
}
.btn-link {
  background: none;
  border: none;
  color: #6366f1;
  cursor: pointer;
  font-size: 0.78rem;
  padding: 0 4px;
  text-decoration: underline;
}

.reference-list {
  min-width: 0;
}
.list-tools {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  padding: 10px 16px;
  border-bottom: 1px solid #f1f5f9;
  font-size: 0.75rem;
}
.search-box {
  display: flex;
  align-items: center;
  gap: 7px;
  flex: 1;
  min-width: 180px;
  color: #94a3b8;
}
.search-box input {
  width: 100%;
  min-width: 0;
}
.ref-title-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
.ref-meta {
  overflow-wrap: anywhere;
}
.ref-table {
  table-layout: fixed;
}
.row-download { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; font-size: 0.75rem; color: #64748b; }
.row-download input { margin: 0; }
.reference-list--fulltext .ref-table th:first-child { width: 52%; }
.reference-list--fulltext .ref-table th:last-child { width: 30%; }
.ref-table th:first-child {
  width: 65%;
}
.ref-title-text {
  overflow-wrap: anywhere;
}
.ref-table-wrap {
  max-height: 420px;
}
.reference-list :deep(.rs-pagination) {
  padding: 12px 16px;
}
.selection-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
  white-space: nowrap;
  padding-left: 12px;
  border-left: 1px solid #e2e8f0;
  color: #64748b;
}
.reference-list:not(.reference-list--ai) > .list-tools {
  flex-wrap: nowrap;
}
.reference-list.reference-list--fulltext > .list-tools { flex-wrap: wrap; }
.reference-list--fulltext .selection-tools { flex-wrap: wrap; flex-shrink: 1; padding-left: 0; border-left: 0; }
.reference-list:not(.reference-list--ai) .search-box {
  min-width: 140px;
}
@container (max-width: 720px) {
  .reference-list:not(.reference-list--ai) > .list-tools {
    flex-wrap: wrap;
  }
  .selection-tools {
    padding-left: 0;
    border-left: 0;
  }
}
@media (max-width: 850px) {
  .reference-list:not(.reference-list--ai) > .list-tools {
    flex-wrap: wrap;
  }
  .selection-tools {
    padding-left: 0;
    border-left: 0;
  }
}
@media (max-width: 700px) {
  .ref-table th:first-child { width: 55%; }
  .op-cell {
    white-space: normal;
  }
  .op-cell button {
    margin: 4px 0;
  }
}
.fulltext-row-actions {
  display: flex;
  justify-content: center;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.fulltext-row-actions .btn-link {
  text-decoration: none;
  padding: 3px 0;
}
.fulltext-more {
  font-size: 12px;
  color: #64748b;
  white-space: normal;
}
.fulltext-more summary {
  cursor: pointer;
  padding: 3px 0;
}
.fulltext-more-actions {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  padding: 12px;
  margin-top: 6px;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  background: #f8fafc;
  text-align: left;
}
</style>
