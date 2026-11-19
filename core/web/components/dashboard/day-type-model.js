// T-3761 / T-3762 (the day-type call on Home): the words of GET /api/ideas/day-type for the Trade ideas card. Pure: the served card in,
// display lines out. The server decides (ideas/day_call.py: the night's stored table and today's NIFTY 50 bars); nothing here calls,
// ranks or sizes anything. RESEARCH / UNCALIBRATED counts on our own history, never a forecast or advice.

import {isoDaysInWords} from '@/lib/ist-format.js';
import {researchLabel} from '@/lib/research-label.js';

export const DAY_TYPE_PATH = '/api/ideas/day-type';
const RECORD_SHOWN = 3;

/** The block's view, or null before the read has answered (nothing is drawn, nothing moves). */
export function dayTypeView(body) {
  if (!body || typeof body !== 'object') return null;
  const today = body.today || null;
  const state = String(body.state || 'UNAVAILABLE');
  const head = state === 'CALLED' ? `Called: ${today?.words || 'a day type'}`
    : state === 'NO_CALL' ? 'No call today'
    : state === 'WAITING' ? `Call comes at ${body.call_at || 'the first hour'}`
    : state === 'CLOSED' ? 'No session today'
    : 'Not built yet';
  const lines = [];
  if (state === 'NO_CALL' && today?.reason) lines.push(isoDaysInWords(today.reason));   // a served day is said as "Fri 13 Nov", never 2026-11-13
  if (state === 'NO_CALL' && today?.bucket) lines.push(`Today so far: ${today.bucket}`);
  if (state === 'CALLED' && today?.bucket) lines.push(`Today so far: ${today.bucket}`);
  if (body.note) lines.push(isoDaysInWords(body.note));
  const record = (body.record || []).slice(0, RECORD_SHOWN).map(r => r.line).filter(Boolean);
  const sample = body.sample || {};
  const years = [sample.scored_from, sample.scored_to].map(d => String(d || '').slice(0, 4));
  const scored = sample.scored_sessions ? `Scored on ${sample.scored_sessions} past sessions (${years[0]} to ${years[1]}); ${sample.no_call ?? 0} of them had no call.` : '';
  return {state, title: body.title || 'Day type call', head, lines, record, scored, label: researchLabel(body.label),
    tone: state === 'CALLED' ? 'info' : 'mute'};
}
