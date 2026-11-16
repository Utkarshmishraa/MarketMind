// UI WP-2 (owner review spec 17 Nov 2026, Home H2 H4 H8): an empty Trade ideas card ranks info and says the market is
// closed off-market (never a STALE age); stock picks say Up pick / Down pick and "the level", never CE / PE; Kite alerts
// say Active / Off, never a bare "on" that reads like a cut account name. Fails on the old code: urgency act with no
// idea and an age chip off-market, a "PE" chip, "1 alert on Kite, 1 on". SIMULATED rows, no clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {deskCard} from '../components/dashboard/pickCards';
import PickRow, {pickLevelWords, pickSideWord} from '../components/dashboard/PickRow';
import {alertsHeadline, alertStatusWord, KiteAlertsBody} from '../components/dashboard/KiteAlerts';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');

describe('Trade ideas card (H2)', () => {
  it('off-market it says closed instead of an age; an empty card stays calm in its place', () => {
    const empty = deskCard({desk: {count: 0, watching: 0, asOf: '2026-11-16T10:00:00Z'}, closed: true});
    expect(empty).toMatchObject({urgency: 'act', calm: true});   // owner 6 Nov 2026: its place kept, no urgency word
    expect(empty.asOf).toBeUndefined();
    expect(renderToStaticMarkup(empty.chip)).toContain('Closed · last session');
    expect(deskCard({desk: {count: 2, asOf: '2026-11-16T10:00:00Z'}, closed: false})).toMatchObject({urgency: 'act', staleAfterS: 60});
  });
});

describe('stock picks without option words (H4)', () => {
  it('says Up pick / Down pick and the level', () => {
    expect(pickSideWord('PE')).toBe('Down pick');
    expect(pickSideWord('CE')).toBe('Up pick');
    expect(pickSideWord('CE · PE')).toBe('Up or down pick');
    expect(pickLevelWords('0.5 % to PE')).toBe('0.5 % to the level');
    expect(pickLevelWords('PE passed')).toBe('Level broken');
    const html = renderToStaticMarkup(<ul><PickRow row={{symbol: 'SBIN', href: '#', side: 'PE', price: '800', near: '0.5 % to PE', sector: 'Banks'}} /></ul>);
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
  });
});
