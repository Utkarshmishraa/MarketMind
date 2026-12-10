'use client';
// System › Health: one card per service (state, slow replies, memory, data age; Restart… on a failing one), the
// Overall drawer (the parts that are not fine, the watchdog), data collection and the daily reliability numbers.
// Every state comes from the server (the operations board, data collection, reliability); system-screens.js words them.
// Writes nothing itself: Restart… opens the owner-only restart drawer (ServiceRestart.jsx).
import {Chip, DataTable, Sparkline, StatTile, useDrawer} from '@/components/ui';
import {istClock, istDateKey, istDateWeekday} from '@/lib/ist-format';
import {mapBoard} from '@/components/ai/model';
import {plainCode} from '@/lib/plain-words';
import {urgencyOf} from '@/lib/urgency';
import {GlanceDot} from '@/components/ui/GlanceRows';
import {RestartOpener} from './ServiceRestart';
import {restartPanel} from './restart-model';
import {healthTone, healthWord, overallParts, serviceCards} from './system-screens';
import {dataCollectionCard} from './data-collection';
import DataCollectionBody, {DataCollectionDetail} from './DataCollection';
import {memoryLines, reliabilityCard} from './reliability-model';
import styles from './SystemScreens.module.css';

const WATCHDOG_WORDS = {OK: 'checking every service', WARN: 'running, but reports a problem', FAULT: 'not checking services',
  UNAVAILABLE: 'not reporting to the board'};

const serviceFull = svc => <>
  <dl className={styles.rows}>{svc.stats.map(s => <div key={s.key} className={styles.row}><dt>{s.label}{s.unit ? ` (${s.unit})` : ''}</dt><dd>{s.value ?? '—'}</dd></div>)}</dl>
  <p className={styles.line}>Latency, 24 h</p>
  <Sparkline points={svc.sparkline} label={svc.sparklineLabel} width={160} height={28} />
</>;

/** A service in the drawer: every sentence the card face shortens, then its figures. */
function ServiceDetail({svc}) {
  return <div className={styles.detail} data-testid={`system-detail-${svc.id.replace(/^svc-/, '')}`}>
    <p className={styles.line}>{svc.word}{svc.degrading ? ' · slowing' : ''} · {svc.line}</p>
    {svc.reasons.length ? <ul className={styles.warn} aria-label="Why it is degrading">{svc.reasons.map(r => <li key={r}>{r}</li>)}</ul> : null}
    {svc.message ? <p className={styles.line}>{svc.message}</p> : null}
    {svc.notes.map(n => <p key={n} className={styles.line}>{n}</p>)}
    {serviceFull(svc)}
  </div>;
}

/** T-4304 (live review 20 Nov 2026: Ideas 15, Market data 17, Broker 16 restarts in 24 h, every state 'OK'): a service that
 *  restarts more than this many times in 24 h, on its own or with the whole app, is not simply OK. A reading threshold
 *  for the page (no market or trading value), taken from the review's expected behaviour. */
export const RESTARTS_OFTEN = 2;
const count = value => { const n = Number(String(value ?? '').replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };

const upSince = iso => `${istDateKey(iso) !== istDateKey(new Date().toISOString()) ? `${istDateWeekday(iso)} ` : ''}${istClock(iso)}`;

/**
 * Spec row S4 (owner 16 Nov 2026): one row of the Services table, pure. svc = system-screens serviceCards row; memory =
 * reliability-model memoryLines entry; panel = restart-model restartPanel (null when no restart is offered).
 * -> {id, name, title, health, tone, state, since, memory, error, panel}
 */
export function serviceRow(svc, {memory = null, panel = null, restarts = null, appToday = null} = {}) {
  const name = svc.id.replace(/^svc-/, '');
  const last = [...(Array.isArray(restarts?.results) ? restarts.results : [])].reverse().find(r => r?.service === name) || null;
  const restartsToday = svc.stats.find(s => s.key === 'restarts')?.value;
  const withApp = svc.stats.find(s => s.key === 'stack_restarts')?.value;   // T-4164: a deploy's restart is not 'none'
  const since = svc.startingSince ? `Starting since ${istClock(svc.startingSince)}`
    : last?.decided_at && last.outcome === 'done' ? `Restarted ${istClock(last.decided_at)}`
      : restartsToday && restartsToday !== '0' ? `${restartsToday} restart${restartsToday === '1' ? '' : 's'} in 24 h`
        // T-4227 (live 19 Nov: Daily reliability '3 whole-app restarts this day', this table '4 restarts with the app'):
        // this table counts the last 24 h, the Daily reliability card the day since midnight; the row says both
        : restartsToday === '0' ? (withApp && withApp !== '0' ? `${withApp} app restart${withApp === '1' ? '' : 's'} in 24 h` : 'No restart in 24 h')
          // T-3809 (17 Nov: Jobs and Collector "Not known"): a service the board does not probe says when its
          // container started (the watchdog's memory sample carries Docker's start time)
          : memory?.started ? `Up since ${upSince(memory.started)}` : 'Not tracked';
  const often = Math.max(count(restartsToday), count(withApp)) > RESTARTS_OFTEN && svc.health !== 'RESTING';
  // T-4304 (live 10 Dec: 'restarting often' beside '1 restart in 24 h'): the row shows the count that makes it often
  const shown = often && count(restartsToday) <= RESTARTS_OFTEN ? `${withApp} app restarts in 24 h` : since;
  const fine = (svc.health === 'OK' || svc.health === 'RESTING') && !svc.degrading && !often;   // T-4227: the card's count agrees with the rows
  const error = svc.health === 'OK' || svc.health === 'RESTING' ? (svc.reasons[0] || 'None')
    : svc.message || svc.reasons[0] || 'No health answer';
  return {id: svc.id, name, title: svc.title, health: svc.health, tone: often && healthTone(svc.health) === 'ok' ? 'act' : healthTone(svc.health),
    state: `${healthWord(svc.health)}${svc.degrading ? ' · slowing' : ''}${often ? ' · restarting often' : ''}`, since: shown, fine,
    sinceTitle: withApp && withApp !== '0' && appToday !== null ? `Restarts of the whole app in the last 24 h; ${appToday} of them today (the Daily reliability card counts the day).` : undefined, memory: memory ? memory.value : 'Not sampled yet',
    memoryWatch: memory?.level === 'watch', error: plainCode(error), panel};
}

const GLANCE_WORDS = 6;
// T-3809 (System page 17 Nov: "1 job(s) failed (mood history); 60…", "slow: p95 0.20 s vs usual…"): the glance is the
// sentence's first clause (up to ';', else before its bracket) when that clause fits the glance's words, before any cut
const CLAUSE_WORDS = GLANCE_WORDS;
const words = text => String(text || '').split(/\s+/).filter(Boolean);
export const glanceWords = text => {
  const w = words(text);
  if (w.length <= GLANCE_WORDS) return w.join(' ');
  const first = String(text).split(';')[0];
  const balanced = (first.match(/\(/g) || []).length === (first.match(/\)/g) || []).length;
  if (balanced && words(first).length <= CLAUSE_WORDS) return words(first).join(' ');
  const head = first.split(' (')[0];
  if (words(head).length <= CLAUSE_WORDS) return words(head).join(' ');
  return `${w.slice(0, GLANCE_WORDS).join(' ')}…`;
};

/** The row's drawer: the service's full detail and, when one is offered, its Restart… (the existing confirmed flow). */
export function ServiceRowDrawer({row, svc}) {
  return <div data-testid={`system-card-${row.name}`} data-health={svc.health} data-degrading={svc.degrading ? 'true' : 'false'}>
    <ServiceDetail svc={svc} />
    {/* T-3960: the state and figures first; Restart, a write, is never the drawer's first control */}
    {row.panel ? <RestartOpener title={svc.title} panel={row.panel} /> : null}
  </div>;
}

function ServiceName({row, svc}) {
  const drawer = useDrawer();
  return <button type="button" className="ui-plain" data-testid={`service-row-${row.name}`} data-health={row.health}
    title={`${row.title}: state, figures${row.panel ? ' and Restart' : ''}`}
    onClick={() => drawer.open({id: `service:${row.name}`, title: row.title, body: <ServiceRowDrawer row={row} svc={svc} />})}>
    {row.title}</button>;
}

/** Spec row S4: every service in ONE table: state, since when, memory, last error in plain words; Restart in the drawer. */
function ServicesTable({rows, byId}) {
  const columns = [
    {key: 'name', header: 'Service', render: r => <ServiceName row={r} svc={byId[r.id]} />, sortValue: r => r.title},
    {key: 'state', header: 'State', render: r => <Chip tone={r.tone}>{r.state}</Chip>, sortValue: r => r.tone},
    {key: 'since', header: 'Since', render: r => <span title={r.sinceTitle}>{r.since}</span>},
    {key: 'memory', header: 'Memory', render: r => (r.memoryWatch ? <Chip tone="act">{r.memory}</Chip> : r.memory)},
    // a glance on the face (at most six words); the whole sentence is the cell's tooltip and the row's drawer
    {key: 'error', header: 'Last error', render: r => <span title={r.error}>{glanceWords(r.error)}</span>},
  ];
  return <div data-testid="services-table"><DataTable label="Services" columns={columns} rows={rows} rowKey={r => r.id} /></div>;
}

/** The Overall tile's drawer: the parts that are not fine and the watchdog. */
export function OverallDetail({board}) {
  const head = mapBoard(board).header;
  const parts = overallParts(board);
  return <div data-testid="board-overall">
    <p className={styles.line}>{parts.names.length ? `${parts.heading}: ${parts.names.join(', ')}` : `${parts.none.charAt(0).toUpperCase()}${parts.none.slice(1)}.`}{head.computedAt ? ` · as of ${head.computedAt}` : ''}</p>
    {parts.reasons.map(r => <p key={r} className={styles.line} data-testid="board-overall-reason">{r}</p>)}
    <p className={styles.line} data-testid="board-watchdog" data-state={head.watchdog.state} title={head.watchdog.title || undefined}>
      Watchdog: {WATCHDOG_WORDS[head.watchdog.state] || plainCode(head.watchdog.state)}{head.watchdog.detail ? ` · ${head.watchdog.detail}` : ''}{head.watchdog.title ? ` · ${head.watchdog.title}` : ''}</p>
    {head.watchdog.memory ? <p className={styles.line} data-testid="board-memory">{head.watchdog.memory}</p> : null}
  </div>;
}

function ReliabilityTiles({card}) {
  return <div data-testid="reliability-slot" data-level={card.level}>
    {card.tiles.length ? <div className={styles.tiles}>{card.tiles.map(t => <div key={t.id} className={styles.tile} data-testid={`reliability-${t.id}`} data-level={t.level} title={t.title}>
      <StatTile label={t.label} value={t.value} state={t.level === 'watch' ? <GlanceDot level="watch" /> : null} />
    </div>)}</div> : <p className="ui-state" title={card.headline}>{card.word}</p>}
  </div>;
}

function ReliabilityDetail({card}) {
  return <div data-testid="reliability-detail" className={styles.detail}>
    <p className={styles.line}>{card.headline}</p>
    {card.lines.map(l => <section key={l.id} data-level={l.level}>
      <h3 className={styles.sub}><GlanceDot level={l.level} />{l.title}</h3>
      <p className={styles.line}>{l.text}</p>
      {l.todo ? <p className={styles.warn}>What to do: {l.todo}</p> : null}
      {l.notes.map(n => <p key={n} className={styles.line}>{n}</p>)}
    </section>)}
  </div>;
}

const couldNot = (what, reason) => `${what} could not be read${reason ? `: ${reason}` : ''}`;

/**
 * The service cards (one per service, or one card saying the board could not be read), data collection and daily
 * reliability. Inputs are view parts ({body, failed, reason}); `now` decides the restart panel's age words.
 */
export function serviceSectionCards({board, restarts, collection, reliability, now = Date.now()}) {
  const memory = memoryLines(reliability.body);
  // Spec row S4: one table card for every service (was one card each); the restart offer lives in each row's drawer
  const list = board.body ? serviceCards(board.body) : [];
  const deploys = (Array.isArray(reliability.body?.measures) ? reliability.body.measures : []).find(m => m?.id === 'deploys');
  const appToday = deploys?.status === 'measured' && Number.isFinite(deploys.stack_restarts) ? deploys.stack_restarts : null;
  const rows = list.map(svc => serviceRow(svc, {memory: memory[svc.id.replace(/^svc-/, '')] || null, restarts: restarts.body, appToday,
    panel: svc.health === 'RESTING' ? null : restartPanel(svc, restarts.body, {now, stateError: restarts.failed && !restarts.body})}));
  const byId = Object.fromEntries(list.map(svc => [svc.id, svc]));
  const rank = {crit: 0, act: 1, ok: 2};
  const worst = rows.reduce((w, r) => (rank[r.tone] ?? 2) < (rank[w] ?? 2) ? r.tone : w, 'ok');
  const up = rows.filter(r => r.fine).length;
  const services = board.body ? [{id: 'services', title: 'Services', urgency: urgencyOf(worst), count: rows.length,
    chip: <Chip tone={worst}>{`${up} of ${rows.length} fine`}</Chip>,
    ...(list.some(svc => String(svc.freshness?.state || '').toUpperCase() === 'STALE') ? {state: 'stale'} : {}),
    asOf: board.body.computed_at || null, staleAfterS: 120,
    body: <ServicesTable rows={[...rows].sort((a, b) => (rank[a.tone] ?? 2) - (rank[b.tone] ?? 2))} byId={byId} />,
    rows, services: list,
  }] : [{id: 'services', title: 'Services', urgency: 'act', state: 'na', reason: couldNot('The operations board', board.reason),
    body: <p className="ui-state" role="alert">{couldNot('The operations board', board.reason)}</p>}];
  const data = dataCollectionCard(collection.body, {failed: collection.failed && !collection.body});
  const daily = reliabilityCard(reliability.body, {failed: reliability.failed && !reliability.body});
  return [
    ...services,
    {id: 'data', title: 'Data collection', chip: data.word ? <Chip tone={data.tone}>{data.word}</Chip> : null, urgency: urgencyOf(data.tone),
      ...(data.state === 'na' ? {state: 'na', reason: data.lines[0]} : {}), asOf: data.asOf || null, staleAfterS: 300,
      body: <DataCollectionBody card={data} />, detail: <DataCollectionDetail card={data} />},
    {id: 'reliability', title: 'Daily reliability', urgency: daily.level, chip: daily.day ? <span className="ui-age">{daily.day}</span> : null,
      body: <ReliabilityTiles card={daily} />, detail: <ReliabilityDetail card={daily} />},
  ];
}
