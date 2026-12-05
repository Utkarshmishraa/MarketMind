// which machine this is. It comes from
// the web server's environment (MARKETMIND_ROLE, /etc/marketmind/marketmind.conf MARKETMIND_ROLE, local-data/live-machines.txt), not from
// core/config, so it stays here; every core/config value comes from the Orchestrator's config/context read (
// lib/config-context.js). Nothing secret is read: mia.conf is scanned for MARKETMIND_ROLE only.
import {readFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

export const MIA_CONF = '/etc/marketmind/marketmind.conf';

/**
 * live | dev | null, with where it came from. Same order as scripts/mm_policy.py machine_role: MARKETMIND_ROLE, then
 * MARKETMIND_ROLE in /etc/marketmind/marketmind.conf, then the hostname listed in local-data/live-machines.txt (T-3505: on the machine,
 * outside Git). Unlike mm_policy, nothing found is null ("not set"), not dev: the page then still runs the Kite check
 * instead of guessing N/A.
 */
export function machineRole({env = process.env, miaConf = null, liveMachines = null, hostname = ''} = {}) {
  const explicit = String(env.MARKETMIND_ROLE || '').trim().toLowerCase();
  if (explicit === 'live' || explicit === 'dev') return {role: explicit, source: 'MARKETMIND_ROLE (environment)'};
  const conf = /^\s*MARKETMIND_ROLE=(\w+)/m.exec(String(miaConf || ''));
  if (conf && ['live', 'dev'].includes(conf[1].toLowerCase())) return {role: conf[1].toLowerCase(), source: 'MARKETMIND_ROLE in /etc/marketmind/marketmind.conf'};
  const listed = String(liveMachines || '').split(/\r?\n/).map(l => l.trim().toUpperCase()).filter(l => l && !l.startsWith('#'));
  if (hostname && listed.includes(String(hostname).trim().toUpperCase())) return {role: 'live', source: 'hostname in local-data/live-machines.txt'};
  return {role: null, source: 'not set (MARKETMIND_ROLE, /etc/marketmind/marketmind.conf MARKETMIND_ROLE, local-data/live-machines.txt)'};
}

const readText = file => readFile(file, 'utf8').catch(() => null);

/** This machine's role ({role, source}), read per request. */
export async function loadMachine(root = path.resolve(process.cwd(), '../..')) {
  const [miaConf, liveMachines] = await Promise.all([readText(MIA_CONF), readText(path.join(root, 'local-data', 'live-machines.txt'))]);
  return machineRole({miaConf, liveMachines, hostname: os.hostname()});
}
