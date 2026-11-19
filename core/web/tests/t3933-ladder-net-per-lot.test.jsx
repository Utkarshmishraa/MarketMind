// T-3933 (17 Nov 2026 click audit, Trades > Open > Targets and stop): the ladder's "Net / lot" cell was filled for
// Target 1-3 and empty for Target 4..12. Root cause: the trades service built a profit step for the first three targets
// only (fixed there: every target the ladder lists has its step); the card drew the column as soon as ANY rung had a
// net. Now the column is drawn only when every target on the ladder has its net per lot, never half filled. Fixed
// SIMULATED row shaped like the service's open row, fixed clock; behaviour, not layout. Fails on the old code: the
// column is drawn with empty cells.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TargetsCard} = await import('../components/trades/OpenFacts.jsx');

const NOW = Date.parse('2026-11-17T11:20:00+05:30');
const TARGETS = [150, 170, 190, 214, 238, 262];
const step = (n, premium) => ({label: `T${n}`, kind: 'TARGET', premium, net_per_lot: (premium - 120) * 65 - 60, underlying_approx: null});
const row = steps => ({id: 'o1', name: 'NIFTY 17th w NOV 25200 CE', side: 'BUY', qty: 130, lots: 2, entry: 120, stop: 96,
  now: {price: 121.5, word: 'live'}, file: {lot_size: 65, targets: TARGETS.map((price, i) => ({n: i + 1, price, hit_at: null})),
    profit_steps: {steps, underlying_label: 'approx.'}}});
const cell = (html, n) => (new RegExp(`data-testid="ladder-t${n}-net"[^>]*>([^<]*)<`).exec(html) || [])[1];

describe('T-3933 the ladder\'s Net / lot column', () => {
  it('has a value on every target row when the service sends a step for every target', () => {
    const html = renderWithQuery(<TargetsCard row={row(TARGETS.map((p, i) => step(i + 1, p)))} now={NOW} />);
    expect(html).toContain('Net / lot');
    for (let n = 1; n <= TARGETS.length; n += 1) expect(cell(html, n)).toMatch(/₹/);      // old: empty from Target 4 on
  });
  it('is left out, never half filled, when a target has no step', () => {
    const html = renderWithQuery(<TargetsCard row={row(TARGETS.slice(0, 3).map((p, i) => step(i + 1, p)))} now={NOW} />);
    expect(html).not.toContain('Net / lot');                                              // old: the column with empty cells
    expect(html).not.toContain('data-testid="ladder-t4-net"');
    expect(html).toContain('data-testid="ladder-t4-lot"');                                // Position and Per lot stay
  });
});
