// T-397 (server only; imported by app/settings/layout.jsx): what Settings needs from this machine, read at request time.
// - the Kite redirect URL, READ from configuration (never typed into the code): MIA_KITE_REDIRECT_URL in the client's
//   environment, else the same key in /etc/mia/mia.conf. Not set is shown as NOT CONFIGURED, never guessed.
// - which machine this is (live / dev / not set), from the environment (same rule as Session and checks, T-396);
// - the session schedule and the few labelled facts (plan exit, broker MIS time, ban-exempt indices);
// - whether THIS request came over the home Wi-Fi (the LAN gateway's mark), so no credential UI is ever rendered there.
// Nothing secret is read: mia.conf is scanned for two named keys only.
import {readFile} from 'node:fs/promises';
import {loadSessionConfig} from '../session-v2/server-config';
import {GATEWAY_HEADER} from '../../lib/web-access.mjs';

export const REDIRECT_KEY = 'MIA_KITE_REDIRECT_URL';

/** A configured redirect URL is used only when it is an absolute http(s) URL whose path ends in /kite-callback. */
export function validRedirect(value) {
  const text = String(value || '').trim();
  if (!text) return null;
  try {
    const url = new URL(text);
    if (!['http:', 'https:'].includes(url.protocol) || !/\/kite-callback\/?$/.test(url.pathname) || url.search || url.hash
      || url.username || url.password) return null;
    return url.toString();
  } catch { return null; }
}

/** {url, key, source, problem}: the redirect URL from the environment, else mia.conf; null url when not configured. */
export function kiteRedirect({env = process.env, miaConf = null} = {}) {
  const fromEnv = String(env[REDIRECT_KEY] || '').trim();
  if (fromEnv) {
    const url = validRedirect(fromEnv);
    return url ? {url, key: REDIRECT_KEY, source: `${REDIRECT_KEY} (environment)`, problem: null}
      : {url: null, key: REDIRECT_KEY, source: `${REDIRECT_KEY} (environment)`, problem: 'set but not an http(s) URL ending in /kite-callback'};
  }
  const m = new RegExp(`^\\s*${REDIRECT_KEY}=["']?([^"'\\s#]+)`, 'm').exec(String(miaConf || ''));
  if (m) {
    const url = validRedirect(m[1]);
    return url ? {url, key: REDIRECT_KEY, source: `${REDIRECT_KEY} in /etc/mia/mia.conf`, problem: null}
      : {url: null, key: REDIRECT_KEY, source: `${REDIRECT_KEY} in /etc/mia/mia.conf`, problem: 'set but not an http(s) URL ending in /kite-callback'};
  }
  return {url: null, key: REDIRECT_KEY, source: 'not set', problem: null};
}

/** Pass the callback explicitly from the server runtime to avoid losing it in the standalone bundle. */
export function runtimeKiteRedirect({redirectUrl, miaConf = null} = {}) {
  return kiteRedirect({env: {MIA_KITE_REDIRECT_URL: redirectUrl}, miaConf});
}

/** True when the request headers carry the LAN gateway's mark (the gateway overwrites any value a client sends). */
export function isLanRequest(headers) {
  try { return headers?.get?.(GATEWAY_HEADER) === '1'; } catch { return false; }
}

export async function loadSettingsConfig({headers = null, redirectUrl = process.env.MIA_KITE_REDIRECT_URL} = {}) {
  let miaConf = null;
  try { miaConf = await readFile('/etc/mia/mia.conf', 'utf8'); } catch { miaConf = null; }
  let session = null;
  try { session = await loadSessionConfig(); } catch { session = null; }
  return {
    lan: isLanRequest(headers),
    machine: session?.machine || {role: null, source: 'unreadable'},
    kiteRedirect: runtimeKiteRedirect({redirectUrl, miaConf}),
    schedule: session?.schedule || null,
    calendar: session?.calendar || null,
    rules: session?.rules || null,
    facts: session?.facts || null,
    staleSeconds: session?.staleSeconds ?? null,
    loadedAt: new Date().toISOString(),
  };
}
