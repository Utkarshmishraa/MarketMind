'use client';
// T-4238 (owner 19 Nov 2026): the owner-only "Channel ideas" card on the Ideas page. Compact, evidence first (./channel-ideas-model.js),
// on the shared Card / FactRows / AiLabel (one card above the Ideas list, not a second card grid). Draws nothing when the watch is off, when the AI service is off, or when this viewer may
// not read it (the front door answers 403). Decision support only: nothing here places, approves or records anything.
import {useMemo, useState} from 'react';
import AiLabel from '@/components/ui/AiLabel';
import Card from '@/components/ui/Card';
import FactRows from '@/components/ui/FactRows';
import ReadError from '@/components/ui/ReadError';
import {useChannelIdeas} from '@/hooks/useChannelIdeas';
import {channelView} from './channel-ideas-model';

const FIRST = 3;   // the newest few; the rest open on request

/** The card of a channel view (exported for the tests). */
export function channelGridCard(view, open, onToggle) {
  const shown = open ? view.items : view.items.slice(0, FIRST);
  return {
    id: 'channel-ideas', title: view.title, urgency: 'info', calm: !view.items.length, count: view.items.length,
    chip: <AiLabel local />,
    body: <div data-testid="channel-ideas">
      <p className="ui-state" data-testid="channel-status">{view.label}. {view.line}</p>
      {view.empty ? <p className="ui-state" data-testid="channel-empty">{view.empty}</p> : null}
      {shown.map((item) => (
        <section key={item.key} data-testid="channel-idea" aria-label={item.title}>
          <h4>{item.title}{item.time ? <span className="ui-state"> · {item.time}</span> : null}</h4>
          <FactRows rows={item.rows} label={`${item.title}: evidence`} testId="channel-facts" />
          {item.flags.length ? <p className="ui-state">{item.flags.join('. ')}.</p> : null}
        </section>
      ))}
      {view.items.length > FIRST ? (
        <button type="button" className="ui-btn" data-control="channel-more" onClick={onToggle}>
          {open ? 'Show fewer' : `Show all ${view.items.length}`}
        </button>
      ) : null}
    </div>,
    footer: <p className="ui-state">{view.footer}</p>,
  };
}

export default function ChannelIdeas() {
  const read = useChannelIdeas();
  const [open, setOpen] = useState(false);
  const view = useMemo(() => channelView(read.data), [read.data]);
  const status = read.error && read.error.status;
  const card = useMemo(() => (view ? [channelGridCard(view, open, () => setOpen((v) => !v))] : []), [view, open]);
  if (status === 403 || status === 503) return null;           // not the owner, or the AI service is off: nothing to say
  if (read.error && !read.data) return <ReadError what="the channel ideas" lastGood="No successful read yet." onRetry={() => read.refetch()} />;
  if (!card.length) return null;
  const c = card[0];
  return <section aria-label="Channel ideas" data-testid="channel-ideas-section"><Card id={c.id} title={c.title} state={c.chip} footer={c.footer}>{c.body}</Card></section>;
}
