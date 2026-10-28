import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import stock from './fixtures/t2082-oct27-stock.json';
const require = createRequire(import.meta.url);
const R = require('../lib/desk-logic/desk-rows.js');
const now = Date.parse('2026-10-27T11:05:00+05:30');
const build = item => R.buildDesk({monitor: {view: 'desk', as_of: new Date(now).toISOString(), config: {}, alerts: [], active: [], waiting: [],
  queue: {items: [item], blocked: [], held: [], hard_to_exit: [], notices: [], watch: []}}, ideas: [], history: []}, {now});

describe('T-2082 stamped Skip verdict takes precedence over an available approval action', () => {
  it('keeps the anonymised 27 Oct live stock in Watch only, including on subsequent refreshes', () => {
    for (let i = 0; i < 2; i++) {
      const desk = build(stock);
      expect(desk.lanes.find(l => l.id === 'decide').rows).toHaveLength(0);
      expect(desk.lanes.find(l => l.id === 'watch').rows[0].ideaStatus.status).toBe('SKIP');
    }
  });
  it('does not infer a Skip from a numeric R:R check or alter active positions', () => {
    const eligible = {...stock, idea_status: {status: 'ELIGIBLE', word: 'Eligible'}, desk_action: 'TAKE'};   // T-2111: the server's verdict
    expect(build(eligible).lanes.find(l => l.id === 'decide').rows).toHaveLength(1);
    expect(R.sectionOf({lane: 'active', ideaStatus: {status: 'SKIP'}})).toBe('active');
    expect(R.sectionOf({lane: 'approve', approval: {mode: 'override'}})).toBe('watch');   // T-2111: no verdict = Watch only
  });
});
