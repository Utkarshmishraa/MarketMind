// The Dashboard's pick cards (moved out of Dashboard.jsx, owner 12 Nov 2026): Ideas on the Desk with the next session's
// list, Tomorrow's watchlist, the provisional list built in session for the next one, and how the last list did. Every
// list is a grid of compact tiles (PickRow / ResultTile: name and side chip, numbers as chips, one short line); the long
// sentences sit in each card's detail popup. Words from lib/tomorrow-watchlist.js; RESEARCH only.
import {DetailPanel, Loading} from '@/components/ui';
import PickRow, {PickGrid, PickTilePlaceholder, ResultTile} from './PickRow';
import {WatchlistItems, WatchlistResults} from './TomorrowWatchlist';
import {nextSetups, watchlistView} from '@/lib/tomorrow-watchlist.js';
import {isAfterClose, isBeforeOpen} from '@/lib/session-phase';
import styles from './Dashboard.module.css';

// owner 12 Nov 2026: a list card takes two grid columns where the grid has them (one on a phone), so its tiles sit side by side
const LIST_W = 2;
// the tiles Ideas on the Desk lists (nextSetups n) and reserves while the plan is read
const DESK_PICKS = 4;

/** Off-session the plan carries the next session's list (ideas tomorrow_watchlist_read: desk_visible until the open), so
 *  while the plan is read the desk card reserves the list's box; in session it does not (no list until about 15:10). */
const expectsDeskList = phaseId => isBeforeOpen(phaseId) || isAfterClose(phaseId) || phaseId === 'POSTAUCTION';

/** Ideas on the Desk. `onPick(symbol)`: a pick's name focuses the heatmap on it. */
export function deskCard(view, onPick = null) {
  // T-2555 (owner 1 Nov): always on the page, in its final place, one line while reading
  const deskLine = !view.desk && !view.readFailures?.monitor?.error
    ? <span role="status" aria-busy="true">Reading waiting ideas…</span>
    : view.desk?.count ? <a href="/orchestrator">{view.desk.count} ready · verified ›</a> : view.desk?.watching ? <a className={styles.dim} href="/orchestrator">None verified · {view.desk.watching} on watch ›</a> : <span className={styles.dim}>No idea waiting</span>;
  // owner 10 Nov 2026: off-session the card also shows the next session's list, as the Desk's Watch band does
  // owner 11 Nov 2026: the provisional list (built in session about 15:10) shows beside waiting ideas too
  const listed = nextSetups(view.plan?.tomorrow_watchlist, DESK_PICKS, view.sectorOf);
  const next = view.desk?.count && !listed?.provisional ? null : listed;
  const notes = next ? [next.overnight, next.changes].filter(Boolean) : [];
  const reserve = !next && view.planLoading && expectsDeskList(view.phase?.id);
  // perf probe 12 Nov 2026 (CLS 0.04 -> 0.69): the card is a list card from the first frame, list or not, so its width
  // never changes when the plan answers (a 1 -> 2 column jump moved every card beside and under it)
  return {id: 'desk', title: 'Ideas on the Desk', urgency: 'act', calm: !view.desk?.count, ...(view.desk?.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    w: LIST_W,
    ...(notes.length ? {detail: <DetailPanel label="Next session's list" testId="desk-next-detail" why={notes.join(' ')} />} : {}),
    body: <>
      <p className={styles.line} data-testid="desk-waiting">{deskLine}</p>
      {next ? <div data-testid="desk-next-list">
        <p className={styles.line}><a href="/orchestrator">{next.heading} ›</a></p>
        <PickGrid>{next.first.map(p => <PickRow key={p.symbol} row={p} extra={p.extra} testId="desk-next-pick" onOpen={onPick} />)}</PickGrid>
        {next.more ? <p className={styles.dim}>+{next.more} more on the Desk</p> : null}
      </div> : reserve ? <div data-testid="desk-next-reserved" aria-busy="true">
        <p className={styles.line}>&nbsp;</p>
        <PickGrid>{Array.from({length: DESK_PICKS}, (_, i) => <PickTilePlaceholder key={i} />)}</PickGrid>
      </div> : null}
    </>};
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
  // owner 12 Nov 2026: what worked and what did not on the last list, back on the Dashboard as tiles with a verdict chip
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
