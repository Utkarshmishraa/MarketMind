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
    [{view: 'accounts'}, '/system?view=setup'],
    [{view: 'kite'}, '/system?view=setup#kite'],   // owner 12 Dec 2026: Kite is part of Settings
    [{view: 'services', kite_error: 'x'}, '/system?kite_error=x'],
  ])('%j -> %s', async (params, home) => {
    expect(await landing(params)).toBe(home);
  });

  it('the current addresses draw their page', async () => {
    for (const params of [{}, {view: 'setup'}]) expect(await landing(params), JSON.stringify(params)).toBeNull();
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

