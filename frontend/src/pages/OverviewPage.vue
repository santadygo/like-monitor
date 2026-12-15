<script setup>
import { computed, ref, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { api } from '../api/client';
import { compact, dateTime, signed } from '../lib/format';
import { VIDEO_METRICS } from '../lib/metrics';
import { useDataStore } from '../stores/data';
import AppIcon from '../components/AppIcon.vue';
import EmptyState from '../components/EmptyState.vue';

const WINDOW_OPTIONS = [
  { value: 1, label: '1 小时' },
  { value: 24, label: '24 小时' },
];

const data = useDataStore();
const windowHours = ref(24);
const windowData = ref(null);
const windowLoading = ref(true);
const windowError = ref('');
const sortKey = ref('interactions');
const sortAsc = ref(false);
const collator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' });
let requestSeq = 0;

const columns = [
  { key: 'nickname', label: '账号', num: false },
  { key: 'videoCount', label: '在榜作品', num: true },
  { key: 'interactions', label: '互动新增', num: true },
  { key: 'digg_delta', label: '点赞', num: true },
  { key: 'comment_delta', label: '评论', num: true },
  { key: 'share_delta', label: '分享', num: true },
  { key: 'collect_delta', label: '收藏', num: true },
  { key: 'follower_delta', label: '粉丝 Δ', num: true },
  { key: 'interactive_fans_30d', label: '30日互动粉丝', num: true },
  { key: 'lastCollectedAt', label: '最后采集', num: false },
];

const timeline = computed(() => windowData.value?.timeline);
const summary = computed(() => timeline.value?.summary || {});
const interactionTotal = computed(() => VIDEO_METRICS.reduce(
  (total, metric) => total + Number(summary.value[metric.key] || 0),
  0,
));
const accountCount = computed(() => timeline.value?.accounts?.length ?? data.accounts.length);
const lastSnapshotAt = computed(() => summary.value.last_snapshot_at);

function sortValue(row, key) {
  if (key === 'nickname') return row.nickname || '';
  if (key === 'lastCollectedAt') return Date.parse(row.lastCollectedAt || '') || 0;
  if (key === 'videoCount') return Number(row.videoCount || 0);
  if (key === 'interactions') return Number(row.interactions || 0);
  if (key === 'interactive_fans_30d') {
    const value = row.appMetricValue;
    return value == null ? -1 : Number(value);
  }
  return Number(row.totals?.[key] || 0);
}

const rows = computed(() => {
  const byId = new Map(data.accounts.map((account) => [Number(account.id), account]));
  const key = sortKey.value;
  const direction = sortAsc.value ? 1 : -1;
  return (timeline.value?.accounts || [])
    .map((row) => {
      const account = byId.get(Number(row.id)) || {};
      const totals = row.totals || {};
      return {
        ...row,
        totals,
        videoCount: account.videos?.length || 0,
        lastCollectedAt: account.last_collected_at,
        appMetricValue: account.app_metrics?.latest?.interactive_fans_30d ?? null,
        interactions: Number(row.interactions || 0),
      };
    })
    .sort((left, right) => {
      const a = sortValue(left, key);
      const b = sortValue(right, key);
      const result = typeof a === 'string' || typeof b === 'string'
        ? collator.compare(a, b)
        : a - b;
      return result * direction
        || collator.compare(left.nickname || '', right.nickname || '')
        || Number(left.id) - Number(right.id);
    });
});

function toggleSort(key) {
  if (sortKey.value === key) {
    sortAsc.value = !sortAsc.value;
    return;
  }
  sortKey.value = key;
  sortAsc.value = key === 'nickname' || key === 'lastCollectedAt';
}

function sortMark(key) {
  if (sortKey.value !== key) return '↕';
  return sortAsc.value ? '↑' : '↓';
}

function ariaSort(key) {
  if (sortKey.value !== key) return 'none';
  return sortAsc.value ? 'ascending' : 'descending';
}

function signedCompact(value) {
  const n = Number(value || 0);
  if (!n) return '0';
  return n > 0 ? `+${compact(n)}` : `−${compact(Math.abs(n))}`;
}

function signedExact(value) {
  const n = Number(value || 0);
  return n ? signed(n) : '0';
}

function tone(value) {
  const n = Number(value || 0);
  return n < 0 ? 'negative' : n > 0 ? 'positive' : 'faint';
}

async function loadWindow(hours) {
  const seq = ++requestSeq;
  windowLoading.value = true;
  windowError.value = '';
  try {
    const result = await api.insights(hours);
    if (seq === requestSeq) windowData.value = result;
  } catch (error) {
    if (seq === requestSeq) windowError.value = error.message || '窗口数据读取失败';
  } finally {
    if (seq === requestSeq) windowLoading.value = false;
  }
}

async function refreshAll() {
  await data.refresh();
  await loadWindow(windowHours.value);
}

watch(windowHours, (value) => loadWindow(value), { immediate: true });
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div class="title-block">
        <h1>总览</h1>
        <small class="faint">账号 · 作品互动与粉丝增量</small>
      </div>
      <div class="head-actions">
        <RouterLink class="btn" to="/reports"><AppIcon name="report" :size="14" />报告</RouterLink>
        <button class="btn primary" :disabled="data.refreshing || windowLoading" @click="refreshAll">
          <AppIcon name="refresh" :size="14" class="icon" :class="{ spinning: data.refreshing || windowLoading }" />刷新
        </button>
      </div>
    </header>

    <section class="window-bar">
      <span class="window-label">统计窗口</span>
      <div class="window-chips">
        <button
          v-for="option in WINDOW_OPTIONS"
          :key="option.value"
          class="chip"
          :class="{ active: windowHours === option.value }"
          @click="windowHours = option.value"
        >{{ option.label }}</button>
      </div>
      <span class="window-note faint">
        按小时桶<template v-if="lastSnapshotAt"> · 截至 {{ dateTime(lastSnapshotAt) }}</template>
      </span>
    </section>

    <!-- 全部指标汇总 -->
    <div class="stat-line">
      <span class="stat"><small>账号</small><b class="mono">{{ accountCount }}</b></span>
      <span class="stat"><small>互动新增</small><b class="mono" :class="tone(interactionTotal)">{{ signedCompact(interactionTotal) }}</b></span>
      <span v-for="metric in VIDEO_METRICS" :key="metric.key" class="stat">
        <small>{{ metric.label }}</small>
        <b class="mono" :class="tone(summary[metric.key])">{{ signedCompact(summary[metric.key]) }}</b>
      </span>
      <span class="stat">
        <small>粉丝 Δ</small>
        <b class="mono" :class="tone(summary.follower_delta)">{{ signedCompact(summary.follower_delta) }}</b>
      </span>
      <span class="stat alert"><RouterLink to="/signals"><small>异常</small><b class="mono">{{ data.insights?.anomalies?.length || 0 }}</b></RouterLink></span>
    </div>

    <!-- 全部账号明细 -->
    <section class="panel">
      <header class="panel-head">
        <div>
          <h2>账号增量</h2>
          <small class="faint">共 {{ rows.length }} 个账号，按互动新增降序</small>
          <small class="faint scroll-hint">左右滑动表格查看全部指标</small>
        </div>
        <RouterLink class="btn compact ghost" to="/analysis">分析</RouterLink>
      </header>

      <div v-if="windowError" class="window-error">
        <span>{{ windowError }}</span>
        <button class="btn compact" @click="loadWindow(windowHours)">重试</button>
      </div>
      <div v-if="windowLoading && !rows.length" class="loading">正在汇总{{ windowHours }}小时增量…</div>
      <div v-else-if="rows.length" class="table-scroll overview-scroll">
        <table class="data-table overview-table">
          <thead>
            <tr>
              <th
                v-for="column in columns"
                :key="column.key"
                :class="{ num: column.num }"
                :aria-sort="ariaSort(column.key)"
              >
                <button type="button" @click="toggleSort(column.key)">
                  {{ column.label }}
                  <span class="sort-mark" :class="{ active: sortKey === column.key }">{{ sortMark(column.key) }}</span>
                </button>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.id">
              <td>
                <RouterLink :to="`/analysis/${row.id}`">{{ row.nickname }}</RouterLink>
                <small class="block faint">
                  {{ row.group_name || '未分组' }}<template v-if="row.enabled === 0"> · 已暂停</template>
                </small>
              </td>
              <td class="num mono">{{ row.videoCount }}</td>
              <td class="num mono" :class="tone(row.interactions)">{{ signedExact(row.interactions) }}</td>
              <td class="num mono" :class="tone(row.totals.digg_delta)">{{ signedExact(row.totals.digg_delta) }}</td>
              <td class="num mono" :class="tone(row.totals.comment_delta)">{{ signedExact(row.totals.comment_delta) }}</td>
              <td class="num mono" :class="tone(row.totals.share_delta)">{{ signedExact(row.totals.share_delta) }}</td>
              <td class="num mono" :class="tone(row.totals.collect_delta)">{{ signedExact(row.totals.collect_delta) }}</td>
              <td class="num mono" :class="tone(row.totals.follower_delta)">{{ signedExact(row.totals.follower_delta) }}</td>
              <td class="num mono">
                <template v-if="row.appMetricValue != null">{{ compact(row.appMetricValue) }}</template>
                <span v-else class="faint">—</span>
              </td>
              <td class="faint">{{ dateTime(row.lastCollectedAt) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState v-else-if="!windowError" title="还没有账号" detail="点击右上角「添加账号」开始观测。" />
      <footer class="panel-foot">
        <small class="faint">
          每账号统计最新 {{ data.overview?.config?.top_n || 3 }} 条作品 · 增量按小时桶，首条快照作基线 · 粉丝跨口径不计增量 · 「30日互动粉丝」为抖音 App 粉丝页截图录入
        </small>
      </footer>
    </section>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.title-block {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.page-head h1 {
  margin: 0;
  font-size: 20px;
}

.head-actions {
  display: flex;
  gap: 8px;
}

.window-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 7px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--panel-2);
}

.window-label {
  color: var(--ink-faint);
  font-size: 11px;
}

.window-chips {
  display: flex;
  gap: 5px;
}

.window-note {
  font-size: 10.5px;
  margin-left: auto;
}

.stat-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0;
  padding: 8px 6px;
  border-radius: var(--radius);
  background: var(--panel-2);
  border: 1px solid var(--line);
}

.stat {
  display: flex;
  align-items: baseline;
  gap: 7px;
  padding: 2px 14px;
  border-left: 1px solid var(--line);
  white-space: nowrap;
}

.stat:first-child {
  border-left: none;
}

.stat small {
  color: var(--ink-faint);
  font-size: 11px;
}

.stat b {
  font-size: 16px;
  font-weight: 650;
}

.stat.alert a {
  display: flex;
  align-items: baseline;
  gap: 7px;
  color: var(--danger);
}

.stat.alert a:hover b {
  text-decoration: underline;
}

.stat.alert b {
  color: var(--danger);
}

.block {
  display: block;
  font-size: 10.5px;
}

.scroll-hint {
  display: none;
}

.overview-scroll {
  max-height: min(68vh, 740px);
  overflow: auto;
}

.overview-table {
  min-width: 980px;
}

.overview-table th button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: inherit;
  font: inherit;
  letter-spacing: inherit;
  text-transform: inherit;
  white-space: nowrap;
}

.overview-table th button:hover {
  color: var(--mint);
}

.sort-mark {
  width: 9px;
  color: var(--ink-faint);
  font-size: 9px;
  line-height: 1;
  opacity: 0.55;
}

.sort-mark.active {
  color: var(--mint);
  opacity: 1;
}

.overview-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: #f4f7fb;
}

.window-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  border-bottom: 1px solid var(--line);
  color: var(--danger);
  font-size: 12px;
}

@media (max-width: 900px) {
  .page-head {
    align-items: flex-start;
  }

  .head-actions {
    width: 100%;
  }

  .head-actions .btn {
    flex: 1;
  }

  .window-note {
    width: 100%;
    margin-left: 0;
  }

  .scroll-hint {
    display: block;
    margin-top: 2px;
  }

  .stat {
    padding: 2px 10px;
  }

  .stat b {
    font-size: 14px;
  }
}
</style>
