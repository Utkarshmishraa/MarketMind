import { serverBackendUrl } from '@/lib/server-backends.js';
import { NextResponse } from 'next/server';

function aiServiceUrl(pathAndQuery) {
  return serverBackendUrl('athena', pathAndQuery);
}

let lastSettingsPayload = null;

export async function GET() {
  try {
    const response = await fetch(aiServiceUrl('/settings'), {
      cache: 'no-store',
      signal: AbortSignal.timeout(25000),
    });
    const data = await response.json();
    if (data && typeof data === 'object') {
      lastSettingsPayload = data;
    }
    return NextResponse.json(data, { status: 200 });
  } catch {
    if (lastSettingsPayload) {
      return NextResponse.json({ ...lastSettingsPayload, stale: true }, { status: 200 });
    }
    return NextResponse.json({ message: 'AI service unavailable' }, { status: 502 });
  }
}
