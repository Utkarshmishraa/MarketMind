'use client';
// T-4119 (owner 19 Nov 2026): News › Drishti, every Drishti measure in one place so the owner can judge over the coming
// days whether the provider is useful. Short cards for the headline figures (label shares and the sample, by label with
// random days beside it, the straight-line fit, freshness), full tables for the long lists (per company, the newest 100
// items). Stored data and recorded prices only: 0 credits a view. Read on open and on tab focus (hooks/useDrishtiIntel).
// Plain words from ./drishti-view. Information only: the provider's label is context, never a signal.
import {useState} from 'react';
import {ChoiceChips, DataTable, KeyValueRows, PageLayout} from '@/components/ui';
import type {Column, GridCard} from '@/components/ui';
import {DRISHTI_WINDOWS, useDrishtiIntel} from '@/hooks/useDrishtiIntel';
import {safeHttpUrl} from '@/lib/safe-url';
import {fitRows, freshnessRows, HORIZON_WORD, itemRows, labelRows, LABEL_LINE, nameRows, noteLines, sampleLine, shareRows,
  viewState, type DrishtiBody, type ItemRow, type NameRow} from './drishti-view';

const NAME_COLUMNS: Column<NameRow>[] = [
  {key: 'symbol', header: 'Company', render: (r) => r.symbol, sortValue: (r) => r.symbol},
  {key: 'items', header: 'Items', render: (r) => r.items, sortValue: (r) => r.items, align: 'end'},
  {key: 'positive', header: 'Positive', render: (r) => r.positive},
  {key: 'negative', header: 'Negative', render: (r) => r.negative},
  {key: 'neutral', header: 'Neutral', render: (r) => r.neutral},
  {key: 'next1', header: 'Next session vs market', render: (r) => r.next1, sortValue: (r) => r.sort1, align: 'end'},
  {key: 'next3', header: 'Next 3 sessions vs market', render: (r) => r.next3, align: 'end'},
  {key: 'lastAt', header: 'Last item', render: (r) => r.lastAt},
];

const ITEM_COLUMNS: Column<ItemRow>[] = [
  {key: 'published', header: 'Published', render: (r) => r.published},
  {key: 'title', header: 'Headline', render: (r) => {
    const href = safeHttpUrl(r.url);
    return href ? <a href={href} target="_blank" rel="noreferrer">{r.title}</a> : r.title;
  }},
  {key: 'sentiment', header: 'Provider label', render: (r) => r.sentiment, sortValue: (r) => r.sentiment},
  {key: 'companies', header: 'Companies named', render: (r) => r.companies},
  {key: 'session', header: 'Counts on session', render: (r) => r.session},
  {key: 'next1', header: 'Next session vs market', render: (r) => r.next1},
  {key: 'next3', header: 'Next 3 sessions vs market', render: (r) => r.next3},
];

/** The page's cards from ai's view (exported for the page test). */
export function drishtiCards(body: DrishtiBody): GridCard[] {
  const sample = sampleLine(body);
  const notes = noteLines(body);
  const names = nameRows(body), items = itemRows(body);
  return [
    {id: 'drishti-share', title: 'Provider labels', urgency: 'info' as const, calm: true,
      chip: <span className="ui-chip" data-tone={sample.small ? 'watch' : 'info'} data-testid="drishti-sample">{sample.text}</span>,
      body: <KeyValueRows label="Provider labels" rows={shareRows(body)} />,
      footer: <p className="ui-state">{LABEL_LINE}.{notes.length ? ` ${notes.join(' · ')}.` : ''}</p>},
    ...(Object.keys(HORIZON_WORD) as Array<keyof typeof HORIZON_WORD>).map((h) => ({
      id: `drishti-${h}`, title: `${HORIZON_WORD[h]} vs market, by label`, urgency: 'info' as const, calm: true,
      body: <KeyValueRows label={`${HORIZON_WORD[h]} by label`} rows={labelRows(body, h)} />,
      footer: <><p className="ui-state">Company return minus the equal-weight return of all traded companies.</p>
        <p className="ui-state">Random days: the same companies on other sessions, for comparison.</p></>})),
    {id: 'drishti-fit', title: 'Label score vs return', urgency: 'info' as const, calm: true,
      body: <KeyValueRows label="Label score vs return" rows={fitRows(body)} />,
      footer: <p className="ui-state">Straight-line fit of the return on the label (+1 positive, 0 neutral, −1 negative).</p>},
    {id: 'drishti-freshness', title: 'Freshness', urgency: 'info' as const, calm: true,
      body: <KeyValueRows label="Freshness" rows={freshnessRows(body)} />},
    {id: 'drishti-names', title: 'Per company', urgency: 'info' as const, calm: true, w: 2, count: names.length,
      body: <DataTable columns={NAME_COLUMNS} rows={names} rowKey={(r) => r.symbol} label="Drishti items per company"
        initialSort={{key: 'items', dir: 'desc'}} empty={<p className="ui-state">No company named yet.</p>} />},
    {id: 'drishti-items', title: 'Newest items', urgency: 'info' as const, calm: true, w: 2, count: items.length,
      body: <DataTable columns={ITEM_COLUMNS} rows={items} rowKey={(r) => r.key} label="Newest Drishti items"
        empty={<p className="ui-state">No Drishti item stored yet.</p>} />},
  ];
}

export default function DrishtiView() {
  const [days, setDays] = useState<number>(30);
  const read = useDrishtiIntel(days);
  const body = (read.data || null) as DrishtiBody | null;
  const state = viewState(body);
  const pageState = read.isLoading ? 'loading' : read.error && !body ? 'error' : body && state.id !== 'ok' ? 'empty' : null;
  const reason = read.error && !body ? 'The Drishti view could not be read now.' : state.text;
  return (
    <PageLayout label="News · Drishti" state={pageState} stateReason={reason}
      top={<ChoiceChips label="Window" testId="drishti-window" value={String(days)} onChoose={(id) => setDays(Number(id))}
        choices={DRISHTI_WINDOWS.map((d) => ({id: String(d), label: `${d} days`}))} />}
      cards={body && state.id === 'ok' ? drishtiCards(body) : []} />
  );
}
