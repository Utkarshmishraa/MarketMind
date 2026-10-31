// T-2120 (owner 28 Oct; live check 29 Oct): the Dashboard heatmap tiles are readable: every priced tile shows the day's %
// change (at the last close the tiles showed only their price), and a tile is a button that opens the company details.
// T-2507 H (owner 31 Oct: "heatmap cards ... look rectangular ... can be made square"): every tile in both orders is one
// square size from layout.json dashboardHeat.tile, laid out as many a row as fit, and every NIFTY 50 symbol fits whole at
// that size (a character-width estimate of the monospace symbol font, never pixels of a screenshot). Fails on the old code
// (no tile.size / symPx in the config; fixed-height 28 px tiles in a fixed two-column sector grid).
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { HeatBody, heatVars } from '../components/dashboard/parts.jsx';
import { LAYOUT } from '../lib/ui-layout.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const css = read('../components/dashboard/Dashboard.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = sel => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.[\]()'=]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';
const NIFTY50 = JSON.parse(read('../../config/nifty50_constituents.json')).rows.map(r => r.symbol);

const item = (symbol, pct, quoteStatus, price = 812.4, quoteTimestamp = '2026-10-16T15:29:59+05:30') => ({ symbol, companyName: symbol, sector: 'Financial Services', currentPrice: price,
  dayChangePct: pct, quoteStatus, quoteTimestamp });
const render = (items, mode = 'move', groups = [{ name: '', items }]) => renderToStaticMarkup(<HeatBody universe={{ name: 'NIFTY 50', items, status: 'READY' }} mode={mode} onOpen={() => {}}
  groups={groups} fresh={{ stale: false }} />);

// The widest advance of the system monospace fonts in tokens.json font.mono (T-2517) is about 0.6 em (SF Mono, Menlo,
// DejaVu Sans Mono 0.602, Liberation Mono 0.6, Cascadia Mono 0.586, Consolas 0.55 -> 0.61)
const MONO_EM = 0.61;
const BORDER = 1;

describe('T-2120 heatmap tiles', () => {
  it('shows the % change on a last-close tile, the price in its label', () => {
    const html = render([item('HDFCBANK', -0.42, 'LAST_CLOSE'), item('TCS', 1.25, 'VALID', 4100)]);
    expect(html).toMatch(/HDFCBANK<\/span><span[^>]*>▼ −0\.42%|HDFCBANK<\/span><span[^>]*>[^<]*0\.42%/);
    expect(html).not.toMatch(/>₹812\.40</);
    expect(html).toMatch(/aria-label="HDFCBANK last close ₹812\.40/);
    expect(html).toMatch(/TCS<\/span><span[^>]*>[^<]*1\.25%/);
    expect((html.match(/<button type="button"/g) || []).length).toBe(2);   // each tile opens its details
  });
  it('replaces the cached close tile with the first current-session quote', () => {
    const html = render([item('HDFCBANK', 0.5, 'VALID', 816.46, '2026-10-19T09:16:00+05:30')]);
    expect(html).toContain('HDFCBANK');
    expect(html).toContain('0.50%');
    expect(html).not.toContain('₹812.40');
    expect(html).not.toContain('last close');
  });
});

describe('T-2507 H square heatmap tiles', () => {
  const { tile, colMin } = LAYOUT.dashboardHeat;

  it('one square size from layout.json for both orders, a full touch target, sizes passed as the map box variables', () => {
    expect(tile.size).toBeGreaterThanOrEqual(LAYOUT.touchTarget);
    expect(tile.textMin).toBeGreaterThanOrEqual(12);
    expect(tile.symPx).toBeGreaterThanOrEqual(tile.textMin);
    expect(heatVars()).toEqual({ '--heat-col-min': `${colMin}px`, '--heat-tile': `${tile.size}px`, '--heat-gap': `${tile.gap}px`,
      '--heat-sym': `${tile.symPx}px`, '--heat-text-min': `${tile.textMin}px`, '--heat-max-h': `${tile.maxVh}vh` });
    // the tile is a square of the one size in both orders; sector blocks and the 'By move' grid fit as many a row as fit
    expect(rule('.tile')).toMatch(/width:\s*var\(--heat-tile\)/);
    expect(rule('.tile')).toMatch(/aspect-ratio:\s*1\s*\/\s*1/);
    expect(rule('.tile')).not.toMatch(/(?:^|;)\s*(?:min-)?height:\s*\d/);   // no fixed pixel height left
    expect(css).not.toMatch(/\.tile\s*\{[^}]*height:\s*\d+px/);
    expect(rule('.sector')).toMatch(/grid-template-columns:\s*repeat\(auto-fill,\s*var\(--heat-tile\)\)/);
    expect(rule(".heat[data-mode='move'] .heatMap")).toMatch(/grid-template-columns:\s*repeat\(auto-fill,\s*var\(--heat-tile\)\)/);
    // content centred: the symbol above the move
    expect(rule('.tile')).toMatch(/flex-direction:\s*column/);
    expect(rule('.tile')).toMatch(/align-items:\s*center/);
    expect(rule('.tile')).toMatch(/justify-content:\s*center/);
    expect(rule('.tileSym')).toMatch(/font-size:\s*var\(--heat-sym\)/);
    expect(rule('.tileSym')).toMatch(/font-family:\s*var\(--font-mono\)/);
  });

  // T-2517: the symbol font is the one monospace token, and every face it names is one of the system faces whose
  // advance is known to be within MONO_EM (a new face must be measured and added here first)
  it('the monospace token names only faces within the width estimate', () => {
    const MONO_ADVANCE = {'ui-monospace': 0.6, 'Cascadia Mono': 0.586, 'SF Mono': 0.6, Menlo: 0.602, Consolas: 0.55,
      'DejaVu Sans Mono': 0.602, 'Liberation Mono': 0.6, monospace: 0.6};
    const faces = JSON.parse(read('../../config/ui/tokens.json')).font.mono.split(',').map(f => f.trim().replace(/^'|'$/g, ''));
    expect(faces.at(-1)).toBe('monospace');
    expect(faces.filter(f => !(MONO_ADVANCE[f] <= MONO_EM))).toEqual([]);
  });

  it('every NIFTY 50 symbol fits whole inside a tile (monospace character-width estimate)', () => {
    expect(NIFTY50).toHaveLength(50);
    const inner = tile.size - 2 * BORDER;
    const tooWide = NIFTY50.filter(s => s.length * MONO_EM * tile.symPx > inner);
    expect(tooWide).toEqual([]);
    expect(Math.max(...NIFTY50.map(s => s.length))).toBeGreaterThanOrEqual(10);   // HEROMOTOCO, BAJAJFINSV are in the list
    // two lines (symbol, move) fit the square's height too
    expect((tile.symPx + tile.textMin) * 1.2 + 4).toBeLessThan(inner);
  });

  it('a sector column holds two square tiles and its frame; the map never scrolls sideways and is capped in height', () => {
    expect(colMin).toBeGreaterThanOrEqual(2 * tile.size + tile.gap + 2 * (tile.gap + BORDER));
    expect(rule('.heatMap')).toMatch(/columns:\s*var\(--heat-col-min\)/);
    expect(rule('.heat')).toMatch(/max-height:\s*var\(--heat-max-h\)/);
    expect(rule('.heat')).toMatch(/overflow-x:\s*hidden/);
    expect(rule('.heat')).toMatch(/overflow-y:\s*auto/);
    expect(rule('.heatMap')).not.toMatch(/max-height/);   // T-1481: a height-capped column box adds columns sideways
    expect(tile.maxVh).toBeGreaterThan(0);
    expect(tile.maxVh).toBeLessThanOrEqual(80);
  });

  it('sector blocks keep their head and average; tiles keep stale and missing marks and open research', () => {
    const items = [item('HEROMOTOCO', 1.1, 'VALID'), item('BAJAJFINSV', null, 'MISSING'), item('TCS', -0.3, 'STALE')];
    const html = render(items, 'sector', [{ name: 'Financial Services', items, avg: 0.4 }]);
    expect(html).toMatch(/data-sector="Financial Services"/);
    expect(html).toMatch(/Financials<\/span><em[^>]*>/);
    expect(html).toMatch(/data-missing="true"[^>]*aria-label="BAJAJFINSV no quote/);
    expect(html).toMatch(/data-stale="true"[^>]*aria-label="TCS/);
    expect((html.match(/Open research\./g) || []).length).toBe(3);
    expect(html).toContain('data-testid="heat-key"');
  });
});
