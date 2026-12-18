import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, CircleDashed, History, Loader2, Play, Terminal, XCircle } from 'lucide-react';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { postJson, request, useApi } from '../lib/api.js';
import { num, pct, usd, when } from '../lib/format.js';
import { Async, Badge, EmptyState, Notice, PageHeader, Panel, axisProps, chartColors } from '../components/ui.jsx';

const STEP_INFO = {
  get_brief: 'Read the campaign brief (primary metric, qualifying outcome)',
  get_scopes: 'List the request’s scopes: eligibility and scope caps',
  get_ads: 'List the campaign’s ad variants',
  get_deliveries: 'Pull deliveries on or before the cutoff',
  get_outcome: 'Latest outcome reports reported by the cutoff',
  get_secondary: 'Latest secondary-metric reports by the cutoff',
  get_limits: 'Ad limits in effect at the cutoff',
  get_video_segments: 'Video segment metrics for creative notes',
  get_ab_tests: 'Completed A/B tests visible at the cutoff',
  get_peer_ads: 'Peer ads (context only, never funded)',
  plan: 'Rank placements, apply caps, fill budget, write rationale',
};
const RUN_TONE = { idle: 'muted', running: 'info', succeeded: 'ok', failed: 'bad' };

function RunPanel({ agent, onFinished }) {
  const [run, setRun] = useState(agent.run);
  const [evaluate, setEvaluate] = useState(true);
  const [err, setErr] = useState(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => {
    if (run.status !== 'running') return undefined;
    const id = setInterval(() => {
      request('/api/run/status').then((s) => {
        setRun(s);
        if (s.status !== 'running') onFinished();
      }).catch(() => {});
    }, 1500);
    return () => clearInterval(id);
  }, [run.status, onFinished]);

  const start = async () => {
    setErr(null);
    setStarting(true);
    try {
      await postJson('/api/run', { evaluate });
      setRun(await request('/api/run/status'));
    } catch (e) {
      setErr(e);
    } finally {
      setStarting(false);
    }
  };

  const u = agent.usage;
  return (
    <Panel title="Execution status" note="Re-running calls the existing python3 code/main.py; the engine itself is untouched">
      <div className="flex flex-wrap items-center gap-3">
        <Badge tone={RUN_TONE[run.status]}>
          {run.status === 'running' && <Loader2 className="h-3 w-3 animate-spin" aria-hidden />}
          {run.status === 'idle' ? 'No run started from this UI' : `Run ${run.status}${run.stage ? ` (${run.stage})` : ''}`}
        </Badge>
        <label className="flex items-center gap-2 text-sm text-ink-soft">
          <input type="checkbox" checked={evaluate} onChange={(e) => setEvaluate(e.target.checked)} className="h-4 w-4 accent-cobalt" /> Run evaluator afterwards
        </label>
        <button type="button" className="btn-primary" onClick={start} disabled={!agent.can_run_agent || run.status === 'running' || starting}>
          <Play className="h-4 w-4" aria-hidden /> Run agent
        </button>
      </div>
      {agent.read_only && (
        <div className="mt-3"><Notice tone="info">This is a read-only demo: running the agent is turned off. All numbers are read from the agent’s saved output.</Notice></div>
      )}
      {!agent.can_run_agent && !agent.read_only && (
        <div className="mt-3"><Notice tone="warn">Running is disabled: the <code>{agent.dataset_path}/</code> folder (SQLite databases and marketing_requests.csv) was not found next to <code>code/</code>. Everything below is read from the files the agent already produced.</Notice></div>
      )}
      {err && <div className="mt-3"><Notice tone="bad">{err.message}</Notice></div>}
      <dl className="mt-5 grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
        <div><dt className="text-xs text-ink-faint">output.csv written</dt><dd className="font-medium">{when(agent.output_modified)}</dd></div>
        <div><dt className="text-xs text-ink-faint">Last recorded run</dt><dd className="font-medium">{u?.requests ? `${num(u.requests)} requests in ${u.wall_seconds}s` : 'not recorded'}</dd></div>
        <div><dt className="text-xs text-ink-faint">Tool calls</dt><dd className="font-medium">{u?.tool_calls ? `${num(u.tool_calls)} (${u.tool_calls_per_request}/request)` : '—'}</dd></div>
        <div><dt className="text-xs text-ink-faint">Model usage</dt><dd className="font-medium">{u?.model ? `${u.model.model_calls} calls · $${u.model.cost_usd}` : '—'}</dd></div>
      </dl>
    </Panel>
  );
}

function Steps({ traces }) {
  if (!traces) return <EmptyState title="No traces found" icon={CircleDashed}>code/traces/agent_traces.jsonl is missing. Run the agent to create it.</EmptyState>;
  const counts = Object.fromEntries(traces.tool_counts.map((t) => [t.tool, t.calls]));
  const steps = [...traces.pipeline, ...Object.keys(counts).filter((t) => !traces.pipeline.includes(t))];
  return (
    <ol className="space-y-0">
      {steps.map((tool, i) => (
        <li key={tool} className="flex gap-3">
          <div className="flex flex-col items-center">
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-ok-tint text-ok"><CheckCircle2 className="h-4 w-4" aria-hidden /></span>
            {i < steps.length - 1 && <span className="w-px flex-1 bg-line" />}
          </div>
          <div className="pb-4">
            <div className="text-sm font-medium">{tool} <span className="font-normal text-ink-faint">· {num(counts[tool] || 0)} calls</span></div>
            <div className="text-xs text-ink-soft">{STEP_INFO[tool] || 'Agent tool'}</div>
          </div>
        </li>
      ))}
    </ol>
  );
}

function Validation({ v }) {
  const ev = v.evaluation;
  const total = ev?.scored_requests || 0;
  const done = ev ? (ev.counts.PASS || 0) + (ev.counts.WARN || 0) + (ev.counts.FAIL || 0) : 0;
  const seg = (k, cls) => (total && ev.counts[k] ? <div className={`h-full ${cls}`} style={{ width: `${(100 * ev.counts[k]) / total}%` }} /> : null);
  return (
    <div className="space-y-4">
      {ev ? (
        <div>
          <div className="mb-1.5 flex justify-between text-sm"><span className="font-medium">{num(done)} of {num(total)} requests evaluated</span><span className="text-ink-soft">{num(ev.counts.PASS || 0)} pass · {num(ev.counts.WARN || 0)} warn · {num(ev.counts.FAIL || 0)} fail</span></div>
          <div className="flex h-3 overflow-hidden rounded-full bg-canvas">{seg('PASS', 'bg-ok')}{seg('WARN', 'bg-[#D9A441]')}{seg('FAIL', 'bg-bad')}</div>
          {v.evaluation_stale && <div className="mt-3"><Notice tone="warn">evaluation.md is older than output.csv. Re-run the evaluator to refresh these verdicts.</Notice></div>}
        </div>
      ) : (
        <Notice tone="warn">No evaluation report found (code/evaluation/evaluation.md).</Notice>
      )}
      {v.live_checks && (
        <ul className="space-y-1.5 text-sm">
          {v.live_checks.map((c) => (
            <li key={c.name} className="flex items-start gap-2">
              {c.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" aria-hidden /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-bad" aria-hidden />}
              <span>{c.name}{c.detail && <span className="text-ink-faint"> — {c.detail}</span>}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Anomalies({ a }) {
  const items = [
    ['Requests with no allocation', a.cases_with_no_allocation.length, a.cases_with_no_allocation.length ? 'bad' : 'ok', a.cases_with_no_allocation.join(', ')],
    ['Requests with budget left unallocated', a.cases_with_unallocated_budget, 'warn', 'No proven placement had room'],
    ['Primary metric still pending', a.pending_primary_metrics, a.pending_primary_metrics ? 'warn' : 'ok', 'Reported but not settled by the cutoff'],
    ['Primary metric unavailable', a.unavailable_primary_metrics, a.unavailable_primary_metrics ? 'warn' : 'ok', ''],
    ['Primary metric projected', a.projected_primary_metrics, 'info', 'Indivisible-block requests'],
    ['Secondary limit missed (candidates)', a.secondary_limit_missed, 'info', 'Ranked but excluded from funding'],
    ['Secondary limit not confirmed', a.secondary_not_confirmed, a.secondary_not_confirmed ? 'warn' : 'ok', ''],
  ];
  return (
    <>
      <ul className="divide-y divide-line">
        {items.map(([label, n, tone, hint]) => (
          <li key={label} className="flex items-start justify-between gap-3 py-2.5 text-sm">
            <div><div>{label}</div>{hint && <div className="text-xs text-ink-faint">{hint}</div>}</div>
            <Badge tone={tone}>{num(n)}</Badge>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex gap-2 text-xs text-ink-faint"><AlertTriangle className="h-4 w-4 shrink-0" aria-hidden /> The agent has no dedicated anomaly detector. These are evidence flags derived from output.csv; see “Missing backend capabilities” below.</p>
    </>
  );
}

function Logs({ agent }) {
  const ids = agent.traces?.case_ids || [];
  const [id, setId] = useState('');
  const [text, setText] = useState('');
  const match = ids.includes(text) ? text : id;
  const trace = useApi(match ? `/api/cases/${encodeURIComponent(match)}` : null);
  const run = agent.run;
  return (
    <div className="space-y-5">
      {run.log.length > 0 && (
        <div>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold"><Terminal className="h-4 w-4" aria-hidden /> Last run output</h3>
          <pre className="max-h-64 overflow-auto rounded-lg bg-ink p-3 text-xs leading-relaxed text-white/90">{run.log.map((l) => `${l.t}  ${l.line}`).join('\n')}</pre>
        </div>
      )}
      <div>
        <h3 className="mb-2 text-sm font-semibold">Per-request trace</h3>
        {ids.length === 0 ? (
          <p className="text-sm text-ink-soft">No traces available.</p>
        ) : (
          <>
            <input className="field w-full max-w-xs" list="trace-cases" placeholder={`Type a request id, e.g. ${ids[0]}`} aria-label="Request id" value={text} onChange={(e) => { setText(e.target.value); if (ids.includes(e.target.value)) setId(e.target.value); }} />
            <datalist id="trace-cases">{ids.map((c) => <option key={c} value={c} />)}</datalist>
            {match && (
              <div className="mt-3">
                <Async state={trace}>
                  {(d) => !d.trace ? <p className="text-sm text-ink-soft">No trace recorded for {match}.</p> : (
                    <ol className="space-y-2">
                      {d.trace.tool_calls.map((t) => (
                        <li key={t.step} className="rounded-lg border border-line p-3 text-xs">
                          <div className="flex items-center justify-between"><span className="text-sm font-medium">{t.step}. {t.tool}</span></div>
                          <div className="mt-1 break-words text-ink-soft"><span className="font-medium text-ink">args</span> {JSON.stringify(t.args)}</div>
                          <div className="mt-0.5 break-words text-ink-soft"><span className="font-medium text-ink">result</span> {JSON.stringify(t.result).slice(0, 400)}</div>
                        </li>
                      ))}
                    </ol>
                  )}
                </Async>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

const TRIGGER = { startup: 'Server start', auto: 'File changed', manual: 'Saved by you', run: 'Agent run' };

function HistoryPanel() {
  const state = useApi('/api/history');
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState(null);
  const save = async () => {
    setErr(null);
    setSaving(true);
    try {
      await postJson('/api/history/snapshot', {});
      state.reload();
    } catch (e) {
      setErr(e);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Panel
      title="Run history"
      note={state.data ? `Stored in SQLite (${state.data.db}). A snapshot is added when output.csv changes, after each agent run from this UI, or when you save one.` : undefined}
      action={<button type="button" className="btn-quiet" onClick={save} disabled={saving || Boolean(state.data?.read_only)} title={state.data?.read_only ? 'Disabled in the read-only demo' : undefined}><History className="h-4 w-4" aria-hidden /> Save snapshot</button>}
    >
      {err && <div className="mb-3"><Notice tone="bad">{err.message}</Notice></div>}
      <Async state={state}>
        {(h) => {
          if (h.snapshots.length === 0) return <EmptyState title="No snapshots yet" icon={History}>Snapshots appear once output.csv exists.</EmptyState>;
          const trend = [...h.snapshots].reverse().map((r) => ({ at: new Date(r.taken_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }), Utilization: r.utilization_pct }));
          return (
            <div className="space-y-5">
              {trend.length > 1 && (
                <div style={{ height: 180 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={trend} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                      <CartesianGrid vertical={false} stroke="#E2E5EA" />
                      <XAxis dataKey="at" {...axisProps} />
                      <YAxis domain={['auto', 'auto']} tickFormatter={(v) => `${v}%`} {...axisProps} width={48} />
                      <Tooltip formatter={(v) => `${v}%`} />
                      <Line type="monotone" dataKey="Utilization" stroke={chartColors.allocated} strokeWidth={2} dot={{ r: 3 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
              <div className="overflow-x-auto rounded-lg border border-line">
                <table className="w-full min-w-[760px] border-collapse">
                  <thead><tr><th className="th">When</th><th className="th">Why</th><th className="th text-right">Requests</th><th className="th text-right">Budget</th><th className="th text-right">Allocated</th><th className="th text-right">Utilization</th><th className="th">Evaluator</th></tr></thead>
                  <tbody>
                    {h.snapshots.slice(0, 20).map((r) => (
                      <tr key={r.id}>
                        <td className="td">{when(r.taken_at)}</td>
                        <td className="td"><Badge tone={r.trigger === 'run' ? 'info' : 'muted'}>{TRIGGER[r.trigger] || r.trigger}</Badge></td>
                        <td className="td text-right">{num(r.cases)}</td>
                        <td className="td text-right">{usd(r.budget)}</td>
                        <td className="td text-right font-medium">{usd(r.allocated)}</td>
                        <td className="td text-right">{pct(r.utilization_pct, 2)}</td>
                        <td className="td">{r.eval_pass === null ? '—' : `${num(r.eval_pass)} pass · ${num(r.eval_warn)} warn · ${num(r.eval_fail)} fail`}{r.eval_stale ? <span className="ml-1 text-xs text-amber">(report older than file)</span> : null}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="text-xs text-ink-faint">Showing {Math.min(20, h.snapshots.length)} of {num(h.total)} snapshots.</p>
            </div>
          );
        }}
      </Async>
    </Panel>
  );
}

const GAPS = [
  ['Live progress while the agent runs', 'main.py prints only one summary line, so the UI shows raw stdout and no per-request progress bar.', 'Add a --progress flag emitting one JSON line per request, then stream it from POST /api/run.'],
  ['Per-request budget', 'output.csv has no budget column; the UI derives it as allocations + unallocated (an identity the evaluator enforces).', 'GET /api/requests exposing marketing_requests.csv (budget, objective, as_of).'],
  ['Anomaly detection', 'No such module exists in the agent; flags above are counts derived from output.csv.', 'GET /api/anomalies backed by a dedicated detector in code/agent.'],
  ['Evaluator on demand', 'The evaluator can only be run together with the agent from this UI.', 'POST /api/validate that runs code/evaluation/main.py on its own.'],
];

export default function AgentMonitor() {
  const agent = useApi('/api/agent');
  const validation = useApi('/api/validation');
  const summary = useApi('/api/summary');
  const { reload: reloadAgent } = agent;
  const { reload: reloadValidation } = validation;
  const { reload: reloadSummary } = summary;
  const refreshAll = useCallback(() => { reloadAgent(); reloadValidation(); reloadSummary(); }, [reloadAgent, reloadValidation, reloadSummary]);
  return (
    <>
      <PageHeader title="AI agent monitor" subtitle="Execution, processing steps, validation and logs, all read from the agent’s own trace and evaluation files." />
      <Async state={agent}>
        {(a) => (
          <div className="space-y-6">
            <RunPanel agent={a} onFinished={refreshAll} />
            <div className="grid gap-6 lg:grid-cols-2">
              <Panel title="Processing steps" note={a.traces ? `Tool order recorded in ${num(a.traces.cases)} per-request traces (${a.traces.min_steps}–${a.traces.max_steps} steps each)` : undefined}><Steps traces={a.traces} /></Panel>
              <div className="space-y-6">
                <Panel title="Validation progress"><Async state={validation}>{(v) => <Validation v={v} />}</Async></Panel>
                <Panel title="Anomaly & evidence flags"><Async state={summary}>{(s) => <Anomalies a={s.anomalies} />}</Async></Panel>
              </div>
            </div>
            <HistoryPanel />
            <Panel title="Execution logs"><Logs agent={a} /></Panel>
            <Panel title="Missing backend capabilities" note="Not faked in the UI. These endpoints would need to be added to the backend.">
              <ul className="divide-y divide-line text-sm">
                {GAPS.map(([t, why, fix]) => (<li key={t} className="py-3"><div className="font-medium">{t}</div><div className="text-ink-soft">{why}</div><div className="mt-0.5 text-xs text-cobalt-dark">Suggested: {fix}</div></li>))}
              </ul>
            </Panel>
          </div>
        )}
      </Async>
    </>
  );
}
