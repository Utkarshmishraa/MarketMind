'use client';
import {memo, useMemo, useState} from 'react';
import IconButton from '../ui/IconButton';
import {EmptyState} from '../ui/PageHeader';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {heatColor, isNum, istShort, pct, price} from './format';

const priced = item => isNum(item.dayChangePct) && item.quoteStatus !== 'MISSING';
const byMove = (a, b) => (priced(b) ? Number(b.dayChangePct) : -Infinity) - (priced(a) ? Number(a.dayChangePct) : -Infinity);

const Tile = memo(function Tile({item, hover, onOpen}) {
  const stale = item.quoteStatus !== 'VALID';
  const has = priced(item);
  return (
    <button type="button" className={styles.tile} data-stale={has && stale ? 'true' : undefined} data-missing={!has || undefined}
      style={{background: has ? heatColor(item.dayChangePct, stale) : undefined}}
      onClick={() => onOpen(item.symbol)} aria-label={`${item.symbol} ${has ? pct(item.dayChangePct) : 'no quote'}. Open research.`}
      {...hover.bind(<>
        <strong>{item.symbol}</strong><span className={styles.hoverSub}>{item.companyName}</span>
        <HoverRows rows={[
          ['Price', has ? `₹${price(item.currentPrice)}` : '—'], ['Move', pct(item.dayChangePct)],
          ['Sector', item.sector], ['Quote', `${item.quoteStatus}${item.quoteTimestamp ? ` · ${istShort(item.quoteTimestamp)} IST` : ''}`],
        ]} />
        <small>{stale && has ? 'Stale quote — last received price, not live. ' : ''}Colour shows price movement only, not a recommendation. Click for cited research.</small>
      </>)}>
      <span className={styles.tileSym}>{item.symbol}</span>
      <span className={styles.tilePct}>{has ? pct(item.dayChangePct) : 'no quote'}</span>
    </button>
  );
});

export default function Heatmap({universe, sectors, hover, onOpen, choices, more = [], selected, onSelect, closeDay = ''}) {
  const [mode, setMode] = useState('sectors');
  const [sector, setSector] = useState('All');
  const items = useMemo(() => universe.items.filter(item => sector === 'All' || item.sector === sector), [universe.items, sector]);
  const groups = useMemo(() => {
    if (mode === 'ranked') return [{name: '', items: [...items].sort(byMove)}];
    const order = new Map(sectors.map((s, index) => [s.name, index]));
    const map = new Map();
    items.forEach(item => { if (!map.has(item.sector)) map.set(item.sector, []); map.get(item.sector).push(item); });
    return [...map.entries()]
      .map(([name, rows]) => ({name, items: rows.sort(byMove), stat: sectors.find(s => s.name === name)}))
      .sort((a, b) => (order.get(a.name) ?? 999) - (order.get(b.name) ?? 999));
  }, [items, mode, sectors]);
  const staleCount = universe.items.filter(item => priced(item) && item.quoteStatus !== 'VALID').length;

  return (
    <section className={`${styles.panel} ${styles.heatPanel}`} aria-label={`${universe.name} heatmap`}>
      <div className={styles.panelHead}>
        <nav className={styles.segmented} aria-label="Heatmap index">
          {choices.map(choice => (
            <button key={choice.value} type="button" aria-pressed={choice.value === selected} disabled={choice.disabled}
              title={choice.disabled ? 'Not in the current Kite index catalogue' : choice.title} onClick={() => onSelect(choice.value)}>{choice.label}</button>
          ))}
        </nav>
        {more.length > 0 && (
          <select className={styles.compactSelect} aria-label="Choose another index" value={choices.some(c => c.value === selected) ? '' : selected}
            onChange={e => e.target.value && onSelect(e.target.value)}>
            <option value="">More indices</option>
            {more.map(row => <option key={row.instrument_token || row.provider_symbol} value={row.provider_symbol}>{row.display_name || row.symbol}</option>)}
          </select>
        )}
        <select className={styles.compactSelect} aria-label="Filter sector" value={sector} onChange={e => setSector(e.target.value)}>
          <option value="All">All sectors</option>
          {sectors.map(s => <option key={s.name} value={s.name}>{s.name}</option>)}
        </select>
        <div className={styles.panelTools}>
          {closeDay ? <span className={styles.note} title="The session has ended; these are the last session close prices, not live quotes">Last session close · {closeDay} IST</span>
            : staleCount > 0 && <span className={styles.note} title="Quotes received outside live market hours or older than the freshness limit">{staleCount} stale</span>}
          <IconButton icon="layers" label="Group by sector" pressed={mode === 'sectors'} onClick={() => setMode('sectors')} />
          <IconButton icon="grid" label="Rank all by move" pressed={mode === 'ranked'} onClick={() => setMode('ranked')} />
        </div>
      </div>
      {universe.error && <p className={styles.panelNotice} role="status">{universe.error}</p>}
      <div className={styles.heatScroll} data-mode={mode}>
        {!universe.items.length && (universe.status === 'LOADING' ? <div className={styles.empty}>Loading companies…</div>
          : <div className={styles.emptyWrap}><EmptyState kind={universe.status === 'DEGRADED' ? 'disconnected' : 'nodata'} title={universe.status === 'DEGRADED' ? 'Kite quotes are not available' : 'No company list for this index'}>Reconnect the broker session in Settings, or pick another index above. No substitute list is shown.</EmptyState></div>)}
        {groups.map(group => (
          <div key={group.name || 'all'} className={styles.sectorBlock}>
            {group.name && (
              <div className={styles.sectorHead}>
                <span>{group.name}</span><small>{group.items.length}</small>
                {group.stat && isNum(group.stat.avg) && <em data-dir={group.stat.avg > 0 ? 'up' : group.stat.avg < 0 ? 'down' : 'flat'}>{pct(group.stat.avg, 2)}</em>}
              </div>
            )}
            <div className={styles.tiles}>{group.items.map(item => <Tile key={item.symbol} item={item} hover={hover} onOpen={onOpen} />)}</div>
          </div>
        ))}
      </div>
    </section>
  );
}
