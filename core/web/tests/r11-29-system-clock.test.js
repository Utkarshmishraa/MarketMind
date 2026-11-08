// R11-29 (T-2724): System › Storage backup times and the Health incident times and the account dates use lib/ist-format.js.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {backupRows} from '../components/system/storage-model.js';

const OWN = /toLocale(?:Time|Date)?String\s*\(|Intl\.DateTimeFormat|timeZone\s*:/;

describe('R11-29 System pages use the one IST format', () => {
  it('a backup row says "last good 1 Nov 00:05" (IST day and 24-hour clock)', () => {
    const view = {backups: [{id: 'nightly', state: 'FAILED', at: '2026-11-01T02:00:00Z', last_ok_at: '2026-10-31T18:35:00Z'}]};
    expect(backupRows(view)[0].when).toBe('last good 1 Nov 00:05');
  });
  for (const file of ['../components/system/storage-model.js', '../components/system/ReadinessCards.jsx', '../components/system/accounts/broker-meta.js']) {
    it(`${file} has no own date or time formatter`, () => {
      expect(fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')).not.toMatch(OWN);
    });
  }
});
