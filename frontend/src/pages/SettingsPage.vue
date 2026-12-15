<script setup>
import { computed, onMounted, ref } from 'vue';
import { api, isReadonly } from '../api/client';
import { age, dateTime, fullDate } from '../lib/format';
import { useDataStore } from '../stores/data';
import { useUiStore } from '../stores/ui';
import AppIcon from '../components/AppIcon.vue';

const data = useDataStore();
const ui = useUiStore();

const system = ref(null);
const github = ref(null);
const runs = ref(null);
const alerts = ref(null);
const jobStatus = ref(null);
const busy = ref('');
const dispatchForm = ref({ ref: '', workflow: '' });

const collector = computed(() => jobStatus.value?.collector || data.collector || {});
const recentRuns = computed(() => jobStatus.value?.runs || []);
const cookie = computed(() => data.overview?.cookie || {});
const xhsCookie = computed(() => data.overview?.xhs?.cookie || {});
const runtimeConfig = computed(() => data.overview?.config || {});
const localCollectEnabled = computed(() => runtimeConfig.value.collect_enabled !== false);

const SECTIONS = [
  { id: 'collector', label: '采集运行', en: 'COLLECTOR' },
  { id: 'session', label: '会话与数据', en: 'SESSION' },
  { id: 'cloud', label: '云端 GitHub', en: 'CLOUD ORBIT' },
  { id: 'alert', label: '告警通道', en: 'ALERT' },
];

onMounted(refreshAll);

async function refreshAll() {
  await Promise.all([
    loadSystem(),
    loadGithub(),
    loadAlerts(),
    loadJobStatus(),
  ]);
}

async function loadSystem() {
  try {
    system.value = await api.system();
  } catch {
    system.value = null;
  }
}

async function loadGithub() {
  try {
    github.value = await api.github();
    if (github.value?.pat?.configured) {
      runs.value = await api.githubRuns();
      dispatchForm.value = {
        ref: github.value.ref || '',
        workflow: github.value.workflow || '',
      };
    }
  } catch (error) {
    github.value = { pat: { configured: false, label: '读取失败', message: error.message } };
  }
}

async function loadAlerts() {
  try {
    alerts.value = await api.alerts();
  } catch {
    alerts.value = null;
  }
}

async function loadJobStatus() {
  try {
    jobStatus.value = await api.jobStatus();
  } catch {
    jobStatus.value = null;
  }
}

async function runAction(key, action, successMessage) {
  busy.value = key;
  try {
    const result = await action();
    ui.notify(result?.message || successMessage);
    await refreshAll();
  } catch (error) {
    ui.notify(error.message, 'error');
  } finally {
    busy.value = '';
  }
}

function runLabel(run) {
  if (run.status === 'running') return '进行中';
  if (run.status === 'ok') return '成功';
  if (run.status === 'partial') return '部分成功';
  return run.status === 'error' ? '失败' : run.status;
}

function conclusionLabel(run) {
  if (run.status !== 'completed') return run.status || '—';
  return run.conclusion || '—';
}
</script>

<template>
  <div class="page">
    <header class="page-head">
      <h1>系统设置</h1>
      <button class="btn" :disabled="!!busy" @click="refreshAll">
        <AppIcon name="refresh" :size="14" :class="{ spinning: !!busy }" />刷新状态
      </button>
    </header>

    <p v-if="isReadonly || data.readonly" class="readonly-banner">
      当前为只读模式（静态 PWA），以下操作不可用。本地运行 <code>python app.py serve</code> 后可管理。
    </p>

    <div class="console">
      <!-- 章节索引 -->
      <aside class="console-index">
        <a
          v-for="item in SECTIONS"
          :key="item.id"
          :href="`#${item.id}`"
          class="index-item"
        >
          {{ item.label }}
        </a>
      </aside>

      <!-- 分节内容 -->
      <div class="console-sections">
        <!-- 采集运行 -->
        <section id="collector" class="panel">
          <header class="panel-head">
            <div>
              <h2>采集运行</h2>
            </div>
            <span class="pill" :class="collector.running ? 'pending' : 'ok'">
              {{ collector.running ? '运行中' : '空闲' }}
            </span>
          </header>
          <div class="kv">
            <div><span>下次计划</span><b class="mono">{{ runtimeConfig.scheduler_enabled !== false ? (collector.next_run_at ? dateTime(collector.next_run_at) : '—') : '云端单写' }}</b></div>
            <div><span>本机调度</span><b>{{ runtimeConfig.scheduler_enabled === false ? '已关闭' : '已开启' }}</b></div>
            <div><span>本机采集</span><b>{{ localCollectEnabled ? '允许' : '已关闭' }}</b></div>
            <div><span>启动同步</span><b>{{ runtimeConfig.state_sync_on_start ? '自动拉取云端' : '手动' }}</b></div>
            <div><span>当前批次</span><b class="mono">{{ collector.run_id ? `#${collector.run_id}` : '—' }}</b></div>
            <div><span>进度</span><b class="mono">{{ collector.progress || '—' }}</b></div>
            <div><span>采集间隔</span><b class="mono">{{ data.overview?.config?.interval_minutes ?? 30 }} 分钟</b></div>
            <div><span>采集模式</span><b class="mono">{{ data.overview?.config?.collect_mode || 'auto' }}</b></div>
            <div><span>账号位</span><b class="mono">top {{ data.overview?.config?.top_n ?? 3 }}</b></div>
          </div>
          <p v-if="!localCollectEnabled" class="note-text">
            当前为云端单写模式：本机只读取/同步云端状态，不再自动或手动采集，避免两套数据库分叉。
          </p>
          <div class="actions">
            <button
              class="btn primary"
              :disabled="data.readonly || !localCollectEnabled || collector.running || busy === 'collect'"
              @click="runAction('collect', () => api.collect({}), '已触发采集')"
            >
              <AppIcon name="play" :size="15" />立即采集全部
            </button>
            <button
              class="btn"
              :disabled="data.readonly || !localCollectEnabled || collector.running || busy === 'collect-failed'"
              @click="runAction('collect-failed', () => api.collect({ failed_only: true }), '已触发补采')"
            >
              <AppIcon name="pulse" :size="15" />补采失败账号
            </button>
          </div>

          <div v-if="recentRuns.length" class="run-table">
            <table class="data-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>触发</th>
                  <th>状态</th>
                  <th class="num">成功 / 失败</th>
                  <th>时间</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="run in recentRuns.slice(0, 6)" :key="run.id">
                  <td class="mono" data-label="#">{{ run.id }}</td>
                  <td data-label="触发">{{ run.trigger }}</td>
                  <td data-label="状态"><span class="pill" :class="run.status === 'ok' ? 'ok' : run.status === 'error' ? 'error' : 'pending'">{{ runLabel(run) }}</span></td>
                  <td class="num mono" data-label="成功 / 失败">{{ run.account_ok }} / {{ run.account_failed }}</td>
                  <td class="faint" data-label="时间">{{ dateTime(run.finished_at || run.started_at) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <!-- 会话数据 -->
        <section id="session" class="panel">
          <header class="panel-head">
            <div>
              <h2>会话与数据</h2>
            </div>
          </header>
          <div class="kv">
            <div>
              <span>抖音 Cookie</span>
              <b>
                <span class="pill" :class="cookie.configured ? 'ok' : 'pending'">
                  {{ cookie.configured ? `${cookie.fields} 项` : '未配置' }}
                </span>
              </b>
            </div>
            <div><span>抖音登录会话</span><b>{{ cookie.has_session ? '存在 sessionid' : '无 sessionid' }}</b></div>
            <div>
              <span>小红书登录态</span>
              <b>
                <span class="pill" :class="xhsCookie.has_web_session ? 'ok' : 'pending'">
                  {{ xhsCookie.configured ? (xhsCookie.has_web_session ? 'web_session 正常' : '缺少 web_session') : '未配置' }}
                </span>
              </b>
            </div>
            <div><span>抖音 Cookie 更新于</span><b class="mono">{{ cookie.updated_at ? fullDate(cookie.updated_at * 1000) : '—' }}</b></div>
            <div><span>Chrome</span><b class="mono">{{ system?.chrome_version || '未检测到' }}</b></div>
            <div><span>资料页兜底</span><b>{{ system?.profile_fallback ? '已启用' : '关闭' }}</b></div>
            <div><span>抖音数据规模</span><b class="mono">{{ data.overview?.stats?.videos ?? 0 }} 作品 · {{ data.overview?.stats?.snapshots ?? 0 }} 快照</b></div>
            <div><span>小红书数据规模</span><b class="mono">{{ data.overview?.xhs?.stats?.accounts ?? 0 }} 账号 · {{ data.overview?.xhs?.stats?.notes ?? 0 }} 笔记</b></div>
            <div>
              <span>数据更新</span>
              <b class="mono">
                {{ age(data.health?.data_age_minutes) }}
                <template v-if="data.health?.status === 'stale'"> · <span class="warning-text">已断档</span></template>
                <template v-else> · {{ data.health?.stale_after_minutes }} 分钟断档</template>
              </b>
            </div>
            <div class="ua-row"><span>User Agent</span><b class="ua">{{ system?.user_agent || '—' }}</b></div>
          </div>
        </section>

        <!-- GitHub -->
        <section id="cloud" class="panel">
          <header class="panel-head">
            <div>
              <h2>云端 GitHub</h2>
            </div>
            <span class="pill" :class="github?.pat?.configured ? 'ok' : 'pending'">
              {{ github?.pat?.label || '未配置' }}
            </span>
          </header>

          <div class="kv">
            <div><span>仓库</span><b class="mono">{{ github?.repository || '—' }}</b></div>
            <div><span>工作流</span><b class="mono">{{ github?.workflow || '—' }}</b></div>
            <div><span>默认分支</span><b class="mono">{{ github?.default_branch || github?.ref || '—' }}</b></div>
            <div><span>校验</span><b>{{ github?.verified ? '通过' : '未校验' }}</b></div>
          </div>

          <p class="note-text">{{ github?.pat?.message || '令牌只从安全配置读取，不会发送到页面。' }}</p>

          <div class="actions">
            <button
              class="btn"
              :disabled="data.readonly || busy === 'seed'"
              @click="runAction('seed', () => api.githubSeed(), '种子已同步')"
            >
              <AppIcon name="download" :size="15" />同步种子到本地
            </button>
            <button
              class="btn"
              :disabled="data.readonly || busy === 'sync'"
              @click="runAction('sync', () => api.githubSync(), '云端状态已并入')"
            >
              <AppIcon name="pulse" :size="15" />拉取云端状态库
            </button>
          </div>

          <div v-if="github?.pat?.configured" class="dispatch-box">
            <div class="dispatch-row">
              <input v-model="dispatchForm.ref" placeholder="分支，如 main" />
              <input v-model="dispatchForm.workflow" placeholder="工作流文件，如 collect.yml" />
              <button
                class="btn primary"
                :disabled="data.readonly || busy === 'dispatch'"
                @click="runAction('dispatch', () => api.dispatch(dispatchForm), '云端采集已触发')"
              >
                触发
              </button>
            </div>
          </div>

          <div v-if="runs?.runs?.length" class="run-table">
            <table class="data-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>标题</th>
                  <th>结论</th>
                  <th>分支</th>
                  <th>时间</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="run in runs.runs.slice(0, 5)" :key="run.id">
                  <td class="mono" data-label="#">{{ run.run_number ?? run.id }}</td>
                  <td data-label="标题">
                    <a v-if="run.html_url" :href="run.html_url" target="_blank" rel="noreferrer">{{ run.display_title || run.name }}</a>
                    <template v-else>{{ run.display_title || run.name }}</template>
                  </td>
                  <td data-label="结论">
                    <span class="pill" :class="run.conclusion === 'success' ? 'ok' : run.conclusion === 'failure' ? 'error' : 'pending'">
                      {{ conclusionLabel(run) }}
                    </span>
                  </td>
                  <td class="mono faint" data-label="分支">{{ run.branch }}</td>
                  <td class="faint" data-label="时间">{{ dateTime(run.created_at) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else-if="runs" class="note-text faint">{{ runs.message }}</p>
        </section>

        <!-- 告警 -->
        <section id="alert" class="panel">
          <header class="panel-head">
            <div>
              <h2>告警通道</h2>
            </div>
            <span class="pill" :class="alerts?.enabled ? 'ok' : 'paused'">
              {{ alerts?.enabled ? '已启用' : '未启用' }}
            </span>
          </header>
          <div class="kv">
            <div><span>Webhook</span><b>{{ alerts?.configured ? '已配置' : '未配置' }}</b></div>
            <div><span>最低级别</span><b class="mono">{{ alerts?.min_severity || '—' }}</b></div>
            <div><span>冷却时间</span><b class="mono">{{ alerts?.cooldown_minutes ?? 0 }} 分钟</b></div>
            <div><span>消息格式</span><b class="mono">{{ alerts?.format || '—' }}</b></div>
          </div>
          <p class="note-text">{{ alerts?.message || '—' }}</p>
          <div class="actions">
            <button
              class="btn"
              :disabled="data.readonly || busy === 'test-alert'"
              @click="runAction('test-alert', () => api.testAlert(), '测试消息已发送')"
            >
              <AppIcon name="spark" :size="15" />发送测试消息
            </button>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
}

.page-head h1 {
  margin: 2px 0 4px;
  font-size: 24px;
}

.page-head p {
  margin: 0;
  font-size: 13px;
}

.readonly-banner {
  margin: 0;
  padding: 12px 16px;
  border-radius: var(--radius-sm);
  background: var(--amber-soft);
  border: 1px solid rgba(199, 127, 18, 0.3);
  color: var(--amber);
  font-size: 12.5px;
}

.readonly-banner code {
  font-family: var(--mono);
  font-size: 11.5px;
}

/* —— 索引 + 分节 —— */
.console {
  display: grid;
  grid-template-columns: 196px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}

.console-index {
  position: sticky;
  top: calc(var(--topbar) + 14px);
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px;
  border-radius: var(--radius);
  background: var(--panel);
  border: 1px solid var(--line);
}

.index-item {
  display: block;
  padding: 7px 11px;
  border-radius: 9px;
  color: var(--ink-dim);
  font-size: 12.5px;
  transition: all 0.15s;
}

.index-item:hover {
  background: var(--mint-soft);
  color: var(--ink);
}

.console-sections {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.console-sections .panel {
  scroll-margin-top: calc(var(--topbar) + 16px);
}

.kv {
  display: flex;
  flex-direction: column;
  gap: 0;
  padding: 4px 20px 12px;
}

.kv > div {
  display: grid;
  grid-template-columns: 150px minmax(0, 1fr);
  align-items: baseline;
  gap: 12px;
  padding: 6px 0;
  border-bottom: 1px solid rgba(23, 43, 77, 0.06);
  font-size: 12.5px;
}

.kv > div:last-child {
  border-bottom: 0;
}

.kv span {
  color: var(--ink-faint);
}

.kv b {
  min-width: 0;
  font-weight: 550;
  text-align: left;
  overflow-wrap: anywhere;
}

.actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  padding: 4px 20px 16px;
}

.note-text {
  margin: 0 20px 12px;
  font-size: 11.5px;
  line-height: 1.7;
  color: var(--ink-dim);
}

.ua-row b.ua {
  font-family: var(--mono);
  font-size: 10px;
  color: var(--ink-faint);
  word-break: break-all;
  line-height: 1.5;
  max-width: none;
}

.dispatch-box {
  margin: 0 20px 14px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  background: var(--panel-2);
  border: 1px solid var(--line);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.dispatch-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.dispatch-row input {
  flex: 1;
  min-width: 140px;
}

.run-table {
  padding: 4px 20px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.run-table a {
  color: var(--mint);
  text-decoration: none;
}

.run-table a:hover {
  text-decoration: underline;
}

@media (max-width: 1080px) {
  .console {
    grid-template-columns: 1fr;
  }

  .console-index {
    position: static;
    flex-direction: row;
    flex-wrap: wrap;
  }

  .index-item {
    flex: 1;
    min-width: 130px;
  }

  .page-head {
    flex-direction: column;
    align-items: flex-start;
  }
}

@media (max-width: 900px) {
  .kv > div {
    grid-template-columns: 108px minmax(0, 1fr);
    gap: 10px;
  }

  .run-table {
    padding: 4px 14px 16px;
  }

  .run-table table,
  .run-table tbody {
    display: block;
    width: 100%;
  }

  .run-table thead {
    display: none;
  }

  .run-table tr {
    display: block;
    padding: 10px 0;
    border-bottom: 1px solid var(--line);
  }

  .run-table tbody tr:last-child {
    border-bottom: 0;
  }

  .run-table td {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    width: 100%;
    padding: 3px 0;
    border: 0;
    text-align: right;
    overflow-wrap: anywhere;
  }

  .run-table td::before {
    content: attr(data-label);
    flex-shrink: 0;
    color: var(--ink-faint);
    font-size: 10.5px;
    text-align: left;
  }
}
</style>
