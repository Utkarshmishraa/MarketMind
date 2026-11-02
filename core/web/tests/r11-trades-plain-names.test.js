import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const files = [
  '../components/ManualTradeJournal.jsx',
  '../components/personal/PersonalTrades.jsx',
  '../components/personal/PnlContractFigures.jsx',
  '../components/personal/plain.js',
];

describe('R11 trades use plain names on screen', () => {
  for (const file of files) {
    it(`${file} has no retired Tracker name in its strings`, () => {
      const source = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')
        .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
      expect(source).not.toMatch(/Tracker/);
    });
  }
});
