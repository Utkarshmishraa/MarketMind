// T-2733: Backtest > Idea types' Research loop card from GET /api/ideas/research-loop (core/ideas/research_loop.py).
// Fixture answers (RESEARCH / SIMULATED shapes), no clock, no pixels: the card says last night's steps, the report and the
// drift flags; candidates show what changes, the expected benefit with its uncertainty and the reasons to reject; Approve
// / Reject / Roll back show for the owner on this PC only and post to the owner routes; a refusal is said in the
// server's words. Fails on the old page: it had no research loop card.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

let pc = true;
vi.mock('@/lib/app-access', () => ({useOnThisPc: () => pc}));
vi.mock('@tanstack/react-query', () => ({useQuery: () => globalThis.__rl}));
vi.mock('@/components/ui', () => ({Chip: ({children}) => <b>{children}</b>}));

import {approvePath, changeWords, researchLoopModel, rollbackPath} from '../components/backtesting/research-loop';
import {postAction, useResearchLoopCard} from '../components/backtesting/ResearchLoop';

const BODY = {
  status: 'OK', session: '2026-11-04', live_cards: 'Live cards still use the config files.', owner_only: 'Owner only.',
  steps: [{name: 'search', state: 'DONE'}, {name: 'drift', state: 'DONE'}, {name: 'report', state: 'DONE'}],
  report: {lines: ['3 idea types on paper; 0 proven (ready to take), the rest watch only.']},
  drift: {headline: '1 idea group(s) live differ', rows: [
    {significant: true, sentence: 'Staged breakdown PE: live paper -0.40 R per idea over 42 ideas; ... larger than chance explains'},
    {significant: false, sentence: 'quiet row'}]},
  candidates: [
    {candidate_id: 'a'.repeat(16), family: 'STAGED_BREAKDOWN', side: 'PE', status: 'CANDIDATE', changed: {t1_r: 1.5, earliest_min: 15},
      expected: {objective_r: 0.05, baseline_r: -0.08, benefit_r: 0.13},
      uncertainty: {fold_r: {f0: 0.1, f1: -0.02}, positive_share: 0.5, n_test: 640, dsr: 0.41, attempts_total: 240},
      reasons_to_reject: ['Modelled option prices, not real option quotes.']},
    {candidate_id: 'b'.repeat(16), family: 'STAGED_BREAKOUT', side: 'CE', status: 'REJECTED', changed: {market: 3}, expected: {}, uncertainty: {}}],
  configs: [{family: 'STAGED_BREAKOUT', side: 'CE', version: 2, action: 'APPROVED', set_at: '2026-11-03T20:01:00+05:30',
    by: 'owner on this PC', can_roll_back: true, expected_r: 0.1,
    applies: {candidate_id: 'c'.repeat(16), changed: {own_trend: 2}},
    measured_live: {closed: 4, mean_net_r: null, sample: 'too few to judge (n=4, needs 30)'}}],
};

describe('T-2733 research loop card', () => {
  it('puts parameters in plain words', () => {
    expect(changeWords({t1_r: 1.5, earliest_min: 15})).toBe('first target at 1.5 R; no entry in the first 15 minutes');
    expect(changeWords({})).toBe('the rule in force');
  });

  it('models the night, the flagged drift only, candidates and versions', () => {
    const v = researchLoopModel(BODY);
    expect(v.state).toBe('ok');
    expect(v.night).toBe('Night of 2026-11-04: search done · drift done · report done');
    expect(v.drift).toEqual([BODY.drift.rows[0].sentence]);
    expect(v.waiting).toBe(1);
    const [c, rejected] = v.candidates;
    expect(c.benefit).toContain('Expected +0.13 R per trade');
    expect(c.uncertainty).toContain('Test years: +0.10 R, -0.02 R; positive in 50% of them; 640 test trades; deflated Sharpe 0.41; 240 variants');
    expect(c.canDecide).toBe(true);
    expect(rejected.canDecide).toBe(false);
    expect(v.configs[0]).toMatchObject({title: 'Staged breakout CE · version 2', applies: 'only with the stock\'s own trend', canRollBack: true});
    expect(v.configs[0].measured).toBe('Expected +0.10 R; live since: too few to judge (n=4, needs 30)');
    expect(researchLoopModel({status: 'UNAVAILABLE', reason: 'not run yet'})).toMatchObject({state: 'empty', reason: 'not run yet'});
    expect(researchLoopModel(undefined, true).state).toBe('na');
  });

  it('shows Approve / Reject / Roll back to the owner only', () => {
    globalThis.__rl = {data: BODY, isError: false, refetch: async () => {}};
    pc = true;
    const owner = renderToStaticMarkup(useResearchLoopCard().body);
    expect(owner).toContain('>Approve</button>');
    expect(owner).toContain('>Reject</button>');
    expect(owner).toContain('>Roll back</button>');
    expect(owner).toContain('Live cards still use the config files.');
    pc = false;
    const viewer = renderToStaticMarkup(useResearchLoopCard().body);
    expect(viewer).not.toContain('<button');
    expect(viewer).toContain('Modelled option prices');
    expect(useResearchLoopCard().urgency).toBe('watch');
    globalThis.__rl = {data: undefined, isError: false};
    expect(useResearchLoopCard()).toBe(null);
  });

  it('posts to the owner routes and says a refusal in the server\'s words', async () => {
    expect(approvePath('a'.repeat(16))).toBe(`/api/ideas/research-loop/candidates/${'a'.repeat(16)}/approve`);
    expect(rollbackPath('STAGED_BREAKOUT', 'CE')).toBe('/api/ideas/research-loop/configs/STAGED_BREAKOUT/CE/rollback');
    const calls = [];
    const refuse = async (url, init) => { calls.push([url, init.method]); return {ok: false, status: 403, json: async () => ({detail: 'View only from this device'})}; };
    await expect(postAction(approvePath('a'.repeat(16)), undefined, refuse)).rejects.toThrow('Not done: View only from this device');
    expect(calls[0][0]).toMatch(/\/api\/ideas\/research-loop\/candidates\/a{16}\/approve$/);
    expect(calls[0][1]).toBe('POST');
  });
});
