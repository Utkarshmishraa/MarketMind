'use client';
// T-3747 (owner 16 Nov 2026 "build sentiment"): News › Insights. The market mood of every index with its parts and its
// measured record, the day's news flow by class, the mood of your watch and position names, and the facts extracted
// from their stored news and filings ('unknown' where a document did not say). Information only: nothing here changes
// an idea or an alert. The shared page frame and components only (docs/ARCHITECTURE.md section 8). T-4050: the market
// backdrop once, then one card per company with news of its own, your positions and holdings first (./insights-model).
import {DetailPanel, KeyValueRows, PageLayout} from '@/components/ui';
import GlanceRows from '@/components/ui/GlanceRows';
import {useMoodInsights} from '@/hooks/useMood';
import {MoodBadge} from './MoodLine';
import {insightsCards} from './insights-model';
import {useNewsMine} from '@/components/ai/news/useNewsMine';
import {useEventClasses} from '@/hooks/useEventClasses';
import {eventClassNote, eventClassState, kindRows} from '@/components/ai/news/event-classes-view';
import {safeHttpUrl} from '@/lib/safe-url';

function linkRows(rows) {
  return rows.map(r => {
    const href = safeHttpUrl(r.url);
    return {label: r.label, value: href ? <a href={href} target="_blank" rel="noreferrer">{r.value}</a> : r.value};
  });
}

/** The cards of the page from the server's model (pure model in insights-model.js; React nodes here). */
export function insightCardNodes(model, mine = {}) {
  return insightsCards(model, mine).map(c => ({
    id: c.id, title: c.title, urgency: 'info', calm: true, closed: c.closed, provenance: c.provenance,
    chip: c.mood ? <MoodBadge mood={c.mood} /> : null,
    state: c.na ? 'na' : undefined, reason: c.na || undefined,
    body: c.glance ? <GlanceRows scope="mood" label={c.title} rows={c.glance} />
      : <><KeyValueRows label={c.title} rows={c.rows} />{c.facts?.length ? <KeyValueRows label={`${c.title}: extracted filings`} rows={linkRows(c.facts)} /> : null}</>,
    footer: c.foot ? <p className="ui-state">{c.foot}</p> : undefined,
    detail: c.detailRows?.length ? <DetailPanel label={`${c.title}: figures`} rows={c.detailRows} why={c.why} /> : undefined,
  }));
}

/** T-3749: the card of what each kind of official filing did to its company's price afterwards, measured on stored filings
 *  and recorded closes (one row per kind, its sample in the row; a kind under the sample rule says it is too few). */
export function filingKindsCard(read) {
  const state = read.isLoading ? {id: 'loading', text: ''} : eventClassState(read.data);
  const rows = state.id === 'ok' ? kindRows(read.data) : [];
  return {
    id: 'filing-kinds', title: 'What past filings did', urgency: 'info', calm: true,
    state: state.id === 'ok' ? undefined : 'na', reason: state.id === 'ok' ? undefined : state.text || 'Reading the filings…',
    body: <KeyValueRows label="What past filings did" rows={rows.map(r => ({label: r.words,
      value: `${r.filings} filings, ${r.scored} scored · next session ${r.next1} · 3 sessions ${r.next3} · random days ${r.random} · ${r.verdict}`}))} />,
    footer: <p className="ui-state">{eventClassNote(read.data)}</p>,
  };
}

export default function InsightsView() {
  const read = useMoodInsights();
  const kinds = useEventClasses();   // the watch and position names are read on the server (never in this page's address)
  const {mine, positionsRead, holdingsRead, ideasRead} = useNewsMine();   // your names, for the order (reads other pages make)
  // T-4050: the cards are drawn once your names are read too, so no card moves when they land
  const mineReading = [positionsRead, holdingsRead, ideasRead].some(r => r.isPending);
  const state = read.isLoading || (read.data && mineReading) ? 'loading' : read.error && !read.data ? 'error' : null;
  return (
    <PageLayout label="News · Insights" state={state} stateReason={state === 'error' ? 'The mood could not be read now.' : ''}
      cards={read.data && !mineReading ? [...insightCardNodes(read.data, mine), filingKindsCard(kinds)] : []} />
  );
}
