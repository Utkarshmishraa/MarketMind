'use client';
// T-1601: the case file's "Market context (Insight)" card in the React Desk, the old Desk's card (desk-v2.js contextCard
// on context-panel.js) with the same reads and words: what to ask for (context-panel rowSpec: the idea's underlying, side
// and strike, NIFTY for the plan / watch rows, the pick's symbol), GET /market-context re-read every 30 s while the card
// is shown, the chips (spot, PCR, walls, max pain, writers, build-up, confluence; each with its basis as the tooltip),
// the position hint, the source and age line with STALE and why. "Context: loading…" until Insight answers and
// "Context: not available" (the reason as its tooltip) when it does not within the wait. INFORMATION ONLY, UNCALIBRATED:
// no decision, alert, approval or order.
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useEffect, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {useShellSession} from '@/lib/shell-session';
import {layoutPhase} from '@/lib/poll-cadence';
import {CTX, F, M, deskUrl} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import styles from './Review.module.css';
import {factValue} from '@/lib/ui-core/fact-format.js';

export const CONTEXT_TITLE = 'Market context (Insight)';
export const marketContextStatusText = status => factValue(String(status ?? '').toLowerCase());

export default function MarketContextCard({row}) {
  const spec = CTX.rowSpec(row, M);
  const url = spec ? deskUrl(CTX.urlFor(spec)) : null;
  const closed = layoutPhase(useShellSession()) === 'closed';
  const q = useQuery({queryKey: [DESK_KEY, 'market-context', url], enabled: Boolean(url), queryFn: () => getJson(url),
    refetchInterval: () => sessionPeriod(CTX.POLL_MS), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false});
  const [waited, setWaited] = useState(false);
  useEffect(() => { setWaited(false); if (!url) return undefined; const t = setTimeout(() => setWaited(true), CTX.CONTEXT_WAIT_MS); return () => clearTimeout(t); }, [url]);
  const data = CTX.usable(q.data) ? q.data : null;
  if (!data) {
    // T-1559: the one wait rule (context-panel.js waitState, shared with the old Desk): the answer, available or not, ends
    // the wait (a re-read in flight no longer flips it back to loading); its reason is the tooltip
    const answer = q.data !== undefined ? q.data : q.isError ? {available: false, reason: q.error?.status ? `HTTP_${q.error.status}` : 'NETWORK'} : undefined;
    const s = spec ? CTX.waitState(answer, waited ? CTX.CONTEXT_WAIT_MS : 0) : {state: 'nosymbol', reason: null};
    return <p className={styles.empty} data-testid="ctx-msg" data-state={s.state === 'loading' ? 'loading' : 'unavailable'} title={F.contextText(s.state, spec?.symbol, s.reason)}>
      {s.state === 'loading' ? 'Context: loading…' : 'Context: not available'}</p>;
  }
  const texts = CTX.chipTexts(data);
  const hint = CTX.hintView(data.position_hint);
  const stale = CTX.staleText(data, closed);
  const link = CTX.insightLink();
  const meta = CTX.metaText(data);
  return (
    <div data-testid="market-context" aria-label="Market context (information only)">
      <ul className={styles.ctxchips}>{CTX.CHIP_ORDER.filter(k => texts[k]).map(k => (
        <li key={k} className="ui-chip" data-chip={k} data-tone={texts[k][1] || 'mute'} title={texts[k][2]}>{texts[k][0]}</li>))}</ul>
      {hint ? <p className={styles.ctxhint} title={hint.title} data-testid="ctx-hint"><span className="ui-chip" data-tone={hint.status === 'ALIGNED' ? 'up' : hint.status === 'CONFLICTING' ? 'down' : 'mute'} data-field="hint-status">{marketContextStatusText(hint.label)}</span>
        <span data-field="hint-text">{hint.text}</span></p> : null}
      <p className={styles.ctxmeta}>
        <span>Market context · read now</span>
        {stale ? <span className={data.stale && !closed ? styles.stale : undefined} data-testid="ctx-stale">{factValue(stale)}</span> : null}
        <span title={meta} data-testid="ctx-meta">{meta}</span>
        <a href={link.href} target="_blank" rel="noopener noreferrer">{link.text}</a>
      </p>
    </div>
  );
}
