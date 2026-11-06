'use client';
import {useNow} from '@/components/ui/use-now';
import {ageLabel, istDateTime, timestampAge} from '@/lib/ist-format';

// Lives with the portfolio, not in components/ui: it reads the clock and formats IST ages (lib), so it is not a
// dumb primitive (tests/ui-primitives.test.tsx).
/** A source quote time and a snapshot-read time are different facts; never substitute one silently.
 *  T-1811: `closed` is the page's one session answer (the same as its KPI tiles and cards): off-market Kite's last price
 *  is the last session's settled price, said as such with when it was read, never as an ageing quote. */
/** T-3044: Kite's holdings read carries no quote time for any row: the plain truth once, above the table, never on each row. */
export function NoQuoteTimeNote({checkedAt}: {checkedAt?: string | null}) {
  const now = useNow();
  const clock = now ?? NaN;
  const checked = timestampAge(checkedAt, clock);
  return <small data-testid="holdings-no-quote-time" title={checked.title} style={{display: 'block', color: 'var(--muted)'}}>{`Prices came with no quote time${checked.seconds !== null ? ` · read ${ageLabel(checked.seconds, clock)} ago` : ''}`}</small>;
}

export default function QuoteAge({at, checkedAt, basis, asOf, closed = false}: {at?: string | null; checkedAt?: string | null; basis?: string | null; asOf?: string | null; closed?: boolean}) {
  const now = useNow();
  const clock = now ?? NaN;
  const quoteAt = asOf || at;
  const quote = timestampAge(quoteAt, clock);
  const checked = timestampAge(checkedAt, clock);
  const basisText = basis && asOf ? istDateTime(asOf) : '';
  const closedText = !closed ? '' : quote.seconds !== null ? `Last close · ${istDateTime(quoteAt)}`
    : checked.seconds !== null ? `Last close · read ${istDateTime(checkedAt)}` : 'Last close';
  const text = basisText ? `${String(basis).toLowerCase()} ${basisText}`
    : closedText ? closedText
    : quote.seconds !== null ? `${ageLabel(quote.seconds, clock)} old`
    : checked.seconds !== null ? `Quote time unavailable · snapshot read ${ageLabel(checked.seconds, clock)} ago`
      : 'Quote time unavailable';
  return <small data-testid="quote-age" title={quote.title || checked.title} style={{display: 'block', color: 'var(--muted)'}}>{text}</small>;
}
