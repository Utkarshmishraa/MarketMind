import { readFileSync, statSync } from 'node:fs';

// T-1190: every write route of decisions, trades and server needs the machine's service token. The Next.js SERVER
// attaches it to the writes it forwards; the browser never sees it. The token is read from the file named by
// MARKETMIND_SERVICE_TOKEN_FILE (Docker: mounted read-only), re-read when the file changes, and never logged.
// Not configured -> no header -> the backend refuses the write (fail closed).
export const SERVICE_TOKEN_HEADER = 'X-MarketMind-Service-Token';
const cache = { path: '', key: '', token: '' };

export function readServiceToken(env = process.env, fs = { readFileSync, statSync }) {
  const path = String(env.MARKETMIND_SERVICE_TOKEN_FILE || '').trim();
  if (!path) return '';
  try {
    const stat = fs.statSync(path);
    const key = `${stat.mtimeMs}:${stat.size}`;
    if (cache.path === path && cache.key === key) return cache.token;
    const token = String(fs.readFileSync(path, 'utf8')).trim();
    Object.assign(cache, { path, key, token });
    return token;
  } catch {
    return '';
  }
}

export function serviceTokenHeaders(env = process.env, fs) {
  const token = readServiceToken(env, fs);
  return token ? { [SERVICE_TOKEN_HEADER]: token } : {};
}
