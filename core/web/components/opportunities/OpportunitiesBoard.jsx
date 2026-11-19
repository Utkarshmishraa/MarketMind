'use client';
// T-3765 (the opportunity board, wired): one section of the Ideas list, folded until opened. The ranked names first (grade, then
// how near the trigger), the unproven group folded under them, and when nothing verified is near a trigger a pointer to the
// silence card. The server ranks (GET /api/ideas/opportunities); this only draws it. Decision support only: it never alerts.
import {SideSection} from '@/components/ui/SideSection';
import {useFold} from '@/components/ui/use-viewer-prefs';
import {boardView} from './opportunities-model';
import {useOpportunities} from './useOpportunities';
import styles from '@/components/desk/DeskView.module.css';

const Row = ({r}) => <li className={styles.item} data-testid="opportunity-row" data-grade={r.grade}>
  <span><strong>{r.name}</strong>{r.side ? ` ${r.side}` : ''} <span className="ui-chip" data-tone={r.tone}>{r.grade}</span></span>
  <span className={styles.dim}>{r.distance}{r.why ? ` · ${r.why}` : ''}</span>
  {r.strength ? <span className={styles.dim} data-testid="opportunity-strength">{r.strength}</span> : null}
  {r.unusual.map(w => <span key={w} className={styles.dim} data-testid="opportunity-unusual">Unusual for this time of day: {w}</span>)}
</li>;

const showSilence = () => document.querySelector('[data-testid="desk-silence"]')?.scrollIntoView({block: 'nearest'});

export function OpportunitiesBody({view}) {
  if (!view) return <p className={styles.dim} data-testid="opportunities-reading">Reading the opportunities…</p>;
  if (view.state === 'none') return <p className={styles.dim} data-testid="opportunities-none">{view.note}</p>;
  return <div data-testid="opportunities-body">
    <p className={styles.dim}>{[view.scope, view.sample].filter(Boolean).join(' · ')}</p>
    {view.dayShape.map(l => <p key={l} className={styles.dim} data-testid="opportunities-day-shape">{l}</p>)}
    {view.ranked.length ? <ul className={styles.rows} data-testid="opportunities-ranked">{view.ranked.map(r => <Row key={r.key} r={r} />)}</ul>
      : <p className={styles.dim} data-testid="opportunities-no-ranked">No name has a proven or small-edge rule behind it right now.</p>}
    {view.silence ? <p className={styles.dim} data-testid="opportunities-silence">{view.silence}{' '}
      <button type="button" className="ui-btn" onClick={showSilence}>Why no alert ›</button></p> : null}
    {view.unproven.length ? <details data-testid="opportunities-unproven"><summary className={styles.dim}>{view.unproven.length} not proven (grey)</summary>
      <ul className={styles.rows}>{view.unproven.map(r => <Row key={r.key} r={r} />)}</ul></details> : null}
    {view.note ? <p className={styles.dim}>{view.note}</p> : null}
    <p className={styles.dim}>{view.label}</p>
  </div>;
}

/** The section: folded by default (this browser remembers a fold), its head says how many names are near a trigger. */
export default function OpportunitiesSection() {
  const [open, toggle] = useFold('desk-view', 'opportunities', false);
  const read = useOpportunities(true);
  const view = boardView(read.data);
  const near = view?.state === 'ready' ? view.near.length : null;
  return <SideSection title="Opportunities" open={open} onToggle={toggle} count={near} testid="desk-opportunities" rowsId="desk-opportunities-rows"
    extra={near === null ? null : <span className={styles.dim}>{near ? 'near a trigger' : 'none near'}</span>}>
    {read.error && !read.data ? <p className={styles.dim} data-testid="opportunities-error">Could not read the opportunities just now.</p> : <OpportunitiesBody view={view} />}
  </SideSection>;
}
