// T-3418: the owner's Kite API list (System › Kite and accounts): its one read and its two owner-only writes (an on /
// off switch of a read-only Kite reader, ideas.runtime_switches kite.<id>; one test read through market-data).
import {useQuery} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {KITE_API_PATH, SWITCHES_WRITE_PATH} from '@/components/system/kite-api-model';

export function useKiteApi() {
  return useQuery({queryKey: ['orchestrator', KITE_API_PATH], queryFn: () => getJson(`${orchestratorBaseUrl()}${KITE_API_PATH}`, 8000),
    staleTime: 30_000, retry: false, refetchOnWindowFocus: false});
}

async function post(path, body, post_ = fetch) {
  const response = await post_(`${orchestratorBaseUrl()}${path}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`Not done: ${typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}`}`);
  return data;
}

/** Switch one Kite reader on or off (owner only; recorded with who, when and the old value). */
export const setKiteSwitch = (name, on, post_) => post(`${SWITCHES_WRITE_PATH}/${name}`, {value: Boolean(on), source: 'web'}, post_);

/** One read-only test call of a Kite reader: {status, ms, summary}. */
export const testKiteApi = (id, post_) => post(`${KITE_API_PATH}/test/${id}`, {}, post_);
