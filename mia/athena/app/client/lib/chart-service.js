import { athenaBaseUrl, orchestratorBaseUrl } from './backend-transport.js';

export async function getChartHistory(params, { signal, fetcher = fetch } = {}) {
  const url = `${athenaBaseUrl()}/zerodha/candles/history?${new URLSearchParams(params)}`;
  const response = await fetcher(url, { cache: 'no-store', signal });
  const isJson = response.headers.get('content-type')?.includes('application/json');
  if (!isJson) throw new Error(`Chart service returned HTTP ${response.status}. Please retry after checking service health.`);
  const body = await response.json();
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `Chart unavailable (HTTP ${response.status})`);
  return body;
}

export async function getLiveChartIdeas({ fetcher = fetch } = {}) {
  const response = await fetcher(`${orchestratorBaseUrl()}/api/orchestrator/ideas?mode=live&limit=300`, { cache: 'no-store' });
  if (!response.ok) return null;
  const body = await response.json();
  return Array.isArray(body) ? body : (body.ideas || body.items || []);
}
