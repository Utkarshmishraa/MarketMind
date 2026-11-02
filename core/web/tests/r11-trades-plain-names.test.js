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

const tradeFileFiles = ['../components/personal/TradeFile.jsx', '../components/personal/teaching.js'];

describe('R11 trade file uses plain names and no rule ids on screen', () => {
  for (const file of tradeFileFiles) {
    it(`${file} has no retired names or internal identifiers in text`, () => {
      const source = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')
        .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
      expect(source).not.toMatch(/Tracker|\b[RT]-\d{2,4}\b/);
    });
  }
});
