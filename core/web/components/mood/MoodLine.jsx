'use client';
// T-3747: the market mood as one line (Home's index cards, the Option chain header) and as a chip (an idea row, the
// Charts side card). Information only: it reads the mood and shows it; it never changes an idea, its band or its status.
import {useContext} from 'react';
import {QueryClientContext} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {useMood} from '@/hooks/useMood';
import {moodLine, moodSymbol} from './mood-model';

/** The chip of a mood already read ('Market mood: Bearish · 4 of 6 parts'), or nothing. */
export function MoodBadge({mood}) {
  const line = moodLine(mood);
  return line ? <Chip tone={line.tone} title={line.title} data-mood-chip="">{line.text}</Chip> : null;
}

function RowMoodRead({symbol}) {
  const read = useMood(symbol);
  return read.data?.label ? <span data-testid="desk-row-mood"><MoodBadge mood={read.data} /></span> : null;
}

/** The idea row's chip of its underlying's mood. Beside the row's own chips: it never changes the row's band, status or
 * order (those come from the server's Ideas view). Renders nothing without a query client (static renders) or a symbol. */
export function RowMood({symbol}) {
  const client = useContext(QueryClientContext);
  const sym = moodSymbol(symbol);
  return client && sym ? <RowMoodRead symbol={sym} /> : null;
}

/** One line for an underlying: the chip and its time words ('Live, 10:19' / 'As of the close, Fri 13 Nov'). */
export default function MoodLine({symbol}) {
  const client = useContext(QueryClientContext);
  const sym = moodSymbol(symbol);
  return client && sym ? <MoodLineRead sym={sym} /> : null;   // nothing in a static render without a query client
}

function MoodLineRead({sym}) {
  const read = useMood(sym);
  const line = moodLine(read.data);
  if (!line) return null;
  return (
    <p className="ui-state" data-testid="mood-line" data-symbol={sym}>
      <MoodBadge mood={read.data} /> {line.when}
    </p>
  );
}
