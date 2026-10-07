// T-396 (server only; imported by app/session/page.jsx): what the Session and checks page needs from MIA's own files,
// read at request time. It reuses the Dashboard v2 loader (session schedule, holiday calendar, risk.yaml rules) and adds
// the few facts the checks label: min_days_to_expiry, the ban-exempt indices, the plan-exit time, the broker's F&O MIS
// square-off, the ban-list timer slots and which machine this is. Nothing is hard-coded: a file or key that cannot be
// read comes back null and the page shows UNAVAILABLE.
import {readFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {configDir, loadDashboardConfig, sectionValue} from '../dashboard-v2/server-config';

async function text(file) {
  try { return await readFile(file, 'utf8'); } catch { return null; }
}

/** A value two levels down (`section:` → `  child:` → `    key: value`), or null. */
export function nestedValue(fileText, section, child, key) {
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

/** The OnCalendar clock times of a systemd timer ("Mon..Fri 08:05 Asia/Kolkata" → "08:05"), sorted. */
export function timerSlots(timerText) {
  const out = [];
  for (const line of String(timerText || '').split(/\r?\n/)) {
    const m = /^\s*OnCalendar=.*?\b(\d{2}:\d{2})\b/.exec(line);
    if (m) out.push(m[1]);
  }
  return out.sort();
}

/**
 * live | dev | null, with where it came from. Same order as scripts/mm_policy.py machine_role: MARKETMIND_ROLE, then
 * MIA_ROLE in /etc/mia/mia.conf, then the hostname listed in deploy/live-machines.txt. Unlike mm_policy, nothing found
 * is null ("not set"), not dev: the page then still runs the Kite check instead of guessing N/A.
 */
export function machineRole({env = process.env, miaConf = null, liveMachines = null, hostname = ''} = {}) {
  const explicit = String(env.MARKETMIND_ROLE || '').trim().toLowerCase();
  if (explicit === 'live' || explicit === 'dev') return {role: explicit, source: 'MARKETMIND_ROLE (environment)'};
  const conf = /^\s*MIA_ROLE=(\w+)/m.exec(String(miaConf || ''));
  if (conf && ['live', 'dev'].includes(conf[1].toLowerCase())) return {role: conf[1].toLowerCase(), source: 'MIA_ROLE in /etc/mia/mia.conf'};
  const listed = String(liveMachines || '').split(/\r?\n/).map(l => l.trim().toUpperCase()).filter(l => l && !l.startsWith('#'));
  if (hostname && listed.includes(String(hostname).trim().toUpperCase())) return {role: 'live', source: 'hostname in deploy/live-machines.txt'};
  return {role: null, source: 'not set (MARKETMIND_ROLE, /etc/mia/mia.conf MIA_ROLE, deploy/live-machines.txt)'};
}

export async function loadSessionConfig(dir = configDir()) {
  const root = path.resolve(dir, '../..');
  const [base, riskText, exitText, brokerText, timerText, miaConf, liveMachines, eventsText] = await Promise.all([
    loadDashboardConfig(dir), text(path.join(dir, 'risk.yaml')), text(path.join(dir, 'early_exit.yaml')),
    text(path.join(dir, 'broker_rules.yaml')), text(path.resolve(dir, '../deploy/systemd/mia-ban-list.timer')),
    text('/etc/mia/mia.conf'), text(path.join(root, 'deploy', 'live-machines.txt')),
    text(path.join(dir, 'market_events.yaml')),
  ]);
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const exempt = sectionValue(riskText, 'idea_gate', 'ban_exempt_underlyings');
  const lastExit = sectionValue(exitText, 'time_stop', 'last_exit_ist');
  return {
    ...base,
    facts: {
      minDaysToExpiry: num(sectionValue(riskText, 'option_quality', 'min_days_to_expiry')),
      banExempt: Array.isArray(exempt) ? exempt.map(String) : null,
      planExit: typeof lastExit === 'string' ? lastExit : null,
      misFo: nestedValue(brokerText, 'zerodha', 'mis_square_off_ist', 'fo'),
      banTimer: timerSlots(timerText),
      banEveningCutoff: nestedValue(eventsText, 'sources', 'nse_fo_ban', 'evening_cutoff_ist'),
    },
    machine: machineRole({miaConf, liveMachines, hostname: os.hostname()}),
  };
}
