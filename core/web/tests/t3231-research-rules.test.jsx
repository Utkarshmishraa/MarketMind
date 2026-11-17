// T-3231 (owner 8 Nov 2026: every rule discussed scans the stocks daily in the backtest; tiers, not pass / fail): Backtest > Rules' "Research
// rules" card from the research-loop read's `research_rules` block (core/backtest/research_rules.py view), on a SIMULATED fixture read. Each line
// shows its tier (Proven / Small edge / No edge) with n, the after-cost mean and t; an edge sorts first; the fired-today list carries the tier and
// says RESEARCH, never an idea; a face row stays a glance (LAYOUT.glanceWords); no internal rule code is on the face. Fails on the old code: no card.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import {figures, lineLabel, lineWords, researchRulesModel} from '../components/backtesting/research-rules.js';

const F = vi.hoisted(() => ({body: null}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQuery: () => ({data: F.body, isError: false, refetch: () => {}})}));

const tier = (t, n, mean, tt, extra = {}) => ({tier: t, primary: {n, mean, t: tt}, forward: {n: 0}, neighbours_positive: '7/7', reasons: [], ...extra});
const BODY = {research_rules: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', session: '2026-11-09', minutes: 2.14, tries_counted: 2123,
  tier_basis: 'PROVEN: ... SMALL EDGE: ...', orders: 'none',
  rules: [
    {name: 'ORB_GROWW_NIFTY', title: 'NIFTY opening range first breakout, retest and reversal', state: 'OK', registered: '2026-11-08',
      tiers: {'BREAKOUT|30': tier('NO EDGE', 1821, 0.028, 1.9, {reasons: ['not t>=2']}), 'REVERSAL|60': tier('SMALL EDGE', 331, 0.066, 2.86),
        'F1 BREAKOUT|60 range>0.5% entry<12:00': tier('NO EDGE', 584, 0.073, 1.96)}},
    {name: 'FLAG_POLE', title: 'Bull and bear flag, day candles', state: 'OK', registered: '2026-11-08', tiers: {bull: tier('NO EDGE', 465, -0.154, -1.38)}},
    {name: 'CUP_HANDLE', title: 'Cup with handle', state: 'FAILED', reason: 'ValueError: bad hold'},
  ],
  fired: [{label: 'RESEARCH', rule: 'ORB_GROWW_NIFTY', title: 'NIFTY opening range', symbol: 'NIFTY 50', line: 'REVERSAL|60', side: 'short', level: 24310.5,
    stop: 24402, target: null, signal_day: '2026-11-09', entry_day: '2026-11-09', outcome: 'STOP', tier: 'SMALL EDGE', n: 331, mean_net_pct: 0.066, t: 2.86}]}};

const words = s => (String(s).match(/[A-Za-z0-9][^\s·]*/g) || []).length;

describe('T-3231 research rules card', () => {
  it('each line shows its tier, n, after-cost mean and t; an edge sorts first; a failed rule says so', () => {
    const v = researchRulesModel(BODY);
    expect(v.state).toBe('ok');
    expect(v.rows[0]).toMatchObject({label: 'ORB reversal 60-min', value: 'Small edge', level: 'watch'});
    expect(v.rows[0].sentence).toContain('n 331 · +0.07% a trade after costs · t 2.86');
    const failed = v.rows.find(r => r.value === 'Failed');
    expect(failed.sentence).toContain('bad hold');
    expect(v.rows.find(r => r.label === 'Bull flag').sentence).toContain('−0.15%');
    expect(v.night).toMatchObject({label: 'Last night', value: '1 edge found'});
    expect(v.night.sentence).toContain('2123 tries counted');
  });

  it('T-3256: a line graded over its no-signal control says the control mean and the edge; a control is no rule', () => {
    const body = {research_rules: {...BODY.research_rules, rules: [
      {name: 'XO_EMA_9_21_STOCKS', title: 'EMA 9 crosses EMA 21', state: 'OK', registered: '2026-11-08', tiers: {
        'day|long|TREND_UP': tier('NO EDGE', 4266, 1.222, 6.9, {graded_on: 'edge over control', control_mean_net_pct: 1.166, edge_over_control_pct: 0.056, edge_t: 0.3}),
        'day|short|RANGE': tier('NO EDGE', 900, -0.2, -1.1, {graded_on: 'raw mean', edge_over_control_pct: null})}},
      {name: 'CONTROL_EVERY3_STOCKS', title: 'No signal control', state: 'CONTROL', registered: '2026-11-08', tiers: {}}]}};
    const v = researchRulesModel(body);
    const [over, raw] = v.rows;
    expect(over.sentence).toContain('buying anyway made +1.17% a trade, so the rule adds +0.06% (t 0.30)');
    expect(raw.sentence).not.toContain('buying anyway');
    expect(v.night.sentence).toContain('1 rule in');
  });

  it('T-3433: each grade shows its gross edge against its cost; a line not scored yet is never graded', () => {
    const body = {research_rules: {...BODY.research_rules, coverage: {words: '12 of 40 registered lines scored; 28 not scored yet.'}, rules: [
      {name: 'ORB_GROWW_NIFTY', title: 'NIFTY opening range', state: 'OK', registered: '2026-11-08', tiers: {
        'BREAKOUT|30': tier('NO EDGE', 1821, 0.028, 1.9, {cost_words: 'gross +0.031 % a trade, cost 0.060 % (futures); the edge is eaten by costs'}),
        'RETEST|5': {tier: 'NOT SCORED YET', reasons: ['not scored yet']}}}]}};
    const v = researchRulesModel(body);
    const graded = v.rows.find(r => r.tier === 'NO EDGE');
    expect(graded.sentence).toContain('Gross +0.031 % a trade, cost 0.060 % (futures); the edge is eaten by costs.');
    const waiting = v.rows.find(r => r.tier === 'NOT SCORED YET');
    expect(waiting).toMatchObject({value: 'Not scored yet', level: 'info'});
    expect(waiting.sentence).toContain('not scored yet, so not graded');
    expect(v.rows[v.rows.length - 1]).toBe(waiting);
    expect(v.night.sentence).toContain('1 not scored yet');
    expect(v.night.sentence).toContain('12 of 40 registered lines scored');
    expect(v.night.sentence).toContain('2123 tries counted');
  });

  it('the fired-today list carries the tier and figures and says RESEARCH, not an idea', () => {
    const [f] = researchRulesModel(BODY).fired;
    expect(f).toMatchObject({label: 'NIFTY 50 short', value: 'Small edge'});
    expect(f.sentence).toMatch(/^RESEARCH: /);
    expect(f.sentence).toContain('level 24,310.50, stop 24,402.00');
    expect(f.sentence).toContain('n 331');
    expect(f.sentence).toContain('Not an idea or an alert');
  });

  it('faces are glances in plain words: no rule code, at most the layout word limit', () => {
    const v = researchRulesModel(BODY);
    for (const r of [v.night, ...v.rows, ...v.fired]) {
      expect(words(r.label)).toBeLessThanOrEqual(LAYOUT.glanceWords);
      expect(words(r.value)).toBeLessThanOrEqual(3);
      expect(String(r.label)).not.toMatch(/[A-Z]+_[A-Z]+|\|/);
    }
    expect(lineLabel('F1 BREAKOUT|60 range>0.5% entry<12:00')).toBe('ORB filter 1');
    expect(lineWords('RETEST|15')).toBe('retest, 15-min range');
    expect(figures({n: 0})).toBe('no trades yet');
  });

  it('not run yet and unreadable are stated, never "no edge"', () => {
    expect(researchRulesModel({research_rules: {state: 'UNAVAILABLE', reason: 'the research rules have not run yet'}})).toEqual(
      {state: 'na', reason: 'the research rules have not run yet'});
    expect(researchRulesModel(null, true).state).toBe('na');
    expect(researchRulesModel(undefined).state).toBe('loading');
  });

  it('T-3273 / T-3404: the one Research rules card shows the lines and the fired list on its face from its one prepared read', async () => {
    const {researchCard} = await import('../components/backtesting/ResearchRulesCard.jsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const face = body => renderToStaticMarkup(<DrawerProvider>{researchCard({data: {tab: 'research-rules', parts: {}, research_rules: body}}).body}</DrawerProvider>);
    const html = face(BODY.research_rules);
    expect(html).toContain('data-testid="research-rules-lines"');
    expect(html).toContain('ORB reversal 60-min');
    // T-3800: the fired signals are one face row (their count); the list, by rule line, is under "more"
    expect(html).toContain('data-testid="research-rules-fired"');
    expect(html).not.toContain('NIFTY 50 short');
    expect(renderToStaticMarkup(<DrawerProvider>{researchCard({data: {research_rules: BODY.research_rules}}).full}</DrawerProvider>)).toContain('NIFTY 50 short');
    expect(face({...BODY.research_rules, fired: []})).toContain('data-testid="research-rules-none-fired"');
    const card = researchCard({data: {research_rules: BODY.research_rules}});
    expect(card).toMatchObject({id: 'research-rules', title: 'Research rules'});
    expect(card.help).toMatch(/market type/);
  });
});
