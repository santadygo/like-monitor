const staticMode = window.PANEL_MODE === 'static';

async function request(path, options = {}) {
  let result;
  if (staticMode) {
    result = await window.PanelStaticApi.request(path, options);
  } else {
    const response = await fetch(path, options);
    result = await response.json().catch(() => ({ ok: false, error: `HTTP ${response.status}` }));
    if (!response.ok && result.ok !== false) {
      result = { ok: false, error: `HTTP ${response.status}` };
    }
  }
  if (result.ok === false) throw new Error(result.error || '请求失败');
  return result.data;
}

function body(payload) {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  };
}

export const api = {
  overview: () => request('/api/overview'),
  insights: (hours = 24) => request(`/api/insights?hours=${hours}`),
  compare: (hours = 24) => request(`/api/compare?hours=${hours}&limit=50`),
  highlights: () => request('/api/highlights'),
  report: (period = 'daily') => request(`/api/reports?period=${period}`),
  followers: (id, hours = 0) => request(`/api/accounts/${id}/followers?hours=${hours}`),
  accountVideos: (id) => request(`/api/accounts/${id}/videos`),
  snapshots: (id, hours = 0) => request(`/api/videos/${encodeURIComponent(id)}/snapshots?hours=${hours}`),
  search: (keyword) => request('/api/accounts/search', body({ keyword })),
  addAccount: (payload) => request('/api/accounts', body(payload)),
  setEnabled: (id, enabled) => request(`/api/accounts/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) }),
  setMeta: (id, payload) => request(`/api/accounts/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
  removeAccount: (id) => request(`/api/accounts/${id}`, { method: 'DELETE' }),
  collect: (payload = {}) => request('/api/jobs/collect', body(payload)),
  jobStatus: () => request('/api/jobs/status'),
  // 小红书是独立采集链路，接口和数据结构都与抖音账号分开。
  xhsAccounts: () => request('/api/xhs/accounts'),
  xhsAccountNotes: (id, limit = 100) => request(`/api/xhs/accounts/${id}/notes?limit=${limit}`),
  xhsAccountSnapshots: (id, limit = 300) => request(`/api/xhs/accounts/${id}/snapshots?limit=${limit}`),
  xhsJobStatus: () => request('/api/xhs/jobs/status'),
  xhsCollect: (payload = {}) => request('/api/xhs/jobs/collect', body(payload)),
  setXhsEnabled: (id, enabled) => request(`/api/xhs/accounts/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) }),
  async exportXhsCsv(accountId) {
    const suffix = accountId ? `?account_id=${accountId}` : '';
    if (staticMode) {
      const result = await request(`/api/xhs/export.csv${suffix}`);
      return new Blob([result.csv], { type: 'text/csv;charset=utf-8' });
    }
    const response = await fetch(`/api/xhs/export.csv${suffix}`);
    if (!response.ok) throw new Error('小红书导出失败');
    return response.blob();
  },
  system: () => request('/api/system'),
  github: () => request('/api/integrations/github'),
  githubRuns: () => request('/api/integrations/github/runs'),
  githubSeed: () => request('/api/integrations/github/seed', body({})),
  githubSync: () => request('/api/integrations/github/sync', body({})),
  dispatch: (payload = {}) => request('/api/integrations/github/dispatch', body(payload)),
  alerts: () => request('/api/integrations/alerts'),
  testAlert: () => request('/api/integrations/alerts/test', body({})),
  async exportCsv(accountId) {
    const suffix = accountId ? `?account_id=${accountId}` : '';
    if (staticMode) {
      const result = await request(`/api/export.csv${suffix}`);
      return new Blob([result.csv], { type: 'text/csv;charset=utf-8' });
    }
    const response = await fetch(`/api/export.csv${suffix}`);
    if (!response.ok) throw new Error('导出失败');
    return response.blob();
  },
};

export function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export const isReadonly = staticMode;
