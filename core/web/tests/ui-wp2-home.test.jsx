// UI WP-2 (owner review spec 17 Nov 2026, Home H2 H4 H8): an empty Trade ideas card ranks info and says the market is
// closed off-market (never a STALE age); stock picks say Up pick / Down pick and "the level", never CE / PE; Kite alerts
// say Active / Off, never a bare "on" that reads like a cut account name. Fails on the old code: urgency act with no
// idea and an age chip off-market, a "PE" chip, "1 alert on Kite, 1 on". SIMULATED rows, no clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {deskCard} from '../components/dashboard/pickCards';
import PickRow, {pickSideWord} from '../components/dashboard/PickRow';
import {alertsHeadline, alertStatusWord, KiteAlertsBody, rowStatusWord} from '../components/dashboard/KiteAlerts';
import {RESEARCH_CHIP, splitPicks, watchlistCards} from '../components/dashboard/pickCards';
import {eventWords} from '../components/dashboard/model';
import {pageOrder} from '../lib/urgency';
import {LAYOUT} from '../lib/ui-layout.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('Trade ideas card (H2)', () => {
  it('off-market it says closed instead of an age; an empty card stays calm in its place', () => {
    const empty = deskCard({desk: {count: 0, watching: 0, asOf: '2026-11-16T10:00:00Z'}, closed: true});
    expect(empty).toMatchObject({urgency: 'act', calm: true});   // owner 6 Nov 2026: its place kept, no urgency word
    expect(empty.asOf).toBeUndefined();
    expect(renderToStaticMarkup(empty.chip)).toContain('Closed · as of close');   // lib/data-freshness CLOSED_CHIP
    expect(deskCard({desk: {count: 2, asOf: '2026-11-16T10:00:00Z'}, closed: false})).toMatchObject({urgency: 'act', staleAfterS: 60});
  });
});

describe('stock picks without option words (H4)', () => {
  it('says Up pick / Down pick and the level', () => {
    expect(pickSideWord('PE')).toBe('Down pick');
    expect(pickSideWord('CE')).toBe('Up pick');
    expect(pickSideWord('CE · PE')).toBe('Up or down pick');
    const html = renderToStaticMarkup(<ul><PickRow row={{symbol: 'SBIN', href: '#', side: 'PE', price: '800', near: '0.5% above its trigger 796.00', sector: 'Banks'}} /></ul>);
    expect(text(html)).toContain('0.5% above its trigger 796.00');
    expect(text(html)).not.toMatch(/\bPE\b/);
    expect(text(html)).toContain('Down pick');
  });
});

describe('Kite alerts words (H8)', () => {
  it('a status word and a full count line', () => {
    expect(alertStatusWord('on')).toBe('Active');
    expect(alertStatusWord('disabled')).toBe('Disabled');
    expect(alertsHeadline([{status: 'on'}, {status: 'disabled'}])).toBe('2 alerts on Kite · 1 active');
    const html = renderToStaticMarkup(<KiteAlertsBody data={{state: 'ok', headline: '1 alert on Kite, 1 on', rows: [{id: 'a', name: 'COCHINSHIP', status: 'on', condition: 'last price above 1,500'}], basis: 'x'}} now={0} />);
    expect(text(html)).toContain('1 alert on Kite · 1 active');
    expect(text(html)).toContain('COCHINSHIP Active');
    expect(text(html)).not.toMatch(/\bon Kite, 1 on\b/);
    // T-4275 (live review 20 Nov 2026: a 9 Sep trigger read 'Active'): an alert that already triggered and is still on says so
    const old = renderToStaticMarkup(<KiteAlertsBody data={{state: 'ok', rows: [{id: 'b', name: 'COCHINSHIP', status: 'on', condition: 'last price above 1,550', last_triggered: '2026-09-09T14:36:00+05:30'}], basis: 'x'}} now={Date.parse('2026-11-20T04:30:00+05:30')} />);
    expect(text(old)).toContain('COCHINSHIP Triggered, still on');
    expect(rowStatusWord({status: 'on'})).toBe('Active');
  });
});

// UI WP-2 part 2 (spec H5 H6 H7 H11 H14)
describe('Home part 2', () => {
  it('events put the IST time first and drop the issuer\'s ISO day and zone (H11)', () => {
    expect(eventWords('US oil stocks report: scheduled 21:00 IST, 2026-11-18 10:30 EST')).toBe('21:00 · US oil stocks report');
    expect(eventWords('RBI MPC policy decision')).toBe('RBI MPC policy decision');
  });
  it('a long list shows its first picks and the rest under Show all (H6)', () => {
    const items = Array.from({length: 12}, (_, i) => ({symbol: `S${i}`}));
    const [first, rest] = splitPicks(items);
    expect(first).toHaveLength(LAYOUT.lists.groupRows);
    expect(rest).toHaveLength(12 - LAYOUT.lists.groupRows);
    expect(splitPicks(items.slice(0, 3))[1]).toEqual([]);
  });
  it('the research tag is plain words with a tooltip (H5)', () => {
    expect(RESEARCH_CHIP.text).toBe('Research · not tested');
  });
  it('off-market the recap, the watchlist and how it did come before the events and the indices (H14)', () => {
    const order = pageOrder('dashboard', 'closed');
    expect(order.indexOf('phase')).toBeLessThan(order.indexOf('watchlist'));
    expect(order.indexOf('watchlist-results')).toBeLessThan(order.indexOf('events'));
    expect(order.indexOf('events')).toBeLessThan(order.indexOf('n50'));
  });
  it('once the evening list replaced the provisional one, its change line heads the watchlist and no provisional card is drawn (H7)', () => {
    const block = {state: 'UPCOMING', label: 'RESEARCH', title: "Tomorrow's watchlist", heading: 'For Tue 17 Nov: 1 pick', target_session: '2026-11-17',
      provisional: false, changes: {text: 'Since 15:10: added TMPV, dropped NMDC'}, picks: [{symbol: 'SBIN', plain: {direction: 'CE'}}]};
    const cards = watchlistCards({plan: {tomorrow_watchlist: block}});
    expect(cards.map(c => c.id)).not.toContain('provisional');
    const html = renderToStaticMarkup(cards.find(c => c.id === 'watchlist').body);
    expect(html).toContain('data-testid="watchlist-changes"');
    expect(html).toContain('Research · not tested');
  });
});
