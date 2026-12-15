import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { serviceWorkerSource } from '../vite.config.js';

const shell = ['./', './index.html', './assets/index-test.js', './runtime-config.js', './static-api.js'];

async function activate(source, keys) {
  const listeners = {};
  const deleted = [];
  const messages = [];
  const windows = [{
    url: 'https://example.test/app/',
    postMessage: (message) => { messages.push(message); },
  }];
  const context = {
    self: {
      location: { origin: 'https://example.test' },
      addEventListener: (type, handler) => { listeners[type] = handler; },
      skipWaiting: async () => {},
      clients: {
        claim: async () => {},
        matchAll: async () => windows,
      },
    },
    caches: {
      keys: async () => keys,
      delete: async (key) => { deleted.push(key); },
      open: async () => ({ addAll: async () => {} }),
    },
    Response,
    URL,
  };
  vm.runInNewContext(source, context);
  await listeners.activate({ waitUntil: (promise) => promise });
  return { deleted, messages };
}

test('每次构建使用独立缓存并迁移旧版适配层', () => {
  const first = serviceWorkerSource(shell);
  const second = serviceWorkerSource([...shell, './assets/index-next.js']);
  const cacheName = (source) => source.match(/const CACHE = '([^']+)'/)[1];
  assert.notEqual(cacheName(first), cacheName(second));
  assert.match(first, /const LEGACY_PREFIX = 'panel-metrics-'/);
  assert.match(first, /request\.mode === 'navigate'\).*networkFirst\(request, '\.\/index\.html'\)/);
  assert.match(first, /runtime-config\.js.*static-api\.js/);
});

test('激活时清理旧版 panel-metrics 缓存并通知已打开页面', async () => {
  const source = serviceWorkerSource(shell);
  const current = source.match(/const CACHE = '([^']+)'/)[1];
  const result = await activate(source, ['panel-metrics-v3', 'panel-metrics-previous', current, 'unrelated-cache']);
  assert.deepEqual(result.deleted, ['panel-metrics-v3', 'panel-metrics-previous']);
  assert.equal(result.messages.length, 1);
  assert.equal(result.messages[0].type, 'APP_UPDATED');
});

test('没有旧版缓存时不打扰用户', async () => {
  const source = serviceWorkerSource(shell);
  const current = source.match(/const CACHE = '([^']+)'/)[1];
  const result = await activate(source, [current, 'unrelated-cache']);
  assert.deepEqual(result.deleted, []);
  assert.deepEqual(result.messages, []);
});

test('数据快照忽略时间戳查询参数，断网仍可读取', async () => {
  const listeners = {};
  let responsePromise;
  const context = {
    self: {
      location: { origin: 'https://example.test' },
      addEventListener: (type, handler) => { listeners[type] = handler; },
    },
    caches: {
      open: async () => ({
        match: async (key) => {
          assert.equal(key, 'https://example.test/data/mobile.json');
          return new Response('cached snapshot');
        },
      }),
    },
    fetch: async () => { throw new Error('offline'); },
    Response,
    URL,
  };
  vm.runInNewContext(serviceWorkerSource(shell), context);
  listeners.fetch({
    request: { method: 'GET', mode: 'cors', url: 'https://example.test/data/mobile.json?_=123' },
    respondWith: (promise) => { responsePromise = promise; },
  });
  assert.equal(await (await responsePromise).text(), 'cached snapshot');
});

test('导航在线读取新页面，断网回退离线壳', async () => {
  const listeners = {};
  let responsePromise;
  let online = true;
  const cache = {
    put: async () => {},
    match: async () => new Response('cached shell'),
  };
  const context = {
    self: {
      location: { origin: 'https://example.test' },
      addEventListener: (type, handler) => { listeners[type] = handler; },
    },
    caches: { open: async () => cache },
    fetch: async () => {
      if (!online) throw new Error('offline');
      return new Response('fresh shell');
    },
    Response,
    URL,
  };
  vm.runInNewContext(serviceWorkerSource(shell), context);
  const request = { method: 'GET', mode: 'navigate', url: 'https://example.test/app/' };
  const dispatch = () => {
    listeners.fetch({
      request,
      respondWith: (promise) => { responsePromise = promise; },
    });
    return responsePromise;
  };
  assert.equal(await (await dispatch()).text(), 'fresh shell');
  online = false;
  assert.equal(await (await dispatch()).text(), 'cached shell');
});
