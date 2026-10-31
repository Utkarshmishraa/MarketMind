'use client';
// T-1227: every read and write of the Personal trades page (components/personal), on React Query (one key per endpoint,
// QUERY_KEYS). The page container calls these hooks, maps the answers (components/personal/page-model.js) and renders
// the view; no component fetches or polls by itself. Read-only towards the broker: the browser only talks to MIA's
// Trade Tracker, Orchestrator and Server through this origin; nothing here places, modifies or cancels an order.
//
// Cadence (unchanged from the usePoll version, live 8 Oct 2026 "UI shows my trades late"):
// - positions every 15 s (in session too, T-1767 G10 lead decision; 5 s only while the phase is unknown and a position is
//   open; personalPollMs; the positions dataset);
// - live prices every 1 s while a position is open (LIVE_PRICES_MS; the prices dataset);
// - Kite positions every 15 s (the money at risk is on each position, risk_now; the header reads risk-day itself);
// - off-market (the shell's session/mode answer, lib/poll-cadence) every read above at most every 15 min (time-awareness
//   G10 #1: 1 s prices + 5 s positions all night with a carried position were ~4,300 requests an hour per browser);
// - closed trades every 30 s only while the exchange session is open (PERSONAL_TRADES_SESSION_POLL_MS), as the lean
//   list (T-2241: view=list, ETag / 304: an unchanged list sends no body); the selected closed trade's whole file
//   (execution, fills, full review) once per selection and again only when its row's rev changes;
// - analytics only on the Performance view.
// Every poll pauses while the tab is hidden and re-reads when it is visible again. A failed refresh keeps the last
// rows and reports the reason (pollState).
import {useMemo} from 'react';
import {keepPreviousData, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {addSessionNote, addSessionScreenshot, backendFetch, getSessionNotes} from '@/lib/api-client';
import {serverBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {adoptIdeaPlan, getPersonalAnalytics, getPersonalTrade, getPersonalTrades, importTradebook, setPersonalPlan, syncPersonal, withTradeDetail} from '@/lib/personal-trades';
import {PERSONAL_TRADES_SESSION_POLL_MS} from '@/lib/personal-poll';
import {marketPhase, sessionPeriod} from '@/lib/poll-cadence';
import {useShellSession} from '@/lib/shell-session';
import {hasOpenPosition} from '@/components/personal/live-prices';
import {datasetKey, datasetQuery, pollState, QUERY_KEYS} from './query-core';

type Body = Record<string, unknown> & {items?: unknown[]; sync?: {market?: string} | null};
type Range = {from?: string; to?: string};

const PERSONAL_POLL = {refetchIntervalInBackground: false, refetchOnWindowFocus: true, retry: false, staleTime: 0} as const;

// T-796: Kite's own Positions view (read-only), to show its figures beside MIA's legs and reconcile the day total
export const loadKitePositions = () => getJson(`${serverBaseUrl()}/broker/kite/positions`, {maxAgeMs: 12_000});
export function kitePositionsQuery() {
  return {queryKey: QUERY_KEYS.kitePositions, queryFn: loadKitePositions, ...PERSONAL_POLL,
    refetchInterval: () => sessionPeriod(15_000)};
}
// 8 Oct: each open position's price from the Kite stream tick (or the REST snapshot labelled delayed), with the time this
// tab received it (the age counts from the price's own tick time; receivedAt only orders a late answer)
const withReceivedAt = (body: Body) => ({...body, receivedAt: Date.now()});
/** "From" after "To" reads nothing: the page says why and keeps the last rows (placeholderData). */
export function rangeProblem(range: Range | null | undefined) {
  return range?.from && range?.to && range.from > range.to ? '"From" must be on or before "To".' : '';
}
export function personalTradesQuery(range: Range, sessionOpen: boolean) {
  return {queryKey: QUERY_KEYS.personalTrades({from: range?.from, to: range?.to}), queryFn: () => getPersonalTrades({...range, view: 'list'}, backendFetch),
    ...PERSONAL_POLL, enabled: !rangeProblem(range), placeholderData: keepPreviousData, refetchOnWindowFocus: sessionOpen,
    refetchInterval: sessionOpen ? PERSONAL_TRADES_SESSION_POLL_MS : (false as const)};
}
/** T-2241: the selected closed trade's whole file; keyed by its row's rev, so a changed leg is read again and an
 * unchanged one never (no poll of its own). */
export function personalTradeQuery(id: string | null, rev: string | null) {
  return {queryKey: QUERY_KEYS.personalTrade(id || '', rev || ''), queryFn: () => getPersonalTrade(id as string, backendFetch),
    ...PERSONAL_POLL, enabled: Boolean(id), refetchOnWindowFocus: false, staleTime: Infinity};
}
export function personalAnalyticsQuery(period: string, enabled: boolean) {
  return {queryKey: QUERY_KEYS.personalAnalytics(period), queryFn: () => getPersonalAnalytics(period, backendFetch),
    ...PERSONAL_POLL, refetchOnWindowFocus: false, enabled, placeholderData: keepPreviousData};
}

/** All reads of the page. `plan` is model.readPlan({view}); `range` the Earlier lane's dates; `period` Performance's;
 * `selectedId` the selected trade: when it is a closed leg of the lean list, its whole file is read and laid over it. */
export function usePersonalTrades({plan, range, period, selectedId = null}: {plan: {analytics: boolean}; range: Range; period: string;
  selectedId?: string | null}) {
  // the positions and prices datasets (query-core DATASETS): the same reads as the shell, Charts and Portfolio
  const positionsQ = useQuery(datasetQuery<Body>('personalPositions') as any) as any;
  const positions = pollState<Body>(positionsQ);
  const live = pollState<Body>(useQuery(datasetQuery<Body>('personalPrices', {enabled: hasOpenPosition(positions.data), select: withReceivedAt}) as any) as any);
  const kitePositions = pollState<Body>(useQuery(kitePositionsQuery()));
  const sessionOpen = marketPhase(useShellSession()) === 'session';   // the shell's one session/mode answer
  const tradesQ = useQuery(personalTradesQuery(range, sessionOpen));
  const problem = rangeProblem(range);
  const listed = pollState(tradesQ);
  // T-2241: the selected closed leg's whole file over its list facts (only while the row is a lean list row)
  const row = selectedId ? ((listed.data as Body | null)?.items as Array<{id?: string; rev?: string; view?: string}> | undefined)?.find(t => t?.id === selectedId) : undefined;
  const tradeQ = useQuery(personalTradeQuery(row?.view === 'list' ? selectedId : null, row?.rev || null));
  const trade = pollState(tradeQ);
  const merged = useMemo(() => withTradeDetail(listed.data, trade.data), [listed.data, trade.data]);   // one body per answer
  const trades = {...listed, data: merged,
    error: problem || (tradesQ.error ? (tradesQ.error as Error).message || 'unavailable' : '')};
  const analytics = pollState(useQuery(personalAnalyticsQuery(period, plan.analytics)));
  return {positions, live, kitePositions, trades, analytics, trade};
}

/** Writes: Sync now, my own-trade plan, the Console tradebook import. Each re-reads what it changed. */
export function usePersonalActions() {
  const client = useQueryClient();
  const refreshRows = () => Promise.all([
    client.invalidateQueries({queryKey: datasetKey('personalPositions')}),
    client.invalidateQueries({queryKey: ['tracker-personal-trades']}),
  ]);
  const sync = useMutation({mutationFn: () => syncPersonal(backendFetch), onSuccess: refreshRows});
  const plan = useMutation({mutationFn: ({id, value}: {id: string; value: Record<string, unknown>}) => setPersonalPlan(id, value, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: datasetKey('personalPositions')})});
  // T-2513: "Track with this plan" (the shell's alerts feed shows the new link on its next read)
  const adopt = useMutation({mutationFn: (offer: {positionId: string; ideaId: string; reason?: string}) => adoptIdeaPlan(offer, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: datasetKey('personalPositions')})});
  const tradebook = useMutation({mutationFn: (file: File) => importTradebook(file, backendFetch),
    onSuccess: () => client.invalidateQueries({queryKey: ['tracker-personal-trades']})});
  return {
    sync: () => sync.mutateAsync(),
    syncing: sync.isPending,
    setPlan: (id: string, value: Record<string, unknown>) => plan.mutateAsync({id, value}),
    adoptPlan: (offer: {positionId: string; ideaId: string; reason?: string}) => adopt.mutateAsync(offer),
    importTradebook: (file: File) => tradebook.mutateAsync(file),
    refreshRows,
  };
}

// T-2507 C: the evening notes (Trades > History > Journal and evening notes; moved from System > Checks). The notes key is
// the one System used ('server', '/session/notes'), so both read one cache; screenshots are counted from the server's
// own list for its day. Notes and screenshots stay on this machine (the server's session folder).
export const EVENING_KEYS = {notes: ['server', '/session/notes'] as const, screenshots: ['server', '/session/screenshots'] as const};
export function useEveningNotes() {
  const client = useQueryClient();
  const notes = pollState(useQuery({queryKey: EVENING_KEYS.notes, queryFn: getSessionNotes, ...PERSONAL_POLL, refetchInterval: 60_000}));
  const shots = pollState(useQuery({queryKey: EVENING_KEYS.screenshots, queryFn: () => getJson(`${serverBaseUrl()}/session/screenshots`),
    ...PERSONAL_POLL, refetchInterval: 300_000}));
  const note = useMutation({mutationFn: ({text, category}: {text: string; category: string}) => addSessionNote(text, category),
    onSuccess: () => client.invalidateQueries({queryKey: EVENING_KEYS.notes})});
  const shot = useMutation({mutationFn: (payload: Record<string, unknown>) => addSessionScreenshot(payload),
    onSuccess: () => client.invalidateQueries({queryKey: EVENING_KEYS.screenshots})});
  return {notes, screenshots: shots,
    saveNote: (text: string, category: string) => note.mutateAsync({text, category}),
    saveScreenshot: (payload: Record<string, unknown>) => shot.mutateAsync(payload)};
}
