// T-3420 (owner 12 Nov 2026 23:00): the system's shadow GTT plan beside your own on Trades. The open trade file shows a
// "System GTT plan" block (each lot leg's stop and target, the stop now, your own GTT, what it would have done) and a
// "You vs system" line; a closed trade shows You vs system; History has a "System GTT plan vs you" card per day. Every
// figure is the trades service's (core/trades/gtt_plan.py). Fails on the old code: no GttPlan component, no block, no
// card. Fixed SIMULATED data, static render, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {renderWithQuery} from './support/render-query.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {GttDays, GttPlanBlock, VsLine, lotState, yoursText} = await import('../components/trades/GttPlan.jsx');
const {TradesView} = await import('../components/trades/TradesPage.jsx');

const NOW = Date.parse('2026-11-13T10:30:00+05:30');
const PLAN = {label: 'System plan, shadow only: MarketMind places no GTT and no order', trail_stop: 100, initial_stop: 80,
  lots: [
    {n: 1, lots: 1, quantity: 75, target_name: 'T1', target: 120, stop: 80, state: 'EXITED',
      exit: {at: '2026-11-13T04:35:00+00:00', price: 120.5, how: 'TARGET', net: 1517.5}},
    {n: 2, lots: 2, quantity: 150, target_name: 'T2', target: 140, stop: 100, state: 'OPEN', exit: null},
    {n: 3, lots: 1, quantity: 75, target_name: 'T3', target: 160, stop: 100, state: 'NOT_PLACED', reason: 'the price 165 is not between the stop and the target', exit: null}],
  events: [{kind: 'WOULD_PLACE', at: '2026-11-13T04:00:00+00:00', text: 'Lot 1: stop 80 / T1 120'},
    {kind: 'WOULD_MODIFY', at: '2026-11-13T04:20:00+00:00', text: 'Stop 80 → 100 on 2 open lots (best price 120.5)'}],
  yours: {word: 'set', stops: [85], targets: [130], count: 1},
  vs: {state: 'ok', you: {exit_price: null, net: 900, open: true}, system: {exit_price: 110.25, net: 1400, open_lots: 1},
    difference: 500, word: 'system better', help: 'After charges.'}};

describe('T-3420 the system GTT plan on an open trade', () => {
  it('lists each lot leg with its stop, target and state, the stop now and your own GTT', () => {
    const html = renderToStaticMarkup(<GttPlanBlock plan={PLAN} now={NOW} />);
    expect(html).toContain('System GTT plan');
    expect(html).toContain('shadow');
    expect(html).toMatch(/data-testid="gtt-trail-stop">100\.00/);
    expect(html).toContain('stop 85.00 · target 130.00');
    expect(html).toContain('T2 · 2 lots');
    expect(html).toContain('not placed');
    expect(html).toContain('What the system would have done (2)');
    expect(lotState(PLAN.lots[0], NOW)).toBe('T1 120.50 · 10:05');
    expect(lotState(PLAN.lots[1], NOW)).toBe('waiting');
  });

  it('says You vs system with both exits, both nets and the difference', () => {
    const html = renderToStaticMarkup(<VsLine vs={PLAN.vs} />);
    expect(html).toMatch(/gtt-vs-you">open · /);
    expect(html).toMatch(/gtt-vs-system">110\.25 · /);
    expect(html).toContain('1 open');
    expect(html).toContain('system better');
    expect(renderToStaticMarkup(<VsLine vs={{state: 'unknown', help: 'No price yet'}} />)).toContain('not known');
  });

  // T-3876: the shadow trail is named "Shadow stop" (was "Stop now", read as a second stop) and the stop in force stands beside it
  it('names the shadow stop and shows the stop in force beside it', () => {
    const html = renderToStaticMarkup(<GttPlanBlock plan={{...PLAN, stop_in_force: 92}} now={NOW} />);
    expect(html).toContain('Shadow stop');
    expect(html).not.toContain('Stop now');
    expect(html).toMatch(/data-testid="gtt-stop-in-force">92\.00/);
    expect(renderToStaticMarkup(<GttPlanBlock plan={PLAN} now={NOW} />)).not.toContain('gtt-stop-in-force');
  });

  it('your own GTT in words', () => {
    expect(yoursText({word: 'none'})).toBe('none set');
    expect(yoursText({word: 'not read'})).toBe('not read');
    expect(yoursText(null)).toBe('not read');
  });

  it('draws nothing for a leg with no plan (another account, no rule levels)', () => {
    expect(renderToStaticMarkup(<GttPlanBlock plan={null} now={NOW} />)).toBe('');
  });
});

describe('T-3420 History: System GTT plan vs you per day', () => {
  const PART = {state: 'ok', days: [{day: '2026-11-12', legs: 2, you: 50, system: 70, unknown: 0, difference: 20, word: 'system better'}]};

  it('one row per day with your net, the system net and the difference', () => {
    const html = renderToStaticMarkup(<GttDays part={PART} />);
    expect(html).toContain('Thu 12 Nov');
    expect((html.match(/data-testid="gtt-day"/g) || []).length).toBe(1);
    expect(html).toContain('system better');
    expect(renderToStaticMarkup(<GttDays part={{state: 'ok', days: []}} />)).toContain('No closed trade with a system plan yet');
  });

  it('is a card on History', () => {
    const view = {rev: 'g1', builtAt: '2026-11-13T10:00:00+05:30', parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []}, gtt: PART}};
    const html = renderWithQuery(<TradesView tab="history" view={view} loading={false} error="" now={NOW}
      selectedId={null} onSelect={() => {}} onSync={() => {}} syncing={false} syncMsg="" />);
    expect(html).toContain('System GTT plan vs you');
    expect(html).toContain('data-testid="gtt-days"');
  });
});
