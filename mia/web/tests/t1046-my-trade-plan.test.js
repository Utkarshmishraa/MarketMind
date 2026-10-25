import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const desk = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-25T06:00:00Z');

describe('T-1046 approved plan on My trade', () => {
  it('keeps the linked idea plan beside the fill, current R, and stale quote', () => {
    const idea = {idea_id: 'idea-1', entry: 100, stop: 95, targets: [110, 115], plan_exit_at: '2026-10-25T15:15:00+05:30'};
    const position = {key: 'position-1', position_id: 'position-1', tradingsymbol: 'SIMULATED', exchange: 'NSE', side: 'BUY',
      quantity: 1, avg_price: 101, ltp: 108, quote_stale: true, quote_age_seconds: 180, r_multiple_now: 1.4,
      link: {idea_id: 'idea-1', entered_at: '2026-10-25T09:30:00+05:30'}, alerts: []};
    const inputs = {monitor: {active: [position], alerts: [], waiting: [], queue: {items: []}, config: {quote_stale_seconds: 120}}, ideas: [idea]};
    const row = desk.buildDesk(inputs, {now: NOW}).lanes.flatMap(l => l.rows).find(r => r.kind === 'position');
    const trade = desk.caseSteps(row, inputs, {now: NOW}).find(step => step.id === 'trade');
    const facts = Object.fromEntries(trade.lines.map(line => [line.k, line.v]));

    expect(row.approvedPlan).toBe(idea);
    expect(facts).toMatchObject({
      'Plan entry': '100.00',
      'Plan stop': '95.00',
      'Plan targets': '110.00 / 115.00',
      'Plan exit': expect.stringContaining('15:15'),
      'Trade R': expect.stringContaining('1.40 R · last quote'),
      LTP: expect.stringContaining('STALE'),
    });
    expect(trade.lines.some(line => /P&L/i.test(line.k))).toBe(false);
  });

  it('does not invent an approved plan for a personal position without a link', () => {
    const position = {key: 'personal-1', position_id: 'personal-1', tradingsymbol: 'SIMULATED', exchange: 'NSE',
      side: 'BUY', quantity: 1, avg_price: 101, ltp: 108, link: null, alerts: []};
    const inputs = {monitor: {active: [position], alerts: [], waiting: [], queue: {items: []}}, ideas: [
      {idea_id: 'unrelated', entry: 100, stop: 95, targets: [110]},
    ]};
    const row = desk.buildDesk(inputs, {now: NOW}).lanes.flatMap(l => l.rows).find(r => r.kind === 'position');
    const trade = desk.caseSteps(row, inputs, {now: NOW}).find(step => step.id === 'trade');
    expect(trade.lines.map(line => line.k)).not.toContain('Plan entry');
  });
});
