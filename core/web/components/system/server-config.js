// T-396 / T-2507 (server only; imported by app/system/page.jsx and app/api/shell/machine): which machine this is. It comes from
// the web server's environment (MARKETMIND_ROLE, /etc/mia/mia.conf MIA_ROLE, deploy/live-machines.txt), not from
// core/config, so it stays here; every core/config value comes from the Orchestrator's config/context read (T-1208,
// lib/config-context.js). Nothing secret is read: mia.conf is scanned for MIA_ROLE only.
import {readFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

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

const readText = file => readFile(file, 'utf8').catch(() => null);

/** This machine's role ({role, source}), read per request. */
export async function loadMachine(root = path.resolve(process.cwd(), '../..')) {
  const [miaConf, liveMachines] = await Promise.all([readText(MIA_CONF), readText(path.join(root, 'deploy', 'live-machines.txt'))]);
  return machineRole({miaConf, liveMachines, hostname: os.hostname()});
}
