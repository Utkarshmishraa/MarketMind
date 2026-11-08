'use client';
// System › Jobs: one prepared read (GET /api/ideas/view/system/jobs: the nightly jobs, built when a job ends, and the
// MarketMind server's own jobs).
//   KPI strip   Tonight's jobs (done of all) · Failed · Warnings · Next run · Chain ended (jobs-model.js jobsKpis)
//   cards       act now first: Needs a look (failed or warning jobs, each with its reason and what to do) ·
//               After-close jobs (the chain, research rules and backtest runs, backtest results) · Through the day
//               (Research scans open from its foot) · F&O ban list (the loader)
// Writes only the ban-list load and a research scan the owner starts. Places no order.
import dynamic from 'next/dynamic';
import {PageLayout, Chip, useDrawer} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {useServedSchedule} from '@/hooks/query-core';
import {byUrgency} from '@/lib/urgency';
import BanListPanel from '@/components/BanListPanel';
import {jobRows, jobsCardPlan, jobsKpis, nextChainRun} from './jobs-model';
import {jobRowsBody} from './JobRows';
import styles from './SystemScreens.module.css';

const ResearchOperations = dynamic(() => import('./ResearchOperations'), {
  loading: () => <p role="status" className="ui-state">Loading research scans…</p>,
});

/** Opens the research scans in the drawer (they read the ideas and scan status only then). */
function OpenScans() {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" onClick={() => drawer.open({id: 'card:scans', title: 'Research scans',
    body: <div data-testid="system-research-scans"><ResearchOperations now={Date.now()} /></div>})}>Research scans</button>;
}

/** The backtest results' freshness as one glance row of the after-close card (null when the service did not say). */
export function backtestRow(health) {
  const b = health?.backtest_results;
  if (!b || typeof b !== 'object') return null;
  const old = b.stale === true;
  return {key: 'backtest-results', label: 'Backtest results', value: old ? 'Old' : 'Current', level: old ? 'watch' : 'info',
    sentence: String(b.message || (old ? 'Built before the last change; rebuilt after the close.' : 'Built for the code that runs now.'))};
}

const couldNot = (what, reason) => `${what} could not be read${reason ? `: ${reason}` : ''}`;

export default function JobsView() {
  const view = useSystemView('jobs');
  const schedule = useServedSchedule();
  const ready = !view.isPending;
  const health = view.part('jobs'), server = view.part('server_jobs');
  const failed = {health: health.failed && !health.body, overview: server.failed && !server.body};
  const next = nextChainRun(schedule, Date.now(), health.body?.chain || null);
  const rows = ready ? jobRows({health: health.body, overview: server.body, next}) : [];
  const kpis = jobsKpis({health: health.body, rows, next, ready, failed});
  const asOf = health.body?.observed_at || server.body?.observed_at || null;
  const plans = ready ? jobsCardPlan(rows, {health: health.body, overviewFailed: failed.overview, healthFailed: failed.health}) : [];
  const extra = backtestRow(health.body);
  const cards = plans.map(p => (p.id === 'ban'
    ? {id: 'ban', title: p.title, urgency: p.missing ? 'act' : 'info', chip: p.missing ? <Chip tone="crit">Not loaded</Chip> : null,
      body: <>
        <p className="ui-state">{p.missing ? 'Not loaded: paste it below' : 'Load by hand'}</p>
        <BanListPanel missing={p.missing} onLoaded={() => view.refetch()} />
      </>,
      detail: <p className={styles.line}>{p.missing ? 'Today’s list was not loaded by the nightly job: paste it in the loader on this card.' : 'Load or replace a day’s list by hand when the nightly job could not.'}</p>}
    : {id: `jobs-${p.id}`, title: p.title, urgency: p.urgency, count: p.rows.length, state: p.state,
      reason: p.state === 'na' ? couldNot(p.id === 'other' ? 'The server’s jobs' : 'The nightly jobs', p.id === 'other' ? server.reason : health.reason) : p.reason,
      footer: p.id === 'other' ? <OpenScans /> : null, ...(asOf ? {asOf, staleAfterS: 900} : {}),
      body: jobRowsBody(p.id === 'chain' && extra ? {...p, extraRows: [extra]} : p)}));
  const top = !ready ? <p className="ui-state" role="status">Reading the jobs…</p>
    : view.isError ? <p className="ui-state" role="alert">{health.reason}</p> : null;
  return (
    <main className={styles.screen} data-page="system-jobs" data-system-view="jobs">
      <h1 className="ui-sr">System · Jobs</h1>
      <PageLayout label="System · Jobs" kpis={kpis} cards={byUrgency(cards, c => c.urgency)} top={top} />
    </main>
  );
}
