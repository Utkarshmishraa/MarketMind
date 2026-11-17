// Owner 16 Nov 2026 (cards that became very long now that bodies grow): Research › Test "Named setups", Research
// "Idea types", Trades › Open "Portfolio risk" and the Trades › Strategies legs show their first rows on the face and
// the rest under the card's "more" (the shared GridCard `full`) or one "Show all N", so no card runs past about a screen
// and a half at 1366; nothing that needs action is hidden (the live setups come first). Fails on the old code: every
// row was on the face. SIMULATED rows.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/components/ui', async (orig) => ({...(await orig()), useDrawer: () => ({open: () => {}})}));

import {NAMED_FACE, namedCard} from '../components/backtesting/NamedSetups.jsx';
import {FAMILIES_FACE, familiesCard} from '../components/backtesting/FamiliesTab.jsx';
import {PortfolioRiskBody} from '../components/trades/PortfolioRisk.jsx';

const count = (html, id) => (html.match(new RegExp(`data-testid="${id}"`, 'g')) || []).length;

describe('long cards fold to their first rows', () => {
  it('Named setups: live setups first, the first rows on the face, the rest under more', () => {
    const cards = Array.from({length: 12}, (_, i) => ({id: `s${i}`, name: `Setup ${i}`, live: i === 11, status: 'Saved'}));
    const c = namedCard({data: {cards, refreshed: '2026-11-16'}, error: ''});
    const face = renderToStaticMarkup(<>{c.body}</>);
    expect(count(face, 'named-row')).toBe(NAMED_FACE);
    expect(face).toContain('data-setup="s11"');   // the live one is never folded away
    expect(count(renderToStaticMarkup(<>{c.full}</>), 'named-row')).toBe(12 - NAMED_FACE);
  });
  it('Idea types: the first rows on the face, the rest under more', () => {
    const rows = Array.from({length: 25}, (_, i) => ({key: `f${i}`, name: `Family ${i}`, grade: 'NO EDGE', badge: {word: 'No edge', tone: 'act'}, missing: [],
      trades: '10', win: '20%', result: '−₹5', tone: 'loss', lastRun: 'Mon 16 Nov'}));
    const c = familiesCard({isPending: false, isError: false, data: {families: {state: 'OK'}}}, rows);
    // T-3800: one table a page at a time (the shared table's Show more), not a second table under "more"
    expect(c.full).toBeUndefined();
    expect(FAMILIES_FACE).toBeLessThan(rows.length);
    const html = renderToStaticMarkup(<>{c.body}</>);
    expect(html).toContain(`Showing ${FAMILIES_FACE} of 25`);
    expect((html.match(/data-testid="family-row"/g) || []).length).toBe(FAMILIES_FACE);
  });
  it('Portfolio risk: the first underlyings, the rest under Show all N', () => {
    const unders = Array.from({length: 9}, (_, i) => ({underlying: `U${i}`, delta_rupees_1pct: 100, theta_session: -5, vega: 2}));
    const html = renderToStaticMarkup(<PortfolioRiskBody data={{lines: [], greeks: {by_underlying: unders}, margin: {}, moves: [], drivers: [], label: 'SIMULATED'}} />);
    expect(html).toContain('data-testid="portfolio-risk-show-all"');
    expect(html).toContain('Show all 9 underlyings');
  });
});
