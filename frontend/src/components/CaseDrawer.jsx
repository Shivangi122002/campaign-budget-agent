import React, { useEffect } from 'react';
import { X } from 'lucide-react';
import { useApi } from '../lib/api.js';
import { humanize, usd } from '../lib/format.js';
import { Async, Badge } from './ui.jsx';

function Section({ title, children }) {
  return (
    <section className="border-t border-line px-5 py-4">
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      {children}
    </section>
  );
}

const metricText = (m) => {
  if (!m) return '—';
  const v = m.value === null || m.value === undefined ? 'n/a' : m.value;
  return `${v}${m.unit === 'percent' ? '%' : m.unit === 'USD' ? ' USD' : ''}`;
};

function Body({ data }) {
  const { case: c, derived: d, trace } = data;
  const allocs = c.allocations_json || [];
  const metrics = c.decision_metrics_json || [];
  const comps = c.comparisons_json || [];
  const creative = c.creative_recommendations_json || [];
  const refs = c.evidence_refs_json || [];
  return (
    <>
      <div className="px-5 pb-4">
        {d.request && <p className="text-sm text-ink-soft">{d.request.replace(/^Request: /, '')}</p>}
        <dl className="mt-3 grid grid-cols-3 gap-3 text-sm">
          <div><dt className="text-xs text-ink-faint">Budget</dt><dd className="font-semibold">{usd(d.budget)}</dd></div>
          <div><dt className="text-xs text-ink-faint">Allocated</dt><dd className="font-semibold text-cobalt-dark">{usd(d.allocated)}</dd></div>
          <div><dt className="text-xs text-ink-faint">Unallocated</dt><dd className="font-semibold text-amber">{usd(d.unallocated)}</dd></div>
        </dl>
      </div>
      <Section title="Decision rationale"><p className="text-sm leading-relaxed text-ink-soft">{c.rationale}</p></Section>
      <Section title={`Allocations (${allocs.length})`}>
        {allocs.length === 0 ? (
          <p className="text-sm text-ink-soft">Nothing was funded for this request.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {allocs.map((a, i) => (
              <li key={i} className="flex justify-between gap-3">
                <span>{a.ad_variant_id} · {d.regions[a.scope?.scope_id]?.name || a.scope?.scope_id}</span>
                <span className="font-medium">{usd(a.allocation_usd)}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
      {metrics.length > 0 && (
        <Section title="Evidence metrics at the cutoff">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-ink-faint"><tr><th className="pb-1 pr-3 font-medium">Ad / scope</th><th className="pb-1 pr-3 font-medium">Primary</th><th className="pb-1 font-medium">Secondary</th></tr></thead>
              <tbody>
                {metrics.map((m, i) => (
                  <tr key={i} className="border-t border-line align-top">
                    <td className="py-1.5 pr-3">{m.ad_variant_id}<br /><span className="text-ink-faint">{d.regions[m.scope?.scope_id]?.name || m.scope?.scope_id}</span></td>
                    <td className="py-1.5 pr-3">{humanize(m.primary?.name)}: {metricText(m.primary)} <Badge tone={m.primary?.status === 'confirmed' ? 'ok' : 'warn'}>{m.primary?.status}</Badge></td>
                    <td className="py-1.5">
                      {m.secondary ? (<>{metricText(m.secondary)} <span className="text-ink-faint">({m.secondary.operator} {m.secondary.limit})</span>{' '}
                        <Badge tone={m.secondary.meets_limit === true ? 'ok' : m.secondary.meets_limit === false ? 'bad' : 'warn'}>{m.secondary.meets_limit === true ? 'meets limit' : m.secondary.meets_limit === false ? 'misses limit' : m.secondary.status}</Badge></>) : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}
      {comps.length > 0 && (
        <Section title="Comparisons">
          <ul className="space-y-3 text-sm text-ink-soft">
            {comps.map((x, i) => (
              <li key={i}>
                <Badge tone={x.status === 'analyzed' ? 'info' : 'muted'}>{x.status}</Badge>{' '}
                <span className="font-medium text-ink">{x.comparison_id || 'proposed test'}</span>
                <p className="mt-1">{x.finding || x.decision_rule}</p>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {creative.length > 0 && (
        <Section title="Creative recommendations">
          <ul className="space-y-2 text-sm text-ink-soft">
            {creative.map((x, i) => (<li key={i}><span className="font-medium text-ink">{x.ad_variant_id} · {x.element}:</span> {x.proposed_change} <span className="text-ink-faint">({x.reason})</span></li>))}
          </ul>
        </Section>
      )}
      <Section title={`Evidence cited (${refs.length})`}>
        <ul className="space-y-1.5 text-xs text-ink-soft">
          {refs.map((r, i) => (<li key={i}><span className="font-medium text-ink">{r.source_id}</span> — {r.detail}</li>))}
        </ul>
      </Section>
      {trace && (
        <Section title={`Agent trace (${trace.tool_calls.length} tool calls, cutoff ${trace.as_of})`}>
          <ol className="list-decimal space-y-1 pl-5 text-xs text-ink-soft">
            {trace.tool_calls.map((t) => (<li key={t.step}><span className="font-medium text-ink">{t.tool}</span></li>))}
          </ol>
        </Section>
      )}
    </>
  );
}

export default function CaseDrawer({ caseId, onClose }) {
  const state = useApi(caseId ? `/api/cases/${encodeURIComponent(caseId)}` : null);
  useEffect(() => {
    if (!caseId) return undefined;
    const onKey = (e) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [caseId, onClose]);
  if (!caseId) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true" aria-label={`Details for ${caseId}`}>
      <button type="button" className="absolute inset-0 bg-ink/30" onClick={onClose} aria-label="Close details" />
      <aside className="relative flex h-full w-full max-w-xl flex-col bg-white shadow-lift">
        <header className="flex items-center justify-between px-5 py-4">
          <div>
            <div className="text-xs text-ink-faint">Request</div>
            <h2 className="text-lg font-semibold">{caseId}{state.data?.derived?.campaign ? ` · ${state.data.derived.campaign}` : ''}</h2>
          </div>
          <button type="button" onClick={onClose} className="btn-quiet px-2" aria-label="Close"><X className="h-4 w-4" aria-hidden /></button>
        </header>
        <div className="flex-1 overflow-y-auto pb-8">
          <Async state={state}>{(data) => <Body data={data} />}</Async>
        </div>
      </aside>
    </div>
  );
}
