'use client';
// T-3801 (owner 17 Nov 2026: "companies page is empty"): Research › Companies. The companies the company research store
// holds (documents, figures, order events, the newest date) with a search, one card per chosen company (its stored
// figures and calculated ratios with their source document and date, order announcements, documents; what the local AI
// read is labelled AI and always needs review, never "confirmed"; links pass the safe-link rule), and what fills it: its two after-close
// jobs, when they last ran and run next, and what waits on the owner. Information only, never advice.
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {DataTable, EmptyState, KeyValueRows, PageLayout} from '@/components/ui';
import AiLabel from '@/components/ui/AiLabel';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {jobRows} from './job-words';
import {documentRows, factRows, listRows, orderRows, ratioRows, setupLines} from './companies-model';
import s from './ResearchTabs.module.css';

export const COMPANIES_KEY = ['orchestrator', '/api/ideas/companies'];
export const companyKey = symbol => ['orchestrator', '/api/ideas/companies', symbol];
const PAGE = 'Research · Companies';
const opts = {retry: false, staleTime: 300_000};
const read = path => getJson(`${ideasBaseUrl()}${path}`, {maxAgeMs: 300_000, timeoutMs: 15_000});

export function useCompanies() {
  return useQuery({queryKey: COMPANIES_KEY, ...opts, queryFn: () => read('/api/ideas/companies')});
}

export function useCompany(symbol) {
  return useQuery({queryKey: companyKey(symbol), enabled: Boolean(symbol), ...opts,
    queryFn: () => read(`/api/ideas/companies/${encodeURIComponent(symbol)}`)});
}

function Source({source}) {
  return source.href ? <a href={source.href} target="_blank" rel="noreferrer noopener">{source.text}</a> : <span>{source.text}</span>;
}

/** label / value rows whose value carries the source link, the AI label and the short quote. */
export function sourcedRows(rows) {
  return rows.map(r => ({key: r.key, label: r.label, value: <>
    {r.value}{r.ai ? <> <AiLabel /></> : null}{r.source ? <> · <Source source={r.source} /></> : null}
    {r.quote ? <> · <span className={s.quote}>“{r.quote}”</span></> : null}</>}));
}

function setupBody(body) {
  const lines = setupLines(body);
  return <div className={s.empty}>
    {(body?.jobs || []).map(job => <KeyValueRows key={job.job} label={job.name || 'After-close job'} rows={jobRows(job, job.does)} />)}
    {lines.length ? <><p className={s.heading}>Waiting on the owner</p><ul className={s.list}>{lines.map(l => <li key={l}>{l}</li>)}</ul></> : null}
  </div>;
}

function listColumns(onPick, picked) {
  return [
    {key: 'name', header: 'Company', label: 'Company', sortValue: r => r.name,
      render: r => <button type="button" className={`ui-btn ${s.pick}`} aria-pressed={r.symbol === picked} onClick={() => onPick(r.symbol)}>
        {r.symbol && r.symbol !== r.name ? `${r.name} (${r.symbol})` : r.name}</button>},
    {key: 'documents', header: 'Documents', label: 'Documents stored', align: 'end', sortValue: r => r.documents},
    {key: 'facts', header: 'Figures', label: 'Figures stored', align: 'end', sortValue: r => r.facts},
    {key: 'orders', header: 'Orders', label: 'Order announcements', align: 'end', sortValue: r => r.orders},
    {key: 'waiting', header: 'Waiting for AI', label: 'Documents waiting for the AI', align: 'end', sortValue: r => r.waiting},
    {key: 'newest', header: 'Newest', label: 'Newest date stored', render: r => r.newest},
  ];
}

/** The company card's sections (exported for the tests). */
export function companyCard(card, symbol) {
  if (!card) return {id: 'company', title: symbol, urgency: 'info', calm: true, body: <p className="ui-state">Reading…</p>};
  if (card.state !== 'OK') {
    return {id: 'company', title: symbol, urgency: 'info', calm: true,
      body: <EmptyState state={card.state === 'UNAVAILABLE' ? 'unavailable' : 'none'} title="Nothing stored for this company"
        reason={card.reason || 'The store holds no record of it.'} />};
  }
  const sections = [['Figures', factRows(card), 'No results figure stored yet.'], ['Calculated ratios', ratioRows(card), 'No ratio: no confirmed revenue figure yet.'],
    ['Order announcements', orderRows(card), 'No order announcement stored.'], ['Documents', documentRows(card), 'No document stored.']];
  const c = card.company;
  return {id: 'company', title: `${c.name}${c.nse_symbol && c.nse_symbol !== c.name ? ` (${c.nse_symbol})` : ''}`, urgency: 'info', calm: true,
    body: <div className={s.empty}>{sections.map(([title, rows, none]) => <section key={title} aria-label={title}>
      <p className={s.heading}>{title}</p>
      {rows.length ? <KeyValueRows label={title} rows={sourcedRows(rows)} /> : <p className="ui-state">{none}</p>}</section>)}</div>,
    footer: <p className="ui-state">From the company research store: each figure with the document it came from. Only figures read
      by fixed rules count as confirmed and go into the ratios; what the AI read needs your review, even when its number was found
      in the source. Information only, not advice.</p>};
}

/** The page's cards (exported for the tests). */
export function companiesCards(body, {query = '', onQuery = () => {}, picked = null, onPick = () => {}, card = null} = {}) {
  const setup = {id: 'companies-setup', title: 'What fills this page', urgency: 'info', calm: true, body: setupBody(body)};
  if (!body || body.state !== 'OK') {
    return [{id: 'companies-empty', title: 'Companies: nothing stored yet', urgency: 'info', calm: true,
      body: <EmptyState state={body?.state === 'UNAVAILABLE' ? 'unavailable' : 'none'} title="No company stored yet"
        reason={body?.reason || 'The company research read did not answer.'} />}, setup];
  }
  const rows = listRows(body, query);
  // T-4313 (7): every Figures cell was 0 and nothing said why; say it, and that stopped sources are listed under 'What fills this page'
  const noFigures = rows.length > 0 && rows.every(r => !r.facts);
  const off = (body.sources_disabled || []).length;
  const chosen = picked || rows[0]?.symbol || null;
  const cards = [{id: 'companies-list', title: 'Companies in the research store', urgency: 'info', calm: true, w: 2, count: rows.length,
    body: <div className={s.empty}>
      <input className={s.search} type="search" value={query} onChange={e => onQuery(e.target.value)} placeholder="Search a company"
        aria-label="Search a company" />
      {noFigures ? <p className="ui-state" data-testid="companies-no-figures">No company has a stored figure yet{off ? `: ${off} source${off === 1 ? ' is' : 's are'} switched off or refused our reader (listed under What fills this page)` : ''}.</p> : null}
      <DataTable label="Companies in the research store" rows={rows} rowKey={r => r.key} columns={listColumns(onPick, chosen)}
        face={['name', 'documents', 'facts', 'newest']} empty={<EmptyState state="none" title="No company matches" />} /></div>}];
  if (chosen) cards.push(companyCard(card, chosen));
  cards.push(setup);
  return cards;
}

export default function CompaniesTab() {
  const list = useCompanies();
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState(null);
  const first = listRows(list.data, query)[0]?.symbol || null;
  const symbol = picked || first;
  const one = useCompany(list.data?.state === 'OK' ? symbol : null);
  const state = list.isLoading ? 'loading' : list.error && !list.data ? 'error' : null;
  return (
    <PageLayout label={PAGE} state={state} stateReason={state === 'error' ? 'The company research store could not be read now.' : ''}
      cards={list.data ? companiesCards(list.data, {query, onQuery: setQuery, picked: symbol, onPick: setPicked, card: one.data || null}) : []} />
  );
}
