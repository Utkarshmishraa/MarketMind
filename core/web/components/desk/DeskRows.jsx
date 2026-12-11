'use client';
// T-3266: the Desk's left menu, the one shared side menu (components/ui/SideNav + SideSection, as Trades and Charts):
// three sections (Act now, Watch, Info), each row a label, its numbers and ONE status word; the row's one short reason is
// in its case beside the list (owner 10 Nov 2026: no "?" per row). Every word comes from the server's Desk view
// (core/ideas/desk_view.py). Presentation only.
import {SideNav, sideActive} from '@/components/ui/SideNav';
import SideSection from '@/components/ui/SideSection';
import {useFold} from '@/components/ui/use-viewer-prefs';
import {useEffect, useState} from 'react';
import {Chip} from '@/components/ui';
import {bandMix} from './kinds';
import {actParts, bandPage, BAND_PAGE, groupByReason, groupHead, isMeasuredOnly, moodView, newSince, numbersLine, rowChips, rowLines, rowTitle, silenceView, statusText, toneOf} from './desk-view-model';
import styles from './DeskView.module.css';
import {MoodBadge, WithMoods} from '@/components/mood/MoodLine';   // a failed read's chip only
import {moodSymbol} from '@/components/mood/mood-model';

/** The underlying a row's market mood is read for (T-3747). */
export const rowUnderlying = row => moodSymbol(row.underlying || row.case?.chart?.symbol);
const UNREAD = Object.freeze({});   // a failed mood read: the row shows 'not available'
const moodOf = (moods, row) => moods[rowUnderlying(row)] || (moods.failed && rowUnderlying(row) ? UNREAD : null);

/** A review of a stock you hold (desk_view.py); a past day's idea reviews are 'review' too, in group 'idea'. */
export const isHoldingReview = row => row.kind === 'review' && row.group === 'stock';

export function HoldingReviewsGroup({rows, now, selected, onSelect, moods}) {
  if (!rows.length) return null;
  return <li data-testid="holding-reviews-group"><details open={rows.some(r => r.key === selected) || undefined}>
    <summary className={styles.dim}>{rows.length} holding review{rows.length === 1 ? '' : 's'}</summary>
    <ul className={styles.rows}>{rows.map(row => <DeskRow key={row.key} row={row} now={now} selected={selected === row.key}
      onSelect={onSelect} mood={moodOf(moods, row)} />)}</ul>
  </details></li>;
}

export function PaperResultsLink() {
  return <p className={styles.dim} data-testid="desk-paper-results-link">Paper results for ideas held to paper:{' '}
    <a href="/research?tab=paper&view=day-review">See the day’s option outcomes and reasons ›</a></p>;
}

function RowMood({view: v}) {
  return v ? <Chip tone={v.chip.tone} title={v.chip.title} data-mood-chip="">{v.chip.text}</Chip> : <MoodBadge mood={null} unavailable />;
}

export function DeskRow({row, now, selected, onSelect, mood = null}) {
  const tone = toneOf(row.status);
  const view = mood ? moodView(mood) : null;
  return <li className={styles.item} data-testid="desk-row" data-key={row.key} data-band={row.band} data-group={row.group}
    data-measured={isMeasuredOnly(row) ? 'true' : undefined}>
    <div className={styles.line} data-row-card="">
      {/* owner 10 Nov 2026 (restore the old list look): the old Desk row card, a tier dot, the name, its numbers, then its chip */}
      <button type="button" className={`ui-side-item ${styles.row}`} {...sideActive(selected)} onClick={() => onSelect(row.key)}>
        <span className={styles.glyph} data-tone={tone} aria-hidden="true" />
        <span className={styles.label}>{rowTitle(row)}</span>
        <span className={styles.numbers} data-testid="desk-row-numbers">{numbersLine(row, now)}</span>
        <span className={styles.chips}><span className="ui-chip" data-tone={tone === 'warn' ? 'act' : tone} data-testid="desk-row-status">{statusText(row)}</span></span>
        {/* owner 11 Nov 2026: the old card's chips (asset, expiry, My strategy, not takeable) and short lines are back */}
        {rowChips(row).length ? <span className={styles.rowChips} data-testid="desk-row-chips">{rowChips(row).map(c =>
          <span key={c.text} className="ui-chip" data-tone={c.tone || 'mute'} title={c.title || undefined}>{c.text}</span>)}</span> : null}
        {rowLines(row).length ? <span className={styles.lines} data-testid="desk-row-lines">{rowLines(row).map(l =>
          <span key={l} className={styles.lineText}>{l}</span>)}</span> : null}
        {/* T-3747: the underlying's market mood, a labelled chip beside the row (information only, never its band or status) */}
        {/* T-3812: the chip says the mood only; what it was read from is in the case's Market mood card */}
        {/* T-4398: an unmeasured mood is noise on a row (it stays in the case); a failed read still says so */}
        {mood && (!view || view.measured) ? <span data-testid="desk-row-mood"><RowMood view={view} /></span> : null}
      </button>
    </div>
  </li>;
}

/** T-3773: nothing to take now. Says so with its time and names what would change it (served words only). */
export function SilenceCard({silence}) {
  const v = silenceView({silence});
  if (!v) return null;
  return <div data-testid="desk-silence" role="status">
    <p className={styles.dim}><strong>{v.title}</strong>{v.asOf ? ` · ${v.asOf}` : ''}</p>
    {v.lines.length ? <>
      <p className={styles.dim}>What would change it:</p>
      <ul className={styles.rows}>{v.lines.map(l => <li key={l.text} className={styles.dim} data-change={l.kind}>{l.text}</li>)}</ul>
    </> : v.empty ? <p className={styles.dim}>{v.empty}</p> : null}
    {v.basis ? <p className={styles.dim}>{v.basis}</p> : null}
  </div>;
}

function Band({band, now, selected, onSelect, since, moods = {}, silence = null}) {
  const [open, toggle, setOpen] = useFold('desk-view', band.id, band.open);
  // T-3812 (owner 17 Nov 2026: the page opened with every group folded beside the selected idea's case): the group
  // that holds the selected row opens when the selection lands in it; a fold you make after that stays
  const holds = band.rows.some(r => r.key === selected);
  useEffect(() => { if (holds) setOpen(true); }, [holds, setOpen]);
  // T-3825: Act now in its two parts (Take now, then Sent, still running); "new" counts only what can be taken now
  const parts = actParts(band);
  const fresh = newSince(parts ? parts[0].rows : band.rows, since);   // the old Desk's "new since your last look" per section
  // live 17 Nov 12:38 ("Act now      9      · running 2"): every head note had its own push to the right; the open Act now
  // head now reads as one phrase, "Act now 9 · running 2", and the notes sit beside the count with the head's own gap
  const count = parts ? parts[0].rows.length : band.rows.length;
  const phrase = Boolean(parts && open);
  // T-4033: a band that is not ideas alone says what its count is made of ("13 ideas, 7 index levels, ...")
  const mix = bandMix(band);
  const extra = [phrase ? <span key="n" className={styles.dim} data-field="count" data-testid="band-count">{count}</span> : null,
    parts ? <span key="run" className={styles.dim} data-testid="band-running">{`· running ${parts[1].rows.length}`}</span> : null,
    mix ? <span key="mix" className={styles.dim} data-testid="band-mix">{mix}</span> : null,
    fresh ? <span key="new" className={styles.dim} data-testid="band-new-since">{phrase ? `· ${fresh}` : fresh}</span> : null].filter(Boolean);
  // T-3927: Info (the session's log) draws a first page, newest first, and grows with "Show more"
  const [pages, setPages] = useState(1);
  const page = band.id === 'info' ? bandPage(band.rows, pages, selected) : {rows: band.rows, more: 0};
  const rowsOf = list => {
    const holdingReviews = band.id === 'info' ? list.filter(isHoldingReview) : [];
    const visible = holdingReviews.length ? list.filter(row => !isHoldingReview(row)) : list;
    const grouped = groupByReason(visible).map(g => (g.folded
        // T-3381: the unproven-type rows under one closed line; each is still alerted, counted and one tap away
        ? <li key={`fold:${g.reason}`} data-testid="desk-fold-group"><details open={g.rows.some(r => r.key === selected) || undefined}>
          <summary className={styles.dim} data-testid="desk-fold-summary">{g.rows.length} · {g.reason}</summary>
          <ul className={styles.rows}>{g.rows.map(r => <DeskRow key={r.key} row={r} now={now} selected={selected === r.key} onSelect={onSelect} mood={moodOf(moods, r)} />)}</ul></details></li>
        : g.reason
        ? <li key={`why:${g.reason}`} data-testid="desk-reason-group"><p className={styles.dim}>{groupHead(g)}</p>
          <ul className={styles.rows}>{g.rows.map(r => <DeskRow key={r.key} row={r} now={now} selected={selected === r.key} onSelect={onSelect} mood={moodOf(moods, r)} />)}</ul></li>
        : <DeskRow key={g.rows[0].key} row={g.rows[0]} now={now} selected={selected === g.rows[0].key} onSelect={onSelect} mood={moodOf(moods, g.rows[0])} />));
    return holdingReviews.length ? [...grouped, <HoldingReviewsGroup key="holding-reviews" rows={holdingReviews} now={now}
      selected={selected} onSelect={onSelect} moods={moods} />] : grouped;
  };
  return <SideSection title={band.title} open={open} onToggle={toggle} count={phrase ? null : count} foldCount={phrase ? count : undefined}
    extra={extra.length ? <>{extra}</> : null}
    testid={`desk-band-${band.id}`} rowsId={`desk-band-${band.id}-rows`} data-band={band.id}>
    {band.rows.length ? <ul className={styles.rows}>
      {parts ? parts.map(p => <li key={`part:${p.id}`} data-testid={`desk-part-${p.id}`}>
        <p className={styles.dim}>{`${p.title} (${p.rows.length})`}</p>
        {p.rows.length ? <ul className={styles.rows}>{rowsOf(p.rows)}</ul> : p.id === 'take' && silence ? <SilenceCard silence={silence} /> : null}</li>) : rowsOf(page.rows)}
      {page.more ? <li><button type="button" className="ui-btn" data-testid={`desk-band-${band.id}-more`}
        onClick={() => setPages(n => n + 1)}>{`Show ${Math.min(BAND_PAGE, page.more)} more of ${page.more}`}</button></li> : null}
    </ul> : band.id === 'act' && silence ? <SilenceCard silence={silence} />
      : <p className={styles.dim}>{band.id === 'act' ? 'Nothing to act on now.' : 'None.'}</p>}
  </SideSection>;
}

export default function DeskRows({sections, now, selected, onSelect, head = null, since = null, silence = null}) {
  // T-3747: one batched mood read for every row's underlying (never a read per row)
  const symbols = sections.flatMap(b => b.rows.map(rowUnderlying)).filter(Boolean);
  return <WithMoods symbols={symbols}>{({map, failed}) => <SideNav label="Ideas list" testid="desk-list">
    {head}
    {sections.map(b => <Band key={b.id} band={b} now={now} selected={selected} onSelect={onSelect} since={since} silence={silence} moods={failed ? {...map, failed: true} : map} />)}
  </SideNav>}</WithMoods>;
}
