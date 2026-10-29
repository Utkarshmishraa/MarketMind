'use client';
// T-1612 (owner 24 Oct 2026: "see if you can redesign the dev board to make it more meaningful than to just look like
// jira"): the Development page reads as what the work means for the owner, not as a ticket table. First view: what waits
// on you, what changed for you, what is in the next release and what is being built, above the flow Idea -> Building ->
// Built -> Live-checked with counts and ages (stuck items say so in words). Second: the same tickets grouped by goal.
// Third: the full searchable list. Fourth: the architecture (target diagrams + the current architecture, T-1611).
// Every derived word comes from lib/dev-board-view.js; the task database (scripts/tasks.py -> docs/BOARD.md) stays
// the one source and this page is read-only.
import {useEffect, useMemo, useState} from 'react';
import {DrawerEntry} from '@/components/ui/Drawer';
import {useLiveQuery} from '@/lib/use-live-query';
import {boardView, searchText, STAGES, VIEW, AREAS, GOALS} from '@/lib/dev-board-view';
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
  ['Platform detail', '10-detail-platform-data-research-aiad.png'], ['MIA detail', '11-detail-mia-trading-intelligence.png'],
  ['Cache detail', '12-detail-redis-hit-miss-invalidation.png'], ['Desk/Trades detail', '13-detail-desk-vs-trades-workflows.png'],
  ['Deployment detail', '14-detail-deployment-cloud-laptop.png'], ['Research detail', '15-detail-quant-research-pipeline.png'],
];

export const VIEWS = [
  {id: 'overview', label: 'For you', title: 'What changed, what waits on you, what comes next'},
  {id: 'goals', label: 'By goal', title: 'The work grouped by what it is for'},
  {id: 'list', label: 'All tickets', title: 'Every ticket, searchable'},
  {id: 'architecture', label: 'Architecture', title: 'Target and current architecture diagrams'},
];
const VIEW_IDS = new Set(VIEWS.map(v => v.id));
// T-1283: the board with lean rows (app/api/development/board); a ticket's details and the search over them on demand
export const BOARD_URL = '/api/development/board';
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
    {row.stuck && <span className={styles.stuck} data-stuck-tag>{row.blocked ? 'Blocked' : 'Stuck'}</span>}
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

/** A list that shows the first few and folds the rest behind "Show n more" (the card grows; it never scrolls inside). */
function Items({rows, onOpen, render, limit = VIEW.preview}) {
  const shown = rows.slice(0, limit), rest = rows.slice(limit);
  const draw = row => render ? render(row) : <Item key={row.id} row={row} onOpen={onOpen} />;
  return <>
    <ul className={styles.items}>{shown.map(draw)}</ul>
    {rest.length > 0 && <details className={styles.more}><summary>Show {rest.length} more</summary><ul className={styles.items}>{rest.map(draw)}</ul></details>}
  </>;
}

function Panel({id, title, meaning, count, children, tone}) {
  return <section className={styles.panel} data-panel={id} data-tone={tone} aria-labelledby={`panel-${id}`}>
    <header className={styles.panelHead}><h2 id={`panel-${id}`}>{title}</h2>{count !== undefined && <span className={styles.count}>{count}</span>}</header>
    <p className={styles.meaning}>{meaning}</p>
    {children}
  </section>;
}

function Grouped({groups, onOpen, empty}) {
  if (!groups.length) return <p className={styles.empty}>{empty}</p>;
  return groups.map(group => <div key={group.name} className={styles.group} data-group={group.name}>
    <h3>{group.name} <span>{group.items.length}</span></h3>
    <Items rows={group.items} onOpen={onOpen} render={row => <Item key={row.id} row={row} onOpen={onOpen} showArea={false} />} limit={3} />
  </div>);
}

function Flow({flow, onStage}) {
  return <ol className={styles.flow} aria-label="How work moves: idea, building, built, live-checked" data-testid="dev-flow">
    {flow.map(stage => <li key={stage.id} data-stage={stage.id}>
      <button type="button" onClick={() => onStage(stage.id)} title={`${stage.help}. Opens the list of these tickets.`}>
        <span className={styles.flowLabel}>{stage.label}</span>
        <b className={styles.flowCount}>{stage.count}</b>
        <span className={styles.flowMeta}>{stage.oldest !== null ? `oldest ${stage.oldest === 0 ? 'today' : `${stage.oldest} days`}` : 'date unknown'}</span>
        {stage.stuck > 0 && <span className={styles.stuck}>{stage.stuck} stuck</span>}
      </button>
    </li>)}
  </ol>;
}

function Overview({view, onOpen, onStage}) {
  return <>
    <Flow flow={view.flow} onStage={onStage} />
    <div className={styles.panels}>
      <Panel id="waiting" title="Waiting on you" tone="act" count={view.waiting.length}
        meaning={view.waiting.length ? 'Decisions and checks only you can make. The lead\'s recommendation is under each.' : 'Nothing waits on you.'}>
        {view.waiting.length > 0 && <Items rows={view.waiting} onOpen={onOpen} render={row => <Item key={row.id} row={row} onOpen={onOpen}>
          <span className={styles.kind} data-kind={row.kind}>{row.kind}</span>
          <span className={styles.recommend}>{row.recommendation ? <>Recommended: {row.recommendation}</> : 'No recommendation written yet'}</span>
        </Item>} />}
      </Panel>
      <Panel id="changed" title="What changed for you" tone="ok" count={view.changedCount}
        meaning={`Checked on the live machine in the last ${VIEW.recentDays} days, by area of the app.`}>
        <Grouped groups={view.changed} onOpen={onOpen} empty={`Nothing was live-checked in the last ${VIEW.recentDays} days.`} />
      </Panel>
      <Panel id="release" title="In the next release" tone="info" count={view.releaseCount}
        meaning={view.releaseLive ? `Built and tested, not live-checked yet. ${view.releaseLive} of them say they are already deployed.` : 'Built and tested, not live-checked yet.'}>
        <Grouped groups={view.release} onOpen={onOpen} empty="Nothing is built and waiting." />
      </Panel>
      <Panel id="building" title="Being built now" tone="info" count={view.building.length}
        meaning={`Work in progress; stuck means no progress noted for more than ${VIEW.stuckDays.building} days or blocked.`}>
        {view.building.length ? <Items rows={view.building} onOpen={onOpen} /> : <p className={styles.empty}>Nothing is being built.</p>}
      </Panel>
    </div>
  </>;
}

function Goals({view, onOpen}) {
  if (!view.goals.length) return <p className={styles.empty}>No tickets yet.</p>;
  return <div className={styles.columns} data-testid="dev-goals">
    {view.goals.map(goal => <section key={goal.name} className={styles.panel} data-goal={goal.name} aria-labelledby={`goal-${goal.name}`}>
      <header className={styles.panelHead}><h2 id={`goal-${goal.name}`}>{goal.name}</h2>{goal.stuck > 0 && <span className={styles.stuck}>{goal.stuck} stuck</span>}</header>
      <p className={styles.meaning}>{goal.about}</p>
      <p className={styles.goalFlow}>{STAGES.map(s => `${goal.counts[s.id]} ${s.label.toLowerCase()}`).join(' · ')}{goal.recent ? ` · ${goal.recent} this week` : ''}</p>
      {goal.open.length ? <Items rows={goal.open} onOpen={onOpen} render={row => <Item key={row.id} row={row} onOpen={onOpen}><span className={styles.kind}>{STAGE_LABEL[row.stage]}</span></Item>} />
        : <p className={styles.empty}>Everything here is live-checked.</p>}
    </section>)}
  </div>;
}

/** T-1283: on a lean board the details are searched by the board read (?q=); until it answers, the row's own words. */
function useSearchIds(query, lean) {
  const [asked, setAsked] = useState('');
  useEffect(() => { const t = setTimeout(() => setAsked(query.toLowerCase()), SEARCH_WAIT_MS); return () => clearTimeout(t); }, [query]);
  const read = useLiveQuery({key: ['next', BOARD_URL, 'q', asked], url: `${BOARD_URL}?q=${encodeURIComponent(asked)}`, enabled: Boolean(lean && asked)});
  return lean && asked && asked === query.toLowerCase() && Array.isArray(read.data?.ids) ? new Set(read.data.ids) : null;
}

function List({view, onOpen, filters, setFilters, lean}) {
  const {owner, category, stage, area, goal, query} = filters;
  const set = key => event => setFilters(f => ({...f, [key]: event.target.value}));
  const ids = useSearchIds(query, lean);
  const rows = useMemo(() => view.rows.filter(row => {
    const r = row.raw;
    if (owner !== 'All' && !(r.owner || '').includes(owner)) return false;
    if (category === 'Tasks' && !['TASK', 'REVIEW'].includes(r.category)) return false;
    if (category === 'Decisions' && r.category !== 'DECISION') return false;
    if (category === 'Findings' && r.category !== 'FINDING') return false;
    if (category === 'Requirements' && r.category !== 'REQUIREMENT') return false;
    if (stage !== 'All' && row.stage !== stage) return false;
    if (area !== 'All' && row.area !== area) return false;
    if (goal !== 'All' && row.goal !== goal) return false;
    return !query || (ids ? ids.has(r.id) : searchText(r).includes(query.toLowerCase()));
  }).sort((a, b) => (a.stage === 'live') - (b.stage === 'live') || (b.stuck - a.stuck) || ((b.days ?? -1) - (a.days ?? -1))), [view, owner, category, stage, area, goal, query, ids]);
  return <div className={styles.listView} data-testid="dev-list">
    <div className={styles.toolbar}>
      <input aria-label="Search tasks" placeholder="Search words or a ticket number" value={query} onChange={set('query')} />
      <label>Stage <select value={stage} onChange={set('stage')}><option value="All">All</option>{STAGES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}</select></label>
      <label>Goal <select value={goal} onChange={set('goal')}><option>All</option>{GOALS.map(([name]) => <option key={name}>{name}</option>)}</select></label>
      <label>Area <select value={area} onChange={set('area')}><option>All</option>{AREAS.map(([name]) => <option key={name}>{name}</option>)}</select></label>
      <label>Owner <select value={owner} onChange={set('owner')}>{['All', 'Codex', 'Claude', 'User'].map(item => <option key={item}>{item}</option>)}</select></label>
      <label>Show <select value={category} onChange={set('category')}>{['Tasks', 'Decisions', 'Findings', 'Requirements', 'All'].map(item => <option key={item}>{item}</option>)}</select></label>
    </div>
    <p className={styles.meaning} role="status">{rows.length} matching · open work first, stuck and oldest on top</p>
    <ul className={styles.rows}>{rows.map(row => <Item key={row.id} row={row} onOpen={onOpen}><span className={styles.kind}>{row.stage ? STAGE_LABEL[row.stage] : 'Reference'} · {row.goal} · {row.owner}</span></Item>)}</ul>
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

/** The header line. The phone gets the short form so the line, About and Refresh stay on one header row from the first
 * paint (the long form wrapped About and dropped the tabs ~31 px on load: CLS 0.51 at 390x844). The hidden form is
 * display:none, so a screen reader reads only one. */
function HeaderLine({waiting, stuck, live, total}) {
  return <>
    <span className={styles.metaLong}>{waiting} waiting on you · {stuck} stuck · {live} of {total} live-checked</span>
    <span className={styles.metaShort} title={`${waiting} waiting on you · ${stuck} stuck · ${live} of ${total} live-checked`}>{waiting} waiting · {stuck} stuck · {live}/{total} live</span>
  </>;
}

const NO_FILTERS = {owner: 'All', category: 'Tasks', stage: 'All', area: 'All', goal: 'All', query: ''};

export default function DevelopmentBoard({initialView = 'overview'}){
  const [view,setView]=useState(VIEW_IDS.has(initialView)?initialView:'overview'),[selected,setSelected]=useState(null),[copied,setCopied]=useState(false);
  const [filters,setFilters]=useState(NO_FILTERS);
  const read=useLiveQuery({key:['next',BOARD_URL],url:BOARD_URL,intervalMs:30000});
  const data=read.data, refreshing=read.isFetching, fetchedAt=read.updatedAt, lean=data?.lean===true;
  const now=useAgeNow();
  const error=read.error?'Development board unavailable. It is local-only and may be disabled by the development board setting.':'';
  const board=useMemo(()=>data&&now!==null?boardView(data.items,now):null,[data,now]);
  useEffect(()=>{
    const params=new URLSearchParams(window.location.search);
    const fromUrl=params.get('view');
    if(fromUrl&&VIEW_IDS.has(fromUrl))setView(fromUrl);
    if(params.get('ticket'))setSelected(params.get('ticket'));
  },[]);
  const openView=id=>{setView(id);writeAddress(id,selected);};
  const open=id=>{setSelected(id);setCopied(false);writeAddress(view,id);};
  const close=()=>{setSelected(null);writeAddress(view,null);};
  const onStage=stage=>{setFilters({...NO_FILTERS,stage});setView('list');writeAddress('list',null);};
  const selectedRow=board?.rows.find(row=>row.id===selected);
  // T-1283: a lean row has no details; the open ticket reads its full row once (a full board row already has them)
  const detailRead=useLiveQuery({key:['next',BOARD_URL,'ticket',selected||''],url:`${BOARD_URL}?ticket=${encodeURIComponent(selected||'')}`,enabled:Boolean(lean&&selectedRow?.raw.has_details)});
  const full=!selectedRow?null:!lean||!selectedRow.raw.has_details?selectedRow.raw:detailRead.data?.item||null;
  const settings=useSettingsOverview({enabled:Boolean(full)});   // T-1826: the freeze rows, read only while a ticket is open
  const scopeText=full?(full.scope||'See linked tracker section; scope must be claimed before implementation.'):detailRead.error?`Details unavailable (${detailRead.error}).`:'Reading the details…';
  async function copyHandoff(){if(!full)return;const r=full;try{await navigator.clipboard.writeText(`${HANDOFF_WHERE} Read CLAUDE.md, docs/CODEX-ONBOARDING.md and docs/BOARD.md (status block, then your ticket row).\nTask ${r.id}: ${r.title}\nOwner: ${r.owner}; reviewer: ${r.reviewer}.\nScope/acceptance: ${r.scope}\nCurrent status: ${r.reported_status}\nTicket first: set it IN PROGRESS before editing; commit only your files (git commit -- paths); run the tests; never --no-verify; set IN REVIEW with the commit. No broker orders. ${handoffFreeze(settings.data?.settings)}`);setCopied(true);}catch{setCopied(false);}}
  const waiting=board?.waiting.length||0, stuck=board?board.flow.reduce((n,s)=>n+s.stuck,0):0;
  return <main className={styles.page} data-development-board data-view={view}>
    <PageHeader title="Development board" purpose="What the build work means for you: what waits on you, what changed, what comes in the next release and what is being built. Read-only; the task database is the source."
      meta={board?<HeaderLine waiting={waiting} stuck={stuck} live={board.flow.find(s=>s.id==='live').count} total={board.tasks.length}/>:error?'Unavailable':'Loading…'}
      actions={<IconButton icon="refresh" label={refreshing?'Refreshing…':'Refresh board'} busy={refreshing} onClick={()=>read.refetch()} />} />
    {error&&<p className={styles.error} role="alert">{error}{data&&' Showing the last fetched snapshot; current stages may have changed.'}</p>}
    <div className={styles.views} role="tablist" aria-label="Development views">
      {VIEWS.map(item=><button key={item.id} type="button" role="tab" aria-selected={view===item.id} data-dev-view-tab={item.id} title={item.title} onClick={()=>openView(item.id)}>{item.label}{item.id==='overview'&&waiting>0?<b className={styles.badge} aria-label={`${waiting} waiting on you`}>{waiting}</b>:null}</button>)}
    </div>
    <div className={styles.scroll} role="tabpanel" aria-label={VIEWS.find(v=>v.id===view).label} aria-busy={refreshing}>
      {view==='architecture'?<Architecture/>:board?(view==='goals'?<Goals view={board} onOpen={open}/>:view==='list'?<List view={board} onOpen={open} filters={filters} setFilters={setFilters} lean={lean}/>:<Overview view={board} onOpen={open} onStage={onStage}/>)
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
