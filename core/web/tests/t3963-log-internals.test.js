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
  // the service's own sentence (console_text) of a slow read and of its end
  it.each([
    ['Slow page or read: symbol read:/api/ideas/mood/indices, error Mood indices read takes 805 ms (budget 500 ms); said once until it works again',
      'Ideas: mood indices read slow, 805 ms against 500 ms'],
    ['Slow page or read recovered: symbol read:/api/broker/news, failures 3, over s 300',
      'Broker: news read back within its time after 5 min'],
  ])('a slow read names no route: %s', (line, words) => {
    expect(rowText({words: line})).toBe(words);
  });
});
