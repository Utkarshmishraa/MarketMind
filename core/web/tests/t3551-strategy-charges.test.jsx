// T-3551 (owner 14 Nov 2026: use Kite's calculations for strategy margin and costs): the strategy card's Charges line.
// Fixed SIMULATED workbench `math.charges` answers shaped like GET /api/trades/personal/strategy-workbench; static
// render, no pixels. Fails on the old code: the card had no charges line (no chargesWords, no strategy-charges fact).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('tab=strategies')}));
const {StrategyBody} = await import('../components/trades/strategies/StrategyCard.jsx');
const {chargesWords} = await import('../components/trades/strategies/strategy-words.js');

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();
const between = (html, testid) => text((new RegExp(`data-testid="${testid}"[^>]*>(.*?)</dd>`).exec(html) || [])[1] || '');

const strategy = charges => ({strategy_id: 's', source: 'PERSONAL', underlying: 'NIFTY', structure: 'LONG_CALL', legs: [],
  pnl: {total: null, reason: 'x'}, math: {state: 'ok', payoff: {state: 'unavailable', reason: 'x'}, curve: [],
    mark: {state: 'unavailable', reason: 'x'}, stress: {state: 'unavailable', reason: 'x'},
    margin: {state: 'not_read', reason: 'x'}, charges}});

describe('T-3551 the strategy charges line', () => {
  it("shows Kite's charges calculation as the cost, entry side", () => {
    const html = renderToStaticMarkup(<StrategyBody strategy={strategy({state: 'ok', total: 55.2, source: 'KITE'})} />);
    expect(between(html, 'strategy-charges')).toContain('₹55.20');
    expect(between(html, 'strategy-charges')).toContain("Kite's charges calculation");
  });

  it('labels the modelled fallback as modelled', () => {
    const words = chargesWords({state: 'ok', total: 54, source: 'MODELLED'});
    expect(words.value).toBe('₹54.00');
    expect(words.note).toMatch(/^modelled/);
  });

  it('never shows 0 for a cost it cannot state', () => {
    expect(chargesWords({state: 'ok', total: null, unpriced: ['GOLDM26DECFUT']})).toEqual(
      {value: 'Not stated', note: 'GOLDM26DECFUT could not be priced'});
    expect(chargesWords({state: 'not_read', reason: 'market-data answered 503'})).toEqual(
      {value: 'Not read', note: 'market-data answered 503'});
  });
});
