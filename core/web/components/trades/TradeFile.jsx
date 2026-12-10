'use client';
// Owner 8 Nov 2026 (Trades rebuild): one trade's file. A closed trade: its journal (the trades service's whole leg, GET
// /api/trades/personal/closed/{id}, read once per selection and again only when its row changed): the figures, the rule
// checks, the fills and what happened. An open position (owner 12 Nov 2026): the plan chips, the Targets & stop price
// ladder, the key numbers as tiles with the money at the stop, each explanation behind its ?. Presentation only.
import FactTiles from '@/components/ui/FactTiles';
import {useQuery} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {QUERY_KEYS} from '@/hooks/query-core';
import {eventName, getPersonalTrade} from '@/lib/personal-trades';
import {plainLabel} from '@/lib/ui-core/plain-words.js';
import CopyKiteSymbol from '@/components/personal/CopyKiteSymbol';
import Help, {Word} from './Help';
import {DASH, alertName, amount, changePct, heldText, keepText, nowWords, price, qtyText, rMult, shortContract, tone, whenText, wordTone} from './trades-words';
import styles from './Trades.module.css';
import TrackWithPlan from './TrackWithPlan';   // owner 9 Nov 2026: restored
// owner 11-12 Nov 2026: the old file's Targets & stop ladder, the money at the stop, the plan chips, events and basis
import {MoreDetails, PlanChips, StopFigure, TargetsCard} from './OpenFacts';
import ExecutionBlock from './ExecutionBlock';
import {GttPlanBlock, VsLine} from './GttPlan';   // T-3420: the system's shadow GTT plan vs yours
import {ContractLink} from '@/components/chart/quick-view-context';
import {ideaMatchLine} from '@/lib/idea-match-words';   // T-3460: same contract vs nearby strike

/** The trade's name: a click opens its quick view (chart, price, your levels), as the old page's name did.
 *  T-3939 (live 17 Nov: the list said "NIFTY 17 Nov 25200 Call", the file "NIFTY 17th w NOV 25200 CE"): the one short
 *  contract name of the page (shortContract); Kite's own display name stays in the tooltip, as on the list row. */
function Name({row}) {
  const name = shortContract(row.name);
  const contract = row.symbol ? {tradingsymbol: row.symbol, exchange: row.exchange || null, positionId: row.id, label: name,
    underlying: row.underlying || null} : null;
  return <b data-testid="trade-name" title={row.name || undefined}>{contract ? <ContractLink contract={contract}>{name}</ContractLink> : name}</b>;
}

/** The contract's underlying on the Charts page (a link: nothing is read here until you open it). */
function ChartLink({row}) {
  if (!row.underlying) return null;
  return <a className={styles.pill} href={`/charts?symbol=${encodeURIComponent(row.underlying)}`} data-chart-link="true"
    title={`Opens the ${row.underlying} chart`}>Chart</a>;
}

const CHECK_WORDS = {KEPT: 'kept', BROKEN: 'broken', 'N/A': 'not judged', UNAVAILABLE: 'not checked'};
const CHECK_TONES = {kept: 'ok', broken: 'crit'};

/** "3 kept · 1 broken · 1 not judged" (the old Result card's rule tally). */
export function ruleTally(checks) {
  const n = {};
  for (const c of checks || []) { const w = CHECK_WORDS[c.status] || 'not checked'; n[w] = (n[w] || 0) + 1; }
  return ['kept', 'broken', 'not judged', 'not checked'].filter(w => n[w]).map(w => `${n[w]} ${w}`).join(' · ');
}

function Facts({rows}) {
  return <dl className={styles.factRows} data-testid="trade-facts">
    {rows.map(([label, value, help, t]) => <div key={label}><dt>{label}</dt><dd className={styles.num} data-tone={t}>{value}<Help text={help} /></dd></div>)}
  </dl>;
}


/** `ladder` false: the Targets & stop ladder is its own card on the page (UI spec TO6), not inside this one. */
export function OpenFile({row, now, canTrack = false, ladder = true}) {
  const n = row.now || {};
  const sideWord = String(row.side || '').toUpperCase() === 'SELL' ? 'sell' : 'buy';
  return <div data-testid="open-file">
    <p className={styles.fileHead}><Name row={row} /> <Word word={row.word} tone={wordTone(row.word)} />
      {row.symbol ? <CopyKiteSymbol symbol={row.symbol} /> : null}<ChartLink row={row} /></p>
    {row.help ? <p className="ui-state" data-testid="file-note">{row.help}</p> : null}
    <PlanChips row={row} />
    {ladder ? <TargetsCard row={row} now={now} /> : null}
    {/* the figures as the shared FactTiles (owner 12 Nov 2026: figures, not sentences); each note is its label's tooltip */}
    <FactTiles label="Position figures" testId="trade-facts" tiles={[
      {label: 'P&L', value: amount(row.pnl), sub: changePct(row.pnl_pct), tone: tone(row.pnl), big: true, help: row.pnl_help},
      {label: 'Now', value: price(n.price), sub: nowWords(n, now), help: n.help},
      row.stop_of === 'pair'   // owner 12 Nov 2026: a protection leg's stop is the pair's, a price of the future
        ? {label: 'Pair stop', value: price(row.stop), sub: 'on the future', help: "This option protects the future; the pair exits on the future's stop, not on this option's price."}
        : row.word === 'expired'   // T-3398: settled at expiry: no stop applies
        ? {label: 'Expired', value: price(row.expired?.settle_price), sub: 'settled', help: row.help || 'The contract has expired: settled at its last price, P&L final.'}
        : {label: 'Stop', value: price(row.stop), sub: row.stop_note || undefined, tone: row.stop == null ? 'act' : undefined,   // D-41: "stop from the idea's signal"
          help: row.stop == null ? 'No stop is set for this position.' : 'The stop in force: yours, your GTT, or the rule stop.'},
      {label: 'Target', value: price(row.target), help: 'The next target still to be reached, beyond the price now and the stop.'},
      {label: 'Entry', value: price(row.entry), help: `Your average ${sideWord} price of the quantity still open.`},
      {label: 'Held', value: heldText(row.opened_at, now), sub: [qtyText(row), row.plan_exit ? `exit ${row.plan_exit}` : ''].filter(Boolean).join(' · '),
        help: [row.carried ? 'Carried from an earlier session.' : '', row.plan_exit ? 'Exit: the time you set to exit.' : ''].filter(Boolean).join(' ') || null},
    ].map(t => ({key: t.label, label: <span title={t.help || undefined}>{t.label}</span>, value: t.value, foot: t.sub, tone: t.tone}))} />
    <StopFigure row={row} />
    <dl className={styles.signals} data-testid="trade-signals">
      <div><dt>Keep gains</dt><dd title={row.keep?.help || 'Nothing to keep yet: the stop is below your entry and no target is reached.'}>{row.keep ? keepText(row.keep) : DASH}</dd></div>
      <div><dt>Last alert</dt><dd title={row.alert?.help || undefined}>{row.alert ? `${alertName(row.alert, eventName(row.alert.type))} · ${whenText(row.alert.at, now)}` : DASH}</dd></div>
      {/* T-3934 (live 17 Nov, in session: "GIFT NIFTY read —" on every position): the read is a before-the-open
          estimate; with none for this leg the row is left out, as on the list row, never a dash */}
      {row.gift?.word ? <div data-testid="gift-read"><dt>GIFT NIFTY read</dt><dd title={row.gift.help || undefined}>{row.gift.word}</dd></div> : null}
    </dl>
    {/* owner 12 Nov 2026: no My stop / Targets / Exit at form here; the stop and targets come from Kite (GTT) and the rules */}
    <GttPlanBlock plan={row.gtt_plan} now={now} />
    {canTrack ? <TrackWithPlan positionId={row.id} /> : null}
    <MoreDetails row={row} now={now} />
  </div>;
}

/** T-3460: the idea this trade came from: same contract, or a nearby strike of the idea's option (labelled). */
function IdeaLine({link}) {
  const line = ideaMatchLine(link);
  return line ? <p className="ui-state" data-testid="trade-idea" data-match={line.kind}
    data-tone={line.kind === 'nearby' ? 'info' : undefined}>{line.text}</p> : null;
}

export function tradeFileQuery(id, rev) {
  return {queryKey: QUERY_KEYS.personalTrade(id || '', rev || ''), queryFn: () => getPersonalTrade(id, backendFetch),
    enabled: Boolean(id), retry: false, staleTime: Infinity, refetchOnWindowFocus: false};
}

/** Owner 21 Nov 2026 (one trade listed 31 bare event names, another nothing): every closed trade says its targets, its
 *  stop moves and its exit in one sentence each (the trades service's story: a trade with no recorded levels says that
 *  in words), then every recorded event with its time, level and the price that traded, folded. */
export function WhatHappened({story, log, now}) {
  if (!story) return <p className="ui-state" data-testid="story-missing">What happened was not recorded for this trade.</p>;
  return <>
    <ul className={styles.list} data-testid="trade-story">
      <li data-testid="story-targets" data-state={story.targets?.state}>{story.targets?.text}</li>
      <li data-testid="story-stop">{story.stop_moves?.text}</li>
      <li data-testid="story-exit" data-kind={story.exit?.kind}>{story.exit?.text}</li>
    </ul>
    {log.length ? <details data-testid="trade-events-all"><summary>All {log.length} recorded events</summary>
      <ul className={styles.list} data-testid="trade-events">{log.map((e, i) => <li key={`${e.type}-${e.at}-${i}`}>
        <span className={styles.num}>{e.at ? whenText(e.at, now) : 'time not recorded'}</span> {eventName(e.type)}
        {e.level != null ? ` · level ${price(e.level)}` : ''}{e.traded != null ? ` · traded ${price(e.traded)}` : ''}</li>)}</ul></details> : null}
  </>;
}

export function ClosedFileView({row, item, error, now}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="trade-file-unreadable">The trade file could not be read: {error}</p>;
  if (!item) return <p className="ui-state" aria-busy="true" data-testid="trade-file-loading">Reading the trade file…</p>;
  const checks = Array.isArray(item.review?.checks) ? item.review.checks : [];
  const fills = Array.isArray(item.fills) ? item.fills : [];
  const log = Array.isArray(item.event_log) ? item.event_log : [];
  const settled = item.close_kind === 'EXPIRY_SETTLEMENT';
  const sells = fills.filter(f => f.effect === 'CLOSE').length;
  return <div data-testid="closed-file">
    <p className={styles.fileHead}><Name row={row} /> <Word word={row.word} tone={wordTone(row.word)} />
      {row.symbol ? <CopyKiteSymbol symbol={row.symbol} /> : null}<ChartLink row={row} /></p>
    <Facts rows={[
      ['Net', amount(item.net_since_entry), item.net_since_entry_reason || 'After charges.', tone(item.net_since_entry)],
      ['Gross', amount(item.gross_since_entry), item.gross_since_entry_reason || (settled ? 'Before charges: from your entry to the settlement at expiry.' : 'Before charges, from your fills.')],
      ['Charges', amount(item.charges_since_entry == null ? null : -Math.abs(item.charges_since_entry)), item.charges_since_entry_reason || item.charges_since_entry_note || 'Brokerage, taxes and fees.'],
      ['R', rMult(row.r), 'Net result in units of the risk to the stop at entry.'],
      // owner 21 Nov 2026: the entry time is the first fill's; when the Tracker saw the trade later it says when
      ['In', `${price(item.entry_price)} · ${whenText(item.entry_at, now)}`,
        item.tracked_from ? `The time of your first fill. MarketMind first saw this trade at ${whenText(item.tracked_from, now)}.` : null],
      // owner 21 Nov 2026: with more than one sale the price is their average (each sale is in Fills), said so
      ['Out', `${price(item.exit_price)} · ${whenText(item.exit_at, now)}`, settled ? 'Held into expiry: booked at its settlement, not sold.'
        // the percent is the price move to this exit price, not the net result, so it is said here and not beside Net
        : [sells > 1 ? `The average of your ${sells} sales (each is under Fills); the time is the last one.` : '',
          row.pct == null ? '' : `Price move from your entry: ${changePct(row.pct)}.`, item.exit_source ? plainLabel(item.exit_source) : ''].filter(Boolean).join(' ') || null],
      // owner 21 Nov 2026: which stop is meant: the one recorded at entry; the stop in force at the exit is its own row
      ['Stop at entry', <>{price(item.stop)}{item.stop_note ? <small data-testid="stop-note"> · {item.stop_note}</small> : null}</>,   // D-41: said on the file
        item.stop == null ? 'No stop was recorded for this trade.' : 'The stop recorded when the trade was entered. R is measured from it.'],
      ...(item.story?.stop_moves?.last?.level != null ? [['Stop at exit', price(item.story.stop_moves.last.level),
        `The last stop the rule moved to (${item.story.stop_moves.count} move${item.story.stop_moves.count === 1 ? '' : 's'}), the one in force when the trade closed.`]] : []),
      ['Quantity', item.quantity == null ? DASH : `${Math.abs(item.quantity)} qty`, null],
      ['Held', heldText(item.entry_at, Date.parse(item.exit_at || '')), null],
    ]} />
    {row.help ? <p className="ui-state" data-testid="file-note">{row.help}</p> : null}
    {/* a trade held into its expiry is booked at its settlement; entry charges without kept fills are an estimate, said */}
    {settled ? <p className="ui-state" data-testid="settled-note">Expired and settled{item.expiry_settlement?.final_price != null
      ? `: the index closed at ${price(item.expiry_settlement.final_price)}` : ''}. {item.charges_since_entry_note || ''}</p> : null}
    <IdeaLine link={item.idea_link} />
    <h4 className={styles.subHead}>Rules</h4>
    {checks.length ? <p className="ui-state" data-testid="rule-tally">{ruleTally(checks)}</p> : null}
    {item.exit_slip?.text ? <p className="ui-state" data-tone="crit" data-testid="exit-slip">Stop slip: {item.exit_slip.text}</p> : null}
    {item.review?.learn ? <p className="ui-state" data-testid="to-learn"><b>To learn:</b> {item.review.learn} (from your own rules and fills, not advice)</p> : null}
    {checks.length ?<ul className={styles.list} data-testid="trade-checks">{checks.map(c => {
      const w = CHECK_WORDS[c.status] || 'not checked';
      return <li key={c.id}><span>{c.label}</span> <Word word={w} tone={CHECK_TONES[w]} /><Help text={c.detail} /></li>;
    })}</ul> : <p className="ui-state">No rule check recorded for this trade.</p>}
    <h4 className={styles.subHead}>Fills</h4>
    {fills.length ? <div className={styles.scroll}><table className={styles.table} data-testid="trade-fills"><thead><tr><th>Time</th><th>Side</th><th>Qty</th><th>Price</th></tr></thead>
      <tbody>{fills.map((f, i) => <tr key={`${f.trade_id || ''}-${i}`}><td>{whenText(f.time, now)}</td><td>{String(f.side || '').toLowerCase()}</td>
        <td className={styles.num}>{f.qty ?? DASH}</td><td className={styles.num}>{price(f.price)}</td></tr>)}</tbody></table></div>
      : <p className="ui-state">Fills: {item.fills_reason || 'not kept for this trade'}.</p>}
    {/* a carried trade lists the fills of the lots it sold on earlier days first; when those were not kept it says so */}
    {item.fills_earlier_reason ? <p className="ui-state" data-testid="fills-earlier-note">Earlier days: {item.fills_earlier_reason}.</p> : null}
    {row.gtt ? <><h4 className={styles.subHead}>System GTT plan vs you</h4><VsLine vs={row.gtt} /></> : null}
    <h4 className={styles.subHead}>Execution</h4>
    <ExecutionBlock item={item} />
    <h4 className={styles.subHead}>What happened</h4>
    <WhatHappened story={item.story} log={log} now={now} />
  </div>;
}

export function ClosedFile({row, now}) {
  const q = useQuery(tradeFileQuery(row.id, row.rev));
  return <ClosedFileView row={row} item={q.data || null} error={q.error ? (q.error).message || 'no answer' : ''} now={now} />;
}
