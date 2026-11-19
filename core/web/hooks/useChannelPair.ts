'use client';
// T-4238: POST /api/ideas/channel/pair (a write: the web proxy adds the service token and the owner mark; a viewer or tester is refused at the
// front door). Returns the app's own local token for the Chrome extension (made on first use); {rotate: true} replaces it.
import {useMutation} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {ideasBaseUrl} from '@/lib/backend-transport';

export async function pairChannel(rotate = false): Promise<{token: string; created: boolean}> {
  const response = await backendFetch(`${ideasBaseUrl()}/api/ideas/channel/pair`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify({rotate})});
  let body: unknown = null;
  try { body = await response.json(); } catch { body = null; }
  if (!response.ok || !body || typeof (body as {token?: unknown}).token !== 'string') {
    const detail = body && typeof body === 'object' ? (body as {detail?: unknown}).detail : null;
    throw new Error(typeof detail === 'string' ? detail : `the pairing answered HTTP ${response.status}`);
  }
  return body as {token: string; created: boolean};
}

export function usePairChannel() {
  return useMutation({mutationFn: (rotate: boolean = false) => pairChannel(rotate)});
}
