// T-2445 System › Health screen: the container draws one card per item in ranked order (act now first), each not-fine
// item with its "What to do" line and the link to its technical tab, the Kite card with the login, and the named slot for
// the daily reliability numbers (T-2443). The reads are mocked (SIMULATED bodies); the words come from health-summary.js.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

const read = data => ({data, isError: false, isFetched: true, status: 'success', dataUpdatedAt: 1, refetch: () => {}});
vi.mock('@/hooks/useOpsBoard', () => ({useOpsBoard: () => read(BOARD_LIVE)}));
vi.mock('@/hooks/useSystem', () => ({
  useBatchHealth: () => read({chain: null}),
  useKiteStatus: () => read({hasApiKey: true, connected: false}),
  useStorage: () => read(STORAGE),
  useDataCollection: () => read({level: 'ok'}),
  useReliability: () => read({day: '2026-10-29', measures: [{id: 'alerts', status: 'measured', firings: 0}]}),
}));
vi.mock('@/components/system/KiteLoginSection', () => ({default: () => <div data-testid="kite-login">Open Kite login</div>}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
// the template's grid places cards after mount; here it draws them in the order given (the order is what is tested)
vi.mock('@/components/ui', () => ({
  Chip: ({children}) => <span>{children}</span>,
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>{c.chip}{c.body}</article>)}</div>,
}));

describe('T-2445 System › Health screen', () => {
  it('draws the ranked items with what to do, the Kite login and the reliability slot', async () => {
    const {default: SystemStatus} = await import('../components/system/SystemStatus.jsx');
    const html = renderToStaticMarkup(<SystemStatus config={{machine: {role: 'live'}}} />);
    const order = [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
    expect(order[0]).toBe('status-kite');                       // logged out: act now leads
    expect(order.at(-1)).toBe('reliability');
    expect(order.indexOf('status-backups')).toBeLessThan(order.indexOf('status-ai'));   // failed snapshot (act) before info
    expect(html).toContain('data-testid="kite-login"');
    expect(html).toContain('What to do: Log in on Kite with the button in this card');
    expect(html).toContain('href="/system?view=storage"');
    expect(html).toContain('data-testid="health-reliability-slot"');
    expect(html).toContain('No alert fired this session.');                         // T-2443: the numbers fill the slot
    expect(html).toMatch(/data-testid="health-headline"[^>]*>\d things? needs? you now/);
    expect(html).toMatch(/data-kpis="act=\d watch=\d fine=\d"/);
  });
});
