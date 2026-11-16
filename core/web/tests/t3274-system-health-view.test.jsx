// T-3274 System rebuild: System › Health from ONE prepared read (GET /api/ideas/view/system/health). Act-now items lead
// (Needs fixing with each Fix), then Trading readiness (the Kite row is the #kite anchor of the morning start), each
// service with its state, data collection, daily reliability, Safety and AI; the KPI strip is Ready to trade · Kite ·
// Services · Tonight's jobs · Backups · Overall. A part that could not be read says "could not be read" with its reason.
// Fails on the old code: Health read the board, the storage view and batch-health separately, the services were on
// another tab and a failed board showed "did not answer" without the reason. SIMULATED bodies.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';
import {SERVED_IDS, servedReadiness} from './support/served-readiness.js';
import {codesOnScreen, viewOf} from './support/system-view';

const F = vi.hoisted(() => ({view: null}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/hooks/query-core', async (orig) => ({...(await orig()), useServedSchedule: () => null}));
vi.mock('@/lib/shell-session', () => ({useShellSession: () => ({mode: 'CLOSED'})}));
vi.mock('@/lib/api-client', () => ({KITE_LOGIN_PATH: '/api/kite/login'}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
vi.mock('next/dynamic', () => ({default: () => function Later() { return null; }}));
vi.mock('@/components/system/ChromeNotify', () => ({ChromeNotifyBody: () => null}));
vi.mock('@/components/system/ServiceRestart', () => ({RestartOpener: ({title}) => <button type="button">Restart {title}</button>}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {kpis.map(k => (k.reason ? <i key={k.id} data-kpi-reason={k.id}>{k.reason}</i> : null))}
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>{c.chip}{c.reason ? <i>{c.reason}</i> : null}{c.body}<footer>{c.footer}</footer></article>)}</div>,
}));

const FIXING = {kite: {level: 'act', words: 'Kite login needed: the token has expired', glance: 'Log in'},
  ban: {level: 'act', words: 'Ban list missing: stock-option ideas are held', glance: 'Missing'}};
// spec row S5: the Ready to trade tile shows the staged readiness's one verdict
const STAGES = {overall: {ready: false, blocked_by: 'AUTH_READY', level: 'act'},
  stages: [{id: 'AUTH_READY', title: 'Kite login verified', ok: false, level: 'act', glance: 'Log in', words: 'Kite login needed'}]};
const board = readiness => ({...BOARD_LIVE, header: {...BOARD_LIVE.header, readiness}});
const parts = (over = {}) => ({board: board(servedReadiness(FIXING)), jobs: {chain: null}, storage: STORAGE, restarts: null,
  collection: null, reliability: null, readiness: STAGES, ...over});

const render = async (p = parts(), opts) => {
  F.view = viewOf(p, opts);
  const {default: HealthView} = await import('../components/system/HealthView.jsx');
  return renderToStaticMarkup(<HealthView />);
};
const order = html => [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);

describe('T-3274 System › Health', () => {
  it('act now leads: Needs fixing first, then the services and the areas; six KPIs', async () => {
    const html = await render();
    const ids = order(html);
    expect(ids[0]).toBe('health-fix');
    // T-3409: the Jobs tab's cards joined Health; the AI is its own page (no AI card here)
    expect(ids).toEqual(expect.arrayContaining(['health-trading', 'health-automation', 'health-safety', 'data', 'reliability',
      'services', 'chrome-notify', 'jobs-chain', 'jobs-other', 'ban']));
    expect(ids).not.toContain('health-ai');
    expect(ids.indexOf('health-fix')).toBeLessThan(ids.indexOf('services'));
    expect(html).toMatch(/data-kpis="ready=Not ready kite=Act now services=\d+ of \d+ jobs=Not run backups=\d of \d OK overall=\w+"/);
  });

  it('every blocking item is in Needs fixing with its Fix; the Kite row is #kite; fine items carry no fix', async () => {
    const html = await render();
    const fix = html.slice(html.indexOf('data-card="health-fix"'), html.indexOf('</article>', html.indexOf('data-card="health-fix"')));
    expect(fix).toMatch(/<li[^>]*data-testid="health-kite"[^>]*id="kite"/);
    expect(fix).toContain('data-action="login"');
    expect(fix).toContain('data-action="ban">Fix the ban list</button>');
    expect(/<li[^>]*data-testid="health-data"[\s\S]*?<\/li>/.exec(html)[0]).not.toContain('data-action');
    for (const id of SERVED_IDS) expect(html, id).toContain(`data-testid="health-${id}"`);
    expect(html).toContain('href="/system?view=kite">Kite and accounts ›</a>');
  });

  it('logged in and the ban list loaded: no login or ban button; the Kite row says until when', async () => {
    const html = await render(parts({board: board(servedReadiness())}));
    expect(html).not.toContain('data-action="login"');
    expect(html).not.toContain('data-action="ban"');
    expect(html).toMatch(/data-testid="health-kite"[^>]*>.*>OK until 06:00<\/b>/);
  });

  it('a part that could not be read says so with its reason', async () => {
    const html = await render(parts({board: {failed: 'RuntimeError: HTTP 500'}}));
    expect(html).toContain('The operations board could not be read: RuntimeError: HTTP 500');
    expect(html).toMatch(/data-card="services" data-urgency="act"/);
  });

  it('shows labels, numbers and status words: no ticket numbers, codes or file names on screen', async () => {
    expect(codesOnScreen(await render())).toEqual([]);
    expect(codesOnScreen(await render(parts({board: board(servedReadiness())})))).toEqual([]);
  });
});
