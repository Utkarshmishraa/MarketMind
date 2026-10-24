import { NextResponse } from 'next/server';
import { loadSessionConfig } from '@/components/session/server-config';

// T-394.2 (the shell): what the status strip needs from THIS server, read per request.
// - the session schedule, holiday calendar and the labelled rules (mia/config, the same loader as Session and checks),
//   and which machine this is (live / dev / not set).
// Read-only GET; nothing secret is read or returned (mia.conf is scanned for MIA_ROLE only by the loader).
export const dynamic = 'force-dynamic';

export async function GET() {
  let session = null;
  try { session = await loadSessionConfig(); } catch { session = null; }
  const body = {
    readOnly: false,
    machine: session?.machine?.role ?? null,
    schedule: session?.schedule ?? null,
    calendar: session?.calendar ?? null,
    rules: session?.rules ?? null,
    staleSeconds: session?.staleSeconds ?? null,
    facts: { misFo: session?.facts?.misFo ?? null, planExit: session?.facts?.planExit ?? null },
    // T-1661: the dev perf capture's switch (deploy/ops.conf PERF_CAPTURE_ENABLED, passed by compose); the shell loads
    // the page-timing beacon only while it is on
    perfCapture: process.env.PERF_CAPTURE_ENABLED === '1',
    loadedAt: new Date().toISOString(),
  };
  return NextResponse.json(body, { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
