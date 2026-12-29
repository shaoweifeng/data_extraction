import { ref, computed, onBeforeUnmount } from "vue";
import http from "@/shared/api/http";

export const tutorialFeatures = [
  ["SEARCH", "文献检索"],
  ["SCREEN_1", "文献初筛"],
  ["SCREEN_2", "文献复筛"],
  ["QUALITY", "质量评价"],
  ["EXTRACT", "数据提取"],
  ["META", "Meta 分析"],
  ["BILLING", "账户与购买"],
];

export function useTutorials(initialFeature = "", api = http) {
  const items = ref([]),
    categories = ref([]),
    total = ref(0),
    page = ref(1);
  const category = ref(""),
    feature = ref(initialFeature),
    query = ref("");
  const loading = ref(false),
    error = ref(""),
    selected = ref(null),
    previewLoading = ref(false);
  let generation = 0;
  const pages = computed(() => Math.max(1, Math.ceil(total.value / 12)));
  async function load(reset = false) {
    if (reset) page.value = 1;
    const current = ++generation;
    loading.value = true;
    error.value = "";
    try {
      const { data } = await api.get("/tutorials/", {
        params: {
          page: page.value,
          category: category.value,
          feature: feature.value,
          q: query.value.trim(),
        },
      });
      if (current !== generation) return;
      items.value = data.items;
      categories.value = data.categories;
      total.value = data.total;
      page.value = data.page;
    } catch (err) {
      if (current === generation)
        error.value = err.response?.data?.error || "教程加载失败，请稍后重试。";
    } finally {
      if (current === generation) loading.value = false;
    }
  }
  async function open(item) {
    previewLoading.value = true;
    error.value = "";
    try {
      // Revalidate availability, including a tutorial unpublished after catalog load.
      const { data } = await api.get(`/tutorials/${item.id}/`);
      selected.value = data;
    } catch {
      error.value = "该教程暂不可用，可能已下架，请刷新列表后重试。";
    } finally {
      previewLoading.value = false;
    }
  }
  onBeforeUnmount(() => {
    generation++;
  });
  return {
    items,
    categories,
    total,
    page,
    pages,
    category,
    feature,
    query,
    loading,
    error,
    selected,
    previewLoading,
    load,
    open,
  };
}
