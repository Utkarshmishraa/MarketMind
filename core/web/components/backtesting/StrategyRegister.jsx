'use client';
// Owner 22 Oct 2026 ("list out rules and strategies ... with their performance as in how well they are doing and how we
// are improving the system") / T-2507 (design 3: the register's one home is Backtest > My strategies; it was a System >
// Kite tab section). One card per rule set or research strategy, in vertical columns (owner R-108), from GET
// /api/orchestrator/strategy-register: its stage in words, how it does on paper, in the backtest and while watched,
// whether the latest rule change helped, its evidence and its rule changes. Every value arrives mapped from
// lib/strategy-register.js. Read-only; decides nothing; never places, modifies or cancels an order.
import PageGrid from '@/components/ui/PageGrid';
import Card from '@/components/ui/Card';
import StatTile from '@/components/ui/StatTile';
import StatusChip from '@/components/ui/StatusChip';
import ErrorState from '@/components/ui/ErrorState';
import Loading from '@/components/ui/Loading';
import {EmptyState} from '@/components/ui/EmptyState';
import {useStrategyRegister} from '@/hooks/useBacktest';
import {registerView, stageChip, STAGE_WORDS} from '@/lib/strategy-register';
import styles from './StrategyRegister.module.css';

/** How each rule has been improved: its rule-version changes, newest first (config/rule_changelog.yaml). */
function RuleChanges({entries = [], missing = false}) {
  return (
    <details className={styles.improve} data-testid="improvement-log">
      <summary>Rule changes ({entries.length}){missing ? ' · current version not recorded' : ''}</summary>
      {entries.length ? (
        <ol className={styles.improveList}>
          {entries.map(e => (
            <li key={e.key} title={e.title} data-version={e.to}>
              <div><b>{e.date}</b> <span className={styles.mu}>{e.from ? 'changed' : 'first recorded'}</span></div>
              <div>{e.what}</div>
              <div className={styles.mu}>Why: {e.why}</div>
              <div className={styles.mu}>Approved: {e.approval}</div>
            </li>
          ))}
        </ol>
      ) : <p className={styles.note}>No rule change recorded.</p>}
    </details>
  );
}

/** One rule set or strategy as a card. */
function StrategyCard({row}) {
  const {live, backtest, shadow, trend, evidence} = row;
  return (
    <div className={styles.strategyCard} data-family={row.id} data-stage={row.stage}>
      <Card title={row.label} state={<StatusChip {...row.chip} title={row.stageReason} />}
        meta={<span title={row.stageReason}>{row.stageWords}</span>}
        footer={<span className={styles.src} title={row.hash ? `rule hash ${row.hash}` : undefined}>{row.id} · rules {row.version}{row.hash ? ` · ${row.hash}` : ''}</span>}>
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
          <RuleChanges entries={row.changelog} missing={row.changelogMissing} />
        </div>
      </Card>
    </div>
  );
}

/** The register's card body from one read ({data, error}): stage counts, then one card per rule set. */
export function RegisterBody({data, error}) {
  const view = data ? registerView(data) : null;
  return (
    <div data-testid="strategies-section">
      <p className={styles.note}>{view?.paperLabel || 'PAPER / SIMULATED'} results, never an order · details: <a href="/backtesting">Idea types</a> · <a href="/paper-ledger">Paper</a></p>
      {error ? <ErrorState title="Rules and strategies unavailable" message={error} /> : null}
      {!data && !error ? <Loading label="Loading rules and strategies" /> : null}
      {view ? (view.rows.length ? (
        <PageGrid label="Rules and strategies" column="md" strip={
          <div className={styles.strategyStrip} data-testid="stage-counts">
            {view.counts.map(([stage, n]) => <span key={stage} title={STAGE_WORDS[stage]}><StatusChip {...stageChip(stage)} detail={String(n)} /></span>)}
            {view.unavailable.length ? <span className={styles.mu}>Not readable now: {view.unavailable.join(', ')}</span> : null}
          </div>}>
          {view.rows.map(row => <StrategyCard key={row.id} row={row} />)}
        </PageGrid>
      ) : <EmptyState title="No rules or strategies declared">The register lists none.</EmptyState>) : null}
      {view ? <p className={styles.note} title={view.trendBasis}>A change counts as better or worse only when the
        95% intervals of the two rule versions do not overlap{view.minN ? `, and only from ${view.minN} decided ideas per version` : ''}.</p> : null}
    </div>
  );
}

export default function StrategyRegister() {
  const q = useStrategyRegister();
  return <RegisterBody data={q.data ?? null} error={q.error ? q.error.message || 'unavailable' : ''} />;
}
