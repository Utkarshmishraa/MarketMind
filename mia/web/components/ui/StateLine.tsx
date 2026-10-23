// T-1398 (T-1394 section 3.3): the one-line empty / stale / unavailable states of the layout. One 12 px line, the
// reason in words and the last good time: never a blank, never a spinner. Presentation only.
import type {ReactNode} from 'react';

export interface StateLineProps {
  /** what is missing or old, in words ("Tracker not read since 12:01") */
  reason: ReactNode;
  /** last good time, already formatted ("12:01"); omitted when there never was one */
  lastGood?: ReactNode;
}

const line = (kind: string, head: string, {reason, lastGood}: StateLineProps) => (
  <p className="ui-state" data-kind={kind} role="status">
    {head}{reason}{lastGood ? <> · last good {lastGood}</> : null}
  </p>
);

/** "Not available: <reason> · last good 12:01" */
export const UnavailableState = (props: StateLineProps) => line('na', 'Not available: ', props);
/** "STALE: <reason> · last good 12:01" (amber) */
export const StaleState = (props: StateLineProps) => line('stale', 'STALE: ', props);
/** "Nothing yet: <reason>" */
export const EmptyLine = ({reason}: {reason: ReactNode}) => line('empty', 'Nothing yet: ', {reason});

/** An age chip: "7 s", amber "STALE 3 min" over the limit, red over 3x (the text comes from ui-core ageOf). */
export function AgeChip({age}: {age: {state: string; text: string; tone: string}}) {
  return <span className="ui-age" data-state={age.state} data-tone={age.tone}>{age.text}</span>;
}

/** A state chip: word + tone, never colour alone. */
export function Chip({tone = 'info', children}: {tone?: 'ok' | 'act' | 'crit' | 'dec' | 'info'; children: ReactNode}) {
  return <span className="ui-chip" data-tone={tone}>{children}</span>;
}
