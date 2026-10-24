import { NextResponse } from 'next/server';
import { loadMachine } from '@/components/session/server-config';

// T-1208: what the status strip needs from THIS web server itself: which machine this is (live / dev / not set, from its
// environment, not mia/config) and its read-only flag. Every mia/config value is the Orchestrator's config/context read.
// Read-only GET; nothing secret is read or returned (mia.conf is scanned for MIA_ROLE only).
export const dynamic = 'force-dynamic';

export async function GET() {
  let machine = null;
  try { machine = await loadMachine(); } catch { machine = null; }
  // T-1661: the dev perf capture's switch (deploy/ops.conf PERF_CAPTURE_ENABLED, passed by compose to this server's
  // environment); the shell loads the page-timing beacon only while it is on
  return NextResponse.json({ role: machine?.role ?? null, source: machine?.source ?? null, readOnly: false,
    perfCapture: process.env.PERF_CAPTURE_ENABLED === '1' },
    { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
