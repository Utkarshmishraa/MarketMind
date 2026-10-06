'use client';
import styles from './Dashboard.module.css';
import {HoverRows} from './HoverCard';
import {direction, isNum, istDateTime, istDay, istParts, pct, price} from './format';

// Kite instrument names (tradingsymbol of the INDICES segment) for the same indices. The row label is this exchange name
// ('NIFTY BANK', not 'Bank'/'BANK NIFTY'), and a row can switch the heatmap universe.
export const KITE_SYMBOL = {NIFTY: 'NSE:NIFTY 50', BANKNIFTY: 'NSE:NIFTY BANK', FINNIFTY: 'NSE:NIFTY FIN SERVICE', MIDCPNIFTY: 'NSE:NIFTY MID SELECT'};

function RangeBar({low, high, last, previous}) {
  if (![low, high, last].every(isNum) || Number(high) <= Number(low)) return <div className={styles.range} aria-hidden="true" />;
  const at = value => `${Math.min(100, Math.max(0, ((Number(value) - Number(low)) / (Number(high) - Number(low))) * 100))}%`;
  return (
    <div className={styles.range} aria-hidden="true">
      {isNum(previous) && Number(previous) >= Number(low) && Number(previous) <= Number(high) && <i className={styles.rangePrev} style={{left: at(previous)}} />}
      <b style={{left: at(last)}} />
    </div>
  );
}

// T-213: the Orchestrator verdict on the Kite-built Insight feed decides "live", never the upstream label alone:
// live only when the status is VALID, a source timestamp exists and the last refresh succeeded.
// T-256 (FT-13): data that is not live because the session has ended is labelled by what it is - the last session close
// with its date - instead of a generic "Not live" or a stale "LIVE". A value observed at/after 15:25 IST, or on an earlier
// IST date, is a close; anything else that is not live stays "Not live (...)".
export function isSessionClose(observedAt, now = Date.now()) {
  const seen = observedAt ? istParts(observedAt) : null, current = istParts(now);
  if (!seen || !current) return false;
  return seen.date < current.date || seen.minutes >= 15 * 60 + 25;
}

export function stripVerdict(feed, now = Date.now()) {
  const verdict = feed?.data?.orchestrator || {};
  const status = verdict.status || 'UNVERIFIED';
  const live = status === 'VALID' && Boolean(verdict.observed_at) && !feed?.error;
  const upstream = feed?.data?.source;
  const closed = !live && !feed?.error && isSessionClose(verdict.observed_at, now);
  const label = verdict.label || (upstream ? `Insight (${upstream}, unverified)` : 'Insight data (Kite)');
  return {
    live, stale: !live, closed, label,
    asOf: verdict.observed_at ? istDateTime(verdict.observed_at) : 'Not supplied by source',
    statusText: live ? 'Live' : closed ? `Last session close · ${istDay(verdict.observed_at)} IST` : `Not live (${feed?.error ? 'refresh failed' : status})`,
    note: feed?.error ? `Refresh failed: ${feed.error}. Showing the last received values.` : verdict.note || '',
  };
}

export const kiteName = row => (KITE_SYMBOL[row.symbol] || '').replace(/^NSE:/, '') || row.name;

const gapPct = (value, base) => (isNum(value) && isNum(base) && Number(base) > 0 ? ((Number(value) / Number(base) - 1) * 100) : null);

// Dense index table (7 Oct): one row per index and India VIX, instead of tiles that showed two values each.
// `selectable` = provider symbols whose official constituent list is known (catalogue has_members); other rows are level-only.
export default function IndexStrip({feed, selected, onSelect, hover, selectable = new Set()}) {
  const rows = feed.data?.indices || [];
  const vix = feed.data?.vix;
  const verdict = stripVerdict(feed);
  const {stale} = verdict;
  const footer = verdict.note && <small>{verdict.note}</small>;
  if (!rows.length) {
    return <section className={`${styles.panel} ${styles.indexPanel}`} aria-label="Index levels"><div className={styles.stripEmpty}>{feed.error || 'Loading index levels…'}</div></section>;
  }
  return (
    <section className={`${styles.panel} ${styles.indexPanel}`} aria-label="Index levels">
      <div className={styles.panelHead}>
        <h2>Indices</h2>
        <span className={styles.note} title={`${verdict.label} · as of ${verdict.asOf}`}>{verdict.statusText}</span>
      </div>
      <div className={styles.tableScroll}>
        <table className={styles.dense} data-stale={stale || undefined}>
          <thead><tr>
            <th scope="col">Index</th><th scope="col" className={styles.num}>Last</th><th scope="col" className={`${styles.num} ${styles.optCol}`}>Chg</th><th scope="col" className={styles.num}>Chg %</th>
            <th scope="col" className={`${styles.num} ${styles.optCol}`}>Low</th><th scope="col" className={`${styles.num} ${styles.optCol}`}>High</th>
            <th scope="col" className={styles.rangeCol}>Day range</th>
          </tr></thead>
          <tbody>
            {rows.map(row => {
              const kite = KITE_SYMBOL[row.symbol];
              const canSelect = Boolean(kite) && selectable.has(kite);
              const dir = direction(row.percent_change);
              return (
                <tr key={row.symbol} data-dir={dir} data-active={(canSelect && kite === selected) || undefined}
                  {...hover.bind(<>
                    <strong>{kiteName(row)}</strong>
                    <HoverRows rows={[
                      ['Last', price(row.last)], ['Open', price(row.open)], ['High · Low', `${price(row.high)} · ${price(row.low)}`],
                      ['Prev close', price(row.previous_close)],
                      ['From day high', isNum(gapPct(row.last, row.high)) ? pct(gapPct(row.last, row.high)) : '—'],
                      ['From day low', isNum(gapPct(row.last, row.low)) ? pct(gapPct(row.last, row.low)) : '—'],
                      ['Source', verdict.label], ['Quote time', row.timestamp ? istDateTime(row.timestamp) || row.timestamp : 'Not supplied by source'],
                    ]} />
                    {footer}
                    <small>{stale ? `${verdict.closed ? 'Last session close' : 'Last received level'} — not a current price. ` : ''}{canSelect ? 'Click to load its companies in the heatmap.' : 'Index level only.'}</small>
                  </>)}>
                  <th scope="row">{canSelect
                    ? <button type="button" aria-pressed={kite === selected} onClick={() => onSelect(kite)}>{kiteName(row)}</button>
                    : <span>{kiteName(row)}</span>}</th>
                  <td className={styles.num}>{price(row.last)}</td>
                  <td className={`${styles.num} ${styles.dir} ${styles.optCol}`}>{isNum(row.change) ? `${Number(row.change) > 0 ? '+' : Number(row.change) < 0 ? '−' : ''}${price(Math.abs(row.change))}` : '—'}</td>
                  <td className={`${styles.num} ${styles.dir}`}>{pct(row.percent_change)}</td>
                  <td className={`${styles.num} ${styles.optCol}`}>{price(row.low)}</td>
                  <td className={`${styles.num} ${styles.optCol}`}>{price(row.high)}</td>
                  <td className={styles.rangeCol}><RangeBar low={row.low} high={row.high} last={row.last} previous={row.previous_close} /></td>
                </tr>
              );
            })}
            {vix && (
              <tr data-dir={direction(vix.percent_change)}
                {...hover.bind(<><strong>INDIA VIX</strong><HoverRows rows={[['Level', price(vix.current)], ['Change', `${price(Math.abs(vix.change))} (${pct(vix.percent_change)})`], ['Reading', Number(vix.current) > 20 ? 'Elevated expected volatility' : Number(vix.current) < 13 ? 'Low expected volatility' : 'Normal range'], ['Source', verdict.label], ['As of', verdict.asOf]]} />{footer}{stale && <small>Last received level — not a current reading.</small>}</>)}>
                <th scope="row"><span>INDIA VIX</span></th>
                <td className={styles.num}>{price(vix.current)}</td>
                <td className={`${styles.num} ${styles.dir} ${styles.optCol}`}>{isNum(vix.change) ? `${Number(vix.change) > 0 ? '+' : Number(vix.change) < 0 ? '−' : ''}${price(Math.abs(vix.change))}` : '—'}</td>
                <td className={`${styles.num} ${styles.dir}`}>{pct(vix.percent_change)}</td>
                <td className={`${styles.num} ${styles.optCol}`}>—</td><td className={`${styles.num} ${styles.optCol}`}>—</td>
                <td className={styles.rangeCol} />
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
