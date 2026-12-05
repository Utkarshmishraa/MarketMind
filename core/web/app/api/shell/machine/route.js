import { NextResponse } from 'next/server';
import { loadMachine } from '@/components/system/server-config';
import { accessRole } from '@/lib/host-guard.mjs';
import versionSource from '@/lib/version-source.cjs';

// T-1208: what the status strip needs from THIS web server itself: which machine this is (live / dev / not set, from its
// environment, not core/config) and its read-only flag. Every core/config value is the Orchestrator's config/context read.
// Read-only GET; nothing secret is read or returned (mia.conf is scanned for MARKETMIND_ROLE only).
export const dynamic = 'force-dynamic';

// T-1810: the version this server runs (its container's MARKETMIND_BUILD_SHA), read once per process at run time; the
// ? menu shows it and the post-deploy smoke checks it (no build-time stamp, so the web image is not rebuilt per commit)
let build = null;
const buildVersion = () => (build ??= versionSource.marketMindVersion());

export async function GET(request) {
  let machine = null;
  try { machine = await loadMachine(); } catch { machine = null; }
  // T-1917: who is asking (owner / tester / viewer), decided here from the request headers, never from a browser value;
  // the shell shows a tester every page but System and Trades (owner 16 Nov 2026). Only the role is returned, never the login or the owner list.
  const access = accessRole(request.headers);
  // T-1661: the dev perf capture's switch (deploy/ops.conf PERF_CAPTURE_ENABLED, passed by compose to this server's
  // environment); the shell loads the page-timing beacon only while it is on
  return NextResponse.json({ role: machine?.role ?? null, source: machine?.source ?? null, access, readOnly: access !== 'owner',
    perfCapture: process.env.PERF_CAPTURE_ENABLED === '1', build: buildVersion() },
    { status: 200, headers: { 'Cache-Control': 'no-store' } });
}
