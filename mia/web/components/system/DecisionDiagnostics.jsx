'use client';
import {Card, DataTable, EmptyState, ErrorState, Loading, StatusChip} from '@/components/ui';
import {useDecisionDiagnostics} from '@/hooks/useDecisionDiagnostics';
import {istStamp} from '@/lib/ist-format';
import styles from './SystemWorkspace.module.css';

const columns = [
  {key: 'bar', header: 'Bar (IST)'}, {key: 'symbol', header: 'Symbol'}, {key: 'side', header: 'Side'},
  {key: 'status', header: 'Status'}, {key: 'trigger', header: 'Trigger'}, {key: 'invalidation', header: 'Invalidation'},
  {key: 'reason', header: 'Reason'}, {key: 'conditions', header: 'Conditions'},
];

export function evidenceRows(data) {
  return (data?.signals?.signals || []).map((row, index) => ({
    key: String(row.signal_id || `${row.symbol || 'signal'}-${row.bar_open || index}`),
    bar: row.bar_open ? istStamp(row.bar_open) || row.bar_open : 'Bar time not reported',
    symbol: row.symbol || 'Symbol not reported', side: row.side || 'Side not reported',
    status: row.status || 'Status not reported',
    trigger: row.trigger_close ?? 'Trigger not reported', invalidation: row.invalidation ?? 'Invalidation not reported',
    reason: row.reason || row.would_be?.reason || 'Reason not reported',
    conditions: Array.isArray(row.conditions) ? row.conditions.map(item => `${item.label || item.id || 'Condition'}: ${item.ok === true ? 'met' : item.ok === false ? 'not met' : 'unknown'}${item.value == null ? '' : `; value ${item.value}`}${item.threshold == null ? '' : `; threshold ${item.threshold}`}`).join(' · ') : 'Conditions not reported',
  }));
}

export function observedLines(data) {
  const hit = data?.observed_hit_rate;
  if (!hit) return [];
  return [
    ['All sessions', hit.all_sessions],
    [data.session ? `Session ${data.session}` : 'Current session', hit.session],
  ].map(([label, row]) => row ? `${label}: source rate ${row.rate ?? 'not reported'}; n=${row.n ?? 'not reported'}; ${row.hit_1r ?? 'not reported'} 1R first; ${row.stops ?? 'not reported'} stops; ${row.time_exits ?? 'not reported'} time exits${row.mean_r_at_1r == null ? '' : `; mean R ${row.mean_r_at_1r}`}` : `${label}: no outcome reported`);
}

export default function DecisionDiagnostics() {
  const {engine, observed} = useDecisionDiagnostics();
  const health = engine.data?.health || {};
  const signalData = engine.data?.signals || {};
  const rows = evidenceRows(engine.data);
  const engineState = engine.isError && !engine.data ? 'UNAVAILABLE' : engine.isStale ? 'STALE' : health.status === 'READY' ? 'OK' : 'WARN';
  const observedState = observed.isError && !observed.data ? 'UNAVAILABLE' : observed.isStale ? 'STALE' : 'LIVE';
  const engineAt = engine.data?.as_of || engine.data?.checked_at || engine.dataUpdatedAt;
  const observedAt = observed.data?.as_of || observed.data?.updated_at || observed.dataUpdatedAt;
  return <section data-testid="system-decision-diagnostics"><Card title="Decision diagnostics" state={<StatusChip state={engineState} />}
    meta={engineAt ? `Signal engine source as of ${istStamp(engineAt) || 'time unavailable'} IST` : 'Signal engine source time unavailable'}>
    {engine.isPending ? <Loading label="Loading signal engine diagnostics" /> : null}
    {engine.isError ? <ErrorState title="Signal engine diagnostics unavailable" message={engine.error?.message || 'The signal-engine read failed.'} /> : null}
    {engine.data ? <>
      <dl className={styles.diagnosticsFacts}>
        <div><dt>Signal engine</dt><dd>{health.status || 'Status not reported'}{health.reason ? ` · ${health.reason}` : ''}</dd></div>
        <div><dt>Last tick age</dt><dd>{health.last_tick_age_s ?? 'Age not reported'}{health.last_tick_age_s == null ? '' : ' s'}</dd></div>
        <div><dt>Symbols</dt><dd>{health.symbols?.ticking ?? 'Ticking count not reported'} / {health.symbols?.subscribed ?? 'Subscribed count not reported'}</dd></div>
        <div><dt>Signals today</dt><dd>{health.signals_today?.observed ?? 'Observed count not reported'} observed · {health.signals_today?.submitted ?? 'Submitted count not reported'} submitted · mode {health.mode || signalData.mode || 'Mode not reported'}</dd></div>
        <div><dt>Observed outcomes</dt><dd><StatusChip state={observedState} detail={observedAt ? `source ${istStamp(observedAt) || 'time unavailable'} IST` : 'source time unavailable'} /> {observedLines(observed.data).join(' · ') || (observed.isError ? `UNAVAILABLE: ${observed.error?.message || 'observed-signals read failed'}` : observed.isPending ? 'Loading observed outcomes' : 'No observed outcomes were returned.')}</dd></div>
      </dl>
      {rows.length ? <DataTable columns={columns} rows={rows} rowKey={row => row.key} label="Observed signal evidence" /> : <EmptyState title="No signal evidence was reported for this session." />}
      <p className={styles.diagnosticsNote}>Signal values and conditions are reported by the Orchestrator. Display only; observe mode is not approval.</p>
      <p className={styles.diagnosticsNote} data-testid="decision-audit-unavailable">Decision engine evidence cards and audit trail: UNAVAILABLE — the Desk view copies these from its page DOM; no equivalent read API is exposed to the MIA web client.</p>
    </> : null}
  </Card></section>;
}
