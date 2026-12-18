import React, { useCallback, useEffect, useState } from 'react';
import Layout, { NAV } from './components/Layout.jsx';
import Dashboard from './pages/Dashboard.jsx';
import Allocations from './pages/Allocations.jsx';
import AgentMonitor from './pages/AgentMonitor.jsx';
import Analytics from './pages/Analytics.jsx';
import Outputs from './pages/Outputs.jsx';

const PAGES = { dashboard: Dashboard, allocations: Allocations, agent: AgentMonitor, analytics: Analytics, outputs: Outputs };
const readHash = () => {
  const id = window.location.hash.replace('#', '');
  return NAV.some((n) => n.id === id) ? id : 'dashboard';
};

export default function App() {
  const [page, setPage] = useState(readHash);
  useEffect(() => {
    const onHash = () => setPage(readHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const navigate = useCallback((id) => {
    window.location.hash = id;
    window.scrollTo({ top: 0 });
  }, []);
  const Page = PAGES[page];
  return (
    <Layout page={page} onNavigate={navigate}>
      <Page navigate={navigate} />
    </Layout>
  );
}
