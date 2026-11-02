// T-2686 (user review 2 Nov 2026: "first a scanner that filters the stocks, then analyse only those"): the Desk's one
// compact scanner line. In session: "Scanner: 12 stocks picked", unfolding to each stock with its reasons in plain words
// (the ideas service's stage-1 shortlist, carried on GET /desk/watch `scanner`). Outside the session it says
// "Scanner: Closed - last scan 15:29" and the last list stays muted, never shown as live. Information only: a picked
// stock is analysed first; it is not an alert, an idea or an order.
import {WATCH} from './desk-core';
import styles from './Desk.module.css';

export default function ScannerLine({scanner}) {
  const v = WATCH.scannerView(scanner);
  if (!v) return null;
  return <details className={styles.scanline} data-tone={v.tone || undefined} data-testid="desk-scanner" title={v.title || undefined}>
    <summary data-testid="desk-scanner-text">{v.text}</summary>
    {v.items.length ? <ul className={styles.scanlist}>
      {v.items.map(i => <li key={i.symbol} data-testid="desk-scanner-item"><b>{i.symbol}</b>{i.why ? ` · ${i.why}` : ''}</li>)}
    </ul> : null}
  </details>;
}
