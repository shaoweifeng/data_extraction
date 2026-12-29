<template>
  <header class="app-header">
    <!-- 左侧：Logo（点击返回主页） -->
    <div class="header-brand" @click="goHome" title="返回首页">
      <div class="header-brand-icon">
        <i class="fas fa-flask"></i>
      </div>
      <div class="header-brand-text">
        <span class="header-brand-name">MetaFlow</span>
        <span class="header-brand-sub">系统化文献筛选与数据提取</span>
      </div>
    </div>

    <!-- 中间：面包屑（工作台 → 项目 → 当前阶段） -->
    <nav v-if="auth.user && !['Landing', 'Home'].includes(route.name)" class="header-breadcrumb" aria-label="当前位置">
      <button class="bc-link bc-workbench" type="button" @click="goWorkbench">
        <i class="fas fa-table-columns"></i>
        <span>工作台</span>
      </button>
      <template v-if="route.name === 'Workspace' && project.currentProject">
        <span class="bc-sep"><i class="fas fa-chevron-right"></i></span>
        <button
          class="bc-link bc-item"
          type="button"
          :title="`返回项目「${project.currentProject.name}」首页`"
          @click="goProject"
        >
          {{ project.currentProject.name }}
        </button>
        <span class="bc-sep"><i class="fas fa-chevron-right"></i></span>
        <button
          class="bc-link bc-stage"
          type="button"
          :title="`前往${currentStageName}`"
          @click="goCurrentStage"
        >
          {{ currentStageName }}
        </button>
      </template>
    </nav>

    <!-- 右侧：余额 + 用户信息 + 退出 -->
    <div class="header-right">
      <!-- 主页时显示新建项目按钮 -->
      <slot name="actions" />

      <button class="header-ops header-tutorials" type="button" :title="route.name === 'Workspace' ? '当前功能教程' : '使用教程'" aria-label="使用教程" @click="openTutorials">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8"/><path d="m10 8 6 4-6 4V8Z" fill="currentColor"/></svg><span>教程</span>
      </button>

      <button v-if="auth.isAdmin" @click="router.push('/operations')" class="header-ops" title="系统运维">
        <i class="fas fa-gauge-high"></i><span>运维</span>
      </button>

      <button
        v-if="auth.user && !auth.isAdmin"
        class="header-feedback"
        type="button"
        title="提交使用反馈"
        aria-label="提交使用反馈"
        @click="openFeedback"
      >
        <i class="fas fa-comment-dots"></i><span>反馈</span>
      </button>

      <!-- 余额展示（点击进入套餐与账单） -->
      <div class="header-balance" @click="router.push('/billing')" title="查看套餐与积分账单">
        <i class="fas fa-coins header-balance-icon"></i>
        <span class="header-balance-val">
          <template v-if="balance !== null">{{ balance }}</template>
          <i class="fas fa-spinner fa-spin" v-else style="font-size:0.65rem;"></i>
        </span>
        <span class="header-balance-unit">credits</span>
      </div>

      <!-- 用户信息（点击进个人中心） -->
      <div class="header-user" @click="onUserClick" title="查看个人中心">
        <div class="header-avatar">
          {{ auth.user?.username?.charAt(0)?.toUpperCase() || 'U' }}
        </div>
        <span class="header-username">{{ auth.user?.username }}</span>
        <i class="fas fa-chevron-down header-user-caret"></i>
      </div>

      <!-- 退出登录 -->
      <button @click="handleLogout" class="header-logout" title="退出登录">
        <i class="fas fa-sign-out-alt"></i>
        <span>退出</span>
      </button>
    </div>
  </header>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/features/account/store'
import { useProjectStore } from '@/features/projects/store'
import * as billingApi from '@/features/billing/api'

const router = useRouter()
const route = useRoute()
function openTutorials() {
  const feature = route.name === 'Workspace' ? project.currentStage : route.name === 'Billing' ? 'BILLING' : ''
  window.dispatchEvent(new CustomEvent('tutorials:open', { detail: { feature } }))
}
const auth = useAuthStore()
const project = useProjectStore()

// ── 余额 ────────────────────────────────────────────────────
const balance = ref(null)

async function fetchBalance() {
  if (!auth.user) return
  try {
    const res = await billingApi.fetchBalance()
    const data = res.data
    balance.value = data.is_unlimited ? '\u221e' : data.balance
  } catch (e) {
    // 静默失败，不影响导航栏渲染
    balance.value = 0  // 请求失败时显示 0，而不是一直 spinner
  }
}

onMounted(fetchBalance)

// 监听任务完成事件，自动刷新余额（如 AI 筛选扣费后同步显示）
window.addEventListener('app:balance-changed', fetchBalance)
onUnmounted(() => window.removeEventListener('app:balance-changed', fetchBalance))

// 暴露刷新方法，供其他组件（如 AI 筛选完成后）调用
defineExpose({ refreshBalance: fetchBalance })

// ── 面包屑 ──────────────────────────────────────────────────
const stageNames = {
  SEARCH:   '文献检索',
  SCREEN_1: '文献初筛',
  SCREEN_2: '文献复筛',
  QUALITY:  '文献质量评价',
  EXTRACT:  '数据提取',
  META:     'Meta 分析',
}
const currentStageName = computed(() => stageNames[project.currentStage] || project.currentStage)

// ── 事件 ────────────────────────────────────────────────────
function goHome() {
  project.currentProject = null
  project.currentStage = 'SCREEN_1'
  window.dispatchEvent(new CustomEvent('app:project-left'))
  router.push('/')
}

function goWorkbench() {
  project.currentProject = null
  project.currentStage = 'SCREEN_1'
  window.dispatchEvent(new CustomEvent('app:project-left'))
  router.push('/projects')
}

function navigateToStage(stage) {
  if (!project.currentProject) return
  project.currentStage = stage
  window.dispatchEvent(new CustomEvent('app:stage-changed', { detail: { stage } }))
  router.push({
    name: 'Workspace',
    params: { projectId: project.currentProject.id },
    query: { stage },
  })
}

function goProject() {
  navigateToStage('SCREEN_1')
}

function goCurrentStage() {
  navigateToStage(project.currentStage)
}

function onUserClick() {
  router.push('/profile')
}

function openFeedback() {
  window.dispatchEvent(new CustomEvent('app:feedback-open'))
}

async function handleLogout() {
  await auth.logout()
  window.dispatchEvent(new CustomEvent('app:project-left'))
  router.push('/login')
}
</script>

<style scoped>
.app-header {
  height: 54px;
  display: flex; align-items: center;
  padding: 0 20px 0 16px;
  background: #fff;
  border-bottom: 1px solid #e2e8f0;
  flex-shrink: 0;
  gap: 0;
  z-index: 20;
  position: relative;
}

/* ── Logo ── */
.header-brand {
  display: flex; align-items: center; gap: 9px;
  cursor: pointer; padding: 6px 10px;
  border-radius: 8px; transition: background 0.15s;
  flex-shrink: 0;
}
.header-brand:hover { background: #f1f5f9; }
.header-brand-icon {
  width: 30px; height: 30px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  border-radius: 8px;
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 2px 8px rgba(99,102,241,.3);
  flex-shrink: 0;
}
.header-brand-icon i { color: #fff; font-size: 0.8rem; }
.header-brand-text { display: flex; flex-direction: column; gap: 1px; }
.header-brand-name { font-size: 0.875rem; font-weight: 700; color: #1e293b; line-height: 1; }
.header-brand-sub { font-size: 0.65rem; color: #94a3b8; line-height: 1; }

/* ── 面包屑 ── */
.header-breadcrumb {
  display: flex; align-items: center; gap: 6px;
  flex: 1; min-width: 0; margin-left: 6px;
  overflow: hidden;
}
.bc-sep { color: #d1d5db; font-size: 0.65rem; }
.bc-link {
  appearance: none; border: 0; background: transparent; margin: 0;
  padding: 4px 6px; border-radius: 6px; cursor: pointer;
  transition: color .15s, background .15s;
}
.bc-link:hover, .bc-link:focus-visible { background: #f1f5f9; color: #4f46e5; outline: none; }
.bc-workbench {
  display: inline-flex; align-items: center; gap: 5px;
  color: #64748b; font-size: .8rem; white-space: nowrap; flex-shrink: 0;
}
.bc-workbench i { color: #94a3b8; font-size: .7rem; }
.bc-item {
  font-size: 0.8rem; color: #64748b;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  max-width: 180px;
}
.bc-stage {
  font-size: 0.8rem; font-weight: 600; color: #6366f1;
  white-space: nowrap;
}

/* ── 右侧 ── */
.header-right {
  display: flex; align-items: center; gap: 8px;
  margin-left: auto; flex-shrink: 0;
}

/* 余额胶囊 */
.header-balance {
  display: flex; align-items: center; gap: 5px;
  padding: 5px 10px;
  border-radius: 999px;
  background: #faf5ff; border: 1px solid #e9d5ff;
  cursor: pointer; transition: all 0.15s;
  white-space: nowrap;
}
.header-balance:hover { background: #f3e8ff; border-color: #c4b5fd; }
.header-balance-icon { color: #7c3aed; font-size: 0.72rem; }
.header-balance-val  { font-size: 0.82rem; font-weight: 700; color: #5b21b6; }
.header-balance-unit { font-size: 0.7rem; color: #7c3aed; }

/* 用户信息 */
.header-user {
  display: flex; align-items: center; gap: 7px;
  padding: 5px 10px;
  border-radius: 999px;
  background: #f8fafc; border: 1px solid #e2e8f0;
  cursor: pointer; transition: all 0.15s;
}
.header-user:hover { background: #f1f5f9; border-color: #c7d2fe; }
.header-avatar {
  width: 24px; height: 24px;
  background: linear-gradient(135deg, #6366f1, #8b5cf6);
  border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 0.65rem; font-weight: 700; color: #fff;
  flex-shrink: 0;
}
.header-username { font-size: 0.8rem; font-weight: 500; color: #374151; }
.header-user-caret { font-size: 0.6rem; color: #94a3b8; }

/* 退出按钮 */
.header-logout {
  display: flex; align-items: center; gap: 5px;
  padding: 5px 12px;
  border: 1px solid #fee2e2; border-radius: 999px;
  background: #fff; color: #ef4444;
  font-size: 0.78rem; font-weight: 500; cursor: pointer;
  transition: all 0.15s;
}
.header-logout:hover { background: #fee2e2; border-color: #fca5a5; }
.header-ops {
  display: flex; align-items: center; gap: 5px; padding: 5px 11px;
  border: 1px solid #c7d2fe; border-radius: 999px; background: #eef2ff;
  color: #4f46e5; font-size: .78rem; font-weight: 600; cursor: pointer;
}
.header-ops:hover { background: #e0e7ff; }
.header-username { max-width: 140px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.header-feedback {
  display: flex; align-items: center; justify-content: center; gap: 5px;
  min-width: 32px; height: 32px; padding: 0 11px;
  border: 1px solid #bfdbfe; border-radius: 999px;
  color: #2563eb; background: #eff6ff;
  font-size: .78rem; font-weight: 600; cursor: pointer;
  transition: background .15s, border-color .15s, color .15s;
}
.header-feedback:hover { color: #1d4ed8; background: #dbeafe; border-color: #93c5fd; }
@media (max-width: 900px) {
  .header-feedback { width: 32px; padding: 0; }
  .header-feedback span { display: none; }
}
@media (max-width: 700px) {
  .app-header { padding-inline: 8px; }
  .header-brand { padding-inline: 0; gap: 5px; }
  .header-brand-sub, .header-username, .header-user-caret, .header-balance-unit,
  .header-logout span, .header-ops span { display: none; }
  .header-right { gap: 5px; }
  .header-user { padding: 4px; }
  .header-logout, .header-ops { padding: 7px 8px; }
  .header-balance { padding-inline: 8px; }
}
@media (max-width: 480px) {
  .header-right :deep(.btn-primary) { font-size: 0 !important; padding: 7px 8px !important; }
  .header-right :deep(.btn-primary i) { font-size: 12px; margin: 0 !important; }
}
@media (max-width: 380px) {
  .header-brand-text, .header-breadcrumb { display: none; }
}
</style>
