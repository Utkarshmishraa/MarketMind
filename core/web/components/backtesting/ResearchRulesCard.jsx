'use client';
// T-3273 (owner 8 Nov 2026): the nightly research rule library (patterns, oscillators, crossovers, the owner's setups), each
// line's grade (Proven / Small edge / No edge / Not scored yet, on its own net after costs, with its gross edge against its
// cost and, where the library has a no-signal control, its edge over plain buying beside it: T-3256, T-3433), the cells by market type at the signal (T-3249), and where the rules fired today. One prepared read:
// GET /api/ideas/backtest/view/research-rules. The rows' words are ./research-rules (T-3231). RESEARCH, not certified: no
// idea, alert or order comes from a rule. T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): ONE card on
// Research › Results (was a tab of three cards).
// T-3800 (owner 17 Nov 2026: "research list rule is too huge ... long infinite list of scroll": every one of 4,000+ fired
// signals was a face row, and "more" opened 5,000+ lines): the card's counts first (rules, lines by grade, fired, last run),
// the night's few status rows, then the lines as one browsable list (./ResearchRuleBrowser: by grade, an edge first,
// searched and filtered, a page at a time). "more" holds the fired signals grouped by rule line and the market-type table,
// each a page at a time.
import Loading from '@/components/ui/Loading';
import {DataTable, FactTiles} from '@/components/ui';
import {Chip} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {fixed, percentOf} from '@/lib/ui-core/money.js';
import {istDateWeekday} from '@/lib/ist-format';
import {firedGroups, libraryCounts, researchRulesModel, ruleLineRows} from './research-rules';
import {RULE_GROUPS, splitName} from './research-groups';
import {marketCellRows, waitingCount} from './research-cells';
import ResearchRuleBrowser, {PAGE_ROWS} from './ResearchRuleBrowser';
import own from './BacktestScreens.module.css';

export const RESEARCH_HELP = 'Every research rule runs each night on past sessions and on new ones as they arrive, graded after costs against plain buying where possible, '
  + 'also split by the market type at its signal (NIFTY trending up, range, trending down). Where a rule fired in the latest session is listed too. Research only: never an idea or an alert.';
export const CELL_COLUMNS = Object.freeze(['Rule', 'Grade', 'Timeframe', 'Side', 'Market', 'Trades', 'Win %', 'A trade after costs', 'Over plain buying']);

// the one table (components/ui DataTable, stacked on a phone), a page at a time (T-3800)
const CELL_TABLE = [
  {key: 'name', header: CELL_COLUMNS[0], render: r => <span data-testid="research-cell" data-grade={r.grade || 'NONE'} title={r.title}>{r.name}{r.detail ? <small className={own.dim} data-testid="research-cell-detail"> {r.detail}</small> : null}</span>},   // T-4290: the strategy's own name printed, a phone has no hover
  {key: 'grade', header: CELL_COLUMNS[1], render: r => <Chip tone={r.badge.tone}>{r.badge.word}</Chip>},
  {key: 'timeframe', header: CELL_COLUMNS[2]}, {key: 'side', header: CELL_COLUMNS[3]}, {key: 'market', header: CELL_COLUMNS[4]},
  {key: 'trades', header: CELL_COLUMNS[5], align: 'end'}, {key: 'win', header: CELL_COLUMNS[6], align: 'end'},
  {key: 'mean', header: CELL_COLUMNS[7], align: 'end', render: r => <span className={own.fig} data-tone={r.tone}>{r.mean}</span>},
  {key: 'edge', header: CELL_COLUMNS[8], align: 'end'}];
export function CellTable({rows}) {
  return <div data-testid="research-cells"><DataTable columns={CELL_TABLE} rows={rows} rowKey={r => r.key} label="Research rules by market type" pageSize={PAGE_ROWS} /></div>;
}

/** T-3800: the rule's kind for the list's filter (the Research rules by kind card's groups). */
export const familyOf = name => (RULE_GROUPS.find(g => g.test.test(splitName(name).base))?.title || 'Other rules');

/** T-3800: today's fired signals as ONE face row (the count; the list is under "more"), or "None". */
export function firedRow(v, body) {
  const groups = firedGroups(body?.fired);
  const n = (body?.fired || []).length;
  if (!n) return v.firedFace[0];
  const edge = groups.filter(g => g.level !== 'info').length;
  return {key: 'rr-fired', testId: 'research-rules-fired', label: 'Fired today', value: `${n.toLocaleString('en-IN')} signal${n === 1 ? '' : 's'}`,
    // T-3963 ('4105 research signals on 2026-11-16'): the day in words, the count grouped
    level: edge ? 'watch' : 'info', sentence: `${n.toLocaleString('en-IN')} research signals on ${istDateWeekday(v.session) || 'the last run'} from ${groups.length} rule line${groups.length === 1 ? '' : 's'}; `
      + `${edge} of them with an edge. Open "more" for the list. Research only: never an idea or an alert.`};
}

/** The face rows: last night, the rules waiting for the next night, fired today, and the market-type split's count. */
export function researchFaceRows(v, body) {
  const waiting = waitingCount(body);
  const cells = marketCellRows(body);
  return [v.night, v.decay,
    ...(waiting ? [{key: 'rr-waiting', testId: 'research-rules-waiting', label: 'Waiting', value: `${waiting} rule${waiting === 1 ? '' : 's'}`, level: 'info',
      sentence: `${waiting} rule${waiting === 1 ? '' : 's'} did not fit tonight's time budget: they run first next night and keep their last result.`}] : []),
    firedRow(v, body),
    {key: 'rr-market', testId: 'research-rules-market', label: 'By market type', value: cells.length ? `${cells.length} scored` : 'None scored yet', level: 'info',
      sentence: cells.length ? `${cells.length} rule lines graded separately for NIFTY trending up, range and trending down: open "more" for the table.`
        : 'No rule split by market type has been scored yet: those rules wait for the nightly time budget and show here once a night\'s run scores them.'}];
}


/** T-3593: the nightly live-vs-Kite bar check as one face row: per live stock family, the trigger on the live tick bars
 * ("fired live") against the same trigger on Kite's candles ("fires on Kite bars"). Research: nothing is changed by it. */
export function liveVsKiteRow(block) {
  const base = {key: 'rr-live-vs-kite', testId: 'research-live-vs-kite', label: 'Live vs Kite bars', level: 'info'};
  if (!block || block.state !== 'OK') return {...base, value: 'Not checked yet', sentence: block?.reason || 'The nightly live-vs-Kite bar check has not run yet.'};
  const fams = Object.values(block.families || {});
  const parts = fams.map(f => `${f.title}: fired live ${f.fired_live}, fires on Kite bars ${f.fires_on_kite}, both ${f.both} (${percentOf(f.agreement)} agree)`);
  const n = (block.sessions || []).length;
  const seen = fams.map(f => f.agreement).filter(a => a != null);
  const lowest = seen.length ? Math.min(...seen) : null;
  // T-3800 ("70% lowest agreement"): the share of signals both bar sources gave, for the family that agreed least
  return {...base, value: lowest == null ? 'No triggers yet' : `Lowest: ${percentOf(lowest)} agree`,
    level: lowest != null && lowest < 0.8 ? 'watch' : 'info',
    sentence: `Research, last ${n} session${n === 1 ? '' : 's'}: ${parts.join('; ') || 'no family fired'}.`};
}

const count = n => n.toLocaleString('en-IN');
/** T-3800: the card's counts as tiles: rules, lines scored, an edge, no edge, not scored, fired today and the last run. */
export function countFacts(c) {
  const edge = c.proven + c.small;
  return [
    // T-3800: what each count is: the library's rules (your own setups among them), lines as the nightly run counts them
    // T-3958 ('Research rules with an edge 0 of 211' on the page's tile, 'Rules 233' here): the research rules are
    // counted without your own setups, as the tile counts them; your setups are named beside the count
    {key: 'rules', label: 'Research rules', value: count(c.rules - c.mine), foot: [c.mine ? `and ${c.mine} of your setups` : '', c.failed ? `${c.failed} did not run` : ''].filter(Boolean).join(' · ') || undefined},
    {key: 'scored', label: 'Lines scored', value: `${count(c.linesScored)} of ${count(c.linesRegistered)}`},
    {key: 'edge', label: 'Lines with an edge', value: count(edge), foot: `Proven ${c.proven} · Small edge ${c.small}`, tone: edge ? 'ok' : undefined},
    {key: 'none', label: 'Lines with no edge', value: count(c.none)},
    {key: 'waiting', label: 'Lines not scored yet', value: count(c.waiting)},
    {key: 'fired', label: 'Signals today', value: count(c.fired)},
    {key: 'night', label: 'Last run', value: c.session ? istDateWeekday(c.session) : 'Not run yet', foot: c.minutes === null ? undefined : `${fixed(c.minutes, 0)} min`},
  ];
}

const FIRED_TABLE = [
  {key: 'rule', header: 'Rule', render: g => <span data-testid="research-rule-fired" title={g.sentence}><b>{g.rule}</b>{g.line ? <> <small className={own.dim}>{g.line}</small></> : null}</span>},
  {key: 'grade', header: 'Grade', render: g => <Chip tone={g.level === 'act' ? 'ok' : g.level === 'watch' ? 'watch' : 'mute'}>{g.word}</Chip>},
  {key: 'signals', header: 'Signals', align: 'end', render: g => count(g.signals)},
  {key: 'first', header: 'First', render: g => g.symbols[0] || '—'},
  {key: 'symbols', header: 'Every signal', render: g => g.symbols.join(', ')},
];

/** The one Research rules card from the research-rules read `q`. */
export function researchCard(q) {
  const body = q.data?.research_rules;
  const v = q.isError ? {state: 'na', reason: `Could not be read: ${q.error.message}`} : researchRulesModel(body ? {research_rules: body} : null);
  const base = {id: 'research-rules', title: 'Research rules', w: 2, help: RESEARCH_HELP};
  if (q.isPending || v.state === 'loading') return {...base, body: <Loading label="Loading…" lines={1} />};
  if (v.state === 'na') return {...base, state: 'na', reason: v.reason.startsWith('Could not') ? v.reason : `Could not be read: ${v.reason}`};
  const label = provenanceLabel(body?.label || 'RESEARCH', 'backtest');
  const cells = marketCellRows(body);
  const fired = firedGroups(body?.fired);
  const lines = ruleLineRows(body, familyOf);
  return {...base, urgency: v.edge ? 'watch' : 'info', count: v.rows.length, provenance: label, chip: <Chip tone="info">Research</Chip>,
    body: <div data-testid="research-rules">
      <FactTiles tiles={countFacts(libraryCounts(body))} label="Research rules in numbers" testId="research-rules-counts" />
      <GlanceRows scope="research" label="Research rules" testId="research-rules-lines" rows={[...researchFaceRows(v, body), liveVsKiteRow(q.data?.live_vs_kite)]} />
      <ResearchRuleBrowser rows={lines} />
    </div>,
    full: fired.length || cells.length ? <>
      {fired.length ? <><h4 className={own.sub}>Fired today, by rule line</h4><div data-testid="research-fired">
        <DataTable columns={FIRED_TABLE} face={['rule', 'grade', 'signals', 'first']} rows={fired} rowKey={g => g.key} label="Research signals fired today" pageSize={PAGE_ROWS} /></div></> : null}
      {cells.length ? <><h4 className={own.sub}>By market type</h4><CellTable rows={cells} /></> : null}
    </> : undefined,
    footer: 'Nightly · not certified · never an alert'};
}
