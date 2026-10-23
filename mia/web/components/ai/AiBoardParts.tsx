// T-1217: the operations board's pieces (System's platform cards; T-1403: the AI figures moved to System › AI), built only from components/ui. Each takes a view from ./model (already worded and
// formatted) and shows it; none fetches or decides anything.
import type {ReactNode} from 'react';
import {Card, Sparkline, StatTile, StatusChip} from '@/components/ui';
import type {HeaderView, Stat, SystemCardView} from './model';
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
