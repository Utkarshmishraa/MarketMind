// T-4033 (live 17 Nov 2026 13:57, Ideas): the top line said "Not ready 13" and the Watch group listed 13 Buy cards, but
// its head read "Watch 24": the count also held the 7 index levels and 4 watch-list names it lists, and said so nowhere.
// Fails on the old code: the head had no words for what its count is made of (no bandMix, no band-mix note).
// A fixed Ideas view, no clock, no browser, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import DeskRows from '../components/desk/DeskRows';
import {deskSections, kpiLine} from '../components/desk/desk-view-model';
import {bandMix} from '../components/desk/kinds';

const LEVEL_WHY = 'An option alert fires when a candle closes above the high or below the low of the last session.';
const idea = (i, over = {}) => ({key: `idea:W${i}`, band: 'watch', group: 'stock_option', kind: 'idea', label: `Buy SIM${i} NOV 100 CE (SIMULATED)`,
  status: 'Watch', numbers: [], why: `Waits for its own check ${i}`, idea_kind: 'stock_options', side: 'call', underlying: `SIM${i}`, ...over});
const WATCH = [
  ...Array.from({length: 11}, (_, i) => idea(i)),
  idea(11, {status: 'Paper', why: 'Paper: this rule is being measured before it alerts'}),
  idea(12, {status: 'Paper', why: 'Paper: this rule is being measured before it alerts'}),
  ...['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50', 'SENSEX', 'BANKEX'].map(root => ({key: `level:${root}`, band: 'watch',
    group: 'index_level', kind: 'level', label: root, status: 'Watch', numbers: [], why: LEVEL_WHY, idea_kind: 'index_options', side: null, underlying: root})),
  ...['SIMAAA', 'SIMBBB', 'SIMCCC', 'SIMDDD'].map(sym => ({key: `pick:${sym}`, band: 'watch', group: 'pick', kind: 'pick', label: sym, status: 'Watch',
    numbers: [], why: `CE above its level · ${sym}`, idea_kind: 'stock_options', side: 'call', underlying: sym})),
];
const ACT = Array.from({length: 6}, (_, i) => ({key: `idea:A${i}`, band: 'act', part: 'take', group: 'index_option', kind: 'idea',
  label: `Buy NIFTY NOV ${25000 + i * 100} CE (SIMULATED)`, status: 'Ready', numbers: [], idea_kind: 'index_options', side: 'call', underlying: 'NIFTY'}));
const INFO = Array.from({length: 3}, (_, i) => ({key: `lane:I${i}`, band: 'info', group: 'stock_option', kind: 'setup', label: `Buy SIMX${i} NOV 50 CE`,
  status: 'Not alerted', numbers: [], idea_kind: 'stock_options', side: 'call', underlying: `SIMX${i}`}));
// the top line as core/ideas/desk_view_kpis.py serves it for these rows (T-3825 reopened 19 Nov 2026: Watch and Info are
// the two groups, row for row; was 'Not ready 13', the idea rows alone, beside a head that read 24)
const BODY = {view: 'desk', version: 'v1', rows: [...ACT, ...WATCH, ...INFO], parts: {},
  kpis: [{key: 'take', label: 'Take now', value: '6'}, {key: 'running', label: 'Running', value: '0'},
    {key: 'watch', label: 'Watch', value: '24'}, {key: 'info', label: 'Info', value: '3'},
    {key: 'alerts', label: 'Alerts and updates recorded today', value: '442'}]};

describe('the Watch head says what its count is made of', () => {
  const sections = deskSections(BODY);
  const watch = sections.find(s => s.id === 'watch');

  it('names each kind of row, the parts add up to the head count and the top line says the same number', () => {
    expect(watch.rows).toHaveLength(24);
    expect(bandMix(watch)).toBe('13 ideas, 7 index levels, 4 watch-list names');
    const parts = bandMix(watch).split(', ').map(p => Number(p.split(' ')[0]));
    expect(parts.reduce((a, b) => a + b, 0)).toBe(watch.rows.length);
    expect(kpiLine(BODY).find(k => k.key === 'watch').text).toBe(`Watch ${watch.rows.length}`);
    expect(kpiLine(BODY).find(k => k.key === 'info').text).toBe(`Info ${sections.find(s => s.id === 'info').rows.length}`);
    expect(watch.rows.filter(r => r.kind === 'idea')).toHaveLength(parts[0]);   // and the idea cards it lists
  });

  it('draws the words in the Watch head, beside its count', () => {
    const html = render(<DeskRows sections={sections} now={0} selected={null} onSelect={() => {}} />);
    const head = html.slice(html.indexOf('data-testid="desk-band-watch"'), html.indexOf('id="desk-band-watch-rows"'));
    expect(head).toMatch(/data-field="count"[^>]*>24</);
    expect(head).toMatch(/data-testid="band-mix"[^>]*>13 ideas, 7 index levels, 4 watch-list names</);
  });

  it('a band of one kind of row, an empty band and Act now add no words', () => {
    expect(bandMix({id: 'watch', rows: WATCH.filter(r => r.kind === 'idea')})).toBe('');
    expect(bandMix({id: 'watch', rows: []})).toBe('');
    expect(bandMix(sections.find(s => s.id === 'act'))).toBe('');
    expect(bandMix(sections.find(s => s.id === 'info'))).toBe('');              // setups only
    expect(bandMix({id: 'info', rows: [...INFO, {key: 'alert:1', kind: 'alert'}, {key: 'x', kind: 'something new'}]}))
      .toBe('3 setups of today, 1 alert, 1 other row');
    const html = render(<DeskRows sections={sections} now={0} selected={null} onSelect={() => {}} />);
    const act = html.slice(html.indexOf('data-testid="desk-band-act"'), html.indexOf('id="desk-band-act-rows"'));
    expect(act).not.toContain('band-mix');
  });
});
