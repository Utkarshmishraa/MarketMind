// T-2771: Tomorrow's watchlist on the Desk, before the open only ("Tomorrow's watchlist: 12 picks"), unfolding to each
// pick with why it was picked, what could trigger and at what level, and that trade type's record in short sentences;
// T-3098: and how the last closed list did on its day. From GET /premarket-plan `tomorrow_watchlist`; the service decides when it shows. RESEARCH, advisory only:
// nothing here is an alert, an idea or an order.
import {watchlistView} from '@/lib/tomorrow-watchlist.js';
import styles from './Desk.module.css';

/** A folded list says how to open it. */
const OPEN_WORD = 'click to open';

export function WatchlistItems({items}) {
  if (!items.length) return null;
  return <ul className={styles.scanlist}>
    {items.map(i => <li key={i.symbol} data-testid="watchlist-item"><b>{i.symbol}</b>
      {i.direction ? <> <b data-testid="watchlist-direction">{i.direction}</b></> : null}
      {i.stretch ? <div data-testid="watchlist-stretch">{i.stretch}</div> : null}
      {i.why ? <div title={i.whyAll || undefined}>{i.why}</div> : null}
      {i.trigger ? <div>{i.trigger}</div> : null}
      {i.more.map(m => <div key={m}>{m}</div>)}
      {i.record ? <div className={styles.wlMuted}>{i.record}</div> : null}
      {i.gapNote ? <div>{i.gapNote}</div> : null}
    </li>)}
  </ul>;
}

/** T-3183: what the stretch rule took off the list, with the rule itself, so nothing leaves the list unsaid. */
export function WatchlistLeftOut({items, rule}) {
  if (!items.length) return null;
  return <details data-testid="watchlist-left-out">
    <summary>Left out as stretched: {items.map(i => i.symbol).join(', ')} · {OPEN_WORD}</summary>
    {rule ? <p className={styles.wlMuted}>{rule}</p> : null}
    <ul className={styles.scanlist}>
      {items.map(i => <li key={i.symbol}><b>{i.symbol}</b>{i.direction ? ` ${i.direction}` : ''}{i.stretch ? <div>{i.stretch}</div> : null}</li>)}
    </ul>
  </details>;
}

/** T-3098: how the last closed list did on its day: the list's summary first, its record over time, then one small card
 *  per share, best first. Every figure and sentence comes from the service. */
export function WatchlistResults({results, previous, note = '', heading = false}) {
  if (!results) return null;
  return <section className={styles.wlResults} data-testid="watchlist-results">
    {heading ? <h4 data-testid="watchlist-results-title">{results.title}</h4> : null}
    {note ? <p data-testid="watchlist-result-note">{note}</p> : null}
    <p data-testid="watchlist-results-summary"><b>{results.summary}</b></p>
    {results.overTime ? <details>
      <summary data-testid="watchlist-results-over-time">{results.overTime} · {OPEN_WORD}</summary>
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
    <summary data-testid="watchlist-stream-text">{text} · {OPEN_WORD}</summary>
    <ul className={styles.scanlist}>
      {names.map(n => <li key={n.symbol} data-testid="watchlist-stream-item"><b>{n.symbol}</b>{n.why ? <div>{n.why}</div> : null}</li>)}
    </ul>
  </details>;
}

export default function TomorrowWatchlist({block}) {
  const v = watchlistView(block);
  if (!v || !v.desk) return null;
  return <details className={styles.scanline} data-testid="desk-watchlist" title={v.note || undefined}>
    {/* the picks' names without opening anything; the reasons and the last list's results one click away, and it says so */}
    <summary data-testid="desk-watchlist-text">{v.heading} · {v.label}
      {v.items.length ? <div data-testid="desk-watchlist-names">{v.items.map(i => i.symbol).join(', ')}</div> : null}
      <div className={styles.wlMuted} data-testid="desk-watchlist-open">{OPEN_WORD}: why each was picked{v.results ? `, then ${v.results.title}` : ''}</div>
    </summary>
    {v.gap ? <p>{v.gap}</p> : null}
    <WatchlistItems items={v.items} />
    <WatchlistLeftOut items={v.leftOut} rule={v.stretchRule} />
    <StreamList text={v.streamText} names={v.streamNames} />
    {v.results ? <WatchlistResults results={v.results} previous={v.previous} note={v.resultNote} heading />
      : <>{v.resultNote ? <p data-testid="watchlist-result-note">{v.resultNote}</p> : null}{v.previous ? <p>{v.previous}</p> : null}</>}
  </details>;
}
