'use client';
// T-2445 / T-2492 (owner 30 Oct night: "all text and nothing meaningful comes out until fully read ... user should look
// at the screen and understand what has to be done"): System › Health on the one-layout template (T-1394).
//   KPI strip   Needs you now (count + the item), then one tile per area: Trading readiness, Automation, Safety, AI.
//   cards       one card per area, ranked act now first: a row per item (shape+colour dot, name, 2-4 word state, age or
//               count); only an item that is not fine carries one "What to do" line and its button (Log in on Kite, Load
//               ban list, or the tab that fixes it). Then Daily reliability: five number tiles (T-2443).
//   drawer      a card's title: every item's full sentence, the incidents' full text, the links to its tabs; the
//               reliability card's title: each measure explained; "Load ban list": the ban-list form.
// One place per fact: Kite details (key, checks, cash, Log in again) live on the Kite tab, service cards and restarts on
// Services, job rows on Jobs, stores and copies on Storage, the model and Start AI on AI; Health shows the state and
// links there. Container only: the reads the System tabs already make (operations board, batch-health, Kite status,
// storage, data collection, reliability) -> health-summary.js / reliability-model.js (every word and level) ->
// PageLayout. Read-only except the Kite login link and the ban-list load. Places, modifies or cancels no order.
import {useEffect, useState} from 'react';
import {PageLayout, StatTile, useDrawer} from '@/components/ui';
import {KITE_LOGIN_PATH} from '@/lib/api-client';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {useBatchHealth, useDataCollection, useKiteStatus, useReliability, useStorage} from '@/hooks/useSystem';
import BanListPanel from '@/components/BanListPanel';
import {healthPlaced} from './system-screens';
import {healthAreas, healthKpis, healthSummary, loginNotice, RELIABILITY_SLOT} from './health-summary';
import {reliabilityCard} from './reliability-model';
import styles from './SystemScreens.module.css';

const TONE = Object.freeze({act: 'crit', watch: 'act', info: 'ok', unknown: 'act'});
const BOARD_AREAS = new Set(['trading', 'automation', 'safety', 'ai']);
const istHm = iso => (iso ? new Date(iso).toLocaleTimeString('en-IN', {hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Kolkata'}) : '');

/** The one dot of a level: colour AND shape (circle fine, triangle watch, square act now), never colour alone. */
const Dot = ({level}) => <span className={styles.dot} data-tone={TONE[level]} aria-hidden="true" />;

/** "Load ban list": the F&O ban-list form, open, in the page's drawer (the card stays one line). */
function BanButton({label, ban}) {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" data-action="ban" onClick={() => drawer.open({id: 'health:ban', title: 'Load F&O ban list',
    body: <BanListPanel open missing onLoaded={ban?.onLoaded} />})}>{label}</button>;
}

/** The action of an item that is not fine: the Kite login, the ban-list form (in the drawer) or its tab. */
function Action({x, ban}) {
  const a = x.action;
  if (!a) return null;
  if (a.kind === 'login') return <a className="ui-btn" data-action="login" href={KITE_LOGIN_PATH}>{a.label}</a>;
  if (a.kind === 'ban') return <BanButton label={a.label} ban={ban} />;
  return <a className="ui-btn" data-action="link" href={a.href}>{a.label}</a>;
}

/** One item: dot, name, state, age; not fine: what to do + its button on the next line. */
export function ItemRow({x, ban}) {
  return <li className={styles.item} data-testid={`health-${x.id}`} data-level={x.level} id={x.id === 'kite' ? 'kite' : undefined}>
    <span className={styles.itemHead}>
      <Dot level={x.level} />
      <span className={styles.itemName}>{x.title}</span>
      <b className={styles.itemState}>{x.state}</b>
      {x.meta ? <span className={styles.itemMeta}>{x.meta}</span> : null}
    </span>
    {x.sub ? <span className={styles.itemSub} data-testid={`health-${x.id}-sub`}>{x.sub}</span> : null}
    {x.todo ? <span className={styles.todo} data-testid={`health-${x.id}-todo`}><span>{x.todo}</span><Action x={x} ban={ban} /></span> : null}
  </li>;
}

/** The drawer of an area: each item's full sentence and where its details live; the incidents' full text. */
function AreaDetail({area, incidents}) {
  return <div data-testid={`health-detail-${area.id}`} className={styles.detail}>
    {area.items.map(x => <section key={x.id}>
      <h3 className={styles.sub}><Dot level={x.level} />{x.title} · {x.state}</h3>
      <p className={styles.line}>{x.text}</p>
      {x.todo ? <p className={styles.warn}>What to do: {x.todo}</p> : null}
      {x.id === 'incidents' && incidents.length ? <ul className={styles.causes} data-testid="health-incidents-full">
        {incidents.map((l, i) => <li key={`${l.at}-${i}`}>{l.at ? `${l.at} · ` : ''}{l.title}{l.needs_human ? ' · needs you' : ''}</li>)}</ul> : null}
      {x.link ? <p className={styles.links}><a href={x.link[0]}>{x.link[1]} ›</a></p> : null}
    </section>)}
  </div>;
}

function ReliabilityTiles({card}) {
  return <div data-testid="health-reliability-slot" data-level={card.level}>
    {card.tiles.length ? <div className={styles.tiles}>{card.tiles.map(t => <div key={t.id} className={styles.tile} data-testid={`reliability-${t.id}`} data-level={t.level} title={t.title}>
      <StatTile label={t.label} value={t.value} state={t.level === 'watch' ? <Dot level="watch" /> : null} />
    </div>)}</div> : <p className="ui-state">{card.headline}</p>}
  </div>;
}

function ReliabilityDetail({card}) {
  return <div data-testid="health-reliability-detail" className={styles.detail}>
    <p className={styles.line}>{card.headline}</p>
    {card.lines.map(l => <section key={l.id} data-level={l.level}>
      <h3 className={styles.sub}><Dot level={l.level} />{l.title}</h3>
      <p className={styles.line}>{l.text}</p>
      {l.todo ? <p className={styles.warn}>What to do: {l.todo}</p> : null}
      {l.notes.map(n => <p key={n} className={styles.line}>{n}</p>)}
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

/** The grid cards: one per area (ranked), then the daily reliability numbers. */
export function healthCards({areas, daily, board, ban}) {
  const boardAt = board?.computed_at || null;
  const incidents = (board?.header?.incidents_today?.latest || []).map(l => ({...l, at: istHm(l.at)}));
  return [
    ...areas.map(area => ({
      id: `health-${area.id}`, title: area.title, urgency: area.level, count: area.items.length,
      ...(BOARD_AREAS.has(area.id) && boardAt ? {asOf: boardAt, staleAfterS: 120} : {}),
      body: <ul className={styles.items} data-area={area.id}>{area.items.map(x => <ItemRow key={x.id} x={x} ban={ban} />)}</ul>,
      footer: <span className={styles.footLinks}>{area.links.map(([href, label]) => <a key={href} href={href}>{label} ›</a>)}</span>,
      detail: <AreaDetail area={area} incidents={incidents} />,
    })),
    // T-2443: the daily reliability numbers (watch only where a configured limit is crossed; never act now)
    {id: RELIABILITY_SLOT, title: 'Daily reliability', urgency: daily.level, chip: daily.day ? <span className="ui-age">{daily.day}</span> : null,
      body: <ReliabilityTiles card={daily} />, detail: <ReliabilityDetail card={daily} />},
  ];
}

export default function SystemStatus({config}) {
  const dev = config?.machine?.role === 'dev';
  const board = useOpsBoard();
  const batch = useBatchHealth();
  const kite = useKiteStatus({enabled: !dev});
  const storage = useStorage();
  const collection = useDataCollection();
  const reliability = useReliability();
  const notice = useKiteNotice();
  const body = q => (q.isError ? null : q.data);
  const summary = healthSummary({
    board: body(board), batch: body(batch), kite: dev ? undefined : kite.isError ? null : kite.data,
    storage: body(storage), collection: body(collection), dev, now: Date.now(),
    failed: {board: board.isError, batch: batch.isError, kite: kite.isError, storage: storage.isError},
  });
  const areas = healthAreas(summary);
  const daily = reliabilityCard(body(reliability), {failed: reliability.isError});
  // CLS 0 (T-2163): the cards are placed once every read that decides a card's place has answered or failed
  const placed = healthPlaced({board, kite, batch, collection, dev}) && Boolean(storage.isFetched || storage.status !== 'pending');
  // the morning start opens /system#kite (deploy/docker/rest_cycle.py KITE_LOGIN_PAGE): the cards are placed after
  // mount, so the browser's own jump found nothing; bring the Kite row into view once it is drawn
  useEffect(() => {
    if (placed && window.location.hash === '#kite') document.getElementById('kite')?.scrollIntoView({block: 'center'});
  }, [placed]);
  const cards = placed ? healthCards({areas, daily, board: body(board), ban: {onLoaded: () => batch.refetch()}}) : [];
  const top = !placed ? <p className="ui-state" role="status" data-testid="health-loading">Checking every part of MarketMind…</p>
    : notice ? <p className="ui-state" role="status" data-testid="health-kite-notice">{notice}</p> : null;
  return (
    <main className={styles.screen} data-page="system-health" data-system-page>
      <h1 className="ui-sr">System · Health</h1>
      <PageLayout label="System · Health" kpis={healthKpis(summary, areas, placed)} cards={cards} top={top} />
    </main>
  );
}
