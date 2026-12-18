import React, { useMemo, useState } from 'react';
import { CheckCircle2, Download, FileJson, FileSpreadsheet, FileText, XCircle } from 'lucide-react';
import { downloadUrl, useApi } from '../lib/api.js';
import { num, when } from '../lib/format.js';
import { Async, Badge, EmptyState, Notice, PageHeader, Panel } from '../components/ui.jsx';

const TONE = { PASS: 'ok', WARN: 'warn', FAIL: 'bad' };

function DownloadCard({ icon: Icon, title, body, href, label, disabled }) {
  return (
    <div className="panel flex flex-col p-5">
      <Icon className="h-6 w-6 text-cobalt" aria-hidden />
      <h3 className="mt-3 text-sm font-semibold">{title}</h3>
      <p className="mt-1 flex-1 text-sm text-ink-soft">{body}</p>
      {disabled ? (
        <button type="button" className="btn-quiet mt-4" disabled><Download className="h-4 w-4" aria-hidden /> {label}</button>
      ) : (
        <a className="btn-primary mt-4" href={downloadUrl(href)} download><Download className="h-4 w-4" aria-hidden /> {label}</a>
      )}
    </div>
  );
}

function Verdicts({ ev }) {
  const [filter, setFilter] = useState('all');
  const [q, setQ] = useState('');
  const [limit, setLimit] = useState(25);
  const rows = useMemo(() => ev.verdicts.filter((v) => (filter === 'all' || v.verdict === filter) && (!q || `${v.case_id} ${v.reason}`.toLowerCase().includes(q.toLowerCase()))), [ev, filter, q]);
  return (
    <>
      <div className="mb-3 flex flex-wrap gap-2">
        <input className="field w-full max-w-xs" placeholder="Search request id or reason" aria-label="Search verdicts" value={q} onChange={(e) => { setQ(e.target.value); setLimit(25); }} />
        <select className="field" aria-label="Verdict filter" value={filter} onChange={(e) => { setFilter(e.target.value); setLimit(25); }}>
          <option value="all">All verdicts</option>
          {['PASS', 'WARN', 'FAIL'].map((v) => <option key={v} value={v}>{v} ({ev.counts[v] || 0})</option>)}
        </select>
      </div>
      {rows.length === 0 ? <EmptyState title="No verdicts match" /> : (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full min-w-[640px] border-collapse">
            <thead><tr><th className="th">Request</th><th className="th">Verdict</th><th className="th">Evidence, reasoning and decision checks</th></tr></thead>
            <tbody>
              {rows.slice(0, limit).map((v) => (
                <tr key={v.case_id}><td className="td font-medium">{v.case_id}</td><td className="td"><Badge tone={TONE[v.verdict] || 'muted'}>{v.verdict}</Badge></td><td className="td text-ink-soft">{v.reason}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-3 flex items-center justify-between text-sm text-ink-soft">
        <span>Showing {Math.min(limit, rows.length)} of {rows.length}</span>
        {limit < rows.length && <button type="button" className="btn-quiet" onClick={() => setLimit((l) => l + 50)}>Show 50 more</button>}
      </div>
    </>
  );
}

function Validation({ v }) {
  const ev = v.evaluation;
  return (
    <div className="space-y-6">
      {v.evaluation_stale && <Notice tone="warn">evaluation.md ({when(v.evaluation_modified)}) is older than output.csv ({when(v.output_modified)}). The verdicts below may not describe the current file.</Notice>}
      <Panel title="Live file checks" note="Computed now from output.csv by the API">
        {v.live_checks ? (
          <ul className="space-y-2 text-sm">
            {v.live_checks.map((c) => (
              <li key={c.name} className="flex items-start gap-2">
                {c.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-ok" aria-hidden /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-bad" aria-hidden />}
                <span>{c.name}{c.detail && <span className="text-ink-faint"> — {c.detail}</span>}</span>
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-ink-soft">output.csv not found.</p>}
      </Panel>

      <Panel title="Evaluator report" note={ev ? `code/evaluation/evaluation.md · written ${when(v.evaluation_modified)}` : undefined}>
        {!ev ? <EmptyState title="No evaluation report">Run <code>python3 code/evaluation/main.py</code> (or use Run agent with the evaluator enabled).</EmptyState> : (
          <>
            <div className="mb-4 flex flex-wrap gap-2">
              <Badge tone="ok">{num(ev.counts.PASS || 0)} pass</Badge><Badge tone="warn">{num(ev.counts.WARN || 0)} warn</Badge><Badge tone="bad">{num(ev.counts.FAIL || 0)} fail</Badge>
              {ev.file_checks.map((f) => <Badge key={f.text} tone={TONE[f.verdict]} title={f.text}>File check: {f.verdict.toLowerCase()}</Badge>)}
            </div>
            {ev.file_checks.map((f) => <p key={f.text} className="mb-3 text-sm text-ink-soft">{f.text}</p>)}
            <Verdicts ev={ev} />
            {ev.notes.length > 0 && (
              <div className="mt-5 border-t border-line pt-4">
                <h3 className="mb-1.5 text-sm font-semibold">Limits of this evaluation</h3>
                <ul className="list-disc space-y-1 pl-5 text-sm text-ink-soft">{ev.notes.map((n) => <li key={n}>{n}</li>)}</ul>
              </div>
            )}
          </>
        )}
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Evaluator self-test" note="Known mistakes injected into real rows; the evaluator must catch each">
          {!v.self_test ? <p className="text-sm text-ink-soft">self_test_results.md not found.</p> : (
            <ul className="divide-y divide-line text-sm">
              {v.self_test.map((r) => (
                <li key={r.mutation} className="flex items-start justify-between gap-3 py-2">
                  <span>{r.mutation}<span className="text-ink-faint"> · {r.case_id}</span></span>
                  <Badge tone={r.result === 'caught' || r.result === 'clean' ? 'ok' : 'bad'}>{r.result}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Check against worked samples" note="Development check recorded in sample_check_results.md">
          {!v.sample_check ? <p className="text-sm text-ink-soft">sample_check_results.md not found.</p> : <ul className="list-disc space-y-1.5 pl-5 text-sm text-ink-soft">{v.sample_check.map((l) => <li key={l}>{l}</li>)}</ul>}
        </Panel>
      </div>
    </div>
  );
}

export default function Outputs() {
  const health = useApi('/api/health');
  const validation = useApi('/api/validation');
  const f = health.data?.files;
  return (
    <>
      <PageHeader title="Output management" subtitle="Download the submission file, export a flattened allocation report and review validation results." />
      <Async state={health}>
        {() => (
          <div className="mb-6 grid gap-4 md:grid-cols-4">
            <DownloadCard icon={FileSpreadsheet} title="output.csv" body={f.output_csv.exists ? `The submission file exactly as the agent wrote it. Last written ${when(f.output_csv.modified)}.` : 'Not found. Run the agent first.'} href="/api/download/output.csv" label="Download output.csv" disabled={!f.output_csv.exists} />
            <DownloadCard icon={FileText} title="Allocation report (CSV)" body="One row per funded placement with campaign, ad, scope, amount, request budget, evidence metrics and rationale." href="/api/export/allocation-report?format=csv" label="Export CSV" disabled={!f.output_csv.exists} />
            <DownloadCard icon={FileJson} title="Allocation report (JSON)" body="The same report as JSON, plus the requests that received no allocation." href="/api/export/allocation-report?format=json" label="Export JSON" disabled={!f.output_csv.exists} />
            <DownloadCard icon={FileText} title="Validation report" body={f.evaluation.exists ? `evaluation.md from the independent evaluator, ${when(f.evaluation.modified)}.` : 'Not found. Run the evaluator.'} href="/api/download/evaluation.md" label="Download evaluation.md" disabled={!f.evaluation.exists} />
          </div>
        )}
      </Async>
      <h2 className="mb-3 text-lg font-semibold">Validation results</h2>
      <Async state={validation}>{(v) => <Validation v={v} />}</Async>
    </>
  );
}
