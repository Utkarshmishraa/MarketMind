// R11-31 (T-2726): the Desk AI's library dates and the Desk watch "to HH:MM IST" use the shared IST format, same text.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import deskAi from '../lib/desk-logic/desk-ai.js';

const OWN = /toLocale(?:Time|Date)?String\s*\(|Intl\.DateTimeFormat/;

describe('R11-31 Desk AI and Desk watch use the shared IST format', () => {
  it('a library source date is the IST day with its year ("1 Nov 2026" just after IST midnight)', () => {
    const [s] = deskAi.librarySources([{title: 'Note', published_at: '2026-10-31T18:35:00Z', source_type: 'news'}]);
    expect(s.date).toBe('1 Nov 2026');
    expect(deskAi.librarySources([{title: 'Note', published_at: 'x'}])[0].date).toBe('date not recorded');
  });
  for (const file of ['../lib/desk-logic/desk-ai.js', '../lib/desk-logic/desk-watch.js']) {
    it(`${file} has no own date or time formatter`, () => {
      expect(fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8')).not.toMatch(OWN);
    });
  }
});
