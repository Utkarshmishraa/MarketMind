import s from './MarketInsight.module.css';
import { BtnGroup, Pill } from './ui';
import { PAIRS } from './lib/labels';

// Original header.js: pair selector, data-source badge and manual refresh. T-1141 (owner 20 Oct): the session state,
// the IST time and the Kite status are shown once, in the app shell's top bar, so this header no longer repeats them.
// Credentials are never entered here (T-143).
export default function InsightHeader({ pair, onPair, session, dataSource, onRefresh, refreshing }) {
  const src = dataSource || 'source not reported';
  const sourceLabel = src === 'KITE_CLOSED' ? 'RECORDED DATA' : src === 'KITE_LIVE' ? 'LIVE DATA' : String(src).toUpperCase();
  return (
    <div className={s.header}>
      <div className={s.headerGroup}>
        <BtnGroup label="Index pair" value={pair} onChange={onPair}
          options={Object.entries(PAIRS).map(([k, v]) => [k, v.label])} />
      </div>
      <div className={s.headerGroup}>
        {session?.index_frozen ? <Pill tone="watch">INDEX FROZEN</Pill> : null}
        <span className={s.pill} data-tone={src === 'KITE_LIVE' ? 'live' : 'neutral'} data-testid="market-insight-source" title="Where this page's numbers come from">{sourceLabel}</span>
        <button type="button" className={s.btn} onClick={onRefresh} disabled={refreshing} title="Force refresh">
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>
    </div>
  );
}
