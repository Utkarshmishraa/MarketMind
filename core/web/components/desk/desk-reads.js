// T-2524 (next build 31 Oct: the Desk's code is one ~216 KB gzip chunk, loaded after the page's first paint): the Desk's
// read table as React Query options, apart from the Desk's code. Its imports are the read table (lib/desk-logic/
// desk-sources.js) and what the shell already loaded (the data layer, the cadence rule, the IST day), so the Desk page
// (app/orchestrator/page.jsx) starts its 15 reads (startDeskReads) while that chunk is still downloading, and the Desk's
// own hook (useDeskReads.js) then finds them in flight or answered under the same keys: never a second request.
// T-1645: the React Desk's ONE URL rule: the Desk reaches the Orchestrator only through the app's orchestrator proxy
// (lib/backend-transport orchestratorBaseUrl), resolved at call time (the browser's prefix, never the server's).
import {getJson} from '@/lib/get-json';
import {canonicalKey, pollPeriod} from '@/lib/data-hub';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {rebuildRetry, refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {claimDeskView, datasetQuery} from '@/hooks/query-core';
import {deskMonitorOf} from '@/components/alerts-global/monitor-paths';
import deskSources from '@/lib/desk-logic/desk-sources.js';
import formatCore from '@/lib/desk-logic/desk-format-core.js';

const {API_BASE, SOURCES} = deskSources;
export {SOURCES as DESK_SOURCES};

export const deskUrl = path => `${orchestratorBaseUrl()}${path}`;
/** An Orchestrator API path under API_BASE through the proxy: deskApi('/picks'); deskApi() is the base itself. */
export const deskApi = (path = '') => deskUrl(`${API_BASE}${path}`);
/** A desk-sources.js read through the proxy. */
export const deskSource = name => deskUrl(SOURCES[name].url);

// the sources this Desk reads (TEST replay and the alert cap: useDeskTest.js; /test-mode: the app's hooks/useTestMode)
export const DESK_READ_NAMES = Object.freeze(['monitor', 'picks', 'observed', 'plan', 'budget', 'ideas', 'config', 'history', 'alertHistory', 'dayPolicy', 'niftyCtx', 'familyEvidence', 'watch', 'acks', 'outcomes']);
// T-1607: the Desk sources that are shared datasets (the same URL as desk-sources.js SOURCES; tests/e2e checks it)
export const DESK_DATASETS = Object.freeze({monitor: 'monitor', ideas: 'deskIdeas', history: 'deskInbox'});
export const DESK_KEY = 'react-desk';
const urlOf = name => (name === 'alertHistory' ? `${deskSource('alertHistory')}?date=${encodeURIComponent(formatCore.todayIst())}` : deskSource(name));

// T-1715: the plan's `rebuilding: true` answer is asked again once ~5 s later (lib/poll-cadence, the Dashboard's rule too)
const RETRY = Object.freeze({plan: rebuildRetry()});
export const deskReadMaxAge = name => (RETRY[name]?.freshRead() ? 0 : Math.floor(SOURCES[name].ms * 0.8));
// T-2615: a read whose answer states how often it changes is polled at that period, never faster: the picks board is
// re-evaluated every picks.yaml board.evaluate_seconds (served as rules.evaluate_seconds), so reading it more often only
// re-reads the same board. desk-sources.js `ms` is the period only until the first answer states its own.
const OWN_PERIOD = Object.freeze({picks: data => Number(data?.rules?.evaluate_seconds) * 1000});
export const ownPeriod = (name, data) => {
  const ms = OWN_PERIOD[name] ? OWN_PERIOD[name](data) : NaN;
  return Number.isFinite(ms) && ms > 0 ? ms : SOURCES[name].ms;
};
export const deskReadPeriod = (name, data) => {
  const ms = sessionPeriod(pollPeriod(urlOf(name), ownPeriod(name, data)));
  return RETRY[name] && ms ? RETRY[name].period(data, ms) : ms;
};

/** The React Query options of one Desk read (`outcomes`: the session outcomes are read only when asked for). */
export function deskReadQuery(name, {outcomes = false} = {}) {
  // T-2592: the tab's one /monitor read (the Desk claims its view, claimDeskView); a compact answer kept from before the
  // claim is not the Desk's (deskMonitorOf: null until the Desk's own view arrives)
  if (name === 'monitor') return datasetQuery('monitor', {select: deskMonitorOf});
  if (DESK_DATASETS[name]) return datasetQuery(DESK_DATASETS[name]);
  return {
    queryKey: [DESK_KEY, name], queryFn: () => getJson(urlOf(name), {maxAgeMs: deskReadMaxAge(name)}),
    meta: {hub: canonicalKey(urlOf(name))}, enabled: name !== 'outcomes' || outcomes,
    // time-awareness G10 #10: off-market every Desk source polls at the one slow cadence and re-reads when the tab comes back
    refetchInterval: query => deskReadPeriod(name, query.state.data), refetchIntervalInBackground: false,
    refetchOnWindowFocus: refetchOnReturn, retry: false,
    staleTime: Math.min(SOURCES[name].ms, 15_000),
  };
}

/** The Desk page's head start: every read the Desk's first render needs (and the day's risk, a shared dataset), started
 *  now in `client`'s cache. A read that is already fresh or in flight is not asked again (React Query's own rule).
 *  T-2592: claims the Desk view of the tab's one /monitor read first; returns its release (the page's unmount). */
export function startDeskReads(client) {
  const release = claimDeskView(client);
  const queries = [...DESK_READ_NAMES.map(name => deskReadQuery(name)), datasetQuery('riskDay')].filter(q => q.enabled !== false);
  // prefetchQuery never throws: a failed read is kept as that query's error, which the Desk's own hook shows and re-reads
  for (const q of queries) client.prefetchQuery(q);
  return release;
}
