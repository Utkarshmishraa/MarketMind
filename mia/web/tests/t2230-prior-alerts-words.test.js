// T-2230 (live 29 Oct, Desk 'Previous session'): the line read "Critical · Plan Exit Reached · PLAN_EXIT_REACHED ·
// RELIANCE26NOV1200CE (personal)" and then the same title again (name and summary are one text), and TATAELXSI NOV
// 3800 CE, entered at 125.05 and then withdrawn, read "Result: Open". Now: the event in words, the contract's display
// name once, and the idea's own end. Fails on the old code (no model; raw codes, the repeat and "Open"). Live shapes of
// GET /alerts/history and /session-outcomes, SIMULATED ids; no clock involved.
import {describe, expect, it} from 'vitest';
import {alertLine, resultText} from '../components/desk/prior-alerts-model.js';
import {screenTokens} from '../lib/ui-core/plain-words.js';

const PERSONAL = {event_id: 'e1', tier: 'critical', event_type: 'PLAN_EXIT_REACHED', category: 'PERSONAL_TRADE', symbol: 'RELIANCE',
  tradingsymbol: 'RELIANCE26NOV1200CE', name: 'PLAN_EXIT_REACHED · RELIANCE26NOV1200CE (personal)',
  summary: 'PLAN_EXIT_REACHED · RELIANCE26NOV1200CE (personal)', idea_id: ''};
const IDEA = {event_id: 'e2', tier: 'info', event_type: 'IDEA_WITHDRAWN', category: 'OPTION_IDEA', symbol: 'TATAELXSI',
  tradingsymbol: '', name: 'WITHDRAWN · TATAELXSI NOV 3800 CE', summary: 'WITHDRAWN · TATAELXSI NOV 3800 CE', idea_id: 'i-sim-1'};

describe('T-2230 Earlier alerts lines in words', () => {
  it('a personal plan-exit alert: event words, display name once, no raw code', () => {
    const l = alertLine(PERSONAL);
    expect(l).toMatchObject({tier: 'Critical', event: 'Plan exit reached', contract: 'RELIANCE NOV 1200 CE', own: true, summary: ''});
    expect(screenTokens(`${l.tier} · ${l.event} · ${l.contract}`)).toEqual([]);
  });
  it('an idea alert keeps its contract from the name, and its title is not printed twice', () => {
    expect(alertLine(IDEA)).toMatchObject({event: 'Idea withdrawn', contract: 'TATAELXSI NOV 3800 CE', own: false, summary: ''});
    expect(alertLine({...IDEA, summary: 'replaced by TATAELXSI NOV 3850 CE after a levels correction'}).summary)
      .toBe('replaced by TATAELXSI NOV 3850 CE after a levels correction');
  });
  it('a withdrawn idea reads its real end, never "Open"', () => {
    const entered = [{idea_id: 'i-sim-1', status: 'WITHDRAWN', outcome: 'OPEN', entry: 125.05, r_multiple: null, net_rupees_1_lot: null}];
    expect(resultText(IDEA, entered, false)).toBe('Withdrawn after entry at ₹125.05 · no exit recorded');
    expect(resultText(IDEA, [{idea_id: 'i-sim-1', status: 'WITHDRAWN', outcome: 'NOT_ENTERED'}], false)).toBe('Withdrawn before entry');
    expect(resultText(IDEA, [{idea_id: 'i-sim-1', status: 'CANCELLED', outcome: 'NOT_ENTERED'}], false)).toBe('Cancelled before entry');
    expect(resultText(IDEA, [{idea_id: 'i-sim-1', status: 'ACTIVE', outcome: 'OPEN'}], false)).toBe('Still open');
    expect(resultText(IDEA, [{idea_id: 'i-sim-1', status: 'CLOSED', outcome: 'T1_BEFORE_STOP', r_multiple: 1.234, net_rupees_1_lot: 2450}], false))
      .toMatch(/^Target 1 before the stop · .*1\.23.* · ₹2,450 net per lot$/);
    expect(resultText(PERSONAL, [], false)).toBe('No linked result');
    expect(resultText(IDEA, null, true)).toBe('Result unavailable');
  });
});
