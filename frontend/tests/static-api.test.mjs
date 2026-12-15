import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../public/static-api.js', import.meta.url), 'utf8');

function account(id, nickname) {
  return {
    id,
    nickname,
    sec_uid: `sec-${id}`,
    followers: { latest: { follower_count: 1000, collected_at: '2026-11-25T12:00:00+08:00' } },
    videos: [{
      aweme_id: `900${id}`,
      title: `作品 ${id}`,
      create_time: 1795550400,
      share_url: `https://example.invalid/${id}`,
      latest: { digg_count: 10, comment_count: 2, share_count: 3, collect_count: 4, collected_at: '2026-11-25T12:00:00+08:00' },
    }],
  };
}

function createAdapter(overrides = {}, videoFiles = {}, followerFiles = {}) {
  const accounts = [account(1, '=公式,测试'), account(2, '普通账号')];
  accounts[0].all_videos = [
    ...accounts[0].videos,
    { ...accounts[0].videos[0], aweme_id: '9011', title: '历史作品' },
  ];
  const data = {
    generated_at: '2026-11-25T12:00:00+08:00',
    overview: {
      accounts,
      collector: { running: false },
      stats: { videos: 2, snapshots: 2 },
    },
    insights: { 1: { window_hours: 1 }, 24: { window_hours: 24 } },
    compare: { 24: { window_hours: 24 } },
    highlights: { new_videos: [], breakouts: [] },
    reports: { daily: { period: 'daily' }, weekly: { period: 'weekly' } },
  };
  const requests = [];
  const context = vm.createContext({
    window: { PANEL_MODE: 'static', PANEL_DATA_URL: './data/mobile.json' },
    document: { documentElement: { dataset: {} } },
    location: { href: 'https://example.invalid/panel-metrics/' },
    localStorage: { getItem: () => null, setItem: () => {} },
    URL,
    Date,
    JSON,
    encodeURIComponent,
    fetch: async (url) => {
      requests.push(String(url));
      if (String(url).includes('mobile.json')) return { ok: true, json: async () => data };
      const followers = String(url).match(/mobile-followers\/(\d+)\.json/);
      if (followers) {
        const payload = followerFiles[followers[1]];
        return payload
          ? { ok: true, json: async () => payload }
          : { ok: false, status: 404, json: async () => ({}) };
      }
      const videos = String(url).match(/mobile-videos\/(\d+)\.json/);
      if (videos) {
        const payload = videoFiles[videos[1]];
        return payload
          ? { ok: true, json: async () => payload }
          : { ok: false, status: 404, json: async () => ({}) };
      }
      return { ok: true, json: async () => overrides };
    },
  });
  vm.runInContext(source, context);
  return { api: context.window.PanelStaticApi, requests };
}

test('公开写操作返回只读错误且不产生额外网络请求', async () => {
  const { api, requests } = createAdapter();
  await api.request('/api/overview');
  const count = requests.length;
  const result = await api.request('/api/jobs/collect', { method: 'POST', body: '{}' });
  assert.equal(result.ok, false);
  assert.match(result.error, /只读/);
  assert.equal(requests.length, count);
});

test('公开 CSV 对齐本机列、防公式注入并限制到指定账号', async () => {
  const videos = [
    account(1, '=公式,测试').videos[0],
    { ...account(1, '=公式,测试').videos[0], aweme_id: '9101', title: '按需作品' },
  ];
  const { api } = createAdapter({}, {
    1: { account: { id: 1, nickname: '=公式,测试', sec_uid: 'sec-1' }, videos, total: 2 },
  });
  const { data } = await api.request('/api/export.csv?account_id=1');
  const [header, row] = data.csv.replace(/^﻿/, '').split('\r\n');
  assert.equal(header, '"账号","sec_uid","粉丝数","粉丝采集时间","视频ID","标题","发布时间","点赞","评论","分享","收藏","采集时间","视频链接"');
  assert.ok(row.startsWith("\"'=公式,测试\",\"sec-1\",\"1000\","));
  assert.ok(row.includes('9001'));
  assert.ok(data.csv.includes('9101'));
  assert.ok(!data.csv.includes('9011'));
  assert.ok(!data.csv.includes('sec-2'));
});

test('粉丝历史按小时窗口过滤，默认 24 小时不返回全量', async () => {
  const followers = {
    generated_at: '2026-11-25T12:00:00+08:00',
    account: { id: 1, nickname: '=公式,测试', sec_uid: 'sec-1' },
    snapshots: [
      { id: 1, collected_at: '2026-11-24T09:00:00+08:00', follower_count: 900 },
      { id: 2, collected_at: '2026-11-25T11:00:00+08:00', follower_count: 980 },
      { id: 3, collected_at: '2026-11-25T12:00:00+08:00', follower_count: 1000 },
    ],
  };
  const { api } = createAdapter({}, {}, { 1: followers });
  const all = await api.request('/api/accounts/1/followers?hours=0');
  const day = await api.request('/api/accounts/1/followers?hours=24');
  assert.deepEqual(Array.from(all.data.snapshots, (item) => item.id), [1, 2, 3]);
  assert.deepEqual(Array.from(day.data.snapshots, (item) => item.id), [2, 3]);
});

test('公开账号作品接口返回全部在库作品而不是仅 top3', async () => {
  const videos = [
    account(1, '=公式,测试').videos[0],
    { ...account(1, '=公式,测试').videos[0], aweme_id: '9011', title: '历史作品' },
  ];
  const { api } = createAdapter({}, {
    1: { account: { id: 1, nickname: '=公式,测试', sec_uid: 'sec-1' }, videos, total: 2 },
  });
  const { ok, data } = await api.request('/api/accounts/1/videos');
  assert.equal(ok, true);
  assert.equal(data.total, 2);
  assert.deepEqual(Array.from(data.videos, (item) => item.aweme_id), ['9001', '9011']);
  assert.equal((await api.request('/api/accounts/999/videos')).ok, false);
});

test('旧缓存没有 mobile-videos 文件时回退到 all_videos', async () => {
  const { api } = createAdapter();
  const { ok, data } = await api.request('/api/accounts/1/videos');
  assert.equal(ok, true);
  assert.equal(data.total, 2);
  assert.deepEqual(Array.from(data.videos, (item) => item.aweme_id), ['9001', '9011']);
});

test('作品窗口按导出时间过滤并保留窗口内首条作为基线', async () => {
  const snapshots = [
    { id: 1, collected_at: '2026-11-24T09:00:00+08:00' },
    { id: 2, collected_at: '2026-11-25T11:00:00+08:00' },
    { id: 3, collected_at: '2026-11-25T12:00:00+08:00' },
  ];
  const { api } = createAdapter({ generated_at: '2026-11-25T12:00:00+08:00', snapshots });
  const all = await api.request('/api/videos/9001/snapshots?hours=0');
  const day = await api.request('/api/videos/9001/snapshots?hours=24');
  assert.deepEqual(Array.from(all.data.snapshots, (item) => item.id), [1, 2, 3]);
  assert.deepEqual(Array.from(day.data.snapshots, (item) => item.id), [2, 3]);
});

test('静态模式核心接口走统一信封，写接口与集成接口拒绝', async () => {
  const { api } = createAdapter();
  const overview = await api.request('/api/overview');
  assert.equal(overview.ok, true);
  assert.equal(overview.data.accounts.length, 2);
  assert.equal((await api.request('/api/insights?hours=24')).ok, true);
  assert.equal((await api.request('/api/insights?hours=1')).data.window_hours, 1);
  assert.equal((await api.request('/api/compare?hours=24')).ok, true);
  assert.equal((await api.request('/api/highlights')).ok, true);
  assert.equal((await api.request('/api/reports?period=weekly')).data.period, 'weekly');
  assert.equal((await api.request('/api/jobs/status')).data.runs.length, 0);
  assert.equal((await api.request('/api/integrations/github')).ok, false);
  assert.equal((await api.request('/api/integrations/alerts/test', { method: 'POST', body: '{}' })).ok, false);
});

test('schema 1 旧快照自动映射为 overview/compare 且不带 ok 残留', async () => {
  const legacy = {
    schema: 1,
    generated_at: '2026-11-27T08:31:28+08:00',
    state: { ok: true, accounts: [account(7, '旧版账号')], collector: { running: false }, stats: {} },
    rankings: {
      24: { ok: true, window_hours: 24, accounts: [{ id: 7, nickname: '旧版账号', interactions: 5 }] },
    },
    insights: { 24: { ok: true, summary: {} } },
    highlights: { ok: true, new_videos: [] },
    reports: { daily: { ok: true, period: 'daily' }, weekly: { ok: true, period: 'weekly' } },
  };
  const requests = [];
  const context = vm.createContext({
    window: { PANEL_MODE: 'static', PANEL_DATA_URL: './data/mobile.json' },
    document: { documentElement: { dataset: {} } },
    location: { href: 'https://example.invalid/panel-metrics/' },
    localStorage: { getItem: () => null, setItem: () => {} },
    URL,
    Date,
    JSON,
    encodeURIComponent,
    fetch: async (url) => {
      requests.push(String(url));
      return { ok: true, json: async () => legacy };
    },
  });
  vm.runInContext(source, context);
  const api = context.window.PanelStaticApi;

  const overview = await api.request('/api/overview');
  assert.equal(overview.ok, true);
  assert.equal(overview.data.accounts[0].nickname, '旧版账号');
  assert.equal('ok' in overview.data, false);

  const compare = await api.request('/api/compare?hours=24');
  assert.equal(compare.ok, true);
  assert.equal(compare.data.window_hours, 24);
  assert.equal('ok' in compare.data, false);

  assert.equal((await api.request('/api/compare?hours=168')).ok, false);
});

test('refresh 真的重新取数，而普通请求不再重复拉 mobile.json', async () => {
  let generation = 0;
  let snapshots = 0;
  const context = vm.createContext({
    window: { PANEL_MODE: 'static', PANEL_DATA_URL: './data/mobile.json' },
    document: { documentElement: { dataset: {} } },
    location: { href: 'https://example.invalid/panel-metrics/' },
    localStorage: { getItem: () => null, setItem: () => {} },
    URL,
    Date,
    JSON,
    encodeURIComponent,
    fetch: async () => {
      snapshots += 1;
      return { ok: true, json: async () => ({ overview: { generation } }) };
    },
  });
  vm.runInContext(source, context);
  const api = context.window.PanelStaticApi;

  assert.equal((await api.request('/api/overview')).data.generation, 0);

  // 第二次普通请求应命中内存快照，不再产生网络往返。
  const before = snapshots;
  assert.equal((await api.request('/api/overview')).data.generation, 0);
  assert.equal(snapshots, before);

  // 刷新必须绕过缓存拿到新数据——这正是原先失效的路径。
  generation = 1;
  await api.refresh();
  assert.equal((await api.request('/api/overview')).data.generation, 1);
  assert.equal(snapshots, before + 1);
});

test('公开只读模式将设置路由重定向到总览', () => {
  const routerSource = readFileSync(new URL('../src/router.js', import.meta.url), 'utf8')
    .replace(/^import .*;\n/gm, '')
    .replace('export default router;', 'globalThis.router = router;');
  let guard;
  vm.runInNewContext(routerSource, {
    createRouter: () => ({ beforeEach: (callback) => { guard = callback; } }),
    createWebHashHistory: () => ({}),
    isReadonly: true,
  });
  assert.equal(guard({ name: 'settings' }).name, 'overview');
  assert.equal(guard({ name: 'trends' }), undefined);
});
