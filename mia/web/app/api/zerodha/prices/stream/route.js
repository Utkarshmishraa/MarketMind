import { serverBackend } from '@/lib/server-backends.js';
/**
 * SSE proxy: forwards /zerodha/prices/stream from the AI backend to the browser.
 * Next.js 14 App Router supports streaming responses natively.
 */
const AI = () => serverBackend('server');

export async function GET(request) {
  const { searchParams } = new URL(request.url);
  const symbols = searchParams.get('symbols');
  const qs = symbols ? `?symbols=${encodeURIComponent(symbols)}` : '';

  try {
    const upstream = await fetch(`${AI()}/zerodha/prices/stream${qs}`, {
      cache: 'no-store',
      signal: request.signal,
    });

    return new Response(upstream.body, {
      status: 200,
      headers: {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache',
        'X-Accel-Buffering': 'no',
        Connection: 'keep-alive',
      },
    });
  } catch (e) {
    return new Response(`data: ${JSON.stringify({ error: String(e) })}\n\n`, {
      status: 503,
      headers: { 'Content-Type': 'text/event-stream' },
    });
  }
}
