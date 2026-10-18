'use client';
// T-1021 (owner 18 Oct): the Backtest page showed nothing of the nightly backtest. One card with the latest run per
// idea family and side, from /api/orchestrator/backtest/families. Replay figures, labelled as such; unknown stays
// unknown (never 0), and nothing here approves or sizes a trade.
import { useEffect, useState } from 'react';
import { getBacktestFamilies } from '@/lib/api-client';
import { istStamp } from '@/lib/ist-format';
import styles from './BacktestFamilies.module.css';

const FAMILY_NAMES = {
  STAGED_BREAKOUT: 'Staged breakout', STAGED_BREAKDOWN: 'Staged breakdown',
  INTRADAY_BREAKOUT: 'Intraday breakout', INTRADAY_BREAKDOWN: 'Intraday breakdown',
};
const familyName = f => FAMILY_NAMES[f] || String(f || '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
const rupees = v => (v == null ? 'unknown' : `${v < 0 ? '−' : '+'}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}`);
const pct = v => (v == null ? 'unknown' : `${Math.round(v * 100)}%`);
const VERDICT = { CERTIFIED: 'Certified', REJECTED: 'Failed holdout', NOT_CERTIFIED: 'Unproven' };

export default function BacktestFamilies() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    getBacktestFamilies().then(d => { if (live) setData(d); }).catch(e => { if (live) setError(e.message || 'Backtest results unavailable'); });
    return () => { live = false; };
  }, []);
  const fresh = data?.freshness;
  const stale = fresh?.stale !== false;
  const rows = Array.isArray(data?.families) ? data.families : [];
  return <section className={styles.card} aria-label="Nightly runs by idea family" data-testid="backtest-families">
    <header className={styles.head}>
      <h2>Nightly backtest results</h2>
      <span className={styles.replay}>REPLAY</span>
      {data?.run?.finished_at ? <span className={stale ? styles.stale : styles.fresh} title={fresh?.message || undefined}>
        {stale ? 'Not current · ' : ''}run {istStamp(data.run.finished_at)}</span> : null}
    </header>
    {error ? <p role="status" className={styles.note}>{error}</p> : null}
    {!error && !data ? <p role="status" className={styles.note}>Loading backtest results…</p> : null}
    {data && data.state === 'UNAVAILABLE' ? <p role="status" className={styles.note}>Backtest results unavailable: {data.reason}</p> : null}
    {data && data.state === 'EMPTY' ? <p role="status" className={styles.note}>The latest run has no family results.</p> : null}
    {rows.length ? <div className={styles.tableWrap}><table className={styles.table}>
      <thead><tr><th scope="col">Idea family</th><th scope="col">Side</th><th scope="col">Trades</th><th scope="col" title="Average net rupees per modelled trade after modelled costs">Net per trade</th><th scope="col" title="Share of trades that reached the first target">Target 1 hit</th><th scope="col">Status</th><th scope="col">Sessions</th></tr></thead>
      <tbody>{rows.map(r => <tr key={`${r.family}-${r.side}`} data-family={r.family}>
        <th scope="row">{familyName(r.family)}</th><td>{r.side}</td><td>{Number(r.trades || 0).toLocaleString('en-IN')}</td>
        <td className={r.expectancy_rs == null ? '' : r.expectancy_rs < 0 ? styles.loss : styles.gain}>{rupees(r.expectancy_rs)}</td>
        <td>{pct(r.t1_rate)}</td><td><span className={styles.verdict} data-verdict={r.certification}>{VERDICT[r.certification] || r.certification}</span></td>
        <td>{r.from_session && r.to_session ? `${r.from_session.slice(0, 4)}–${r.to_session.slice(0, 4)}` : 'unknown'}</td>
      </tr>)}</tbody>
    </table></div> : null}
    {data?.basis ? <p className={styles.note}>{data.basis}</p> : null}
  </section>;
}
