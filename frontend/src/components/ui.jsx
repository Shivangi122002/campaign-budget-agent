import React from 'react';
import { AlertTriangle, CircleDashed, Loader2, RefreshCw } from 'lucide-react';

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-2xl text-sm text-ink-soft">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Panel({ title, note, action, children, className = '', pad = true }) {
  return (
    <section className={`panel ${className}`}>
      {(title || action) && (
        <header className="flex items-start justify-between gap-3 border-b border-line px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold">{title}</h2>
            {note && <p className="mt-0.5 text-xs text-ink-faint">{note}</p>}
          </div>
          {action}
        </header>
      )}
      <div className={pad ? 'p-5' : ''}>{children}</div>
    </section>
  );
}

const TONES = {
  ok: 'bg-ok-tint text-ok',
  bad: 'bg-bad-tint text-bad',
  warn: 'bg-amber-tint text-amber',
  info: 'bg-cobalt-tint text-cobalt-dark',
  muted: 'bg-canvas text-ink-soft',
};
export function Badge({ tone = 'muted', children, title }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}

export function Loading({ label = 'Loading…' }) {
  return (
    <div role="status" className="flex items-center justify-center gap-2 py-16 text-sm text-ink-soft">
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> {label}
    </div>
  );
}

export function ErrorState({ error, onRetry }) {
  const offline = error?.code === 'network_error';
  return (
    <div role="alert" className="panel mx-auto my-10 max-w-xl p-6 text-center">
      <AlertTriangle className="mx-auto h-8 w-8 text-bad" aria-hidden />
      <h2 className="mt-3 text-base font-semibold">{offline ? 'Backend not reachable' : 'Could not load this data'}</h2>
      <p className="mt-1 text-sm text-ink-soft">{error?.message || 'Unknown error'}</p>
      {offline && (
        <pre className="mx-auto mt-3 max-w-full overflow-x-auto rounded-lg bg-canvas px-3 py-2 text-left text-xs">python3 code/api/server.py --port 8000</pre>
      )}
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn-quiet mt-4">
          <RefreshCw className="h-4 w-4" aria-hidden /> Try again
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, children, icon: Icon = CircleDashed }) {
  return (
    <div className="px-6 py-14 text-center">
      <Icon className="mx-auto h-8 w-8 text-ink-faint" aria-hidden />
      <h3 className="mt-3 text-sm font-semibold">{title}</h3>
      {children && <p className="mx-auto mt-1 max-w-md text-sm text-ink-soft">{children}</p>}
    </div>
  );
}

/** Wraps a useApi() result: handles loading + error, then renders children(data). */
export function Async({ state, children }) {
  if (state.loading && !state.data) return <Loading />;
  if (state.error) return <ErrorState error={state.error} onRetry={state.reload} />;
  if (!state.data) return null;
  return children(state.data);
}

export function Notice({ tone = 'info', children }) {
  const cls = { info: 'border-cobalt/30 bg-cobalt-tint', warn: 'border-amber/40 bg-amber-tint', bad: 'border-bad/30 bg-bad-tint' }[tone];
  return <div className={`rounded-lg border px-4 py-3 text-sm ${cls}`}>{children}</div>;
}

export function Stat({ label, value, hint }) {
  return (
    <div>
      <div className="text-xs font-medium text-ink-soft">{label}</div>
      <div className="mt-1 text-2xl font-semibold tracking-tight">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-ink-faint">{hint}</div>}
    </div>
  );
}

export const chartColors = { allocated: '#1E5BD8', unallocated: '#D9A441', teal: '#1A9E9E', violet: '#7A5AF8', slate: '#8A94A6', ok: '#1A8756', bad: '#C0392B' };
export const axisProps = { tick: { fontSize: 12, fill: '#778194' }, tickLine: false, axisLine: { stroke: '#E2E5EA' } };
