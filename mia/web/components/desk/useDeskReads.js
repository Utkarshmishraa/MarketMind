'use client';
// T-1574: the React Desk's reads. A THIN adapter over the app's ONE client data layer (T-586: lib/get-json -> the tab's
// data hub: one leader tab per browser, ETag 304s, list deltas; push first: a change event of the Orchestrator stream
// re-reads what it names at once, useDataHubBridge). T-1607: the sources the shell and the Charts list also read are the
// shared datasets (hooks/query-core DATASETS: monitorDesk, deskIdeas, deskInbox, riskDay; one cache entry for every
// reader); the Desk's other sources keep their desk-model.js SOURCES periods with the same hub keys. The shell's one
// session/mode answer comes from lib/shell-session, so no URL is read twice. Like the old Desk's data object
// (desk-v2.js sub), each source keeps its LAST answer through a failed refresh with its read time (`at`) and the failure
// in words (`err`): /monitor's rows stay with "Orchestrator DOWN · rows as of" (monitorError), the NIFTY watch says
// "last answer (refresh failed)" (desk-watch.js afterFailure); /risk-day and the family evidence never show a last
// good figure after a failure (unknown, as the old Desk).
import {useEffect, useMemo, useRef, useState} from 'react';
import {useQueries, useQuery, useQueryClient} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {canonicalKey, pollPeriod} from '@/lib/data-hub';
import {rebuildRetry, refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {datasetKey, datasetQuery, useServedSchedule} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {M, F, deskApi, deskSource} from './desk-core';

// the sources this Desk reads (TEST replay and the alert cap: useDeskTest.js; /test-mode: the app's hooks/useTestMode)
const NAMES = ['monitor', 'picks', 'observed', 'plan', 'budget', 'ideas', 'config', 'history', 'alertHistory', 'dayPolicy', 'niftyCtx', 'familyEvidence', 'watch', 'acks', 'outcomes'];
// T-1607: the Desk sources that are shared datasets (the same URL as desk-model.js SOURCES; tests/e2e checks it)
export const DESK_DATASETS = Object.freeze({monitor: 'monitorDesk', ideas: 'deskIdeas', history: 'deskInbox'});
export const DESK_KEY = 'react-desk';
const urlOf = name => (name === 'alertHistory' ? `${deskSource('alertHistory')}?date=${encodeURIComponent(F.todayIst())}` : deskSource(name));

// T-1715: the plan's `rebuilding: true` answer is asked again once ~5 s later (lib/poll-cadence, the Dashboard's rule too)
const RETRY = Object.freeze({plan: rebuildRetry()});
export const deskReadMaxAge = name => (RETRY[name]?.freshRead() ? 0 : Math.floor(M.SOURCES[name].ms * 0.8));
export const deskReadPeriod = (name, data) => {
  const ms = sessionPeriod(pollPeriod(urlOf(name), M.SOURCES[name].ms));
  return RETRY[name] && ms ? RETRY[name].period(data, ms) : ms;
};

export function useDeskReads({outcomes = false} = {}) {
  const queries = useQueries({queries: NAMES.map(name => (DESK_DATASETS[name] ? datasetQuery(DESK_DATASETS[name]) : {
    queryKey: [DESK_KEY, name], queryFn: () => getJson(urlOf(name), {maxAgeMs: deskReadMaxAge(name)}),
    meta: {hub: canonicalKey(urlOf(name))}, enabled: name !== 'outcomes' || outcomes,
    // time-awareness G10 #10: off-market every Desk source polls at the one slow cadence and re-reads when the tab comes back
    refetchInterval: query => deskReadPeriod(name, query.state.data), refetchIntervalInBackground: false,
    refetchOnWindowFocus: refetchOnReturn, retry: false,
    staleTime: Math.min(M.SOURCES[name].ms, 15_000),
  }))});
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
  const stamp = queries.map(q => `${q.dataUpdatedAt}:${q.errorUpdatedAt}`).join('|') + `|${risk.dataUpdatedAt}|${risk.errorUpdatedAt}|${indices.dataUpdatedAt}|${session ? 1 : 0}|${sessionDays ? 1 : 0}`;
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
  }, [stamp]);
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
  return eventId ? {state: q.data ? 'ok' : q.error ? 'error' : 'loading', body: q.data, reason: q.error?.message || null} : null;
}

/** The Desk's clock: re-rendered every `ms` (the model's ages and phases read `now`); a fixed clock in a test stays fixed. */
export function useDeskNow(ms = 15000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(t); }, [ms]);
  return now;
}
