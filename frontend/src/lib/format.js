export const number = (value) => Number(value).toLocaleString('zh-CN');

export const compact = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  const abs = Math.abs(n);
  if (abs >= 1e8) return `${(n / 1e8).toFixed(1).replace('.0', '')}亿`;
  if (abs >= 1e4) return `${(n / 1e4).toFixed(1).replace('.0', '')}万`;
  return number(n);
};

export const signed = (value) => {
  const n = Number(value || 0);
  return n > 0 ? `+${number(n)}` : n < 0 ? `−${number(Math.abs(n))}` : '±0';
};

export const dateTime = (value) => {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? String(value)
    : new Intl.DateTimeFormat('zh-CN', {
        month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
      }).format(date);
};

export const fullDate = (value) => {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? '—'
    : new Intl.DateTimeFormat('zh-CN', {
        year: 'numeric', month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
      }).format(date);
};

export const age = (minutes) => {
  if (minutes == null) return '暂无数据';
  const n = Math.max(0, Number(minutes));
  if (n < 1) return '刚刚';
  if (n < 60) return `${Math.round(n)} 分钟前`;
  if (n < 1440) return `${Math.floor(n / 60)} 小时前`;
  return `${Math.floor(n / 1440)} 天前`;
};

export const publishedAt = (seconds) => (seconds ? new Date(Number(seconds) * 1000) : null);

export const safeLink = (value) => (/^https?:\/\//i.test(String(value || '')) ? value : '');

export const accountStatus = (account) => {
  if (account.enabled === 0) return ['paused', '已暂停'];
  if (account.last_status === 'error') return ['error', '采集失败'];
  if (account.last_status === 'ok') return ['ok', '正常'];
  return ['pending', '待采集'];
};

export const videoTitle = (video) => video.title || '未命名作品';

export const deltaOf = (latest, previous, key) => {
  if (!latest || !previous) return null;
  return Number(latest[key] || 0) - Number(previous[key] || 0);
};
