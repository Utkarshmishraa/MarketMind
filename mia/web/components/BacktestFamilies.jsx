'use client';
// T-1021 (owner 18 Oct): the Backtest page showed nothing of the nightly backtest. One card with the latest run per
// idea family and side, from /api/orchestrator/backtest/families. Replay figures, labelled as such; unknown stays
// unknown (never 0), and nothing here approves or sizes a trade.
import { Fragment, useEffect, useState } from 'react';
import { chartLink } from './ReplayDayCheck';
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
// T-1056 (owner 18 Oct: "back testing has results but no evidence attached like the charts snapshot and other important
// details"): each family opens its newest example wins and stops, each with a link to the chart at the entry.
const RESULT = { T1_BEFORE_STOP: 'Target 1 before stop', STOP_FIRST: 'Stop first', NEITHER: 'Neither by the time limit' };
const when = iso => { const t = new Date(iso); return Number.isNaN(t.getTime()) ? 'unknown' : t.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }); };
function Examples({ ex }) {
  const rows = [...(ex?.wins || []).map(t => ({ ...t, kind: 'win' })), ...(ex?.losses || []).map(t => ({ ...t, kind: 'loss' }))]
    .sort((a, b) => String(b.entry_at).localeCompare(String(a.entry_at)));
  if (!rows.length) return <p className={styles.note}>No example trades stored yet: they appear after the next nightly backtest run.</p>;
  return <div className={styles.tableWrap}><table className={styles.table} data-testid="backtest-examples">
    <thead><tr><th scope="col">Entry (IST)</th><th scope="col">Symbol</th><th scope="col">Traded</th><th scope="col">Entry · stop · T1</th><th scope="col">Result</th><th scope="col">Net</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
    <tbody>{rows.map(t => {
      const option = t.contract && t.contract !== t.symbol;   // option premiums: levels are not drawn on the underlying's chart
      return <tr key={`${t.kind}-${t.rank}-${t.entry_at}`} data-kind={t.kind}>
        <td>{when(t.entry_at)}</td><th scope="row">{t.symbol}</th><td>{t.contract || t.symbol}</td>
        <td>{[t.entry, t.stop, t.t1].map(v => (v == null ? '—' : Number(v).toFixed(2))).join(' · ')}{option ? ' (premium)' : ''}</td>
        <td className={t.kind === 'loss' ? styles.loss : styles.gain}>{RESULT[t.outcome] || t.outcome}{t.exit_reason ? ` · ${String(t.exit_reason).toLowerCase().replace(/_/g, ' ')}` : ''}</td>
        <td className={t.net_rupees < 0 ? styles.loss : styles.gain}>{rupees(t.net_rupees)}</td>
        <td><a className={styles.jump} href={chartLink(option ? { symbol: t.symbol, contract: t.contract, strike: t.strike, option_type: /(CE|PE)$/.exec(String(t.contract))?.[1] || '' } : { symbol: t.symbol, entry: t.entry, stop: t.stop, targets: [t.t1] }, t.entry_at, 'backtest trade')}>Chart ↗</a></td>
      </tr>;
    })}</tbody>
  </table></div>;
}

export default function BacktestFamilies() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(null);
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
    {data && data.state === 'OLDER_VERSION' ? <p role="status" className={styles.problem} data-testid="backtest-older">OLDER VERSION · {data.older_note}</p> : null}
    {rows.length ? <div className={styles.tableWrap} data-testid="backtest-results-table-wrap"><table className={styles.table}>
      <thead><tr><th scope="col">Idea family</th><th scope="col">Side</th><th scope="col">Trades</th><th scope="col" title="Average net rupees per modelled trade after modelled costs">Net per trade</th><th scope="col" title="Share of trades that reached the first target">Target 1 hit</th><th scope="col">Status</th><th scope="col">Sessions</th><th scope="col">Evidence</th></tr></thead>
      <tbody>{rows.map(r => <Fragment key={`${r.family}-${r.side}`}><tr data-family={r.family}>
        <th scope="row">{familyName(r.family)}</th><td>{r.side}</td><td>{Number(r.trades || 0).toLocaleString('en-IN')}</td>
        <td className={r.expectancy_rs == null ? '' : r.expectancy_rs < 0 ? styles.loss : styles.gain}>{rupees(r.expectancy_rs)}</td>
        <td>{pct(r.t1_rate)}</td><td><span className={styles.verdict} data-verdict={r.certification}>{VERDICT[r.certification] || r.certification}</span></td>
        <td>{r.from_session && r.to_session ? `${r.from_session.slice(0, 4)}–${r.to_session.slice(0, 4)}` : 'unknown'}</td>
        <td><button type="button" className={styles.run} aria-expanded={open === `${r.family}-${r.side}`}
          onClick={() => setOpen(o => (o === `${r.family}-${r.side}` ? null : `${r.family}-${r.side}`))}>
          {(r.examples?.wins?.length || 0) + (r.examples?.losses?.length || 0) ? `${r.examples.wins.length} wins · ${r.examples.losses.length} stops` : 'Examples'}</button></td>
      </tr>{open === `${r.family}-${r.side}` ? <tr><td colSpan={8}><Examples ex={r.examples} /></td></tr> : null}</Fragment>)}</tbody>
    </table></div> : null}
    {data?.basis ? <p className={styles.note}>{data.basis}</p> : null}
  </section>;
}
