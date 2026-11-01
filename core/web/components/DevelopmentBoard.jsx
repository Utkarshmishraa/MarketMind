'use client';
// T-1612 (owner 24 Oct 2026: "see if you can redesign the dev board to make it more meaningful than to just look like
// jira"; 30 Oct 2026: "can we simplify the dev board, it's too complex to understand right now", "no pending list?"):
// one summary sentence on top, then four sections in vertical columns: Needs you, Being built now, Still to do and
// Finished this week (by area). Every card says its priority in a word (urgent, high, normal, low, no priority) and the
// open sections are sorted by it. Second: the full searchable list. Third: the architecture (target diagrams + the
// current architecture, T-1611; it has no route of its own).
// Every derived word comes from lib/dev-board-view.js; the task database (scripts/tasks.py -> docs/BOARD.md) stays
// the one source and this page is read-only.
import {useEffect, useMemo, useState} from 'react';
import {DrawerEntry} from '@/components/ui/Drawer';
import {useLiveQuery} from '@/lib/use-live-query';
import {boardView, truncationNote, groupBy, releaseRows, todayLine, todayTickets, viewRow, listRows, filterRows, sectionUrl, stateWords, severityOptions, SECTIONS, STAGES, VIEW, AREAS, GOALS, PRIORITY_WORDS} from '@/lib/dev-board-view';
import styles from './DevelopmentBoard.module.css';
import PageHeader from './ui/PageHeader';
import IconButton from './ui/IconButton';
import {useAgeNow} from './ui/use-now';
import {istDateTime} from '@/lib/ist-format';
import ArchitectureView from './development/architecture/ArchitectureView';
import {freezeWindowWords} from './settings/teaching';
import {useSettingsOverview} from '@/hooks/useSystem';

// T-467 / T-1826: where the copied handoff says to work (CLAUDE.md "Where to work"), and the freeze window in words from
// the settings registry rows ops.freeze_start / ops.freeze_end (deploy/ops.conf), never a typed time.
export const HANDOFF_WHERE = 'Work in the MarketMind repository in your own git worktree on a temporary local branch; the lead merges finished work into develop (GitHub has only main and develop).';
export function handoffFreeze(rows) {
  const window = freezeWindowWords(rows);
  return window ? `No deploys ${window} on trading days.` : 'No deploys during the trading-day freeze (its times did not reach this page, so the whole trading day counts as frozen).';
}
// Owner 21 Oct 2026: the target architecture is the reference for every board and review meeting, one click away on this
// page (the Architecture view). One copy of the images (public/architecture); the index and the owner's full
// specification are in docs/architecture/target-2026-10/ (README.md, MASTER-SPEC.md).
export const ARCHITECTURE = [
  ['Overview', '00-overview.webp'], ['1 System', '01-system-architecture.png'], ['2 Cache & data flow', '02-redis-cache-and-data-flow.png'],
  ['3 Desk vs Trades', '03-desk-vs-personal-trades.png'], ['4 Cloud vs laptop', '04-cloud-vs-laptop-deployment.png'],
  ['5 Strategy approval', '05-strategy-research-and-approval.png'],
];
export const ARCHITECTURE_DETAIL = [
  ['Platform detail', '10-detail-platform-data-research-aiad.png'], ['Trading detail', '11-detail-mia-trading-intelligence.png'],
  ['Cache detail', '12-detail-redis-hit-miss-invalidation.png'], ['Desk/Trades detail', '13-detail-desk-vs-trades-workflows.png'],
  ['Deployment detail', '14-detail-deployment-cloud-laptop.png'], ['Research detail', '15-detail-quant-research-pipeline.png'],
];

export const VIEWS = [
  {id: 'overview', label: 'For you', title: 'What needs you, what is being built, what is still to do and what finished this week'},
  {id: 'list', label: 'All tickets', title: 'Every ticket, searchable'},
  {id: 'architecture', label: 'Architecture', title: 'Target and current architecture diagrams'},
];
const VIEW_IDS = new Set(VIEWS.map(v => v.id));
// T-1283: the board with lean rows (app/api/development/board); a ticket's details and the search over them on demand
export const BOARD_URL = '/api/development/board';
// T-2444: the first view reads only the summary (the few rows it draws, the true counts, tickets closed per day); the
// whole list is read only when All tickets is open
export const SUMMARY_URL = `${BOARD_URL}?summary=1`;
const SEARCH_WAIT_MS = 250;   // the search asks the board once typing pauses this long
const STAGE_LABEL = Object.fromEntries(STAGES.map(s => [s.id, s.label]));

function savedTime(value){const date=value?new Date(value):null;return date&&Number.isFinite(date.getTime())?`${istDateTime(date,true)} IST`:'Unavailable';}

/** Keep the open view / ticket in the address, so a link opens the same thing (one click from a chat or a note). */
function writeAddress(view, ticket) {
  if (typeof window === 'undefined') return;
  const params = new URLSearchParams(window.location.search);
  if (view && view !== 'overview') params.set('view', view); else params.delete('view');
  if (ticket) params.set('ticket', ticket); else params.delete('ticket');
  const query = params.toString();
  window.history.replaceState(window.history.state, '', `${window.location.pathname}${query ? `?${query}` : ''}`);
}

function Tags({row, showArea = true}) {
  return <span className={styles.tags}>
    <span className={styles.priority} data-priority={row.priorityWord}>{row.priorityWord}</span>
    {row.severity && <span className={styles.severity} data-severity={row.severity} title="Severity: the impact">{row.severityWord}</span>}
    {row.blocked && <span className={styles.stuck} data-stuck-tag>Blocked</span>}
    {showArea && <span className={styles.tag}>{row.area}</span>}
    <span className={styles.tag} title={row.dateNote} data-date-source={row.dateSource || 'unknown'}>{row.age}</span>
  </span>;
}

function Item({row, onOpen, children, showArea = true}) {
  return <li className={styles.item} data-ticket={row.id} data-stuck={row.stuck || undefined}>
    <button type="button" className={styles.itemTitle} onClick={() => onOpen(row.id)}>{row.title}</button>
    {children}
    <span className={styles.itemFoot}><Tags row={row} showArea={showArea} />
      <a className={styles.idLink} href={`?ticket=${encodeURIComponent(row.id)}`} onClick={event => { event.preventDefault(); onOpen(row.id); }} aria-label={`Ticket ${row.id}`}>{row.id}</a></span>
  </li>;
}

/** A list that shows the first few and folds the rest behind "Show all" (the card grows; it never scrolls inside). */
function Items({rows, onOpen, render, limit = VIEW.preview}) {
  const shown = rows.slice(0, limit), rest = rows.slice(limit);
  const draw = row => render ? render(row) : <Item key={row.id} row={row} onOpen={onOpen} />;
  return <>
    <ul className={styles.items}>{shown.map(draw)}</ul>
    {rest.length > 0 && <details className={styles.more}><summary>Show all {rows.length}</summary><ul className={styles.items}>{rest.map(draw)}</ul></details>}
  </>;
}

function Cut({shown, total}) {
  const note = truncationNote(shown, total);
  return note ? <p className={styles.meaning} data-testid="dev-cut">{note}</p> : null;
}

/** T-2589: a count that opens the full list of its section (every count on the page does). */
function OpenAll({section, count, onOpenSection, children}) {
  if (!onOpenSection || !section) return children ?? <span className={styles.count}>{count}</span>;
  return <button type="button" className={styles.countLink} data-open-section={section} onClick={() => onOpenSection(section)}
    title="Open the full list">{children ?? count}</button>;
}

function Panel({id, title, meaning, count, children, tone, section, onOpenSection}) {
  return <section className={styles.panel} data-panel={id} data-tone={tone} aria-labelledby={`panel-${id}`}>
    <header className={styles.panelHead}><h2 id={`panel-${id}`}>{title}</h2>{count !== undefined && <OpenAll section={section} count={count} onOpenSection={onOpenSection} />}</header>
    {meaning && <p className={styles.meaning}>{meaning}</p>}
    {children}
  </section>;
}

/** Finished this week: the newest first, grouped by the area of the app; the rest folds behind "Show all". */
function Finished({rows, onOpen}) {
  const draw = list => groupBy(list, 'area').map(group => <div key={group.name} className={styles.group} data-group={group.name}>
    <h3>{group.name} <span>{group.items.length}</span></h3>
    <ul className={styles.items}>{group.items.map(row => <Item key={row.id} row={row} onOpen={onOpen} showArea={false} />)}</ul>
  </div>);
  const rest = rows.slice(VIEW.finished);
  return <>
    {draw(rows.slice(0, VIEW.finished))}
    {rest.length > 0 && <details className={styles.more}><summary>Show all {rows.length}</summary>{draw(rest)}</details>}
  </>;
}

/** T-2589 / T-2554: one row per deploy, rollback or hotfix (the host deploy log), newest first: when, the commit, the
 * outcome in words and what shipped. The basis line says where the rows come from. */
function Releases({releases, basis, onOpen}) {
  const rows = releaseRows(releases);
  return <Panel id="releases" title="Releases" tone="info">
    {rows.length ? <ul className={styles.items}>{rows.map(r => <li key={r.key} className={styles.item} data-release={r.commit} data-tone={r.tone}>
      <span className={styles.itemTitle}>{r.when} · {r.outcome}</span>
      <span className={styles.kind}>commit {r.commit}</span>
      {r.tickets.length ? <ul className={styles.shipped}>{r.tickets.map(t => <li key={t.id}>
        <a className={styles.idLink} href={`?ticket=${encodeURIComponent(t.id)}`} onClick={event => { event.preventDefault(); onOpen(t.id); }}>{t.id}</a> {t.title}</li>)}</ul>
        : <span className={styles.kind}>{r.note}</span>}
    </li>)}</ul> : <p className={styles.empty}>No release is recorded yet.</p>}
    {basis && <p className={styles.meaning}>{basis}</p>}
  </Panel>;
}

/** T-2589: the Today line (releases today, tickets that moved today) and, folded, the tickets that moved. */
function Today({today, onOpen}) {
  const line = todayLine(today), moved = todayTickets(today);
  if (!line) return null;
  return <div className={styles.today} data-testid="dev-today">
    {moved.length ? <details className={styles.more}><summary>{line}</summary><ul className={styles.items}>{moved.map(t => <li key={t.id} className={styles.item}>
      <span><a className={styles.idLink} href={`?ticket=${encodeURIComponent(t.id)}`} onClick={event => { event.preventDefault(); onOpen(t.id); }}>{t.id}</a> {t.move}: {t.title}</span></li>)}</ul></details>
      : <p className={styles.meaning}>{line}</p>}
  </div>;
}

/** T-2589: every count of the board as a button that opens its full list. */
function Counts({counts, onOpenSection}) {
  return <nav className={styles.counts} aria-label="Open a full list" data-testid="dev-counts">
    {SECTIONS.map(sec => <OpenAll key={sec.id} section={sec.id} onOpenSection={onOpenSection}>{sec.words(counts[sec.id === 'in_progress' ? 'in_progress' : sec.id === 'finished_week' ? 'finished' : sec.id] ?? 0)}</OpenAll>)}
  </nav>;
}

function Overview({view, onOpen, data, onOpenSection}) {
  return <>
  <Today today={data.today_activity} onOpen={onOpen} />
  <Counts counts={view.counts} onOpenSection={onOpenSection} />
  <div className={styles.panels}>
    <Panel id="needs-you" title="Needs you" tone="act" count={view.counts.needs_you} section="needs_you" onOpenSection={onOpenSection}>
      {view.waiting.length ? <Items rows={view.waiting} onOpen={onOpen} limit={VIEW.needsYou} render={row => <Item key={row.id} row={row} onOpen={onOpen}>
        {row.recommendation && <span className={styles.recommend}>Suggested: {row.recommendation}</span>}
      </Item>} /> : <p className={styles.empty}>Nothing needs you right now.</p>}
      <Cut shown={view.waiting.length} total={view.counts.needs_you} />
    </Panel>
    <Panel id="building" title="Being built now" tone="info" count={view.counts.in_progress} section="in_progress" onOpenSection={onOpenSection}>
      {view.building.length ? <Items rows={view.building} onOpen={onOpen} /> : <p className={styles.empty}>Nothing is being built right now.</p>}
      <Cut shown={view.building.length} total={view.counts.in_progress} />
    </Panel>
    <Panel id="todo" title="Still to do" tone="info" count={view.counts.todo} section="todo" onOpenSection={onOpenSection}>
      {view.todo.length ? <Items rows={view.todo} onOpen={onOpen} limit={VIEW.todo} /> : <p className={styles.empty}>Nothing is waiting to be started.</p>}
      <Cut shown={view.todo.length} total={view.counts.todo} />
    </Panel>
    <Panel id="finished" title="Finished this week" tone="ok" count={view.counts.finished} section="finished_week" onOpenSection={onOpenSection}>
      {view.finished.length ? <Finished rows={view.finished} onOpen={onOpen} /> : <p className={styles.empty}>Nothing was finished this week.</p>}
      <Cut shown={view.finished.length} total={view.counts.finished} />
    </Panel>
    <Releases releases={data.releases} basis={data.releases_basis} onOpen={onOpen} />
  </div>
  </>;
}

/** T-1283: on a lean board the details are searched by the board read (?q=); until it answers, the row's own words. */
function useSearchIds(query, lean) {
  const [asked, setAsked] = useState('');
  useEffect(() => { const t = setTimeout(() => setAsked(query.toLowerCase()), SEARCH_WAIT_MS); return () => clearTimeout(t); }, [query]);
  const read = useLiveQuery({key: ['next', BOARD_URL, 'q', asked], url: `${BOARD_URL}?q=${encodeURIComponent(asked)}`, enabled: Boolean(lean && asked)});
  return lean && asked && asked === query.toLowerCase() && Array.isArray(read.data?.ids) ? new Set(read.data.ids) : null;
}

function Toolbar({filters, setFilters, severities}) {
  const {owner, category, stage, area, goal, priority, severity, query} = filters;
  const set = key => event => setFilters(f => ({...f, [key]: event.target.value}));
  return <div className={styles.toolbar}>
      <input aria-label="Search tasks" placeholder="Search words or a ticket number" value={query} onChange={set('query')} />
      <label>Stage <select value={stage} onChange={set('stage')}><option value="All">All</option>{STAGES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label>
      <label>Priority <select value={priority} onChange={set('priority')}><option value="All">All</option>{Object.values(PRIORITY_WORDS).map(word => <option key={word}>{word}</option>)}</select></label>
      <label>Severity <select value={severity} onChange={set('severity')}><option value="All">All</option>{severities.map(word => <option key={word}>{word}</option>)}</select></label>
      <label>Goal <select value={goal} onChange={set('goal')}><option>All</option>{GOALS.map(([name]) => <option key={name}>{name}</option>)}</select></label>
      <label>Area <select value={area} onChange={set('area')}><option>All</option>{AREAS.map(([name]) => <option key={name}>{name}</option>)}</select></label>
      <label>Owner <select value={owner} onChange={set('owner')}>{['All', 'Codex', 'Claude', 'User'].map(item => <option key={item}>{item}</option>)}</select></label>
      <label>Show <select value={category} onChange={set('category')}>{['Tasks', 'Decisions', 'Findings', 'Requirements', 'All'].map(item => <option key={item}>{item}</option>)}</select></label>
    </div>;
}

function List({view, onOpen, filters, setFilters, lean}) {
  const ids = useSearchIds(filters.query, lean);
  const rows = useMemo(() => listRows(view.rows, filters, ids), [view, filters, ids]);
  const severities = useMemo(() => severityOptions(view.rows), [view]);
  return <div className={styles.listView} data-testid="dev-list">
    <Toolbar filters={filters} setFilters={setFilters} severities={severities} />
    <p className={styles.meaning} role="status">{rows.length} matching · open work first, stuck and oldest on top</p>
    <ul className={styles.rows}>{rows.map(row => <Item key={row.id} row={row} onOpen={onOpen}><span className={styles.kind}>{row.stage ? STAGE_LABEL[row.stage] : 'Reference'} · {row.goal} · {row.owner}</span></Item>)}</ul>
  </div>;
}

/** T-2589: one page of a section's full list (offset `page` x VIEW.sectionPage), its rows through the page's filters. */
function SectionPage({section, page, query, filters, onOpen, onAnswer}) {
  const url = sectionUrl(SUMMARY_URL, section, page * VIEW.sectionPage, VIEW.sectionPage, query);
  const read = useLiveQuery({key: ['next', url], url, intervalMs: 30000});
  const now = useAgeNow();
  const rows = useMemo(() => read.data && now !== null ? filterRows(boardView(read.data.items, now).rows, {...filters, query: ''}) : [], [read.data, now, filters]);
  // the list's totals go up once per change of the answer's numbers or revision (never on every render)
  const total = read.data?.total, matched = read.data?.matched, revision = read.data?.revision;
  useEffect(() => { if (read.data && onAnswer) onAnswer(read.data); }, [total, matched, revision]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!read.data) return <p className={styles.empty}>{read.error ? 'This list could not be read. Refresh to retry.' : 'Reading the list…'}</p>;
  return <ul className={styles.rows} data-section-page={page}>{rows.map(row => <Item key={row.id} row={row} onOpen={onOpen}>
    <span className={styles.kind}>{stateWords(row)} · {row.owner}</span></Item>)}</ul>;
}

// a section holds tasks and (Needs you) decisions: no category filter by default
const SECTION_FILTERS = {owner: 'All', category: 'All', stage: 'All', area: 'All', goal: 'All', priority: 'All', severity: 'All', query: ''};

/** T-2589: the full list behind a count: paged by the server, searched by the server, filtered here. */
function SectionList({section, onOpen, onClose}) {
  const sec = SECTIONS.find(s => s.id === section) || SECTIONS[0];
  const [filters, setFilters] = useState(SECTION_FILTERS);
  const [query, setQuery] = useState('');
  const [pages, setPages] = useState(1);
  const [answer, setAnswer] = useState(null);
  useEffect(() => { const t = setTimeout(() => { setQuery(filters.query.trim()); setPages(1); }, SEARCH_WAIT_MS); return () => clearTimeout(t); }, [filters.query]);
  const now = useAgeNow();
  const severities = useMemo(() => answer && now !== null ? severityOptions(boardView(answer.items, now).rows) : [], [answer, now]);
  const total = answer?.total, matched = answer?.matched;
  const more = Number.isFinite(matched) && pages * VIEW.sectionPage < matched;
  return <div className={styles.listView} data-testid="dev-section" data-section={sec.id}>
    <div className={styles.sectionHead}><button type="button" className="ui-btn" onClick={onClose}>Back to the overview</button>
      <h2>{sec.label}{Number.isFinite(total) ? ` · ${total}` : ''}</h2></div>
    <Toolbar filters={filters} setFilters={setFilters} severities={severities} />
    <p className={styles.meaning} role="status">{Number.isFinite(matched) ? `${Math.min(matched, pages * VIEW.sectionPage)} of ${matched}${query ? ` matching "${query}"` : ''} shown` : 'Reading…'}</p>
    {Array.from({length: pages}, (_, page) => <SectionPage key={`${query}-${page}`} section={sec.id} page={page} query={query} filters={filters} onOpen={onOpen} onAnswer={page === 0 ? setAnswer : undefined} />)}
    {more && <button type="button" className="ui-btn" data-testid="dev-section-more" onClick={() => setPages(n => n + 1)}>Show the next {Math.min(VIEW.sectionPage, matched - pages * VIEW.sectionPage)}</button>}
  </div>;
}

function Architecture() {
  return <div className={styles.architectureView}>
    <nav className={styles.architecture} aria-label="Target architecture" data-testid="dev-architecture"><b title="Owner 21 Oct 2026: cross-check every ticket and review against these">Target architecture</b>
      {ARCHITECTURE.map(([label,file])=><a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}
      <details><summary>Detail views</summary>{ARCHITECTURE_DETAIL.map(([label,file])=><a key={file} href={`/architecture/${file}`} target="_blank" rel="noopener noreferrer">{label}</a>)}</details></nav>
    {/* the current architecture as it runs now (T-1611), generated from the repository files */}
    <ArchitectureView />
  </div>;
}

/** The summary sentence at the top. The phone gets the short form so the line, About and Refresh stay on one header
 * row from the first paint (a long line wrapped About and dropped the tabs ~31 px on load: CLS 0.51 at 390x844). The
 * hidden form is display:none, so a screen reader reads only one. */
function HeaderLine({view}) {
  const short = `${view.waiting.length} need you · ${view.building.length} building · ${view.todo.length} to do`;
  return <span data-testid="dev-summary">
    <span className={styles.metaLong}>{view.summary}</span>
    <span className={styles.metaShort} title={view.summary}>{short}</span>
  </span>;
}

const NO_FILTERS = {owner: 'All', category: 'Tasks', stage: 'All', area: 'All', goal: 'All', priority: 'All', severity: 'All', query: ''};

export default function DevelopmentBoard({initialView = 'overview'}){
  const [view,setView]=useState(VIEW_IDS.has(initialView)?initialView:'overview'),[selected,setSelected]=useState(null),[copied,setCopied]=useState(false);
  const [filters,setFilters]=useState(NO_FILTERS);
  const [section,setSection]=useState(null);   // T-2589: the section whose full list is open
  const read=useLiveQuery({key:['next',SUMMARY_URL],url:SUMMARY_URL,intervalMs:30000});
  const data=read.data, refreshing=read.isFetching, fetchedAt=read.updatedAt;
  const now=useAgeNow();
  const error=read.error?'Development board unavailable. It is local-only and may be disabled by the development board setting.':'';
  const board=useMemo(()=>data&&now!==null?boardView(data.items,now,data.counts):null,[data,now]);
  // the whole list, only while All tickets is open
  const listRead=useLiveQuery({key:['next',BOARD_URL],url:BOARD_URL,intervalMs:30000,enabled:view==='list'});
  const lean=listRead.data?.lean===true;
  const listBoard=useMemo(()=>listRead.data&&now!==null?boardView(listRead.data.items,now):null,[listRead.data,now]);
  useEffect(()=>{
    const params=new URLSearchParams(window.location.search);
    const fromUrl=params.get('view');
    if(fromUrl&&VIEW_IDS.has(fromUrl))setView(fromUrl);
    if(params.get('ticket'))setSelected(params.get('ticket'));
  },[]);
  const openView=id=>{setView(id);setSection(null);writeAddress(id,selected);};
  const open=id=>{setSelected(id);setCopied(false);writeAddress(view,id);};
  const close=()=>{setSelected(null);writeAddress(view,null);};
  // T-1283 / T-2444: the open ticket reads its full row once (the summary and the list rows are lean)
  const detailRead=useLiveQuery({key:['next',BOARD_URL,'ticket',selected||''],url:`${BOARD_URL}?ticket=${encodeURIComponent(selected||'')}`,enabled:Boolean(selected)});
  const full=detailRead.data?.item||null;
  const selectedRow=useMemo(()=>full&&now!==null?viewRow(full,now):null,[full,now]);
  const settings=useSettingsOverview({enabled:Boolean(full)});   // T-1826: the freeze rows, read only while a ticket is open
  const scopeText=full?(full.scope||'See linked tracker section; scope must be claimed before implementation.'):detailRead.error?`Details unavailable (${detailRead.error}).`:'Reading the details…';
  async function copyHandoff(){if(!full)return;const r=full;try{await navigator.clipboard.writeText(`${HANDOFF_WHERE} Read CLAUDE.md, docs/CODEX_PROMPT.md and docs/BOARD.md (status block, then your ticket row).\nTask ${r.id}: ${r.title}\nOwner: ${r.owner}; reviewer: ${r.reviewer}.\nScope/acceptance: ${r.scope}\nCurrent status: ${r.reported_status}\nTicket first: set it IN PROGRESS before editing; commit only your files (git commit -- paths); run the tests; never --no-verify; set IN REVIEW with the commit. No broker orders. ${handoffFreeze(settings.data?.settings)}`);setCopied(true);}catch{setCopied(false);}}
  const waiting=board?.waiting.length||0;
  return <main className={styles.page} data-development-board data-view={view}>
    <PageHeader title="Development board" purpose="What the build work means for you: what needs you, what is being built, what is still to do and what finished this week. Read-only; the task database is the source."
      meta={board?<HeaderLine view={board}/>:error?'Unavailable':'Loading…'}
      actions={<IconButton icon="refresh" label={refreshing?'Refreshing…':'Refresh board'} busy={refreshing} onClick={()=>read.refetch()} />} />
    {error&&<p className={styles.error} role="alert">{error}{data&&' Showing the last fetched snapshot; current stages may have changed.'}</p>}
    <div className={styles.views} role="tablist" aria-label="Development views">
      {VIEWS.map(item=><button key={item.id} type="button" role="tab" aria-selected={view===item.id} data-dev-view-tab={item.id} title={item.title} onClick={()=>openView(item.id)}>{item.label}{item.id==='overview'&&waiting>0?<b className={styles.badge} aria-label={`${waiting} need you`}>{waiting}</b>:null}</button>)}
    </div>
    <div className={styles.scroll} role="tabpanel" aria-label={VIEWS.find(v=>v.id===view).label} aria-busy={refreshing}>
      {view==='architecture'?<Architecture/>:view==='list'?(listBoard?<List view={listBoard} onOpen={open} filters={filters} setFilters={setFilters} lean={lean}/>:<p className={styles.empty}>{listRead.error?'No board loaded. Refresh to retry.':'Reading the full list…'}</p>)
        :section?<SectionList section={section} onOpen={open} onClose={()=>setSection(null)}/>
        :board?<Overview view={board} onOpen={open} data={data} onOpenSection={setSection}/>
        :<p className={styles.empty}>{error?'No board snapshot loaded. Refresh to retry.':'Reading the board…'}</p>}
    </div>
    <footer className={styles.footer}><span>Source: {data?.source||'docs/BOARD.md'} · Saved {savedTime(data?.updated_at)}</span><span>{error&&data?'Retained snapshot · ':''}Last read {savedTime(fetchedAt)} · checks every 30 s while visible</span></footer>
    {/* T-1666: the task opens in the app's one drawer (no dimmed overlay); the board stays readable beside it */}
    <DrawerEntry open={Boolean(selected&&selectedRow)} id="dev-task" openKey={selected||''} onClose={close} title={selectedRow?.title}>
      {selectedRow?<section className={styles.task} data-testid="dev-task">
      <p className={styles.meaning}>{selectedRow.stage?STAGE_LABEL[selectedRow.stage]:'Reference'} · {selectedRow.goal} · {selectedRow.area} · {selectedRow.dateNote}{selectedRow.stuck?` · ${selectedRow.blocked?'blocked':'stuck'}`:''} · ticket {selectedRow.id}</p>
      <dl><dt>Where it stands</dt><dd>{selectedRow.status||'No status written'}</dd><dt>Owner</dt><dd>{selectedRow.raw.owner}</dd><dt>Reviewer</dt><dd>{selectedRow.raw.reviewer}</dd>
        <dt>Files, acceptance and dependencies</dt><dd data-testid="dev-task-scope">{scopeText}</dd><dt>Section</dt><dd>{selectedRow.raw.section}</dd></dl>
      <button type="button" className="ui-btn" onClick={copyHandoff} disabled={!full}>{copied?'Copied':'Copy agent handoff'}</button></section>:null}
    </DrawerEntry>
  </main>;
}
