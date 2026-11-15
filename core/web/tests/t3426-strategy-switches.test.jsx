// @vitest-environment node
// T-3426 (owner 13 Nov 2026 00:00): Research › Results lists every setup and research rule the server found in its one stable order
// (priority, grade, name: core/ideas/backtest_view_parts.py switch_list) with an On / Off switch per setup; a research rule has no
// switch and says why; a flip posts strategy.<FAMILY> on / off and the server's refusal (on inside market hours) is shown on the row;
// the post body is refused for anything but on / off. Fails on the old code: no card, no strategy switch body. SIMULATED rows.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {SwitchList, changedLine, flipSwitch, switchesCard} from '../components/backtesting/StrategySwitches.jsx';
import {resultsCards} from '../components/backtesting/ResultsTab.jsx';
import {STRATEGY_PREFIX, switchBody} from '../lib/session-controls.js';

const EDGE = {label: 'Priority · backtest edge', grade: 'SMALL EDGE', evidence: 'Small edge: 120 trades'};
const sw = (family, value, over = {}) => ({name: `${STRATEGY_PREFIX}${family}`, value, set_at: null, set_by: null, previous: null, ...over});
// the server's order (priority, grade, name), on purpose not alphabetical and not by on / off
const ROWS = [
  {key: 'MY_B', kind: 'strategy', name: 'Beta setup', grade: 'SMALL EDGE', grade_word: 'Small edge', on: true, priority: EDGE, switch: sw('MY_B', true), reason: null},
  {key: 'FLAG', kind: 'rule', name: 'Flag pole', grade: 'PROVEN', grade_word: 'Proven', on: false, priority: null, switch: null,
    reason: 'Research only: a research rule never raises an alert, so there is nothing to switch on.'},
  {key: 'MY_A', kind: 'strategy', name: 'Alpha setup', grade: 'SMALL EDGE', grade_word: 'Small edge', on: false, priority: null,
    switch: sw('MY_A', false, {set_at: '2026-11-18T05:00:00+00:00', set_by: 'owner on this PC', previous: true}), reason: null},
  {key: 'MY_Z', kind: 'strategy', name: 'Zeta setup', grade: 'NO EDGE', grade_word: 'No edge yet', on: true, priority: null, switch: sw('MY_Z', true), reason: null},
];
const html = node => renderToStaticMarkup(node);
const keys = s => [...s.matchAll(/data-key="([^"]+)"/g)].map(m => m[1]);

describe('T-3426 strategies and rules with their switches', () => {
  it('keeps the server order, one row each, the priority chip only where the server gave it', () => {
    const out = html(<SwitchList rows={ROWS} />);
    expect(keys(out)).toEqual(['MY_B', 'FLAG', 'MY_A', 'MY_Z']);
    expect(out.match(/data-testid="switch-priority"/g)).toHaveLength(1);
    expect(out).toContain('Priority · backtest edge');
    expect(out.match(/data-testid="switch-toggle"/g)).toHaveLength(3);          // one per setup, none for the rule
    expect(out).toContain('never raises an alert');
    expect(out).toContain('(was On)');
  });

  it('the card counts priority and on, and is act when a setup has priority', () => {
    const card = switchesCard({data: {switch_list: ROWS}});
    expect(card).toMatchObject({id: 'strategy-switches', count: 4, urgency: 'act'});
    expect(html(card.chip)).toContain('1 priority · 2 monitoring');
    expect(switchesCard({isError: true, error: new Error('Only the owner\'s own browser can read My strategies.')}))
      .toMatchObject({state: 'na'});
  });

  it('sits right after Winning now on Research › Results', () => {
    const q = {data: {switch_list: ROWS, my_strategies: {line: 'x', strategies: []}}};
    const {cards} = resultsCards({families: {data: null, isPending: false}, mine: q, research: {data: null}, lane: {body: null}});
    const ids = cards.map(c => c.id);
    expect(ids.slice(ids.indexOf('winning-now'), ids.indexOf('winning-now') + 3)).toEqual(['winning-now', 'strategy-switches', 'my-strategies']);
  });

  it('posts on / off only, for a strategy switch', () => {
    expect(switchBody(`${STRATEGY_PREFIX}MY_A`, 'on')).toEqual({value: true, source: 'web'});
    expect(switchBody(`${STRATEGY_PREFIX}MY_A`, 'off')).toEqual({value: false, source: 'web'});
    expect(() => switchBody(`${STRATEGY_PREFIX}MY_A`, 'maybe')).toThrow(/Choose one of: On, Off/);
  });

  it('says who changed a switch and when, or that it comes from the file', () => {
    expect(changedLine(sw('MY_B', true))).toBe('From the settings file: not changed here yet.');
    expect(changedLine(ROWS[2].switch)).toMatch(/^Changed .+ IST by owner on this PC \(was On\)\.$/);
  });

  it('a flip posts the opposite value, shows the server refusal on the row and re-reads only on success', async () => {
    const posted = [];
    let reread = 0;
    const onSaved = async () => { reread += 1; };
    const refuse = async (name, value) => { posted.push([name, value]); throw new Error('Not changed: A strategy can be switched on only outside market hours'); };
    expect(await flipSwitch(ROWS[2], refuse, onSaved)).toEqual({text: 'Not changed: A strategy can be switched on only outside market hours', tone: 'act'});
    expect(posted).toEqual([[`${STRATEGY_PREFIX}MY_A`, 'on']]);
    expect(reread).toBe(0);
    const accept = async (name, value) => { posted.push([name, value]); return {value: value === 'on'}; };
    expect((await flipSwitch(ROWS[0], accept, onSaved)).text).toBe('Saved: off. It applies within a minute, no deploy.');
    expect(posted[1]).toEqual([`${STRATEGY_PREFIX}MY_B`, 'off']);
    expect(reread).toBe(1);
  });
});
