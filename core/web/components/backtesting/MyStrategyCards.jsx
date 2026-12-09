'use client';
// T-3144 (owner decision 6 Nov 2026): Research > My strategies: one card per live setup, what it is, how it is doing going forward and
// the research figure beside it. The server counts every figure (GET /api/ideas/backtest/view/my-strategies: the paper ledger after each close, real
// quotes only); only a signal's move is worked out here, from its own entry and exit. Owner only. Nothing here approves or orders anything.
// T-3242 (owner 8 Nov 2026): each card's face is a headline, badges and a few numbers (my-strategy-model.js); the sentences
// below fold into one Details, and the cards come live-with-an-edge first. T-3404: one card, one table row per setup; a
// row's name opens its whole record in the drawer.
import Loading from '@/components/ui/Loading';
import {fixed, signedNumber} from '@/lib/ui-core/money';
import {istClock, istDateWeekday} from '@/lib/ist-format';
import {plainText} from '@/lib/plain-words';
import {kiteDisplayName} from '@/lib/personal-trades';
import {shortContract} from '@/components/trades/trades-words';
import {Details} from '@/components/ui/PageHeader';
import {useDrawer} from '@/components/ui/Drawer';
import {SwitchButton} from './StrategySwitches';
import {alertMode, daySummary, moneyOrWait, myStrategyOrder, strategyFace} from './my-strategy-model';
import styles from './MyStrategies.module.css';
import own from './BacktestScreens.module.css';
import {Chip} from '@/components/ui';
import Icon from '@/components/ui/Icon';

const signedR = v => (typeof v === 'number' ? `${v >= 0 ? '+' : ''}${v.toFixed(3)} R` : 'not yet');
const WHO = {all: 'stocks and indexes', stock: 'stocks', index: 'indexes', other_index: 'other indexes', NIFTY: 'NIFTY', BANKNIFTY: 'BANKNIFTY'};

/** The lines of one setup's card, each a plain sentence. */
export function strategyLines(s) {
  const f = s.forward;
  const b = s.backtest || {};
  return [
    `${s.average} ${s.fast}/${s.slow}, ${s.timeframe_minutes} min ${s.direction}, on ${s.watchlist ? (s.watchlist.length ? s.watchlist.join(', ') : 'nothing: its watchlist is empty, so it fires nothing') : WHO[s.universe] || s.universe}.`,
    ...(s.watchlist && s.watchlist.length ? ['Watchlist chosen after seeing the backtest, so selection bias applies.'] : []),
    ...(s.grade_label ? [`${s.grade_label}.`] : []),        // T-3233: the grade with its record, read with the forward record
    ...(s.grade_forward ? [s.grade_forward] : []),
    ...(s.weight ? [`Weight: ${s.weight}.`] : []),
    ...(s.live_note ? [`${s.live_note}.`] : []),
    f && f.trades
      ? `Going forward: ${signedR(f.mean_net_r)} a trade on ${f.trades} trades over ${f.sessions} session${f.sessions === 1 ? '' : 's'}, ${f.win_pct} % wins, ${moneyOrWait(f.net_rupees)} after costs for one lot.`
      : 'Going forward: no finished trade with a recorded quote yet.',
    ...(f && f.unpriced ? [`${f.unpriced} more with no recorded quote, kept out of the result.`] : []),
    `Today: ${s.today} idea${s.today === 1 ? '' : 's'}.`,
    ...(s.market_tilt?.line ? [s.market_tilt.line, s.market_tilt.basis].filter(Boolean) : []),   // T-3205: a label, never a gate
    ...(typeof b.net_r === 'number' ? [`The research figure: ${signedR(b.net_r)} on ${b.trades ?? '?'} trades${typeof b.win_pct === 'number' ? `, ${b.win_pct} % wins` : ''}${typeof b.after_decay_r === 'number' ? `; after modelled time decay ${signedR(b.after_decay_r)}` : ''}.`] : []),
    s.evidence,
  ];
}

function FaceFacts({facts, label}) {
  return <dl className={styles.faceFacts} aria-label={label}>
    {facts.map(f => <div key={f.key} data-fact={f.key}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}
  </dl>;
}

const MODE_CHIP = Object.freeze({live: {word: 'Live alerts on', tone: 'ok'}, paper: {word: 'Paper only', tone: 'info'}, off: {word: 'Alerts off'}});

/** The Live alerts cell: the setup's switch, or its word when it has none; a setup held to paper says so with the reason
 *  (owner 10 Dec 2026: the edge gate stays strict), never "Alerts on". */
function alertsCell(s, sw, onSaved) {
  const control = sw?.switch ? <SwitchButton row={sw} paper={Boolean(s.paper_only)} onSaved={onSaved} /> : null;
  if (!s.paper_only) return control || (s.enabled ? 'On' : 'Off');
  return <div data-testid="my-strategy-paper">
    <Chip tone="info">Paper only</Chip>
    <p className="ui-small">{plainText(s.paper_only)}</p>
    {control || (s.enabled ? null : 'Off')}
  </div>;
}

/** T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): every setup's record in its drawer: the badges,
 *  the key numbers, the grade's record (backtest and forward) and every sentence that was behind each old card's Details. */
export function StrategyDetail({s, line}) {
  const face = strategyFace(s);
  return <div data-testid="my-strategy-details">
    <p className={styles.faceBadges} data-testid="my-strategy-badges">
      <Chip tone={MODE_CHIP[alertMode(s)].tone}>{MODE_CHIP[alertMode(s)].word}</Chip>
      {face.grade ? <Chip tone={face.grade.tone} data-grade="">{face.grade.word}</Chip> : null}
      {face.warnings.map(w => <Chip key={w} tone="act" data-warning="">{w}</Chip>)}
    </p>
    {s.paper_only ? <p className="ui-small" data-testid="my-strategy-paper-reason">{plainText(s.paper_only)}</p> : null}
    <FaceFacts facts={face.facts} label={`${face.headline}: key numbers`} />
    {line ? <p className="ui-small" data-testid="my-strategy-line"><strong>{plainText(line)}</strong></p> : null}
    {strategyLines(s).filter(Boolean).map(text => <p key={text} className="ui-small">{plainText(text)}</p>)}
  </div>;
}

// T-3635 (owner 15 Nov 2026): a compact table, first on the page; the switch is its Monitoring column (was a separate list of
// every setup and rule, with 'From the settings file' under each row); ideas today and the market-type tilt are in the drawer.
// T-3800: short column names that fit at 1366 px; R = the result in units of the setup's own risk (its stop distance)
// Owner 9 Dec 2026 (Research page unreadable): the verdict first, then win rate, success ratio and profit factor after costs
// (my-strategy-model recordFigures: live once it has 30 results, else the research run, named; 'not enough sessions' otherwise).
export const MY_COLUMNS = Object.freeze(['Setup', 'Verdict', 'Win rate', 'Success ratio', 'Profit factor', 'Live alerts', 'Caveats']);
// UI spec RR9 (16 Nov: 22 rows, each with up to three caveat chips, 1623 px in a 538 px body): the caveats are one column, a
// mark with its count (the words in its tooltip) and one key line under the table; the card's face shows the first
// rows (layout.json lists.groupRows), the rest open with the card's "more".
// WP-1: replace the mark with the shared StatusChip icon variant once it lands.
export const CAVEAT_KEY = 'The warning mark with a number: that many caveats on the setup (hold or hover the mark to read them)';
const caveatCell = warnings => (warnings.length ? <Chip tone="act" data-warning="" title={warnings.join(' · ')}
  aria-label={`${warnings.length} caveat${warnings.length === 1 ? '' : 's'}: ${warnings.join(', ')}`}><Icon name="warn" size={12} /> {warnings.length}</Chip> : '—');

/** One row per setup (myStrategyOrder: live alerts first, then paper only, then the grade); the name opens its record in the drawer; the
 *  Monitoring cell is the setup's switch from `switches` (switch_list by family), or its on / off word when it has none. */
export function MyStrategiesTable({list, line, switches = {}, onSaved, withKey = true}) {
  const drawer = useDrawer();
  const open = (s, face) => drawer.open({id: `my-strategy:${s.id}`, title: face.headline, size: 'wide',
    state: face.grade ? <Chip tone={face.grade.tone}>{face.grade.word}</Chip> : null, body: <StrategyDetail s={s} line={line} />});
  return <div className={own.tableWrap}><table className={`${own.table} ${own.wide} ${own.stackTable}`} data-testid="my-strategies-table">
    <thead><tr>{MY_COLUMNS.map(c => <th key={c} scope="col">{c}</th>)}</tr></thead>
    <tbody>{list.map(s => {
      const face = strategyFace(s);
      const sw = switches[s.family];
      const rec = face.record;
      const cells = [<Chip tone={face.verdict.tone} data-verdict="">{face.verdict.word}</Chip>,
        <>{rec.win}{rec.source ? <> <small title="Where the figure comes from">{rec.source}</small></> : null}</>, rec.ratio, rec.pf,
        alertsCell(s, sw, onSaved), caveatCell(face.warnings)];
      return <tr key={s.id} data-testid="my-strategy-row" data-family={s.family} data-on={s.enabled ? 'yes' : 'no'} data-mode={face.mode}>
        <th scope="row" data-label={MY_COLUMNS[0]}>
          <button type="button" className={own.open} data-testid="my-strategy-open" aria-haspopup="dialog" onClick={() => open(s, face)}>{face.headline}</button>
          {sw?.priority ? <> <Chip tone="ok" title={sw.priority.evidence} data-testid="switch-priority">{sw.priority.label}</Chip></> : null}
        </th>
        {cells.map((c, i) => <td key={MY_COLUMNS[i + 1]} data-label={MY_COLUMNS[i + 1]}>{c}</td>)}
      </tr>;
    })}</tbody>
  </table>{withKey && list.some(s => strategyFace(s).warnings.length) ? <p className="ui-state" data-testid="caveat-key">{CAVEAT_KEY}</p> : null}</div>;
}

export const MY_HELP = 'Your own setups, approved by you and not certified. Paper only = it keeps running and is scored on paper, but raises no live alert. Verdict = the backtest evidence (Proven, Small edge, No edge, or Not enough data); win rate, success ratio (wins for each loss) and profit factor are after costs; Live alerts = whether '
  + 'it alerts you live: off any time, on only after market hours, owner only. R = a result in units of the setup\'s own risk (its stop distance). A name opens every figure.';

/** The one My strategies card (T-3404: was one card per setup). `q`: the GET /api/ideas/backtest/view/my-strategies read;
 *  `onSaved` re-reads it after a switch flip. */
export function myStrategiesCard(q, onSaved) {
  const base = {id: 'my-strategies', title: 'What may raise live ideas', w: 2, lead: true, help: MY_HELP};
  if (q.isPending) return {...base, urgency: 'watch', body: <Loading label="Loading…" lines={1} />};
  if (q.isError) return {...base, urgency: 'watch', state: 'na', reason: `Could not be read: ${q.error.message}`};
  const data = q.data?.my_strategies;
  if (!data || !Array.isArray(data.strategies)) return {...base, urgency: 'watch', state: 'na', reason: `Could not be read: ${q.data?.parts?.my_strategies?.reason || 'no reason given'}`};
  const list = myStrategyOrder(data.strategies);
  const switches = Object.fromEntries((q.data?.switch_list || []).filter(r => r.kind === 'strategy').map(r => [r.key, r]));
  const on = list.filter(s => alertMode(s) === 'live').length;
  const paper = list.filter(s => alertMode(s) === 'paper').length;
  const today = list.reduce((n, s) => n + (typeof s.today === 'number' ? s.today : 0), 0);
  return {...base, urgency: today ? 'watch' : 'info', count: list.length,
    chip: <Chip tone={on ? 'ok' : 'info'} data-testid="my-strategies-chip">{`${on} live · ${paper} paper only`}</Chip>,
    body: list.length ? <MyStrategiesTable list={list} line={data.line} switches={switches} onSaved={onSaved} />
      : <p className="ui-state" data-testid="my-strategies-none">No setup yet: a setup you approve appears here with its backtest and live record.</p>,
    footer: `${today} idea${today === 1 ? '' : 's'} today · research and paper`};
}

const sideLine = (name, side) => (side
  ? `${name}: ${side.trades} trades, ${side.win_pct ?? 'no'} % wins, ${signedR(side.mean_net_r)}, ${moneyOrWait(side.net_rupees_1_lot ?? side.net_rupees)}${side.not_counted ? `, ${side.not_counted} with no recorded quote kept out` : ''}. ${side.label}.`
  : `${name}: not known.`);

/** Owner 7 Nov 2026: one signal's move against its call, in a sentence. The day card is the closed session's record, so this
 *  is the contract's own move from entry to exit, with the exit's time and the session named; it reads no quote. A bought
 *  CE or PE gains when the call is right. Only a contract names a side; anything else says no call. */
export function signalMoveLine(x, session) {
  const type = /(CE|PE)$/.exec(String(x.tradingsymbol || ''))?.[1];
  const call = type === 'CE' ? 'CE, bullish' : type === 'PE' ? 'PE, bearish' : '';
  const name = x.symbol || x.tradingsymbol;
  if (!call) return `${name}: no call.`;
  if (typeof x.entry !== 'number' || typeof x.exit !== 'number' || !x.entry) return `${name} · ${call} · no entry and exit recorded, so no figure.`;
  const pct = (x.exit - x.entry) / x.entry * 100;
  const word = Number(pct.toFixed(1)) === 0 ? 'no move' : pct > 0 ? 'with the call' : 'against the call';
  return `${name} · ${call} · ${signedNumber(pct, 1, ' %')} on the contract, entry ${fixed(x.entry)} to exit ${fixed(x.exit)} · ${word} · exit ${istClock(x.exit_at)}, ${session}.`;
}

/** T-3963 (live 19 Nov 2026: 'Details and every contract' was a wall of raw Kite codes, 'ADANIPORTS26NOV1880PE,
 *  BAJAJ-AUTO26NOV10700PE, ...'): a contract by its short name ('ADANIPORTS Nov 1880 Put'), through Kite's own display
 *  name (lib/personal-trades kiteDisplayName) and the Trades page's short form; anything that is not a contract code
 *  (a stock) stays as it is. */
export const contractName = code => shortContract(kiteDisplayName({tradingsymbol: code}));

/** The end-of-day card's lines, each a plain sentence: three sides of the session, then what each caught and each setup's signals. */
export function dayLines(day) {
  if (!day || !day.session) return ['First comparison after the close.'];
  const only = day.caught_only_by || {}, list = a => (a && a.length ? a.map(contractName).join(', ') : 'none');
  return [
    sideLine('My strategies', day.sides.my_strategies),
    sideLine('The system\'s paper trades', day.sides.system),
    day.sides.owner ? `Your trades, both Kite accounts together: ${day.sides.owner.trades}, ${day.sides.owner.win_pct ?? 'no'} % wins, ${moneyOrWait(day.sides.owner.net_rupees)}. ${day.sides.owner.label}. The Trades page shows one account at a time.` : `Your trades: not known (${day.tracker_reason || 'no answer'}).`,
    `Only My strategies caught: ${list(only.my_strategies)}. Only the system: ${list(only.system)}. Only you: ${list(only.owner)}.`,
    `On both My strategies and the system: ${list(day.overlap?.my_and_system)}. On My strategies and your trades: ${list(day.overlap?.my_and_owner)}.`,
    ...(day.strategies || []).filter(s => s.signals.length).map(s => `${s.name}: ${s.signals.length} signal${s.signals.length === 1 ? '' : 's'}, you took ${s.taken}, missed ${s.missed}.${s.signals.filter(x => x.taken).map(x => ` ${contractName(x.tradingsymbol)}: entry ${x.owner[0].entry_diff ?? '?'} and exit ${x.owner[0].exit_diff ?? '?'} from the signal's, yours ${moneyOrWait(x.owner[0].net)}, the signal's ${moneyOrWait(x.net_rupees_1_lot)} a lot.`).join('')}`),
    ...(day.strategies || []).flatMap(s => s.signals.map(x => signalMoveLine(x, day.session))),
    ...((day.owner_not_signalled || []).length ? [`You took and no setup signalled: ${day.owner_not_signalled.map(t => contractName(t.tradingsymbol)).join(', ')}.`] : []),
  ];
}

/** The day card: the session's sides as short numbers; every sentence, each contract included, behind Details. */
export function dayCard(day) {
  const summary = daySummary(day);
  const lines = dayLines(day);
  return {id: 'my-strategies-day', title: day?.session ? `The day against your trades, ${istDateWeekday(day.session)}` : 'The day against your trades',
    urgency: 'info', help: 'The last closed session: My strategies and the system on paper against your own trades. Only the owner can read it.',
    body: <div data-testid="my-strategies-day">
      {summary.length ? <>
        <FaceFacts facts={summary} label="The day: key numbers" />
        <Details summary="Details and every contract"><div data-testid="my-strategies-day-details">
          {lines.map(text => <p key={text} className="ui-small">{text}</p>)}
        </div></Details>
      </> : <p className="ui-small">{lines[0]}</p>}
    </div>};
}
