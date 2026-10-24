// T-397 (server only; imported by app/system/page.jsx): the Kite redirect URL, READ from configuration (never typed into
// the code): MIA_KITE_REDIRECT_URL in the client's environment, else the same key in /etc/mia/mia.conf. Not set is shown as
// NOT CONFIGURED, never guessed. It is the web server's environment, not mia/config, so it stays here (T-1208: the
// schedule and facts come from the Orchestrator's config/context read). Nothing secret is read: mia.conf is scanned for
// this one key.
import {readFile} from 'node:fs/promises';
import {MIA_CONF} from '../session/server-config';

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

export async function loadKiteRedirect({redirectUrl = process.env.MIA_KITE_REDIRECT_URL} = {}) {
  const miaConf = await readFile(MIA_CONF, 'utf8').catch(() => null);
  return runtimeKiteRedirect({redirectUrl, miaConf});
}
