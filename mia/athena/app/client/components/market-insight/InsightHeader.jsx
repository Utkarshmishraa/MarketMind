import Link from 'next/link';
import s from './MarketInsight.module.css';
import { BtnGroup, Pill } from './ui';
import { PAIRS, providerSessionLabel, PROVIDER_NOTE } from './lib/labels';

// Original header.js: pair selector, session badge (state + IST time), data-source badge, broker session button,
// manual refresh. The broker button opened a credential modal in the original; credentials are never entered here
// (T-143): the Kite session is managed in Settings, so the button is a link there.
export default function InsightHeader({ pair, onPair, session, provider, providerError, dataSource, onRefresh, refreshing }) {
  const [brokerLabel, connected] = providerSessionLabel(provider, {error: providerError});
  const open = Boolean(session?.is_market_open);
  const src = dataSource || 'source not reported';
  const sourceLabel = src === 'KITE_CLOSED' ? 'RECORDED DATA' : src === 'KITE_LIVE' ? 'LIVE DATA' : String(src).toUpperCase();
  return (
    <div className={s.header}>
      <div className={s.headerGroup}>
        <BtnGroup label="Index pair" value={pair} onChange={onPair}
          options={Object.entries(PAIRS).map(([k, v]) => [k, v.label])} />
      </div>
      <div className={s.headerGroup}>
        <Pill tone={open ? 'live' : 'neutral'} title={session?.schedule_era ? `Schedule ${session.schedule_era}` : undefined}>
          {session?.session_state || 'SESSION UNKNOWN'}{session?.current_time_ist ? ` · ${session.current_time_ist} IST` : ''}
        </Pill>
        {session?.index_frozen ? <Pill tone="watch">INDEX FROZEN</Pill> : null}
        <Link className={s.linkBtn} href="/settings" title={`${PROVIDER_NOTE} Kite login is managed in Settings; Insight never takes credentials`} data-testid="market-insight-kite-status">
          <span aria-hidden="true">{connected ? '● ' : '○ '}</span>{brokerLabel} · {sourceLabel}
        </Link>
        <button type="button" className={s.btn} onClick={onRefresh} disabled={refreshing} title="Force refresh">
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>
    </div>
  );
}
