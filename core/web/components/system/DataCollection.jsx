// (owner 28 Oct 2026) / System › Services and jobs "Data collection".
//   face    one glance row per dataset (its verdict word) and today's ticks (accepted · rejected); a row opens its full
//           sentence (newest session, the sessions held, the gaps; the reject reasons); T-3515: one row per exchange and
//           strike band with the F&O contracts captured now and not captured (never 'complete')
//   drawer  the card's title: the market phase, the headline, the gap window and every row's sentence
// Plain words from the service (core/orchestrator/data_collection.py) through ./data-collection; read-only.
import GlanceRows from '@/components/ui/GlanceRows';
import styles from './SystemScreens.module.css';

export default function DataCollectionBody({card}) {
  const rows = [...card.rows.map(r => ({key: r.id, label: r.name, value: r.word, level: r.level, sentence: r.sentence, testId: `data-row-${r.id}`})),
    ...(card.ticks ? [{key: 'ticks', label: card.ticks.label, value: card.ticks.value, level: card.ticks.level, sentence: card.ticks.text, testId: 'data-collection-ticks'}] : []),
    ...(card.capture ? [{key: 'capture', label: card.capture.label, value: card.capture.value, level: card.capture.level, sentence: card.capture.text, testId: 'data-collection-capture'}] : []),
    ...(card.coverage || []).map(c => ({key: `coverage-${c.key}`, label: c.label, value: c.value, level: c.level, sentence: c.text, testId: `data-coverage-${c.key}`})),
    // T-3660: every recorded index, its ticks held or "Not recorded"
    ...(card.indices || []).map(c => ({key: `index-${c.key}`, label: c.label, value: c.value, level: c.level, sentence: c.text, testId: `data-index-${c.key}`})),
    ...(card.backfill ? [{key: 'backfill', label: card.backfill.label, value: card.backfill.value, level: card.backfill.level, sentence: card.backfill.text, testId: 'data-collection-backfill'}] : [])];
  return <div data-testid="system-data-collection" data-state={card.state}>
    {rows.length ? <GlanceRows scope="data" label="Datasets" rows={rows} /> : <p className="ui-state" title={card.lines.join(' ')}>{card.word || 'Reading'}</p>}
    <NewsSourcesLink />
  </div>;
}

/** T-3611 step 8: each news feed's health lives on the News page's Feed tile (one place, never a copy here). */
export const NEWS_SOURCES_HREF = '/news';
export function NewsSourcesLink() {
  return <p className={styles.line}><a href={NEWS_SOURCES_HREF} data-testid="system-news-sources-link" title="Each news feed's health is on the News page, Feed tile">News source health</a></p>;
}

/** The card's drawer: the phase, the headline, the gap window, then every dataset's and the ticks' sentence. */
export function DataCollectionDetail({card}) {
  return <div className={styles.detail} data-testid="data-collection-detail">
    {card.lines.map(line => <p key={line} className={styles.line}>{line}</p>)}
    {card.rows.length ? <ul className={styles.causes}>{card.rows.map(r => <li key={r.id} data-attention={r.attention ? r.id : undefined}>{r.sentence}</li>)}</ul> : null}
    {card.ticks ? <p className={styles.line}>{card.ticks.text}</p> : null}
    {card.capture ? <p className={styles.line} data-testid="data-capture-text">{card.capture.text}</p> : null}
    {card.coverage?.length ? <ul className={styles.causes} data-testid="data-coverage-text">{card.coverage.map(c => <li key={c.key}>{c.text}</li>)}</ul> : null}
    {card.indices?.length ? <ul className={styles.causes} data-testid="data-index-text">{card.indices.map(c => <li key={c.key}>{c.text}</li>)}</ul> : null}
    {card.backfill ? <p className={styles.line} data-testid="data-backfill-text">{card.backfill.text}</p> : null}
  </div>;
}
