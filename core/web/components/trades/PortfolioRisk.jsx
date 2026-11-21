'use client';
// T-3528 (owner 14 Nov 2026, multi-leg strategies Phase 3): the "Portfolio risk" card on Trades > Today. Every figure is
// the trades service's (core/trades/portfolio_risk.py, GET /api/trades/personal/portfolio-risk): the lines act now,
// watch, info in that order, then the net Greeks, T-3517's stress report (the book's change on each index move with the
// IV shifts, the legs behind the worst case, the funds needed after it) and the margin per account. Unknown is said as unknown, never 0.
// Presentation only: information, never a gate; no order control (nothing here places, changes or blocks anything).
// T-3800 (owner 17 Nov 2026: loose "unknown" lines, the same two figures on 18 event rows, a scenario column): the
// card reads as blocks. One sensitivity table (underlying x 1 % move / one session / IV +1 pt), one scenario matrix
// (index move x IV shift), the scheduled events per underlying with the modelled gap stated once and the events as a
// dated list (next first, the rest folded), the margin as labelled figures; each block says once, beside it, why a
// figure is unknown and which input is missing (plainWhy). Every figure is still the service's.
// T-3811 (owner live pass 17 Nov 2026: 'unknown' 36 times, the card about BANKNIFTY legs the Open list of account B did
// not show): the read is the selected account's (A / B / Both, ?account=) and says whose legs it covers; an underlying
// with no figure is ONE line with its reason (never a row of 'unknown' cells), a scenario table with no figure is one
// line; the two Watch lines about unmodelled legs are one; each protection says which leg protects which, in words;
// the margin rows carry the account's name. A known figure is never hidden; an unknown is never shown as 0.
import Loading from '@/components/ui/Loading';
import {DataTable, Chip, FactRows} from '@/components/ui';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {trackerBaseUrl} from '@/lib/backend-transport';
import {sessionPeriod} from '@/lib/poll-cadence';
import {exactMoney, fixed, kpiMoney, signedNumber} from '@/lib/ui-core/money.js';
import {istDateWeekday} from '@/lib/ist-format';
import {amount, contractWords, shortContract} from './trades-words';
import {useAccountChoice, withAccount} from '@/lib/account-choice';
import styles from './Trades.module.css';
import {LAYOUT} from '@/lib/ui-layout.js';

export const PORTFOLIO_RISK_PATH = '/api/trades/personal/portfolio-risk';
const TONE = {act: 'act', watch: 'watch', info: 'info'};
const WORD = {act: 'Act now', watch: 'Watch', info: 'Info'};
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const rounded = v => (isNum(v) ? kpiMoney(v, {sign: true}) : 'unknown');
const pts = v => (v === 0 ? 'unchanged' : signedNumber(v, Number.isInteger(v) ? 0 : 1, ' pts'));

// ── why a figure is unknown, in plain words, naming the missing input ─────────────────────────────────────────────────
// The service's reasons (core/trades/portfolio_risk.py spot_of, shared/contracts/strategy_math.py solve_iv,
// core/trades/kite_calcs.py) said so a trader knows what is missing: a live price of the underlying, a fresh option price
// (its implied volatility). Any other reason passes through unchanged.
const FRESH = 'a fresh quote comes in session with Kite logged in';
const LEG_REASON = /^(.+?): (price|no price|no implied|no quote)/;
export function plainWhy(reason) {
  const r = String(reason || '').trim();
  const lead = LEG_REASON.exec(r);
  const [who, what] = lead ? [`${shortContract(lead[1])}: `, r.slice(lead[1].length + 2)] : ['', r];
  let m;
  if ((m = /^price ([\d.]+) is under the no-arbitrage floor ([\d.]+)$/.exec(what))) {
    return `${who}its last price ${m[1]} is below what it is worth exercised now (${fixed(Number(m[2]), 2)}), so the price is out of date and no implied volatility can be read; ${FRESH}`;
  }
  if (/^no price of the underlying is held$/.test(what) || /^no underlying price$/.test(what)) {
    return `${who}no price of the underlying is held (no live quote, share or future price); ${FRESH}`;
  }
  if ((m = /^no implied volatility for (.+)$/.exec(what))) {
    return `${who}no implied volatility for ${shortContract(m[1])}: its option price is out of date or missing; ${FRESH}`;
  }
  return r;
}

// ── the ranked lines ─────────────────────────────────────────────────────────────────────────────────────────────────
const eventName = s => String(s?.label || s?.title || s?.kind || s?.line || 'event').split(' (')[0].split(':')[0].trim() || 'event';
const REASON_LINE = /^(Greeks incomplete|Stress unknown): (.+)$/;
export const NOT_MODELLED_LINE = 'Some legs could not be modelled (why: beside the figures)';
const PROTECTION_LINE = /^Protection on (\S+) saves /;
/** "Your NIFTY Jan 25000 Put protects your NIFTY Jan future: in the worst modelled move the pair loses ₹42,570 instead
 *  of ₹83,219 (₹40,649 less). It cost ₹31,434 and is worth ₹22,792 now." (the service's hedge figures, in words) */
export function protectionWords(h) {
  const m = /^(long|short) (.+?) protected by (.+)$/.exec(String(h?.what || ''));
  const [base, cover] = m ? [contractWords(m[2]), contractWords(m[3])] : ['position', 'protection'];
  const worst = isNum(h?.worst_with) && isNum(h?.worst_without)
    ? `in the worst modelled move the pair loses ${kpiMoney(Math.abs(h.worst_with))} instead of ${kpiMoney(Math.abs(h.worst_without))}${isNum(h.saves) ? ` (${kpiMoney(Math.abs(h.saves))} less)` : ''}`
    : isNum(h?.saves) ? `it lowers the worst modelled loss by ${kpiMoney(Math.abs(h.saves))}` : 'its effect is not modelled';
  const cost = isNum(h?.premium_paid) ? ` It cost ${kpiMoney(Math.abs(h.premium_paid))}${isNum(h.protection_now) ? ` and is worth ${kpiMoney(Math.abs(h.protection_now))} now` : ''}.` : '';
  return `Your ${cover} protects your ${base}: ${worst}.${cost}`;
}
/** The served lines with the scheduled events (shown per underlying below) left out, the two lines about legs that
 *  could not be modelled said once (their plain reasons sit beside the block they affect), and each protection in words. */
export function faceLines(lines, replaced = new Set(), hedges = [], covered = []) {
  const face = [], reasons = [];
  for (const l of Array.isArray(lines) ? lines : []) {
    if (replaced.has(l.text) || covered.some(re => re.test(String(l.text || '')))) continue;
    const text = String(l.text || '');
    const m = REASON_LINE.exec(text);
    const p = PROTECTION_LINE.exec(text);
    const hedge = p ? (Array.isArray(hedges) ? hedges : []).find(h => h?.underlying === p[1] && isNum(h.saves) && h.saves > 0) : null;
    if (m) {
      reasons.push(text);
      if (!face.some(f => f.text === NOT_MODELLED_LINE)) face.push({...l, text: NOT_MODELLED_LINE});
    } else face.push(hedge ? {...l, text: protectionWords(hedge)} : l);
  }
  return {face, reasons};
}

/** T-3800 ("no repeated rows"): the served lines a block below already states (the margin figures, the legs behind the
 *  worst case, and for a book of ONE underlying its single table row and its 100 % share), so a figure is said once. */
export function coveredLines({margins = [], after = null, losing = [], unders = []} = {}) {
  const covered = [];
  if (losing.length) covered.push(/^Worst case driven most by /);
  if (margins.length || after) covered.push(/^Margin now .*after the worst move/);
  if (unders.length === 1) covered.push(/^One session of time: .*a 1 % move together/, /^Largest exposure: /);
  return covered;
}

// ── scheduled events, per underlying ─────────────────────────────────────────────────────────────────────────────────
/** Each underlying's scheduled events before its expiry: {underlying, expiry, gap, gapBasis, down, up, same, notModelled,
 *  events: [{key, date, event, down, up}]} (next event first), and the served lines they replace. `same` is true when
 *  every event carries the same modelled figures, so they are said once for the group. */
export function eventGroups(events) {
  const groups = [], replaced = new Set();
  for (const ev of Array.isArray(events) ? events : []) {
    if (ev?.state !== 'ok' || !(ev.scheduled || []).length) continue;
    const list = [...ev.scheduled].sort((a, b) => String(a.date || '').localeCompare(String(b.date || '')));
    for (const s of list) replaced.add(`${ev.underlying}: ${s.line}`);
    const rows = list.map(s => {
      const sc = s.scenario || {};
      return {key: `${ev.underlying}-${s.key || s.line}`, date: istDateWeekday(s.date) || '—', event: eventName(s),
        down: sc.unavailable ? null : rounded(sc.down), up: sc.unavailable ? null : rounded(sc.up), unavailable: sc.unavailable || null,
        gap: isNum(s.gap_pct) ? s.gap_pct : null, gapBasis: s.gap_basis || null};
    });
    const sig = r => `${r.gap}|${r.down}|${r.up}|${r.unavailable}`;
    const same = rows.every(r => sig(r) === sig(rows[0]));
    groups.push({underlying: ev.underlying, expiry: istDateWeekday(ev.expiry) || null, gap: rows[0].gap, gapBasis: rows[0].gapBasis,
      down: rows[0].down, up: rows[0].up, same, notModelled: same && rows[0].unavailable ? plainWhy(rows[0].unavailable) : null, events: rows});
  }
  return {groups, replaced};
}

const eventWords = (r, withFigures) => `${r.date} · ${r.event}${withFigures ? (r.unavailable ? ` · not modelled (${plainWhy(r.unavailable)})`
  : ` · ${r.down} if down, ${r.up} if up${r.gap !== null ? ` (${r.gap} % gap)` : ''}`) : ''}`;

function EventGroup({g}) {
  const [next, ...rest] = g.events;
  const n = g.events.length;
  return <div data-testid="portfolio-risk-event-group" data-underlying={g.underlying}>
    <p className={styles.name}>{g.underlying} · {n} event{n === 1 ? '' : 's'}{g.expiry ? ` before the ${g.expiry} expiry` : ' before expiry'}</p>
    {g.same ? <p className={styles.facts} data-testid="portfolio-risk-event-gap">
      {g.notModelled ? <span>Not modelled: {g.notModelled}</span>
        : <span>{g.gap !== null ? `A ${g.gap} % gap` : 'A gap'}{g.gapBasis ? ` (${g.gapBasis})` : ''} on this book: <b className={styles.num}>{g.down}</b> if down,
          {' '}<b className={styles.num}>{g.up}</b> if up</span>}</p> : null}
    <p className={styles.dim}>Next: {eventWords(next, !g.same)}</p>
    {rest.length ? <details data-testid="portfolio-risk-event-more"><summary className={styles.dim}>{rest.length} more event{rest.length === 1 ? '' : 's'}</summary>
      <ul className={styles.list}>{rest.map(r => <li key={r.key} className={styles.dim}>{eventWords(r, !g.same)}</li>)}</ul></details> : null}
  </div>;
}

function EventBlock({groups}) {
  if (!groups.length) return null;
  return <div data-testid="portfolio-risk-events">
    <p className={styles.dim}>Market-wide dates before expiry (US and India releases, the RBI), not news of any one company: the modelled gap on your open legs</p>
    {groups.map(g => <EventGroup key={g.underlying} g={g} />)}
  </div>;
}

// ── sensitivity: underlyings x 1 % move / one session / IV +1 pt ────────────────────────────────────────────────────
const SENSITIVITY = [
  {key: 'underlying', header: 'Underlying', render: u => <b>{u.underlying}</b>},
  {key: 'move', header: '1 % move', align: 'end', render: u => <span className={styles.num}>{rounded(u.delta_rupees_1pct)}</span>},
  {key: 'theta', header: 'One session of time', align: 'end', render: u => <span className={styles.num}>{rounded(u.theta_session)}</span>},
  {key: 'vega', header: 'IV +1 pt', align: 'end', render: u => <span className={styles.num}>{rounded(u.vega)}</span>},
];
const unknownIn = u => [u.delta_rupees_1pct, u.theta_session, u.vega].some(v => !isNum(v));
const noneKnown = u => [u.delta_rupees_1pct, u.theta_session, u.vega].every(v => !isNum(v));
/** Why an underlying's figures are unknown: its incomplete legs in plain words, else its stress reason. */
export function underlyingWhy(u) {
  const legs = (u.incomplete || []).map(plainWhy);
  return legs.length ? legs.join('; ') : plainWhy(u.stress_reason || u.spot_source || 'not computed by the service');
}
function WhyList({items, testId, word = 'unknown'}) {
  if (!items.length) return null;
  return <ul className={styles.list} data-testid={testId} aria-label="Why unknown">{items.map(([who, why]) => (
    <li key={who} className={styles.dim}><span><b>{who}</b> {word}: {why}</span></li>))}</ul>;
}
function SensitivityTable({unders}) {
  return <DataTable columns={SENSITIVITY} rows={unders} rowKey={u => u.underlying} label="If a price, time or volatility changes, per underlying" />;
}
const FACE_ROWS = LAYOUT.lists.groupRows;
function SensitivityBlock({unders}) {
  // T-3811: an underlying with no figure at all is one line with its reason, not a row of three 'unknown' cells
  const shown = unders.filter(u => !noneKnown(u));
  const why = unders.filter(unknownIn).map(u => [u.underlying, underlyingWhy(u)]);
  return <div data-testid="portfolio-risk-sensitivity">
    <p className={styles.dim}>Your open legs if the price moves 1 %, one session passes or the IV rises 1 point (modelled)</p>
    {shown.length ? <SensitivityTable unders={shown.slice(0, FACE_ROWS)} /> : null}
    {/* owner 16 Nov 2026 (cards grew long): the first underlyings on the face, the rest under Show all N */}
    {shown.length > FACE_ROWS ? <details data-testid="portfolio-risk-show-all"><summary className={styles.dim}>Show all {shown.length} underlyings</summary>
      <SensitivityTable unders={shown.slice(FACE_ROWS)} /></details> : null}
    <WhyList items={why} testId="portfolio-risk-sensitivity-why" word="not modelled" />
  </div>;
}

// ── scenario matrix: index move x IV shift ──────────────────────────────────────────────────────────────────────────
/** The moves as matrix rows {key, move, cells: {shift: change}} and the IV shifts as columns (unchanged in the middle). */
export function scenarioMatrix(moves) {
  const list = Array.isArray(moves) ? moves : [];
  const shifts = [...new Set([0, ...list.flatMap(r => (r.iv || []).map(v => v.iv_shift_points))])].filter(isNum).sort((a, b) => a - b);
  const rows = list.map(r => ({key: String(r.move_pct), move: r.move_pct,
    cells: Object.fromEntries([[0, r.change], ...(r.iv || []).map(v => [v.iv_shift_points, v.change])])}));
  return {shifts, rows, basis: list[0]?.basis || ''};
}
function ScenarioBlock({moves, stress, drivers}) {
  const {shifts, rows, basis} = scenarioMatrix(moves);
  if (!rows.length) return null;
  const columns = [{key: 'move', header: 'Index move', render: r => <b>Index {signedNumber(r.move, Number.isInteger(r.move) ? 0 : 1, ' %')}</b>},
    ...shifts.map(s => ({key: `iv${s}`, header: `IV ${pts(s)}`, align: 'end', render: r => <span className={styles.num}>{rounded(r.cells[s])}</span>}))];
  const anyUnknown = rows.some(r => shifts.some(s => !isNum(r.cells[s])));
  // T-3811: a matrix with no figure is one line, never a grid of 'unknown'; a row with no figure folds into one line
  const known = rows.filter(r => shifts.some(s => isNum(r.cells[s])));
  const folded = rows.filter(r => !known.includes(r));
  const per = Array.isArray(stress?.per_underlying) ? stress.per_underlying : [];
  const why = anyUnknown ? per.filter(p => !isNum(p.change) && p.reason).map(p => [p.underlying, plainWhy(p.reason)]) : [];
  // the one underlying's worst case is the headline Watch line already (T-3800: said once)
  const withFigure = per.filter(p => isNum(p.change));
  const alone = withFigure.length === 1 && withFigure[0].change === stress?.worst?.change ? [] : withFigure;
  const moveWord = m => signedNumber(m, Number.isInteger(m) ? 0 : 1, ' %');
  return <div data-testid="portfolio-risk-moves">
    <p className={styles.dim}>All open positions together if the index moves{basis ? ` (${basis})` : ''} and the IV shifts (modelled)</p>
    {known.length ? <DataTable columns={columns} rows={known} rowKey={r => r.key} label="If the index moves, all open positions together" /> : null}
    {known.length && folded.length ? <p className={styles.dim} data-testid="portfolio-risk-moves-folded">Index {folded.map(r => moveWord(r.move)).join(', ')}: not modelled</p> : null}
    {anyUnknown && (stress?.reason || !known.length) ? <p className={styles.dim} data-testid="portfolio-risk-moves-why">{known.length ? 'Together unknown' : 'Together: not modelled'}: {plainWhy(stress?.reason || 'not every underlying could be modelled')}</p> : null}
    <WhyList items={why} testId="portfolio-risk-moves-why-list" />
    {alone.length ? <p className={styles.dim} data-testid="portfolio-risk-alone">Worst case of each underlying alone: {alone.map(p => `${p.underlying} ${rounded(p.change)}`
      + (isNum(p.move_pct) ? ` (index ${signedNumber(p.move_pct, Number.isInteger(p.move_pct) ? 0 : 1, ' %')}${isNum(p.iv_shift_points) ? `, IV ${pts(p.iv_shift_points)}` : ''})` : '')).join('; ')}</p> : null}
    {drivers.length ? <p className={styles.dim} data-testid="portfolio-risk-drivers">Worst case comes from: {drivers.map(d => `${d.name} ${amount(d.change)}`).join('; ')}</p> : null}
  </div>;
}

// ── margin: labelled figures ─────────────────────────────────────────────────────────────────────────────────────────
function MarginBlock({margins, after}) {
  if (!margins.length && !after) return null;
  const rows = [], why = [];
  for (const [acc, m] of margins) {
    const label = `Margin now${margins.length > 1 ? ` · ${m.account?.label || acc}` : ''}`;   // T-3811: the account's name
    rows.push({key: `margin-${acc}`, label, value: m.state === 'ok' ? exactMoney(m.margin) : 'unknown', tone: m.state === 'ok' ? 'calm' : 'mute'});
    if (m.state !== 'ok') why.push([label, plainWhy(m.reason || m.word || 'not read')]);
  }
  if (after) {
    const label = 'Funds needed after the worst move';
    const known = isNum(after.funds_needed);
    rows.push({key: 'margin-after', label, value: known ? `about ${exactMoney(after.funds_needed)}` : 'unknown', tone: known ? 'calm' : 'mute',
      hint: 'margin now plus its loss'});
    if (!known) why.push([label, plainWhy(after.now_reason || 'margin now not read')]);
  }
  return <div data-testid="portfolio-risk-margin">
    <FactRows rows={rows} label="Margin" />
    <WhyList items={why} testId="portfolio-risk-margin-why" />
    {after?.after_reason ? <p className={styles.dim} data-testid="portfolio-risk-margin-after">The new margin after the move: unknown ({after.after_reason})</p> : null}
  </div>;
}

/** T-3811: whose open legs the read covers, said once at the top: "Account B (main) · 2 open legs" (the service's names). */
export function scopeWords(accounts, unders = []) {
  const legs = unders.reduce((n, u) => n + (Array.isArray(u.legs) ? u.legs.length : 0), 0);
  const count = legs ? ` · ${legs} open leg${legs === 1 ? '' : 's'}` : '';
  if (!Array.isArray(accounts) || !accounts.length) return legs ? `Every Kite account${count}` : '';
  return `${accounts.map(a => a?.label || a?.id).join(' and ')}${count}`;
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
  if (!unders.length) return <p className="ui-state" data-testid="portfolio-risk-empty">No open position: no portfolio risk to show.</p>;
  const events = eventGroups(data.events);
  const {face} = faceLines(lines, events.replaced, data.hedges, coveredLines({margins, after: data.margin_after, losing, unders}));
  const scope = scopeWords(data.accounts, unders);
  return <div data-testid="portfolio-risk">
    {scope ? <p className={styles.dim} data-testid="portfolio-risk-scope">{scope}</p> : null}
    {face.length ? <ul className={styles.list} aria-label="Portfolio risk, most urgent first">{face.map((l, i) => (
      <li key={`${l.rank}-${i}`} data-rank={l.rank}><Chip tone={TONE[l.rank] || 'mute'}>{WORD[l.rank] || l.rank}</Chip>
        <span>{l.text}</span></li>))}</ul> : null}
    <SensitivityBlock unders={unders} />
    <ScenarioBlock moves={moves} stress={data.stress} drivers={losing} />
    <EventBlock groups={events.groups} />
    <MarginBlock margins={margins} after={data.margin_after || null} />
    <p className={styles.dim}><small>{data.label} {data.measures?.stress}</small></p>
  </div>;
}

/** The one portfolio-risk read of the viewer's account choice (every minute in session, rarely off-market); Trades ›
 *  Strategies' strip shares it. T-3811: ?account= (A, B or Both), the same choice as the Open list. */
export function usePortfolioRisk() {
  const [account] = useAccountChoice();
  return useQuery({queryKey: ['trades', 'portfolio-risk', account], retry: false, refetchOnWindowFocus: false,
    refetchInterval: () => sessionPeriod(60_000), queryFn: () => getJson(`${trackerBaseUrl()}${withAccount(PORTFOLIO_RISK_PATH, account)}`)});
}

/** The card. */
export default function PortfolioRisk() {
  const q = usePortfolioRisk();
  return <PortfolioRiskBody data={q.data ?? null} error={q.error ? q.error.message || 'no answer' : ''} />;
}
