'use client';
// T-1574: the Desk's writes, the SAME endpoints and bodies as the old Desk (desk-v2.js decide / doAck / doSnooze /
// postLink): Monitor this idea / Reject record a decision (POST /inbox/{event_id}/approve|reject), acknowledge and
// snooze mark an alert, "I took this" / Skip are bookkeeping links, a process note is the user's
// own review record (T-1657). Every write is one click (one
// request per item at a time: a double click never sends a second POST). Nothing here places, modifies or cancels an
// order; the server records and refuses remote writes on its own.
import {useCallback, useEffect, useRef, useState} from 'react';
import {useQueryClient} from '@tanstack/react-query';
import {QUERY_KEYS} from '@/hooks/query-core';
import {M, F, deskApi} from './desk-core';
import {useDeskRefresh} from './useDeskReads';
import {decisionFeedback} from './monitored-model';

const NOT_ADDED_KEY = 'mm.desk.notAdded';   // this tab only (sessionStorage): what the owner saw refused today
const NOT_ADDED_MAX = 20;
function readNotAdded() {
  try { const v = JSON.parse(globalThis.sessionStorage?.getItem(NOT_ADDED_KEY) || '[]'); return Array.isArray(v) ? v : []; }
  catch { return []; }
}
function keepNotAdded(list) {
  const kept = list.slice(0, NOT_ADDED_MAX);
  try { globalThis.sessionStorage?.setItem(NOT_ADDED_KEY, JSON.stringify(kept)); } catch { /* storage blocked: kept in memory */ }
  return kept;
}

async function post(url, body) {
  const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  let d = {};
  try { d = await r.json(); } catch { /* empty body */ }
  // a FastAPI field check answers a list ({loc, msg}); its messages are the words shown (T-1657)
  const listed = Array.isArray(d.detail) ? d.detail.map(x => (x && x.msg ? `${(x.loc || []).slice(-1)[0] || 'note'}: ${x.msg}` : '')).filter(Boolean).join('; ') : '';
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : listed || `HTTP ${r.status}`);
  return d;
}

/** `readOnly`: a phone or a remote screen acts on nothing. Returns {feedback: Map key -> text, run(act, row, extra)}. */
export function useDeskActions(readOnly) {
  const refresh = useDeskRefresh();
  const client = useQueryClient();
  const busy = useRef(new Set());
  const [feedback, setFeedback] = useState(() => new Map());
  const [localAcks, setLocalAcks] = useState(() => new Set());
  const say = useCallback((key, text) => setFeedback(m => new Map(m).set(key, text)), []);
  const once = async (key, fn) => {
    if (busy.current.has(key)) return;
    busy.current.add(key);
    try { await fn(); } finally { busy.current.delete(key); }
  };
  const API = deskApi();
  // T-2687: a Monitor click that was NOT recorded (lapsed, refused, failed) stays listed with why until the page is
  // closed (the row itself leaves the Desk at the next refresh); the Monitored card shows this list
  const [notAdded, setNotAdded] = useState([]);
  useEffect(() => { const kept = readNotAdded(); if (kept.length) setNotAdded(kept); }, []);   // after hydration
  const decide = (item, action) => once(`decide:${item.event_id}`, async () => {
    const key = `decide:${item.event_id}`;
    if (readOnly || item.test) return;
    say(key, '…');
    let answer;
    try {
      const d = await post(`${API}/inbox/${encodeURIComponent(item.event_id)}/${action}?mode=live`, {note: ''});
      answer = decisionFeedback(action, d, null);
    } catch (e) { answer = decisionFeedback(action, null, e); }
    say(key, answer.text);
    if (answer.notAdded) {
      const entry = {event_id: item.event_id, title: item.title || item.symbol || item.event_id, text: answer.text, at: new Date().toISOString()};
      setNotAdded(list => keepNotAdded([entry, ...list.filter(x => x.event_id !== item.event_id)]));
    } else {
      setNotAdded(list => (list.some(x => x.event_id === item.event_id) ? keepNotAdded(list.filter(x => x.event_id !== item.event_id)) : list));
      setTimeout(() => { refresh('monitor'); client.invalidateQueries({queryKey: QUERY_KEYS.monitored()}); }, 800);
    }
  });
  const ack = (g, row) => once(`ack:${g.id}`, async () => {
    if (readOnly || !g) return;
    const key = `ack:${g.id}`;
    setLocalAcks(s => new Set(s).add(String(g.id)));
    say(key, 'Acknowledged (the row stays; its glyph turns hollow).');
    try {
      await post(`${API}/alerts/ack`, {key: g.id, symbol: row.name, kind: g.latest?.event_type, tier: g.tier, source: 'desk-react'});
      refresh('acks');
    } catch (e) {
      setLocalAcks(s => { const n = new Set(s); n.delete(String(g.id)); return n; });
      say(key, `Acknowledge failed: ${e.message}`);
    }
  });
  const snooze = (g, minutes, row) => once(`snooze:${g.id}`, async () => {
    if (readOnly || !g || g.tier === 'critical') return;   // CRITICAL is never snoozed (the server refuses it too)
    const key = `snooze:${g.id}`;
    say(key, `Snoozed ${minutes} min.`);
    try {
      await post(`${API}/alerts/snooze`, {key: g.id, minutes, symbol: row.name, kind: g.latest?.event_type, tier: g.tier, source: 'desk-react'});
      refresh('acks');
    } catch (e) { say(key, `Snooze failed: ${e.message}`); }
  });
  const link = (linkId, action, body) => once(`link:${action}:${linkId}`, async () => {
    if (readOnly) return;
    const key = `link:${action}:${linkId}`;
    say(key, `✓ ${F.words(action)} · bookkeeping only, nothing ordered`);
    try {
      const d = await post(`${API}/links/${encodeURIComponent(linkId)}/${action}?mode=live`, body);
      say(key, `✓ ${F.words(d.state || action)} · bookkeeping only, nothing ordered`);
      setTimeout(() => refresh('monitor'), 800);
    } catch (e) { say(key, `${F.words(action)} failed: ${e.message}`); }
  });
  // T-1657: the user's process note on an idea (POST /ideas/{idea_id}/process); the server checks the vocabulary and
  // limits and its refusal reaches the form as the thrown message. One request per idea at a time.
  const processBusy = useRef(new Set());
  const saveProcess = async (ideaId, body) => {
    if (readOnly || !ideaId) throw new Error('this screen is read-only');
    if (processBusy.current.has(ideaId)) throw new Error('still saving the last note');
    processBusy.current.add(ideaId);
    try { return await post(`${API}/ideas/${encodeURIComponent(ideaId)}/process?mode=live`, body); }
    finally { processBusy.current.delete(ideaId); }
  };
  return {feedback, localAcks, decide, ack, snooze, link, saveProcess, notAdded};
}

/** The feedback key of one step action (the text shown beside its buttons). */
export function feedbackKey(act, row) {
  if (act.id === 'approve' || act.id === 'reject') return `decide:${act.item?.event_id}`;
  if (act.id === 'ack') return `ack:${act.group}`;
  if (act.id === 'snooze') return `snooze:${act.group}`;
  if (act.id === 'took') return `link:enter:${act.link ?? row?.src?.link_id}`;
  if (act.id === 'skip') return `link:skip:${act.link}`;
  return `act:${act.id}`;
}
