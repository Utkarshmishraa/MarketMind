// T-214: state-changing requests to this app's own /api/* route handlers must come from this app's pages.
// Those handlers call the server server-side, so the server's own cross-site guard never sees the browser's Origin;
// this check gives /api/* the same rule (market_observability/web_guard.py): a browser request from another
// site (Sec-Fetch-Site cross-site/same-site, or a foreign Origin) is refused. Requests without browser headers
// (curl, server-side code) are not browser cross-site requests and pass, as at the backend guard.
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS']);

export function allowedOrigins(env: Record<string, string | undefined> = process.env): Set<string> {
  const extra = String(env.MM_ALLOWED_ORIGINS || env.MIA_ALLOWED_ORIGINS || '').split(',').map(s => s.trim()).filter(Boolean);
  return new Set(['http://localhost:3000', 'http://127.0.0.1:3000', ...extra]);
}

/** The request's own headers; a missing header is null or undefined. */
export type CrossSiteRequest = {method?: string | null; origin?: string | null; secFetchSite?: string | null; host?: string | null};

/** Why the request is refused, or null when it may pass. */
export function crossSiteRefusal({ method, origin, secFetchSite, host }: CrossSiteRequest,
  allowed: ReadonlySet<string> = allowedOrigins()): string | null {
  if (SAFE.has(String(method || 'GET').toUpperCase())) return null;
  if (secFetchSite && !['same-origin', 'none'].includes(secFetchSite)) return `cross-site request (${secFetchSite})`;
  if (origin) {
    if (origin === 'null') return 'opaque origin';
    const own = host ? [`http://${host}`, `https://${host}`] : [];
    if (!allowed.has(origin) && !own.includes(origin)) return `foreign origin ${origin}`;
  }
  return null;
}
