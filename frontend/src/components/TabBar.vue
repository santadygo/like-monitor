<script setup>
import { computed } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import { useDataStore } from '../stores/data';
import AppIcon from './AppIcon.vue';

const route = useRoute();
const data = useDataStore();

const tabs = [
  { path: '/', icon: 'orbit', label: '总览', match: (p) => p === '/' || p.startsWith('/xhs') },
  { path: '/analysis', icon: 'trend', label: '分析', match: (p) => p.startsWith('/analysis') },
  { path: '/signals', icon: 'signal', label: '信号', match: (p) => p.startsWith('/signals') },
  { path: '/reports', icon: 'report', label: '报告', match: (p) => p.startsWith('/reports') },
];

const anomalyCount = computed(() => data.insights?.anomalies?.length || 0);
</script>

<template>
  <nav class="tabbar">
    <RouterLink
      v-for="item in tabs"
      :key="item.path"
      :to="item.path"
      class="tab-item"
      :class="{ active: item.match(route.path) }"
    >
      <span class="tab-icon">
        <AppIcon :name="item.icon" :size="20" />
        <em v-if="item.path === '/signals' && anomalyCount" class="badge">{{ anomalyCount > 99 ? '99+' : anomalyCount }}</em>
      </span>
      <span class="tab-label">{{ item.label }}</span>
    </RouterLink>
  </nav>
</template>

<style scoped>
.tabbar {
  display: none;
}

@media (max-width: 900px) {
  .tabbar {
    display: flex;
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    z-index: 70;
    background: rgba(255, 255, 255, 0.94);
    backdrop-filter: blur(18px);
    border-top: 1px solid var(--line-strong);
    padding: 6px 4px calc(6px + env(safe-area-inset-bottom, 0px));
  }

  .tab-item {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    padding: 5px 0 3px;
    color: var(--ink-faint);
    border-radius: 10px;
  }

  .tab-item.active {
    color: var(--mint);
  }

  .tab-icon {
    position: relative;
    display: grid;
    place-items: center;
    width: 40px;
    height: 26px;
    border-radius: 999px;
  }

  .tab-item.active .tab-icon {
    background: var(--mint-soft);
  }

  .tab-label {
    font-size: 10px;
    letter-spacing: 0.04em;
  }

  .badge {
    position: absolute;
    top: -3px;
    right: 0;
    min-width: 15px;
    height: 15px;
    padding: 0 4px;
    border-radius: 999px;
    background: var(--danger);
    color: #fff;
    font-size: 9px;
    font-style: normal;
    font-family: var(--mono);
    display: grid;
    place-items: center;
  }
}
</style>
