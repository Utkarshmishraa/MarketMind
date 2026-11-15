'use client';
// T-1594 (owner 24 Oct 2026: "keep the previous day contract till next morning so we can analyze all alerts post market
// hours; user can also provide input on which worked and which failed"). Research › Paper › Day review (/research?tab=paper&view=day-review): the session's cards in
// the list column, grouped by what happened, the ones you have not marked first; Worked / Did not work / Right to skip
// and the reason tags on each card; the details and a note in the drawer. Container only: hooks/useDayReview ->
// ./day-review (pure) -> PageLayout. Outcomes are PAPER / SIMULATED; a mark never changes a trading rule.
import {useCallback, useMemo, useState} from 'react';
import {PageLayout, Chip, useDrawer, useNow} from '@/components/ui';
import {useDayReview, useSaveFeedback} from '@/hooks/useDayReview';
import {cardDetail, cardRow, dayStory, familyMarks, groupCards, periodLine, periodState, reviewKpis} from './day-review';
import {istDateTime} from '@/lib/ist-format';
import own from './DayReview.module.css';
import board from './BacktestScreens.module.css';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';

const PAPER = provenanceLabel('PAPER', 'paper');   // T-2642 Part 8: the one vocabulary

const VERDICT_ORDER = ['worked', 'did_not_work', 'right_to_skip'];

function Facts({rows, testid}) {
  return <dl className={own.facts} data-testid={testid}>{rows.map(([k, v, title]) => <div key={k}><dt>{k}</dt><dd title={title || undefined}>{v}</dd></div>)}</dl>;
}

function NoteForm({card, row, body, save}) {
  const [note, setNote] = useState(row.note);
  const [msg, setMsg] = useState('');
  const [saving, setSaving] = useState(false);
  const submit = async (event) => {
    event.preventDefault();
    if (!row.verdict) { setMsg('Choose Worked, Did not work or Right to skip on the card first.'); return; }
    setSaving(true);
    try {
      await save({session: body.session, idea_id: card.idea_id, verdict: row.verdict, tags: row.tags, note: note.trim() || null});
      setMsg('Note saved.');
    } catch (err) { setMsg(`Not saved: ${err.message}`); }
    finally { setSaving(false); }
  };
  return <form className={own.noteForm} onSubmit={submit} aria-label="Note for this card">
    <label htmlFor={`note-${card.idea_id}`}>Your note (what you saw, what to change)</label>
    <textarea id={`note-${card.idea_id}`} maxLength={500} rows={3} value={note} onChange={e => setNote(e.target.value)} />
    <div className={own.noteRow}><button type="submit" className="ui-btn" disabled={saving}>{saving ? 'Saving…' : 'Save note'}</button><span role="status">{msg}</span></div>
  </form>;
}

function detailBody(card, row, body, save) {
  const d = cardDetail(card, body.bar_sources);
  return <div className={own.drawer} data-testid="day-review-detail">
    <p className={own.label}>{PAPER} · 1 lot · decision support only</p>
    <Facts rows={d.facts} testid="day-review-facts" />
    <h3 className={own.sub}>What happened</h3>
    <Facts rows={d.outcome} testid="day-review-outcome" />
    <h3 className={own.sub}>Checks at the time</h3>
    <Facts rows={d.gates} testid="day-review-gates" />
    <h3 className={own.sub}>Your own trade</h3>
    <p className={own.line}>{d.own}</p>
    <NoteForm key={`${card.idea_id}-${row.note}`} card={card} row={row} body={body} save={save} />
  </div>;
}

/** One card in the list: what it was and what happened, then the three marks and the reason tags inline. */
function ReviewCard({card, body, save, saving, error}) {
  const row = cardRow(card);
  const drawer = useDrawer();
  const [tags, setTags] = useState(null);       // tags picked before a verdict exists (saved with the verdict)
  const shownTags = row.verdict ? row.tags : (tags || []);
  const send = (verdict, nextTags) => save({session: body.session, idea_id: card.idea_id, verdict, tags: nextTags, note: row.note || null});
  const onVerdict = v => send(v, shownTags);
  const onTag = t => {
    const next = shownTags.includes(t) ? shownTags.filter(x => x !== t) : [...shownTags, t];
    if (row.verdict) send(row.verdict, next); else setTags(next);
  };
  const open = () => drawer.open({id: `review-${card.idea_id}`, title: `${row.title} · ${row.direction}`,
    state: <Chip tone={row.stateTone}>{row.state}</Chip>, body: detailBody(card, row, body, save)});
  return <article className={own.card} data-review-card={card.idea_id} data-reviewed={row.reviewed ? 'yes' : 'no'} data-state={card.state}
    aria-label={`${row.title}, ${row.outcome}`}>
    <button type="button" className={own.title} onClick={open} title="Details, checks at the time and your note">
      <span className={own.contract}>{row.title}</span><span className={own.dim}>{row.direction} · {row.when}</span>
    </button>
    <p className={own.line}><span>{row.family}</span> · <Chip tone={row.stateTone}>{row.state}</Chip></p>
    <p className={own.line}><span>{row.outcome}</span> · <span className="ui-tone" data-tone={row.netTone}>{row.result}</span></p>
    <div className={own.marks} role="group" aria-label={`Your verdict on ${row.title}`}>
      {VERDICT_ORDER.map(v => <button key={v} type="button" className={own.mark} data-verdict={v} aria-pressed={row.verdict === v} disabled={saving}
        onClick={() => onVerdict(v)}>{body.verdicts?.[v] || v}</button>)}
    </div>
    <div className={own.tags} role="group" aria-label={`Why, for ${row.title}`}>
      {Object.entries(body.tags || {}).map(([t, label]) => <button key={t} type="button" className={own.tag} data-tag={t} aria-pressed={shownTags.includes(t)}
        disabled={saving} title={t === 'other' ? 'Say what it was in the note (open the card)' : undefined} onClick={() => onTag(t)}>{label}</button>)}
    </div>
    {row.reviewed ? <p className={own.saved} data-testid="review-saved">Marked: {body.verdicts?.[row.verdict]}{row.tags.length ? ` · ${row.tags.map(t => body.tags?.[t] || t).join(', ')}` : ''}{row.note ? ' · note' : ''}</p> : null}
    {error ? <p className={own.err} role="alert">Not saved: {error}</p> : null}
  </article>;
}

function ReviewList({body, state, groups, save, pending, errors, help}) {
  const line = periodLine(body, state);
  const drawer = useDrawer();
  const link = s => `/research?tab=paper&view=day-review&session=${s}`;
  return <>
    <div className={own.head} data-testid="day-review-period" data-period={state}>
      <Chip tone={line.tone}>{line.chip}</Chip><span className={own.dim}>{line.text}</span>
      <span className={own.nav}>
        <button type="button" className="ui-btn" data-testid="day-review-help"
          onClick={() => drawer.open({id: 'day-review-help', title: 'How to read this', state: <Chip tone="dec">{PAPER}</Chip>, body: help})}>How to read this</button>
        <a href="/research?tab=paper" data-testid="day-review-scores">Paper scores</a>
        {body.previous_session ? <a href={link(body.previous_session)} data-testid="day-review-earlier">◂ Earlier session</a> : null}
        {body.later_session ? <a href={link(body.later_session)} data-testid="day-review-later">Later session ▸</a> : null}
      </span>
    </div>
    {groups.length ? groups.map(g => <section key={g.id} className={own.group} data-group={g.id} aria-label={g.title}>
      <h2 className={own.groupTitle}>{g.title} <span className={own.dim}>{g.cards.length}{g.open ? ` · ${g.open} to review` : ' · all marked'}</span></h2>
      {g.cards.map(c => <ReviewCard key={c.idea_id} card={c} body={body} save={save} saving={pending === c.idea_id} error={errors[c.idea_id]} />)}
    </section>) : <p className="ui-state" data-kind="empty" role="status">Nothing yet: no cards were shown on this session.</p>}
  </>;
}

/** Research › Day review. `session` = the URL's ?session= (empty: the last completed session). */
export default function DayReview({session = null}) {
  const query = useDayReview(session);
  const mutation = useSaveFeedback(session);
  const now = useNow();
  const [errors, setErrors] = useState({});
  const body = query.data;
  const state = body && now !== null ? periodState(body, now) : 'unknown';
  const groups = useMemo(() => groupCards(body), [body]);
  const save = useCallback(async (mark) => {
    setErrors(e => ({...e, [mark.idea_id]: ''}));
    try { return await mutation.mutateAsync(mark); }
    catch (err) { setErrors(e => ({...e, [mark.idea_id]: err.message})); throw err; }
  }, [mutation]);
  const quietSave = useCallback(mark => save(mark).catch(() => undefined), [save]);
  const kpis = reviewKpis(body, state, {loading: query.isLoading, error: query.isError ? query.error?.message : ''});
  const ok = body && body.status === 'OK';
  const marks = ok ? familyMarks(body) : [];
  const story = ok ? dayStory(body) : null;
  const cards = ok ? [
    // T-2447 / T-2491 (owner 30 Oct): the day at a glance: outcomes as one stacked bar, then the best and the worst card;
    // the paper net and the cards to review are the KPI strip's; the cards themselves stay in the list
    {id: 'story', title: 'The day at a glance', provenance: PAPER, urgency: 'info', count: story.total, body: <div data-testid="day-review-story" title={story.headline}>
      {story.segments.length ? <>
        <div className={board.stack} role="img" aria-label={story.headline}>
          {story.segments.map(s => <span key={s.id} className={board.seg1} data-group={s.id} style={{flexGrow: s.count}} title={`${s.label}: ${s.count}`} />)}
        </div>
        <ul className={board.legend}>{story.segments.map(s => <li key={s.id} data-group={s.id}><b>{s.count}</b> {s.label}</li>)}</ul>
      </> : <p className={own.line}>{story.headline}</p>}
      {story.best ? <div className={board.tiles}>
        {[['Best', story.best], ['Worst', story.worst]].filter(([, x]) => x).map(([k, x]) => <div key={k} className={board.tile} data-testid={`day-review-${k.toLowerCase()}`}>
          <span className={board.tileName}>{k} · {x.family}</span>
          <span className={`${board.fig} ${board.big}`} data-tone={x.tone}>{x.text}</span>
          <span className={board.dim}>{x.name}</span>
        </div>)}
      </div> : <p className={own.line}>No card priced on paper yet.</p>}
    </div>},
    {id: 'families', title: 'Your marks by idea type', provenance: PAPER, count: marks.length, body: marks.length ? <table className={board.table} data-testid="day-review-families">
      <thead><tr><th scope="col">Idea type</th><th scope="col">Cards</th><th scope="col">Worked</th><th scope="col">Did not</th><th scope="col">Right to skip</th></tr></thead>
      <tbody>{marks.map(m => <tr key={m.name}><th scope="row">{m.name}</th><td>{m.cards}</td><td>{m.worked}</td><td>{m.did_not_work}</td><td>{m.right_to_skip}</td></tr>)}</tbody>
    </table> : <p className={own.line}>No cards on this session.</p>},
  ] : [{id: 'review', title: 'Day review', state: 'na', reason: query.isError ? query.error?.message || 'the day review did not answer' : body?.reason || 'reading the session'}];
  const help = ok ? <div data-testid="day-review-how">
    <p className={own.line}>Every card Ideas showed on this session, kept from the close until the next session&apos;s 09:00 so you can look back at all of them.</p>
    <p className={own.line}>Outcomes are paper trades: 1 lot at the card&apos;s entry, stop and targets, after costs. Your marks never change a trading rule by themselves.</p>
    <p className={own.line}>{body.ledger_built_at ? `Paper figures from the nightly paper ledger, built ${istDateTime(body.ledger_built_at)}.` : body.outcome_basis}</p>
  </div> : null;
  const list = ok ? <ReviewList body={body} state={state} groups={groups} save={quietSave} pending={mutation.isPending ? mutation.variables?.idea_id : null} errors={errors} help={help} />
    : <p className="ui-state" role="status">{query.isError ? `Not available: ${query.error?.message}` : body?.reason ? `Not available: ${body.reason}` : 'Reading the session…'}</p>;
  return <main className={own.screen} data-page="backtest-day-review" data-testid="day-review">
    <h1 className="ui-sr">Research · Paper · Day review</h1>
    <PageLayout label="Research · Paper · Day review" kpis={kpis} list={list} cards={cards} />
  </main>;
}
