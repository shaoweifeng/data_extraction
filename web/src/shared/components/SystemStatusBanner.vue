<template>
  <div ref="bannerStack" class="banner-stack">
    <div v-if="operations.system.mode !== 'normal'" :class="['system-banner', operations.system.mode]">
      <i class="fas fa-triangle-exclamation"></i>
      <strong>{{ operations.system.mode === 'maintenance' ? '平台维护中' : '平台即将维护' }}</strong>
      <span>{{ operations.system.message || defaultMessage }}</span>
      <span v-if="operations.system.scheduled_at" class="system-banner-time">
        计划时间：{{ formatTime(operations.system.scheduled_at) }}
      </span>
    </div>
    <div
      v-if="showAnnouncement"
      :class="['system-banner', 'announcement', operations.system.announcement_level || 'info']"
    >
      <i class="fas fa-bullhorn"></i>
      <strong>平台通知</strong>
      <span>{{ operations.system.announcement_message }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useOperationsStore } from '@/features/operations/store'

const operations = useOperationsStore()
const route = useRoute()
const bannerStack = ref(null)
const hiddenPages = new Set(['/', '/login', '/verify-email', '/forgot-password', '/reset-password', '/verify-email-change', '/operations'])
let observer
function syncHeight() {
  const height = Math.ceil(bannerStack.value?.getBoundingClientRect().height || 0)
  document.documentElement.style.setProperty('--system-banner-height', `${height}px`)
}
onMounted(() => {
  observer = new window.ResizeObserver(syncHeight)
  observer.observe(bannerStack.value)
  syncHeight()
})
watch(() => [route.path, operations.system], syncHeight, { deep: true, flush: 'post' })
onBeforeUnmount(() => {
  observer?.disconnect()
  document.documentElement.style.removeProperty('--system-banner-height')
})
const showAnnouncement = computed(() => (
  operations.system.announcement_enabled
  && operations.system.announcement_message
  && !hiddenPages.has(route.path.replace(/\/$/, '') || '/')
  && !route.meta?.requiresAdmin
  && !/^\/admin(?:\/|$)/.test(route.path)
))
const defaultMessage = computed(() => operations.system.mode === 'maintenance'
  ? '升级期间暂时无法操作，请稍后再试。'
  : '已停止接收新任务，请保存当前操作。')

function formatTime(value) {
  return new Date(value).toLocaleString('zh-CN')
}
</script>

<style scoped>
.system-banner {
  min-height: 38px; padding: 8px 18px; display: flex; align-items: center;
  justify-content: center; gap: 8px; flex-wrap: wrap; font-size: .82rem; z-index: 1000;
}
.system-banner strong, .system-banner > i { flex-shrink: 0; }
.system-banner > span { min-width: 0; overflow-wrap: anywhere; }
.system-banner.draining { background: #fff7ed; color: #9a3412; border-bottom: 1px solid #fed7aa; }
.system-banner.maintenance { background: #fef2f2; color: #991b1b; border-bottom: 1px solid #fecaca; }
.system-banner.announcement.info { background:#eff6ff; color:#1e40af; border-bottom:1px solid #bfdbfe; }
.system-banner.announcement.success { background:#f0fdf4; color:#166534; border-bottom:1px solid #bbf7d0; }
.system-banner.announcement.warning { background:#fffbeb; color:#92400e; border-bottom:1px solid #fde68a; }
.system-banner-time { opacity: .8; margin-left: 6px; }
</style>
