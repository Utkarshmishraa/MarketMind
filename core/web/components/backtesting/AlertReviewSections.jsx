'use client';
// T-1923: replay alert analysis, formerly available from Desk Review.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {getJson} from '@/lib/get-json';
import {plainText} from '@/lib/ui-core/plain-words.js';
import {REVIEW, deskApi} from '@/components/desk/desk-core';
import {DESK_KEY} from '@/components/desk/desk-reads';
import GlanceRows from '@/components/ui/GlanceRows';
import {useDrawer} from '@/components/ui/Drawer';
import styles from '@/components/desk/Review.module.css';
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

export function AlertFlaws({limit = 0}) {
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
  </>;
}
