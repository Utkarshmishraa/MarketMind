// T-2050 (live 29 Oct 03:20, 776ac4f2): RELIANCE NOV 1200 CE (anonymised STKB: bought 1,000 at 32.15, MIA's rule stop
// trailed to 38.15 and in force). Trades said "If the price falls to MIA rule stop ₹38.15, the loss is not known" while
// its ladder showed +6,000 at that stop: the sentence read only risk_at_stop (charges included), unknown while the entry
// charges were. The result at the stop in force is directional (a stop past the entry keeps a gain) and, with the
// charges unknown, the Tracker's gross figure (risk_now.gross_at_stop) is said as "before charges". Fails on the old
// sentence ("the loss is not known", and "measures no loss" for a locked gain). SIMULATED shapes, no clock involved.
// T-2228: the price here is above the stop (a price already past it is t2228-trades-wording.test.js).
import {describe, expect, it} from 'vitest';
import {riskSentence} from '../components/personal/plain.js';

const STKB = {status: 'OPEN', side: 'BUY', quantity: 1000, avg_price: 32.15, ltp: 40.1, lot_size: 500, kind: 'OPTION',
  level_sources: {in_force: {stop: 38.15, source: 'MIA_RULE'}}, risk_now: {stop: 38.15, stop_source: 'MIA_RULE', risk_at_stop: null}};

describe('T-2050 the result at the stop in force', () => {
  it('live shape: +6,000 before charges kept, never "the loss is not known"', () => {
    const reason = 'entry charges unknown on STKB NOV 1200 CE (fills or costs.yaml unavailable)';
    const live = {...STKB, risk_now: {...STKB.risk_now, gross_at_stop: 6000, reason}};
    expect(riskSentence(live)).toEqual({text: `If the price falls to MIA rule stop ₹38.15, you keep about ₹6,000.00 before charges (charges not known: ${reason}).`, unknown: false});
  });
  it('directional for a short, and a known net gain is kept including charges', () => {
    const short = {...STKB, side: 'SELL', ltp: 35, risk_now: {stop: 40, stop_source: 'BROKER_GTT', risk_at_stop: null, gross_at_stop: -7850, reason: null}};
    expect(riskSentence(short).text).toBe('If the price rises to your broker GTT stop ₹40.00, you lose about ₹7,850.00 before charges (charges not known).');
    const locked = {...STKB, risk_now: {...STKB.risk_now, risk_at_stop: -5850.5, gross_at_stop: 6000}};
    expect(riskSentence(locked).text).toBe('If the price falls to MIA rule stop ₹38.15, you keep about ₹5,850.50 including charges.');
  });
  it('nothing known: unknown with the reason', () => {
    const none = {...STKB, risk_now: {...STKB.risk_now, gross_at_stop: null, reason: 'entry, quantity or side unknown'}};
    expect(riskSentence(none)).toEqual({text: 'If the price falls to MIA rule stop ₹38.15, the loss is not known (entry, quantity or side unknown).', unknown: true});
  });
});
