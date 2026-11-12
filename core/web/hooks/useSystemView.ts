'use client';
// The System page's one read per tab: GET /api/ideas/view/system/<view> (core/ideas/system_view). The ideas service
// builds each part when its data changes and serves it from memory; the page polls the answer (cheap) and, after the
// owner's own change (a switch, a limit, a restart request, a Kite login), asks for that part to be built again.
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {partOf} from '@/lib/system-view-part';
import {POLL_DEFAULTS} from './query-core';

export type SystemViewName = 'health' | 'jobs' | 'storage' | 'kite' | 'settings' | 'strategies';
export interface ViewPart {status: 'AVAILABLE' | 'UNAVAILABLE' | 'NOT_BUILT'; reason: string | null; built_at: string | null;
  age_s: number | null; body: any}
export interface SystemView {schema: string; view: SystemViewName; served_at: string; parts: Record<string, ViewPart>}

/** How often each tab reads its answer again (the server's parts change on their own clock). */
export const VIEW_POLL_MS: Record<SystemViewName, number> = {health: 15_000, jobs: 30_000, storage: 60_000, kite: 15_000, settings: 60_000, strategies: 30_000};
export const systemViewKey = (view: SystemViewName) => ['orchestrator', `/api/ideas/view/system/${view}`] as const;
export const systemViewPath = (view: SystemViewName, rebuild: string[] = []) =>
  `/api/ideas/view/system/${view}${rebuild.length ? `?${rebuild.map(r => `rebuild=${encodeURIComponent(r)}`).join('&')}` : ''}`;

export const readSystemView = (view: SystemViewName, rebuild: string[] = []) =>
  getJson(`${orchestratorBaseUrl()}${systemViewPath(view, rebuild)}`, 10_000) as Promise<SystemView>;

/** The tab's read (polled) and `rebuild(parts)`: the owner's own change, read back at once. */
export function useSystemView(view: SystemViewName) {
  const client = useQueryClient();
  const key = systemViewKey(view);
  const query = useQuery<SystemView>({queryKey: key, queryFn: () => readSystemView(view), retry: false, staleTime: 5_000,
    refetchInterval: VIEW_POLL_MS[view], ...POLL_DEFAULTS});
  const rebuild = async (parts: string[]) => {
    const body = await readSystemView(view, parts);
    client.setQueryData(key, body);
    return body;
  };
  return {...query, part: (name: string) => partOf(query, name), rebuild};
}
