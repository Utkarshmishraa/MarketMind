import {describe, expect, it} from 'vitest';
import {MEASURES, kindWords, reliabilityCard, secs} from '../components/system/reliability-model';
import {internalTokens} from '../lib/ui-core/plain-words.js';

// T-2443 System › Health "Daily reliability": the card model turns GET /api/ideas/operations/reliability (SIMULATED bodies
// shaped like core/orchestrator/reliability_day.py's answer, Thu 29 Oct 2026) into plain lines. Before T-2443 the card
// only said "Not recorded yet" whatever the stack recorded.
const measured = () => ({
  schema: 'mm.reliability_day.v1', day: '2026-10-29', computed_at: '2026-10-29T07:30:00+00:00',
  measures: [
    {id: 'freshness', status: 'measured', level: 'watch', limit_seconds: 60, moments: 7, old: 2, no_time: 1,
      by_hour: [{hour: '09', moments: 4, old: 2, no_time: 0}, {hour: '10', moments: 2, old: 0, no_time: 1}, {hour: '11', moments: 1, old: 0, no_time: 0}],
      bars: {status: 'measured', cards: 4, no_bar_time: 1, p50_s: 42, p95_s: 300, max_s: 300}},
    {id: 'alerts', status: 'measured', level: 'info', within_seconds: 60, firings: 4, withdrawn: 1,
      withdrawn_examples: [{kind: 'ENTRY', symbol: 'PRESTIGE', seconds: 20}], repeat_firings: 1, repeat_setups: 1,
      repeat_examples: [{kind: 'LIQUIDITY_WORSENED', symbol: 'TCS', firings: 2}]},
    {id: 'capture', status: 'measured', level: 'watch', expected_minutes: 225, gap_minutes: 2,
      datasets: [{name: 'NIFTY option chain', minutes: 220, expected: 225, share: 0.9778}, {name: 'Index prices', minutes: 223, expected: 225, share: 0.9911}],
      gaps: [{from: '10:12', to: '10:13', minutes: 2, reason: 'market-data restarted'}],
      engine: {status: 'measured', expected_minutes: 225, tick_minutes: 221, bar_minutes: 220, quiet_runs: 2,
        quiet: [{from: '10:00', to: '10:02', minutes: 3}, {from: '11:30', to: '11:30', minutes: 1}]}},
    {id: 'deploys', status: 'not_available', level: 'info', stack_restarts: 2, last_deploy: {kind: 'deploy', sha: 'd4127a602', at: '2026-10-29T10:41:54+00:00'}},
    {id: 'restart_latency', status: 'measured', level: 'watch', restarts: 1, after_seconds: 300, services: [
      {service: 'ideas', restarts: 1, after: {reads: 6, p50_ms: 2002, p95_ms: 2005, first_ms: 2000}, steady: {reads: 20, p50_ms: 100, p95_ms: 100}, budget_ms: 500, over_budget: true}]},
  ],
});
const byId = card => Object.fromEntries(card.lines.map(l => [l.id, l]));
const allText = card => [card.headline, ...card.lines.flatMap(l => [l.text, l.todo || '', ...l.notes])].join(' ');

describe('T-2443 daily reliability card', () => {
  it('says each measured number in plain words, watch where a configured limit is crossed', () => {
    const card = reliabilityCard(measured());
    expect(card.lines.map(l => l.id)).toEqual(MEASURES.map(m => m[0]));
    expect(card.level).toBe('watch');
    expect(card.headline).toBe('Thu 29 Oct: 3 numbers to watch (data age at decision time, minutes of the session recorded, reads just after a restart).');
    const l = byId(card);
    expect(l.freshness.text).toBe('2 of 7 decision moments (29%) used a quote older than 60 s. 1 had no quote time at all.');
    expect(l.freshness.notes[0]).toBe('Worst hour: 09:00–10:00, 2 of 4 late.');
    // T-2457: the bar age at decision is measured now (fails on the old 'not recorded yet' note)
    expect(l.freshness.notes.at(-1)).toBe('Bar age at decision time: half the cards within 42.0 s of their bar’s close, 95% within 300.0 s, the oldest 300.0 s (3 cards).');
    expect(l.alerts).toMatchObject({level: 'info', text: '4 alerts fired; 1 withdrawn within 60 s; 1 repeat firing of the same setup.'});
    expect(l.alerts.notes).toContain('Withdrawn: PRESTIGE (entry) after 20 s.');
    expect(l.alerts.notes).toContain('Repeated: TCS liquidity worsened fired 2 times.');
    expect(l.capture.text).toBe('Lowest: NIFTY option chain, 220 of 225 session minutes (98%). 2 minutes not recorded, labelled: 10:12–10:13 (market-data restarted).');
    // T-2457: the collector's ticks and bars per session minute (fails on the old 'not recorded yet' note)
    expect(l.capture.notes.at(-1)).toBe('Live ticks in 221 of 225 session minutes, closed bars in 220. No tick: 10:00–10:02, 11:30.');
    expect(l.deploys.text).toMatch(/^Not available here: deploys, rollbacks, hotfixes and minutes off the last good build/);
    expect(l.deploys.notes[0]).toMatch(/the whole app restarted 2 times this day/);
    expect(l.deploys.notes[1]).toBe('The last deploy finished Thu 29 Oct at 16:11.');
    expect(l.restart_latency.text).toBe('1 restart this day. Slow after a restart: ideas.');
    expect(l.restart_latency.notes[0]).toBe('ideas: 95% of reads within 2.0 s just after a restart (6 reads, the first 2.0 s) vs 0.10 s the rest of the day; limit 0.50 s.');
    for (const x of card.lines.filter(x => x.level === 'watch')) expect(x.todo, x.id).toMatch(/\w/);
  });

  it('T-3809: restarts from deploys apart from unplanned ones, and why alerts were withdrawn', () => {
    // System page 17 Nov: "app restarts 9, service restarts 25" for 16 Nov; every one was a deploy
    const body = measured();
    body.measures[3] = {id: 'deploys', status: 'measured', level: 'info', stack_restarts: 9, stack_deploys: 9, rollbacks: 0,
      service_deploys: {client: 3, ideas: 2}, unplanned_stack_restarts: 0};
    body.measures[4] = {...body.measures[4], unplanned: 0, services: body.measures[4].services.map(s => ({...s, deploys: 1, unplanned: 0}))};
    body.measures[1] = {...body.measures[1], withdrawn_by_reason: [{kind: 'TARGET_APPROACHING', reason: 'CONDITION_CLEARED', count: 9}]};
    const card = reliabilityCard(body);
    const l = byId(card);
    expect(l.deploys.text).toBe('9 whole-app restarts this day: 9 deploys, none unplanned.');
    expect(l.deploys.notes[0]).toBe('One-service deploys: client 3, ideas 2.');
    expect(l.restart_latency.text).toContain('1 restart this day. All from deploys.');
    const tiles = Object.fromEntries(card.tiles.map(t => [t.id, t]));
    expect([tiles.deploys.value, tiles.deploys.label]).toEqual(['9', 'app restarts that day · all deploys']);
    expect(tiles.restart_latency.label).toBe('service restarts that day · all deploys · 1 slow just after');
    expect(l.alerts.notes[0]).toMatch(/^Why withdrawn: 9 /);
    expect(l.alerts.notes[0]).toContain('condition cleared');
    body.measures[3] = {...body.measures[3], stack_restarts: 10, unplanned_stack_restarts: 1, level: 'watch'};
    const again = byId(reliabilityCard(body));
    expect(again.deploys.level).toBe('watch');
    expect(again.deploys.text).toBe('10 whole-app restarts this day: 9 deploys, 1 not from a deploy.');
  });

  it('T-2599: the restarts tile says what it counts, and the slow services by their service names', () => {
    const tile = reliabilityCard(measured()).tiles.find(t => t.id === 'restart_latency');
    expect(tile).toMatchObject({value: '1', label: 'service restarts that day · 1 slow just after'});
    const calm = measured();
    calm.measures[4].services[0].over_budget = false;
    expect(reliabilityCard(calm).tiles.find(t => t.id === 'restart_latency').label).toBe('service restarts that day');
  });

  it('shows no internal code, commit id or raw status word', () => {
    expect(internalTokens(allText(reliabilityCard(measured())))).toEqual([]);
    expect(allText(reliabilityCard(measured()))).not.toMatch(/d4127a6|LIQUIDITY_WORSENED|not_available|_/);
  });

  it('is information only on a calm day, and says what is not measured instead of a number', () => {
    const body = measured();
    body.measures[0] = {id: 'freshness', status: 'measured', limit_seconds: 60, moments: 0, old: 0, no_time: 0, by_hour: []};
    body.measures[2] = {id: 'capture', status: 'no_session', why: 'market holiday'};
    body.measures[4] = {id: 'restart_latency', status: 'measured', restarts: 0, services: []};
    const card = reliabilityCard(body);
    expect(card).toMatchObject({level: 'info', word: 'Fine', headline: 'Thu 29 Oct: no number needs a look.'});
    const l = byId(card);
    expect(l.freshness.text).toBe('No Ready card or quote-based alert yet this session.');
    expect(l.capture.text).toBe('No market session on this day (market holiday).');
    expect(l.restart_latency.text).toBe('No service restarted this day.');
  });

  it('says a failed read or an unreadable store plainly, never as fine', () => {
    expect(reliabilityCard(undefined, {failed: true})).toMatchObject({level: 'watch', word: 'Could not check'});
    expect(reliabilityCard(undefined).headline).toBe('Reading today’s numbers…');
    const body = measured();
    body.measures[2] = {id: 'capture', status: 'error', why: 'market-data did not answer (ConnectError)'};
    body.measures[0] = {id: 'freshness', status: 'not_measured'};
    const l = byId(reliabilityCard(body));
    expect(l.capture).toMatchObject({level: 'watch', text: 'Could not check: market-data did not answer (ConnectError).'});
    expect(l.freshness.text).toMatch(/^Not recorded yet/);
  });

  it('formats kinds and times for people', () => {
    expect(kindWords('PLAN_EXIT_OVERDUE')).toBe('plan exit overdue');
    expect(secs(2000)).toBe('2.0 s');
    expect(secs(120)).toBe('0.12 s');
  });
});
