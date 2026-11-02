import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

describe('R11 trades use plain names on screen', () => {
  it('does not expose the retired Tracker name in the manual journal', () => {
    const source = fs.readFileSync(fileURLToPath(new URL('../components/ManualTradeJournal.jsx', import.meta.url)), 'utf8');
    expect(source).not.toMatch(/Tracker/);
  });
});
