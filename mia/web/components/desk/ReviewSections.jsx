'use client';
// T-1601: the Review sections of the old Desk (desk-review.js BUILDERS) in the React Desk, on the SAME views
// (desk-review.js summaryView, outcomesView, quietView, flawsView, alertsView, watchingView, paperView, scannerView,
// indicatorsView, engineView, mapView; T-1607: replay*; T-1392: testDayView, entryAlertsView, releaseView, serviceHealthView,
// batchHealthView, servicePerfView, auditView) and the same reads and periods: a section reads only while it is shown (React
// Query; a source the Desk already reads shares its query, so no URL is read twice). Read-only: nothing here approves,
// orders or hides anything.
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useServedSchedule} from '@/hooks/query-core';
import {useMemo, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import PairedChart from '@/components/chart/PairedChart';
import {CHART_INDICATORS} from '@/components/chart/catalogue';
import {paneDrawing} from '@/components/chart/pane-data';
import {useContractQuickView} from '@/components/chart/quick-view-context';
import {useTestMode} from '@/hooks/useTestMode';
import {ALERT_CAP_PATH} from '@/lib/session-controls';
import {useDrawer} from '@/components/ui/Drawer';
import alertFx from '@/components/alerts-global/fx';
import {M, F, REVIEW, deskApi, deskUrl} from './desk-core';
import {useDeskChartOpen} from './DeskChart';
import {DESK_KEY} from './useDeskReads';
import {useDeskLive} from './DeskLive';
import ReviewBlocks from './ReviewBlocks';
import {plainText} from '@/lib/ui-core/plain-words.js';
import styles from './Review.module.css';

// the overlays a pane draws (paneDrawing skips volume and Supertrend), with the catalogue's default on / off
const REPLAY_OVERLAYS = CHART_INDICATORS.filter(d => d.kind === 'overlay' && d.id !== 'volume' && d.id !== 'supertrend');
const poll = (key, url, ms, extra = {}) => ({queryKey: [DESK_KEY, 'review', key, url], queryFn: () => getJson(url), refetchInterval: () => sessionPeriod(ms), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false, ...extra});
const failText = e => (e ? e.message || 'network' : '');

function Status({text}) { return text ? <p className={styles.note} role="status">{text}</p> : null; }
function DateTools({value, onChange, onRefresh, children}) {
  return <div className={styles.tools}><label>Session <input type="date" aria-label="Session date" value={value} onChange={e => onChange(e.target.value)} /></label>
    <button type="button" className="ui-btn" onClick={onRefresh}>Refresh</button>{children}</div>;
}

function Summary() {
  const live = useDeskLive();
  const outcomes = useQuery(poll('outcomes', `${deskApi()}/session-outcomes`, 60000));
  const closed = useQuery(poll('closed', `${deskApi()}/personal/closed`, 30000));
  const r = live.reads;
  const src = {monitor: r.monitor, outcomes: outcomes.data ?? null, closed: closed.data && closed.data.available !== false ? closed.data : null, budget: r.budget, limits: r.limits || {}, riskDay: r.riskDay};
  const sm = M.dailySummary(src, r.dayPolicy, live.now, alertFx.rankOf);
  const v = REVIEW.summaryView(sm, F.todayIst());
  return <><Status text={v.status} /><ReviewBlocks blocks={v.blocks} /></>;
}

function Outcomes() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('outcomes-day', `${deskApi()}/session-outcomes?date=${encodeURIComponent(day || F.todayIst())}`, 30000));
  const v = q.data ? REVIEW.outcomesView(q.data, day) : null;
  return <>
    <DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()}><a className={styles.link} href="/paper-ledger">Paper ledger ↗</a></DateTools>
    <Status text={q.error ? REVIEW.outcomesFail(q.error) : v ? v.status : ''} />
    {v ? <ReviewBlocks blocks={v.blocks} /> : null}
  </>;
}

function Quiet() {
  const [day, setDay] = useState(F.todayIst());
  const q = useQuery(poll('quiet', `${deskApi()}/ideas/why-quiet?session=${encodeURIComponent(day || F.todayIst())}`, 60000));
  const v = q.data ? REVIEW.quietView(q.data, day) : null;
  return <><DateTools value={day} onChange={setDay} onRefresh={() => q.refetch()} />
    <Status text={q.error ? REVIEW.quietFail(q.error) : v ? v.status : ''} />{v ? <ReviewBlocks blocks={v.blocks} /> : null}</>;
}

function Flaws() {
  const [weeks, setWeeks] = useState(1);
  // read when the section opens, when the span changes or on Refresh (no polling), as the old Desk
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'flaws', weeks], queryFn: () => getJson(`${deskApi()}/alert-review/board?weeks=${weeks}`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const v = q.data ? REVIEW.flawsView(q.data) : null;
  return <>
    <div className={styles.tools}><span>Span</span>{[1, 2, 4].map(w => <button key={w} type="button" className="ui-btn" data-weeks={w} aria-pressed={weeks === w} title={`Review the last ${w} week(s)`} onClick={() => setWeeks(w)}>{`${w} week${w > 1 ? 's' : ''}`}</button>)}
      <button type="button" className="ui-btn" title="Read the review again" onClick={() => q.refetch()}>Refresh</button>
      <span role="status">{q.isFetching ? 'Loading…' : v ? v.status : ''}</span></div>
    {q.error ? <p className={styles.empty}>{`The alert review could not be read (${failText(q.error)}).`}</p> : v ? <ReviewBlocks blocks={v.blocks} /> : null}
  </>;
}

// T-1850: the alert candidates waiting for your decision (cards; Approve disabled with its reason; Reject with a reason).
// The POST goes through the app's write proxy (service token server-side, T-1190), as every write of the Desk.
function Candidates() {
  const live = useDeskLive();
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'alert-candidates'], queryFn: () => getJson(`${deskApi()}/alert-review/candidates`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const [why, setWhy] = useState({});
  const [said, setSaid] = useState({});
  const v = q.data ? REVIEW.candidatesView(q.data) : null;
  const decide = async (id, decision) => {
    const reason = String(why[id] || '').trim();
    if (!reason || live.readOnly) return;
    try {
      const r = await fetch(`${deskApi()}/alert-review/decisions`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({evaluation_id: id, decision, reason})});
      let d = {}; try { d = await r.json(); } catch { /* empty */ }
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      setSaid(s => ({...s, [id]: REVIEW.CANDIDATE_TEXT.saved(decision)}));
      q.refetch();
    } catch (e) { setSaid(s => ({...s, [id]: REVIEW.CANDIDATE_TEXT.failed(e.message)})); }
  };
  return <div data-testid="alert-candidates">
    <p className={styles.note}><span className="ui-chip" data-tone="info">{v ? v.status : 'REPLAY / SIMULATED'}</span></p>
    {q.error ? <p className={styles.empty}>{`The candidates could not be read (${failText(q.error)}).`}</p> : null}
    {v && v.empty ? <p className={styles.empty}>{v.empty}</p> : null}
    {v ? v.cards.map(c => <article key={c.id} className="ui-card" data-testid="alert-candidate" data-id={c.id}>
      <h4 title={plainText(c.title) !== c.title ? c.title : undefined}>{plainText(c.title)}</h4>   {/* T-1850: the parameter in words, the raw name in the tooltip */}
      <ReviewBlocks blocks={[{t: 'kv', rows: c.lines}]} />
      <div className={styles.tools}>
        <label>Why <input type="text" aria-label="Why" placeholder={REVIEW.CANDIDATE_TEXT.reason} value={why[c.id] || ''} onChange={e => setWhy(w => ({...w, [c.id]: e.target.value}))} /></label>
        <button type="button" className="ui-btn" data-testid="candidate-approve" disabled={c.approve.disabled || live.readOnly} title={plainText(c.approve.title)} onClick={() => decide(c.id, 'APPROVE')}>Approve</button>
        <button type="button" className="ui-btn" data-testid="candidate-reject" disabled={live.readOnly || !String(why[c.id] || '').trim()} onClick={() => decide(c.id, 'REJECT')}>Reject</button>
      </div>
      {c.approve.disabled ? <p className={styles.note} data-testid="candidate-why-not" title={c.approve.title}>{`Approve: ${plainText(c.approve.title)}`}</p> : null}
      <Status text={said[c.id] || ''} />
    </article>) : null}
    {v && v.note ? <p className={styles.note}>{v.note}</p> : null}
  </div>;
}

function Alerts() {
  const day = F.todayIst();
  const q = useQuery(poll('alerts', `${deskApi()}/alerts/history?date=${encodeURIComponent(day)}`, 60000));
  const cap = useQuery(poll('alert-cap', deskUrl(ALERT_CAP_PATH), 300000));
  const v = q.data ? REVIEW.alertsView(q.data, cap.data?.value ?? null) : null;
  return <>
    <div className={styles.tools}><a className="ui-btn" href={REVIEW.alertsCsvHref(deskApi(), day)} download>Download CSV</a>{v ? <span>{v.capText}</span> : null}</div>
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
  const ideas = useQuery(poll('paper-ideas', REVIEW.paperIdeasUrl(deskApi(), st.untracked), 60000));
  const top = useQuery(poll('paper-top', `${deskApi()}/ideas/top?n=10`, 60000));
  const base = {...st, ideas: ideas.data ? ideas.data.items || [] : null, top: top.data ?? null, profiles: new Map(), err: ideas.error ? failText(ideas.error) : null};
  const first = REVIEW.paperView(base, M, live.reads.sessionDays || null, live.now);
  const want = [...new Set(first.symbols)].filter(Boolean).slice(0, 150);
  const prof = useQuery({...poll('paper-profiles', `${deskApi()}/ideas/stock-profiles?symbols=${encodeURIComponent(want.join(','))}`, false), enabled: want.length > 0, staleTime: Infinity});
  const profiles = new Map(Object.entries(prof.data?.profiles || {}));
  want.forEach(s => { if (prof.data && !profiles.has(s)) profiles.set(s, null); });
  const v = prof.data ? REVIEW.paperView({...base, profiles}, M, live.reads.sessionDays || null, live.now) : first;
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
  const q = useQuery(poll('indicators', `${deskApi()}/indicators/${encodeURIComponent(symbol)}`, 15000));
  if (q.error && !q.data) return <p className={styles.empty}>{`No indicator data for ${symbol} (${failText(q.error)}).`}</p>;
  if (!q.data) return <p className={styles.note}>{`Loading indicators for ${symbol}…`}</p>;
  return <ReviewBlocks blocks={REVIEW.indicatorsView(q.data, symbol)} />;
}
function Scanner() {
  const [filter, setFilter] = useState('all');
  const [sym, setSym] = useState(null);
  const q = useQuery(poll('scanner', `${deskApi()}/scanner`, 15000));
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
  const eng = useQuery(poll('engine', `${deskApi()}/signal-engine`, 30000));
  const obs = useQuery(poll('observed', `${deskApi()}/observed-signals`, 30000));
  const audit = useQuery(poll('audit', `${deskApi()}/history?limit=20`, 30000));   // T-1607: the decision audit trail, its own read
  const engine = eng.data ?? (eng.error ? REVIEW.ENGINE_DOWN : null);
  return <>
    <h3>Signal engine</h3>
    {engine ? <ReviewBlocks blocks={REVIEW.engineView(engine)} /> : null}
    {obs.data || obs.error ? <ReviewBlocks blocks={[{t: 'kv', rows: obs.data ? REVIEW.observedHitRateLines(obs.data) : REVIEW.OBSERVED_FAIL}]} /> : null}
    {audit.data || audit.error ? <ReviewBlocks blocks={REVIEW.auditView(audit.data ?? null)} /> : null}
  </>;
}

// T-1392: Test a day (the one runner): pick a recorded day, run it (POST /test-day/runs: the jobs worker runs it in a
// sandbox at speed), read the runs and their facts (GET /test-day/runs, re-read while one waits or runs), then show a
// finished run on the desk, where the TEST time slider steps through its queue. Disabled with its reason while TEST is
// off (the live session), inside the change freeze or while a run waits; never forwarded, never approvable.
function TestADay() {
  const live = useDeskLive();
  const {status} = useTestMode();
  const [picked, setPicked] = useState('');
  const [state, setState] = useState('');
  const [busy, setBusy] = useState(false);
  const runs = useQuery({queryKey: [DESK_KEY, 'review', 'test-day'], retry: false, refetchOnWindowFocus: false,
    queryFn: () => getJson(`${deskApi()}/test-day/runs`),
    refetchInterval: q => ((q.state.data?.runs || []).some(r => r.state === 'QUEUED' || r.state === 'RUNNING') ? 15000 : false)});
  const v = REVIEW.testDayView(runs.data ?? null, status ?? null, live.readOnly);
  const day = picked || v.days[0] || '';
  const run = async () => {
    if (busy || v.run.disabled || !day) return;
    setBusy(true); setState('');
    try {
      const r = await fetch(`${deskApi()}/test-day/runs`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session: day})});
      let d = {}; try { d = await r.json(); } catch { /* empty */ }
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      setState(REVIEW.TEST_DAY_TEXT.queued);
      runs.refetch();
    } catch (e) { setState(REVIEW.TEST_DAY_TEXT.failed(e.message)); } finally { setBusy(false); }
  };
  return <>
    <ReviewBlocks blocks={v.blocks} />
    {runs.error ? <Status text={REVIEW.TEST_DAY_TEXT.unavailable(failText(runs.error))} /> : null}
    <div className={styles.tools}>
      <label>Recorded day <select aria-label="Recorded day" value={day} onChange={e => setPicked(e.target.value)} disabled={!v.days.length}>
        {v.days.map(d => <option key={d} value={d}>{d}</option>)}</select></label>
      <button type="button" className="ui-btn" data-testid="test-day-run" disabled={busy || v.run.disabled || !day} title={v.run.title} onClick={run}>▶ Run this day</button>
    </div>
    {v.run.disabled && v.run.title ? <p className={styles.note} data-testid="test-day-why">{v.run.title}</p> : null}
    <Status text={state} />
    {v.rows.length ? <ul className={styles.list} data-testid="test-day-runs">{v.rows.map(r => <li key={r.id} data-state={r.state}>
      <span>{r.text}</span>{' '}
      {r.canShow ? <button type="button" className="ui-btn" data-testid="test-day-show" onClick={() => live.showTestRun(r)}>Show on the desk</button> : null}
    </li>)}</ul> : null}
  </>;
}

// T-1607: Day replay (the old Desk's replay panel): a recorded NIFTY session from Kite candles against the recorded
// decisions, on the app's one paired chart (one pane), the replay time slider and the timeframe; nothing loads by itself
function DayReplay({now}) {
  // the session before today from the shell's served exchange days (holidays, special sessions); a pick by the trader wins
  const days = useServedSchedule()?.session_days?.days || null;
  const [picked, setDay] = useState(null);
  const day = picked ?? REVIEW.replayDefaultDate(now, days);
  const [tf, setTf] = useState(5);
  const [pos, setPos] = useState(0);
  const [st, setSt] = useState({text: REVIEW.REPLAY_TEXT.start, box: '', report: null, busy: false});
  const load = async () => {
    if (!day || st.busy) return;
    setSt({text: REVIEW.REPLAY_TEXT.loading, box: '', report: null, busy: true});
    try {
      const r = await fetch(`${deskApi()}/replay/kite`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session_date: day})});
      let d = {}; try { d = await r.json(); } catch { /* empty */ }
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      if (!Array.isArray(d.timeline)) throw new Error(REVIEW.REPLAY_TEXT.noTimeline);
      if (!d.timeline.length) { setSt({text: REVIEW.REPLAY_TEXT.empty(day), box: REVIEW.REPLAY_TEXT.emptyBox(day), report: null, busy: false}); return; }
      setPos(d.timeline.length - 1);
      setSt({text: REVIEW.replaySummary(d, day), box: '', report: d, busy: false});
    } catch (e) { setSt({text: REVIEW.REPLAY_TEXT.fail(e.message), box: REVIEW.REPLAY_TEXT.failBox(e.message), report: null, busy: false}); }
  };
  const report = st.report;
  const bars = useMemo(() => (report ? REVIEW.replayBars(report.timeline, pos, tf) : []), [report, pos, tf]);
  // T-1645: the old replay chart's indicator overlays (dashboard.js MIA_OVERLAYS), from the app's one indicator catalogue
  // and pane rules (components/chart/catalogue.js, pane-data.js paneDrawing), computed on the replayed bars only
  const [indOn, setIndOn] = useState(() => Object.fromEntries(REPLAY_OVERLAYS.map(d => [d.id, d.on])));
  const overlays = useMemo(() => paneDrawing(bars, null, {indOn, index: true}).overlays, [bars, indOn]);
  const download = () => {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type: 'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = `nifty-replay-${report.session_date}.json`; a.click(); URL.revokeObjectURL(url);
  };
  return <>
    <p className={styles.note}>NIFTY day replay: closed 5-minute candles against the recorded decisions. Underlying diagnostics only; option trade eligibility requires historical evidence.</p>
    <div className={styles.tools}>
      <label>Session date <input type="date" aria-label="Session date" value={day} onChange={e => setDay(e.target.value)} /></label>
      <button type="button" className="ui-btn" data-testid="replay-load" disabled={st.busy} onClick={load}>Load session from Kite</button>
      <label>Chart timeframe <select aria-label="Chart timeframe" value={tf} onChange={e => setTf(Number(e.target.value))}>
        {REVIEW.REPLAY_TFS.map(([m, label]) => <option key={m} value={m}>{label}</option>)}</select></label>
      <button type="button" className="ui-btn" disabled={!report} onClick={download}>Download report</button>
    </div>
    <p className={styles.note} role="status" data-testid="replay-summary">{st.text}</p>
    {st.box ? <p className={styles.empty} data-testid="replay-empty">{st.box}</p> : null}
    {report ? <>
      <label className={styles.tools}>Replay time <input type="range" aria-label="Replay time" min={0} max={Math.max(report.timeline.length - 1, 0)} value={pos} onChange={e => setPos(Number(e.target.value))} /></label>
      <div className={styles.tools} role="group" aria-label="Chart overlays" data-testid="replay-overlays">
        {REPLAY_OVERLAYS.map(d => <label key={d.id}><input type="checkbox" checked={Boolean(indOn[d.id])} data-overlay={d.id}
          onChange={e => setIndOn(o => ({...o, [d.id]: e.target.checked}))} /> {d.label}</label>)}
      </div>
      <PairedChart pair={{mode: 'single', single: {symbol: 'NIFTY 50', exchange: 'NSE', label: 'NIFTY', index: true}}} range="1D" timeframe={tf === 5 ? '5minute' : tf === 15 ? '15minute' : '60minute'}
        compact paneHeight={300} testId="replay-chart" panes={{single: {key: `replay:${report.session_date}:${tf}`, closed: bars, candles: bars, lines: [], overlays, title: '', label: `NIFTY ${report.session_date}`, emptyText: 'No candles.'}}} />
      <p className={styles.note} style={{whiteSpace: 'pre-wrap'}} data-testid="replay-detail">{REVIEW.replayDetail(report.timeline[pos])}</p>
    </> : null}
  </>;
}

// T-1607: Markets › the option-alert workspace (the old Desk's entry panels): today's entry alerts with their contract
// and levels; each opens the app's one Contract quick view (reference chart). The manual watch charts are the Charts page.
function Markets() {
  const qv = useContractQuickView();
  const q = useQuery(poll('entries', `${deskApi()}/history/latest?limit=50`, 30000));
  const v = q.data ? REVIEW.entryAlertsView(q.data) : q.error ? REVIEW.entryAlertsView(null) : null;
  return <>
    <p className={styles.note}>WATCH ONLY: a watched chart is never a trade approval. Manual watch charts for an index, a stock or a listed contract: <a className={styles.link} href="/chart">open Charts</a>.</p>
    <h3>Option-alert workspace</h3>
    <Status text={v ? v.status : 'Checking entry alerts…'} />
    {v ? v.rows.map(r => <section key={r.id} className={styles.item} data-testid="entry-alert" data-id={r.id}>
      <h4>{r.title}</h4><p className={styles.note}>{r.line}</p>
      {r.contract ? <button type="button" className="ui-btn" title="Contract quick view: chart, price and the levels (reference only)"
        onClick={() => qv.open(r.contract)}>Quick view</button>
        : <p className={styles.note}>This alert has no immutable selected-contract evidence. Option charts are blocked.</p>}
    </section>) : null}
  </>;
}

// T-1607: Operations (the old Desk's copies of release-ui.js, the health bar and operations.js, now one view each)
function Operations() {
  const live = useDeskLive();
  const OPS = deskUrl('/api/operations');
  const rel = useQuery(poll('release', `${deskApi()}/release`, 60000));
  const health = useQuery(poll('health', `${deskApi()}/health`, 30000));
  const batch = useQuery(poll('batch-health', `${deskApi()}/batch-health`, 60000));
  const summary = useQuery(poll('ops-summary', `${OPS}/summary`, 15000));
  const events = useQuery(poll('ops-events', `${OPS}/events`, 15000));
  const [state, setState] = useState('');
  const [busy, setBusy] = useState(false);
  const runBatch = async () => {
    if (busy || live.readOnly) return;
    setBusy(true); setState(REVIEW.OPS_BATCH.running);
    try { await fetch(`${OPS}/batch`, {method: 'POST'}); setState(''); summary.refetch(); events.refetch(); }
    catch (e) { setState(`${REVIEW.OPS_BATCH.label} failed: ${e.message}`); } finally { setBusy(false); }
  };
  return <>
    {rel.data || rel.error ? <ReviewBlocks blocks={REVIEW.releaseView(rel.data ?? null)} /> : null}
    {health.data || health.error ? <ReviewBlocks blocks={REVIEW.serviceHealthView(health.data ?? null)} /> : null}
    {batch.data || batch.error ? <ReviewBlocks blocks={REVIEW.batchHealthView(batch.data ?? null, batch.error ? failText(batch.error) : null)} /> : null}
    {summary.data || summary.error ? <ReviewBlocks blocks={REVIEW.servicePerfView(summary.data ?? null, events.data ?? null, summary.error ? failText(summary.error) : null)} /> : null}
    <div className={styles.tools}><button type="button" className="ui-btn" data-testid="ops-batch" disabled={busy || live.readOnly}
      title={live.readOnly ? REVIEW.OPS_BATCH.readOnly : 'Measures every service once (probes, RAM, CPU, request timings)'} onClick={runBatch}>{REVIEW.OPS_BATCH.label}</button></div>
    <Status text={state} />
  </>;
}

function MapSection({onOpen}) {
  return <ReviewBlocks blocks={REVIEW.mapView().blocks} ctx={{open: onOpen}} />;
}

/** The Review sections by id (closed trades and the day review are ReviewDrawer's own). */
export const PORTED = {summary: Summary, outcomes: Outcomes, quiet: Quiet, flaws: Flaws, alerts: Alerts, watching: Watching, paper: Paper, scanner: Scanner, diagnostics: Diagnostics, map: MapSection,
  candidates: Candidates, test: TestADay, replay: DayReplay, markets: Markets, operations: Operations};   // T-1607: every Review section
