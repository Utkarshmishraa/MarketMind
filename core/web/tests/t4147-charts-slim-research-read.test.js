// T-4147 (19 Nov 2026 triage: Charts downloaded the whole 4.9 MB research-loop answer for one list): the Charts rail's
// "Research signals" reads its own slim route, which carries only the `research_rules` block's session and fired signals.
// Fails on the old code: the rail used researchLoopQuery (GET /api/ideas/research-loop). Mocked read; no network, no clock.
import {describe, expect, it, vi} from 'vitest';

const calls = [];
vi.mock('@/lib/get-json', () => ({getJson: (url) => { calls.push(url); return Promise.resolve({research_rules: {state: 'OK', fired: []}}); }}));
vi.mock('@/lib/backend-transport', () => ({ideasBaseUrl: () => ''}));

import {researchFiredQuery, researchLoopQuery} from '../components/backtesting/research-loop-read.js';
import {RESEARCH_FIRED_PATH, RESEARCH_LOOP_PATH} from '../components/backtesting/research-loop.js';
import {researchFiredSection} from '../lib/chart-evening-lists.js';

describe('Charts research signals read', () => {
  it('has its own slim path and query key, apart from the whole research-loop answer', async () => {
    expect(RESEARCH_FIRED_PATH).toBe('/api/ideas/research-loop?only=fired');
    expect(researchFiredQuery().queryKey).toEqual(['orchestrator', RESEARCH_FIRED_PATH]);
    expect(researchFiredQuery().queryKey).not.toEqual(researchLoopQuery().queryKey);
    await researchFiredQuery().queryFn();
    expect(calls).toEqual([RESEARCH_FIRED_PATH]);
  });

  it('the rail builds its rows from the slim answer exactly as from the whole one', () => {
    const fired = [{rule: 'BULL_FLAG', title: 'Bull and bear flags', symbol: 'TCS', side: 'long', level: 4120.5, tier: 'SMALL EDGE'}];
    const slim = {research_rules: {state: 'OK', session: '2026-11-06', fired}};
    const whole = {status: 'OK', research_rules: {...slim.research_rules, rules: [{name: 'BULL_FLAG'}], market_cells: []}};
    expect(researchFiredSection(slim).items).toEqual(researchFiredSection(whole).items);
    expect(researchFiredSection(slim).items).toHaveLength(1);
  });
});
