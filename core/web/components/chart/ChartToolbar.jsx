// The one bar above the charts (moved from the old LiveChartView): the index buttons, the stock / option search
// (Ctrl K), timeframe, range, refresh and the last price with one status word; then every line, pane and level as its
// own switch in three menus (Lines, Indicators, Options lines), each naming how many are on. Presentational.
import {useMemo, useState} from 'react';
import {fixed} from '@/lib/ui-core/money.js';
import ErrorState from '@/components/ui/ErrorState';
import {RANGES, TIMEFRAMES, indicatorColor} from '@/lib/chart-history';
import {LAYOUT} from '@/lib/ui-layout.js';
import {CHART_INDICATORS as INDICATORS} from './catalogue';
import {timeframeLabel} from './model';
import {stockChoices, stockResultsView} from './stock-search';
import styles from './LiveChart.module.css';

const AGE_TONE = {LIVE: 'ok', DELAYED: 'action', STALE: 'action', FROZEN: 'action', CLOSED: 'info', UNAVAILABLE: 'critical'};
/** The one status word of the last price (its full words are the pill's tooltip). */
export const STATUS_WORD = {LIVE: 'Live', DELAYED: 'Delayed', STALE: 'Stale', FROZEN: 'Frozen', CLOSED: 'Closed', UNAVAILABLE: 'Unavailable'};

export function PickBar({indices = [], selectedKey, onSelect, stockValue = '', onStockChange, onStockSubmit, onStockClear, stockRef, stockChoices: available = [],
  stockListLoading = false, stockListError = null, onStockPick = () => {}}) {
  const query = String(stockValue || '');
  const results = useMemo(() => stockChoices({items: available}, query), [available, query]);
  const {shown: firstShown, step} = LAYOUT.chartSearch;
  const [more, setMore] = useState({query: '', shown: firstShown});
  const shownCount = more.query === query ? more.shown : firstShown;
  const list = stockResultsView(results, shownCount, step);
  const open = query.trim() !== '';
  return (
    <div className={styles.pickBar} data-testid="chart-pick-bar">
      <div className={styles.indexPick} role="group" aria-label="Indices" data-rail="indices">
        {indices.map(it => <button key={it.key} type="button" className={styles.pickBtn} aria-pressed={selectedKey === it.key} onClick={() => onSelect(it)}>{it.label}</button>)}
      </div>
      {/* UI WP-2 (spec CH8): on a phone the index chips are this one select (CSS shows one or the other) */}
      <select className={`${styles.select} ${styles.indexSelect}`} aria-label="Index" data-testid="chart-index-select"
        value={indices.some(it => it.key === selectedKey) ? selectedKey : ''} onChange={e => { const it = indices.find(x => x.key === e.target.value); if (it) onSelect(it); }}>
        {indices.some(it => it.key === selectedKey) ? null : <option value="">Index…</option>}
        {indices.map(it => <option key={it.key} value={it.key}>{it.label}</option>)}
      </select>
      <form className={styles.stockForm} onSubmit={onStockSubmit} role="search" onKeyDown={e => { if (e.key === 'Escape' && open) { e.preventDefault(); onStockClear?.(); } }}>
        <label htmlFor="live-chart-stock" className="ui-sr">Search stocks or options</label>
        <div className={styles.row}>
          <input id="live-chart-stock" type="search" aria-label="Search stocks or options" ref={stockRef} value={query} maxLength={30} placeholder="Symbol (Ctrl K)" onChange={onStockChange} autoComplete="off"
            aria-controls="chart-stock-results" aria-expanded={open} />
          <button type="submit" className={styles.btn}>Go</button>
        </div>
        {open ? <div className={styles.stockResults} id="chart-stock-results" data-testid="chart-stock-results">
          {stockListLoading ? <p className={styles.dim} role="status">Loading stocks…</p>
            : stockListError ? <ErrorState what={stockListError.what} lastGood={stockListError.at} onRetry={stockListError.retry} detail={stockListError.detail} />
              : results.length ? <><ul className={styles.stockList} aria-label="Available stocks">{list.visible.map(item => <li key={item.symbol}>
                <button type="button" className={styles.stockChoice} onClick={() => onStockPick(item.symbol)}><strong>{item.symbol}</strong>{item.companyName ? <small>{item.companyName}</small> : null}</button>
              </li>)}</ul>
                {list.hidden > 0 ? <p className={styles.stockMore} data-testid="chart-stock-more">
                  <button type="button" className={styles.stockMoreBtn} onClick={() => setMore({query, shown: shownCount + step})}>Show {list.next} more</button>
                  <span className={styles.dim}>{list.hidden} more</span>
                </p> : null}</>
                : <p className={styles.dim} role="status">No match. Go opens the symbol as typed.</p>}
        </div> : null}
      </form>
    </div>
  );
}

export function Toolbar({pick = null, d, liveStatus, range, onRange, timeframe, onTimeframe, switchNote = '', loading, onRefresh, buttons = [], onToggle}) {
  const reasons = d && !d.indexSeries ? [...new Set(buttons.flatMap(g => g.items).filter(b => b.on && b.reason).map(b => b.reason))] : [];
  return (
    <div className={styles.toolbar} data-testid="live-chart-toolbar">
      <div className={styles.toolRow}>
        {pick}
        <label className={styles.segWrap}><span className={styles.segLabel}>Candle</span>
          <select className={styles.select} aria-label="Timeframe" value={timeframe} onChange={e => onTimeframe(e.target.value)} data-testid="live-chart-timeframe">
            {TIMEFRAMES.map(t => <option key={t.id} value={t.id}>{timeframeLabel(t.id).split(' (')[0]}</option>)}
          </select></label>
        <label className={styles.segWrap}><span className={styles.segLabel}>Range</span>
          <select className={styles.select} aria-label="Range" value={range} onChange={e => onRange(e.target.value)} data-testid="live-chart-range">
            {RANGES.map(r => <option key={r.id} value={r.id}>{r.label}</option>)}
          </select></label>
        <button type="button" className={`${styles.btn} ${styles.refreshBtn}`} onClick={onRefresh} aria-busy={loading} data-testid="live-chart-refresh">{loading ? 'Loading…' : 'Refresh'}</button>
        {/* the price pill sits after the fixed controls, so nothing moves under the pointer while data loads */}
        {d && !(loading && d.lastPrice === null) ? <span className={styles.pill} data-tone={AGE_TONE[d.age.tone]} data-age={d.age.tone} data-stream-status={liveStatus || 'CONNECTING'} data-testid="live-chart-last-price"
          title={[d.age.text, d.age.title].filter(Boolean).join(' · ')}>
          Last {d.lastPrice === null ? '—' : fixed(d.lastPrice)} · {STATUS_WORD[d.age.tone] || d.age.tone}</span>
          : <span className={styles.pill} data-age="loading" data-testid="live-chart-last-price">Last — · loading</span>}
        {/* T-3987: a choice that changed the other select says so after the fixed controls, so nothing moves under the pointer */}
        {switchNote ? <p className={styles.reason} role="status" data-testid="live-chart-switch-note">{switchNote}</p> : null}
      </div>
      <div className={styles.toggleBar} role="group" aria-label="On the chart" data-testid="live-chart-toggles">
        {buttons.map(g => (
          <details key={g.id} className={styles.toggleMenu} data-toggle-group={g.id}>
            <summary className={styles.toggleMenuHead}>{g.label}<span className={styles.dim}> · {g.items.filter(b => b.pressed).length} on</span></summary>
            <div className={styles.toggleGroup} role="group" aria-label={g.label}>
              {g.items.map(b => (
                <button key={b.key} type="button" className={styles.toggle} data-toggle={b.key} data-ind={b.kind === 'ind' ? b.id : undefined}
                  aria-pressed={b.pressed} aria-disabled={b.reason ? 'true' : undefined} data-on={b.on ? 'true' : 'false'} title={b.title}
                  onClick={() => { if (!b.reason) onToggle?.(b); }}>
                  {b.kind === 'ind' ? <i aria-hidden="true" className={styles.swatch} style={{borderTopColor: indicatorColor(INDICATORS.find(i => i.id === b.id))}} /> : null}{b.label}
                </button>
              ))}
            </div>
          </details>
        ))}
      </div>
      {reasons.map(r => <p key={r} className={styles.reason} data-ind-reason>{r}</p>)}
    </div>
  );
}
