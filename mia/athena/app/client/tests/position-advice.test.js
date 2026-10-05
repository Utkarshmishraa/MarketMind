import { describe, expect, it } from 'vitest';
import { positionAdvice } from '../lib/personal-trades';

// The 5 Oct position: NIFTY 6th w OCT 22400 CE, 65 at 152.75; rule stop 106, targets 188/220/260; limit ₹1,500.
const base = { avg_price: 152.75, quantity: 65, ltp: 161.5,
  levels: { stop: 106, targets: [188, 220, 260] },
  risk: { rupees_to_stop: 3038.75, per_trade_limit: 1500, within_limit: false, reward_risk_t1: 0.75 } };
const at = (ltp, extra = {}) => ({ ...base, ltp, ...extra, levels: { ...base.levels, ...(extra.levels || {}) } });

describe('positionAdvice', () => {
  it('tightens to the stop that keeps the loss inside the per-trade limit', () => {
    const a = positionAdvice(base);
    expect(a.action).toBe('TIGHTEN');
    expect(a.stop).toBeCloseTo(152.75 - 1500 / 65, 6);
    expect(a.headline).toContain('129.67');
  });
  it('holds when the rule stop is within the limit', () => {
    expect(positionAdvice({ ...base, risk: { ...base.risk, within_limit: true } }).action).toBe('HOLD');
  });
  it('exits at the stop and at the trailing stop', () => {
    expect(positionAdvice(at(105)).action).toBe('EXIT');
    const trailed = positionAdvice(at(170, { levels: { trailing_stop: 175 } }));
    expect(trailed.action).toBe('EXIT');
    expect(trailed.headline).toContain('trailing stop');
  });
  it('exits when the open loss already exceeds the limit', () => {
    const a = positionAdvice(at(125));
    expect(a.action).toBe('EXIT');
    expect(a.headline).toContain('per-trade limit');
  });
  it('books part after T1 and all of it after the last target', () => {
    const t1 = positionAdvice(at(190));
    expect(t1.action).toBe('BOOK');
    expect(t1.stop).toBe(152.75);
    expect(positionAdvice(at(265)).action).toBe('EXIT');
  });
  it('reads a short position the other way round', () => {
    const short = { avg_price: 100, quantity: -50, ltp: 95, levels: { stop: 110, targets: [90] }, risk: {} };
    expect(positionAdvice(short).action).toBe('HOLD');
    expect(positionAdvice({ ...short, ltp: 111 }).action).toBe('EXIT');
    expect(positionAdvice({ ...short, ltp: 89 }).action).toBe('EXIT');
  });
  it('returns null without levels or LTP (never invents advice)', () => {
    expect(positionAdvice({ ...base, ltp: null })).toBeNull();
    expect(positionAdvice({ ...base, levels: null })).toBeNull();
  });
});
