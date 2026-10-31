// T-2492 follow-up (live check 30 Oct night: System › Jobs still had the old table, T-2492 left it): Jobs on the
// one-layout template. Fails on the old code: components/system/jobs-model.js and JobsView did not exist (the old
// BatchWorkspace drew a five-column table with no KPI strip, no order, no what-to-do and its own "next session" word).
// Behaviour on mocked reads with fixed clocks; the calendar is the Orchestrator's config/context answer over MIA's real
// files (tests/support/config-context.js). No pixels.
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it, vi} from 'vitest';
import {configContext} from './support/config-context.js';

vi.mock('../components/ui/Drawer', () => ({useDrawer: () => ({open() {}}), DrawerProvider: ({children}) => children, DrawerEntry: () => null}));

const {jobRows, jobsCardPlan, jobsKpis, nextChainRun} = await import('../components/system/jobs-model.js');
const {JobRecord, jobRowsBody} = await import('../components/system/JobRows.jsx');

const {schedule} = configContext();
const IST = (iso) => Date.parse(`${iso}+05:30`);

const HEALTH = {
  observed_at: '2026-10-30T12:30:00+00:00',
  jobs: [
    {job: 'market_events', module: 'market_events.cli', session: '2026-10-30', status: 'FAILED', attempts: 2, exit_code: 2, reason: 'exit code 2',
      started_at: '2026-10-30T10:30:00+00:00', finished_at: '2026-10-30T10:31:00+00:00', next_attempt_at: '2026-10-30T13:00:00+00:00', retry_stopped: false},
    {job: 'scoreboard', module: 'replay_lab.tools.scoreboard', session: '2026-10-30', status: 'SUCCESS', attempts: 1, exit_code: 0,
      started_at: '2026-10-30T10:32:00+00:00', finished_at: '2026-10-30T10:35:00+00:00'},
    {job: 'paper_replay', module: 'x', session: '2026-10-30', status: 'FAILED', attempts: 3, failure_class: 'LOGIN_NEEDED', retry_stopped: false,
      started_at: '2026-10-30T10:36:00+00:00', finished_at: '2026-10-30T10:36:30+00:00'},
  ],
  ban_list: {session: '2026-10-30', trading_day: true, loaded: true},
  alerts: [
    {severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'market_events', at: '2026-10-30T10:31:00+00:00', reason: 'exit code 2'},
    {severity: 'WARNING', kind: 'CALENDAR_UNVERIFIED', job: 'calendar_check', at: null, reason: 'exchange calendar cannot verify today'},
  ],
  chain: {session: '2026-10-30', done: true, finished_at: '2026-10-30T10:40:00+00:00', counts: {ok: 1}, jobs: [{job: 'market_events'}, {job: 'scoreboard'}, {job: 'paper_replay'}],
    failed: ['market_events', 'paper_replay'], close_line: 'The machine can close at about 16:20.'},
};
const OVERVIEW = {jobs: [
  {id: 'aiad-news', name: 'Market news collection', owner: 'AIAD / News', status: 'SUCCESS', interval_seconds: 900, last_run_at: '2026-10-30T12:15:00+00:00',
    duration_ms: 4200, result: {stored: 12}, history: [{at: '2026-10-30T12:15:00+00:00', status: 'SUCCESS'}], coverage: 'Every 15 min.'},
  {id: 'aiad-knowledge-refresh', name: 'Knowledge index refresh', owner: 'AIAD / Knowledge', status: 'NO_RUNS', interval_seconds: null, last_run_at: null},
]};

describe('T-2492 Jobs: when the after-close chain runs next (served calendar, no clock rule of its own)', () => {
  it('in session: today after the close', () => {
    const n = nextChainRun(schedule, IST('2026-10-30T10:00:00'), HEALTH.chain);
    expect(n).toMatchObject({day: '2026-10-30', today: true, short: 'Today', word: 'Today, after the close'});
  });
  it("after today's chain is done: the next session (Fri evening -> Mon)", () => {
    const n = nextChainRun(schedule, IST('2026-10-30T18:00:00'), HEALTH.chain);
    expect(n.day).toBe('2026-11-02');
    expect(n.word).toMatch(/^Mon 2 Nov, after the close$/);
  });
  it("after the close while today's chain still runs: running now", () => {
    const n = nextChainRun(schedule, IST('2026-10-30T16:30:00'), {...HEALTH.chain, done: false});
    expect(n).toMatchObject({today: true, word: 'Running now (today’s close)'});
  });
  it('a weekend: the next session; no calendar: says it cannot say', () => {
    expect(nextChainRun(schedule, IST('2026-10-31T11:00:00'), HEALTH.chain).day).toBe('2026-11-02');
    expect(nextChainRun(null, IST('2026-10-31T11:00:00'), HEALTH.chain)).toMatchObject({day: null, short: null, word: expect.stringMatching(/^Not known/)});
  });
});

describe('T-2492 Jobs: one row per job, failures first, each with one thing to do', () => {
  const next = nextChainRun(schedule, IST('2026-10-30T18:00:00'), HEALTH.chain);
  const rows = jobRows({health: HEALTH, overview: OVERVIEW, next});

  it('orders act now, then watch, then the rest in the services\' order', () => {
    expect(rows.map((r) => [r.key, r.level])).toEqual([
      ['scheduler-market_events', 'act'], ['scheduler-paper_replay', 'act'], [expect.stringMatching(/^notice-CALENDAR_UNVERIFIED/), 'watch'],
      ['scheduler-scoreboard', 'info'], ['aiad-news', 'info'], ['aiad-knowledge-refresh', 'info']]);
  });
  it('plain state words; next run: the retry time, the next session, or the interval', () => {
    const by = Object.fromEntries(rows.map((r) => [r.key, r]));
    expect(by['scheduler-market_events'].state).toBe('Failed');
    expect(by['scheduler-market_events'].nextRun).toBe('18:30 (retry)');
    expect(by['scheduler-scoreboard']).toMatchObject({state: 'Succeeded', nextRun: 'Mon 2 Nov, after the close', duration: '3 min'});
    expect(by['aiad-news']).toMatchObject({state: 'Succeeded', duration: '4.2 s', nextRun: '30 Oct, 18:00'});
    expect(by['aiad-knowledge-refresh']).toMatchObject({state: 'Not run yet', nextRun: '—', lastRun: '—'});
  });
  it('what to do: wait for the retry, log in to Kite, or nothing when fine', () => {
    const by = Object.fromEntries(rows.map((r) => [r.key, r]));
    expect(by['scheduler-market_events'].todo).toMatch(/^Nothing to do yet: it tries again at 18:30/);
    expect(by['scheduler-paper_replay'].todo).toMatch(/^Log in to Kite/);
    expect(by['scheduler-paper_replay'].action).toEqual({href: '/system?view=kite', label: 'Kite and accounts'});
    expect(by['scheduler-scoreboard'].todo).toBeNull();
    expect(by['scheduler-market_events'].sub).toMatch(/^Market-data archive: failed with exit code 2/);
  });
  it('a missing F&O ban list is the first row, pointing at the loader card', () => {
    const r = jobRows({health: {...HEALTH, ban_list: {session: '2026-10-30', trading_day: true, loaded: false}}, overview: OVERVIEW, next});
    expect(r[0]).toMatchObject({key: 'ban-list', level: 'act', state: 'Not loaded'});
    expect(r[0].todo).toMatch(/F&O ban list card/);
  });
});

describe('T-2492 Jobs: KPI strip and cards', () => {
  const next = nextChainRun(schedule, IST('2026-10-30T18:00:00'), HEALTH.chain);
  const rows = jobRows({health: HEALTH, overview: OVERVIEW, next});
  it('answers: did tonight\'s jobs run, what failed, warnings, the next run, when the chain ended', () => {
    const k = Object.fromEntries(jobsKpis({health: HEALTH, rows, next}).map((x) => [x.id, x]));
    expect(Object.keys(k)).toEqual(['ran', 'failed', 'warn', 'next', 'ended']);
    expect(k.ran).toMatchObject({value: '1 of 3', change: 'Fri 30 Oct', state: 'crit'});
    expect(k.failed).toMatchObject({value: '2', state: 'crit'});
    expect(k.failed.help).toMatch(/Market-data archive|After-close: market events/i);
    expect(k.warn).toMatchObject({value: '1', state: 'act'});
    expect(k.next).toMatchObject({value: 'Mon 2 Nov', change: 'after close'});
    expect(k.ended).toMatchObject({value: '16:10', state: 'crit'});
    for (const x of Object.values(k)) if (x.value) expect(x.value.length).toBeLessThanOrEqual(10);
  });
  it('loading: every KPI waits; health unread: says so, never "0 failed" from nothing', () => {
    expect(jobsKpis({health: null, rows: [], next, ready: false}).every((x) => x.loading)).toBe(true);
    const k = jobsKpis({health: null, rows: [], next, failed: {health: true}});
    expect(k[0]).toMatchObject({value: null, reason: 'the nightly job status did not answer'});
  });
  it('cards: Needs a look (only what is not fine), the chain, through the day, the ban-list loader; each row once', () => {
    const plan = jobsCardPlan(rows, {health: HEALTH});
    expect(plan.map((p) => p.id)).toEqual(['needs', 'chain', 'other', 'ban']);
    expect(plan[0]).toMatchObject({urgency: 'act'});
    const shown = plan.flatMap((p) => (p.rows || []).map((r) => r.key));
    expect(new Set(shown).size).toBe(shown.length);
    expect(shown.length).toBe(rows.length);
    expect(plan[1].ended).toEqual({at: '16:10', text: expect.stringMatching(/^Chain ended .* · The machine can close at about 16:20\.$/)});
    expect(jobsCardPlan(rows.filter((r) => r.level === 'info'), {health: HEALTH})[0].id).toBe('chain');
  });
  // T-2532 (owner 31 Oct, "rows of sentences"): the row is a glance (dot, name, state); its sentence (what failed, what to
  // do) is the tooltip and the drawer opens the full record (last run, duration, next run). Old code: the row carried
  // "took 76 min · next: Mon 2 Nov, after the close" and the what-to-do sentence on the card face.
  it('a row shows dot level, name and state; the what-to-do sentence and the times are in its record (the drawer)', () => {
    const fail = rows[0];
    const html = renderToStaticMarkup(jobRowsBody({id: 'needs', title: 'Needs a look', rows: [fail]}));
    expect(html).toContain('data-level="act"');
    expect(html).toMatch(/>Failed<\/b>/);
    expect(html).toMatch(/title="[^"]*What to do: Nothing to do yet[^"]*" aria-haspopup="dialog"/);
    expect(html).not.toMatch(/>[^<]*(What to do|next: |took )[^<]*</);
    expect(renderToStaticMarkup(<JobRecord row={fail} />)).toContain('18:30 (retry)');
    const okRow = rows.find((r) => r.key === 'aiad-news');
    const ok = renderToStaticMarkup(jobRowsBody({id: 'other', title: 'Through the day', rows: [okRow]}));
    expect(ok).toMatch(/>Succeeded<\/b>/);
    expect(ok).not.toContain('What to do');
    const rec = renderToStaticMarkup(<JobRecord row={okRow} />);
    expect(rec).toContain('Every 15 min');
    expect(rec).toContain('Recorded runs · 1');
    expect(rec).toContain('4.2 s');
    expect(rec).toContain('30 Oct, 18:00');
  });
  it('the after-close card ends with when the chain ended, its sentence one click away', () => {
    const plan = jobsCardPlan(rows, {health: HEALTH});
    const html = renderToStaticMarkup(jobRowsBody(plan[1]));
    expect(html).toMatch(/title="Chain ended [^"]*The machine can close at about 16:20\."[^>]*>.*>Chain ended<\/span><b[^>]*>16:10<\/b>/);
  });
});
