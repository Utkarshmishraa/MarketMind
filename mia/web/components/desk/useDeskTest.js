'use client';
// T-1601 (part B): the React Desk's TEST replay mode and the daily alert cap, as the old Desk (desk-v2.js setTest, sub
// 'testMode' / 'testQueue', alertCap). TEST shows a RECORDED session's queue (GET /inbox?mode=replay&view=queue), labelled
// TEST DATA everywhere, never forwarded and never approvable; it is offered only when GET /test-mode says so (never in the
// live session: desk-format.js testGate fails closed) and is never remembered across reloads. The replay queue is read
// only while TEST is on. The cap (GET /ui-prefs/alert-cap, the Alerts/day choice saved for every device) folds today's
// later new ideas into one line (desk-model.js capFold). Same query layer and keys family as useDeskReads.js; /test-mode
// is the app's one shared read (hooks/useTestMode).
import {useCallback, useEffect, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {refreshTestMode, useTestMode} from '@/hooks/useTestMode';
import {M, F, deskSource} from './desk-core';
import {DESK_KEY} from './useDeskReads';

const read = (name, enabled = true) => ({queryKey: [DESK_KEY, name], queryFn: () => getJson(deskSource(name)), enabled,
  refetchInterval: M.SOURCES[name].ms, refetchIntervalInBackground: false, refetchOnWindowFocus: false, retry: false,
  staleTime: Math.min(M.SOURCES[name].ms, 15_000)});

/** {on, set(on), gate, mode, queue, loading, error, cap, capOpen, toggleCap, opts}: `opts` goes into desk-model buildDesk. */
export function useDeskTest() {
  const [want, setWant] = useState(false);
  const [capOpen, setCapOpen] = useState(false);
  const {status, gate} = useTestMode();   // the app's one shared /test-mode read and THE gate (a failed read closes it)
  const on = Boolean(want && gate.available);   // 8 Oct: never during the live session; off again when the gate closes
  useEffect(() => { if (want && !gate.available) setWant(false); }, [want, gate.available]);
  const tq = useQuery(read('testQueue', on));
  const capQ = useQuery(read('alertCap'));
  const v = capQ.data?.value;
  const cap = Number.isInteger(v) && v > 0 ? v : null;
  const queue = on && tq.data ? F.testQueueRows(tq.data, F.todayIst()) : null;   // FT-07: today's rows, else the latest replay day
  const error = on && !tq.data && tq.error ? tq.error.message || 'unavailable' : null;
  const loading = Boolean(on && !tq.data && !tq.error);
  const client = useQueryClient();
  // A toggle re-reads the gate (and the replay queue) at once: off-market both poll slowly (lib/poll-cadence).
  const set = useCallback(next => {
    setWant(Boolean(next));
    refreshTestMode(client);
    if (next) client.invalidateQueries({queryKey: [DESK_KEY, 'testQueue']});
  }, [client]);
  const toggleCap = useCallback(() => setCapOpen(o => !o), []);
  const capAnswered = Boolean(capQ.dataUpdatedAt || capQ.errorUpdatedAt);   // T-1607: the phone boot hold waits for it
  return {on, set, gate, mode: status ?? null, queue, loading, error, cap, capOpen, toggleCap, capAnswered,
    opts: {test: on, alertCap: cap, capOpen, testLoading: loading, testError: error}};
}
