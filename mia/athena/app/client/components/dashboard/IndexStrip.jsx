'use client';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {direction, isNum, pct, price} from './format';

const SHORT = {NIFTY: 'Nifty 50', BANKNIFTY: 'Bank Nifty', FINNIFTY: 'Fin Nifty', MIDCPNIFTY: 'Midcap Select'};
// Kite instrument names for the same indices, so a tile can switch the heatmap universe.
export const KITE_SYMBOL = {NIFTY: 'NSE:NIFTY 50', BANKNIFTY: 'NSE:NIFTY BANK', FINNIFTY: 'NSE:NIFTY FIN SERVICE', MIDCPNIFTY: 'NSE:NIFTY MID SELECT'};

function RangeBar({low, high, last, previous}) {
  if (![low, high, last].every(isNum) || Number(high) <= Number(low)) return <div className={styles.range} />;
  const at = value => `${Math.min(100, Math.max(0, ((Number(value) - Number(low)) / (Number(high) - Number(low))) * 100))}%`;
  return (
    <div className={styles.range} aria-hidden="true">
      {isNum(previous) && Number(previous) >= Number(low) && Number(previous) <= Number(high) && <i className={styles.rangePrev} style={{left: at(previous)}} />}
      <b style={{left: at(last)}} />
    </div>
  );
}

export default function IndexStrip({feed, selected, onSelect, hover}) {
  const rows = feed.data?.indices || [];
  const vix = feed.data?.vix, breadth = feed.data?.breadth;
  const source = feed.data?.source ? `NSE via Insight (${feed.data.source})` : 'Insight';
  // The Orchestrator verdict, not the upstream label, decides whether a level is live.
  const stale = feed.data?.orchestrator?.status !== 'VALID';
  if (!rows.length) {
    return <section className={styles.indexStrip} aria-label="Index levels"><div className={styles.stripEmpty}>{feed.error || 'Loading index levels…'}</div></section>;
  }
  return (
    <section className={styles.indexStrip} aria-label="Index levels">
      {rows.map(row => {
        const kite = KITE_SYMBOL[row.symbol];
        const active = kite && kite === selected;
        return (
          <button key={row.symbol} type="button" className={styles.indexTile} data-dir={direction(row.percent_change)} data-stale={stale || undefined} aria-pressed={active}
            onClick={() => kite && onSelect(kite)}
            {...hover.bind(<>
              <strong>{row.name}</strong>
              <HoverRows rows={[
                ['Last', price(row.last)], ['Change', `${price(Math.abs(row.change))} (${pct(row.percent_change)})`],
                ['Open', price(row.open)], ['High · Low', `${price(row.high)} · ${price(row.low)}`],
                ['Prev close', price(row.previous_close)], ['Source', source], ['Quote time', row.timestamp || 'Not supplied by source'],
                ['Status', stale ? `Not live (${feed.data?.orchestrator?.status || 'unverified'})` : 'Live'],
              ]} />
              <small>{stale ? 'Last received level — not a current price. ' : ''}{kite ? 'Click to load its companies in the heatmap.' : 'Index level only.'}</small>
            </>)}>
            <span className={styles.tileLabel}>{SHORT[row.symbol] || row.name}</span>
            <span className={styles.tileValue}>{price(row.last)}</span>
            <span className={styles.tileChange}>{pct(row.percent_change)}</span>
            <RangeBar low={row.low} high={row.high} last={row.last} previous={row.previous_close} />
          </button>
        );
      })}
      {vix && (
        <div className={styles.indexTile} data-dir="flat" tabIndex={0}
          {...hover.bind(<><strong>India VIX</strong><HoverRows rows={[['Level', price(vix.current)], ['Change', `${price(Math.abs(vix.change))} (${pct(vix.percent_change)})`], ['Reading', Number(vix.current) > 20 ? 'Elevated expected volatility' : Number(vix.current) < 13 ? 'Low expected volatility' : 'Normal range'], ['Source', source]]} /></>)}>
          <span className={styles.tileLabel}>India VIX</span>
          <span className={styles.tileValue}>{price(vix.current)}</span>
          <span className={styles.tileChange}>{pct(vix.percent_change)}</span>
          <div className={styles.range} />
        </div>
      )}
      {breadth && (
        <div className={`${styles.indexTile} ${styles.breadthTile}`} tabIndex={0}
          {...hover.bind(<><strong>Market breadth</strong><HoverRows rows={[['Advancing', breadth.advances], ['Declining', breadth.declines], ['A/D ratio', breadth.ratio], ['Source', source]]} /></>)}>
          <span className={styles.tileLabel}>Breadth</span>
          <span className={styles.tileValue}>{breadth.advances}<em>▲</em> {breadth.declines}<em>▼</em></span>
          <span className={styles.tileChange}>A/D {breadth.ratio}</span>
          <div className={styles.split} aria-hidden="true"><b style={{flex: breadth.advances}} /><i style={{flex: breadth.declines}} /></div>
        </div>
      )}
    </section>
  );
}
