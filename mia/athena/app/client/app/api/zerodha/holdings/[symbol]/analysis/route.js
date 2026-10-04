const AI_BASE = (process.env.NEXT_PUBLIC_AI_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

export async function GET(req, { params }) {
  const { symbol } = params;
  const start = Date.now();
  try {
    const query = new URL(req.url).search || '';
    const url = `${AI_BASE}/zerodha/holdings/${encodeURIComponent(symbol)}/analysis${query}`;
    console.log(`[api] GET /zerodha/holdings/${symbol}/analysis -> upstream ${url}`);
    // 45s: first-time backfills (2yr history, multi-source fallback chain) can
    // legitimately take longer than the old 20s budget, especially while the
    // scanner is concurrently using the backend's threadpool.
    const res = await fetch(url, {
      cache: 'no-store',
      signal: AbortSignal.timeout(45000),
    });
    const data = await res.json();
    console.log(`[api] GET /zerodha/holdings/${symbol}/analysis <- ${res.status} (${Date.now() - start}ms)`);
    return Response.json(data, { status: res.status });
  } catch (err) {
    console.error(`[api] GET /zerodha/holdings/${symbol}/analysis FAILED after ${Date.now() - start}ms:`, err?.message || err);
    return Response.json({ error: 'Analysis unavailable' }, { status: 503 });
  }
}
