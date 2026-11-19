'use client';
// Owner 16 Nov 2026: Research › Paper shows what is measured on paper before it may alert: the experimental ideas'
// paper table (hedges for your holdings, option sells: core/ideas/experimental_ideas.py, served on the Ideas view's rows
// with their paper state) and the options lane's paper rows (a lane source in paper mode: the index watch). Both come
// from the ONE Ideas view read the Ideas page uses (same query key: no new read). Every row is labelled; nothing here is
// takeable, approves, sizes or orders anything.
import {Chip, DataTable, EmptyLine} from '@/components/ui';
import {useLiveQuery} from '@/lib/use-live-query';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {deskRead} from '@/components/desk/desk-view-model';
import {paperIdeaRows, LANE_PAPER_LINE} from './paper-ideas';

function ExperimentalTable({rows}) {
  const columns = [
    {key: 'label', header: 'Idea', render: r => r.label, sortValue: r => r.label},
    {key: 'kind', header: 'Kind', render: r => r.kind},
    {key: 'state', header: 'Paper', render: r => r.state},
    {key: 'pnl', header: 'Paper result', render: r => r.pnl, align: 'end', sortValue: r => r.pnlValue},
  ];
  return <DataTable label="Experimental ideas on paper" columns={columns} rows={rows} rowKey={r => r.key}
    empty={<EmptyLine reason="none on paper yet" />} />;
}

function LaneTable({rows}) {
  // T-4055 (live 19 Nov 2026: six lane paper rows, every Levels cell "—"): a column nothing fills is not drawn
  const withLevels = rows.some(r => r.numbers && r.numbers !== '—');
  const columns = [
    {key: 'label', header: 'Idea', render: r => r.label},
    // every row is labelled: the chip, with its whole sentence (the owner's words) as its tooltip and the card's help
    {key: 'status', header: 'State', render: r => <span data-testid="lane-paper-label"><Chip tone="dec" title={r.status}>Paper</Chip></span>},
    ...(withLevels ? [{key: 'numbers', header: 'Levels', render: r => r.numbers}] : []),
  ];
  return <>
    <DataTable label="Options lane on paper" columns={columns} rows={rows} rowKey={r => r.key}
      empty={<EmptyLine reason="none on paper today" />} />
  </>;
}

/** The two cards (pure over a served Ideas view body; tests render it with fixed data). */
export function paperIdeaCards(body, {failed = ''} = {}) {
  const v = paperIdeaRows(body);
  const state = failed && !body ? {state: 'na', reason: `the Ideas view could not be read: ${failed}`} : {};
  return [
    {id: 'paper-experimental', title: 'Experimental ideas on paper', urgency: 'info', count: v.experimental.length, ...state,
      body: <div data-testid="paper-experimental"><ExperimentalTable rows={v.experimental} /></div>},
    {id: 'paper-lane', title: 'Options lane on paper', urgency: 'info', count: v.lane.length, help: `${LANE_PAPER_LINE}.`, ...state,
      body: <div data-testid="paper-lane"><LaneTable rows={v.lane} /></div>},
  ];
}

export function usePaperIdeaCards() {
  const r = deskRead({kind: 'live'});
  const read = useLiveQuery({key: r.key, url: `${ideasBaseUrl()}${r.path}`, intervalMs: r.pollMs, enabled: true});
  return paperIdeaCards(read.data || null, {failed: read.error ? String(read.error.message || read.error) : ''});
}
