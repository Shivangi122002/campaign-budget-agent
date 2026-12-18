import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronUp, ChevronsUpDown, Search, TableProperties, X } from 'lucide-react';
import { useApi } from '../lib/api.js';
import { humanize, usd } from '../lib/format.js';
import { Async, Badge, EmptyState, Notice, PageHeader, Panel } from '../components/ui.jsx';
import CaseDrawer from '../components/CaseDrawer.jsx';

const PAGE_SIZE = 25;
const COLS = [
  { key: 'campaign_id', label: 'Campaign ID' },
  { key: 'ad_variant_id', label: 'Ad variant ID' },
  { key: 'scope_name', label: 'Scope' },
  { key: 'allocation_usd', label: 'Allocated amount', numeric: true },
  { key: 'case_status', label: 'Allocation status' },
  { key: 'rationale', label: 'Decision rationale', nosort: true },
];
const STATUS_LABEL = { full: 'Fully allocated request', partial: 'Partially allocated request' };
const cmp = (a, b) => (typeof a === 'number' && typeof b === 'number' ? a - b : String(a ?? '').localeCompare(String(b ?? ''), undefined, { numeric: true }));

function SortHead({ col, sort, onSort }) {
  const active = sort.key === col.key;
  const Icon = !active ? ChevronsUpDown : sort.dir === 'asc' ? ChevronUp : ChevronDown;
  return (
    <th className={`th ${col.numeric ? 'text-right' : ''}`} aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
      {col.nosort ? col.label : (
        <button type="button" onClick={() => onSort(col.key)} className="inline-flex items-center gap-1 hover:text-ink">
          {col.label} <Icon className={`h-3.5 w-3.5 ${active ? 'text-cobalt' : 'text-ink-faint'}`} aria-hidden />
        </button>
      )}
    </th>
  );
}

function Table({ data }) {
  const [q, setQ] = useState('');
  const [campaign, setCampaign] = useState('');
  const [objective, setObjective] = useState('');
  const [status, setStatus] = useState('');
  const [limit, setLimit] = useState('');
  const [sort, setSort] = useState({ key: 'campaign_id', dir: 'asc' });
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState(null);

  const campaigns = useMemo(() => [...new Set(data.rows.map((r) => r.campaign_id))].sort(cmp), [data]);
  const objectives = useMemo(() => [...new Set(data.rows.map((r) => r.objective).filter(Boolean))].sort(), [data]);

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const out = data.rows.filter((r) => {
      if (campaign && r.campaign_id !== campaign) return false;
      if (objective && r.objective !== objective) return false;
      if (status && r.case_status !== status) return false;
      if (limit === 'met' && r.secondary_meets_limit !== true) return false;
      if (limit === 'missed' && r.secondary_meets_limit !== false) return false;
      if (needle && !`${r.case_id} ${r.campaign_id} ${r.ad_variant_id} ${r.scope_id} ${r.scope_name} ${r.rationale}`.toLowerCase().includes(needle)) return false;
      return true;
    });
    out.sort((a, b) => (sort.dir === 'asc' ? 1 : -1) * cmp(a[sort.key], b[sort.key]));
    return out;
  }, [data, q, campaign, objective, status, limit, sort]);

  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const cur = Math.min(page, pages - 1);
  const slice = rows.slice(cur * PAGE_SIZE, (cur + 1) * PAGE_SIZE);
  const filtersOn = q || campaign || objective || status || limit;
  const reset = () => { setQ(''); setCampaign(''); setObjective(''); setStatus(''); setLimit(''); setPage(0); };
  const onSort = (key) => { setSort((s) => (s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: 'asc' })); setPage(0); };
  const sel = (value, set, label, options) => (
    <select aria-label={label} className="field" value={value} onChange={(e) => { set(e.target.value); setPage(0); }}>
      <option value="">{label}</option>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );

  return (
    <>
      {data.unfunded_cases.length > 0 && (
        <div className="mb-4">
          <Notice tone="warn">
            <strong>{data.unfunded_cases.length} request{data.unfunded_cases.length > 1 ? 's' : ''} received no allocation</strong> (so they have no row below):{' '}
            {data.unfunded_cases.map((u, i) => (
              <button key={u.case_id} type="button" className="font-medium underline" onClick={() => setOpen(u.case_id)}>{u.case_id}{i < data.unfunded_cases.length - 1 ? ', ' : ''}</button>
            ))}
            . Open one to see why.
          </Notice>
        </div>
      )}
      <Panel pad={false}>
        <div className="flex flex-col gap-3 border-b border-line p-4 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-ink-faint" aria-hidden />
            <input className="field w-full pl-9" placeholder="Search campaign, ad, scope, request or rationale" aria-label="Search allocations" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
          </div>
          <div className="flex flex-wrap gap-2">
            {sel(campaign, setCampaign, 'All campaigns', campaigns.map((c) => [c, c]))}
            {sel(objective, setObjective, 'All objectives', objectives.map((o) => [o, humanize(o)]))}
            {sel(status, setStatus, 'Any status', [['full', 'Fully allocated'], ['partial', 'Partially allocated']])}
            {sel(limit, setLimit, 'Secondary limit', [['met', 'Limit met'], ['missed', 'Limit missed']])}
            {filtersOn && <button type="button" className="btn-quiet" onClick={reset}><X className="h-4 w-4" aria-hidden /> Clear</button>}
          </div>
        </div>
        {rows.length === 0 ? (
          <EmptyState title={data.rows.length ? 'No allocations match these filters' : 'No allocations yet'} icon={TableProperties}>
            {data.rows.length ? 'Try clearing a filter or shortening the search.' : 'output.csv contains no funded placements.'}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] border-collapse">
              <thead><tr>{COLS.map((c) => <SortHead key={c.key} col={c} sort={sort} onSort={onSort} />)}</tr></thead>
              <tbody>
                {slice.map((r, i) => (
                  <tr key={`${r.case_id}-${r.ad_variant_id}-${r.scope_id}-${i}`} className="cursor-pointer hover:bg-canvas/70" onClick={() => setOpen(r.case_id)}>
                    <td className="td"><div className="font-medium">{r.campaign_id}</div><div className="text-xs text-ink-faint">{r.case_id}</div></td>
                    <td className="td font-medium">{r.ad_variant_id}</td>
                    <td className="td">{r.scope_name || r.scope_id}<div className="text-xs text-ink-faint">{r.scope_id}</div></td>
                    <td className="td text-right font-semibold">{usd(r.allocation_usd)}<div className="text-xs font-normal text-ink-faint">of {usd(r.case_budget_usd)}</div></td>
                    <td className="td"><Badge tone="ok">Funded</Badge><div className="mt-1 text-xs text-ink-faint">{STATUS_LABEL[r.case_status]}</div></td>
                    <td className="td max-w-md text-ink-soft"><span className="line-clamp-2">{r.rationale}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <footer className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm text-ink-soft">
          <span>{rows.length} of {data.rows.length} placements</span>
          <div className="flex items-center gap-2">
            <button type="button" className="btn-quiet" disabled={cur === 0} onClick={() => setPage(cur - 1)}>Previous</button>
            <span>Page {cur + 1} of {pages}</span>
            <button type="button" className="btn-quiet" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)}>Next</button>
          </div>
        </footer>
      </Panel>
      <CaseDrawer caseId={open} onClose={() => setOpen(null)} />
    </>
  );
}

export default function Allocations() {
  const state = useApi('/api/allocations');
  return (
    <>
      <PageHeader title="Campaign allocation" subtitle="One row per funded ad variant and scope. Select a row for the full evidence, metrics and agent trace of that request." />
      <Async state={state}>{(data) => <Table data={data} />}</Async>
    </>
  );
}
