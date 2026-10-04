import { describe, expect, it, vi } from 'vitest';

import { GET } from '../app/api/research/[...path]/route.js';

describe('research proxy route', () => {
  it('forwards backend payload for catch-all research path', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      status: 200,
      text: async () => JSON.stringify({ symbol: 'INFY', count: 1 }),
    });
    vi.stubGlobal('fetch', fetchMock);

    const request = new Request('http://localhost/api/research/company/INFY?limit=5');
    const response = await GET(request, { params: { path: ['company', 'INFY'] } });
    const body = await response.json();

    expect(response.status).toBe(200);
    expect(body.symbol).toBe('INFY');
    expect(fetchMock).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });
});
