'use client';
// T-1923: replay alert analysis and candidate cards, formerly available from Desk Review.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {plainText} from '@/lib/ui-core/plain-words.js';
import {REVIEW, deskApi} from '@/lib/desk-shared';
import {DESK_KEY} from '@/lib/desk-shared';
import {useDeskLive} from '@/components/backtesting/DeskLive';
import ReviewBlocks from '@/components/backtesting/ReviewBlocks';
import GlanceRows from '@/components/ui/GlanceRows';
import {useDrawer} from '@/components/ui/Drawer';
import styles from '@/components/backtesting/Review.module.css';
import own from './BacktestScreens.module.css';

const failText = error => error?.message || 'network';

/** Owner 4 Nov 2026 ("a list on the left with infinite scroll"): the face keeps the first `limit` flaw rows of the
 *  review (layout.json tuning.flawsInCard, ranked by harm); "All N flaws" opens the whole list in the drawer. Pure. */
export function boundFlaws(rows, limit) {
  if (!limit || rows.length <= limit) return {rows, more: 0};
  return {rows: rows.slice(0, limit), more: rows.length - limit, total: rows.length};
}

/** Owner 5 Nov 2026: one compact row per flaw (desk-review.js flawsView rows): name and verdict chip, the plain meaning
 *  muted under it, then "N of M alerts · hit target 1 first X% vs Y% without it"; how many could not be checked is a
 *  muted suffix whose tooltip lists why. */
export function FlawList({rows}) {
  return <ol className={own.flaws} data-testid="flaw-list">{rows.map(r => <li key={r.tag} data-testid={r.testid} data-verdict={r.verdict.key}>
    <div className={own.flawHead}><span className={own.name} title={[r.meaningTitle, r.kind && `Kind: ${r.kind}`].filter(Boolean).join(' · ') || undefined}>{r.title}</span>
      <span className={`ui-chip ${own.verdict}`} data-tone={r.verdict.tone} data-testid="flaw-verdict" title={r.verdict.title}>{r.verdict.text}</span></div>
    {r.meaning ? <p className={own.line} data-testid="flaw-meaning" title={r.meaningTitle ? plainText(r.meaningTitle) : undefined}>{plainText(r.meaning)}</p> : null}
    <p className={own.flawFacts} title={r.compareTitle}><span>{r.count}</span> · <span>{r.compare[0]}</span> <span>{r.compare[1]}</span>
      {r.unchecked ? <span className={own.dim} title={r.uncheckedTitle || undefined}> · {r.unchecked} not checkable</span> : null}</p>
  </li>)}</ol>;
}

const FlawNotes = ({view}) => (view.notes.length ? <GlanceRows scope="flaw-notes" testId="flaw-notes" rows={view.notes.map(n => ({key: n.k, label: n.label, sentence: plainText(n.sentence)}))} /> : null);

export function AlertFlaws({limit = 0, candidatesNone = false}) {
  const drawer = useDrawer();
  const [weeks, setWeeks] = useState(1);
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'flaws', weeks], queryFn: () => getJson(`${deskApi()}/alert-review/board?weeks=${weeks}`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const view = q.data ? REVIEW.flawsView(q.data) : null;
  const face = view ? boundFlaws(view.rows, limit) : null;
  return <>
    <div className={styles.tools}><span>Span</span>{[1, 2, 4].map(w => <button key={w} type="button" className="ui-btn" data-weeks={w} aria-pressed={weeks === w} title={`Review the last ${w} week(s)`} onClick={() => setWeeks(w)}>{`${w} week${w > 1 ? 's' : ''}`}</button>)}
      <button type="button" className="ui-btn" title="Read the review again" onClick={() => q.refetch()}>Refresh</button><span role="status" title={view?.statusTitle}>{q.isFetching ? 'Loading…' : view ? view.status : ''}</span></div>
    {q.error ? <p className={styles.empty} title={`The alert review could not be read (${failText(q.error)}).`}>Review not readable</p>
      : view?.empty ? <p className={styles.empty}>{view.empty}</p> : face ? <FlawList rows={face.rows} /> : null}
    {face?.more ? <button type="button" className="ui-btn" data-testid="flaws-all" title={`${face.more} more not shown on the card`}
      onClick={() => drawer.open({id: 'flaws-all', title: 'Alert flaws, all', body: <><FlawList rows={view.rows} /><FlawNotes view={view} /></>})}>All {face.total} flaws</button> : null}
    {!limit && view ? <FlawNotes view={view} /> : null}
    {candidatesNone ? <GlanceRows scope="flaw-candidates" testId="flaw-candidates" rows={[{key: 'none', label: 'Tuning candidates', value: 'None waiting', sentence: REVIEW.CANDIDATE_TEXT.none}]} /> : null}
  </>;
}

/** The nightly search's open candidates (one read, shared by the page and the card). `none` = read and nothing waiting. */
export function useAlertCandidates() {
  const q = useQuery({queryKey: [DESK_KEY, 'review', 'alert-candidates'], queryFn: () => getJson(`${deskApi()}/alert-review/candidates`), retry: false, refetchOnWindowFocus: false, staleTime: Infinity});
  const view = q.data ? REVIEW.candidatesView(q.data) : null;
  return {q, view, none: Boolean(view?.empty) && !q.error};
}

export function AlertCandidates() {
  const live = useDeskLive();
  const {q, view} = useAlertCandidates();
  const [why, setWhy] = useState({});
  const [said, setSaid] = useState({});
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
