// T-3751 (1) / T-4336: the calibration-due card on System › Settings: the settings overview's report in plain words, by class,
// each value with its reason and next step, what has been closed, no file name or code on screen, nothing computed in
// the browser. SIMULATED overview body.
import {describe, expect, it} from 'vitest';
import {calibrationView} from '../components/system/calibration-due';

const overview = {calibration_due: {count: 3, decides: 2, of: 9, closed: {count: 4, by_state: {OPERATIONAL: 3, STUDIED: 1}},
  rules: [
  {rule: 'risk', count: 2, decides: 1, uncalibrated: 1, values: [
    {id: 'ops.family_ladder', label: 'Family ladder demotion', status: 'UNCALIBRATED', decides: true, class: 'MARKET', state: 'DUE_STUDY',
      why: 'Thresholds were tuned on simulated noise only.', next: 'Study the false-alarm length.'},
    {id: 'x.y', label: 'Spread limit', status: 'UNVALIDATED', decides: false, class: 'SOURCE', state: 'SOURCE_DUE', why: 'Not cited.', next: 'Cite it.'}]},
  {rule: 'strategies', count: 1, decides: 1, uncalibrated: 0, values: [
    {id: 'a.b', label: 'Entry cut-off', status: 'UNVALIDATED', decides: true, class: 'SAFETY', state: 'NEEDS_DATA', why: 'Needs a log.', next: 'Record the age.'}]}]}};

describe('T-4336 calibration due', () => {
  it('says how many settings are due, how many decide something and how many are closed, class by class', () => {
    const v = calibrationView(overview);
    expect(v.headline).toBe('3 settings are still to be calibrated, sourced or studied; 2 of them decide something (a trading rule or a safety limit). A report only: nothing is switched off by it.');
    expect(v.classes.map(c => [c.title, c.line])).toEqual([
      ['Market values', '1 value · 1 study still to run'], ['Safety limits', '1 value · 1 waiting for data to be recorded'],
      ['Values from a primary source', '1 value · 1 citation still to add']]);
    expect(v.closedLine).toBe('4 settings are closed: 3 no market meaning, 1 studied.');
  });
  it('gives each value its reason and next step and never an internal state code', () => {
    const v = calibrationView(overview);
    const ladder = v.classes[0].values[0];
    expect(ladder).toMatchObject({label: 'Family ladder demotion', decides: true, state: 'study still to run',
      why: 'Thresholds were tuned on simulated noise only.', next: 'Study the false-alarm length.'});
    expect(JSON.stringify(v)).not.toMatch(/DUE_STUDY|NEEDS_DATA|SOURCE_DUE|AWAITING/);
  });
  it('a value the registry has not classified is shown as such, never dropped', () => {
    const v = calibrationView({calibration_due: {count: 1, decides: 0, of: 1, rules: [{rule: 'r', count: 1, decides: 0, values: [
      {id: 'n.o', label: 'No class', status: 'UNCALIBRATED', decides: false}]}]}});
    expect(v.classes.map(c => [c.title, c.count])).toEqual([['Not classified yet', 1]]);
    expect(v.closedLine).toBeNull();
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
