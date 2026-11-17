// T-3812 (owner 17 Nov 2026: "scroll pages ... gaps in ui" and "verify content on ui, many places still weird wording"):
// the Ideas page. Fails on the old code: index rows showed raw ids (NIFTYFPI, SENSEX50); the group holding the selected
// idea stayed folded; a level's case drew its levels twice (What it watches and Levels to watch) and nothing else, so
// the wide case area was mostly empty; the mood chip said "4 of 4 parts" with no word on what a part is; a group head
// said "19 waiting · Waits for ..."; a holding review grouped under "2 waiting · Research, not advice ...".
// Fixed rows (shaped as /api/ideas/desk/view serves them), fixed clock, no browser, no pixels.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {groupByReason, groupHead, moodView, rowTitle} from '../components/desk/desk-view-model.js';
import {MOOD_INDICES_KEY} from '../hooks/useMood';
import {installMiniDom} from './support/mini-dom.js';
import {readFold, writeFold} from '../lib/ui-core/viewer-prefs.js';
import {NIFTY_MOOD, STOCK_MOOD} from './fixtures/mood-insights.js';

const NOW = Date.parse('2026-11-17T08:25:00+05:30');   // Tue 17 Nov, before the open
const LEVEL = {key: 'level:NIFTY', band: 'watch', group: 'index_level', label: 'NIFTY', kind: 'level', status: 'Waits for Tue 17 Nov open',
  numbers: [{name: 'CE above', value: '25,337.60'}, {name: 'PE below', value: '25,172.10'}], underlying: 'NIFTY',
  why: 'An option alert fires when a candle closes above the high or below the low of the last session.',
  case: {why: ['A call (CE) alert fires when a NIFTY candle closes above 25,337.60, the last session\'s high.'],
    levels: [{key: 'ce', name: 'CE above', value: '25,337.60', sub: 'last session high'}], chart: {symbol: 'NIFTY'}}};
const FPI = {key: 'level:NIFTYFPI', band: 'watch', group: 'index_level', label: 'NIFTYFPI', kind: 'level', status: 'Not watched',
  numbers: [], underlying: 'NIFTYFPI', why: 'The index option alerts do not watch NIFTY FPI 150 yet, so no alert fires on it.'};
const HOLD = (account, key) => ({key, band: 'info', group: 'stock', label: 'Your holding · SHIPWAVES', kind: 'review',
  status: 'Not reviewed', numbers: [], underlying: 'SHIPWAVES', why: 'Research, not advice: no day bars stored for SHIPWAVES', account});

let createRoot;
beforeAll(async () => {
  vi.useFakeTimers({now: NOW, toFake: ['Date']});
  installMiniDom();
  const bus = new EventTarget();   // the viewer-prefs change event (the mini DOM has none)
  Object.assign(globalThis, {addEventListener: bus.addEventListener.bind(bus), removeEventListener: bus.removeEventListener.bind(bus),
    dispatchEvent: bus.dispatchEvent.bind(bus)});
  const m = new Map();
  globalThis.localStorage = {getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k)};
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; delete globalThis.localStorage; });

describe('Ideas: names and group heads in plain words', () => {
  it('an index row shows the index display name, a stock row its own label', () => {
    expect(rowTitle(FPI)).toBe('NIFTY FPI 150');
    expect(rowTitle({...FPI, label: 'SENSEX50'})).toBe('SENSEX 50');
    expect(rowTitle({...FPI, label: 'MIDCPNIFTY'})).toBe('Midcap NIFTY');
    expect(rowTitle({label: 'ITC', kind: 'pick'})).toBe('ITC');
  });

  it('rows waiting for the next open say it once; a holding review never groups as waiting', () => {
    const groups = groupByReason([{...LEVEL}, {...LEVEL, key: 'level:BANKNIFTY'}, HOLD('Account A', 'a'), HOLD('Account B', 'b')]);
    expect(groups.map(g => g.reason)).toEqual(['Waits for Tue 17 Nov open', null, null]);
    expect(groupHead(groups[0])).toBe('2 wait for Tue 17 Nov open');
    expect(groupHead({reason: 'Shared reason', rows: [1, 2]})).toBe('2 · Shared reason');
  });
});

describe('Ideas: the market mood says what it was read from', () => {
  it('the chip says the mood; the card says how many measures for an index or a stock, and which had no data', () => {
    const v = moodView(NIFTY_MOOD);
    expect(v.chip.text).toBe('Market mood: Bearish · not measured yet');   // T-3828: its record goes with it
    expect(v.chip.tone).toBe('mute');   // T-3828: never louder than the idea's own evidence
    expect(v.head).toBe('Bearish, read from 4 of the 5 measures used for an index (no data for overnight cue).');
    expect(v.parts.map(p => p.label)).toEqual(['Option positioning', 'Breadth', 'Volatility', 'Overnight cue', 'News flow']);
    expect(v.info).toContain('Information only');
    expect(moodView(STOCK_MOOD).head).toMatch(/measures used for a stock/);
    expect(moodView(null)).toBeNull();
  });
});

describe('Ideas: the selected row fills the case area and its group opens', () => {
  it('a level draws its levels once, then what fires it and its market mood (no repeated "What it watches" card)', async () => {
    const {caseCards, CASE_IDS} = await import('../components/desk/DeskView.jsx');
    const level = caseCards(LEVEL, {now: NOW, mood: {symbol: 'NIFTY', mood: NIFTY_MOOD, failed: false, loading: false}});
    // T-4056: every idea draws the same case cards; the levels are drawn once, the trade card says so in one line
    expect(level.map(c => c.id)).toEqual(CASE_IDS);
    expect(level.slice(1).map(c => c.title)).toEqual(['What fires it', 'Levels to watch', 'News at the alert', 'Market mood']);
    expect(renderToStaticMarkup(<>{level[0].body}</>)).toContain('see Levels to watch');
    // an index with no levels keeps its one card saying why, and a name with no mood says why
    const fpi = caseCards(FPI, {now: NOW, mood: {symbol: 'NIFTYFPI', mood: null, failed: false, loading: false}});
    expect(fpi.map(c => c.id)).toEqual(CASE_IDS);
    expect(fpi[0].title).toBe('What it watches');
    const html = renderToStaticMarkup(<>{fpi.map(c => <div key={c.id}>{c.body}</div>)}</>);
    expect(html).toContain('do not watch NIFTY FPI 150 yet');
    expect(html).toContain('No market mood for NIFTYFPI');
  });

  it('the band holding the selected row opens though the viewer had folded it', async () => {
    const {default: DeskRows} = await import('../components/desk/DeskRows.jsx');
    writeFold(globalThis.localStorage, 'desk-view', 'watch', false);   // the page opened on folded groups
    const client = new QueryClient();
    client.setQueryData(MOOD_INDICES_KEY, {items: [NIFTY_MOOD]});
    const sections = [{id: 'act', title: 'Act now', open: true, rows: []}, {id: 'watch', title: 'Watch', open: true, rows: [FPI, LEVEL]}];
    const el = document.createElement('div');
    const root = createRoot(el);
    const draw = () => act(() => root.render(<QueryClientProvider client={client}>
      <DeskRows sections={sections} now={NOW} selected="level:NIFTYFPI" onSelect={() => {}} /></QueryClientProvider>));
    draw();
    expect(el.querySelector('[data-testid="desk-band-watch"]').getAttribute('data-folded')).toBeNull();
    expect(readFold(globalThis.localStorage, 'desk-view', 'watch', true)).toBe(true);
    act(() => root.unmount());
  });

  it('the case head names the index by its display name', async () => {
    const {DeskCase} = await import('../components/desk/DeskView.jsx');
    const client = new QueryClient();
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><DeskCase row={FPI} now={NOW} moodSymbols={['NIFTYFPI']} /></QueryClientProvider>);
    expect(html).toContain('aria-label="NIFTY FPI 150"');
    expect(html).not.toMatch(/>NIFTYFPI </);
  });
});
