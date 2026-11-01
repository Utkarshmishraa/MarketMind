'use client';
// T-1403 P5 / T-2507 (design 4 and 8.2): System › Services and jobs on the one-layout template (the Jobs tab joined it).
//   KPI strip   Overall (the worst service card; its drawer: the parts, the watchdog) · Tonight's jobs · Failed · Warnings ·
//               Next run · Chain ended (jobs-model.js jobsKpis)
//   cards       ranked act now first: Needs a look (jobs that failed or warn) · one card per service (Running / Check,
//               "Slow replies", data age; Restart… on a failing one) · Data collection · After-close jobs · Through the
//               day (the Research scans open from its foot) · F&O ban list (the loader) · Slow pages · Daily reliability
// One place per fact: Kite API use is on Kite and accounts, incidents and the readiness checks on Health, every setting on
// Storage and settings. Container only: the operations board (useOpsBoard, shared with the shell and System › AI), the
// nightly jobs (batch-health), AIAD's job overview, the served session calendar, data collection and reliability ->
// system-screens.js / jobs-model.js / data-collection.js / reliability-model.js -> PageLayout.
// Read-only except (T-1519) asking the host watchdog to restart a failing service and the ban-list load. Places no order.
import dynamic from 'next/dynamic';
import {PageLayout, Chip, Sparkline, StatTile, useDrawer} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {mapBoard} from '@/components/ai/model';
import {useBatchHealth, useBatchOverview, useDataCollection, useReliability} from '@/hooks/useSystem';
import {useServedSchedule} from '@/hooks/query-core';
import BanListPanel from '@/components/BanListPanel';
import {dataCollectionCard} from './data-collection';
import DataCollectionBody, {DataCollectionDetail} from './DataCollection';
import {plainCode} from '@/lib/plain-words';
import {useRestartState} from '@/hooks/useServiceRestart';
import {RestartOpener} from './ServiceRestart';
import {restartPanel} from './restart-model';
import {healthPlaced, healthTone, healthWord, overallKpi, overallParts, serviceCards} from './system-screens';
import {jobRows, jobsCardPlan, jobsKpis, nextChainRun} from './jobs-model';
import {jobRowsBody} from './JobRows';
import {memoryLines, reliabilityCard} from './reliability-model';
import {slowCard} from './SlowPages';
import GlanceRows, {GlanceDot} from '@/components/ui/GlanceRows';
import {layoutPhase} from '@/lib/poll-cadence';
import {orderedSections, urgencyOf} from '@/lib/urgency';
import {useShellSession} from '@/lib/shell-session';
import styles from './SystemScreens.module.css';

// T-1801: the board's watchdog verdict (components/ai/model healthChip) in words; data-state keeps the code
const WATCHDOG_WORDS = {OK: 'checking every service', WARN: 'running, but reports a problem', FAULT: 'not checking services',
  UNAVAILABLE: 'not reporting to the board'};
const JOBS_POLL_MS = 30_000;

// The scans live inside a user-opened drawer; keep their polling, table and status code out of System's first load.
const ResearchOperations = dynamic(() => import('./ResearchOperations'), {
  loading: () => <p role="status" className="ui-state">Loading research scans…</p>,
});

/** Opens the research scans in the drawer (they read the ideas and scan status only then). */
function OpenScans() {
  const drawer = useDrawer();
  return <button type="button" className="ui-btn" onClick={() => drawer.open({id: 'card:scans', title: 'Research scans',
    body: <div data-testid="system-research-scans"><ResearchOperations now={Date.now()} /></div>})}>Research scans</button>;
}

/** T-2532: a service card's face: its state, how slow its replies are and its data age as glance rows; why it slows and
 *  its message open in the drawer (ServiceDetail). */
function ServiceBody({svc, memory}) {
  const level = {ok: 'info', act: 'watch', crit: 'act'}[healthTone(svc.health)];
  const rows = [
    {key: 'state', label: 'State', value: `${svc.word}${svc.degrading ? ' · slowing' : ''}`, level, title: svc.title,
      sentence: [svc.line, ...svc.reasons, svc.message].filter(Boolean).join('. ') || undefined, detail: <ServiceDetail svc={svc} />},
    ...(svc.p95 ? [{key: 'p95', label: 'Slow replies', value: svc.p95}] : []),
    // T-2603: its memory now, of its limit, and the growth since its container started (the watchdog's hourly samples);
    // the row is always there (CLS 0: the reliability read lands after the grid is placed)
    memory ? {key: 'memory', label: 'Memory', value: memory.value, ...(memory.level === 'watch' ? {level: 'watch'} : {}), sentence: memory.sentence}
      : {key: 'memory', label: 'Memory', value: '—', sentence: 'No memory sample of this service today yet (the watchdog samples every hour).'},
    ...(svc.age ? [{key: 'age', label: 'Data age', value: `${svc.age}${svc.late ? ' · late' : ''}`, tone: svc.late ? 'act' : undefined,
      sentence: svc.freshness?.detail}] : []),
    ...(svc.reasons.length ? [{key: 'why', label: 'Why it slows', value: String(svc.reasons.length), level: 'watch', title: `${svc.title}: why it slows`,
      detail: <ul className={styles.causes} aria-label="Why it is degrading">{svc.reasons.map(r => <li key={r}>{r}</li>)}</ul>}] : []),
    ...(svc.message ? [{key: 'note', label: 'Service note', sentence: svc.message, title: `${svc.title}: note`}] : []),
  ];
  return <div data-testid={`system-card-${svc.id.replace(/^svc-/, '')}`} data-health={svc.health} data-degrading={svc.degrading ? 'true' : 'false'}>
    <GlanceRows scope={svc.id} label={svc.title} rows={rows} />
  </div>;
}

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

// T-1519: a failing service's header carries Restart… beside its state chip: the drawer has why, the cost, the command
// and the confirmed Restart (ServiceRestart.jsx); the card's own body and size are unchanged
const chipOf = (svc, panel) => <>{panel ? <RestartOpener title={svc.title} panel={panel} /> : null}<Chip tone={healthTone(svc.health)}>{healthWord(svc.health)}</Chip></>;

const serviceFull = svc => <>
  <dl className={styles.rows}>{svc.stats.map(s => <div key={s.key} className={styles.row}><dt>{s.label}{s.unit ? ` (${s.unit})` : ''}</dt><dd>{s.value ?? '—'}</dd></div>)}</dl>
  <p className={styles.line}>Latency, 24 h</p>
  <Sparkline points={svc.sparkline} label={svc.sparklineLabel} width={160} height={28} />
</>;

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

/** The Overall tile's drawer: the parts that are not fine and the watchdog. */
function OverallDetail({board}) {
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

export default function SystemHealth() {
  const board = useOpsBoard();
  const batch = useBatchHealth({pollMs: JOBS_POLL_MS});
  const overview = useBatchOverview({pollMs: JOBS_POLL_MS});
  const schedule = useServedSchedule();
  const collection = useDataCollection();
  const reliability = useReliability();
  const restarts = useRestartState();
  const phase = layoutPhase(useShellSession());
  const settled = q => (q.isError ? null : q.data ?? null);

  // the jobs (was System › Jobs): every word, level and order is jobs-model.js
  const jobsReady = overview.status !== 'pending' && batch.status !== 'pending';
  const next = nextChainRun(schedule, Date.now(), settled(batch)?.chain || null);
  const rows = jobsReady ? jobRows({health: settled(batch), overview: settled(overview), next}) : [];
  const overall = overallKpi({board: settled(board), failed: board.isError});
  if (board.data && !board.isError) overall.detail = <OverallDetail board={board.data} />;
  const kpis = [overall, ...jobsKpis({health: settled(batch), rows, next, ready: jobsReady, failed: {health: batch.isError, overview: overview.isError}})];
  const jobsAt = settled(batch)?.observed_at || settled(overview)?.observed_at || null;
  const plans = jobsReady ? jobsCardPlan(rows, {health: settled(batch), overviewFailed: overview.isError, healthFailed: batch.isError}) : [];
  const jobCards = plans.map(p => (p.id === 'ban'
    ? {id: 'ban', title: p.title, urgency: p.missing ? 'act' : 'info', chip: p.missing ? <Chip tone="crit">Not loaded</Chip> : null,
      // T-2532: the face says it in a few words; the sentence is the card's drawer
      body: <>
        <p className="ui-state">{p.missing ? 'Not loaded: paste it below' : 'Load by hand'}</p>
        <BanListPanel missing={p.missing} onLoaded={() => batch.refetch()} />
      </>,
      detail: <p className={styles.line}>{p.missing ? 'Today’s list was not loaded by the nightly job: paste it in the loader on this card.' : 'Load or replace a day’s list by hand when the nightly job could not.'}</p>}
    : {id: `jobs-${p.id}`, title: p.title, urgency: p.urgency, count: p.rows.length, state: p.state, reason: p.reason,
      footer: p.id === 'other' ? <OpenScans /> : null, ...(jobsAt ? {asOf: jobsAt, staleAfterS: 600} : {}), body: jobRowsBody(p)}));

  const boardAt = board.data?.computed_at || null;
  const services = serviceCards(board.data);
  // T-1661 dev perf capture: something over budget is act-now and leads; all within budget is information and goes last
  const slow = slowCard(board.data);
  // T-2124: what each dataset holds, its gaps in the last 20 sessions and today's ticks (content-height card)
  const data = dataCollectionCard(settled(collection), {failed: collection.isError, loading: collection.isPending});
  // T-2443 / T-2507 (8.2: moved from Health): the daily reliability numbers (watch only where a configured limit is crossed)
  const daily = reliabilityCard(settled(reliability), {failed: reliability.isError});
  const memory = memoryLines(settled(reliability));   // T-2603: one line per service card

  const cards = [
    ...(slow && slow.urgent ? [slow] : []),
    ...(board.data ? services.map(svc => ({id: svc.id, title: svc.title, chip: chipOf(svc, restartPanel(svc, restarts.data, {now: Date.now(), stateError: restarts.isError && !restarts.data})),
      // T-1284: a service whose data is over its own budget greys as STALE (the board's freshness state, not a guess)
      ...(String(svc.freshness?.state || '').toUpperCase() === 'STALE' ? {state: 'stale'} : {}),
      asOf: boardAt, staleAfterS: 120, body: <ServiceBody svc={svc} memory={memory[svc.id.replace(/^svc-/, '')]} />, full: serviceFull(svc), footer: svc.footer, urgency: urgencyOf(healthTone(svc.health))}))
      : [{id: 'services', title: 'Services', state: board.isError ? 'na' : 'ok', reason: board.isError ? 'the operations board did not answer' : undefined, urgency: 'info',
        body: <p className="ui-state" role="status">Reading the operations board…</p>}]),
    {id: 'data', title: 'Data collection', chip: data.word ? <Chip tone={data.tone}>{data.word}</Chip> : null, urgency: urgencyOf(data.tone),
      ...(data.state === 'na' ? {state: 'na', reason: data.lines[0]} : {}), asOf: data.asOf || null, staleAfterS: 300,
      body: <DataCollectionBody card={data} />, detail: <DataCollectionDetail card={data} />},
    ...jobCards,
    ...(slow && !slow.urgent ? [slow] : []),
    {id: 'reliability', title: 'Daily reliability', urgency: daily.level, chip: daily.day ? <span className="ui-age">{daily.day}</span> : null,
      body: <ReliabilityTiles card={daily} />, detail: <ReliabilityDetail card={daily} />},
  ].map(card => ({...card, urgency: card.urgency || (card.id === 'slow' && slow?.urgent ? 'act' : 'info')}));
  const orderedCards = orderedSections('system', phase, cards, card => card.urgency);
  // CLS 0 (T-2163): the grid is placed once every read that decides a card's place or height has answered or failed
  // (system-screens healthPlaced, and the jobs); the cards then never move on load.
  const placed = healthPlaced({board, batch, collection}) && jobsReady;
  return (
    <main className={styles.screen} data-page="system-services" data-system-page>
      <h1 className="ui-sr">System · Services and jobs</h1>
      <PageLayout label="System · Services and jobs" kpis={kpis} cards={placed ? orderedCards : []}
        top={placed ? null : <p className="ui-state" role="status">Reading the services and jobs…</p>} />
    </main>
  );
}
