// T-2050 (live 26 Oct, NIFTY 22600 CE): one position showed three stops: the Desk 150.60 (core trail), Trades 120 (your
// broker GTT) and the Chart "to your stop" from core's stop. The Tracker's level_sources.in_force (T-2003: your plan > your
// GTT > core rule) is THE stop on every reader; a tighter core trail is a second, labelled fact, never "the stop".
// T-2507 B2: the Desk shows no open trade any more (Trades, the chart and the alerts read the trade).
// Fails on the old readers: the Desk row said "SL 150.60", the risk step and the chart tile measured 150.60, the browser
// approach rule fired on the trail, and a USER_PLAN stop read "no stop" on Trades. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {chartKpis} from '../components/chart/chart-kpis.js';
import { tradeLines } from '../components/chart/trade-marks.js';

const require = createRequire(import.meta.url);
const {stopInForce} = require('../lib/stop-in-force.js');
const {positionLevels} = require('../lib/position-levels.js');   // the registry's trade-levels reader
const FX = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-10-26T06:00:00Z');   // 11:30 IST, SIMULATED
// the 26 Oct shape: core's rule stop 107.30 trailed to 150.60; your broker GTT stop 120 covers the whole quantity
const SOURCES = {in_force: {stop: 120, source: 'BROKER_GTT', label: 'your broker GTT stop'},
  mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 150.6, initial_stop: 107.3, trailed: true, targets: [190, 210]},
  yours: {source: 'BROKER_GTT', gtt_status: 'AVAILABLE', gtt_stop: 120, gtt_target: null, own_stop: null, own_stop_source: null}};
const ROW = {key: 'K1', position_id: 'P-SIM-1', tradingsymbol: 'NIFTY26OCT22600CE', name: 'NIFTY 22600 CE', exchange: 'NFO', side: 'BUY',
  option_type: 'CE', kind: 'OPTION', avg_price: 160, ltp: 152, quantity: 75, lots: 1, lot_size: 75, stop: 107.3, current_stop: 150.6,
  initial_stop: 107.3, stop_trailed: true, current_stop_source: 'MIA_RULE', risk_stop: 120, risk_stop_source: 'BROKER_GTT',
  level_sources: SOURCES, targets: [190, 210], r_multiple_now: -0.15, quote_age_seconds: 2, opened_at: '2026-10-26T04:30:00Z'};
const TRADE = {status: 'OPEN', side: 'BUY', quantity: 75, avg_price: 160, ltp: 152, anchor_entry: 160, lot_size: 75, kind: 'OPTION',
  levels: {status: 'AVAILABLE', stop: 107.3, current_stop: 150.6, targets: [190, 210]}, level_sources: SOURCES,
  risk_now: {stop: 120, stop_source: 'BROKER_GTT', r_multiple_now: -0.15},
  broker_gtt: {status: 'AVAILABLE', triggers: [{label: 'STOP_TRIGGER', trigger: 120, price: 119.5, quantity: 75, covers_position: true}]}};

describe('T-2050 one stop in force on every reader', () => {
  it('the shared rule: the stop in force, and a tighter core trail as its own labelled line', () => {
    const f = stopInForce(ROW);
    expect(f).toMatchObject({stop: 120, source: 'BROKER_GTT', trail: {stop: 150.6, word: 'Rule trail'}});
    expect(f.text).toBe('Rule trail 150.60 · your stop in force 120.00 (GTT)');
    // core in force: no second line
    expect(stopInForce({...ROW, level_sources: {...SOURCES, in_force: {stop: 150.6, source: 'MIA_RULE'}}}).trail).toBeNull();
    // a core stop LOOSER than your stop is not shown as a trail
    expect(stopInForce({...ROW, level_sources: {...SOURCES, mia: {...SOURCES.mia, stop: 110}}}).trail).toBeNull();
  });

  it('short positions: the stop is above, so a LOWER core trail is the tighter one', () => {
    const short = {...ROW, side: 'SELL', level_sources: {...SOURCES, in_force: {stop: 180, source: 'USER_PLAN'}, mia: {...SOURCES.mia, stop: 170, trailed: true}}};
    expect(stopInForce(short)).toMatchObject({stop: 180, source: 'USER_PLAN', trail: {stop: 170}});
    expect(stopInForce({...short, level_sources: {...short.level_sources, mia: {...SOURCES.mia, stop: 190}}}).trail).toBeNull();
  });

  it('the levels reader: SL is the stop in force with its source; the core trail is a labelled extra, never SL', () => {
    expect(positionLevels(ROW)).toMatchObject({stop: 120, source: 'BROKER_GTT', trailText: 'Rule trail 150.60'});
  });

  it('alerts: the approach check and the banner measure the stop in force, not the trail', () => {
    expect(FX.rowStop(ROW)).toBe(120);
    // the browser fallback (no server alerts_derived): 152 is 1.4 above the trail (would approach) but 32 above 120
    const out = FX.classify({now: NOW, alerts: [], active: [ROW], marketOpen: true});
    expect(out.some(e => e.event === 'STOP_APPROACHING')).toBe(false);
    const near = FX.classify({now: NOW, alerts: [], active: [{...ROW, ltp: 122}], marketOpen: true});
    expect(near.some(e => e.event === 'STOP_APPROACHING')).toBe(true);
  });

  it('Chart: "To your stop" is the distance to the stop in force; the trail line says it is not in force', () => {
    const t0 = Math.floor(Date.parse('2026-10-26T09:15:00+05:30') / 1000);
    const closed = [0, 1].map(i => ({time: t0 + i * 300, open: 150, high: 155, low: 148, close: 152, volume: 10}));
    const tile = chartKpis({d: {closed, lastPrice: 152, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade: TRADE}, staleSeconds: 60}).find(k => k.id === 'stop');
    expect(tile).toMatchObject({value: '32.00', unit: 'away', change: '−₹2,400'});
    expect(tile.detail).toContain('Rule trail 150.60 · your stop in force 120.00 (GTT)');
    const titles = tradeLines(TRADE, []).lines.map(l => l.title);
    expect(titles).toContain('YOUR GTT STOP 120.00 · IN FORCE');
    expect(titles).toContain('RULE TRAIL 150.60 (not in force)');
  });

});

// Live 29 Oct 03:20 (776ac4f2), RELIANCE NOV 1200 CE (anonymised STKB, the live read's level fields): bought at 32.15
// (1,000), core's rule stop 33.90 trailed to 38.15, no GTT and no own plan, so the core rule stop 38.15 is in force. The
// Trades "Targets & stop" card said "core's rule stop ₹33.90" and its rule table "Stop (core rule) 33.90" beside the Desk
// and Chart 38.15: ruleLevels read levels.stop (the stop at entry) instead of the stop in force.
const STKB = {status: 'OPEN', side: 'BUY', quantity: 1000, avg_price: 32.15, entry_price: 32.15, anchor_entry: 39.35, ltp: 22.4,
  lot_size: 500, kind: 'OPTION', exchange: 'NFO',
  levels: {status: 'AVAILABLE', stop: 33.9, targets: [43.05, 46.4, 49.9], trailing_stop: 38.15, current_stop: 38.15},
  level_sources: {in_force: {stop: 38.15, source: 'MIA_RULE', label: 'the rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 38.15, initial_stop: 33.9, trailed: true, targets: [43.05, 46.4, 49.9]},
    yours: {source: 'BROKER_GTT', gtt_status: 'NO_MATCHING_ACTIVE_EXIT', gtt_stop: null, own_stop: null}},
  risk_now: {stop: 38.15, stop_source: 'MIA_RULE', risk_at_stop: null, r_multiple_now: -5.57},
  broker_gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}};

