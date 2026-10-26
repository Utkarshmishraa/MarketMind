// T-2039 (owner 26 Oct): a Desk card whose entry has not been reached shows one plain line, "Not triggered — do not buy
// below <entry>", on the card's own entry (option premium for an option, share price for a stock). Fails on the old code:
// rows had no notTriggered line, so a card below its entry read like one to buy now. The stock card is the live /monitor
// read of 26 Oct 15:07 (anonymised: last price 7,021 vs entry 7,256); the option cards are SIMULATED.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-26T15:08:00+05:30');
const LIVE_STOCK = {event_id: '2fa83bf6b88dc68c', status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', event_at: '2026-10-26T09:45:00+05:30',
  equity_quote: {ltp: 7021.0, as_of: '2026-10-26T15:07:56+05:30', source: 'KITE_REST'},
  payload: {idea_id: 'a9d6a1952c7f1cd8', event_type: 'NEW_IDEA', symbol: 'STOCKX', side: 'BUY', price: 7256.0, contract: null,
    detail: {stop: 7100, targets: [7340], trigger_level: 7192.69}}};
const option = (id, ltp) => ({event_id: id, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: '2026-10-26T14:50:00+05:30',
  quote_display: {display_only: true, state: 'LIVE', ltp, as_of: '2026-10-26T15:07:50+05:30', source: 'ws'},
  payload: {idea_id: `i-${id}`, event_type: 'ACTIVATED', symbol: 'NIFTY', side: 'BUY', price: 112,
    contract: {tradingsymbol: 'NIFTY26O2725300CE', exchange: 'NFO', display_name: 'NIFTY OCT 25300 CE (SIMULATED)', underlying: 'NIFTY', option_type: 'CE'},
    detail: {stop: 90, targets: [140]}}});
const desk = items => R.buildDesk({monitor: {view: 'desk', as_of: '2026-10-26T15:08:00+05:30', config: {}, alerts: [], active: [], waiting: [],
  queue: {items, blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}}, ideas: [], history: []}, {now: NOW});
const rowOf = (d, id) => d.lanes.flatMap(l => l.rows).find(r => r.key === `q:${id}`);

describe('T-2039 a card below its entry says it is not triggered', () => {
  it('the live stock card (last 7,021 vs entry 7,256) says so on its share price', () => {
    const row = rowOf(desk([LIVE_STOCK]), LIVE_STOCK.event_id);
    expect(row.notTriggered).toBe('Not triggered — do not buy below 7,256.00 (share price)');
    expect(M.rowView(row, null, false).notTriggered).toBe(row.notTriggered);
  });
  it('an option card below its entry premium says so; at or above it, or with no live premium, nothing is said', () => {
    const d = desk([option('below', 104.5), option('above', 113), option('none', null)]);
    expect(rowOf(d, 'below').notTriggered).toBe('Not triggered — do not buy below 112.00 (option premium)');
    expect(rowOf(d, 'above').notTriggered).toBe('');
    expect(rowOf(d, 'none').notTriggered).toBe('');
  });
});
