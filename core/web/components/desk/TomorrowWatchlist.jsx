// T-2771: Tomorrow's watchlist on the Desk, before the open only ("Tomorrow's watchlist: 12 picks"), unfolding to each
// pick with why it was picked, the idea type that could trigger and its level, and that type's backtest / paper record
// and stage. From GET /premarket-plan `tomorrow_watchlist`; the service decides when it shows. RESEARCH, advisory only:
// nothing here is an alert, an idea or an order.
import {watchlistView} from '@/lib/ui-core/tomorrow-watchlist.js';
import styles from './Desk.module.css';

export function WatchlistItems({items}) {
  if (!items.length) return null;
  return <ul className={styles.scanlist}>
    {items.map(i => <li key={i.symbol} data-testid="watchlist-item"><b>{i.symbol}</b>{i.why ? ` · ${i.why}` : ''}
      {i.trigger ? <div>Could trigger: {i.trigger}{i.more.length ? ` (also ${i.more.join('; ')})` : ''}</div> : null}
      {i.stage || i.evidence ? <div>{[i.stage, i.evidence].filter(Boolean).join(' · ')}</div> : null}
      {i.gapNote ? <div>{i.gapNote}</div> : null}
    </li>)}
  </ul>;
}

export default function TomorrowWatchlist({block}) {
  const v = watchlistView(block);
  if (!v || !v.desk) return null;
  return <details className={styles.scanline} data-testid="desk-watchlist" title={v.note || undefined}>
    <summary data-testid="desk-watchlist-text">{v.text} · {v.label}</summary>
    {v.gap ? <p>{v.gap}</p> : null}
    <WatchlistItems items={v.items} />
    {v.previous ? <p>{v.previous}</p> : null}
  </details>;
}
