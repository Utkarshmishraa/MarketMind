'use client';
import {useMemo, useState} from 'react';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {isNum, istShort, pct, price, shortSector} from './format';

const COLUMNS = [['symbol', 'Symbol', false], ['price', 'Price', true], ['chg', 'Chg %', true], ['sector', 'Sector', false]];
const value = (item, key) => key === 'symbol' ? item.symbol : key === 'price' ? Number(item.currentPrice) : key === 'sector' ? shortSector(item.sector || '') : Number(item.dayChangePct);

// One movers table (7 Oct): the rising or falling ten, every column sortable. Replaces two bar lists that repeated
// what the heatmap already shows. Movement ranking only; never a trade signal.
export default function Movers({items, count = 10, hover, onOpen}) {
  const [side, setSide] = useState('up');
  const [sort, setSort] = useState({key: 'chg', dir: 'desc'});
  const priced = useMemo(() => items.filter(item => isNum(item.dayChangePct) && item.quoteStatus !== 'MISSING'), [items]);
  const pool = useMemo(() => {
    const byMove = [...priced].sort((a, b) => Number(b.dayChangePct) - Number(a.dayChangePct));
    return {up: byMove.filter(i => Number(i.dayChangePct) > 0).slice(0, count), down: byMove.filter(i => Number(i.dayChangePct) < 0).reverse().slice(0, count)};
  }, [priced, count]);
  const rows = useMemo(() => {
    const factor = sort.dir === 'asc' ? 1 : -1;
    return [...pool[side]].sort((a, b) => {
      const x = value(a, sort.key), y = value(b, sort.key);
      return (typeof x === 'string' ? x.localeCompare(y) : x - y) * factor || a.symbol.localeCompare(b.symbol);
    });
  }, [pool, side, sort]);
  const pick = next => { setSide(next); setSort({key: 'chg', dir: next === 'up' ? 'desc' : 'asc'}); };
  const toggle = key => setSort(previous => previous.key === key ? {key, dir: previous.dir === 'asc' ? 'desc' : 'asc'} : {key, dir: key === 'symbol' || key === 'sector' ? 'asc' : 'desc'});

  return (
    <section className={`${styles.panel} ${styles.moversPanel}`} aria-label="Top movers">
      <div className={styles.panelHead}>
        <h2>Top movers</h2>
        <nav className={styles.segmented} aria-label="Movers direction">
          <button type="button" aria-pressed={side === 'up'} onClick={() => pick('up')}>Rising · {pool.up.length}</button>
          <button type="button" aria-pressed={side === 'down'} onClick={() => pick('down')}>Falling · {pool.down.length}</button>
        </nav>
        <span className={styles.note}>{priced.length ? `${priced.length} priced` : 'Waiting for quotes'}</span>
      </div>
      {rows.length ? (
        <div className={styles.tableScroll}>
          <table className={styles.dense}>
            <thead><tr>
              {COLUMNS.map(([key, label, numeric]) => (
                <th key={key} scope="col" className={numeric ? styles.num : undefined} aria-sort={sort.key === key ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}>
                  <button type="button" onClick={() => toggle(key)}>{label}{sort.key === key ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : ''}</button>
                </th>
              ))}
            </tr></thead>
            <tbody>
              {rows.map(item => (
                <tr key={item.symbol} data-dir={side} tabIndex={0} onClick={() => onOpen(item.symbol)}
                  onKeyDown={event => { if (event.key === 'Enter') onOpen(item.symbol); }} aria-label={`${item.symbol} ${pct(item.dayChangePct)}. Open research.`}
                  {...hover.bind(<><strong>{item.symbol}</strong><span className={styles.hoverSub}>{item.companyName}</span>
                    <HoverRows rows={[['Price', `₹${price(item.currentPrice)}`], ['Move', pct(item.dayChangePct)], ['Sector', item.sector], ['Quote', `${item.quoteStatus}${item.quoteTimestamp ? ` · ${istShort(item.quoteTimestamp)} IST` : ''}`]]} />
                    <small>Movement ranking only — not a trade signal. Click for cited research.</small></>)}>
                  <th scope="row">{item.symbol}{item.quoteStatus !== 'VALID' && <sup title="Stale quote">•</sup>}</th>
                  <td className={styles.num}>{price(item.currentPrice)}</td>
                  <td className={`${styles.num} ${styles.dir}`}>{pct(item.dayChangePct)}</td>
                  <td className={styles.sectorCell}>{shortSector(item.sector || '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className={styles.emptySmall}>{priced.length ? `No ${side === 'up' ? 'rising' : 'falling'} companies right now.` : 'No prices yet. Quotes appear when Kite is connected and the market is open.'}</p>}
    </section>
  );
}
