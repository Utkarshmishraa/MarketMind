'use client';

import {useState} from 'react';
import {getTickerScanStatus, triggerTickerScan} from '@/lib/api-client';
import {timestampAge} from '@/lib/ist-format';
import {ageText} from '../dashboard/model';
import {ORCHESTRATOR_URL, useOrchestratorIdeas, useScanStatus} from '../dashboard/useDashboardData';
import {useOrchestratorHealth} from '@/hooks/useSystem';
import {serviceHealthLines} from './model';
import {SERVICE_LABELS} from '@/lib/service-labels';
import styles from './Session.module.css';

const HEALTH_SERVICES = ['platform', 'orchestrator', 'server', 'insight', 'tracker', 'zerodha'];

export async function runResearchScan(trigger = triggerTickerScan, post = fetch) {
  await Promise.all([
    trigger({forceUniverseRefresh: false, maxSymbols: 50}),
    post(`${ORCHESTRATOR_URL}/api/orchestrator/ideas/scan`, {method: 'POST'}).then(response => {
      if (!response.ok) throw new Error('Research scan rejected');
    }),
  ]);
}

function Freshness({at, error, now}) {
  const reading = timestampAge(at, now);
  return <span className={styles.pill} data-testid="card-freshness" title={reading.title}>
    {reading.seconds === null ? 'not read yet' : `read ${ageText(reading.seconds)} ago`}{error ? ' · refresh failed' : ''}
  </span>;
}

export function ResearchOperationsView({scan, health, ideas, now, starting = false, error = '', onScan}) {
  const running = Boolean(scan.data?.running);
  const raw = scan.data?.progressPct;
  const progress = raw != null && Number.isFinite(Number(raw)) ? Math.max(0, Math.min(100, Number(raw))) : null;
  const replay = ideas.data?.test_mode;
  const replayActive = replay?.active ?? replay?.enabled;
  return <>
    <section className={styles.card} aria-label="Research scans" data-testid="session-research">
      <h2 className={styles.h}>Research scans <button type="button" className={styles.info} aria-label="About this card"
        title="Runs stock research and the Orchestrator idea scan. Research never approves, forwards or orders a trade.">ⓘ</button>
        <Freshness at={scan.at} error={scan.error} now={now} /></h2>
      {replayActive ? <p className={styles.pill} data-tone="action" data-testid="replay-mode">Test mode · {replay.label || 'replay'}</p>
        : <p className={styles.note}>{replayActive === false ? 'Replay is inactive.' : 'Replay status unavailable.'}</p>}
      {replayActive ? <p className={styles.note}>Replay results stay separate; never forwarded.</p> : null}
      {ideas.error ? <p className={styles.cons}>{ideas.error}</p> : null}
      <button type="button" className={styles.btn} onClick={onScan} disabled={starting || running}>
        {starting ? 'Starting research scan…' : running ? `Scanning ${scan.data?.symbolsProcessed ?? '?'}/${scan.data?.symbolsTotal ?? '?'}` : 'Run research scan'}
      </button>
      {starting || running || progress > 0 ? <div className={styles.scanProgress}>
        <progress aria-label="Scan progress" aria-valuenow={progress ?? undefined} max="100" value={progress ?? undefined} />
        <span>{progress === null ? 'Waiting for progress' : `${progress}%`}</span>
      </div> : null}
      {error || scan.error ? <p className={styles.cons} role="alert">{error || scan.error}</p> : null}
    </section>
    <section className={styles.card} aria-label="Service health" data-testid="session-services">
      <h2 className={styles.h}>Service health <button type="button" className={styles.info} aria-label="About this card"
        title="The last service-health read. Healthy services do not prove that market data is fresh; see the data check.">ⓘ</button>
        <Freshness at={health.at} error={health.error} now={now} /></h2>
      <dl className={styles.serviceFacts}>{HEALTH_SERVICES.filter(key => health.data && key in health.data).map(key => {
        const label = SERVICE_LABELS[key];
        const state = health.error ? 'unknown' : health.data?.[key] || 'unknown';
        const reason = serviceHealthLines(health.data).find(line => line.startsWith(`${label}:`));
        return <div key={key}><dt>{label}</dt><dd data-service-state={state}>{state}{reason ? <small>{reason}</small> : null}</dd></div>;
      })}</dl>
      {health.error ? <p className={styles.cons}>Service health is unreachable; current states are unknown.</p> : null}
    </section>
  </>;
}

export default function ResearchOperations({now}) {
  const scan = useScanStatus(getTickerScanStatus);
  const health = useOrchestratorHealth();
  const ideas = useOrchestratorIdeas();
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState('');
  async function start() {
    setStarting(true); setError('');
    try { await runResearchScan(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not start the scan.'); }
    finally { await Promise.all([scan.reload(), ideas.reload()]); setStarting(false); }
  }
  return <ResearchOperationsView scan={scan} health={health} ideas={ideas} now={now} starting={starting} error={error} onScan={start} />;
}
