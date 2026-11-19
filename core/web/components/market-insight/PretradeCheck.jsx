'use client';
// T-3757: the check before you trade for the contract chosen in Find a contract: lots and an optional stop, then the
// served lines (spread, its cost in and out, share of today's room, liquidity, five-level depth, volatility, time to
// expiry, your own rules, ban list, events), each
// with its own time and source. Information only: no advice, no approval, no order. Shared fact rows, no page sizes.
import {useEffect, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import FactRows from '@/components/ui/FactRows';
import {pretradeRows, pretradeUrl, recordCheck} from './pretrade-model';

/** The view of one answer (rendered alone in tests). */
export function PretradeCheckView({body, loading = false, error = ''}) {
  if (error) return <p className="ui-state" data-kind="na" role="status">Not available: {error}</p>;
  if (loading || !body) return <p className="ui-state" data-kind="empty" role="status">Reading the check…</p>;
  return (
    <div data-testid="pretrade-check" data-found={body.found ? 'yes' : 'no'}>
      <p><b>{body.label}</b>{body.quantity ? ` · ${body.lots} lot${body.lots === 1 ? '' : 's'} (${body.quantity} units)` : ''}</p>
      <FactRows rows={pretradeRows(body)} label="Before you trade" testId="pretrade-lines" />
      <p className="ui-state" data-kind="empty">{body.notice}</p>
    </div>
  );
}

/** The inputs and the read for one contract code. */
export default function PretradeCheck({contract}) {
  const [lots, setLots] = useState('1');
  const [stop, setStop] = useState('');
  const [target, setTarget] = useState('');
  const [holdDays, setHoldDays] = useState('1');
  const url = pretradeUrl({contract, lots, stop, target, holdDays});
  const q = useQuery({queryKey: ['pretrade', url], queryFn: () => getJson(url, {timeoutMs: 8_000}), retry: false,
    enabled: Boolean(contract)});
  useEffect(() => { if (q.data?.found) recordCheck(q.data); }, [q.dataUpdatedAt]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section aria-label={`Before you trade ${contract}`} data-testid="pretrade">
      <label>Lots <input type="number" min="1" step="1" value={lots} onChange={e => setLots(e.target.value)} /></label>{' '}
      <label>Stop price <input type="number" min="0" step="any" value={stop} placeholder="optional" onChange={e => setStop(e.target.value)} /></label>{' '}
      <label>Target price <input type="number" min="0" step="any" value={target} placeholder="optional" onChange={e => setTarget(e.target.value)} /></label>{' '}
      <label>Days to hold <input type="number" min="1" max="60" step="any" value={holdDays} onChange={e => setHoldDays(e.target.value)} /></label>
      <PretradeCheckView body={q.data} loading={q.isPending} error={q.error ? (q.error.message || String(q.error)) : ''} />
    </section>
  );
}
