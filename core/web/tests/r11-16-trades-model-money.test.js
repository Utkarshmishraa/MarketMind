// R11-16 (T-2711): the Trades model builds no rupee by hand; every amount goes through lib/ui-core/money.js, so a
// negative day total reads "−₹1,372" (true minus before the sign), never "₹-1,372".
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {kiteReconcile} from '../components/personal/model.js';

describe('R11-16 one money format in the Trades model', () => {
  it('components/personal/model.js has no hand-built rupee', () => {
    const src = fs.readFileSync(fileURLToPath(new URL('../components/personal/model.js', import.meta.url)), 'utf8');
    expect(src).not.toMatch(/₹\$\{/);
  });
  it('a losing day in the reconcile line uses the shared sign rule', () => {
    const kite = {net: [{tradingsymbol: 'NIFTY26O1922650CE', quantity: 0, average_price: 0, buy_quantity: 65, sell_quantity: 65, last_price: 100, pnl: -1372, overnight_quantity: 0}]};
    const mine = {day: {day_net: {closed_gross: -1372}}, items: []};
    // a fixed in-session clock (10:30 IST): before 09:00 the reconcile says "from the open" instead of comparing
    const r = kiteReconcile(kite, mine, {now: Date.parse('2026-10-19T05:00:00Z')});
    expect(r.text).toBe('Reconcile: Kite −₹1,372 · MarketMind −₹1,372 · match');
  });
});
