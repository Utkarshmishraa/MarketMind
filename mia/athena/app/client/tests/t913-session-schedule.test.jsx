// T-913: the client reads the session close from the session schedule (config/session_schedule.yaml, era NSE-CAS-2026-08:
// cash continuous to 15:15, closing auction to 15:35, F&O to 15:40), through the ONE client session check
// (lib/trading-window marketSession), and never prints a constant 15:30. Config is MIA's REAL schedule and calendar.
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { parseYamlSubset } from '../components/dashboard-v2/schedule.js';
import { marketSession, sessionWord } from '../lib/trading-window.js';
import { marketSession as ptMarketSession } from '../components/personal-v2/model.js';
import { clockSession } from '../components/HeaderStatus.jsx';
import { isIndiaMarketOpen } from '../components/portfolio/PortfolioPage.jsx';
import { eventLabel } from '../lib/personal-trades.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const CLIENT = path.resolve(here, '..');
const CONFIG = path.resolve(here, '../../../../config');
const config = {
  schedule: parseYamlSubset(readFileSync(path.join(CONFIG, 'session_schedule.yaml'), 'utf8')),
  calendar: JSON.parse(readFileSync(path.join(CONFIG, 'market_calendar.json'), 'utf8')),
};
const ist = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const THU = '2026-10-08', HOLIDAY = '2026-10-20', SAT = '2026-10-10';

describe('T-913 one session check for the whole client', () => {
  it('Personal trades re-exports the same function (no second copy)', () => {
    expect(ptMarketSession).toBe(marketSession);
  });

  it('the header fallback reads the schedule: 15:35 is still the session, a holiday is a holiday', () => {
    expect(config.calendar.holidays).toContain(HOLIDAY);
    // old weekday clock: 15:35 -> "After close" (930 = 15:30), a Tuesday holiday 11:00 -> "Session hours"
    expect(clockSession(config, ist(THU, '15:35'))).toBe('Session hours');   // closing auction / F&O to 15:40
    expect(clockSession(config, ist(THU, '15:41'))).toBe('After close');
    expect(clockSession(config, ist(HOLIDAY, '11:00'))).toBe('Holiday');
    expect(clockSession(config, ist(SAT, '11:00'))).toBe('Weekend');
    expect(clockSession(config, ist(THU, '08:00'))).toBe('Pre-open');
    expect(clockSession(null, ist(THU, '11:00'))).toBe('Session ?');          // no schedule: never a guess
    expect(sessionWord(undefined)).toBe('Session ?');
  });

  it('Portfolio streams live prices while the schedule says the session runs, not 09:15-15:30 weekdays', () => {
    // old: 15.58 h > 15.5 -> stopped during the F&O session; a holiday weekday 11:00 -> streamed
    expect(isIndiaMarketOpen(config, ist(THU, '15:35'))).toBe(true);
    expect(isIndiaMarketOpen(config, ist(THU, '15:41'))).toBe(false);
    expect(isIndiaMarketOpen(config, ist(HOLIDAY, '11:00'))).toBe(false);
    expect(isIndiaMarketOpen(config, ist(SAT, '11:00'))).toBe(false);
    expect(isIndiaMarketOpen(null, ist(SAT, '11:00'))).toBe(true);           // unknown keeps reading (read-only GET)
  });

  it('the closed title names the era\'s F&O close', () => {
    expect(marketSession(config, ist(THU, '16:00')).title).toMatch(/^F&O closed at 15:40 today/);
  });
});

describe('T-913 retired alert types come from the Tracker, not a client list', () => {
  it('only the server flag labels an event retired', () => {
    expect(eventLabel({ type: 'DAILY_LIMIT_REACHED', retired: true })).toBe('Daily limit reached (retired rule)');
    // old: the client list labelled LIMIT_STOP_ADVISED even when the server (alerts.yaml) did not
    expect(eventLabel({ type: 'LIMIT_STOP_ADVISED', retired: false })).toBe('Limit stop advised');
  });
  it('lib/personal-trades.js names no retired type', () => {
    const src = readFileSync(path.join(CLIENT, 'lib/personal-trades.js'), 'utf8');
    expect(src).not.toMatch(/['"`](LIMIT_STOP_ADVISED|LIMIT_LOSS_EXIT|DAILY_LIMIT_\w+|DAILY_BUDGET_\w+)['"`]/);
  });
});

// ── guard: no 15:30 session-time literal in client code ───────────────────────────────────────────────────────────
// Comments may explain the history; code may not print or compare a constant 15:30. Allowlist (file -> reason): none.
const ALLOW = new Map();
const files = dir => readdirSync(dir).flatMap(name => {
  const full = path.join(dir, name);
  if (statSync(full).isDirectory()) return name === 'node_modules' || name.startsWith('.') ? [] : files(full);
  return /\.(jsx?|tsx?|mjs)$/.test(name) ? [full] : [];
});
const code = src => src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\{\/\*[\s\S]*?\*\/\}/g, '').replace(/(^|[^:'"`\\])\/\/.*$/gm, '$1');

describe('T-913 guard: no 15:30 market-time literal in client components/ and lib/', () => {
  it('none left (comments excluded)', () => {
    const hits = [];
    for (const root of ['components', 'lib']) {
      for (const file of files(path.join(CLIENT, root))) {
        const rel = path.relative(CLIENT, file).split(path.sep).join('/');
        if (ALLOW.has(rel)) continue;
        code(readFileSync(file, 'utf8')).split('\n').forEach((line, i) => {
          if (/\b15:30\b/.test(line)) hits.push(`${rel}:${i + 1}: ${line.trim()}`);
        });
      }
    }
    expect(hits).toEqual([]);
  });
  it('the header and Portfolio have no clock-minute session bounds (555/930 min, 9.25/15.5 h)', () => {
    for (const rel of ['components/HeaderStatus.jsx', 'components/portfolio/PortfolioPage.jsx']) {
      const src = code(readFileSync(path.join(CLIENT, rel), 'utf8'));
      expect(src, rel).not.toMatch(/\b(555|930)\b|hours\s*[<>]=?\s*(9\.25|15\.5)\b/);
    }
  });
});
