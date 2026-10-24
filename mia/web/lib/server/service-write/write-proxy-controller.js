import { writeProxyService } from './write-proxy-service.server.js';
import { backendUnavailable } from '../backend-unavailable.cjs';

// T-1190: /api/service-write/<backend>/<path> (reached through middleware.js) -> the backend write route.
// T-1273 (22 Oct, live): the backend and path come from the route's own params. After the middleware rewrite,
// request.nextUrl.pathname is still the browser's path (/mia-backend/server/...), so reading it found no backend and
// every browser write answered 404 "Not found" (Start AI, Desk approve, alert ack).
export function writeTarget(params) {
  const segments = Array.isArray(params?.path) ? params.path : [params?.path].filter(Boolean);
  return { backend: String(params?.backend || ''), path: segments.map(s => encodeURIComponent(String(s))).join('/') };
}

export const writeProxyController = {
  async forward(request, context, service = writeProxyService) {
    const { backend, path } = writeTarget(context?.params);
    try {
      const body = await request.arrayBuffer();
      return await service.forward(backend, path, request.nextUrl.search, request.method, request.headers, body);
    } catch {
      return backendUnavailable(backend);   // T-1627: 503 + Retry-After; the write never reached the service
    }
  },
};
