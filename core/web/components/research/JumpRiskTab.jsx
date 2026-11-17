'use client';
// T-3801 (owner 17 Nov 2026: "jump risk ... page is empty"): Research › Jump risk. A ranked table of every index and F&O
// stock (the largest share of movement from jumps first) on the shared DataTable, one card per chosen name with its
// measured figures (window, sample size, dates), the Merton model figures only where the server shows them (NIFTY,
// the one place the pricing review found the model stable), and an honest empty state: what is missing, which job fills
// it, when it last ran and when it runs next. Information only: nothing here is an alert, a gate or a trade.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {DataTable, EmptyState, KeyValueRows, PageLayout} from '@/components/ui';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {jobRows} from './job-words';
import {MEASURED_WORD, MODELLED_WORD, NOT_ENOUGH, basisWords, emptyReason, measuredRows, modelBlock, nameOf,
  frac, noteWords, settingsWords, tableRows} from './jump-risk-model';
import {percentOf, signedNumber} from '@/lib/ui-core/money.js';
import s from './ResearchTabs.module.css';

export const JUMP_RISK_KEY = ['orchestrator', '/api/ideas/jump-risk'];
const PAGE = 'Research · Jump risk';

export function useJumpRisk() {
  return useQuery({queryKey: JUMP_RISK_KEY, retry: false, staleTime: 300_000,
    queryFn: () => getJson(`${ideasBaseUrl()}/api/ideas/jump-risk`, {maxAgeMs: 300_000, timeoutMs: 15_000})});
}

const tagged = (rows) => rows.map(r => ({key: r.key, value: r.value,
  label: r.tag ? <>{r.label} <span className={`ui-chip ${s.tag}`} data-tone="info" data-figure-label={r.tag}>{r.tag}</span></> : r.label}));

function columns(onPick, picked) {
  return [
    {key: 'name', header: 'Name', label: 'Name', sortValue: r => r.name,
      render: r => <button type="button" className={`ui-btn ${s.pick}`} aria-pressed={r.symbol === picked} onClick={() => onPick(r.symbol)}>{r.name}</button>},
    {key: 'share', header: 'From jumps', label: 'Share of movement from jumps', align: 'end', sortValue: r => r.jumpShare ?? -1,
      render: r => (r.enough ? percentOf(frac(r.jumpShare), 1) : NOT_ENOUGH)},
    {key: 'year', header: 'Jumps a year', label: 'Jumps a year', align: 'end', sortValue: r => r.perYear ?? -1,
      render: r => (r.enough ? r.perYear.toFixed(1) : '—')},
    {key: 'gap', header: 'Worst gap', label: 'Worst opening gap', align: 'end', sortValue: r => r.worstGap ?? 0,
      render: r => signedNumber(r.worstGap, 2, '%')},
    {key: 'overnight', header: 'While shut', label: 'Movement while the market is shut', align: 'end', sortValue: r => r.overnight ?? -1,
      render: r => percentOf(frac(r.overnight), 1)},
    {key: 'vol', header: 'Volatility now', label: 'Volatility now (a year)', align: 'end', sortValue: r => r.volNow ?? -1,
      render: r => (r.enough ? `${percentOf(frac(r.volNow), 1)} · ${percentOf(frac(r.volRank), 0)} rank` : '—')},
    {key: 'kind', header: 'Kind', label: 'Index or stock', sortValue: r => r.segment, render: r => r.segment},
    {key: 'sample', header: 'Data', label: 'Day returns measured', render: r => r.sample},
  ];
}

/** The page's cards from the served body (exported for the tests). */
export function jumpRiskCards(body, picked, onPick) {
  if (!body || body.state !== 'OK') {
    return [{id: 'jump-empty', title: 'Jump risk: nothing measured yet', urgency: 'info', calm: true,
      body: <div className={s.empty}><EmptyState state={body?.state === 'UNAVAILABLE' ? 'unavailable' : 'none'}
        title="No jump-risk figures yet" reason={emptyReason(body)} />
        <KeyValueRows label="Which job fills this page" rows={jobRows(body?.job, body?.fills)} /></div>}];
  }
  const rows = tableRows(body);
  const chosen = body.rows.find(r => r.symbol === picked) || body.rows.find(r => r.measured?.state === 'OK') || body.rows[0];
  const cards = [{id: 'jump-table', title: 'Jump risk by name', urgency: 'info', calm: true, w: 2, count: rows.length,
    provenance: 'REAL HISTORICAL MARKET DATA',
    body: <DataTable label="Jump risk by name, largest first" rows={rows} rowKey={r => r.key}
      columns={columns(onPick, chosen?.symbol)} face={['name', 'share', 'gap', 'vol', 'sample']}
      empty={<EmptyState state="none" title="No names measured" />} />,
    footer: <div><p className="ui-state">{MEASURED_WORD} from the stored day bars. {settingsWords(body.run)}</p>
      {noteWords(body.run).map(n => <p key={n} className="ui-state">{n}</p>)}</div>}];
  if (chosen) {
    const name = nameOf(chosen);
    cards.push({id: 'jump-name', title: `${name}: jump risk`, urgency: 'info', calm: true, provenance: 'REAL HISTORICAL MARKET DATA',
      body: <KeyValueRows label={`${name}: measured figures`} rows={tagged(measuredRows(chosen))} />,
      footer: <p className="ui-state">{MEASURED_WORD}: {basisWords(chosen.measured)}. Past movement, not a forecast.</p>});
    const model = modelBlock(chosen);
    if (model) {
      cards.push({id: 'jump-model', title: `${name}: jump model`, urgency: 'info', calm: true, provenance: 'MODELLED / SYNTHETIC',
        body: model.shown ? <KeyValueRows label={`${name}: modelled figures`} rows={tagged(model.rows)} /> : <p className="ui-state">{model.why}</p>,
        footer: <p className="ui-state">{MODELLED_WORD}: Merton jump model fitted to past returns{model.basis ? ` (${model.basis})` : ''}. Shown only
          for NIFTY, where the pricing review of 17 Nov found it stable; a model of the past, not a forecast.</p>});
    }
  }
  return cards;
}

export default function JumpRiskTab() {
  const read = useJumpRisk();
  const [picked, setPicked] = useState(null);
  const state = read.isLoading ? 'loading' : read.error && !read.data ? 'error' : null;
  return (
    <PageLayout label={PAGE} state={state} stateReason={state === 'error' ? 'The jump-risk figures could not be read now.' : ''}
      cards={read.data ? jumpRiskCards(read.data, picked, setPicked) : []} />
  );
}
