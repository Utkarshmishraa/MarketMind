'use client';
// T-3747: the Charts side card of the open symbol's market mood (its underlying for an option or a future): the chip,
// the time words and each part's reading in a sentence. Information only.
import {Loading} from '@/components/ui';
import styles from '../chart/LiveChart.module.css';
import {MoodBadge, WithMoods} from './MoodLine';
import {moodLine, moodSymbol, partRows} from './mood-model';

export default function ChartMoodCard({symbol}) {
  const sym = moodSymbol(symbol);
  if (!sym) return null;
  return (
    <WithMoods symbols={[sym]}>{({map, failed, loading}) => {
      const mood = map[sym];
      if (!mood && !failed && !loading) return null;   // a static render, or a name with no mood (not an F&O stock)
      return (
        <section className={styles.card} aria-labelledby="live-chart-mood" data-testid="live-chart-mood">
          <h2 id="live-chart-mood" className={styles.cardHead}>Market mood · {sym}</h2>
          {mood ? (
            <>
              <p><MoodBadge mood={mood} /> {moodLine(mood)?.when}</p>
              <ul>{partRows(mood).map(r => <li key={r.key}>{r.label}: {r.value}. {r.sentence}</li>)}</ul>
            </>
          ) : loading ? <Loading label="Reading the market mood" lines={2} /> : <p><MoodBadge unavailable /></p>}
        </section>
      );
    }}</WithMoods>
  );
}
