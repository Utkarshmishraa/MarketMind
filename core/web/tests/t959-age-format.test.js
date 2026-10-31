import {readFileSync} from 'node:fs';
import {describe, expect, it} from 'vitest';
import {ageLabel} from '../lib/ist-format';

const FORMATTERS = [
  '../components/dashboard/model.js',
  '../components/market-insight/model.js',
  '../components/personal/model.js',
  '../components/chart/model.js',
  '../components/alerts-global/model.js',
];

describe('T-959 client age wording', () => {
  it('keeps age thresholds in the shared client formatter', () => {
    const legacy = /(?:\bs|\bsec|\bseconds|\bv)\s*<\s*(?:60|90|120|3600|5400|7200)\s*\?\s*`/g;
    const duplicates = FORMATTERS.flatMap(path => {
      const source = readFileSync(new URL(path, import.meta.url), 'utf8');
      return [...source.matchAll(legacy)].map(match => `${path}:${source.slice(0, match.index).split('\n').length}`);
    });
    expect(duplicates).toEqual([]);
  });

  it.each([
    [45, '45 s'],
    [100, '1 min'],   // T-1524: whole minutes floored (lib/ui-core/age.js rule); was rounded to 2 min
    [179, '2 min'],
    [7000, '1 h 56 min'],
    [90000, '16 Oct'],
  ])('formats %i seconds consistently', (seconds, expected) => {
    expect(ageLabel(seconds, Date.parse('2026-10-17T12:00:00Z'))).toBe(expected);
  });
});
