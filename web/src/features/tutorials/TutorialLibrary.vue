<template>
  <section class="tutorial-library">
    <form class="tutorial-toolbar" @submit.prevent="ws.load(true)">
      <div class="tutorial-search">
        <i class="fas fa-search" /><input
          v-model="ws.query.value"
          aria-label="搜索教程"
          type="search"
          placeholder="搜索教程标题或内容"
          maxlength="160"
        /><button type="submit" :disabled="ws.loading.value">搜索</button>
      </div>
      <select
        v-model="ws.feature.value"
        aria-label="按功能筛选教程"
        @change="ws.load(true)"
      >
        <option value="">全部功能</option>
        <option
          v-for="[key, label] in tutorialFeatures"
          :key="key"
          :value="key"
        >
          {{ label }}
        </option>
      </select>
    </form>
    <nav class="tutorial-categories" aria-label="教程分类">
      <button
        type="button"
        :class="{ active: !ws.category.value }"
        :aria-pressed="!ws.category.value"
        @click="setCategory('')"
      >
        全部教程</button
      ><button
        v-for="item in ws.categories.value"
        :key="item.id"
        type="button"
        :class="{ active: String(ws.category.value) === String(item.id) }"
        :aria-pressed="String(ws.category.value) === String(item.id)"
        @click="setCategory(item.id)"
      >
        {{ item.name }}<span>{{ item.count }}</span>
      </button>
    </nav>
    <div v-if="ws.error.value" class="tutorial-error" role="alert">
      {{ ws.error.value
      }}<button type="button" @click="ws.load()">刷新列表</button>
    </div>
    <div v-if="ws.loading.value" class="tutorial-empty" role="status">
      <i class="fas fa-spinner fa-spin" />正在加载教程…
    </div>
    <div
      v-else-if="!ws.items.value.length && !ws.error.value"
      class="tutorial-empty"
    >
      <i class="fas fa-circle-play" /><strong>{{
        ws.query.value || ws.category.value || ws.feature.value
          ? "没有找到相关教程"
          : "教程正在准备中"
      }}</strong>
      <p>
        {{
          ws.query.value || ws.category.value || ws.feature.value
            ? "试试其他关键词或分类。"
            : "发布后会在这里展示，欢迎稍后查看。"
        }}
      </p>
      <button
        v-if="ws.query.value || ws.category.value || ws.feature.value"
        type="button"
        @click="clearFilters"
      >
        查看全部教程
      </button>
    </div>
    <div
      v-else-if="!ws.loading.value"
      class="tutorial-grid"
      :aria-busy="ws.previewLoading.value"
    >
      <button
        v-for="item in ws.items.value"
        :key="item.id"
        class="tutorial-card"
        type="button"
        :disabled="ws.previewLoading.value"
        @click="ws.open(item)"
      >
        <span class="tutorial-cover"
          ><img
            v-if="item.cover_url && !brokenCovers.has(item.id)"
            :src="item.cover_url"
            alt=""
            loading="lazy"
            @error="brokenCovers.add(item.id)" /><span
            v-else
            class="tutorial-cover-pattern"
            ><i class="fas fa-book-open" /><span
              >MetaFlow · 使用教程</span
            ></span
          ><span class="tutorial-play"><i class="fas fa-play" /></span
        ></span>
        <span class="tutorial-card-body"
          ><span class="tutorial-tag">{{ item.category }}</span
          ><strong :title="item.title">{{ item.title }}</strong
          ><span v-if="item.description" class="tutorial-description">{{
            item.description
          }}</span
          ><span class="tutorial-card-action"
            >观看教程<i class="fas fa-arrow-right" /></span
        ></span>
      </button>
    </div>
    <footer
      v-if="ws.total.value > 0 && !ws.loading.value"
      class="tutorial-pagination"
    >
      <span>共 {{ ws.total.value }} 个教程</span>
      <div>
        <button
          type="button"
          :disabled="ws.page.value <= 1"
          aria-label="上一页教程"
          @click="turnPage(-1)"
        >
          <i class="fas fa-chevron-left" /></button
        ><span>{{ ws.page.value }} / {{ ws.pages.value }}</span
        ><button
          type="button"
          :disabled="ws.page.value >= ws.pages.value"
          aria-label="下一页教程"
          @click="turnPage(1)"
        >
          <i class="fas fa-chevron-right" />
        </button>
      </div>
    </footer>
    <TutorialPlayer
      v-if="ws.selected.value"
      :item="ws.selected.value"
      @close="ws.selected.value = null"
    />
  </section>
</template>
<script setup>
import { reactive, onMounted, watch } from "vue";
import { useTutorials, tutorialFeatures } from "./useTutorials";
import TutorialPlayer from "./TutorialPlayer.vue";
const props = defineProps({
  feature: { type: String, default: "" },
  previewId: { type: String, default: "" },
});
const ws = useTutorials(props.feature);
const brokenCovers = reactive(new Set());
function setCategory(value) {
  ws.category.value = value;
  ws.load(true);
}
function turnPage(delta) {
  ws.page.value += delta;
  ws.load();
}
function clearFilters() {
  ws.query.value = "";
  ws.category.value = "";
  ws.feature.value = "";
  ws.load(true);
}
watch(
  () => props.feature,
  (value) => {
    ws.feature.value = value;
    ws.load(true);
  },
);
watch(
  () => props.previewId,
  (value) => {
    if (value) ws.open({ id: value });
  },
);
onMounted(() => {
  ws.load();
  if (props.previewId) ws.open({ id: props.previewId });
});
defineExpose({ ws });
</script>
<style scoped>
.tutorial-library {
  min-width: 0;
}
.tutorial-toolbar {
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}
.tutorial-search {
  flex: 1 1 240px;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 5px 6px 5px 14px;
  background: white;
  border: 1px solid #dce2ef;
  border-radius: 12px;
}
.tutorial-search > i {
  color: #94a3b8;
}
.tutorial-search input {
  flex: 1;
  min-width: 0;
  width: 0;
  padding: 7px 0;
  border: 0;
  outline: 0;
  background: transparent;
  font-size: 14px;
  color: #334155;
}
.tutorial-search:focus-within {
  border-color: #8b7dff;
  box-shadow: 0 0 0 3px #ede9fe;
}
.tutorial-search button {
  border: 0;
  border-radius: 8px;
  background: #6c5ce7;
  color: white;
  padding: 8px 16px;
  white-space: nowrap;
}
.tutorial-toolbar select {
  appearance: none;
  min-width: 150px;
  max-width: 100%;
  border: 1px solid #dce2ef;
  border-radius: 12px;
  padding: 12px 36px 12px 14px;
  background: white
    url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' fill='none' stroke='%2364748b'%3E%3Cpath d='m2 4 4 4 4-4'/%3E%3C/svg%3E")
    no-repeat right 14px center;
  color: #475569;
}
.tutorial-categories {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 18px 0 22px;
  max-height: 150px;
  overflow-y: auto;
  padding: 2px;
}
.tutorial-categories button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  padding: 7px 11px;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: #64748b;
  overflow-wrap: anywhere;
  text-align: left;
  font-size: 13px;
}
.tutorial-categories button.active {
  background: #eeeaff;
  color: #6350de;
  border-color: #dcd5ff;
  font-weight: 600;
}
.tutorial-categories button span {
  font-size: 11px;
  opacity: 0.7;
  flex-shrink: 0;
}
.tutorial-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 18px;
}
.tutorial-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0;
  border: 1px solid #e1e6f0;
  border-radius: 16px;
  background: white;
  overflow: hidden;
  text-align: left;
  transition:
    transform 0.15s,
    box-shadow 0.15s;
}
.tutorial-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 10px 28px #5b4cc414;
  border-color: #c4baff;
}
.tutorial-card:focus-visible {
  outline: 3px solid #c4b5fd;
  outline-offset: 3px;
}
.tutorial-cover {
  display: block;
  width: 100%;
  aspect-ratio: 16/9;
  position: relative;
  overflow: hidden;
  background: #efedff;
}
.tutorial-cover > img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.tutorial-cover-pattern {
  height: 100%;
  display: flex;
  align-items: flex-start;
  justify-content: flex-end;
  flex-direction: column;
  padding: 16px;
  gap: 12px;
  background:
    radial-gradient(ellipse at 15% 20%, #e2dcff, transparent 70%),
    linear-gradient(130deg, #f3f1ff, #e9f0ff);
  color: #8c80da;
  font-size: 11px;
}
.tutorial-cover-pattern > i {
  position: absolute;
  right: 20px;
  top: 18px;
  font-size: 44px;
  opacity: 0.15;
}
.tutorial-play {
  display: flex;
  align-items: center;
  justify-content: center;
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  width: 42px;
  height: 42px;
  border-radius: 50%;
  background: #ffffffed;
  color: #6c5ce7;
  box-shadow: 0 4px 20px #6c5ce728;
}
.tutorial-card-body {
  display: flex;
  flex: 1;
  flex-direction: column;
  align-items: flex-start;
  gap: 9px;
  padding: 16px;
  min-width: 0;
  width: 100%;
}
.tutorial-tag {
  font-size: 11px;
  color: #7867c5;
  background: #f5f2ff;
  padding: 3px 7px;
  border-radius: 5px;
  max-width: 100%;
  overflow-wrap: anywhere;
}
.tutorial-card-body strong {
  font-size: 15px;
  color: #334155;
  line-height: 1.6;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
}
.tutorial-description {
  font-size: 12px;
  line-height: 1.7;
  color: #94a3b8;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  overflow-wrap: anywhere;
}
.tutorial-card-action {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #7561d9;
  margin-top: auto;
  padding-top: 6px;
}
.tutorial-empty {
  display: flex;
  align-items: center;
  flex-direction: column;
  justify-content: center;
  min-height: 260px;
  gap: 14px;
  text-align: center;
  color: #94a3b8;
}
.tutorial-empty > i {
  font-size: 36px;
  color: #c4b5fd;
}
.tutorial-empty strong {
  color: #64748b;
  font-size: 16px;
}
.tutorial-empty p {
  margin: 0;
  font-size: 13px;
}
.tutorial-empty button,
.tutorial-error button {
  border: 0;
  background: transparent;
  color: #6c5ce7;
}
.tutorial-error {
  padding: 12px 16px;
  border: 1px solid #fed7aa;
  color: #9a3412;
  background: #fff7ed;
  border-radius: 10px;
  font-size: 13px;
  margin-bottom: 18px;
  overflow-wrap: anywhere;
}
.tutorial-error button {
  margin-left: 12px;
}
.tutorial-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 24px;
  padding-top: 18px;
  border-top: 1px solid #e2e8f0;
  font-size: 13px;
  color: #94a3b8;
}
.tutorial-pagination > div {
  display: flex;
  align-items: center;
  gap: 12px;
}
.tutorial-pagination button {
  width: 32px;
  height: 32px;
  border: 1px solid #dce2ef;
  background: white;
  border-radius: 9px;
  color: #64748b;
}
button {
  cursor: pointer;
  font: inherit;
}
button:disabled {
  opacity: 0.5;
  cursor: default;
}
@media (max-width: 900px) {
  .tutorial-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 14px;
  }
}
@media (max-width: 540px) {
  .tutorial-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .tutorial-toolbar select {
    flex: 1 1 100%;
  }
  .tutorial-card-body {
    padding: 14px;
  }
}
</style>
