<script setup>
import { computed } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import { useDataStore } from '../stores/data';
import AppIcon from './AppIcon.vue';

const route = useRoute();
const data = useDataStore();

const nav = [
  { path: '/', icon: 'orbit', label: '总览', match: (p) => p === '/' || p.startsWith('/xhs') },
  { path: '/analysis', icon: 'trend', label: '分析', match: (p) => p.startsWith('/analysis') },
  { path: '/signals', icon: 'signal', label: '信号', match: (p) => p.startsWith('/signals') },
  { path: '/reports', icon: 'report', label: '报告', match: (p) => p.startsWith('/reports') },
  { path: '/settings', icon: 'settings', label: '设置', match: (p) => p.startsWith('/settings') },
];

const anomalyCount = computed(() => data.insights?.anomalies?.length || 0);
</script>

<template>
  <aside class="rail">
    <RouterLink to="/" class="brand">
      <span class="brand-mark"><AppIcon name="orbit" :size="21" /></span>
      <span class="brand-text">
        <strong>panel-metrics</strong>
        <small>ORBIT CONSOLE</small>
      </span>
    </RouterLink>

    <nav class="rail-nav">
      <RouterLink
        v-for="item in nav"
        :key="item.path"
        :to="item.path"
        class="rail-item"
        :class="{ active: item.match(route.path) }"
      >
        <AppIcon :name="item.icon" :size="18" />
        <span>{{ item.label }}</span>
        <em v-if="item.path === '/signals' && anomalyCount" class="badge">{{ anomalyCount }}</em>
      </RouterLink>
    </nav>
  </aside>
</template>

<style scoped>
.rail {
  width: var(--rail);
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 20px 14px;
  background: var(--panel);
  border-right: 1px solid var(--line);
  position: sticky;
  top: 0;
  height: 100vh;
}

.brand {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 6px 8px 18px;
  color: var(--ink);
}

.brand-mark {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(135deg, rgba(12, 157, 128, 0.2), rgba(47, 111, 228, 0.18));
  border: 1px solid rgba(12, 157, 128, 0.35);
  color: var(--mint);
  box-shadow: var(--glow);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.brand-text strong {
  font-size: 14.5px;
  letter-spacing: 0.01em;
}

.brand-text small {
  font-family: var(--mono);
  font-size: 9px;
  letter-spacing: 0.22em;
  color: var(--ink-faint);
}

.rail-nav {
  display: flex;
  flex-direction: column;
  gap: 3px;
  flex: 1;
}

.rail-item {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 9px 12px;
  border-radius: 10px;
  color: var(--ink-dim);
  font-size: 13.5px;
  font-weight: 550;
  transition: all 0.15s;
  position: relative;
}

.rail-item:hover {
  color: var(--ink);
  background: rgba(12, 157, 128, 0.06);
}

.rail-item.active {
  color: var(--mint);
  background: var(--mint-soft);
  box-shadow: inset 2.5px 0 0 var(--mint);
}

.badge {
  margin-left: auto;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--danger-soft);
  color: var(--danger);
  font-size: 10.5px;
  font-style: normal;
  font-family: var(--mono);
}

@media (max-width: 900px) {
  .rail {
    display: none;
  }
}
</style>
