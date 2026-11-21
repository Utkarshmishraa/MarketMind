'use client';
// T-4119 (owner 19 Nov 2026): News › Drishti, every Drishti measure in one place so the owner can judge over the coming
// days whether the provider is useful. Stored data and recorded prices only: 0 credits a view. Read on open and on tab
// focus (hooks/useDrishtiIntel). Plain words from ./drishti-view. Information only: the provider's label is context,
// never a signal.
// Owner 19 Nov 2026 ("looks like a black and white theme without proper layouting and displaying details"): the page is
// built like the other News tabs, from the shared parts only: key-figure tiles in the strip (label shares with their
// green / red / calm edge, the company reads scored, the newest story), cards in the shared card grid (the record of
// each label with the price direction in colour, the straight-line fit as two tiles, the companies, the newest stories as
// readable rows, freshness) and the page's one state line with its plain reason when there is nothing to show.
import {useState} from 'react';
import {Chip, ChoiceChips, DataTable, EmptyLine, FactTiles, KeyValueRows, PageLayout} from '@/components/ui';
import type {Column, GridCard} from '@/components/ui';
import {ContractLink} from '@/components/chart/quick-view-context';
import {DRISHTI_WINDOWS, useDrishtiIntel} from '@/hooks/useDrishtiIntel';
import {safeHttpUrl} from '@/lib/safe-url';
import {categoryRows, fitTiles, freshnessRows, itemRows, kpiList, LABEL_LINE, nameRows, noteLines, recordRows, sampleLine, viewState,
  type CategoryRow, type DrishtiBody, type ItemRow, type NameRow, type RecordRow, type MoveCell} from './drishti-view';
import own from './News.module.css';

/** A price move in its direction colour (the arrow and the sign say it too). */
const Move = ({cell}: {cell: MoveCell}) => <span className={`ui-tone ${own.figure}`} data-tone={cell.tone}>{cell.text}</span>;

const RECORD_COLUMNS: Column<RecordRow>[] = [
  {key: 'word', header: 'Label', render: (r) => <Chip tone={r.tone} data-testid="drishti-label">{r.word}</Chip>},
  {key: 'next1', header: 'Next session vs market', label: 'Next session vs market', render: (r) => <Move cell={r.next1} />, align: 'end'},
  {key: 'next3', header: 'Next 3 sessions vs market', label: 'Next 3 sessions vs market', render: (r) => <Move cell={r.next3} />, align: 'end'},
  {key: 'reads', header: 'Reads', render: (r) => r.reads, align: 'end'},
  {key: 'hit', header: 'Right direction', label: 'Right direction', render: (r) => r.hit, align: 'end'},
  {key: 'random', header: 'Same names, random days', label: 'Same names, random days', render: (r) => <Move cell={r.random} />, align: 'end'},
  {key: 'edge', header: 'Label adds', label: 'Label adds', render: (r) => r.edge, align: 'end'},
  {key: 'interval', header: 'Next session, 95% range', label: 'Next session, 95% range', render: (r) => r.interval, align: 'end'},
  {key: 'verdict', header: 'What the record says', label: 'What the record says', render: (r) => <Chip tone={r.verdictTone} data-testid="drishti-verdict">{r.verdict}</Chip>},
];
const RECORD_FACE = ['word', 'next1', 'next3', 'verdict'];

const CATEGORY_COLUMNS: Column<CategoryRow>[] = [
  {key: 'category', header: 'Kind of story', sortValue: (r) => r.category, render: (r) => <span className={own.cell}>
    <span className={own.cellHead}>{r.category}</span><span className={own.cellSub}>{r.labels}</span></span>},
  {key: 'stories', header: 'Stories', render: (r) => r.stories, sortValue: (r) => r.stories, align: 'end'},
  {key: 'next1', header: 'Next session, label right?', label: 'Next session, label right?', align: 'end', sortValue: (r) => r.sort1,
    render: (r) => <Move cell={r.next1} />},
  {key: 'reads', header: 'Reads', render: (r) => r.reads, align: 'end'},
  {key: 'hit', header: 'Right direction', label: 'Right direction', render: (r) => r.hit, align: 'end'},
  {key: 'interval', header: '95% range', render: (r) => r.interval, align: 'end'},
  {key: 'next3', header: 'Next 3 sessions, label right?', label: 'Next 3 sessions, label right?', render: (r) => <Move cell={r.next3} />, align: 'end'},
  {key: 'verdict', header: 'What the record says', label: 'What the record says', render: (r) => <Chip tone={r.verdictTone}>{r.verdict}</Chip>},
];
const CATEGORY_FACE = ['category', 'next1', 'verdict'];

const NAME_COLUMNS: Column<NameRow>[] = [
  {key: 'symbol', header: 'Company', sortValue: (r) => r.symbol, render: (r) => <span className={own.cell}>
    <ContractLink contract={{symbol: r.symbol, exchange: 'NSE', kind: 'EQUITY'}}>{r.symbol}</ContractLink>
    <span><Chip tone={r.mood.tone}>{r.mood.word}</Chip></span></span>},
  {key: 'items', header: 'Stories', render: (r) => r.items, sortValue: (r) => r.items, align: 'end'},
  {key: 'next1', header: 'Next session vs market', label: 'Next session vs market', align: 'end', sortValue: (r) => r.sort1,
    render: (r) => <span className={`ui-tone ${own.figure}`} data-tone={r.tone1}>{r.next1}</span>},
  {key: 'positive', header: 'Positive', render: (r) => r.positive},
  {key: 'negative', header: 'Negative', render: (r) => r.negative},
  {key: 'neutral', header: 'Neutral', render: (r) => r.neutral},
  {key: 'next3', header: 'Next 3 sessions vs market', label: 'Next 3 sessions vs market', render: (r) => r.next3, align: 'end'},
  {key: 'lastAt', header: 'Last story', render: (r) => r.lastAt},
];
const NAME_FACE = ['symbol', 'items', 'next1'];

const ITEM_COLUMNS: Column<ItemRow>[] = [
  {key: 'time', header: 'Published (IST)', label: 'Published', render: (r) => <span title={r.published}>{r.time}</span>, sortValue: (r) => r.at},
  {key: 'title', header: 'Story', render: (r) => {
    const href = safeHttpUrl(r.url);
    return <span className={own.cell}>
      <span className={own.cellHead}>{href ? <a href={href} target="_blank" rel="noreferrer">{r.title}</a> : r.title}</span>
      <span className={own.cellSub}>{r.publisher || 'Source not stored'}</span>
    </span>;
  }},
  {key: 'sentiment', header: 'Label', render: (r) => <Chip tone={r.sentimentTone}>{r.sentiment}</Chip>, sortValue: (r) => r.sentiment},
  {key: 'effects', header: 'Next session vs market', label: 'Next session vs market', render: (r) => (r.effects.length
    ? <span className={own.effects}>{r.effects.map((e) => <span key={e.symbol}><b>{e.symbol}</b> <span className="ui-tone" data-tone={e.tone1}>{e.next1}</span></span>)}</span>
    : <span className={own.cellSub}>no traded company named</span>)},
  {key: 'companies', header: 'Companies named', render: (r) => r.companies},
  {key: 'session', header: 'Counts on session', render: (r) => r.session},
  {key: 'next3', header: 'Next 3 sessions vs market', label: 'Next 3 sessions vs market', render: (r) => r.next3},
];
const ITEM_FACE = ['time', 'title', 'sentiment', 'effects'];

/** The page's cards from ai's view (exported for the page test). */
export function drishtiCards(body: DrishtiBody): GridCard[] {
  const sample = sampleLine(body);
  const notes = noteLines(body);
  const categories = categoryRows(body), names = nameRows(body), items = itemRows(body), record = recordRows(body), fit = fitTiles(body), fresh = freshnessRows(body);
  return [
    {id: 'drishti-record', title: 'How the labels did', urgency: sample.small ? 'watch' as const : 'info' as const, calm: !sample.small, w: 2,
      chip: <Chip tone={sample.small ? 'act' : 'info'} data-testid="drishti-sample">{sample.text}</Chip>,
      body: <DataTable columns={RECORD_COLUMNS} rows={record} rowKey={(r) => r.sentiment} label="Each label's record against the market" face={RECORD_FACE}
        empty={<EmptyLine reason="no label has a scored story in this window yet" />} />,
      footer: <><p className="ui-state">{LABEL_LINE}.{notes.length ? ` ${notes.join(' · ')}.` : ''}</p>
        <p className="ui-state">Against the market: the company's move minus the equal-weight move of all companies.</p>
        <p className="ui-state">Random days: the same companies on other sessions, for comparison.</p></>},
    {id: 'drishti-categories', title: 'Which kinds of story carry information', urgency: 'info' as const, calm: true, count: categories.length,
      body: <DataTable columns={CATEGORY_COLUMNS} rows={categories} rowKey={(r) => r.category} label="Each provider category's record against the market"
        face={CATEGORY_FACE} initialSort={{key: 'stories', dir: 'desc'}} empty={<EmptyLine reason="no story carries a provider category yet" />} />,
      footer: <><p className="ui-state">Label right: a positive label then a rise, or a negative one then a fall.</p>
        <p className="ui-state">Neutral stories have no direction: they are only counted.</p>
        <p className="ui-state">Not recorded: stored before the category was kept.</p>
        <p className="ui-state">They gain one when the saved answers are loaded again.</p></>},
    {id: 'drishti-fit', title: 'Does the label predict the move?', urgency: 'info' as const, calm: true,
      body: fit.length ? <FactTiles tiles={fit} label="Label score against return" /> : <EmptyLine reason="not enough scored stories for a fit yet" />,
      footer: <><p className="ui-state">A straight-line fit of the return on the label (+1 positive, 0 neutral, −1 negative).</p>
        <p className="ui-state">Clear link: the label carries something.</p>
        <p className="ui-state">Weak: the label explains little. The share is how much of the moves it explains.</p></>},
    {id: 'drishti-names', title: 'Companies', urgency: 'info' as const, calm: true, count: names.length,
      body: <DataTable columns={NAME_COLUMNS} rows={names} rowKey={(r) => r.symbol} label="Drishti stories per company" face={NAME_FACE}
        initialSort={{key: 'items', dir: 'desc'}} pageSize={10} empty={<EmptyLine reason="no company is named in a stored story yet" />} />},
    {id: 'drishti-items', title: 'Newest stories', urgency: 'info' as const, calm: true, w: 2, count: items.length,
      body: <DataTable columns={ITEM_COLUMNS} rows={items} rowKey={(r) => r.key} label="Newest Drishti stories" face={ITEM_FACE}
        pageSize={8} empty={<EmptyLine reason="no Drishti story is stored yet" />} />},
    {id: 'drishti-freshness', title: 'Freshness', urgency: 'info' as const, calm: true,
      body: fresh.length ? <KeyValueRows label="Freshness" rows={fresh} /> : <EmptyLine reason="no read of the provider is recorded" />},
  ];
}

export default function DrishtiView() {
  const [days, setDays] = useState<number>(30);
  const read = useDrishtiIntel(days);
  const body = (read.data || null) as DrishtiBody | null;
  const state = viewState(body);
  const ok = Boolean(body) && state.id === 'ok';
  const pageState = read.isLoading ? 'loading' : read.error && !body ? 'error' : body && state.id !== 'ok' ? 'empty' : null;
  const reason = read.error && !body ? 'The Drishti view could not be read now.' : state.text;
  return (
    <PageLayout label="News · Drishti" state={pageState} stateReason={reason}
      kpis={body && ok ? kpiList(body) : undefined}
      top={<ChoiceChips label="Window" testId="drishti-window" value={String(days)} onChoose={(id) => setDays(Number(id))}
        choices={DRISHTI_WINDOWS.map((d) => ({id: String(d), label: `${d} days`}))} />}
      cards={body && ok ? drishtiCards(body) : []} />
  );
}
