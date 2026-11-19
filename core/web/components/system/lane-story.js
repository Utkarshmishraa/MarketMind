// System › Settings, 'Lane now' (T-4244, owner 19 Nov 2026: "setup did not qualify 149; spread too wide 115 ... I don't see
// any useful information in here"): the options lane's session (GET /api/ideas/view/system/strategies, block `lane`,
// core/ideas/system_view/strategies.py lane_block) told as ONE verdict sentence and a short ordered list of why ideas were
// not alerted: each reason as a sentence with its count and its share of ALL the candidates, the limit quoted from the
// lane's own settings (served, never invented here), the usual alert count, and the biggest blocker with what would
// change it. Off the session the figures are the last session's, labelled. Pure.
import {dayWords} from '@/lib/ist-format';

const n = v => (Number.isFinite(Number(v)) ? Number(v).toLocaleString('en-IN') : '—');
const num = v => (Number.isFinite(Number(v)) ? String(Number(v)) : null);
const SHOWN = 4;   // reasons told one by one; the rest are one line and the drawer's

/** How a refusal reads as the end of "N candidates ...", and what would change it: [what happened, what would change it]. */
function reasonWords(r, limits) {
  const L = limits || {};
  const spread = num(L.max_half_spread_pct), oi = num(L.min_oi_lots), vol = num(L.min_volume_lots), left = num(L.min_minutes_left), age = num(L.quote_max_age_s);
  const cap = num(L.max_open_alerts);
  switch (r.key) {
    case 'qualification': return ['did not meet the setup rule', 'the price action meets a strategy’s setup rule; this is the filter working, not a fault'];
    case 'spread': return [`had too wide a spread to trade${spread ? ` (half the bid-ask spread was above ${spread} % of the price)` : ''}`,
      `the contract’s quotes tighten to ${spread ? `${spread} % or less` : 'within the lane’s limit'}`];
    case 'oi': return [`had too little open interest${oi ? ` (below ${oi} lots)` : ''}`, `the contract’s open interest rises${oi ? ` to at least ${oi} lots` : ' past the lane’s limit'}`];
    case 'volume': return [`had too little traded volume${vol && Number(vol) > 0 ? ` (below ${vol} lots)` : ''}`, `the contract trades more${vol && Number(vol) > 0 ? ` than ${vol} lots` : ''}`];
    case 'depth': return ['had too little size at the best bid and ask for the order', 'more size is offered at the best price'];
    case 'price': return [`had no readable quote when the signal came${age ? ` (none newer than ${age} s)` : ''}`, 'the contract’s quote can be read in time: a data gap, not the market'];
    case 'open_cap': return [`were held back because the open-alert cap was full${cap ? ` (at most ${cap} stock alerts open at once)` : ''}`,
      'an open alert reaches a target or closes and frees a slot'];
    case 'time': return [`came too close to the close${left ? ` (under ${left} minutes left)` : ''}`, 'the signal comes earlier in the session'];
    case 'regime': return ['were vetoed by NIFTY’s regime', 'NIFTY’s regime turns to one the strategy trades'];
    case 'regime_unknown': return ['could not be judged because NIFTY’s regime could not be read', 'the regime can be read again'];
    case 'daily_list_full': return ['were left out because today’s short list was full', 'a place on today’s short list frees up'];
    case 'NO_CONTRACT': return ['had no contract that fits the rule', 'a contract that fits the rule is listed'];
    case 'NO_LEVELS': return ['could not be given entry and exit levels', 'levels can be set for the contract'];
    case 'MISSED': return ['were decided too late to alert', 'the decision is made in time'];
    default: return [`stopped at: ${r.text}`, null];
  }
}

/** The session the figures are about, in words: "today so far", "today (market closed)" or "Thu 19 Nov (the last session)". */
export function laneScope(body) {
  const session = body.session;
  if (body.phase === 'session' && body.session_is_today !== false) return 'today so far';
  if (body.session_is_today !== false || !session) return 'today (market closed)';
  return `${dayWords(session) || session} (the last session)`;
}

function usualWords(usual) {
  if (!usual) return null;
  const mid = Math.round(usual.alerts * 10) / 10;
  return `usually ${n(mid)} a session; ${n(usual.low)} to ${n(usual.high)} over the last ${n(usual.sessions)} sessions`;
}

/** -> {urgency, lead, facts, detail}: the Lane now card, or null when the served read has no lane block (an older read). */
export function laneStory(body) {
  const lane = body.lane;
  if (!lane || lane.status !== 'ok') return null;
  const v = body.verdict || {};
  const scope = laneScope(body);
  const closed = body.phase !== 'session';
  const total = lane.candidates;
  const reasons = lane.reasons || [];
  const top = reasons[0];
  const topWords = top ? reasonWords(top, lane.limits) : null;
  let lead;
  if (v.kind === 'data' || v.kind === 'unverified' || v.kind === 'unknown') lead = `${v.word}: ${v.text}.`;
  else if (!total) lead = `${closed ? 'Market closed. ' : ''}The lane has judged no candidate ${scope}.`;
  else if (lane.alerts) {
    lead = `${closed ? 'Market closed. ' : ''}${n(lane.alerts)} ${lane.alerts === 1 ? 'idea was' : 'ideas were'} alerted ${scope}; ${n(lane.refused)} other candidates were checked and not alerted.`;
  } else {
    lead = `${closed ? 'Market closed. ' : ''}No idea was alerted ${scope}: all ${n(total)} candidates failed a check${top ? `; the biggest blocker was “${top.text}”` : ''}.`;
  }
  const facts = [];
  if (total) {
    const usual = usualWords(lane.usual);
    facts.push({key: 'alerted', label: `Of ${n(total)} candidates ${scope}`, level: 'info',
      text: `${n(lane.alerts)} alerted${usual ? ` (${usual})` : ''}.${lane.retrying ? ` ${n(lane.retrying)} more are still being retried.` : ''}`});
    reasons.slice(0, SHOWN).forEach(r => {
      facts.push({key: `why-${r.key}`, label: `${n(r.count)} (${r.pct < 1 ? '< 1' : r.pct} %)`, level: 'info', text: `${reasonWords(r, lane.limits)[0]}.`});
    });
    const rest = reasons.slice(SHOWN);
    if (rest.length) {
      const k = rest.reduce((s, r) => s + r.count, 0);
      facts.push({key: 'why-more', label: `${n(k)} (${Math.round(100 * k / total)} %)`, level: 'info',
        text: `stopped for ${n(rest.length)} other reasons (all in the detail).`});
    }
    if (top && topWords[1]) facts.push({key: 'blocker', label: 'Biggest blocker', level: 'info',
      text: `“${top.text}”, ${n(top.count)} of ${n(total)}. It would change if ${topWords[1]}.`});
  }
  const detail = [
    {label: 'Candidates', value: `${n(total)} judged ${scope}: ${n(lane.alerts)} alerted, ${n(lane.refused)} not alerted, ${n(lane.retrying)} still retried`},
    ...reasons.map(r => ({label: r.text, value: `${n(r.count)} (${r.pct} %)`})),
  ];
  const L = lane.limits;
  if (L) {
    const row = (label, value) => { if (value !== null) detail.push({label, value}); };
    row('Spread limit', num(L.max_half_spread_pct) ? `half the bid-ask spread at most ${num(L.max_half_spread_pct)} % of the price` : null);
    row('Open interest limit', num(L.min_oi_lots) ? `at least ${num(L.min_oi_lots)} lots` : null);
    row('Volume limit', num(L.min_volume_lots) && Number(L.min_volume_lots) > 0 ? `at least ${num(L.min_volume_lots)} lots traded` : null);
    row('Quote age limit', num(L.quote_max_age_s) ? `no older than ${num(L.quote_max_age_s)} seconds` : null);
    row('Time limit', num(L.min_minutes_left) ? `at least ${num(L.min_minutes_left)} minutes before the close` : null);
    row('Open-alert cap', num(L.max_open_alerts) ? `${num(L.max_open_alerts)} stock alerts open at once` : null);
  }
  if (lane.usual) detail.push({label: 'Usual alerts', value: `${usualWords(lane.usual)}; about ${n(Math.round(lane.usual.candidates))} candidates a session`});
  return {urgency: v.tone || 'info', lead, facts, detail};
}
