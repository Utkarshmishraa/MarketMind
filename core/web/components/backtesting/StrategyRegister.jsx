'use client';
// Owner 22 Oct 2026 ("list out rules and strategies ... with their performance as in how well they are doing and how we
// are improving the system") / T-2507 (design 3: the register's one home is Backtest > My strategies; it was a System >
// Kite tab section). One card per rule set or research strategy, in vertical columns (owner R-108), from GET
// /api/ideas/strategy-register: its stage in words, how it does on paper, in the backtest and while watched,
// whether the latest rule change helped, its evidence and its rule changes. Every value arrives mapped from
// lib/strategy-register.js. Read-only; decides nothing; never places, modifies or cancels an order.
import PageGrid from '@/components/ui/PageGrid';
import Card from '@/components/ui/Card';
import StatusChip from '@/components/ui/StatusChip';
import ErrorState from '@/components/ui/ErrorState';
import Loading from '@/components/ui/Loading';
import {EmptyState} from '@/components/ui/EmptyState';
import {useStrategyRegister} from '@/hooks/useBacktest';
import GlanceRows from '@/components/ui/GlanceRows';
import {registerView, stageChip, STAGE_SHORT, STAGE_WORDS} from '@/lib/strategy-register';
import styles from './StrategyRegister.module.css';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';   // T-2642 Part 8

/** How each rule has been improved: its rule-version changes, newest first (config/rule_changelog.yaml). */
function RuleChanges({entries = [], missing = false}) {
  return (
    <details className={styles.improve} data-testid="improvement-log">
      <summary title={missing ? 'The current rule version is not recorded in the rule changelog.' : undefined}>Rule changes ({entries.length}){missing ? ' · version not recorded' : ''}</summary>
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

const join = parts => parts.filter(Boolean).join(' · ');

/** T-2532: one rule set's facts as glance rows (a short answer each); every line is the row's sentence in the drawer. */
export function strategyRows(row) {
  const {live, backtest, shadow, trend, evidence} = row;
  return [
    {key: 'stage', label: 'Stage', value: STAGE_SHORT[row.stage] || 'Not known', sentence: join([row.stageWords, row.stageReason])},
    {key: 'live', testId: 'live-line', label: 'Live paper result', value: live.short, sentence: live.line},
    {key: 'trend', testId: 'trend-line', label: 'Change vs previous rules', value: trend.short, level: trend.state === 'DEGRADING' ? 'watch' : undefined,
      sentence: join([trend.line, trend.basis])},
    {key: 'backtest', testId: 'backtest-line', label: 'Backtest', value: backtest.short,
      sentence: join([...backtest.sides.map(s => `${s.side}: ${s.line} · ${s.result}`), backtest.line])},
    {key: 'shadow', testId: 'shadow-line', label: 'Watched', value: shadow.short, sentence: join([shadow.line, shadow.ledgerLine])},
    {key: 'evidence', testId: 'evidence-line', label: 'Evidence', value: evidence.short,
      sentence: join([evidence.classLine, evidence.registryLine, evidence.edgeLine, evidence.edgeTitle])},
    {key: 'version', label: 'Rule version', value: row.version, sentence: join([`${row.label} (${row.id})`, `rules ${row.version}`, row.hash ? `rule hash ${row.hash}` : null])},
  ];
}

/** One rule set or strategy as a card. */
function StrategyCard({row}) {
  return (
    <div className={styles.strategyCard} data-family={row.id} data-stage={row.stage}>
      <Card title={row.label} state={<StatusChip {...row.chip} title={row.stageReason} />}>
        <div className={styles.strategyBody}>
          <GlanceRows scope={`register-${row.id}`} label={row.label} rows={strategyRows(row)} />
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
      <p className={styles.note}>{provenanceLabel(view?.paperLabel || 'PAPER', 'paper')} · never an order · <a href="/backtesting">Idea types</a> · <a href="/paper-ledger">Paper</a></p>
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
      {view ? <GlanceRows scope="register-rule" rows={[{key: 'rule', label: 'Better or worse', value: 'Only when clear', title: 'When a change counts',
        sentence: join([`A change counts as better or worse only when the 95% intervals of the two rule versions do not overlap${view.minN ? `, and only from ${view.minN} decided ideas per version` : ''}.`, view.trendBasis])}]} /> : null}
    </div>
  );
}

export default function StrategyRegister() {
  const q = useStrategyRegister();
  return <RegisterBody data={q.data ?? null} error={q.error ? q.error.message || 'unavailable' : ''} />;
}
