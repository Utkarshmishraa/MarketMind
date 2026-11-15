// T-3650 (owner 15 Nov 2026): the AI page's training rounds. GET /ai/model/rounds on the server relays AIAD's
// mm.ai_rounds.v1 (ai/src/aiad/intelligence/model_rounds.py), which reads each round's results file. This maps it to the
// words and bar widths the cards draw: formatting only. Every number (accuracy, interval, Brier, hallucinations, whether a
// round beats the numeric reader and FAILS every time) is the server's; nothing here compares or computes a score.
import {percentOf, fixed as shared} from '@/lib/ui-core/money.js';

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Rec) : {});
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const NOT_SCORED = 'not scored';

/** A reader's row on one setup: its accuracy bar (0-100 % of the track) and the interval whisker. */
export interface ReaderBar { reader: string; words: string; value: string; barPct: number | null; lowPct: number | null; highPct: number | null;
  brier: string | null; tuned: boolean; }
export interface SetupBlock { setup: string; words: string; n: number | null; bars: ReaderBar[] }
export interface RoundCard { id: string; title: string; label: string; rows: Array<{label: string; value: string}>; setups: SetupBlock[];
  verdict: string | null; beats: boolean | null; review: ReviewView | null; }
/** T-3655: one set's actual class mix and every reader's matrix, recalls, Brier and skill (the server's review block). */
export interface ReviewSetup { setup: string; words: string; classes: string; readers: LiveReader[] }
export interface ReviewView { label: string; setups: ReviewSetup[]; facts: Array<{label: string; value: string}>;
  locked: Array<{name: string; words: string; setups: ReviewSetup[]}> }
export interface TrendPoint { id: string; title: string; tuned: string; numeric: string; fails: string; tunedPct: number | null;
  numericPct: number | null; failsPct: number | null; words: string; beats: boolean | null; }
export interface RoundsView { state: 'ok' | 'empty' | 'na'; reason: string | null; rounds: RoundCard[]; trend: TrendPoint[];
  live?: LiveView | null }

const READER_WORDS: Record<string, string> = {'tuned model': 'Tuned model', 'base model': 'Base model', 'numeric reader': 'Numeric reader',
  'fails every time': "Says 'fails' every time"};
const share = (v: unknown): number | null => (num(v) === null ? null : Math.round((v as number) * 1000) / 10);

function bar(raw: unknown): ReaderBar {
  const r = rec(raw);
  const iv = list(r.interval);
  const reader = str(r.reader) || 'reader';
  const value = num(r.accuracy) === null ? 'not scored'
    : `${percentOf(r.accuracy, 0, NOT_SCORED)} right${iv.length === 2 ? ` (range ${percentOf(iv[0], 0, NOT_SCORED)} to ${percentOf(iv[1], 0, NOT_SCORED)})` : ''}${num(r.n) !== null ? ` of ${r.n}` : ''}`;
  return {reader, words: READER_WORDS[reader] || reader, value, barPct: share(r.accuracy), lowPct: iv.length === 2 ? share(iv[0]) : null,
    highPct: iv.length === 2 ? share(iv[1]) : null, brier: num(r.brier) === null ? null : (r.brier as number).toFixed(3), tuned: reader === 'tuned model'};
}

function hallucinationWords(h: unknown): string | null {
  const m = rec(h);
  const tuned = num(m['tuned model']);
  if (tuned === null) return null;
  const base = num(m['base model']);
  return `${tuned} by the tuned model${base !== null ? `, ${base} by the base model` : ''}`;
}

function roundCard(raw: unknown): RoundCard {
  const r = rec(raw);
  const head = rec(r.headline);
  const minutes = num(r.minutes);
  const rows = [
    {label: 'Data', value: str(r.data_words) || 'not recorded'},
    {label: 'Settings', value: str(r.settings_words) || 'not recorded'},
    {label: 'Time', value: minutes === null ? 'not recorded' : `${minutes} min of training`},
    {label: 'Tested on', value: str(r.test_set_words) || 'not recorded'},
  ];
  const h = hallucinationWords(r.hallucinations);
  rows.push({label: 'Invented figures', value: h ?? 'not checked in this round'});
  const gate = rec(r.gate);
  if (str(gate.words)) rows.push({label: 'Automatic check', value: str(gate.words) as string});
  return {id: str(r.id) || 'round', title: str(r.title) || str(r.id) || 'Round', label: str(r.label) || 'AI', rows,
    setups: list(r.setups).map((s) => {
      const b = rec(s);
      const bars = list(b.readers).map(bar);
      return {setup: str(b.setup) || '', words: str(b.words) || str(b.setup) || '', n: num(rec(list(b.readers)[0]).n), bars};
    }),
    verdict: str(r.verdict_words) || str(head.words), beats: typeof head.beats_numeric_and_fails === 'boolean' ? head.beats_numeric_and_fails : null,
    review: reviewView(r.review, Object.fromEntries(list(r.setups).map((x) => [str(rec(x).setup) || '', str(rec(x).words) || ''])))};
}

const READER_TITLES: Record<string, string> = {...READER_WORDS, 'base rate': 'Base rate'};

function reviewSetups(raw: unknown, names: Record<string, string>): ReviewSetup[] {
  return Object.entries(rec(raw)).map(([g, v]) => {
    const c = rec(v);
    const n = num(c.n);
    return {setup: g, words: names[g] || (g === 'overall' ? 'All setups' : g.replace(/_/g, ' ')),
      classes: n === null ? NOT_SCORED : `${n} items: ${num(c.holds) ?? 0} held, ${num(c.fails) ?? 0} failed (${percentOf(c.hold_share, 0, NOT_SCORED)} held); `
        + `the set's own hold share every time scores Brier ${scoreText(c.prevalence_brier)}`,
      // skill to 3 decimals: a round's skill sits near zero, and 2 decimals would show -0.004 as 0.00
      readers: Object.entries(rec(c.readers)).map(([r, cell]) => ({...liveReader(READER_TITLES[r] || r, cell), skill: scoreText(rec(cell).skill, 3)}))};
  });
}

/** T-3655: the round's outside-review block -> words; null for a round without one. Formatting only: the server counts. */
export function reviewView(raw: unknown, names: Record<string, string> = {}): ReviewView | null {
  const v = rec(raw);
  if (!Object.keys(v).length) return null;
  const facts: Array<{label: string; value: string}> = [];
  const words = (k: string) => str(rec(v[k]).words);
  const samples = words('samples'), source = words('label_source');
  if (samples) facts.push({label: 'Sample sizes', value: samples});
  if (source) facts.push({label: 'Where the label comes from', value: source});
  const c = rec(v.track_c);
  if (str(c.words)) {
    facts.push({label: 'Track C alerts', value: `${str(c.words)} Rule: ${str(c.rule) || 'not recorded'}.`});
    const parts = Object.entries(rec(rec(c.practice).per_setup)).map(([s, b]) => `${s} ${num(rec(b).unique_opportunities) ?? 0} of `
      + `${num(rec(b).raw_alerts) ?? 0} (${percentOf(rec(b).target_first_share, 0, NOT_SCORED)} reached the target first)`);
    if (parts.length) facts.push({label: 'Track C practice by setup', value: `Unique of raw: ${parts.join('; ')}.`});
    if (str(c.regime_words)) facts.push({label: 'Track C by regime', value: `${str(c.regime_words)}.`});
  }
  return {label: str(v.label) || 'outside review figures', setups: reviewSetups(v.setups, names), facts,
    locked: Object.values(rec(v.locked)).map((l) => ({name: str(rec(l).name) || 'locked read', words: str(rec(l).words) || '',
      setups: reviewSetups(rec(l).setups, names)}))};
}

function trendPoint(raw: unknown): TrendPoint {
  const t = rec(raw);
  return {id: str(t.id) || '', title: str(t.title) || str(t.id) || '', tuned: percentOf(t.accuracy, 0, NOT_SCORED), numeric: percentOf(t.numeric_accuracy, 0, NOT_SCORED),
    fails: percentOf(t.fails_accuracy, 0, NOT_SCORED), tunedPct: share(t.accuracy), numericPct: share(t.numeric_accuracy), failsPct: share(t.fails_accuracy),
    words: str(t.words) || '', beats: typeof t.beats_numeric_and_fails === 'boolean' ? t.beats_numeric_and_fails : null};
}

/** The server's answer -> the cards. An AI-off answer ({state: 'unavailable', detail}) says why; no rounds says so. */
export function roundsView(body: unknown): RoundsView {
  const b = rec(body);
  if (!Array.isArray(b.rounds)) {
    return {state: 'na', reason: str(b.detail) || 'the AI service did not answer', rounds: [], trend: []};
  }
  const rounds = b.rounds.map(roundCard);
  const live = liveView(b);
  if (!rounds.length) {
    return {state: 'empty', reason: b.configured === false ? 'the round results folder is not connected to the AI service'
      : 'no training round has written its results yet', rounds: [], trend: [], live};
  }
  return {state: 'ok', reason: null, rounds, trend: list(b.trend).map(trendPoint), live};
}

// T-3656 (owner 16 Nov 2026): the research predictor's rolling LIVE figures (ai alert_research mm.ai_live_research.v1), kept
// apart from the historical round results above. Formatting only: every count and score is the server's.
export interface LiveReader { reader: string; n: number | null; accuracy: string; balanced: string; holdRecall: string; failRecall: string;
  brier: string; prevalenceBrier: string; skill: string; confusion: string | null }
export interface LiveGroup { group: string; words: string; readers: LiveReader[] }
export interface LiveDefinition { definition: string; words: string; provisional: boolean; own: boolean; groups: LiveGroup[] }
export interface LiveView { label: string; mode: string; model: string; evaluatedAt: string; counts: Array<{label: string; value: string}>;
  definitions: LiveDefinition[] }

const DEFINITION_WORDS: Record<string, string> = {first_target_before_stop: 'First target before the stop',
  net_after_costs: 'Ended above costs (net after costs)', line_held_day: 'The line held the day (20 EMA touches)'};
const COUNT_WORDS: Array<[string, string]> = [['raw_alerts', 'Raw alerts'], ['unique_opportunities', 'Unique opportunities'],
  ['duplicates', 'Duplicates'], ['resolved', 'Resolved'], ['unresolved', 'Not resolved yet'], ['ai_scored', 'Scored by the AI']];
const scoreText = (v: unknown, d = 3): string => (num(v) === null ? NOT_SCORED : shared(v as number, d));

function groupWords(g: string): string {
  if (g === 'overall') return 'All alerts';
  const [kind, name] = g.split(':');
  return kind === 'market' ? `${name === 'index' ? 'Index' : 'Stock'} alerts` : `Setup ${name || g}`;
}

function liveReader(reader: string, raw: unknown): LiveReader {
  const c = rec(raw);
  const m = rec(c.confusion);
  return {reader, n: num(c.n), accuracy: percentOf(c.accuracy, 0, NOT_SCORED), balanced: percentOf(c.balanced_accuracy, 0, NOT_SCORED),
    holdRecall: percentOf(c.hold_recall, 0, NOT_SCORED), failRecall: percentOf(c.fail_recall, 0, NOT_SCORED), brier: scoreText(c.brier),
    prevalenceBrier: scoreText(c.prevalence_brier), skill: scoreText(c.skill, 2),
    confusion: num(c.n) ? `said hold: ${num(m.said_hold_held) ?? 0} held, ${num(m.said_hold_failed) ?? 0} failed; said fail: `
      + `${num(m.said_fail_held) ?? 0} held, ${num(m.said_fail_failed) ?? 0} failed` : null};
}

/** The server's live block -> the live card; null when the service has none yet. */
export function liveView(body: unknown): LiveView | null {
  const l = rec(rec(body).live);
  if (l.schema !== 'mm.ai_live_research.v1') return null;
  const counts = rec(l.counts);
  return {label: str(l.label) || 'RESEARCH ONLY - NOT A TRADING SIGNAL', mode: str(l.mode) || '', model: str(l.model) || '',
    evaluatedAt: str(l.evaluated_at) || 'not evaluated yet',
    counts: COUNT_WORDS.map(([k, label]) => ({label, value: num(counts[k]) === null ? '0' : String(counts[k])})),
    definitions: Object.entries(rec(l.definitions)).map(([d, raw]) => {
      const def = rec(raw);
      return {definition: d, words: DEFINITION_WORDS[d] || d, provisional: def.provisional === true, own: d === l.own_definition,
        groups: Object.entries(rec(def.groups)).map(([g, gr]) => ({group: g, words: groupWords(g),
          readers: [liveReader('AI research predictor', rec(gr).ai), liveReader('Numeric reader', rec(gr).numeric)]}))};
    })};
}
