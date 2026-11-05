// T-2816 (live 2 Nov 13:33, MAZDOCK 1760 CE: the Desk AI explanation said "last price 40.95" while the card showed 49.8,
// and matches_card_state passed): the server checks a premium against the card at answer time (T-2671), but the Desk kept
// showing the answer while the card's premium moved on. The web reader now keeps the answer's quote_basis and withholds an
// answer that STATES a premium the card no longer shows (then asks again). Fails on the old code (quote_basis dropped,
// no premiumMoved). SIMULATED rows and answers.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const AI = require('../lib/desk-logic/desk-ai.js');

const answer = (text, prices) => ({available: true, text, provider: 'local AI', quote_basis: {quote: 'live', prices}});
const row = q => ({ideaId: 'i1', src: {payload: {idea_id: 'i1'}, liquidity: q}});

function core() {
  const calls = [];
  const c = AI.createCore({fetchJson: async url => { calls.push(url); return answer('The option last price 40.95 is live.', {ltp: 40.95, bid: 40.9}); },
    now: () => 1_000_000, isCritical: () => false, setTimer: () => 0, onChange: () => {}});
  return {c, calls};
}

describe('T-2816 the AI explanation never contradicts the card\'s premium', () => {
  it('the reader keeps the prices the answer was written from', async () => {
    const {c} = core();
    c.request({key: 'idea:live:i1', idea_id: 'i1', mode: 'live'});
    await new Promise(r => setTimeout(r, 0));
    expect(c.result('idea:live:i1')).toMatchObject({status: 'ok', quoteBasis: {quote: 'live', prices: {ltp: 40.95, bid: 40.9}}});
  });
  it('a stated premium the card no longer shows is flagged; an unchanged or unstated one is not', async () => {
    const {c} = core();
    c.request({key: 'idea:live:i1', idea_id: 'i1', mode: 'live'});
    await new Promise(r => setTimeout(r, 0));
    const res = c.result('idea:live:i1');
    expect(AI.premiumMoved(res, row({ltp: 49.8, bid: 49.7, ask: 49.9}))).toEqual({key: 'ltp', then: 40.95, now: 49.8});
    expect(AI.premiumMoved(res, row({ltp: 40.95, bid: 40.9}))).toBeNull();
    // the bid moved but the answer never stated it: nothing to withhold
    expect(AI.premiumMoved({...res, text: 'The option last price 40.95 is live.'}, row({ltp: 40.95, bid: 41.5}))).toBeNull();
    // no price on the card now (no quote): no comparison, the server's own check stands
    expect(AI.premiumMoved(res, row(null))).toBeNull();
    expect(AI.premiumMoved({status: 'ok', text: 'no figures'}, row({ltp: 49.8}))).toBeNull();
  });
  it('the card\'s prices are its own quote: the gate quote, else the display quote', () => {
    expect(AI.cardPrices(row({ltp: 49.8, ask: 50}))).toEqual({ltp: 49.8, ask: 50});
    expect(AI.cardPrices({src: {quote_display: {state: 'LIVE', ltp: 12.5}}})).toEqual({ltp: 12.5});
    expect(AI.cardPrices({})).toEqual({});
  });
});
