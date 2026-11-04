'use client';
// T-1923: replay alert analysis and candidate cards, formerly available from Desk Review.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {plainText} from '@/lib/ui-core/plain-words.js';
import {REVIEW, deskApi} from '@/components/desk/desk-core';
import {DESK_KEY} from '@/components/desk/desk-reads';
import {useDeskLive} from '@/components/desk/DeskLive';
import ReviewBlocks from '@/components/desk/ReviewBlocks';
import GlanceRows from '@/components/ui/GlanceRows';
import {useDrawer} from '@/components/ui/Drawer';
import styles from '@/components/desk/Review.module.css';

const failText = error => error?.message || 'network';

/** Owner 4 Nov 2026 ("a list on the left with infinite scroll"): the face keeps the first `limit` flaw cards of the
 *  review (layout.json tuning.flawsInCard); "All N flaws" opens the whole review in the drawer. Pure. */
export function boundFlaws(blocks, limit) {
  const list = blocks.find(b => b.t === 'cards');
  const items = list ? list.items : [];
  if (!limit || items.length <= limit) return {blocks, more: 0};
  return {blocks: blocks.map(b => (b === list ? {...b, items: items.slice(0, limit)} : b)), more: items.length - limit, total: items.length};
}

export function AlertFlaws({limit = 0}) {
  const drawer = useDrawer();
  const [weeks, setWeeks] = useState(1);
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'flaws', weeks], queryFn: () => getJson(`${deskApi()}/alert-review/board?weeks=${weeks}`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const view = q.data ? REVIEW.flawsView(q.data) : null;
  const face = view ? boundFlaws(view.blocks, limit) : null;
  return <>
    <div className={styles.tools}><span>Span</span>{[1, 2, 4].map(w => <button key={w} type="button" className="ui-btn" data-weeks={w} aria-pressed={weeks === w} title={`Review the last ${w} week(s)`} onClick={() => setWeeks(w)}>{`${w} week${w > 1 ? 's' : ''}`}</button>)}
      <button type="button" className="ui-btn" title="Read the review again" onClick={() => q.refetch()}>Refresh</button><span role="status" title={view?.statusTitle}>{q.isFetching ? 'Loading…' : view ? view.status : ''}</span></div>
    {q.error ? <p className={styles.empty} title={`The alert review could not be read (${failText(q.error)}).`}>Review not readable</p> : face ? <ReviewBlocks blocks={face.blocks} /> : null}
    {face?.more ? <button type="button" className="ui-btn" data-testid="flaws-all" title={`${face.more} more not shown on the card`}
      onClick={() => drawer.open({id: 'flaws-all', title: 'Alert flaws, all', body: <ReviewBlocks blocks={view.blocks} />})}>All {face.total} flaws</button> : null}
  </>;
}

export function AlertCandidates() {
  const live = useDeskLive();
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'alert-candidates'], queryFn: () => getJson(`${deskApi()}/alert-review/candidates`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const [why, setWhy] = useState({});
  const [said, setSaid] = useState({});
  const view = q.data ? REVIEW.candidatesView(q.data) : null;
  const decide = async (id, decision) => {
    const reason = String(why[id] || '').trim();
    if (!reason || live.readOnly) return;
    try {
      const response = await fetch(`${deskApi()}/alert-review/decisions`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({evaluation_id: id, decision, reason})});
      let data = {}; try { data = await response.json(); } catch { /* empty */ }
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${response.status}`);
      setSaid(state => ({...state, [id]: REVIEW.CANDIDATE_TEXT.saved(decision)}));
      q.refetch();
    } catch (error) { setSaid(state => ({...state, [id]: REVIEW.CANDIDATE_TEXT.failed(error.message)})); }
  };
  return <div data-testid="alert-candidates">
    <p className={styles.note}><span className="ui-chip" data-tone="info">{view ? view.status : 'REPLAY / SIMULATED'}</span></p>
    {q.error ? <p className={styles.empty} title={`The candidates could not be read (${failText(q.error)}).`}>Candidates not readable</p> : null}
    {view?.empty ? <GlanceRows scope="candidates" rows={[{key: 'none', label: 'Candidates', value: 'None waiting', sentence: view.empty}]} /> : null}
    {view ? view.cards.map(card => <article key={card.id} className="ui-card" data-testid="alert-candidate" data-id={card.id}>
      <h4 title={plainText(card.title) !== card.title ? card.title : undefined}>{plainText(card.title)}</h4>
      <ReviewBlocks blocks={[{t: 'glance', testid: `candidate-${card.id}`, rows: card.rows}]} />
      <div className={styles.tools}>
        <label>Why <input type="text" aria-label="Why" placeholder={REVIEW.CANDIDATE_TEXT.reason} value={why[card.id] || ''} onChange={event => setWhy(state => ({...state, [card.id]: event.target.value}))} /></label>
        <button type="button" className="ui-btn" data-testid="candidate-approve" disabled={card.approve.disabled || live.readOnly} title={plainText(card.approve.title)} onClick={() => decide(card.id, 'APPROVE')}>Approve</button>
        <button type="button" className="ui-btn" data-testid="candidate-reject" disabled={live.readOnly || !String(why[card.id] || '').trim()} onClick={() => decide(card.id, 'REJECT')}>Reject</button>
      </div>
      {card.approve.disabled ? <GlanceRows scope={`approve-${card.id}`} testId="candidate-why-not"
        rows={[{key: 'approve', label: 'Approve', value: 'Not yet', level: 'watch', sentence: `Approve: ${plainText(card.approve.title)}`}]} /> : null}
      {said[card.id] ? <p className={styles.note} role="status">{said[card.id]}</p> : null}
    </article>) : null}
    {view?.note ? <GlanceRows scope="candidates-note" rows={[{key: 'note', label: 'About the candidates', sentence: plainText(view.note)}]} /> : null}
  </div>;
}
