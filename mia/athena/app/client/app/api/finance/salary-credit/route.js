import { withLocalApiToken } from '@/lib/server-api-token.js';
import { NextResponse } from 'next/server';

function aiServiceUrl(pathAndQuery) {
  const port = process.env.AI_PORT || '8000';
  return `http://127.0.0.1:${port}${pathAndQuery}`;
}

export async function POST(request) {
  try {
    const body = await request.json();
    const response = await fetch(aiServiceUrl('/finance/salary-credit'), withLocalApiToken({
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      cache: 'no-store',
    }));
    const data = await response.json();
    return NextResponse.json(data, { status: response.status });
  } catch {
    return NextResponse.json({ message: 'AI service unavailable' }, { status: 502 });
  }
}
