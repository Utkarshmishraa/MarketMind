'use client';
// Owner 22 Oct 2026: one rule or strategy as a card: its stage in words, how it is doing live (paper ledger), in the
// backtest and while watched, whether the latest rule change helped, its evidence, and its rule changes. Display only:
// every value arrives mapped from lib/strategy-register.js.
import Card from '@/components/ui/Card';
import StatTile from '@/components/ui/StatTile';
import StatusChip from '@/components/ui/StatusChip';
import ImprovementLog from './ImprovementLog';
import styles from './Settings.module.css';

export default function StrategyRow({row}) {
  const {live, backtest, shadow, trend, evidence} = row;
  return (
    <div className={styles.strategyCard} data-family={row.id} data-stage={row.stage}>
      <Card
        title={row.label}
        state={<StatusChip {...row.chip} title={row.stageReason} />}
        meta={<span title={row.stageReason}>{row.stageWords}</span>}
        footer={<span className={styles.src} title={row.hash ? `rule hash ${row.hash}` : undefined}>{row.id} · rules {row.version}{row.hash ? ` · ${row.hash}` : ''}</span>}
      >
        <div className={styles.strategyBody}>
          <StatTile label="Live paper result" state={<StatusChip {...live.chip} />} value={live.head?.rate || null}
            footnote={<span data-testid="live-line">{live.line}</span>} />
          <StatTile label="Change vs previous rules" state={trend.chip ? <StatusChip {...trend.chip} /> : null}
            value={trend.delta ? trend.state : null} delta={trend.delta}
            footnote={<span title={trend.basis} data-testid="trend-line">{trend.line}</span>} />
          <div className={styles.strategyLine} data-testid="backtest-line">
            <b>Backtest</b>{' '}
            {backtest.state === 'UNAVAILABLE' ? <StatusChip state="UNAVAILABLE" /> : null}
            {backtest.sides.length ? backtest.sides.map(s => (
              <span key={s.side} className={styles.strategySide}>{s.side}: {s.line} · <b>{s.certification.replace(/_/g, ' ')}</b></span>
            )) : <span className={styles.mu}> {backtest.line}</span>}
            {backtest.sides.length && backtest.line ? <span className={styles.mu}> ({backtest.line})</span> : null}
          </div>
          <div className={styles.strategyLine} data-testid="shadow-line">
            <b>Watched</b> <span className={styles.mu}>{shadow.line}</span>
            {shadow.ledgerLine ? <div className={styles.mu}>{shadow.ledgerLine}</div> : null}
          </div>
          <div className={styles.strategyLine} data-testid="evidence-line">
            <b>Evidence</b> <span className={styles.mu}>{evidence.classLine} · {evidence.registryLine} · <span title={evidence.edgeTitle}>{evidence.edgeLine}</span></span>
          </div>
          <ImprovementLog entries={row.changelog} missing={row.changelogMissing} />
        </div>
      </Card>
    </div>
  );
}
