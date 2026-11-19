// T-3509 / T-3519: System › Health's "Ready for the session" card draws the server's staged readiness (the same view
// the morning go / no-go reads): one row per stage with its short state, act now / watch / fine ranking, each start-up
// read that is not done with its attempts, last error and whether it retries or gave up, the optional sources apart
// (never blocking), and "Safe to trade?" answers No when a stage needs fixing now. Fails on the old code: Health had
// no stages, no start-up reads and the safe answer read only the header items. SIMULATED bodies; behaviour only.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import BOARD_LIVE from './fixtures/t1623-board-live-24-oct.json';
import STORAGE from './fixtures/t1516-storage-view.json';
import {servedReadiness} from './support/served-readiness.js';
import {codesOnScreen, viewOf} from './support/system-view';
import {optionalRows, sessionVerdict, stageRows, stagesUrgency, warmReads} from '../components/system/readiness-stages.js';
import {healthKpis} from '../components/system/health-summary.js';
import {stagesCard} from '../components/system/ReadinessCards.jsx';
import {safeVerdict} from '../components/system/safe-verdict.js';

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
  PageLayout: ({cards, top}) => <div>{top}
    {cards.map(c => <article key={c.id} data-card={c.id} data-urgency={c.urgency}><h2>{c.title}</h2>{c.chip}{c.body}</article>)}</div>,
}));

const TITLES = {PROCESS_STARTED: 'Services started', DEPENDENCIES_READY: 'Services ready', AUTH_READY: 'Kite login verified',
  DATA_READY: 'Market data stream', WARM_COMPLETE: 'Start-up reads', MARKET_READY: 'Ready for the session'};
const stage = (id, over = {}) => ({id, title: TITLES[id], ok: true, level: 'info', glance: 'Ready', words: 'fine', lines: [], ...over});
const GAVE_UP = {service: 'ideas', name: 'desk ideas', required: true, outcome: 'failed', attempts: 21, last_error: 'HTTP 500',
  retrying: true, gave_up: true, level: 'act', words: 'gave up after 21 tries (HTTP 500); still asked again every few minutes'};

function body({warmFail = false, auth = true} = {}) {
  const stages = Object.keys(TITLES).map(id => stage(id));
  if (warmFail) Object.assign(stages[4], {ok: false, level: 'act', glance: '1 not done', words: 'Ideas: not done: desk ideas'});
  if (!auth) Object.assign(stages[2], {ok: false, level: 'act', glance: 'Not verified', words: 'A Kite token is stored but no Kite call has confirmed it yet'});
  const blocked = stages.find(s => !s.ok);
  return {stages, overall: {ready: !blocked, blocked_by: blocked?.id || null, glance: blocked ? `Not yet: ${blocked.title}` : 'Ready'},
    services: [{id: 'ideas', title: 'Ideas', process: {ok: true, words: 'Ideas answers'}, dependencies: {ok: true, words: 'ready'},
      warm: {ok: !warmFail, level: warmFail ? 'act' : 'info', words: warmFail ? 'not done' : 'all read',
        reads: warmFail ? [GAVE_UP] : [{name: 'desk', outcome: 'ok', attempts: 1, level: 'info', words: 'read'}]}}],
    optional: [{id: 'ai', title: 'AI', level: 'watch', glance: 'Off or degraded', words: 'AI not answering; trading never waits on it'},
      {id: 'kite_accounts', title: 'Kite accounts', level: 'info', glance: 'One account', words: 'Only one Kite account is set up: every read runs on it'}]};
}

const render = async readiness => {
  F.view = viewOf({board: {...BOARD_LIVE, header: {...BOARD_LIVE.header, readiness: servedReadiness()}}, jobs: {chain: null},
    storage: STORAGE, restarts: null, collection: null, reliability: null, readiness});
  const {default: HealthView} = await import('../components/system/HealthView.jsx');
  return renderToStaticMarkup(<HealthView />);
};
const cardOf = (html, id) => html.slice(html.indexOf(`data-card="${id}"`), html.indexOf('</article>', html.indexOf(`data-card="${id}"`)));

describe('T-3509 readiness stages model', () => {
  it('ranks act now / watch / fine and keeps the server words', () => {
    expect(stagesUrgency(body())).toBe('info');
    expect(stagesUrgency(body({warmFail: true}))).toBe('act');
    expect(stageRows(body({auth: false})).find(r => r.key === 'AUTH_READY')).toMatchObject({level: 'act', value: 'Not verified'});
    expect(sessionVerdict(body({auth: false}))).toMatchObject({value: 'Not ready', change: 'Kite login verified', tone: 'crit'});
    expect(sessionVerdict(null)).toMatchObject({value: 'Not checked', tone: 'act'});
  });

  it('spec row S5: the Ready to trade tile and the Session stages card can never disagree', () => {
    const watch = body();
    Object.assign(watch.stages[0], {ok: false, level: 'watch', glance: '6 of 7 up'});
    watch.overall = {ready: false, blocked_by: 'PROCESS_STARTED', level: 'watch'};
    const ready = body();
    const ok1 = body(); Object.assign(ok1.stages[5], {ok: false, level: 'watch'});   // ready overall, one stage to watch
    // T-3961 (REOPENED 19 Nov 2026): both word the page's ONE verdict (health-summary.js healthVerdict), which the Safe
    // to trade card words too, so the page passes both the same Health summary
    const summary = {items: [], board: {header: {readiness: servedReadiness()}}};
    const seen = [];
    for (const b of [body(), body({auth: false}), body({warmFail: true}), watch, ready, ok1]) {
      const tile = healthKpis(summary, true, {body: b}).find(k => k.id === 'ready');
      const card = stagesCard({body: b}, summary);
      expect(tile).toMatchObject({value: card.verdict.value, change: card.verdict.change, state: card.verdict.tone});
      expect(card.help).toBe(`Ready to trade: ${[tile.value, tile.change].filter(Boolean).join(', ')}.`);
      seen.push(tile.value);
    }
    // a stage to fix now: Not ready; a stage only to watch (stopping or not): Ready, with care, as Safe to trade? says
    expect(seen).toEqual(['Ready', 'Not ready', 'Not ready', 'Ready, with care', 'Ready', 'Ready, with care']);
    // T-3961: the server's readiness verdict is part of the one verdict: a header saying FIX is Not ready on the tile,
    // as it is 'No: fix first' on the Safe to trade card (old: the tile read the stages alone and said Ready)
    const fix = {items: [], board: {header: {readiness: servedReadiness({kite: {level: 'act', words: 'Kite login needed'}})}}};
    expect(healthKpis(fix, true, {body: body()}).find(k => k.id === 'ready').value).toBe('Not ready');
    expect(safeVerdict(fix, body()).word).toBe('No: fix first');
    expect(healthKpis(fix, true, null).find(k => k.id === 'ready').value).toBe('Not checked');
  });

  it('T-3519: a start-up read that gave up is act now with its attempts and last error', () => {
    const [read] = warmReads(body({warmFail: true}));
    expect(read.level).toBe('act');
    expect(read.text).toContain('Ideas: desk ideas gave up after 21 tries (HTTP 500)');
    expect(warmReads(body())).toEqual([]);
  });

  it('optional sources are watch at most, never act', () => {
    expect(optionalRows(body()).map(o => o.level)).toEqual(['watch', 'info']);
  });
});

describe('T-3509 System › Health card', () => {
  it('all ready: the card is fine, one row per stage, optional sources apart', async () => {
    const html = await render(body());
    const card = cardOf(html, 'health-stages');
    expect(card).toContain('data-urgency="info"');
    for (const id of Object.keys(TITLES)) expect(card).toContain(`data-testid="stage-${id}"`);
    expect(card).toContain('data-testid="optional-ai"');
    expect(html).not.toMatch(/data-testid="safe-word">No/);   // the fixture's failed backup only adds care
    expect(html).not.toContain('data-reason="stages"');
  });

  it('a gave-up start-up read: act now, the read named on the card face, Safe to trade says No', async () => {
    const html = await render(body({warmFail: true}));
    const card = cardOf(html, 'health-stages');
    expect(card).toContain('data-urgency="act"');
    expect(card).toContain('data-testid="health-warm-reads-face"');
    expect(card).toContain('desk ideas gave up after 21 tries (HTTP 500)');
    expect(html).toMatch(/data-testid="safe-word">No: fix first</);
    expect(html).toContain('Start-up reads: 1 not done');
  });

  it('Kite token not verified: the stage says so and the answer is No', async () => {
    const html = await render(body({auth: false}));
    expect(cardOf(html, 'health-stages')).toContain('Not verified');
    expect(html).toMatch(/data-testid="safe-word">No: fix first</);
  });

  it('a readiness part that could not be read says so (act now); no codes on screen', async () => {
    const html = await render({failed: 'RuntimeError: HTTP 500'});
    expect(cardOf(html, 'health-stages')).toContain('Readiness could not be read: RuntimeError: HTTP 500');
    expect(cardOf(html, 'health-stages')).toContain('data-urgency="act"');
    expect(codesOnScreen(await render(body({warmFail: true})))).toEqual([]);
  });
});

describe('T-3509 Safe to trade? reads the stages', () => {
  it('a stage only to watch adds care, a stage to fix answers No', () => {
    const summary = {items: [], board: {header: {readiness: {state: 'READY', count: 0, items: []}}}};
    expect(safeVerdict(summary, body({auth: false})).word).toBe('No: fix first');
    const watch = body();
    Object.assign(watch.stages[0], {ok: false, level: 'watch', glance: '6 of 7 up'});
    watch.overall = {ready: false, blocked_by: 'PROCESS_STARTED'};
    expect(safeVerdict(summary, watch).word).not.toBe('No: fix first');
  });
});
