'use client';
// T-1399 (owner 22 Oct ~20:15 "I should be able to see indices prices always on screens"); T-2116 (owner 29 Oct): the
// Market strip, one thin row directly under the header on every page and width: NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP
// and India VIX (last, change %, direction cue; one shared age for the row, T-2580; the close when the market is closed)
// from the shell's ONE /api/market/indices poll, and at most one prices warning. Owner 4 Nov 2026: the status chips
// (session, Kite, data, ready, open risk) left this strip for the header, next to the clock (StatusChips.jsx); the alert
// count is the bell. T-2764 (owner 4 Nov): GIFT NIFTY (price, change since the NSE close) follows India VIX, with
// market-data's implied-open line labelled research; every item keeps its full words and the row wraps to another line
// where they do not fit (T-2767: the old moving loop, never reached since the row wraps, is deleted). T-3410: the alert
// signs left this strip (Chrome alerts: the header's Status popover; blocked sound: the bell), so it holds prices only.
import Link from 'next/link';
import {useState} from 'react';
import {marketPanelView, phoneIndexRows} from './market-panel';
import LiveValue from '../dashboard/LiveValue';
import styles from './Shell.module.css';

/** T-4187: the Charts page of an index (the /charts?symbol=<symbol> link of T-3998). */
export const indexChartHref = (symbol) => `/charts?symbol=${encodeURIComponent(symbol)}`;

/** T-3185: the change with its arrow in its own span: on a narrow window the arrow gives way, the + or - stays. */
export function changeCell(text) {
  const m = /^([▲▼]) (.*)$/.exec(String(text ?? ''));
  return m ? <><span className={styles.cue}>{m[1]} </span>{m[2]}</> : text;
}

/** The index rows and their ONE shared data age (T-2580; each index's own age is its title, a stale one that lags
 *  the others shows its own). */
function IndexRows({rows, age, implied = null}) {
  const keep = phoneIndexRows(rows);
  return (
    <table className={styles.mktTable} data-testid="market-indices" aria-label="Index prices">
      <tbody>
        {rows.map((r) => (
          <tr key={r.name} data-index={r.name} data-age-state={r.ageState} data-phone={keep.has(r.name) ? 'keep' : 'more'} data-recorded={r.notRecorded ? 'no' : undefined} title={[r.name, r.title].filter(Boolean).join(' · ')}>
            {/* T-2580: the short plain name (layout.json ticker.shortNames); the full name is the title and the accessible name */}
            {/* T-4187: an index of the one list is a link that opens that index on Charts (a real link: the keyboard reaches it) */}
            <th scope="row" aria-label={r.symbol ? undefined : r.name}>{r.symbol
              ? <Link href={indexChartHref(r.symbol)} prefetch={false} className={styles.mktLink} aria-label={`${r.name} chart`} title={`${r.name}: open its chart`}>{r.short || r.name}</Link>
              : (r.short || r.name)}</th>
            {/* a new price cues up / down for 400 ms (T-584); T-1616: each value in a .cell span (no shift when it gains a digit) */}
            <LiveValue as="td" className={styles.num} value={r.lastValue}><span className={styles.cell}>{r.last}</span></LiveValue>
            <td className={`${styles.num} ui-tone`} data-tone={r.tone}><span className={styles.cell}>{changeCell(r.change)}</span></td>
            {r.marked ? <td className={styles.age} data-age-tone={r.ageTone} data-marked="true" title={r.ageTitle || undefined}><span className={styles.cell}>{r.age}</span></td> : null}
          </tr>
        ))}
        <tr data-testid="market-age" data-age-state={age.state} title={age.title}>
          <td className={styles.age} data-age-tone={age.tone}><span className={styles.cell}>{age.text}</span></td>
        </tr>
        {/* T-2764: GIFT NIFTY's implied open (market-data's one estimate), labelled research until proven; advisory only.
            T-3410 (owner 12 Nov 2026): the label is a plain word beside the estimate, not a capital-letter chip */}
        {implied ? (
          <tr data-testid="gift-implied" data-strip-item="gift-implied" title={implied.title}>
            <td className={styles.implied}>{implied.text} <span className={styles.label} data-label={implied.label}>({implied.label.toLowerCase()})</span></td>
          </tr>
        ) : null}
      </tbody>
    </table>
  );
}

export default function MarketPanel({status, now, risk}) {
  const v = marketPanelView(status, now, risk, status?.kiteAccounts ?? null);
  const warn = v.kite.loggedOut ? null : v.indices.warn;
  const [expanded, setExpanded] = useState(false);
  const hidden = v.indices.rows.length - phoneIndexRows(v.indices.rows).size;
  return (
    <section className={styles.mkt} data-testid="market-panel" data-state={v.indices.state} aria-label="Market prices"
      data-warn={v.kite.loggedOut || v.indices.warn ? 'true' : undefined} data-expanded={expanded ? 'true' : undefined}>
      {warn ? <span className={styles.mktWarn} role="status" data-testid="market-warn" title={v.indices.warnTitle}>{warn}</span> : null}
      <div className={styles.ticker} data-testid="index-ticker">
        <div className={styles.tickerTrack}>
          <IndexRows rows={v.indices.rows} age={v.indices.age} implied={v.indices.implied} />
        </div>
      </div>
      {/* UI refinement X14: on a phone the row shows Nifty, Bank Nifty and VIX; this opens the rest (hidden outside a phone) */}
      {hidden > 0 ? <button type="button" className={styles.mktMore} data-testid="market-more" aria-expanded={expanded}
        aria-label={expanded ? 'Show fewer index prices' : `Show ${hidden} more index prices`} onClick={() => setExpanded((x) => !x)}>{expanded ? 'Less' : `+${hidden}`}</button> : null}
    </section>
  );
}
