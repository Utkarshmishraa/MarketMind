// The Dashboard's pick cards (moved out of Dashboard.jsx, owner 12 Nov 2026): Ideas on the Desk with the next session's
// list, Tomorrow's watchlist and how the last list did. Every pick row is the one PickRow (name · sector · level · price ·
// change · distance; the name opens the heatmap on that stock). Words from lib/tomorrow-watchlist.js; RESEARCH only.
import PickRow from './PickRow';
import {WatchlistItems, WatchlistResults} from './TomorrowWatchlist';
import {nextSetups, watchlistView} from '@/lib/tomorrow-watchlist.js';
import styles from './Dashboard.module.css';

/** Ideas on the Desk. `onPick(symbol)`: a pick's name focuses the heatmap on it. */
export function deskCard(view, onPick = null) {
  // T-2555 (owner 1 Nov): always on the page, in its final place, one line while reading
  const deskLine = !view.desk && !view.readFailures?.monitor?.error
    ? <span role="status" aria-busy="true">Reading waiting ideas…</span>
    : view.desk?.count ? <a href="/orchestrator">{view.desk.count} ready · verified ›</a> : view.desk?.watching ? <a className={styles.dim} href="/orchestrator">None verified · {view.desk.watching} on watch ›</a> : <span className={styles.dim}>No idea waiting</span>;
  // owner 10 Nov 2026: off-session the card also shows the next session's list, as the Desk's Watch band does
  // owner 11 Nov 2026: the provisional list (built in session about 15:10) shows beside waiting ideas too
  const listed = nextSetups(view.plan?.tomorrow_watchlist, 4, view.sectorOf);
  const next = view.desk?.count && !listed?.provisional ? null : listed;
  return {id: 'desk', title: 'Ideas on the Desk', urgency: 'act', calm: !view.desk?.count, ...(view.desk?.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    body: <>
      <p className={styles.line} data-testid="desk-waiting">{deskLine}</p>
      {next ? <div data-testid="desk-next-list">
        <p className={styles.line}><a href="/orchestrator">{next.heading} ›</a></p>
        {next.first.map(p => <PickRow key={p.symbol} row={p} extra={p.extra} testId="desk-next-pick" onOpen={onPick} />)}
        {next.more ? <p className={styles.dim}>+{next.more} more on the Desk</p> : null}
        {next.overnight ? <p className={styles.line} data-testid="desk-next-overnight">{next.overnight}</p> : null}
        {next.changes ? <p className={styles.line} data-testid="desk-next-changes">{next.changes}</p> : null}
      </div> : null}
    </>};
}

/** T-2771 Tomorrow's watchlist and T-3098 how the last closed list did (its own card), or none. */
export function watchlistCards(view, onPick = null) {
  const wl = watchlistView(view.plan?.tomorrow_watchlist, view.watchlistLive, view.sectorOf);
  if (!wl) return [];
  // Owner, 7 Nov 2026: the title names the session it is for and the close it comes from; the picks come first
  const cards = [{id: 'watchlist', title: wl.heading, urgency: 'watch', body: <div data-testid="dashboard-watchlist">
    <p className={styles.line}>{wl.label}</p>
    {wl.gap ? <p className={styles.line}>{wl.gap}</p> : null}
    {wl.overnight ? <p className={styles.line} data-testid="watchlist-overnight">{wl.overnight}</p> : null}
    {wl.changes ? <p className={styles.line} data-testid="watchlist-changes">{wl.changes}</p> : null}
    <WatchlistItems items={wl.items} onOpen={onPick} />
    {!wl.results && wl.resultNote ? <p className={styles.line} data-testid="watchlist-result-note">{wl.resultNote}</p> : null}
    {wl.previous && !wl.results ? <p className={styles.line}>{wl.previous}</p> : null}</div>}];
  if (wl.results) cards.push({id: 'watchlist-results', title: wl.results.title, urgency: 'watch',
    body: <WatchlistResults results={wl.results} previous={wl.previous} note={wl.resultNote} />});
  return cards;
}
