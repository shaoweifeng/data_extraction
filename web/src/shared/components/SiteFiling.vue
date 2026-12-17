<template>
  <span class="site-filing">
    <a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">浙ICP备2026106489号-1</a>
    <a href="https://beian.mps.gov.cn/#/query/webSearch?code=33060402002158" target="_blank" rel="noopener noreferrer">
      <img src="@/assets/mps-filing.png" alt="" width="16" height="16">
      浙公网安备33060402002158号
    </a>
  </span>
</template>

<style scoped>
.site-filing { display: inline-flex; flex-wrap: wrap; align-items: center; justify-content: center; gap: 6px 16px; vertical-align: middle; }
.site-filing a { display: inline-flex; align-items: center; gap: 4px; color: #64748b; font-size: 12px; text-decoration: none; white-space: nowrap; }
.site-filing a:hover, .site-filing a:focus-visible { color: #4f46e5; text-decoration: underline; }
</style>
