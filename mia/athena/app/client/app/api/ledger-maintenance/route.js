import { NextResponse } from 'next/server';

function aiServiceUrl(pathAndQuery) {
  const port = process.env.AI_PORT || '8000';
  return `http://127.0.0.1:${port}${pathAndQuery}`;
}

export async function GET() {
  try {
    const response = await fetch(aiServiceUrl('/ledger-maintenance'), { cache: 'no-store', signal: AbortSignal.timeout(15000) });
    const data = await response.json();
    return NextResponse.json(data, { status: 200 });
  } catch {
    return NextResponse.json({ message: 'AI service unavailable' }, { status: 502 });
  }
}
