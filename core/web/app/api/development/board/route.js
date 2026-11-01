import { serverBackend } from '@/lib/front-door.cjs';
import { NextResponse } from 'next/server';
import { leanItem, searchText } from '@/lib/dev-board-view';
import { jsonResponse } from '@/lib/server/json-response.server.js';
import { backendUnavailable } from '@/lib/server/backend-unavailable.cjs';

// T-1283: the Development page's board read. The server's GET /development/board (the task database's rows, read-only,
// local-only) is 1.7 MB, 463 KB gzipped, re-read every 30 s; 1.1 MB of it are the tickets' details, which the page shows
// only in a ticket's drawer and searches only in All tickets. This handler (same origin, web server side) answers:
//   GET                the board with lean rows (lib/dev-board-view.js leanItem: no details, what they decide derived)
//   GET ?ticket=<id>   {item}: one ticket's full row (the drawer)
//   GET ?q=<words>     {ids}: the tickets whose words, details included, contain the words (the search)
//   GET ?summary=1     the first view (T-2444); its ETag also carries the deploy log's revision (T-2589: a new release
//                      shows without a board change)
//   GET ?summary=1&section=<id>&offset=&limit=&q=   T-2589: one page of the full list behind a section's count
// The lean answer carries an ETag (the board's revision + the IST day the derived ages are capped at), so the page's
// 30 s re-read is a 304 while the board is unchanged. Nothing is written; the server's own local-only rule still applies
// (this web server is its caller, as for the /api/broker proxy). Answers are gzipped (lib/server/json-response).

const istDay = now => new Date(now + 5.5 * 3_600_000).toISOString().slice(0, 10);

async function fullBoard(path = 'board') {
  const response = await fetch(`${serverBackend('broker')}/development/${path}`, { cache: 'no-store', signal: AbortSignal.timeout(15000) });
  const body = await response.json().catch(() => null);
  if (!response.ok || !body || !Array.isArray(body.items)) {
    const detail = body && typeof body.detail === 'string' ? body.detail : `Development board returned HTTP ${response.status}`;
    return { error: NextResponse.json({ detail }, { status: response.ok ? 502 : response.status }) };
  }
  return { body };
}

export async function GET(request) {
  const url = new URL(request.url);
  const summary = url.searchParams.get('summary') !== null;   // T-2444: the page's first view (server /development/summary)
  // T-2589: ?summary=1&section=<id>&offset=&limit=&q= = one page of the full list behind a section's count
  const section = summary ? url.searchParams.get('section') : null;
  const sectionQuery = section === null ? '' : `?${new URLSearchParams(['section', 'offset', 'limit', 'q']
    .filter(key => url.searchParams.get(key) !== null).map(key => [key, url.searchParams.get(key)])).toString()}`;
  let read;
  try {
    read = await fullBoard(summary ? `summary${sectionQuery}` : 'board');
  } catch {
    return backendUnavailable('broker');   // T-1627: 503 + Retry-After
  }
  if (read.error) return read.error;
  const { body } = read;
  if (section !== null) return jsonResponse(request, { ...body, lean: true, items: body.items.map(row => leanItem(row, Date.now())) });
  if (summary) return leanAnswer(request, body, `s-${body.releases_revision || 'none'}-`);
  const ticket = url.searchParams.get('ticket');
  if (ticket !== null) {
    const item = body.items.find(row => row.id === ticket);
    return item ? jsonResponse(request, { item }) : NextResponse.json({ detail: `No ticket ${ticket}` }, { status: 404 });
  }
  const query = url.searchParams.get('q');
  if (query !== null) {
    const words = query.toLowerCase();
    return jsonResponse(request, { q: query, ids: body.items.filter(row => searchText(row).includes(words)).map(row => row.id) });
  }
  return leanAnswer(request, body, '');
}

function leanAnswer(request, body, tag) {
  const now = Date.now();
  const etag = `"${tag}${body.revision || 'none'}-${istDay(now)}"`;
  const headers = { ETag: etag, 'Cache-Control': 'private, no-cache' };
  if (request.headers.get('if-none-match') === etag) return new NextResponse(null, { status: 304, headers });
  return jsonResponse(request, { ...body, lean: true, items: body.items.map(row => leanItem(row, now)) }, { headers });
}
