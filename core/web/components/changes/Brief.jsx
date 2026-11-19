'use client';
// T-3750: the pre-market and after-close briefs (GET /api/ideas/brief?kind=premarket|aftermarket, owner only). Built by the
// ideas service from the pre-market plan's own read; the morning's text is stored once before the open and each of its
// level lines is judged at the close, so the card says what the plan has got right so far. Experimental: no line has a
// measured record beyond the count of levels reached. Information only: nothing here suggests a trade.
import {useLiveQuery} from '@/lib/use-live-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {dayWords} from '@/lib/ist-format';

export const BRIEF_PATH = '/api/ideas/brief';
const POLL_MS = 120_000;   // the brief changes when the plan or the day's candle does, not by the second
export const briefPath = kind => `${BRIEF_PATH}?kind=${encodeURIComponent(kind)}`;
const VERDICT_WORDS = Object.freeze({true: 'Reached', false: 'Not reached'});

/** The card's title: the brief's own ("Before the open", "After the close"). */
export const briefTitle = kind => (kind === 'aftermarket' ? 'After the close' : 'Before the open');

/** The card's body for one answer (pure: tests render it with a fixed answer). */
export function BriefBody({data, error = ''}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="brief-unreadable">The brief is not read: {error}</p>;
  if (!data) return <p className="ui-state" role="status" aria-busy="true">Reading the brief…</p>;
  if (data.status !== 'OK') return <p className="ui-state" data-testid="brief-waiting">{data.note}</p>;
  return <div data-testid="brief" data-kind={data.kind}>
    {data.last_session && data.session ? <p className="ui-state" data-testid="brief-last-session">Last session, {dayWords(data.session)}</p> : null}
    <ul aria-label={data.title}>{data.lines.map(line => <li key={line.id} data-testid="brief-line">
      {line.text}
      {line.verdict === true || line.verdict === false ? <>{' '}<span className="ui-chip" data-tone={line.verdict ? 'ok' : 'info'}>{VERDICT_WORDS[line.verdict]}</span></> : null}
    </li>)}</ul>
    <p className="ui-state" data-testid="brief-record"><small>{data.record?.label}</small></p>
    {data.note ? <p className="ui-state" data-testid="brief-note"><small>{data.note}</small></p> : null}
  </div>;
}

/** The card: its own read (the owner's screens only). */
export default function Brief({kind}) {
  const read = useLiveQuery({key: ['orchestrator', BRIEF_PATH, kind], url: `${ideasBaseUrl()}${briefPath(kind)}`, intervalMs: POLL_MS, market: true});
  return <BriefBody data={read.data} error={read.error} />;
}
