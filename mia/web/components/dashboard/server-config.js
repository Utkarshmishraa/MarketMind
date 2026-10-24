// T-395 (server only; imported by app/dashboard/page.jsx): the session schedule and the few config values the dashboard
// labels, read from MIA's own config files at request time. Nothing is hard-coded: a file or key that cannot be read
// comes back null and the page shows UNAVAILABLE.
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {parseYamlSubset, yamlScalar} from './schedule';

/** A direct child value of a top-level YAML section (`section:` then `  key: value`), or null. */
export function sectionValue(text, section, key) {
  const lines = String(text || '').split(/\r?\n/);
  const start = lines.findIndex(l => new RegExp(`^${section}:\\s*(#.*)?$`).test(l));
  if (start < 0) return null;
  let childIndent = null;
  for (let i = start + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) break;
    if (childIndent === null) childIndent = indent;
    if (indent !== childIndent) continue;
    const m = new RegExp(`^\\s+${key}:\\s*([^#]*?)\\s*(#.*)?$`).exec(line);
    if (m) return yamlScalar(m[1]);
  }
  return null;
}

/** config/session_days.json ({days: {iso: state}, special: {iso: era}}), or null when unreadable (every day UNVERIFIED). */
export function parseSessionDays(raw) {
  try {
    const body = raw ? JSON.parse(raw) : null;
    return body && body.days && typeof body.days === 'object' ? {days: body.days, special: body.special || {}} : null;
  } catch { return null; }
}

export function configDir() {
  return process.env.MIA_CONFIG_DIR || path.resolve(process.cwd(), '../config');
}

async function text(file) {
  try { return await readFile(file, 'utf8'); } catch { return null; }
}

export async function loadDashboardConfig(dir = configDir()) {
  const calendarFile = process.env.MARKET_CALENDAR_FILE || path.join(dir, 'market_calendar.json');
  const [scheduleText, calendarText, riskText, ideasText, daysText] = await Promise.all([
    text(path.join(dir, 'session_schedule.yaml')), text(calendarFile), text(path.join(dir, 'risk.yaml')), text(path.join(dir, 'ideas.yaml')),
    text(path.join(dir, 'session_days.json')),
  ]);
  let schedule = null, calendar = null;
  try { schedule = scheduleText ? parseYamlSubset(scheduleText) : null; } catch { schedule = null; }
  try { calendar = calendarText ? JSON.parse(calendarText) : null; } catch { calendar = null; }
  // T-1641: the server's one schedule reader decides which days are sessions (mia/market_schedule.py writes
  // config/session_days.json); it rides on the schedule and the client applies no calendar rule of its own
  if (schedule && Array.isArray(schedule.eras)) schedule.session_days = parseSessionDays(daysText);
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const openingMinutes = num(sectionValue(riskText, 'session_rules', 'opening_session_no_trade_minutes'));
  const lastEntry = sectionValue(riskText, 'entry', 'last_new_entry_time_ist');
  const staleSeconds = num(sectionValue(ideasText, 'monitoring', 'quote_stale_seconds'));
  return {
    schedule: schedule && Array.isArray(schedule.eras) ? schedule : null,
    calendar: calendar && Array.isArray(calendar.holidays) ? calendar : null,
    rules: {openingMinutes, lastEntry: typeof lastEntry === 'string' ? lastEntry : null},
    staleSeconds,
    loadedAt: new Date().toISOString(),
  };
}
