// T-391 (server only; imported by app/personal-trades/page.jsx): the config facts Personal trades v2 labels, read from
// MIA's own files at request time. It reuses the Dashboard v2 loader (session schedule, NSE holiday calendar
// market_calendar.json, risk.yaml entry rules, quote_stale_seconds) and adds the plan exit and its reminder
// (early_exit.yaml time_stop), the Zerodha F&O MIS square-off and its charge (broker_rules.yaml), the session start the
// opening no-trade minutes count from, the chase limit and the index list (risk.yaml). Nothing is hard-coded: a file or
// key that cannot be read comes back null and the page shows UNAVAILABLE.
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {configDir, loadDashboardConfig, sectionValue} from '../dashboard-v2/server-config';

async function text(file) {
  try { return await readFile(file, 'utf8'); } catch { return null; }
}

/** A value two levels down (`section:` → `  child:` → `    key: value`), or null. */
export function nested(fileText, section, child, key) {
  const lines = String(fileText || '').split(/\r?\n/);
  const start = lines.findIndex(l => new RegExp(`^${section}:\\s*(#.*)?$`).test(l));
  if (start < 0) return null;
  let inChild = false, childIndent = null;
  for (let i = start + 1; i < lines.length; i += 1) {
    const line = lines[i];
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const indent = line.length - line.trimStart().length;
    if (indent === 0) break;
    if (!inChild) {
      const m = new RegExp(`^(\\s+)${child}:\\s*(#.*)?$`).exec(line);
      if (m) { inChild = true; childIndent = m[1].length; }
      continue;
    }
    if (indent <= childIndent) break;
    const m = new RegExp(`^\\s+${key}:\\s*"?([^"#]*?)"?\\s*(#.*)?$`).exec(line);
    if (m) return m[1].trim() || null;
  }
  return null;
}

export async function loadPtConfig(dir = configDir()) {
  const [base, riskText, exitText, brokerText] = await Promise.all([
    loadDashboardConfig(dir), text(path.join(dir, 'risk.yaml')), text(path.join(dir, 'early_exit.yaml')),
    text(path.join(dir, 'broker_rules.yaml')),
  ]);
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : (v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v) : null));
  const str = v => (typeof v === 'string' && v ? v : null);
  const exempt = sectionValue(riskText, 'idea_gate', 'ban_exempt_underlyings');
  return {
    calendar: base.calendar,
    staleSeconds: base.staleSeconds,
    loadedAt: base.loadedAt,
    facts: {
      planExit: str(sectionValue(exitText, 'time_stop', 'last_exit_ist')),
      planExitReminderMin: num(sectionValue(exitText, 'time_stop', 'minutes_before')),
      misFo: nested(brokerText, 'zerodha', 'mis_square_off_ist', 'fo'),
      squareOffCharge: num(nested(brokerText, 'zerodha', 'auto_square_off_charge', 'rupees_per_order')),
      squareOffGstPct: num(nested(brokerText, 'zerodha', 'auto_square_off_charge', 'gst_pct')),
      marketOpen: str(sectionValue(riskText, 'idea_gate', 'market_open_ist')),
      openingMinutes: base.rules?.openingMinutes ?? null,
      lastEntry: base.rules?.lastEntry ?? null,
      chasePct: num(sectionValue(riskText, 'entry', 'max_premium_chase_percent')),
      indices: Array.isArray(exempt) ? exempt.map(String) : null,
    },
  };
}
