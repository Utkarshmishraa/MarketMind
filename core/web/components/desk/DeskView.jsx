'use client';
// T-3266 (owner 8 Nov 2026, Desk rebuild): the Desk. ONE read (DESK_VIEW_PATH): the ideas service builds the
// whole first view when its data changes and serves it from memory; the event stream's desk_view_changed re-reads it at
// once (lib/use-live-query: push first, a safety poll otherwise). Ranked act now / watch / info in the shared left menu;
// the selected row's numbers beside it. A part the server could not build says so with its reason, never an empty list.
// Owner 9 Nov 2026 ("refactor, not change"): a selected idea opens its case cards again (./case/IdeaCase.jsx, the idea's
// one prepared read), with the old Desk's keys, help sheet and tour (./case/DeskKeys.jsx).
// Owner 12 Nov 2026 (T-3402): nothing above the list's Act now band but the read's own state (no day lines, alert load,
// My strategy counts, links or open-trade line: the Desk shows ideas, not open trades), and every row's case says why it
// fired, the levels to watch and its chart (the row's served `case`, desk-view-model caseView).
// Owner 16 Nov 2026 (Ideas redesign by alert kind): a kind switcher above the list (Index options · Stock options · Stocks
// · Strategies and hedges · All, ./KindSwitcher.jsx) with side chips and the indices or stocks each kind covers; the
// selected row draws as cards in the main column's one grid (caseCards: the kind's trade facts first).
// Decision support only: nothing here orders, approves or records anything.
import {useEffect, useMemo, useRef, useState} from 'react';
import {safeHttpUrl} from '@/lib/safe-url';
import {caseRevealDelta} from '@/lib/case-reveal';
import PageLayout from '@/components/ui/PageLayout';
import ReadError from '@/components/ui/ReadError';
import {useNow} from '@/components/ui/use-now';
import {useLiveQuery} from '@/lib/use-live-query';
import {getJson} from '@/lib/get-json';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {lastGoodText} from '@/lib/read-failure';
import {ALERT_FOCUS_EVENT, focusFromSearch} from '@/components/alerts-global/alert-count';
import {useDrawer} from '@/components/ui/Drawer';
import {useShellSession} from '@/lib/shell-session';
import IdeaCase from './case/IdeaCase';
import {DeskHelp, DeskTour, TourChip, caseCardTitles, useDeskKeys, useDeskTour} from './case/DeskKeys';
import {eventIdOf} from './case/case-model';
import DeskRows, {PaperResultsLink, rowUnderlying} from './DeskRows';
import ReplaySlider from './ReplaySlider';
import TakeThis from './TakeThis';
import WaitingActions from './WaitingActions';
import StrategyIdeaCard from './StrategyIdeaCard';
import {isTrustedAppHostname} from '@/lib/backend-transport';
import CardGrid from '@/components/ui/CardGrid';
import FactRows from '@/components/ui/FactRows';
import Loading from '@/components/ui/Loading';
import KindSwitcher from './KindSwitcher';
import OpportunitiesSection from '@/components/opportunities/OpportunitiesBoard';
import {KIND_IDS, experimentalCard, silenceFor, kindCatalogue, pageSections, rowFacts, rowKind, rowLegs, thinLines, tradeTitle} from './kinds';
import {MoodBadge, WithMoods} from '@/components/mood/MoodLine';
import {ageText, caseView, whyTitleOf, decisionFacts, isMeasuredOnly, moodView, newsView, rowTitle, dayBanner, defaultRow, deskMode, deskRead, deskSections, focusRow, kpiLine, myStrategyCount,
  needsYouCount, onlyMine, partLines, positionsLine, replaySteps, rowsAt, scannerLine, toneOf} from './desk-view-model';
import {gettingReady} from './getting-ready';
import {baseTitle, setPageTitle} from '@/components/alerts-global/tab-title';
import styles from './DeskView.module.css';

/** The Desk view read (one cache entry; the data hub shares it between tabs and re-reads it on its change event).
 *  T-3293: `mode` another day (a Test a day run, a session's review) reads that day's prepared view instead; null = the
 *  page address is not read yet (nothing is read). */
export function useDeskViewRead(mode = {kind: 'live'}, on = true) {
  const r = deskRead(mode || {kind: 'live'});
  const url = `${ideasBaseUrl()}${r.path}`;
  const read = useLiveQuery({key: r.key, url, intervalMs: r.pollMs, enabled: Boolean(mode) && on});
  // Retry asks the service now (a kept failed answer is not re-served), then the query takes that answer
  const retry = async () => { await getJson(url).catch(() => null); return read.refetch(); };
  return {...read, retry};
}

/** T-2507 (restored 11 Nov 2026): when this viewer last looked at the Desk (this browser only): read once on arrival,
 *  written when the page is hidden or left; the sections say how many rows are new since then. */
export const LAST_LOOK_KEY = 'mia.desk.lastLook';
function useLastLook(live) {
  const [since, setSince] = useState(null);
  useEffect(() => {
    if (!live) return undefined;
    try { const v = Number(window.localStorage.getItem(LAST_LOOK_KEY)); setSince(v > 0 ? v : null); } catch { /* convenience only */ }
    const save = () => { try { window.localStorage.setItem(LAST_LOOK_KEY, String(Date.now())); } catch { /* convenience only */ } };
    const onHide = () => { if (document.visibilityState === 'hidden') save(); };
    document.addEventListener('visibilitychange', onHide);
    window.addEventListener('pagehide', save);
    return () => { save(); document.removeEventListener('visibilitychange', onHide); window.removeEventListener('pagehide', save); };
  }, [live]);
  return since;
}

/** T-1607 (restored): the tab title counts what needs you in Ideas (a new alert). */
function useTabCount(body, live) {
  const n = live ? needsYouCount(body) : 0;
  useEffect(() => { setPageTitle(n ? `(${n}) ${baseTitle()}` : null); }, [n]);
  useEffect(() => () => setPageTitle(null), []);
}

function useFocus(body, onSelect, live = true) {
  const [focus, setFocus] = useState(null);
  useEffect(() => {
    if (!live) return undefined;
    setFocus(focusFromSearch(window.location.search));
    const on = ev => setFocus(String(ev?.detail?.id || 'latest'));
    window.addEventListener(ALERT_FOCUS_EVENT, on);
    return () => window.removeEventListener(ALERT_FOCUS_EVENT, on);
  }, [live]);
  useEffect(() => {
    if (!focus || !body) return;
    const hit = focusRow(body, focus);
    if (hit) {
      onSelect(hit.key);
      document.querySelector(`[data-testid="desk-row"][data-key="${CSS.escape(hit.key)}"]`)?.scrollIntoView({block: 'nearest'});
    }
    setFocus(null);
  }, [focus, body, onSelect]);
}

/** Owner 12 Nov 2026 (T-3402): why the row fired (or what fires it) and its chart, as served. */
export function WhyBody({view}) {
  return <div className={styles.rowCase} data-testid="desk-row-case">
    <ul className={styles.whyList} data-testid="desk-case-fired">{view.why.map(w => <li key={w}>{w}</li>)}</ul>
    {view.chartHref && !view.levels.length ? <a className="ui-btn" href={view.chartHref} data-testid="desk-case-chart">Chart ›</a> : null}
  </div>;
}

/** The levels to watch, as served, with the chart link. */
export function LevelsBody({view}) {
  return <div className={styles.rowCase}>
    <FactRows rows={view.levels.map(l => ({key: l.key, label: l.name, value: l.sub ? `${l.value} · ${l.sub}` : l.value}))}
      label="Levels to watch" testId="desk-case-levels" />
    {view.chartHref ? <a className="ui-btn" href={view.chartHref} data-testid="desk-case-chart">Chart ›</a> : null}
  </div>;
}

/** T-3611 step 5: the alert's news context, drawn apart from the setup's own status: a warning, never an invalidation. */
export function NewsBox({news}) {
  if (!news) return null;
  return <div className={styles.rowCase} data-testid="desk-case-news" data-kind="news-warning" data-tone={news.tone}>
    <p className={styles.why} data-testid="desk-news-text">{news.text}</p>
    {news.links.length ? <ul className={styles.whyList} data-testid="desk-news-links">{news.links.map(l =>
      <li key={l.url}>{safeHttpUrl(l.url) ? <a href={safeHttpUrl(l.url)} target="_blank" rel="noopener noreferrer">{l.title}</a> : l.title}{l.official ? ' (official)' : ''}</li>)}</ul> : null}
    {news.later.map(w => <p key={w} className={styles.why} data-testid="desk-news-later">{w}</p>)}
    {news.note ? <p className={styles.dim}>{news.note}</p> : null}
  </div>;
}

/** Owner 16 Nov 2026: an experimental kind's lead (./kinds.js experimentalCard): its figures, then the risk line with the
 *  defined-risk alternative beside it (an option sell) or the over-hedge line (a hedge), then its own lines. */
export function ExperimentalLead({card}) {
  return <div data-testid="desk-exp" data-exp-kind={card.kind}>
    <FactRows rows={card.lead.map(f => ({key: f.name, label: f.name, value: f.value, tone: f.tone}))} label={card.title} testId="desk-exp-lead" />
    {card.warn ? <div className={styles.riskPair} data-testid="desk-exp-risk">
      <p className={styles.warn} role="note" data-tone={card.kind === 'sell' ? 'crit' : 'act'}>{card.warn}</p>
      {card.beside ? <p className={styles.why} data-testid="desk-exp-defined">Defined risk instead: {card.beside}</p> : null}
    </div> : null}
    {card.lines.length ? <ul className={styles.whyList} data-testid="desk-exp-lines">{card.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
  </div>;
}

/** T-3812 (owner 17 Nov 2026: "4 of 4 parts" vs "4 of 5 parts" said nothing): the selected row's market mood, each
 *  measure it was read from, its time and that it is information only; a name with no mood says why. */
export function MoodBody({mood, failed = false, symbol = ''}) {
  const v = moodView(mood);
  if (!v) {
    return <p className={styles.dim} data-testid="desk-mood-none">{failed ? <MoodBadge mood={null} unavailable />
      : `No market mood for ${symbol}: it is read for the indices and F&O stocks only.`}</p>;
  }
  return <div className={styles.rowCase} data-testid="desk-mood">
    <p className={styles.why} data-testid="desk-mood-head">{v.head}{v.when ? ` ${v.when}.` : ''}</p>
    <p className={styles.dim} data-testid="desk-mood-not-this">{[v.notThis, v.against, v.scope].filter(Boolean).join(' ')}</p>
    <FactRows rows={v.parts.map(p => ({key: p.key, label: p.label, value: p.sentence ? `${p.value}. ${p.sentence}` : p.value}))}
      label="Market mood measures" testId="desk-mood-parts" />
    <p className={styles.dim}>{[v.note, v.info].filter(Boolean).join(' ')}</p>
  </div>;
}

// the "Take this?" summary already draws these facts (./take-summary.js)
const TAKE_FACTS = new Set(['Entry', 'Stop', 'R:R']);
const TAKE_SAYS = new Set(['Entry', 'Stop', 'T1', 'risk', 'why']);
const URGENCY = Object.freeze({act: 'act', watch: 'watch', info: 'info'});

/** Owner 16 Nov 2026 (the UI review: ~80% of the main column was empty beside the list): the selected row as cards in
 *  the main column's grid, open by default: its kind's trade facts first (`take`: a live idea's "Take this?" summary
 *  above them; the facts it shows are not repeated), why it fired (or what fires it, or what could go wrong), the levels
 *  to watch, a Strategy idea's legs, the news at the alert and, for an approved idea, its bookkeeping buttons. */
export function caseCards(row, {take = null, actions = null, now = null, mood = null} = {}) {
  const view = caseView(row, {take: Boolean(take)});
  const urgency = URGENCY[row.band] || 'info';
  // owner 16 Nov 2026: an act-now card (and every Strategy idea) leads with the decision facts; details never repeat them
  // with a live idea's "Take this?" (entry, stop, T1, risk, why) right under it, the glance says only the rest
  const glance = decisionFacts(row, now).filter(f => !(take && TAKE_SAYS.has(f.key)));
  const shown = new Set(glance.map(f => f.key));
  // owner 16 Nov 2026: a hedge, an option sell and a holding review have their own card (kinds.js experimentalCard)
  const exp = experimentalCard(row);
  const facts = (exp ? exp.rest : rowFacts(row)).filter(f => !(take && TAKE_FACTS.has(f.name)) && !shown.has(f.name));
  // T-4070: a Strategy idea with its explaining card shows its legs inside that card, not twice
  const strategyCard = row.kind === 'strategy' && row.strategy ? row.strategy : null;
  const legs = shown.has('legs') || strategyCard ? [] : rowLegs(row);
  const news = newsView(row);
  // T-3812 (owner 17 Nov 2026: three small cards and a large empty area): an index level or a pick whose facts are only
  // its levels draws them once, in Levels to watch; T-4056: its trade card keeps its place and says so in one line
  const onlyLevels = (row.kind === 'level' || row.kind === 'pick') && view?.levels.length && view?.why.length;
  const cards = onlyLevels ? [{id: 'row-trade', title: tradeTitle(row), urgency, calm: true,
    body: <p className="ui-state" data-testid="desk-trade-levels">{CASE_EMPTY['row-trade']}</p>}] : [{id: 'row-trade', title: tradeTitle(row), urgency, body: <div className={styles.rowCase} data-testid="desk-trade" data-idea-kind={rowKind(row) || undefined}>
    {glance.length ? <FactRows rows={glance.map(f => ({key: f.key, label: f.label, value: f.value, tone: f.tone}))} label="The decision" testId="desk-decision" /> : null}
    {exp ? <ExperimentalLead card={exp} /> : null}
    {isMeasuredOnly(row) ? <p className={styles.dim} data-testid="desk-measured">{row.experimental ? 'Experimental: measured on paper, not takeable.' : 'Paper: this rule is being measured before it alerts.'}</p> : null}
    {take}
    {/* the one key-value row of the app (components/ui/FactRows) */}
    <FactRows rows={facts.map(f => ({key: f.name, label: f.name, value: f.value}))} label="Trade facts" testId="desk-facts" />
    {!take && row.why && !view?.why.length && !shown.has('why') ? <p className={styles.why} data-testid="desk-case-why">{row.why}</p> : null}
    {row.href ? <a className="ui-btn" href={row.href}>Open on Trades ›</a> : null}
  </div>}];
  // T-4056 (owner 17 Nov 2026: a filter choice made cards show and hide): every idea draws the same case cards in the same
  // order (CASE_IDS); one with nothing for this idea says so in one line. Legs (a Strategy idea) and Did you take it?
  // (a waiting idea) belong to those ideas alone and come after them, so they move none of the others
  cards.push(view?.why.length ? {id: 'row-why', title: view.whyTitle, urgency, body: <WhyBody view={view} />} : {...emptyCaseCard('row-why'), title: whyTitleOf(row)});
  cards.push(view?.levels.length ? {id: 'row-levels', title: 'Levels to watch', urgency: 'watch', body: <LevelsBody view={view} />} : emptyCaseCard('row-levels'));
  cards.push(news ? {id: 'row-news', title: 'News at the alert', urgency: 'watch', body: <NewsBox news={news} />} : emptyCaseCard('row-news'));
  cards.push(!mood?.symbol ? emptyCaseCard('row-mood') : {id: 'row-mood', title: 'Market mood', urgency: 'info',
    body: mood.loading ? <Loading label="Reading the market mood" lines={2} /> : <MoodBody mood={mood.mood} failed={mood.failed} symbol={mood.symbol} />});
  if (legs.length) cards.push({id: 'row-legs', title: 'Legs', urgency: 'info', count: legs.length,
    body: <ul className={styles.whyList} data-testid="desk-legs">{legs.map(l => <li key={l}>{l}</li>)}</ul>});
  if (strategyCard) cards.push({id: 'row-strategy', title: 'The idea in plain words', urgency: 'info', body: <StrategyIdeaCard strategy={strategyCard} alertId={row.alert_id} />});
  if (actions) cards.push({id: 'row-actions', title: 'Did you take it?', urgency: 'act', body: actions});
  return cards;
}

/** T-4056: the case cards every idea draws, in their order, with the one line each says when it has nothing. */
export const CASE_IDS = Object.freeze(['row-trade', 'row-why', 'row-levels', 'row-news', 'row-mood']);
const CASE_TITLES = Object.freeze({'row-trade': 'The trade', 'row-why': 'Why it fired', 'row-levels': 'Levels to watch',
  'row-news': 'News at the alert', 'row-mood': 'Market mood'});
export const CASE_EMPTY = Object.freeze({'row-trade': 'Its levels are the whole idea: see Levels to watch.',
  'row-why': 'No reason recorded for this idea.', 'row-levels': 'No levels recorded for this idea.',
  'row-news': 'No news recorded at the alert.', 'row-mood': 'No market mood for this idea: no index or F&O name.'});
const emptyCaseCard = (id, line = CASE_EMPTY[id]) => ({id, title: CASE_TITLES[id], urgency: 'info', calm: true,
  body: <p className="ui-state" data-testid="desk-case-none">{line}</p>});

/** T-4056: a kind, side or underlying with no idea keeps the case cards in their places, each saying so in one line. */
export const noIdeaCards = () => CASE_IDS.map(id => emptyCaseCard(id, NO_IDEA));
export const NO_IDEA = 'No idea under this choice right now.';

/** `take`: owner 12 Nov 2026, a live idea's "Take this?" summary (./TakeThis.jsx). `grid`: (cards) => the grid that
 *  draws them (a live idea's case grid adds its own cards, ./case/IdeaCase.jsx); else the row's cards alone. */
export function DeskCase({row, now, actions = null, take = null, grid = null, moodSymbols = null, read = true}) {
  // T-4056: a choice with no idea keeps the case cards in place, each saying so (the case column emptied and refilled);
  // before Ideas is read the list's one loading line holds the screen and the case draws nothing (T-2604)
  if (!row && !read) return null;
  if (!row) return <section className={styles.case} data-testid="desk-case-empty" aria-label={NO_IDEA}>
    <CardGrid cards={noIdeaCards()} hasList label="Ideas: selected idea" /></section>;
  // the list's own batched mood read (same symbols, same cached answer: no second request)
  const symbol = rowUnderlying(row);
  if (moodSymbols && symbol) {
    return <WithMoods symbols={moodSymbols}>{({map, failed, loading}) =>
      <DeskCaseBody row={row} now={now} actions={actions} take={take} grid={grid} mood={{symbol, mood: map[symbol] || null, failed, loading}} />}</WithMoods>;
  }
  return <DeskCaseBody row={row} now={now} actions={actions} take={take} grid={grid} />;
}

function DeskCaseBody({row, now, actions, take, grid, mood = null}) {
  const age = ageText(row.at, now);
  const cards = caseCards(row, {take, actions: row.kind === 'waiting' ? actions : null, now, mood});
  return <section className={styles.case} data-testid="desk-case" data-key={row.key} aria-label={rowTitle(row)}>
    <h2 className={styles.caseHead}>{rowTitle(row)} <span className="ui-chip" data-tone={toneOf(row.status) === 'warn' ? 'act' : toneOf(row.status)}>{row.status}</span>
      {age ? <span className={styles.dim}>{`${age} ago`}</span> : null}</h2>
    {grid ? grid(cards) : <CardGrid cards={cards} hasList label="Ideas: selected idea" />}
  </section>;
}

/** The tour's phase from the shell's session answer: 'live' (pre-open or in session: the tour waits), 'closed',
 *  'unknown' (not verified), or null (not read yet). */
export function tourPhase(session) {
  const mode = session && typeof session.mode === 'string' ? session.mode : null;
  if (!mode) return null;
  if (mode === 'UNKNOWN' || session.calendar_verified === false) return 'unknown';
  if (mode === 'HOLIDAY' || mode === 'CLOSED' || session.trading_day === false) return 'closed';
  return 'live';
}

const clickIn = sel => { const b = document.querySelector(sel); if (b) b.click(); return Boolean(b); };

function useDeskTools(sections, rows, selected, setSelected) {
  const drawer = useDrawer();
  const tour = useDeskTour(tourPhase(useShellSession()));
  const openHelp = () => drawer.open({id: 'desk-help', title: 'Ideas help', body: <DeskHelp onTour={tour.start} cardTitles={caseCardTitles()} />});
  useDeskKeys({sections, rows, selected, select: setSelected, openHelp,
    openChart: () => clickIn('[data-testid="case-chart"]'), copy: () => clickIn('[data-testid="idea-case-head"] [data-copy-state]')});
  return <span className={styles.tools}>
    <TourChip tour={tour} />
    {/* owner 10 Nov 2026 (too many ?): a "?" only explains a figure; this opens the Desk's keys, tour and glossary */}
    <button type="button" className="ui-btn" data-testid="desk-help-open" title="Ideas help: keys, tour and glossary" onClick={openHelp}>Keys and tour</button>
    <DeskTour tour={tour} />
  </span>;
}

/** T-3293: the banner of another day's Desk, with the way back to the live one. */
export function DayBanner({banner}) {
  if (!banner) return null;
  return <p className={styles.banner} role="status" data-testid="desk-day-banner" data-simulated={banner.simulated ? 'true' : undefined}>
    <span>{banner.text}</span><a className="ui-btn" href={banner.href} data-testid="desk-live-link">{banner.link} ›</a></p>;
}

const KIND_KEY = 'mm.desk.kind';   // owner 16 Nov 2026: this browser's kind / side / underlying choice

export function DeskScreen({body, error = '', updatedAt = null, onRetry = null, now = null, mode = {kind: 'live'}, closed = false, lastSession = null}) {
  const live = !mode || mode.kind === 'live';
  const [selected, setSelected] = useState(null);
  const [mine, setMine] = useState(false);   // T-3144 (restored): the My strategy filter, nothing hidden until asked
  const [replayAt, setReplayAt] = useState(null);   // T-3293: the replay slider's minute (null = the whole day)
  const [readOnly, setReadOnly] = useState(true);   // a write button only on the owner's own machine (as the case's)
  useEffect(() => { setReadOnly(!isTrustedAppHostname(window.location.hostname)); }, []);
  const steps = useMemo(() => (mode?.kind === 'replay' ? replaySteps(body) : []), [body, mode?.kind]);
  const all = useMemo(() => deskSections(rowsAt(body, replayAt)), [body, replayAt]);
  const mineCount = myStrategyCount(all);
  // owner 16 Nov 2026: the kind switcher (kind, then side and underlying inside it); this browser remembers the choice
  const [pick, setPick] = useState({kind: 'all', side: 'all', under: 'all'});
  useEffect(() => { try { const v = JSON.parse(window.localStorage.getItem(KIND_KEY) || '{}');
    if (KIND_IDS.includes(v.kind)) setPick({kind: v.kind, side: String(v.side || 'all'), under: String(v.under || 'all')}); } catch { /* defaults */ } }, []);
  const choose = (next) => { const v = {...pick, ...next}; setPick(v);
    try { window.localStorage.setItem(KIND_KEY, JSON.stringify(v)); } catch { /* the choice lasts this visit */ } };
  const catalogue = useMemo(() => kindCatalogue(body), [body]);
  const base = mine && mineCount ? onlyMine(all) : all;
  // T-4056 reopened: the same groups under every kind, side and underlying (desk-view-model pageSections)
  const sections = pageSections(base, pick, lastSession, live && closed);
  const since = useLastLook(live);
  useTabCount(body, live);
  useFocus(body, setSelected, live);
  const rows = sections.flatMap(s => s.rows);
  const row = rows.find(r => r.key === selected) || defaultRow(sections);   // the old Desk: the first idea opens by itself
  const tools = useDeskTools(sections, rows, row?.key ?? null, setSelected);
  // T-3637: a last-session row (off-market) is a record: no Take this?, no buttons
  const eventId = String(row?.key || '').startsWith('last:') ? null : eventIdOf(row);
  const rootRef = useRef(null);
  useEffect(() => {
    // T-2419: a row picked below the fold reveals its case; beside the list the case column is sticky and already in
    // view, so only the shell's page scroller moves, and only when the case head is out of view (one-column widths)
    const surface = rootRef.current?.closest('#shell-content');
    const head = rootRef.current?.querySelector('[data-testid="desk-case"]');
    if (selected && surface && head) surface.scrollTop += caseRevealDelta(surface.getBoundingClientRect(), head.getBoundingClientRect());
  }, [selected]);
  const lines = partLines(body), next = scannerLine(body, now), ready = gettingReady(body, now), positionsRead = positionsLine(body);
  const head = <div className={styles.head}>
    {live ? <PaperResultsLink /> : null}
    {error && body ? <p className={styles.warn} role="status" data-testid="desk-read-stale">{`Could not read Ideas just now; these rows are the last view read. ${lastGoodText(updatedAt)}`}</p> : null}
    {lines.map(l => <p key={l.key} className={styles.warn} role="alert" data-testid="desk-part-error">{l.text}</p>)}
    {!live && body?.day?.text ? <p className={styles.dim} data-testid="desk-day">{body.day.text}</p> : null}
    {positionsRead ? <p className={styles.dim} data-testid="desk-positions-read">{positionsRead}</p> : null}
    {ready ? <section className={styles.ready} aria-label={ready.title} data-testid="desk-getting-ready">
      <p className={styles.dim}><strong>{ready.title}</strong> · {ready.note}{ready.tail ? ` ${ready.tail}` : ''}</p>
      <ul className={styles.readyList}>{ready.rows.map(r => <li key={r.key} className={styles.dim}><b>{r.name}</b> · {r.side} · {r.distance} · needs {r.needs}</li>)}</ul>
    </section> : next ? <p className={styles.dim} data-testid="desk-scanner">{next}</p> : null}
    {/* owner 17 Nov 2026 ("why so many buttons"): My strategy only and Keys and tour end the kind row, not rows of their own */}
    <KindSwitcher sections={base} catalogue={catalogue} kind={pick.kind} side={pick.side} under={pick.under} onChoose={choose} thin={thinLines(body, pick.kind, pick.under)}
      tail={<>{mineCount || mine ? <button type="button" className="ui-btn" aria-pressed={mine} data-testid="my-strategy-filter" onClick={() => setMine(on => !on)}>
        {mine ? 'Show all ideas' : `My strategy only (${mineCount})`}</button> : null}{live ? tools : null}</>} />
    {mode?.kind === 'replay' ? <ReplaySlider steps={steps} at={replayAt} onAt={setReplayAt} /> : null}
    {live ? <OpportunitiesSection /> : null}
  </div>;
  const list = !body ? (error ? <div data-testid="desk-read-error"><ReadError what="Ideas" lastGood={lastGoodText(updatedAt)} onRetry={onRetry} /></div>
    : <p role="status" data-testid="desk-loading">Reading Ideas…</p>)
    : <DeskRows sections={sections} now={now} selected={row?.key ?? null} onSelect={setSelected} head={head} since={since} silence={live ? silenceFor(body.silence || null, pick.kind) : null} />;
  // round 2 (owner 8 Nov: more information, less text): one KPI line, numbers only, as served. Owner 10 Nov: no index
  // line (the header ticker has NIFTY and BANK NIFTY) and no positions or risk (Trades has them)
  const kpis = kpiLine(body);
  const moodSymbols = sections.flatMap(b => b.rows.map(rowUnderlying)).filter(Boolean);   // DeskRows reads the same list
  return <div ref={rootRef} className={styles.root} data-testid="desk-view" data-version={body?.version || ''} data-mode={mode?.kind || 'live'}>
    <DayBanner banner={dayBanner(body, mode)} />
    {kpis.length ? <div className={styles.top} data-testid="desk-top">
      <p className={styles.kpis} data-testid="desk-kpis">{kpis.map((k, i) => <span key={k.key} data-kpi={k.key} title={k.title || undefined}>{i ? ' · ' : ''}{k.text}</span>)}</p>
    </div> : null}
    <PageLayout label="Ideas" list={list}>
      <DeskCase row={row} now={now} moodSymbols={moodSymbols} read={Boolean(body)} actions={live && !String(row?.key || '').startsWith('last:') ? <WaitingActions row={row} readOnly={readOnly} onDone={onRetry} /> : null}
        take={eventId && live ? <TakeThis key={eventId} row={row} eventId={eventId} viewVersion={body?.version || ''} /> : null}
        grid={eventId && live ? cards => <IdeaCase key={eventId} eventId={eventId} viewVersion={body?.version || ''} now={now} lead={cards} band={row?.band || null} /> : null} />
    </PageLayout>
  </div>;
}

const LAST_SESSION = Object.freeze({kind: 'review', day: 'today'});

export default function DeskView() {
  const [mode, setMode] = useState(null);   // the page address is read after mount (no server/client mismatch)
  useEffect(() => { setMode(deskMode(window.location.search)); }, []);
  const read = useDeskViewRead(mode);
  const now = useNow();
  // T-3637: off-market the live page also reads the last session's review (the server names the session in hand)
  const closed = tourPhase(useShellSession()) === 'closed';
  const lastOn = mode?.kind === 'live' && closed;
  const last = useDeskViewRead(LAST_SESSION, lastOn);
  return <DeskScreen body={read.data} error={read.error} updatedAt={read.updatedAt} onRetry={read.retry} now={now} mode={mode || {kind: 'live'}}
    closed={closed} lastSession={lastOn ? last.data || null : null} />;
}
