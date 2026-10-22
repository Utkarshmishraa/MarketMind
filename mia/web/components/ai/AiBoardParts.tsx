// T-1217: the AI board's pieces, built only from components/ui. Each takes a view from ./model (already worded and
// formatted) and shows it; none fetches or decides anything.
import type {ReactNode} from 'react';
import {Card, DataTable, EmptyState, Sparkline, StatTile, StatusChip} from '@/components/ui';
import type {Column} from '@/components/ui';
import type {AiSectionView, HeaderView, HelpedRow, JobRow, KnowledgeView, Stat, SystemCardView, UsefulRow} from './model';
import styles from './AiBoard.module.css';

function Stats({stats, label}: {stats: Stat[]; label: string}) {
  return (
    <div className={styles.stats} role="group" aria-label={label}>
      {stats.map((s) => <StatTile key={s.key} label={s.label} value={s.value} unit={s.unit} />)}
    </div>
  );
}

function HeaderTile({label, children, note, testId}: {label: string; children: ReactNode; note?: string | null; testId: string}) {
  return (
    <div className={styles.headerTile} data-testid={testId}>
      <span className={styles.headerLabel}>{label}</span>
      <div className={styles.chips}>{children}</div>
      {note ? <span className={styles.headerNote}>{note}</span> : null}
    </div>
  );
}

/** The strip across the top: overall state, Kite usage, watchdog, incidents today. */
export function BoardHeader({header}: {header: HeaderView}) {
  return (
    <>
      <HeaderTile label="Overall" testId="board-overall"
        note={header.degrading.length ? `Degrading: ${header.degrading.join(', ')}` : header.computedAt ? `as of ${header.computedAt}` : null}>
        <StatusChip state={header.overall.state} label={header.overall.label} />
        {header.session ? <span className={styles.headerNote}>Market {header.session.toLowerCase()}</span> : null}
      </HeaderTile>
      <HeaderTile label="Kite usage" testId="board-kite" note={header.kite.detail}>
        <StatusChip state={header.kite.state} label={header.kite.label} />
      </HeaderTile>
      <HeaderTile label="Watchdog" testId="board-watchdog" note={header.watchdog.title}>
        <StatusChip state={header.watchdog.state} detail={header.watchdog.detail || undefined} />
      </HeaderTile>
      <HeaderTile label="Incidents today" testId="board-incidents" note={header.incidents.latest}>
        <StatusChip state={header.incidents.state} label={header.incidents.count === null ? undefined : `${header.incidents.count} today`}
          detail={header.incidents.detail || undefined} />
      </HeaderTile>
    </>
  );
}

/** One card per system: health, DEGRADING (with the server's reasons), the numbers, and the 24 h trend. */
export function SystemCard({card}: {card: SystemCardView}) {
  const state = (
    <span className={styles.chips}>
      <StatusChip state={card.health} />
      {card.degrading ? <StatusChip state="DEGRADING" /> : null}
      {card.freshness ? <StatusChip state={card.freshness.state} detail={card.freshness.detail} /> : null}
    </span>
  );
  return (
    <Card id={`system-${card.id}`} title={card.title} state={state} meta={card.service} footer={card.footer}>
      <div data-testid={`system-card-${card.id}`} data-health={card.health} data-degrading={card.degrading ? 'true' : 'false'}>
        {card.reasons.length ? <ul className={styles.reasons} aria-label="Why it is degrading">{card.reasons.map((r) => <li key={r}>{r}</li>)}</ul> : null}
        {card.message ? <p className={styles.note}>{card.message}</p> : null}
        <Stats stats={card.stats} label={`${card.title} figures`} />
        <div className={styles.spark}>
          <StatTile label="Latency, 24 h" value={card.sparkline.some((v) => v !== null) ? 'per hour' : null}
            sparkline={<Sparkline points={card.sparkline} label={card.sparklineLabel} width={160} height={28} />} />
        </div>
      </div>
    </Card>
  );
}

const HELPED_COLUMNS: Column<HelpedRow>[] = [
  {key: 'task', header: 'Task', sortValue: (r) => r.task},
  {key: 'calls', header: 'Calls', align: 'end'},
  {key: 'ok', header: 'Answered', align: 'end'},
  {key: 'failed', header: 'Failed', align: 'end'},
];
const USEFUL_COLUMNS: Column<UsefulRow>[] = [
  {key: 'task', header: 'Task', sortValue: (r) => r.task},
  {key: 'runs', header: 'Runs', align: 'end'},
  {key: 'passed', header: 'Passed', align: 'end'},
  {key: 'failed', header: 'Failed', align: 'end'},
  {key: 'rate', header: 'Pass rate', align: 'end'},
];
const JOB_COLUMNS: Column<JobRow>[] = [
  {key: 'name', header: 'Job'},
  {key: 'status', header: 'Status'},
  {key: 'last', header: 'Last run'},
  {key: 'every', header: 'Every', align: 'end'},
];

/** Knowledge (RAG): what AIAD holds and how fresh it is, shown on News & knowledge. */
export function KnowledgeCard({knowledge}: {knowledge: KnowledgeView}) {
  return (
    <Card id="knowledge" title="Knowledge (RAG)" state={<StatusChip state={knowledge.state} />}
      meta="Documents AIAD stores and searches for AI answers (news, events, evidence)"
      footer={knowledge.sources ? `Sources: ${knowledge.sources}` : undefined}>
      <div data-testid="knowledge-card" data-state={knowledge.state}>
        {knowledge.reason ? <p className={styles.note}>{knowledge.reason}</p> : null}
        <Stats stats={knowledge.stats} label="Knowledge figures" />
      </div>
    </Card>
  );
}

/** Where AI helped: the server's AI calls by task (read from the server, so it can show while AIAD is off). */
export function HelpedCard({helped}: {helped: AiSectionView['helped']}) {
  return (
    <Card id="ai-helped" title="Where AI helped" state={<StatusChip state={helped.state} />}
      meta="AI calls by task in the trading app" footer={helped.window || undefined}>
      <div data-testid="ai-helped">
        <DataTable label="AI calls by task" columns={HELPED_COLUMNS} rows={helped.rows} rowKey={(r) => r.task}
          empty={<EmptyState title={helped.reason ? 'Activity report not available' : 'No AI calls recorded'}>
            {helped.reason ? 'Recent AI activity could not be read.' : 'No AI calls have been recorded since the app started.'}
          </EmptyState>} />
        {helped.reason ? <details><summary>Show details</summary><p>{helped.reason}</p></details> : null}
      </div>
    </Card>
  );
}

/** The AI cards when AI is on: model and GPU, queue, answers, usefulness, where AI helped, and jobs. */
export function AiCards({ai}: {ai: AiSectionView}) {
  return (
    <>
      <Card id="ai-model" title="Model & GPU"
        meta={`Models in the last activity report: ${ai.runtime.models}`} footer={ai.fetchedAt ? `Activity read at ${ai.fetchedAt}` : undefined}>
        {ai.runtime.gpus.length ? <Stats stats={ai.runtime.gpus} label="GPU figures" /> : <p className={styles.note}>No GPU reported.</p>}
        {ai.runtime.installed ? <p className={styles.note}>Installed: {ai.runtime.installed}</p> : null}
      </Card>
      <Card id="ai-queue" title="Queue & admission" meta="Jobs waiting for the model, and what each AI task may run">
        <Stats stats={ai.queue} label="Queue figures" />
        {ai.runtime.admission ? <p className={styles.note}>{ai.runtime.admission}</p> : null}
      </Card>
      <Card id="ai-answers" title="Answers" meta="Model requests, last 24 h">
        <Stats stats={ai.answers} label="Answer figures" />
      </Card>
      <Card id="ai-usefulness" title="Usefulness" meta={ai.usefulness.note}>
        <Stats label="Usefulness figures" stats={[
          {key: 'rate', label: 'Validator pass rate', value: ai.usefulness.rate, unit: '7 d'},
          {key: 'judged', label: 'Answers judged', value: ai.usefulness.judged},
        ]} />
        <DataTable label="Validator verdicts by task" columns={USEFUL_COLUMNS} rows={ai.usefulness.rows} rowKey={(r) => r.task}
          empty={<EmptyState title="No validated answers yet">The validator has not judged an answer in the last 7 days.</EmptyState>} />
      </Card>
      <HelpedCard helped={ai.helped} />
      <Card id="ai-jobs" title="AI jobs" meta="AIAD's scheduled jobs">
        <DataTable label="AI jobs" columns={JOB_COLUMNS} rows={ai.jobs} rowKey={(r) => r.id}
          empty={<EmptyState title="No AI jobs reported" />} />
      </Card>
    </>
  );
}
