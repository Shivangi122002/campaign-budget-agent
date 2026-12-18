const usdFmt = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 2, minimumFractionDigits: 0 });
export const usd = (n) => (n === null || n === undefined || Number.isNaN(n) ? '—' : usdFmt.format(n));
export const usdCompact = (n) =>
  n === null || n === undefined ? '—' : new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', notation: 'compact', maximumFractionDigits: 1 }).format(n);
export const num = (n) => (n === null || n === undefined ? '—' : new Intl.NumberFormat('en-US').format(n));
export const pct = (n, d = 1) => (n === null || n === undefined ? '—' : `${Number(n).toFixed(d)}%`);
export const humanize = (s) => (s ? String(s).replace(/_/g, ' ') : '—');
export function when(iso) {
  if (!iso) return 'unknown';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}
