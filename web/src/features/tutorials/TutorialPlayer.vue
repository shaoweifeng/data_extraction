<template>
  <DialogFrame :label="item.title" @close="$emit('close')">
    <header class="player-heading">
      <div>
        <span class="player-category"
          >{{ item.category
          }}<span v-if="!item.published"> · 草稿预览</span></span
        >
        <h2>{{ item.title }}</h2>
      </div>
      <button
        class="player-close"
        type="button"
        aria-label="关闭视频"
        @click="$emit('close')"
      >
        <i class="fas fa-times" />
      </button>
    </header>
    <div class="player-content">
      <video
        ref="video"
        :src="item.video_url"
        :poster="item.cover_url || undefined"
        controls
        playsinline
        preload="metadata"
        tabindex="0"
        @error="failed = true"
      />
      <div v-if="failed" class="player-error" role="alert">
        视频暂时无法播放，请重试；如持续失败，请联系平台。视频推荐使用 H.264 /
        AAC 编码。<button type="button" @click="retry">重新加载</button>
      </div>
      <div class="player-bottom">
        <p v-if="item.description">{{ item.description }}</p>
        <label
          >播放速度<select v-model="speed" @change="changeSpeed">
            <option
              v-for="value in [0.5, 0.75, 1, 1.25, 1.5, 2]"
              :key="value"
              :value="value"
            >
              {{ value }}×
            </option>
          </select></label
        >
      </div>
    </div>
  </DialogFrame>
</template>
<script setup>
import { ref } from "vue";
import DialogFrame from "./DialogFrame.vue";
defineProps({ item: { type: Object, required: true } });
defineEmits(["close"]);
const video = ref(null),
  speed = ref(1),
  failed = ref(false);
function changeSpeed() {
  if (video.value) video.value.playbackRate = Number(speed.value);
}
function retry() {
  failed.value = false;
  video.value?.load();
}
</script>
<style scoped>
.player-heading {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 18px 24px;
  background: white;
  border-bottom: 1px solid #e2e8f0;
  flex-shrink: 0;
}
.player-heading > div {
  min-width: 0;
  flex: 1;
}
.player-category {
  font-size: 12px;
  color: #7665db;
}
.player-heading h2 {
  font-size: 18px;
  color: #1e293b;
  margin: 5px 0 0;
  overflow-wrap: anywhere;
  max-height: 4.5em;
  overflow-y: auto;
  line-height: 1.5;
}
.player-close {
  flex-shrink: 0;
  width: 34px;
  height: 34px;
  border: 0;
  border-radius: 9px;
  background: #f1f5f9;
  color: #64748b;
  cursor: pointer;
}
.player-content {
  min-height: 0;
  overflow-y: auto;
  padding: 18px 24px;
}
video {
  display: block;
  width: 100%;
  max-height: min(60dvh, 620px);
  background: #0f172a;
  border-radius: 12px;
}
.player-bottom {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding-top: 14px;
}
.player-bottom p {
  margin: 0;
  flex: 1 1 240px;
  color: #64748b;
  font-size: 13px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.player-bottom label {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #64748b;
  font-size: 13px;
}
select {
  appearance: none;
  border: 1px solid #dce2f0;
  background: white;
  border-radius: 8px;
  padding: 7px 28px 7px 10px;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' fill='none' stroke='%2364748b'%3E%3Cpath d='m2 4 4 4 4-4'/%3E%3C/svg%3E");
  background-position: right 9px center;
  background-repeat: no-repeat;
}
.player-error {
  margin-top: 12px;
  padding: 12px;
  background: #fff7ed;
  color: #9a3412;
  font-size: 13px;
  line-height: 1.6;
  border-radius: 10px;
}
.player-error button {
  margin-left: 12px;
  color: #6d5ce8;
  border: 0;
  background: transparent;
  cursor: pointer;
}
@media (max-width: 600px) {
  .player-heading,
  .player-content {
    padding: 14px;
  }
  .player-heading h2 {
    font-size: 16px;
  }
}
</style>
