// R11-30 (T-2725): Ask MarketMind, the option context and the trading window read IST times from lib/ist-format.js
// (their own Intl / toLocale copies are gone); the visible text stays 24-hour IST.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {istTime} from '../lib/ask-marketmind.js';

const FILES = ['../lib/ask-marketmind.js', '../lib/option-context.ts', '../lib/trading-window.js'];
const OWN = /toLocale(?:Time|Date)?String\s*\(|Intl\.DateTimeFormat|timeZone\s*:/;

describe('R11-30 one IST format in the shared libs', () => {
  it('Ask MarketMind times read "00:05 IST" and "15:03 IST", never 12-hour, null when unknown', () => {
    expect(istTime('2026-10-16T18:35:07Z')).toBe('00:05 IST');
    expect(istTime('2026-11-04T09:33:46Z')).toBe('15:03 IST');
    expect(istTime('nope')).toBe(null);
  });
  for (const file of FILES) {
    it(`${file} has no own date or time formatter`, () => {
      expect(fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')).not.toMatch(OWN);
    });
  }
});
