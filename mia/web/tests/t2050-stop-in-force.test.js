// T-2050 (live 26 Oct, NIFTY 22600 CE): one position showed three stops: the Desk 150.60 (MIA trail), Trades 120 (your
// broker GTT) and the Chart "to your stop" from MIA's stop. The Tracker's level_sources.in_force (T-2003: your plan > your
// GTT > MIA rule) is THE stop on every reader; a tighter MIA trail is a second, labelled fact, never "the stop".
// Fails on the old readers: the Desk row said "SL 150.60", the risk step and the chart tile measured 150.60, the browser
// approach rule fired on the trail, and a USER_PLAN stop read "no stop" on Trades. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {chartKpis} from '../components/chart/chart-kpis.js';
import {tradeLines} from '../components/chart/model.js';
import {entryStopOf, openRowLevels, ruleLevels, stopSourceWord} from '../components/personal/model.js';
import {keyCards, priceLadder} from '../components/personal/plain.js';

const require = createRequire(import.meta.url);
const {stopInForce} = require('../lib/stop-in-force.js');
const M = require('../lib/desk-logic/desk-model.js');
const {positionLevels} = require('../lib/position-levels.js');   // T-2507 audit M7: the one levels reader
const F = require('../lib/desk-logic/desk-format.js');
const FX = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-10-26T06:00:00Z');   // 11:30 IST, SIMULATED
// the 26 Oct shape: MIA's rule stop 107.30 trailed to 150.60; your broker GTT stop 120 covers the whole quantity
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
  it('the shared rule: the stop in force, and a tighter MIA trail as its own labelled line', () => {
    const f = stopInForce(ROW);
    expect(f).toMatchObject({stop: 120, source: 'BROKER_GTT', trail: {stop: 150.6, word: 'MIA trail'}});
    expect(f.text).toBe('MIA trail 150.60 · your stop in force 120.00 (GTT)');
    // MIA in force: no second line
    expect(stopInForce({...ROW, level_sources: {...SOURCES, in_force: {stop: 150.6, source: 'MIA_RULE'}}}).trail).toBeNull();
    // a MIA stop LOOSER than your stop is not shown as a trail
    expect(stopInForce({...ROW, level_sources: {...SOURCES, mia: {...SOURCES.mia, stop: 110}}}).trail).toBeNull();
  });

  it('short positions: the stop is above, so a LOWER MIA trail is the tighter one', () => {
    const short = {...ROW, side: 'SELL', level_sources: {...SOURCES, in_force: {stop: 180, source: 'USER_PLAN'}, mia: {...SOURCES.mia, stop: 170, trailed: true}}};
    expect(stopInForce(short)).toMatchObject({stop: 180, source: 'USER_PLAN', trail: {stop: 170}});
    expect(stopInForce({...short, level_sources: {...short.level_sources, mia: {...SOURCES.mia, stop: 190}}}).trail).toBeNull();
  });

  it('Desk MY TRADES row: SL is the stop in force with its source; the MIA trail is a labelled extra, never SL', () => {
    const lv = positionLevels(ROW);
    expect(lv).toMatchObject({stop: 120, source: 'BROKER_GTT', trailText: 'MIA trail 150.60'});
    const desk = M.buildDesk({session: {mode: 'LIVE', calendar_verified: true}, limits: {}, monitor: {config: {}, active: [ROW], waiting: [], alerts: [], queue: {}}}, {now: NOW});
    const row = desk.byKey.get('pos:K1');
    expect(row.lvl).toContain('SL 120.00 (GTT)');
    expect(row.lvl).toContain('MIA trail 150.60');
    expect(row.lvl).not.toContain('SL 150.60');
    expect(row.stopNow).toBe(120);
    // the case risk step measures the loss at the stop in force
    const risk = M.caseSteps(row, {monitor: {}, riskDay: {}}, {now: NOW}).find(s => s.id === 'risk');
    expect(risk.lines.find(l => l.k === 'At current stop').v).toContain('if the stop 120.00 fills');
  });

  it('Desk plain words (quick view sentence): the loss is at the stop in force; the trail rides beside it', () => {
    const plain = F.plainPosition(ROW, {noPnl: true});
    expect(plain.risk.text).toContain('to the stop ₹120.00');
    const card = plain.cards.find(c => c.label === 'Stop ₹');
    expect(card.value).toBe('120.00');
    expect(card.sub).toContain('MIA trail 150.60');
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
    expect(tile.help).toContain('MIA trail 150.60 · your stop in force 120.00 (GTT)');
    const titles = tradeLines(TRADE, []).lines.map(l => l.title);
    expect(titles).toContain('YOUR GTT STOP 120.00 · IN FORCE');
    expect(titles).toContain('MIA TRAIL 150.60 (not in force)');
  });

  it('Trades: the row and the Stop card show the stop in force; a USER_PLAN source is "your stop", not "no stop"', () => {
    const levels = openRowLevels(TRADE);
    expect(levels.find(l => l.key === 'stop')).toMatchObject({value: '120.00', secondary: 'GTT'});
    expect(levels.find(l => l.key === 'trail')).toMatchObject({label: 'MIA trail', value: '150.60'});
    const card = keyCards(TRADE, {open: true, now: NOW}).find(c => c.key === 'stop');
    expect(card.value).toBe('120.00');
    expect(card.sub).toContain('MIA trail 150.60 (not in force)');
    expect(priceLadder(TRADE, {open: true}).map(r => r.label)).toEqual(expect.arrayContaining(['Stop', 'MIA trail']));
    expect(stopSourceWord('USER_PLAN')).toBe('your stop');
    const own = {...TRADE, level_sources: {...SOURCES, in_force: {stop: 125, source: 'USER_PLAN'}}, risk_now: {stop: 125, stop_source: 'USER_PLAN'}};
    expect(openRowLevels(own).find(l => l.key === 'stop')).toMatchObject({value: '125.00', title: 'Stop in force · your stop'});
  });
});

// Live 29 Oct 03:20 (776ac4f2), RELIANCE NOV 1200 CE (anonymised STKB, the live read's level fields): bought at 32.15
// (1,000), MIA's rule stop 33.90 trailed to 38.15, no GTT and no own plan, so the MIA rule stop 38.15 is in force. The
// Trades "Targets & stop" card said "MIA's rule stop ₹33.90" and its rule table "Stop (MIA rule) 33.90" beside the Desk
// and Chart 38.15: ruleLevels read levels.stop (the stop at entry) instead of the stop in force.
const STKB = {status: 'OPEN', side: 'BUY', quantity: 1000, avg_price: 32.15, entry_price: 32.15, anchor_entry: 39.35, ltp: 22.4,
  lot_size: 500, kind: 'OPTION', exchange: 'NFO',
  levels: {status: 'AVAILABLE', stop: 33.9, targets: [43.05, 46.4, 49.9], trailing_stop: 38.15, current_stop: 38.15},
  level_sources: {in_force: {stop: 38.15, source: 'MIA_RULE', label: 'MIA rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 38.15, initial_stop: 33.9, trailed: true, targets: [43.05, 46.4, 49.9]},
    yours: {source: 'BROKER_GTT', gtt_status: 'NO_MATCHING_ACTIVE_EXIT', gtt_stop: null, own_stop: null}},
  risk_now: {stop: 38.15, stop_source: 'MIA_RULE', risk_at_stop: null, r_multiple_now: -5.57},
  broker_gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}};

describe('T-2050 live 29 Oct: the Trades rule levels show the stop in force', () => {
  it('one stop 38.15 (MIA rule) in force; 33.90 is only the stop at entry of trade R', () => {
    const lv = ruleLevels(STKB);
    const stops = lv.rows.filter(r => r.key === 'stop' || r.key === 'trail');
    expect(stops).toHaveLength(1);
    expect(stops[0]).toMatchObject({key: 'stop', label: 'Stop in force (MIA rule)', value: 38.15});
    expect(lv.stopText).toBe('Stop in force ₹38.15 (MIA rule)');
    expect(JSON.stringify(lv)).not.toMatch(/33\.9/);
    expect(entryStopOf(STKB).stop).toBe(33.9);   // trade R's base, shown as "Stop at entry" only
  });
  it('your GTT in force: the tighter MIA trail is the labelled second line; a closed leg keeps its levels at entry', () => {
    const gtt = {...STKB, level_sources: {...STKB.level_sources, in_force: {stop: 36, source: 'BROKER_GTT'}}};
    const rows = ruleLevels(gtt).rows.filter(r => r.key === 'stop' || r.key === 'trail');
    expect(rows.map(r => [r.label, r.value])).toEqual([['Stop in force (GTT)', 36], ['MIA trail (not in force)', 38.15]]);
    const closed = ruleLevels({...STKB, status: 'CLOSED'});
    expect(closed.rows[0]).toMatchObject({label: 'Stop (MIA rule)', value: 33.9});
    expect(closed.stopText).toBe("MIA's rule stop ₹33.90");
  });
});
