'use client';
// T-819 / T-2507: the Research scans drawer of System › Services and jobs (it moved here when System › Checks retired):
// run a research scan (MarketMind server scan + the Orchestrator idea scan; progress), the replay test-mode label, and the
// service health read with the reasons the health response gives. Research never approves, forwards or orders a trade.
import {useState} from 'react';
import {getTickerScanStatus, triggerTickerScan} from '@/lib/api-client';
import {ageText, timestampAge} from '@/lib/ist-format';
import {ORCHESTRATOR_URL, useOrchestratorIdeas, useScanStatus} from '../dashboard/useDashboardData';
import {useOrchestratorHealth} from '@/hooks/useSystem';
import {SERVICE_LABELS, serviceLabel} from '@/lib/service-labels';
import styles from './ResearchOperations.module.css';

const HEALTH_SERVICES = ['platform', 'orchestrator', 'server', 'insight', 'tracker', 'zerodha'];

function platformReason(health) {
  const reasons = [];
  for (const key of health?.required || []) {
    const state = health?.[key];
    if (state && state !== 'healthy') reasons.push(`${serviceLabel(key)} reports ${state}`);
  }
  if (health?.zerodha === 'expired') reasons.push(`Kite session: ${health.zerodha_detail || 'the health read reports an expired session'}`);
  return reasons.length ? reasons.join('; ') : 'the health response marks the platform degraded but supplies no cause';
}

/** The reasons the health response gives for each part that is not healthy, one line each ("<label>: why"). */
export function serviceHealthLines(health, error = '') {
  if (!health) return error ? [`Detailed service reasons unavailable (${error})`] : [];
  const lines = [];
  if (health.platform && health.platform !== 'healthy') lines.push(`${serviceLabel('platform')}: ${platformReason(health)}`);
  if (health.insight && health.insight !== 'healthy') lines.push(`${serviceLabel('insight')}: ${health.insight_detail || `the health response reports ${health.insight}`}`);
  if (health.orchestrator && health.orchestrator !== 'healthy') {
    const ready = health.ready_detail || {};
    const reasons = [
      Array.isArray(ready.failed_workers) && ready.failed_workers.length ? `failed workers: ${ready.failed_workers.join(', ')}` : '',
      ready.database_writable === false ? `database not writable${ready.database_error ? `: ${ready.database_error}` : ''}` : '',
    ].filter(Boolean);
    lines.push(`${serviceLabel('orchestrator')}: ${reasons.join('; ') || 'health reports degraded without a cause'}`);
  }
  return lines;
}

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
