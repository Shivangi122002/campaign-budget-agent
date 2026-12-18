import React from 'react';
import { Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useApi } from '../lib/api.js';
import { humanize, num, pct, usd, usdCompact } from '../lib/format.js';
import { Async, Notice, PageHeader, Panel, Stat, axisProps, chartColors } from '../components/ui.jsx';

const Chart = ({ height = 280, children }) => (
  <div style={{ height }}>
    <ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer>
  </div>
);
const PIE = [chartColors.allocated, chartColors.unallocated, chartColors.teal, chartColors.violet, chartColors.slate];

function Donut({ data }) {
  return (
    <Chart>
      <PieChart>
        <Pie data={data} dataKey="value" nameKey="name" innerRadius={62} outerRadius={100} paddingAngle={2}>
          {data.map((d, i) => <Cell key={d.name} fill={d.color || PIE[i % PIE.length]} />)}
        </Pie>
        <Tooltip formatter={(v) => num(v)} />
        <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
      </PieChart>
    </Chart>
  );
}

export default function Analytics() {
  const state = useApi('/api/summary');
  return (
    <>
      <PageHeader title="Analytics" subtitle="Distribution, campaign-wise allocation and evidence quality behind the funded placements." />
      <Async state={state}>
        {(s) => {
          const t = s.totals;
          if (!t.cases) return <Panel><p className="text-sm text-ink-soft">No allocation data yet.</p></Panel>;
          const split = [{ name: 'Allocated', value: t.allocated, color: chartColors.allocated }, { name: 'Unallocated', value: t.unallocated, color: chartColors.unallocated }];
          const byObj = s.by_objective.map((o) => ({ name: humanize(o.objective), Allocated: o.allocated, Unallocated: +(o.budget - o.allocated).toFixed(2) }));
          const camp = s.by_campaign.map((c) => ({ name: c.campaign.replace('campaign_', 'C'), Allocated: c.allocated, Unallocated: c.unallocated }));
          const primary = Object.entries(s.primary_metric_status).map(([name, value]) => ({ name, value }));
          const secColor = { 'limit met': chartColors.ok, 'limit missed': chartColors.bad, 'not confirmed': chartColors.unallocated };
          const secondary = Object.entries(s.secondary_limit).map(([name, value]) => ({ name, value, color: secColor[name] }));
          const c = s.cost_per_outcome;
          return (
            <div className="space-y-6">
              <div className="panel grid gap-6 p-6 sm:grid-cols-2 lg:grid-cols-4">
                <Stat label="Budget utilization" value={pct(t.utilization_pct, 2)} hint={`${usd(t.allocated)} of ${usd(t.budget)}`} />
                <Stat label="Funded placements" value={num(t.placements)} hint={`across ${num(t.cases)} requests`} />
                <Stat label="Cost per outcome (funded, confirmed)" value={c.count ? `${usd(c.median)} median` : '—'} hint={c.count ? `range ${usd(c.min)} – ${usd(c.max)}` : 'none available'} />
                <Stat label="Campaigns" value={num(t.campaigns)} />
              </div>

              <div className="grid gap-6 lg:grid-cols-3">
                <Panel title="Budget distribution" className="lg:col-span-1"><Donut data={split} /></Panel>
                <Panel title="Allocation by request objective" note="Budget that was allocated vs left over" className="lg:col-span-2">
                  <Chart>
                    <BarChart data={byObj} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                      <CartesianGrid vertical={false} stroke="#E2E5EA" />
                      <XAxis dataKey="name" {...axisProps} />
                      <YAxis tickFormatter={usdCompact} {...axisProps} width={56} />
                      <Tooltip formatter={(v) => usd(v)} cursor={{ fill: '#F4F5F7' }} />
                      <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
                      <Bar dataKey="Allocated" stackId="a" fill={chartColors.allocated} />
                      <Bar dataKey="Unallocated" stackId="a" fill={chartColors.unallocated} radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </Chart>
                </Panel>
              </div>

              <Panel title="Campaign-wise allocation" note="All campaigns in output.csv, largest allocation first">
                <Chart height={Math.max(320, camp.length * 26)}>
                  <BarChart data={camp} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
                    <CartesianGrid horizontal={false} stroke="#E2E5EA" />
                    <XAxis type="number" tickFormatter={usdCompact} {...axisProps} />
                    <YAxis type="category" dataKey="name" {...axisProps} width={44} interval={0} />
                    <Tooltip formatter={(v) => usd(v)} cursor={{ fill: '#F4F5F7' }} />
                    <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="Allocated" stackId="a" fill={chartColors.allocated} />
                    <Bar dataKey="Unallocated" stackId="a" fill={chartColors.unallocated} />
                  </BarChart>
                </Chart>
              </Panel>

              <div className="grid gap-6 lg:grid-cols-2">
                <Panel title="Top ad variants by allocated budget">
                  <Chart><BarChart data={s.top_ads} layout="vertical" margin={{ left: 8, right: 16 }}><CartesianGrid horizontal={false} stroke="#E2E5EA" /><XAxis type="number" tickFormatter={usdCompact} {...axisProps} /><YAxis type="category" dataKey="name" {...axisProps} width={60} interval={0} /><Tooltip formatter={(v) => usd(v)} cursor={{ fill: '#F4F5F7' }} /><Bar dataKey="allocated" name="Allocated" fill={chartColors.teal} radius={[0, 4, 4, 0]} /></BarChart></Chart>
                </Panel>
                <Panel title="Top scopes by allocated budget">
                  <Chart><BarChart data={s.top_scopes} layout="vertical" margin={{ left: 8, right: 16 }}><CartesianGrid horizontal={false} stroke="#E2E5EA" /><XAxis type="number" tickFormatter={usdCompact} {...axisProps} /><YAxis type="category" dataKey="name" {...axisProps} width={110} interval={0} /><Tooltip formatter={(v) => usd(v)} cursor={{ fill: '#F4F5F7' }} /><Bar dataKey="allocated" name="Allocated" fill={chartColors.violet} radius={[0, 4, 4, 0]} /></BarChart></Chart>
                </Panel>
              </div>

              <Notice tone="info">
                <strong>About “allocation performance”.</strong> The agent does not observe results of its own allocations. The charts below describe the historical evidence (at each request’s cutoff) for the placements it evaluated and funded, not realized returns.
              </Notice>
              <div className="grid gap-6 lg:grid-cols-2">
                <Panel title="Primary-metric evidence status" note="All evaluated placements"><Donut data={primary} /></Panel>
                <Panel title="Secondary-limit check" note="All evaluated placements"><Donut data={secondary} /></Panel>
              </div>

              <Panel title="Budget utilization by request" note="Share of each request budget that was allocated">
                <Chart height={240}>
                  <BarChart data={s.utilization_histogram} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} stroke="#E2E5EA" />
                    <XAxis dataKey="range" {...axisProps} />
                    <YAxis allowDecimals={false} {...axisProps} width={40} />
                    <Tooltip formatter={(v) => [num(v), 'Requests']} cursor={{ fill: '#F4F5F7' }} />
                    <Bar dataKey="cases" name="Requests" fill={chartColors.allocated} radius={[4, 4, 0, 0]} />
                  </BarChart>
                </Chart>
              </Panel>
            </div>
          );
        }}
      </Async>
    </>
  );
}
