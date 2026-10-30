'use client';
// T-2322 (owner 29 Oct): one plain line on the Desk's selected option card (an idea to approve, an approved idea waiting
// for your entry, a contract waiting for its trigger, or your open option): where the contract's strike, and the idea's underlying stop, sit against today's put and call walls of
// its index's option chain ("your 25,200 CE strike is between today's 25,000 put wall (support) and 25,300 call wall
// (resistance)"), with the chain's time, a stale or last-session label, and "context, not a signal · not yet tested".
// The words come from lib/option-context.js (the chart's own module); the chain is read only for the contract on screen,
// through the Insight relay key the chart uses (INSIGHT_QUERIES.oi). Context only: it never changes a lane, a step, a
// chip or an approval, and nothing reads it back.
import {useQuery} from '@tanstack/react-query';
import {INSIGHT_QUERIES} from '@/hooks/useMarketInsight';
import {OI_LEARN, optionCardLine} from '@/lib/option-context';
import {isIndexSymbol} from '@/components/chart/quick-contract';
import {M} from './desk-core';
import styles from './Desk.module.css';

/** The option of a Desk row as the line reads it, or null (no contract, not an option, a TEST row or another kind). */
export function optionSubjectOf(row) {
  if (!row || row.test) return null;
  const s = row.src || {};
  // T-2322 live 30 Oct: your open option (the Tracker's row names its underlying, strike and type) and a contract waiting
  // for its trigger are option cards too; only ideas and approved ideas were read, so NIFTY NOV 22850 CE had no line
  if (row.kind === 'position') {
    return optionSubject({underlying: s.underlying, strike: s.strike, option_type: s.option_type},
      (s.idea && typeof s.idea === 'object' ? s.idea : row.idea || null)?.underlying_invalidation);
  }
  if (row.kind === 'watch') return s.payload?.contract ? optionSubject(s.payload.contract, row.waitFacts?.voidAt) : null;
  const idea = row.kind === 'idea' ? row.idea || null : row.kind === 'waiting' ? s.idea || null : null;
  if (!idea && row.kind !== 'idea') return null;
  const c = row.kind === 'idea' ? M.levelsOfItem(s, row.idea).c : idea?.contract || null;
  return optionSubject(c && {...c, underlying: c.underlying || idea?.underlying || idea?.symbol || ''}, idea?.underlying_invalidation);
}
// the line's subject from a contract ({underlying, strike, option_type}) and the underlying stop, or null (not an option)
function optionSubject(c, stop) {
  if (!c || !['CE', 'PE'].includes(String(c.option_type || '').toUpperCase())) return null;
  return {underlying: c.underlying || '', strike: c.strike, optionType: c.option_type, stop: stop ?? null};
}

export default function OptionWallsLine({row, now, staleAfterS = null, learn = false}) {
  const subject = optionSubjectOf(row);
  const sym = subject && isIndexSymbol(subject.underlying) ? String(subject.underlying).toUpperCase() : null;
  const read = useQuery(INSIGHT_QUERIES.oi(sym || 'NIFTY', {enabled: Boolean(sym)}));
  const line = optionCardLine(subject, sym ? read.data : null, {nowMs: now, staleAfterS, loading: read.isLoading,
    error: read.error ? read.error.message || 'unavailable' : ''});
  if (!line) return null;
  return (
    <>
      <p className={styles.why} role="note" data-testid="option-walls-line" data-state={line.state}>{line.text}</p>
      {learn && sym ? <p className={styles.why} role="note" data-learn="option-walls"><b>Learn</b> {OI_LEARN.support} {OI_LEARN.resist}</p> : null}
    </>
  );
}
