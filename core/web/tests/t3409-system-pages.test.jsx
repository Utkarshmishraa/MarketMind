// T-3409 (owner 12 Nov 2026: "consolidate the System pages", like Backtest; 21:05: "AI should be a separate page not
// inside system"): three System pages (Health, Kite and accounts, Setup) and the AI page. Fails on the old code: seven
// System tabs, /system?tab=ai drew the AI inside System, and the old tab addresses had no card to land on.
// Behaviour only: every old address lands on its new page and card (the server page's redirect); each card an old
// address names is drawn on that page; the AI page carries the AI's readiness and settings. SIMULATED bodies.
import {describe, expect, it, vi} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {viewOf} from './support/system-view';
import STORAGE from './fixtures/t1516-storage-view.json';
import STRATEGIES from './fixtures/mvp028-strategy-status.json';

const F = vi.hoisted(() => ({view: null, redirected: null}));
vi.mock('next/navigation', () => ({redirect: url => { F.redirected = url; throw new Error('NEXT_REDIRECT'); }}));
vi.mock('@/components/system/SystemViews', () => ({default: ({view}) => <div data-view={view} />}));
vi.mock('@/components/system/server-config', () => ({loadMachine: async () => ({role: 'live'})}));
vi.mock('@/components/settings/server-config', () => ({loadKiteRedirect: async () => null}));
vi.mock('@/lib/config-context', async (orig) => ({...(await orig()), loadConfigContext: async () => ({})}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({cards = []}) => <div>{cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}>{c.body}</article>)}</div>,
}));

/** Where the System page sends an address (null: it draws a page itself). */
async function landing(params) {
  const {default: SystemPage} = await import('../app/system/page.jsx');
  F.redirected = null;
  try { await SystemPage({searchParams: Promise.resolve(params)}); } catch (e) { if (e.message !== 'NEXT_REDIRECT') throw e; }
  return F.redirected;
}

describe('T-3409 every old System address lands on its new home', () => {
  it.each([
    [{view: 'jobs'}, '/system#jobs-chain'],
    [{view: 'storage'}, '/system#storage-act'],   // UI refinement ST5: the stores are Health's
    [{view: 'settings'}, '/system?view=setup#settings'],
    [{view: 'strategies'}, '/system?view=setup#strategy-now'],
    [{tab: 'ai'}, '/ai'],
    [{view: 'accounts'}, '/system?view=kite'],
    [{view: 'services', kite_error: 'x'}, '/system?kite_error=x'],
  ])('%j -> %s', async (params, home) => {
    expect(await landing(params)).toBe(home);
  });

  it('the current addresses draw their page', async () => {
    for (const params of [{}, {view: 'kite'}, {view: 'setup'}]) expect(await landing(params), JSON.stringify(params)).toBeNull();
  });

  it('the AI is a page of its own (/ai), not a System tab', async () => {
    const {PAGE_TABS, PAGES} = await import('../components/shell/nav.js');
    expect(PAGES.find(p => p.id === 'ai')).toMatchObject({href: '/ai', label: 'AI'});
    expect(PAGE_TABS.system.map(t => t.href)).toEqual(['/system', '/system?view=kite', '/system?view=setup', '/logs', '/development']);   // T-3414: + Logs
  });
});

describe('T-3409 the card an old address names is on its new page; merged cards keep their facts', () => {
  it('Setup draws the strategies and settings cards an old Strategies or Settings address lands on', async () => {
    F.view = viewOf({strategies: STRATEGIES, storage: STORAGE, settings: {settings: [{id: 'alerts.budget', label: 'Alerts budget', group: 'Alerts',
      value: 1, enforcement: 'ADVISORY'}]}});
    const {default: SetupView} = await import('../components/system/SetupView.jsx');
    const html = renderWithQuery(<SetupView />);
    for (const id of ['strategy-now', 'settings', 'strategy-scenarios']) expect(html, id).toContain(`data-card="${id}"`);
    for (const id of ['storage-act', 'stores-copies']) expect(html, id).not.toContain(`data-card="${id}"`);   // UI refinement ST5: on Health
    expect(html).toContain('Alerts budget');
    expect(html).toContain('lane-regime-router');   // the strategies' research results stay
    for (const s of STORAGE.stores) expect(html, s.id).not.toContain(`data-store-row="${s.id}"`);   // UI refinement ST5: on Health
  });
});

describe('T-3409 the AI page: its readiness (it was a System › Health item) and its settings', () => {
  it('a reachable runtime with a model says Ready; an unreachable one in the day says the model is not running and what to do', async () => {
    const {aiReadiness} = await import('../components/ai/ai-readiness.js');
    const board = runtime => ({header: {night_rest: {stack: false}}, ai: {state: 'OK', fetched_at: '2026-11-12T10:00:00Z', runtime}});
    expect(aiReadiness({board: board({state: 'READY', runtime_reachable: true, text_ready: true, loaded: ['qwen3:8b']})}))
      .toMatchObject({urgency: 'info', state: 'Ready', todo: null});
    expect(aiReadiness({board: board({state: 'READY', runtime_reachable: false})}))
      .toMatchObject({urgency: 'watch', state: 'Model not running', todo: expect.stringMatching(/Start AI on this card/)});
    expect(aiReadiness({board: null, boardFailed: true})).toMatchObject({urgency: 'watch', state: 'Could not check'});
  });

  it('the AI settings card holds the AI’s registry rows and switches only', async () => {
    const {splitAiSettings} = await import('../components/ai/ai-settings.js');
    const rows = ['ops.ai_hidden', 'rules.pullback_read_ai_limit_seconds', 'ops.rest_keep_ai_off_days', 'ops.aiad_ask_messages_days',
      'alerts.budget', 'data.retain_days', 'rules.trail_after'].map(id => ({id}));
    const split = splitAiSettings(rows, [{id: 'ai-hidden'}, {id: 'ai'}, {id: 'alert-cap'}]);
    expect(split.ai.rows.map(r => r.id)).toEqual(['ops.ai_hidden', 'rules.pullback_read_ai_limit_seconds', 'ops.rest_keep_ai_off_days', 'ops.aiad_ask_messages_days']);
    expect(split.rest.rows.map(r => r.id)).toEqual(['alerts.budget', 'data.retain_days', 'rules.trail_after']);   // "trail" holds "ai", not as a word
    expect(split.ai.controls.map(c => c.id)).toEqual(['ai-hidden', 'ai']);
    expect(split.rest.controls.map(c => c.id)).toEqual(['alert-cap']);
  });
});
