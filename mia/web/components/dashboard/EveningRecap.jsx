'use client';
import styles from './MorningBrief.module.css';

function FactSource({source, asOf, stale}) {
  return <small className={styles.source}>{source || 'Source unavailable'} · as of {asOf || 'UNAVAILABLE (source timestamp not held)'}{stale ? ' · STALE' : ''}</small>;
}

export default function EveningRecap({plan}) {
  const recap = plan?.evening_recap;
  if (!recap?.visible) return null;
  const metrics = [['Ideas', recap.ideas, 'ideas'], ['Hits', recap.hits, 'hits'], ['Stops', recap.stops, 'stops'], ['Total R', recap.total_r, 'total_r']];
  return <section className={styles.recap} aria-labelledby="evening-recap-title" data-testid="evening-recap">
    <header className={styles.header}><div><p className={styles.eyebrow}>After the close · {recap.session || 'session UNAVAILABLE'}</p><h2 id="evening-recap-title">Evening recap</h2></div>
      <FactSource source={recap.source} asOf={recap.as_of} stale={plan.rebuilding} /></header>
    <div className={styles.recapMetrics}>{metrics.map(([label, value, key]) => <div key={key}><span>{label}</span>
      <strong>{value == null ? `UNAVAILABLE (${recap.reasons?.[key] || 'session outcome not held'})` : `${value}${key === 'total_r' ? ' R' : ''}`}</strong></div>)}
      <div><span>Biggest mover</span><strong>{recap.biggest_mover ? `${recap.biggest_mover.symbol} · ${recap.biggest_mover.r} R` : `UNAVAILABLE (${recap.reasons?.biggest_mover || 'no settled live idea with known R'})`}</strong>
        {recap.biggest_mover && <FactSource source={recap.biggest_mover.source} asOf={recap.biggest_mover.as_of} stale={plan.rebuilding} />}</div>
    </div>
  </section>;
}
