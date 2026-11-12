'use client';
// Owner 11 Nov 2026 (restored from the old Desk's StepActions): an approved idea waiting for your entry can be marked
// "I took this" (link it to the open position you bought in Kite) or skipped. Both are bookkeeping on the ideas service
// (the ideas service's link enter / skip, desk-view-model LINK_PATH), sent as the old page sent them: through the app's
// write proxy (lib/service-write-routes: the browser's POST to the ideas prefix carries the service token server-side).
// Nothing here places, modifies or cancels an order; a tester's or another machine's read-only screen shows no buttons.
import {useState} from 'react';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {LINK_PATH} from './desk-view-model';

async function post(path, body) {
  const r = await fetch(`${orchestratorBaseUrl()}${path}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body || {})});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
  return d;
}

/** The request of one action: [path, body] ('enter' needs the position you took; 'skip' none). */
export function linkRequest(row, action, positionId = '') {
  if (!row?.link_id || !['enter', 'skip'].includes(action)) return null;
  if (action === 'enter' && !positionId) return null;
  return [LINK_PATH(row.link_id, action), action === 'enter' ? {position_id: positionId, note: ''} : {note: ''}];
}

/** The two bookkeeping actions of a waiting row; `send` (tests) replaces the network call. */
export default function WaitingActions({row, readOnly = true, onDone = null, send = post, confirm = null}) {
  const choices = Array.isArray(row?.choices) ? row.choices : [];
  const [picking, setPicking] = useState(false);
  const [chosen, setChosen] = useState(choices[0]?.id || '');
  const [state, setState] = useState('');
  if (!row || row.kind !== 'waiting' || !row.link_id || readOnly) return null;
  const run = async (action, positionId, done) => {
    const req = linkRequest(row, action, positionId);
    if (!req) { setState('Pick the position you took first.'); return; }
    setState('Sending…');
    try { await send(...req); setState(done); onDone?.(); }
    catch (e) { setState(`Not saved: ${e?.message || 'no answer'}`); }
  };
  const ask = confirm || (text => window.confirm(text));
  return <div data-testid="waiting-actions">
    <button type="button" className="ui-btn" title="Link this approved idea to the position you bought in Kite (bookkeeping; nothing is ordered)"
      onClick={() => setPicking(p => !p)} aria-expanded={picking}>I took this trade</button>{' '}
    <button type="button" className="ui-btn" onClick={() => { if (ask(`Skip ${row.label}? It leaves the waiting list (kept in history).`)) run('skip', '', 'Skipped'); }}>
      Skip this idea</button>
    {picking ? (choices.length ? <p>
      <select aria-label="Your open position" value={chosen} onChange={e => setChosen(e.target.value)}>
        {choices.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}</select>{' '}
      <button type="button" className="ui-btn" onClick={() => run('enter', chosen, 'Linked')}>Link position</button>
    </p> : <p className="ui-state">No unlinked open position. Buy in Kite first; an exact-symbol buy links automatically.</p>) : null}
    <p className="ui-state" role="status" data-testid="waiting-action-state">{state}</p>
  </div>;
}
