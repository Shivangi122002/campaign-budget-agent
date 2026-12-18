import React from 'react';
import { Activity, BarChart3, FileDown, LayoutDashboard, Table2 } from 'lucide-react';

export const NAV = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'allocations', label: 'Allocations', icon: Table2 },
  { id: 'agent', label: 'Agent monitor', icon: Activity },
  { id: 'analytics', label: 'Analytics', icon: BarChart3 },
  { id: 'outputs', label: 'Outputs', icon: FileDown },
];

function Brand() {
  return (
    <div className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-end justify-center gap-[3px] rounded-lg bg-cobalt px-[7px] pb-[7px]" aria-hidden>
        <i className="block h-[9px] w-[5px] bg-white" />
        <i className="block h-[15px] w-[5px] bg-white/80" />
        <i className="block h-[18px] w-[5px] bg-white/60" />
      </span>
      <div className="leading-tight">
        <div className="text-sm font-semibold">Campaign Budget Agent</div>
        <div className="text-xs text-ink-faint">Allocation console</div>
      </div>
    </div>
  );
}

export default function Layout({ page, onNavigate, children }) {
  return (
    <div className="min-h-screen md:flex">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line bg-white px-4 py-5 md:flex">
        <Brand />
        <nav className="mt-8 flex flex-col gap-1" aria-label="Main">
          {NAV.map(({ id, label, icon: Icon }) => {
            const active = page === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => onNavigate(id)}
                aria-current={active ? 'page' : undefined}
                className={`flex items-center gap-3 rounded-lg px-3 py-2 text-left text-sm font-medium transition-colors ${
                  active ? 'bg-cobalt-tint text-cobalt-dark' : 'text-ink-soft hover:bg-canvas hover:text-ink'
                }`}
              >
                <Icon className="h-4 w-4" aria-hidden /> {label}
              </button>
            );
          })}
        </nav>
        <p className="mt-auto text-xs leading-relaxed text-ink-faint">
          Read-only view over the agent's own files. The allocation engine is not modified by this UI.
        </p>
      </aside>

      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-20 flex items-center border-b border-line bg-white/90 px-4 py-3 backdrop-blur md:hidden">
          <Brand />
        </header>
        <main className="mx-auto max-w-7xl px-4 pb-28 pt-6 sm:px-6 md:pb-12 md:pt-8 lg:px-10">{children}</main>
      </div>

      <nav className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-line bg-white md:hidden" aria-label="Main">
        {NAV.map(({ id, label, icon: Icon }) => {
          const active = page === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => onNavigate(id)}
              aria-current={active ? 'page' : undefined}
              className={`flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium ${active ? 'text-cobalt' : 'text-ink-faint'}`}
            >
              <Icon className="h-5 w-5" aria-hidden />
              {label.split(' ')[0]}
            </button>
          );
        })}
      </nav>
    </div>
  );
}
