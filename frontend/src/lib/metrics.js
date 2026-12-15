/* 互动指标与增量聚合：总览、账号详情、作品曲线共用同一套口径。 */

export const VIDEO_METRICS = Object.freeze([
  { key: 'digg_delta', column: 'digg_count', label: '点赞', color: '#0da184' },
  { key: 'comment_delta', column: 'comment_count', label: '评论', color: '#2f6fe4' },
  { key: 'share_delta', column: 'share_count', label: '分享', color: '#c77f12' },
  { key: 'collect_delta', column: 'collect_count', label: '收藏', color: '#7c5cf0' },
]);

export const FOLLOWER_METRIC = Object.freeze({
  key: 'follower_delta',
  column: 'follower_count',
  label: '粉丝',
  color: '#e2446c',
});

export const TOTAL_METRIC = Object.freeze({
  key: 'total',
  label: '互动合计',
  color: '#0c9d80',
});

export const ACCOUNT_METRICS = Object.freeze([
  TOTAL_METRIC, ...VIDEO_METRICS, FOLLOWER_METRIC,
]);

export const VIDEO_SCOPE_METRICS = Object.freeze([
  TOTAL_METRIC, ...VIDEO_METRICS,
]);

export const INTERACTION_KEYS = Object.freeze(VIDEO_METRICS.map((metric) => metric.key));

export function zeroSeries(length, keys = INTERACTION_KEYS) {
  return Object.fromEntries(keys.map((key) => [key, Array.from({ length }, () => 0)]));
}

export function sumSeries(series, keys = INTERACTION_KEYS) {
  const length = Math.max(0, ...keys.map((key) => series?.[key]?.length || 0));
  const result = Array.from({ length }, () => 0);
  for (const key of keys) {
    for (let index = 0; index < length; index += 1) {
      result[index] += Number(series?.[key]?.[index] || 0);
    }
  }
  return result;
}

export function cumulative(values) {
  let total = 0;
  return (values || []).map((value) => {
    total += Number(value || 0);
    return total;
  });
}

export function sumValues(values) {
  return (values || []).reduce((total, value) => total + Number(value || 0), 0);
}

/**
 * 把作品快照差值装进账号分时图的同一组小时桶。
 * 传入的快照可包含窗口前最后一条基线；基线不单独占桶，首条窗口内
 * 快照的差值归入它所在小时。
 */
export function bucketVideoIncrements(snapshots, timeline) {
  const hours = Math.max(1, Number(timeline?.hours || 24));
  const start = Date.parse(timeline?.times?.[0] || timeline?.start || '');
  const buckets = zeroSeries(hours);
  const total = Array.from({ length: hours }, () => 0);
  if (!Number.isFinite(start)) return { series: { ...buckets, total }, points: 0 };

  const sorted = [...(snapshots || [])].sort((left, right) => {
    const diff = (Date.parse(left?.collected_at) || 0) - (Date.parse(right?.collected_at) || 0);
    return diff || (Number(left?.id || 0) - Number(right?.id || 0));
  });

  let previous = null;
  let points = 0;
  for (const snapshot of sorted) {
    const at = Date.parse(snapshot?.collected_at);
    if (!Number.isFinite(at)) continue;
    if (previous) {
      const index = Math.floor((at - start) / 3_600_000);
      if (index >= 0 && index < hours) {
        points += 1;
        for (const metric of VIDEO_METRICS) {
          const delta = Number(snapshot?.[metric.column] || 0) - Number(previous?.[metric.column] || 0);
          buckets[metric.key][index] += delta;
          total[index] += delta;
        }
      }
    }
    previous = snapshot;
  }

  return { series: { ...buckets, total }, points };
}
