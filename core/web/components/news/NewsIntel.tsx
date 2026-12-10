'use client';
// T-3611 step 8 (owner 14 Nov 2026): the News page's market-intelligence parts, on the page's own cards (no new board):
//   NewsFilters     category, impact, official only, source, sector (the server filters before it cuts the page), and
//                   the page's one news state line (no news found / available, source unavailable, stale, pending)
//   MarkChips       a row's official mark, high impact, labels pending, corrected / denied
//   StoryMarks      the drawer's published vs first-seen line, the marks, and its event (articles grouped, corrections apart)
//   InstrumentNews  the quick view's side card: that instrument's news, events, exposure links, graded event studies
// Reads: GET /api/broker/news (hooks/useNews), /api/broker/news/events/{id}, /api/broker/news/exposure/{symbol},
// /api/ideas/backtest/event-studies. Plain words from ./intel. Information only: nothing here is a signal.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getEventStudies, getNewsEvent, getNewsExposure} from '@/lib/api-client';
import {newsQuery, type NewsPageBody} from '@/hooks/useNews';
import {CATEGORY_CHOICES, CATEGORY_WORD, eventView, exposureLines, markView, SEVERITY_CHOICES, SEVERITY_WORD, STUDY_LABEL,
  studyGroups, studyLines, timesLine, type EventBody, type MarkView, type NewsStateId} from './intel';
import own from './News.module.css';
import KeyValueRows from '@/components/ui/KeyValueRows';

export interface FilterValues {category: string; severity: string; officialOnly: boolean; source: string; sector: string}
export const NO_FILTERS: FilterValues = {category: '', severity: '', officialOnly: false, source: '', sector: ''};
export const filtersOn = (f: FilterValues) => Boolean(f.category || f.severity || f.officialOnly || f.source.trim() || f.sector.trim());

export function NewsFilters({value, onChange, state}: {value: FilterValues; onChange: (v: FilterValues) => void;
  state?: {id: NewsStateId; text: string} | null}) {
  const set = (patch: Partial<FilterValues>) => onChange({...value, ...patch});
  return <div className={own.toolbar} role="group" aria-label="Filter stories" data-testid="news-filters">
    <select value={value.category} onChange={(e) => set({category: e.target.value})} aria-label="Category">
      {CATEGORY_CHOICES.map((c) => <option key={c || 'any'} value={c}>{c ? CATEGORY_WORD[c] : 'Any category'}</option>)}
    </select>
    <select value={value.severity} onChange={(e) => set({severity: e.target.value})} aria-label="Impact">
      {SEVERITY_CHOICES.map((c) => <option key={c || 'any'} value={c}>{c ? SEVERITY_WORD[c] : 'Any impact'}</option>)}
    </select>
    <label className={own.check}><input type="checkbox" aria-label="Official sources only" checked={value.officialOnly}
      onChange={(e) => set({officialOnly: e.target.checked})} /> Official only</label>
    <input className={own.search} type="search" value={value.source} onChange={(e) => set({source: e.target.value})}
      placeholder="Source" aria-label="Source" />
    <input className={own.search} type="search" value={value.sector} onChange={(e) => set({sector: e.target.value})}
      placeholder="Sector" aria-label="Sector" />
    {filtersOn(value) ? <button type="button" className="ui-btn" onClick={() => onChange(NO_FILTERS)}>Clear filters</button> : null}
    {state ? <NewsStateChip state={state} /> : null}
  </div>;
}

/** The news state chip (no news found, source unavailable, stale, labels pending); nothing when all is well. UI WP-2:
 *  drawn on the toolbar row itself, so it shows while the filters are folded. */
export function NewsStateChip({state}: {state: {id: NewsStateId; text: string}}) {
  return state.id !== 'ok' ? <span role="status" className="ui-chip" data-testid="news-state" data-state={state.id}
    data-tone={state.id === 'source-unavailable' || state.id === 'stale' ? 'act' : 'info'}>{state.text}</span> : null;
}

/** How many story filters are set (the "Filters (n)" button's count). */
export const filterCount = (f: FilterValues) => [f.category, f.severity, f.officialOnly, f.source.trim(), f.sector.trim()].filter(Boolean).length;

export interface RowChip {key: string; text: string; tone: string; testid?: string; title?: string}

/** T-3814 (owner 17 Nov 2026: chips nobody explains): what each chip on a News row means, in plain words: the chip's
 *  hover and the one legend (MarkLegend). */
export const CHIP_MEANING = Object.freeze({
  position: ['Position', 'You have an open position in this stock (Kite).'],
  holding: ['Holding', 'You hold this stock (Kite holdings).'],
  idea: ['Idea', 'This stock is in a live MarketMind idea today.'],
  list: ['In a list', 'The story names several stocks, not this one in its headline. Not about it.'],
  high: ['High impact', 'This kind of event often moves prices. A fixed rule on the event type, not AI.'],
  corrected: ['Corrected', 'A later report or filing corrected the story. Not a fix of our reading.'],
  official: ['Official', 'From an exchange, regulator or government source, not a media report.'],
  pending: ['Labels pending', 'Impact and category are not rated yet.'],
  india: ['India effect', 'The story names a way it can reach Indian markets: oil, rates and the rupee, flows or metals.'],
  outlets: ['Outlets', 'How many outlets carried the story; three or more is what the market is talking about.'],
  more: ['+n more', 'More marks on this row: hover it to read them.'],
} as const);
export type ChipKey = keyof typeof CHIP_MEANING;
/** "Holding: You hold this stock (Kite holdings)." */
export const chipTitle = (key: ChipKey) => `${CHIP_MEANING[key][0]}: ${CHIP_MEANING[key][1]}`;

/** The one legend of the row chips, folded on the toolbar row. T-3968: term / meaning pairs in the shared label-value
 *  rows (each term beside its own meaning; the flex-wrap row put a term at the end of the previous meaning). */
export function MarkLegend() {
  return <details className={own.filters} data-testid="news-mark-legend">
    <summary className="ui-chip">What the marks mean</summary>
    <KeyValueRows label="What the marks mean" rows={Object.entries(CHIP_MEANING).map(([key, [word, text]]) => ({key, label: word, value: text}))} />
  </details>;
}

/** A story's mark chips in the order they matter on a row: high impact, corrected / denied, official, labels pending.
 *  Nothing for an old stored headline. Each says what it means on hover (T-3814). */
export function markChips(marks: MarkView | null): RowChip[] {
  if (!marks) return [];
  return [
    marks.high ? {key: 'high', text: 'High impact', tone: 'act', testid: 'news-mark-high', title: chipTitle('high')} : null,
    marks.corrections ? {key: 'corrected', text: marks.eventStatus || 'Corrected', tone: 'dec', testid: 'news-mark-corrected', title: chipTitle('corrected')} : null,
    marks.official ? {key: 'official', text: 'Official', tone: 'info', testid: 'news-mark-official', title: chipTitle('official')} : null,
    marks.pending ? {key: 'pending', text: 'Labels pending', tone: 'info', testid: 'news-mark-pending', title: chipTitle('pending')} : null,
  ].filter(Boolean) as RowChip[];
}

/** UI WP-2 (spec N7: up to five chips on a row): a row shows at most ROW_CHIPS_MAX chips; the rest are named in the
 *  tooltip of one small "+n" mark. */
export const ROW_CHIPS_MAX = 2;
export function RowChips({chips, max = ROW_CHIPS_MAX}: {chips: RowChip[]; max?: number}) {
  const shown = chips.slice(0, max), rest = chips.slice(max);
  return <>
    {shown.map((c) => <span key={c.key} className="ui-chip" data-tone={c.tone} data-testid={c.testid} title={c.title}>{c.text}</span>)}
    {rest.length ? <span className="ui-small" data-testid="news-more-chips" title={rest.map((c) => c.title || c.text).join(' · ')}>+{rest.length} more</span> : null}
  </>;
}

/** Every mark chip of a story (the drawer has room for all of them). */
export function MarkChips({marks}: {marks: MarkView | null}) {
  return <RowChips chips={markChips(marks)} max={Infinity} />;
}

/** One event, read when opened: its status, then every article under it with its role and times. */
export function EventDetails({eventId}: {eventId: string}) {
  const [open, setOpen] = useState(false);
  const read = useQuery({queryKey: ['server', '/api/broker/news/events', eventId], queryFn: () => getNewsEvent(eventId) as Promise<EventBody>,
    enabled: open, retry: false, staleTime: 60_000});
  const view = read.data ? eventView(read.data) : null;
  return <details className={own.briefingMore} data-testid="news-event" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
    <summary>Event: every report and correction</summary>
    {read.isPending ? <p className={own.note}>Reading the event…</p> : null}
    {read.isError ? <p className={own.note} data-testid="news-event-error">Event unavailable · {(read.error as Error).message}</p> : null}
    {view && !view.ok ? <p className={own.note} data-testid="news-event-error">{view.text}</p> : null}
    {view && view.ok ? <>
      <p className={own.meta}><span className={own.label}>{view.head}</span> · <span data-testid="news-event-status">{view.status}</span></p>
      <ul className={own.reports} data-testid="news-event-articles">
        {view.rows.map((r) => <li key={r.key} data-role={r.role} data-correction={r.correction || undefined}>
          <p className={own.text}><span className={own.label}>{r.role}:</span> {r.link ? <a href={r.link} target="_blank" rel="noopener noreferrer">{r.title}</a> : r.title}</p>
          <p className={own.note}>{r.mark} · {r.times}</p>
        </li>)}
      </ul>
      {view.reaches.length ? <p className={own.note} data-testid="news-event-reaches">Reaches: {view.reaches.join(' · ')}</p> : null}
    </> : null}
  </details>;
}

/** The drawer's lines for one story: published vs first seen, its marks, and its event. */
export function StoryMarks({times, marks}: {times: string; marks: MarkView | null}) {
  return <>
    <p className={own.note} data-testid="news-times">{times}</p>
    {marks ? <p className={own.meta} data-testid="news-marks">
      <span>{marks.mark}</span><span>· {marks.category}</span><span>· {marks.severity}</span><span>· {marks.tone}</span>
      {marks.pending ? <span>· labels pending</span> : null}{marks.eventStatus ? <span>· {marks.eventStatus}</span> : null}
    </p> : <p className={own.note} data-testid="news-marks-none">Stored headline · no labels</p>}
    {marks?.eventId ? <EventDetails eventId={marks.eventId} /> : null}
  </>;
}

const INSTRUMENT_STORIES = 5;   // rows on the side card (display only)

/** The quick view's side card: the instrument's news, events, exposure links and graded event studies. */
export function InstrumentNews({symbol}: {symbol: string}) {
  const sym = symbol.trim().toUpperCase();
  const news = useQuery({...newsQuery({about: sym, limit: INSTRUMENT_STORIES, windowHours: 168}), enabled: Boolean(sym)});
  const company = /^[A-Z0-9&-]{1,30}$/.test(sym);   // an index name ("NIFTY 50") has no company exposure row
  const exposure = useQuery({queryKey: ['server', '/api/broker/news/exposure', sym], queryFn: () => getNewsExposure(sym),
    enabled: company, retry: false, staleTime: 300_000});
  const studies = useQuery({queryKey: ['ideas', '/api/ideas/backtest/event-studies'], queryFn: getEventStudies, retry: false, staleTime: 600_000});
  const items = ((news.data as NewsPageBody | undefined)?.items || []).slice(0, INSTRUMENT_STORIES);
  const marks = items.map((i) => markView(i.marks));
  const links = exposureLines(company ? exposure.data : {links: []});
  const groups = studyGroups(marks);
  return <section className={own.briefing} aria-label={`${sym}: news and events`} data-testid="instrument-news" data-symbol={sym}>
    <p className={own.label}>News and events</p>
    {news.isPending ? <p className={own.note}>Reading the news…</p>
      : news.isError ? <p className={own.note} data-testid="instrument-news-state" data-state="source-unavailable">News source unavailable</p>
        : !items.length ? <p className={own.note} data-testid="instrument-news-state" data-state="none-found">No news found on {sym} in 7 days</p>
          : <ul className={own.reports} data-testid="instrument-news-stories">
            {items.map((s, i) => <li key={String(s.id || i)}>
              <p className={own.text}>{String(s.title || 'Untitled story')}</p>
              <p className={own.meta}><MarkChips marks={marks[i]} /><span className={own.note}>{timesLine(s.publishedAt, s.ingestedAt)}</span></p>
              {marks[i]?.eventId ? <EventDetails eventId={marks[i]!.eventId!} /> : null}
            </li>)}
          </ul>}
    <p className={own.label}>Exposure</p>
    <ul className={own.reports} data-testid="instrument-exposure">
      {links.lines.map((l) => <li key={l.key} className={own.text} data-path={l.path}>{l.text}</li>)}
    </ul>
    <p className={own.note}>{exposure.isError ? 'Exposure links unavailable' : links.note}</p>
    {groups.length ? <>
      <p className={own.label}>Event studies</p>
      <ul className={own.reports} data-testid="instrument-studies">
        {(studies.isPending ? ['Reading the event studies…'] : studyLines(studies.isError
          ? {state: 'UNAVAILABLE', reason: (studies.error as Error).message} : studies.data, groups)).map((t) => <li key={t} className={own.text}>{t}</li>)}
      </ul>
      <p className={own.note}>{STUDY_LABEL}</p>
    </> : null}
  </section>;
}
