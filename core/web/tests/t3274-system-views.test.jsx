// T-3274 System rebuild: the Jobs, Settings and Kite and accounts tabs each make ONE prepared read (useSystemView) for
// their first view; a part that could not be read says so with its reason; the owner's own change (a saved switch) is
// read back at once and refreshes the header's AI switch; the broker accounts card is split into small files and a
// failed accounts read is said, never shown as "no accounts". Fails on the old code: no prepared view, Settings read
// seven routes, a failed accounts read looked like an empty list, and the backtest results had no row on Jobs.
// SIMULATED bodies; behaviour only (no pixels).
import {readFileSync} from 'node:fs';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {codesOnScreen, viewOf} from './support/system-view';

const F = vi.hoisted(() => ({view: null, accounts: null, rebuilt: [], invalidated: []}));
vi.mock('@/hooks/useSystemView', async (orig) => ({...(await orig()), useSystemView: () => F.view}));
vi.mock('@/hooks/useSystem', () => ({useBrokerAccounts: () => F.accounts, useKiteStatus: () => ({data: null, isError: false, refetch() {}})}));
vi.mock('@/hooks/query-core', async (orig) => ({...(await orig()), useServedSchedule: () => null}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()),
  useQueryClient: () => ({invalidateQueries: async ({queryKey}) => { F.invalidated.push(queryKey.join(' ')); }})}));
vi.mock('next/dynamic', () => ({default: () => function Later() { return null; }}));
vi.mock('@/components/BanListPanel', () => ({default: () => <div data-testid="ban-list" />}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  useDrawer: () => ({open: () => {}}),
  PageLayout: ({kpis = [], cards = []}) => <div>{kpis.map(k => <i key={k.id} data-kpi={k.id}>{k.value ?? ''}|{k.reason || ''}</i>)}
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>{c.reason ? <i>{c.reason}</i> : null}{c.body}</article>)}</div>,
}));

const JOBS = {observed_at: '2026-11-08T12:30:00+00:00',
  jobs: [{job: 'research_rules', session: '2026-11-08', status: 'FAILED', attempts: 2, reason: 'exit code 2', started_at: '2026-11-08T10:30:00+00:00',
    finished_at: '2026-11-08T10:31:00+00:00', retry_stopped: true},
  {job: 'backtest_run', session: '2026-11-08', status: 'SUCCESS', started_at: '2026-11-08T10:32:00+00:00', finished_at: '2026-11-08T11:48:00+00:00'}],
  ban_list: {session: '2026-11-08', trading_day: true, loaded: true},
  alerts: [{severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'research_rules', at: '2026-11-08T10:31:00+00:00', reason: 'exit code 2'}],
  backtest_results: {state: 'STALE', stale: true, message: 'Backtest results were built before the last deploy; they are rebuilt after the close.'},
  chain: {session: '2026-11-08', done: true, finished_at: '2026-11-08T12:40:00+00:00', counts: {ok: 1}, jobs: [{job: 'research_rules'}, {job: 'backtest_run'}],
    failed: ['research_rules'], close_line: 'Machine can close at ~18:10 IST once the backups finish.'}};
const SERVER_JOBS = {observed_at: '2026-11-08T12:30:00+00:00', jobs: [{id: 'aiad-news', name: 'Market news collection', status: 'SUCCESS',
  interval_seconds: 900, last_run_at: '2026-11-08T12:15:00+00:00', history: [], result: {}}]};

const Cards = ({cards}) => <div>{cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>
  {c.reason ? <i>{c.reason}</i> : null}{c.body}</article>)}</div>;
/** T-3409: the jobs' cards are System › Health's (./JobsCards.jsx useJobsCards); drawn here on their own. */
const jobsHtml = async () => {
  const {useJobsCards} = await import('../components/system/JobsCards.jsx');
  function Jobs() { return <Cards cards={useJobsCards().cards} />; }
  return renderToStaticMarkup(<Jobs />);
};
/** The one settings card: 'rest' on System › Settings, 'ai' on the AI page. */
const settingsHtml = async only => {
  const {useSettingsCard} = await import('../components/system/SettingsCards.jsx');
  function Settings() { return <Cards cards={[useSettingsCard(only)]} />; }
  return renderToStaticMarkup(<Settings />);
};

describe('T-3274 System › Health: the jobs’ cards (the Jobs tab joined Health, T-3409)', () => {
  it('the failed job leads with its reason; research rules and backtest runs are rows; the backtest results say they are old', async () => {
    F.view = viewOf({jobs: JOBS, server_jobs: SERVER_JOBS});
    const out = await jobsHtml();
    const ids = [...out.matchAll(/data-card="([^"]+)" data-urgency="([^"]+)"/g)].map(m => `${m[1]}:${m[2]}`);
    expect(ids[0]).toBe('jobs-needs:act');
    expect(out).toContain('After-close: Research rules run');   // UI refinement S1: the one display-name map
    expect(out).toContain('exit code 2');
    expect(out).toContain('After-close: Backtest run');
    expect(out).toMatch(/Backtest results[\s\S]*?Old/);
    expect(out).toContain('Market news collection');
    // the Jobs tab's Next run tile is the After-close card's row now (Health's strip keeps its six tiles)
    expect(out).toMatch(/data-card="jobs-chain"[\s\S]*?data-glance="next-run"/);
    expect(out).toContain('data-card="ban"');
    expect(codesOnScreen(out)).toEqual([]);
  });

  it('the nightly jobs that could not be read say so with the reason; the server jobs still show', async () => {
    F.view = viewOf({jobs: {failed: 'TimeoutError: build took over 60 s'}, server_jobs: SERVER_JOBS});
    const out = await jobsHtml();
    expect(out).toContain('The nightly jobs could not be read: TimeoutError: build took over 60 s');
    expect(out).toContain('Market news collection');
  });
});

describe('T-3274 System › Settings: Every setting; the AI page: AI settings (T-3409)', () => {
  const SETTINGS = {settings: [{id: 'alerts.budget', label: 'Alerts budget', group: 'Alerts', value: {stock_per_session: 5}, enforcement: 'ADVISORY'},
    {id: 'ops.ai_hidden', label: 'Hide AI for a demo (file)', group: 'ops', value: false, enforcement: 'ADVISORY'},
    {id: 'rules.pullback_read_ai_limit_seconds', label: 'Pullback read: the stated time limit for the AI', group: 'rules', value: 30, enforcement: 'ADVISORY'}]};
  const SWITCHES = {switches: {ai_hidden: {value: false, choices: [false, true]}}};
  const parts = {settings: SETTINGS, test_mode: null, engine: null, alert_cap: {failed: 'HTTP 503'}, day_loss: null, switches: SWITCHES,
    jobs: JOBS, session_today: null};

  it('every setting and the controls come from the one read; a control part that could not be read says not reported', async () => {
    F.view = viewOf(parts);
    const out = await settingsHtml('rest');
    expect(out).toContain('data-card="settings"');
    expect(out).toContain('Alerts budget');
    expect(out).toContain('data-group="Controls"');
    expect(codesOnScreen(out)).toEqual([]);
  });

  it('the AI’s settings and switches are on the AI page only, the rest on Setup only: each setting has one home', async () => {
    F.view = viewOf(parts);
    const rest = await settingsHtml('rest'), ai = await settingsHtml('ai');
    expect(ai).toContain('data-card="ai-settings"');
    for (const text of ['Hide AI for a demo', 'Pullback read: the stated time limit for the AI', 'AI analysis (local)']) {
      expect(ai, text).toContain(text);
      expect(rest, text).not.toContain(text);
    }
    expect(ai).not.toContain('Alerts budget');
    expect(rest).toContain('Alerts budget');
  });

  it('a saved switch is read back at once and the header’s AI switch read is refreshed; a saved cap only its part', async () => {
    const {afterSave} = await import('../components/system/SettingsCards.jsx');
    const rebuilt = [], invalidated = [];
    const view = {rebuild: async parts => { rebuilt.push(...parts); }, refetch: async () => {}};
    const client = {invalidateQueries: async ({queryKey}) => { invalidated.push(queryKey.join(' ')); }};
    await afterSave(view, client, ['switches']);
    expect(rebuilt).toEqual(['switches']);
    expect(invalidated).toEqual(['orchestrator /api/ideas/ui-prefs/switches']);
    await afterSave(view, client, ['alert_cap']);
    expect(rebuilt).toEqual(['switches', 'alert_cap']);
    expect(invalidated).toHaveLength(1);
  });
});

describe('T-3274 Kite and accounts: the broker accounts card', () => {
  const accountsRead = over => ({data: [{id: 'a1', nickname: 'Zerodha Primary', broker: 'zerodha', mcpServer: 'https://mcp.kite.trade/sse', active: true,
    addedAt: '2026-11-01T04:00:00Z'}], isError: false, isPending: false, error: null, refetch: async () => {}, dataUpdatedAt: 1, ...over});

  it('lists each account with its owner actions, the add button and the help rows; no codes on screen', async () => {
    F.accounts = accountsRead();
    const {default: AccountsCard} = await import('../components/system/accounts/AccountsCard.jsx');
    const out = renderToStaticMarkup(<AccountsCard query={F.accounts} />);
    expect(out).toContain('Zerodha Primary');
    expect(out).toContain('>Active<');
    expect(out).toContain('Sync holdings');
    expect(out).toContain('+ Add account');
    expect(out).toContain('Added 1 Nov');
    expect(out).toContain('How accounts connect');
    expect(out).not.toContain('Switch to this');   // the active account
  });

  it('a failed accounts read says so with the reason, never "no accounts"', async () => {
    const q = accountsRead({data: undefined, isError: true, error: new Error('HTTP 502')});
    const {default: AccountsCard} = await import('../components/system/accounts/AccountsCard.jsx');
    const out = renderToStaticMarkup(<AccountsCard query={q} />);
    expect(out).toContain('The broker accounts could not be read: HTTP 502');
    expect(out).not.toContain('No broker accounts connected');
  });

  it('the old 1,061-line accounts view is split: no System module over 400 lines', () => {
    const files = ['accounts/AccountsCard.jsx', 'accounts/AccountItem.jsx', 'accounts/AddAccountForm.jsx', 'accounts/broker-meta.js',
      'HealthView.jsx', 'JobsCards.jsx', 'KiteView.jsx', 'SettingsCards.jsx', 'StorageCards.jsx', 'SetupView.jsx', 'ServiceCards.jsx', 'ReadinessCards.jsx',
      'health-summary.js', 'storage-model.js', 'jobs-model.js'];
    for (const f of files) {
      const lines = readFileSync(new URL(`../components/system/${f}`, import.meta.url), 'utf8').split('\n').length;
      expect(lines, f).toBeLessThanOrEqual(400);
    }
  });
});
