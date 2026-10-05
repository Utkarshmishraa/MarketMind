'use client';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {isNum, istShort, pct, price} from './format';

function Column({title, rows, side, scale, hover, onOpen}) {
  return (
    <div className={styles.moverCol} data-side={side}>
      <h3>{title}</h3>
      {rows.length ? (
        <ol>
          {rows.map((item, index) => (
            <li key={item.symbol}>
              <button type="button" onClick={() => onOpen(item.symbol)} aria-label={`${item.symbol} ${pct(item.dayChangePct)}. Open research.`}
                {...hover.bind(<><strong>{item.symbol}</strong><span className={styles.hoverSub}>{item.companyName}</span>
                  <HoverRows rows={[['Rank', `#${index + 1} ${side === 'up' ? 'rising' : 'falling'}`], ['Price', `₹${price(item.currentPrice)}`], ['Move', pct(item.dayChangePct)], ['Sector', item.sector], ['Quote', `${item.quoteStatus}${item.quoteTimestamp ? ` · ${istShort(item.quoteTimestamp)} IST` : ''}`]]} />
                  <small>Movement ranking only — not a trade signal.</small></>)}>
                <span className={styles.moverBar} style={{width: `${Math.max(4, (Math.abs(Number(item.dayChangePct)) / scale) * 100)}%`}} />
                <span className={styles.moverSym}>{item.symbol}{item.quoteStatus !== 'VALID' && <sup title="Stale quote">•</sup>}</span>
                <span className={styles.moverPct}>{pct(item.dayChangePct)}</span>
              </button>
            </li>
          ))}
        </ol>
      ) : <p className={styles.emptySmall}>No prices yet. Quotes appear when Kite is connected and the market is open.</p>}
    </div>
  );
}

export default function Movers({items, count = 10, hover, onOpen}) {
  const priced = items.filter(item => isNum(item.dayChangePct) && item.quoteStatus !== 'MISSING');
  const sorted = [...priced].sort((a, b) => Number(b.dayChangePct) - Number(a.dayChangePct));
  const gainers = sorted.filter(item => Number(item.dayChangePct) > 0).slice(0, count);
  const losers = sorted.filter(item => Number(item.dayChangePct) < 0).reverse().slice(0, count);
  const scale = Math.max(0.5, ...[...gainers, ...losers].map(item => Math.abs(Number(item.dayChangePct))));
  return (
    <section className={`${styles.panel} ${styles.moversPanel}`} aria-label="Top movers">
      <div className={styles.panelHead}><h2>Top movers</h2><span className={styles.note}>{priced.length ? `${priced.length} priced` : 'Waiting for quotes'}</span></div>
      <div className={styles.movers}>
        <Column title={`Rising · ${gainers.length}`} rows={gainers} side="up" scale={scale} hover={hover} onOpen={onOpen} />
        <Column title={`Falling · ${losers.length}`} rows={losers} side="down" scale={scale} hover={hover} onOpen={onOpen} />
      </div>
    </section>
  );
}
