// T-395 (server only; imported by app/dashboard/page.jsx): the session schedule and the few config values the dashboard
// labels, read from MIA's own config files at request time through the one web config reader (lib/server/mia-config,
// T-1208). Nothing is hard-coded: a file or key that cannot be read comes back null and the page shows UNAVAILABLE.
import {configDir, readConfigFiles, sectionValue} from '@/lib/server/mia-config';
import {parseYamlSubset} from './schedule';

/** The files dashboardConfig derives from (readConfigFiles keys). */
export const DASHBOARD_FILES = ['schedule', 'calendar', 'risk', 'ideas'];

/** Pure: the schedule, holiday calendar, entry rules and quote stale limit from readConfigFiles texts. */
export function dashboardConfig(files) {
  let schedule = null, calendar = null;
  try { schedule = files.schedule ? parseYamlSubset(files.schedule) : null; } catch { schedule = null; }
  try { calendar = files.calendar ? JSON.parse(files.calendar) : null; } catch { calendar = null; }
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const openingMinutes = num(sectionValue(files.risk, 'session_rules', 'opening_session_no_trade_minutes'));
  const lastEntry = sectionValue(files.risk, 'entry', 'last_new_entry_time_ist');
  const staleSeconds = num(sectionValue(files.ideas, 'monitoring', 'quote_stale_seconds'));
  return {
    schedule: schedule && Array.isArray(schedule.eras) ? schedule : null,
    calendar: calendar && Array.isArray(calendar.holidays) ? calendar : null,
    rules: {openingMinutes, lastEntry: typeof lastEntry === 'string' ? lastEntry : null},
    staleSeconds,
    loadedAt: new Date().toISOString(),
  };
}

export async function loadDashboardConfig(dir = configDir()) {
  return dashboardConfig(await readConfigFiles(dir, {keys: DASHBOARD_FILES}));
}
