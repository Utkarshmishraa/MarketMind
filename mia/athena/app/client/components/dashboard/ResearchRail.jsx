'use client';
import {useState} from 'react';
import {researchRows, researchCountText, researchTiming, isOptionRow} from '@/lib/market-display';
import IconButton from '../ui/IconButton';
import {EmptyState} from '../ui/PageHeader';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {price} from './format';

function Row({item, side, asOf, hover}) {
  const timing = researchTiming(item, asOf);
  const watching = item.status === 'APPROACHING';
  const levels = watching ? item.levels_if_triggered : null;
  const targets = (item.targets || [levels?.target]).filter(Boolean).map(price).join(' / ') || '—';
  return (
    <li className={styles.setup} data-side={side} tabIndex={0} aria-description={timing.label}
      {...hover.bind(<>
        <strong>{item.symbol} · {isOptionRow(item) ? (side === 'buy' ? 'Bought call · bullish' : 'Bought put · bearish') : 'Equity · bullish'}</strong>
        <HoverRows rows={[
          [watching ? 'Watch trigger' : 'Recorded entry', price(watching ? item.trigger : item.entry)],
          ['Stop', price(levels?.stop ?? item.stop)], ['Target', targets],
          ['Caveat', timing.label],
          ['Status', item.status || 'Unknown'], ['Family', item.family || item.horizon],
          item.contract_to_watch && ['Contract', `${item.contract_to_watch.label} · lot ${item.contract_to_watch.lot_size}`],
          ['Timing', `${timing.at || 'time unavailable'}${timing.stale ? ' · earlier snapshot' : ''}`],
        ]} />
        {(item.reasons || []).length > 0 && <p className={styles.hoverText}>{item.reasons.join(' · ')}</p>}
        <small>Research only — live approval happens in the Orchestrator.</small>
      </>)}>
      <span className={styles.setupSym}>{item.symbol}</span>
      <span className={styles.setupState} data-stale={timing.stale || undefined} title={timing.label}>{timing.label}</span>
      <span className={styles.setupPrice}>{price(watching ? item.trigger : item.entry)}</span>
    </li>
  );
}

export default function ResearchRail({ideas, hover, onScan, scanning}) {
  const [segment, setSegment] = useState('stocks');
  const data = ideas.data;
  const buy = researchRows(data, 'buy', segment), sell = researchRows(data, 'sell', segment);
  const columns = segment === 'fno'
    ? [['buy', 'Bullish: bought calls', buy], ['sell', 'Bearish: bought puts', sell]]
    : [['buy', 'Buy research', buy]];
  const empty = data?.state?.state === 'RUNNING' ? `Scanning ${data.state.done}/${data.state.total || '…'}…` : ideas.error || 'No setups meet the rules right now.';
  return (
    <section className={`${styles.panel} ${styles.researchPanel}`} aria-label="Research setups">
      <div className={styles.panelHead}>
        <h2>Research</h2>
        <nav className={styles.segmented} aria-label="Research segment">
          <button type="button" aria-pressed={segment === 'stocks'} onClick={() => setSegment('stocks')}>Stocks</button>
          <button type="button" aria-pressed={segment === 'fno'} onClick={() => setSegment('fno')}>F&amp;O</button>
        </nav>
        <div className={styles.panelTools}>
          <IconButton icon="scan" label={scanning ? 'Scan running' : 'Run research scan'} busy={scanning} onClick={onScan} />
          <IconButton icon="external" label="Open Orchestrator" href="/orchestrator" />
        </div>
      </div>
      {ideas.error && data && <p className={styles.panelNotice} role="status">{ideas.error}</p>}
      <div className={styles.setups} style={segment === 'stocks' ? {gridTemplateColumns: 'minmax(0, 1fr)'} : undefined}>
        {columns.map(([side, title, rows]) => (
          <div key={side}>
            <h3 data-side={side}>{title} <small className={styles.setupCount} title="Shown of all rows in this segment; the strip groups bullish stocks/calls and bearish bought puts">{researchCountText(data, side, segment)}</small></h3>
            {rows.length ? <ol>{rows.map(item => <Row key={`${item.symbol}-${item.status}`} item={item} side={side} asOf={data?.as_of} hover={hover} />)}</ol>
              : <EmptyState kind={ideas.error && !data ? 'disconnected' : 'nodata'} title={ideas.error && !data ? 'Research is offline' : data?.state?.state === 'RUNNING' ? 'Scanning' : 'No setups right now'}>{empty}</EmptyState>}
          </div>
        ))}
      </div>
    </section>
  );
}
