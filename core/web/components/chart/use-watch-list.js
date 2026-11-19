'use client';
// T-3758: Charts' manual watch list, read from the server (lib/personal-watch, the Tracker's user_watch table) so a name added
// on the phone shows on the PC. The first load imports the old browser list once (the server marks it done, even for an
// empty list) and deletes the old browser key. Evidence only: never an idea, an alert or an order.
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {WATCH_KEY, addWatch, getWatchList, importWatch, removeWatch, watchItems} from '@/lib/personal-watch';
import {clearLegacyWatch, readLegacyWatch} from '@/lib/chart-manual-watch';

/** The one-time import: when the server has not imported yet, the old browser list goes up (an empty one too, so the server
 *  marks it done) and the old key is deleted only after the server answered. -> the server's list, or null when nothing was
 *  to do. A failed import throws and leaves the key for the next read. */
export async function importOldList(data, storage, importer = importWatch) {
  if (!data || data.imported) return null;
  const list = await importer(readLegacyWatch(storage));
  clearLegacyWatch(storage);
  return list;
}

export function useWatchList(storage = typeof window === 'undefined' ? null : window.localStorage) {
  const client = useQueryClient();
  const q = useQuery({queryKey: WATCH_KEY, queryFn: getWatchList, staleTime: 30_000, retry: false, refetchOnWindowFocus: true});
  const [message, setMessage] = useState('');
  const importing = useRef(false);
  useEffect(() => {   // once per server that has not imported yet: the browser's old list goes up, then its key is deleted
    if (!q.data || q.data.imported || importing.current) return;
    importing.current = true;
    importOldList(q.data, storage).then(list => { if (list) client.setQueryData(WATCH_KEY, list); })
      .catch(() => { importing.current = false; });   // the old key stays; the next read tries again
  }, [q.data, client, storage]);
  const items = useMemo(() => watchItems(q.data), [q.data]);
  const run = useCallback(async job => {
    try { client.setQueryData(WATCH_KEY, await job()); setMessage('Saved'); }
    catch (e) { setMessage(e?.message || 'Your watch list could not be saved.'); }
  }, [client]);
  return {items, message, loading: q.isPending, failed: q.isError ? (q.error?.message || 'unreachable') : '',
    add: item => run(() => addWatch(item)), remove: key => run(() => removeWatch(key))};
}
