'use client';
// Owner 19 Nov 2026 ("how much money is being used for paper trading? start with 1, 2, 3, 4, 5 lakh; initially, when
// automated trading starts, I will start with 1 lakh"): the card that says what the stored paper ideas would have made
// in rupees on each capital. A Capital selector (1-5 lakh), the table of every capital (by the risk rule: lots from a
// risk budget, and apart, one lot of everything) and, in the popup, the chosen capital by idea type and by instrument.
// Used by Research > Paper (./PaperBoard) and by the Trades day review (the hook returns one card). Formatting only
// (./paper-capital): every figure and skip reason comes from the server (GET /api/ideas/paper-capital). PAPER / SIMULATED.
import Loading from '@/components/ui/Loading';
import {useState} from 'react';
import {Chip, ChoiceChips, DataTable, DetailPanel} from '@/components/ui';
import {usePaperCapital} from '@/hooks/usePaperLedger';
import {fixed, sentenceMoney} from '@/lib/ui-core/money.js';
import {CAPITAL_HELP, CAPITAL_TITLE, PAPER_CAPITAL_LABEL, capitalChoices, capitalLabel, capitalView} from './paper-capital';
import own from './PaperToday.module.css';
import fig from '@/components/backtesting/BacktestScreens.module.css';

/** What the table says, in one sentence: the result follows how many ideas a capital takes and what they cost, not the capital. */
export const CAPITAL_READING = 'More capital takes more ideas, winners and losers alike: read each row by ideas taken.';
const DEFAULT_CAPITAL = 100000;   // the owner's first real capital (config/paper_capital.yaml default_rupees)
const col = (key, header, render, extra = {}) => ({key, header, label: typeof header === 'string' ? header : key, render, align: extra.align, ...extra});

const SCENARIO_COLUMNS = [
  col('capital', 'Capital', r => <b>{r.label}</b>),
  col('taken', 'Ideas a day', r => r.risk.perSession, {align: 'end', label: 'Ideas taken a day (risk rule)'}),
  col('net', 'After costs', r => <span className={fig.fig} data-tone={r.risk.netTone}>{r.risk.net}</span>, {align: 'end', label: 'After costs (risk rule)'}),
  col('ret', 'Return', r => <span className={fig.fig} data-tone={r.risk.netTone}>{r.risk.ret}</span>, {align: 'end', label: 'Return (risk rule)'}),
  col('wins', 'Win rate', r => r.risk.winRate, {align: 'end', label: 'Win rate (risk rule)'}),
  col('fall', 'Booked drawdown', r => r.risk.fall, {align: 'end', label: 'Booked drawdown (risk rule)'}),
  col('month', 'About a month', r => <span className={fig.fig} data-tone={r.risk.netTone}>{r.risk.month}</span>, {align: 'end', label: 'About a month (risk rule)'}),
  col('oneNet', '1 lot each', r => <span className={fig.fig} data-tone={r.oneLot.netTone}>{r.oneLot.net}</span>, {align: 'end', label: 'After costs, 1 lot of every idea'}),
  col('oneFall', 'Drawdown, 1 lot each', r => r.oneLot.fall, {align: 'end', label: 'Booked drawdown, 1 lot of every idea'}),
];
const FACE = ['capital', 'taken', 'net', 'ret', 'oneNet'];

const FAMILY_COLUMNS = [
  col('title', 'Idea type', r => r.title),
  col('taken', 'Taken', r => `${r.taken} of ${r.ideas}`, {align: 'end'}),
  col('lots', 'Size', r => r.lots),
  col('net', 'After costs', r => <span className={fig.fig} data-tone={r.tone}>{r.net}</span>, {align: 'end'}),
  col('ret', 'Return', r => <span className={fig.fig} data-tone={r.tone}>{r.ret}</span>, {align: 'end'}),
  col('wins', 'Win rate', r => r.winRate, {align: 'end'}),
  col('fall', 'Booked drawdown', r => r.fall, {align: 'end'}),
  col('worst', 'Worst day', r => r.worst),
  col('skips', 'Not taken', r => r.skips.join(' · ') || '—'),
];
const INSTRUMENT_COLUMNS = [
  col('name', 'Instrument', r => r.name),
  col('ideas', 'Ideas', r => r.ideas, {align: 'end'}),
  col('lot', 'Lot', r => <>{r.lot}{r.lotCheck ? <> <Chip tone="act">{r.lotCheck}</Chip></> : null}</>),
  col('cost', 'One lot costs', r => r.cost, {align: 'end'}),
  col('risk', 'One lot risks', r => r.risk, {align: 'end', label: 'One lot risks at its stop'}),
  col('needs', 'Capital it fits', r => r.needs, {align: 'end', label: 'Capital where one lot fits the risk budget'}),
  col('passes', 'Ideas that fit', r => r.passes, {align: 'end', label: 'Ideas that fit this capital'}),
];

function Table({label, columns, rows, face}) {
  return <DataTable label={label} columns={columns} rows={rows} rowKey={r => r.key} face={face} pageSize={10} />;
}

const COMPARISON_COLUMNS = [
  col('name', 'Paper policy', r => r.name),
  col('wins', 'Wins', r => r.taken ? `${r.wins} of ${r.taken} (${fixed(100 * r.wins / r.taken, 1)}%)` : '—', {align: 'end'}),
  col('profitFactor', 'Profit factor', r => Number.isFinite(r.profit_factor) ? fixed(r.profit_factor, 2) : '—', {align: 'end'}),
  col('net', 'After costs', r => sentenceMoney(r.net_rupees, {sign: true}), {align: 'end'}),
  col('drawdown', 'Booked drawdown', r => `${fixed(r.max_drawdown_pct, 2)}%`, {align: 'end'}),
];

function PullbackComparison({comparison}) {
  if (!comparison?.baseline || !comparison?.shortlist) return null;
  const rows = [
    {key: 'baseline', name: 'Existing replay', ...comparison.baseline},
    {key: 'shortlist', name: 'Pullback shortlist', ...comparison.shortlist},
  ];
  const unpriced = comparison.shortlist.skipped?.NOT_PRICED ?? 0;
  return <section aria-label="Rising-market pullback shortlist">
    <h3 className={fig.sub}>Rising-market pullback shortlist</h3>
    <p className={own.line}>Up to {comparison.max_candidates_per_session} candidates per session in recorded entry order.
      {unpriced > 0 ? ` The replay skipped ${unpriced} unpriced candidate${unpriced === 1 ? '' : 's'}.` : ''}</p>
    <Table label="Paper shortlist and baseline" columns={COMPARISON_COLUMNS} rows={rows} />
    <p className={own.line}>{comparison.limitations}</p>
  </section>;
}

/** The popup: the chosen capital by idea type and by instrument, with what was not taken and why. */
function Detail({view, comparison}) {
  return <div data-testid="paper-capital-detail">
    <DetailPanel label={`Paper on ${view.capitalText}`}
      tiles={[{key: 'net', label: 'After costs', value: view.total.net, foot: `${view.total.taken} of ${view.total.ideas} ideas taken`, tone: view.total.netTone},
        {key: 'ret', label: 'Return', value: view.total.ret, foot: view.window},
        {key: 'wins', label: 'Win rate after costs', value: view.total.winRate, foot: view.total.winSample},
        {key: 'mean', label: 'Mean net per entry', value: view.total.meanNet},
        {key: 'fall', label: 'Booked drawdown', value: view.total.fall, foot: view.total.worst}]}
      why={<><Chip tone="dec">{PAPER_CAPITAL_LABEL}</Chip> {view.rules[0]}</>}
      rows={[{key: 'sizing', label: 'Size', value: view.rules[1]}, {key: 'limits', label: 'Limits', value: view.rules[2]},
        {key: 'skips', label: 'Not taken', value: view.total.skips?.join(' · ') || null}, {key: 'slip', label: 'Slippage', value: view.slippage}]} />
    <PullbackComparison comparison={comparison} />
    <h3 className={fig.sub}>By idea type, {view.capitalText}</h3>
    <Table label="Paper by idea type on this capital" columns={FAMILY_COLUMNS} rows={view.families} face={['title', 'taken', 'net', 'skips']} />
    <h3 className={fig.sub}>By instrument: what one lot costs and risks</h3>
    <Table label="One lot of each instrument against the risk budget" columns={INSTRUMENT_COLUMNS} rows={view.instruments}
      face={['name', 'risk', 'needs', 'passes']} />
    <p className={own.line}>{view.rules[0]}.{view.tooBig ? ` ${view.tooBig} of ${view.total.ideas} ideas risk more in one lot than this, so they are not taken.` : ''}</p>
    <p className={own.line}>1 lot each = one lot of every idea, whatever it risks, when the cash is there.</p>
    <p className={own.line}>Still-open ideas are skipped. Drawdown uses booked exits and excludes moves while positions are open.</p>
    {/* T-4313 item 5 (live 20 Nov: the result got worse with more capital, 4 lakh beat 5 lakh on 1 lot each): what the table says */}
    <p className={own.line} data-testid="paper-capital-reading">{CAPITAL_READING}</p>
    <p className={own.line}>{view.note}</p>
  </div>;
}

/** The card: Capital selector, the scenarios table, the honest labels. `hook` seam for the Trades day review. */
export function usePaperCapitalCard() {
  const [capital, setCapital] = useState(DEFAULT_CAPITAL);
  const read = usePaperCapital(capital);
  const view = capitalView(read.data);
  if (read.error && !read.data) return {id: 'paper-capital', title: CAPITAL_TITLE, state: 'na', reason: `Paper on a capital unavailable: ${read.error?.message || 'Request failed'}`};
  if (read.data && !view) return {id: 'paper-capital', title: CAPITAL_TITLE, state: 'na', reason: read.data.reason || 'No paper history to replay yet.'};
  if (!view) return {id: 'paper-capital', title: CAPITAL_TITLE, w: 2, provenance: PAPER_CAPITAL_LABEL, urgency: 'info', calm: true, help: CAPITAL_HELP,
    body: <Loading label="Replaying paper ideas…" lines={2} />};
  // T-4292 (live 20 Nov: pressing '2 lakh' replaced the buttons with 'Replaying paper ideas…' for 7 s): the answer of the capital
  // before stays on the card, greyed, named by ITS capital, while the chosen one is replayed
  const updating = view.capital !== capital;
  const choices = capitalChoices(read.data, capital).map(c => ({id: String(c.rupees), label: c.label}));
  return {id: 'paper-capital', title: CAPITAL_TITLE, w: 2, provenance: PAPER_CAPITAL_LABEL, urgency: 'info', calm: true, help: CAPITAL_HELP,
    count: view.rows.length || null,
    // T-2532 glance rows (owner 31 Oct): every face element is a few words; the sentences are in the popup
    body: <div data-testid="paper-capital-card">
      <ChoiceChips label="Capital" testId="paper-capital-selector" choices={choices} value={String(capital)} onChoose={id => setCapital(Number(id))} />
      {updating ? <p className={own.line} data-testid="paper-capital-updating" role="status">Replaying {capitalLabel(capital)}; the figures below are for {view.capitalText}.</p> : null}
      <div className={updating ? own.updating : undefined} data-updating={updating ? '' : undefined}>
      <p className={own.line} data-testid="paper-capital-summary">{view.capitalText}: <b className={fig.fig} data-tone={view.total.netTone}>{view.total.net}</b> ({view.total.ret}) <Chip tone="dec" title={`${PAPER_CAPITAL_LABEL}. No order was placed.`}>Simulated</Chip></p>
      <p className={own.line} data-testid="paper-capital-budget"><span>Risk per trade {view.budget}</span> <span className={own.dim}>{view.total.taken} of {view.total.ideas} ideas</span></p>
      <Table label="Paper result by capital" columns={SCENARIO_COLUMNS} rows={view.rows} face={FACE} />
      </div>
    </div>,
    footer: 'Risk rule vs 1 lot each, after costs',
    detail: <Detail view={view} comparison={read.data.pullback_comparison} />};
}
