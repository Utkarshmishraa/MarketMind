'use client';
// System › Health, "is the machine fine, and can I trade?": two prepared reads (GET /api/ideas/view/system/health and,
// since the Jobs tab joined it (T-3409, owner 12 Nov 2026), /api/ideas/view/system/jobs: ./JobsCards.jsx).
//   KPI strip   Ready to trade · Kite (good until) · Services (n of m up) · Tonight's jobs · Backups · Overall
//   cards       act now first: Needs fixing, Ready for the session (T-3509: the staged readiness), Trading readiness (Kite login and expiry, ban list, calendar, today's data),
//               each service (state, slow replies, memory, data age, Restart…), data collection, slow pages, Automation,
//               the jobs (Needs a look, After-close jobs, Through the day, F&O ban list), daily reliability, Safety
//               (backups, incidents), Chrome notifications. The AI is its own page (/ai).
// A part that could not be read says so with its reason. Writes only what the owner presses (the Kite login link,
// Retry NSE fetch, the ban-list load, a research scan, a restart request through its drawer). Places, modifies or
// cancels no order.
import {useEffect} from 'react';
import {useCardAnchor} from '@/components/ui/card-anchor';
import {PageLayout, markHeld} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {heldRead, heldWords} from '@/lib/system-view-part';
import {useServedSchedule} from '@/hooks/query-core';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {offMarketMode} from '@/lib/ui-core/session-mode.js';
import {orderedSections} from '@/lib/urgency';
import {ChromeNotifyBody} from './ChromeNotify';
import {useJobsCards} from './JobsCards';
import {useStorageCards} from './StorageCards';
import {healthAreas, healthKpis, healthSummary} from './health-summary';
import {readinessCards, useKiteNotice} from './ReadinessCards';
import {OverallDetail, serviceSectionCards} from './ServiceCards';
import {slowCard} from './SlowPages';
import {overallKpi} from './system-screens';
import {safeVerdict} from './safe-verdict';
import styles from './SystemScreens.module.css';

/** Owner 12 Nov 2026: the one "Safe to trade?" answer at the top, with its reasons (./safe-verdict.js). */
export function SafeToTrade({verdict}) {
  return <section className={styles.safe} aria-label="Safe to trade?" data-testid="safe-to-trade" data-tone={verdict.tone}>
    <p className={styles.safeHead}><span>Safe to trade?</span> <span className="ui-chip" data-tone={verdict.tone} data-testid="safe-word">{verdict.word}</span></p>
    {verdict.reasons.length ? <ul className={styles.safeReasons} data-testid="safe-reasons">
      {verdict.reasons.map(r => <li key={r.id} data-reason={r.id}>{r.text}{r.todo ? <small> · {r.todo}</small> : null}</li>)}
      {verdict.more ? <li>{`+${verdict.more} more below`}</li> : null}
    </ul> : <p className={styles.line}>{verdict.note}</p>}
  </section>;
}

export default function HealthView() {
  const view = useSystemView('health');
  const jobsPart = useJobsCards();
  const storageCards = useStorageCards().cards;   // UI refinement ST5: the stores and backups live on Health
  const notice = useKiteNotice();
  const schedule = useServedSchedule();
  const session = useShellSession();
  const [board, jobs, storage] = ['board', 'jobs', 'storage'].map(view.part);
  const stages = view.part('readiness');   // T-3509: the staged readiness (the go / no-go reads the same view)
  const summary = healthSummary({board: board.body, batch: jobs.body, storage: storage.body,
    failed: {board: board.failed && !board.body, storage: storage.failed && !storage.body}, session, schedule});
  const placed = !view.isPending;
  const overall = overallKpi({board: board.body, failed: board.failed && !board.body});
  if (board.body) overall.detail = <OverallDetail board={board.body} />;
  const kpis = [...healthKpis(summary, placed, stages), overall];
  // the morning start opens /system#kite: bring the Kite row into view
  useEffect(() => {
    if (placed && window.location.hash === '#kite') document.getElementById('kite')?.scrollIntoView({block: 'center'});
  }, [placed]);
  // back from the Kite login (its notice): the Kite row is read again at once, not at the board's next build
  useEffect(() => { if (notice) view.rebuild(['board']).catch(() => view.refetch()); }, [notice]);   // eslint-disable-line react-hooks/exhaustive-deps
  const onBan = () => view.rebuild(['board']).catch(() => view.refetch());
  const slow = slowCard(board.body, {offMarket: offMarketMode(session)});
  // T-3944: a failed refresh after a good answer keeps that answer; each card drawn from this read says it could not be
  // read and the time of what it shows. The jobs and storage cards come from their own reads and mark themselves.
  const held = heldRead(view);
  const cards = placed ? [
    ...[
      ...readinessCards({summary, areas: healthAreas(summary), board: board.body, onBan, stages}),
      ...(slow ? [{...slow, urgency: slow.urgent ? 'act' : slow.watch ? 'watch' : 'info'}] : []),
      ...serviceSectionCards({board, restarts: view.part('restarts'), collection: view.part('collection'), reliability: view.part('reliability')}),
    ].map(card => markHeld(card, held)),
    ...jobsPart.cards,
    ...storageCards,
    // UI refinement S10: the state is the card's first row, never a chip saying it again
    {id: 'chrome-notify', title: 'Chrome notifications', urgency: 'info', body: <ChromeNotifyBody />},
  ] : [];
  const ordered = orderedSections('system', layoutPhase(session), cards, card => card.urgency);
  useCardAnchor(ordered.length);   // an old Jobs address lands on #jobs-chain once that card is drawn
  const top = !placed ? <p className="ui-state" role="status" data-testid="health-loading">Checking every part of MarketMind…</p>
    : view.isError && !held ? <p className="ui-state" role="alert" data-testid="health-failed">{board.reason}</p>
      : <>{held ? <p className="ui-state" role="status" data-testid="health-held">{`Health ${heldWords(held)}: each card shows its last good answer.`}</p> : null}
        {notice ? <p className="ui-state" role="status" data-testid="health-kite-notice">{notice}</p> : null}<SafeToTrade verdict={safeVerdict(summary, stages.body)} /></>;
  return (
    <main className={styles.screen} data-page="system-health" data-system-page>
      <h1 className="ui-sr">System · Health</h1>
      <PageLayout label="System · Health" kpis={kpis} cards={ordered} top={top} />
    </main>
  );
}
