'use client';
// T-3721 (Research > Coverage): which idea kinds alerted under which market condition over the sessions the live ideas store recorded, and
// which empty or thin cells could be calibrated now. A table of conditions by idea kind on the shared DataTable (each cell: its state in
// words, the alerts and the sessions they came on), then the cells to take to the owner, then what the counts rest on. RESEARCH / READ-ONLY:
// a gap is a fact about what alerted, never a claim that a rule would be right there; nothing here is an alert, a gate or a trade.
import {useQuery} from '@tanstack/react-query';
import {DataTable, EmptyState, KeyValueRows, PageLayout} from '@/components/ui';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {researchLabel} from '@/lib/research-label.js';
import {jobRows} from './job-words';
import {COVERAGE_PATH, calibrationLines, kindWords, matrixRows, sampleLine} from './coverage-model';
import s from './ResearchTabs.module.css';

export const COVERAGE_KEY = ['orchestrator', COVERAGE_PATH];
const PAGE = 'Research · Coverage';

export function useCoverage() {
  return useQuery({queryKey: COVERAGE_KEY, retry: false, staleTime: 300_000,
    queryFn: () => getJson(`${ideasBaseUrl()}${COVERAGE_PATH}`, {maxAgeMs: 300_000, timeoutMs: 15_000})});
}

function columns(kinds) {
  return [
    {key: 'label', header: 'Market condition', label: 'Market condition', sortValue: r => r.label, render: r => r.label},
    {key: 'sessions', header: 'Sessions', label: 'Recorded sessions with it', align: 'end', sortValue: r => r.sessions, render: r => r.sessions},
    ...kinds.map(k => ({key: k, header: kindWords(k), label: kindWords(k), sortValue: r => r.cells[k].alerts,
      render: r => <span data-testid="coverage-cell" data-state={r.cells[k].state}>
        <span className="ui-chip" data-tone={r.cells[k].tone}>{r.cells[k].words}</span>
        {r.cells[k].alerts ? ` ${r.cells[k].alerts} on ${r.cells[k].days} ${r.cells[k].days === 1 ? 'session' : 'sessions'}` : ''}</span>})),
  ];
}

/** The page's cards from the served body (exported for the tests). */
export function coverageCards(body) {
  if (!body || body.state !== 'OK') {
    return [{id: 'coverage-empty', title: 'Coverage: nothing counted yet', urgency: 'info', calm: true,
      body: <div className={s.empty}><EmptyState state={body?.state === 'UNAVAILABLE' ? 'unavailable' : 'none'}
        title="No coverage matrix yet" reason={body?.reason || 'The coverage job has not run on this machine.'} />
        <KeyValueRows label="Which job fills this page" rows={jobRows(body?.job, body?.fills)} /></div>}];
  }
  const rows = matrixRows(body);
  const cal = calibrationLines(body);
  const cards = [{id: 'coverage-table', title: 'What alerted under each market condition', urgency: 'info', calm: true, w: 2, count: rows.length,
    provenance: 'REAL HISTORICAL MARKET DATA',
    body: <DataTable label="Idea kinds by market condition" rows={rows} rowKey={r => r.key} columns={columns(body.kinds || [])}
      empty={<EmptyState state="none" title="No conditions counted" />} />,
    footer: <div><p className="ui-state">{sampleLine(body)}</p><p className="ui-state">{body.basis}</p>
      <p className="ui-state" data-testid="coverage-label">{researchLabel(body.label)}</p></div>}];
  cards.push({id: 'coverage-calibrate', title: 'Gaps that could be calibrated now', urgency: 'info', calm: true,
    body: cal.now.length ? <ul className={s.list} data-testid="coverage-now">{cal.now.map(l => <li key={l}>{l}</li>)}</ul>
      : <p className="ui-state" data-testid="coverage-now-none">None of the empty or thin cells has enough history to test a rule now.</p>,
    footer: cal.blocked.length ? <details><summary className="ui-state">Why the other {cal.blocked.length} cannot yet</summary>
      <ul className={s.list}>{cal.blocked.map(l => <li key={l}>{l}</li>)}</ul></details> : null});
  return cards;
}

export default function CoverageTab() {
  const read = useCoverage();
  const state = read.isLoading ? 'loading' : read.error && !read.data ? 'error' : null;
  return (
    <PageLayout label={PAGE} state={state} stateReason={state === 'error' ? 'The coverage matrix could not be read now.' : ''}
      cards={read.data ? coverageCards(read.data) : []} />
  );
}
