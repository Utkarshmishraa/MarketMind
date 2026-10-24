import { serverBackend } from '@/lib/front-door.cjs';
/**
 * SSE proxy: forwards /zerodha/prices/stream from the AI backend to the browser.
 * Next.js 14 App Router supports streaming responses natively.
 */
const AI = () => serverBackend('server');
// T-1651: no-transform, or Next's response compression gzips the stream and holds every message until it ends.
const SSE_HEADERS = {
  'Content-Type': 'text/event-stream',
  'Cache-Control': 'no-cache, no-transform',
  'X-Accel-Buffering': 'no',
  Connection: 'keep-alive',
};

export async function GET(request) {
  const { searchParams } = new URL(request.url);
  const symbols = searchParams.get('symbols');
  const qs = symbols ? `?symbols=${encodeURIComponent(symbols)}` : '';

  try {
    const upstream = await fetch(`${AI()}/zerodha/prices/stream${qs}`, {
      cache: 'no-store',
      signal: request.signal,
    });

    return new Response(upstream.body, { status: 200, headers: SSE_HEADERS });
  } catch (e) {
    return new Response(`data: ${JSON.stringify({ error: String(e) })}\n\n`, {
      status: 503,
      headers: SSE_HEADERS,
    });
  }
}
