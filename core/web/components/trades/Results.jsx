'use client';
// Owner 9 Nov 2026 (Trades rebuild round 2): your last 30 days in one row of numbers (trades, win %, net, best, worst,
// average hold) and, folded, the result by idea type and the trade types that lost you money. Every figure is the trades
// service's (core/trades/view_results.py); this only says them. Facts about your own trades, never advice.
import {familyName} from '@/components/backtesting/model.js';
import Help from './Help';
import {DASH, amount, tone} from './trades-words';
import styles from './Trades.module.css';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const KIND_WORDS = {OWN_CALL: 'Own call', THIN: 'Thin contracts'};
const typeName = r => KIND_WORDS[r.kind] || (r.family ? familyName(r.family) : 'Idea, type not recorded');
const hold = m => (!isNum(m) ? DASH : m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)} h ${Math.round(m % 60)} min`);

function TypeRows({rows, label}) {
  return <ul className={styles.list} aria-label={label}>{rows.map(r => (
    <li key={`${r.kind}-${r.family || ''}`} className={styles.kiteRow} data-testid="type-row">
      <b className={styles.name}>{typeName(r)}</b>
      <span className={styles.facts}><span>{r.trades} trades · {r.won} won · {r.lost} lost</span>
        <span>Net <b className={styles.num} data-tone={tone(r.net)}>{amount(r.net)}</b></span></span>
    </li>))}</ul>;
}

export default function Results({part}) {
  if (!part) return <p className="ui-state" aria-busy="true">Reading your results…</p>;
  if (part.state !== 'ok') return <p className="ui-state" data-tone="act" data-testid="part-unreadable">{part.word}: {part.reason}</p>;
  // T-3419: Both = each Kite account's own last 30 days, one after the other, named (never one mixed row)
  if (Array.isArray(part.accounts)) return <div data-testid="results-accounts">{part.accounts.map(block =>
    <section key={block.account?.id} data-account={block.account?.letter}>
      <h4 className={styles.subHead}>{block.account?.label}</h4><OneResult part={block} /></section>)}</div>;
  return <OneResult part={part} />;
}

function OneResult({part}) {
  const r = part.row || {};
  const net = isNum(r.net) ? amount(r.net) : isNum(r.net_partial) ? `${amount(r.net_partial)} so far` : DASH;
  return <div data-testid="results">
    <dl className={styles.factRows} data-testid="results-row">
      <div><dt>Trades</dt><dd className={styles.num}>{r.trades ?? DASH}</dd></div>
      <div><dt>Win</dt><dd className={styles.num}>{isNum(r.win_pct) ? `${r.win_pct}%` : DASH}</dd></div>
      <div><dt>Net</dt><dd className={styles.num} data-tone={tone(r.net ?? r.net_partial)}>{net}
        <Help text={r.net_unknown ? `${r.net_unknown} trade${r.net_unknown === 1 ? ' has' : 's have'} no net yet (fills not read).` : part.help} /></dd></div>
      <div><dt>Best</dt><dd className={styles.num} data-tone={tone(r.best)}>{amount(r.best)}</dd></div>
      <div><dt>Worst</dt><dd className={styles.num} data-tone={tone(r.worst)}>{amount(r.worst)}</dd></div>
      <div><dt>Average hold</dt><dd className={styles.num}>{hold(r.avg_hold_min)}</dd></div>
    </dl>
    <details className={styles.noteShots} data-testid="results-types">
      <summary>By idea type · types that lost money</summary>
      {(part.by_type || []).length ? <TypeRows rows={part.by_type} label="Result by idea type" />
        : <p className="ui-state">No trade matched to an idea type yet{part.not_checked ? ` (${part.not_checked} not checked yet)` : ''}.</p>}
      <h4 className={styles.subHead}>Lost money · last {part.losing_days ?? DASH} days <Help text={part.losing_help} /></h4>
      {(part.losing || []).length ? <TypeRows rows={part.losing} label="Trade types that lost money" />
        : <p className="ui-state">No trade type lost money.</p>}
    </details>
  </div>;
}
