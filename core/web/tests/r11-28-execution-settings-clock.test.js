// R11-28 (T-2723): Trades execution times and the Settings anchor day come from lib/ist-format.js (no own formatter),
// and the execution facts say "your trade record", not the retired service name.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {executionOf, istHMS} from '../components/personal/execution.js';
import {anchoredTime} from '../components/settings/model.js';

describe('R11-28 one IST format in execution facts and Settings', () => {
  it('an execution time is the 24-hour IST clock with seconds, also at midnight', () => {
    expect(istHMS('2026-10-16T18:35:07Z')).toBe('00:05:07');
    expect(istHMS('2026-11-04T09:33:46Z')).toBe('15:03:46');
    expect(istHMS('not a time')).toBe('—');
  });
  it('an anchored setting names the next session day as the one weekday date', () => {
    const row = {value: 'INDEX.close', resolved: {session_date: '2026-10-19', session_is_today: false, fields: {'': {time: '15:15'}}}};
    expect(anchoredTime(row).when).toBe('next session, Mon 19 Oct');
  });
  it('no retired service name in the execution words', () => {
    const src = fs.readFileSync(fileURLToPath(new URL('../components/personal/execution.js', import.meta.url)), 'utf8')
      .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
    expect(src).not.toMatch(/Tracker/);
    expect(executionOf({}).reason).toBe('your trade record has no execution facts for this trade');
  });
});
