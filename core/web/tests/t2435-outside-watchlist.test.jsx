// T-2435 outside calls (owner 30 Oct 2026): the contract search, the open-calls read, the save body, MarketMind's rule
// checks and the OUTSIDE_CALL_LEVEL alert effect. Part 9 (owner 4 Nov 2026): the Desk's 'Your watchlist' section is
// removed; the service, the Paper page's outside calls, News and Research keep these. SIMULATED fixtures.
import {describe, expect, it, vi} from 'vitest';
import {createRequire} from 'module';
import {callBody, checkView, fetchWatchlist, levelsBody, searchContracts, verdictView} from '../components/paper-ledger/outside-calls.js';
import * as outsideCalls from '../components/paper-ledger/outside-calls.js';

const require = createRequire(import.meta.url);
const fx = require('../lib/desk-logic/alerts-fx.js');
const BASE = '/api/ideas/outside-calls';
const ok = body => ({ok: true, json: async () => body});
const HIT = {instrument_token: 12345, tradingsymbol: 'NIFTY26N0322750CE', label: 'NIFTY 3 Nov 2026 22750 CE', lot_size: 65};
const VERDICT = {label: "MarketMind's rule checks — not advice, you decide", passes: false, text: 'Skip: chasing: buy price 250 is 14% past the entry 219',
  checks: [{check: 'Liquidity', ok: true, text: 'spread 0.4%'}, {check: 'Chase', ok: false, text: 'buy price 250 is 14% past'},
    {check: 'Time left', ok: null, text: '300 min to the F&O close'}]};


describe('your watchlist: requests', () => {
  it('searches contracts and reads the open calls (the Research page and News still use both)', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({ok: true}));
    vi.stubGlobal('window', {});
    try {
      await searchContracts(fetcher, 'NIFTY 22750 CE');
      await fetchWatchlist(fetcher);
    } finally { vi.unstubAllGlobals(); }
    const [[searchUrl], [listUrl, listInit]] = fetcher.mock.calls;
    expect(searchUrl).toBe(`${BASE}/search?q=NIFTY%2022750%20CE`);
    expect([listUrl, listInit.method]).toEqual([`${BASE}/watchlist`, 'GET']);
  });

  it('the search form becomes the contract token, the optional levels and the state; the paste path is unchanged', () => {
    const form = {contract: HIT, entryKind: 'ABOVE', entry: ' 219 ', stop: '180', targets: '250/270, 300', lot: '', source: ' Liquide ', state: 'BOUGHT'};
    expect(callBody(form)).toEqual({instrument_token: 12345, source: 'Liquide', state: 'BOUGHT',
      levels: {entry_kind: 'ABOVE', entry: '219', stop: '180', targets: ['250', '270', '300']}});
    expect(levelsBody({entryKind: 'RANGE', entryLow: '210', entryHigh: '219', entry: '1'})).toEqual({entry_kind: 'RANGE', entry_low: '210', entry_high: '219'});
    expect(levelsBody({})).toEqual({entry_kind: 'ABOVE'});   // watch only: no level
    expect(callBody({text: 'x', source: '', state: 'WATCHING'})).toEqual({text: 'x', source: 'Liquide', state: 'WATCHING'});
  });
});

describe('your watchlist: the rule checks and the card in plain words', () => {
  it('the check shows the server verdict with its label; never an approval', () => {
    const view = checkView({ok: true, summary: 'NIFTY 3 Nov 2026 22750 CE: watch only (no levels given)', source: 'Liquide',
      called_at: '2026-11-02T10:20:00+05:30', paper: 'watch only: not scored', verdict: VERDICT});
    expect(view.lines.at(-1)).toBe('Note: watch only: not scored');
    expect(view.verdict).toMatchObject({headline: VERDICT.text, tone: 'bad', label: VERDICT.label});
    expect(view.verdict.lines.map(l => l.mark)).toEqual(['ok', 'no', 'fact']);
    expect(verdictView({...VERDICT, passes: true, text: 'Passes our checks'}).tone).toBe('good');
  });

  it('Part 9 (owner 4 Nov): the Desk no longer has a watchlist section; its card model and mark request are gone', () => {
    expect(outsideCalls.markCall).toBeUndefined();   // only the removed Desk section marked a call
    expect(Object.keys(import.meta.glob('../components/desk/*OutsideWatchlist*'))).toEqual([]);
    expect(Object.keys(import.meta.glob('../components/desk/outside-watchlist-model.js'))).toEqual([]);
  });
});

describe('your watchlist: the alert reaches the app shell like MarketMind alerts', () => {
  it('an OUTSIDE_CALL_LEVEL feed row is a chime + banner effect with the server title, without a position', () => {
    const now = Date.parse('2026-11-02T05:01:00Z');
    const alert = {event_id: 'a1', alert_key: 'k1', event_type: 'OUTSIDE_CALL_LEVEL', category: 'OUTSIDE_CALL',
      event_at: '2026-11-02T05:00:30Z', tradingsymbol: 'NIFTY26N0322750CE',
      title: 'Your outside call (Liquide): NIFTY 3 Nov 2026 22750 CE reached the entry 219 (now 221)'};
    const [effect] = fx.classify({now, alerts: [alert], active: [], derived: []});
    expect(effect).toMatchObject({event: 'OUTSIDE_CALL_LEVEL', detail: alert.title, tradingsymbol: 'NIFTY26N0322750CE'});
    expect(fx.CONFIG.events.OUTSIDE_CALL_LEVEL).toMatchObject({sound: 'chime', banner: true});
    expect(fx.classify({now, alerts: [{...alert, category: 'OTHER'}], active: [], derived: []})).toEqual([]);
  });
});
