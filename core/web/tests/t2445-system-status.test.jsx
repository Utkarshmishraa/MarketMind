// T-2445 / T-2492 / T-2507 System › Health screen (design 8.2): the KPI strip is Ready to trade · Kite · Services ·
// Tonight's jobs · Backups; the cards are Needs fixing (only when something blocks, each item with its Fix in the drawer),
// then Trading readiness, Automation, Safety and AI in that order; a row per item with its state; only items that are not
// fine carry "What to do" and their button; the area's tabs are links in the card's foot; the Kite row is the #kite anchor
// of the morning start. T-2509 W: the readiness rows are the board's header.readiness as the server serves it. The reads
// are mocked (SIMULATED bodies); the words come from health-summary.js and lib/readiness.js.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';
import {SERVED_IDS, servedReadiness} from './support/served-readiness.js';

const read = data => ({data, isError: false, isFetched: true, status: 'success', dataUpdatedAt: 1, refetch: () => {}});
const state = vi.hoisted(() => ({readiness: null}));
vi.mock('@/hooks/useOpsBoard', () => ({useOpsBoard: () => read({...BOARD_LIVE, header: {...BOARD_LIVE.header, readiness: state.readiness}})}));
vi.mock('@/hooks/useSystem', () => ({
  useStorage: () => read(STORAGE),
  useBatchHealth: () => read({chain: null}),
}));
const FIXING = {kite: {level: 'act', words: 'Kite login needed: the token has expired', glance: 'Log in'},
  ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held', glance: 'Missing'}};
state.readiness = servedReadiness(FIXING);
vi.mock('@/lib/api-client', () => ({KITE_LOGIN_PATH: '/api/kite/login'}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
// the template's grid places cards after mount; here it draws them in the order given (the order is what is tested)
vi.mock('@/components/system/ChromeNotify', () => ({ChromeChip: () => null, ChromeNotifyBody: () => null}));   // T-3102: tested in t3102-chrome-notify
vi.mock('@/components/ui', () => ({
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency} data-detail={c.detail ? 'yes' : 'no'}><h2>{c.title}</h2>{c.chip}{c.body}<footer>{c.footer}</footer></article>)}</div>,
}));

const render = async () => {
  const {default: SystemStatus} = await import('../components/system/SystemStatus.jsx');
  return renderToStaticMarkup(<SystemStatus />);
};

describe('T-2507 System › Health screen', () => {
  it('Needs fixing leads, then the areas in the design order; the five KPIs', async () => {
    const html = await render();
    const order = [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
    expect(order).toEqual(['health-fix', 'health-trading', 'health-automation', 'health-safety', 'health-ai', 'chrome-notify']);
    expect(html).toMatch(/data-card="health-fix" data-urgency="act" data-detail="yes"/);
    expect(html).toMatch(/data-kpis="ready=2 to fix kite=Act now services=\d+ of \d+ jobs=Not run backups=\d of \d"/);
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
    expect(/<li[^>]*data-testid="health-data"[\s\S]*?<\/li>/.exec(html)[0]).not.toContain('data-action');   // today's data fine: no fix
    // T-2532: a row is a glance (its short state); the sentence is its tooltip and opens in the drawer
    expect(fix).toMatch(/data-testid="health-kite"[^>]*>.*title="Kite login needed: the token has expired" aria-haspopup="dialog">.*>Log in<\/b>/);
    expect(html).not.toMatch(/>Kite login needed: the token has expired</);
    expect(html).toContain('href="/system?view=kite">Kite and accounts ›</a>');   // the area's tab in the card foot
    expect(html).not.toMatch(/view=(settings|jobs|checks)/);
    expect(html).not.toMatch(/999626a0cd53|marketmind\/ai:prod/);          // no raw incident text on the main view
  });

  it('the server\'s nine readiness items are the rows (T-2514: market data, cash read and recorder are server items again)', async () => {
    const html = await render();
    for (const id of SERVED_IDS) expect(html, id).toContain(`data-testid="health-${id}"`);
    expect(html).not.toContain('data-testid="health-risk"');   // no web-only check of its own
  });

  it('logged in and the ban list loaded: no Needs fixing for them, no login or ban button', async () => {
    state.readiness = servedReadiness();
    const html = await render();
    expect(html).not.toContain('data-action="login"');
    expect(html).not.toContain('data-action="ban"');
    expect(html).toMatch(/data-testid="health-kite"[^>]*>.*title="Kite OK until 06:00".*>OK until 06:00<\/b>/);
    expect(html).toMatch(/data-testid="health-ban"[^>]*>.*title="Ban list loaded \(3 names\)".*>3 names<\/b>/);
  });
});
