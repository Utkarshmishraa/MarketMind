import { NextResponse } from 'next/server';
import { loadSessionConfig } from '@/components/session-v2/server-config';
import { webAccessConfig } from '@/lib/web-access.mjs';
import { readOnlyFor } from '@/components/shell-v2/read-only';

// T-394.2 (shell v2, behind ?shell=v2): what the status strip needs from THIS server, read per request.
// - readOnly: the server's own read-only rule for this request (web-access.mjs gateRemoteRequest): a request marked
//   by the LAN gateway is read-only while MIA_WEB_PHONE_WRITES is not "allow" and the gateway did not report https.
//   The strip renders the Read-only pill from this flag only (review must-fix 5), never from the browser's hostname.
// - the session schedule, holiday calendar and the labelled rules (mia/config, the same loader as Session and checks),
//   and which machine this is (live / dev / not set).
// Read-only GET; nothing secret is read or returned (mia.conf is scanned for MIA_ROLE only by the loader).
export const dynamic = 'force-dynamic';

export async function GET(request) {
  const access = readOnlyFor(request.headers, webAccessConfig());
  let session = null;
  try { session = await loadSessionConfig(); } catch { session = null; }
  const body = {
    ...access,
    machine: session?.machine?.role ?? null,
    schedule: session?.schedule ?? null,
    calendar: session?.calendar ?? null,
    rules: session?.rules ?? null,
    staleSeconds: session?.staleSeconds ?? null,
    facts: { misFo: session?.facts?.misFo ?? null, planExit: session?.facts?.planExit ?? null },
    loadedAt: new Date().toISOString(),
  };
  return NextResponse.json(body, { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
