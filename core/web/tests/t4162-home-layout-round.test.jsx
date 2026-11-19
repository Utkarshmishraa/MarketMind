// T-4162 (UI live check B, 19 Nov 2026, Home at 1366 and 1920): an index with no company list drew three near-empty
// cards, each with the same sentence; a Sectors card with every sector up gave half its width to "Falling (0) · None";
// the floating Ask button lay over the last words of the page's last card (the Morning brief) and nothing could scroll
// them clear. Behaviour on SIMULATED rows with a fixed clock and through the rules; no pixels (the end room is the
// layout config's). Fails on the old code: three cards with the line, a "Falling (0)" list, no end room.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, homeBlockColumns, IndexBlock, indexBlockCards, noListReason} from '../components/dashboard/Dashboard.jsx';
import {SectorBars, sectorNone} from '../components/dashboard/parts.jsx';
import {heatProvider} from '../components/dashboard/home-index.js';
import {INDEX_ROOTS} from '../lib/indices.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {configContext} from './support/config-context.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
const D = '2026-10-08';
const NOW = Date.parse(`${D}T11:42:07+05:30`);
const noop = () => {};
const set = {index: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const row = (symbol, last) => ({symbol, name: symbol, last, change: 10, percent_change: 0.4, open: last - 5, high: last + 20, low: last - 30,
  previous_close: last - 10, timestamp: `${D}T11:42:07+05:30`});
const insight = {error: '', data: {orchestrator: {status: 'VALID', observed_at: `${D}T11:42:07+05:30`},
  indices: INDEX_ROOTS.map((s, i) => row(s, 1000 + i * 100)), breadth: {advances: 36, declines: 14, ratio: 2.57, constituents_quoted: 50}}};
const catalogue = {rows: [{provider_symbol: heatProvider('NIFTY'), has_members: true}, {provider_symbol: heatProvider('SENSEX'), has_members: false}]};
const none = {name: heatProvider('SENSEX').replace(/^(NSE|BSE):/, ''), status: 'UNSUPPORTED', error: 'No verified company list for this index yet.', items: []};
const blockOf = (index, universe) => {
  const ui = {index, selected: heatProvider(index), heatMode: 'sector', moversBasis: 'prev', research: ''};
  const view = buildView({config: configContext(), now: NOW, insight, universe, catalogue, monitor: {data: {events: []}, error: ''},
    plan: {data: {calendar: {events_today: []}}, error: ''}, news: {data: {items: []}, error: ''}, ui});
  return indexBlockCards({view, ui, set, universe, now: NOW});
};

describe('an index with no company list says so once', () => {
  const cards = blockOf('SENSEX', none);
  it('one card in the map\'s place carries the line; no Biggest moves or Sectors card repeats it', () => {
    expect(cards.map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);   // T-4056: the same cards as every index
    const html = renderToStaticMarkup(<IndexBlock value="SENSEX" onChoose={noop} cards={cards} cols={3} />);
    expect(html.match(/has no company list recorded yet/g)).toHaveLength(1);
    expect(html).toContain(noListReason('SENSEX'));
    expect(html).toContain('Needs a company list');   // the two short cards keep their places
  });
  it('the line names what is missing with it', () => {
    expect(noListReason('SENSEX')).toBe('SENSEX has no company list recorded yet, so it has no heatmap, biggest moves or sectors');
  });
  it('the block keeps a column for it at every column count, one column wide (never the map\'s two)', () => {
    const ids = cards.map(c => c.id);
    for (const n of [2, LAYOUT.grid.cols.default, LAYOUT.grid.cols.light]) {
      const cols = homeBlockColumns(ids, n, LAYOUT.grid, true);
      expect(cols.find(c => c.ids.includes('heat')).span, `${n} columns`).toBe(1);
      expect(cols.flatMap(c => c.ids).sort()).toEqual([...ids].sort());
    }
    const html = renderToStaticMarkup(<IndexBlock value="SENSEX" onChoose={noop} cards={cards} cols={LAYOUT.grid.cols.light} />);
    expect(html).toMatch(/data-span="1" data-col="map"/);
  });
  it('a card that only says why it has nothing is never stretched into a tall box', () => {
    const css = read('../components/dashboard/Dashboard.module.css');
    expect(css).toMatch(/\.focusCol > :global\(\.ui-card\[data-state='na'\]:not\(\[data-card='index-today'\]\)\)\s*\{\s*flex:\s*0 0 auto;/);
  });
});

describe('Sectors: a side with no sector is one line, not half the card', () => {
  const sec = (name, avg) => ({name, avg, count: 5});
  it('every sector up: the Rising list alone and one line for the other side', () => {
    const html = renderToStaticMarkup(<SectorBars sectors={[sec('Power', 1.2), sec('Realty', 0.4)]} />);
    expect(html).toMatch(/data-testid="sectors-up"/);
    expect(html).not.toMatch(/data-testid="sectors-down"|Falling|>None</);
    expect(html).toMatch(/data-testid="sectors-none"[^>]*>No sector is falling\.</);
  });
  it('every sector down: the Falling list alone', () => {
    const html = renderToStaticMarkup(<SectorBars sectors={[sec('Power', -1.2), sec('Realty', -0.4)]} />);
    expect(html).not.toMatch(/data-testid="sectors-up"|Rising/);
    expect(html).toContain('No sector is rising.');
  });
  it('both sides with rows: both lists and no line', () => {
    expect(sectorNone([sec('Power', 1)], [sec('Realty', -1)])).toBe('');
    const html = renderToStaticMarkup(<SectorBars sectors={[sec('Power', 1.2), sec('Realty', -0.4)]} />);
    expect(html).toMatch(/data-testid="sectors-up"[\s\S]*data-testid="sectors-down"/);
    expect(html).not.toContain('sectors-none');
  });
});

describe('a page of cards ends clear of the floating Ask button', () => {
  const shell = read('../components/shell/Shell.module.css');
  const ask = read('../components/ask/AskMarketMind.module.css');
  // a spacing value is a px number or one of the spacing tokens (--sp1 .. --sp6 = 2 4 6 8 12 16 px, core/config/ui/tokens.json)
  const SP = {'--sp1': 2, '--sp2': 4, '--sp3': 6, '--sp4': 8, '--sp5': 12, '--sp6': 16};
  const px = (text, prop) => {
    const m = new RegExp(`${prop}:\\s*(?:(\\d+)px|var\\((--sp\\d)\\))`).exec(text);
    return m ? (m[1] !== undefined ? Number(m[1]) : SP[m[2]]) : NaN;
  };
  it('the end room comes from the layout config and reaches past the button', () => {
    const room = LAYOUT.askButton.endRoom;
    expect(read('../components/shell/Shell.jsx')).toMatch(/'--ask-end-room': `\$\{LAYOUT\.askButton\.endRoom\}px`/);
    const fab = /\.fab\s*\{([^}]*)\}/.exec(ask)[1];
    const phoneFab = /@media[^{]*\{\s*\.fab\s*\{([^}]*)\}/.exec(ask)[1];
    expect(room).toBeGreaterThan(px(fab, 'bottom') + 2 * px(fab, 'padding'));   // the button's offset and its padding, the words between
    expect(room).toBeGreaterThanOrEqual(px(phoneFab, 'bottom') + px(phoneFab, 'height'));   // the round phone button, whole
  });
  it('the room is drawn after the last card of a main column that holds a card grid, and only there', () => {
    expect(shell).toMatch(/\.content :global\(\.ui-main\):has\(> :global\(\.ui-grid\)\)::after\s*\{[^}]*height:\s*var\(--ask-end-room, 0px\)/);
    expect(shell).not.toMatch(/\.content :global\(\.ui-main\)::after/);   // never every page: one that fills the window is not made taller
  });
});
