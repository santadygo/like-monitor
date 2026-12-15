import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { resolve } from 'node:path';
import { writeFileSync, readdirSync, existsSync } from 'node:fs';
import { createHash } from 'node:crypto';

export function serviceWorkerSource(shell) {
  const buildId = createHash('sha256').update(shell.join('\n')).digest('hex').slice(0, 12);
  return `const CACHE = 'panel-metrics-${buildId}';
const LEGACY_PREFIX = 'panel-metrics-';
const SHELL = ${JSON.stringify(shell)};
self.addEventListener('install', event => event.waitUntil(
  caches.open(CACHE).then(cache => cache.addAll(SHELL)).then(() => self.skipWaiting())
));
self.addEventListener('activate', event => event.waitUntil((async () => {
  const keys = await caches.keys();
  const replaced = keys.some(key => key !== CACHE && key.startsWith(LEGACY_PREFIX));
  await Promise.all(keys.filter(key => key !== CACHE && key.startsWith(LEGACY_PREFIX)).map(key => caches.delete(key)));
  await self.clients.claim();
  if (replaced) {
    const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    windows.forEach(client => client.postMessage({ type: 'APP_UPDATED' }));
  }
})()));
async function networkFirst(request, fallback) {
  const cache = await caches.open(CACHE);
  const url = new URL(request.url);
  const key = url.pathname.includes('/data/') ? url.origin + url.pathname : request;
  try {
    const response = await fetch(request, { cache: 'no-store' });
    if (response.ok) cache.put(key, response.clone()).catch(() => {});
    return response;
  } catch (error) {
    const hit = await cache.match(key) || (fallback ? await cache.match(fallback) : null);
    return hit || new Response('离线', { status: 503 });
  }
}
self.addEventListener('fetch', event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return;
  if (request.mode === 'navigate') return event.respondWith(networkFirst(request, './index.html'));
  if (url.pathname.includes('/data/') || url.pathname.endsWith('/runtime-config.js') || url.pathname.endsWith('/static-api.js')) {
    return event.respondWith(networkFirst(request));
  }
  event.respondWith(caches.match(request).then(hit => hit || fetch(request).then(response => {
    if (response.ok) caches.open(CACHE).then(cache => cache.put(request, response.clone())).catch(() => {});
    return response;
  })));
});
`;
}

function offlineShell() {
  return {
    name: 'offline-shell',
    closeBundle() {
      const out = resolve(import.meta.dirname, '../dist/pwa-site/assets');
      const files = existsSync(out) ? readdirSync(out).filter((name) => /\.(js|css)$/.test(name)) : [];
      const shell = [
        './',
        './index.html',
        ...files.map((name) => `./assets/${name}`),
        './runtime-config.js',
        './static-api.js',
        './manifest.webmanifest',
        './icon.svg',
        './icon-192.png',
        './icon-512.png',
      ];
      writeFileSync(
        resolve(import.meta.dirname, '../dist/pwa-site/sw.js'),
        serviceWorkerSource(shell),
      );
    },
  };
}

export default defineConfig({
  base: './',
  plugins: [vue(), offlineShell()],
  resolve: { alias: { '@': resolve(import.meta.dirname, 'src') } },
  build: {
    outDir: resolve(import.meta.dirname, '../dist/pwa-site'),
    emptyOutDir: true,
    target: 'es2022',
    cssCodeSplit: false,
    assetsInlineLimit: 8192,
  },
  server: {
    host: '127.0.0.1',
    proxy: { '/api': 'http://127.0.0.1:8897' },
  },
});
