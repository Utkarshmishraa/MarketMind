// (owner 28 Oct 2026) / System › Services and jobs "Data collection".
//   face    one glance row per dataset (its verdict word) and today's ticks (accepted · rejected); a row opens its full
//           sentence (newest session, the sessions held, the gaps; the reject reasons); T-3515: one row per exchange and
//           strike band with the F&O contracts captured now and not captured (never 'complete'); T-3856: one row
//           per Kite connection (the live stream, each capture connection) with the account whose key it runs on
//   drawer  the card's title: the market phase, the headline, the gap window and every row's sentence
// Plain words from the service (core/orchestrator/data_collection.py) through ./data-collection; read-only.
import {useContext} from 'react';
import GlanceRows from '@/components/ui/GlanceRows';
import {EmptySessionContext} from '@/components/ui/EmptyState';
import {offMarketMode} from '@/lib/ui-core/session-mode';
import styles from './SystemScreens.module.css';

/** UI refinement S7 (review of 16 Nov 2026, off-market: 8 rows "0 of N captured", 6 indices "Not recorded" and an empty
 *  news line on the face): off-market (the shell's session) the face is the datasets, the ticks and the backfill; the
 *  live capture rows (strike bands, indices) fold into "Live capture details", and the news link is left out. */
export default function DataCollectionBody({card, offMarket: forced}) {
  const session = useContext(EmptySessionContext);
  const offMarket = forced ?? offMarketMode(session);
  const live = [
    // T-3856: which Kite account's key runs the live stream and each capture connection
    ...(card.connections || []).map(c => ({key: c.key, label: c.label, value: c.value, level: c.level, sentence: c.text, testId: `data-${c.key}`})),
    ...(card.coverage || []).map(c => ({key: `coverage-${c.key}`, label: c.label, value: c.value, level: c.level, sentence: c.text, testId: `data-coverage-${c.key}`})),
    // T-3660: every recorded index, its ticks held or "Not recorded"
    ...(card.indices || []).map(c => ({key: `index-${c.key}`, label: c.label, value: c.value, level: c.level, sentence: c.text, testId: `data-index-${c.key}`}))];
  const rows = [...card.rows.map(r => ({key: r.id, label: r.name, value: r.word, level: r.level, sentence: r.sentence, testId: `data-row-${r.id}`})),
    ...(card.ticks ? [{key: 'ticks', label: card.ticks.label, value: card.ticks.value, level: card.ticks.level, sentence: card.ticks.text, testId: 'data-collection-ticks'}] : []),
    ...(card.capture ? [{key: 'capture', label: card.capture.label, value: card.capture.value, level: card.capture.level, sentence: card.capture.text, testId: 'data-collection-capture'}] : []),
    ...(card.breaks ? [{key: 'breaks', label: card.breaks.label, value: card.breaks.value, level: card.breaks.level, sentence: card.breaks.text, testId: 'data-collection-breaks'}] : []),
    ...(offMarket ? [] : live),
    ...(card.backfill ? [{key: 'backfill', label: card.backfill.label, value: card.backfill.value, level: card.backfill.level, sentence: card.backfill.text, testId: 'data-collection-backfill'}] : []),
    ...(card.quality ? [{key: 'quality', label: card.quality.label, value: card.quality.value, level: card.quality.level, sentence: card.quality.text, testId: 'data-collection-quality'}] : [])];
  return <div data-testid="system-data-collection" data-state={card.state} data-off-market={offMarket ? 'true' : undefined}>
    {rows.length ? <GlanceRows scope="data" label="Datasets" rows={rows} /> : <p className="ui-state" title={card.lines.join(' ')}>{card.word || 'Reading'}</p>}
    {offMarket && live.length ? <details className={styles.group} data-testid="data-collection-live">
      <summary>Live capture details <span>{live.length} {live.length === 1 ? 'line' : 'lines'}</span></summary>
      <GlanceRows scope="data-live" label="Live capture details" rows={live} />
    </details> : null}
    {offMarket ? null : <NewsSourcesLink />}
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
    {card.breaks ? <p className={styles.line} data-testid="data-breaks-text">{card.breaks.text}</p> : null}
    {card.connections?.length ? <ul className={styles.causes} data-testid="data-connections-text">{card.connections.map(c => <li key={c.key}>{c.text}</li>)}</ul> : null}
    {card.coverage?.length ? <ul className={styles.causes} data-testid="data-coverage-text">{card.coverage.map(c => <li key={c.key}>{c.text}</li>)}</ul> : null}
    {card.indices?.length ? <ul className={styles.causes} data-testid="data-index-text">{card.indices.map(c => <li key={c.key}>{c.text}</li>)}</ul> : null}
    {card.backfill ? <p className={styles.line} data-testid="data-backfill-text">{card.backfill.text}</p> : null}
    {card.quality ? <ul className={styles.causes} data-testid="data-quality-text">{card.quality.lines.map(line => <li key={line}>{line}</li>)}</ul> : null}
  </div>;
}
