'use client';
// T-2322 (owner 29 Oct): one plain line on the Desk's selected option card (an idea to approve, an approved idea waiting
// for your entry, or a contract waiting for its trigger): where the contract's strike, and the idea's underlying stop,
// sit against the strikes with the most put and call positions in its index's option chain, and (T-2507 B2, design 8.2 /
// 8.3) what the positions at that strike are doing, in the words of lib/option-context.js ("Calls being written at
// 25,050"; never "writer" or "buyer", never OI on the face), with the chain's time and "context, not a signal" (the
// untested-walls note is its tooltip). The chain is read only for the contract on screen, through the Insight relay keys
// the Options page uses (INSIGHT_QUERIES.oi, and .atm for the near-price build-up). Context only: it never changes a lane,
// a step, a chip or an approval, and nothing reads it back.
import {useQuery} from '@tanstack/react-query';
import {INSIGHT_QUERIES} from '@/hooks/useMarketInsight';
import ReadError from '@/components/ui/ReadError';
import {lastGoodText} from '@/lib/read-failure';
import {CONTEXT_NOTE, OI_LEARN, OI_NO_CHAIN, chainContext, num, strikeSignalText, wallPlacement} from '@/lib/option-context';
import {numberText} from '@/lib/ui-core/fact-format.js';
import {isIndexSymbol} from '@/components/chart/quick-contract';
import {M} from './desk-core';
import styles from './Desk.module.css';

/** The option of a Desk row as the line reads it, or null (no contract, not an option, a TEST row or another kind). */
export function optionSubjectOf(row) {
  if (!row || row.test) return null;
  const s = row.src || {};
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

const level = v => numberText(Math.round(v));
const MOST = {put: s => `the most put positions (${level(s.strike)})`, call: r => `the most call positions (${level(r.strike)})`};
/** wallPlacement's answer in plain words: "between the most put positions (25,000) and the most call positions (25,300)". */
function placeWords(at, facts) {
  if (!at) return '';
  const put = facts.support ? MOST.put(facts.support) : '', call = facts.resist ? MOST.call(facts.resist) : '';
  if (at.where === 'between') return `between ${put} and ${call}`;
  const side = at.wall === 'call' ? call : put;
  if (at.where === 'at') return `at ${side.replace(/ \(.*\)$/, '')}`;
  return `${at.where === 'above' ? 'above' : 'below'} ${side}`;
}
/** The build-up class of one leg at one strike from the ATM ±2 read ({data: [{symbol, strikes_matrix: [{strike, call, put}]}]}). */
function buildupAt(atm, sym, strike, type) {
  const entry = (Array.isArray(atm?.data) ? atm.data : []).find(e => String(e?.symbol || '').toUpperCase() === sym);
  const row = (entry?.strikes_matrix || []).find(r => num(r?.strike) === strike);
  return (type === 'CE' ? row?.call : row?.put)?.buildup || null;
}

/**
 * The Desk's strike context line. `subject`: {underlying, strike, optionType, stop}; `oi`: the /oi/analytics answer;
 * `atm`: the /signals/atm-signals answer (null: no build-up words). -> {state, text, title, asOf} or null (not an option).
 */
export function strikeContextLine(subject, oi, atm, {nowMs = Date.now(), staleAfterS = null, loading = false, error = ''} = {}) {
  const strike = num(subject?.strike);
  const type = String(subject?.optionType || '').toUpperCase();
  if (strike === null || !['CE', 'PE'].includes(type)) return null;
  const sym = String(subject?.underlying || '').trim().toUpperCase();
  if (!isIndexSymbol(sym)) return {state: 'unavailable', asOf: null, title: '', text: `Option strike context: ${OI_NO_CHAIN}.`};
  const ctx = chainContext(oi, {nowMs, staleAfterS});
  if (!ctx) {
    return error ? {state: 'error', asOf: null, title: '', text: `Option chain of ${sym} unavailable (${error}).`}
      : {state: loading ? 'loading' : 'unavailable', asOf: null, title: '', text: `Reading the ${sym} option chain…`};
  }
  const at = wallPlacement(strike, ctx.facts);
  if (!at) return {state: 'missing', asOf: ctx.asOf, title: CONTEXT_NOTE, text: `${sym}: no strike with the most put or call positions in this answer · ${ctx.when}`};
  const parts = [`${sym}: your ${level(strike)} ${type} strike is ${placeWords(at, ctx.facts)}`];
  const signal = strikeSignalText(type, buildupAt(atm, sym, strike, type), strike);
  if (signal) parts.push(signal);
  const stop = wallPlacement(subject?.stop, ctx.facts);
  if (stop) parts.push(`underlying stop ${level(num(subject.stop))} is ${placeWords(stop, ctx.facts)}`);
  parts.push(ctx.when, 'context, not a signal');
  return {state: ctx.closed ? 'closed' : ctx.stale ? 'stale' : 'ready', asOf: ctx.asOf, title: CONTEXT_NOTE, text: parts.join(' · ')};
}

export default function OptionWallsLine({row, now, staleAfterS = null, learn = false}) {
  const subject = optionSubjectOf(row);
  const sym = subject && isIndexSymbol(subject.underlying) ? String(subject.underlying).toUpperCase() : null;
  const read = useQuery(INSIGHT_QUERIES.oi(sym || 'NIFTY', {enabled: Boolean(sym)}));
  const atm = useQuery({...INSIGHT_QUERIES.atm(), enabled: Boolean(sym)});
  const line = strikeContextLine(subject, sym ? read.data : null, sym ? atm.data : null, {nowMs: now, staleAfterS, loading: read.isLoading,
    error: read.error ? read.error.message || 'unavailable' : ''});
  if (!line) return null;
  // T-2558: a failed chain read is the shared failed-read face (plain words, the last good read, Retry for this read)
  if (line.state === 'error') {
    return <div data-testid="option-walls-line" data-state="error">
      <ReadError what={`the ${sym} option chain`} lastGood={lastGoodText(read.dataUpdatedAt)} onRetry={() => read.refetch()} /></div>;
  }
  return (
    <>
      <p className={styles.why} role="note" data-testid="option-walls-line" data-state={line.state} title={line.title || undefined}>{line.text}</p>
      {learn && sym ? <p className={styles.why} role="note" data-learn="option-walls"><b>Learn</b> {OI_LEARN.support} {OI_LEARN.resist}</p> : null}
    </>
  );
}
