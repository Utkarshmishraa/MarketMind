'use client';
// T-3528 (owner 14 Nov 2026, multi-leg strategies Phase 3): the "Portfolio risk" card on Trades > Today. Every figure is
// the trades service's (core/trades/portfolio_risk.py, GET /api/trades/personal/portfolio-risk): the lines act now,
// watch, info in that order, then the net Greeks, T-3517's stress report (the book's change on each index move with the
// IV shifts, the legs behind the worst case, the funds needed after it) and the margin per account. Unknown is said as unknown, never 0.
// Presentation only: information, never a gate; no order control (nothing here places, changes or blocks anything).
import Loading from '@/components/ui/Loading';
import {DataTable, Chip} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {exactMoney, kpiMoney, signedNumber} from '@/lib/ui-core/money.js';
import {istDateWeekday} from '@/lib/ist-format';
import {amount} from './trades-words';
import styles from './Trades.module.css';
import {LAYOUT} from '@/lib/ui-layout.js';

export const PORTFOLIO_RISK_PATH = '/api/trades/personal/portfolio-risk';
const TONE = {act: 'act', watch: 'watch', info: 'info'};
const WORD = {act: 'Act now', watch: 'Watch', info: 'Info'};
const unknown = v => (typeof v === 'number' ? amount(v) : 'unknown');
const rounded = v => (typeof v === 'number' && Number.isFinite(v) ? kpiMoney(v, {sign: true}) : 'unknown');

// UI spec TO10 (16 Nov: 2,156 px of sentences, six near-identical "BANKNIFTY: US EIA … 1.5% gap = −₹20,234 down,
// +₹21,408 up" lines and "price 142 is under the no-arbitrage floor 421.9444"): the scheduled events are one table
// (Event · Date · If down · If up, rupees rounded) from the service's structured events part; the engineering reasons of
// an incomplete Greeks or stress read go into a fold-out, the face keeps one short line.
const eventName = s => String(s?.label || s?.title || s?.kind || s?.line || 'event').split(' (')[0].split(':')[0].trim() || 'event';
/** The scheduled events of every underlying as table rows (and the served lines they replace). */
export function eventRows(events) {
  const rows = [], replaced = new Set();
  for (const ev of Array.isArray(events) ? events : []) {
    if (ev?.state !== 'ok') continue;
    for (const s of ev.scheduled || []) {
      replaced.add(`${ev.underlying}: ${s.line}`);
      const sc = s.scenario || {};
      rows.push({key: `${ev.underlying}-${s.key || s.line}`, underlying: ev.underlying, event: eventName(s),
        date: istDateWeekday(s.date) || '—', gap: typeof s.gap_pct === 'number' ? s.gap_pct : null,
        down: sc.unavailable ? 'not modelled' : rounded(sc.down), up: sc.unavailable ? 'not modelled' : rounded(sc.up)});
    }
  }
  return {rows, replaced};
}
const REASON_LINE = /^(Greeks incomplete|Stress unknown): (.+)$/;
/** The served lines with the events of the table left out and each long engineering reason shortened (its full text
 *  goes to the fold-out). */
export function faceLines(lines, replaced = new Set()) {
  const face = [], reasons = [];
  for (const l of Array.isArray(lines) ? lines : []) {
    if (replaced.has(l.text)) continue;
    const m = REASON_LINE.exec(String(l.text || ''));
    if (m) { reasons.push(l.text); face.push({...l, text: `${m[1]} for some legs (why: below)`}); } else face.push(l);
  }
  return {face, reasons};
}

// The one table (components/ui DataTable, stacked on a phone)
function EventTable({rows}) {
  if (!rows.length) return null;
  const gaps = [...new Set(rows.map(r => r.gap).filter(g => g !== null))];
  const gapWord = gaps.length === 1 ? ` ${gaps[0]} %` : '';
  const columns = [
    {key: 'event', header: 'Event', render: r => `${r.underlying} · ${r.event}${gaps.length > 1 && r.gap !== null ? ` (${r.gap} %)` : ''}`},
    {key: 'date', header: 'Date'},
    {key: 'down', header: `If down${gapWord}`, align: 'end'}, {key: 'up', header: `If up${gapWord}`, align: 'end'},
  ];
  return <div data-testid="portfolio-risk-events">
    <p className={styles.dim}>Scheduled events before expiry: the modelled gap on your open legs</p>
    <DataTable columns={columns} rows={rows} rowKey={r => r.key} label="Scheduled events before expiry" /></div>;
}

const FACE_ROWS = LAYOUT.lists.groupRows;
function UnderlyingList({unders}) {
  return <ul className={styles.list} aria-label="Net Greeks by underlying">{unders.map(u => (
    <li key={u.underlying} data-testid="portfolio-risk-underlying">
      <b className={styles.name}>{u.underlying}</b>
      <span className={styles.facts}>
        <span>1 % move <b className={styles.num}>{unknown(u.delta_rupees_1pct)}</b></span>
        <span>a session <b className={styles.num}>{unknown(u.theta_session)}</b></span>
        <span>IV +1 pt <b className={styles.num}>{unknown(u.vega)}</b></span>
      </span></li>))}</ul>;
}

/** The card's body for one answer (pure: tests render it with a fixed answer). */
export function PortfolioRiskBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="portfolio-risk-unreadable">Portfolio risk not read: {error}</p>;
  if (!data) return <Loading label="Reading your portfolio risk…" lines={1} />;
  const lines = Array.isArray(data.lines) ? data.lines : [];
  const unders = data.greeks?.by_underlying || [];
  const margins = Object.entries(data.margin || {});
  const moves = Array.isArray(data.moves) ? data.moves : [];
  const losing = (data.drivers || []).filter(d => typeof d.change === 'number' && d.change < 0);
  const after = data.margin_after || null;
  if (!unders.length) return <p className="ui-state" data-testid="portfolio-risk-empty">No open position: no portfolio risk to show.</p>;
  const events = eventRows(data.events);
  const {face, reasons} = faceLines(lines, events.replaced);
  return <div data-testid="portfolio-risk">
    {face.length ? <ul className={styles.list} aria-label="Portfolio risk, most urgent first">{face.map((l, i) => (
      <li key={`${l.rank}-${i}`} data-rank={l.rank}><Chip tone={TONE[l.rank] || 'mute'}>{WORD[l.rank] || l.rank}</Chip>
        <span>{l.text}</span></li>))}</ul> : null}
    {/* owner 16 Nov 2026 (cards grew long): the first underlyings on the face, the rest under Show all N */}
    <UnderlyingList unders={unders.slice(0, FACE_ROWS)} />
    {unders.length > FACE_ROWS ? <details data-testid="portfolio-risk-show-all"><summary className={styles.dim}>Show all {unders.length} underlyings</summary>
      <UnderlyingList unders={unders.slice(FACE_ROWS)} /></details> : null}
    <EventTable rows={events.rows} />
    {moves.length ? <ul className={styles.list} aria-label="If the index moves, all open positions together" data-testid="portfolio-risk-moves">{moves.map(r => (
      <li key={r.move_pct}><b className={styles.name}>Index {signedNumber(r.move_pct, Number.isInteger(r.move_pct) ? 0 : 1, ' %')}</b>
        <span className={styles.facts}><span>together <b className={styles.num}>{unknown(r.change)}</b></span>
          {(r.iv || []).map(v => <span key={v.iv_shift_points}>IV {signedNumber(v.iv_shift_points, Number.isInteger(v.iv_shift_points) ? 0 : 1, ' pts')} <b className={styles.num}>{unknown(v.change)}</b></span>)}
        </span></li>))}</ul> : null}
    {losing.length ? <p className={styles.dim} data-testid="portfolio-risk-drivers">Worst case comes from: {losing.map(d => `${d.name} ${amount(d.change)}`).join('; ')}</p> : null}
    {after ? <p className={styles.dim} data-testid="portfolio-risk-margin-after">After the worst move: {typeof after.funds_needed === 'number'
      ? `about ${exactMoney(after.funds_needed)} needed (margin now plus its loss)` : `unknown (${after.now_reason || 'margin now not read'})`}; the new margin itself: unknown ({after.after_reason})</p> : null}
    {margins.length ? <p className={styles.dim} data-testid="portfolio-risk-margin">{margins.map(([acc, m]) => (
      <span key={acc}>Margin now{margins.length > 1 ? ` (${acc})` : ''}: {m.state === 'ok' ? amount(m.margin) : `unavailable (${m.reason || m.word || 'not read'})`} </span>))}</p> : null}
    {reasons.length ? <details data-testid="portfolio-risk-why"><summary className={styles.dim}>Why some figures are unknown</summary>
      <ul className={styles.dim}>{reasons.map((r, i) => <li key={i}>{r}</li>)}</ul></details> : null}
    <p className={styles.dim}><small>{data.label} {data.measures?.stress}</small></p>
  </div>;
}

/** The one portfolio-risk read (every minute in session, rarely off-market); Trades › Strategies' strip shares it. */
export function usePortfolioRisk() {
  return useQuery({queryKey: ['trades', 'portfolio-risk'], retry: false, refetchOnWindowFocus: false,
    refetchInterval: () => sessionPeriod(60_000), queryFn: () => getJson(`${trackerBaseUrl()}${PORTFOLIO_RISK_PATH}`)});
}

/** The card. */
export default function PortfolioRisk() {
  const q = usePortfolioRisk();
  return <PortfolioRiskBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
