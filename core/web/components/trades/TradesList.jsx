'use client';
// Owner 8 Nov 2026 (Trades rebuild): the left menu of Trades. Open positions first (each: name, P&L in rupees and %, then
// entry, now, stop, target, quantity and time held, and one status word), then the closed trades newest first (each opens
// its trade file). Sync now and when your Kite trades were last read sit on top. Presentation only: every figure is the
// trades service's view.
import {SideNav, sideActive} from '@/components/ui/SideNav';
import SideSection from '@/components/ui/SideSection';
import {useFold} from '@/components/ui/use-viewer-prefs';
import {newestTime} from '@/lib/ui-core/viewer-prefs';
import {rowsOf} from '@/lib/trades-view';
import {dayBridge, sessionOf, unknownToday} from '@/lib/trade-totals';
import {Word} from './Help';
import KiteCheck, {kiteCheckWord} from './KiteCheck';
import {eventName} from '@/lib/personal-trades';
import {DASH, alertName, amount, changePct, heldText, keepText, nowWords, price, qtyText, shortContract, tone, whenText, wordTone} from './trades-words';
import {RedChips} from './ListExtras';
import {byRisk, chipCounts, closedListed, copilotLine, distinctTrades, filterRows, nextAction, openPositions, planLine, riskLine} from './trades-extras';
import styles from './Trades.module.css';
import {Chip} from '@/components/ui';

function PartState({part, what}) {
  if (!part) return <p className="ui-state" aria-busy="true" data-testid="part-loading">Reading {what}…</p>;
  if (part.state !== 'ok') return <p className="ui-state" data-tone="act" data-testid="part-unreadable">{part.word || 'could not be read'}: {part.reason}</p>;
  return null;
}

export function OpenRow({row, now, selected, onSelect}) {
  const n = row.now || {};
  const next = nextAction(row);   // owner 12 Nov 2026: the one next action, first under the name
  return <div className={styles.row} data-row-card="" data-testid="open-row" data-word={row.word}>
    <button type="button" className={`ui-side-item ${styles.pick}`} {...sideActive(selected)} onClick={() => onSelect(row.id)}>
      <span className={styles.line}>
        <b className={styles.name} title={row.name} data-testid="open-name">{shortContract(row.name)}{row.account?.label
          ? <Chip data-testid="open-account" data-account={row.account.letter}> {row.account.label}</Chip> : null}</b>
        <b className={styles.num} data-tone={tone(row.pnl)} data-testid="open-pnl">{amount(row.pnl)} <small>{changePct(row.pnl_pct)}</small></b>
      </span>
      <span className={styles.facts} data-testid="next-action" data-action={next.key}>Next: <b data-tone={next.tone}>{next.word}</b> <small>{next.text}</small></span>
      <span className={styles.facts}>
        <span>Entry <b className={styles.num}>{price(row.entry)}</b></span>
        <span data-testid="open-now" data-word={n.word}>Now <b className={styles.num}>{price(n.price)}</b> <small>{nowWords(n.word === 'last close' ? n : {word: n.word}, now)}</small></span>
        <span>{row.stop_of === 'pair' ? 'Pair stop' : 'Stop'} <b className={styles.num}>{price(row.stop)}</b>{row.stop_of === 'pair' ? <small> on the future, not this option</small> : null}</span>
        {row.stop_of === 'pair' ? null : <span>Target <b className={styles.num}>{price(row.target)}</b>{row.plan_exit ? <small> exit {row.plan_exit}</small> : null}</span>}
        <span>{qtyText(row)}{row.product ? <small> {row.product}</small> : null}</span>
        <span>Held <b className={styles.num}>{heldText(row.opened_at, now)}</b></span>
      </span>
      {/* owner 9 Nov 2026: one line each; the sentences are in the trade file behind their ? */}
      {/* owner 11 Nov 2026: the old card's money at the stop, its chips and the lots already booked */}
      {riskLine(row) ? <span className={styles.facts} data-testid="open-risk"><b data-tone={riskLine(row).tone}>{riskLine(row).text}</b>
        {row.booked ? <small> · {row.booked}</small> : null}{row.estimate ? <small> · estimate</small> : null}</span> : null}
      {row.chips?.length ? <span className={styles.facts} data-testid="open-chips">{row.chips.map(c =>
        <Chip key={c.key} tone={c.tone}>{c.text}</Chip>)}</span> : null}
      {copilotLine(row) ? <span className={styles.facts} data-testid="copilot-line" title={copilotLine(row).help}>Co-pilot: <b data-tone={copilotLine(row).tone}>{copilotLine(row).text}</b></span> : null}
      {row.keep ? <span className={styles.facts} data-testid="keep-line">Keep gains: <b>{keepText(row.keep)}</b></span> : null}
      {row.alert ? <span className={styles.facts} data-testid="alert-line">Last alert <b>{alertName(row.alert, eventName(row.alert.type))}</b> {whenText(row.alert.at, now)}{row.alert.action ? <> · <b data-testid="alert-action">{row.alert.action}</b></> : null}</span> : null}
      {row.gift ? <span className={styles.facts} data-testid="gift-leg">GIFT NIFTY read <b>{row.gift.word}</b></span> : null}
    </button>
    {/* owner 10 Nov 2026 (too many ?): the row's lines are in its trade file, each figure's behind its own ? there */}
    <span className={styles.end}><Word word={row.word} tone={wordTone(row.word)} /></span>
  </div>;
}

/** T-3356: a protective hedge (a long future with its long put, a short with its long call) as one position: the legs'
 *  net P&L, the pair's stop and the worst cases, every figure the trades service's (part open.groups).
 *  Owner 12 Nov 2026: one combined card: the pair opens its future's trade file, its legs sit inside it (each opens its
 *  own file), with the break-even, the level the protection covers and what the protection cost and is worth now. */
/** Owner 17 Nov 2026 10:30 ("should have option to close hedge pair as its blocking others view"): a hedged pair closes to
 *  ONE line, its name, its net P&L and, when a leg needs you now, that act-now word (a fold never hides one); Show shows
 *  it again. The choice is this browser's, in the page's one fold store (useFold, scope 'trades'). */
export function pairActNow(legs = []) {
  return legs.map(r => nextAction(r)).find(a => a.now) || null;
}
/** T-3939: the pair's own line ("long X protected by Y", the trades service's words) with each contract in the page's
 *  one short name, as its leg rows under it say them. */
export function pairWhat(what) {
  const m = /^(long|short) (.+?) protected by (.+)$/.exec(String(what || ''));
  const names = s => s.split(' + ').map(shortContract).join(' + ');
  return m ? `${m[1]} ${names(m[2])} protected by ${names(m[3])}` : what || '';
}
// a view control only: never a word that reads as an order (close, exit, square off, sell, buy)
const FOLD_WORDS = {open: 'Hide', closed: 'Show'};
const FOLD_LABELS = {open: 'Hide this card: view only, your legs are not changed', closed: 'Show this card again'};

export function HedgeGroup({group, legs = [], selectedId = null, onSelect = () => {}}) {
  const g = group || {};
  const [open, toggle] = useFold('trades', `pair-${g.id}`, true);
  const act = pairActNow(legs);
  const fold = <button type="button" className={styles.pill} aria-expanded={open} data-testid="hedge-fold"
    aria-label={open ? FOLD_LABELS.open : FOLD_LABELS.closed} title={g.label || undefined} onClick={toggle}>{open ? FOLD_WORDS.open : FOLD_WORDS.closed}</button>;
  if (!open) return <HedgeLine g={g} act={act} fold={fold} selected={selectedId === (g.base_ids || [])[0]} onSelect={onSelect} />;
  return <HedgeCard g={g} legs={legs} selectedId={selectedId} onSelect={onSelect} fold={fold} act={act} />;
}

/** The closed pair: one line (name, net P&L, an act-now word when a leg needs you), the pair's file one click away. */
function HedgeLine({g, act, fold, selected, onSelect}) {
  const base = (g.base_ids || [])[0] || null;
  return <div className={styles.row} data-row-card="" data-testid="hedge-group" data-group={g.id} data-folded="true">
    <button type="button" className={`ui-side-item ${styles.pick}`} {...sideActive(selected)} onClick={() => base && onSelect(base)} data-testid="hedge-open">
      <span className={styles.line}>
        <b className={styles.name}>{g.label}</b>
        <b className={styles.num} data-tone={tone(g.pnl)} data-testid="hedge-pnl" title={g.pnl_basis || undefined}>{g.pnl == null ? DASH : amount(g.pnl)}</b>
      </span>
      {act ? <span className={styles.facts} data-testid="hedge-act-now">Next: <b data-tone={act.tone}>{act.word}</b> <small>{act.text}</small></span> : null}
    </button>
    <span className={styles.end}>{fold}<Word word="hedged" tone="info" /></span>
  </div>;
}

function HedgeCard({g, legs, selectedId, onSelect, fold, act}) {
  const base = (g.base_ids || [])[0] || null;
  return <div className={styles.row} data-row-card="" data-testid="hedge-group" data-group={g.id}>
    <span className={styles.pick}>
      <button type="button" className={`ui-side-item ${styles.pick}`} {...sideActive(selectedId === base)}
        onClick={() => base && onSelect(base)} data-testid="hedge-open">
        <span className={styles.line}>
          <b className={styles.name}>{g.label}</b>
          <b className={styles.num} data-tone={tone(g.pnl)} data-testid="hedge-pnl" title={g.pnl_basis || undefined}>{g.pnl == null ? DASH : amount(g.pnl)}</b>
        </span>
        <span className={styles.facts} title={g.what}>{pairWhat(g.what)}</span>
        {g.like ? <small className={styles.facts} data-testid="hedge-like">{g.like}</small> : null}
        <span className={styles.facts} data-testid="hedge-levels">
          <span title="The pair's price per unit: the future plus the put (minus the call for a short)">Pair entry <b className={styles.num} data-testid="hedge-pair-entry">{price(g.pair_entry)}</b></span>
          <span title="The pair's price per unit now: the future plus the put's premium (minus the call's for a short); Future now is the future alone">Pair now <b className={styles.num} data-testid="hedge-pair-now">{price(g.pair_now)}</b></span>
          <span>Future now <b className={styles.num}>{price(g.base_now)}</b></span>
          <span title="At expiry the pair is flat here: the future at the pair's entry price">Break-even <b className={styles.num} data-testid="hedge-breakeven">{price(g.breakeven)}</b></span>
          <span>Pair stop <b className={styles.num}>{price(g.stop)}</b></span>
          <span>Covered {g.covered_side || 'below'} <b className={styles.num} data-testid="hedge-covered">{price(g.covered_at)}</b></span>
        </span>
        <span className={styles.facts}>
          <span title={g.at_stop_basis || undefined}>At the stop <b className={styles.num} data-tone={tone(g.at_stop)} data-testid="hedge-at-stop">{g.at_stop == null ? DASH : amount(g.at_stop)}</b></span>
          <span title={g.floor_basis || undefined}>Most it can lose <b className={styles.num} data-tone={tone(g.floor)} data-testid="hedge-floor">{g.floor == null ? DASH : amount(g.floor)}</b></span>
          <span>Protection paid <b className={styles.num}>{g.premium_paid == null ? DASH : amount(g.premium_paid)}</b>, worth <b className={styles.num} data-testid="hedge-protection-now">{g.protection_now == null ? DASH : amount(g.protection_now)}</b></span>
        </span>
        {/* T-3397: the pair's margin from Kite's basket margin calculation, and what the hedge saves */}
        {g.margin ? <span className={styles.facts} data-testid="hedge-margin" data-state={g.margin.state} title={g.margin.basis || undefined}>
          {g.margin.state === 'ok' ? <span>{g.margin.line}</span>
            : <small className="ui-state">Margin {g.margin.word || 'not read'}: {g.margin.reason}</small>}
        </span> : null}
        {g.pnl_reason ? <small className="ui-state">{g.pnl_reason}</small> : null}
        {act ? <span className={styles.facts} data-testid="hedge-act-now">Next: <b data-tone={act.tone}>{act.word}</b> <small>{act.text}</small></span> : null}
      </button>
      {legs.map(r => <button key={r.id} type="button" className={`ui-side-item ${styles.facts}`} {...sideActive(selectedId === r.id)}
        onClick={() => onSelect(r.id)} data-testid="hedge-leg" data-word={r.word}>
        <span title={r.name}>{r.word === 'protection' ? 'Protection' : 'Position'} · {shortContract(r.name)}</span>{' '}
        <b className={styles.num} data-tone={tone(r.pnl)}>{amount(r.pnl)}</b>{' '}
        <small>now {price(r.now?.price)}</small>
      </button>)}
    </span>
    <span className={styles.end}>{fold}<Word word="hedged" tone="info" /></span>
  </div>;
}

/** Owner 17 Nov 2026 ("hedged pair must be kept at bottom its blocking my trades"): the positions on their own come first,
 * in the order the list gave them, and the hedged pairs last. */
export function openOrder(positions) {
  return [...(positions?.alone || []).map(row => ({kind: 'row', row})), ...(positions?.pairs || []).map(pair => ({kind: 'pair', pair}))];
}

export function ClosedRow({row, now, selected, onSelect, ready = false}) {
  // T-3811 (live 17 Nov: REVIEW READY on all 21 rows of one day): a trade not opened yet is marked on its row only by
  // its review state (data-review); the fold says the count once
  return <div className={styles.row} data-row-card="" data-testid="closed-row" data-word={row.word} data-review={ready ? 'ready' : undefined}>
    <button type="button" className={`ui-side-item ${styles.pick}`} {...sideActive(selected)} onClick={() => onSelect(row.id)}>
      <span className={styles.line}>
        <b className={styles.name} title={row.name}>{shortContract(row.name)}{row.account?.label  /* T-3419: under Both every card names its account */
          ? <Chip data-testid="closed-account" data-account={row.account.letter}> {row.account.label}</Chip> : null}</b>
        <b className={styles.num} data-tone={tone(row.net)} title="The rupee result is after charges; the percentage is the price move from In to Out, before charges">{amount(row.net)} <small>{changePct(row.pct)} price</small></b>
      </span>
      <span className={styles.facts}>
        <span>In <b className={styles.num}>{price(row.entry)}</b></span>
        <span>Out <b className={styles.num}>{price(row.exit)}</b></span>
        <span>{row.qty == null ? DASH : `${Math.abs(row.qty)} qty`}{row.product ? <small> {row.product}</small> : null}</span>
        <span>{whenText(row.exit_at, now)}</span>
      </span>
      {row.net == null && row.word === 'not known' ? <span className={styles.facts} data-testid="closed-no-net">Net not known: {row.help || 'its fills were not read'}</span> : null}
      {row.broken?.length || row.no_stop ? <span className={styles.facts} data-testid="closed-marks">
        {row.broken?.length ? <Chip tone="crit" title={row.broken.join(', ')}>Rule broken</Chip> : null}
        {row.no_stop ? <Chip tone="act">No stop</Chip> : null}</span> : null}
    </button>
    <span className={styles.end}><Word word={row.word} tone={wordTone(row.word)} /></span>
  </div>;
}

const today_ = tab => tab !== 'history';

// the old Trades sections: folded, a section still says its count and its newest trade's time
function Fold({id, title, count, newest = null, children}) {
  const [open, toggle] = useFold('trades', id, true);
  return <SideSection title={title} open={open} onToggle={toggle} count={count} newest={newest} rowsId={`${id}-rows`} testid={id}>{children}</SideSection>;
}

/** Owner 10 Nov 2026 (the old list): Today = open positions, closed trades, the alerts on your trades, the link to
 *  History and, last and folded, the check against Kite; History = the closed trades only. The Kite login state and
 *  GIFT NIFTY are the header's (one place each): the list says only a Kite read that is not ok. */
export default function TradesList({view, error = '', now, selectedId, onSelect, onSync, syncing, syncMsg, tab = 'today',
  filter = 'all', onFilter = null, sortByRisk = false, seen = null, riskDay = null}) {
  const session = sessionOf(view?.parts?.totals);   // the figures' session (under Both too): REVIEW READY is that day's closes
  const ready = r => Boolean(seen) && today_(tab) && r.day === session && r.word !== 'sold from holdings' && !seen.has(r.id);
  const parts = view?.parts || {};
  const allOpen = rowsOf(parts.open), allClosed = distinctTrades(rowsOf(parts.closed));   // T-4187: one close is one row
  const counts = chipCounts(allOpen, closedListed(allClosed, today_(tab), session));   // T-4302: the rows this list shows, not the 30 days
  const open = (sortByRisk ? byRisk : x => x)(filterRows('open', allOpen, filter));
  // T-3811 (live 17 Nov: the same 25 closed rows on Open and on History): Open lists the closes of the figures' session
  // only; History has the 30 days
  const closed = closedListed(filterRows('closed', allClosed, filter), today_(tab), session);
  const toReview = closed.filter(ready).length;
  const dayLabel = parts.totals?.today?.label || parts.totals?.accounts?.[0]?.today?.label || 'the last session';
  const sync = parts.sync;
  const today = tab !== 'history';
  const positions = openPositions(parts.open?.state === 'ok' ? parts.open.groups : [], open);
  return <SideNav label="Trades list" testid="trades-list">
    <div className={styles.syncLine} data-testid="sync-line">
      <button type="button" className={styles.pill} onClick={onSync} disabled={syncing}>{syncing ? 'Syncing…' : 'Sync now'}</button>
      {sync && sync.word !== 'ok' ? <><Word word={sync.word} tone={wordTone(sync.word)} />{sync.help || sync.reason ? <small className="ui-state" data-testid="sync-reason">{sync.help || sync.reason}</small> : null}</> : null}
      {view ? <RedChips counts={counts} filter={filter} onFilter={onFilter} /> : null}
    </div>
    {syncMsg ? <p className="ui-state" role="status">{syncMsg}</p> : null}
    {/* T-2604: until the one view lands the loading line holds the phone's screen, so the arriving list moves nothing in view */}
    {!view ? (error ? null : <p className={`ui-state ${styles.listLoading}`} aria-busy="true" data-testid="part-loading">Reading your trades…</p>) : <>
    {today && parts.open?.state === 'ok' ? (pl => <p className="ui-state" data-tone={pl.tone} role="status" data-testid="plan-line">{pl.text}</p>)(planLine({open: allOpen, groups: parts.open.groups, riskDay})) : null}
    {/* T-4013: a figure of today that is not known says why here, on the page, never only in a tile's tooltip */}
    {today ? unknownToday(parts.totals).map(line => <p key={line} className="ui-state" data-tone="act" role="status" data-testid="today-unknown">{line}</p>) : null}
    {/* T-4309 item 2: the bridge between the day figures that differ, one line */}
    {today ? dayBridge(parts.totals).map(line => <p key={line} className="ui-state" role="status" data-testid="today-bridge">{line}</p>) : null}
    {/* UI spec TO12: the day's advisory lines are the act-now card at the top of the grid (TradesPage tradesCards) */}
    {today ? <Fold id="trades-open" title={sortByRisk ? 'Open · most at risk first' : 'Open'} count={positions.pairs.length + positions.alone.length} newest={newestTime(open.map(r => r.opened_at))}>
      <PartState part={parts.open} what="your open positions" />
      {openOrder(positions).map(x => x.kind === 'pair'
        ? <HedgeGroup key={x.pair.group.id} group={x.pair.group} legs={x.pair.legs} selectedId={selectedId} onSelect={onSelect} />
        : <OpenRow key={x.row.id} row={x.row} now={now} selected={selectedId === x.row.id} onSelect={onSelect} />)}
      {parts.open?.state === 'ok' && !open.length ? <p className="ui-state" data-testid="no-open">No open position</p> : null}
    </Fold> : null}
    <Fold id="trades-closed" title={today ? `Closed · ${dayLabel}` : 'Closed · last 30 days'} count={closed.length} newest={newestTime(closed.map(r => r.exit_at))}>
      <PartState part={parts.closed} what="your closed trades" />
      {toReview ? <p className="ui-state" data-testid="review-ready" title="Its file has the rule checks, fills and what to learn">
        {toReview} not opened yet: open one for its review</p> : null}
      {closed.map(r => <ClosedRow key={r.id} row={r} now={now} selected={selectedId === r.id} onSelect={onSelect} ready={ready(r)} />)}
      {parts.closed?.state === 'ok' && !closed.length ? <p className="ui-state" data-testid="no-closed">{today ? `No trade closed ${dayLabel}` : 'No trade closed in 30 days'}</p> : null}
    </Fold>
    {today ? <>
      <p className={styles.syncLine}><a className={styles.pill} href="/trades?tab=history" data-testid="history-link">Every closed trade, results and journal: History ›</a></p>
      <details className={styles.listBlock} data-testid="list-kite-check">
        <summary>Check against Kite{kiteCheckWord(parts.kite) ? ` · ${kiteCheckWord(parts.kite)}` : ''}</summary>
        <KiteCheck part={parts.kite} />
      </details>
    </> : null}
    </>}
  </SideNav>;
}
