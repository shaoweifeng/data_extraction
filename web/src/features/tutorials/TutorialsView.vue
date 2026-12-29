<template>
  <div class="tutorials-page">
    <AppHeader v-if="auth.user" />
    <header v-else class="tutorials-public-header">
      <RouterLink to="/" class="tutorials-brand"
        ><i class="fas fa-flask" />MetaFlow</RouterLink
      >
      <nav>
        <RouterLink to="/">返回首页</RouterLink
        ><RouterLink to="/login">登录平台</RouterLink>
      </nav>
    </header>
    <main class="tutorials-main">
      <div class="tutorials-heading">
        <span class="tutorials-heading-icon"
          ><i class="fas fa-circle-play"
        /></span>
        <div>
          <h1>使用教程</h1>
          <p>从第一步开始，熟悉你的循证研究工作流。</p>
        </div>
      </div>
      <TutorialLibrary :feature="feature" :preview-id="previewId" />
    </main>
    <footer class="tutorials-footer">
      <span>MetaFlow 循证研究AI工作平台</span><SiteFiling />
    </footer>
  </div>
</template>
<script setup>
import { computed } from "vue";
import { useRoute } from "vue-router";
import { useAuthStore } from "@/features/account/store";
import AppHeader from "@/shared/components/AppHeader.vue";
import SiteFiling from "@/shared/components/SiteFiling.vue";
import TutorialLibrary from "./TutorialLibrary.vue";
import { tutorialFeatures } from "./useTutorials";
const auth = useAuthStore(),
  route = useRoute();
const feature = computed(() =>
  tutorialFeatures.some(([key]) => key === route.query.feature)
    ? route.query.feature
    : "",
);
const previewId = computed(() =>
  /^\d+$/.test(String(route.query.preview || ""))
    ? String(route.query.preview)
    : "",
);
</script>
<style scoped>
.tutorials-page {
  min-height: calc(100dvh - var(--system-banner-height, 0px));
  display: flex;
  flex-direction: column;
  background: linear-gradient(145deg, #f8faff, #f5f3ff 100%);
}
.tutorials-public-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px max(20px, calc((100% - 1200px) / 2));
  border-bottom: 1px solid #e8eaf3;
  background: #ffffffdd;
}
.tutorials-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 23px;
  font-weight: 750;
  color: #6c5ce7;
  text-decoration: none;
}
.tutorials-public-header nav {
  display: flex;
  gap: 20px;
  font-size: 13px;
}
.tutorials-public-header nav a {
  color: #64748b;
  text-decoration: none;
}
.tutorials-main {
  flex: 1;
  width: min(1200px, 100%);
  align-self: center;
  padding: 32px 24px 40px;
  min-width: 0;
}
.tutorials-heading {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 28px;
}
.tutorials-heading > div {
  min-width: 0;
}
.tutorials-heading-icon {
  flex-shrink: 0;
  width: 54px;
  height: 54px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 16px;
  background: linear-gradient(135deg, #7664f5, #9257f4);
  color: white;
  font-size: 24px;
  box-shadow: 0 6px 20px #7764f526;
}
.tutorials-heading h1 {
  font-size: 24px;
  margin: 0 0 7px;
  color: #1e293b;
}
.tutorials-heading p {
  margin: 0;
  color: #94a3b8;
  font-size: 14px;
  line-height: 1.6;
}
.tutorials-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px 24px;
  padding: 20px;
  border-top: 1px solid #e8eaf3;
  color: #94a3b8;
  font-size: 12px;
}
@media (max-width: 600px) {
  .tutorials-main {
    padding: 22px 14px 28px;
  }
  .tutorials-heading {
    gap: 12px;
    margin-bottom: 20px;
  }
  .tutorials-heading h1 {
    font-size: 21px;
  }
  .tutorials-heading p {
    font-size: 12px;
  }
}
</style>
