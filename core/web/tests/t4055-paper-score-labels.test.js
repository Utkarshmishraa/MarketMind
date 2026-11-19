// T-4055 (Research › Paper, live 19 Nov 2026): one idea type listed three lines, each 'Tuning period -0.13 R', 'Tuning period
// +0.01 R', 'Tuning period +0.09 R': the cells differed by backtest check or rule version, which the line never said. Two cells
// with the same split are now told apart by what differs; a unique split stays as it was. SIMULATED cells; fails on the old code.
import {describe, expect, it} from 'vitest';
import {judgedLabels} from '../components/paper-ledger/paper-board';

const cell = (split, gateText, rule) => ({key: `${split}|${gateText}|${rule}`, split, gateText, rule});

describe('T-4055 paper score lines', () => {
  it('a unique split keeps its word', () => {
    expect(judgedLabels([cell('Tuning period', 'a', 'r1'), cell('Final test', 'a', 'r1')]).map(l => l.label)).toEqual(['Tuning period', 'Final test']);
  });
  it('the same split is told apart by the backtest check, else by the rule version', () => {
    const gates = judgedLabels([cell('Tuning period', 'Backtest check: passed', 'r1'), cell('Tuning period', 'No backtest check', 'r1'), cell('Final test', 'x', 'r1')]);
    expect(gates.map(l => l.label)).toEqual(['Tuning period · Backtest check: passed', 'Tuning period · No backtest check', 'Final test']);
    const rules = judgedLabels([cell('Tuning period', 'same', 'rule_a'), cell('Tuning period', 'same', 'rule_b')]);
    expect(rules.map(l => l.label)).toEqual(['Tuning period · rule_a', 'Tuning period · rule_b']);
    expect(judgedLabels([cell('Tuning period', 'same', 'r'), cell('Tuning period', 'same', 'r')]).map(l => l.label)).toEqual(['Tuning period', 'Tuning period']);
  });
});
