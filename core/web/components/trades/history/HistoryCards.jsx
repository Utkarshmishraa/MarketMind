'use client';
// Owner 9 Nov 2026 ("refactor, not change"): Trades > Performance's history cards, moved back from
// components/personal/Performance.jsx and GaveBackRecord.jsx (deleted in the 9 Nov Trades rebuild): the trade R buckets
// (table, chart on request), the rule adherence, "What to fix" (the behaviour checks with their rupee impact) and the
// gave-back record. Every figure is the trades service's (GET /api/trades/analytics); this file only draws it.
// Descriptive statistics of your own past trades: no advice, nothing blocked.
import {useState} from 'react';
import EmptyState from '@/components/ui/EmptyState';
import {exactMoney} from '@/lib/ui-core/money.js';
import {istDateTime} from '@/lib/ist-format';
import {adherenceNote, gaveBackRows} from './history-model';
import {shortContract} from '../trades-words';
import styles from './History.module.css';

const DASH = '—';
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const tone = v => (!isNum(v) || v === 0 ? undefined : v > 0 ? 'up' : 'down');
const rText = v => (isNum(v) ? `${v >= 0 ? '+' : '−'}${Math.abs(v).toFixed(2)} trade R` : 'trade R unknown');

function BucketChart({buckets}) {
  const max = Math.max(1, ...buckets.rows.map(r => r.n));
  const W = 360, H = 120, bw = W / buckets.rows.length;
  return <svg viewBox={`0 0 ${W} ${H + 18}`} role="img" className={styles.chartSvg} data-testid="bucket-chart"
    aria-label={`Trade R distribution: ${buckets.rows.map(r => `${r.label} ${r.n}`).join(', ')}`}>
    {buckets.rows.map((r, i) => {
      const h = (r.n / max) * (H - 14);
      return <g key={r.key}><rect x={i * bw + 6} y={H - h} width={bw - 12} height={h} className={i === 0 ? styles.barWarn : styles.bar} />
        <text x={i * bw + bw / 2} y={H - h - 3} textAnchor="middle" className={styles.svgText}>{r.n}</text>
        <text x={i * bw + bw / 2} y={H + 13} textAnchor="middle" className={styles.svgText}>{r.label}</text></g>;
    })}
  </svg>;
}

export function RBuckets({buckets, initialOpen = false}) {
  const [open, setOpen] = useState(initialOpen);
  if (!buckets) return <p className={styles.dim}>No trade R figures for this period.</p>;
  return <div data-testid="r-buckets">
    <button type="button" className="ui-btn" aria-expanded={open} onClick={() => setOpen(o => !o)}>{open ? 'Close chart' : 'Open chart'}</button>
    {open ? <BucketChart buckets={buckets} /> : null}
    <p className={styles.dim}>{buckets.n} trades with known trade R · {buckets.unknown} without a stop</p>
    <table className={styles.table} data-testid="bucket-table">
      <thead><tr><th scope="col">trade R (net)</th><th scope="col" className={styles.r}>Trades</th></tr></thead>
      <tbody>{buckets.rows.map(r => <tr key={r.key}><td>{r.label}</td><td className={styles.r}>{r.n}</td></tr>)}
        <tr><td>No stop (trade R unknown)</td><td className={styles.r}>{buckets.unknown}</td></tr></tbody>
    </table>
    <p className={styles.dim}>Beyond −1 trade R = exits past the stop.</p>
  </div>;
}

export function Adherence({rows}) {
  const list = Array.isArray(rows) ? rows : [];
  if (!list.length) return <EmptyState title="No rule checks in this period" reason="Each closed trade adds its rule checks here." />;
  return <div>
    <p className={styles.dim}>{list.filter(a => a.n > 0).length} checks measured</p>
    <table className={styles.table} data-testid="adherence">
      <thead><tr><th scope="col">Rule</th><th scope="col" className={styles.r}>Kept</th><th scope="col">Note</th></tr></thead>
      <tbody>{list.map(a => <tr key={a.id}><td>{a.label}</td><td className={styles.r}>{a.n ? `${a.kept}/${a.n}` : DASH}</td><td>{adherenceNote(a)}</td></tr>)}</tbody>
    </table>
  </div>;
}

// "What to fix": rule, n and rupee impact; R values are labelled "trade R (gross)".
export function FixList({fixes, findings}) {
  const top = Array.isArray(fixes) ? fixes : [];
  const all = Array.isArray(findings) ? findings : [];
  return <div data-testid="what-to-fix">
    {top.length ? <ol className={styles.fixList}>{top.map(f => <li key={f.id} data-testid="fix">
      <b>{f.title}</b> <span className={styles.dim}>· {f.n_flagged} of {f.n_base} trades</span>
      <div>Rule: {f.rule}</div>
      <div>Avg net of these {exactMoney(f.effect?.expectancy_flagged, {sign: true})} vs {exactMoney(f.effect?.expectancy_rest, {sign: true})} for the rest (n={f.effect?.n_rest}) · impact <b data-tone="down">{exactMoney(f.impact_inr, {sign: true})}</b></div>
      <details><summary>Show the {(f.trades || []).length} trades</summary>
        <ul>{(f.trades || []).map(t => <li key={t.id}>{(istDateTime(t.entry_at) || DASH)} · {shortContract(t.name)} · <span data-tone={tone(t.pnl)}>{exactMoney(t.pnl, {sign: true})}</span>{isNum(t.r) ? ` · ${rText(t.r)} (gross)` : ''}</li>)}</ul>
      </details>
    </li>)}</ol> : <EmptyState title="Nothing to fix yet" reason="No behaviour check has enough closed trades with a cost to you yet. A finding shows here once a check has its minimum number of trades." />}
    {all.length ? <details><summary className={styles.dim}>All checks ({all.length})</summary>
      <ul>{all.map(f => <li key={f.id}><b>{f.title}</b>: {f.status === 'OK' ? `${f.n_flagged} flagged of ${f.n_base}` : f.status === 'LOW_SAMPLE' ? `not enough data (have ${f.have ?? 0} of ${f.need})` : `not measurable${f.reason ? `: ${f.reason}` : ''}`}<span className={styles.dim}> · {f.rule}</span></li>)}</ul>
    </details> : null}
    <p className={styles.dim}>A pattern in your records, not a diagnosis. Small samples mislead.</p>
  </div>;
}

export function GaveBack({record}) {
  const g = gaveBackRows(record);
  return <div data-testid="gave-back-record">
    {/* UI spec TH6 (16 Nov: "Best −₹1,42,818" on a losing day read oddly): the column says what it is, the key says why */}
    <p className={styles.dim}>Best point of the day: the highest the day&apos;s net reached (on a losing day, the smallest loss). Gave back: from that point to the close.</p>
    {g.rows.length ? <table className={styles.table}>
      <thead><tr><th scope="col">Date</th><th scope="col" className={styles.r}>Best point of the day</th><th scope="col" className={styles.r}>Close</th><th scope="col" className={styles.r}>Gave back</th></tr></thead>
      <tbody>{g.rows.map(r => <tr key={r.key}><td>{r.date}</td><td className={styles.r}>{r.best}</td><td className={styles.r}>{r.close}{r.parts ? <><br /><small className={styles.dim} data-testid="gave-back-parts">{r.parts}</small></> : null}</td><td className={styles.r}>{r.gaveBack}</td></tr>)}</tbody>
    </table> : <EmptyState title={g.empty} reason="Each finished session adds one row after the close." />}
    {g.basis ? <p className={styles.dim}>{g.basis}</p> : null}
  </div>;
}
