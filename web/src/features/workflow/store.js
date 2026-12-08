/**
 * features/workflow/store.js
 * 任务列表 / 操作日志状态
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as workflowApi from '@/shared/api/workflow'
import { extractListData } from '@/utils/format'

export const useTaskStore = defineStore('task', () => {
  const recentTasks = ref([])
  const latestAiScreenTask = ref(null)
  const isLoadingTasks = ref(false)
  const taskPage = ref(0)

  const expandedTaskId = ref(null)
  const taskLogs = ref({}) // { [taskId]: logData }

  const activityLogs = ref([])
  const isLoadingLogs = ref(false)
  const logPage = ref(0)

  const activeProjectId = ref(null)
  let taskRequestGeneration = 0
  let logRequestGeneration = 0

  function activateProject(projectId) {
    const normalizedId = Number(projectId)
    if (activeProjectId.value === normalizedId) return

    activeProjectId.value = normalizedId
    taskRequestGeneration++
    logRequestGeneration++
    recentTasks.value = []
    latestAiScreenTask.value = null
    activityLogs.value = []
    taskLogs.value = {}
    expandedTaskId.value = null
    taskPage.value = 0
    logPage.value = 0
  }

  async function fetchRecentTasks(projectId, stagesData) {
    if (!projectId) return
    activateProject(projectId)
    const requestedProjectId = Number(projectId)
    const generation = ++taskRequestGeneration
    isLoadingTasks.value = true
    try {
      const res = await workflowApi.fetchTasks(projectId)
      if (generation !== taskRequestGeneration || activeProjectId.value !== requestedProjectId) {
        return { stale: true }
      }
      const tasks = extractListData(res.data).filter((t) => t.status !== 'superseded')
      recentTasks.value = tasks.slice(0, 10)

      const aiTask = tasks.find((t) => t.task_type === 'ai_screen')
      latestAiScreenTask.value = aiTask || null
      if (expandedTaskId.value) {
        await loadTaskLogs(expandedTaskId.value)
        if (generation !== taskRequestGeneration || activeProjectId.value !== requestedProjectId) return { stale: true }
      }

      return { tasks, aiTask }
    } catch (err) {
      console.error('获取任务列表失败', err)
    } finally {
      if (generation === taskRequestGeneration) isLoadingTasks.value = false
    }
  }

  async function toggleTaskDetail(taskId) {
    if (expandedTaskId.value === taskId) {
      expandedTaskId.value = null
    } else {
      expandedTaskId.value = taskId
      await loadTaskLogs(taskId)
    }
  }

  async function loadTaskLogs(taskId) {
    const pid = activeProjectId.value
    try {
      const res = await workflowApi.fetchTaskLogs(taskId)
      if (pid === activeProjectId.value) taskLogs.value = { ...taskLogs.value, [taskId]: res.data }
    } catch (err) { console.error('获取日志失败', err) }
  }

  function getLogDisplay(task) {
    const cached = taskLogs.value[task.id]
    if (!cached) return '加载中...'
    if (cached.error) return `错误: ${cached.error}`
    return cached.log_content || '暂无日志'
  }

  async function fetchActivityLogs(projectId) {
    if (!projectId) return
    activateProject(projectId)
    const requestedProjectId = Number(projectId)
    const generation = ++logRequestGeneration
    isLoadingLogs.value = true
    try {
      const res = await workflowApi.fetchActivityLogs(projectId, logPage.value + 1)
      if (generation !== logRequestGeneration || activeProjectId.value !== requestedProjectId) return
      const data = res.data
      if (logPage.value === 0) {
        activityLogs.value = extractListData(data)
      } else {
        activityLogs.value.push(...extractListData(data))
      }
      if (data.next) logPage.value++
    } catch (err) {
      console.error('获取操作日志失败', err)
    } finally {
      if (generation === logRequestGeneration) isLoadingLogs.value = false
    }
  }

  function reset() {
    taskRequestGeneration++
    logRequestGeneration++
    activeProjectId.value = null
    recentTasks.value = []
    latestAiScreenTask.value = null
    taskPage.value = 0
    expandedTaskId.value = null
    taskLogs.value = {}
    activityLogs.value = []
    logPage.value = 0
    isLoadingTasks.value = false
    isLoadingLogs.value = false
  }

  return {
    recentTasks,
    latestAiScreenTask,
    isLoadingTasks,
    taskPage,
    expandedTaskId,
    taskLogs,
    activityLogs,
    isLoadingLogs,
    logPage,
    activeProjectId,
    fetchRecentTasks,
    toggleTaskDetail,
    getLogDisplay,
    fetchActivityLogs,
    reset,
  }
})
