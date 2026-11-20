// T-3799 slice 4 (owner's live pass of Home, 17 Nov 2026, before the open): what each card says before 09:15 and for an
// index with no company list. Behaviour and words, not pixels; SIMULATED rows, fixed clock. Fails on the old code:
// "Stocks up / down 0 / 0" and "Opening gap: Not available" before the open, "Today's range 0.00 points", "Options lane:
// no row today", Low / High "—" on the last-session card, a 93%-empty heatmap card titled "BSE:SNSX50 heatmap", the next
// list's "No result yet" note heading the last list's result, "0.5 % to the level" on a pick, and phrase fragments in the
// Morning brief and the news tile.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, dashboardCards, IndexBlock, indexBlockCards, indexDisplayName} from '../components/dashboard/Dashboard.jsx';
import {HEAT_MAX_PX, HEAT_MONO_EM, HEAT_SYMBOL_LETTERS, HeatBody, IndexToday, boundedGroups, compactHeatSize, heatVars} from '../components/dashboard/parts.jsx';
import {LAYOUT} from '../lib/ui-layout.js';
import {laneWords, todaysRange, yesterdayLine} from '../components/dashboard/model.js';
import {dashboardKpis, newsCountWords} from '../components/dashboard/template.js';
import {watchlistCards} from '../components/dashboard/pickCards.jsx';
import {configContext} from './support/config-context.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const D = '2026-10-08';
const at = hms => Date.parse(`${D}T${hms}+05:30`);
const config = configContext();
const noop = () => {};
const set = {index: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
// before the open: the feed's KITE_CLOSED rows with zero high / low and the last session block (market-data's shape)
const preRow = (symbol, last) => ({symbol, name: symbol, last, change: 0, percent_change: 0, open: 0, high: 0, low: 0, previous_close: last,
  timestamp: `${D}T08:03:13+05:30`, source: 'KITE_CLOSED',
  last_session: {date: '2026-10-07', close: last, change: 146.8, change_pct: 0.58, previous_close: last - 146.8}});
const insight = {error: '', data: {orchestrator: {status: 'VALID', observed_at: `${D}T08:03:13+05:30`},
  indices: [preRow('NIFTY', 25291.1), preRow('SENSEX50', 26531.34)], breadth: {advances: 0, declines: 0, ratio: null, constituents_quoted: 50},
  gift_nifty: {status: 'OK', implied_gap_pct: 0.026, range_pct: [-0.348, 0.4], summary: {mean_abs_error_pct: 0.374, sessions: 24}}}};
const plan = {as_of: `${D}T08:00:00+05:30`, backdrop: {indices: {NIFTY: {pdh: 25337.6, pdl: 25172.1, pdc: 25291.1, levels_session: '2026-10-07'}}},
  morning_brief: {yesterday: {total_r: 4.59, wins: 16, losses: 10}}};
const viewOf = (index, universe, hms = '08:20:00', extra = {}) => {
  const ui = {index, selected: index === 'SENSEX50' ? 'BSE:SNSX50' : 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
  return {ui, view: buildView({config, now: at(hms), insight, universe, catalogue: {rows: [{provider_symbol: 'NSE:NIFTY 50', has_members: true}]},
    monitor: {data: {events: []}, error: ''}, plan: {data: plan, error: ''}, news: {data: {items: []}, error: ''}, ui, ...extra})};
};
const nifty = {name: 'NIFTY 50', status: 'OK', error: '', items: [
  {symbol: 'BEL', companyName: 'BEL', sector: 'Capital Goods', currentPrice: 100, dayChangePct: 1.2, quoteStatus: 'LAST_CLOSE', quoteTimestamp: `${D}T08:00:00+05:30`},
  {symbol: 'INFY', companyName: 'INFY', sector: 'IT', currentPrice: 100, dayChangePct: -0.4, quoteStatus: 'LAST_CLOSE', quoteTimestamp: `${D}T08:00:00+05:30`}]};
const none = {name: 'BSE:SNSX50', status: 'UNSUPPORTED', error: 'No verified company list for this index yet.', items: []};

describe('before the open every figure says what it is', () => {
  const {view} = viewOf('NIFTY', nifty);
  const kpi = id => dashboardKpis(view).find(k => k.id === id);
  it('stocks up / down: when the count starts, never 0 / 0', () => {
    expect(view.phase.id).toMatch(/EARLY|PREOPEN/);
    expect(kpi('stocks').value).toBeNull();
    expect(kpi('stocks').reason).toMatch(/^counts start at the \d\d:\d\d open$/);
  });
  it('the opening gap: the GIFT NIFTY estimate, labelled an estimate', () => {
    expect(kpi('gap')).toMatchObject({label: 'Expected opening gap', value: 'about 0.0%', change: 'GIFT NIFTY estimate, against the NSE NIFTY close'});
  });
  it('the index card shows the last session, its low and high from the plan, titled by what it shows', () => {
    const [today] = indexBlockCards({view, ui: viewOf('NIFTY', nifty).ui, set, universe: nifty, now: at('08:20:00')});
    expect(today.title).toMatch(/^NIFTY 50 · last session · /);
    const html = text(renderToStaticMarkup(<IndexToday row={view.chosenRow} phase={view.phase} prev={view.prevRanges.NIFTY} spark={[1, 2]} />));
    expect(html).toMatch(/Low \(last session\) 25,172\.10/);
    expect(html).toMatch(/High \(last session\) 25,337\.60/);
    expect(html).not.toContain('146.80');   // the move itself is the header strip's, said once (T-1399)
    expect(html).not.toMatch(/From the open/);
  });
  it('Every index: the range starts at the open, the lane in plain words', () => {
    expect(todaysRange(preRow('NIFTY', 1), '09:15')).toBe("Today's range starts at the 09:15 open");
    expect(todaysRange({high: 120, low: 100, last: 110})).toMatch(/^Today's range 20\.00 points, now mid-range/);
    expect(laneWords(null)).toBe('Options lane: nothing on it today');
    expect(view.everyIndex.find(r => r.symbol === 'NIFTY').range).toMatch(/starts at the \d\d:\d\d open/);
  });
  it('the brief and the news tile are complete plain sentences', () => {
    expect(yesterdayLine(plan).text).toBe("Yesterday's ideas made +4.59 R in total; 16 reached their first target and 10 hit their stop first.");
    expect(newsCountWords({symbols: ['INFY'], named: [], onTrades: 0, onIdeas: 0, alsoIn: 0})).toBe('No story names your trades or ideas');
    const lines = view.phaseCard.lines.join(' ');
    expect(lines).not.toMatch(/\bSTALE\b|RESEARCH|±|\.\./);
  });
});

describe('an index with no company list', () => {
  it('says why once, in the map\'s place, named by the display name; no big empty map', () => {
    const {ui, view} = viewOf('SENSEX50', none);
    const cards = indexBlockCards({view, ui, set, universe: none, now: at('08:20:00')});
    // T-4162 (was T-4056's three company cards, each with the same line): one card says it, once
    // T-4056 (reopened 19 Nov): the same cards as every index; Biggest moves and Sectors keep their places with a short line
    expect(cards.map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);
    const card = cards.find(c => c.id === 'heat');
    expect(card).toMatchObject({state: 'na', title: 'SENSEX 50 companies'});
    expect(card.reason).toMatch(/^SENSEX 50 has no company list recorded yet/);
    const html = renderToStaticMarkup(<IndexBlock value="SENSEX50" onChoose={noop} cards={cards} />);
    expect(html).toContain('Not available: SENSEX 50 has no company list recorded yet');
    expect(html.match(/no company list recorded/g)).toHaveLength(1);
    expect(html).not.toMatch(/BSE:SNSX50|Movers not available/);
    expect(html).not.toContain('aria-label="Loading companies"');   // never a map waiting for a list that does not exist
    expect(indexDisplayName('BSE:SNSX50')).toBe('SENSEX 50');
    expect(indexDisplayName('NSE:NIFTY 500')).toBe('NIFTY 500');
  });
});
describe('the cards below', () => {
  it('the last list\'s result never opens with the next list\'s "No result yet" note', () => {
    const wl = {state: 'UPCOMING', title: 'Watchlist', heading: 'Watchlist', text: 'x', picks: [],
      results: {state: 'READY', note: 'No result yet: this list is for Tue 17 Nov, and that session has not opened.', title: "How Mon 16 Nov's list did",
        summary: {text: 'Mon 16 Nov list: 5 of 12 worked.'}, picks: [{symbol: 'TMPV', verdict: 'WORKED', verdict_word: 'Worked', verdict_text: 'Went below 287.25.', move: {pct: -8.7, call: 'PE, bearish'}}]}};
    const card = watchlistCards({plan: {tomorrow_watchlist: wl}, readFailures: {}, sectorOf: () => ''}, noop).find(c => c.id === 'watchlist-results');
    const html = renderToStaticMarkup(<>{card.body}{card.detail}</>);
    expect(html).toContain('5 of 12 worked');
    expect(html).not.toContain('No result yet');
  });
  it('Your Kite alerts may take two columns (no lone card beside empty space)', () => {
    const {ui, view} = viewOf('NIFTY', nifty);
    expect(dashboardCards({view: {...view, ownerKite: true}, ui, set, universe: nifty, now: at('08:20:00')}).find(c => c.id === 'kite-alerts').w).toBe(2);
  });
  it('owner 17 Nov 2026 "reduce the heatmap to half": three equal columns, the map one of them with smaller tiles that hold every symbol', () => {
    const css = read('../components/dashboard/Dashboard.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
    expect(css).toMatch(/\.focusCol\s*\{[^}]*flex:\s*1 1 0/);   // T-3901: the page grid's column count, not a page-local width
    expect(css).not.toMatch(/focusMain|focusSide/);
    const {ui, view} = viewOf('NIFTY', nifty, '11:00:00');
    const html = renderToStaticMarkup(<IndexBlock value="NIFTY" onChoose={noop} cards={indexBlockCards({view, ui, set, universe: nifty, now: at('11:00:00')})} />);
    expect((html.match(/focusCol/g) || []).length).toBe(3);
    expect(html.indexOf('data-col="map"')).toBeGreaterThan(html.indexOf('data-card="moves"'));
    const c = compactHeatSize();
    expect(c.size).toBeLessThan(LAYOUT.dashboardHeat.tile.size);
    expect(HEAT_SYMBOL_LETTERS * HEAT_MONO_EM * c.symPx).toBeLessThanOrEqual(c.size - 2);   // the longest symbol, whole
    expect(c.symPx).toBeGreaterThanOrEqual(10);
    expect(heatVars(true)['--heat-tile']).toBe(`${c.size}px`);
    expect(html).toContain(`--heat-tile:${c.size}px`);
  });
  // live 17 Nov 2026 08:59 ("All" = NIFTY 500, 501 names: the map 623 x 9146 px): Home's map stays within HEAT_MAX_PX
  it('501 names stay within the bound: the biggest moves per sector, the rest said and one click away', () => {
    const SECTORS = Array.from({length: 20}, (_, i) => `Sector ${i}`);
    const items = Array.from({length: 501}, (_, i) => ({symbol: `S${i}`, companyName: `S${i}`, sector: SECTORS[i % 20], currentPrice: 100,
      dayChangePct: ((i * 37) % 200 - 100) / 40, quoteStatus: 'VALID', quoteTimestamp: `${D}T11:00:00+05:30`}));
    const groups = SECTORS.map(name => ({name, items: items.filter(x => x.sector === name)}));
    const c = compactHeatSize(), gap = LAYOUT.dashboardHeat.tile.gap;
    for (const width of [0, 440, 623, 1000]) {
      for (const g of [groups, [{name: '', items}]]) {
        const fit = boundedGroups(g, {width, size: c.size, gap, colMin: c.colMin});
        const w = width || 600;
        const shown = fit.groups.reduce((n, x) => n + x.items.length, 0);
        expect(shown + fit.hidden, `${width}`).toBe(501);
        expect(fit.hidden, `${width}`).toBeGreaterThan(0);
        // the rows the shown tiles need, laid out across the width, fit the bound
        if (g.length === 1) {
          const cols = Math.floor((w + gap) / (c.size + gap));
          expect(Math.ceil(shown / cols) * (c.size + gap), `${width} one group`).toBeLessThanOrEqual(HEAT_MAX_PX + gap);
        } else {
          const perRow = Math.max(1, Math.floor((w + 2 * gap) / (c.colMin + 2 * gap)));
          const perLine = Math.max(1, Math.floor((w / perRow - 2 * gap - 2 + gap) / (c.size + gap)));
          const rows = Math.max(...fit.groups.map(x => Math.ceil(x.items.length / perLine)));
          const height = Math.ceil(fit.groups.length / perRow) * (18 + rows * (c.size + gap) + 4 * gap + 2);
          expect(height, `${width} sectors`).toBeLessThanOrEqual(HEAT_MAX_PX);
        }
      }
    }
    // NIFTY 50 by move in a 623 px column keeps every tile
    const fifty = [{name: '', items: items.slice(0, 50)}];
    expect(boundedGroups(fifty, {width: 623, size: c.size, gap, colMin: c.colMin}).hidden).toBe(0);
    const big = {name: 'NIFTY 500', status: 'OK', error: '', items};
    const html = renderToStaticMarkup(<HeatBody universe={big} groups={groups} mode="sector" onOpen={noop} fresh={{stale: false}} compact />);
    expect(html).toContain('data-testid="heat-bounded"');
    expect(html).toMatch(/Biggest moves shown, \d+ of 501/);
    expect((html.match(/Open research\./g) || []).length).toBeLessThan(120);
  });
  it('a sector block\'s head row is as tall as its words; its tile rows share the rest (no blank band)', () => {
    const css = read('../components/dashboard/Dashboard.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
    const sector = css.match(/(?:^|\})\s*\.sector\s*\{([^}]*)\}/)[1];
    expect(sector).toMatch(/grid-template-rows:\s*auto/);
    expect(sector).toMatch(/grid-auto-rows:\s*minmax\(var\(--heat-tile\), 1fr\)/);
    expect(css).toMatch(/\.heat\s*\{[^}]*flex:\s*1 1 auto/);
  });
});
