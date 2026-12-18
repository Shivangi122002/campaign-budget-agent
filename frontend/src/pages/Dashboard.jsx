import React from 'react';
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { CheckCircle2, XCircle, AlertTriangle } from 'lucide-react';
import { useApi } from '../lib/api.js';
import { num, pct, usd, usdCompact, when } from '../lib/format.js';
import { Async, Badge, Panel, PageHeader, Stat, axisProps, chartColors } from '../components/ui.jsx';

function Ledger({ t }) {
  const allocPct = t.budget ? (100 * t.allocated) / t.budget : 0;
  return (
    <section className="panel overflow-hidden" aria-label="Budget ledger">
      <div className="grid gap-6 p-6 sm:grid-cols-3">
        <div>
          <div className="text-sm text-ink-soft">Total campaign budget</div>
          <div className="mt-1 text-4xl font-semibold tracking-tight">{usd(t.budget)}</div>
          <div className="mt-1 text-xs text-ink-faint">Sum of all {num(t.cases)} request budgets</div>
        </div>
        <div>
          <div className="flex items-center gap-2 text-sm text-ink-soft">
            <span className="h-2.5 w-2.5 rounded-sm bg-cobalt" aria-hidden /> Total allocated
          </div>
          <div className="mt-1 text-4xl font-semibold tracking-tight text-cobalt-dark">{usd(t.allocated)}</div>
          <div className="mt-1 text-xs text-ink-faint">{num(t.placements)} funded placements</div>
        </div>
        <div>
          <div className="flex items-center gap-2 text-sm text-ink-soft">
            <span className="h-2.5 w-2.5 rounded-sm bg-[#D9A441]" aria-hidden /> Remaining budget
          </div>
          <div className="mt-1 text-4xl font-semibold tracking-tight text-amber">{usd(t.unallocated)}</div>
          <div className="mt-1 text-xs text-ink-faint">Left unallocated where no proven placement had room</div>
        </div>
      </div>
      <div className="px-6 pb-6">
        <div className="flex h-5 w-full overflow-hidden rounded-md bg-amber-tint" role="img" aria-label={`${pct(allocPct)} of budget allocated`}>
          <div className="h-full bg-cobalt" style={{ width: `${allocPct}%` }} />
          <div className="h-full flex-1 bg-[#D9A441]" />
        </div>
        <div className="mt-2 flex justify-between text-xs text-ink-soft">
          <span>{pct(allocPct, 2)} utilized</span>
          <span>{pct(100 - allocPct, 2)} remaining</span>
        </div>
      </div>
    </section>
  );
}

function StatusCell({ s, validation }) {
  const c = s.status_counts;
  const ev = validation.data?.evaluation;
  return (
    <div>
      <div className="text-xs font-medium text-ink-soft">Allocation status</div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <Badge tone="ok">{num(c.full || 0)} fully allocated</Badge>
        <Badge tone="warn">{num(c.partial || 0)} partial</Badge>
        <Badge tone={c.unallocated ? 'bad' : 'muted'}>{num(c.unallocated || 0)} unfunded</Badge>
      </div>
      <div className="mt-2 text-xs text-ink-soft">
        {validation.loading ? (
          'Reading validation report…'
        ) : ev ? (
          <span className="inline-flex items-center gap-1">
            {ev.counts.FAIL ? <XCircle className="h-3.5 w-3.5 text-bad" aria-hidden /> : ev.counts.WARN ? <AlertTriangle className="h-3.5 w-3.5 text-amber" aria-hidden /> : <CheckCircle2 className="h-3.5 w-3.5 text-ok" aria-hidden />}
            Evaluator: {num(ev.counts.PASS || 0)} pass · {num(ev.counts.WARN || 0)} warn · {num(ev.counts.FAIL || 0)} fail
          </span>
        ) : (
          'No evaluation report found'
        )}
      </div>
    </div>
  );
}

export default function Dashboard({ navigate }) {
  const summary = useApi('/api/summary');
  const validation = useApi('/api/validation');
  return (
    <>
      <PageHeader
        title="Budget overview"
        subtitle={
          summary.data
            ? `Computed from ${summary.data.generated_from.file}, last written ${when(summary.data.generated_from.modified)}.`
            : 'Computed from the agent output.'
        }
        actions={
          <button type="button" className="btn-quiet" onClick={() => navigate('allocations')}>
            Browse allocations
          </button>
        }
      />
      <Async state={summary}>
        {(s) => {
          const t = s.totals;
          if (!t.cases) return <Panel><p className="text-sm text-ink-soft">output.csv has no rows yet. Run the agent to produce allocations.</p></Panel>;
          const campaigns = s.by_campaign.slice(0, 10).map((c) => ({ name: c.campaign.replace('campaign_', 'C'), Allocated: c.allocated, Unallocated: c.unallocated }));
          return (
            <div className="space-y-6">
              <Ledger t={t} />
              <div className="panel grid gap-6 p-6 sm:grid-cols-2 lg:grid-cols-4">
                <Stat label="Total campaigns" value={num(t.campaigns)} hint={`${num(t.cases)} requests · ${num(t.placements)} placements`} />
                <Stat label="Budget utilization" value={pct(t.utilization_pct, 1)} hint="Allocated ÷ total budget" />
                <Stat label="Median cost per outcome" value={s.cost_per_outcome.median != null ? usd(s.cost_per_outcome.median) : '—'} hint={`Funded, confirmed · ${num(s.cost_per_outcome.count)} placements`} />
                <StatusCell s={s} validation={validation} />
              </div>
              <div className="grid gap-6 lg:grid-cols-2">
                <Panel title="Budget utilization by request" note="How much of each request's budget the agent allocated">
                  <div style={{ height: 280 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={s.utilization_histogram} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid vertical={false} stroke="#E2E5EA" />
                        <XAxis dataKey="range" {...axisProps} />
                        <YAxis allowDecimals={false} {...axisProps} width={40} />
                        <Tooltip formatter={(v) => [num(v), 'Requests']} cursor={{ fill: '#F4F5F7' }} />
                        <Bar dataKey="cases" name="Requests" fill={chartColors.allocated} radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Panel>
                <Panel title="Largest campaigns by allocated budget" note="Top 10 of the campaigns in output.csv">
                  <div style={{ height: 280 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={campaigns} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid vertical={false} stroke="#E2E5EA" />
                        <XAxis dataKey="name" {...axisProps} />
                        <YAxis tickFormatter={usdCompact} {...axisProps} width={52} />
                        <Tooltip formatter={(v) => usd(v)} cursor={{ fill: '#F4F5F7' }} />
                        <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
                        <Bar dataKey="Allocated" stackId="a" fill={chartColors.allocated} />
                        <Bar dataKey="Unallocated" stackId="a" fill={chartColors.unallocated} radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Panel>
              </div>
            </div>
          );
        }}
      </Async>
    </>
  );
}
