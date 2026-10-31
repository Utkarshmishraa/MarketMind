import { NextResponse } from 'next/server';
import { serverBackend } from '@/lib/front-door.cjs';
import { backendUnavailable } from '@/lib/server/backend-unavailable.cjs';
import { shellHealth } from '@/lib/shell-health';

// T-1697 / T-2507: the header strip's Ready and Data chips on every page: the lean view (lib/shell-health.js) of decisions' operations
// board (cached there 10 s, single flight), so a page no longer moves the whole 10 KB gzip board every 15 s for its two header
// facts (T-2509: header.readiness and header.data). Read-only GET; the board itself carries nothing secret.
export const dynamic = 'force-dynamic';

export async function GET() {
  let response;
  try {
    response = await fetch(`${serverBackend('orchestrator')}/api/operations/board`, { cache: 'no-store', signal: AbortSignal.timeout(8000) });
  } catch {
    return backendUnavailable('orchestrator');   // T-1627: 503 + Retry-After while decisions restarts
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body && typeof body.detail === 'string' ? body.detail : `Operations board returned HTTP ${response.status}`;
    return NextResponse.json({ detail }, { status: response.status, headers: { 'Cache-Control': 'no-store' } });
  }
  const lean = shellHealth(body);
  if (!lean) return NextResponse.json({ detail: 'Operations board answered an unknown schema' }, { status: 502, headers: { 'Cache-Control': 'no-store' } });
  return NextResponse.json(lean, { headers: { 'Cache-Control': 'no-store' } });
}
