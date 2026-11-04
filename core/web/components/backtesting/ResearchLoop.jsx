'use client';
// T-2733: Backtest > Tuning's "Research loop" card (on Idea types until owner 4 Nov): last night's run (search -> drift -> report), the morning research
// report, live-vs-research drift flags, the CANDIDATE changes with Approve / Reject and the versions in force with Roll
// back. Owner only: the buttons show on this PC; the web proxy and decisions refuse anyone else. RESEARCH / SIMULATED:
// nothing here places, modifies or cancels an order, and an approval does not change a live card (said on the card).
import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {Chip} from '@/components/ui';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {getJson} from '@/lib/get-json';
import {useOnThisPc} from '@/lib/app-access';
import {RESEARCH_LOOP_PATH, approvePath, rejectPath, researchLoopModel, rollbackPath} from './research-loop';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';   // T-2642 Part 8: modelled trades, one label
import own from './BacktestScreens.module.css';

const SLOW = {staleTime: 60_000, refetchInterval: 300_000, retry: false, refetchOnWindowFocus: false};

/** POST one owner action; throws the server's words when refused (a viewer: "View only from this device"). */
export async function postAction(path, body = undefined, post = fetch) {
  const response = await post(`${orchestratorBaseUrl()}${path}`, {method: 'POST', cache: 'no-store',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`Not done: ${typeof data?.detail === 'string' ? data.detail : `HTTP ${response.status}`}`);
  return data;
}

function Action({label, path, body, onDone, confirm}) {
  const [msg, setMsg] = useState('');
  return <span>
    <button type="button" className="ui-btn" title="You only; viewers cannot change it. Never an order."
      onClick={async () => {
        if (confirm && typeof window !== 'undefined' && !window.confirm(confirm)) return;
        try { await postAction(path, body); setMsg('Done.'); await onDone(); }
        catch (err) { setMsg(err instanceof Error ? err.message : 'Not done'); }
      }}>{label}</button>
    {msg ? <span role="status" className={own.line}> {msg}</span> : null}
  </span>;
}

function Body({v, owner, refetch}) {
  return <div data-testid="research-loop">
    {v.state === 'ok' ? <>
      <p className={own.line} data-testid="research-loop-night">{v.night}</p>
      {v.lines.map(l => <p key={l} className={own.line}>{l}</p>)}
      {v.drift.map(d => <p key={d} className={own.line} data-testid="research-loop-drift">{d}</p>)}
    </> : <p className="ui-state">{v.reason}</p>}
    {v.candidates.map(c => <div key={c.id} data-testid="research-loop-candidate" data-status={c.status}>
      <p className={own.line}><b>{c.title}</b>: {c.change} · {c.statusWords}</p>
      <p className={own.line}>{c.benefit}</p>
      <p className={own.line}>{c.uncertainty}</p>
      {c.reasons.length ? <ul className={own.line}>{c.reasons.map(x => <li key={x}>{x}</li>)}</ul> : null}
      {owner && c.canDecide ? <p className={own.line}>
        <Action label="Approve" path={approvePath(c.id)} onDone={refetch}
          confirm={`Approve this change for ${c.title}? It becomes a new version you can roll back.`} />{' '}
        <Action label="Reject" path={rejectPath(c.id)} body={{reason: 'owner rejected'}} onDone={refetch} />
      </p> : null}
    </div>)}
    {v.configs.map(c => <div key={c.id} data-testid="research-loop-config">
      <p className={own.line}><b>{c.title}</b>: {c.applies}</p>
      <p className={own.line}>{c.who} · {c.measured}</p>
      {owner && c.canRollBack ? <Action label="Roll back" path={rollbackPath(c.family, c.side)} onDone={refetch}
        confirm={`Roll ${c.title} back to the version before it?`} /> : null}
    </div>)}
    {v.liveCards ? <p className={own.line}>{v.liveCards}</p> : null}
    {v.ownerOnly ? <p className={own.line}>{v.ownerOnly}</p> : null}
  </div>;
}

/** The card for the Backtest page's PageLayout (one read, GET /api/ideas/research-loop). */
export function useResearchLoopCard() {
  const q = useQuery({queryKey: ['orchestrator', RESEARCH_LOOP_PATH],
    queryFn: () => getJson(`${orchestratorBaseUrl()}${RESEARCH_LOOP_PATH}`, 15_000), ...SLOW});
  const owner = useOnThisPc() === true;
  const v = researchLoopModel(q?.data, Boolean(q?.isError));
  if (v.state === 'loading') return null;
  if (v.state === 'na') return {id: 'research-loop', title: 'Research loop', state: 'na', reason: v.reason};
  const refetch = async () => { await q.refetch?.(); };
  return {id: 'research-loop', title: 'Research loop', urgency: v.waiting || v.failed || v.drift?.length ? 'watch' : 'info',
    count: v.candidates?.length || 0, chip: <Chip tone="info">RESEARCH</Chip>, provenance: provenanceLabel(q?.data?.label || 'RESEARCH / SIMULATED', 'backtest'),
    body: <Body v={v} owner={owner} refetch={refetch} />, footer: 'Nightly · modelled · you approve'};
}
