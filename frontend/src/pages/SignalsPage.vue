<script setup>
import { computed, ref } from 'vue';
import { compact, dateTime } from '../lib/format';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import { useRouter } from 'vue-router';
import EmptyState from '../components/EmptyState.vue';

const data = useDataStore();
const ui = useUiStore();
const router = useRouter();
const severity = ref('all');
const type = ref('all');

const anomalies = computed(() => data.insights?.anomalies || []);
const types = computed(() => [...new Set(anomalies.value.map((item) => item.type))]);
const counts = computed(() => ({
  critical: anomalies.value.filter((item) => item.severity === 'critical').length,
  warning: anomalies.value.filter((item) => item.severity === 'warning').length,
  info: anomalies.value.filter((item) => !['critical', 'warning'].includes(item.severity)).length,
}));
const filtered = computed(() =>
  anomalies.value.filter((item) =>
    (severity.value === 'all' || item.severity === severity.value)
    && (type.value === 'all' || item.type === type.value),
  ),
);

const highlights = computed(() => data.highlights || {});
const newVideos = computed(() => highlights.value.new_videos || []);
const breakouts = computed(() => highlights.value.breakouts || []);
const SEVERITY_META = {
  critical: { label: '严重', cls: 'sev-critical' },
  warning: { label: '警告', cls: 'sev-warning' },
  info: { label: '提示', cls: 'sev-info' },
};

function open(item) {
  if (item.aweme_id) ui.videoDetail = item;
  else if (item.account_id) router.push(`/analysis/${item.account_id}`);
}
</script>

<template>
  <div class="page">
    <header class="page-head">
      <h1>信号</h1>
      <span class="total mono">{{ anomalies.length }} 条活动</span>
    </header>

    <div class="triage">
      <!-- 过滤栏 -->
      <aside class="triage-rail">
        <button class="sev-item" :class="{ active: severity === 'all' }" @click="severity = 'all'">
          <span class="sev-dot all" />
          全部
          <b class="mono">{{ anomalies.length }}</b>
        </button>
        <button
          class="sev-item"
          :class="[SEVERITY_META.critical.cls, { active: severity === 'critical' }]"
          @click="severity = severity === 'critical' ? 'all' : 'critical'"
        >
          <span class="sev-dot" />
          严重
          <b class="mono">{{ counts.critical }}</b>
        </button>
        <button
          class="sev-item"
          :class="[SEVERITY_META.warning.cls, { active: severity === 'warning' }]"
          @click="severity = severity === 'warning' ? 'all' : 'warning'"
        >
          <span class="sev-dot" />
          警告
          <b class="mono">{{ counts.warning }}</b>
        </button>
        <button
          class="sev-item"
          :class="[SEVERITY_META.info.cls, { active: severity === 'info' }]"
          @click="severity = severity === 'info' ? 'all' : 'info'"
        >
          <span class="sev-dot" />
          提示
          <b class="mono">{{ counts.info }}</b>
        </button>

        <select v-model="type" class="type-select">
          <option value="all">全部类型</option>
          <option v-for="item in types" :key="item" :value="item">{{ item }}</option>
        </select>
      </aside>

      <!-- 信号清单 -->
      <section class="panel">
        <header class="panel-head">
          <h2>信号清单</h2>
          <span class="faint mono">{{ filtered.length }} / {{ anomalies.length }}</span>
        </header>

        <div v-if="filtered.length" class="inbox">
          <button v-for="item in filtered" :key="item.id" class="inbox-row" @click="open(item)">
            <span class="sev-dot" :class="`dot-${item.severity}`" />
            <span class="inbox-main">
              <span class="inbox-title">
                <em class="pill" :class="item.severity === 'critical' ? 'error' : item.severity === 'warning' ? 'pending' : 'info'">
                  {{ SEVERITY_META[item.severity]?.label || item.severity }}
                </em>
                <strong>{{ item.title }}</strong>
                <span class="faint mono type-tag">{{ item.type }}</span>
              </span>
              <p class="dim">{{ item.detail }}</p>
            </span>
            <span class="inbox-time faint mono">{{ dateTime(item.at) }}</span>
          </button>
        </div>
        <EmptyState v-else title="没有匹配的信号" detail="新异常会在下一次刷新后出现。" />
      </section>
    </div>

    <section class="spotlight">
      <article class="panel">
        <header class="panel-head">
          <h2>新作品</h2>
          <span class="faint mono">{{ newVideos.length }}</span>
        </header>
        <div v-if="newVideos.length" class="inbox">
          <button v-for="item in newVideos" :key="item.aweme_id" class="inbox-row" @click="open(item)">
            <span class="sev-dot dot-info" />
            <span class="inbox-main">
              <span class="inbox-title">
                <strong>{{ item.title }}</strong>
                <span class="faint mono type-tag">{{ item.account_name }}</span>
              </span>
              <p class="dim">24h 互动 +{{ compact(item.interactions_24h) }} · 累计 {{ compact(item.interactions_total) }}</p>
            </span>
            <span class="inbox-time faint mono">{{ item.first_seen_at ? dateTime(item.first_seen_at) : '—' }}</span>
          </button>
        </div>
        <EmptyState v-else title="暂无新作品" detail="最近 72 小时内首次采集到的作品会出现在这里。" />
      </article>

      <article class="panel">
        <header class="panel-head">
          <h2>增长爆发</h2>
          <span class="faint mono">{{ breakouts.length }}</span>
        </header>
        <div v-if="breakouts.length" class="inbox">
          <button v-for="item in breakouts" :key="item.aweme_id" class="inbox-row" @click="open(item)">
            <span class="sev-dot dot-warning" />
            <span class="inbox-main">
              <span class="inbox-title">
                <em v-if="item.lift" class="pill pending mono">{{ item.lift }}×</em>
                <strong>{{ item.title }}</strong>
                <span class="faint mono type-tag">{{ item.account_name }}</span>
              </span>
              <p class="dim">24h 互动 +{{ compact(item.interactions_24h) }} · 账号中位数 {{ compact(item.account_median_24h) }}</p>
            </span>
            <span class="inbox-time faint mono">{{ item.create_time ? dateTime(item.create_time * 1000) : '—' }}</span>
          </button>
        </div>
        <EmptyState v-else title="暂无爆发" detail="24h 互动达到账号中位数 1.5 倍以上的作品会出现在这里。" />
      </article>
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
  align-items: baseline;
  gap: 12px;
}

.page-head h1 {
  margin: 0;
  font-size: 20px;
}

.total {
  color: var(--rose);
  font-size: 13px;
}

.triage {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

.triage-rail {
  position: sticky;
  top: calc(var(--topbar) + 12px);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.sev-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: var(--panel);
  color: var(--ink-dim);
  font-size: 12px;
  text-align: left;
  transition: all 0.15s;
}

.sev-item b {
  margin-left: auto;
  font-size: 13px;
}

.sev-item:hover {
  border-color: rgba(12, 157, 128, 0.4);
  color: var(--ink);
}

.sev-item.active {
  background: var(--mint-soft);
  border-color: rgba(12, 157, 128, 0.5);
  color: var(--ink);
}

.sev-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--ink-faint);
}

.sev-dot.all {
  background: var(--ink-dim);
}

.sev-critical .sev-dot { background: var(--danger); }
.sev-critical b { color: var(--danger); }
.sev-warning .sev-dot { background: var(--amber); }
.sev-warning b { color: var(--amber); }
.sev-info .sev-dot { background: var(--blue); }
.sev-info b { color: var(--blue); }

.sev-critical.active { border-color: rgba(221, 60, 79, 0.5); }
.sev-warning.active { border-color: rgba(199, 127, 18, 0.5); }
.sev-info.active { border-color: rgba(47, 111, 228, 0.5); }

.type-select {
  width: 100%;
  margin-top: 4px;
  padding: 7px 28px 7px 10px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background-color: var(--panel);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%23718096' stroke-width='1.5'/%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: right 10px center;
  color: var(--ink-dim);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  appearance: none;
}

.type-select:hover {
  border-color: rgba(12, 157, 128, 0.4);
  color: var(--ink);
}

/* —— 清单 —— */
.inbox {
  display: flex;
  flex-direction: column;
}

.inbox-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 8px 12px;
  border-top: 1px solid rgba(23, 43, 77, 0.06);
  text-align: left;
  transition: background 0.12s;
}

.inbox-row:hover {
  background: rgba(12, 157, 128, 0.05);
}

.inbox-row .sev-dot {
  margin-top: 5px;
}

.dot-critical { background: var(--danger); }
.dot-warning { background: var(--amber); }
.dot-info { background: var(--blue); }

.inbox-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.inbox-title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.inbox-title em {
  font-style: normal;
  flex-shrink: 0;
}

.inbox-title strong {
  font-size: 12.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.type-tag {
  font-size: 10px;
  flex-shrink: 0;
}

.inbox-main p {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.inbox-time {
  font-size: 10.5px;
  white-space: nowrap;
  margin-top: 3px;
}

/* —— 亮点：新作品 / 增长爆发 —— */
.spotlight {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
}

.spotlight .inbox-row {
  border-top: 1px solid rgba(23, 43, 77, 0.06);
}

@media (max-width: 1080px) {
  .spotlight {
    grid-template-columns: 1fr;
  }

  .triage {
    grid-template-columns: 1fr;
  }

  .triage-rail {
    position: static;
    flex-direction: row;
    flex-wrap: wrap;
  }

  .sev-item {
    flex: 1;
    min-width: 96px;
  }

  .type-select {
    width: auto;
    min-width: 130px;
    margin-top: 0;
  }
}
</style>
