'use client';
import styles from './MorningBrief.module.css';
import {FactSource} from './MorningBrief';   // T-1536: one source line (IST HH:MM), not a second copy
import rFormat from '@/lib/r-format.js';   // T-2155: the one R text (live 29 Oct: "Biggest mover KPITTECH · 2.328 R")

/** The recap's figures as shown: counts as sent, R values through the one R formatter (2 decimals). Pure. */
export function recapFacts(recap) {
  const reason = key => recap?.reasons?.[key];
  const metrics = [['Ideas', recap?.ideas, 'ideas'], ['Hits', recap?.hits, 'hits'], ['Stops', recap?.stops, 'stops'], ['Total R', recap?.total_r, 'total_r']]
    .map(([label, value, key]) => ({key, label, text: value == null ? `Not available (${reason(key) || 'session outcome not held'})`
      : key === 'total_r' ? rFormat.rText(value) : `${value}`}));
  const mover = recap?.biggest_mover;
  const moverText = mover ? `${mover.symbol} · ${rFormat.rText(mover.r)}` : `Not available (${reason('biggest_mover') || 'no settled live idea with known R'})`;
  return {metrics, moverText};
}

export default function EveningRecap({plan}) {
  const recap = plan?.evening_recap;
  if (!recap?.visible) return null;
  const {metrics, moverText} = recapFacts(recap);
  return <section className={styles.recap} aria-labelledby="evening-recap-title" data-testid="evening-recap">
    <header className={styles.header}><div><p className={styles.eyebrow}>After the close · {recap.session || 'session not available'}</p><h2 id="evening-recap-title">Evening recap</h2></div>
      <FactSource source={recap.source} asOf={recap.as_of} stale={plan.rebuilding} /></header>
    <div className={`${styles.recapMetrics} fit-grid`}>{metrics.map(m => <div key={m.key}><span>{m.label}</span><strong>{m.text}</strong></div>)}
      <div><span>Biggest mover</span><strong>{moverText}</strong>
        {recap.biggest_mover && <FactSource source={recap.biggest_mover.source} asOf={recap.biggest_mover.as_of} stale={plan.rebuilding} />}</div>
    </div>
  </section>;
}
