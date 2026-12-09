'use client';
// T-4333 stage 1 (owner 21 Nov 2026: "show what is working on our strategies pages first, then the other scenarios"): Research › Results'
// first cards. "What works so far" ranks every stored strategy result best first with a plain grade chip and the measured figures
// (net after costs, the confirming record, the multiple-testing correction; R, R-squared, Kelly and the Monte Carlo under "More"), and
// answers "which strategies we used gave good results" from our own idea types' records. "Other scenarios tested" holds the rest.
// One prepared read: GET /api/ideas/backtest/view/works. RESEARCH / PAPER / SIMULATED, not certified: no row is an idea, an alert or an order.
import {useMemo, useState} from 'react';
import Loading from '@/components/ui/Loading';
import {Chip, DataTable} from '@/components/ui';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';
import {FACE, filterWorks, worksModel} from './works-model';
import own from './BacktestScreens.module.css';

export const WORKS_HELP = 'Every strategy result the nightly backtest and the research rule library have stored, best first. Net a trade is after costs on the '
  + 'development years. A result counts as confirmed only on a later record of 30 or more results. The multiple-testing correction asks whether it still '
  + 'stands after every try the repo ever counted. R is the result in units of the risk to the stop at entry; a library rule keeps no stop, so its figures '
  + 'are in units of its average loss. R-squared says how straight the climb is, not whether it made money. Kelly, the Monte Carlo and the doubling-after-a-loss '
  + 'line are simulations on the recorded trades: doubling is shown only to measure its ruin and is never a way to size. Research only.';
export const OTHER_HELP = 'Results that are positive but within chance, and results that lost money after costs, so a dead idea is not tested again by accident. Research only.';

const COLUMNS = [
  {key: 'rank', header: '#', align: 'end', render: r => r.rank},
  {key: 'name', header: 'Strategy', render: r => <span data-testid="works-name"><b>{r.name}</b>{r.line ? <> <small className={own.dim}>{r.line}</small></> : null}</span>},
  {key: 'net', header: 'Net after costs', align: 'end', render: r => <span data-tone={r.netTone} data-testid="works-net">{r.net}</span>},
  {key: 'confirm', header: 'Confirming record', render: r => r.confirm},
  {key: 'grade', header: 'What the test found', render: r => <Chip tone={r.tone}>{r.grade}</Chip>},
  {key: 'where', header: 'Where and how', render: r => r.where},
  {key: 'trades', header: 'Trades', align: 'end', render: r => r.trades},
  {key: 'win', header: 'Won', align: 'end', render: r => r.win},
  {key: 't', header: 'Strength (t)', align: 'end', render: r => r.t},
  {key: 'later', header: 'Later years of development', render: r => r.later},
  {key: 'correction', header: 'Multiple-testing correction', render: r => r.correction},
  {key: 'trials', header: 'Tries counted', render: r => r.trials || '—'},
  {key: 'avgR', header: 'Average result', render: r => r.risk.avgR},
  {key: 'r2', header: 'R-squared', render: r => r.risk.r2},
  {key: 'kelly', header: 'Kelly (information only)', render: r => r.risk.kelly},
  {key: 'loss', header: 'Monte Carlo: loss', render: r => r.risk.loss},
  {key: 'drawdown', header: 'Monte Carlo: fall', render: r => r.risk.drawdown},
  {key: 'ruin', header: 'Monte Carlo: ruin', render: r => r.risk.ruin},
  {key: 'doubling', header: 'Doubling after a loss', render: r => r.risk.doubling},
  {key: 'library', header: 'Library grade', render: r => r.libraryGrade},
  {key: 'why', header: 'Checks it missed', render: r => r.gradeWhy || '—'},
];

function Table({rows, label}) {
  return <DataTable columns={COLUMNS} face={FACE} rows={rows} rowKey={r => r.key} label={label} pageSize={10} />;
}

function Used({used}) {
  if (!used.length) return null;
  return <div data-testid="works-used">
    <h3>Which of our strategies gave good results</h3>
    <ul>{used.map(u => <li key={u.key} data-testid="works-used-row"><b>{u.name}</b>: <span data-tone={u.tone}>{u.verdict}</span>. {u.detail}. <Chip tone="mute">{u.grade}</Chip></li>)}</ul>
  </div>;
}

function EdgeSearch({edge}) {
  if (!edge) return <p className={own.dim} data-testid="edge-none">The edge search on recorded prices has not finished yet.</p>;
  return <div data-testid="edge-search">
    <h3>The edge search, in order</h3>
    <p className={own.dim}>{edge.headline}{edge.asOf ? ` As of ${edge.asOf}.` : ''}</p>
    {edge.groups.map(g => <section key={g.code} data-testid={`edge-group-${g.code.toLowerCase()}`}>
      <h4>{g.title} <Chip tone={g.code === 'NO_EDGE' ? 'mute' : 'watch'}>{g.count}</Chip></h4>
      {g.items.length ? <ul>{g.items.map(i => <li key={i.key} data-testid="edge-item"><b>{i.name}</b>: {i.conclusion}{i.why ? ` (${i.why})` : ''}{i.real ? `. On real prices: ${i.real}` : ''}</li>)}</ul>
        : <p className={own.dim}>None.</p>}
    </section>)}
    {edge.lists.map(l => <section key={l.code} data-testid={`edge-list-${l.code}`}><h4>{l.title}</h4><ul>{l.rows.map(r => <li key={r}>{r}</li>)}</ul></section>)}
  </div>;
}

function WhatWorks({model}) {
  return <div data-testid="what-works">
    <EdgeSearch edge={model.edge} />
    <Used used={model.used} />
    {model.groups.length ? model.groups.map(g => <section key={g.code} data-testid={`works-group-${g.code.toLowerCase()}`}>
      <h3>{g.words}</h3>
      <Table rows={g.rows} label={g.words} />
    </section>) : <p data-testid="works-none">Nothing is positive on development yet.</p>}
    <p className={own.dim}>{model.basis}</p>
    <p className={own.dim}>{model.note}</p>
  </div>;
}

function Other({model}) {
  const [query, setQuery] = useState('');
  const kept = useMemo(() => filterWorks(model.other, query), [model.other, query]);
  return <div data-testid="works-other">
    <input className={own.search} type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search the other scenarios"
      aria-label="Search the other scenarios" data-testid="works-search" />
    <p className={own.dim} data-testid="works-other-count">{kept.length === model.other.length ? `${kept.length} results` : `${kept.length} of ${model.other.length} results`}</p>
    <Table rows={kept} label="Other scenarios tested" />
  </div>;
}

const NA = (base, reason) => ({...base, state: 'na', reason: `Could not be read: ${reason}`});

/** "What works so far" from the works read `q` (a React Query result). */
export function worksCard(q) {
  const base = {id: 'what-works', title: 'What works so far', w: 2, help: WORKS_HELP};
  if (q?.isError) return NA(base, q.error?.message || 'no answer');
  const model = worksModel(q?.data);
  if (q?.isPending || model.state === 'loading') return {...base, body: <Loading label="Loading…" lines={1} />};
  if (model.state === 'building') return {...base, urgency: 'info', body: <p data-testid="works-building">Being built from last night's results. It appears here in a minute.</p>};
  if (model.state === 'na') return NA(base, model.reason);
  const passes = model.counts.passes_correction_and_confirmed || 0;
  return {...base, urgency: 'watch', count: model.counts.results, provenance: provenanceLabel(model.label, 'backtest'),
    chip: <Chip tone={passes ? 'ok' : 'watch'}>{passes ? `${passes} pass every check` : 'None passes every check'}</Chip>,
    body: <ul data-testid="works-lines">{model.lines.map(l => <li key={l}>{l}</li>)}</ul>, full: <WhatWorks model={model} />,
    footer: 'Nightly · research, paper and simulated · not certified · never an alert'};
}

/** "Other scenarios tested": the results that are within chance or lost money after costs. */
export function otherScenariosCard(q) {
  const base = {id: 'other-scenarios', title: 'Other scenarios tested', w: 2, help: OTHER_HELP};
  const model = worksModel(q?.data);
  if (q?.isError || q?.isPending || model.state !== 'ok') return null;
  return {...base, urgency: 'info', count: model.other.length, provenance: provenanceLabel(model.label, 'backtest'), chip: <Chip tone="mute">Research</Chip>,
    body: <Other model={model} />, footer: 'Nightly · not certified · never an alert'};
}
