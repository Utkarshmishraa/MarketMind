'use client';
// System › Health: the readiness cards. "Needs fixing" (every item that blocks trading, each with its fix), "Ready for
// the session" (T-3509: the server's staged readiness, the same view the morning go / no-go reads) and one card
// per area (Trading readiness, Automation, Safety). Each item is a glance row: dot, name, short state; the row opens
// its full sentence, what to do and its fix in the drawer. The items are the server's (health-summary.js).
// Writes only what the owner presses (the Kite login link, Retry NSE fetch, the ban-list load). Places no order.
import {useEffect, useState} from 'react';
import {useDrawer} from '@/components/ui';
import {KITE_LOGIN_PATH} from '@/lib/api-client';
import {banFetchMessage, retryBanFetch} from '@/lib/ban-list';
import {istClock} from '@/lib/ist-format';
import BanListPanel from '@/components/BanListPanel';
import GlanceRows, {GlanceDot, LinkChips} from '@/components/ui/GlanceRows';
import {healthVerdict, loginNotice, needsFixing} from './health-summary';
import {optionalRows, serviceLines, sessionVerdict, stageRows, stagesUrgency, warmReads} from './readiness-stages';
import styles from './SystemScreens.module.css';

/** The ban-list fixes: one NSE fetch (refused within a minute of the last try), or paste NSE's list. */
export function BanFixes({onDone}) {
  const [msg, setMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const retry = async () => {
    setBusy(true);
    setMsg('Fetching NSE’s ban list (one request, up to 10 s)…');
    try { setMsg(banFetchMessage(await retryBanFetch())); } catch (e) { setMsg(e instanceof Error ? e.message : 'NSE fetch failed'); }
    finally { setBusy(false); await onDone?.(); }
  };
  return <div className={styles.detail} data-testid="ban-fixes">
    <p className={styles.todo}><button type="button" className="ui-btn" data-action="retry-nse" disabled={busy} onClick={retry}
      title="Asks the ideas service to fetch NSE’s ban list now: one request, refused within a minute of the last try.">Retry NSE fetch</button></p>
    {msg ? <p role="status" className={styles.line}>{msg}</p> : null}
    <BanListPanel open missing onLoaded={onDone} />
  </div>;
}

/** An item in its drawer: the full sentence, its evidence, what to do, then the fix itself and where its details live. */
function FixBody({x, onBan}) {
  const a = x.action;
  const extra = [x.meta, x.sub].filter(Boolean).join(' · ');
  return <div className={styles.detail} data-testid={`health-fix-${x.id}`}>
    <p className={styles.line}>{x.text}</p>
    {extra ? <p className={styles.line}>{extra}</p> : null}
    {x.todo ? <p className={styles.warn}>What to do: {x.todo}</p> : null}
    {a?.kind === 'login' ? <p><a className="ui-btn" data-action="login" href={KITE_LOGIN_PATH}>{a.label}</a></p> : null}
    {a?.kind === 'ban' ? <BanFixes onDone={onBan} /> : null}
    {a?.kind === 'link' ? <p><a className="ui-btn" data-action="link" href={a.href}>{a.label}</a></p> : null}
    {x.lines?.length ? <ul className={styles.causes}>{x.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
    {x.link ? <p className={styles.links}><a href={x.link[0]}>{x.link[1]} ›</a></p> : null}
  </div>;
}

/** The action of an item that is not fine: its Fix button (opens the login, the ban-list fixes or its tab). */
function Action({x, onBan}) {
  const drawer = useDrawer();
  if (!x.action) return null;
  return <button type="button" className="ui-btn" data-action={x.action.kind}
    onClick={() => drawer.open({id: `health:fix:${x.id}`, title: `Fix: ${x.title}`, body: <FixBody x={x} onBan={onBan} />})}>{x.action.label}</button>;
}

/** One item as a glance row (the Kite row carries the #kite anchor the morning start opens). */
export const itemRow = (x, onBan) => ({key: x.id, testId: `health-${x.id}`, anchor: x.id === 'kite' ? 'kite' : undefined, level: x.level,
  label: x.title, value: x.state, sentence: x.hint, title: x.title, detail: <FixBody x={x} onBan={onBan} />,
  action: x.todo ? <Action x={x} onBan={onBan} /> : null});

/** A card's drawer: each item's full sentence, its evidence lines and where its details live; the incidents' text. */
function AreaDetail({id, items, incidents}) {
  return <div data-testid={`health-detail-${id}`} className={styles.detail}>
    {items.map(x => <section key={x.id}>
      <h3 className={styles.sub}><GlanceDot level={x.level} />{x.title} · {x.state}</h3>
      <p className={styles.line}>{x.text}</p>
      {x.lines?.length ? <ul className={styles.causes}>{x.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
      {x.todo ? <p className={styles.warn}>What to do: {x.todo}</p> : null}
      {x.id === 'incidents' && incidents.length ? <ul className={styles.causes} data-testid="health-incidents-full">
        {incidents.map((l, i) => <li key={`${l.at}-${i}`}>{l.at ? `${l.at} · ` : ''}{l.title}{l.needs_human ? ' · needs you' : ''}</li>)}</ul> : null}
      {x.link ? <p className={styles.links}><a href={x.link[0]}>{x.link[1]} ›</a></p> : null}
    </section>)}
  </div>;
}

/** The login notice the Kite flow leaves (?kite_error=, or the callback's result message), read once after mount. */
export function useKiteNotice() {
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let text = loginNotice(window.location.search);
    try {
      const raw = localStorage.getItem('kite_oauth_result');
      if (raw) { localStorage.removeItem('kite_oauth_result'); text = String(JSON.parse(raw)?.message || '') || text; }
    } catch { /* no stored result: the query string's notice stands */ }
    setNotice(text);
  }, []);
  return notice;
}

/** T-3509 / T-3519: a stage's drawer: its sentence and its evidence lines. */
function StageDetail({row}) {
  return <div className={styles.detail} data-testid={`stage-detail-${row.key}`}>
    <p className={styles.line}>{row.sentence}</p>
    {row.lines.length ? <ul className={styles.causes}>{row.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
  </div>;
}

/** The whole staged view in the card's drawer: each stage, each service, the start-up reads, the optional sources. */
function StagesDetail({body}) {
  const reads = warmReads(body);
  return <div className={styles.detail} data-testid="health-stages-detail">
    {stageRows(body).map(r => <section key={r.key}>
      <h3 className={styles.sub}><GlanceDot level={r.level} />{r.label} · {r.value}</h3>
      <p className={styles.line}>{r.sentence}</p>
      {r.lines.length ? <ul className={styles.causes}>{r.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
    </section>)}
    <h3 className={styles.sub}>Each service</h3>
    <ul className={styles.causes}>{serviceLines(body).map(s => <li key={s.key}><GlanceDot level={s.level} />{s.text}</li>)}</ul>
    {reads.length ? <><h3 className={styles.sub}>Start-up reads not done</h3>
      <ul className={styles.causes} data-testid="health-warm-reads">{reads.map(r => <li key={r.key}><GlanceDot level={r.level} />{r.text}</li>)}</ul></> : null}
  </div>;
}

/** T-3509: "Ready for the session": one row per stage (act now / watch / fine), the start-up reads that are not done
 * (T-3519) and the optional sources apart; null when the part is not in the answer. A part that could not be read
 * says so with its reason (fail closed: act now). */
export function stagesCard(part, summary = null) {
  if (!part || part.loading) return null;
  if (!part.body) {
    if (part.reason === 'not part of this answer') return null;
    return {id: 'health-stages', title: 'Ready for the session', urgency: 'act', count: 0,
      body: <p className="ui-state" role="alert" data-testid="health-stages-failed">Readiness could not be read: {part.reason}</p>};
  }
  const body = part.body;
  const rows = stageRows(body).map(r => ({key: r.key, testId: `stage-${r.key}`, level: r.level, label: r.label, value: r.value,
    sentence: r.sentence, title: r.label, detail: <StageDetail row={r} />}));
  const reads = warmReads(body).filter(r => r.level !== 'info');
  const optional = optionalRows(body).map(o => ({...o, testId: `optional-${o.key}`}));
  // UI refinement S5 (review of 16 Nov 2026: three verdicts: "Ready to trade", "Safe to trade?", "Ready for the
  // session"): the one verdict is Safe to trade? at the top; this card lists the stages under it. Spec row S5: the
  // Ready to trade tile and this card show the same sessionVerdict object, so they can never disagree
  const verdict = sessionVerdict(body, {verdict: summary ? healthVerdict(summary, body) : null});   // T-3961: the page's one verdict, as on the tile
  return {id: 'health-stages', title: 'Session stages', urgency: stagesUrgency(body), count: rows.length,
    verdict, help: `Ready to trade: ${[verdict.value, verdict.change].filter(Boolean).join(', ')}.`,
    body: <>
      <GlanceRows scope="health-stages" label="Ready for the session" rows={rows} testId="health-stages-rows" />
      {reads.length ? <ul className={styles.causes} data-testid="health-warm-reads-face">
        {reads.slice(0, 3).map(r => <li key={r.key}><GlanceDot level={r.level} />{r.text}</li>)}</ul> : null}
      {optional.length ? <GlanceRows scope="health-optional" label="Optional: never blocks" rows={optional} testId="health-optional-rows" /> : null}
    </>,
    detail: <StagesDetail body={body} />};
}

const AREA_URGENCY = {trading: 'watch', automation: 'watch', safety: 'info'};

/** The readiness cards: Needs fixing (only when something does), Ready for the session (the staged view: ``stages`` =
 * the `readiness` part), then one card per area in its fixed order. */
export function readinessCards({summary, areas, board, onBan, stages}) {
  const incidents = (board?.header?.incidents_today?.latest || []).map(l => ({...l, at: istClock(l.at)}));
  const fix = needsFixing(summary);
  const rows = (id, title, items) => <GlanceRows scope={`health-${id}`} label={title} rows={items.map(x => itemRow(x, onBan))} testId={`health-area-${id}`} />;
  return [
    ...(fix.length ? [{id: 'health-fix', title: 'Needs fixing', urgency: 'act', count: fix.length,
      body: rows('fix', 'Needs fixing', fix),
      detail: <AreaDetail id="fix" items={fix} incidents={incidents} />}] : []),
    ...[stagesCard(stages, summary)].filter(Boolean),
    ...areas.map(area => ({
      id: `health-${area.id}`, title: area.title, urgency: area.needs.length ? 'watch' : AREA_URGENCY[area.id], count: area.all.length,
      body: <>{rows(area.id, area.title, area.items)}
        {area.moved ? <p className={styles.line} data-testid={`health-${area.id}-moved`}>{area.moved} in Needs fixing</p> : null}</>,
      footer: <LinkChips links={area.links} label={`${area.title}: details`} />,
      detail: <AreaDetail id={area.id} items={area.all} incidents={incidents} />,
    })),
  ];
}
