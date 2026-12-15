<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { api, download, isReadonly } from '../api/client';
import { age, dateTime } from '../lib/format';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import AppIcon from './AppIcon.vue';

const data = useDataStore();
const ui = useUiStore();
const route = useRoute();
const router = useRouter();
const menuOpen = ref(false);
const exporting = ref(false);

const freshness = computed(() => age(data.health.data_age_minutes));
const localCollectEnabled = computed(() => data.overview?.config?.collect_enabled !== false);
const xhsStats = computed(() => data.overview?.xhs?.stats || {});
const xhsCollector = computed(() => data.overview?.xhs?.collector || {});
const activePlatform = computed(() => route.path.startsWith('/xhs') ? 'xhs' : 'douyin');
const collectorLabel = computed(() => {
  if (data.collector.running) return `抖音采集中 · ${data.collector.message || data.collector.progress || ''}`;
  if (xhsCollector.value.running) return `小红书采集中 · ${xhsCollector.value.message || xhsCollector.value.progress || ''}`;
  return `数据${freshness.value}更新`;
});

function switchPlatform(platform) {
  if (platform === activePlatform.value) return;
  menuOpen.value = false;
  router.push(platform === 'xhs' ? '/xhs' : '/');
}

useAutoRefresh();

function useAutoRefresh() {
  let timer;
  const schedule = () => {
    clearInterval(timer);
    timer = setInterval(() => {
      if (document.visibilityState === 'visible') data.refresh();
    }, data.collector.running ? 4000 : 18000);
  };
  onMounted(() => {
    schedule();
    window.addEventListener('focus', schedule);
  });
  onUnmounted(() => {
    clearInterval(timer);
    window.removeEventListener('focus', schedule);
  });
}

async function exportCsv() {
  exporting.value = true;
  try {
    const isXhs = activePlatform.value === 'xhs';
    const blob = isXhs ? await api.exportXhsCsv() : await api.exportCsv();
    const platform = isXhs ? 'xhs' : 'douyin';
    download(blob, `panel-metrics-${platform}-${new Date().toISOString().slice(0, 10)}.csv`);
    ui.notify(isXhs ? '小红书数据已导出' : '抖音数据已导出');
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    exporting.value = false;
    menuOpen.value = false;
  }
}

async function runCollect() {
  menuOpen.value = false;
  try {
    const result = activePlatform.value === 'xhs'
      ? await api.xhsCollect({ with_detail: true, limit: 3 })
      : await data.run(() => api.collect());
    ui.notify(result.message || '采集已开始');
  } catch (error) {
    ui.notify(error.message, 'error');
  }
}
</script>

<template>
  <header class="topbar">
    <div class="status">
      <span class="live-dot" :class="{ busy: data.collector.running || xhsCollector.running, error: data.health.status === 'error' }" />
      <span class="status-main">{{ collectorLabel }}</span>
      <span class="divider" />
      <span v-if="activePlatform === 'douyin'" class="status-side mono">抖音异常 {{ data.insights?.anomalies?.length ?? 0 }}</span>
    </div>

    <div v-if="!isReadonly" class="platform-switch" role="tablist" aria-label="平台切换">
      <button
        class="platform-tab"
        :class="{ active: activePlatform === 'douyin' }"
        role="tab"
        :aria-selected="activePlatform === 'douyin'"
        @click="switchPlatform('douyin')"
      >抖音 <b>{{ data.accounts.length }}</b></button>
      <button
        class="platform-tab"
        :class="{ active: activePlatform === 'xhs' }"
        role="tab"
        :aria-selected="activePlatform === 'xhs'"
        @click="switchPlatform('xhs')"
      >小红书 <b>{{ xhsStats.accounts || 0 }}</b></button>
    </div>

    <div class="actions">
      <span class="clock mono faint">{{ dateTime(data.overview?.now) }}</span>
      <button
        class="icon-btn"
        :class="{ spinning: data.refreshing }"
        aria-label="刷新数据"
        @click="data.refresh()"
      >
        <AppIcon name="refresh" />
      </button>
      <button v-if="!isReadonly && activePlatform === 'douyin' && localCollectEnabled" class="btn primary top-add" @click="ui.addOpen = true">
        <AppIcon name="plus" :size="15" />添加抖音账号
      </button>
      <div class="menu-wrap">
        <button class="icon-btn" aria-label="更多操作" @click="menuOpen = !menuOpen">
          <AppIcon name="settings" />
        </button>
        <div v-if="menuOpen" class="menu">
          <button :disabled="exporting" @click="exportCsv">
            <AppIcon name="download" :size="15" />导出{{ activePlatform === 'xhs' ? '小红书' : '抖音' }} CSV
          </button>
          <button v-if="!isReadonly && activePlatform === 'douyin' && localCollectEnabled" class="menu-add" @click="menuOpen = false; ui.addOpen = true">
            <AppIcon name="plus" :size="15" />添加抖音账号
          </button>
          <button v-if="!isReadonly && (activePlatform === 'xhs' || localCollectEnabled)" :disabled="activePlatform === 'xhs' ? xhsCollector.running : data.collector.running" @click="runCollect">
            <AppIcon name="play" :size="15" />立即采集一轮
          </button>
          <button v-if="activePlatform === 'douyin'" @click="menuOpen = false; router.push('/reports')">
            <AppIcon name="report" :size="15" />周期报告
          </button>
          <button v-if="!isReadonly" @click="menuOpen = false; router.push('/settings')">
            <AppIcon name="settings" :size="15" />控制台设置
          </button>
        </div>
      </div>
    </div>
  </header>
</template>

<style scoped>
.topbar {
  height: var(--topbar);
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 26px;
  border-bottom: 1px solid var(--line);
  background: rgba(255, 255, 255, 0.86);
  backdrop-filter: blur(14px);
  position: sticky;
  top: 0;
  z-index: 40;
}

.status {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  flex: 1;
}

.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--mint);
  box-shadow: 0 0 10px rgba(12, 157, 128, 0.75);
  flex-shrink: 0;
}

.live-dot.busy {
  background: var(--amber);
  box-shadow: 0 0 10px rgba(199, 127, 18, 0.75);
  animation: pulse 1.2s ease-in-out infinite;
}

.live-dot.error {
  background: var(--danger);
  box-shadow: 0 0 10px rgba(221, 60, 79, 0.75);
}

@keyframes pulse {
  50% {
    opacity: 0.35;
  }
}

.status-main {
  font-size: 12.5px;
  color: var(--ink-dim);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.divider {
  width: 1px;
  height: 14px;
  background: var(--line-strong);
}

.status-side {
  font-size: 11.5px;
  color: var(--ink-faint);
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.platform-switch {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--panel-2);
  flex-shrink: 0;
}

.platform-tab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 7px;
  color: var(--ink-faint);
  font-size: 11.5px;
  white-space: nowrap;
}

.platform-tab b {
  color: inherit;
  font-family: var(--mono);
  font-size: 10px;
  font-weight: 500;
  opacity: 0.7;
}

.platform-tab:hover {
  color: var(--ink-dim);
}

.platform-tab.active {
  background: var(--panel);
  color: var(--ink);
  box-shadow: 0 1px 4px rgba(23, 35, 58, 0.08);
}

.platform-tab.active b {
  opacity: 0.55;
}

.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.clock {
  font-size: 11.5px;
}

.menu-wrap {
  position: relative;
}

.menu {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  min-width: 176px;
  padding: 6px;
  border-radius: 12px;
  background: var(--panel-2);
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow);
  display: flex;
  flex-direction: column;
  z-index: 50;
}

.menu button {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 11px;
  border-radius: 8px;
  color: var(--ink-dim);
  font-size: 12.5px;
  text-align: left;
}

.menu button:hover {
  background: var(--mint-soft);
  color: var(--ink);
}

.menu button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.menu-add {
  display: none;
}

@media (max-width: 900px) {
  .topbar {
    padding: 0 14px;
    gap: 8px;
  }

  .status-main,
  .clock,
  .divider,
  .status-side {
    display: none;
  }

  .status {
    flex: 0 0 auto;
  }

  .platform-switch {
    margin-left: auto;
  }

  .platform-tab {
    padding: 5px 8px;
  }

  .platform-tab b {
    display: none;
  }

  .top-add {
    display: none;
  }

  .menu-add {
    display: flex;
  }
}
</style>
