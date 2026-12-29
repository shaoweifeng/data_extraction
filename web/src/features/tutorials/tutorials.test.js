import { describe, it, expect, vi } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "@vue/server-renderer";
import { useTutorials } from "./useTutorials";
import TutorialLibrary from "./TutorialLibrary.vue";
import TutorialPlayer from "./TutorialPlayer.vue";

async function workspace(api) {
  let ws;
  await renderToString(
    createSSRApp({
      setup() {
        ws = useTutorials("SEARCH", api);
        return () => "";
      },
    }),
  );
  return ws;
}
const response = {
  data: {
    items: [{ id: 1, title: "教程" }],
    categories: [],
    total: 25,
    page: 2,
  },
};

describe("tutorial discovery and playback", () => {
  it("filters and paginates independently from project data", async () => {
    const api = { get: vi.fn().mockResolvedValue(response) };
    const ws = await workspace(api);
    ws.query.value = "  检索  ";
    ws.category.value = 3;
    await ws.load();
    expect(api.get).toHaveBeenCalledWith("/tutorials/", {
      params: { page: 1, category: 3, feature: "SEARCH", q: "检索" },
    });
    expect(ws.items.value).toEqual(response.data.items);
    expect(ws.pages.value).toBe(3);
    expect(ws.page.value).toBe(2);
    await ws.load(true);
    expect(api.get.mock.calls[1][1].params.page).toBe(1);
  });
  it("ignores stale responses after a filter changes", async () => {
    let oldResolve;
    const api = {
      get: vi
        .fn()
        .mockImplementationOnce(
          () =>
            new Promise((resolve) => {
              oldResolve = resolve;
            }),
        )
        .mockResolvedValueOnce(response),
    };
    const ws = await workspace(api);
    const first = ws.load();
    ws.query.value = "新关键词";
    await ws.load(true);
    oldResolve({ data: { items: [], total: 0, page: 1, categories: [] } });
    await first;
    expect(ws.total.value).toBe(25);
    expect(ws.loading.value).toBe(false);
  });
  it("revalidates a tutorial before opening and handles unpublished entries", async () => {
    const api = {
      get: vi
        .fn()
        .mockRejectedValueOnce(new Error("404"))
        .mockResolvedValueOnce({ data: { id: 8, title: "预览" } }),
    };
    const ws = await workspace(api);
    await ws.open({ id: 7 });
    expect(ws.selected.value).toBe(null);
    expect(ws.error.value).toContain("可能已下架");
    await ws.open({ id: 8 });
    expect(ws.selected.value.id).toBe(8);
    expect(ws.error.value).toBe("");
  });
  it("renders a usable empty state and filter labels", async () => {
    const html = await renderToString(createSSRApp(TutorialLibrary));
    expect(html).toContain("教程正在准备中");
    expect(html).toContain('aria-label="搜索教程"');
    expect(html).toContain('aria-label="按功能筛选教程"');
    expect(html).not.toContain("<video");
  });
  it("renders a bounded player with explicit playback controls and draft label", async () => {
    const context = {};
    await renderToString(
      createSSRApp(TutorialPlayer, {
        item: {
          id: 1,
          title: "很长的标题".repeat(50),
          category: "检索",
          published: false,
          video_url: "/api/tutorials/1/video/",
          description: "说明".repeat(200),
        },
      }),
      context,
    );
    const html = context.teleports.body;
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-label="关闭视频"');
    expect(html).toContain("草稿预览");
    expect(html).toContain('preload="metadata"');
    expect(html).toContain("playsinline");
    expect(html).toContain("播放速度");
    expect(html).not.toContain("autoplay");
  });
});
