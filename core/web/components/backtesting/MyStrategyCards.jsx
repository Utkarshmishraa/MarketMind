'use client';
// T-3144 (owner decision 6 Nov 2026): Research > My strategies: one card per live setup, what it is, how it is doing going forward and
// the research figure beside it. The server counts every figure (GET /api/ideas/backtest/view/my-strategies: the paper ledger after each close, real
// quotes only); only a signal's move is worked out here, from its own entry and exit. Owner only. Nothing here approves or orders anything.
// T-3242 (owner 8 Nov 2026): each card's face is a headline, badges and a few numbers (my-strategy-model.js); the sentences
// below fold into one Details, and the cards come live-with-an-edge first. T-3404: one card, one table row per setup; a
// row's name opens its whole record in the drawer.
import Loading from '@/components/ui/Loading';
import {plainText} from '@/lib/plain-words';
import {useDrawer} from '@/components/ui/Drawer';
import {SwitchButton} from './StrategySwitches';
import {alertMode, moneyOrWait, myStrategyOrder, strategyFace} from './my-strategy-model';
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
    <Chip tone="info" title={plainText(s.paper_only)}>Paper only</Chip>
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
export const MY_COLUMNS = Object.freeze(['Setup', 'Verdict', 'Win rate', 'Success ratio', 'Live alerts', 'Caveats']);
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
        <span title={rec.source || undefined}>{rec.win}</span>, rec.ratio,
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
  const base = {id: 'my-strategies', title: 'Your setups', w: 2, lead: true, help: MY_HELP};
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
    footer: `${today} idea${today === 1 ? '' : 's'} today`};
}
