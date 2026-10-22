'use client';
// T-1021 (owner 18 Oct): the Backtest page showed nothing of the nightly backtest. One card with the latest run per idea
// family and side. T-1227: container only, useBacktestFamilies -> familiesView (./model) -> Card, StatusChip and the
// states. Replay figures, labelled as such; unknown stays unknown (never 0), and nothing here approves or sizes a trade.
import {Fragment, useState} from 'react';
import {Card, EmptyState, ErrorState, Loading, StatusChip} from '@/components/ui';
import {useBacktestFamilies} from '@/hooks/useBacktest';
import {istStamp} from '@/lib/ist-format';
import {familiesView} from './model';
import styles from './Backtest.module.css';

// T-1056 (owner 18 Oct: "back testing has results but no evidence attached"): each family opens its newest example wins
// and stops, each with a link to the chart at the entry.
function Examples({rows}) {
  if (!rows.length) return <p className={styles.note}>No example trades stored yet: they appear after the next nightly backtest run.</p>;
  return <div className={styles.tableWrap}><table className={styles.table} data-testid="backtest-examples">
    <thead><tr><th scope="col">Entry (IST)</th><th scope="col">Symbol</th><th scope="col">Traded</th><th scope="col">Entry · stop · T1</th><th scope="col">Result</th><th scope="col">Net</th><th scope="col"><span className={styles.srOnly}>Chart</span></th></tr></thead>
    <tbody>{rows.map(t => <tr key={t.key} data-kind={t.kind}>
      <td>{t.entry}</td><th scope="row">{t.symbol}</th><td>{t.traded}</td><td>{t.levels}</td>
      <td className={styles[t.resultTone]}>{t.result}</td><td className={styles[t.netTone]}>{t.net}</td>
      <td><a className={styles.jump} href={t.chart}>Chart ↗</a></td>
    </tr>)}</tbody>
  </table></div>;
}

export default function NightlyResults() {
  const query = useBacktestFamilies();
  const view = familiesView(query.data, istStamp);
  const [open, setOpen] = useState(null);
  return <section className={styles.region} aria-label="Nightly runs by idea family" data-testid="backtest-families">
    <Card title="Nightly backtest results" state={<StatusChip state="REPLAY" />}
      meta={view?.runStamp ? <span className={styles.stamp} data-stale={view.runStamp.stale} title={view.runStamp.title}>{view.runStamp.text}</span> : null}>
      <div className={styles.body}>
        {query.isPending ? <Loading label="Loading backtest results" /> : null}
        {query.isError ? <ErrorState title="Backtest results unavailable" message={query.error?.message} /> : null}
        {view?.unavailable ? <ErrorState title={view.unavailable} /> : null}
        {view?.empty ? <EmptyState title="The latest run has no family results." /> : null}
        {view && view.older !== null ? <p role="status" className={styles.note} data-testid="backtest-older"><StatusChip state="STALE" label="OLDER VERSION" /> · {view.older}</p> : null}
        {view?.rows.length ? <div className={styles.tableWrap} data-testid="backtest-results-table-wrap"><table className={styles.table}>
          <thead><tr><th scope="col">Idea family</th><th scope="col">Side</th><th scope="col">Trades</th><th scope="col" title="Average net rupees per modelled trade after modelled costs">Net per trade</th><th scope="col" title="Share of trades that reached the first target">Target 1 hit</th><th scope="col">Status</th><th scope="col">Sessions</th><th scope="col">Evidence</th></tr></thead>
          <tbody>{view.rows.map(r => <Fragment key={r.key}><tr data-family={r.family}>
            <th scope="row">{r.name}</th><td>{r.side}</td><td>{r.trades}</td>
            <td className={styles[r.netTone] || ''}>{r.net}</td>
            <td>{r.t1}</td><td><span className={styles.verdict} data-verdict={r.certification}>{r.verdict}</span></td>
            <td>{r.sessions}</td>
            <td><button type="button" className={styles.run} aria-expanded={open === r.key} onClick={() => setOpen(o => (o === r.key ? null : r.key))}>{r.examplesLabel}</button></td>
          </tr>{open === r.key ? <tr><td colSpan={8}><Examples rows={r.examples} /></td></tr> : null}</Fragment>)}</tbody>
        </table></div> : null}
        {view?.basis ? <p className={styles.note}>{view.basis}</p> : null}
      </div>
    </Card>
  </section>;
}
