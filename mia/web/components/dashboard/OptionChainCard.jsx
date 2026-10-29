// T-2322 (owner 29 Oct; folds T-995): the Dashboard's "Option chain · all indices" card. NIFTY, BANKNIFTY, FINNIFTY and
// MIDCPNIFTY side by side, each with its PCR, put wall, call wall, max pain and the chain's time (stale or last session
// labelled); an index without the figures says why. Every figure and word comes from lib/option-context.js (the chart's
// own module, indexChainSummary); the chains are the Insight relay's oi/analytics reads (INSIGHT_QUERIES.oi). Context,
// not a signal, and not yet tested (study T-2323); Learn mode adds the chart's teaching words.
import {CHAIN_INDICES, CONTEXT_NOTE, OI_LEARN, indexChainSummary} from '@/lib/option-context';
import styles from './Dashboard.module.css';

/** The Dashboard polls the four chains once a minute (a wall moves slowly; each answer carries its own time). */
export const CHAIN_POLL_MS = 60_000;

/** Pure: the card's columns from the four reads ({data, error, loading} per index, in CHAIN_INDICES order). */
export function chainColumns(reads, {nowMs, staleAfterS = null} = {}) {
  return CHAIN_INDICES.map((symbol, i) => {
    const r = reads?.[i] || {};
    return indexChainSummary(symbol, r.data ?? null, {nowMs, staleAfterS, loading: Boolean(r.loading), error: r.error || ''});
  });
}

export function OptionChainBody({columns, learn = false}) {
  return <>
    <div className={styles.chains} data-testid="oi-chains">
      {columns.map(c => (
        <section key={c.symbol} className={styles.chain} aria-label={`${c.symbol} option chain`} data-testid="oi-chain" data-symbol={c.symbol} data-state={c.state}>
          <h3 className={styles.chainHead}>{c.symbol}</h3>
          {c.rows.length ? <dl className={styles.rows}>
            {c.rows.map(r => <div key={r.key}><dt>{r.label}</dt><dd data-field={r.key}>{r.value}</dd></div>)}
          </dl> : <p className={styles.dim} data-testid="oi-chain-reason">Unavailable: {c.reason}</p>}
          {c.when ? <p className={styles.dim} data-stale={c.state === 'stale' || undefined}>{c.when}{c.expiry ? ` · expiry ${c.expiry}` : ''}</p> : null}
        </section>
      ))}
    </div>
    <p className={styles.dim}>From the option chain · {CONTEXT_NOTE}</p>
    {learn ? ['pcr', 'support', 'resist', 'maxPain'].map(k => <p key={k} className={styles.dim} role="note" data-learn={`oi:${k}`}>{OI_LEARN[k]}</p>) : null}
  </>;
}
