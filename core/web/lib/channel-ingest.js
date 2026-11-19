// T-4238 (owner 19 Nov 2026): the ONE front-door exception for the channel watch. The owner's Chrome extension (tools/channel-extension)
// POSTs each new message of the one channel it reads to POST /api/ideas/channel/ingest. That request is not a page of this app: it
// comes from the extension's own origin and carries no cookie. It is authenticated by the owner's local channel token (a Bearer
// header the ideas service checks against the app's own token, made when the owner presses Pair the channel extension), so the browser cross-site rule, which
// protects ambient browser credentials, is not applied to this one path. Everything else stays: the host guard, the owner-only
// write rule (viewOnlyRefused) and the service token the write proxy adds. Edge-safe: no Node APIs.
import { canonicalPath } from './owner-private.mjs';

export const CHANNEL_INGEST_PATH = '/api/ideas/channel/ingest';
// a token of fewer than 16 characters is never one (the ideas service makes 64 hex characters)
const BEARER = /^Bearer\s+\S{16,}$/;

/** True for exactly POST /api/ideas/channel/ingest with a Bearer token present (the ideas service decides if it is the right one). */
export function isChannelIngest(method, pathname, authorization) {
  return String(method || '').toUpperCase() === 'POST' && canonicalPath(pathname) === CHANNEL_INGEST_PATH
    && BEARER.test(String(authorization || ''));
}

/** The browser-origin headers of an ingest request are removed before it is forwarded: the extension's origin is not a page of this app
 *  and the token, not the origin, authenticates it (the ideas service's own origin check then sees an ordinary server-side call). */
export const INGEST_DROP_HEADERS = ['origin', 'sec-fetch-site', 'sec-fetch-mode', 'sec-fetch-dest'];
