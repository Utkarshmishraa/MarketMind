import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const files = [
  '../components/chart/model.js',
  '../components/chart/chart-kpis.js',
  '../components/chart/ChartsView.jsx',
  '../components/chart/ChartCards.jsx',
  '../components/chart/ChartToolbar.jsx',
  '../components/chart/ChartRail.jsx',
  '../components/chart/rail-model.js',
  '../components/chart/teaching.js',
];

describe('R11 chart wording is plain', () => {
  for (const file of files) {
    it(`${file} keeps retired names and ticket ids out of rendered text`, () => {
      const source = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')
        .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
      expect(source).not.toMatch(/Tracker|\bT-\d{2,4}\b/);
    });
  }
});
