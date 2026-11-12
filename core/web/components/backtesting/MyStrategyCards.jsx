'use client';
// T-3144 (owner decision 6 Nov 2026): Backtest > My strategies: one card per live setup, what it is, how it is doing going forward and
// the research figure beside it. The server counts every figure (GET /api/ideas/backtest/view/my-strategies: the paper ledger after each close, real
// quotes only); only a signal's move is worked out here, from its own entry and exit. Owner only. Nothing here approves or orders anything.
// T-3242 (owner 8 Nov 2026): each card's face is a headline, badges and a few numbers (my-strategy-model.js); the sentences
// below fold into one Details, and the cards come live-with-an-edge first.
import {fixed, signedNumber} from '@/lib/ui-core/money';
import {istClock} from '@/lib/ist-format';
import {Details} from '@/components/ui/PageHeader';
import {useDrawer} from '@/components/ui/Drawer';
import {daySummary, moneyOrWait, myStrategyOrder, strategyFace} from './my-strategy-model';
import styles from './MyStrategies.module.css';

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

/** T-3273: the grade badge opens the grade's record (backtest and forward) in the one drawer: the sentence one click away. */
function GradeBadge({s, grade}) {
  const drawer = useDrawer();
  const lines = [s.grade_label ? `${s.grade_label}.` : '', s.grade_forward || ''].filter(Boolean);
  if (!lines.length) return <span className="ui-chip" data-tone={grade.tone} data-grade="">{grade.word}</span>;
  return <button type="button" className="ui-chip" data-tone={grade.tone} data-grade="" aria-haspopup="dialog"
    onClick={() => drawer.open({id: `my-grade:${s.id}`, title: `${s.name}: ${grade.word}`, body: <>{lines.map(t => <p key={t} className="ui-small">{t}</p>)}</>})}>{grade.word}</button>;
}

function FaceFacts({facts, label}) {
  return <dl className={styles.faceFacts} aria-label={label}>
    {facts.map(f => <div key={f.key} data-fact={f.key}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}
  </dl>;
}

export function strategyCard(s, line) {
  const face = strategyFace(s);
  return {
    id: `my-strategy-${s.id}`, title: face.headline,
    urgency: s.enabled && s.today > 0 ? 'watch' : 'info',
    chip: <span className="ui-chip" data-tone={s.enabled ? 'ok' : undefined}>{s.enabled ? 'Live alerts on' : 'Alerts off'}</span>,
    body: <div data-testid="my-strategy-card" data-family={s.family}>
      <p className={styles.faceBadges} data-testid="my-strategy-badges">
        {face.grade ? <GradeBadge s={s} grade={face.grade} /> : null}
        {face.warnings.map(w => <span key={w} className="ui-chip" data-tone="act" data-warning="">{w}</span>)}
      </p>
      <FaceFacts facts={face.facts} label={`${face.headline}: key numbers`} />
      <Details summary="Details"><div data-testid="my-strategy-details">
        <p className="ui-small" data-testid="my-strategy-line"><strong>{line}</strong></p>
        {strategyLines(s).map(text => <p key={text} className="ui-small">{text}</p>)}
      </div></Details>
    </div>,
  };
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

/** The end-of-day card's lines, each a plain sentence: three sides of the session, then what each caught and each setup's signals. */
export function dayLines(day) {
  if (!day || !day.session) return ['First comparison after the close.'];
  const only = day.caught_only_by || {}, list = a => (a && a.length ? a.join(', ') : 'none');
  return [
    sideLine('My strategies', day.sides.my_strategies),
    sideLine('The system\'s paper trades', day.sides.system),
    day.sides.owner ? `Your trades: ${day.sides.owner.trades}, ${day.sides.owner.win_pct ?? 'no'} % wins, ${moneyOrWait(day.sides.owner.net_rupees)}. ${day.sides.owner.label}.` : `Your trades: not known (${day.tracker_reason || 'no answer'}).`,
    `Only My strategies caught: ${list(only.my_strategies)}. Only the system: ${list(only.system)}. Only you: ${list(only.owner)}.`,
    `On both My strategies and the system: ${list(day.overlap?.my_and_system)}. On My strategies and your trades: ${list(day.overlap?.my_and_owner)}.`,
    ...(day.strategies || []).filter(s => s.signals.length).map(s => `${s.name}: ${s.signals.length} signal${s.signals.length === 1 ? '' : 's'}, you took ${s.taken}, missed ${s.missed}.${s.signals.filter(x => x.taken).map(x => ` ${x.tradingsymbol}: entry ${x.owner[0].entry_diff ?? '?'} and exit ${x.owner[0].exit_diff ?? '?'} from the signal's, yours ${moneyOrWait(x.owner[0].net)}, the signal's ${moneyOrWait(x.net_rupees_1_lot)} a lot.`).join('')}`),
    ...(day.strategies || []).flatMap(s => s.signals.map(x => signalMoveLine(x, day.session))),
    ...((day.owner_not_signalled || []).length ? [`You took and no setup signalled: ${day.owner_not_signalled.map(t => t.tradingsymbol).join(', ')}.`] : []),
  ];
}

/** The day card: the session's sides as short numbers; every sentence, each contract included, behind Details. */
export function dayCard(day) {
  const summary = daySummary(day);
  const lines = dayLines(day);
  return {id: 'my-strategies-day', title: day?.session ? `The day against your trades, ${day.session}` : 'The day against your trades',
    urgency: 'info', chip: <span className="ui-chip" data-tone="mute">OWNER ONLY</span>,
    body: <div data-testid="my-strategies-day">
      {summary.length ? <>
        <FaceFacts facts={summary} label="The day: key numbers" />
        <Details summary="Details and every contract"><div data-testid="my-strategies-day-details">
          {lines.map(text => <p key={text} className="ui-small">{text}</p>)}
        </div></Details>
      </> : <p className="ui-small">{lines[0]}</p>}
    </div>};
}

/** T-3242: the page's cards in order: the live setups with an edge (Proven, Small edge), then the day card, then every other
 *  setup, each group as myStrategyOrder ranks it (live alerts on first, then the grade, stronger evidence first). */
export function myStrategyCardList(data, day) {
  if (!data || !Array.isArray(data.strategies)) return [];
  const ordered = myStrategyOrder(data.strategies);
  const top = ordered.filter(s => s.enabled && (s.grade === 'PROVEN' || s.grade === 'SMALL EDGE'));
  return [...top.map(s => strategyCard(s, data.line)), dayCard(day), ...ordered.slice(top.length).map(s => strategyCard(s, data.line))];
}
