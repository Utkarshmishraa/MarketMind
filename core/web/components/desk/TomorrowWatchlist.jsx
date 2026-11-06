// T-2771: Tomorrow's watchlist on the Desk, before the open only ("Tomorrow's watchlist: 12 picks"), unfolding to each
// pick with why it was picked, what could trigger and at what level, and that trade type's record in short sentences;
// T-3098: and how the last closed list did on its day. From GET /premarket-plan `tomorrow_watchlist`; the service decides when it shows. RESEARCH, advisory only:
// nothing here is an alert, an idea or an order.
import {watchlistView} from '@/lib/tomorrow-watchlist.js';
import styles from './Desk.module.css';

export function WatchlistItems({items}) {
  if (!items.length) return null;
  return <ul className={styles.scanlist}>
    {items.map(i => <li key={i.symbol} data-testid="watchlist-item"><b>{i.symbol}</b>
      {i.why ? <div title={i.whyAll || undefined}>{i.why}</div> : null}
      {i.trigger ? <div>{i.trigger}</div> : null}
      {i.more.map(m => <div key={m}>{m}</div>)}
      {i.record ? <div className={styles.wlMuted}>{i.record}</div> : null}
      {i.gapNote ? <div>{i.gapNote}</div> : null}
    </li>)}
  </ul>;
}

/** T-3098: how the last closed list did on its day: the list's summary first, its record over time, then one small card
 *  per share, best first. Every figure and sentence comes from the service. */
export function WatchlistResults({results, previous}) {
  if (!results) return null;
  return <section className={styles.wlResults} data-testid="watchlist-results">
    <p data-testid="watchlist-results-summary"><b>{results.summary}</b></p>
    {results.overTime ? <details>
      <summary data-testid="watchlist-results-over-time">{results.overTime}</summary>
      <ul className={styles.scanlist}>{results.overTimeRows.map(r => <li key={r}>{r}</li>)}</ul>
    </details> : null}
    {previous ? <p>{previous}</p> : null}
    <div className={styles.wlShares}>
      {results.picks.map(r => <article key={r.symbol} className={styles.wlShare} data-testid="watchlist-result" data-verdict={r.verdict}>
        <header className={styles.wlHead}><b>{r.symbol}</b><span className={styles.wlWord}>{r.word}</span></header>
        <p>{r.text}</p>
        {r.metrics.length ? <dl className={styles.wlMetrics}>
          {r.metrics.map(m => <div key={m.label}><dt>{m.label}</dt><dd>{m.value}</dd></div>)}
        </dl> : null}
        {r.also.map(a => <p key={a} className={styles.wlMuted}>{a}</p>)}
        {r.ideas ? <p className={styles.wlMuted}>{r.ideas}</p> : null}
      </article>)}
    </div>
    <p className={styles.wlMuted} data-testid="watchlist-results-source">{results.asOf}. {results.planNote}</p>
  </section>;
}

/** Owner, 7 Nov 2026: the stocks chosen this evening for the next session's live stream, each with why it is on the list. */
export function StreamList({text, names}) {
  if (!text) return null;
  if (!names.length) return <p className={styles.wlMuted} data-testid="watchlist-stream-text">{text}</p>;
  return <details data-testid="watchlist-stream">
    <summary data-testid="watchlist-stream-text">{text}</summary>
    <ul className={styles.scanlist}>
      {names.map(n => <li key={n.symbol} data-testid="watchlist-stream-item"><b>{n.symbol}</b>{n.why ? <div>{n.why}</div> : null}</li>)}
    </ul>
  </details>;
}

export default function TomorrowWatchlist({block}) {
  const v = watchlistView(block);
  if (!v || !v.desk) return null;
  return <details className={styles.scanline} data-testid="desk-watchlist" title={v.note || undefined}>
    <summary data-testid="desk-watchlist-text">{v.text} · {v.label}</summary>
    {v.resultNote ? <p data-testid="watchlist-result-note">{v.resultNote}</p> : null}
    {v.gap ? <p>{v.gap}</p> : null}
    <WatchlistItems items={v.items} />
    <StreamList text={v.streamText} names={v.streamNames} />
    {v.results ? <WatchlistResults results={v.results} previous={v.previous} /> : v.previous ? <p>{v.previous}</p> : null}
  </details>;
}
