// @vitest-environment node
// T-2555 (owner 31 Oct): while the Dashboard's reads are pending every card shows its title and a loading skeleton, never
// a blank box. Before mount (the server render) and while the monitor, plan and company reads are pending (cardsPending)
// the page passed NO card (cards=[]), so the first paint was an empty grid. Fails on the old code: no card is drawn.
// Pending query fixture (no data, no error), fixed clock; the server render is the first paint. Behaviour only.
import {describe, expect, it} from 'vitest';
import {renderToString} from 'react-dom/server';
import Dashboard, {DashboardView, dashboardPendingCards} from '../components/dashboard/Dashboard.jsx';
import {expectPendingCards} from './support/card-skeleton.js';

const NOW = Date.parse('2026-10-08T11:41:00+05:30');
// the reads have not answered: no index rows, no plan, no monitor, the universe loading
const PENDING = {phase: {id: 'SESSION'}, cardsPending: true, indexLoading: true, breadth: null, nifty: null, sectors: [],
  news: {loading: true}, gap: {text: 'not known'}, staleSeconds: 120, readFailures: {}};
const SESSION_ORDER = dashboardPendingCards({pagePhase: 'session'}).map(c => c.id);

describe('T-2555 Dashboard cards while their reads are pending', () => {
  it('every card that always exists, in the page order: n50, bank, events, sectors, moves, heatmap', () => {
    expect([...SESSION_ORDER].sort()).toEqual(['bank', 'events', 'heat', 'moves', 'n50', 'sectors']);
  });

  it('before mount (the server render): titles and skeletons, no empty card', () => {
    const html = renderToString(<Dashboard config={{}} />);
    const cards = expectPendingCards(html, SESSION_ORDER);
    expect(cards.find(c => c.id === 'n50').title).toBe('NIFTY 50 today');
    expect(cards.find(c => c.id === 'heat').title).toBe('Heatmap');
  });

  it('while the reads are pending (cardsPending): the same cards in the same places', () => {
    const html = renderToString(<DashboardView view={PENDING} ui={{}} set={{}} universe={{items: []}} now={NOW} />);
    const cards = expectPendingCards(html, SESSION_ORDER);
    expect(cards.map(c => c.title)).toEqual(expect.arrayContaining(['NIFTY 50 today', 'Bank NIFTY today', 'Events', 'Sectors', 'Biggest moves']));
  });
});
