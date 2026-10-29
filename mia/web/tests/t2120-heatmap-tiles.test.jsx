// T-2120 (owner 28 Oct; live check 29 Oct): the Dashboard heatmap tiles are readable: every priced tile shows the day's %
// change (at the last close the tiles showed only their price), the tile sizes come from layout.json dashboardHeat.tile,
// and a tile is a button that opens the company details. Fails on the old code (a last-close tile showed "₹812.40" and
// no % change; no tile layout values). The browser sizes are t2120-heatmap-tiles.spec.ts.
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { HeatBody, heatVars } from '../components/dashboard/parts.jsx';
import { LAYOUT } from '../lib/ui-layout.js';

const item = (symbol, pct, quoteStatus, price = 812.4, quoteTimestamp = '2026-10-16T15:29:59+05:30') => ({ symbol, companyName: symbol, sector: 'Financial Services', currentPrice: price,
  dayChangePct: pct, quoteStatus, quoteTimestamp });
const render = items => renderToStaticMarkup(<HeatBody universe={{ name: 'NIFTY 50', items, status: 'READY' }} mode="move" onOpen={() => {}}
  groups={[{ name: '', items }]} fresh={{ stale: false }} />);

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
  it('takes its sizes from layout.json: a 44 px phone tile, fewer wider tiles per row on a phone, 12 px text floor', () => {
    const tile = LAYOUT.dashboardHeat.tile;
    expect(tile.phoneMinH).toBeGreaterThanOrEqual(LAYOUT.touchTarget);
    expect(tile.phoneMoveMin).toBeGreaterThan(tile.moveMin);
    expect(tile.textMin).toBeGreaterThanOrEqual(12);
    expect(heatVars(200)).toEqual({ '--heat-col-min': '200px', '--heat-tile-phone-h': `${tile.phoneMinH}px`, '--heat-move-min': `${tile.moveMin}px`,
      '--heat-move-min-phone': `${tile.phoneMoveMin}px`, '--heat-text-min': `${tile.textMin}px` });
  });
});
