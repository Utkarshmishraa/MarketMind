'use client';
import {useNow} from '@/components/ui/use-now';
import {ageLabel, timestampAge} from '@/lib/ist-format';

// Lives with the portfolio, not in components/ui: it reads the clock and formats IST ages (lib), so it is not a
// dumb primitive (tests/ui-primitives.test.tsx).
/** A source quote time and a snapshot-read time are different facts; never substitute one silently. */
export default function QuoteAge({at, checkedAt}: {at?: string | null; checkedAt?: string | null}) {
  const now = useNow();
  const clock = now ?? NaN;
  const quote = timestampAge(at, clock);
  const checked = timestampAge(checkedAt, clock);
  const text = quote.seconds !== null ? `${ageLabel(quote.seconds, clock)} old`
    : checked.seconds !== null ? `Quote time unavailable · snapshot read ${ageLabel(checked.seconds, clock)} ago`
      : 'Quote time unavailable';
  return <small data-testid="quote-age" title={quote.title || checked.title} style={{display: 'block', color: 'var(--muted)'}}>{text}</small>;
}
