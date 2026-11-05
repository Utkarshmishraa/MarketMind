// R11-11 (T-2706): the Desk's words (sizing source, advisory limit, ended-today note, guardrails tip, R help) carry no
// ticket or decision id; the code comments may keep them.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const files = ['../lib/desk-logic/desk-model.js', '../lib/desk-logic/desk-day.js', '../lib/desk-logic/desk-format.js'];
const code = file => fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')
  .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');

describe('R11-11 Desk words without ids', () => {
  for (const file of files) {
    it(`${file} has no ticket or decision id outside comments`, () => {
      expect(code(file)).not.toMatch(/\b(T|R|D|AT|KT)-\d{1,4}\b/);
    });
  }
  it('the meaning stays: advisory, nothing blocked, first-fired order, no personal 1R', () => {
    const all = files.map(code).join('\n');
    expect(all).toMatch(/information only, nothing is blocked\./);
    expect(all).toMatch(/in the time order it first fired\./);
    expect(all).toMatch(/advisory only: nothing is blocked, gated or changed\./);
    expect(all).toMatch(/no personal 1R exists\)/);
  });
});
