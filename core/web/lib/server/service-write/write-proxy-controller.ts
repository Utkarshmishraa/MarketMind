import { writeProxyService } from './write-proxy-service.server';
import { writeFailed } from '../backend-unavailable.cjs';

// T-1190: /api/service-write/<backend>/<path> (reached through middleware.js) -> the backend write route.
// T-1273 (22 Oct, live): the backend and path come from the route's own params. After the middleware rewrite,
// request.nextUrl.pathname is still the browser's path (/api/broker/...), so reading it found no backend and
// every browser write answered 404 "Not found" (Start AI, Desk approve, alert ack).
type Params = {backend?: unknown; path?: unknown} | null | undefined;
export function writeTarget(params: Params): {backend: string; path: string} {
  const segments: unknown[] = Array.isArray(params?.path) ? params.path : [params?.path].filter(Boolean);
  return { backend: String(params?.backend || ''), path: segments.map(s => encodeURIComponent(String(s))).join('/') };
}

export const writeProxyController = {
  async forward(request: Request & {nextUrl: URL}, context: {params?: Params | Promise<Params>} | null | undefined, service = writeProxyService) {
    const { backend, path } = writeTarget(await context?.params);   // Next 15: a route's params is a Promise
    const body = await request.arrayBuffer();   // the browser's own body: a failure here is not the backend's
    try {
      return await service.forward(backend, path, request.nextUrl.search, request.method, request.headers, body);
    } catch (error) {
      // Review 24 Oct: 503 "not sent" only when the connection was never made; a timeout or reset may come after the
      // service applied the write, so that answer says the outcome is unknown (check before trying again).
      return writeFailed(backend, error);
    }
  },
};
