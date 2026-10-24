// T-396 (server only; imported by app/system/page.jsx and the shell context route): what the Session and checks page
// needs from MIA's own files, read at request time through the one web config reader (lib/server/mia-config, T-1208).
// It derives the Dashboard values (session schedule, holiday calendar, risk.yaml rules) and adds the few facts the
// checks label: min_days_to_expiry, the ban-exempt indices, the plan-exit time, the broker's F&O MIS square-off, the
// ban-list download slots (batches.yaml loop.ban_list_slots_ist, the jobs scheduler's one schedule, T-1203) and which
// machine this is. Nothing is hard-coded: a file or key that cannot be read comes back null and the page shows UNAVAILABLE.
import os from 'node:os';
import path from 'node:path';
import {DASHBOARD_FILES, dashboardConfig} from '../dashboard/server-config';
import {eraFor, hmText, istNow, resolveTime} from '../dashboard/schedule';
import {configDir, nestedValue, readConfigFiles, readText, sectionValue} from '@/lib/server/mia-config';

export const MIA_CONF = '/etc/mia/mia.conf';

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
  const [files, miaConf, liveMachines] = await Promise.all([
    readConfigFiles(dir, {keys: [...DASHBOARD_FILES, 'earlyExit', 'broker', 'batches', 'marketEvents']}),
    readText(MIA_CONF), readText(path.join(root, 'deploy', 'live-machines.txt')),
  ]);
  const base = dashboardConfig(files);
  const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const exempt = sectionValue(files.risk, 'idea_gate', 'ban_exempt_underlyings');
  const banSlots = sectionValue(files.batches, 'loop', 'ban_list_slots_ist');
  const lastExit = sectionValue(files.earlyExit, 'time_stop', 'last_exit_ist');
  // T-873: the plan exit is a session-schedule anchor ('INDEX.close'), resolved in today's era for the page
  const era = base.schedule ? eraFor(base.schedule, istNow(Date.now())?.date) : null;
  const planMinutes = typeof lastExit === 'string' ? resolveTime(era, lastExit) : null;
  return {
    ...base,
    facts: {
      minDaysToExpiry: num(sectionValue(files.risk, 'option_quality', 'min_days_to_expiry')),
      banExempt: Array.isArray(exempt) ? exempt.map(String) : null,
      planExit: Number.isFinite(planMinutes) ? hmText(planMinutes) : null,
      misFo: nestedValue(files.broker, 'zerodha', 'mis_square_off_ist', 'fo'),
      banSlots: Array.isArray(banSlots) ? banSlots.map(String).sort() : null,
      banEveningCutoff: nestedValue(files.marketEvents, 'sources', 'nse_fo_ban', 'evening_cutoff_ist'),
    },
    machine: machineRole({miaConf, liveMachines, hostname: os.hostname()}),
  };
}
