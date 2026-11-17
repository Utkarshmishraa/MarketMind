'use client';
// T-3757: the check before you trade for the contract chosen in Find a contract: lots and an optional stop, then the
// served lines (spread, its cost in and out, share of today's room, liquidity, time to expiry, ban list, events), each
// with its own time and source. Information only: no advice, no approval, no order. Shared fact rows, no page sizes.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import FactRows from '@/components/ui/FactRows';
import {pretradeRows, pretradeUrl} from './pretrade-model';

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
  const url = pretradeUrl({contract, lots, stop});
  const q = useQuery({queryKey: ['pretrade', url], queryFn: () => getJson(url, {timeoutMs: 8_000}), retry: false,
    enabled: Boolean(contract)});
  return (
    <section aria-label={`Before you trade ${contract}`} data-testid="pretrade">
      <label>Lots <input type="number" min="1" step="1" value={lots} onChange={e => setLots(e.target.value)} /></label>{' '}
      <label>Stop price <input type="number" min="0" step="any" value={stop} placeholder="optional" onChange={e => setStop(e.target.value)} /></label>
      <PretradeCheckView body={q.data} loading={q.isPending} error={q.error ? (q.error.message || String(q.error)) : ''} />
    </section>
  );
}
