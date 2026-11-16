'use client';
// T-3747: the Charts side card of the open symbol's market mood (its underlying for an option or a future): the chip,
// the time words and each part's reading in a sentence. Information only.
import {useContext} from 'react';
import {QueryClientContext} from '@tanstack/react-query';
import {Loading} from '@/components/ui';
import {useMood} from '@/hooks/useMood';
import styles from '../chart/LiveChart.module.css';
import {MoodBadge} from './MoodLine';
import {moodLine, moodSymbol, partRows} from './mood-model';

/** Nothing without a query client (a static render) or an underlying. */
export default function ChartMoodCard({symbol}) {
  const client = useContext(QueryClientContext);
  const sym = moodSymbol(symbol);
  return client && sym ? <ChartMoodRead sym={sym} /> : null;
}

function ChartMoodRead({sym}) {
  const read = useMood(sym);
  const line = moodLine(read.data);
  return (
    <section className={styles.card} aria-labelledby="live-chart-mood" data-testid="live-chart-mood">
      <h2 id="live-chart-mood" className={styles.cardHead}>Market mood · {sym}</h2>
      {!line ? (read.isLoading ? <Loading label="Reading the market mood" lines={2} /> : <p className="ui-state">The mood could not be read now.</p>) : (
        <>
          <p><MoodBadge mood={read.data} /> {line.when}</p>
          <ul>{partRows(read.data).map(r => <li key={r.key}>{r.label}: {r.value}. {r.sentence}</li>)}</ul>
        </>
      )}
    </section>
  );
}
