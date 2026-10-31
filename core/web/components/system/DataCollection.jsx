// T-2124 (owner 28 Oct 2026): the body of System › Health "Data collection": the market phase and headline, one row per
// dataset (its verdict and newest session; the sessions held and the gaps in the row's title and, for a dataset that
// needs a look, on its own line), and today's ticks accepted / rejected with the reasons. Plain words from the service
// (core/orchestrator/data_collection.py) through ./data-collection; read-only.
import styles from './SystemScreens.module.css';

export default function DataCollectionBody({card}) {
  return <div data-testid="system-data-collection" data-state={card.state}>
    {card.lines.map((line, i) => <p key={line} className={i === 1 ? styles.lead : styles.line} data-tone={i === 1 ? card.tone : undefined}>{line}</p>)}
    {card.rows.length ? <dl className={styles.rows} aria-label="Datasets">{card.rows.map(r => <div key={r.id} className={styles.row} data-row={r.id} title={r.detail}>
      <dt>{r.name}</dt><dd data-tone={r.tone}>{r.text}</dd>
    </div>)}</dl> : null}
    {card.rows.filter(r => r.attention).map(r => <p key={r.id} className={styles.warn} data-attention={r.id}>{r.name}: {r.detail}</p>)}
    {card.ticks ? <p className={styles.line} data-testid="data-collection-ticks" data-tone={card.ticks.tone}>{card.ticks.text}</p> : null}
  </div>;
}
