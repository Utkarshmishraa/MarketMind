'use client';
// T-1574: the React Desk's reads. A THIN adapter over the app's ONE client data layer (T-586: lib/get-json -> the tab's
// data hub: one leader tab per browser, ETag 304s, list deltas; push first: a change event of the Orchestrator stream
// re-reads what it names at once, useDataHubBridge). T-1607: the sources the shell and the Charts list also read are the
// shared datasets (hooks/query-core DATASETS: monitor, deskIdeas, deskInbox, riskDay; one cache entry for every
// reader); the Desk's other sources keep their desk-sources.js SOURCES periods with the same hub keys. The shell's one
// session/mode answer comes from lib/shell-session, so no URL is read twice. Like the old Desk's data object
// (desk-v2.js sub), each source keeps its LAST answer through a failed refresh with its read time (`at`) and the failure
// in words (`err`): /monitor's rows stay with "Orchestrator DOWN · rows as of" (monitorError), the NIFTY watch says
// "last answer (refresh failed)" (desk-watch.js afterFailure); /risk-day and the family evidence never show a last
// good figure after a failure (unknown, as the old Desk).
import {useEffect, useMemo, useRef, useState} from 'react';
// T-2524: the read table and each read's query options are ./desk-reads.js, which the Desk page starts before this code
// has downloaded (startDeskReads); the same keys here, so those reads are joined, never repeated.
import {useQueries, useQuery, useQueryClient} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {datasetKey, datasetQuery, useDeskView, useServedSchedule} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {M, deskApi} from './desk-core';
import {DESK_DATASETS, DESK_KEY, DESK_READ_NAMES as NAMES, deskReadQuery} from './desk-reads';

export function useDeskReads({outcomes = false} = {}) {
  useDeskView();   // T-2592: the Desk view of the tab's one /monitor read while the Desk is drawn
  const queries = useQueries({queries: NAMES.map(name => deskReadQuery(name, {outcomes}))});
  const risk = useQuery(datasetQuery('riskDay'));
  // T-2394: the index watch row's live index price is the shell's ONE /api/market/indices read (a reader: no timer here)
  const indices = useMarketIndices();
  const session = useShellSession();
  // the exchange days of the shell's config/context read (carried ideas' next session and days to expiry, Day replay)
  const sessionDays = useServedSchedule()?.session_days?.days || null;
  const seen = useRef(new Map());   // the last /monitor row of each position seen while open (the after-close review)
  const by = Object.fromEntries(NAMES.map((n, i) => [n, queries[i]]));
  const monitor = by.monitor.data ?? null;
  useEffect(() => { (monitor?.active || []).forEach(r => { if (r && r.key != null && !r.closing) seen.current.set(String(r.key), r); }); }, [monitor]);
  // T-2573: the reads object follows each answer itself (data, error and read time), never its time stamps alone. A read
  // the Desk page started (startDeskReads) that failed, then failed again on the Desk's mount within one clock tick (a
  // fixed test clock; two answers in one millisecond), kept its errorUpdatedAt, so the Desk never saw the failure: the
  // Favoured side KPI stayed "Loading" and the strip never became ready.
  const answers = [...queries.flatMap(q => [q.data, q.error, q.dataUpdatedAt]), risk.data, risk.error, risk.dataUpdatedAt, indices.data, session, sessionDays];
  return useMemo(() => {
    const at = {}, err = {};
    NAMES.forEach(n => { if (by[n].dataUpdatedAt) at[n] = by[n].dataUpdatedAt; if (by[n].error) err[n] = by[n].error.message || 'unavailable'; });
    if (risk.dataUpdatedAt) at.riskDay = risk.dataUpdatedAt;
    if (risk.error) err.riskDay = risk.error.message || 'unavailable';
    const cfg = by.config.data;
    const ideas = by.ideas.data;
    return {
      monitor, monitorError: err.monitor || null,   // T-1607: the last rows stay, marked (V.monitorDownLine)
      picks: by.picks.data ?? null, observed: by.observed.data ?? null, plan: by.plan.data ?? null, budget: by.budget.data ?? null,
      session: session || null, sessionDays, riskDay: risk.error ? null : risk.data ?? null,
      ideas: ideas ? ideas.items || [] : null,
      limits: cfg ? {...(cfg.risk_limits || {}), backtest_gate: cfg.backtest_gate || null, staged: cfg.parameters?.staged || null} : null,
      history: by.history.data ? M.decidedEntriesToday(by.history.data.items) : null,
      alertHistory: by.alertHistory.data ? (Array.isArray(by.alertHistory.data.items) ? by.alertHistory.data.items : []) : null,
      dayPolicy: by.dayPolicy.data ?? null,
      niftyCtx: by.niftyCtx.data ?? null, niftyCtxError: by.niftyCtx.error || null,
      familyEvidence: by.familyEvidence.error ? {error: err.familyEvidence} : by.familyEvidence.data ?? null,   // "Measured: unavailable", never the last verdict
      watch: by.watch.data ?? (by.watch.error ? null : undefined),   // the last answer; NiftyDrawer marks it (afterFailure)
      acks: by.acks.data ?? null, outcomes: by.outcomes.data ?? null, indices: indices.data ?? null,
      seen: seen.current, at, err,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, answers);
}

/**
 * T-2558: a Desk read that failed, as the shared ErrorState's props ({what, lastGood, detail, onRetry}) or null: what
 * could not be read in plain words, when its last good answer arrived, the raw reason only for Details, and a Retry that
 * re-reads that one source (`refresh(name)`).
 */
export function readFailure(reads, refresh, name, what) {
  const error = reads?.err?.[name];
  return error ? {what, lastGood: reads.at?.[name] || null, detail: error, onRetry: () => refresh(name)} : null;
}

/** Re-read every Desk source now (the header's Refresh, and after a recorded decision). */
export function useDeskRefresh() {
  const client = useQueryClient();
  return (name) => {
    if (name) return client.invalidateQueries({queryKey: DESK_DATASETS[name] ? datasetKey(DESK_DATASETS[name]) : [DESK_KEY, name]});
    return Promise.all([client.invalidateQueries({queryKey: [DESK_KEY]}),
      ...Object.values(DESK_DATASETS).map(d => client.invalidateQueries({queryKey: datasetKey(d)}))]);
  };
}

/**
 * T-602: the open idea card's evidence from GET /inbox/{event_id} (only while its case is open; re-read every 15 s, a
 * failed read again after 5 s). {state: 'loading' | 'ok' | 'error', body, reason} for desk-model.js withCaseDetail.
 */
export function useCaseDetail(eventId) {
  const q = useQuery({queryKey: [DESK_KEY, 'detail', eventId], enabled: Boolean(eventId),
    queryFn: async () => { const r = await getJson(deskApi(`/inbox/${encodeURIComponent(eventId)}?mode=live`), {maxAgeMs: 12_000}); return r?.item && typeof r.item === 'object' ? r.item : r; },
    refetchInterval: query => (query.state.error ? 5000 : 15000), retry: false, refetchOnWindowFocus: false});
  // T-2558: the Decision card's failed-read state retries this read only (refetch) and names its last good answer (at)
  return eventId ? {state: q.data ? 'ok' : q.error ? 'error' : 'loading', body: q.data, reason: q.error?.message || null,
    at: q.dataUpdatedAt || null, refetch: () => q.refetch()} : null;
}

/** The Desk's clock: re-rendered every `ms` (the model's ages and phases read `now`); a fixed clock in a test stays fixed. */
export function useDeskNow(ms = 15000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(t); }, [ms]);
  return now;
}
