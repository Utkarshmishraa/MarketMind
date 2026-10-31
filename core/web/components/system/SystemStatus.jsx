'use client';
// T-2445 / T-2492 / T-2507 (design 8.1 and 8.2): System › Health, "is the machine fine, and can I trade?".
//   KPI strip   Ready to trade (the server's readiness verdict, the header chip's) · Kite (good until) · Services (n of m
//               up) · Tonight's jobs (n of m) · Backups
//   cards       Act now: Needs fixing (every item that blocks trading, each with its Fix in the drawer: Log in on Kite,
//               Retry NSE fetch / paste NSE's list, or the tab that fixes it) · Watch: Trading readiness (Kite, ban list,
//               session calendar, today's data), Automation (jobs, services) · Info: Safety (backups, incidents), AI
//   row         shape+colour dot, name, its state, age or count; a watch item carries one "What to do" line
//   drawer      a card's title: every item's full sentence and where its details live; an item's Fix: what to do and the fix
// T-2509 W: the readiness items are computed ONCE, on the server (core/ideas/header_facts.py, the operations board's
// header.readiness); this page and the header chip only read them (lib/readiness.js). One place per fact: Kite details on
// Kite and accounts, service cards and jobs on Services and jobs, stores on Storage and settings, the model on AI; Health
// shows the state and links there. Container only: the reads -> health-summary.js (words and levels) -> PageLayout.
// Writes only what the owner presses (the Kite login link, Retry NSE fetch, the ban-list load). Places, modifies or
// cancels no order.
import {useEffect, useState} from 'react';
import {PageLayout, useDrawer} from '@/components/ui';
import {KITE_LOGIN_PATH} from '@/lib/api-client';
import {banFetchMessage, retryBanFetch} from '@/lib/ban-list';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useBatchHealth, useStorage} from '@/hooks/useSystem';
import BanListPanel from '@/components/BanListPanel';
import {healthPlaced} from './system-screens';
import {healthAreas, healthKpis, healthSummary, loginNotice, needsFixing} from './health-summary';
import Dot from './Dot';
import styles from './SystemScreens.module.css';

const istHm = iso => (iso ? new Date(iso).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'}) : '');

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
      title="Asks the Orchestrator to fetch NSE’s ban list now: one request, refused within a minute of the last try.">Retry NSE fetch</button></p>
    {msg ? <p role="status" className={styles.line}>{msg}</p> : null}
    <BanListPanel open missing onLoaded={onDone} />
  </div>;
}

/** The fix of an item in its drawer: what to do, the full sentence, then the fix itself. */
function FixBody({x, onBan}) {
  const a = x.action;
  return <div className={styles.detail} data-testid={`health-fix-${x.id}`}>
    <p className={styles.line}>{x.text}</p>
    {x.todo ? <p className={styles.warn}>What to do: {x.todo}</p> : null}
    {a?.kind === 'login' ? <p><a className="ui-btn" data-action="login" href={KITE_LOGIN_PATH}>{a.label}</a></p> : null}
    {a?.kind === 'ban' ? <BanFixes onDone={onBan} /> : null}
    {a?.kind === 'link' ? <p><a className="ui-btn" data-action="link" href={a.href}>{a.label}</a></p> : null}
    {x.lines?.length ? <ul className={styles.causes}>{x.lines.map(l => <li key={l}>{l}</li>)}</ul> : null}
  </div>;
}

/** The action of an item that is not fine: Fix (its drawer: the login, the ban-list fixes or its tab). */
function Action({x, onBan}) {
  const drawer = useDrawer();
  if (!x.action) return null;
  return <button type="button" className="ui-btn" data-action={x.action.kind}
    onClick={() => drawer.open({id: `health:fix:${x.id}`, title: `Fix: ${x.title}`, body: <FixBody x={x} onBan={onBan} />})}>{x.action.label}</button>;
}

/** One item: dot, name, state, age; not fine: what to do + its Fix button on the next line. */
export function ItemRow({x, onBan}) {
  return <li className={styles.item} data-testid={`health-${x.id}`} data-level={x.level} id={x.id === 'kite' ? 'kite' : undefined}>
    <span className={styles.itemHead}>
      <Dot level={x.level} />
      <span className={styles.itemName}>{x.title}</span>
      <b className={styles.itemState}>{x.state}</b>
      {x.meta ? <span className={styles.itemMeta}>{x.meta}</span> : null}
    </span>
    {x.sub ? <span className={styles.itemSub} data-testid={`health-${x.id}-sub`}>{x.sub}</span> : null}
    {x.todo ? <span className={styles.todo} data-testid={`health-${x.id}-todo`}><span>{x.todo}</span><Action x={x} onBan={onBan} /></span> : null}
  </li>;
}

/** The drawer of a card: each item's full sentence, its evidence lines and where its details live; the incidents' text. */
function AreaDetail({id, items, incidents}) {
  return <div data-testid={`health-detail-${id}`} className={styles.detail}>
    {items.map(x => <section key={x.id}>
      <h3 className={styles.sub}><Dot level={x.level} />{x.title} · {x.state}</h3>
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
function useKiteNotice() {
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let text = loginNotice(window.location.search);
    try {
      const raw = localStorage.getItem('kite_oauth_result');
      if (raw) { localStorage.removeItem('kite_oauth_result'); text = String(JSON.parse(raw)?.message || '') || text; }
    } catch { /* optional */ }
    setNotice(text);
  }, []);
  return notice;
}

const AREA_URGENCY = {trading: 'watch', automation: 'watch', safety: 'info', ai: 'info'};

/** The grid cards: Needs fixing (only when something does), then one card per area in the design's order. */
export function healthCards({summary, areas, board, onBan}) {
  const incidents = (board?.header?.incidents_today?.latest || []).map(l => ({...l, at: istHm(l.at)}));
  const fix = needsFixing(summary);
  const row = x => <ItemRow key={x.id} x={x} onBan={onBan} />;
  return [
    ...(fix.length ? [{id: 'health-fix', title: 'Needs fixing', urgency: 'act', count: fix.length,
      body: <ul className={styles.items} data-area="fix">{fix.map(row)}</ul>,
      detail: <AreaDetail id="fix" items={fix} incidents={incidents} />}] : []),
    ...areas.map(area => ({
      id: `health-${area.id}`, title: area.title, urgency: area.needs.length ? 'watch' : AREA_URGENCY[area.id], count: area.all.length,
      body: <ul className={styles.items} data-area={area.id}>{area.items.map(row)}
        {area.moved ? <li className={styles.itemSub} data-testid={`health-${area.id}-moved`}>{area.moved} in Needs fixing</li> : null}</ul>,
      footer: <span className={styles.footLinks}>{area.links.map(([href, label]) => <a key={href} href={href}>{label} ›</a>)}</span>,
      detail: <AreaDetail id={area.id} items={area.all} incidents={incidents} />,
    })),
  ];
}

const body = q => (q.isError ? null : q.data);

export default function SystemStatus() {
  const board = useOpsBoard();
  const storage = useStorage();
  const batch = useBatchHealth({pollMs: 60_000});
  const notice = useKiteNotice();
  const summary = healthSummary({board: body(board), batch: body(batch), storage: body(storage),
    failed: {board: board.isError, storage: storage.isError}});
  const areas = healthAreas(summary);
  // CLS 0 (T-2163): the cards are placed once every read that decides a card's place has answered or failed
  const placed = healthPlaced({board, batch}) && Boolean(storage.isFetched || storage.status !== 'pending');
  // the morning start opens /system#kite (deploy/docker/rest_cycle.py KITE_LOGIN_PAGE): bring the Kite row into view
  useEffect(() => {
    if (placed && window.location.hash === '#kite') document.getElementById('kite')?.scrollIntoView({block: 'center'});
  }, [placed]);
  // after a ban-list fix the board is read again (the server's ban item answers from the new list)
  const onBan = () => board.refetch();
  const cards = placed ? healthCards({summary, areas, board: body(board), onBan}) : [];
  const top = !placed ? <p className="ui-state" role="status" data-testid="health-loading">Checking every part of MarketMind…</p>
    : notice ? <p className="ui-state" role="status" data-testid="health-kite-notice">{notice}</p> : null;
  return (
    <main className={styles.screen} data-page="system-health" data-system-page>
      <h1 className="ui-sr">System · Health</h1>
      <PageLayout label="System · Health" kpis={healthKpis(summary, placed)} cards={cards} top={top} />
    </main>
  );
}
