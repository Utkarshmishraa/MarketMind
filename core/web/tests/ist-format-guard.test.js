import {readFileSync} from 'node:fs';
import {describe, expect, it} from 'vitest';
import {istClock, istDateKey, istTickFormatter} from '../lib/ist-format';

const TARGETS = [
  '../components/chart/model.js',
  '../components/market-insight/model.js',
  '../components/personal/model.js',
  '../components/shell/model.js',
  '../lib/batch-health.js',
  '../components/market-insight/lib/format.js',
  '../components/alerts-global/alert-box.js',
  '../components/alerts-global/AlertBox.jsx',
  '../components/personal/execution.js',
  '../components/settings/model.js',
  '../components/system/storage-model.js',
  '../components/system/ReadinessCards.jsx',
  '../components/system/accounts/broker-meta.js',
  '../lib/ask-marketmind.js',
  '../lib/option-context.js',
  '../lib/trading-window.js',
  '../components/backtesting/model.js',
  '../components/chart/display.js',
];

describe('T-960 client time formatting has one source', () => {
  it('keeps date/time formatters and fixed IST offsets in lib/ist-format.js', () => {
    const violations = TARGETS.flatMap(path => {
      const source = readFileSync(new URL(path, import.meta.url), 'utf8');
      const calls = [...source.matchAll(/toLocaleTimeString\s*\(|Intl\.DateTimeFormat|hour12\s*:|hourCycle\s*:|timeFormatter\s*:|\bIST_(?:MS|OFFSET)\b|\+\s*5\.5\s*\*\s*3600/g)];
      return calls.map(match => `${path}:${source.slice(0, match.index).split('\n').length}`);
    });
    expect(violations).toEqual([]);
  });

  it('formats the day boundary with a zero-based 24-hour clock', () => {
    const midnight = Date.parse('2026-10-16T18:35:00Z');
    expect(istClock(midnight)).toBe('00:05');
    expect(istDateKey(midnight)).toBe('2026-10-17');
    expect(istTickFormatter(midnight / 1000, 3)).toBe('00:05');
  });
});
