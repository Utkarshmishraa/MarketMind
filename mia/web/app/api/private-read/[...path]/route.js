import { NextResponse } from 'next/server';
import { serverBackend } from '@/lib/front-door.cjs';
import { backendUnavailable } from '@/lib/server/backend-unavailable.cjs';
import { PRIVATE_LINE, STRIPPED_READS, isPersonalRow, stripPrivate } from '@/lib/owner-private.mjs';

// T-1981: a mixed decisions read for anyone who is not the owner (middleware.js sends it here; lib/owner-private.mjs):
// the decisions body with every personal row, position, P&L block and taken-trade link removed. Read-only GET.
export const dynamic = 'force-dynamic';
export const runtime = 'nodejs';

const NO_STORE = { 'Cache-Control': 'no-store' };
const refused = () => NextResponse.json({ detail: PRIVATE_LINE, private: true }, { status: 403, headers: NO_STORE });

export async function GET(request, context) {
  const parts = (await context.params).path || [];
  const read = parts.map(encodeURIComponent).join('/');
  if (!STRIPPED_READS.some((p) => read === p || read.startsWith(`${p}/`))) return refused();
  let response;
  try {
    response = await fetch(`${serverBackend('orchestrator')}/api/orchestrator/${read}${new URL(request.url).search}`,
      { cache: 'no-store', signal: AbortSignal.timeout(15000) });
  } catch {
    return backendUnavailable('orchestrator');
  }
  // a CSV or any other non-JSON body cannot be stripped: refused (fail closed)
  if (!/json/i.test(response.headers.get('content-type') || '')) return response.ok ? refused() : NextResponse.json(
    { detail: `Decisions returned HTTP ${response.status}` }, { status: response.status, headers: NO_STORE });
  const body = await response.json().catch(() => null);
  if (!response.ok) return NextResponse.json(body ?? { detail: `Decisions returned HTTP ${response.status}` }, { status: response.status, headers: NO_STORE });
  if (isPersonalRow(body) || isPersonalRow(body?.item)) return refused();   // e.g. one personal inbox event
  return NextResponse.json({ ...stripPrivate(body), private_to_owner: PRIVATE_LINE }, { headers: NO_STORE });
}
