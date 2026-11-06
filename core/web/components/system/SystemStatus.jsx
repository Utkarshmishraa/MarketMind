'use client';
// T-2445 / T-2492 / T-2507 (design 8.1 and 8.2): System › Health, "is the machine fine, and can I trade?".
//   KPI strip   Ready to trade (the server's readiness verdict, the header chip's) · Kite (good until) · Services (n of m
//               up) · Tonight's jobs (n of m) · Backups
//   cards       Act now: Needs fixing (every item that blocks trading, each with its Fix in the drawer: Log in on Kite,
//               Retry NSE fetch / paste NSE's list, or the tab that fixes it) · Watch: Trading readiness (Kite, ban list,
//               session calendar, today's data), Automation (jobs, services) · Info: Safety (backups, incidents), AI
//   row         T-2532 glance row (components/ui/GlanceRows): shape+colour dot, name, its short state (the server's
//               `glance`); a row opens the item's full sentence, what to do and its fix in the drawer; an item that is
//               not fine carries its fix button beside the row
//   drawer      a card's title: every item's full sentence and where its details live; an item's row or Fix: the same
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
import {istClock} from '@/lib/ist-format';   // R11-29: the one IST clock
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useBatchHealth, useStorage} from '@/hooks/useSystem';
import BanListPanel from '@/components/BanListPanel';
import {ChromeChip, ChromeNotifyBody} from './ChromeNotify';
import {healthPlaced} from './system-screens';
import {healthAreas, healthKpis, healthSummary, loginNotice, needsFixing} from './health-summary';
import {useServedSchedule} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import GlanceRows, {GlanceDot, LinkChips} from '@/components/ui/GlanceRows';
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

/** The action of an item that is not fine: Fix (its drawer: the login, the ban-list fixes or its tab). */
function Action({x, onBan}) {
  const drawer = useDrawer();
  if (!x.action) return null;
  return <button type="button" className="ui-btn" data-action={x.action.kind}
    onClick={() => drawer.open({id: `health:fix:${x.id}`, title: `Fix: ${x.title}`, body: <FixBody x={x} onBan={onBan} />})}>{x.action.label}</button>;
}

/** One item as a glance row: dot, name, short state; the row opens the item (FixBody); not fine: its Fix beside it. */
export const itemRow = (x, onBan) => ({key: x.id, testId: `health-${x.id}`, anchor: x.id === 'kite' ? 'kite' : undefined, level: x.level,
  label: x.title, value: x.state, sentence: x.hint, title: x.title, detail: <FixBody x={x} onBan={onBan} />,
  action: x.todo ? <Action x={x} onBan={onBan} /> : null});

/** The drawer of a card: each item's full sentence, its evidence lines and where its details live; the incidents' text. */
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
  const incidents = (board?.header?.incidents_today?.latest || []).map(l => ({...l, at: istClock(l.at)}));
  const fix = needsFixing(summary);
  const rows = (id, title, items) => <GlanceRows scope={`health-${id}`} label={title} rows={items.map(x => itemRow(x, onBan))} testId={`health-area-${id}`} />;
  return [
    ...(fix.length ? [{id: 'health-fix', title: 'Needs fixing', urgency: 'act', count: fix.length,
      body: rows('fix', 'Needs fixing', fix),
      detail: <AreaDetail id="fix" items={fix} incidents={incidents} />}] : []),
    ...areas.map(area => ({
      id: `health-${area.id}`, title: area.title, urgency: area.needs.length ? 'watch' : AREA_URGENCY[area.id], count: area.all.length,
      body: <>{rows(area.id, area.title, area.items)}
        {area.moved ? <p className={styles.line} data-testid={`health-${area.id}-moved`}>{area.moved} in Needs fixing</p> : null}</>,
      footer: <LinkChips links={area.links} label={`${area.title}: details`} />,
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
  const servedSchedule = useServedSchedule();   // T-2867: the era's pre-open and auction (config/context)
  const shellSession = useShellSession();   // T-2867: the session answer (its schedule: today's session times)
  const summary = healthSummary({board: body(board), batch: body(batch), storage: body(storage),
    failed: {board: board.isError, storage: storage.isError}, session: shellSession, schedule: servedSchedule});
  const areas = healthAreas(summary);
  // CLS 0 (T-2163): the cards are placed once every read that decides a card's place has answered or failed
  const placed = healthPlaced({board, batch}) && Boolean(storage.isFetched || storage.status !== 'pending');
  // the morning start opens /system#kite (deploy/docker/rest_cycle.py KITE_LOGIN_PAGE): bring the Kite row into view
  useEffect(() => {
    if (placed && window.location.hash === '#kite') document.getElementById('kite')?.scrollIntoView({block: 'center'});
  }, [placed]);
  // after a ban-list fix the board is read again (the server's ban item answers from the new list)
  const onBan = () => board.refetch();
  const cards = placed ? [...healthCards({summary, areas, board: body(board), onBan}),
    {id: 'chrome-notify', title: 'Chrome notifications', urgency: 'info', chip: <ChromeChip />, body: <ChromeNotifyBody />}] : [];   // T-3102
  const top = !placed ? <p className="ui-state" role="status" data-testid="health-loading">Checking every part of MarketMind…</p>
    : notice ? <p className="ui-state" role="status" data-testid="health-kite-notice">{notice}</p> : null;
  return (
    <main className={styles.screen} data-page="system-health" data-system-page>
      <h1 className="ui-sr">System · Health</h1>
      <PageLayout label="System · Health" kpis={healthKpis(summary, placed)} cards={cards} top={top} />
    </main>
  );
}
