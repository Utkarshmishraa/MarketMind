'use client';
// The three System pages (components/system/system-tabs.jsx), each downloaded only when it is shown (server-rendered as
// before). The AI is its own page (app/ai).
import dynamic from 'next/dynamic';
import Loading from '@/components/ui/Loading';
import styles from './SystemScreens.module.css';

const tabLoading = () => <Loading label="Loading this page" />;
const VIEWS = {
  health: dynamic(() => import('./HealthView'), {loading: tabLoading}),
  kite: dynamic(() => import('./KiteView'), {loading: tabLoading}),
  setup: dynamic(() => import('./SetupView'), {loading: tabLoading}),
  logs: dynamic(() => import('@/components/logs/LogsPage'), {loading: tabLoading}),
};

// Owner 12 Dec 2026: two System pages. Health shows the logs under it; Settings shows Kite and accounts above the settings.
export default function SystemView({view, config}) {
  const Health = VIEWS.health, Logs = VIEWS.logs, Kite = VIEWS.kite, Setup = VIEWS.setup;
  // stacked pages are as tall as their content (the page frame is the window's height, so sections would overlap)
  if (view === 'setup') return <div className={styles.stack}><section id="kite"><Kite config={config} /></section><section id="settings-all"><Setup config={config} /></section></div>;
  return <div className={styles.stack}><Health config={config} /><section id="system-logs"><Logs /></section></div>;
}
