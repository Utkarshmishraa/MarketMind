// T-3774: the research notebook card on Research › Results: every rule the library tested or waits to test, searched by a word,
// with window, costs, result, grade and what comes next, in plain words; a read that failed says so, never an empty register.
// SIMULATED notebook body (the shape of core/ideas/research_notebook.py). Fails on the old code (no notebook).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {filterNotebook, notebookModel} from '../components/backtesting/notebook-model';
import {notebookCard, COLUMNS, FACE} from '../components/backtesting/NotebookCard';
import {splitColumns} from '../components/ui/DataTable';

const row = (key, title, extra = {}) => ({key, title, source: 'Research library', grade: null, grade_word: 'Not graded', window: null, scope: 'BANKNIFTY',
  timeframe: '5minute', side: 'long', costs: 'futures costs', trades: null, mean_net_pct: null, win_pct: null, verdict: 'Not graded yet.',
  next_step: null, survivorship: false, search: `${title} ${key}`.toLowerCase(), ...extra});
const NOTEBOOK = {state: 'OK', label: 'RESEARCH · NOT CERTIFIED · paper, not advice.', count: 3, counts: {Proven: 1, 'Small edge': 0, 'No edge yet': 1, 'Not graded': 1},
  holdout: {reads: 13, state: 'never read'}, gaps: ['A holdout read is recorded per program of studies, not per rule.'],
  rows: [row('A', 'Overnight drift', {grade_word: 'Proven', window: {from: '2018-01-01', to: '2024-04-25', sessions: 1556}, trades: 1200, mean_net_pct: 0.4,
      verdict: 'Proven: it passed every check the library runs.', next_step: 'Keep watching its forward sessions for decay.', decay: 'No decay warning'}),
    row('B', 'Gap fade on stocks', {grade_word: 'No edge yet', window: {from: '2018-01-01', to: '2024-04-25', sessions: 1556}, trades: 30662, mean_net_pct: -0.1,
      verdict: 'No edge found yet: do not test it again without a new reason.', next_step: 'not most neighbours>0'}),
    row('C', 'Expiry fade')]};

describe('T-3774 research notebook', () => {
  it('a row says its window, costs, result and grade in words', () => {
    const m = notebookModel({notebook: NOTEBOOK});
    expect(m.state).toBe('ok');
    expect(m.headline).toBe('3 rules: 1 proven, 1 no edge yet, 1 not graded');
    expect(m.holdout).toBe("The library's holdout (sessions kept out of every rule's development) was read 13 times so far.");
    const [a, b, c] = m.rows;
    expect(a.windowText).toBe('Jan 2018 to Apr 2024 · 1,556 sessions');
    expect([a.trades, a.netText, a.grade]).toEqual(['1,200', '+0.40 %', 'Proven']);
    expect([a.decay, m.rows[2].decay]).toEqual(['No decay warning', '']);   // a rule the monitor has not judged says nothing
    expect([b.trades, b.netText, b.grade]).toEqual(['30,662', '−0.10 %', 'No edge yet']);
    expect([c.windowText, c.trades, c.netText]).toEqual(['No data window yet', '—', '—']);
  });
  it('T-4313: a rule title has no rule id and no Holm / BH on the row; the full title stays on hover', () => {
    const fast = 'RSI(7) re-cross; NIFTY and BANKNIFTY. FAST TUNED VARIANT of OSC_RSI_30_70 (one of 15 fixed fast settings picked 8 Nov before any result; selection bias: every try counted in Holm / BH); hold 5 candles';
    const base = "Equity breakout, live signals, cash delivery buy (the family's own cost): baseline for BREAKOUT_FUT";
    const m = notebookModel({notebook: {...NOTEBOOK, rows: [row('F', fast), row('G', base)]}});
    expect(m.rows[0].title).toBe('RSI(7) re-cross; NIFTY and BANKNIFTY. A fast variant: one of 15 fixed fast settings picked 8 Nov before any result, every try counted; hold 5 candles');
    expect(m.rows[0].full).toBe(fast);
    expect(m.rows[1].title).not.toMatch(/BREAKOUT_FUT|baseline for/);
    expect(m.rows.every(r => !/OSC_|Holm|BH/.test(r.title))).toBe(true);
    const html = render(notebookCard({isPending: false, data: {notebook: {...NOTEBOOK, rows: [row('F', fast)]}}}).body);
    expect(html).toContain('FAST TUNED VARIANT of OSC_RSI_30_70');   // on hover only
  });
  it('T-3800: a long rule title is two lines on the face; the whole title opens under More (a phone has no hover)', () => {
    const long = 'MACD(5,13,5) line crosses zero: up (long), down (short); F&O stocks, day candles; by market type. A fast variant: one of 15 fixed fast settings picked 8 Nov before any result';
    const {shown, more} = splitColumns(COLUMNS, FACE);
    const full = more.find(c => c.key === 'full');
    expect(shown.map(c => c.key)).toEqual(['rule', 'n', 'net', 'grade']);
    expect(full).toBeTruthy();
    const m = notebookModel({notebook: {...NOTEBOOK, rows: [row('L', long)]}});
    expect(full.render(m.rows[0])).toBe(long);
    const face = render(shown[0].render(m.rows[0]));
    expect(face).toMatch(/class="[^"]*clampTitle/);   // the face cell carries the two-line class
  });
  it('a search keeps the rows that carry every word typed', () => {
    const m = notebookModel({notebook: NOTEBOOK});
    expect(filterNotebook(m.rows, 'gap fade').map(r => r.key)).toEqual(['B']);
    expect(filterNotebook(m.rows, 'fade').map(r => r.key)).toEqual(['B', 'C']);
    expect(filterNotebook(m.rows, '  ').length).toBe(3);
    expect(filterNotebook(m.rows, 'nothing here')).toEqual([]);
  });
  it('the card draws the register with its search, the count and the gap said; no ticket number or code', () => {
    const card = notebookCard({isPending: false, data: {notebook: NOTEBOOK}});
    expect(card).toMatchObject({id: 'research-notebook', title: 'Research notebook', count: 3});
    const html = render(card.body);
    expect(html).toContain('data-testid="notebook-search"');
    expect(html).toContain('3 rules');
    expect(html).toContain('not per rule');
    expect(html.replace(/<[^>]+>/g, ' ')).not.toMatch(/T-\d{3,}|\b[a-z]+_[a-z_]+\b/);   // the words on screen, not the class names
  });
  it('a read that failed or a library that has not run says so, never an empty register', () => {
    expect(notebookCard({isPending: false, isError: true, error: {message: 'HTTP 503'}})).toMatchObject({state: 'na', reason: 'Could not be read: HTTP 503'});
    expect(notebookCard({isPending: false, data: {notebook: {state: 'UNAVAILABLE', reason: 'the night has not run'}}}))
      .toMatchObject({state: 'na', reason: 'Could not be read: the night has not run'});
    expect(notebookModel(null).state).toBe('loading');
  });
});
