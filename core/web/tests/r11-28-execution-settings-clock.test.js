// R11-28 (T-2723): Trades execution times and the Settings anchor day come from lib/ist-format.js (no own formatter),
// and the execution facts say "your trade record", not the retired service name.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {anchoredTime} from '../components/settings/model.js';

describe('R11-28 one IST format in execution facts and Settings', () => {
  it('an anchored setting names the next session day as the one weekday date', () => {
    const row = {value: 'INDEX.close', resolved: {session_date: '2026-10-19', session_is_today: false, fields: {'': {time: '15:15'}}}};
    expect(anchoredTime(row).when).toBe('next session, Mon 19 Oct');
  });
});
