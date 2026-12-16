<template>
  <img v-if="src" class="ai-provider-logo" :src="src" width="20" height="20" alt="" />
</template>

<script setup>
import { computed } from 'vue'
import deepseek from '@/assets/providers/deepseek-color.svg'
import doubao from '@/assets/providers/doubao-color.svg'
import qwen from '@/assets/providers/qwen-color.svg'
import glm from '@/assets/providers/zhipu-color.svg'
import kimi from '@/assets/providers/kimi-color.svg'

const props = defineProps({ provider: String, model: String })
const logos = { deepseek, doubao, qwen, glm, kimi }
const src = computed(() => {
  // 历史审阅记录可能只有模型 ID 或展示名。
  const key = (props.provider || props.model || '').toLowerCase()
  return logos[Object.keys(logos).find((name) => key.includes(name))]
})
</script>

<style scoped>
.ai-provider-logo {
  flex: none;
  width: 20px;
  height: 20px;
  object-fit: contain;
}
</style>
