<script setup>
import { computed, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { accountStatus, compact, dateTime, number, signed } from '../lib/format';
import { useDataStore } from '../stores/data';
import AccountDetail from '../components/AccountDetail.vue';
import AppIcon from '../components/AppIcon.vue';
import AreaChart from '../components/AreaChart.vue';
import EmptyState from '../components/EmptyState.vue';

const data = useDataStore();
const route = useRoute();
const router = useRouter();

const WINDOWS = computed(() => {
  if (data.readonly) return [{ value: 24, label: '24h' }];
  return [
    { value: 6, label: '6h' },
    { value: 24, label: '24h' },
    { value: 168, label: '7天' },
  ];
});

const restoreHours = Number(data.insights?.timeline?.hours || data.compare?.window_hours || 24);
const hours = ref(WINDOWS.value.some((item) => item.value === restoreHours) ? restoreHours : 24);
const metricKey = ref('digg_delta');
const accountId = ref('');
const sortKey = ref('interactions');
const sortAsc = ref(false);
const loading = ref(false);

const timeline = computed(() => data.insights?.timeline);
const metrics = computed(() => timeline.value?.metrics || []);
const metric = computed(() => metrics.value.find((item) => item.key === metricKey.value) || metrics.value[0]);
const values = computed(() => {
  if (!timeline.value) return [];
  if (!accountId.value) return timeline.value.series[metricKey.value] || [];
  return timeline.value.accounts.find((item) => String(item.id) === String(accountId.value))?.series[metricKey.value] || [];
});
const total = computed(() => values.value.reduce((sum, value) => sum + Number(value || 0), 0));

const scopeLabel = computed(() => {
  if (!accountId.value) return '全部账号';
  return data.accounts.find((item) => String(item.id) === String(accountId.value))?.nickname || '全部账号';
});

const rows = computed(() => data.compare?.accounts || []);
const summary = computed(() => data.compare?.summary || {});
const scope = computed(() => data.compare?.stats_scope || {});

const columns = [
  { key: 'nickname', label: '账号', num: false },
  { key: 'status', label: '状态', num: false, sortable: false },
  { key: 'videos', label: '作品', num: true },
  { key: 'interactions', label: '新增互动', num: true },
  { key: 'digg_delta', label: '新增点赞', num: true },
  { key: 'follower_delta', label: '粉丝Δ', num: true },
  { key: 'follower_count', label: '粉丝数', num: true },
  { key: 'interactions_per_10k', label: '万粉互动', num: true },
  { key: 'last_collected_at', label: '最后采集', num: false },
];

const sorted = computed(() => {
  const list = [...rows.value];
  const key = sortKey.value;
  list.sort((a, b) => {
    const av = a[key];
    const bv = b[key];
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === 'string' || typeof bv === 'string') {
      return sortAsc.value
        ? String(av).localeCompare(String(bv), 'zh-CN')
        : String(bv).localeCompare(String(av), 'zh-CN');
    }
    return sortAsc.value ? av - bv : bv - av;
  });
  return list;
});

const selectedId = computed(() => {
  const id = Number(route.params.id);
  return Number.isFinite(id) && id > 0 ? id : null;
});
const selectedAccount = computed(() => data.accounts.find((item) => Number(item.id) === selectedId.value) || null);

watch(hours, async (value) => {
  loading.value = true;
  try {
    await Promise.all([data.loadInsights(value), data.loadCompare(value)]);
  } finally {
    loading.value = false;
  }
});

function toggleSort(column) {
  if (column.sortable === false) return;
  if (sortKey.value === column.key) {
    sortAsc.value = !sortAsc.value;
  } else {
    sortKey.value = column.key;
    sortAsc.value = false;
  }
}

function statusOf(row) {
  const account = data.accounts.find((item) => Number(item.id) === Number(row.id));
  return account ? accountStatus(account) : ['pending', '待采集'];
}

function selectAccount(id) {
  router.push({ name: 'analysis', params: { id } });
}

function closeDetail() {
  router.push({ name: 'analysis' });
}

function refresh() {
  data.refresh();
}
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div class="title-block">
        <h1>分析</h1>
        <small class="faint">趋势、对比与账号详情</small>
      </div>
      <button class="btn primary" :disabled="data.refreshing" @click="refresh">
        <AppIcon name="refresh" :size="14" class="icon" :class="{ spinning: data.refreshing }" />刷新
      </button>
    </header>

    <section class="panel control-panel">
      <div class="control-line">
        <span class="control-label">窗口</span>
        <div class="win-chips">
          <button
            v-for="item in WINDOWS"
            :key="item.value"
            class="chip"
            :class="{ active: hours === item.value }"
            @click="hours = item.value"
          >{{ item.label }}</button>
        </div>

        <label class="select-field">
          <span>账号</span>
          <select v-model="accountId">
            <option value="">全部账号（{{ data.accounts.length }}）</option>
            <option v-for="account in data.accounts" :key="account.id" :value="String(account.id)">
              {{ account.nickname }}
            </option>
          </select>
        </label>

        <label class="select-field">
          <span>指标</span>
          <select v-model="metricKey">
            <option v-for="item in metrics" :key="item.key" :value="item.key">{{ item.label }}</option>
          </select>
        </label>
      </div>
    </section>

    <section class="panel chart-panel">
      <header class="panel-head">
        <div>
          <h2>{{ scopeLabel }} · {{ metric?.label || '互动' }}增量</h2>
          <small class="faint">{{ timeline?.labels?.length || 0 }} 个小时桶 · 每小时增量</small>
        </div>
        <div class="chart-total-wrap">
          <small class="faint">窗口合计</small>
          <strong class="mono chart-total" :class="total < 0 ? 'negative' : 'positive'">{{ signed(total) }}</strong>
        </div>
      </header>

      <div v-if="loading" class="loading">正在重新聚合…</div>
      <AreaChart
        v-else-if="values.length"
        :values="values"
        :labels="timeline.labels"
        :color="metric?.color || '#0c9d80'"
        :height="235"
        type="bar"
        mode="delta"
        :show-delta="false"
      />
      <EmptyState v-else title="暂无可绘制数据" detail="至少两条快照才能形成增量。" />

      <footer class="panel-foot">
        <span>{{ timeline?.labels?.length || 0 }} 个小时桶</span>
        <span class="mono">{{ number(timeline?.summary?.video_snapshots || 0) }} 个作品采样点</span>
        <span class="faint">跨口径粉丝不计增量</span>
      </footer>
    </section>

    <section class="panel matrix-panel">
      <header class="panel-head matrix-head">
        <div>
          <h2>账号矩阵</h2>
          <small class="faint">点击账号行查看粉丝轨迹、作品与采集操作<span class="mobile-only"> · 左右滑动表格</span></small>
        </div>
        <div class="toolbar-stats">
          <span class="tstat"><small>入榜/统计</small><b class="mono">{{ summary.ranked ?? 0 }}/{{ summary.videos ?? 0 }}</b></span>
          <span class="tstat"><small>新增互动</small><b class="mono positive">{{ compact(summary.interactions) }}</b></span>
          <span class="tstat"><small>断档</small><b class="mono">{{ summary.stale ?? 0 }}</b></span>
          <span class="tstat"><small>范围</small><b class="mono">top {{ scope.top_n ?? 3 }} · 宽限 {{ scope.retired_grace_hours ?? 0 }}h</b></span>
        </div>
      </header>

      <div v-if="loading" class="loading">正在切换时间窗口…</div>
      <div v-else-if="sorted.length" class="table-scroll matrix-scroll">
        <table class="data-table matrix-table">
          <thead>
            <tr>
              <th
                v-for="column in columns"
                :key="column.key"
                :class="{ num: column.num, 'col-name': column.key === 'nickname' }"
              >
                <button v-if="column.sortable !== false" @click="toggleSort(column)">
                  {{ column.label }}
                  <span v-if="sortKey === column.key" class="sort-mark">{{ sortAsc ? '↑' : '↓' }}</span>
                </button>
                <span v-else>{{ column.label }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in sorted"
              :key="row.id"
              class="matrix-row"
              :class="{ selected: selectedId === row.id }"
              tabindex="0"
              @click="selectAccount(row.id)"
              @keydown.enter="selectAccount(row.id)"
            >
              <td class="col-name">
                <span class="name-link">{{ row.nickname }}</span>
                <small class="faint">{{ row.group_name || '未分组' }}<template v-if="row.enabled === 0"> · 已暂停</template></small>
              </td>
              <td>
                <span class="pill" :class="statusOf(row)[0]">{{ statusOf(row)[1] }}</span>
              </td>
              <td class="num mono">{{ row.videos }}</td>
              <td class="num mono positive">{{ compact(row.interactions) }}</td>
              <td class="num mono positive">{{ signed(row.digg_delta) }}</td>
              <td class="num mono" :class="row.follower_delta == null ? 'faint' : row.follower_delta < 0 ? 'negative' : 'positive'">
                <template v-if="row.follower_delta == null">—</template>
                <template v-else>{{ signed(row.follower_delta) }}</template>
                <small v-if="row.follower_delta_source === '口径切换'" class="faint"> 口径切换</small>
                <small v-else-if="row.follower_delta_source && row.follower_delta_source !== 'douyin_web'" class="faint"> 估算</small>
              </td>
              <td class="num mono">
                {{ row.follower_count == null ? '—' : number(row.follower_count) }}
                <small v-if="row.follower_source && row.follower_source !== 'douyin_web'" class="faint"> 估算</small>
              </td>
              <td class="num mono">{{ row.interactions_per_10k == null ? '—' : number(row.interactions_per_10k) }}</td>
              <td class="faint">{{ dateTime(row.last_collected_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState
        v-else
        title="暂无对比数据"
        detail="至少完成一轮采集，且窗口内有两个快照点，才能计算增量。"
      />
      <footer class="panel-foot">
        <small class="faint">
          每账号统计最新 {{ scope.top_n ?? 3 }} 条作品，被挤出作品仅在宽限期内保留 · 粉丝跨口径不计增量 · 万粉互动 = 新增互动 ÷ 粉丝数 × 10000
        </small>
      </footer>
    </section>

    <AccountDetail v-if="selectedAccount" :account-id="selectedId" @close="closeDetail" />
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
  gap: 12px;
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

.control-panel {
  padding: 9px 12px;
}

.control-line {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.control-label {
  color: var(--ink-faint);
  font-size: 11px;
}

.win-chips {
  display: flex;
  gap: 5px;
}

.select-field {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--ink-faint);
  font-size: 11px;
}

.select-field select {
  min-width: 130px;
  padding: 4px 8px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--panel);
  color: var(--ink);
  font: inherit;
}

.chart-panel .panel-head {
  align-items: flex-start;
  flex-wrap: wrap;
}

.chart-total-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  flex-shrink: 0;
}

.chart-total-wrap small {
  font-size: 10px;
  letter-spacing: 0.08em;
}

.chart-total {
  font-size: 20px;
  font-weight: 650;
}

.matrix-head {
  align-items: flex-start;
  flex-wrap: wrap;
}

.toolbar-stats {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
}

.tstat {
  display: flex;
  align-items: baseline;
  gap: 6px;
  white-space: nowrap;
}

.tstat small {
  color: var(--ink-faint);
  font-size: 10px;
}

.tstat b {
  font-size: 12.5px;
  font-weight: 600;
}

.matrix-scroll {
  max-height: min(68vh, 700px);
  overflow: auto;
}

.matrix-table {
  min-width: 980px;
}

.matrix-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: #f4f7fb;
}

.matrix-table th.col-name,
.matrix-table td.col-name {
  position: sticky;
  left: 0;
  z-index: 1;
  background: #fbfcfe;
  border-right: 1px solid var(--line);
  min-width: 170px;
}

.matrix-table th.col-name {
  z-index: 3;
  background: #f4f7fb;
}

.matrix-table th button {
  white-space: nowrap;
}

.matrix-row {
  cursor: pointer;
}

.matrix-table tbody tr.matrix-row:hover td {
  background: rgba(12, 157, 128, 0.05);
}

.matrix-table tbody tr.matrix-row:hover td.col-name {
  background: #e7f4f0;
}

.matrix-table tbody tr.selected td {
  background: var(--mint-soft);
}

.matrix-table tbody tr.selected td.col-name {
  background: #dff2ed;
}

.name-link {
  display: block;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}

.name-link:hover {
  color: var(--mint);
}

td small {
  display: block;
  font-size: 10px;
}

@media (max-width: 900px) {
  .page-head {
    align-items: flex-start;
  }

  .control-line {
    align-items: stretch;
    gap: 8px;
  }

  .select-field {
    flex: 1;
    justify-content: space-between;
  }

  .select-field select {
    flex: 1;
    min-width: 0;
  }

  .matrix-head {
    gap: 8px;
  }

  .toolbar-stats {
    gap: 9px;
  }
}
</style>
