<script setup>
import { computed, ref, watch } from 'vue';
import { api, download } from '../api/client';
import { accountStatus, compact, dateTime, deltaOf, number, publishedAt, signed, videoTitle } from '../lib/format';
import {
  ACCOUNT_METRICS,
  VIDEO_SCOPE_METRICS,
  bucketVideoIncrements,
  cumulative,
  sumSeries,
  sumValues,
  zeroSeries,
} from '../lib/metrics';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import AppIcon from './AppIcon.vue';
import AreaChart from './AreaChart.vue';
import EmptyState from './EmptyState.vue';

const props = defineProps({
  accountId: { type: Number, default: null },
});
const emit = defineEmits(['close']);

const data = useDataStore();
const ui = useUiStore();

const followers = ref([]);
const historyLoading = ref(false);
const historyHours = ref(24);
const followerMode = ref('delta');
const followerChart = ref('bar');
const allVideos = ref([]);
const busy = ref(false);

const curveTimeline = ref(null);
const curveLoading = ref(false);
const curveError = ref('');
const curveScope = ref('account');
const curveMetric = ref('total');
const curveMode = ref('hourly');
const curveChart = ref('bar');
const videoSnapshots = ref([]);
const videoLoading = ref(false);
const videoError = ref('');
const videoCache = new Map();
let videoSeq = 0;

const account = computed(() => {
  const id = Number(props.accountId);
  return data.accounts.find((item) => Number(item.id) === id) || null;
});

const status = computed(() => (account.value ? accountStatus(account.value) : ['pending', '待采集']));
const localCollectEnabled = computed(() => data.overview?.config?.collect_enabled !== false);
const videoCount = computed(() => (
  Number(account.value?.all_videos_count ?? allVideos.value.length ?? 0)
));

const followerSeries = computed(() => {
  const exact = followers.value.filter((snap) => snap.source === 'douyin_web');
  const rows = exact.length >= 2 ? exact : followers.value;
  return rows.map((snap) => Number(snap.follower_count || 0));
});

const followerLabels = computed(() => {
  const exact = followers.value.filter((snap) => snap.source === 'douyin_web');
  const rows = exact.length >= 2 ? exact : followers.value;
  return rows.map((snap) => dateTime(snap.collected_at));
});

const followerChartValues = computed(() => {
  if (followerMode.value === 'cumulative') return followerSeries.value;
  return followerSeries.value.slice(1).map((value, index) => value - followerSeries.value[index]);
});

const followerChartLabels = computed(() => (
  followerMode.value === 'cumulative' ? followerLabels.value : followerLabels.value.slice(1)
));

const followerHasChart = computed(() => (
  followerMode.value === 'delta'
    ? followerChartValues.value.length > 0
    : followerSeries.value.length >= 2
));

const videos = computed(() => (
  allVideos.value.length ? allVideos.value : (account.value?.videos || [])
));

const videoSortKey = ref('create_time');
const videoSortDir = ref('desc');
const titleCollator = new Intl.Collator('zh-CN', { numeric: true, sensitivity: 'base' });

function videoSortValue(video, key) {
  switch (key) {
    case 'title':
      return videoTitle(video);
    case 'create_time':
      return Number(video.create_time || 0);
    case 'digg_count':
      return Number(video.latest?.digg_count ?? 0);
    case 'comment_count':
      return Number(video.latest?.comment_count ?? 0);
    case 'share_count':
      return Number(video.latest?.share_count ?? 0);
    case 'collect_count':
      return Number(video.latest?.collect_count ?? 0);
    case 'digg_delta':
      return deltaOf(video.latest, video.previous, 'digg_count');
    case 'snapshot_count':
      return Number(video.snapshot_count || 0);
    default:
      return null;
  }
}

const sortedVideos = computed(() => {
  const key = videoSortKey.value;
  const direction = videoSortDir.value === 'asc' ? 1 : -1;
  return [...videos.value].sort((left, right) => {
    const a = videoSortValue(left, key);
    const b = videoSortValue(right, key);
    if (a == null && b == null) return 0;
    if (a == null) return 1;
    if (b == null) return -1;
    const result = typeof a === 'string'
      ? titleCollator.compare(a, b)
      : a - b;
    if (result !== 0) return result * direction;
    return Number(right.create_time || 0) - Number(left.create_time || 0);
  });
});

function toggleVideoSort(key) {
  if (videoSortKey.value === key) {
    videoSortDir.value = videoSortDir.value === 'asc' ? 'desc' : 'asc';
    return;
  }
  videoSortKey.value = key;
  videoSortDir.value = key === 'title' ? 'asc' : 'desc';
}

function videoSortMark(key) {
  if (videoSortKey.value !== key) return '↕';
  return videoSortDir.value === 'asc' ? '↑' : '↓';
}

function videoAriaSort(key) {
  if (videoSortKey.value !== key) return 'none';
  return videoSortDir.value === 'asc' ? 'ascending' : 'descending';
}

const curveRow = computed(() => {
  const id = Number(props.accountId);
  return (curveTimeline.value?.accounts || []).find((item) => Number(item.id) === id) || null;
});

const accountSeries = computed(() => {
  const hours = Math.max(1, Number(curveTimeline.value?.hours || 24));
  const series = curveRow.value?.series || {};
  return {
    ...zeroSeries(hours),
    ...series,
    total: sumSeries(series),
  };
});

const selectedVideo = computed(() =>
  videos.value.find((video) => String(video.aweme_id) === String(curveScope.value)) || null,
);

const videoSeries = computed(() => {
  const hours = Math.max(1, Number(curveTimeline.value?.hours || 24));
  const empty = { ...zeroSeries(hours), total: Array.from({ length: hours }, () => 0) };
  if (!selectedVideo.value || !curveTimeline.value || videoSnapshots.value.length < 2) return empty;
  return bucketVideoIncrements(videoSnapshots.value, curveTimeline.value).series;
});

const activeSeries = computed(() =>
  curveScope.value === 'account' ? accountSeries.value : videoSeries.value,
);

const curveMetrics = computed(() =>
  curveScope.value === 'account' ? ACCOUNT_METRICS : VIDEO_SCOPE_METRICS,
);

const selectedMetric = computed(() =>
  curveMetrics.value.find((metric) => metric.key === curveMetric.value) || curveMetrics.value[0],
);

const metricTotals = computed(() => {
  const totals = {};
  for (const metric of curveMetrics.value) {
    const values = metric.key === 'total' ? activeSeries.value.total : activeSeries.value[metric.key];
    totals[metric.key] = sumValues(values);
  }
  return totals;
});

const rawCurveValues = computed(() => {
  const key = selectedMetric.value.key;
  const values = key === 'total' ? activeSeries.value.total : activeSeries.value[key];
  return values || [];
});

const chartValues = computed(() =>
  curveMode.value === 'cumulative' ? cumulative(rawCurveValues.value) : rawCurveValues.value,
);

const chartHasData = computed(() => rawCurveValues.value.some((value) => Number(value) !== 0));

const curveScopeLabel = computed(() =>
  curveScope.value === 'account' ? '账号合计' : (videoTitle(selectedVideo.value || {})),
);

const headerFollowerDelta = computed(() =>
  curveTimeline.value ? sumValues(accountSeries.value.follower_delta) : null,
);

const appMetric = computed(() => account.value?.app_metrics || null);
const appMetricLatest = computed(() => appMetric.value?.latest || null);
const appMetricHistory = computed(() => [...(appMetric.value?.entries || [])].reverse());
const appMetricSeries = computed(() =>
  (appMetric.value?.entries || [])
    .map((entry) => entry.interactive_fans_30d)
    .filter((value) => value != null)
    .map(Number),
);
const appMetricLabels = computed(() =>
  (appMetric.value?.entries || [])
    .filter((entry) => entry.interactive_fans_30d != null)
    .map((entry) => dateTime(entry.captured_at)),
);

async function loadCurveTimeline() {
  curveLoading.value = true;
  curveError.value = '';
  try {
    const current = data.insights?.timeline;
    curveTimeline.value = current && Number(current.hours) === 24
      ? current
      : (await api.insights(24)).timeline;
  } catch (error) {
    curveError.value = error.message || '账号曲线读取失败';
  } finally {
    curveLoading.value = false;
  }
}

async function loadVideoSnapshots(awemeId) {
  const key = String(awemeId);
  if (!key || key === 'account') return;
  const seq = ++videoSeq;
  videoError.value = '';
  if (videoCache.has(key)) {
    videoSnapshots.value = videoCache.get(key);
    videoLoading.value = false;
    return;
  }
  videoLoading.value = true;
  try {
    const result = await api.snapshots(key);
    if (seq !== videoSeq) return;
    const snapshots = result.snapshots || [];
    videoCache.set(key, snapshots);
    videoSnapshots.value = snapshots;
  } catch (error) {
    if (seq !== videoSeq) return;
    videoError.value = error.message || '作品快照读取失败';
    videoSnapshots.value = [];
  } finally {
    if (seq === videoSeq) videoLoading.value = false;
  }
}

function selectVideoCurve(video) {
  curveScope.value = String(video.aweme_id);
  curveMetric.value = 'total';
  requestAnimationFrame(() => {
    document.querySelector('.trend-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
}

function isSelectedVideo(video) {
  return String(curveScope.value) === String(video.aweme_id);
}

function retryCurve() {
  if (curveError.value) loadCurveTimeline();
  else if (curveScope.value !== 'account') loadVideoSnapshots(curveScope.value);
}

watch(
  () => props.accountId,
  async (id) => {
    followers.value = [];
    allVideos.value = [];
    followerMode.value = 'delta';
    followerChart.value = 'bar';
    curveTimeline.value = null;
    curveScope.value = 'account';
    curveMetric.value = 'total';
    curveMode.value = 'hourly';
    curveChart.value = 'bar';
    videoSortKey.value = 'create_time';
    videoSortDir.value = 'desc';
    videoSeq += 1;
    videoSnapshots.value = [];
    videoLoading.value = false;
    videoError.value = '';
    curveError.value = '';
    if (!id) return;
    await Promise.all([loadHistory(), loadVideos(), loadCurveTimeline()]);
  },
  { immediate: true },
);

watch(historyHours, loadHistory);

watch(curveScope, (value) => {
  videoError.value = '';
  if (value === 'account') {
    videoSeq += 1;
    videoSnapshots.value = [];
    videoLoading.value = false;
    return;
  }
  if (curveMetric.value === 'follower_delta') curveMetric.value = 'total';
  loadVideoSnapshots(value);
});

async function loadHistory() {
  if (!account.value) return;
  historyLoading.value = true;
  try {
    const result = await api.followers(account.value.id, historyHours.value);
    followers.value = result.snapshots || [];
  } catch {
    followers.value = [];
  } finally {
    historyLoading.value = false;
  }
}

async function loadVideos() {
  if (!account.value) return;
  const id = account.value.id;
  allVideos.value = account.value.all_videos || account.value.videos || [];
  try {
    const result = await api.accountVideos(id);
    if (account.value?.id === id) {
      if (result.videos?.length) allVideos.value = result.videos;
      if (result.total != null) account.value.all_videos_count = Number(result.total);
    }
  } catch {
    // 保底使用 dashboard 自带的最新作品列表。
  }
}

function openVideo(video) {
  const latest = video.latest || {};
  const previous = video.previous || {};
  const interactions = ['digg_count', 'comment_count', 'share_count', 'collect_count']
    .reduce((sum, key) => sum + Math.max(0, Number(latest[key] || 0) - Number(previous[key] || 0)), 0);
  ui.videoDetail = {
    aweme_id: video.aweme_id,
    title: video.title,
    account_name: account.value?.nickname || '',
    account_id: account.value?.id,
    create_time: video.create_time,
    share_url: video.share_url,
    interactions_24h: interactions,
  };
}

async function collectOne() {
  if (!account.value) return;
  busy.value = true;
  try {
    const result = await data.run(() => api.collect({ account_id: account.value.id }));
    ui.notify(result.message || '已触发采集');
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    busy.value = false;
  }
}

async function toggleEnabled() {
  if (!account.value) return;
  const enabled = account.value.enabled === 0;
  busy.value = true;
  try {
    await data.run(() => api.setEnabled(account.value.id, enabled));
    ui.notify(enabled ? '已恢复采集' : '已暂停采集');
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    busy.value = false;
  }
}

async function exportOne() {
  if (!account.value) return;
  try {
    const blob = await api.exportCsv(account.value.id);
    download(blob, `panel-metrics-${account.value.id}.csv`);
    ui.notify('CSV 已导出');
  } catch (error) {
    ui.notify(error.message, 'error');
  }
}

async function removeAccount() {
  if (!account.value) return;
  const id = account.value.id;
  const ok = await ui.confirm({
    title: '删除账号',
    detail: `将删除「${account.value.nickname || account.value.sec_uid}」及其全部快照历史，操作不可恢复。`,
    action: '删除',
  });
  if (!ok) return;
  busy.value = true;
  try {
    await data.run(() => api.removeAccount(id));
    ui.notify('账号已删除');
    emit('close');
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="account" class="drawer-backdrop" @click.self="emit('close')">
      <aside class="account-drawer" role="dialog" aria-modal="true" aria-label="账号详情">
        <section class="panel head-bar">
          <div class="ident">
            <button class="back" aria-label="关闭账号详情" @click="emit('close')">←</button>
            <span class="avatar">{{ (account.nickname || '?').slice(0, 1) }}</span>
            <div class="ident-text">
              <h1>{{ account.nickname || '待采集账号' }}</h1>
              <small class="mono faint">{{ account.sec_uid }}</small>
            </div>
          </div>

          <div class="inline-stats">
            <span class="istat">
              <small>粉丝</small>
              <b class="mono">{{ account.followers?.latest?.follower_count == null ? '—' : number(account.followers.latest.follower_count) }}</b>
            </span>
            <span class="istat">
              <small>30日互动粉丝</small>
              <b class="mono" :class="appMetricLatest ? '' : 'faint'">{{ appMetricLatest?.interactive_fans_30d == null ? '—' : compact(appMetricLatest.interactive_fans_30d) }}</b>
            </span>
            <span class="istat">
              <small>24h 粉丝Δ</small>
              <b class="mono" :class="headerFollowerDelta == null ? 'faint' : headerFollowerDelta < 0 ? 'negative' : 'positive'">
                {{ headerFollowerDelta == null ? '—' : signed(headerFollowerDelta) }}
              </b>
            </span>
            <span class="istat">
              <small>作品</small>
              <b class="mono">{{ videoCount }}</b>
            </span>
            <span class="istat">
              <small>快照</small>
              <b class="mono">{{ account.followers?.snapshot_count || 0 }}</b>
            </span>
            <span class="istat">
              <small>采集</small>
              <b class="mono">{{ dateTime(account.last_collected_at) }}</b>
            </span>
            <span class="istat">
              <small>分组</small>
              <b>{{ account.group_name || '未分组' }}</b>
            </span>
            <span class="pill" :class="status[0]">{{ status[1] }}</span>
          </div>

          <div class="head-actions">
            <button v-if="!data.readonly && localCollectEnabled" class="btn primary" :disabled="busy" @click="collectOne">
              <AppIcon name="play" :size="14" />采集
            </button>
            <button v-if="!data.readonly" class="btn" @click="ui.metaAccount = account">
              <AppIcon name="edit" :size="14" />归档
            </button>
            <button class="btn ghost" @click="exportOne">
              <AppIcon name="download" :size="14" />CSV
            </button>
            <button v-if="!data.readonly" class="btn ghost" :disabled="busy" @click="toggleEnabled">
              {{ account.enabled === 0 ? '恢复' : '暂停' }}
            </button>
            <button v-if="!data.readonly && localCollectEnabled" class="btn danger" :disabled="busy" @click="removeAccount">
              <AppIcon name="trash" :size="14" />
            </button>
            <a class="btn ghost" :href="account.profile_url" target="_blank" rel="noreferrer">抖音 ↗</a>
          </div>
        </section>

        <section class="panel trend-panel">
          <header class="panel-head trend-head">
            <div>
              <h2>增量趋势</h2>
              <small class="faint">近 24 小时 · 按小时桶 · {{ curveMode === 'cumulative' ? '累计总量' : '按小时增量' }} · {{ curveChart === 'bar' ? '柱形图' : '折线图' }}</small>
            </div>
            <div class="trend-controls">
              <select v-model="curveScope" :disabled="curveLoading">
                <option value="account">账号合计</option>
                <option v-for="video in videos" :key="video.aweme_id" :value="String(video.aweme_id)">
                  {{ videoTitle(video) }}
                </option>
              </select>
              <div class="mode-chips">
                <button class="chip" :class="{ active: curveMode === 'cumulative' }" @click="curveMode = 'cumulative'">累计</button>
                <button class="chip" :class="{ active: curveMode === 'hourly' }" @click="curveMode = 'hourly'" title="按小时桶的增量">增量</button>
              </div>
              <div class="mode-chips chart-chips">
                <button class="chip" :class="{ active: curveChart === 'line' }" @click="curveChart = 'line'">折线</button>
                <button class="chip" :class="{ active: curveChart === 'bar' }" @click="curveChart = 'bar'">柱形</button>
              </div>
            </div>
          </header>

          <div class="metric-tabs">
            <button
              v-for="metric in curveMetrics"
              :key="metric.key"
              class="chip metric-tab"
              :class="{ active: curveMetric === metric.key }"
              @click="curveMetric = metric.key"
            >
              <span>{{ metric.label }}</span>
              <b class="mono" :class="metricTotals[metric.key] < 0 ? 'negative' : metricTotals[metric.key] > 0 ? 'positive' : 'faint'">
                {{ metricTotals[metric.key] ? signed(metricTotals[metric.key]) : '0' }}
              </b>
            </button>
          </div>

          <div v-if="curveLoading || videoLoading" class="loading">正在汇总增量曲线…</div>
          <div v-else-if="curveError || videoError" class="trend-error">
            <span>{{ curveError || videoError }}</span>
            <button class="btn compact" @click="retryCurve">重试</button>
          </div>
          <AreaChart
            v-else-if="chartValues.length && chartHasData"
            :values="chartValues"
            :labels="curveTimeline?.labels || []"
            :height="235"
            :color="selectedMetric.color"
            :type="curveChart"
            :mode="curveMode === 'hourly' ? 'delta' : 'level'"
          />
          <EmptyState
            v-else
            title="暂无增量"
            detail="窗口内没有可绘制的增量，或作品快照不足两次。"
          />
          <footer class="panel-foot">
            <span>{{ curveScopeLabel }} · {{ selectedMetric.label }}</span>
            <span class="faint">账号合计按在榜作品；互动合计 = 点赞 + 评论 + 分享 + 收藏；粉丝单独计量</span>
          </footer>
        </section>

        <section v-if="appMetric" class="panel app-metric-panel">
          <header class="panel-head">
            <div>
              <h2>30日互动粉丝</h2>
              <small class="faint">抖音 App 个人主页 → 粉丝页 · 截图/人工录入 · 数据 48 小时内更新</small>
            </div>
            <span class="pill">{{ appMetric.count }} 次记录</span>
          </header>

          <div class="app-metric-grid">
            <div class="app-metric-hero">
              <small>最新值</small>
              <b class="mono">{{ appMetricLatest?.interactive_fans_30d == null ? '—' : number(appMetricLatest.interactive_fans_30d) }}</b>
              <span class="faint">{{ dateTime(appMetricLatest?.captured_at) }}</span>
              <span v-if="appMetric.delta != null" class="mono" :class="appMetric.delta < 0 ? 'negative' : 'positive'">
                较上次 {{ signed(appMetric.delta) }}
              </span>
            </div>
            <div class="app-metric-side">
              <span><small>粉丝指数</small><b class="mono">{{ appMetricLatest?.fans_index == null ? '—' : compact(appMetricLatest.fans_index) }}</b></span>
              <span><small>来源</small><b>{{ appMetricLatest?.source === 'app_screenshot' ? 'App 截图' : (appMetricLatest?.source || '—') }}</b></span>
            </div>
            <div v-if="appMetricSeries.length >= 2" class="app-metric-chart">
              <AreaChart
                :values="appMetricSeries"
                :labels="appMetricLabels"
                :height="180"
                color="#d9487a"
                type="line"
                mode="level"
              />
            </div>
            <div v-else class="app-metric-empty faint">
              目前只有一次记录，累计到两次后即可看到 30 日互动粉丝趋势。
            </div>
          </div>

          <div v-if="appMetricHistory.length > 1" class="table-scroll app-metric-history">
            <table class="data-table">
              <thead>
                <tr><th>记录时间</th><th class="num">30日互动粉丝</th><th class="num">粉丝指数</th><th>来源</th></tr>
              </thead>
              <tbody>
                <tr v-for="entry in appMetricHistory" :key="entry.captured_at">
                  <td class="mono">{{ dateTime(entry.captured_at) }}</td>
                  <td class="num mono">{{ entry.interactive_fans_30d == null ? '—' : number(entry.interactive_fans_30d) }}</td>
                  <td class="num mono">{{ entry.fans_index == null ? '—' : number(entry.fans_index) }}</td>
                  <td class="faint">{{ entry.source === 'app_screenshot' ? 'App 截图' : entry.source }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <footer class="panel-foot">
            <span class="faint">该指标仅抖音 App 粉丝页可见，公开网页接口不返回，因此按截图录入维护。</span>
          </footer>
        </section>

        <div class="detail-grid">
          <section class="panel">
            <header class="panel-head">
              <div>
                <h2>粉丝增长</h2>
                <small class="faint">
                  {{ followerMode === 'cumulative' ? '累计粉丝数' : '相邻采样点增量' }} · {{ followerChart === 'bar' ? '柱形图' : '折线图' }}
                </small>
              </div>
              <select v-model="historyHours" :disabled="historyLoading">
                <option :value="0">全部历史</option>
                <option :value="24">近 24 小时</option>
                <option :value="168">近 7 天</option>
                <option :value="720">近 30 天</option>
              </select>
            </header>
            <div class="follower-modes">
              <div class="mode-chips">
                <button class="chip" :class="{ active: followerMode === 'cumulative' }" @click="followerMode = 'cumulative'">累计</button>
                <button class="chip" :class="{ active: followerMode === 'delta' }" @click="followerMode = 'delta'" title="相邻采样点的粉丝差值">增量</button>
              </div>
              <div class="mode-chips">
                <button class="chip" :class="{ active: followerChart === 'line' }" @click="followerChart = 'line'">折线</button>
                <button class="chip" :class="{ active: followerChart === 'bar' }" @click="followerChart = 'bar'">柱形</button>
              </div>
            </div>
            <div v-if="historyLoading" class="loading">正在读取历史…</div>
            <AreaChart
              v-else-if="followerHasChart"
              :values="followerChartValues"
              :labels="followerChartLabels"
              :height="210"
              color="#2f6fe4"
              :type="followerChart"
              :mode="followerMode === 'delta' ? 'delta' : 'level'"
            />
            <EmptyState v-else title="历史不足" detail="至少两个采样点才能画出轨迹。" />
            <footer class="panel-foot">
              <span>{{ followerSeries.length }} 个采样点 · {{ followerMode === 'delta' ? '增量合计' : '累计值' }}</span>
              <span class="faint">优先精确口径（douyin_web），跨口径不计增量</span>
            </footer>
          </section>

          <section class="panel">
            <header class="panel-head">
              <h2>最新作品</h2>
              <small class="faint">全部在库作品 · 点击表头排序 · 点击行看快照，「曲线」切换上方图</small>
            </header>
            <div v-if="videos.length" class="table-scroll">
              <table class="data-table works-table">
                <thead>
                  <tr>
                    <th :aria-sort="videoAriaSort('create_time')">
                      <button class="sort-btn" title="按发布时间排序" @click="toggleVideoSort('create_time')">
                        作品
                        <span class="sort-mark" :class="{ active: videoSortKey === 'create_time' }">{{ videoSortMark('create_time') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('digg_count')">
                      <button class="sort-btn" title="按点赞数排序" @click="toggleVideoSort('digg_count')">
                        点赞
                        <span class="sort-mark" :class="{ active: videoSortKey === 'digg_count' }">{{ videoSortMark('digg_count') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('comment_count')">
                      <button class="sort-btn" title="按评论数排序" @click="toggleVideoSort('comment_count')">
                        评论
                        <span class="sort-mark" :class="{ active: videoSortKey === 'comment_count' }">{{ videoSortMark('comment_count') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('share_count')">
                      <button class="sort-btn" title="按分享数排序" @click="toggleVideoSort('share_count')">
                        分享
                        <span class="sort-mark" :class="{ active: videoSortKey === 'share_count' }">{{ videoSortMark('share_count') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('collect_count')">
                      <button class="sort-btn" title="按收藏数排序" @click="toggleVideoSort('collect_count')">
                        收藏
                        <span class="sort-mark" :class="{ active: videoSortKey === 'collect_count' }">{{ videoSortMark('collect_count') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('digg_delta')">
                      <button class="sort-btn" title="按点赞增量排序" @click="toggleVideoSort('digg_delta')">
                        赞Δ
                        <span class="sort-mark" :class="{ active: videoSortKey === 'digg_delta' }">{{ videoSortMark('digg_delta') }}</span>
                      </button>
                    </th>
                    <th class="num" :aria-sort="videoAriaSort('snapshot_count')">
                      <button class="sort-btn" title="按快照数排序" @click="toggleVideoSort('snapshot_count')">
                        快照
                        <span class="sort-mark" :class="{ active: videoSortKey === 'snapshot_count' }">{{ videoSortMark('snapshot_count') }}</span>
                      </button>
                    </th>
                    <th class="num">曲线</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="video in sortedVideos"
                    :key="video.aweme_id"
                    class="video-row"
                    :class="{ selected: isSelectedVideo(video) }"
                    @click="openVideo(video)"
                  >
                    <td>
                      <strong>{{ videoTitle(video) }}</strong>
                      <small class="faint">{{ dateTime(publishedAt(video.create_time)) }}<template v-if="video.is_top"> · 置顶</template></small>
                    </td>
                    <td class="num mono">{{ number(video.latest?.digg_count ?? 0) }}</td>
                    <td class="num mono">{{ number(video.latest?.comment_count ?? 0) }}</td>
                    <td class="num mono">{{ number(video.latest?.share_count ?? 0) }}</td>
                    <td class="num mono">{{ number(video.latest?.collect_count ?? 0) }}</td>
                    <td class="num mono" :class="(deltaOf(video.latest, video.previous, 'digg_count') || 0) < 0 ? 'negative' : 'positive'">
                      {{ deltaOf(video.latest, video.previous, 'digg_count') == null ? '—' : signed(deltaOf(video.latest, video.previous, 'digg_count')) }}
                    </td>
                    <td class="num mono faint">{{ video.snapshot_count || 0 }}</td>
                    <td class="num">
                      <button class="row-curve" @click.stop="selectVideoCurve(video)">查看</button>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <EmptyState v-else title="暂无作品" detail="完成一次采集后出现在这里。" />
          </section>
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: flex;
  justify-content: flex-end;
  background: rgba(23, 43, 77, 0.28);
  backdrop-filter: blur(2px);
}

.account-drawer {
  width: min(860px, 94vw);
  height: 100%;
  overflow-y: auto;
  padding: 14px;
  background: var(--bg-deep);
  border-left: 1px solid var(--line-strong);
  box-shadow: var(--shadow);
}

.head-bar {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px 16px;
  padding: 14px 18px;
}

.ident {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  grid-column: 1;
  grid-row: 1;
}

.back {
  color: var(--ink-faint);
  font-size: 16px;
  padding: 2px 4px;
}

.back:hover {
  color: var(--mint);
}

.avatar {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  background: linear-gradient(135deg, rgba(12, 157, 128, 0.18), rgba(47, 111, 228, 0.16));
  border: 1px solid rgba(12, 157, 128, 0.3);
  color: var(--mint);
  font-weight: 650;
  font-size: 13px;
  flex-shrink: 0;
}

.ident-text {
  min-width: 0;
}

.ident-text h1 {
  margin: 0;
  font-size: 17px;
  line-height: 1.25;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ident-text small {
  font-size: 10px;
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 280px;
}

.inline-stats {
  display: flex;
  align-items: center;
  gap: 10px 16px;
  flex-wrap: wrap;
  grid-column: 1 / -1;
  grid-row: 2;
  padding-top: 10px;
  border-top: 1px solid rgba(23, 43, 77, 0.07);
}

.istat {
  display: flex;
  align-items: baseline;
  gap: 5px;
  white-space: nowrap;
}

.istat small {
  color: var(--ink-faint);
  font-size: 10px;
}

.istat b {
  font-size: 13px;
  font-weight: 600;
}

.head-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  grid-column: 2;
  grid-row: 1;
}

.trend-panel {
  margin-top: 12px;
}

.app-metric-panel {
  margin-top: 12px;
}

.app-metric-grid {
  display: grid;
  grid-template-columns: minmax(180px, 0.8fr) minmax(180px, 0.8fr) minmax(0, 1.4fr);
  gap: 14px;
  align-items: stretch;
  padding: 12px 16px;
}

.app-metric-hero {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 14px;
  border: 1px solid rgba(217, 72, 122, 0.24);
  border-radius: 10px;
  background: rgba(217, 72, 122, 0.06);
}

.app-metric-hero small {
  color: var(--ink-faint);
  font-size: 10px;
}

.app-metric-hero b {
  font-size: 26px;
  line-height: 1.15;
}

.app-metric-side {
  display: flex;
  flex-direction: column;
  gap: 10px;
  justify-content: center;
  padding: 4px 0;
}

.app-metric-side span {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  border-bottom: 1px dashed var(--line);
  padding-bottom: 8px;
}

.app-metric-side small {
  color: var(--ink-faint);
  font-size: 10px;
}

.app-metric-side b {
  font-size: 13px;
}

.app-metric-chart {
  min-width: 0;
}

.app-metric-empty {
  display: flex;
  align-items: center;
  font-size: 12px;
  line-height: 1.6;
}

.app-metric-history {
  padding: 0 16px 8px;
  max-height: 210px;
}

@media (max-width: 760px) {
  .app-metric-grid {
    grid-template-columns: 1fr;
  }
}

.trend-head {
  align-items: flex-start;
  flex-wrap: wrap;
}

.trend-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.trend-controls select {
  max-width: 270px;
  padding: 4px 8px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: var(--panel);
  color: var(--ink);
  font: inherit;
}

.mode-chips {
  display: flex;
  gap: 5px;
}

.follower-modes {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 0 16px 4px;
}

.metric-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  padding: 0 14px 9px;
}

.metric-tab {
  gap: 6px;
}

.metric-tab span {
  color: var(--ink-dim);
}

.metric-tab b {
  font-size: 11px;
  font-weight: 600;
}

.metric-tab.active span,
.metric-tab.active b {
  color: var(--mint);
}

.trend-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 14px;
  color: var(--danger);
  font-size: 12px;
}

.detail-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
  align-items: start;
  margin-top: 12px;
}

.video-row {
  cursor: pointer;
}

.video-row.selected td {
  background: var(--mint-soft);
}

.row-curve {
  padding: 2px 7px;
  border: 1px solid rgba(12, 157, 128, 0.32);
  border-radius: 999px;
  color: var(--mint);
  font-size: 10.5px;
  white-space: nowrap;
}

.row-curve:hover {
  border-color: var(--mint);
  background: var(--mint-soft);
}

.works-table {
  min-width: 720px;
}

.sort-btn {
  cursor: pointer;
  padding: 0;
  border: 0;
  background: none;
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

td small {
  display: block;
  font-size: 10px;
}

td small:not([class]) {
  display: inline;
  color: var(--ink-faint);
  font-size: 10px;
}

@media (max-width: 1100px) {
  .detail-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 900px) {
  .account-drawer {
    width: 100%;
    padding: 10px;
  }

  .head-bar {
    grid-template-columns: 1fr;
    gap: 10px;
    padding: 12px 14px;
  }

  .ident,
  .inline-stats,
  .head-actions {
    grid-column: 1;
    grid-row: auto;
  }

  .head-actions {
    justify-content: flex-start;
  }

  .inline-stats {
    gap: 8px 12px;
  }

  .trend-controls {
    width: 100%;
  }

  .trend-controls select {
    flex: 1;
    min-width: 0;
    max-width: none;
  }
}
</style>
