// @vitest-environment node
// T-3663 (owner 16 Nov 2026, live check of b8a991ed0): the Option chain's two charts sat inside a card (tool buttons
// opening popups), the Home heatmap was a grid card, the Option chain page left a large hole under its cards, the KPI row
// left an empty slot, and on every page a click on a card then the wheel did not scroll the page. Fails on the old code:
// fullRow items were drawn inside the card grid, the charts were Find a contract's tools, the heatmap had a column size,
// card bodies declared overscroll-behavior: contain (Chrome applies it to every scroll container, so the page under a
// card never scrolled), the options page stretched its template page (flex: 1), and the KPI strip always drew --kpis
// columns.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {renderWithQuery} from './support/render-query';
import CardGrid from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';
import KpiStrip from '../components/ui/KpiStrip';
import {LAYOUT} from '../lib/ui-layout.js';
import {InsightScreenView} from '../components/market-insight/InsightScreen.jsx';
import {CHART_ROWS, TOOLS} from '../components/market-insight/model.js';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const read = rel => readFileSync(path.join(WEB, rel), 'utf8');
const grid = cards => renderToStaticMarkup(<DrawerProvider><CardGrid label="Home: cards" cards={cards} /></DrawerProvider>);
/** the markup of the card grid itself (the region the masonry packs) and what follows it */
const split = html => {
  const at = html.indexOf('class="ui-grid"');
  const after = html.indexOf('data-full-rows=""');
  return {inGrid: after < 0 ? html.slice(at) : html.slice(at, after), rows: after < 0 ? '' : html.slice(after)};
};

describe('T-3663 fullRow items render outside the card grid', () => {
  it('a layout.json grid.fullRow id is drawn after the grid, full width, always open, no fold, grip or popup', () => {
    const html = grid([{id: 'n50', title: 'NIFTY 50 today', body: 'n50 body'}, {id: 'moves', title: 'Biggest moves', body: 'moves'},
      {id: 'option-chart', title: 'Option chart', body: 'chart body', detail: 'would be a popup'}]);
    const {inGrid, rows} = split(html);
    expect(inGrid).toContain('data-card="n50"');
    expect(inGrid).not.toContain('data-card="option-chart"');
    const row = rows.slice(rows.indexOf('data-card="option-chart"'));
    expect(row).toMatch(/data-full-row=""/);
    expect(row).toContain('chart body');
    expect(row).not.toMatch(/data-card-fold|data-card-grip|data-card-more|<button[^>]*class="ui-card-title"/);
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-full-rows \{[^}]*flex-direction: column/);
  });

  it('the Home heatmap is a full-width row', () => {
    expect(LAYOUT.grid.fullRow).toContain('heat');
    const {inGrid, rows} = split(grid([{id: 'sectors', title: 'Sectors', body: 's'}, {id: 'heat', title: 'NIFTY 50 heatmap', body: 'tiles'}]));
    expect(inGrid).not.toContain('data-card="heat"');
    expect(rows).toContain('data-card="heat"');
  });

  it('the Option chain draws its chart area (Positions over time, Option chart: T-3681 one area with a picker) after every card, not as tools', () => {
    const page = renderWithQuery(<InsightScreenView symbol="NIFTY" symbols={['NIFTY', 'BANKNIFTY']} pair="NIFTY_BANKNIFTY" q="q1" strike={null} drawer={null}
      now={F.NOW} actions={new Proxy({}, {get: () => () => {}})} renderers={FIXTURE_RENDERERS} staleAfter={180}
      ui={{bandWhy: '', aWhy: false, term: '', tour: 0, learn: false}} data={SCREEN_DATA} placed drawPending />);
    const {inGrid, rows} = split(page);
    for (const id of Object.values(CHART_ROWS)) {
      expect(LAYOUT.grid.fullRow).toContain(id);
      expect(inGrid).not.toContain(`data-card="${id}"`);
      expect(rows).toContain(`data-card="${id}"`);
    }
    expect(rows.indexOf('data-chart-pick="oi"')).toBeLessThan(rows.indexOf('data-chart-pick="optionChart"'));
    expect(rows.indexOf('data-card="option-chart"')).toBeLessThan(rows.indexOf('data-testid="option-tables-section"'));
    expect([...TOOLS.main, ...TOOLS.more]).not.toEqual(expect.arrayContaining(['oi']));
    expect([...TOOLS.main, ...TOOLS.more]).not.toContain('optionChart');
    expect(page).not.toMatch(/data-drawer-launcher="(oi|optionChart)"/);
  });
});

describe('T-3663 clicking a card never locks the page scroll', () => {
  // every declaration block of the shared stylesheet whose selector names a card part
  const rules = css => [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map(m => ({sel: m[1].trim(), body: m[2]}));
  it('no card, card body or grid rule contains the scroll (the wheel over a card reaches the page)', () => {
    const cardRules = rules(read('lib/ui-core/ui.css')).filter(r => /\.ui-(card|grid|full-rows)\b/.test(r.sel));
    expect(cardRules.length).toBeGreaterThan(5);
    for (const r of cardRules) expect(r.body, r.sel).not.toMatch(/overscroll-behavior\s*:\s*(contain|none)/);
    // only the drag grip takes the pointer; nothing on a card turns touch scrolling off
    for (const r of cardRules.filter(x => !/ui-card-grip/.test(x.sel))) expect(r.body, r.sel).not.toMatch(/touch-action\s*:\s*none/);
  });
  it('a card click handler never locks the document or captures the pointer outside the grip', () => {
    const src = read('components/ui/CardGrid.tsx');
    expect(src).not.toMatch(/document\.(body|documentElement)\.style|overflow\s*=\s*['"]hidden/);
    expect((src.match(/setPointerCapture/g) || []).length).toBe(1);   // the grip's drag only
    expect(src).toMatch(/onPointerDown=\{pointerMove\(c\.id\)\}/);    // and it sits on the grip button
    const html = grid([{id: 'a', title: 'A', body: 'a'}, {id: 'b', title: 'B', body: 'b'}]);
    const cards = html.slice(html.indexOf('class="ui-grid"'), html.indexOf('<aside'));   // the closed drawer is inert by design
    expect(cards).toContain('data-card="b"');
    expect(cards).not.toMatch(/inert|aria-modal|tabindex="-1"/);
  });
});

describe('T-3663 no hole on the Option chain page and no empty KPI slot', () => {
  it('the options page never stretches its template page past its cards', () => {
    const css = read('components/market-insight/InsightScreen.module.css');
    const rule = css.match(/\.optionsPage > :global\(\.ui-page\) \{([^}]*)\}/)[1];
    expect(rule).toMatch(/flex:\s*none/);
    expect(rule).toMatch(/height:\s*auto/);
  });
  it('fewer KPIs than the narrowest breakpoint gives draw exactly that many columns', () => {
    const kpis = n => Array.from({length: n}, (_, i) => ({id: `k${i}`, label: `K${i}`, value: String(i)}));
    const fewest = Math.min(...Object.values(LAYOUT.bp).map(b => b.kpis ?? Infinity));
    const strip = n => renderToStaticMarkup(<DrawerProvider><KpiStrip kpis={kpis(n)} /></DrawerProvider>);
    expect(strip(5)).toMatch(new RegExp(`class="ui-kpis"[^>]*style="--kpi-cols:${Math.min(5, fewest)}"`));
    expect(strip(3)).toMatch(/style="--kpi-cols:3"/);
    expect(strip(LAYOUT.kpiMax)).not.toMatch(LAYOUT.kpiMax > fewest ? /--kpi-cols/ : /^$/);
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-kpis \{[^}]*repeat\(var\(--kpi-cols, var\(--kpis\)\)/);
  });
});
