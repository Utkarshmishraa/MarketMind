// T-3944 (17 Nov 2026 in session, 11:43 IST: one GET /api/ideas/view/system/health timed out and System › Health showed
// Ready to trade 'Not checked', Backups 'Could not check', Overall 'Not available' and every card 'could not be read'
// until the next read): a failed refresh after a good answer keeps that answer on screen. Each card drawn from the failed
// read says on its face that it could not be read and the time of what it shows; the cards of the other reads (jobs,
// storage) are untouched; a page that never had an answer still says the read failed with its reason.
// Fails on the old code: partOf dropped every body as soon as the read errored, and the page swapped the "Safe to trade?"
// answer for the failure line. SIMULATED bodies; served_at 04:00 UTC = 09:30 IST.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';
import {servedReadiness} from './support/served-readiness.js';
import {codesOnScreen, viewOf} from './support/system-view';
import {heldRead, partOf} from '../lib/system-view-part.js';

const F = vi.hoisted(() => ({views: {}}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: (name) => F.views[name]}));
vi.mock('@/hooks/query-core', async (orig) => ({...(await orig()), useServedSchedule: () => null}));
vi.mock('@/lib/shell-session', () => ({useShellSession: () => ({mode: 'OPEN'})}));
vi.mock('@/lib/api-client', () => ({KITE_LOGIN_PATH: '/api/kite/login'}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
vi.mock('next/dynamic', () => ({default: () => function Later() { return null; }}));
vi.mock('@/components/system/ChromeNotify', () => ({ChromeNotifyBody: () => null}));
vi.mock('@/components/system/ServiceRestart', () => ({RestartOpener: ({title}) => <button type="button">Restart {title}</button>}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis, cards, top}) => <div>{top}<p data-kpis={kpis.map(k => `${k.id}=${k.value}`).join(' ')} />
    {kpis.map(k => (k.reason ? <i key={k.id} data-kpi-reason={k.id}>{k.reason}</i> : null))}
    {cards.map(c => <article key={c.id} data-card={c.id}><h2>{c.title}</h2>{c.chip}{c.reason ? <i>{c.reason}</i> : null}{c.body}</article>)}</div>,
}));

const STAGES = {overall: {ready: true, blocked_by: null, level: 'ok'}, stages: [{id: 'AUTH_READY', title: 'Kite login verified', ok: true, level: 'ok', glance: 'OK', words: 'Logged in'}]};
const PARTS = {board: {...BOARD_LIVE, header: {...BOARD_LIVE.header, readiness: servedReadiness()}}, jobs: {chain: null}, storage: STORAGE,
  restarts: null, collection: null, reliability: null, readiness: STAGES, server_jobs: null};
const TIMEOUT = new Error('timed out');

const render = async (health) => {
  F.views = {health, jobs: viewOf(PARTS), storage: viewOf(PARTS)};
  const {default: HealthView} = await import('../components/system/HealthView.jsx');
  return renderToStaticMarkup(<HealthView />);
};
const kpis = html => /data-kpis="([^"]*)"/.exec(html)[1];
const card = (html, id) => {
  const at = html.indexOf(`data-card="${id}"`);
  return at < 0 ? '' : html.slice(at, html.indexOf('</article>', at));
};

describe('T-3944 a failed System read keeps the last good answer', () => {
  it('the part is exactly the last good answer\'s, flagged held; the read says the time and why', () => {
    const q = viewOf(PARTS, {error: TIMEOUT, held: true});
    expect(partOf(q, 'board')).toEqual({...partOf(viewOf(PARTS), 'board'), held: true});
    expect(partOf(q, 'board').body).toBe(PARTS.board);
    expect(heldRead(q)).toMatchObject({clock: '09:30', reason: 'timed out'});
    expect(heldRead(viewOf(PARTS))).toBeNull();
  });

  it('after a good read a 503 keeps every figure: the same KPIs, no "Could not check" or "Not available"', async () => {
    const good = await render(viewOf(PARTS));
    const held = await render(viewOf(PARTS, {error: TIMEOUT, held: true}));
    expect(kpis(held)).toBe(kpis(good));
    expect(held).not.toMatch(/Could not check|Not checked|Not available|the System read failed|data-testid="health-failed"/);
    // every card's own content is the good answer's: only the held marks are added
    const strip = html => html.replace(/<span class="ui-chip" data-tone="act" data-held=""[^>]*>[^<]*<\/span>/g, '')
      .replace(/<p class="ui-state" role="status" data-testid="health-held">[^<]*<\/p>/, '');
    expect(strip(held)).toBe(good);
    expect(held).toContain('data-testid="safe-to-trade"');
    expect(held).toContain('Health could not be read, as of 09:30: each card shows its last good answer.');
  });

  it('only the cards of the failed read say "Could not be read, as of 09:30"; the jobs and storage reads keep theirs', async () => {
    const html = await render(viewOf(PARTS, {error: TIMEOUT, held: true}));
    for (const id of ['health-trading', 'services']) expect(card(html, id), id).toContain('Could not be read, as of 09:30');
    for (const id of ['jobs-chain', 'storage-act']) expect(card(html, id), id).not.toContain('data-held');
    F.views = {health: viewOf(PARTS), jobs: viewOf(PARTS), storage: viewOf(PARTS, {error: TIMEOUT, held: true})};
    const {default: HealthView} = await import('../components/system/HealthView.jsx');
    const storageFailed = renderToStaticMarkup(<HealthView />);
    expect(card(storageFailed, 'storage-act')).toContain('Could not be read, as of 09:30');
    expect(card(storageFailed, 'services')).not.toContain('data-held');
  });

  it('with no answer yet the failure is still said with its reason (nothing to keep)', async () => {
    const html = await render(viewOf(PARTS, {error: TIMEOUT}));
    expect(html).toContain('data-testid="health-failed"');
    expect(html).toContain('the System read failed (timed out)');
    expect(html).not.toContain('data-held');
  });

  it('no ticket numbers, codes or file names on screen', async () => {
    expect(codesOnScreen(await render(viewOf(PARTS, {error: TIMEOUT, held: true})))).toEqual([]);
  });
});
