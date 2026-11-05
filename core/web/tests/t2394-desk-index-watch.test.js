// T-2394 (live 30 Oct 09:39): the Desk's NIFTY index-watch row ("NIFTY levels", information only) read
// 'TRIGGER UNKNOWN · STOP none set · NOW UNKNOWN · UNKNOWN · quote time missing' while the 09:30 plan had both levels and
// the NIFTY price was live in the top bar; the 10:03 NIFTY 22900 CE contract watch beside it read the same codes. Root
// cause: ticketOf read a watch row through the cards of the other watch kinds (a 'Trigger' card, s.ltp), which neither
// watch event carries. Fails on the old code. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const V = require('../lib/desk-logic/desk-view.js');

const NOW = Date.parse('2026-10-30T06:01:40Z');   // 11:31:40 IST
const PLAN = {event_id: 'INDEX_PLAN:NIFTY:2026-10-30', event_at: '2026-10-30T09:30:00+05:30', source: 'IDEAS', category: 'INDEX_PLAN', symbol: 'NIFTY',
  status: 'PENDING_APPROVAL', segment: 'FNO', desk_action: 'WATCH',
  payload: {symbol: 'NIFTY', bullish_above: 22961.95, bearish_below: 22920.1, upside: [23038, 23103], downside: [22844, 22779], session: '2026-10-30'}};
const CE = {tradingsymbol: 'NIFTY26N0922900CE', exchange: 'NFO', option_type: 'CE', strike: 22900, lot_size: 65, underlying: 'NIFTY', expiry: '2026-11-09',
  display_name: 'NIFTY 9th w NOV 22900 CE', instrument_token: 10214146};
const WATCH = {event_id: 'W-1', event_at: '2026-10-30T10:03:00+05:30', source: 'IDEAS', category: 'WATCHLIST', symbol: 'NIFTY', status: 'PENDING_APPROVAL',
  segment: 'FNO', desk_action: 'WATCH',
  payload: {event_type: 'WATCHLIST', idea_id: 'I-22900', kind: 'OPTION', side: 'BUY', symbol: 'NIFTY', price: 273.65, contract: CE,
    detail: {level: 22961.95, spot: 22968.95, reasons: ['above previous-day high 22,961.95 since 09:48 IST']}},
  quote_display: {state: 'LIVE', bid: 299.4, ask: 300.35, ltp: 301.55, as_of: '2026-10-30T06:01:39+00:00', source: 'KITE_WS_LIVE', reason: null}};
const IDEA = {idea_id: 'I-22900', status: 'WATCHLIST', symbol: 'NIFTY', kind: 'OPTION', contract: CE, entry: 0, stop: 216.35, targets: [330, 360]};
const INDICES = {indices: [{symbol: 'NIFTY', last: 23031.25, timestamp: '2026-10-30T11:31:38+05:30'}, {symbol: 'BANKNIFTY', last: 51000, timestamp: '2026-10-30T11:31:38+05:30'}],
  orchestrator: {observed_at: '2026-10-30T06:01:38+00:00'}};
const session = {mode: 'LIVE', calendar_verified: true};
const monitor = {config: {quote_stale_seconds: 60}, active: [], waiting: [], alerts: [], queue: {items: [], watch: [PLAN, WATCH]}};

function ticket(indices) {
  const src = M.srcBundle({monitor, session, ideas: [IDEA], indices});
  const desk = M.buildDesk(src, {now: NOW});
  const pick = key => {
    const row = desk.rows.find(r => r.key === key);
    return {row, T: V.ticketOf(row, M.caseSteps(row, src, {now: NOW}), src, NOW)};
  };
  return {index: pick(`watch:${PLAN.event_id}`), contract: pick(`watch:${WATCH.event_id}`)};
}
const shown = T => JSON.stringify({entry: T.entry, stop: T.stop, now: T.now, age: T.age});

describe('T-2394 the Desk index-watch row and its contract watch', () => {
  it('the index watch shows both triggers and the live NIFTY price, never UNKNOWN', () => {
    const {row, T} = ticket(INDICES).index;
    expect(T.entry.value).toBe('above 22,961.95 / below 22,920.10');
    expect(T.now.value).toBe('23,031.25');
    expect(T.now.sub).toMatch(/NIFTY index · live/);
    expect(T.age).toBe('');   // a fresh price shows no age chip (T-1445); its time is the tooltip
    expect(T.ageTitle).toMatch(/^Quote of /);
    expect(T.stop.value).toBe('none');
    expect(row.metric).toBe('23,031.25');
    expect(shown(T)).not.toMatch(/UNKNOWN/);
  });

  it('without the index read it says the price is not available, in words', () => {
    const {T} = ticket(null).index;
    expect(T.entry.value).toBe('above 22,961.95 / below 22,920.10');
    expect(T.now.value).toBe('not available');
    expect(T.age).toBe('NIFTY price not available');
    expect(ticket(null).contract.T.entry.sub).toMatch(/NIFTY above · NIFTY 22,968\.95 at the event/);   // no live index: the event spot, said so
    expect(shown(T)).not.toMatch(/UNKNOWN/);
  });

  it('the index contract watch shows its underlying trigger, the idea stop and the live premium', () => {
    const {T} = ticket(INDICES).contract;
    expect(T.entry).toMatchObject({label: 'TRIGGER', value: '22,961.95'});
    expect(T.entry.sub).toMatch(/NIFTY above · NIFTY now 23,031\.25/);
    expect(T.entry.sub).toMatch(/alert 10:03/);   // owner 5 Nov 11:15: the alert's trigger time on the face   // owner 5 Nov: the underlying's live value beside the trigger
    expect(T.stop.value).toBe('216.35');
    expect(T.now.value).toBe('300.35');
    expect(T.targets.map(t => t.value)).toEqual(['330.00', '360.00']);
    expect(T.direction).toMatch(/BUY/);
    expect(shown(T)).not.toMatch(/UNKNOWN/);
  });
});
