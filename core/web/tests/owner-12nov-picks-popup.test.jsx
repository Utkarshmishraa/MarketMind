// Owner 12 Nov 2026 (three requests):
// 1. every pick row on Home (Trade ideas, the watchlist card, the provisional list) shows name · sector ·
//    CE / PE above or below the level · price (off-market the last close and its time) · change against the previous
//    close (₹ and %) · distance to the level; the name opens the Dashboard heatmap focused on it and its sector.
// 2. the one detail popup is a centred modal (aria-modal, a dim that closes it on a click, Esc), laid out as KPI tiles,
//    a "why it matters" line and a compact table.
// Old code: a pick said only "CE above 4,073.00"; the popup slid in from the right with aria-modal false, no dim, and
// its content was free text. Fixed SIMULATED bodies, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DrawerEntry, closesOnOutside} from '../components/ui/Drawer';
import DetailPanel from '../components/ui/DetailPanel';
import PickRow from '../components/dashboard/PickRow';
import {deskCard, watchlistCards} from '../components/dashboard/pickCards';
import {heatFocus, focusFromSearch} from '../components/dashboard/heatFocus';
import {HeatBody} from '../components/dashboard/parts';
import {heatmapHref, pickRow} from '../lib/tomorrow-watchlist';
import {sectorMapOf} from '../components/dashboard/useDashboardData';

const SECTORS = sectorMapOf({members: [{symbol: 'INFY', sector: 'Information Technology'}, {symbol: 'PNB', sector: 'Financial Services'}, {symbol: 'X'}]});
const sectorOf = s => SECTORS.get(s) || '';

// the evening list before its session: the close it was made from against the close before it
const WAITING = {symbol: 'INFY', close: 1500, previous_close: 1480, plain: {direction: 'CE, bullish'},
  live: {state: 'WAITING', at: 'Wed 11 Nov close', reference: 1500, triggers: [{level: 1530, side: 'CE', state: 'not reached yet'}]}};
// in the session: the live answer's price against that close
const LIVE = {state: 'LIVE', at: 'at 10:20', price: 1512.5, reference: 1500, triggers: [{level: 1530, side: 'CE'}, {level: 1490, side: 'PE'}]};

describe('a pick row: name, sector, level, price, change, distance', () => {
  it('off-market: the last close with its time, the change against the close before, the distance to the level', () => {
    expect(pickRow(WAITING, null, sectorOf)).toEqual({symbol: 'INFY', sector: 'Information Technology', levels: 'CE above 1,530.00',
      distance: '₹30.00 (2.0 %) to the CE level', price: '₹1,500.00', at: 'Wed 11 Nov close', change: '+₹20.00 (+1.35 %)', tone: 'gain',
      href: '/home?heatmap=INFY', side: 'CE', changePct: '+1.35 %', near: '2.0% below its trigger 1,530.00', runner: ''});
  });
  it('in session: the live price against the previous close, both levels, a passed level said so', () => {
    const row = pickRow(WAITING, LIVE, sectorOf);
    expect([row.price, row.at, row.change, row.levels]).toEqual(['₹1,512.50', 'at 10:20', '+₹12.50 (+0.83 %)', 'CE above 1,530.00 · PE below 1,490.00']);
    expect(row.distance).toBe('₹17.50 (1.2 %) to the CE level · ₹22.50 (1.5 %) to the PE level');
    expect(pickRow(WAITING, {...LIVE, price: 1535}, sectorOf).distance).toMatch(/^CE level passed/);
    // T-3799 (owner 17 Nov 2026): the chip says where the price is against each trigger, with the trigger's price
    expect(row.near).toBe('1.2% below its trigger 1,530.00 · 1.5% above its trigger 1,490.00');
    expect(pickRow(WAITING, {...LIVE, price: 1535}, sectorOf).near).toMatch(/^already above its trigger 1,530\.00/);
    expect(pickRow(WAITING, {...LIVE, price: 1480}, sectorOf).near).toMatch(/already below its trigger 1,490\.00$/);
  });
  it('no price and no sector are said, never a zero', () => {
    const row = pickRow({symbol: 'NEW', plain: {direction: 'PE, bearish'}, live: {state: 'WAITING', triggers: [{level: 10}]}});
    expect([row.price, row.change, row.distance, row.sector, row.levels]).toEqual(['No price', '', '', 'Sector not known', 'PE below 10.00']);
  });
  it('draws every field in that order, the name a link to the heatmap on it', () => {
    const html = renderToStaticMarkup(<PickRow row={pickRow(WAITING, null, sectorOf)} extra="On paper" />);
    const at = id => html.indexOf(`data-testid="${id}"`);
    // owner 12 Nov 2026 (compact tiles): name and side chip, then the number chips, then the one short line
    expect(at('pick-name')).toBeLessThan(at('pick-levels'));
    expect(at('pick-levels')).toBeLessThan(at('pick-price'));
    expect(at('pick-price')).toBeLessThan(at('pick-change'));
    expect(at('pick-change')).toBeLessThan(at('pick-distance'));
    expect(at('pick-distance')).toBeLessThan(at('pick-extra'));
    expect(html).toContain('href="/home?heatmap=INFY"');
    expect(heatmapHref('M&M')).toBe('/home?heatmap=M%26M');
  });
});

describe("Home pick news and live status", () => {
  it("renders backend articles and the actual lane outcome without client inference", () => {
    const row = pickRow(WAITING, {...LIVE,
      status: {word: "Refused", reason: "The option spread was too wide"},
      news: [{title: "INFY raises its guidance", sentiment: "positive", age: "2 h ago"}]}, sectorOf);
    const html = renderToStaticMarkup(<PickRow row={row} />);
    expect(html).toContain('data-testid="pick-status-word" data-tone="crit">');
    expect(html).toContain("The option spread was too wide");
    expect(html).toContain('data-testid="pick-news-chip" data-tone="ok"');
    expect(html).toContain("INFY raises its guidance · positive · 2 h ago");
  });
});
describe('the Dashboard pick cards', () => {
  const block = {desk_visible: true, state: 'UPCOMING', heading: 'For Fri 13 Nov: 2 picks', label: 'RESEARCH', target_session: '2026-11-13',
    picks: [WAITING, {symbol: 'PNB', close: 120, previous_close: 121, plain: {direction: 'PE, bearish'}, live: {state: 'WAITING', at: 'Wed 11 Nov close', triggers: [{level: 118, side: 'PE'}]}}]};
  const view = {desk: {count: 0}, plan: {tomorrow_watchlist: block}, sectorOf, readFailures: {}};
  it('Trade ideas shows the waiting ideas only; the list is in its own card (owner 12 Nov 23:55)', () => {
    const html = renderToStaticMarkup(deskCard(view).body);
    expect(html).not.toContain('desk-next-pick');
    expect(html).toContain('data-testid="desk-waiting"');
  });
  it('the watchlist card rows carry the same fields', () => {
    const [card] = watchlistCards(view);
    const html = renderToStaticMarkup(card.body);
    expect(html.match(/data-testid="pick-row"/g)).toHaveLength(2);
    expect(html).toContain('2.0% below its trigger 1,530.00');   // T-3799
    expect(html).toContain('title="₹30.00 (2.0 %) to the CE level"');   // the full sentence stays the chip's title
  });
});

describe('?heatmap=SYMBOL focuses the heatmap on the stock and its sector', () => {
  const groups = [{name: 'Information Technology', items: [{symbol: 'INFY', sector: 'Information Technology', currentPrice: 1500, dayChangePct: 1.2, quoteStatus: 'VALID'},
    {symbol: 'TCS', sector: 'Information Technology', currentPrice: 4000, dayChangePct: -0.4, quoteStatus: 'VALID'}]},
  {name: 'Financial Services', items: [{symbol: 'PNB', sector: 'Financial Services', currentPrice: 120, dayChangePct: -0.8, quoteStatus: 'VALID'}]}];
  it('reads the symbol from the address and finds its sector on the map', () => {
    expect(focusFromSearch('?heatmap=infy&tf=5m')).toBe('INFY');
    expect(focusFromSearch('')).toBe('');
    expect(heatFocus(groups, 'infy')).toEqual({symbol: 'INFY', sector: 'Information Technology'});
    expect(heatFocus(groups, 'ABC')).toEqual({symbol: 'ABC', sector: ''});
    expect(heatFocus(groups, '')).toBeNull();
  });
  it('marks that tile and its sector, and names them above the map', () => {
    const html = renderToStaticMarkup(<HeatBody universe={{name: 'NIFTY 50', items: groups.flatMap(g => g.items), status: 'OK'}} groups={groups} mode="sector"
      onOpen={() => {}} frozen="" fresh={{stale: false}} focus={heatFocus(groups, 'INFY')} />);
    expect(html.match(/data-focus="true"/g)).toHaveLength(1);
    expect(html).toMatch(/data-focus="true"[^>]*aria-current="true"[^>]*>[\s\S]*?INFY/);
    expect(html.match(/data-focus-sector="true"/g)).toHaveLength(1);
    expect(html).toMatch(/data-sector="Information Technology" data-focus-sector="true"/);
    expect(html).toContain('data-testid="heat-focus"');
  });
});

describe('the one detail popup: centred modal, KPI layout', () => {
  it('is a modal dialog over a dim, centred on the window', () => {
    const html = renderToStaticMarkup(<DrawerEntry open id="t" title="Details" onClose={() => {}}><p>x</p></DrawerEntry>);
    expect(html).toContain('role="dialog" aria-modal="true"');
    expect(html.indexOf('data-drawer-backdrop')).toBeLessThan(html.indexOf('class="ui-drawer"'));
  });
  it('a click outside the popup closes it; a click inside, or typed text, keeps it', () => {
    const inside = {}, outside = {};
    const box = {contains: n => n === inside};
    expect(closesOnOutside(box, outside, false)).toBe(true);
    expect(closesOnOutside(box, inside, false)).toBe(false);
    expect(closesOnOutside(box, outside, true)).toBe(false);
    expect(closesOnOutside(null, outside, false)).toBe(false);
  });
  it('lays out tiles, then the why line, then the compact table', () => {
    const html = renderToStaticMarkup(<DetailPanel tiles={[{key: 'a', label: 'Day high', value: '22,800.00', foot: 'Kite · 10:20'}]}
      why="A move past it is a level traders watch." rows={[{label: 'Source', value: 'Kite index quote'}, {label: 'Empty', value: ''}]} />);
    const at = s => html.indexOf(s);
    expect(at('data-tile="a"')).toBeGreaterThan(-1);
    expect(at('data-tile="a"')).toBeLessThan(at('data-detail-why'));
    expect(at('data-detail-why')).toBeLessThan(at('data-detail-table'));
    expect(html).toContain('<th scope="row">Source</th><td>Kite index quote</td>');
    expect(html).not.toContain('Empty');
  });
});
