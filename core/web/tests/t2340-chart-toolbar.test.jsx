// T-2340 (owner 29 Oct 23:05): the Charts layout redesign. The index picker and the stock / option search sit in ONE bar
// above the charts (out of the left menu); each pane of a paired chart names its contract and underlying in a title that
// wraps and is never cut; every line, pane and level is its own on / off switch in one toolbar, kept per viewer
// (lib/ui-core/viewer-prefs.js); the old More menu is gone. Behaviour and CSS rules only, never pixels. Every candle,
// idea and contract below is SIMULATED. Fails on the old code: the rail held the indices and the search, the switches sat
// in a More popover, the toolbar title was cut with an ellipsis, and the switches were stored in three loose keys.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderWithQuery as render} from './support/render-query';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {resolveView} from '../components/chart/model.js';
import {indexPicks, railSections} from '../components/chart/rail-model.js';
import {resolvePair} from '../components/chart/pairing.js';
import {CHART_INDICATORS} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS} from '../lib/chart-history.js';
import {SHOW_DEFAULT} from '../components/chart/display.js';
import {
  TOOLBAR_GROUPS, chartToggleDefaults, flipToggle, learnNotes, readChartToggles, toolbarButtons, writeChartToggles,
} from '../components/chart/toolbar-model.js';
import {TOGGLE_KEY} from '../lib/ui-core/viewer-prefs.js';
import {whyTexts} from '../components/chart/teaching.js';
import {configContext} from './support/config-context.js';

const web = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(web, rel), 'utf8');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const D = '2026-10-08';
const sec = hms => Math.floor(Date.parse(`${D}T${hms}+05:30`) / 1000);
const candles = Array.from({length: 30}, (_, i) => ({time: sec('09:15:00') + i * 300, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 1000}));
const memory = () => {
  const store = new Map();
  return {store, getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v)};
};

function viewProps(view, extra = {}) {
  const t = chartToggleDefaults();
  const d = deriveChart({payload: {symbol: view.chartSymbol, candles, source: 'kite', levels: {}, is_index: view.indexSeries}, timeframe: '5minute',
    nowSec: sec('11:47:00'), config, view, groupsOn: t.groupsOn});
  const noop = () => {};
  return {d, view, sections: railSections({positions: []}), indices: indexPicks(), selectedKey: '', range: '1D', timeframe: '5minute', ...t, loading: false, note: '',
    readout: '', showTable: false, symbolIdeas: [], stockValue: '', onSelect: noop, onStockChange: noop, onStockSubmit: noop, onRange: noop,
    onTimeframe: noop, onRefresh: noop, onFocusLevel: noop, onToggleTable: noop, onToggle: noop, chartSlot: <div />, ...extra};
}

describe('T-2340 the toolbar model: one independent switch per line, pane and level', () => {
  it('offers every indicator, every level group (the idea group rides on core levels) and every show group exactly once', () => {
    const keys = TOOLBAR_GROUPS.flatMap(g => g.items.map(b => `${b.kind}:${b.id}`));
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys.filter(k => k.startsWith('ind:')).map(k => k.slice(4)).sort()).toEqual(CHART_INDICATORS.map(i => i.id).sort());
    expect(keys.filter(k => k.startsWith('group:')).map(k => k.slice(6)).sort()).toEqual(LEVEL_GROUPS.filter(g => g.id !== 'idea').map(g => g.id).sort());
    expect(keys.filter(k => k.startsWith('show:')).map(k => k.slice(5)).sort()).toEqual(Object.keys(SHOW_DEFAULT).sort());
    // T-2507 (design 8.2): about 20 switches grouped in three menus
    expect(TOOLBAR_GROUPS.map(g => g.label)).toEqual(['Lines', 'Indicators', 'Options lines']);
  });

  it('a press flips that switch only; each button says whether it is on and why it cannot draw', () => {
    const base = chartToggleDefaults();
    const next = flipToggle(base, 'group', 'trend');
    expect(next.groupsOn.trend).toBe(!base.groupsOn.trend);
    expect({...next.groupsOn, trend: base.groupsOn.trend}).toEqual(base.groupsOn);
    expect(next.indOn).toBe(base.indOn);
    expect(next.show).toBe(base.show);
    expect(flipToggle(flipToggle(base, 'ind', 'rsi14'), 'ind', 'rsi14').indOn).toEqual(base.indOn);
    const items = toolbarButtons(base, {indexSeries: true}).flatMap(g => g.items);
    const vwap = items.find(b => b.key === 'ind:vwap');
    expect(vwap).toMatchObject({on: true, pressed: false, reason: 'indices have no traded volume'});
    expect(items.find(b => b.key === 'ind:ema20')).toMatchObject({on: true, pressed: true, reason: '', title: 'EMA 20: on, press to hide'});
    expect(items.find(b => b.key === 'ind:rsi14')).toMatchObject({on: false, pressed: false, title: 'RSI 14: off, press to show'});
    const few = toolbarButtons(base, {rules: {other: {ok: false, reason: 'needs 20 closed candles'}, volume: {ok: true}, vwap: {ok: true}}}).flatMap(g => g.items);
    expect(few.find(b => b.key === 'ind:ema50').reason).toBe('needs 20 closed candles');
    expect(few.find(b => b.key === 'ind:volume').reason).toBe('');
    expect(few.find(b => b.key === 'group:prev').reason).toBe('');   // a level group never depends on the indicator rules
  });

  it('keeps the switches per viewer in the one viewer store; a blocked, garbled or retired entry falls back to the defaults', () => {
    const storage = memory();
    expect(readChartToggles(storage)).toEqual(chartToggleDefaults());
    const mine = flipToggle(flipToggle(flipToggle(chartToggleDefaults(), 'ind', 'vwap'), 'group', 'swing'), 'show', 'sessions');
    expect(writeChartToggles(storage, mine)).toBe(true);
    expect(JSON.parse(storage.store.get(TOGGLE_KEY)).chart).toMatchObject({'ind:vwap': false, 'group:swing': false, 'show:sessions': false});
    expect(readChartToggles(storage)).toEqual(mine);
    // a retired switch and a non-boolean value stored earlier never reach the page
    storage.store.set(TOGGLE_KEY, JSON.stringify({chart: {'ind:vwap': 'no', 'show:levels': false, 'group:trend': false}}));
    const back = readChartToggles(storage);
    expect(back.indOn.vwap).toBe(true);
    expect(back.groupsOn.trend).toBe(false);
    expect('levels' in back.show).toBe(false);
    storage.store.set(TOGGLE_KEY, '{not json');
    expect(readChartToggles(storage)).toEqual(chartToggleDefaults());
    const blocked = {getItem: () => { throw new Error('SecurityError'); }, setItem: () => { throw new Error('SecurityError'); }};
    expect(readChartToggles(blocked)).toEqual(chartToggleDefaults());
    expect(writeChartToggles(blocked, mine)).toBe(false);
    // the store is shared: another scope is left alone
    storage.store.set(TOGGLE_KEY, JSON.stringify({other: {a: true}}));
    writeChartToggles(storage, mine);
    expect(JSON.parse(storage.store.get(TOGGLE_KEY)).other).toEqual({a: true});
  });

  it('stores only changes from the new defaults and migrates old default-only values once', () => {
    const storage = memory();
    const defaults = chartToggleDefaults();
    expect(readChartToggles(storage)).toEqual(defaults);
    expect(storage.store.has(TOGGLE_KEY)).toBe(false);   // a plain read saves no switch state

    const ema50On = flipToggle(defaults, 'ind', 'ema50');
    writeChartToggles(storage, ema50On);
    expect(JSON.parse(storage.store.get(TOGGLE_KEY)).chart).toEqual({'ind:ema50': true});
    expect(readChartToggles(storage)).toEqual(ema50On);  // marker prevents treating this as an old default

    const old = chartToggleDefaults();
    old.indOn = {...old.indOn, ema9: true, ema50: true, volume: true};
    const flatOld = Object.fromEntries(TOOLBAR_GROUPS.flatMap(g => g.items.map(b => {
      const key = {ind: 'indOn', group: 'groupsOn', show: 'show', oi: 'oiOn'}[b.kind];
      return [`${b.kind}:${b.id}`, old[key][b.id]];
    })));
    storage.store.set(TOGGLE_KEY, JSON.stringify({chart: flatOld}));
    expect(readChartToggles(storage)).toEqual(defaults);
    expect(JSON.parse(storage.store.get(TOGGLE_KEY)).chart).toEqual({});

    flatOld['ind:ema20'] = false;  // an old non-default choice survives, even with old defaults removed
    storage.store.set(TOGGLE_KEY, JSON.stringify({chart: flatOld}));
    expect(readChartToggles(storage).indOn.ema20).toBe(false);
    expect(JSON.parse(storage.store.get(TOGGLE_KEY)).chart).toEqual({'ind:ema20': false});
  });

  it('the old preference keys and helpers are deleted (one store, no second copy)', () => {
    const page = read('components/chart/ChartsPage.jsx');
    expect(page).not.toMatch(/core\.chart\.v2\.|loadMergedPreference|loadShow|saveShow/);
    expect(read('components/chart/display.js')).not.toMatch(/SHOW_KEY|localStorage/);
    expect(page).toMatch(/readChartToggles\(window\.localStorage\)/);
  });
});

describe('T-2340 the page: pick bar on top, the switches in one toolbar, no menu', () => {
  it('the index buttons and the stock / option search are one bar above the charts, not in the left menu', () => {
    const html = render(<ChartsView {...viewProps(resolveView({kind: 'index', symbol: 'NIFTY'}, []), {selectedKey: 'index:NIFTY'})} />);
    const bar = html.indexOf('data-testid="chart-pick-bar"');
    expect(bar).toBeGreaterThan(-1);
    expect(bar).toBeLessThan(html.indexOf('aria-label="Symbols"'));
    expect(bar).toBeLessThan(html.indexOf('data-testid="live-chart-frame"'));
    const pick = html.slice(bar, html.indexOf('data-testid="live-chart-toggles"'));
    expect(text(pick)).toMatch(/NIFTY 50.*Bank NIFTY.*Fin NIFTY.*Midcap NIFTY/);
    expect(pick).toMatch(/aria-pressed="true"[^>]*>NIFTY 50</);
    expect(pick).toMatch(/role="search"[\s\S]*Search stocks or options/);
    const rail = html.slice(html.indexOf('aria-label="Symbols"'), html.indexOf('aria-label="Chart"'));
    expect(rail).not.toMatch(/role="search"|data-rail="indices"|live-chart-stock/);
  });

  it('every switch is a button in the one toolbar, drawn once, inside one of three menus that say how many are on', () => {
    const html = render(<ChartsView {...viewProps(resolveView({kind: 'stock', symbol: 'RELIANCE'}, []))} />);
    expect(html.match(/<details[^>]*data-toggle-group="/g)).toHaveLength(3);
    expect(text(html)).toMatch(/Lines · \d+ on.*Indicators · \d+ on.*Options lines · 0 on/);
    const bar = html.slice(html.indexOf('data-testid="live-chart-toggles"'), html.indexOf('data-testid="live-chart-frame"'));
    for (const b of TOOLBAR_GROUPS.flatMap(g => g.items)) {
      expect(html.match(new RegExp(`data-toggle="${b.kind}:${b.id}"`, 'g')), b.id).toHaveLength(1);
      expect(bar).toMatch(new RegExp(`data-toggle="${b.kind}:${b.id}"[^>]*aria-pressed="(true|false)"`));
    }
    expect(html).not.toMatch(/More chart settings|live-chart-more-menu|data-popover|live-chart-quick/);
    expect(html.match(/aria-label="Range"/g)).toHaveLength(1);
    expect(html.match(/aria-label="Timeframe"/g)).toHaveLength(1);
    const view = read('components/chart/ChartsView.jsx');
    expect(view).not.toMatch(/Popover|QUICK_SWITCHES|IndicatorsCard|LevelGroups/);
  });

  it('Help (was the Learn card, T-2507) holds one note per line switched on (the EMAs share one), folded under the chart', () => {
    const why = whyTexts({});
    const notes = learnNotes(toolbarButtons(chartToggleDefaults(), {indexSeries: false}), why);
    expect(notes.filter(n => n.text === why.ema)).toHaveLength(1);
    expect(notes.map(n => n.key)).toEqual(expect.arrayContaining(['show:mine', 'ind:vwap', 'group:levels']));
    expect(notes.some(n => n.key === 'ind:rsi14' || n.key === 'ind:volume')).toBe(false);   // off by default (T-1637: VWAP + EMA 20 only)
    const props = viewProps(resolveView({kind: 'stock', symbol: 'RELIANCE'}, []));
    const on = render(<ChartsView {...props} />);
    const help = on.slice(on.indexOf('data-testid="live-chart-about"'));
    expect(help).toMatch(/data-testid="live-chart-learn"/);
    expect(help.match(/data-learn="/g).length).toBe(notes.length);
    expect(on.slice(0, on.indexOf('data-testid="live-chart-about"'))).not.toMatch(/data-learn="/);   // no Learn card in the context column
  });
});

describe('T-2340 a pane title (contract and underlying) is never cut', () => {
  it('each pane of a pair names itself; the contract pane also names its underlying', () => {
    const idea = {id: 'I-OPT', kind: 'OPTION', symbol: 'NIFTY', underlying: 'NIFTY', option_type: 'CE',
      contract: {display_name: 'NIFTY 13th w OCT 25200 CE', tradingsymbol: 'NIFTY26O1325200CE', exchange: 'NFO'}};
    const view = resolveView({kind: 'stock', symbol: 'NIFTY26O1325200CE', exchange: 'NFO', label: 'NIFTY 13th w OCT 25200 CE'}, []);
    const pair = {...resolvePair({symbol: idea.contract.tradingsymbol, exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION', label: idea.contract.display_name}),
      main: 'contract', source: 'idea'};
    const html = render(<ChartsView {...viewProps(view, {pair})} />);
    const titles = [...html.matchAll(/<h2[^>]*data-testid="paired-chart-title"[^>]*>([\s\S]*?)<\/h2>/g)].map(m => text(m[1]).trim());
    expect(titles).toHaveLength(2);
    expect(titles.find(t => t.startsWith('NIFTY 13th w OCT 25200 CE'))).toMatch(/suggested option · on NIFTY 50 · ₹/);
    expect(titles.find(t => t.startsWith('NIFTY 50'))).toMatch(/underlying · index points/);
    expect(html).not.toMatch(/<h2 class="[^"]*symbol/);   // the old cut toolbar title is gone
  });

  it('a single chart titles its pane too', () => {
    const html = render(<ChartsView {...viewProps(resolveView({kind: 'stock', symbol: 'TCS'}, []))} />);
    expect(html).toMatch(/data-testid="paired-chart-title"[^>]*>TCS/);
  });

  it('the CSS lets the title take its own height and wrap; nothing nowraps, ellipsises or clips it', () => {
    const css = read('components/chart/PairedChart.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
    const head = [...css.matchAll(/([^{}]*\.head[^{}]*)\{([^}]*)\}/g)];
    expect(head.length).toBeGreaterThan(0);
    const main = head.find(([, sel]) => sel.trim() === '.head')[2];
    expect(main).toMatch(/flex:\s*none/);
    expect(main).toMatch(/white-space:\s*normal/);
    expect(main).toMatch(/overflow-wrap:\s*break-word/);   // T-2357: wraps between words, not inside them
    for (const [, sel, body] of head) expect(body, sel).not.toMatch(/nowrap|ellipsis|overflow:\s*(hidden|clip)|max-height|-webkit-line-clamp/);
    // the Charts stylesheet no longer has a fixed-width, cut title (it was 150-200 px with an ellipsis at 1181-1535 px)
    const page = read('components/chart/LiveChart.module.css');
    expect(page).not.toMatch(/\.symbol\s*\{/);
  });
});
