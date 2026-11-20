// @vitest-environment node
// T-4277 (live review 20 Nov 2026, 04:00): the header said "Kite A ✓ B ✓ until 06:00" in green although both logins end at 06:00,
// three hours before the 09:15 open. A login that ends before the next session open is an amber warning in plain words.
// Fails on the old code: the chip stayed tone 'ok' with no warning. SIMULATED bodies, a fixed clock, no pixels.
import {describe, expect, it} from 'vitest';
import {servedData, servedReadiness} from './support/served-readiness.js';
import {shellHealth} from '../lib/shell-health';
import {kiteEndsBeforeOpen} from '../lib/kite-state';
import {kiteChip} from '../components/shell/market-panel.js';
import {KiteDetails} from '../components/shell/StatusChips.jsx';
import {renderToStaticMarkup} from 'react-dom/server';

const at = (iso) => Date.parse(`${iso}+05:30`);
const BOTH_IN = {multiple: true, accounts: [
  {account: 'primary', label: 'Account A', role: 'tracked', connected: true, tokenExpired: false, tokenUnverified: false},
  {account: 'second', label: 'Account B (main)', role: 'book', connected: true, tokenExpired: false, tokenUnverified: false}]};
const health = () => shellHealth({schema: 'mm.operations_board.v1', computed_at: new Date().toISOString(),
  header: {readiness: servedReadiness(), data: servedData({market_open: false, capture: 'OK'})}});
const TIMES = {open: 9 * 60 + 15};
const OVERNIGHT = {id: 'CLOSED', overnight: true, date: '2026-11-20', times: TIMES};
const EARLY = {id: 'EARLY', date: '2026-11-20', times: TIMES};
const AFTER_CLOSE = {id: 'CLOSED', afterClose: true, date: '2026-11-20', next: '2026-11-23', times: TIMES};

describe('T-4277 a Kite login that ends before the next open is a warning', () => {
  it('04:00, open at 09:15: the login ends at 06:00 first', () => {
    expect(kiteEndsBeforeOpen(at('2026-11-20T04:00:00'), OVERNIGHT)).toBe(true);
    const k = kiteChip({operations: health()}, at('2026-11-20T04:00:00'), OVERNIGHT, BOTH_IN);
    expect(k.text).toBe('Kite A ✓ B ✓ until 06:00');
    expect(k.tone).toBe('act');
    expect(k.warn).toBe('Kite logins end at 06:00: live prices and positions stop until you log in again');
    const pop = renderToStaticMarkup(<KiteDetails kite={k} />);
    expect(pop).toContain('Kite logins end at 06:00: live prices and positions stop until you log in again');
  });

  it('one account says the same, in amber', () => {
    const k = kiteChip({operations: health()}, at('2026-11-20T04:00:00'), OVERNIGHT, null);
    expect(k.tone).toBe('act');
    expect(k.warn).toMatch(/^Kite logins end at 06:00/);
  });

  it('after the close the next open is after tomorrow 06:00: warning too', () => {
    expect(kiteEndsBeforeOpen(at('2026-11-20T16:00:00'), AFTER_CLOSE)).toBe(true);
  });

  it('a login that still runs at the open (07:30 for today\'s open) is no warning and stays green', () => {
    expect(kiteEndsBeforeOpen(at('2026-11-20T07:30:00'), EARLY)).toBe(false);
    const k = kiteChip({operations: health()}, at('2026-11-20T07:30:00'), EARLY, BOTH_IN);
    expect(k.tone).toBe('ok');
    expect(k.warn).toBeUndefined();
  });

  it('an unknown phase claims nothing', () => {
    expect(kiteEndsBeforeOpen(at('2026-11-20T04:00:00'), null)).toBe(false);
    expect(kiteEndsBeforeOpen(at('2026-11-20T04:00:00'), {id: 'UNVERIFIED'})).toBe(false);
  });
});
