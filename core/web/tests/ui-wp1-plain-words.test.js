// UI refinement X9 / X10 (review of 16 Nov 2026): scenario codes, family keys, run ids, job names, GTT states, model ids
// and ISO dates on screen. One display-name map (lib/plain-words.ts displayName and its kinds), one day format
// (lib/ist-format.js dayWords / dayRange / isoDaysInWords) and one guard list (SCREEN_GUARD). Fails on the old code:
// none of these existed.
import {describe, expect, it} from 'vitest';
import {displayName, familyName, gttWords, jobName, modelName, runTitle, scenarioName, screenGuardHits, taskName} from '../lib/plain-words';
import {dayRange, dayWords, isoDaysInWords} from '../lib/ist-format.js';

describe('UI refinement X10: one display-name map', () => {
  it('scenario codes become plain names; the server name is the fallback', () => {
    expect(scenarioName('S1')).toBe('Bearish trend day');
    expect(scenarioName('s2a')).toBe('Pullback short in a rising market');
    expect(scenarioName('X9', 'New rule (draft)')).toBe('New rule');
    expect(displayName('scenario', 'B1')).toBe('Uptrend rule');
  });

  it('family keys become plain names', () => {
    expect(familyName('Trial banknifty st30 · CE')).toBe('BANKNIFTY Supertrend 30 min, call (trial)');
    expect(familyName('trial_nifty_orb60')).toBe('NIFTY 60-min opening range (trial)');
    expect(familyName('Trial nifty gapdown go')).toBe('NIFTY Gap-down follow-through (trial)');
    expect(familyName('S03 vol compression')).toBe('Volatility compression');
    expect(familyName('Scenario s3')).toBe('Bearish breakdown');
    expect(familyName('My dema 10 20 15 breakdown')).toBe('My DEMA 10 / 20 / 15 breakdown');
    expect(familyName('STAGED_BREAKOUT')).toBe('Staged breakout');
  });

  it('jobs, GTT states, AI tasks and models in words', () => {
    expect(jobName('After-close: bar parity')).toBe('After-close: Price bars check');
    expect(jobName('scheduler-second_opinion_retrain')).toBe('AI second opinion retraining');
    expect(jobName('After-close: fo_bhavcopy_fetch')).toBe('After-close: F&O daily price file fetch');
    expect(jobName('After-close: something new')).toBe('After-close: Something new');
    expect(gttWords('no_matching_active_exit')).toBe('No Kite GTT exit found for this position');
    expect(taskName('market pullback read')).toBe('Pullback read');
    expect(taskName('knowledge/search')).toBe('Library searches');
    expect(modelName('qwen3:8b')).toBe('Qwen 3 (8B) · on this PC');
  });

  it('run ids become a title and a day', () => {
    expect(runTitle('tuning-loop-20261111T195202Z')).toBe('Tuning loop · Wed 11 Nov');
    expect(runTitle('router-parity-2026-11-10')).toBe('Router parity · Tue 10 Nov');
    expect(runTitle('lane-qualification-3of4-adx20')).toBe('Lane qualification, 3 of 4, ADX 20');
    expect(runTitle('lane-matrix-matrix14')).toBe('Lane matrix 14');
  });

  it('the guard list names what never reaches a screen', () => {
    const names = t => screenGuardHits(t).map(h => h.name);
    expect(names('See T-3584 in core/broker/src/services/kite.py')).toEqual(expect.arrayContaining(['internal code, ticket id or API path', 'source file path', 'repository path']));
    expect(names('GTT no_matching_active_exit')).toContain('internal code, ticket id or API path');
    expect(names('S1 today 0 of 2')).toContain('scenario code');
    expect(names('refreshed 2026-11-07')).toContain('ISO date');
    expect(names('tuning-loop-20261111T195202Z')).toContain('run stamp');
    expect(names('Trial nifty orb60')).toContain('family key');
    expect(screenGuardHits('Bearish trend day · 0 of 2 alerts · Fri 13 Nov · NIFTY 25200 Call · target 1')).toEqual([]);
  });
});

describe('UI refinement X9: one day format', () => {
  it('a session day is that IST day in words', () => {
    expect(dayWords('2026-11-13')).toBe('Fri 13 Nov');
    expect(dayWords('2026-11-17')).toBe('Tue 17 Nov');
    expect(dayRange('2026-11-01', '2026-11-16')).toBe('1–16 Nov');
    expect(dayRange('2026-10-28', '2026-11-03')).toBe('28 Oct – 3 Nov');
    expect(isoDaysInWords('Saved reports · refreshed 2026-11-07')).toBe('Saved reports · refreshed Sat 7 Nov');
    expect(isoDaysInWords('built 2026-11-13T10:00:00Z')).toBe('built Fri 13 Nov');
  });
});
