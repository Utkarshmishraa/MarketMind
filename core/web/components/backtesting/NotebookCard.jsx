'use client';
// T-3774 (roadmap Phase 4, design V-20): the research notebook on Research › Results: one register of every rule the library
// tested or waits to test, searched by a word, each with its window, costs, result, grade, verdict and what comes next, so a
// dead idea is not tested again by accident. One prepared read: GET /api/ideas/backtest/view/notebook. RESEARCH, not
// certified: no row is an idea, an alert or an order. Words and figures are the server's (./notebook-model).
import {useMemo, useState} from 'react';
import Loading from '@/components/ui/Loading';
import {Chip, DataTable} from '@/components/ui';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {filterNotebook, notebookModel} from './notebook-model';
import own from './BacktestScreens.module.css';

export const NOTEBOOK_HELP = 'Every rule the research library has tested or is waiting to test, with where its data came from, the costs it was graded after, how many '
  + 'trades that gave, its grade and what the library says next. A rule graded "No edge yet" stays here so it is not tested again by accident. Research only.';

export const COLUMNS = [
  {key: 'rule', header: 'Rule', render: r => <span data-testid="notebook-rule" className={own.clampTitle} title={[r.verdict, r.full !== r.title ? r.full : ''].filter(Boolean).join(' · ')}><b>{r.title}</b> <small className={own.dim}>{r.source}</small></span>},   // T-3800: two lines on the face, the whole title under "More" (a phone has no hover)
  {key: 'full', header: 'Rule in full', render: r => r.full},
  {key: 'window', header: 'Data window', render: r => r.windowText},
  {key: 'scope', header: 'Trades on', render: r => r.scope || '—'},
  {key: 'costs', header: 'Costs', render: r => r.costs},
  {key: 'n', header: 'Trades', align: 'end', render: r => r.trades},
  {key: 'net', header: 'Net a trade', align: 'end', render: r => <span data-tone={r.net === null ? 'none' : r.net > 0 ? 'gain' : r.net < 0 ? 'loss' : 'none'}>{r.netText}</span>},
  {key: 'grade', header: 'Grade', render: r => <Chip tone={r.tone}>{r.grade}</Chip>},
  {key: 'next', header: 'What comes next', render: r => r.next || r.verdict},
  {key: 'decay', header: 'Decay watch', render: r => r.decay || '—'},
];
export const FACE = ['rule', 'n', 'net', 'grade'];

function Notebook({model}) {
  const [query, setQuery] = useState('');
  const kept = useMemo(() => filterNotebook(model.rows, query), [model.rows, query]);
  return <div data-testid="research-notebook">
    <p>{model.headline}. {model.holdout}</p>
    <input className={own.search} type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search the notebook"
      aria-label="Search the research notebook" data-testid="notebook-search" />
    <p className={own.dim} data-testid="notebook-count">{kept.length === model.rows.length ? `${kept.length} rules` : `${kept.length} of ${model.rows.length} rules`}</p>
    <DataTable columns={COLUMNS} face={FACE} rows={kept} rowKey={r => r.key} label="Research notebook" pageSize={15} />
    {model.gaps.map(g => <p key={g} className={own.dim} data-testid="notebook-gap">{g}</p>)}
  </div>;
}

/** The notebook card from the notebook read `q` (a React Query result). */
export function notebookCard(q) {
  const base = {id: 'research-notebook', title: 'Research notebook', w: 2, help: NOTEBOOK_HELP};
  if (q?.isError) return {...base, state: 'na', reason: `Could not be read: ${q.error?.message || 'no answer'}`};
  const model = notebookModel(q?.data);
  if (q?.isPending || model.state === 'loading') return {...base, body: <Loading label="Loading…" lines={1} />};
  if (model.state === 'na') return {...base, state: 'na', reason: `Could not be read: ${model.reason}`};
  return {...base, urgency: 'info', count: model.rows.length, provenance: provenanceLabel(model.label, 'backtest'),
    chip: <Chip tone="info">Research</Chip>, body: <Notebook model={model} />, footer: 'Nightly · not certified · never an alert'};
}
