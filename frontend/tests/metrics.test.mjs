import assert from 'node:assert/strict';
import test from 'node:test';
import { bucketVideoIncrements, cumulative, sumSeries } from '../src/lib/metrics.js';

const timeline = {
  hours: 2,
  start: '2026-11-27T10:00:00+08:00',
  times: ['2026-11-27T10:00:00+08:00', '2026-11-27T11:00:00+08:00'],
};

test('作品快照按小时桶聚合并把窗口前基线用于首桶', () => {
  const { series, points } = bucketVideoIncrements([
    { id: 1, collected_at: '2026-11-27T09:30:00+08:00', digg_count: 100, comment_count: 10, share_count: 1, collect_count: 2 },
    { id: 2, collected_at: '2026-11-27T10:30:00+08:00', digg_count: 120, comment_count: 12, share_count: 2, collect_count: 3 },
    { id: 3, collected_at: '2026-11-27T11:30:00+08:00', digg_count: 150, comment_count: 20, share_count: 5, collect_count: 9 },
  ], timeline);

  assert.equal(points, 2);
  assert.deepEqual(series.digg_delta, [20, 30]);
  assert.deepEqual(series.comment_delta, [2, 8]);
  assert.deepEqual(series.share_delta, [1, 3]);
  assert.deepEqual(series.collect_delta, [1, 6]);
  assert.deepEqual(series.total, [24, 47]);
});

test('累计曲线与多指标合计按桶顺序累加', () => {
  const series = {
    digg_delta: [20, 30],
    comment_delta: [2, 8],
    share_delta: [1, 3],
    collect_delta: [1, 6],
  };
  assert.deepEqual(sumSeries(series), [24, 47]);
  assert.deepEqual(cumulative([24, 47]), [24, 71]);
});
