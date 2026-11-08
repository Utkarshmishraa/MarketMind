// T-3080 (chart fix 6 Nov): a closed BANKNIFTY idea still drew its stop at 57,592.35 on the chart, because ideaLevelsFor had
// no status filter. Only a live idea draws its levels; an ended idea's lines go, unless the screen was opened on that idea,
// where they say it has ended. And the word "invalidation" is gone from Trades and the Desk: one plain name, one copy.
// Fails on the old code: every status drew, and the old words below. SIMULATED ideas, no clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {ideaIsLive, ideaLevelsFor} from '@/lib/chart-history';
import {paneLevels} from '../components/chart/pairing';
import {findIdea, quickLevels} from '../components/chart/quick-view-model';
import {quickContract} from '../components/chart/quick-contract';
import { tradeLines } from '../components/chart/trade-marks';
import {priceLadder} from '../components/personal/plain';
import {ruleLevels} from '../components/personal/model';
import {plainCode, plainText, ruleStopOn} from '../lib/ui-core/plain-words.js';

const {entryAlertsView} = createRequire(import.meta.url)('../lib/desk-logic/entry-alert-view.js');

const option = (status, over = {}) => ({idea_id: `SIM-${status}`, symbol: 'BANKNIFTY', kind: 'OPTION', status, entry: 120, stop: 90, targets: [150], underlying_invalidation: 57592.35,
  underlying_price: 57700, contract: {tradingsymbol: 'BANKNIFTY26NOV57700CE', strike_display: '57700', option_type: 'CE', display_name: 'SIMULATED BANKNIFTY 57700 CE'}, ...over});
const stock = (status, over = {}) => ({idea_id: `STK-${status}`, symbol: 'SIMCO', kind: 'STOCK', status, side: 'BUY', entry: 100, stop: 95, targets: [110], ...over});

describe('T-3080 only a live idea draws its levels', () => {
  it.each(['CLOSED', 'CANCELLED', 'EXPIRED', 'STOPPED', 'WITHDRAWN', 'UNDERLYING_INVALIDATION', 'NOT_LISTED', '', undefined])('status %s draws nothing, on the spot chart, its contract and a stock', status => {
    expect(ideaLevelsFor('BANKNIFTY', [option(status)])).toEqual([]);
    expect(ideaLevelsFor('BANKNIFTY26NOV57700CE', [option(status)])).toEqual([]);
    expect(ideaLevelsFor('SIMCO', [stock(status)])).toEqual([]);
  });
  it.each(['WATCH', 'WATCH_ONLY', 'PENDING', 'APPROACHING', 'ACTIVE', 'active'])('status %s still draws', status => {
    expect(ideaIsLive({status})).toBe(true);
    expect(ideaLevelsFor('BANKNIFTY', [option(status)]).map(l => l.price)).toEqual([57592.35, 57700]);
    expect(ideaLevelsFor('SIMCO', [stock(status)]).map(l => l.price)).toEqual([100, 95, 110]);
  });
  it('a closed idea beside a live one: only the live one is drawn, with no ended word', () => {
    const lines = ideaLevelsFor('BANKNIFTY', [option('CLOSED'), option('ACTIVE', {underlying_invalidation: 57000, underlying_price: 57100})]);
    expect(lines.map(l => l.price)).toEqual([57000, 57100]);
    expect(lines.some(l => /ended/.test(`${l.title} ${l.source}`))).toBe(false);
  });
  it('the pane rule used by every chart drops it too, and keeps your own trade lines', () => {
    const leg = {tradingsymbol: 'BANKNIFTY26NOV57700CE', underlying: 'BANKNIFTY', levels: {underlying_invalidation: 57000}};
    const {lines} = paneLevels({role: 'underlying', symbol: 'BANKNIFTY', trade: leg, ideas: [option('CLOSED')]});
    expect(lines.map(l => l.title)).toEqual(['Rule stop on BANKNIFTY 57,000.00']);
  });
});

describe('T-3080 the screen opened on the ended idea', () => {
  it('its own lines stay and each says it has ended; another ended idea stays off', () => {
    const lines = ideaLevelsFor('BANKNIFTY', [option('CLOSED'), option('EXPIRED', {underlying_invalidation: 1})], {recordId: 'SIM-CLOSED'});
    expect(lines.map(l => l.title)).toEqual(['Idea stop 57,592.35 · 57700 CE · ended', 'Idea trigger 57,700 · 57700 CE · ended']);
    expect(lines[0].source).toMatch(/this idea has ended/);
    expect(ideaLevelsFor('SIMCO', [stock('CLOSED')], {recordId: 'STK-CLOSED'}).map(l => l.title)).toEqual(['BUY ENTRY 100 · ended', 'STOP 95 · ended', 'T1 110 · ended']);
  });
  it('a live idea named as the record is not called ended', () => {
    expect(ideaLevelsFor('SIMCO', [stock('ACTIVE')], {recordId: 'STK-ACTIVE'}).map(l => l.title)).toEqual(['BUY ENTRY 100', 'STOP 95', 'T1 110']);
  });
  it('the quick view: only when opened on that idea; else no lines and it says why', () => {
    const idea = option('CLOSED');
    expect(quickLevels({position: null, idea, symbol: 'BANKNIFTY26NOV57700CE'})).toEqual({lines: [], notes: ['No levels: the idea on this contract has ended.']});
    const own = quickLevels({position: null, idea, symbol: 'BANKNIFTY26NOV57700CE', recordId: idea.idea_id});
    expect(own.lines.map(l => l.title)).toEqual(['IDEA ENTRY 120 · ended', 'IDEA STOP 90 · ended', 'IDEA T1 150 · ended']);
    expect(own.notes).toEqual([]);
  });
  it('findIdea reads the same rule: no status is no live idea, an explicit id still finds an ended one', () => {
    const c = quickContract({symbol: 'BANKNIFTY26NOV57700CE'});
    expect(findIdea([option(undefined)], c, null, null)).toBeNull();
    expect(findIdea([option('ACTIVE')], c, null, null)?.status).toBe('ACTIVE');
    expect(findIdea([option('CLOSED')], quickContract({symbol: 'BANKNIFTY26NOV57700CE', ideaId: 'SIM-CLOSED'}), null, null)?.status).toBe('CLOSED');
  });
});

describe('T-3080 one plain name, no "invalidation" on Trades or the Desk', () => {
  const inv = /invalidation/i;
  const leg = {tradingsymbol: 'BANKNIFTY26NOV57700CE', underlying: 'BANKNIFTY', kind: 'OPTION', status: 'OPEN', side: 'BUY', quantity: 15, avg_price: 200, anchor_entry: 200, entry_price: 200, ltp: 210,
    levels: {status: 'AVAILABLE', stop: 180, targets: [230, 250, 270], underlying_invalidation: 56900}};
  it('the chart line and the Trades ladder use the same name, one copy', () => {
    expect(ruleStopOn('banknifty')).toBe('Rule stop on BANKNIFTY');
    expect(ruleStopOn(null)).toBe('Rule stop on the underlying');
    expect(tradeLines(leg, [], {basis: 'underlying'}).lines[0].title).toBe(`${ruleStopOn('BANKNIFTY')} 56,900.00`);
    const rung = priceLadder(leg, {open: true}).find(r => r.key === 'invalid');
    expect(rung).toMatchObject({label: ruleStopOn('BANKNIFTY'), value: '56,900.00'});
    expect(`${rung.label} ${rung.note}`).not.toMatch(inv);
  });
  it('a ladder with no such level says so in the same words', () => {
    const rung = priceLadder({...leg, levels: {...leg.levels, underlying_invalidation: null}}, {open: true}).find(r => r.key === 'invalid');
    expect(rung.note).toBe('the rule set no stop on the underlying');
  });
  it('the trade file reads the level from the server field under its own name', () => {
    expect(ruleLevels(leg).invalidation).toBe(56900);
  });
  it('the entry alert line says Idea stop', () => {
    const view = entryAlertsView({items: [{decision: 'ALERT_CE', risk: {status: 'ALLOWED'}, decision_id: 'SIM', created_at: '2026-11-06T04:30:00Z', trade_setup: {provider_symbol: 'SIM', underlying: 'NIFTY', option_type: 'CE',
      strike: 25000, expiry: '2026-11-17', entry_trigger_level: 25010, underlying_invalidation: 24900}}]});
    expect(view.rows[0].line).toContain('Idea stop: 24900');
    expect(view.rows[0].line).not.toMatch(inv);
  });
  it('the server words on screen become plain: the sizing sentence, the code and the field', () => {
    expect(plainText('the larger of the premium-stop loss and the modelled invalidation loss (IV held at entry)')).not.toMatch(inv);
    expect(plainCode('UNDERLYING_INVALIDATION')).toBe('stop on the underlying hit');
    expect(plainCode('underlying_invalidation')).toBe('stop on the underlying');
  });
});
