// T-2977 (web part of T-2874 / T-2872): the Backtest page shows each family row's horizon (row.horizon, config) and the
// study evidence (attempted trials, yearly budget, holdouts already read: warning only, never a gate) the server sends
// on GET /api/ideas/backtest/families since 5 Nov, in plain words. Before it the page dropped both. Fixture reads, no
// clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('@/hooks/useBacktest', () => ({useBacktestFamilies: () => globalThis.__families}));
vi.mock('@/components/backtesting/IdeaTypeStages', () => ({useIdeaTypeStagesCard: () => null}));
vi.mock('@/components/ui', () => ({
  Chip: ({children, tone}) => <b data-chip={tone}>{children}</b>,
  useDrawer: () => ({open: vi.fn(), close: vi.fn(), openId: null}),
  useNow: () => Date.parse('2026-11-05T18:00:00+05:30'),
  PageLayout: ({cards, top}) => <div>{top}
    {(cards || []).map(c => <section key={c.id} data-card={c.id}>{c.title}{c.state === 'na' ? `NA:${c.reason}` : c.body}{c.footer}</section>)}
  </div>,
}));

import {familyRows, horizonText, studyEvidenceRows} from '../components/backtesting/families-board';
import {BacktestFamilies} from '../components/backtesting/BacktestScreens';

const fam = (family, side, horizon) => ({family, side, trades: 500, cells: 2, expectancy_rs: 10, t1_rate: 0.5,
  from_session: '2016-10-18', to_session: '2024-04-23', certification: 'NOT_CERTIFIED', examples: {wins: [], losses: []},
  by_regime: [], recent: {}, horizon});
const SAME_DAY = {state: 'OK', label: 'SAME_DAY_PLAN_EXIT', sessions: 1, idea_horizon: 'OPTION', basis: 'validation.yaml'};
const FLASH = {state: 'OK', label: '5_SESSIONS', sessions: 5, idea_horizon: 'FLASH', basis: 'ideas.yaml',
  follow_up: {idea_horizon: 'SHORT_TERM', sessions: 20}};
const EVIDENCE = {state: 'OK', attempted_trials: 1234, holdouts_spent: 3, note: 'warning only: never a gate',
  years: [{year: '2025', trials: 40, families: 2, budget: 100, over_budget_families: 0},
    {year: '2026', trials: 260, families: 4, budget: 200, over_budget_families: 1}]};
const BODY = {state: 'OK', run: {finished_at: '2026-11-05T17:15:09Z'}, freshness: {state: 'CURRENT', stale: false, covered_through: '2026-11-05'},
  recent: {state: 'OK'}, families: [fam('STAGED_BREAKOUT', 'CE', SAME_DAY), fam('BREAKOUT', 'BUY', FLASH)], study_evidence: EVIDENCE};

describe('each family row says how long its trades are held', () => {
  it('names the same-day plan exit, a stock idea with its follow-up, and an unreadable config', () => {
    expect(horizonText(SAME_DAY)).toEqual({short: 'Same day', text: expect.stringMatching(/flat by the plan exit/)});
    expect(horizonText(FLASH).short).toBe('Up to 5 sessions');
    expect(horizonText(FLASH).text).toMatch(/Short Term follow-up is held up to 20 sessions/);
    expect(horizonText({state: 'OK', label: '1_SESSIONS', sessions: 1, idea_horizon: 'INTRADAY'}).short).toBe('Same day');
    expect(horizonText({state: 'UNAVAILABLE', reason: 'horizon config unreadable (KeyError)'}))
      .toEqual({short: 'Hold not known', text: expect.stringMatching(/KeyError/)});
    expect(horizonText(undefined)).toBeNull();
  });
  it('the ranked rows carry it', () => {
    const rows = familyRows(BODY);
    expect(Object.fromEntries(rows.map(r => [r.key, r.horizon?.short])))
      .toEqual({'STAGED_BREAKOUT-CE': 'Same day', 'BREAKOUT-BUY': 'Up to 5 sessions'});
  });
});

describe('the study evidence in plain words, warning only', () => {
  it('trials tried, the newest year against its budget, holdouts read', () => {
    const rows = studyEvidenceRows(BODY);
    expect(rows.map(r => [r.key, r.value])).toEqual([['trials', '1,234'], ['budget', '260 tried; plan was 200'], ['holdouts', '3']]);
    expect(rows.find(r => r.key === 'budget').sentence).toMatch(/1 idea type is past its share/);
    // T-3041: under the plan it reads as a share; above it never as a fraction above 100%
    const under = studyEvidenceRows({study_evidence: {state: 'OK', attempted_trials: 120, holdouts_spent: 0, years: [{year: '2026', trials: 120, families: 4, budget: 200, over_budget_families: 0}]}});
    expect(under.find(r => r.key === 'budget')).toMatchObject({value: '120 of 200 planned', level: undefined});
    for (const r of rows) expect(r.sentence).toMatch(/Warning only, never a gate/);
  });
  it('an unreadable record is said so, and an answer without it shows nothing', () => {
    expect(studyEvidenceRows({study_evidence: {state: 'UNAVAILABLE', reason: 'trial ledger unreadable (OSError)'}})[0].sentence)
      .toMatch(/could not be read: trial ledger unreadable/);
    expect(studyEvidenceRows({})).toBeNull();
  });
});

describe('the Backtest page shows both', () => {
  it('renders the horizon on each row and the study evidence card', () => {
    globalThis.__families = {data: BODY, isError: false, status: 'success'};
    const html = renderToStaticMarkup(<BacktestFamilies />);
    expect(html).toContain('data-testid="family-horizon"');
    expect(html).toContain('Same day');
    expect(html).toContain('Up to 5 sessions');
    expect(html).toContain('data-card="studyevidence"');
    expect(html).toContain('How much was tried');
    expect(html).toContain('260 tried; plan was 200');
    expect(html).toContain('Warning only, never a gate');
  });
});
