<template>
  <DialogFrame v-if="opened" label="使用教程" @close="opened = false">
    <header class="tutorial-overlay-heading">
      <div>
        <h2>{{ featureName ? `${featureName} · 使用教程` : "使用教程" }}</h2>
        <p>观看教程后，继续当前操作。</p>
      </div>
      <button type="button" aria-label="关闭教程" @click="opened = false">
        <i class="fas fa-times" />
      </button>
    </header>
    <div class="tutorial-overlay-body">
      <TutorialLibrary :feature="feature" />
    </div>
  </DialogFrame>
</template>
<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from "vue";
import DialogFrame from "./DialogFrame.vue";
import TutorialLibrary from "./TutorialLibrary.vue";
import { tutorialFeatures } from "./useTutorials";
const opened = ref(false),
  feature = ref("");
const featureName = computed(
  () => tutorialFeatures.find(([key]) => key === feature.value)?.[1] || "",
);
function open(event) {
  feature.value = event.detail?.feature || "";
  opened.value = true;
}
onMounted(() => window.addEventListener("tutorials:open", open));
onBeforeUnmount(() => window.removeEventListener("tutorials:open", open));
</script>
<style scoped>
.tutorial-overlay-heading {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 20px 24px;
  background: white;
  border-bottom: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.tutorial-overlay-heading > div {
  flex: 1;
  min-width: 0;
}
.tutorial-overlay-heading h2 {
  margin: 0 0 6px;
  font-size: 19px;
  color: #334155;
  overflow-wrap: anywhere;
}
.tutorial-overlay-heading p {
  margin: 0;
  color: #94a3b8;
  font-size: 12px;
}
.tutorial-overlay-heading button {
  flex-shrink: 0;
  width: 32px;
  height: 32px;
  border: 0;
  border-radius: 8px;
  color: #64748b;
  background: #f1f5f9;
  cursor: pointer;
}
.tutorial-overlay-body {
  overflow-y: auto;
  min-height: 0;
  padding: 20px 24px;
  overscroll-behavior: contain;
}
@media (max-width: 600px) {
  .tutorial-overlay-heading,
  .tutorial-overlay-body {
    padding: 16px;
  }
}
</style>
