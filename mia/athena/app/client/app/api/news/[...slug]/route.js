import { NextResponse } from 'next/server';

function aiServiceUrl(pathAndQuery) {
  const port = process.env.AI_PORT || '8000';
  return `http://127.0.0.1:${port}${pathAndQuery}`;
}

export async function GET(request, { params }) {
  try {
    const requestUrl = new URL(request.url);
    const slug = Array.isArray(params.slug) ? params.slug.join('/') : '';
    const response = await fetch(aiServiceUrl(`/news/${slug}${requestUrl.search}`), { cache: 'no-store' });
    const data = await response.json();
    return NextResponse.json(data, { status: 200 });
  } catch {
    return NextResponse.json({ message: 'AI service unavailable' }, { status: 502 });
  }
}
