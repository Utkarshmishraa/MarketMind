'use client';
// T-1601 (part B): the React Desk's TEST replay mode and the daily alert cap, as the old Desk (desk-v2.js setTest, sub
// 'testMode', alertCap). TEST shows a finished Test-a-day run's queue (T-1851: the old recorded replay queue, GET
// /inbox?mode=replay, is retired), labelled TEST DATA everywhere, never forwarded and never approvable; it is offered only
// when GET /test-mode says so (never in the live session: desk-format.js testGate fails closed) and is never remembered
// across reloads. The cap (GET /ui-prefs/alert-cap, the Alerts/day choice saved for every device) folds today's
// later new ideas into one line (desk-model.js capFold). Same query layer and keys family as useDeskReads.js; /test-mode
// is the app's one shared read (hooks/useTestMode).
// T-1392 / T-1923: a finished Backtest Test-a-day run can open here as the TEST queue: the Desk reads
// GET /test-day/runs/{id}/desk?at= at the TEST time slider's instant (every minute of the run's window; it starts at the
// window's start), so moving the slider changes the queue. Off again with Live, or when the gate closes.
import {useCallback, useEffect, useRef, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {refreshTestMode, useTestMode} from '@/hooks/useTestMode';
import {M, F, REVIEW, deskApi} from './desk-core';
import {DESK_KEY, DESK_SOURCES, deskSource} from './desk-reads';

const read = (name, enabled = true) => ({queryKey: [DESK_KEY, name], queryFn: () => getJson(deskSource(name)), enabled,
  refetchInterval: DESK_SOURCES[name].ms, refetchIntervalInBackground: false, refetchOnWindowFocus: false, retry: false,
  staleTime: Math.min(DESK_SOURCES[name].ms, 15_000)});

/** {on, set(on), gate, mode, queue, loading, error, cap, capOpen, toggleCap, opts, run, at, steps, pick(run), setAt(ms)}:
 *  `opts` goes into desk-model buildDesk. */
export function useDeskTest() {
  const [want, setWant] = useState(false);
  const [deepLinked, setDeepLinked] = useState(false);
  const [capOpen, setCapOpen] = useState(false);
  const {status, gate} = useTestMode();   // the app's one shared /test-mode read and THE gate (a failed read closes it)
  const on = Boolean(want && gate.available);   // 8 Oct: never during the live session; off again when the gate closes
  const [run, setRun] = useState(null);   // T-1392: the Test-a-day run on the desk ({id, session, window}) or null
  const [at, setAt] = useState(null);
  useEffect(() => { if (want && !gate.available) { setWant(false); setRun(null); } }, [want, gate.available]);
  const steps = run ? REVIEW.testDaySteps(run.window) : [];
  const atIso = run && at != null ? new Date(at).toISOString() : null;
  const dq = useQuery({queryKey: [DESK_KEY, 'testDay', run?.id || '', atIso], enabled: Boolean(on && run && atIso), retry: false,
    refetchOnWindowFocus: false, staleTime: Infinity,   // a finished run never changes
    queryFn: () => getJson(`${deskApi()}/test-day/runs/${encodeURIComponent(run.id)}/desk?at=${encodeURIComponent(atIso)}`)});
  // T-1946 (live 29 Oct: TEST data on, every lane 0): TEST with no run picked showed nothing. It now opens the newest
  // finished Test-a-day run; with none, the lane says why (the last run's failure, in words) and how to start one.
  const runsQ = useQuery({queryKey: [DESK_KEY, 'testDayRuns'], enabled: Boolean(on && !run), retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/test-day/runs`)});
  const latest = on && !run && runsQ.data ? REVIEW.testDayLatest(runsQ.data) : null;
  const noRun = on && !run && runsQ.data && !latest ? REVIEW.testDayNoRun(runsQ.data) : null;
  const capQ = useQuery(read('alertCap'));
  const v = capQ.data?.value;
  const cap = Number.isInteger(v) && v > 0 ? v : null;
  // a Test-a-day run: its own day at the slider time; TEST without a run shows no rows (desk-rows says where to start one)
  const queue = on && run && dq.data ? F.testQueueRows(dq.data, run.session) : null;
  const error = on && run && !dq.data && dq.error ? dq.error.message || 'unavailable'
    : on && !run && runsQ.error ? `the Test-a-day runs could not be read (${runsQ.error.message || 'unavailable'})` : null;
  const loading = Boolean(on && ((run && !dq.data && !dq.error) || (!run && !runsQ.data && !runsQ.error)));
  const client = useQueryClient();
  // A toggle re-reads the gate at once: off-market it polls slowly (lib/poll-cadence).
  const set = useCallback(next => {
    setWant(Boolean(next));
    if (!next) setRun(null);
    refreshTestMode(client);
  }, [client]);
  const pick = useCallback(r => {   // T-1392: a finished Test-a-day run on the desk, from its window's start
    const first = REVIEW.testDaySteps(r?.window)[0];
    if (first == null) return;
    setRun({id: r.id, session: r.session, window: r.window}); setAt(first); setWant(true);
    refreshTestMode(client);
  }, [client]);
  useEffect(() => { if (latest) pick(latest); }, [latest?.id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Part 9 (owner 4 Nov 2026, "Test Data shows nothing"): root cause: a run opened at its window's first minute (09:15),
  // before any idea arrived, so the TEST queue was empty with no reason. The first answer of a run moves the slider once
  // to its first row's minute (the server's first_at); after that the trader's slider is never moved for them.
  const jumped = useRef('');
  useEffect(() => {
    if (!run || !dq.data || jumped.current === run.id) return;
    jumped.current = run.id;
    const first = REVIEW.testDayFirstStep(dq.data, steps);
    if (first != null && first !== at && !(dq.data.items || []).length) setAt(first);
  }, [run?.id, dq.data]);   // eslint-disable-line react-hooks/exhaustive-deps
  const empty = on && run && dq.data ? REVIEW.testDayEmpty(dq.data, run, at) : '';
  useEffect(() => {
    if (deepLinked || typeof window === 'undefined') return;
    const id = new URLSearchParams(window.location.search).get('testRun');
    if (!id) return;
    setDeepLinked(true);
    getJson(`${deskApi()}/test-day/runs`).then(data => {
      const run = (Array.isArray(data?.runs) ? data.runs : []).find(item => String(item.run_id || '') === id);
      if (run) pick({...run, id: run.run_id});
    }).catch(() => {});
  }, [deepLinked, pick]);
  const toggleCap = useCallback(() => setCapOpen(o => !o), []);
  const capAnswered = Boolean(capQ.dataUpdatedAt || capQ.errorUpdatedAt);   // T-1607: the phone boot hold waits for it
  return {on, set, gate, mode: status ?? null, queue, loading, error, cap, capOpen, toggleCap, capAnswered,
    run: on ? run : null, at, steps, pick, setAt, noRun,
    opts: {test: on, alertCap: cap, capOpen, testLoading: loading, testError: error, testNoRun: noRun, testEmpty: empty}};
}
