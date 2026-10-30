// T-2445 / T-2492 System › Health screen: the container draws one card per area in ranked order (act now first), a row
// per item with its state; only the items that are not fine carry "What to do" and their button (Log in on Kite, Load
// ban list, the tab that fixes it); the area's tabs are links in the card's foot; the Kite row is the #kite anchor of the
// morning start; the daily reliability numbers are five tiles (T-2443). The reads are mocked (SIMULATED bodies); the
// words come from health-summary.js.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

const read = data => ({data, isError: false, isFetched: true, status: 'success', dataUpdatedAt: 1, refetch: () => {}});
const reads = vi.hoisted(() => ({kite: {hasApiKey: true, connected: false}, ban: {session: '2026-10-30', trading_day: true, loaded: false}}));
vi.mock('@/hooks/useOpsBoard', () => ({useOpsBoard: () => read(BOARD_LIVE)}));
vi.mock('@/hooks/useSystem', () => ({
  useBatchHealth: () => read({chain: null, ban_list: reads.ban}),
  useKiteStatus: () => read(reads.kite),
  useStorage: () => read(STORAGE),
  useDataCollection: () => read({level: 'ok'}),
  useReliability: () => read({day: '2026-10-29', measures: [{id: 'alerts', status: 'measured', firings: 0}]}),
}));
vi.mock('@/lib/api-client', () => ({KITE_LOGIN_PATH: '/api/broker/kite/login'}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
// the template's grid places cards after mount; here it draws them in the order given (the order is what is tested)
vi.mock('@/components/ui', () => ({
  useDrawer: () => ({open: () => {}}),
  StatTile: ({label, value}) => <span data-tile={label}>{value}</span>,
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency} data-detail={c.detail ? 'yes' : 'no'}><h2>{c.title}</h2>{c.chip}{c.body}<footer>{c.footer}</footer></article>)}</div>,
}));

const render = async () => {
  const {default: SystemStatus} = await import('../components/system/SystemStatus.jsx');
  return renderToStaticMarkup(<SystemStatus config={{machine: {role: 'live'}}} />);
};

describe('T-2492 System › Health screen', () => {
  it('draws the areas ranked, act now first, with the reliability tiles last', async () => {
    const html = await render();
    const order = [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
    expect(order).toEqual(['health-trading', 'health-safety', 'health-automation', 'health-ai', 'reliability']);
    expect(html).toMatch(/data-card="health-trading" data-urgency="act" data-detail="yes"/);   // the title opens the full sentences
    expect(html).toMatch(/data-kpis="needs=\d trading=Act now automation=\S+ safety=Act now ai=\S+"/);
    expect(html).toContain('data-testid="health-reliability-slot"');
    expect(html).toContain('data-tile="alerts fired"');
  });

  it('only items that are not fine carry what to do and their button; the Kite row is the #kite anchor', async () => {
    const html = await render();
    expect(html).toMatch(/<li[^>]*data-testid="health-kite"[^>]*id="kite"/);
    expect(html).toContain('data-testid="health-kite-todo"');
    expect(html).toContain('href="/api/broker/kite/login">Log in on Kite</a>');
    expect(html).toContain('data-action="ban"');                          // ban list missing: Load ban list
    expect(html).toContain('href="/system?view=storage">Open Storage</a>');  // the failed backup: its tab
    expect(html).not.toContain('data-testid="health-market-todo"');       // market data fine: no what to do
    expect(html).not.toContain('data-testid="health-jobs-todo"');         // not run yet: no what to do
    expect(html).toContain('href="/system?view=services">Open Services</a>');   // the live board's Jobs card warns: watch
    expect(html).toContain('data-tile="not recorded"');                   // a measure with no answer is a dash, not a guess
    expect(html).toContain('href="/system?view=settings">Kite ›</a>');      // the area's tab in the card foot
    expect(html).not.toMatch(/start-of-day cash|permission checks/i);     // Kite details are on the Kite tab only
    expect(html).not.toMatch(/999626a0cd53|marketmind\/ai:prod/);          // no raw incident text on the main view
  });

  it('logged in and the ban list loaded: the trading card has no button at all', async () => {
    reads.kite = {hasApiKey: true, connected: true};
    reads.ban = {session: '2026-10-30', trading_day: true, loaded: true};
    const html = await render();
    expect(html).not.toContain('data-action="login"');
    expect(html).not.toContain('data-action="ban"');
    expect(html).toMatch(/data-testid="health-kite"[^>]*>.*Logged in/);
  });
});
