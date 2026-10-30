'use client';
// T-1403 P5 (T-1394 section 6.8): System › Services (T-2445: was System › Health; the plain-word health screen is now
// SystemStatus.jsx and this page is its technical tab one level down) on the one-layout template.
// Container only: the operations board (useOpsBoard, the one key System › AI and the shell share), the nightly jobs
// (useBatchHealth) and the Kite session (useKiteStatus; never on the development PC) -> ./system-screens (KPIs and card
// views) -> PageLayout. Nothing of the old overview is lost: the Kite login (state, Log in on Kite, cash line, key and
// checks link), the F&O ban-list load, one card per service, the nightly jobs with the stale-backtest warning and the
// research scans, Kite API use per family, and every setting with its search (read only when opened: the 56 KB
// settings read no longer runs on load). Session, SHADOW, Kite OK and open risk live in the Market & status panel.
// Read-only except the Kite login, the ban-list load and (T-1519) asking the host watchdog to restart a failing service.
// Places, modifies or cancels no order.
import {useDeferredValue, useMemo, useState} from 'react';
import dynamic from 'next/dynamic';
import {PageLayout, Chip, Sparkline, useDrawer} from '@/components/ui';
import {useOpsBoard} from '@/hooks/useOpsBoard';
import {mapBoard} from '@/components/ai/model';
import {useBatchHealth, useDataCollection, useKiteStatus, useSettingsOverview} from '@/hooks/useSystem';
import {dataCollectionCard} from './data-collection';
import DataCollectionBody from './DataCollection';
import {banListHint} from '@/lib/batch-health';
import BanListPanel from '@/components/BanListPanel';
import KiteLoginSection from './KiteLoginSection';
import {afterCloseChainView, settingsGroups} from './model';
import {SourceLinks} from '@/components/ui/SourceLinks';
import {plainCode} from '@/lib/plain-words';

// T-1801: the board's watchdog verdict (components/ai/model healthChip) in words; data-state keeps the code
const WATCHDOG_WORDS = {OK: 'checking every service', WARN: 'running, but reports a problem', FAULT: 'not checking services',
  UNAVAILABLE: 'not reporting to the board'};
import {useRestartState} from '@/hooks/useServiceRestart';
import {RestartOpener} from './ServiceRestart';
import {restartPanel} from './restart-model';
import {healthKpis, healthPlaced, healthTone, healthWord, jobsCard, kiteUseRows, overallParts, serviceCards} from './system-screens';
import {kiteUsageSummary} from './kite-usage';
import {slowCard} from './SlowPages';
import {layoutPhase} from '@/lib/poll-cadence';
import {orderedSections, urgencyOf} from '@/lib/urgency';
import {useShellSession} from '@/lib/shell-session';
import styles from './SystemScreens.module.css';

// The scans live inside a user-opened drawer; keep their polling, table and status code out of System's first load.
const ResearchOperations = dynamic(() => import('@/components/session/ResearchOperations'), {
  loading: () => <p role="status" className="ui-state">Loading research scans…</p>,
});

/** KiteLoginSection draws its own folding section on the old page; inside a card the card is the frame: its title and
 * state tag ("Zerodha Kite login CONNECTED") stay as the first line, and `data-open` says whether it needs attention. */
function Bare({id, title, children, open = false}) {
  return <div data-system-section={id} data-open={open ? 'true' : 'false'}><h3 className={styles.sub}>{title}</h3>{children}</div>;
}

function Rows({rows}) {
  return <dl className={styles.rows}>{rows.map(r => <div key={r.key || r.id || r.name} className={styles.row} data-row={r.id || r.key} data-family={r.id || undefined} title={r.title || r.ranTitle || undefined}>
    <dt title={r.title || r.ranTitle || r.name}>{r.name}</dt><dd data-tone={r.tone} title={r.title || r.ranTitle || undefined}>{r.text ?? r.status}{r.ran ? ` · ${r.ran.replace('Last run ', '')}` : ''}</dd>
  </div>)}</dl>;
}

/** Every setting, searchable (the read starts when this opens). Secret values arrive as set / not set. */
export function SettingsSearch() {
  const settings = useSettingsOverview();
  const [query, setQuery] = useState('');
  const rows = Array.isArray(settings.data?.settings) ? settings.data.settings : [];
  // T-1405 (e): typing stays instant; the filtered list follows at lower priority (React useDeferredValue)
  const shown = useDeferredValue(query);
  const groups = useMemo(() => settingsGroups(rows, shown), [rows, shown]);
  return <div data-testid="system-settings">
    <label className="ui-sr" htmlFor="system-settings-search">Search settings</label>
    <input id="system-settings-search" className={styles.search} type="search" aria-label="Search settings" placeholder="Name, group, or value"
      onChange={e => setQuery(e.target.value)} />
    {settings.isError ? <p role="alert" className="ui-state">Settings overview is unavailable.</p> : null}
    {settings.isPending ? <p role="status" className="ui-state">Loading settings…</p>
      : groups.length ? groups.map(({group, title, rows: list}) => <details className={styles.group} key={group} aria-label={title} open={Boolean(shown.trim())}>
        <summary><span>{title}</span><span>{list.length}</span></summary>
        <dl>{list.map(row => <div key={row.key}><dt title={row.meaning}>{row.label}</dt>
          <dd title={row.hover}>{row.lines ? <ul className={styles.valueLines}>{row.lines.map(([k, v]) => <li key={k}><span>{k}</span><b>{v}</b></li>)}</ul> : row.text}<SourceLinks evidence={row.evidence} /></dd></div>)}</dl>
      </details>)
      : <p role="status" className="ui-state">{rows.length ? 'No settings match this search.' : 'No settings were returned.'}</p>}
  </div>;
}

/** Opens the research scans in the drawer (they read the ideas and scan status only then). */
function OpenScans() {
  const drawer = useDrawer();
  return <button type="button" className={styles.btn} onClick={() => drawer.open({id: 'card:scans', title: 'Research scans',
    body: <div data-testid="system-research-scans"><ResearchOperations now={Date.now()} /></div>})}>Research scans</button>;
}

/** Opens every setting in the drawer (the list is read and drawn only then). */
function OpenSettings() {
  const drawer = useDrawer();
  return <button type="button" className={styles.btn} onClick={() => drawer.open({id: 'card:settings', title: 'Every setting', body: <SettingsSearch />})}>Search every setting</button>;
}

function ServiceBody({svc}) {
  return <div data-testid={`system-card-${svc.id.replace(/^svc-/, '')}`} data-health={svc.health} data-degrading={svc.degrading ? 'true' : 'false'}>
    <p className={styles.lead} data-tone={healthTone(svc.health)}>{svc.word}{svc.degrading ? ' · slowing' : ''}</p>
    <p className={styles.line}>{svc.line}</p>
    {svc.reasons.length ? <ul className={styles.warn} aria-label="Why it is degrading">{svc.reasons.map(r => <li key={r}>{r}</li>)}</ul> : null}
    {svc.message ? <p className={styles.line}>{svc.message}</p> : null}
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

export default function SystemHealth({config, kiteConfig = null}) {
  const dev = config?.machine?.role === 'dev';
  const board = useOpsBoard();
  const batch = useBatchHealth();
  const kite = useKiteStatus({enabled: !dev});
  const settled = q => (q.isError ? null : q.data);
  const kpis = healthKpis({
    board: settled(board), batch: settled(batch), kite: dev ? undefined : kite.isError ? null : kite.data,
    errors: {board: board.isError, batch: batch.isError, kite: kite.isError}, dev, now: Date.now(), kiteAt: kite.dataUpdatedAt || null,
  });
  const boardAt = board.data?.computed_at || null;
  const jobs = jobsCard(batch.data, board.data);
  const chain = afterCloseChainView(batch.data?.chain);
  const usage = board.data?.header?.kite_usage || null;
  const services = serviceCards(board.data);
  const restarts = useRestartState();
  // the watchdog (it checks every service and restarts a stuck one) and the slow parts are the drawer of Overall
  const overallKpi = kpis.find(k => k.id === 'overall');
  if (overallKpi && board.data) {
    const head = mapBoard(board.data).header;
    const parts = overallParts(board.data);
    overallKpi.detail = <div data-testid="board-overall">
      <p className={styles.line}>{parts.names.length ? `${parts.heading}: ${parts.names.join(', ')}` : `${parts.none.charAt(0).toUpperCase()}${parts.none.slice(1)}.`}{head.computedAt ? ` · as of ${head.computedAt}` : ''}</p>
      {parts.reasons.map(r => <p key={r} className={styles.line} data-testid="board-overall-reason">{r}</p>)}
      <p className={styles.line} data-testid="board-watchdog" data-state={head.watchdog.state} title={head.watchdog.title || undefined}>
        Watchdog: {WATCHDOG_WORDS[head.watchdog.state] || plainCode(head.watchdog.state)}{head.watchdog.detail ? ` · ${head.watchdog.detail}` : ''}{head.watchdog.title ? ` · ${head.watchdog.title}` : ''}</p>
      {head.watchdog.memory ? <p className={styles.line} data-testid="board-memory">{head.watchdog.memory}</p> : null}
    </div>;
  }
  // Kite API use per family (quotes, candle history, other calls) is the drawer of its KPI
  const summary = kiteUsageSummary(usage, board.isError ? 'Operations summary unavailable' : '');
  const useKpi = kpis.find(k => k.id === 'kiteuse');
  if (useKpi) useKpi.detail = <div data-testid="kite-usage" data-status={usage?.status || (board.isError ? 'UNAVAILABLE' : 'LOADING')}>
    <p className={styles.line} data-tone={summary.tone}>{summary.text}</p><Rows rows={kiteUseRows(board.data)} /></div>;
  const missingBan = Boolean(banListHint(batch.data));
  const phase = layoutPhase(useShellSession());
  // T-1661 dev perf capture: something over budget is act-now and sits right after the Kite card; all within budget is
  // information and goes last (no card when the capture is off)
  const slow = slowCard(board.data);
  // T-2124: what each dataset holds, its gaps in the last 20 sessions and today's ticks (content-height card)
  const collection = useDataCollection();
  const data = dataCollectionCard(collection.isError ? null : collection.data, {failed: collection.isError, loading: collection.isPending});

  const cards = [
    {id: 'kite', title: 'Kite and ban list', chip: missingBan ? <Chip tone="crit">ban list missing</Chip> : null, body: <>
      <KiteLoginSection config={kiteConfig || config} Section={Bare} />
      {/* owner 20 Oct: the F&O ban-list load is a morning action like the Kite login, so it sits right under it */}
      <BanListPanel missing={missingBan} onLoaded={() => batch.refetch()} />
      <p className={styles.links}><a href="/system?view=checks">Today's checks and readiness →</a><a href="/system?view=accounts">Broker accounts and imports →</a></p>
    </>},
    ...(slow && slow.urgent ? [slow] : []),
    // T-1623: the same answer as the Nightly jobs tile and the Jobs service card (system-screens jobsHealth)
    {id: 'jobs', title: 'Nightly jobs', chip: batch.data || board.data ? <Chip tone={healthTone(jobs.health)}>{healthWord(jobs.health)}</Chip> : null, asOf: batch.data?.observed_at || batch.data?.as_of || null, staleAfterS: 600,
      body: <>
        {batch.isError ? <p role="alert" className={styles.warn}>Nightly job status is unavailable.</p> : null}
        {jobs.staleBacktest ? <p className={styles.warn} role="status" title={jobs.staleBacktest.title}>{jobs.staleBacktest.text}</p> : null}
        {batch.isPending ? <p role="status" className="ui-state">Checking nightly jobs…</p> : batch.isError ? null : <Rows rows={jobs.rows} />}
        {batch.isError ? null : chain.available ? <div data-testid="after-close-chain" aria-label="After-close chain">
          <h3 className={styles.sub}>After-close chain</h3>
          <Rows rows={chain.jobs} />
          {chain.finished ? <p className={styles.line}>Chain ended {chain.finished}</p> : <p className={styles.line}>Chain has not ended yet.</p>}
          {chain.closeLine ? <p className={styles.line}>{chain.closeLine}</p> : null}
        </div> : <p className={styles.line} data-testid="after-close-chain-not-run">After-close chain: not run yet.</p>}
      </>,
      // the research scans (run a scan, its progress, service health) need room: they open in the drawer
      footer: <OpenScans />},
    {id: 'data', title: 'Data collection', chip: data.word ? <Chip tone={data.tone}>{data.word}</Chip> : null,
      ...(data.state === 'na' ? {state: 'na', reason: data.lines[0]} : {}), asOf: data.asOf || null, staleAfterS: 300,
      body: <DataCollectionBody card={data} />},
    ...(board.data ? services.map(svc => ({id: svc.id, title: svc.title, chip: chipOf(svc, restartPanel(svc, restarts.data, {now: Date.now(), stateError: restarts.isError && !restarts.data})),
      // T-1284: a service whose data is over its own budget greys as STALE (the board's freshness state, not a guess)
      ...(String(svc.freshness?.state || '').toUpperCase() === 'STALE' ? {state: 'stale'} : {}),
      asOf: boardAt, staleAfterS: 120, body: <ServiceBody svc={svc} />, full: serviceFull(svc), footer: svc.footer}))
      : [{id: 'services', title: 'Services', state: board.isError ? 'na' : 'ok', reason: board.isError ? 'the operations board did not answer' : undefined,
        body: <p className="ui-state" role="status">Reading the operations board…</p>}]),
    ...(slow && !slow.urgent ? [slow] : []),
    {id: 'settings', title: 'Every setting', body: <>
      <p className={styles.line}>Grouped values from the read-only settings overview, with search. Secret values are never shown.</p>
      <OpenSettings />
      <p className={styles.links}><a href="/system?view=settings">Rules and data sources →</a></p>
    </>, detail: <SettingsSearch />},
  ].map(card => {
    const service = services.find(svc => card.id === svc.id);
    const level = card.id === 'kite' ? (missingBan ? 'act' : urgencyOf(kpis.find(k => k.id === 'kite')?.state))
      : card.id === 'jobs' ? urgencyOf(healthTone(jobs.health))
        : card.id === 'data' ? urgencyOf(data.tone)
        : service ? urgencyOf(healthTone(service.health))
          : card.id === 'slow' && slow?.urgent ? 'act' : 'info';
    return {...card, urgency: level};
  });
  const orderedCards = orderedSections('system', phase, cards, card => card.urgency);
  // CLS 0 (was 0.39 live; T-2163 0.06-0.25): the grid is placed once every read that decides a card's place or height has
  // answered or failed (system-screens healthPlaced); the cards then never move on load.
  const placed = healthPlaced({board, kite, batch, collection, dev});
  return (
    <main className={styles.screen} data-page="system-services" data-system-page>
      <h1 className="ui-sr">System · Services</h1>
      <PageLayout label="System · Services" kpis={kpis} cards={placed ? orderedCards : []} />
    </main>
  );
}
