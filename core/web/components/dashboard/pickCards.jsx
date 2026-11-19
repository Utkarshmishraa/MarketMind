// The Dashboard's pick cards (moved out of Dashboard.jsx, owner 12 Nov 2026): Trade ideas with the next session's
// list, Tomorrow's watchlist, the provisional list built in session for the next one, and how the last list did. Every
// list is a grid of compact tiles (PickRow: name and side chip, numbers as chips, one short line); the long
// sentences sit in each card's detail popup. Words from lib/tomorrow-watchlist.ts; RESEARCH only.
import {DetailPanel, Loading} from '@/components/ui';
import {CLOSED_CHIP} from '@/lib/data-freshness';
import {homeLine} from '@/components/opportunities/opportunities-model';
import {dayTypeView} from './day-type-model';
import PickRow, {PickGrid} from './PickRow';
import {WatchlistItems, WatchlistResults} from './TomorrowWatchlist';
import {watchlistView} from '@/lib/tomorrow-watchlist';
import {LAYOUT} from '@/lib/ui-layout.js';
import styles from './Dashboard.module.css';

/** UI WP-2 (spec H5, review 16 Nov: an unexplained all-caps "RESEARCH" tag): the list's provenance in plain words, with
 *  what it means in the tooltip. The one ProvenanceChip has no research value (RESEARCH reads Modelled there, which these
 *  picks are not: real closes, untested rules), so the list keeps this chip on the shared ui-chip class. */
export const RESEARCH_CHIP = Object.freeze({text: 'Research · not tested',
  title: 'Picked by research rules after the close. Untested on paper or live; never an alert or advice.'});
const ResearchChip = ({label}) => <span className="ui-chip" data-testid="research-chip" title={RESEARCH_CHIP.title}>
  {String(label || '').toUpperCase() === 'RESEARCH' ? RESEARCH_CHIP.text : label}</span>;

/** UI WP-2 (spec H6, review 16 Nov: the watchlist bodies scrolled inside their cards, two scrollbars side by side): a
 *  list shows its first layout.json lists.groupRows picks and the rest under one "Show all N" in place. */
export function splitPicks(items) {
  const n = LAYOUT.lists.groupRows;
  return items.length > n + 1 ? [items.slice(0, n), items.slice(n)] : [items, []];
}

/** T-3773: the silence card's title, the same words as the Ideas page's (core/ideas/desk_view_silence.TITLE). */
export const SILENCE_TITLE = 'Nothing qualifies right now';

// owner 12 Nov 2026: a list card takes two grid columns where the grid has them (one on a phone), so its tiles sit side by side
const LIST_W = 2;

/** Trade ideas: the waiting ideas only. Owner 12 Nov 2026 23:55 ("Trade ideas showing same details as for
 *  Fri 13th list - duplicate details"): the next session's list lives in its own card (watchlistCards), never twice. */
export function deskCard(view) {
  // T-2555 (owner 1 Nov): always on the page, in its final place, one line while reading
  const deskLine = !view.desk && !view.readFailures?.monitor?.error
    ? <span role="status" aria-busy="true">Reading waiting ideas…</span>
    : view.desk?.count ? <a href="/ideas">{view.desk.count} ready · verified ›</a>
    // T-3773: nothing to take: say so plainly; Ideas names what would change it (the card's age is its as-of time)
    : <a className={styles.dim} href="/ideas" data-testid="desk-silence-line">{`${SILENCE_TITLE} · `}{view.desk?.watching ? `${view.desk.watching} on watch · ` : ''}what would change it ›</a>;
  // UI WP-2 (spec H2, owner review 16 Nov: off-market "STALE · 1 min" and ranked act now while it said "No idea
  // waiting"): off-market the card says Closed · last session instead of an age. An empty card keeps its place, calm
  // (owner 6 Nov 2026 and T-2555: no urgency word, no move when an idea arrives), so it is not re-ranked to info.
  const closed = Boolean(view.closed);
  return {id: 'desk', title: 'Trade ideas', urgency: 'act', calm: !view.desk?.count,
    ...(closed ? {chip: <span className="ui-chip" data-tone="info" data-testid="desk-closed">{CLOSED_CHIP}</span>}
      : view.desk?.asOf ? {asOf: view.desk.asOf, staleAfterS: 60} : {}),
    body: <><p className={styles.line} data-testid="desk-waiting">{deskLine}</p>{opportunityLine(view.opportunities)}{dayTypeBlock(view.dayType)}</>};
}

/** T-3761 / T-3762: the day-type call by the first hour, its record beside the base rate, or "no call" (RESEARCH counts, never advice). */
function dayTypeBlock(body) {
  const v = dayTypeView(body);
  if (!v) return null;
  return <div data-testid="home-day-type" data-state={v.state}>
    <p className={styles.line}><strong>{v.title}</strong>{' · '}{v.head}</p>
    {v.lines.map(l => <p key={l} className={styles.dim}>{l}</p>)}
    {v.record.length ? <ul data-testid="home-day-type-record">{v.record.map(l => <li key={l} className={styles.dim}>{l}</li>)}</ul> : null}
    {v.scored ? <p className={styles.dim}>{v.scored}</p> : null}
    {v.label ? <p className={styles.dim}>{v.label}</p> : null}
  </div>;
}

/** T-3765: Home's one opportunities line (the board is on Ideas): drawn only once its read has answered. */
function opportunityLine(body) {
  const line = homeLine(body);
  return line ? <p className={styles.line} data-testid="home-opportunities" data-tone={line.tone}><a className={styles.dim} href="/ideas">{line.text} ›</a></p> : null;
}

const listBody = (wl, onPick, testId, head = null) => {
  const [first, rest] = splitPicks(wl.items);
  const tile = i => <PickRow key={i.symbol} row={i.row} onOpen={onPick} extra={wl.provisional ? [i.dayMove, i.hold].filter(Boolean).join(' · ') : ''} />;
  return <div data-testid={testId}>
    <p className={styles.line}><ResearchChip label={wl.label} />{wl.gap ? <> {wl.gap}</> : null}</p>
    {head}
    {first.length ? <PickGrid>{first.map(tile)}</PickGrid> : null}
    {rest.length ? <details data-testid="picks-show-all"><summary>Show all {wl.items.length}</summary><PickGrid testId="pick-grid-rest">{rest.map(tile)}</PickGrid></details> : null}
  </div>;
};

// the long form of a list (why each was picked, what could trigger, its record) behind the card's detail popup
const listDetail = (wl, label) => <DetailPanel label={label} testId="watchlist-detail"
  why={[wl.overnight, wl.changes].filter(Boolean).join(' ') || wl.note || undefined}>
  <WatchlistItems items={wl.items} />
</DetailPanel>;

/** Owner 12 Nov 2026: the list built in session for the next one (at the jobs loop's build time); always on the page, saying why it is empty. */
function provisionalCard(view, wl, onPick) {
  const card = {id: 'provisional', urgency: 'watch', w: LIST_W};
  if (wl?.provisional) return {...card, title: wl.heading, body: listBody(wl, onPick, 'provisional-list'), detail: listDetail(wl, wl.heading)};
  const title = 'Next session\'s list (built in session)';
  if (view.planLoading) return {...card, title, body: <Loading label="Reading the next session's list" lines={2} />};
  if (wl?.changes && !inForceToday(view)) {
    return {...card, w: 1, title, calm: true,
      body: <p className={styles.line} data-testid="provisional-empty">{`The evening list has replaced it. ${wl.changes}`}</p>};
  }
  // T-4026 (owner 17 Nov 2026 14:10: "No list yet today. Built shortly before the close" all session): one slim line with
  // the build time the ideas service serves (the jobs loop's own trigger through the session owner) and the list in force
  const build = view.plan?.tomorrow_watchlist?.provisional_build;
  const when = typeof build?.text === 'string' && build.text ? build.text : 'Built before the close';
  const now = wl && !wl.provisional && wl.heading ? wl.heading : '';
  // T-3901 (live 17 Nov 2026: one line in a two-column card, 826 x 58 at 1280): with no list the card is one column
  return {...card, w: 1, title, calm: true, body: <p className={styles.line} data-testid="provisional-empty">
    <span data-testid="provisional-build">{when}</span>{now ? <> · <span data-testid="provisional-in-force">In force: {now}</span></> : null}
  </p>};
}

/** T-4026 (live 19 Nov 2026 09:20: no "Next session's list" line in session): is the list in force the one for the
 *  session day the page is on (the plan's `target_session` is not after the session owner's day, `view.phase.date`)?
 *  Then today's in-session list is still to be built, and "Since the 15:10 list: ..." on the list in force is about
 *  yesterday's in-session list, not a replacement of today's. Unknown day or session: false (the evening rule). Pure. */
export function inForceToday(view) {
  const target = view?.plan?.tomorrow_watchlist?.target_session;
  const today = view?.phase?.date;
  return typeof target === 'string' && typeof today === 'string' && Boolean(target) && Boolean(today) && target <= today;
}

/** T-2771 Tomorrow's watchlist, the provisional list and T-3098 how the last closed list did (its own card, always there
 *  while the plan has a list: the result, or why there is none yet). */
export function watchlistCards(view, onPick = null) {
  const wl = watchlistView(view.plan?.tomorrow_watchlist, view.watchlistLive, view.sectorOf);
  const cards = [];
  // Owner, 7 Nov 2026: the title names the session it is for and the close it comes from; the picks come first.
  // The provisional list has its own card (below), never twice.
  // UI WP-2 (spec H7, review 16 Nov: off-market the provisional card said only "The evening list has replaced it.
  // Since 15:10: ..."): once the evening list has replaced it, that change line heads the watchlist card and the
  // provisional card is not drawn
  // T-4026 (live 19 Nov 2026, in session: the list for today carried yesterday's "Since the 15:10 list: ..." line, so the
  // page read today's in-session list as already replaced and drew no line saying when it is built): the evening list
  // has replaced the in-session one only while it is for a later session; a list in force for today keeps its change
  // line, and the next session's line (the served build time) is drawn under it
  const changed = Boolean(wl && !wl.provisional && wl.changes);
  const replaced = changed && !inForceToday(view);
  if (wl && !wl.provisional) cards.push({id: 'watchlist', title: wl.heading, urgency: 'watch', w: LIST_W,
    body: listBody(wl, onPick, 'dashboard-watchlist', changed ? <p className={styles.line} data-testid="watchlist-changes">{wl.changes}</p> : null),
    detail: listDetail(wl, wl.heading)});
  if (!replaced) cards.push(provisionalCard(view, wl, onPick));
  if (!wl) return cards;
  // owner 12 Nov 2026: what worked and what did not on the last list, back on Home as tiles with a verdict chip
  const r = wl.results;
  cards.push(r ? {id: 'watchlist-results', title: r.title, urgency: 'watch', w: LIST_W,
    body: <div data-testid="watchlist-results-card">
      {/* T-3799 (owner 17 Nov 2026): results.note speaks of the NEXT list ("No result yet: this list is for Tue 17 Nov"),
          so it is not drawn with the last list's result, which it contradicted (served field: tomorrow_watchlist.results.note) */}
      <p className={styles.line} data-testid="watchlist-results-summary"><b>{r.summary}</b></p>
      {/* UI WP-2 (spec H6): the first picks, the rest under Show all N (no scroll inside the card) */}
      <PickGrid testId="results-grid">{splitPicks(r.picks)[0].map(p => <PickRow key={p.symbol} result={p} onOpen={onPick} />)}</PickGrid>
      {splitPicks(r.picks)[1].length ? <details data-testid="results-show-all"><summary>Show all {r.picks.length}</summary>
        <PickGrid testId="results-grid-rest">{splitPicks(r.picks)[1].map(p => <PickRow key={p.symbol} result={p} onOpen={onPick} />)}</PickGrid></details> : null}
    </div>,
    detail: <DetailPanel label={r.title} testId="watchlist-results-detail"><WatchlistResults results={r} previous={wl.previous} /></DetailPanel>}
    : {id: 'watchlist-results', title: 'How the last list did', urgency: 'watch', calm: true,
      body: <div data-testid="watchlist-results-card">
        <p className={styles.line} data-testid="watchlist-result-note">{wl.resultNote || 'No result yet for the last list.'}</p>
        {wl.previous ? <p className={styles.line}>{wl.previous}</p> : null}
      </div>});
  return cards;
}
