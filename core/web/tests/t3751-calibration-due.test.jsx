// T-3751 (1): the calibration-due card on System › Settings: the settings overview's report in plain words, the rules that
// decide something first, no file name or code on screen, nothing computed in the browser. SIMULATED overview body.
import {describe, expect, it} from 'vitest';
import {calibrationView} from '../components/system/calibration-due';

const overview = {calibration_due: {count: 3, decides: 2, of: 9, rules: [
  {rule: 'risk', count: 2, decides: 1, uncalibrated: 1, values: [
    {id: 'ops.family_ladder', label: 'Family ladder demotion', status: 'UNCALIBRATED', decides: true, feeds: 'ideas/family_ladder.py writes the demotion'},
    {id: 'x.y', label: 'Spread limit', status: 'UNVALIDATED', decides: false, feeds: null}]},
  {rule: 'strategies', count: 1, decides: 1, uncalibrated: 0, values: [
    {id: 'a.b', label: 'Entry cut-off', status: 'UNVALIDATED', decides: true, feeds: 'ideas/x.py'}]}]}};

describe('T-3751 calibration due', () => {
  it('says how many settings are due and how many decide something, rule by rule', () => {
    const v = calibrationView(overview);
    expect(v.headline).toBe('3 settings are not yet calibrated or sourced; 2 of them decide something (a trading rule or a safety limit). A report only: nothing is switched off by it.');
    expect(v.rules.map(g => [g.rule, g.line])).toEqual([
      ['risk', '2 values · 1 the code acts on · 1 not yet studied'], ['strategies', '1 value · 1 the code acts on']]);
    expect(v.rules[0].values.map(x => [x.label, x.status, x.decides])).toEqual([
      ['Family ladder demotion', 'Not yet studied', true], ['Spread limit', 'No primary source cited', false]]);
  });
  it('shows no developer file name', () => {
    expect(JSON.stringify(calibrationView(overview))).not.toMatch(/\.py|\.yaml|ideas\//);
  });
  it('an overview without the report is null, never an invented zero', () => {
    expect(calibrationView({})).toBeNull();
    expect(calibrationView(null)).toBeNull();
    expect(calibrationView({calibration_due: {count: 1}})).toBeNull();
  });
});
