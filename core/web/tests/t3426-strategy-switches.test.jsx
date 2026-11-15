// @vitest-environment node
// T-3426 (owner 13 Nov 2026 00:00): a setup's On / Off switch posts strategy.<FAMILY> on / off; the server's refusal (on inside
// market hours) is shown under it; the post body is refused for anything but on / off. T-3635 moved the switch into the My
// strategies table (tests/t3635-results-page.test.jsx); these are the switch's own rules. SIMULATED rows.
import {describe, expect, it} from 'vitest';
import {changedLine, flipSwitch} from '../components/backtesting/StrategySwitches.jsx';
import {STRATEGY_PREFIX, switchBody} from '../lib/session-controls.js';

const sw = (family, value, over = {}) => ({name: `${STRATEGY_PREFIX}${family}`, value, set_at: null, set_by: null, previous: null, ...over});
const ROWS = [
  {key: 'MY_B', kind: 'strategy', name: 'Beta setup', on: true, switch: sw('MY_B', true)},
  {key: 'MY_A', kind: 'strategy', name: 'Alpha setup', on: false,
    switch: sw('MY_A', false, {set_at: '2026-11-18T05:00:00+00:00', set_by: 'owner on this PC', previous: true})},
];

describe('T-3426 strategy switches', () => {
  it('posts on / off only, for a strategy switch', () => {
    expect(switchBody(`${STRATEGY_PREFIX}MY_A`, 'on')).toEqual({value: true, source: 'web'});
    expect(switchBody(`${STRATEGY_PREFIX}MY_A`, 'off')).toEqual({value: false, source: 'web'});
    expect(() => switchBody(`${STRATEGY_PREFIX}MY_A`, 'maybe')).toThrow(/Choose one of: On, Off/);
  });

  it('says who changed a switch and when, or that it comes from the file', () => {
    expect(changedLine(sw('MY_B', true))).toBe('From the settings file: not changed here yet.');
    expect(changedLine(ROWS[1].switch)).toMatch(/^Changed .+ IST by owner on this PC \(was On\)\.$/);
  });

  it('a flip posts the opposite value, shows the server refusal and re-reads only on success', async () => {
    const posted = [];
    let reread = 0;
    const onSaved = async () => { reread += 1; };
    const refuse = async (name, value) => { posted.push([name, value]); throw new Error('Not changed: A strategy can be switched on only outside market hours'); };
    expect(await flipSwitch(ROWS[1], refuse, onSaved)).toEqual({text: 'Not changed: A strategy can be switched on only outside market hours', tone: 'act'});
    expect(posted).toEqual([[`${STRATEGY_PREFIX}MY_A`, 'on']]);
    expect(reread).toBe(0);
    const accept = async (name, value) => { posted.push([name, value]); return {value: value === 'on'}; };
    expect((await flipSwitch(ROWS[0], accept, onSaved)).text).toBe('Saved: off. It applies within a minute, no deploy.');
    expect(posted[1]).toEqual([`${STRATEGY_PREFIX}MY_B`, 'off']);
    expect(reread).toBe(1);
  });
});
