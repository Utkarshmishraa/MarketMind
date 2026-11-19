'use client';
// T-3527 (owner 14 Nov 2026, multi-leg strategies Phase 2): one strategy as a card of the Trades > Strategies view: its
// legs (BUY / SELL, CE / PE / FUT / EQ, strike, expiry, quantity), net debit or credit, max profit, max loss (Unlimited in
// words), breakevens, the combined P&L, the Greeks, Kite's margin calculation (never the max loss), the payoff chart and
// the stress table, with labels on modelled, stale and market-closed inputs. Unknown is shown as unknown with its
// reason. The owner may confirm a suggested grouping or dissolve a strategy: those change only how MarketMind groups
// your legs. There is no order control here: nothing on this card places, modifies or cancels an order.
import {DataTable, Chip} from '@/components/ui';
import styles from './Strategies.module.css';
import PayoffChart from './PayoffChart';
import {RecoveryBody} from './RecoveryCard';   // owner 15 Nov 2026: chance to recover by expiry
import {breakevenWords, chargesWords, closedGreeksWords, greekRows, inputLabels, legFacts, legName, marginWords, netWords, movePct, pnlWords, points, moneyOrWord, stressTable,
  whyUnknown} from './strategy-words';
import {LAYOUT} from '@/lib/ui-layout.js';
import {useFold} from '@/components/ui/use-viewer-prefs';

const STRUCTURE = {LONG_CALL: 'long call', SHORT_CALL: 'short call', LONG_PUT: 'long put', SHORT_PUT: 'short put',
  LONG_FUTURE: 'long future', SHORT_FUTURE: 'short future', LONG_EQUITY: 'shares held', SHORT_EQUITY: 'shares sold'};

/** "long call + short call" from the service's structure ("LONG_CALL + SHORT_CALL"). */
export function structureWords(structure) {
  return String(structure || '').split(' + ').filter(Boolean).map(s => STRUCTURE[s] || s.toLowerCase().replace(/_/g, ' ')).join(' + ');
}

function Fact({label, value, note, testid, title}) {
  return <><dt>{label}</dt><dd data-testid={testid} title={title}><span className={styles.num}>{value}</span>{note ? <small>{note}</small> : null}</dd></>;
}

const UNPROTECTED_LONG = /\bLONG_(FUTURE|EQUITY)\b/;
/** The max loss's note. T-3811 (live 17 Nov: "Max loss ₹16,46,060.00 at expiry" on a long future): a long future or
 *  shares with no put under them lose that only if the price went to zero, said so; the stress is the realistic read. */
export function maxLossNote(strategy, payoff, exact, math) {
  if (payoff.max_loss === 'UNLIMITED') return 'the loss keeps growing as the price rises';
  if (!exact) return whyUnknown(payoff, math);
  const s = String(strategy?.structure || '');
  return UNPROTECTED_LONG.test(s) && !/\bLONG_PUT\b/.test(s) ? 'only if the price fell to zero; see the stress for real moves' : 'at expiry';
}

// UI spec TS6 (16 Nov: every legs table scrolled sideways on a phone): the one table (components/ui DataTable), whose
// rows stack as label and value on a phone, so the legs never scroll sideways.
export const LEG_COLUMNS = Object.freeze(['Side', 'Kind', 'Strike', 'Expiry', 'Qty']);
const LEG_TABLE = [{key: 'side', header: 'Side', render: f => <span title={f.symbol}>{f.side}</span>}, {key: 'kind', header: 'Kind'},
  {key: 'strike', header: 'Strike', align: 'end'}, {key: 'expiry', header: 'Expiry'}, {key: 'qty', header: 'Qty', align: 'end'}];
// owner 16 Nov 2026 (cards grew long): the first legs on the face, the rest under Show all N
const LEGS_FACE = LAYOUT.lists.groupRows;
function Legs({legs}) {
  const rows = legs.map(leg => ({...legFacts(leg), key: leg.leg_key}));
  return <div data-testid="strategy-legs"><DataTable columns={LEG_TABLE} rows={rows.slice(0, LEGS_FACE)} rowKey={f => f.key} label="Legs" />
    {rows.length > LEGS_FACE ? <details data-testid="strategy-legs-all"><summary className={styles.dim}>Show all {rows.length} legs</summary>
      <DataTable columns={LEG_TABLE} rows={rows.slice(LEGS_FACE)} rowKey={f => f.key} label="More legs" /></details> : null}</div>;
}

function Stress({stress, math}) {
  const table = stressTable(stress);
  if (!table) return <p className={styles.dim} data-testid="stress-unknown">Stress: unknown ({whyUnknown(stress, math)}).</p>;
  return <details data-testid="strategy-stress"><summary className={styles.dim}>Stress: change of the modelled value for moves of the underlying</summary>
    <div className={styles.scroll}><table className={styles.table}>
      <thead><tr><th scope="col">Underlying</th>{table.shifts.map(s => <th key={s} scope="col" className={styles.num}>{points(s)}</th>)}</tr></thead>
      <tbody>{table.rows.map(r => <tr key={r.move}><td>{r.move === 0 ? 'as now' : movePct(r.move)}</td>
        {r.cells.map((c, i) => <td key={i} className={styles.num}>{moneyOrWord(c, {sign: true})}</td>)}</tr>)}</tbody></table></div>
    {stress.decay ? <p className={styles.dim}>One session of time decay at today&apos;s price: {moneyOrWord(stress.decay.change, {sign: true})}.</p> : null}
    {(stress.gaps || []).length ? <p className={styles.dim}>Overnight gap: {stress.gaps.map(g => `${movePct(g.gap_pct)} ${moneyOrWord(g.change, {sign: true})}`).join(' · ')}.</p> : null}
    <p className={styles.dim}>Modelled (Black-Scholes at each leg&apos;s implied volatility); a model, not a forecast.</p>
  </details>;
}

/** The card's body. `kind` = confirmed | single | suggestion. `onConfirm` / `onDissolve` are given only to the owner. */
// T-3549 Part 4: what lies ahead (the trades service's forward view: sessions to expiry, the delivery window, holidays,
// official scheduled events up to the last expiry) in its own words, and what it does not check. Information only.
export function Ahead({forward}) {
  if (!forward || typeof forward !== 'object') return null;
  const lines = Array.isArray(forward.lines) ? forward.lines : [];
  return <div data-testid="strategy-ahead">
    <p className={styles.head}>Ahead</p>
    {forward.error ? <p className={styles.dim}>{forward.error}.</p> : null}
    {lines.length ? <ul className={styles.dim}>{lines.map((l, i) => <li key={i}>{l}</li>)}</ul> : null}
    {forward.not_covered ? <p className={styles.dim}>{forward.not_covered}.</p> : null}
  </div>;
}

// T-3611 step 6: the events around this strategy (the trades service's event risk: scheduled events to the nearest
// expiry with a modelled gap, past same-type moves, linked news since entry, what the market already moved), in the
// service's own words. Information only: never a block, never a reason to hold or exit.
export function EventRisk({risk}) {
  if (!risk || typeof risk !== 'object') return null;
  const lines = Array.isArray(risk.lines) ? risk.lines : [];
  const unread = Array.isArray(risk.unread) ? risk.unread : [];
  return <div data-testid="strategy-event-risk">
    <p className={styles.head}>Events</p>
    {risk.state !== 'ok' ? <p className={styles.dim}>Event check unavailable: {risk.reason || 'not read'}.</p> : null}
    {lines.length ? <ul className={styles.dim}>{lines.map((l, i) => <li key={i}>{l}</li>)}</ul> : null}
    {risk.state === 'ok' && unread.length ? <p className={styles.dim}>Not read: {unread.join('; ')}.</p> : null}
    {risk.note ? <p className={styles.dim}>{risk.note}</p> : null}
  </div>;
}

/** Owner 17 Nov 2026 10:30 ("option to close hedge pair as its blocking others view"): a hedged pair (a suggested
 *  grouping or a confirmed protective hedge) closes to one line, its legs in a few words and its net premium, with its
 *  Group / Ungroup button still on that line; Show shows the card again. Remembered in this browser (useFold). The control
 *  is "Hide" / "Show", a view control only: no button on a trades or strategy card says close, exit, sell, buy or order. */
export const KITE_LINE = 'Changes only how MarketMind groups your legs; nothing is sent to Kite.';
export const isHedgePair = (strategy, kind) => kind === 'suggestion' || strategy?.family === 'PROTECTIVE_HEDGE';
export function StrategyBody(props) {
  const {strategy, kind = 'confirmed'} = props;
  return isHedgePair(strategy, kind) ? <FoldablePair {...props} /> : <StrategyFace {...props} />;
}

function FoldablePair(props) {
  const {strategy, kind = 'confirmed', onConfirm = null, onDissolve = null, busy = false, error = ''} = props;
  const [open, toggle] = useFold('trades-strategies', `pair-${strategy?.suggestion_id || strategy?.strategy_id || strategyTitle(strategy)}`, true);
  const fold = <button type="button" className={styles.button} aria-expanded={open} data-testid="pair-fold" onClick={toggle}
    aria-label={open ? 'Hide this card: view only, your legs are not changed' : 'Show this card again'} title={strategyTitle(strategy)}>{open ? 'Hide' : 'Show'}</button>;
  if (open) return <StrategyFace {...props} fold={fold} />;
  const legs = Array.isArray(strategy?.legs) ? strategy.legs : [];
  return <div className={styles.scope} data-testid="strategy-card" data-kind={kind} data-folded="true">
    <p className={styles.dim} data-testid="pair-line">{legs.length} legs · {netWords(strategy?.math?.payoff || {})}</p>
    <div className={styles.actions}>
      {fold}
      {onConfirm ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-confirm"
        onClick={() => onConfirm(strategy)}>Group these legs as one strategy</button> : null}
      {onDissolve ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-dissolve"
        onClick={() => onDissolve(strategy)}>Ungroup (legs stay as they are)</button> : null}
      <span className={styles.dim}>{KITE_LINE}</span>
    </div>
    {error ? <p className={styles.dim} role="alert" data-testid="strategy-error">{error}</p> : null}
  </div>;
}

function StrategyFace({strategy, kind = 'confirmed', onConfirm = null, onDissolve = null, busy = false, error = '', fold = null}) {
  const math = strategy?.math || {};
  const payoff = math.payoff || {};
  const exact = payoff.state === 'ok';
  const pnl = pnlWords(strategy);
  const margin = marginWords(math.margin);
  const charges = chargesWords(math.charges);
  const labels = inputLabels(math);
  const legs = Array.isArray(strategy?.legs) ? strategy.legs : [];
  const closed = closedGreeksWords(math.mark);
  // UI spec TS3: the structure and the underlying are the card's title (strategyCards); the body says only whose legs
  // these are when they are not your own trade
  return <div className={styles.scope} data-testid="strategy-card" data-kind={kind}>
    {strategy?.source && strategy.source !== 'PERSONAL' ? <p className={styles.dim} data-testid="strategy-source">
      {strategy.source === 'IDEA' ? 'An idea' : 'Paper'}, not your trade</p> : null}
    {labels.length ? <div className={styles.labels} data-testid="strategy-labels">{labels.map(l =>
      <Chip key={l.key} tone={l.tone} data-label={l.key}>{l.words}</Chip>)}</div> : null}
    <Legs legs={legs} />
    {math.state === 'unavailable' ? <p className={styles.dim} data-testid="strategy-unknown">Figures unknown: {math.reason}.</p> : null}
    {/* UI spec TS2 (16 Nov: every card's body scrolled, 974-1452 px in 538): the face is the legs and four numbers; the
        P&L, Greeks, payoff, stress, recovery and events sit in one fold-out (allowed closed) */}
    <dl className={styles.facts} data-testid="strategy-face">
      <Fact label="Net premium" value={netWords(payoff)} testid="strategy-net" />
      <Fact label="Max loss" value={moneyOrWord(payoff.max_loss)} testid="strategy-max-loss" note={maxLossNote(strategy, payoff, exact, math)} />
      <Fact label="Breakeven" value={breakevenWords(payoff)} testid="strategy-breakevens" note={exact ? 'at expiry' : null} />
      {/* T-3811: the same note on every card ("Margin is the capital the broker blocks...") is the figure's tooltip */}
      <Fact label="Margin" value={margin.value} note={margin.note} testid="strategy-margin" title={math.margin?.note || undefined} />
    </dl>
    <details className={styles.more} data-testid="strategy-more"><summary className={styles.dim}>P&amp;L, Greeks, payoff, stress and events</summary>
    <dl className={styles.facts}>
      <Fact label="Max profit" value={moneyOrWord(payoff.max_profit)} testid="strategy-max-profit" note={exact ? 'at expiry' : whyUnknown(payoff, math)} />
      <Fact label="Combined P&L" value={pnl.value} note={pnl.note} testid="strategy-pnl" />
      {math.charges ? <Fact label="Charges" value={charges.value} note={charges.note} testid="strategy-charges" /> : null}
    </dl>
    <p className={styles.head}>Greeks{math.mark?.greeks_label ? ` · ${String(math.mark.greeks_label).toLowerCase()}` : ''}</p>
    <dl className={styles.facts} data-testid="strategy-greeks">
      {greekRows(math.mark).map(g => <Fact key={g.key} label={g.label} value={g.value} />)}
    </dl>
    {math.mark?.state === 'ok' && math.mark.quality === 'MISSING' ? <p className={styles.dim} data-testid="greeks-unknown">
      Greeks unknown: {whyUnknown(math.mark, math)}.</p> : null}
    {closed ? <p className={styles.dim} data-testid="greeks-closed">{closed}</p> : null}
    <p className={styles.head}>Payoff at expiry</p>
    <PayoffChart curve={math.curve} breakevens={exact ? payoff.breakevens : []} spot={closed ? null : math.mark?.underlying?.price ?? null} />
    <Stress stress={math.stress} math={math} />
    {kind !== 'suggestion' ? <RecoveryBody recovery={math.recovery} name={strategy?.underlying} /> : null}
    <EventRisk risk={math.event_risk} />
    </details>
    {onConfirm || onDissolve || fold ? <div className={styles.actions}>
      {fold}
      {onConfirm ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-confirm"
        onClick={() => onConfirm(strategy)}>Group these legs as one strategy</button> : null}
      {onDissolve ? <button type="button" className={styles.button} disabled={busy} data-testid="strategy-dissolve"
        onClick={() => onDissolve(strategy)}>Ungroup (legs stay as they are)</button> : null}
      <span className={styles.dim}>{KITE_LINE}</span>
    </div> : null}
    {error ? <p className={styles.dim} role="alert" data-testid="strategy-error">{error}</p> : null}
  </div>;
}

const KIND_CHIP = {suggestion: ['Suggested', 'watch'], single: ['Single leg', 'mute']};
export const INFO_FOOTER = 'Information only · no orders';

const SIDE_WORD = {BUY: 'long', SELL: 'short'};
/** UI spec TS3 (16 Nov: "Suggested grouping: long future + long p…" cut, then the same words in the body): the title
 *  names the card; whether it is a suggestion or a single leg is the chip. T-3931 (live 17 Nov: four cards all titled
 *  "NIFTY · long call", the strike only inside): the title names each leg's contract, its expiry and strike in the
 *  page's short words: "NIFTY Nov 25150 Call · long", "BANKNIFTY · long Jan future + long Jan 60000 Put". Legs that
 *  name no contract keep the structure's words ("NIFTY · long call + short call"). */
export function strategyTitle(s) {
  const legs = Array.isArray(s?.legs) ? s.legs : [];
  const names = legs.map(legName);
  const sides = legs.map(l => SIDE_WORD[String(l?.transaction_side || '').toUpperCase()]);
  if (!legs.length || names.some(n => !n) || sides.some(w => !w)) return [s?.underlying, structureWords(s?.structure) || 'legs'].filter(Boolean).join(' · ');
  if (legs.length === 1) return `${names[0]} · ${sides[0]}`;
  const root = String(s?.underlying || '');
  const short = n => (root && n.startsWith(`${root} `) ? n.slice(root.length + 1) : n);
  // T-4170 (live 19 Nov: Strategies headed the pair "long Jan future + long Jan 60000 Put" while Open called the same
  // pair "protective put"): a protective pair takes the market's name, the one Open uses (core/trades/hedges.py label)
  const pair = protectiveName(s?.structure);
  if (pair) return [`${root} ${pair}`.trim(), names.map(short).join(' + ')].join(' · ');
  return [root, names.map((n, i) => `${sides[i]} ${short(n)}`).join(' + ')].filter(Boolean).join(' · ');
}

const PROTECTIVE = {'LONG_FUTURE + LONG_PUT': 'protective put', 'LONG_EQUITY + LONG_PUT': 'protective put',
  'SHORT_FUTURE + LONG_CALL': 'protective call', 'SHORT_EQUITY + LONG_CALL': 'protective call'};
/** "protective put" / "protective call" for a base leg held with the bought option that covers it (either leg order),
 *  the name the Open list gives the pair; null for any other structure. */
export function protectiveName(structure) {
  const parts = String(structure || '').split(' + ').filter(Boolean);
  return parts.length === 2 ? PROTECTIVE[parts.join(' + ')] || PROTECTIVE[[...parts].reverse().join(' + ')] || null : null;
}

/** UI spec TS4: the lines of every card's "Ahead" (the forward view) once, in their first order, for one page card. */
export function aheadLines(workbench) {
  const all = [...(workbench?.suggestions || []), ...(workbench?.strategies || []), ...(workbench?.single_legs || [])];
  const seen = new Set(), lines = [];
  let notCovered = null, error = null;
  for (const s of all) {
    const f = s?.forward;
    if (!f || typeof f !== 'object') continue;
    for (const l of Array.isArray(f.lines) ? f.lines : []) if (!seen.has(l)) { seen.add(l); lines.push(l); }
    notCovered = notCovered || f.not_covered || null;
    error = error || f.error || null;
  }
  return lines.length || error ? {lines, not_covered: notCovered, error} : null;
}

/** The view's cards, in reading order: suggestions waiting for you (watch), your strategies, then single legs (info),
 *  then one "Coming up" card with the forward view of them all. */
export function strategyCards(workbench, {onConfirm = null, onDissolve = null, busyId = null, errors = {}} = {}) {
  const card = (s, kind, id) => ({id, title: strategyTitle(s),
    urgency: kind === 'suggestion' ? 'watch' : 'info', asOf: workbench?.as_of || null, footer: INFO_FOOTER,
    chip: KIND_CHIP[kind] ? <Chip tone={KIND_CHIP[kind][1]} data-testid="strategy-kind">{KIND_CHIP[kind][0]}</Chip> : null,
    body: <StrategyBody strategy={s} kind={kind} busy={busyId === id} error={errors[id] || ''}
      onConfirm={kind === 'suggestion' && onConfirm ? () => onConfirm(s, id) : null}
      onDissolve={kind === 'confirmed' && onDissolve ? () => onDissolve(s, id) : null} />});
  const ahead = aheadLines(workbench);
  // T-3811 (live 17 Nov: every leg repeated as its own card after the suggested groupings): a leg already on a suggested
  // or confirmed card is not drawn again on its own
  const grouped = new Set([...(workbench?.suggestions || []), ...(workbench?.strategies || [])]
    .flatMap(s => (s?.legs || []).map(l => l?.leg_key)).filter(Boolean));
  const alone = (workbench?.single_legs || []).filter(s => !(s?.legs || []).length || !(s.legs || []).every(l => grouped.has(l?.leg_key)));
  return [
    ...(workbench?.suggestions || []).map(s => card(s, 'suggestion', s.suggestion_id)),
    ...(workbench?.strategies || []).map(s => card(s, 'confirmed', s.strategy_id)),
    ...alone.map(s => card(s, 'single', s.strategy_id)),
    ...(ahead ? [{id: 'coming-up', title: 'Coming up', urgency: 'info', asOf: workbench?.as_of || null, footer: INFO_FOOTER,
      body: <Ahead forward={ahead} />}] : []),
  ];
}
