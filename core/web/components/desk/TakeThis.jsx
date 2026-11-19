'use client';
// Owner 12 Nov 2026: the selected idea's "Take this?" summary (./take-summary.js), first in the case column: the answer,
// the levels with the money per lot, the lots today's room allows, the risk and charges for one lot, one line why, and the
// regime and scenario. It reuses the idea's case read and the Size card's reads (same React Query keys: no new read).
// Limits only, never a suggested size; YOU place any order in Kite. Nothing here orders anything.
import {useIdeaCase} from './case/IdeaCase';
import {useSizeView} from './case/SizeCard';
import {takeSummary} from './take-summary';
import {useTradesResults} from '@/hooks/useTradesView';
import {useAccountChoice} from '@/lib/account-choice';
import {useOwnerTradesAccess} from '@/lib/use-shell-status';
import FactRows from '@/components/ui/FactRows';
import styles from './DeskView.module.css';

/** The drawn summary (pure; tests render it with fixed data). */
export function TakeView({summary}) {
  const s = summary;
  return <section className={styles.take} aria-label="Take this?" data-testid="take-this" data-answer={s.answer.tone}>
    <p className={styles.takeHead}><span>Take this?</span> <span className="ui-chip" data-tone={s.answer.tone} data-testid="take-answer">{s.answer.word}</span>
      {s.experimental ? <span className="ui-chip" data-tone="act" data-testid="take-experimental">Experimental scenario</span> : null}</p>
    {s.facts.length ? <FactRows rows={s.facts.map(f => ({key: f.key, label: f.label, value: f.value, tone: f.tone || undefined}))} label="Take this: the trade" testId="take-facts" /> : null}
    {s.warn ? <p className={styles.warn} role="status" data-testid="take-warn">{s.warn}</p> : null}
    {s.why ? <p className={styles.why} data-testid="take-why">{s.why}</p> : null}
    {s.setting ? <p className={styles.dim} data-testid="take-setting">{s.setting}</p> : null}
    {s.trace ? <p className={styles.dim} data-testid="take-trace">{s.trace}</p> : null}
    {(s.record || []).map(line => <p key={line} className={styles.dim} data-testid="take-record">{line}</p>)}
    {(s.news || []).map(line => <p key={line} className={styles.dim} data-testid="take-news">{line}</p>)}
    <p className={styles.dim}>You pick the size and place the order in Kite; the app never does.</p>
  </section>;
}

/** The live summary of a selected idea row (eventId: the row's idea event). */
export default function TakeThis({row, eventId, viewVersion = ''}) {
  const read = useIdeaCase(eventId, viewVersion);
  const idea = read.data?.idea || null;
  const {v} = useSizeView(idea?.size || null);
  const [account] = useAccountChoice();
  const results = useTradesResults(account, useOwnerTradesAccess() === 'owner');   // T-3590: your record, owner only
  return <TakeView summary={takeSummary({row, idea, size: idea?.size ? v : null, results})} />;
}
