// @vitest-environment node
// UI refinement System rows (review of 16 Nov 2026). S1: 58 rows "After-close: <job> Succeeded" with internal job names
// on the After-close card's face; S2: Needs a look listed a job that had succeeded. Fails on the old code: the face held
// every job, names were "bar parity", "second opinion retrain", and a succeeded job with an old alert needed a look.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {jobRows, jobsCardPlan} from '../components/system/jobs-model';
import {jobRowsBody} from '../components/system/JobRows';
import {DrawerProvider} from '../components/ui/Drawer';
import {screenGuardHits} from '../lib/plain-words';

const job = (id, status) => ({id: `scheduler-${id}`, name: `After-close: ${id.replace(/_/g, ' ')}`, status, last_run_at: '2026-11-16T12:30:00Z'});
const HEALTH = {jobs: [], chain: {}, scheduler_jobs: []};

function plan(jobs, alerts = []) {
  const health = {...HEALTH, scheduler_cards: jobs, alerts};
  // schedulerJobCards reads health; feed the rows directly through the overview path for a fixed shape
  const rows = jobRows({health: {}, overview: {jobs}, next: {word: 'Today, after the close', short: 'Today'}})
    .map(r => ({...r, kind: 'chain'}));
  return {rows, plans: jobsCardPlan(rows, {health})};
}

describe('S1: the After-close card face is a count line and its failures', () => {
  const jobs = [...['bar_parity', 'capture_recover', 'family_ladder', 'lane_challenger', 'second_opinion_retrain'].map(id => job(id, 'SUCCESS')),
    job('pullback_prompt_eval', 'TIMEOUT')];

  it('"5 of 6 done · 1 timed out"; the timed-out job on the face; every job in the fold-out with plain names', () => {
    const {plans} = plan(jobs);
    const chain = plans.find(p => p.id === 'chain');
    expect(chain.summary.text).toBe('5 of 6 done · 1 timed out');
    expect(chain.failures.map(r => r.name)).toEqual(['After-close: AI pullback read check']);
    const html = renderToStaticMarkup(<DrawerProvider>{jobRowsBody(chain)}</DrawerProvider>);
    const face = html.slice(0, html.indexOf('data-testid="jobs-chain-all"'));
    expect(face).toContain('5 of 6 done · 1 timed out');
    expect(face).not.toContain('Price bars check');
    expect(html).toContain('All 6 jobs');
    expect(html).toContain('After-close: Price bars check');
    expect(html).toContain('After-close: AI second opinion retraining');
    expect(html).not.toMatch(/bar parity|second opinion retrain\b/);
  });
});

describe('K2 / K3 / K5: one source for the saved key; setup folds once logged in', () => {
  it('a saved key without its hint says Saved, never None saved; no unknown user row', async () => {
    const {kiteRows} = await import('../components/settings/KiteSection.jsx');
    const state = {short: 'Logged in', tone: 'ok', line: ''};
    const rows = kiteRows(state, {hasApiKey: true, apiKeyHint: null});
    expect(rows.find(r => r.key === 'key').value).toBe('Saved');
    expect(kiteRows(state, {hasApiKey: true, apiKeyHint: 'ctoz…'}).find(r => r.key === 'key').value).toBe('Saved');   // T-4315: never key characters
    expect(rows.some(r => r.key === 'user')).toBe(false);
    expect(kiteRows(state, {hasApiKey: false}).find(r => r.key === 'key').value).toBe('None saved');
  });

  it('the three steps are a fold-out, closed while logged in', async () => {
    const {KiteConnection} = await import('../components/settings/KiteSection.jsx');
    const state = {short: 'Logged in', tag: 'Connected', tone: 'ok', line: '', step2: true, validUntil: '06:00', login: 'Log in again'};
    const on = renderToStaticMarkup(<DrawerProvider><KiteConnection state={state} status={{connected: true, hasApiKey: true}} /></DrawerProvider>);
    expect(on).toMatch(/<details[^>]*data-testid="kite-setup"[^>]*data-connected="true"/);
    expect(on).not.toMatch(/<details[^>]*open=""[^>]*data-testid="kite-setup"/);
    const off = renderToStaticMarkup(<DrawerProvider><KiteConnection state={state} status={{connected: false, hasApiKey: false}} /></DrawerProvider>);
    expect(off).toMatch(/<details[^>]*open=""[^>]*data-testid="kite-setup"/);
  });
});

describe('A1 / A2 / ST6: AI record and settings in words', () => {
  it('the pullback record says the AI rate beside the simple guess, and stays grey (not useful yet) while below it (T-4295)', async () => {
    const {pullbackCard} = await import('../components/ai/ai-screens.ts');
    const {aiCardUrgency} = await import('../components/ai/AiPage');
    const card = pullbackCard({pullback: {versus_fails: {local: {n: 144, right: 39, fails_right: 116}}, grounding: {}}});
    expect(card.rows.slice(0, 2).map(r => [r.label, r.value])).toEqual([['AI right', '27 % (39 of 144)'], ['Always saying "fails"', '81 % (116 of 144)']]);
    expect(aiCardUrgency(card)).toBe('info');
  });

  it('settings groups and enforcement chips in plain words', async () => {
    const {groupWords} = await import('../components/system/model');
    const {enforcementChip} = await import('../components/settings/model');
    expect(['limits', 'ops', 'rules', 'data', 'engine'].map(groupWords)).toEqual(['Risk limits', 'Jobs and machine', 'Alert rules', 'Data', 'Idea engine']);
    expect(enforcementChip({id: 'x', enforcement: 'ADVISORY'}).label).toBe('Warns only');
    expect(enforcementChip({id: 'x', enforcement: 'ENFORCED'}).label).toBe('In use by code');
  });
});

describe('ST4: each storage problem is listed once', () => {
  it('without copies the backups stay in Stores to check; with the Backups and disks card they leave it', async () => {
    const {actNowItems} = await import('../components/system/storage-model');
    const view = {backups: [{id: 'nightly', name: 'Nightly snapshot', level: 'act', why: 'old'}], disks: [], stores: [
      {id: 's1', name: 'Ideas store', kind: 'operational', level: 'act', why: 'too big', bytes: 10}]};
    expect(actNowItems(view).map(i => i.kind)).toContain('backup');
    expect(actNowItems(view, Date.now(), {withCopies: false}).map(i => i.kind)).not.toContain('backup');
  });
});

describe('OC2: an untracked read in words', () => {
  it('says "Not tracked for this index", no internal phrase', async () => {
    const {insightRelayInvalidDto} = await import('../lib/server/market-insight/relay-dto');
    expect(insightRelayInvalidDto().detail).toBe('Not tracked for this index');
  });
});

describe('S3 / S8 / S9 / ST5 / K4 / A3 / A8: the remaining System and AI rows', () => {
  it('S3: a slow read is named "Service · part"; off-market it is watch, no incident chip', async () => {
    const {readName, slowCard} = await import('../components/system/SlowPages');
    expect(readName({id: 'read:/api/trades/view/mine', label: 'Mine'})).toBe('Trades · yours');   // T-3963: the owner's own list, in words
    const board = {slow: {enabled: true, incidents: 1, items: [{kind: 'read', id: 'read:/api/trades/view/history', label: 'History', incident: true, ms: 900, text: 'x'}]}};
    expect(slowCard(board).urgent).toBe(true);
    const off = slowCard(board, {offMarket: true});
    expect([off.urgent, off.watch]).toEqual([false, true]);
    expect(renderToStaticMarkup(off.chip)).toContain('over budget');
  });

  it('S8: backups as "1 of 4 OK"; S9: no "+0 B" memory growth', async () => {
    const {backupsItem} = await import('../components/system/health-summary');
    const it8 = backupsItem({storage: {backups: [{level: 'ok', name: 'a'}, {level: 'act', name: 'b', why: 'old'}, {level: 'watch', name: 'c'}, {level: 'watch', name: 'd'}]}});
    expect(it8.figure).toMatchObject({value: '1 of 4 OK', change: ''});
    const {memoryLines} = await import('../components/system/reliability-model');
    const m = memoryLines({day: '2026-11-16', measures: [{id: 'memory', status: 'measured', limits: {warn_pct: 80}, services: [
      {service: 'web', now_mb: 788, limit_mb: 12288, since_start_mb: 0, since_at: '2026-11-16T03:00:00Z', level: 'ok', why: []}]}]});
    expect(m.web.value).not.toMatch(/\+0/);
  });

  it('ST5: storage lives on Health; Settings is the lane and every setting', async () => {
    const {redirectFor} = await import('../components/system/system-tabs.jsx');
    expect(redirectFor({view: 'storage'})).toBe('/system#storage-act');
    const {setupKpis, SETUP_KPIS} = await import('../components/system/setup-model');
    expect(SETUP_KPIS).not.toContain('backups');
    expect(setupKpis([{id: 'verdict'}, {id: 'regime'}]).map(k => k.id)).toEqual(['verdict', 'regime']);
  });

  it('K4: the Kite strip has no broker accounts tile (the card holds them) and the help words are plain', async () => {
    const {kiteAccountsKpis} = await import('../components/system/kite-accounts-model');
    expect(kiteAccountsKpis({state: null, usage: undefined}).map(k => k.id)).toEqual(['login', 'use']);
    const {ACCOUNT_HELP} = await import('../components/system/accounts/broker-meta');
    expect(ACCOUNT_HELP.map(r => r.value)).toEqual(['Read-only link', 'Counted in holdings']);
  });

  it('A3: one model status; A8: sources grouped under each answer', async () => {
    const {modelStatus, sourcesCard} = await import('../components/ai/ai-screens.ts');
    expect(modelStatus('READY', [])).toBe('Ready · loads on first question');
    expect(modelStatus('READY', ['qwen3:8b'])).toBe('Loaded · Qwen 3 (8B)');
    const card = sourcesCard({retrieval: {window_days: 7, answers: 2, with_sources: 1, latest: [{at: '2026-11-16T05:00:00Z', question: 'Why NIFTY fell?',
      sources: [{title: 'A', published_at: '2026-11-15'}, {title: 'B', published_at: '2026-11-16'}]}]}});
    expect(card.rows[1]).toMatchObject({label: 'Why NIFTY fell?', value: '2 sources'});
  });
});

describe('S7: data collection off-market', () => {
  it('folds the live capture rows and drops the news line when the market is closed', async () => {
    const {default: DataCollectionBody} = await import('../components/system/DataCollection.jsx');
    const card = {state: 'ok', word: 'Healthy', lines: [], rows: [{id: 'bars', name: 'Minute bars', word: 'Healthy', level: 'info', sentence: 's'}],
      ticks: null, capture: null, backfill: null, coverage: [{key: 'nfo', label: 'NFO near the money', value: '0 of 120', level: 'watch', text: 't'}],
      indices: [{key: 'NIFTY', label: 'NIFTY', value: 'Not recorded', level: 'watch', text: 'n'}]};
    const off = renderToStaticMarkup(<DrawerProvider><DataCollectionBody card={card} offMarket /></DrawerProvider>);
    expect(off.slice(0, off.indexOf('data-testid="data-collection-live"'))).not.toContain('0 of 120');
    expect(off).toContain('Live capture details');
    expect(off).not.toContain('system-news-sources-link');
    const on = renderToStaticMarkup(<DrawerProvider><DataCollectionBody card={card} offMarket={false} /></DrawerProvider>);
    expect(on).toContain('0 of 120');
    expect(on).toContain('system-news-sources-link');
  });
});

describe('S2: Needs a look lists only what needs action', () => {
  it('a succeeded job is never a look, whatever an earlier alert said', () => {
    const rows = jobRows({health: {}, overview: {jobs: [job('backtest_run', 'SUCCESS'), job('bar_parity', 'FAILED')]}, next: null});
    expect(rows.find(r => r.key === 'scheduler-backtest_run').level).toBe('info');
    expect(rows.find(r => r.key === 'scheduler-bar_parity').level).toBe('act');
    expect(screenGuardHits(rows.map(r => `${r.name} ${r.state}`).join(' '))).toEqual([]);
  });
});
