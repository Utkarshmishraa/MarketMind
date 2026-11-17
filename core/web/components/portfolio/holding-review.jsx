// T-3427 (owner 13 Nov 2026): Holdings › one compact review card per holding (action chip, stop, targets, horizon,
// odds; the reasons behind a detail popup; a chart link with the levels drawn) and the "After you exit" card. Every figure
// and sentence is the ideas service's (holding_review.py, computed after the close); nothing is computed here.
// RESEARCH, not advice: nothing here places, changes or cancels an order.
import Popover from '@/components/ui/Popover';
import FactRows from '@/components/ui/FactRows';
import EmptyState from '@/components/ui/EmptyState';
import {useDrawer} from '@/components/ui';
import {alertChartHref} from '@/lib/alert-chart-link.js';
import {istDateWeekday} from '@/lib/ist-format';
import {valueFreshness} from '@/lib/data-freshness.js';
import {Chip, DataTable} from '@/components/ui';
import styles from './portfolio.module.css';
import {plainCode} from '@/lib/plain-words';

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
    <p className="ui-state">Stop rule: {h.stop?.basis} ({plainCode(h.stop?.status) || 'status not given'})</p>
    {h.horizon?.basis ? <p className="ui-state">{h.horizon.basis}.</p> : null}
    <p className="ui-state" data-testid="review-fundamentals">{h.fundamentals?.text}</p>
    <p className="ui-state">Day bars: {h.history?.sessions} sessions ({h.history?.from} to {h.history?.to}), {h.history?.source}.</p>
  </Popover>;
}

// T-3811 (owner live pass 17 Nov 2026: "Odds 99% within 252 sessions (896 of 905 past starts)", "Target 1,108.00
// (resistance, +1.7%)", "built Mon 16 Nov close · settings not tested yet"): the ideas service's short figures said in
// plain words: what the odds are odds of, what the target level is, where the stop sits. Any other shape passes unchanged.
const ODDS = /^(\d+(?:\.\d+)?)% within (\d+) sessions \((\d+) of (\d+) past starts\)$/;
const LEVEL = /^(.+?) \((resistance|support|break-even), ([+−-]?[\d.]+%)\)$/;
const LEVEL_WORDS = {resistance: 'the next resistance level', support: 'a support level', 'break-even': 'your buy price'};
const span = n => (Number(n) === 252 ? 'a year' : `${n} sessions`);
/** "99% within 252 sessions (896 of 905 past starts)" -> "reached it within a year in 896 of 905 past cases (99%)". */
export function oddsWords(odds) {
  const m = ODDS.exec(String(odds || ''));
  return m ? `reached it within ${span(m[2])} in ${m[3]} of ${m[4]} past cases (${m[1]}%)` : odds || '—';
}
/** "1,108.00 (resistance, +1.7%)" -> "1,108.00, +1.7% (the next resistance level)". */
export function levelWords(text) {
  const m = LEVEL.exec(String(text || ''));
  return m ? `${m[1]}, ${m[3]} (${LEVEL_WORDS[m[2]]})` : text || '—';
}
/** "1,048.58 (3.8% under)" -> "1,048.58 (3.8% below the price)". */
export const stopWords = text => String(text || '—').replace(/\(([\d.]+%) under\)$/, '($1 below the price)');
/** A holding with no review: its reason as "Not reviewed: ...". */
const notReviewed = h => `Not reviewed: ${(h.reasons || [])[0] || 'no reason given'}`;

/** One holding's card. */
export function reviewCard(h, {account, at}) {
  const id = `review-${account}-${h.symbol}`;
  if (h.state !== 'OK') {
    return {id, title: `${h.symbol} · review`, state: 'na', reason: notReviewed(h)};
  }
  const s = h.short || {};
  const href = reviewChartHref(h, at);
  return {id, title: `${h.symbol} · review`,
    chip: <Chip tone={TONE[h.action] || 'info'} data-testid="review-action">{h.action_text}</Chip>,
    body: <div data-testid="holding-review" data-symbol={h.symbol} data-action={h.action}>
      <FactRows rows={[
        {key: 'stop', label: 'Stop', value: stopWords(s.stop)},
        {key: 'target', label: 'Target', value: levelWords(s.target)},
        ...(s.more_targets ? [{key: 'more', label: 'Then', value: s.more_targets}] : []),
        {key: 'horizon', label: 'Time to the target', value: s.horizon || '—'},
        {key: 'odds', label: 'In the past', value: oddsWords(s.odds), hint: h.horizon?.basis || h.horizon?.text},
        {key: 'sector', label: 'Sector', value: h.sector || 'Sector not known'},
      ]} label={`${h.symbol} review`} />
      <p className="ui-state"><Why h={h} />{href ? <> · <a href={href} data-testid="review-chart">Chart with levels</a></> : null}
        {' '}<Chip tone="info">RESEARCH</Chip></p>
    </div>};
}

/** The "After you exit" card: up to three researched ideas with a measured edge, or why there are none. */
export function afterExitCard(after) {
  const ideas = Array.isArray(after?.ideas) ? after.ideas : [];
  return {id: 'after-exit', title: 'After you exit',
    chip: <Chip tone="info">RESEARCH</Chip>,
    body: <div data-testid="after-exit">
      {ideas.length ? <ul className="ui-state">{ideas.map(i => <li key={i.symbol} data-testid="after-exit-idea">
        <b>{i.symbol}</b> · {i.setup} · entry {i.entry_low}–{i.entry_high} · stop {i.stop} · target {i.target} · {i.horizon_text}
        {' '}<Chip tone="ok">{i.grade}</Chip>
        {(i.record || []).length ? <small style={{display: 'block', color: 'var(--muted)'}}>{i.record.join(' · ')}</small> : null}
      </li>)}</ul>
        : <EmptyState title="No researched idea with a measured edge" reason={after?.reason || 'Tonight’s watchlist has no stock buy setup graded Proven or Small edge.'} />}
      <p className="ui-state">{REVIEW_LABEL}</p>
    </div>};
}

// UI spec HO1 (16 Nov: 14 "<stock> · review · Account B (main)" cards and two empty ones made a long wall): ONE "Holding
// review" table card (Stock · Verdict · Stop · Target · Odds), riskiest first; a row opens the drawer with that holding's
// full review card. HO4: the head line in plain words, "Settings not tested yet · built Fri 13 Nov close".
// The chip is lib/data-freshness.js valueFreshness (X5): "From Fri 13 Nov" when the build is older than the last session.
export const REVIEW_COLUMNS = Object.freeze(['Stock', 'Verdict', 'Stop', 'Target', 'Reached the target before']);

/** The head line: when it was built, that its rules are not back-tested yet, and the research label. */
export function reviewHeadLine(review) {
  const day = istDateWeekday(review?.computed_at || (review?.session ? `${review.session}T12:00:00+05:30` : '')) || review?.session || 'an unknown day';
  return `Built from the ${day} close; its rules are not back-tested yet. ${REVIEW_LABEL}`;
}

/** The table rows of one account's holdings, exit first (a holding not reviewed says why in its verdict). */
export function reviewRows(holdings) {
  return [...(holdings || [])].sort((x, y) => (ORDER[x.action] ?? 3) - (ORDER[y.action] ?? 3)).map(h => {
    const s = h.short || {};
    const ok = h.state === 'OK';
    return {key: h.symbol, symbol: h.symbol, ok, action: h.action, tone: ok ? TONE[h.action] || 'info' : 'mute',
      verdict: ok ? h.action_text : notReviewed(h), stop: ok ? stopWords(s.stop) : '—',
      target: ok ? levelWords(s.target) : '—', odds: ok ? oddsWords(s.odds) : '—', h};
  });
}

// The one table (components/ui DataTable, stacked on a phone); a stock opens its full review in the drawer
function ReviewTable({rows, account, at}) {
  const drawer = useDrawer();
  const open = r => { const card = reviewCard(r.h, {account, at}); drawer.open({id: card.id, title: card.title, state: card.chip,
    body: card.body || <p className="ui-state">{card.reason}</p>}); };
  const columns = [
    {key: 'stock', header: REVIEW_COLUMNS[0], render: r => <button type="button" className={styles.link} aria-haspopup="dialog" data-testid="review-row"
      data-symbol={r.symbol} data-action={r.action || 'NONE'} onClick={() => open(r)}>{r.symbol}</button>},
    {key: 'verdict', header: REVIEW_COLUMNS[1], render: r => <Chip tone={r.tone}>{r.verdict}</Chip>},
    {key: 'stop', header: REVIEW_COLUMNS[2]}, {key: 'target', header: REVIEW_COLUMNS[3]}, {key: 'odds', header: REVIEW_COLUMNS[4]},
  ];
  return <div data-testid="review-table"><DataTable columns={columns} rows={rows} rowKey={r => r.key} label="Holding review" /></div>;
}

/** Every card of the review: ONE table card (per account a section, book first, as served), then After you exit. A
 *  review not computed yet is one waiting card. */
export function holdingReviewCards(review, {session = null, lastSession = null, only = null} = {}) {
  if (!review) return [];
  if (review.state !== 'OK') {
    return [{id: 'review-waiting', title: 'Holding review', state: 'na', reason: review.reason || 'not available'}];
  }
  const at = review.computed_at;
  // T-3911: the viewer's A or B choice (`only`: that account's id) shows that account's review alone
  const accounts = [...(review.accounts || [])].filter(a => !Array.isArray(only) || only.includes(a.account)).sort((a, b) => (a.role === 'book' ? 0 : 1) - (b.role === 'book' ? 0 : 1));
  const shown = accounts.filter(a => a.state === 'OK');
  const exits = shown.flatMap(a => a.holdings || []).filter(h => h.action === 'EXIT').length;
  const fresh = valueFreshness({session, value: review.computed_at || review.session, asOf: review.computed_at, lastSession});
  const table = {id: 'review-head', title: 'Holding review', w: 2, urgency: exits ? 'watch' : 'info',
    chip: <><Chip tone="info">Research</Chip>{fresh.state === 'old' ? <> <Chip tone="act">{fresh.chip}</Chip></> : null}</>,
    count: shown.reduce((n, a) => n + (a.holdings || []).length, 0) || null,
    body: <div data-testid="review-head"><p className="ui-state">{reviewHeadLine(review)}</p>
      {accounts.filter(a => a.state !== 'OK').map(a => <p key={a.account} className="ui-state" data-tone="act">{a.label}: {a.reason}</p>)}
      {shown.map(a => <section key={a.account} data-account={a.account}>
        {shown.length > 1 ? <h4 className="ui-state">{a.label}</h4> : null}
        <ReviewTable rows={reviewRows(a.holdings)} account={a.account} at={at} />
      </section>)}
    </div>};
  return [table, afterExitCard(review.after_exit)];
}
