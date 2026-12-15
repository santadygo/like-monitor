<script setup>
import { computed, ref } from 'vue';
import { compact, number, signed } from '../lib/format';

const props = defineProps({
  values: { type: Array, default: () => [] },
  labels: { type: Array, default: () => [] },
  height: { type: Number, default: 220 },
  color: { type: String, default: '#0da184' },
  unit: { type: String, default: '' },
  type: { type: String, default: 'line' },
  mode: { type: String, default: 'level' },
  showDelta: { type: Boolean, default: true },
});

const W = 720;
const PAD = { top: 14, right: 52, bottom: 24, left: 52 };
const MAX_PLOT_POINTS = 360;
const hover = ref(-1);

// 历史拉到一年后单账号可能上万点。超过上限时按等宽桶聚合：
// 增量图求和（保持合计不变），累计/水平图取桶末值（保持当前水平）。
const plot = computed(() => {
  const values = props.values.map((v) => Number(v || 0));
  const labels = props.labels.map((label) => String(label ?? ''));
  if (values.length <= MAX_PLOT_POINTS) return { values, labels };
  const stride = Math.ceil(values.length / MAX_PLOT_POINTS);
  const outValues = [];
  const outLabels = [];
  for (let start = 0; start < values.length; start += stride) {
    const chunk = values.slice(start, start + stride);
    outValues.push(props.mode === 'delta'
      ? chunk.reduce((sum, value) => sum + value, 0)
      : chunk[chunk.length - 1]);
    outLabels.push(labels[start + chunk.length - 1] || labels[start] || '');
  }
  return { values: outValues, labels: outLabels };
});

const points = computed(() => plot.value.values);
const chartLabels = computed(() => plot.value.labels);
const aggregated = computed(() => props.values.length > points.value.length);

// y 轴按数据实际范围自适应（不再从 0 起），变化得以显现
const domain = computed(() => {
  const vals = points.value;
  if (!vals.length) return { min: 0, max: 1 };
  let min = Math.min(...vals);
  let max = Math.max(...vals);
  if (props.type === 'bar') {
    min = Math.min(0, min);
    max = Math.max(0, max);
  }
  if (min === max) {
    const pad = Math.abs(min) * 0.05 || 1;
    return { min: min - pad, max: max + pad };
  }
  const pad = (max - min) * 0.08;
  return {
    min: min === 0 ? 0 : min - pad,
    max: max === 0 ? 0 : max + pad,
  };
});

const stats = computed(() => {
  const vals = points.value;
  if (!vals.length) return null;
  const sum = vals.reduce((total, value) => total + value, 0);
  return {
    first: vals[0],
    last: vals[vals.length - 1],
    delta: props.mode === 'delta' ? sum : vals[vals.length - 1] - vals[0],
    min: Math.min(...vals),
    max: Math.max(...vals),
  };
});

const geom = computed(() => {
  const { min, max } = domain.value;
  const span = max - min || 1;
  const innerW = W - PAD.left - PAD.right;
  const innerH = props.height - PAD.top - PAD.bottom;
  const n = points.value.length;
  const x = (i) => PAD.left + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const y = (v) => PAD.top + innerH - ((v - min) / span) * innerH;
  const line = points.value
    .map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`)
    .join(' ');
  const area = n
    ? `${line} L${x(n - 1).toFixed(1)},${(PAD.top + innerH).toFixed(1)} L${x(0).toFixed(1)},${(PAD.top + innerH).toFixed(1)} Z`
    : '';
  const gridY = [0, 0.25, 0.5, 0.75, 1].map((t) => ({
    y: PAD.top + innerH * t,
    value: max - span * t,
  }));
  // 横轴最多 5 个刻度，按索引定位
  const tickCount = Math.min(5, n);
  const tickIdx = [
    ...new Set(
      Array.from({ length: tickCount }, (_, k) =>
        Math.round((k * (n - 1)) / Math.max(1, tickCount - 1)),
      ),
    ),
  ];
  const baseline = y(0);
  const band = innerW / Math.max(1, n);
  const barWidth = Math.min(32, Math.max(3, band * 0.58));
  const bars = points.value.map((value, index) => {
    const top = y(value);
    return {
      index,
      x: x(index) - barWidth / 2,
      y: Math.min(top, baseline),
      width: barWidth,
      height: Math.max(0, Math.abs(baseline - top)),
    };
  });
  return { x, y, line, area, gridY, tickIdx, innerH, baseline, bars };
});

// 标签 "11/20 14:31" → 跨天显示日期，同天显示时间
const sameDay = computed(() => {
  const dates = new Set(
    chartLabels.value.filter(Boolean).map((l) => String(l).slice(0, 5)),
  );
  return dates.size <= 1;
});

function tickLabel(index) {
  const label = String(chartLabels.value[index] ?? '');
  if (!label) return `#${index + 1}`;
  const m = label.match(/^(\d{1,2}\/\d{1,2})\s+(\d{1,2}:\d{2})/);
  if (!m) return label.slice(0, 8);
  return sameDay.value ? m[2] : m[1];
}

function axisValue(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  return Math.abs(n) >= 10000 ? compact(n) : number(Math.round(n));
}

const active = computed(() => {
  if (hover.value < 0 || hover.value >= points.value.length) return null;
  return {
    index: hover.value,
    value: points.value[hover.value],
    x: geom.value.x(hover.value),
    y: geom.value.y(points.value[hover.value]),
    label: chartLabels.value[hover.value] || `#${hover.value + 1}`,
  };
});

function onMove(event) {
  const rect = event.currentTarget.getBoundingClientRect();
  const ratio = (event.clientX - rect.left) / rect.width;
  const index = Math.round(ratio * (points.value.length - 1));
  hover.value = Math.max(0, Math.min(points.value.length - 1, index));
}
</script>

<template>
  <div>
    <!-- 起终摘要：不悬停也能读到关键数 -->
    <div v-if="stats" class="chart-stats">
      <span>{{ mode === 'delta' ? (aggregated ? '首段' : '首桶') : '起' }} <b class="mono">{{ compact(stats.first) }}</b></span>
      <span>{{ mode === 'delta' ? (aggregated ? '末段' : '末桶') : '终' }} <b class="mono">{{ compact(stats.last) }}</b></span>
      <span v-if="showDelta">
        {{ mode === 'delta' ? '合计' : 'Δ' }}
        <b class="mono" :class="stats.delta < 0 ? 'negative' : 'positive'">{{ signed(stats.delta) }}</b>
      </span>
      <span class="range">峰 <b class="mono">{{ compact(stats.max) }}</b> · 谷 <b class="mono">{{ compact(stats.min) }}</b></span>
      <span v-if="aggregated" class="range">已按 {{ points.length }} 段聚合</span>
    </div>

    <div class="chart-wrap" @mousemove="onMove" @mouseleave="hover = -1">
      <svg :viewBox="`0 0 ${W} ${height}`" class="chart" role="img" :aria-label="type === 'bar' ? '柱形图' : '趋势图'">
        <defs>
          <linearGradient :id="`fill-${color.replace('#', '')}`" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" :stop-color="color" stop-opacity="0.28" />
            <stop offset="100%" :stop-color="color" stop-opacity="0" />
          </linearGradient>
        </defs>

        <g v-for="(grid, index) in geom.gridY" :key="index">
          <line
            :x1="PAD.left" :x2="W - PAD.right" :y1="grid.y" :y2="grid.y"
            stroke="rgba(23,43,77,0.08)" stroke-dasharray="3 5"
          />
          <text :x="PAD.left - 8" :y="grid.y + 3.5" class="axis-label" text-anchor="end">
            {{ axisValue(grid.value) }}
          </text>
        </g>

        <path v-if="type !== 'bar'" :d="geom.area" :fill="`url(#fill-${color.replace('#', '')})`" />
        <path v-if="type !== 'bar'" :d="geom.line" fill="none" :stroke="color" stroke-width="2.2" />

        <g v-else>
          <line
            :x1="PAD.left" :x2="W - PAD.right"
            :y1="geom.baseline" :y2="geom.baseline"
            stroke="rgba(23,43,77,0.18)"
          />
          <rect
            v-for="bar in geom.bars"
            :key="`b${bar.index}`"
            :x="bar.x"
            :y="bar.y"
            :width="bar.width"
            :height="bar.height"
            :fill="color"
            :opacity="active && active.index === bar.index ? 0.98 : 0.68"
            rx="2"
          />
        </g>

        <!-- 首末点标注 -->
        <template v-if="points.length">
          <circle v-if="type !== 'bar'" :cx="geom.x(0)" :cy="geom.y(points[0])" r="3.5" :fill="color" stroke="#fff" stroke-width="1.5" />
          <circle
            v-if="type !== 'bar'"
            :cx="geom.x(points.length - 1)"
            :cy="geom.y(points[points.length - 1])"
            r="4"
            :fill="color"
            stroke="#fff"
            stroke-width="1.5"
          />
          <text
            :x="geom.x(points.length - 1) + (type === 'bar' ? 0 : 8)"
            :y="geom.y(points[points.length - 1]) - (type === 'bar' ? 6 : -4)"
            class="end-label"
            :text-anchor="type === 'bar' ? 'middle' : 'start'"
            :fill="color"
          >
            {{ compact(points[points.length - 1]) }}
          </text>
        </template>

        <!-- 悬停 -->
        <template v-if="active">
          <line
            :x1="active.x" :x2="active.x" :y1="PAD.top" :y2="height - PAD.bottom"
            stroke="rgba(23,43,77,0.2)" stroke-dasharray="3 4"
          />
          <circle v-if="type !== 'bar'" :cx="active.x" :cy="active.y" r="5" :fill="color" stroke="#fff" stroke-width="2" />
        </template>

        <!-- 横轴：最多 5 个短标签 -->
        <text
          v-for="idx in geom.tickIdx"
          :key="`t${idx}`"
          :x="geom.x(idx)"
          :y="height - 6"
          class="axis-label"
          :text-anchor="idx === 0 ? 'start' : idx === points.length - 1 ? 'end' : 'middle'"
        >
          {{ tickLabel(idx) }}
        </text>
      </svg>

      <div v-if="active" class="tip" :style="{ left: `${Math.min(88, Math.max(12, (active.x / W) * 100))}%` }">
        <strong class="mono">{{ number(active.value) }}{{ unit }}</strong>
        <small>{{ active.label }}</small>
      </div>
    </div>
  </div>
</template>

<style scoped>
.chart-stats {
  display: flex;
  align-items: baseline;
  gap: 10px;
  padding: 2px 16px 6px;
  font-size: 11px;
  color: var(--ink-faint);
  flex-wrap: wrap;
}

.chart-stats > span + span::before {
  content: '·';
  margin-right: 8px;
  color: var(--line-strong);
}

.chart-stats b {
  font-size: 12.5px;
  color: var(--ink);
  font-weight: 600;
}

.chart-stats b.positive {
  color: var(--mint);
}

.chart-stats b.negative {
  color: var(--danger);
}

@media (max-width: 700px) {
  .chart-stats {
    display: grid;
    grid-template-columns: auto auto;
    justify-content: start;
    gap: 4px 18px;
    padding: 4px 14px 6px;
  }

  .chart-stats > span + span::before {
    content: none;
  }
}

.chart-wrap {
  position: relative;
  width: 100%;
}

.chart {
  width: 100%;
  height: auto;
  display: block;
}

.axis-label {
  fill: var(--ink-faint);
  font-size: 10px;
  font-family: var(--mono);
}

.end-label {
  font-size: 10.5px;
  font-family: var(--mono);
  font-weight: 600;
}

.tip {
  position: absolute;
  top: 4px;
  transform: translateX(-50%);
  padding: 7px 11px;
  border-radius: 9px;
  background: #ffffff;
  border: 1px solid var(--line-strong);
  box-shadow: var(--shadow-soft);
  pointer-events: none;
  text-align: center;
  white-space: nowrap;
}

.tip strong {
  display: block;
  font-size: 13px;
  color: var(--mint);
}

.tip small {
  color: var(--ink-faint);
  font-size: 10.5px;
}
</style>
