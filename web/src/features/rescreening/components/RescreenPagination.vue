<template>
  <div class="rs-pagination" :class="{ 'rs-pagination--compact': compact }">
    <template v-if="compact">
      <span class="page-total">{{ page.total.toLocaleString() }} 篇</span>
      <select :value="page.page_size" :disabled="disabled" aria-label="每页文献数" @change="$emit('change', 1, Number($event.target.value))">
        <option v-for="size in [20, 50, 100]" :key="size" :value="size">{{ size }}/页</option>
      </select>
      <div class="compact-navigation">
        <button :disabled="disabled || page.page <= 1" aria-label="上一页" @click="$emit('change', page.page - 1, page.page_size)">‹</button>
        <label class="page-jump"><input :value="page.page" type="number" min="1" :max="page.pages || 1" :disabled="disabled" aria-label="跳转页码" @focus="$event.target.select()" @keyup.enter="jump" @blur="jump" /><span>/ {{ page.pages || 1 }}</span></label>
        <button :disabled="disabled || page.page >= (page.pages || 1)" aria-label="下一页" @click="$emit('change', page.page + 1, page.page_size)">›</button>
      </div>
    </template>
    <template v-else>
      <span class="page-total">共 {{ page.total.toLocaleString() }} 条</span>
      <label class="page-size">每页
        <select
          :value="page.page_size"
          :disabled="disabled"
          @change="$emit('change', 1, Number($event.target.value))"
        >
          <option v-for="size in [20, 50, 100]" :key="size" :value="size">
            {{ size }}
          </option>
        </select></label>
      <button
        :disabled="disabled || page.page <= 1"
        aria-label="上一页"
        @click="$emit('change', page.page - 1, page.page_size)"
      >
        ‹
      </button>
      <label class="page-jump"><span>第</span>
        <input
          :value="page.page"
          type="number"
          min="1"
          :max="page.pages"
          :disabled="disabled"
          aria-label="跳转页码"
          @focus="$event.target.select()"
          @keyup.enter="jump"
          @blur="jump"
        />
        <span>/ {{ page.pages || 1 }} 页</span></label>
      <button
        :disabled="disabled || page.page >= page.pages"
        aria-label="下一页"
        @click="$emit('change', page.page + 1, page.page_size)"
      >
        ›
      </button>
    </template>
  </div>
</template>
<script setup>
import { pageNumber } from '../state'
const props = defineProps({
  page: { type: Object, required: true },
  disabled: Boolean,
  compact: Boolean,
})
const emit = defineEmits(['change'])
function jump(event) {
  const target = pageNumber(event.target.value, props.page.pages)
  event.target.value = target
  if (target !== props.page.page) emit('change', target, props.page.page_size)
}
</script>

<style scoped>
.rs-pagination { gap: 8px; font-size: 12px; padding: 14px 0 0; }
.rs-pagination .page-total { color: #94a3b8; margin-right: auto; }
.rs-pagination label { display: inline-flex; gap: 8px; align-items: center; }
.rs-pagination select, .rs-pagination input, .rs-pagination button { box-sizing: border-box; height: 32px; min-height: 32px; border: 1px solid #e2e8f0; border-radius: 8px; background-color: #fff; font-size: 12px; color: #475569; box-shadow: none; }
.rs-pagination select { width: 70px; min-width: 70px; padding: 0 24px 0 10px; appearance: none; background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%2364748b' stroke-width='2'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E"); background-repeat: no-repeat; background-position: right 8px center; }
.rs-pagination input { width: 46px; padding: 0 4px; text-align: center; appearance: textfield; }
.rs-pagination input::-webkit-inner-spin-button, .rs-pagination input::-webkit-outer-spin-button { appearance: none; margin: 0; }
.rs-pagination button { width: 32px; padding: 0; font-size: 18px; display: grid; place-items: center; }
.rs-pagination :is(select,input,button):focus-visible { outline: 2px solid #c7d2fe; outline-offset: 2px; border-color: #818cf8; }
.rs-pagination button:disabled { opacity: .4; cursor: default; }
@media (max-width: 480px) { .rs-pagination { gap: 6px; } .rs-pagination .page-total { width: 100%; } }
.rs-pagination.rs-pagination--compact { flex-wrap: nowrap; gap: 6px; font-size: 11px; }
.rs-pagination--compact .page-total { width: auto; margin-right: auto; white-space: nowrap; }
.rs-pagination--compact .compact-navigation { display: flex; align-items: center; gap: 4px; flex: none; }
.rs-pagination--compact select { min-width: 65px; width: 65px; padding-left: 7px; font-size: 11px; }
.rs-pagination--compact input { width: 32px; font-size: 11px; }
.rs-pagination--compact button { width: 27px; height: 29px; min-height: 29px; }
.rs-pagination--compact label { gap: 4px; }
</style>
