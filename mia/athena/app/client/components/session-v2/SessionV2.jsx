'use client';
// T-396 Session and checks (behind ?session=v2). The morning routine first: ordered checks read from the system, each
// with its time, a "why?", what stops today on a FAIL and the fix path. Then the risk settings (read-only, T-400), notes
// for the evening review and an honest controls table. This page owns readiness PASS/FAIL; other pages link here.
// Decides nothing and never places, modifies or cancels an order. LAN phones are read-only: no write control renders
// there (and none renders until this browser is confirmed to be the PC itself).
import Link from 'next/link';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {addSessionNote, addSessionScreenshot, confirmSessionStep, getBatchHealth, getSessionNotes, getSessionToday, loadFnoBanList} from '@/lib/api-client';
import {athenaBaseUrl, isLoopbackHostname, orchestratorBaseUrl} from '@/lib/backend-transport';
import {istClock} from '@/lib/ist-format';
import {loadSettingsOverview} from '@/lib/settings-overview';
import {ALERT_CAP_PATH, alertCapBody} from '@/lib/session-controls';
import {useNow, usePoll} from '../dashboard-v2/useDashV2';
import {
  buildChecks, controlRows, nseDate, phoneRiskLine, READ_STEPS, readiness, readMark, riskForPhone, riskRows, routineAt,
  validateBanPaste,
} from './model';
import {GLOSSARY, LEARN, readLearn, TOUR, writeLearn} from './teaching';
import styles from './SessionV2.module.css';

/** Every read path this page uses (all existing GET routes; tests assert the list). */
export const READ_PATHS = Object.freeze({
  kite: '/broker/kite/status (Athena)',
  batchHealth: '/api/orchestrator/batch-health',
  banList: '/api/orchestrator/ban-list',
  banState: '/api/orchestrator/ban-list/state',
  contractFacts: '/api/orchestrator/contract-facts',
  premarketPlan: '/api/orchestrator/premarket-plan',
  indices: '/api/market/indices',
  chainSnapshots: '/api/market-insight/snapshots/status?date=<IST session date>',
  riskBudget: '/api/orchestrator/risk-budget',
  riskDay: '/api/orchestrator/risk-day (PC only)',
  sessionToday: '/session/today (Athena)',
  notes: '/session/notes (Athena)',
  settings: '/api/orchestrator/settings-overview',
  testMode: '/api/orchestrator/test-mode',
  engine: '/api/orchestrator/signal-engine',
  alertCap: ALERT_CAP_PATH,
});

async function getJson(url, ms = 8000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ms);
  try {
    const response = await fetch(url, {cache: 'no-store', signal: controller.signal});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body?.detail ? String(body.detail) : `HTTP ${response.status}`);
    return body;
  } catch (error) {
    throw new Error(error?.name === 'AbortError' ? 'timed out' : error?.message || 'unreachable');
  } finally { clearTimeout(timer); }
}
const orch = path => getJson(`${orchestratorBaseUrl()}${path}`);

/** T-396 "Retry NSE fetch": the one write this check makes. The Orchestrator does ONE request to NSE (10 s timeout) and
 *  refuses a retry within a minute of the last attempt (429); the reply carries the attempt and the new state. */
export const BAN_FETCH_PATH = '/api/orchestrator/ban-list/fetch';
export async function retryBanFetch(post = fetch) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30_000);
  try {
    const response = await post(`${orchestratorBaseUrl()}${BAN_FETCH_PATH}`, {method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json'}, body: '{}', signal: controller.signal});
    const body = await response.json().catch(() => null);
    if (!response.ok) throw new Error(`NSE fetch not run: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
    return body;
  } catch (error) {
    throw new Error(error?.name === 'AbortError' ? 'NSE fetch: no answer from the Orchestrator in 30 s' : error?.message || 'NSE fetch failed');
  } finally { clearTimeout(timer); }
}
/** The status line after a retry: what NSE answered, in the check's own words. */
export function banFetchMessage(body) {
  const a = body?.attempt;
  if (!a) return 'NSE fetch: no attempt recorded';
  if (a.status !== 'OK') return `NSE fetch FAILED: ${a.error || 'unknown error'} · paste is the fallback`;
  const today = body?.state?.today;
  const names = Number.isFinite(a.count) ? `${a.count} name${a.count === 1 ? '' : 's'}` : 'names UNAVAILABLE';
  return a.file_trade_date && today && a.file_trade_date !== today
    ? `NSE answered, but the file is for trade date ${nseDate(a.file_trade_date)}, not today (${nseDate(today)}) · check still FAILS`
    : `NSE fo_secban.csv loaded · Securities in Ban For Trade Date ${nseDate(a.file_trade_date)} · ${names}`;
}
const NOTE_CATEGORIES = ['observation', 'rule / mistake', 'price', 'alert', 'ai', 'system', 'other'];
const RULE_PREFIX = '[rule / mistake] ';

/** Body for Athena POST /session/notes: its categories are fixed, so "rule / mistake" is saved as "other" with a prefix. */
export function noteBody(category, symbol, text) {
  const sym = String(symbol || '').trim().toUpperCase().slice(0, 40);
  const body = `${category === 'rule / mistake' ? RULE_PREFIX : ''}${sym ? `${sym} · ` : ''}${String(text || '').trim()}`;
  return {category: category === 'rule / mistake' ? 'other' : category, text: body};
}
export function noteView(n) {
  const text = String(n?.text || '');
  const rule = text.startsWith(RULE_PREFIX);
  return {time: istClock(n?.recorded_at) || '', category: rule ? 'rule / mistake' : n?.category || '', text: rule ? text.slice(RULE_PREFIX.length) : text};
}

export default function SessionV2({config}) {
  const now = useNow(1000);
  const routine = routineAt(config, now);
  const [viewer, setViewer] = useState(null);   // null until known: treated as the phone (read-only)
  useEffect(() => setViewer(isLoopbackHostname(window.location.hostname) ? 'pc' : 'phone'), []);
  const phone = viewer !== 'pc';
  const [learn, setLearn] = useState(false);
  useEffect(() => setLearn(readLearn()), []);
  const [message, setMessage] = useState('');

  const kiteRole = config?.machine?.role === 'dev';
  const kite = usePoll(useCallback(() => getJson(`${athenaBaseUrl()}/broker/kite/status`), []), 60_000, !kiteRole);
  const health = usePoll(useCallback(() => getBatchHealth(), []), 60_000);
  const banList = usePoll(useCallback(() => orch('/api/orchestrator/ban-list'), []), 60_000);
  const banState = usePoll(useCallback(() => orch(READ_PATHS.banState), []), 60_000);
  const facts = usePoll(useCallback(() => orch('/api/orchestrator/contract-facts'), []), 300_000);
  const plan = usePoll(useCallback(() => getJson(`${orchestratorBaseUrl()}/api/orchestrator/premarket-plan`, 12_000), []), 300_000);
  const indices = usePoll(useCallback(() => orch('/api/market/indices'), []), 60_000);
  const chainSnapshots = usePoll(useCallback(() => getJson(`/api/market-insight/snapshots/status?date=${routine.date}`), [routine.date]), 60_000);
  const risk = usePoll(useCallback(async () => {
    const body = await orch('/api/orchestrator/risk-budget');
    return viewer === 'pc' ? body : riskForPhone(body);   // no rupee figure enters state on the phone
  }, [viewer]), 60_000, viewer !== null);
  const riskDay = usePoll(useCallback(() => orch('/api/orchestrator/risk-day'), []), 60_000, viewer === 'pc');
  const today = usePoll(useCallback(() => getSessionToday(), []), 60_000);
  const notes = usePoll(useCallback(() => getSessionNotes(), []), 60_000);
  const settings = usePoll(useCallback(() => loadSettingsOverview(), []), 300_000);
  const testMode = usePoll(useCallback(() => orch('/api/orchestrator/test-mode'), []), 300_000);
  const engine = usePoll(useCallback(() => orch('/api/orchestrator/signal-engine'), []), 300_000);
  const cap = usePoll(useCallback(() => orch(ALERT_CAP_PATH), []), 300_000);

  const iso = v => (v ? new Date(v).toISOString() : null);
  const checks = buildChecks({
    config, routine, now,
    kite: kite.data, kiteError: kite.error, kiteAt: iso(kite.at),
    health: health.data, healthError: health.error, banList: banList.data, banError: banList.error,
    banState: banState.data, banStateError: banState.error, banAt: iso(banState.at || banList.at || health.at),
    contractFacts: facts.data, contractFactsError: facts.error, plan: plan.data, planError: plan.error,
    indices: indices.data, indicesError: indices.error,
    chainSnapshots: chainSnapshots.data, chainSnapshotsError: chainSnapshots.error,
    risk: risk.data, riskError: risk.error, riskAt: iso(risk.at),
    sessionToday: today.data, sessionTodayError: today.error, sessionTodayAt: iso(today.at),
    readAt: iso(facts.at),
  });
  const ready = readiness(checks, routine);
  const controls = controlRows({overview: settings.data, today: today.data, testMode: testMode.data, engine: engine.data, batch: health.data,
    remoteViewer: viewer === null ? null : viewer === 'phone', alertCap: cap.error ? null : cap.data ?? undefined}, {phone});
  const cashCheck = checks.find(c => c.id === 'risk');

  async function act(fn, ok) {
    try { await fn(); setMessage(ok); } catch (e) { setMessage(e instanceof Error ? e.message : 'Not saved'); }
  }
  const handlers = phone ? {} : {
    readAll: () => act(async () => { for (const step of READ_STEPS) await confirmSessionStep(step, 'T-396: I read the checks'); await today.reload(); }, 'Recorded: you read the checks (nothing in the system changed)'),
    retry: async id => {
      if (id !== 'ban') return act(async () => { await today.reload(); }, 'Checks re-read');
      setMessage('Fetching NSE fo_secban.csv (one request, up to 10 s)…');
      try { const body = await retryBanFetch(); setMessage(banFetchMessage(body)); }
      catch (e) { setMessage(e instanceof Error ? e.message : 'NSE fetch failed'); }
      await Promise.all([banState.reload(), health.reload(), banList.reload()]);
    },
    pasteBan: async text => {
      const v = validateBanPaste(text, routine.date);
      if (!v.ok) return v;
      try { const r = await loadFnoBanList(v.payload); await Promise.all([banState.reload(), health.reload(), banList.reload()]); return {ok: true, message: `Loaded ${r?.set ?? v.payload.symbols.length} name(s) for ${nseDate(v.payload.as_of)} (source MANUAL)`}; }
      catch (e) { return {ok: false, error: e instanceof Error ? e.message : 'The Orchestrator refused the list'}; }
    },
    saveNote: (category, symbol, text) => act(async () => { const b = noteBody(category, symbol, text); await addSessionNote(b.text, b.category); await notes.reload(); }, 'Note saved'),
    saveShot: payload => act(async () => { const r = await addSessionScreenshot(payload); setMessage(r?.duplicate ? 'Already saved earlier (same image)' : `Screenshot saved (${r?.sha256_prefix || ''})`); await today.reload(); }, 'Screenshot saved'),
    saveCap: value => act(async () => {
      const response = await fetch(`${orchestratorBaseUrl()}${ALERT_CAP_PATH}`, {method: 'POST', cache: 'no-store', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(alertCapBody(value))});
      const body = await response.json().catch(() => null);
      if (!response.ok) throw new Error(`Alerts per day not changed: ${typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`}`);
      await cap.reload();
    }, 'Alerts per day saved (display only: nothing approved, sent or ordered)'),
  };

  return <SessionView
    routine={routine} machine={config?.machine} checks={checks} ready={ready} readMark={readMark(today.data)} phone={phone}
    risk={phone ? null : riskRows(risk.data, riskDay.data, {riskError: risk.error, dayError: riskDay.error, routine})}
    phoneRisk={phoneRiskLine(cashCheck)} controls={controls}
    notes={(notes.data?.items || []).slice().reverse().slice(0, 20).map(noteView)} notesError={notes.error && !notes.data ? notes.error : ''}
    screenshots={today.data?.screenshots} learn={learn} onLearn={() => { setLearn(v => { writeLearn(!v); return !v; }); }}
    message={message} handlers={handlers} />;
}

const TONE = {PASS: 'ok', WARN: 'action', FAIL: 'critical', UNAVAILABLE: 'critical', UNKNOWN: 'mute', 'N/A': 'action'};

function Check({c, learn, phone, handlers, today}) {
  const [why, setWhy] = useState(false);
  const [paste, setPaste] = useState(false);
  const [text, setText] = useState('');
  const [result, setResult] = useState(null);
  const bad = c.state === 'FAIL' || c.state === 'UNAVAILABLE' || c.state === 'WARN';   // WARN: amber, still says why
  const action = c.action && !(phone && (c.action.pcOnly || c.action.kind === 'retry')) ? c.action : null;
  return <li className={styles.check} data-check={c.id} data-state={c.state}>
    <span className={styles.tag} data-tone={TONE[c.state]}>{c.state}</span>
    <div className={styles.checkBody}>
      <b>{c.title}</b>
      <small>{c.detail}</small>
      {c.lines.length ? <ul className={styles.lines}>{c.lines.map((l, i) => <li key={i}>{l}</li>)}</ul> : null}
      {bad && c.consequence ? <small className={c.state === 'WARN' ? styles.consWarn : styles.cons}>Today: {c.consequence}</small> : null}
      {bad && c.fix ? <small>Fix: {c.fix}</small> : null}
      {learn && LEARN[c.id] ? <p className={styles.learn} role="note"><b>Learn</b> {LEARN[c.id]}</p> : null}
      {why ? <p className={styles.whyText}>{c.why}</p> : null}
      {paste && !phone ? <form className={styles.paste} onSubmit={async e => { e.preventDefault(); const r = await handlers.pasteBan(text); setResult(r); if (r.ok) { setText(''); setPaste(false); } }}>
        <label htmlFor="ban-paste">Paste the text of NSE fo_secban.csv. It must name today&apos;s trade date ({nseDate(today)}); any other date is refused.</label>
        <textarea id="ban-paste" rows={3} value={text} onChange={e => setText(e.target.value)} placeholder={`Securities in Ban For Trade Date ${nseDate(today)}:`} />
        <button type="submit" className={styles.btn}>Load pasted list</button>
      </form> : null}
      {result ? <p role={result.ok ? 'status' : 'alert'} className={result.ok ? styles.ok : styles.cons}>{result.ok ? result.message : result.error}</p> : null}
    </div>
    <div className={styles.acts}>
      <button type="button" className={styles.why} aria-expanded={why} onClick={() => setWhy(v => !v)}>why?</button>
      {action?.kind === 'link' ? <Link className={styles.btn} href={action.href}>{action.label}</Link> : null}
      {action?.kind === 'retry' && handlers.retry ? <button type="button" className={styles.btn} onClick={() => handlers.retry(c.id)}
        title={c.id === 'ban' ? 'Asks the Orchestrator to fetch NSE fo_secban.csv now: one request (10 s timeout), refused within a minute of the last try. The timer also tries at its slots.' : 'Reads the checks again; changes nothing.'}>{action.label}</button> : null}
      {action?.paste && !phone ? <button type="button" className={styles.btn} onClick={() => setPaste(v => !v)} aria-expanded={paste}>NSE unreachable? Paste</button> : null}
    </div>
  </li>;
}

function Notes({notes, error, phone, handlers, screenshots}) {
  const [category, setCategory] = useState('observation');
  const [symbol, setSymbol] = useState('');
  const [text, setText] = useState('');
  const file = useRef(null);
  const [shot, setShot] = useState({symbol: '', note: ''});
  return <section className={styles.card} aria-label="Notes for the evening review" data-block="notes">
    <h2 className={styles.h}>Notes for the evening review <span className={styles.from}>{error ? 'UNAVAILABLE' : `${notes.length} today`}</span></h2>
    {error ? <p className={styles.cons} role="alert">Notes UNAVAILABLE ({error}). Only this block is affected; checks and controls still load.</p> : null}
    {!phone ? <form className={styles.row} onSubmit={e => { e.preventDefault(); if (text.trim()) { handlers.saveNote(category, symbol, text); setText(''); } }}>
      <select aria-label="Category" value={category} onChange={e => setCategory(e.target.value)}>{NOTE_CATEGORIES.map(c => <option key={c}>{c}</option>)}</select>
      <input aria-label="Symbol (optional)" placeholder="symbol" maxLength={40} value={symbol} onChange={e => setSymbol(e.target.value)} style={{width: 110}} />
      <input aria-label="What did you see?" placeholder="What did you see?" maxLength={1900} value={text} onChange={e => setText(e.target.value)} style={{flex: 1, minWidth: 160}} />
      <button type="submit" className={styles.btn}>Save note</button>
    </form> : null}
    <ul className={styles.notes}>{notes.map((n, i) => <li key={i}><span className={styles.num}>{n.time} IST</span> · {n.category} · {n.text}</li>)}</ul>
    <p className={styles.note}>Do not paste passwords, tokens or account numbers.</p>
    {!phone ? <details className={styles.drawer}>
      <summary>Add screenshot (Liquide) · {screenshots ?? '–'} today</summary>
      <form className={styles.row} onSubmit={async e => {
        e.preventDefault();
        const f = file.current?.files?.[0];
        if (!f) return;
        const base64 = await new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(String(r.result)); r.onerror = () => reject(new Error('Could not read the file')); r.readAsDataURL(f); });
        handlers.saveShot({image_base64: base64, filename: f.name.slice(0, 120), received_at: new Date().toISOString(), source: 'LIQUIDE', symbol: shot.symbol.trim(), note: shot.note.trim()});
        if (file.current) file.current.value = '';
      }}>
        <input ref={file} type="file" accept="image/png,image/jpeg" aria-label="Image (PNG/JPEG)" required />
        <input aria-label="Screenshot symbol" placeholder="symbol" value={shot.symbol} onChange={e => setShot(v => ({...v, symbol: e.target.value}))} style={{width: 110}} />
        <input aria-label="Screenshot note" placeholder="note" value={shot.note} onChange={e => setShot(v => ({...v, note: e.target.value}))} />
        <button type="submit" className={styles.btn}>Save screenshot</button>
      </form>
      <p className={styles.note}>Stored on this machine only, hashed, as comparison evidence, not a verified trade. Received time = now. Crop out your name, phone number and account details first.</p>
    </details> : null}
  </section>;
}

/** Pure view (tests render it statically). `handlers` is empty on the phone, and then no write control renders. */
export function SessionView({routine, machine, checks, ready, readMark: readAt, phone, risk, phoneRisk, controls, notes, notesError, screenshots, learn, onLearn = () => {}, message, handlers = {}}) {
  const [tour, setTour] = useState(-1);
  const [glossary, setGlossary] = useState(false);
  const live = useMemo(() => ['LIVE', 'UNVERIFIED', 'UNAVAILABLE'].includes(routine.id), [routine.id]);
  return <main className={styles.root} data-session-v2 data-phone={phone ? 'true' : undefined}>
    <header className={styles.strip}>
      <h1 className={styles.title}>Session and checks</h1>
      <span className={styles.pill} data-machine={machine?.role || 'unknown'} title={machine?.source || ''}>
        {machine?.role === 'live' ? 'Live machine' : machine?.role === 'dev' ? 'Development PC · never log in to Kite here' : 'Machine role not set'} · from the environment, not a browser setting
      </span>
      <span className={styles.pill} data-tone={live ? 'decide' : 'info'}>{routine.text}</span>
      <a href="#readiness" className={styles.pill} data-tone={ready.state === 'PASS' ? 'ok' : ready.state === 'FAIL' ? 'critical' : 'info'}>{ready.text}</a>
      <span className={`${styles.pill} ${phone ? styles.phoneReadOnlyVisible : styles.phoneReadOnly}`} data-tone="info" aria-hidden={!phone || undefined}>Read-only (phone) · check states only</span>
      <span className={styles.grow} />
      <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn}>Learn {learn ? 'ON' : 'OFF'}</button>
      <button type="button" className={styles.btn} onClick={() => setTour(0)}>Tour</button>
      <button type="button" className={styles.btn} aria-expanded={glossary} onClick={() => setGlossary(v => !v)}>Glossary</button>
      <a className={styles.btn} href="?session=v1" title="Back to the current Session control (remembered in this browser)">Current page</a>
    </header>
    {tour >= 0 ? <div className={styles.tour} role="region" aria-label="Tour">
      <span><b>{tour + 1}/{TOUR.length} · {TOUR[tour][0]}</b> {TOUR[tour][1]}</span>
      <span className={styles.grow} />
      {tour < TOUR.length - 1 ? <button type="button" className={styles.btn} onClick={() => setTour(tour + 1)}>Next</button> : null}
      <button type="button" className={styles.btn} onClick={() => setTour(-1)}>{tour < TOUR.length - 1 ? 'Skip' : 'Done'}</button>
    </div> : null}
    {glossary ? <section className={styles.card} aria-label="Glossary">
      <table className={styles.tbl}><thead><tr><th>Term</th><th>Plain meaning</th><th>In MarketMind</th><th>Source</th></tr></thead>
        <tbody>{GLOSSARY.map(g => <tr key={g[0]}><td><b>{g[0]}</b></td><td>{g[1]}</td><td>{g[2]}</td><td className={styles.num}>{g[3]}</td></tr>)}</tbody></table>
    </section> : null}
    {message ? <p role="status" className={styles.ok}>{message}</p> : null}

    <div className={styles.split}>
      <section className={styles.card} aria-label="Before you trade" id="readiness" data-readiness={ready.state}>
        <h2 className={styles.h}>Before you trade · {routine.date || 'date UNAVAILABLE'} · readiness {ready.state}
          <span className={styles.grow} />
          {!phone && handlers.readAll ? <button type="button" className={styles.btn} onClick={handlers.readAll} title="Records the time you looked; it changes nothing.">{readAt ? `You read the checks · ${istClock(readAt)}` : 'I read the checks'}</button>
            : readAt ? <span className={styles.from}>read · {istClock(readAt)}</span> : null}
        </h2>
        <ol className={styles.checks}>
          {checks.map(c => <Check key={c.id} c={c} learn={learn} phone={phone} handlers={handlers} today={routine.date} />)}
        </ol>
        <p className={styles.note}>This page owns readiness: the dashboard and the shell link here instead of repeating the checks. A FAIL shows one quiet line on other pages (no sound, no pop-up) until it clears.</p>
      </section>
      <div className={styles.stack}>
        <section className={styles.card} aria-label="Your risk settings today" data-block="risk">
          <h2 className={styles.h}>Your risk settings today <span className={styles.from}>read-only · change in <Link href="/settings">Settings → Rules and limits</Link></span></h2>
          {phone ? <p className={styles.num} data-phone-risk>Start-of-day cash read: {phoneRisk}</p>
            : <dl className={styles.kv}>{(risk || []).map(r => <div key={r.k}><dt>{r.k}</dt><dd data-tone={r.tone || undefined}>{r.v}</dd></div>)}</dl>}
          <p className={styles.note}>T-400, computed by the Orchestrator. ADVISORY (D-006): nothing here blocks a trade.</p>
          {learn ? <p className={styles.learn} role="note"><b>Learn</b> {LEARN.risk} Look at which figure binds: the Kite balance or your cap.</p> : null}
        </section>
        <Notes notes={notes} error={notesError} phone={phone} handlers={handlers} screenshots={screenshots} />
      </div>
    </div>

    <details className={styles.controlsDrawer} aria-label="Controls" data-block="controls">
      <summary>Controls · read-only settings and change paths</summary>
      <div className={styles.wrapx}><table className={styles.tbl}>
        <thead><tr><th>Setting</th><th>Now</th><th>What it affects · how it changes</th><th>Who can change it</th></tr></thead>
        <tbody>{controls.map(c => <tr key={c.id} data-control={c.id} data-writable={c.writable ? 'true' : undefined}>
          <td><b>{c.name}</b>{c.link ? <> · <Link href={c.link}>open</Link></> : null}</td>
          <td>{c.writable && handlers.saveCap
            ? <select aria-label={c.name} value={c.selected} onChange={e => handlers.saveCap(e.target.value)} title="Display only: nothing is approved, sent or ordered.">
                {c.choices.map(v => <option key={v || 'none'} value={v}>{v ? `${v}/day` : 'No cap'}</option>)}
              </select>
            : <span title={c.detail || ''}>{c.value}</span>}</td>
          <td>{c.affects} <span className={styles.from}>Change: {c.change}</span></td>
          <td><span className={styles.tag} data-tone={c.writable ? 'decide' : 'mute'}>{c.how}</span></td>
        </tr>)}</tbody>
      </table></div>
    </details>
    <footer className={styles.note}>Session and checks never changes a mode, an approval or Telegram, and never places, modifies or cancels an order.</footer>
  </main>;
}
