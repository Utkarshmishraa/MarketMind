// The Dashboard's pick cards (moved out of Dashboard.jsx, owner 12 Nov 2026): Trade ideas with the next session's
// list, Tomorrow's watchlist, the provisional list built in session for the next one, and how the last list did. Every
// list is a grid of compact tiles (PickRow / ResultTile: name and side chip, numbers as chips, one short line); the long
// sentences sit in each card's detail popup. Words from lib/tomorrow-watchlist.js; RESEARCH only.
import {DetailPanel, Loading} from '@/components/ui';
import PickRow, {PickGrid, ResultTile} from './PickRow';
import {WatchlistItems, WatchlistResults} from './TomorrowWatchlist';
import {watchlistView} from '@/lib/tomorrow-watchlist.js';
import styles from './Dashboard.module.css';

// owner 12 Nov 2026: a list card takes two grid columns where the grid has them (one on a phone), so its tiles sit side by side
const LIST_W = 2;

/** Trade ideas: the waiting ideas only. Owner 12 Nov 2026 23:55 ("Trade ideas showing same details as for
 *  Fri 13th list - duplicate details"): the next session's list lives in its own card (watchlistCards), never twice. */
export function deskCard(view) {
  // T-2555 (owner 1 Nov): always on the page, in its final place, one line while reading
  const deskLine = !view.desk && !view.readFailures?.monitor?.error
    ? <span role="status" aria-busy="true">Reading waiting ideas…</span>
    : view.desk?.count ? <a href="/ideas">{view.desk.count} ready · verified ›</a> : view.desk?.watching ? <a className={styles.dim} href="/ideas">None verified · {view.desk.watching} on watch ›</a> : <span className={styles.dim}>No idea waiting</span>;
  // UI WP-2 (spec H2, owner review 16 Nov: off-market "STALE · 1 min" and ranked act now while it said "No idea
  // waiting"): off-market the card says Closed · last session instead of an age. An empty card keeps its place, calm
  // (owner 6 Nov 2026 and T-2555: no urgency word, no move when an idea arrives), so it is not re-ranked to info.
  // WP-1: the closed words should come from lib/data-freshness.js once its off-market helper lands
  const closed = Boolean(view.closed);
  return {id: 'desk', title: 'Trade ideas', urgency: 'act', calm: !view.desk?.count,
    ...(closed ? {chip: <span className="ui-chip" data-tone="info" data-testid="desk-closed">Closed · last session</span>}
      : view.desk?.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    body: <p className={styles.line} data-testid="desk-waiting">{deskLine}</p>};
}

const listBody = (wl, onPick, testId) => <div data-testid={testId}>
  <p className={styles.line}><span className="ui-chip">{wl.label}</span>{wl.gap ? <> {wl.gap}</> : null}</p>
  {wl.items.length ? <PickGrid>{wl.items.map(i => <PickRow key={i.symbol} row={i.row} onOpen={onPick}
    extra={wl.provisional ? [i.dayMove, i.hold].filter(Boolean).join(' · ') : ''} />)}</PickGrid> : null}
</div>;

// the long form of a list (why each was picked, what could trigger, its record) behind the card's detail popup
const listDetail = (wl, label) => <DetailPanel label={label} testId="watchlist-detail"
  why={[wl.overnight, wl.changes].filter(Boolean).join(' ') || wl.note || undefined}>
  <WatchlistItems items={wl.items} />
</DetailPanel>;

/** Owner 12 Nov 2026: the list built in session for the next one (about 15:10); always on the page, saying why it is empty. */
function provisionalCard(view, wl, onPick) {
  const card = {id: 'provisional', urgency: 'watch', w: LIST_W};
  if (wl?.provisional) return {...card, title: wl.heading, body: listBody(wl, onPick, 'provisional-list'), detail: listDetail(wl, wl.heading)};
  const title = 'Next session\'s list (built in session)';
  if (view.planLoading) return {...card, title, body: <Loading label="Reading the next session's list" lines={2} />};
  const why = wl?.changes ? `The evening list has replaced it. ${wl.changes}`
    : 'No list yet today. Built shortly before the close for the next session.';
  return {...card, title, calm: true, body: <p className={styles.line} data-testid="provisional-empty">{why}</p>};
}

/** T-2771 Tomorrow's watchlist, the provisional list and T-3098 how the last closed list did (its own card, always there
 *  while the plan has a list: the result, or why there is none yet). */
export function watchlistCards(view, onPick = null) {
  const wl = watchlistView(view.plan?.tomorrow_watchlist, view.watchlistLive, view.sectorOf);
  const cards = [];
  // Owner, 7 Nov 2026: the title names the session it is for and the close it comes from; the picks come first.
  // The provisional list has its own card (below), never twice.
  if (wl && !wl.provisional) cards.push({id: 'watchlist', title: wl.heading, urgency: 'watch', w: LIST_W,
    body: listBody(wl, onPick, 'dashboard-watchlist'), detail: listDetail(wl, wl.heading)});
  cards.push(provisionalCard(view, wl, onPick));
  if (!wl) return cards;
  // owner 12 Nov 2026: what worked and what did not on the last list, back on Home as tiles with a verdict chip
  const r = wl.results;
  cards.push(r ? {id: 'watchlist-results', title: r.title, urgency: 'watch', w: LIST_W,
    body: <div data-testid="watchlist-results-card">
      {wl.resultNote ? <p className={styles.line} data-testid="watchlist-result-note">{wl.resultNote}</p> : null}
      <p className={styles.line} data-testid="watchlist-results-summary"><b>{r.summary}</b></p>
      <PickGrid testId="results-grid">{r.picks.map(p => <ResultTile key={p.symbol} r={p} onOpen={onPick} />)}</PickGrid>
    </div>,
    detail: <DetailPanel label={r.title} testId="watchlist-results-detail"><WatchlistResults results={r} previous={wl.previous} note={wl.resultNote} /></DetailPanel>}
    : {id: 'watchlist-results', title: 'How the last list did', urgency: 'watch', calm: true,
      body: <div data-testid="watchlist-results-card">
        <p className={styles.line} data-testid="watchlist-result-note">{wl.resultNote || 'No result yet for the last list.'}</p>
        {wl.previous ? <p className={styles.line}>{wl.previous}</p> : null}
      </div>});
  return cards;
}
