'use client';
// T-3528 (owner 14 Nov 2026, multi-leg strategies Phase 3): the "Portfolio risk" card on Trades > Today. Every figure is
// the trades service's (core/trades/portfolio_risk.py, GET /api/trades/personal/portfolio-risk): the lines act now,
// watch, info in that order, then the net Greeks, T-3517's stress report (the book's change on each index move with the
// IV shifts, the legs behind the worst case, the funds needed after it) and the margin per account. Unknown is said as unknown, never 0.
// Presentation only: information, never a gate; no order control (nothing here places, changes or blocks anything).
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {exactMoney, signedNumber} from '@/lib/ui-core/money.js';
import {amount} from './trades-words';
import styles from './Trades.module.css';

export const PORTFOLIO_RISK_PATH = '/api/trades/personal/portfolio-risk';
const TONE = {act: 'act', watch: 'watch', info: 'info'};
const WORD = {act: 'Act now', watch: 'Watch', info: 'Info'};
const unknown = v => (typeof v === 'number' ? amount(v) : 'unknown');

/** The card's body for one answer (pure: tests render it with a fixed answer). */
export function PortfolioRiskBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="portfolio-risk-unreadable">Portfolio risk not read: {error}</p>;
  if (!data) return <p className={styles.dim} role="status" aria-busy="true">Reading your portfolio risk…</p>;
  const lines = Array.isArray(data.lines) ? data.lines : [];
  const unders = data.greeks?.by_underlying || [];
  const margins = Object.entries(data.margin || {});
  const moves = Array.isArray(data.moves) ? data.moves : [];
  const losing = (data.drivers || []).filter(d => typeof d.change === 'number' && d.change < 0);
  const after = data.margin_after || null;
  if (!unders.length) return <p className="ui-state" data-testid="portfolio-risk-empty">No open position: no portfolio risk to show.</p>;
  return <div data-testid="portfolio-risk">
    {lines.length ? <ul className={styles.list} aria-label="Portfolio risk, most urgent first">{lines.map((l, i) => (
      <li key={`${l.rank}-${i}`} data-rank={l.rank}><span className="ui-chip" data-tone={TONE[l.rank] || 'mute'}>{WORD[l.rank] || l.rank}</span>
        <span>{l.text}</span></li>))}</ul> : null}
    <ul className={styles.list} aria-label="Net Greeks by underlying">{unders.map(u => (
      <li key={u.underlying} data-testid="portfolio-risk-underlying">
        <b className={styles.name}>{u.underlying}</b>
        <span className={styles.facts}>
          <span>1 % move <b className={styles.num}>{unknown(u.delta_rupees_1pct)}</b></span>
          <span>a session <b className={styles.num}>{unknown(u.theta_session)}</b></span>
          <span>IV +1 pt <b className={styles.num}>{unknown(u.vega)}</b></span>
        </span></li>))}</ul>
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
    <p className={styles.dim}><small>{data.label} {data.measures?.stress}</small></p>
  </div>;
}

/** The card (its own read: every minute in session, rarely off-market). */
export default function PortfolioRisk() {
  const q = useQuery({queryKey: ['trades', 'portfolio-risk'], retry: false, refetchOnWindowFocus: false,
    refetchInterval: () => sessionPeriod(60_000), queryFn: () => getJson(`${trackerBaseUrl()}${PORTFOLIO_RISK_PATH}`)});
  return <PortfolioRiskBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
