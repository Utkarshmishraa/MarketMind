'use client';
// T-1601: the Review sections of the old Desk (desk-review.js BUILDERS) in the React Desk, on the SAME views
// (desk-review.js summaryView, outcomesView, quietView, flawsView, alertsView, watchingView, paperView, scannerView,
// indicatorsView, engineView, mapView) and the same reads and periods: a section reads only while it is shown (React
// Query; a source the Desk already reads shares its query, so no URL is read twice). Read-only: nothing here approves,
// orders or hides anything.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/hooks/query-core';
import {ALERT_CAP_PATH} from '@/lib/session-controls';
import {useDrawer} from '@/components/ui/Drawer';
import alertFx from '@/components/alerts-global/fx';
import {M, F, REVIEW} from './desk-core';
import {useDeskChartOpen} from './DeskChart';
import {DESK_KEY} from './useDeskReads';
import {useDeskLive} from './DeskLive';
import ReviewBlocks from './ReviewBlocks';
import styles from './Review.module.css';

const API = M.API_BASE;
const poll = (key, url, ms, extra = {}) => ({queryKey: [DESK_KEY, 'review', key, url], queryFn: () => getJson(url), refetchInterval: ms, refetchIntervalInBackground: false, refetchOnWindowFocus: false, retry: false, ...extra});
const failText = e => (e ? e.message || 'network' : '');

function Status({text}) { return text ? <p className={styles.note} role="status">{text}</p> : null; }
function DateTools({value, onChange, onRefresh, children}) {
  return <div className={styles.tools}><label>Session <input type="date" aria-label="Session date" value={value} onChange={e => onChange(e.target.value)} /></label>
    <button type="button" className="ui-btn" onClick={onRefresh}>Refresh</button>{children}</div>;
}

function Summary() {
  const live = useDeskLive();
  const outcomes = useQuery(poll('outcomes', `${API}/session-outcomes`, 60000));
  const closed = useQuery(poll('closed', `${API}/personal/closed`, 30000));
  const r = live.reads;
  const src = {monitor: r.monitor, outcomes: outcomes.data ?? null, closed: closed.data && closed.data.available !== false ? closed.data : null, budget: r.budget, limits: r.limits || {}, riskDay: r.riskDay};
  const sm = M.dailySummary(src, r.dayPolicy, live.now, alertFx.rankOf);
  const v = REVIEW.summaryView(sm, F.todayIst());
  return <><Status text={v.status} /><ReviewBlocks blocks={v.blocks} /></>;
}

function Outcomes() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('outcomes-day', `${API}/session-outcomes?date=${encodeURIComponent(day || F.todayIst())}`, 30000));
  const v = q.data ? REVIEW.outcomesView(q.data, day) : null;
  return <>
    <DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()}><a className={styles.link} href="/paper-ledger">Paper ledger ↗</a></DateTools>
    <Status text={q.error ? REVIEW.outcomesFail(q.error) : v ? v.status : ''} />
    {v ? <ReviewBlocks blocks={v.blocks} /> : null}
  </>;
}

function Quiet() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('quiet', `${API}/ideas/why-quiet?session=${encodeURIComponent(day || F.todayIst())}`, 60000));
  const v = q.data ? REVIEW.quietView(q.data, day) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()} />
    <Status text={q.error ? REVIEW.quietFail(q.error) : v ? v.status : ''} />{v ? <ReviewBlocks blocks={v.blocks} /> : null}</>;
}

function Flaws() {
  const [weeks, setWeeks] = useState(1);
  // read when the section opens, when the span changes or on Refresh (no polling), as the old Desk
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'flaws', weeks], queryFn: () => getJson(`${API}/alert-review/board?weeks=${weeks}`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const v = q.data ? REVIEW.flawsView(q.data) : null;
  return <>
    <div className={styles.tools}><span>Span</span>{[1, 2, 4].map(w => <button key={w} type="button" className="ui-btn" data-weeks={w} aria-pressed={weeks === w} title={`Review the last ${w} week(s)`} onClick={() => setWeeks(w)}>{`${w} week${w > 1 ? 's' : ''}`}</button>)}
      <button type="button" className="ui-btn" title="Read the review again" onClick={() => q.refetch()}>Refresh</button>
      <span role="status">{q.isFetching ? 'Loading…' : v ? v.status : ''}</span></div>
    {q.error ? <p className={styles.empty}>{`The alert review could not be read (${failText(q.error)}).`}</p> : v ? <ReviewBlocks blocks={v.blocks} /> : null}
  </>;
}

function Alerts() {
  const day = F.todayIst();
  const q = useQuery(poll('alerts', `${API}/alerts/history?date=${encodeURIComponent(day)}`, 60000));
  const cap = useQuery(poll('alert-cap', ALERT_CAP_PATH, 300000));
  const v = q.data ? REVIEW.alertsView(q.data, cap.data?.value ?? null) : null;
  return <>
    <div className={styles.tools}><a className="ui-btn" href={REVIEW.alertsCsvHref(API, day)} download>Download CSV</a>{v ? <span>{v.capText}</span> : null}</div>
    <Status text={q.error ? `Alert history unavailable (${failText(q.error)}).` : v ? v.status : ''} />
    {v ? <ReviewBlocks blocks={v.blocks} /> : null}
  </>;
}

function Watching() {
  const live = useDeskLive();
  const drawer = useDrawer();
  // a name opens that row's case file on the Desk (the drawer closes, as a KPI drawer's row does)
  return <ReviewBlocks blocks={REVIEW.watchingView(live.desk.reviewRows).blocks} ctx={{select: key => { drawer.close(); live.select(key); }}} />;
}

function Paper() {
  const live = useDeskLive();
  const openChart = useDeskChartOpen(false);
  const [st, setSt] = useState({segment: 'FNO', untracked: false, shorts: false, history: false});
  const ideas = useQuery(poll('paper-ideas', REVIEW.paperIdeasUrl(API, st.untracked), 60000));
  const top = useQuery(poll('paper-top', `${API}/ideas/top?n=10`, 60000));
  const base = {...st, ideas: ideas.data ? ideas.data.items || [] : null, top: top.data ?? null, profiles: new Map(), err: ideas.error ? failText(ideas.error) : null};
  const first = REVIEW.paperView(base, M, live.reads.dayPolicy?.calendar || null, live.now);
  const want = [...new Set(first.symbols)].filter(Boolean).slice(0, 150);
  const prof = useQuery({...poll('paper-profiles', `${API}/ideas/stock-profiles?symbols=${encodeURIComponent(want.join(','))}`, false), enabled: want.length > 0, staleTime: Infinity});
  const profiles = new Map(Object.entries(prof.data?.profiles || {}));
  want.forEach(s => { if (prof.data && !profiles.has(s)) profiles.set(s, null); });
  const v = prof.data ? REVIEW.paperView({...base, profiles}, M, live.reads.dayPolicy?.calendar || null, live.now) : first;
  // the old Desk's openChart row for a paper idea (desk-review.js chartBtn), opened by the Desk's one chart opener
  const chart = c => <button type="button" className="ui-btn" title="Reference only: opens the chart (on demand)" onClick={() => openChart({key: `paper:${c.idea.idea_id}`, kind: 'paper', name: c.name,
    ideaId: c.idea.idea_id, symbol: c.idea.contract?.tradingsymbol || c.idea.symbol, exchange: c.idea.contract ? 'NFO' : 'NSE', segment: c.idea.contract ? 'FNO' : 'STOCK', src: c.idea, test: false})}>{c.text}</button>;
  const toggle = (key, label, title) => <label title={title}><input type="checkbox" checked={st[key]} onChange={e => setSt(s => ({...s, [key]: e.target.checked}))} /> {label}</label>;
  return <>
    <div className={styles.tools}>
      {[['FNO', 'F&O'], ['STOCK', 'Stocks']].map(([id, label]) => <button key={id} type="button" className="ui-btn" aria-pressed={st.segment === id} onClick={() => setSt(s => ({...s, segment: id}))}>{label}</button>)}
      {toggle('untracked', 'Untracked', 'Also show MIA paper ideas not yet sent to the Trade Tracker')}
      {toggle('shorts', 'Short stock ideas', 'SELL ideas on stocks mean short selling (intraday only, unlimited risk if the price rises). Hidden by default.')}
      {toggle('history', 'History', 'Closed, target, stop, expired and invalid-contract ideas, with the reason')}
    </div>
    <ReviewBlocks blocks={v.blocks} ctx={{action: c => (c.action === 'chart' ? chart(c) : null)}} />
  </>;
}

function Indicators({symbol}) {
  const q = useQuery(poll('indicators', `${API}/indicators/${encodeURIComponent(symbol)}`, 15000));
  if (q.error && !q.data) return <p className={styles.empty}>{`No indicator data for ${symbol} (${failText(q.error)}).`}</p>;
  if (!q.data) return <p className={styles.note}>{`Loading indicators for ${symbol}…`}</p>;
  return <ReviewBlocks blocks={REVIEW.indicatorsView(q.data, symbol)} />;
}
function Scanner() {
  const [filter, setFilter] = useState('all');
  const [sym, setSym] = useState(null);
  const q = useQuery(poll('scanner', `${API}/scanner`, 15000));
  const v = q.data ? REVIEW.scannerView(q.data, filter) : null;
  return <>
    <p className={styles.note}>{REVIEW.SCAN_NOTE}</p>
    <Status text={q.error ? REVIEW.scannerFail(q.error) : v ? v.status : ''} />
    <div className={styles.tools}>{REVIEW.SCAN_FILTERS.map(([id, label]) => <button key={id} type="button" className="ui-chip" data-id={id} aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>)}</div>
    {v ? <ReviewBlocks blocks={v.blocks} ctx={{action: c => <button type="button" className="ui-btn" onClick={() => setSym(c.symbol)}>{c.text}</button>}} /> : null}
    {v && v.note ? <p className={styles.note}>{v.note}</p> : null}
    {sym ? <Indicators key={sym} symbol={sym} /> : null}
  </>;
}

function Diagnostics() {
  const eng = useQuery(poll('engine', `${API}/signal-engine`, 30000));
  const obs = useQuery(poll('observed', `${API}/observed-signals`, 30000));
  const engine = eng.data ?? (eng.error ? REVIEW.ENGINE_DOWN : null);
  return <>
    <h3>Signal engine</h3>
    {engine ? <ReviewBlocks blocks={REVIEW.engineView(engine)} /> : null}
    {obs.data || obs.error ? <ReviewBlocks blocks={[{t: 'kv', rows: obs.data ? REVIEW.observedHitRateLines(obs.data) : REVIEW.OBSERVED_FAIL}]} /> : null}
    <h3>Decision engine evidence and audit trail</h3>
    <p className={styles.note}>Not in the new Desk yet: <a href="/orchestrator?desk=old">open the current Desk</a> › Review › Diagnostics.</p>
  </>;
}

function MapSection({onOpen}) {
  return <ReviewBlocks blocks={REVIEW.mapView().blocks} ctx={{open: onOpen}} />;
}

/** The ported sections by id (the others say where they still are). */
export const PORTED = {summary: Summary, outcomes: Outcomes, quiet: Quiet, flaws: Flaws, alerts: Alerts, watching: Watching, paper: Paper, scanner: Scanner, diagnostics: Diagnostics, map: MapSection};
