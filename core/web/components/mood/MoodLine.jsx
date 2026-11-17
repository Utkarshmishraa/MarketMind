'use client';
// T-3747: the market mood as one line (Home's index cards, the Option chain header) and as a chip (an idea row).
// Information only: it reads the mood and shows it; it never changes an idea, its band or its status. The reads are
// batched per page (hooks/useMood.ts useMoodMap); without a query client (a static render) nothing is drawn.
import {useContext} from 'react';
import {QueryClientContext} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {useMoodMap} from '@/hooks/useMood';
import {moodLine, moodSymbol} from './mood-model';

export const MOOD_NOT_AVAILABLE = 'Market mood: not available';

/** The chip of a mood already read ('Market mood: Bearish · 4 of 6 parts'), or the plain not-available chip. */
export function MoodBadge({mood, unavailable = false}) {
  const line = moodLine(mood);
  if (line) return <Chip tone={line.tone} title={line.title} data-mood-chip="">{line.text}</Chip>;
  return unavailable ? <Chip tone="info" data-mood-chip="" title="The mood could not be read now.">{MOOD_NOT_AVAILABLE}</Chip> : null;
}

/** children({map, failed, loading}) with one batched read of every symbol's mood; {} without a query client. */
export function WithMoods({symbols, children}) {
  const client = useContext(QueryClientContext);
  return client ? <MoodsRead symbols={symbols}>{children}</MoodsRead> : children({map: {}, failed: false, loading: false});
}

function MoodsRead({symbols, children}) {
  return children(useMoodMap(symbols));
}

/** One line for an underlying: the chip and its time words ('Read at 10:19', ', stale' when a part is older than its
 *  refresh / 'As of the close, Fri 13 Nov'). */
export default function MoodLine({symbol}) {
  const sym = moodSymbol(symbol);
  if (!sym) return null;
  return (
    <WithMoods symbols={[sym]}>{({map, failed}) => {
      const mood = map[sym];
      if (!mood && !failed) return null;   // still reading: nothing moves in
      return (
        <p className="ui-state" data-testid="mood-line" data-symbol={sym}>
          <MoodBadge mood={mood} unavailable /> {mood ? moodLine(mood)?.when : ''}
        </p>
      );
    }}</WithMoods>
  );
}
