// R11-30 (T-2725): The option context and the trading window read IST times from lib/ist-format.js
// (their own Intl / toLocale copies are gone); the visible text stays 24-hour IST.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const FILES = ['../lib/option-context.ts', '../lib/trading-window.js'];
const OWN = /toLocale(?:Time|Date)?String\s*\(|Intl\.DateTimeFormat|timeZone\s*:/;

describe('R11-30 one IST format in the shared libs', () => {
  for (const file of FILES) {
    it(`${file} has no own date or time formatter`, () => {
      expect(fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')).not.toMatch(OWN);
    });
  }
});
