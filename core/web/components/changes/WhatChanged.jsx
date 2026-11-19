'use client';
// T-3755: "What changed", a feed of what moved for your open positions, then the names you watch, then the market, each
// line with how often that kind of change followed through before (GET /api/ideas/changes, owner only; the ideas service
// ranks, dedupes and grades: this file only draws). Information only: it never sounds, never blocks, never suggests a
// trade. Off-market it shows the last session, said so. Home draws every tier; Trades draws the position lines alone.
import {useLiveQuery} from '@/lib/use-live-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {dayWords} from '@/lib/ist-format';
import {whenText} from '@/components/trades/trades-words';

export const CHANGES_PATH = '/api/ideas/changes';
const POLL_MS = 30_000;   // the service reads once a minute; a poll twice that often shows each new line within half a minute
export const TIER_WORDS = Object.freeze({position: 'Your position', watch: 'A name you watch', market: 'The market'});

/** The read's path for a tier ('position' on Trades; none = every tier on Home). */
export const changesPath = tier => (tier ? `${CHANGES_PATH}?tier=${encodeURIComponent(tier)}` : CHANGES_PATH);

function Line({item, now}) {
  const record = item.record?.label;
  return <li data-testid="change-line" data-tier={item.tier} title={item.why_ranked}>
    <b data-testid="change-headline">{item.headline}</b>{' '}
    <span className="ui-chip" data-tone={item.tier === 'position' ? 'act' : 'info'}>{TIER_WORDS[item.tier] || 'The market'}</span>
    <br /><small>{whenText(item.at, now)}{record ? ` · ${record}` : ''}</small>
  </li>;
}

/** The card's body for one answer (pure: tests render it with a fixed answer and clock). */
export function WhatChangedBody({data, error = '', now = Date.now(), tier = null}) {
  if (error) return <p className="ui-state" data-tone="act" data-testid="changes-unreadable">What changed is not read: {error}</p>;
  if (!data) return <p className="ui-state" role="status" aria-busy="true">Reading what changed…</p>;
  const pinned = data.pinned || [], folded = data.folded || [];
  if (!pinned.length && !folded.length) {
    return <p className="ui-state" data-testid="changes-empty">{tier === 'position' ? 'Nothing has changed for your positions yet.' : data.note}</p>;
  }
  return <div data-testid="changes">
    {data.last_session && data.session ? <p className="ui-state" data-testid="changes-last-session">Last session, {dayWords(data.session)}</p> : null}
    <ul aria-label="What changed">{pinned.map(i => <Line key={i.id} item={i} now={now} />)}</ul>
    {folded.length ? <details data-testid="changes-folded"><summary>{folded.length} more</summary>
      <ul aria-label="More changes">{folded.map(i => <Line key={i.id} item={i} now={now} />)}</ul></details> : null}
    <p className="ui-state"><small>{data.note}</small></p>
  </div>;
}

/** The card: its own read (the owner's screens only), polled in session and slowly off-market. */
export default function WhatChanged({now, tier = null}) {
  const read = useLiveQuery({key: ['orchestrator', CHANGES_PATH, tier || 'all'], url: `${ideasBaseUrl()}${changesPath(tier)}`,
    intervalMs: POLL_MS, market: true});
  return <WhatChangedBody data={read.data} error={read.error} now={now} tier={tier} />;
}
