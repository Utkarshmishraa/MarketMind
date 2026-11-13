// T-3427 (owner 13 Nov 2026): Holdings › one compact review card per holding (action chip, stop, targets, horizon,
// odds; the reasons behind a detail popup; a chart link with the levels drawn) and the "After you exit" card. Every figure
// and sentence is the ideas service's (holding_review.py, computed after the close); nothing is computed here.
// RESEARCH, not advice: nothing here places, changes or cancels an order.
import Popover from '@/components/ui/Popover';
import FactRows from '@/components/ui/FactRows';
import EmptyState from '@/components/ui/EmptyState';
import {alertChartHref} from '@/lib/alert-chart-link.js';

export const REVIEW_LABEL = 'Research, not advice — you decide';
const TONE = {EXIT: 'act', REDUCE: 'info', HOLD: 'ok'};
const ORDER = {EXIT: 0, REDUCE: 1, HOLD: 2};

/** The Charts link of a holding with its levels drawn (average cost as the entry, the stop, the first two targets). */
export function reviewChartHref(h, at) {
  const t = Array.isArray(h?.targets) ? h.targets : [];
  return alertChartHref({symbol: h?.symbol, timeframe: 'day', at, what: 'review', entry: h?.avg_price,
    stop: h?.stop?.price, t1: t[0]?.price, t2: t[1]?.price});
}

function Why({h}) {
  const zones = (list) => (list || []).map(z => `${z.low}–${z.high}`).join(', ') || 'none found';
  return <Popover label={`Why: ${h.symbol}`} trigger="Why" width={360} panelProps={{'data-testid': 'review-why'}}>
    <ul className="ui-state" data-testid="review-reasons">{(h.reasons || []).map((r, i) => <li key={i}>{r}</li>)}</ul>
    <p className="ui-state">Support zones: {zones(h.support)} · resistance zones: {zones(h.resistance)}</p>
    <p className="ui-state">Stop rule: {h.stop?.basis} ({h.stop?.status})</p>
    {h.horizon?.basis ? <p className="ui-state">{h.horizon.basis}.</p> : null}
    <p className="ui-state" data-testid="review-fundamentals">{h.fundamentals?.text}</p>
    <p className="ui-state">Day bars: {h.history?.sessions} sessions ({h.history?.from} to {h.history?.to}), {h.history?.source}.</p>
  </Popover>;
}

/** One holding's card. */
export function reviewCard(h, {account, at}) {
  const id = `review-${account}-${h.symbol}`;
  if (h.state !== 'OK') {
    return {id, title: `${h.symbol} · review`, state: 'na', reason: (h.reasons || [])[0] || 'not reviewed'};
  }
  const s = h.short || {};
  const href = reviewChartHref(h, at);
  return {id, title: `${h.symbol} · review`,
    chip: <span className="ui-chip" data-tone={TONE[h.action] || 'info'} data-testid="review-action">{h.action_text}</span>,
    body: <div data-testid="holding-review" data-symbol={h.symbol} data-action={h.action}>
      <FactRows rows={[
        {key: 'stop', label: 'Stop', value: s.stop || '—'},
        {key: 'target', label: 'Target', value: s.target || '—'},
        ...(s.more_targets ? [{key: 'more', label: 'Then', value: s.more_targets}] : []),
        {key: 'horizon', label: 'Horizon', value: s.horizon || '—'},
        {key: 'odds', label: 'Odds', value: s.odds || '—', hint: h.horizon?.text},
        {key: 'sector', label: 'Sector', value: h.sector || 'Sector not known'},
      ]} label={`${h.symbol} review`} />
      <p className="ui-state"><Why h={h} />{href ? <> · <a href={href} data-testid="review-chart">Chart with levels</a></> : null}
        {' '}<span className="ui-chip" data-tone="info">RESEARCH</span></p>
    </div>};
}

/** The "After you exit" card: up to three researched ideas with a measured edge, or why there are none. */
export function afterExitCard(after) {
  const ideas = Array.isArray(after?.ideas) ? after.ideas : [];
  return {id: 'after-exit', title: 'After you exit',
    chip: <span className="ui-chip" data-tone="info">RESEARCH</span>,
    body: <div data-testid="after-exit">
      {ideas.length ? <ul className="ui-state">{ideas.map(i => <li key={i.symbol} data-testid="after-exit-idea">
        <b>{i.symbol}</b> · {i.setup} · entry {i.entry_low}–{i.entry_high} · stop {i.stop} · target {i.target} · {i.horizon_text}
        {' '}<span className="ui-chip" data-tone="ok">{i.grade}</span>
        {(i.record || []).length ? <small style={{display: 'block', color: 'var(--muted)'}}>{i.record.join(' · ')}</small> : null}
      </li>)}</ul>
        : <EmptyState title="No researched idea with a measured edge" reason={after?.reason || 'Tonight’s watchlist has no stock buy setup graded Proven or Small edge.'} />}
      <p className="ui-state">{REVIEW_LABEL}</p>
    </div>};
}

/** Every card of the review: per account (book first, as served), the holdings by action (exit, reduce, hold), then
 *  After you exit. A review not computed yet is one waiting card. */
export function holdingReviewCards(review) {
  if (!review) return [];
  if (review.state !== 'OK') {
    return [{id: 'review-waiting', title: 'Holding review', state: 'na', reason: review.reason || 'not available'}];
  }
  const at = review.computed_at;
  const accounts = [...(review.accounts || [])].sort((a, b) => (a.role === 'book' ? 0 : 1) - (b.role === 'book' ? 0 : 1));
  const cards = [{id: 'review-head', title: 'Holding review',
    body: <div data-testid="review-head"><p className="ui-state"><b>{REVIEW_LABEL}.</b> Computed after the close of {review.session} from each stock’s own day bars;
      settings are UNCALIBRATED (chosen, not fitted).</p>
      {accounts.filter(a => a.state !== 'OK').map(a => <p key={a.account} className="ui-state" data-tone="act">{a.label}: {a.reason}</p>)}
    </div>}];
  for (const a of accounts) {
    const sorted = [...(a.holdings || [])].sort((x, y) => (ORDER[x.action] ?? 3) - (ORDER[y.action] ?? 3));
    for (const h of sorted) {
      const card = reviewCard(h, {account: a.account, at});
      cards.push(accounts.length > 1 ? {...card, title: `${card.title} · ${a.label}`} : card);
    }
  }
  cards.push(afterExitCard(review.after_exit));
  return cards;
}
