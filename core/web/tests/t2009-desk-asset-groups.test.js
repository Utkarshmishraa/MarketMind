// T-2009 (owner 26 Oct: "option buying and selling option should come under option and we have another section for stock
// equity"): the Desk list is two top-level sections, Options then Stocks (equity), each holding the same lanes in the same
// order with its own counts; every lane lists its cards newest trigger time first (T-2111: Take with care is gone); the row's plain-answer dots and money lines use tones the Desk's CSS draws. Fails on the old code: lanes
// carried per-lane `groups` (no assetSections), Ready to take sorted oldest first in distance bands, Take with care sat
// second and never folded, and the plain tones were good / care / bad, which no Desk rule colours (every dot grey).
// Every payload is SIMULATED, except LIVE_STOCK_CARD: a card of the live /monitor read of 26 Oct (anonymised).
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');
const M = require('../lib/desk-logic/desk-model.js');
const CSS = fs.readFileSync(path.resolve(__dirname, '../components/desk/Desk.module.css'), 'utf8');
const SHARED_UI_CSS = fs.readFileSync(path.resolve(__dirname, '../lib/ui-core/ui.css'), 'utf8');

export const NOW = Date.parse('2026-10-26T11:41:58+05:30');
const at = hm => new Date(Date.parse(`2026-10-26T${hm}:00+05:30`)).toISOString();
// T-2111: the cards of Ready to take carry the server's TAKE verdict
const optionCard = (id, sym, hm, optionType = 'CE') => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(hm), desk_action: 'TAKE',
  payload: {idea_id: id, event_type: 'ACTIVATED', symbol: sym, side: optionType === 'PE' ? 'SELL' : 'BUY', price: 100,
    contract: {tradingsymbol: `${sym}26O2725300${optionType}`, exchange: 'NFO', display_name: `${sym} OCT 25300 ${optionType} (SIMULATED)`, underlying: sym, option_type: optionType}}});
const stockCard = (id, sym, hm) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', event_at: at(hm), desk_action: 'TAKE',
  payload: {idea_id: id, event_type: 'ACTIVATED', symbol: sym, side: 'BUY', kind: 'EQUITY', price: 1400}});
// one mixed source: My trades = 1 option + 1 stock position; Ready to take = a CE card (11:35), a bearish PE card (11:40),
// a stock card (11:38) and an approved stock idea waiting for your buy (triggered 11:30)
export const MIXED = {
  monitor: {view: 'desk', as_of: at('11:41'), config: {}, alerts: [],
    active: [
      {key: 'P1', position_id: 'P1', tradingsymbol: 'NIFTY26O2725200CE', name: 'NIFTY OCT 25200 CE (SIMULATED)', exchange: 'NFO', side: 'BUY',
        option_type: 'CE', quantity: 75, avg_price: 118.6, ltp: 121.4, opened_at: at('11:12')},
      {key: 'P2', position_id: 'P2', tradingsymbol: 'TCS', name: 'TCS (SIMULATED)', exchange: 'NSE', side: 'BUY', quantity: 10, avg_price: 3400, ltp: 3410, opened_at: at('11:20')},
    ],
    waiting: [{key: 'W1', idea_id: 'I-W1', tradingsymbol: 'INFY', approved_at: at('11:31'), lapse_at: at('15:15')}],
    queue: {items: [stockCard('I-S1', 'RELIANCE', '11:38'), optionCard('I-O1', 'NIFTY', '11:35'), optionCard('I-O2', 'BANKNIFTY', '11:40', 'PE')],
      blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}},
  ideas: [{idea_id: 'I-W1', symbol: 'INFY', kind: 'EQUITY', status: 'ACTIVE', side: 'BUY', entry: 1500, opened_session: '2026-10-26', entry_at: at('11:30')}],
  history: [],
  session: null,
};
// the live read of 26 Oct 15:00 (http://127.0.0.1:4000/api/ideas/monitor?mode=live&view=desk):
// a stock card whose compact plain answers are GREY, RED, GREY, AMBER (no GREEN answer came that day); symbol anonymised
const LIVE_STOCK_CARD = {event_id: '2fa83bf6b88dc68c', status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', event_at: '2026-10-26T09:45:00+05:30',
  payload: {idea_id: 'a9d6a1952c7f1cd8', event_type: 'NEW_IDEA', symbol: 'STOCKX', side: 'BUY', price: 7256.0, contract: null},
  plain: {q: [['GREY', 'Unknown: past results not read for this card'], ['RED', 'No: risk Rs 520 to make Rs 260 (first target)'],
    ['GREY', 'Unknown: checked only for options'], ['AMBER', 'Late: this alert came 2 min after the move']],
  next: 'Nothing to do yet. This becomes a trade only if the share price rises above Rs 7,256.', rs: [-520, 260, null, null], ch: null}};

const lane = (desk, id) => desk.lanes.find(l => l.id === id);
const sectionLane = (sec, id) => sec.lanes.find(l => l.id === id);

describe('T-2009 the Desk list in two sections, Options then Stocks (equity)', () => {
  it('reads a row\'s section from its segment; CE and PE, buy or sell side, are all Options', () => {
    expect(R.assetOf({segment: 'FNO'})).toBe('option');
    expect(R.assetOf({segment: 'STOCK'})).toBe('stock');
    expect(R.assetOf({segment: 'equity'})).toBe('stock');
    // T-2951: index options are their own first section (the server's asset_lane), stock options next
    expect(R.ASSET_SECTIONS.map(s => [s.id, s.title, s.label])).toEqual([['index', 'Index options', 'Index option'], ['option', 'Stock options', 'Option'], ['stock', 'Stocks (equity)', 'Stock']]);
    const desk = R.buildDesk(MIXED, {now: NOW});
    const pe = desk.lanes.flatMap(l => l.rows).find(r => r.ideaId === 'I-O2');
    expect(R.assetOf(pe)).toBe('option');
  });

  it('both sections hold every lane in the same order with their own counts, and no lane keeps per-lane groups', () => {
    const desk = R.buildDesk(MIXED, {now: NOW});
    const [idx, opt, stk] = R.assetSections(desk.lanes);
    expect([idx.id, opt.id, stk.id]).toEqual(['index', 'option', 'stock']);
    expect(idx.total).toBe(0);   // no fixture row carries asset_lane INDEX_OPTION (T-2951 has its own test)
    expect(opt.lanes.map(l => l.id)).toEqual(desk.lanes.map(l => l.id));
    expect(stk.lanes.map(l => l.id)).toEqual(desk.lanes.map(l => l.id));
    for (const l of desk.lanes) {
      expect(l.groups).toBeUndefined();
      expect(sectionLane(opt, l.id).total + sectionLane(stk, l.id).total).toBe(l.total);
      expect(sectionLane(opt, l.id).rows.every(r => R.assetOf(r) === 'option')).toBe(true);
      expect(sectionLane(stk, l.id).rows.every(r => R.assetOf(r) === 'stock')).toBe(true);
    }
    // T-2507 B2: My trades (the Charts rail's) holds open trades only; the approved stock idea waiting for your buy is
    // Not takeable now (no server TAKE verdict)
    expect([sectionLane(opt, 'active').total, sectionLane(stk, 'active').total]).toEqual([1, 1]);
    expect(sectionLane(stk, 'watch').rows.map(r => r.ideaId)).toContain('I-W1');
    expect(sectionLane(opt, 'decide').rows.map(r => r.ideaId)).toEqual(['I-O2', 'I-O1']);
    expect(sectionLane(stk, 'decide').rows.map(r => r.ideaId)).toEqual(['I-S1']);
    expect([opt.total, stk.total]).toEqual([3, 3]);
    // an empty lane says so in one line: the section's own line when the lane has rows elsewhere, else the lane's line
    expect(sectionLane(opt, 'watch').empty).toBe('No stock option rows here.');   // B2: the waiting stock idea is in this lane
    const onlyOption = R.assetSections([{...lane(desk, 'decide'), rows: lane(desk, 'decide').rows.filter(r => R.assetOf(r) === 'option')}]);
    expect(onlyOption[2].lanes[0].empty).toBe('No stock rows here.');
  });

  it('an approved stock idea waiting for your buy is a Stock row on NSE', () => {
    const row = R.buildDesk(MIXED, {now: NOW}).lanes.flatMap(l => l.rows).find(r => r.ideaId === 'I-W1');
    expect([row.segment, row.exchange]).toEqual(['STOCK', 'NSE']);
  });

  it('j / k and the default selection follow the screen: every Options lane, then every Stocks lane', () => {
    const desk = R.buildDesk(MIXED, {now: NOW});
    const keys = M.viewRows(desk, M.laneOrder()).map(r => r.key);
    const firstStock = keys.findIndex(k => R.assetOf(desk.lanes.flatMap(l => l.rows).find(r => r.key === k)) === 'stock');
    expect(keys.slice(firstStock).every(k => R.assetOf(desk.lanes.flatMap(l => l.rows).find(r => r.key === k)) === 'stock')).toBe(true);
    const lastOption = keys[firstStock - 1];
    expect(M.neighbour(desk, lastOption, 1, M.laneOrder())).toBe(keys[firstStock]);
    expect(M.defaultSelection({...desk, criticalRows: []})).toBe('pos:P1');
  });
});

describe('T-2009 every lane lists its cards newest trigger time first', () => {
  it('Ready to take: the newest trigger on top; a card with no trigger time after the timed ones', () => {
    const decide = lane(R.buildDesk(MIXED, {now: NOW}), 'decide');
    expect(decide.rows.filter(r => R.assetOf(r) === 'option').map(r => r.ideaId)).toEqual(['I-O2', 'I-O1']);   // 11:40, 11:35
    const rows = [{key: 'a', triggerAt: null, sortAt: 9}, {key: 'b', triggerAt: 5, sortAt: 1}, {key: 'c', triggerAt: 7, sortAt: 0}, {key: 'd', triggerAt: null, sortAt: 3}];
    expect(R.orderLane('watch', rows).map(r => r.key)).toEqual(['c', 'b', 'a', 'd']);
  });

  it('a price refresh never moves a card: the order reads no live price or distance', () => {
    const before = R.buildDesk(MIXED, {now: NOW});
    const moved = JSON.parse(JSON.stringify(MIXED));
    moved.monitor.queue.items.forEach((it, i) => { it.payload.price = 50 + i * 300; it.ltp = 10 + i; });
    const after = R.buildDesk(moved, {now: NOW + 15_000});
    for (const l of before.lanes) expect(lane(after, l.id).rows.map(r => r.key)).toEqual(l.rows.map(r => r.key));
  });

  it('a newer alert lands on top and the cards below keep their order', () => {
    const next = JSON.parse(JSON.stringify(MIXED));
    next.monitor.queue.items.push(optionCard('I-O3', 'FINNIFTY', '11:41'));
    const opts = lane(R.buildDesk(next, {now: NOW}), 'decide').rows.filter(r => R.assetOf(r) === 'option').map(r => r.ideaId);
    expect(opts).toEqual(['I-O3', 'I-O2', 'I-O1']);
  });
});

describe('T-2111 Done today (was Finished) is the one folded footer lane; Take with care is gone', () => {
  it('is last in the lanes, folds by default, and no phase order names care or entry', () => {
    expect(R.LANES.at(-1).id).toBe('done');
    expect(R.LANES.at(-1).footer).toBe(true);
    expect(M.FOLDED_BY_DEFAULT).toEqual(['watch', 'done']);   // owner 5 Nov: the paper line starts folded
    expect(M.FOOTER_SHORT).toEqual({done: 'Done today', watch: 'Being tested on paper'});
    const order = require('../../config/ui/order.json').desk;
    for (const phase of Object.keys(order)) expect(order[phase]).not.toEqual(expect.arrayContaining(['care']));
    for (const phase of Object.keys(order)) expect(order[phase]).not.toEqual(expect.arrayContaining(['entry']));
  });
});

describe('T-2009 the plain-answer dots draw green, orange and red', () => {
  const ruled = (cls, tone) => new RegExp(`\\.${cls}\\[data-tone="${tone}"\\][^{]*\\{[^}]*background`).test(CSS)
    || new RegExp(`\\.${cls}\\[data-tone="${tone}"\\][^{]*\\{[^}]*color`).test(CSS);
  it('a live card\'s RED and AMBER answers use tones the Desk CSS colours (old code: "bad" / "care", grey)', () => {
    const live = {...MIXED, monitor: {...MIXED.monitor, queue: {...MIXED.monitor.queue, items: [LIVE_STOCK_CARD]}}, ideas: []};
    const row = R.buildDesk(live, {now: NOW}).lanes.flatMap(l => l.rows).find(r => r.key === `q:${LIVE_STOCK_CARD.event_id}`);
    const v = M.rowView(row, null, false);
    expect(v.dots.map(d => d.tone)).toEqual(['unk', 'crit', 'unk', 'act']);
    for (const d of v.dots.filter(x => x.tone !== 'unk')) expect(ruled('dot', d.tone), `.dot[data-tone="${d.tone}"]`).toBe(true);
    expect(ruled('dot', M.PLAIN_TONE.GREEN)).toBe(true);
    // T-2507: the Money card's rupee lines are gone (the Trade levels card and the Size card hold the money)
    expect(M.plainOf(LIVE_STOCK_CARD, null).rupeeLines).toBeUndefined();
  });
});

describe('T-1951 every Desk control is at least 44 px on a touch screen', () => {
  it('the shared rule supplies the floor while Desk keeps only ui-btn centring', () => {
    expect(SHARED_UI_CSS).toMatch(/@media \(pointer: coarse\)[\s\S]*:where\([\s\S]*a\[href\][\s\S]*min-height: var\(--tap-min\) !important; min-width: var\(--tap-min\) !important;/);
    expect(CSS).toContain('.root a:global(.ui-btn) { display: inline-flex; align-items: center; justify-content: center; }');
    expect(CSS).not.toMatch(/@media \(pointer: coarse\)[\s\S]*min-height:\s*44px/);
  });
});
