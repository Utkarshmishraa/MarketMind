// R11-05 (T-2700): the shared Trades model files say "your trade record" / "MarketMind", never the retired service name,
// and carry no ticket or rule id in any text a page or drawer shows (the `source:` lines count as visible).
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const files = [
  '../lib/personal-trades.js',
  '../components/personal/model.js',
  '../components/personal/trades-kpis.jsx',
];

// BACKEND_TICKETS keys (model.js) are developer ids that never reach the screen (JournalView looks them up by id).
const DEVELOPER_KEYS = /\{id: 'T-391\.[A-Z0-9]+',/g;

const visibleSource = file => fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')
  .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '')
  .replace(DEVELOPER_KEYS, '{');

describe('R11-05 Trades model words are plain', () => {
  for (const file of files) {
    it(`${file} has no retired service name and no ticket or rule id in its text`, () => {
      const source = visibleSource(file);
      expect(source).not.toMatch(/Tracker/);
      expect(source).not.toMatch(/\b(T|R|D|AT|KT)-\d{2,4}\b/);
    });
  }
});
