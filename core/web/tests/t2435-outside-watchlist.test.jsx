// T-2435 your watchlist of outside calls (owner 30 Oct 2026): search a contract (Liquide / Telegram block copying), add
// it with optional levels as Watching or Bought, see MarketMind's rule checks, and follow it on the Desk with the live
// price, the distance to each level and your Kite position. Before T-2435 the search / watchlist / mark requests, the
// Desk card model and the OUTSIDE_CALL_LEVEL alert effect did not exist, so every test here failed. SIMULATED fixtures.
import {describe, expect, it, vi} from 'vitest';
import {createRequire} from 'module';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {callBody, checkView, fetchWatchlist, levelsBody, markCall, searchContracts, verdictView} from '../components/paper-ledger/outside-calls.js';
import {STATE_WORDS, WATCHLIST_LABEL, contractOptions, distanceText, watchCardView, watchlistView} from '../components/desk/outside-watchlist-model.js';
import DeskOutsideWatchlist, {AddCallForm} from '../components/desk/DeskOutsideWatchlist.jsx';

const require = createRequire(import.meta.url);
const fx = require('../lib/desk-logic/alerts-fx.js');
const BASE = '/api/ideas/api/ideas/outside-calls';
const ok = body => ({ok: true, json: async () => body});
const HIT = {instrument_token: 12345, tradingsymbol: 'NIFTY26N0322750CE', label: 'NIFTY 3 Nov 2026 22750 CE', lot_size: 65};
const VERDICT = {label: "MarketMind's rule checks — not advice, you decide", passes: false, text: 'Skip: chasing: buy price 250 is 14% past the entry 219',
  checks: [{check: 'Liquidity', ok: true, text: 'spread 0.4%'}, {check: 'Chase', ok: false, text: 'buy price 250 is 14% past'},
    {check: 'Time left', ok: null, text: '300 min to the F&O close'}]};

const card = (over = {}) => ({call_id: 'oc-1', source: 'Liquide', state: 'WATCHING', contract: 'NIFTY 3 Nov 2026 22750 CE',
  summary: 'NIFTY 3 Nov 2026 22750 CE: buy above 219, targets 250 / 270, stop 180', called_at: '2026-11-02T10:20:00+05:30',
  price: 221, price_at: '2026-11-02T10:30:00+05:30', fresh: true, price_note: null, entry_kind: 'ABOVE',
  entry: {level: 219, points: -2, pct: -0.9}, stop: {level: 180, points: -41, pct: -18.6},
  targets: [{level: 250, points: 29, pct: 13.1}, {level: 270, points: 49, pct: 22.2}], alerted: ['ENTRY'], verdict: VERDICT,
  label: WATCHLIST_LABEL, watched: true, ...over});

describe('your watchlist: requests', () => {
  it('searches, saves the searched contract with its levels and state, reads the watchlist and marks a call', async () => {
    const fetcher = vi.fn().mockResolvedValue(ok({ok: true}));
    vi.stubGlobal('window', {});
    try {
      await searchContracts(fetcher, 'NIFTY 22750 CE');
      await fetchWatchlist(fetcher);
      await markCall(fetcher, 'oc-1', 'BOUGHT');
    } finally { vi.unstubAllGlobals(); }
    const [[searchUrl], [listUrl, listInit], [markUrl, markInit]] = fetcher.mock.calls;
    expect(searchUrl).toBe(`${BASE}/search?q=NIFTY%2022750%20CE`);
    expect([listUrl, listInit.method]).toEqual([`${BASE}/watchlist`, 'GET']);
    expect([markUrl, JSON.parse(markInit.body)]).toEqual([`${BASE}/oc-1/mark`, {mark: 'BOUGHT'}]);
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

  it('a watching card says the price with its time, the distance to every level, what alerted and offers Bought / Withdraw', () => {
    const v = watchCardView(card());
    const lines = Object.fromEntries(v.lines);
    expect(lines['Entry above']).toBe('219.00 (2.00 below the price, −0.9%)');
    expect(lines.Stop).toBe('180.00 (41.00 below the price, −18.6%)');
    expect(lines['Target 1']).toBe('250.00 (29.00 above the price, +13.1%)');
    expect(lines.Alerted).toBe('entry reached');
    expect(lines.Price).toMatch(/^221.00 at /);
    expect([v.state, v.source, v.label, v.tone]).toEqual(['Watching', 'Liquide', WATCHLIST_LABEL, 'good']);
    expect(v.actions.map(a => a.mark)).toEqual(['BOUGHT', 'WITHDRAWN']);
    expect(v.verdict.headline).toBe(VERDICT.text);
  });

  it('a bought card shows the linked Kite position P&L, or says it was not found; a stale price is labelled', () => {
    const v = watchCardView(card({state: 'BOUGHT', alerted: ['ENTRY', 'STOP'],
      position: {status: 'OPEN', quantity: 65, avg_price: 220, pnl: 650}}));
    expect(Object.fromEntries(v.lines)['Your Kite position']).toMatch(/^open 65 at 220.00, P&L /);
    expect(v.tone).toBe('bad');
    expect(v.actions.map(a => a.mark)).toEqual(['CLOSED', 'WITHDRAWN']);   // T-2425: a bought call pasted by mistake can be withdrawn too
    const none = watchCardView(card({state: 'BOUGHT', position: null, position_note: 'no Kite position on this contract today', fresh: false, price_note: 'market closed'}));
    const lines = Object.fromEntries(none.lines);
    expect(lines['Your Kite position']).toBe('no Kite position on this contract today');
    expect(lines.Price).toMatch(/\(market closed\)$/);
    const watchOnly = Object.fromEntries(watchCardView(card({entry: null, stop: null, targets: [], paper: 'watch only'})).lines);
    expect(watchOnly.Levels).toBe('none given: price only, no level alerts');
  });

  it('the list says the session state and the cap; the contract picker lists label and lot', () => {
    const view = watchlistView({cards: [card()], in_session: false, capped: 2, cap: 20, cap_reason: null});
    expect(view.session).toMatch(/^Market closed/);
    expect(view.capNote).toMatch(/^2 older calls are listed without a live price/);
    expect(contractOptions([HIT])).toEqual([{value: '12345', label: 'NIFTY 3 Nov 2026 22750 CE · lot 65', item: HIT}]);
    expect(distanceText({level: 219, points: 0})).toBe('219.00 (at the price)');
    expect(STATE_WORDS.WITHDRAWN).toBe('Withdrawn');
  });

  it('the Desk section renders the label, the add button and, in the form, search first with the paste path second', () => {
    const qc = new QueryClient();
    const html = renderToStaticMarkup(<QueryClientProvider client={qc}><DeskOutsideWatchlist fetcher={vi.fn()} /></QueryClientProvider>);
    expect(html).toContain('Your watchlist (outside calls)');
    expect(html).toContain(WATCHLIST_LABEL);
    expect(html).toContain('data-testid="outside-add"');
    const form = renderToStaticMarkup(<AddCallForm fetcher={vi.fn()} />);
    for (const id of ['outside-search', 'outside-entry-kind', 'outside-entry', 'outside-stop', 'outside-targets', 'outside-lot', 'outside-source', 'outside-state', 'outside-check', 'outside-save']) {
      expect(form).toContain(`data-testid="${id}"`);
    }
    expect(form).toContain('value="Liquide"');
    expect(form).toContain('Paste the call text instead');
    expect(form.indexOf('outside-search')).toBeLessThan(form.indexOf('outside-check'));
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
