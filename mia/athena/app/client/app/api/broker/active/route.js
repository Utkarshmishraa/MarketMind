const AI_BASE = process.env.AI_BASE_URL || 'http://127.0.0.1:8000';

export async function GET() {
  try {
    const res = await fetch(`${AI_BASE}/broker/active`, { cache: 'no-store' });
    const data = await res.json();
    return Response.json(data);
  } catch {
    return Response.json({ id: null, nickname: 'No account connected', broker: 'zerodha', mcpServer: 'kite-mcp-server', active: false });
  }
}
