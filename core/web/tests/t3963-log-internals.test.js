// T-3963 (live 10 Dec 2026): Logs warnings still printed routes and internal names.
import {describe, expect, it} from 'vitest';
import {plainLogText, rowText} from '../components/logs/logs-model';

describe('a logged line carries no route or internal name', () => {
  it.each([
    '/api/ideas/market/quotes was answered 502',
    'Swr refresh failed: cache aiad-news',
    'api:SERVER /news was slow',
    'Database orchestrator.sqlite3 was slow: monitor took 2.0 s',
  ])('%s', (line) => {
    const out = plainLogText(line, 'web');
    expect(out).not.toMatch(/\/api\/|api:|\.sqlite|\bswr\b|aiad/i);
    expect(out.length).toBeGreaterThan(5);
  });
  it.each([
    ['Risk budget margins refresh failed: error _Unavailable', 'Risk budget margins refresh failed: not available'],
    ['Risk budget margins unavailable: error connection timed out [ConnectTimeout]', 'Risk budget margins unavailable: connection timed out'],
  ])('no error class: %s', (line, words) => {
    expect(rowText({words: line})).toBe(words);
    expect(plainLogText(line)).toBe(words);
  });
});
