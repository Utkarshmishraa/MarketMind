// T-2445 / T-2492 / T-2507 System › Health screen (design 8.2): the KPI strip is Ready to trade · Kite · Services ·
// Tonight's jobs · Backups; the cards are Needs fixing (only when something blocks, each item with its Fix in the drawer),
// then Trading readiness, Automation, Safety and AI in that order; a row per item with its state; only items that are not
// fine carry "What to do" and their button; the area's tabs are links in the card's foot; the Kite row is the #kite anchor
// of the morning start. Every before-you-trade check that was System › Checks is a row (lib/readiness.js). The reads are
// mocked (SIMULATED bodies); the words come from health-summary.js and lib/readiness.js; a fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';

const NOW = Date.parse('2026-10-30T10:00:00+05:30');
const read = data => ({data, isError: false, isFetched: true, status: 'success', dataUpdatedAt: 1, refetch: () => {}});
const asRead = data => ({data, error: '', at: NOW, loading: false, reload: async () => {}});
const reads = vi.hoisted(() => ({kite: {hasApiKey: true, connected: false},
  ban: {check: 'FAIL', reason: 'not loaded', attempts: [], list: null},
  risk: {equity: 250000, capital: {base: 250000, as_of: '2026-10-30T03:32:00Z'}}}));
vi.mock('@/hooks/useOpsBoard', () => ({useOpsBoard: () => read(BOARD_LIVE)}));
vi.mock('@/components/ui/use-now', () => ({useNow: () => NOW}));
vi.mock('@/hooks/useSystem', () => ({
  useStorage: () => read(STORAGE),
  useDataCollection: () => read({level: 'ok'}),
  useReadinessReads: () => ({
    kite: asRead(reads.kite), health: asRead({chain: null, ban_list: {session: '2026-10-30', trading_day: true, loaded: false}}),
    banList: asRead({loads: []}), banState: asRead(reads.ban), facts: asRead({symbols: {}}), indices: asRead({indices: []}),
    chainSnapshots: asRead({date: '2026-10-30', symbols: {}}), risk: asRead(reads.risk),
    today: asRead({checked_at: '2026-10-30T04:29:00Z', checks: [{name: 'Services', status: 'PASS', detail: 'orchestrator healthy'},
      {name: 'Session recorder', status: 'PASS', detail: 'Running'}]}),
  }),
}));
vi.mock('@/lib/api-client', () => ({KITE_LOGIN_PATH: '/api/broker/kite/login'}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
// the template's grid places cards after mount; here it draws them in the order given (the order is what is tested)
vi.mock('@/components/ui', () => ({
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency} data-detail={c.detail ? 'yes' : 'no'}><h2>{c.title}</h2>{c.chip}{c.body}<footer>{c.footer}</footer></article>)}</div>,
}));

const render = async () => {
  const {default: SystemStatus} = await import('../components/system/SystemStatus.jsx');
  return renderToStaticMarkup(<SystemStatus config={{machine: {role: 'live'}, schedule: null}} />);
};

describe('T-2507 System › Health screen', () => {
  it('Needs fixing leads, then the areas in the design order; the five KPIs', async () => {
    const html = await render();
    const order = [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
    expect(order).toEqual(['health-fix', 'health-trading', 'health-automation', 'health-safety', 'health-ai']);
    expect(html).toMatch(/data-card="health-fix" data-urgency="act" data-detail="yes"/);
    expect(html).toMatch(/data-kpis="ready=\d to fix kite=Logged out services=\d+ of \d+ jobs=Not run backups=\d of \d"/);
    expect(html).not.toContain('reliability');   // daily reliability moved to Services and jobs
  });

  it('every item that blocks is in Needs fixing with its Fix: Kite login, the ban list, the failed backup; the Kite row is #kite', async () => {
    const html = await render();
    const fix = html.slice(html.indexOf('data-card="health-fix"'), html.indexOf('data-card="health-trading"'));
    expect(fix).toMatch(/<li[^>]*data-testid="health-kite"[^>]*id="kite"/);
    expect(fix).toContain('data-action="login"');
    expect(fix).toContain('data-testid="health-ban"');
    expect(fix).toContain('data-action="ban">Fix the ban list</button>');
    expect(fix).toContain('data-testid="health-backups"');
    expect(html).toContain('data-testid="health-trading-moved"');          // the trading card says how many moved up
    expect(html).not.toContain('data-testid="health-market-todo"');       // market data fine: no what to do
    expect(html).toContain('href="/system?view=kite">Kite and accounts ›</a>');   // the area's tab in the card foot
    expect(html).not.toMatch(/view=(settings|jobs|checks)/);
    expect(html).not.toMatch(/start-of-day cash ₹|permission checks/i);   // Kite details and cash are not on Health
    expect(html).not.toMatch(/999626a0cd53|marketmind\/ai:prod/);          // no raw incident text on the main view
  });

  it('every Checks check is a row: calendar, today\'s data, the cash read, the recorder', async () => {
    const html = await render();
    for (const id of ['cal', 'data', 'risk', 'services', 'rec']) expect(html, id).toContain(`data-testid="health-${id}"`);
    expect(html).toMatch(/data-testid="health-risk"[^>]*>.*?Read/);
  });

  it('logged in and the ban list loaded: no Needs fixing for them, no login or ban button', async () => {
    reads.kite = {hasApiKey: true, connected: true};
    reads.ban = {check: 'PASS', list: {as_of_date: '2026-10-30', source: 'NSE', names: [], count: 0}};
    const html = await render();
    expect(html).not.toContain('data-action="login"');
    expect(html).not.toContain('data-action="ban"');
    expect(html).toMatch(/data-testid="health-kite"[^>]*>.*Logged in/);
    expect(html).toMatch(/data-testid="health-ban"[^>]*>.*Loaded/);
  });
});
