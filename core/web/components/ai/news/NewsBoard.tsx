'use client';
// T-1223 / T-1403 P7 / T-2448 / T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done ...
// club them, show similar details in the same places"), T-2507 (design 8.2): News › India and News › World on the
// one-layout template.
//   KPI strip   one tile per card, then freshness (./news-screens newsKpis): your trades and holdings, today's ideas,
//               market-wide, newest, feed.
//   toolbar     one slim row over the cards (window, search, NSE-linked, the count, Refresh, Load more); no tall card. With
//               ?symbol= (the link other pages give) only that symbol's stories, with "Show all".
//   cards       one ROW PER SYMBOL (symbol, move today, why it touches you, story count, newest headline, time IST):
//               Your trades and holdings (act) · Today's ideas (watch) · Market-wide (stories naming no stock) ·
//               Other stocks. A row opens the drawer with every story in full.
//   drawer      a symbol: move, why, quick view, every story; a story: headline, source, when it was captured, the source's
//               own text or a plain note that only the headline was captured, its briefing (T-3109: ./StoryBriefing, checked
//               AI summary, earlier stories, price since the first report, what it touches), India context, every outlet's
//               report with its link (T-3099).
// Index prices live in the market strip and the AI library figures on the AI page, so neither is repeated here.
// Container only: useNews pages (GET /api/news), the reads of your positions / holdings / ideas other pages
// already make (one React Query key each), and one batched price read of your stocks in the news.
import {useEffect, useState, type ReactNode} from 'react';
import {keepPreviousData, useQueries, useQuery, useQueryClient} from '@tanstack/react-query';
import {markUpdating, PageLayout, useDrawer, type GridCard} from '@/components/ui';
import {getMarketNews} from '@/lib/api-client';
import {istDateTime, istDateTimeLong} from '@/lib/ist-format';
import {safeHttpUrl} from '@/lib/safe-url';
import EmptyState from '@/components/ui/EmptyState';
import ErrorState from '@/components/ui/ErrorState';
import AskAbout from '@/components/ask/AskAbout';
import {newsQuery} from '@/hooks/useNews';
import type {NewsPageBody} from '@/hooks/useNews';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useAiModel} from '@/hooks/useAiModel';
import type {OpsBoard} from '@/hooks/useOpsBoard';
import {useHoldings} from '@/hooks/useHoldings';
import {useMarketIndices} from '@/hooks/useMarketIndices';
import {QUERY_KEYS} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {plain, plainText} from '@/lib/plain-words';
import {ContractLink} from '@/components/chart/quick-view-context';
import {useAiStatus} from '../useAiStatus';
import {ACCEPTED_LAG, countLine, failureCounts, FIRST_OFFSETS, FIRST_PAGE_SIZE, mapFeed, pageLimit, rowTime, WINDOWS, type StoryView} from './model';
import {groupBySymbol, holdingsAbout, HOLDINGS_NEWS_LIMIT, leadStories, movePct, moveFacts, MOVE_UNAVAILABLE, moveWhyShort, namesOffsets, namesReadState, namesView, symbolsNeedingPrice, TIE_WORD, widelyReported, type HoldingsRead, type SymbolRow} from './priority';
import StoryBriefing from './StoryBriefing';
import {useNewsMine} from './useNewsMine';
import {newsCardPlan, newsKpis, ROWS_IN_CARD, worldCardPlan, worldKpis, type CardPlan} from './news-screens';
import {aboutNames, storiesOn} from '@/lib/story-match';
import {indexEntry} from '@/lib/indices.js';
import Brief, {briefTitle} from '@/components/changes/Brief';
import {useShellAccess} from '@/lib/use-shell-status';
import {ALL_INDICES as INDICES} from '@/components/chart/quick-contract';   // T-3660: every recorded index
import own from './News.module.css';
import {useAiHidden, withoutAiSummaries} from '@/lib/ai-visibility';
import {chipTitle, filterCount, filtersOn, markChips, MarkLegend, NewsFilters, NewsStateChip, NO_FILTERS, RowChips, StoryMarks, type FilterValues, type RowChip} from './NewsIntel';
import {newsState} from './intel';

const selectAi = (board: OpsBoard) => board.ai;
const placeOf = (story: StoryView) => (story.india ? 'India effect' : story.region === 'IN' ? 'India' : story.region);
const toneOf = (pct: number | null) => (pct === null ? 'info' : pct > 0 ? 'up' : pct < 0 ? 'down' : 'info');

/** A stock's move, coloured by direction with its sign (never colour alone), with the closed session it belongs to; "move
 *  n/a" only when unknown, with the reason on hover. */
export function Move({pct, session = '', reason = '', fromMinutes = false}: {pct: number | null; session?: string; reason?: string; fromMinutes?: boolean}) {
  const t = movePct(pct);
  return t ? <span className={`ui-tone ${own.move}`} data-tone={toneOf(pct)} data-testid="news-move" title={`${t} ${session ? `on ${session}, the last session` : 'today'}${fromMinutes ? ' · the close is the last recorded minute of the session' : ''}`}>{t}{session ? ` · ${session}` : ''}</span>
    : <span className={own.moveNa} data-testid="news-move" title={reason || MOVE_UNAVAILABLE}>move n/a · {moveWhyShort(reason)}</span>;
}

/** T-3099: the honest line when the feeds gave no text: what exists, and where the rest is. */
export const HEADLINE_ONLY_NOTE = 'Headline only · this feed sends no article text · open the original';

/** The full text of one story (the drawer). */
export function StoryFull({story, briefing = null}: {story: StoryView; briefing?: 'open' | 'on-demand' | null}) {
  return <section className={own.full} data-story-full={story.key}>
    <p className={own.fullHead}>{story.url ? <a href={story.url} target="_blank" rel="noopener noreferrer">{story.title}</a> : story.title}</p>
    <p className={own.meta}><span title={story.publishedTitle}>{story.published}</span> · {story.attribution} · {placeOf(story)}</p>
    {/* T-3611 step 8: published vs first seen, the official / reported mark, category, impact, tone, its event */}
    <StoryMarks times={story.times} marks={story.marks} />
    {story.symbols.length ? <p className={own.meta}>{story.symbols.map((sym) => <ContractLink key={sym} contract={{symbol: sym, exchange: 'NSE', kind: 'EQUITY'}} className="ui-chip"
      data-testid="news-symbol-chip" title={`${sym}: quick view (chart, price, levels)`}>{sym}</ContractLink>)}</p>
      : story.subjectNote ? <p className={own.note} data-testid="news-subject-note">{story.subjectNote}</p> : null}
    {story.summary ? <p className={own.text}><span className={own.label}>From the source:</span> {story.summary}</p>
      : <p className={own.note} data-testid="news-headline-only">{HEADLINE_ONLY_NOTE}</p>}
    {briefing ? <StoryBriefing id={story.id} open={briefing === 'open'} /> : null}
    {story.context.map((c) => <p key={c.key} className={own.text}><span className={own.label}>{c.label}</span> {c.text}</p>)}
    {story.reports.length > 1 ? <ul className={own.reports} data-testid="news-reports" aria-label="Every outlet's report of this story">
      {story.reports.map((r) => {
        const href = safeHttpUrl(r.url);   // T-3115: every outside link through the one rule (T-2498)
        return <li key={r.key} data-testid="news-report">
          <p className={own.text}>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title}</p>
          <p className={own.meta}><span>{r.publisher || 'Publisher unavailable'}</span> · <span>{r.published}</span></p>
          {r.summary && r.summary !== story.summary ? <p className={own.text}>{r.summary}</p> : null}
        </li>;
      })}
    </ul> : null}
    {story.reportCount > story.reports.length && story.reports.length ? <p className={own.note}>{story.reportCount - story.reports.length} more reports of this story are stored.</p> : null}
    <p className={own.meta}>{story.outlets}{story.url ? <> · <a href={story.url} target="_blank" rel="noopener noreferrer">Read the original</a></> : null}</p>
    {story.captured ? <p className={own.note} data-testid="news-captured">{story.firstReported ? `First reported ${story.firstReported}. ` : ''}{story.captured}</p> : null}
    <p className={own.note} data-testid="news-lag-note">{ACCEPTED_LAG}</p>
    {/* T-2458: ask about the story's first company (the one Ask panel, its facts and stored news) */}
    {story.symbols.length ? <p className={own.meta}><AskAbout symbol={story.symbols[0]} /></p> : null}
  </section>;
}

/** A symbol's drawer: its move, why it touches you, the quick view, every story about it. */
export function SymbolDetail({row}: {row: SymbolRow}) {
  const {lead, rest} = leadStories(row.stories);
  return <div className={own.detail} data-testid="news-symbol-detail" data-symbol={row.symbol}>
    <p className={own.facts}>
      {row.move.pct === null ? <span className={own.moveNa}>{row.move.reason || MOVE_UNAVAILABLE}</span> : <><Move pct={row.move.pct} session={row.move.session} fromMinutes={row.move.fromMinutes} />{row.move.session ? '' : ' today'}</>}
      <span>· {row.why}</span>
      <span>· {row.stories.length} {row.stories.length === 1 ? 'story' : 'stories'}</span>
      <ContractLink contract={{symbol: row.symbol, exchange: 'NSE', kind: 'EQUITY'}} className="ui-btn" title={`${row.symbol}: quick view (chart, price, levels)`}>Chart and price</ContractLink>
    </p>
    {row.note ? <p className={own.note} data-testid="news-no-story-detail">{row.note}</p> : null}
    {/* T-3109: the newest story's briefing at once; the others when they are opened (30 stories never ask for 30 briefings).
        T-3814: the few that matter first, the rest folded (87 stories under NIFTY were one long scroll) */}
    {lead.map((s, i) => <StoryFull key={s.key} story={s} briefing={i === 0 ? 'open' : 'on-demand'} />)}
    {rest.length ? <details data-testid="news-more-stories"><summary className="ui-chip">{rest.length} more {rest.length === 1 ? 'story' : 'stories'} on {row.symbol}, newest first</summary>
      {rest.map((s) => <StoryFull key={s.key} story={s} briefing="on-demand" />)}</details> : null}
    <AlsoMentioned row={row} />
  </div>;
}

/** Owner 16 Nov 2026: the list articles that only mention this stock, apart from its stories. */
export function AlsoMentioned({row}: {row: SymbolRow}) {
  const list = row.alsoIn || [];
  if (!list.length) return null;
  return <p className="ui-small" data-testid="news-also-mentioned">Also mentioned in: {list.map((s, i) => <span key={s.key}>{i ? '; ' : ''}
    {safeHttpUrl(s.url) ? <a href={safeHttpUrl(s.url) as string} target="_blank" rel="noopener noreferrer">{s.title}</a> : s.title}</span>)}</p>;
}

/** A symbol row's chips in order (kind first, then impact); RowChips draws two and names the rest in a tooltip. */
export function symbolChips(row: SymbolRow): RowChip[] {
  const top = row.stories[0];
  return [
    row.tie !== 'other' ? {key: 'tie', text: TIE_WORD[row.tie], tone: row.tie === 'position' || row.tie === 'holding' ? 'act' : 'dec', title: chipTitle(row.tie)} : null,
    ...markChips(top?.marks ?? null),
    row.india ? {key: 'india', text: 'India effect', tone: 'info', title: chipTitle('india')} : null,
  ].filter(Boolean) as RowChip[];
}

/** UI WP-2 (spec N3: seven rows each saying "No story in the last 3 days"): the stocks with no story are one muted
 *  line, "No news: A, B, C"; the rows are the stocks with stories. */
export function NoNewsLine({rows}: {rows: SymbolRow[]}) {
  const quiet = rows.filter((r) => !r.stories.length && !(r.alsoIn || []).length);
  return quiet.length ? <p className="ui-small" data-testid="news-no-news" title={quiet[0].note || undefined}>No news: {quiet.map((r) => r.symbol).join(', ')}</p> : null;
}

/** One row per symbol: symbol, move, at most two chips, count, time; the newest headline on one line. Click: the drawer. */
export function SymbolRows({rows, now}: {rows: SymbolRow[]; now: number}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="news-symbol-rows">
    {rows.map((row) => {
      const top = row.stories[0];
      return <li key={row.symbol}>
        <button type="button" className={own.row} data-testid="news-symbol-row" data-symbol={row.symbol} data-tie={row.tie}
          title={`${row.symbol}: ${row.why} · ${row.stories.length} ${row.stories.length === 1 ? 'story' : 'stories'}`}
          onClick={() => drawer.open({id: `news:symbol:${row.symbol}`, title: `${row.symbol} · ${TIE_WORD[row.tie]}`, body: <SymbolDetail row={row} />})}>
          <span className={own.line1}>
            <span className={own.sym}>{row.symbol}</span>
            <Move pct={row.move.pct} session={row.move.session} reason={row.move.reason} fromMinutes={row.move.fromMinutes} />
            <RowChips chips={symbolChips(row)} />
            <span className={own.count}>{row.stories.length > 1 ? `${row.stories.length} stories` : ''}</span>
            {top ? <time className={own.time} dateTime={row.newestAt || undefined} title={top.publishedTitle}>{rowTime(row.newestAt, now)}</time> : null}
          </span>
          <span className={own.line2} data-testid={top ? undefined : row.alsoIn?.length ? 'news-also-mentioned-line' : 'news-no-story'}>{top ? top.title
            : row.alsoIn?.length ? `Also mentioned in: ${row.alsoIn[0].title}${row.alsoIn.length > 1 ? ` (+${row.alsoIn.length - 1})` : ''}` : row.note}</span>
        </button>
      </li>;
    })}
  </ul>;
}

/** One row per story that names no stock: headline on one line, then time, outlet, at most two chips; the outlet's own
 *  text under it, labelled with the outlet (spec N6: it is the source's words, not an AI summary). Click: the drawer. */
export function StoryRows({stories, now}: {stories: StoryView[]; now: number}) {
  const drawer = useDrawer();
  return <ul className={own.rows} data-testid="news-story-rows">
    {stories.map((s) => <li key={s.key}>
      <button type="button" className={own.row} data-testid="news-story" data-region={s.region} title={s.title}
        onClick={() => drawer.open({id: `news:story:${s.key}`, title: s.outlet || 'Story', body: <StoryFull story={s} briefing="open" />})}>
        <span className={own.line2Strong}>{s.title}</span>
        <span className={own.line1}>
          <time className={own.timeLead} dateTime={s.publishedAt || undefined} title={s.publishedTitle}>{rowTime(s.publishedAt, now)}</time>
          <span className={own.src}>{s.outlet}</span>
          <RowChips chips={[...markChips(s.marks),
            ...(s.outletCount > 1 ? [{key: 'outlets', text: `${s.outletCount} outlets`, tone: widelyReported(s) ? 'act' : 'info', testid: 'news-outlets', title: `${chipTitle('outlets')} ${s.outlets}`}] : []),
            ...(s.india ? [{key: 'india', text: 'India effect', tone: 'info', title: chipTitle('india')}] : [])]} />
        </span>
        {!s.symbols.length && s.subjectNote ? <span className={own.note} data-testid="news-subject-note">{s.subjectNote}</span> : null}
        {s.summary ? <span className={own.lede} data-testid="news-lede"><span className={own.label}>From {s.outlet || 'the source'}:</span> {s.summary}</span> : null}
      </button>
    </li>)}
  </ul>;
}

/** T-3660 (owner 16 Nov 2026): the index filter, one link per recorded index (lib/indices.js, the one list): the
 *  stories on that index (/news?symbol=ROOT, matched also by its names). The picked one is marked current. */
export function IndexFilter({focus = ''}: {focus?: string}) {
  return <nav className={own.indexFilter} aria-label="Stories on one index" data-testid="news-index-filter">
    {(INDICES as ReadonlyArray<{symbol: string; label: string}>).map((i) => (
      <a key={i.symbol} className="ui-chip" href={`/news?symbol=${encodeURIComponent(i.symbol)}`} data-index={i.symbol}
        aria-current={focus === i.symbol ? 'page' : undefined}>{i.label}</a>))}
  </nav>;
}

/** The slim toolbar over the cards (owner: no tall "Find stories" card, no empty column under it). UI WP-2 (spec N5:
 *  three rows of chips and a long status line): ONE row of search, period, a "Filters (n)" button and the actions; the
 *  index chips, NSE-linked and the story filters (`filters`, ./NewsIntel NewsFilters) open under that button; the
 *  count's short form is on the row and the full status line is its tooltip. `world`: News › World has no index chips
 *  and no NSE-linked box (they are India's). */
export function NewsToolbar({windowHours, onWindow, search, onSearch, linkedOnly, onLinked, count, onRefresh, refreshing, refreshDisabled, onMore, moreLabel, moreDisabled, error, focus = '', allHref = '/news',
  filters = null, filterCount = 0, world = false}: {
  windowHours: number; onWindow: (h: number) => void; search: string; onSearch: (s: string) => void; linkedOnly: boolean; onLinked: (v: boolean) => void;
  count: string; onRefresh: () => void; refreshing: boolean; refreshDisabled: boolean; onMore: () => void; moreLabel: string; moreDisabled: boolean; error: string;
  focus?: string; allHref?: string; filters?: ReactNode; filterCount?: number; world?: boolean}) {
  const on = filterCount + (!world && linkedOnly ? 1 : 0);
  return <div className={own.toolbar} role="search" aria-label="Find stories" data-testid="news-toolbar">
    {focus ? <span className="ui-chip" data-testid="news-focus">Only {indexEntry(focus)?.label || focus} · <a href={allHref}>Show all</a></span> : null}
    <input className={own.search} type="search" value={search} onChange={(e) => onSearch(e.target.value)} placeholder="Search headlines" aria-label="Search headlines" />
    <select value={windowHours} onChange={(e) => onWindow(Number(e.target.value))} aria-label="Publication window">
      {WINDOWS.map((w) => <option key={w.hours} value={w.hours}>{w.label}</option>)}
    </select>
    <details className={own.filters} data-testid="news-filter-menu">
      <summary className="ui-chip" data-testid="news-filter-button">{on ? `Filters (${on})` : 'Filters'}</summary>
      <div className={own.filterBody}>
        {world ? null : <IndexFilter focus={focus} />}
        {world ? null : <label className={own.check}><input type="checkbox" aria-label="Only stories linked to Indian stocks" checked={linkedOnly} onChange={(e) => onLinked(e.target.checked)} /> NSE-linked only</label>}
        {filters}
      </div>
    </details>
    <MarkLegend />
    <span role="status" className={own.countLine} data-testid="news-count" title={count}>{count.split(' · ')[0]}</span>
    <span className={own.actions}>
      <button type="button" className="ui-btn" disabled={refreshDisabled} onClick={onRefresh}>{refreshing ? 'Refreshing…' : 'Refresh'}</button>
      <button type="button" className="ui-btn" disabled={moreDisabled} onClick={onMore}>{moreLabel || 'Load more stories'}</button>
    </span>
    {error ? <ErrorState title="Could not refresh news sources" action={<button type="button" className="ui-btn" onClick={onRefresh}>Retry</button>} /> : null}
  </div>;
}

export interface NewsReadFailure {
  id: string;
  what: string;
  at?: number;
  hasData: boolean;
  retry: () => unknown;
}

export function NewsReadError({failure}: {failure: NewsReadFailure}) {
  const lastGood = failure.hasData && failure.at ? istDateTimeLong(failure.at) : '';
  return <ErrorState title={`Could not read ${failure.what}`}
    message={lastGood ? `Last good data: ${lastGood} IST.` : 'No successful read is available yet.'}
    action={<button type="button" className="ui-btn" onClick={() => failure.retry()}>Retry</button>} />;
}

type HoldingsAnswer = {ok?: boolean; loggedIn?: boolean; source?: string; syncedAt?: string} | undefined;

/** T-3637 (owner 15 Nov 2026): holdings served from the last good copy (Kite logged out, or the server's snapshot) say so
 *  with their time; a fresh read needs the Kite login. Null for a fresh read or no holdings answer. */
export function holdingsAgeNote(data: HoldingsAnswer): string | null {
  if (!data?.ok || (data.loggedIn !== false && data.source !== 'snapshot')) return null;
  const at = data.syncedAt ? istDateTimeLong(data.syncedAt) : '';
  return `Your holdings ${at ? `as of ${at} IST` : 'from the last good read'}${data.loggedIn === false ? ' · Kite login needed for a fresh read' : ''}`;
}

export function toCard(plan: CardPlan, now: number, failures: NewsReadFailure[] = [], note: string | null = null, updating = false): GridCard {
  const shown = plainNewsCard(plan, now);
  // T-4056: while a new choice's answer is read, every card keeps the last answer, marked so (the one Updating mark)
  const plain = markUpdating(shown, updating);
  const card = note ? {...plain, body: <><p className="ui-small" data-testid="news-holdings-age">{note}</p>{plain.body}</>} : plain;
  if (!failures.length) return card;
  return {...card, state: undefined, reason: undefined, urgency: 'act',
    body: <>{failures.map(failure => <NewsReadError key={failure.id} failure={failure} />)}{card.body}</>};
}

/** A card plan (./news-screens newsCardPlan) as a grid card: the first rows in the body, the rest under "more". */
function plainNewsCard(plan: CardPlan, now: number): GridCard {
  // T-4050: a list card scrolls inside its body (layout.json grid.bodyMaxVh, elastic down to bodyMinVh) so no list card
  // stretches its column past the others; a card with nothing for this choice keeps its place, calm (no urgency word)
  const head = {id: plan.id, title: plan.title, urgency: plan.urgency, count: plan.count, calm: !plan.count,
    scroll: Boolean(plan.rows?.length || plan.stories?.length)};
  if (plan.state === 'na') return {...head, state: 'na', reason: plan.line};
  const extra = plan.footer ? <span data-testid="news-unread">{plan.footer}</span> : undefined;
  if (plan.rows?.length) {
    // UI WP-2 (spec N3): the stocks with stories are rows; the quiet ones are one "No news: ..." line under them
    const told = plan.rows.filter((r) => r.stories.length);
    return {...head, footer: extra, body: <>{told.length ? <SymbolRows rows={told.slice(0, ROWS_IN_CARD)} now={now} /> : null}<NoNewsLine rows={plan.rows} /></>,
      full: told.length > ROWS_IN_CARD ? <SymbolRows rows={told.slice(ROWS_IN_CARD)} now={now} /> : undefined};
  }
  if (plan.stories?.length) {
    return {...head, body: <StoryRows stories={plan.stories.slice(0, ROWS_IN_CARD)} now={now} />,
      full: plan.stories.length > ROWS_IN_CARD ? <StoryRows stories={plan.stories.slice(ROWS_IN_CARD)} now={now} /> : undefined};
  }
  return {...head, footer: extra, body: <div data-testid="news-line"><EmptyState
    state={plan.line?.startsWith('Reading ') ? 'waiting' : plan.line?.includes('could not be read') ? 'unavailable' : 'none'}
    title={plan.line || 'No stories have been recorded yet.'}
    reason={/^AI is off/.test(plan.line || '') ? undefined : plan.id === 'mine' ? 'Matching stories appear when the feed names one of your stocks.' : 'Stories appear as news sources publish and the feed records them.'} today={!/^(market|world)-/.test(plan.id)} /></div>};   // T-4288: no 'Market opens at 09:15' under a kind card that covers a window of days
}

/** T-4056: a news read that keeps the last answer on screen (marked Updating by the board) while a new window, filter or
 *  search is read, so no card empties or moves on a choice. */
export function keptNewsQuery(params: Parameters<typeof newsQuery>[0]) {
  return {...newsQuery(params), placeholderData: keepPreviousData};
}

/** T-4050 (owner 17 Nov 2026: 'few cards just appeared after long time'): the board's first answer. Today's ideas and the
 *  rows of your stocks come from reads that answer after the feed (positions, holdings, ideas, then the stories on your
 *  stocks), so those cards popped in and pushed the others across columns; the board stays one loading card until every
 *  read it draws from has answered (or failed), then draws every card at once. World draws from the feed only. */
export function firstAnswerStatus({feedPending, feedError, world = false, minePending = false, heldPending = false}: {feedPending: boolean;
  feedError: boolean; world?: boolean; minePending?: boolean; heldPending?: boolean}): 'loading' | 'error' | 'ok' {
  if (feedError) return 'error';
  return feedPending || (!world && (minePending || heldPending)) ? 'loading' : 'ok';
}

export default function NewsBoard({tab = 'india', symbol = ''}: {tab?: 'india' | 'world'; symbol?: string}) {
  const focus = symbol.trim().toUpperCase();
  const focusName: string = (focus && indexEntry(focus)?.label) || focus;   // an index reads by its name, never its code
  const client = useQueryClient();
  const [now, setNow] = useState(() => Date.now());
  const [windowHours, setWindowHours] = useState<number>(72);
  const [offsets, setOffsets] = useState<number[]>([...FIRST_OFFSETS]);
  // T-3099: every story by default; this box used to start ticked on India, which hid every story naming no stock (the
  // Market-wide card held only index stories) and cut 48 stories to 27
  const [linkedOnly, setLinkedOnly] = useState(false);
  const [search, setSearch] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState('');
  const [filters, setFilters] = useState<FilterValues>(NO_FILTERS);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);

  // T-3099: the server filters by tab, link and symbol, so each page is a page of what this screen shows
  const region = tab === 'india' ? 'IN' as const : 'WORLD' as const;
  const about = focus ? aboutNames(focus).join(',') : '';
  const marked = {category: filters.category, severity: filters.severity, officialOnly: filters.officialOnly,
    source: filters.source.trim(), sector: filters.sector.trim()};
  // T-4056: a new window, filter or search keeps the last answer on screen (marked Updating) until the new one is in
  const pages = useQueries({queries: offsets.map((offset) => keptNewsQuery({windowHours, offset, limit: pageLimit(offset), region, linkedOnly, about, ...marked}))});
  const shellPhase = layoutPhase(useShellSession());
  const closed = shellPhase === 'closed';
  const ai = useOpsBoard(selectAi);
  const bodies = pages.map((p) => p.data as NewsPageBody | undefined);
  // T-1082: with the owner's demo switch on, no story carries its AI summary (nor its chip), and the feed tile says nothing about AI
  const aiHidden = useAiHidden();
  const fed = mapFeed(bodies, {region: tab === 'india' ? 'IN' : 'WORLD', linkedOnly, search}, now);
  const mapped = aiHidden ? withoutAiSummaries(fed) as typeof fed : fed;
  // T-2507: /news?symbol=X (the one story matcher, lib/story-match), an index also by its name ("NIFTY 50")
  const feed = focus ? {...mapped, stories: storiesOn(mapped.stories, focus) as StoryView[]} : mapped;
  if (focus) feed.matching = feed.stories.length;
  // T-1296: a slow AI status read is 'AI busy' with the age of the last good read, never 'AI is off'
  // T-3953: the AI page's own model check (one React Query key) decides when the activity report is not OK
  const aiState = useAiStatus(ai.data, useAiModel().data ?? null);
  const aiOff = !aiHidden && aiState.kind === 'off';
  const aiBusy = !aiHidden && aiState.kind === 'busy' ? aiState.text : '';
  const first = pages[0];
  const loadingMore = pages.some((p) => p.isFetching);

  const refresh = async () => {
    setRefreshing(true); setRefreshError('');
    try {
      await getMarketNews({windowHours, offset: 0, limit: FIRST_PAGE_SIZE, region, linkedOnly, about, ...marked, refresh: true});   // asks the server to re-read its feeds
      await client.invalidateQueries({queryKey: QUERY_KEYS.news({}).slice(0, 1)});
    } catch (error) {
      setRefreshError(error instanceof Error ? error.message : 'Refresh failed');
    } finally {
      setRefreshing(false);
    }
  };

  // your own symbols, from reads other pages already make (one React Query key each)
  const {positionsRead, holdingsRead, ideasRead, holdingRows, mine} = useNewsMine();
  const reads =[['positions', positionsRead.isError, positionsRead.isPending], ['holdings (Kite)', holdingsRead.isError || holdingsRead.data?.ok === false, holdingsRead.isPending], ['ideas', ideasRead.isError, ideasRead.isPending]] as const;
  const unread = reads.filter(([, bad]) => bad).map(([name]) => name);
  const mineState = reads.every(([, bad, pending]) => bad || pending) && reads.some(([, , pending]) => pending) ? 'loading' as const
    : unread.length === reads.length ? 'none' as const : 'ok' as const;
  // Owner, 7 Nov 2026: one read of every symbol you hold or trade, whatever pages of the feed are loaded; its key does not
  // depend on the read order or the render. A viewer who is not the owner has no such symbols (T-1981: those reads are
  // refused), so nothing is asked. T-3945: a search or ?symbol= narrows these stories the same way as the feed (the card
  // used to vanish); T-3952: the read covers the page's chosen window, your ideas' stocks too, and every page of it
  // (./priority namesOffsets: the first page says how many stories the window holds for your names).
  const heldAbout = holdingsAbout(mine);
  const heldQuery = (offset: number) => ({...keptNewsQuery({windowHours, offset, limit: HOLDINGS_NEWS_LIMIT, region: 'ALL', about: heldAbout}), enabled: Boolean(heldAbout)});
  const heldRead = useQuery(heldQuery(0));
  const heldBody = heldRead.data as NewsPageBody | undefined;
  const heldMore = useQueries({queries: namesOffsets(heldBody?.total).slice(1).map(heldQuery)});
  const heldBodies = [heldBody, ...heldMore.map((q) => q.data as NewsPageBody | undefined)];
  const heldFed = mapFeed(heldBodies, {search}, now);
  const heldOwn = (aiHidden ? withoutAiSummaries(heldFed) as typeof heldFed : heldFed).stories;
  const heldStories = [...(focus ? storiesOn(heldOwn, focus) as StoryView[] : heldOwn), ...feed.stories];
  const held: HoldingsRead = namesReadState(heldBody, heldRead.isError, heldMore);
  // the move: Kite's holdings, the batched price read and the shell's index read (no read of its own), labelled off-market
  const indexRead = useMarketIndices(0, true);
  const offMarket = shellPhase !== 'session';
  const heldMoves = moveFacts({holdingRows, offMarket}).moves;   // off-market none: every holding's move is read (T-3814)
  const needView = groupBySymbol(feed.stories, mine);
  const need = symbolsNeedingPrice(heldAbout ? namesView(needView, heldStories, mine, held) : needView, heldMoves);
  const priceRead = useHoldings(need, need.length > 0, false);   // one batched read of your stocks, never one per story
  const moved = {...mine, ...moveFacts({holdingRows, prices: priceRead.data, asked: need, priceFailed: priceRead.isError, indices: indexRead.data, offMarket})};
  const grouped = groupBySymbol(feed.stories, moved);
  const view = heldAbout ? namesView(grouped, heldStories, moved, held) : grouped;

  // T-3952: when the window holds more stories on your names than the names read takes, the two tiles say so
  const namesCut = held === 'cut' && heldBody
    ? {read: heldBodies.reduce((n, b) => n + (b?.items?.length || 0), 0), total: Number(heldBody.total) || 0} : undefined;
  const kpiInput = {stories: feed.stories, view, mineState, aiOff, aiBusy, failed: first.isError, now, closed, namesCut};
  const kpis = newsKpis(bodies, kpiInput);
  const feedKpi = kpis.find((k) => k.id === 'feed');
  if (feedKpi) {
    (feedKpi as {detail?: ReactNode}).detail = <div data-testid="news-feed-state" data-ai={aiState.kind}>
      <p className={own.text}>{feed.status}</p>
      <p className={own.text} data-testid="news-lag-note">{ACCEPTED_LAG}</p>
      {feedKpi.outlets !== null && feedKpi.outlets !== undefined ? <p className={own.text}>{feedKpi.outlets} outlets answered the last read.</p> : null}
      {aiOff ? <p className={own.text}>AI off · stored headlines only, no new summaries · start it on System</p> : null}
      {aiBusy ? <p className={own.text}>{aiBusy}: AI busy · status read slow · stories still arrive</p> : null}
      {feed.errors.length ? <><p className={own.text}>{feed.errors.length} source{feed.errors.length === 1 ? '' : 's'} failed in the last read ({failureCounts(feed.errors)}):</p>
        <ul data-testid="news-failed-sources">{feed.errors.map((e, i) => <li key={`${e.source}-${i}`} data-failed-source={e.source}><strong>{e.source}</strong>: <span title={plain(e.error).title}>{plainText(e.why || e.error)}</span>{e.at ? <> · <span>{istDateTime(e.at)} IST</span></> : null}
          {e.since ? <> · last good answer {istDateTime(e.since)} IST</> : null}{e.missing ? <><br /><span className="ui-small">{e.missing}</span></> : null}</li>)}</ul></> : <p className={own.text}>No source failed.</p>}
      {feed.officialSources.length ? <><p className={own.text}>Official sources (exchange, regulators, central banks, statistics) and the news index:</p>
        <ul data-testid="news-official-sources">{feed.officialSources.map((s) => <li key={s.id} data-source-state={s.state}><strong>{s.name}</strong>: {s.line}{s.lastItemAt ? <> · newest item {istDateTime(s.lastItemAt)} IST</> : null}{s.lastOkAt ? <> · last answer {istDateTime(s.lastOkAt)} IST</> : null}{s.noGoodRead ? <> · no read with items on record</> : s.lastItemsAt && s.lastItemsAt !== s.lastOkAt ? <> · last good read {istDateTime(s.lastItemsAt)} IST</> : null}{s.about ? <><br /><span data-source-about>{s.about}</span></> : null}{s.errors.length > 1 ? <> · {s.errors.length} recent failures (newest: {plainText(s.errors[0])})</> : null}</li>)}</ul></> : null}
    </div>;
  }

  // UI WP-2 (spec N2): News › World is the world feed by where it matters (India effect, US, rest of the world), with
  // its own figures; your trades, today's ideas and India's index chips are India's (./news-screens worldCardPlan)
  const world = tab === 'world';
  const access = useShellAccess();   // the brief is the owner's read (as on Home)
  const updating = pages.some((p) => p.isPlaceholderData) || heldRead.isPlaceholderData || heldMore.some((q) => q.isPlaceholderData);
  const planInput = {status: firstAnswerStatus({feedPending: first.isPending, feedError: first.isError, world,
      minePending: reads.some(([, , pending]) => pending), heldPending: Boolean(heldAbout) && heldRead.isPending}),
    error: first.error instanceof Error ? first.error.message : '', loaded: feed.loaded, matching: feed.matching,
    refreshing: feed.refreshing, noSources: feed.noSources, mineState, unread,
    partial: feed.hasMore ? {loaded: feed.loaded, total: feed.total} : undefined,
    narrowed: filtersOn(filters) || Boolean(search.trim()) || Boolean(focus) || linkedOnly};
  const plans = world ? worldCardPlan(feed.stories, planInput) : newsCardPlan(view, planInput);
  const busy = refreshing || feed.refreshing;
  const setFilter = (v: FilterValues) => { setFilters(v); setOffsets([...FIRST_OFFSETS]); };
  const toolbar = <NewsToolbar windowHours={windowHours} onWindow={(h) => { setWindowHours(h); setOffsets([...FIRST_OFFSETS]); }} search={search} onSearch={setSearch}
    linkedOnly={linkedOnly} onLinked={(v) => { setLinkedOnly(v); setOffsets([...FIRST_OFFSETS]); }} count={first.isSuccess ? countLine(feed) : 'Reading the news feed…'}
    onRefresh={refresh} refreshing={busy} refreshDisabled={first.isPending || busy}
    onMore={() => setOffsets((list) => (list.includes(feed.nextOffset) ? list : [...list, feed.nextOffset]))}
    moreLabel={loadingMore ? 'Loading…' : feed.hasMore ? 'Load more' : 'All loaded'} moreDisabled={loadingMore || !feed.hasMore} error={refreshError}
    focus={focus} allHref={world ? '/news?tab=world' : '/news'} world={world} filterCount={filterCount(filters)}
    filters={<NewsFilters value={filters} onChange={setFilter} />} />;
  const failedRead = (id: string, what: string, read: {data?: unknown; dataUpdatedAt: number; refetch: () => unknown}, hasData = Boolean(read.data)): NewsReadFailure =>
    ({id, what, at: read.dataUpdatedAt, hasData, retry: () => read.refetch()});
  const feedFailures = pages.flatMap((read, index) => read.isError ? [failedRead(`feed:${index}`, 'news stories', read)] : []);
  const holdingsNote = holdingsAgeNote(holdingsRead.data as HoldingsAnswer);
  const personalFailures = [
    ...(positionsRead.isError ? [failedRead('positions', 'your positions', positionsRead)] : []),
    ...(holdingsRead.isError || holdingsRead.data?.ok === false ? [failedRead('holdings', 'your holdings', holdingsRead, Boolean(holdingsRead.data?.ok))] : []),
    ...(ideasRead.isError ? [failedRead('ideas', 'your saved ideas', ideasRead)] : []),
  ];
  const failuresFor = (plan: CardPlan) => [
    ...feedFailures,
    ...personalFailures.filter(failure => plan.id === 'other'
      || (plan.id === 'mine' && ['positions', 'holdings'].includes(failure.id))
      || (plan.id === 'watch' && failure.id === 'ideas')),
    ...(priceRead.isError && plan.rows?.some(row => need.includes(row.symbol)) ? [failedRead('prices', 'stock prices', priceRead)] : []),
    ...(heldRead.isError && plan.id === 'mine' ? [failedRead('held-news', 'the stories on your stocks', heldRead)] : []),
  ];
  // T-3611 step 8: the one news state (no news found / available, source unavailable, stale, labels pending)
  const firstBody = bodies[0] as (NewsPageBody & {freshness?: {status?: string; source?: string; reason?: string; asOf?: string}}) | undefined;
  const state = newsState({error: first.isError ? (first.error instanceof Error ? first.error.message : 'read failed') : '',
    total: Number(firstBody?.total || 0), matching: feed.matching, items: bodies.flatMap((b) => (b?.items || []) as Array<{marks?: unknown}>),
    freshness: firstBody?.freshness || null, filtersOn: filtersOn(filters) || Boolean(search.trim()) || Boolean(focus), focus: focusName || undefined});
  const top = <>{toolbar}{first.isPending ? null : <NewsStateChip state={state} />}</>;
  const label = tab === 'india' ? 'News · India' : 'News · World';
  // T-3750: the same brief of the hour Home shows, on India's whole page, joining once the page's own cards are in
  const briefKind = closed ? 'aftermarket' : 'premarket';
  const brief: GridCard[] = world || focus || access === 'tester' || planInput.status !== 'ok' ? []
    : [{id: 'brief', title: briefTitle(briefKind), urgency: 'info', body: <Brief kind={briefKind} />}];
  return (
    <main className={own.screen} data-page="news" data-tab={tab}>
      <h1 className="ui-sr">{label}</h1>
      <PageLayout label={label} kpis={world ? worldKpis(kpis, bodies, kpiInput) : kpis} top={top} cards={[...brief, ...plans.map((p) => toCard(p, now, failuresFor(p), ['other', 'mine'].includes(p.id) ? holdingsNote : null, updating))]} />
    </main>
  );
}
