// Owner 16 Nov 2026 (cards that became very long now that bodies grow): Research › Test "Named setups", Research
// "Idea types", Trades › Open "Portfolio risk" and the Trades › Strategies legs show their first rows on the face and
// the rest under the card's "more" (the shared GridCard `full`) or one "Show all N", so no card runs past about a screen
// and a half at 1366; nothing that needs action is hidden (the live setups come first). Fails on the old code: every
// row was on the face. SIMULATED rows.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/components/ui', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));
import {PortfolioRiskBody} from '../components/trades/PortfolioRisk.jsx';

const count = (html, id) => (html.match(new RegExp(`data-testid="${id}"`, 'g')) || []).length;

describe('long cards fold to their first rows', () => {
  it('Portfolio risk: the first underlyings, the rest under Show all N', () => {
    const unders = Array.from({length: 9}, (_, i) => ({underlying: `U${i}`, delta_rupees_1pct: 100, theta_session: -5, vega: 2}));
    const html = renderToStaticMarkup(<PortfolioRiskBody data={{lines: [], greeks: {by_underlying: unders}, margin: {}, moves: [], drivers: [], label: 'SIMULATED'}} />);
    expect(html).toContain('data-testid="portfolio-risk-show-all"');
    expect(html).toContain('Show all 9 underlyings');
  });
});
