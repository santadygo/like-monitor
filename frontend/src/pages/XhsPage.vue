<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { api, download } from '../api/client';
import { accountStatus, compact, dateTime, publishedAt, safeLink, signed } from '../lib/format';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import AppIcon from '../components/AppIcon.vue';
import AreaChart from '../components/AreaChart.vue';
import EmptyState from '../components/EmptyState.vue';

const data = useDataStore();
const ui = useUiStore();

const accounts = ref([]);
const stats = ref({});
const collector = ref({});
const loading = ref(true);
const refreshing = ref(false);
const error = ref('');
const search = ref('');
const statusFilter = ref('all');
const selectedId = ref(null);
const detailOpen = ref(false);
const notes = ref([]);
const snapshots = ref([]);
const notesLoading = ref(false);
const snapshotsLoading = ref(false);
const trendMetric = ref('follower_count');
const exporting = ref(false);
let pollTimer = null;

const STATUS_OPTIONS = [
  { value: 'all', label: '全部' },
  { value: 'ok', label: '正常' },
  { value: 'error', label: '失败' },
  { value: 'paused', label: '已暂停' },
];

const TREND_OPTIONS = [
  { value: 'follower_count', label: '粉丝' },
  { value: 'liked_collected_count', label: '获赞与收藏' },
];

const selectedAccount = computed(() =>
  accounts.value.find((account) => Number(account.id) === Number(selectedId.value)) || null,
);

const filteredAccounts = computed(() => {
  const keyword = search.value.trim().toLowerCase();
  return accounts.value.filter((account) => {
    if (statusFilter.value === 'paused' && account.enabled !== 0) return false;
    if (statusFilter.value === 'ok' && (account.enabled === 0 || account.last_status !== 'ok')) return false;
    if (statusFilter.value === 'error' && account.last_status !== 'error') return false;
    if (!keyword) return true;
    return [account.nickname, account.red_id, account.user_id]
      .some((value) => String(value || '').toLowerCase().includes(keyword));
  });
});

const totalFollowers = computed(() =>
  accounts.value.reduce((sum, account) => sum + Number(account.follower_count || 0), 0),
);
const totalLikedCollected = computed(() =>
  accounts.value.reduce((sum, account) => {
    const value = account.liked_collected_count
      || Number(account.liked_count || 0) + Number(account.collected_count || 0);
    return sum + Number(value || 0);
  }, 0),
);
const totalNotes = computed(() =>
  accounts.value.reduce((sum, account) => sum + Number(account.note_count || 0), 0),
);
const totalPosted = computed(() =>
  accounts.value.reduce((sum, account) => sum + Number(account.posted_count || 0), 0),
);
const noteInteractions = computed(() =>
  notes.value.reduce((sum, note) => {
    const latest = note.latest || {};
    return sum + ['liked_count', 'collected_count', 'comment_count', 'share_count']
      .reduce((inner, key) => inner + Number(latest[key] || 0), 0);
  }, 0),
);
const selectedSnapshotCount = computed(() =>
  notes.value.reduce((sum, note) => sum + Number(note.snapshot_count || 0), 0),
);
const trendOption = computed(() =>
  TREND_OPTIONS.find((option) => option.value === trendMetric.value) || TREND_OPTIONS[0],
);
const trendSeries = computed(() =>
  snapshots.value.map((snapshot) => Number(snapshot[trendMetric.value] || 0)),
);
const trendLabels = computed(() =>
  snapshots.value.map((snapshot) => dateTime(snapshot.collected_at)),
);
const trendDelta = computed(() => {
  if (trendSeries.value.length < 2) return null;
  return trendSeries.value[trendSeries.value.length - 1] - trendSeries.value[0];
});
const trendHasHistory = computed(() => trendSeries.value.length >= 2);

const running = computed(() => Boolean(collector.value.running));
const runLabel = computed(() => collector.value.message || collector.value.progress || '正在采集小红书账号');

function statusOf(account) {
  const [tone, label] = accountStatus(account);
  return { tone, label };
}

function metric(value) {
  return value == null ? '—' : compact(value);
}

function noteLink(note) {
  return safeLink(note.share_url || note.note_url || '');
}

function coverOf(note) {
  // cover_url 常是 HEIC，Chrome/Windows 不一定能显示；优先用 CDN 的 webp/JPG 预览图。
  const images = (note.image_urls || []).filter(Boolean);
  const raw = [...images, note.cover_url]
    .filter(Boolean)
    .find((url) => /nwebp|webp|\.jpe?g|\.png/i.test(String(url)))
    || '';
  if (!raw) return '';
  return `/api/xhs/cover?url=${encodeURIComponent(raw)}`;
}

function openProfile() {
  const url = selectedAccount.value?.profile_url;
  if (url) window.open(url, '_blank');
}

async function loadDetail(accountId = selectedId.value) {
  if (!accountId) {
    notes.value = [];
    snapshots.value = [];
    return;
  }
  notesLoading.value = true;
  snapshotsLoading.value = true;
  try {
    const [notesResult, snapshotsResult] = await Promise.allSettled([
      api.xhsAccountNotes(accountId, 20),
      api.xhsAccountSnapshots(accountId),
    ]);
    if (Number(selectedId.value) !== Number(accountId)) return;
    notes.value = notesResult.status === 'fulfilled' ? (notesResult.value.notes || []) : [];
    snapshots.value = snapshotsResult.status === 'fulfilled' ? (snapshotsResult.value.snapshots || []) : [];
    if (notesResult.status === 'rejected' && snapshotsResult.status === 'rejected') {
      ui.notify(notesResult.reason?.message || '账号详情读取失败', 'error');
    }
  } finally {
    notesLoading.value = false;
    snapshotsLoading.value = false;
  }
}

async function load({ silent = false } = {}) {
  if (!silent) loading.value = true;
  refreshing.value = true;
  error.value = '';
  try {
    const [list, job] = await Promise.all([api.xhsAccounts(), api.xhsJobStatus()]);
    accounts.value = list.accounts || [];
    stats.value = list.stats || {};
    collector.value = job.collector || {};

    const exists = accounts.value.some((account) => Number(account.id) === Number(selectedId.value));
    if (!exists) {
      detailOpen.value = false;
      selectedId.value = null;
      notes.value = [];
      snapshots.value = [];
    } else if (selectedId.value && detailOpen.value) {
      await loadDetail(selectedId.value);
    }
    if (collector.value.running) startPolling();
  } catch (cause) {
    error.value = cause.message;
  } finally {
    loading.value = false;
    refreshing.value = false;
  }
}

async function refreshAll() {
  await Promise.all([load(), data.refresh()]);
}

function selectAccount(account) {
  selectedId.value = account.id;
  detailOpen.value = true;
  notes.value = [];
  snapshots.value = [];
  loadDetail(account.id);
}

function closeDetail() {
  detailOpen.value = false;
  selectedId.value = null;
  notes.value = [];
  snapshots.value = [];
}

async function collect(accountId = null) {
  try {
    const result = await api.xhsCollect({
      account_id: accountId || null,
      with_detail: true,
      limit: 3,
    });
    ui.notify(result.message || '小红书采集已开始');
    collector.value = { ...collector.value, running: true, message: result.message || '正在采集' };
    startPolling();
  } catch (cause) {
    ui.notify(cause.message, 'error');
  }
}

async function toggleAccount(account) {
  const next = account.enabled === 0;
  try {
    const result = await api.setXhsEnabled(account.id, next);
    ui.notify(result.message || (next ? '已恢复采集' : '已暂停采集'));
    await load({ silent: true });
  } catch (cause) {
    ui.notify(cause.message, 'error');
  }
}

async function exportCsv(accountId = null) {
  exporting.value = true;
  try {
    const blob = await api.exportXhsCsv(accountId);
    const suffix = accountId ? 'account' : 'all';
    download(blob, `panel-metrics-xhs-${suffix}-${new Date().toISOString().slice(0, 10)}.csv`);
    ui.notify('小红书数据已导出');
  } catch (cause) {
    ui.notify(cause.message, 'error');
  } finally {
    exporting.value = false;
  }
}

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    try {
      const status = await api.xhsJobStatus();
      collector.value = status.collector || {};
      if (!collector.value.running) {
        stopPolling();
        await load({ silent: true });
        await data.refresh();
      }
    } catch {
      // 轮询失败不打断页面，下一轮继续。
    }
  }, 3000);
}

function stopPolling() {
  if (!pollTimer) return;
  clearInterval(pollTimer);
  pollTimer = null;
}

function onKeydown(event) {
  if (event.key === 'Escape' && detailOpen.value) closeDetail();
}

onMounted(() => {
  load();
  window.addEventListener('keydown', onKeydown);
});

onUnmounted(() => {
  stopPolling();
  window.removeEventListener('keydown', onKeydown);
});
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div class="title-block">
        <h1>总览</h1>
        <small class="faint">账号 · 笔记互动与粉丝</small>
      </div>
      <div class="head-actions">
        <button class="btn" :disabled="exporting || !accounts.length" @click="exportCsv()">
          <AppIcon name="download" :size="14" />导出
        </button>
        <button class="btn" :disabled="refreshing" @click="refreshAll">
          <AppIcon name="refresh" :size="14" :class="{ spinning: refreshing }" />刷新
        </button>
        <button class="btn primary" :disabled="running" @click="collect()">
          <AppIcon name="play" :size="14" />{{ running ? '采集中…' : '采集' }}
        </button>
      </div>
    </header>

    <section class="window-bar">
      <span class="window-label">账号筛选</span>
      <div class="window-chips">
        <button
          v-for="option in STATUS_OPTIONS"
          :key="option.value"
          class="chip"
          :class="{ active: statusFilter === option.value }"
          @click="statusFilter = option.value"
        >{{ option.label }}</button>
      </div>
      <input v-model="search" class="search-input" placeholder="搜索昵称 / 小红书号" />
      <span class="window-note faint">共 {{ filteredAccounts.length }} 个账号</span>
    </section>

    <div v-if="error" class="inline-error">
      <span>{{ error }}</span>
      <button class="btn compact" @click="load()">重试</button>
    </div>

    <div v-if="running" class="run-strip">
      <span class="live-dot busy" />
      <span>{{ runLabel }}</span>
      <button class="btn compact ghost" @click="load({ silent: true })">刷新进度</button>
    </div>

    <div class="stat-line">
      <span class="stat"><small>账号</small><b class="mono">{{ stats.accounts ?? accounts.length }}</b></span>
      <span class="stat"><small>粉丝合计</small><b class="mono">{{ compact(totalFollowers) }}</b></span>
      <span class="stat"><small>获赞与收藏</small><b class="mono">{{ compact(totalLikedCollected) }}</b></span>
      <span class="stat"><small>已采笔记</small><b class="mono">{{ totalNotes }}</b></span>
      <span class="stat"><small>账号总笔记</small><b class="mono">{{ compact(totalPosted) }}</b></span>
      <span class="stat"><small>笔记快照</small><b class="mono">{{ stats.snapshots ?? 0 }}</b></span>
    </div>

    <section class="panel">
      <header class="panel-head">
        <div>
          <h2>账号</h2>
          <small class="faint">共 {{ filteredAccounts.length }} 个账号 · 点击账号查看账号详情与笔记<span class="mobile-only"> · 左右滑动表格</span></small>
        </div>
      </header>

      <div v-if="loading" class="loading">正在读取账号…</div>
      <div v-else-if="filteredAccounts.length" class="table-scroll overview-scroll">
        <table class="data-table xhs-table">
          <thead>
            <tr>
              <th>账号</th>
              <th class="num">粉丝</th>
              <th class="num">关注</th>
              <th class="num">获赞与收藏</th>
              <th class="num">已采 / 总笔记</th>
              <th>状态</th>
              <th>最后采集</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="account in filteredAccounts"
              :key="account.id"
              :class="{ selected: Number(selectedId) === Number(account.id) }"
              @click="selectAccount(account)"
            >
              <td>
                <button type="button" class="account-name link" @click.stop="selectAccount(account)">{{ account.nickname || '待采集' }}</button>
                <small class="block faint">小红书号 {{ account.red_id || account.user_id }}</small>
              </td>
              <td class="num mono">{{ compact(account.follower_count) }}</td>
              <td class="num mono">{{ compact(account.following_count) }}</td>
              <td class="num mono">{{ compact(account.liked_collected_count || (Number(account.liked_count || 0) + Number(account.collected_count || 0))) }}</td>
              <td class="num mono">{{ account.note_count || 0 }}<small class="faint"> / {{ account.posted_count || 0 }}</small></td>
              <td><span class="pill" :class="statusOf(account).tone">{{ statusOf(account).label }}</span></td>
              <td class="faint">{{ dateTime(account.last_collected_at) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <EmptyState v-else title="没有匹配的账号" detail="换一个搜索词或状态筛选试试。" />
      <footer class="panel-foot">
        <small class="faint">每账号读取主页最新 3 条笔记 · 数据源 xhs_web</small>
      </footer>
    </section>

    <Teleport to="body">
      <div v-if="detailOpen && selectedAccount" class="drawer-backdrop" @click.self="closeDetail">
        <aside class="account-drawer" role="dialog" aria-modal="true" :aria-label="`${selectedAccount.nickname || '小红书账号'} 账号详情`">
          <header class="drawer-head">
            <div class="drawer-account">
              <img v-if="selectedAccount.avatar_url" class="avatar xlarge" :src="selectedAccount.avatar_url" :alt="selectedAccount.nickname" />
              <span v-else class="avatar xlarge placeholder">小</span>
              <div class="drawer-title">
                <div class="drawer-name-row">
                  <h2>{{ selectedAccount.nickname || '待采集' }}</h2>
                  <span class="pill" :class="statusOf(selectedAccount).tone">{{ statusOf(selectedAccount).label }}</span>
                </div>
                <small class="faint">
                  小红书号 {{ selectedAccount.red_id || selectedAccount.user_id }}
                  · 最后采集 {{ dateTime(selectedAccount.last_collected_at) }}
                </small>
              </div>
            </div>
            <button class="btn compact ghost" aria-label="关闭账号详情" @click="closeDetail">
              <AppIcon name="close" :size="14" />关闭
            </button>
          </header>

          <div class="drawer-body">
            <div class="notes-actions drawer-actions">
              <button class="btn compact" :disabled="running" @click="collect(selectedAccount.id)">采集该账号</button>
              <button class="btn compact" @click="toggleAccount(selectedAccount)">{{ selectedAccount.enabled === 0 ? '恢复采集' : '暂停采集' }}</button>
              <button class="btn compact" :disabled="exporting" @click="exportCsv(selectedAccount.id)">导出该账号</button>
              <button v-if="selectedAccount.profile_url" class="btn compact" @click="openProfile">打开主页 ↗</button>
            </div>

            <div class="detail-stats">
              <span><small>粉丝</small><b class="mono">{{ compact(selectedAccount.follower_count) }}</b></span>
              <span><small>关注</small><b class="mono">{{ compact(selectedAccount.following_count) }}</b></span>
              <span><small>获赞与收藏</small><b class="mono">{{ compact(selectedAccount.liked_collected_count || (Number(selectedAccount.liked_count || 0) + Number(selectedAccount.collected_count || 0))) }}</b></span>
              <span><small>账号总笔记</small><b class="mono">{{ compact(selectedAccount.posted_count) }}</b></span>
              <span><small>已采笔记</small><b class="mono">{{ selectedAccount.note_count || notes.length }}</b></span>
              <span><small>笔记快照</small><b class="mono">{{ selectedSnapshotCount }}</b></span>
            </div>

            <section class="detail-section">
              <header class="detail-section-head">
                <div>
                  <h3>账号趋势</h3>
                  <small class="faint">{{ snapshots.length }} 次账号快照 · 数据源 xhs_web</small>
                </div>
                <div class="window-chips">
                  <button
                    v-for="option in TREND_OPTIONS"
                    :key="option.value"
                    class="chip"
                    :class="{ active: trendMetric === option.value }"
                    @click="trendMetric = option.value"
                  >{{ option.label }}</button>
                </div>
              </header>
              <div v-if="snapshotsLoading" class="loading">正在读取账号快照…</div>
              <template v-else-if="trendHasHistory">
                <AreaChart :values="trendSeries" :labels="trendLabels" :height="190" color="#0da184" mode="level" />
                <p class="trend-caption">
                  当前 {{ trendOption.label }} {{ compact(trendSeries[trendSeries.length - 1]) }}
                  <span :class="trendDelta < 0 ? 'negative' : 'positive'">{{ signed(trendDelta) }}</span>
                  <span class="faint">较首次快照</span>
                </p>
              </template>
              <div v-else class="detail-empty">
                <b class="mono">{{ trendSeries.length ? compact(trendSeries[trendSeries.length - 1]) : '—' }}</b>
                <span>{{ trendSeries.length ? `当前${trendOption.label}` : '暂无账号快照' }}</span>
                <small class="faint">{{ trendSeries.length ? '再采集一次后显示变化趋势' : '采集后生成账号快照' }}</small>
              </div>
            </section>

            <section class="detail-section">
              <header class="detail-section-head">
                <div>
                  <h3>主页笔记</h3>
                  <small class="faint">互动 {{ compact(noteInteractions) }} · 快照 {{ selectedSnapshotCount }} 次</small>
                </div>
                <span class="faint">{{ notes.length }} 条</span>
              </header>
              <div v-if="notesLoading" class="loading">正在读取主页笔记…</div>
              <div v-else-if="notes.length" class="note-grid drawer-note-grid">
                <a
                  v-for="note in notes"
                  :key="note.note_id"
                  class="note-card"
                  :href="noteLink(note) || undefined"
                  :target="noteLink(note) ? '_blank' : undefined"
                  rel="noreferrer"
                >
                  <div class="note-cover">
                    <img v-if="coverOf(note)" :src="coverOf(note)" :alt="note.title || '小红书笔记'" />
                    <span v-else class="cover-placeholder">{{ note.title?.slice(0, 1) || '小' }}</span>
                    <span class="note-type">{{ note.note_type === 'video' ? '视频' : '图文' }}</span>
                  </div>
                  <div class="note-body">
                    <h3>{{ note.title || '无标题笔记' }}</h3>
                    <p v-if="note.content">{{ note.content }}</p>
                    <div class="note-meta">
                      <span>{{ dateTime(publishedAt(note.create_time)) }}</span>
                      <span>{{ note.snapshot_count || 0 }} 次快照</span>
                    </div>
                    <div class="note-metrics">
                      <span><b>{{ metric(note.latest?.liked_count) }}</b> 赞</span>
                      <span><b>{{ metric(note.latest?.collected_count) }}</b> 收藏</span>
                      <span><b>{{ metric(note.latest?.comment_count) }}</b> 评论</span>
                      <span><b>{{ metric(note.latest?.share_count) }}</b> 分享</span>
                    </div>
                  </div>
                </a>
              </div>
              <EmptyState v-else title="还没有笔记数据" detail="点击「采集该账号」后会读取该账号主页前 3 条笔记。" />
            </section>
          </div>
        </aside>
      </div>
    </Teleport>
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

.head-actions,
.notes-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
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

.inline-error,
.run-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 13px;
  border-radius: var(--radius-sm);
  font-size: 12px;
}

.inline-error {
  background: var(--danger-soft);
  color: var(--danger);
}

.run-strip {
  background: var(--amber-soft);
  color: var(--amber);
}

.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--amber);
  animation: pulse 1.2s ease-in-out infinite;
}

.stat-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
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

.block {
  display: block;
  font-size: 10.5px;
}

.search-input {
  width: 190px;
  padding: 5px 9px;
  border-radius: 8px;
  font-size: 11.5px;
}

.overview-scroll {
  max-height: min(68vh, 740px);
  overflow: auto;
}

.xhs-table {
  min-width: 880px;
}

.xhs-table tbody tr {
  cursor: pointer;
}

.xhs-table tbody tr.selected {
  background: rgba(23, 35, 58, 0.035);
}

.account-name {
  font-weight: 600;
}

.account-name.link {
  padding: 0;
  color: var(--mint);
  font: inherit;
  font-weight: 600;
  text-align: left;
}

.account-name.link:hover {
  text-decoration: underline;
}

.drawer-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  display: flex;
  justify-content: flex-end;
  background: rgba(23, 43, 77, 0.3);
  backdrop-filter: blur(2px);
}

.account-drawer {
  display: flex;
  flex-direction: column;
  width: min(780px, 100%);
  height: 100%;
  background: #fff;
  border-left: 1px solid var(--line-strong);
  box-shadow: -18px 0 48px rgba(23, 43, 77, 0.16);
  animation: drawer-in 0.18s ease-out;
}

@keyframes drawer-in {
  from {
    transform: translateX(24px);
    opacity: 0.6;
  }
}

.drawer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 20px 14px;
  border-bottom: 1px solid var(--line);
}

.drawer-account {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.drawer-title {
  min-width: 0;
}

.drawer-name-row {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.drawer-name-row h2 {
  margin: 0;
  font-size: 18px;
}

.drawer-title small {
  display: block;
  margin-top: 3px;
}

.drawer-body {
  flex: 1;
  overflow: auto;
  padding: 14px 20px 24px;
}

.drawer-actions {
  margin-bottom: 12px;
}

.detail-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--line);
}

.detail-stats span {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding: 10px 12px;
  background: var(--panel-2);
}

.detail-stats small {
  color: var(--ink-faint);
  font-size: 10.5px;
}

.detail-stats b {
  font-size: 16px;
  font-weight: 650;
}

.detail-section {
  margin-top: 12px;
  padding: 12px 14px 14px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--panel);
}

.detail-section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.detail-section-head h3 {
  margin: 0 0 2px;
  font-size: 13px;
}

.detail-section-head small {
  display: block;
}

.detail-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-height: 120px;
  color: var(--ink-dim);
  text-align: center;
}

.detail-empty b {
  font-size: 26px;
}

.detail-empty small {
  font-size: 10.5px;
}

.trend-caption {
  margin: 8px 0 0;
  color: var(--ink-dim);
  font-size: 11px;
}

.trend-caption span {
  margin-left: 6px;
}

.drawer-note-grid {
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  padding: 12px 0 0;
}

.avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  object-fit: cover;
  background: var(--panel-3);
  flex-shrink: 0;
}

.avatar.xlarge {
  width: 46px;
  height: 46px;
}

.avatar.placeholder {
  display: grid;
  place-items: center;
  color: var(--ink-faint);
  font-weight: 650;
  font-size: 13px;
}

.note-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
  padding: 4px 14px 14px;
}

.note-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border: 1px solid var(--line);
  border-radius: 12px;
  overflow: hidden;
  background: var(--panel-2);
  color: var(--ink);
  transition: transform 0.15s, border-color 0.15s, box-shadow 0.15s;
}

.note-card:hover {
  color: var(--ink);
  transform: translateY(-1px);
  border-color: var(--line-strong);
  box-shadow: var(--shadow-soft);
}

.note-cover {
  position: relative;
  aspect-ratio: 4 / 3;
  background: var(--panel-3);
  overflow: hidden;
}

.note-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.cover-placeholder {
  display: grid;
  place-items: center;
  height: 100%;
  color: var(--ink-faint);
  font-size: 28px;
  font-weight: 650;
}

.note-type {
  position: absolute;
  top: 7px;
  left: 7px;
  padding: 2px 6px;
  border-radius: 5px;
  background: rgba(23, 35, 58, 0.62);
  color: #fff;
  font-size: 9px;
  backdrop-filter: blur(4px);
}

.note-body {
  padding: 9px 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.note-body h3 {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.note-body p {
  margin: 0;
  color: var(--ink-dim);
  font-size: 11px;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.note-meta {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  color: var(--ink-faint);
  font-size: 10px;
}

.note-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 3px 8px;
  padding-top: 3px;
  border-top: 1px solid var(--line);
  color: var(--ink-faint);
  font-size: 10px;
}

.note-metrics b {
  color: var(--ink);
  font-family: var(--mono);
  font-weight: 600;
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

  .search-input {
    width: 150px;
  }

  .stat {
    padding: 2px 10px;
  }

  .stat b {
    font-size: 14px;
  }

  .note-grid {
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
    gap: 9px;
    padding: 4px 10px 12px;
  }

  .drawer-head {
    flex-wrap: wrap;
    padding: 14px;
  }

  .drawer-body {
    padding: 12px 14px 20px;
  }

  .detail-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .drawer-actions .btn {
    flex: 1;
  }

  .note-grid.drawer-note-grid {
    grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
    padding: 10px 0 0;
  }
}
</style>
