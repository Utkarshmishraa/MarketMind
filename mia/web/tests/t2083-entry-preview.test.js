import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const rows = Array.from({length: 5}, (_, i) => ({name: `OPTION ${i}`, dist: '1%'}));
describe('T-2083 entry lane preview never folds every card', () => {
  it.each(['1366', '1673', '1920', undefined])('shows the first three at breakpoint %s', bp => {
    const view = M.entryLaneView(rows, {bp});
    expect(view.shown).toBe(3);
    expect(view.expanded).toBe(false);
    expect(view.head).toContain('all (5)');
    expect(M.entryLaneView(rows, {bp, all: true}).shown).toBe(5);
    expect(M.entryLaneView(rows.slice(0, 2), {bp}).shown).toBe(2);
  });
  it('preserves all cards on phones and an empty lane stays empty', () => {
    expect(M.entryLaneView(rows, {phone: true}).shown).toBe(5);
    expect(M.entryLaneView([], {}).hidden).toBe(true);
  });
});
