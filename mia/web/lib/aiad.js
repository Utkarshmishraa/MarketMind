// AIAD (MarketMind AI platform) owns AI, knowledge and evidence search. MIA links to it.
// 127.0.0.1 rather than localhost: Windows browsers may try IPv6 first, which WSL does not serve.
const DEFAULT_AIAD = 'http://127.0.0.1:3100';
export const AIAD_URL = (process.env.NEXT_PUBLIC_AIAD_URL || DEFAULT_AIAD).replace(/\/$/, '');

// FT-31: a second machine reaching MIA by a remote hostname must not be redirected to its own loopback. With no
// explicit NEXT_PUBLIC_AIAD_URL, an AIAD link follows the host the visitor used (same machine, port 3100).
export function aiadBaseFor(hostHeader = '', explicit = process.env.NEXT_PUBLIC_AIAD_URL || '') {
  if (explicit) return explicit.replace(/\/$/, '');
  const host = String(hostHeader || '').trim().replace(/:\d+$/, '').replace(/^\[|\]$/g, '');
  if (!host || !/^[A-Za-z0-9.-]+$/.test(host) || ['localhost', '127.0.0.1', '::1'].includes(host.toLowerCase())) return DEFAULT_AIAD;
  return `http://${host}:3100`;
}

// T-465 (T-404 MF5): AIAD listens on 127.0.0.1 only, so its separate service port is not reachable from another device.
// True when the visitor reached MIA on this PC's loopback, or an explicit NEXT_PUBLIC_AIAD_URL says where AIAD is.
export function aiadReachableFrom(hostHeader = '', explicit = process.env.NEXT_PUBLIC_AIAD_URL || '') {
  if (explicit) return true;
  const host = String(hostHeader || '').trim().replace(/:\d+$/, '').replace(/^\[|\]$/g, '').toLowerCase();
  return ['localhost', '127.0.0.1', '::1'].includes(host);
}
export const AIAD_PC_ONLY = 'AIAD (the AI assistant and evidence search) runs on the desk PC only. Open it there.';

export function aiadKnowledgeUrl(symbol = '', base = AIAD_URL) {
  const clean = /^[A-Za-z0-9 .&_-]{1,40}$/.test(symbol || '') ? symbol.trim().toUpperCase() : '';
  return `${base}/?tab=knowledge${clean ? `&symbol=${encodeURIComponent(clean)}` : ''}`;
}
