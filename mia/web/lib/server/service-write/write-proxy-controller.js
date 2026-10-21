import { NextResponse } from 'next/server';
import { writeProxyService } from './write-proxy-service.server.js';

// T-1190: /api/service-write/<backend>/<path> (reached through middleware.js) -> the backend write route.
export const WRITE_PROXY_PREFIX = '/api/service-write/';

export function splitWritePath(pathname) {
  const rest = String(pathname || '').startsWith(WRITE_PROXY_PREFIX) ? pathname.slice(WRITE_PROXY_PREFIX.length) : '';
  const slash = rest.indexOf('/');
  return slash < 0 ? { backend: rest, path: '' } : { backend: rest.slice(0, slash), path: rest.slice(slash + 1) };
}

export const writeProxyController = {
  async forward(request, service = writeProxyService) {
    const { backend, path } = splitWritePath(request.nextUrl.pathname);
    try {
      const body = await request.arrayBuffer();
      return await service.forward(backend, path, request.nextUrl.search, request.method, request.headers, body);
    } catch {
      return NextResponse.json({ detail: 'The MarketMind service is unavailable.' }, { status: 502, headers: { 'Cache-Control': 'no-store' } });
    }
  },
};
