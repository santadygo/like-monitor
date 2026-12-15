<script setup>
import { computed, ref, watch } from 'vue';
import { api } from '../api/client';
import { compact, dateTime, number, signed, videoTitle } from '../lib/format';
import ModalShell from './ModalShell.vue';
import AreaChart from './AreaChart.vue';
import EmptyState from './EmptyState.vue';

const props = defineProps({ modelValue: Object });
const emit = defineEmits(['update:modelValue']);

const snapshots = ref([]);
const loading = ref(false);

watch(
  () => props.modelValue,
  async (item) => {
    snapshots.value = [];
    if (!item?.aweme_id) return;
    loading.value = true;
    try {
      const result = await api.snapshots(item.aweme_id);
      snapshots.value = result.snapshots || [];
    } catch {
      snapshots.value = [];
    } finally {
      loading.value = false;
    }
  },
);

const series = (key) => snapshots.value.map((snap) => Number(snap[key] || 0));

// 当前总量与区间增量（来自首末快照）
const totals = computed(() => {
  const snaps = snapshots.value;
  if (!snaps.length) return null;
  const first = snaps[0];
  const last = snaps[snaps.length - 1];
  return [
    { key: 'digg_count', label: '赞', color: 'positive' },
    { key: 'comment_count', label: '评', color: '' },
    { key: 'share_count', label: '转', color: '' },
    { key: 'collect_count', label: '藏', color: '' },
  ].map((item) => ({
    ...item,
    value: Number(last[item.key] || 0),
    delta: Number(last[item.key] || 0) - Number(first[item.key] || 0),
  }));
});
</script>

<template>
  <ModalShell
    :model-value="props.modelValue"
    :title="videoTitle(props.modelValue || {})"
    wide
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template v-if="props.modelValue">
      <div class="meta-row">
        <div>
          <span class="eyebrow">账号</span>
          <strong>{{ props.modelValue.account_name || '—' }}</strong>
        </div>
        <div>
          <span class="eyebrow">发布时间</span>
          <strong>{{ dateTime(Number(props.modelValue.create_time) * 1000) }}</strong>
        </div>
        <div>
          <span class="eyebrow">24h 互动</span>
          <strong class="positive mono">+{{ compact(props.modelValue.interactions_24h ?? props.modelValue.interactions ?? 0) }}</strong>
        </div>
        <div v-if="props.modelValue.lift">
          <span class="eyebrow">账号中位数</span>
          <strong class="mono">{{ props.modelValue.lift }}×</strong>
        </div>
      </div>

      <!-- 当前总量 + 区间增量 -->
      <div v-if="totals" class="totals-row">
        <span v-for="item in totals" :key="item.key" class="total-cell">
          <small>{{ item.label }}</small>
          <b class="mono">{{ number(item.value) }}</b>
          <em class="mono" :class="item.delta < 0 ? 'negative' : 'positive'">
            {{ item.delta >= 0 ? '+' : '−' }}{{ number(Math.abs(item.delta)) }}
          </em>
        </span>
      </div>

      <div v-if="loading" class="loading">正在读取快照历史…</div>
      <template v-else-if="snapshots.length > 1">
        <div class="chart-block">
          <span class="eyebrow">点赞轨迹</span>
          <AreaChart
            :values="series('digg_count')"
            :labels="snapshots.map((s) => dateTime(s.collected_at))"
            :height="180"
            color="#0da184"
          />
        </div>
        <div class="chart-block">
          <span class="eyebrow">评论轨迹</span>
          <AreaChart
            :values="series('comment_count')"
            :labels="snapshots.map((s) => dateTime(s.collected_at))"
            :height="150"
            color="#2f6fe4"
          />
        </div>
        <p class="foot-note">
          共 {{ number(snapshots.length) }} 条快照 · 最近采集
          {{ dateTime(snapshots.at(-1)?.collected_at) }}
        </p>
      </template>
      <EmptyState v-else title="快照不足" detail="至少两次采集后才能形成趋势。" />
    </template>
    <template #footer>
      <a
        v-if="props.modelValue?.share_url"
        class="btn"
        :href="props.modelValue.share_url"
        target="_blank"
        rel="noopener"
      >在抖音打开</a>
      <button class="btn primary" @click="emit('update:modelValue', null)">关闭</button>
    </template>
  </ModalShell>
</template>

<style scoped>
.meta-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.meta-row strong {
  font-size: 13.5px;
}

.totals-row {
  display: flex;
  flex-wrap: wrap;
  gap: 0;
  margin-bottom: 14px;
  padding: 8px 4px;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}

.total-cell {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 2px 16px;
  border-left: 1px solid var(--line);
  white-space: nowrap;
}

.total-cell:first-child {
  border-left: none;
  padding-left: 6px;
}

.total-cell small {
  color: var(--ink-faint);
  font-size: 10.5px;
}

.total-cell b {
  font-size: 13.5px;
  font-weight: 650;
}

.total-cell em {
  font-style: normal;
  font-size: 11px;
}

.chart-block {
  margin-bottom: 10px;
}

.foot-note {
  color: var(--ink-faint);
  font-size: 11.5px;
}
</style>
