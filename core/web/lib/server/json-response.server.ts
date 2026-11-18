import { promisify } from 'node:util';
import { gzip } from 'node:zlib';

// T-1283: the ONE JSON answer of this web server's own route handlers. Next compresses the responses it proxies
// (/api/<service>/*) but not a route handler's body, so the Options page's market-data relay sent its 85 KB OI read, the
// 42 KB option chain and the 37 KB ATM ±2 read uncompressed (live 24 Oct). A body over MIN_BYTES is gzipped when the
// browser accepts gzip; 304s and small answers are sent as they are.
const MIN_BYTES = 1024;
const gzipAsync = promisify(gzip);

export async function jsonResponse(request: {headers?: Headers} | null | undefined, body: unknown,
  { status = 200, headers = {} }: {status?: number; headers?: HeadersInit} = {}): Promise<Response> {
  const text = JSON.stringify(body);
  const out = new Headers(headers);
  out.set('Content-Type', 'application/json');
  out.append('Vary', 'Accept-Encoding');
  const accepts = /\bgzip\b/i.test(request?.headers?.get('accept-encoding') || '');
  if (!accepts || Buffer.byteLength(text) < MIN_BYTES) return new Response(text, { status, headers: out });
  out.set('Content-Encoding', 'gzip');
  return new Response((await gzipAsync(text)) as unknown as BodyInit, { status, headers: out });
}
