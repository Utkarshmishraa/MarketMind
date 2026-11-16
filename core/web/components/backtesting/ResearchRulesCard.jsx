'use client';
// T-3273 (owner 8 Nov 2026): the nightly research rule library (patterns, oscillators, crossovers, the owner's setups), each
// line's grade (Proven / Small edge / No edge / Not scored yet, on its own net after costs, with its gross edge against its
// cost and, where the library has a no-signal control, its edge over plain buying beside it: T-3256, T-3433), the cells by market type at the signal (T-3249), and where the rules fired today. One prepared read:
// GET /api/ideas/backtest/view/research-rules. The rows' words are ./research-rules (T-3231). RESEARCH, not certified: no
// idea, alert or order comes from a rule. T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): ONE card on
// Research › Results (was a tab of three cards): last night, fired today and the market-type count on its face, the
// strongest lines under them; "more" opens the other lines and the market-type table in place.
import Loading from '@/components/ui/Loading';
import {DataTable} from '@/components/ui';
import {Chip} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {percentOf} from '@/lib/ui-core/money.js';
import {researchRulesModel} from './research-rules';
import {marketCellRows, waitingCount} from './research-cells';
import own from './BacktestScreens.module.css';

export const RESEARCH_HELP = 'Every research rule runs each night on past sessions and on new ones as they arrive, graded after costs against plain buying where possible, '
  + 'also split by the market type at its signal (NIFTY trending up, range, trending down). Where a rule fired in the latest session is listed too. Research only: never an idea or an alert.';
export const FACE_ROWS = 12;
export const CELL_COLUMNS = Object.freeze(['Rule', 'Grade', 'Timeframe', 'Side', 'Market', 'Trades', 'Win %', 'A trade after costs', 'Over plain buying']);

// the one table (components/ui DataTable, stacked on a phone)
const CELL_TABLE = [
  {key: 'name', header: CELL_COLUMNS[0], render: r => <span data-testid="research-cell" data-grade={r.grade || 'NONE'} title={r.title}>{r.name}</span>},
  {key: 'grade', header: CELL_COLUMNS[1], render: r => <span className="ui-chip" data-tone={r.badge.tone}>{r.badge.word}</span>},
  {key: 'timeframe', header: CELL_COLUMNS[2]}, {key: 'side', header: CELL_COLUMNS[3]}, {key: 'market', header: CELL_COLUMNS[4]},
  {key: 'trades', header: CELL_COLUMNS[5], align: 'end'}, {key: 'win', header: CELL_COLUMNS[6], align: 'end'},
  {key: 'mean', header: CELL_COLUMNS[7], align: 'end', render: r => <span className={own.fig} data-tone={r.tone}>{r.mean}</span>},
  {key: 'edge', header: CELL_COLUMNS[8], align: 'end'}];
export function CellTable({rows}) {
  return <div data-testid="research-cells"><DataTable columns={CELL_TABLE} rows={rows} rowKey={r => r.key} label="Research rules by market type" /></div>;
}

/** The face rows: last night, the rules waiting for the next night, fired today, and the market-type split's count. */
export function researchFaceRows(v, body) {
  const waiting = waitingCount(body);
  const cells = marketCellRows(body);
  return [v.night, v.decay,
    ...(waiting ? [{key: 'rr-waiting', testId: 'research-rules-waiting', label: 'Waiting', value: `${waiting} rule${waiting === 1 ? '' : 's'}`, level: 'info',
      sentence: `${waiting} rule${waiting === 1 ? '' : 's'} did not fit tonight's time budget: they run first next night and keep their last result.`}] : []),
    ...v.firedFace,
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
  return {...base, value: lowest == null ? 'No triggers yet' : `${percentOf(lowest)} lowest agreement`,
    level: lowest != null && lowest < 0.8 ? 'watch' : 'info',
    sentence: `Research, last ${n} session${n === 1 ? '' : 's'}: ${parts.join('; ') || 'no family fired'}.`};
}

/** The one Research rules card from the research-rules read `q`. */
export function researchCard(q) {
  const body = q.data?.research_rules;
  const v = q.isError ? {state: 'na', reason: `Could not be read: ${q.error.message}`} : researchRulesModel(body ? {research_rules: body} : null);
  const base = {id: 'research-rules', title: 'Research rules', w: 2, help: RESEARCH_HELP};
  if (q.isPending || v.state === 'loading') return {...base, body: <Loading label="Loading…" lines={1} />};
  if (v.state === 'na') return {...base, state: 'na', reason: v.reason.startsWith('Could not') ? v.reason : `Could not be read: ${v.reason}`};
  const label = provenanceLabel(body?.label || 'RESEARCH', 'backtest');
  const cells = marketCellRows(body);
  const more = v.rows.slice(FACE_ROWS);
  return {...base, urgency: v.edge ? 'watch' : 'info', count: v.rows.length, provenance: label, chip: <Chip tone="info">Research</Chip>,
    body: <div data-testid="research-rules"><GlanceRows scope="research" label="Research rules" testId="research-rules-lines" rows={[...researchFaceRows(v, body), liveVsKiteRow(q.data?.live_vs_kite), ...v.rows.slice(0, FACE_ROWS)]} /></div>,
    full: more.length || cells.length ? <>
      {more.length ? <GlanceRows scope="research-more" label="More research rules" rows={more} /> : null}
      {cells.length ? <><h4 className={own.sub}>By market type</h4><CellTable rows={cells} /></> : null}
    </> : undefined,
    footer: 'Nightly · not certified · never an alert'};
}
