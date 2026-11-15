// T-3650 (owner 15 Nov 2026): the AI page's training rounds. GET /ai/model/rounds on the server relays AIAD's
// mm.ai_rounds.v1 (ai/src/aiad/intelligence/model_rounds.py), which reads each round's results file. This maps it to the
// words and bar widths the cards draw: formatting only. Every number (accuracy, interval, Brier, hallucinations, whether a
// round beats the numeric reader and FAILS every time) is the server's; nothing here compares or computes a score.
import {percentOf} from '@/lib/ui-core/money.js';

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
  verdict: string | null; beats: boolean | null; }
export interface TrendPoint { id: string; title: string; tuned: string; numeric: string; fails: string; tunedPct: number | null;
  numericPct: number | null; failsPct: number | null; words: string; beats: boolean | null; }
export interface RoundsView { state: 'ok' | 'empty' | 'na'; reason: string | null; rounds: RoundCard[]; trend: TrendPoint[] }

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
    verdict: str(r.verdict_words) || str(head.words), beats: typeof head.beats_numeric_and_fails === 'boolean' ? head.beats_numeric_and_fails : null};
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
  if (!rounds.length) {
    return {state: 'empty', reason: b.configured === false ? 'the round results folder is not connected to the AI service'
      : 'no training round has written its results yet', rounds: [], trend: []};
  }
  return {state: 'ok', reason: null, rounds, trend: list(b.trend).map(trendPoint)};
}
