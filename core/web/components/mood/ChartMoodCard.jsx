'use client';
// T-3747: the Charts side card of the open symbol's market mood (its underlying for an option or a future): the chip,
// the time words and each part's reading in a sentence. Information only.
// T-4056 (owner 17 Nov 2026: cards that show and hide on a choice): the card is drawn for every chart; a name with no
// mood says so in one line, so switching between an F&O name and another moves nothing under it.
import {Loading} from '@/components/ui';
import styles from '../chart/LiveChart.module.css';
import {MoodBadge, WithMoods} from './MoodLine';
import {moodLine, moodSymbol, partRows} from './mood-model';
import {indexName} from '@/lib/indices';

export const NO_MOOD = 'No market mood for this chart: it is read for the indices and the F&O stocks only.';

function MoodCard({sym, children}) {
  return (
    <section className={styles.card} aria-labelledby="live-chart-mood" data-testid="live-chart-mood">
      <h2 id="live-chart-mood" className={styles.cardHead}>{sym ? `Market mood · ${indexName(sym)}` : 'Market mood'}</h2>
      {children}
    </section>
  );
}

export default function ChartMoodCard({symbol}) {
  const sym = moodSymbol(symbol);
  if (!sym) return <MoodCard sym={null}><p className={styles.dim} data-testid="live-chart-no-mood">{NO_MOOD}</p></MoodCard>;
  return (
    <WithMoods symbols={[sym]}>{({map, failed, loading}) => {
      const mood = map[sym];
      return (
        <MoodCard sym={sym}>
          {mood ? (
            <>
              <p><MoodBadge mood={mood} /> {moodLine(mood)?.when}</p>
              <ul>{partRows(mood).map(r => <li key={r.key}>{r.label}: {r.value}. {r.sentence}</li>)}</ul>
            </>
          ) : loading ? <Loading label="Reading the market mood" lines={2} /> : failed ? <p><MoodBadge unavailable /></p>
            : <p className={styles.dim} data-testid="live-chart-no-mood">{NO_MOOD}</p>}
        </MoodCard>
      );
    }}</WithMoods>
  );
}