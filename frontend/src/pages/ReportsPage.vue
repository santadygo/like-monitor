<script setup>
import { computed, ref, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { api, download } from '../api/client';
import { compact, dateTime, videoTitle } from '../lib/format';
import { useUiStore } from '../stores/ui';
import AppIcon from '../components/AppIcon.vue';
import EmptyState from '../components/EmptyState.vue';

const ui = useUiStore();
const period = ref('daily');
const report = ref(null);
const loading = ref(false);

const SEVERITY_META = {
  critical: { label: '严重', cls: 'sev-critical' },
  warning: { label: '警告', cls: 'sev-warning' },
  info: { label: '提示', cls: 'sev-info' },
};

const blocks = computed(() => parseMarkdown(report.value?.markdown || ''));

watch(period, load, { immediate: true });

async function load() {
  loading.value = true;
  try {
    report.value = await api.report(period.value);
  } catch (error) {
    report.value = null;
    ui.notify(error.message, 'error');
  } finally {
    loading.value = false;
  }
}

function parseMarkdown(text) {
  const result = [];
  let section = null;
  for (const raw of text.split('\n')) {
    const line = raw.trimEnd();
    if (line.startsWith('# ')) {
      result.push({ type: 'title', text: line.slice(2) });
    } else if (line.startsWith('## ')) {
      section = { type: 'section', title: line.slice(3), items: [] };
      result.push(section);
    } else if (line.startsWith('- ')) {
      (section?.items || result).push({ type: 'bullet', text: line.slice(2) });
    } else if (/^\d+\.\s/.test(line)) {
      (section?.items || result).push({ type: 'number', text: line.replace(/^\d+\.\s/, '') });
    } else if (line) {
      const target = section?.items || result;
      const last = target[target.length - 1];
      if (last?.type === 'number') {
        last.text += `\n${line}`;
      } else {
        target.push({ type: 'para', text: line });
      }
    }
  }
  return result;
}

async function copyMarkdown() {
  const text = report.value?.markdown || '';
  try {
    await navigator.clipboard.writeText(text);
    ui.notify('Markdown 已复制');
  } catch {
    ui.notify('复制失败，请手动选择文本', 'error');
  }
}

function downloadMarkdown() {
  const text = report.value?.markdown || '';
  const blob = new Blob([text], { type: 'text/markdown;charset=utf-8' });
  download(blob, `panel-metrics-${report.value?.period || 'daily'}-${Date.now()}.md`);
  ui.notify('报告已下载');
}
</script>

<template>
  <div class="page">
    <header class="page-head">
      <div class="title-block">
        <h1>报告</h1>
      </div>
      <div class="head-actions">
        <div class="seg">
          <button class="chip" :class="{ active: period === 'daily' }" @click="period = 'daily'">日报</button>
          <button class="chip" :class="{ active: period === 'weekly' }" @click="period = 'weekly'">周报</button>
        </div>
        <button class="btn" :disabled="!report" @click="copyMarkdown">
          <AppIcon name="copy" :size="14" />复制
        </button>
        <button class="btn primary" :disabled="!report" @click="downloadMarkdown">
          <AppIcon name="download" :size="14" />下载 .md
        </button>
      </div>
    </header>

    <div v-if="loading" class="loading">正在生成报告…</div>

    <template v-else-if="report">
      <!-- 文档主体 -->
      <section class="panel doc-panel">
        <header class="panel-head">
          <h2>{{ report.label }}</h2>
          <small class="faint mono">{{ dateTime(report.generated_at) }}</small>
        </header>
        <div class="md-body">
          <template v-for="(block, index) in blocks" :key="index">
            <h3 v-if="block.type === 'title'">{{ block.text }}</h3>
            <section v-else-if="block.type === 'section'" class="md-section">
              <h4>{{ block.title }}</h4>
              <ul>
                <li v-for="(item, i) in block.items" :key="i" :class="item.type">
                  {{ item.text }}
                </li>
              </ul>
            </section>
            <ul v-else-if="block.type === 'bullet' || block.type === 'number'" class="loose">
              <li>{{ block.text }}</li>
            </ul>
            <p v-else>{{ block.text }}</p>
          </template>
        </div>
      </section>

      <!-- 作品榜 + 关注项 -->
      <div class="after-grid">
        <section class="panel">
          <header class="panel-head">
            <h2>作品 Top 5</h2>
          </header>
          <div v-if="report.videos?.length" class="mini-list">
            <button
              v-for="(item, index) in report.videos.slice(0, 5)"
              :key="item.aweme_id"
              class="mini-row"
              @click="ui.videoDetail = item"
            >
              <span class="rank mono">{{ index + 1 }}</span>
              <span class="mini-main">
                <strong>{{ videoTitle(item) }}</strong>
                <small>{{ item.account_name }} · 赞 +{{ compact(item.digg_count_delta) }}</small>
              </span>
              <span class="mini-value mono">+{{ compact(item.interactions) }}</span>
            </button>
          </div>
          <EmptyState v-else title="暂无入榜作品" detail="窗口内没有可统计的作品增量。" />
        </section>

        <section class="panel">
          <header class="panel-head">
            <h2>需要关注</h2>
          </header>
          <div v-if="report.anomalies?.length" class="mini-list">
            <RouterLink
              v-for="item in report.anomalies.slice(0, 6)"
              :key="item.alert_key || item.title"
              class="mini-row"
              :to="item.aweme_id ? '/signals' : `/analysis/${item.account_id}`"
            >
              <span class="sev-dot" :class="`dot-${item.severity}`" />
              <span class="mini-main">
                <strong>{{ item.title }}</strong>
                <small>{{ item.detail }}</small>
              </span>
              <em class="pill" :class="SEVERITY_META[item.severity]?.cls || 'info'">
                {{ SEVERITY_META[item.severity]?.label || item.severity }}
              </em>
            </RouterLink>
          </div>
          <EmptyState v-else title="一切正常" detail="窗口内没有检测到异常信号。" />
        </section>
      </div>
    </template>

    <EmptyState v-else title="报告生成失败" detail="请确认已完成采集，然后重新切换日报 / 周报。" />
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
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
}

.page-head h1 {
  margin: 0;
  font-size: 20px;
}

.title-block {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.head-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

.seg {
  display: flex;
  gap: 5px;
  margin-right: 4px;
}

.doc-panel {
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
}

.md-body {
  padding: 8px 24px 24px;
  font-size: 14px;
  line-height: 1.9;
  color: var(--ink-dim);
}

.md-body h3 {
  margin: 4px 0 12px;
  font-size: 20px;
  color: var(--ink);
}

.md-section h4 {
  margin: 20px 0 6px;
  font-size: 13px;
  color: var(--mint);
  letter-spacing: 0.04em;
}

.md-body ul {
  margin: 0;
  padding-left: 20px;
  counter-reset: md-num;
}

.md-body li {
  margin: 4px 0;
}

.md-body li.number {
  position: relative;
  padding-left: 20px;
  list-style: none;
  counter-increment: md-num;
  white-space: pre-line;
}

.md-body li.number::before {
  position: absolute;
  left: 0;
  top: 0;
  content: counter(md-num) ". ";
  color: var(--ink);
  font-family: var(--mono);
  font-size: 12px;
}

.md-body li.bullet {
  list-style: disc;
}

.md-body li.para {
  list-style: none;
}

.md-body p {
  margin: 7px 0;
}

.after-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  align-items: start;
  width: 100%;
  max-width: 980px;
  margin: 0 auto;
}

.mini-list {
  display: flex;
  flex-direction: column;
  padding: 2px 8px 8px;
}

.mini-row {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 6px 8px;
  border-radius: 8px;
  text-align: left;
  color: var(--ink);
}

button.mini-row {
  width: 100%;
  background: none;
  border: none;
  cursor: pointer;
}

.mini-row:hover {
  background: rgba(12, 157, 128, 0.06);
  color: var(--ink);
}

.rank {
  color: var(--ink-faint);
  font-size: 10.5px;
  width: 16px;
  flex-shrink: 0;
}

.mini-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.mini-main strong {
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mini-main small {
  color: var(--ink-faint);
  font-size: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mini-value {
  font-size: 11.5px;
  color: var(--mint);
  flex-shrink: 0;
}

.sev-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}

.dot-critical { background: var(--danger); }
.dot-warning { background: var(--amber); }
.dot-info { background: var(--blue); }

.sev-critical { color: var(--danger); }
.sev-warning { color: var(--amber); }
.sev-info { color: var(--blue); }

@media (max-width: 1080px) {
  .after-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 900px) {
  .page-head {
    max-width: none;
  }

  .doc-panel,
  .after-grid {
    max-width: none;
  }

  .md-body {
    padding: 6px 16px 18px;
    font-size: 13.5px;
  }

  .md-body h3 {
    font-size: 18px;
  }
}
</style>
