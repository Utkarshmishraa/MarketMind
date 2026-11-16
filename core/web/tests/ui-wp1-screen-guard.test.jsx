// UI refinement X9 / X10 (review of 16 Nov 2026): internal codes on screen: ticket ids and source paths (Kite API list),
// snake_case codes (GTT), scenario codes (S1, B2), run ids, job names, family keys (orb60, st30), ISO dates. The rule:
// the visible text of every page model holds no SCREEN_GUARD hit (lib/plain-words.js, the one pattern list). A builder
// adds its page here (a fixture body through the page's own model or view); a tooltip may keep the raw code.
// Fails on the old code: the System › Settings scenarios showed "S1", "B2", runs showed "tuning-loop-2026...".
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';
import {screenGuardHits} from '../lib/plain-words.js';
import STRATEGIES from './fixtures/mvp028-strategy-status.json';
import KiteApiCard from '../components/system/KiteApiCard';

// SIMULATED Kite API list body: the codes the review found on screen (ticket ids, source paths) in served sentences
const KITE_API = {total: 2, counts: {used: 1, helpful: 1, future: 0, never: 0}, retrieved: '2026-11-12', groups: [
  {id: 'quotes', name: 'Market quotes', source: 'https://kite.trade/docs/connect/v3/market-quotes/', rows: [
    {id: 'ltp', method: 'GET', path: '/quote/ltp', status: 'used', status_word: 'Used', returns: 'Last price (T-3584)',
      note: 'T-3250: read every minute by core/broker/src/services/kite_quotes.py', where: ['core/market_data/src/gateway.py', 'core/broker/src/services/kite_quotes.py'],
      rate: '1/s', switch: null, always_on: true, always_on_line: 'Always on: the app needs it (T-3551)', test: true,
      doc: {does: 'Last traded price', inputs: 'instruments', fields: 'last_price', rate_limit: '1/s', use: 'core/market_data/src/gateway.py polls it', url: 'https://kite.trade/docs/connect/v3/market-quotes/', retrieved: '2026-11-12'}},
    {id: 'holdings', method: 'GET', path: '/portfolio/holdings', status: 'helpful', status_word: 'Helpful', returns: 'Your holdings',
      note: '', where: [], rate: 'other', switch: {name: 'kite.holdings', on: true, own: true, set_at: '2026-11-12T22:50:00', set_by: 'the owner'}, test: true}]},
]};

const F = vi.hoisted(() => ({view: null}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis = [], cards = [], top}) => <div>{top}{kpis.map(k => <i key={k.id}>{k.label} {k.value ?? ''} {k.change ?? ''}</i>)}
    {cards.map(c => <article key={c.id}><h2>{c.title}</h2>{c.body}</article>)}</div>,
}));

/** The visible text of rendered markup (tooltips and attributes left out: a title may keep the raw code). */
export const visibleText = html => String(html).replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

const PAGES = [
  ['System › Settings (lane and scenarios)', async () => {
    F.view = viewOf({strategies: STRATEGIES});
    const V = (await import('../components/system/SetupView.jsx')).default;
    return renderWithQuery(<V />);
  }],
  // K1: the area fold-outs open in the test, so every row's words are checked
  ['System › Kite and accounts (Kite API list)', async () => renderWithQuery(<KiteApiCard body={KITE_API} />).replace(/<details /g, '<details open ')],
];

describe('UI refinement X10: no internal code reaches a screen', () => {
  for (const [name, render] of PAGES) {
    it(name, async () => {
      const text = visibleText(await render());
      expect(text.length).toBeGreaterThan(100);
      expect(screenGuardHits(text)).toEqual([]);
    });
  }
});
