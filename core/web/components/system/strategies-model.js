// System › Strategies (owner MVP 028, 11 Nov 2026): the words of the strategies part (GET /api/ideas/view/system/
// strategies, part `strategies`: core/ideas/system_view/strategies.py) as KPIs and glance rows. Pure: the service judged
// everything (the verdict, data failure against no opportunity, every count); this file only picks the words to show
// and the urgency of each card. A block the service could not read keeps its reason ("could not be read: why").
import {dayWords, istClock, isoDaysInWords} from '@/lib/ist-format';
import {runTitle, scenarioName} from '@/lib/plain-words';

// UI refinement ST1 / ST2 / ST7 (review of 16 Nov 2026: scenario codes S1 / B2 / T1, run ids and registry words on
// screen): scenarios and runs by their plain names (lib/plain-words.ts, the one display-name map); the settings hash and
// the code stay in the scenario's drawer; maturity and validation in words.
const MATURITY = {experimental: 'Experimental', approved: 'Approved', 'shadow validated': 'Checked on past data',
  'shadow-validated': 'Checked on past data', shadow_validated: 'Checked on past data', retired: 'Retired', research: 'Research'};
export const maturityWords = m => MATURITY[String(m || '').toLowerCase()] || (m ? String(m).charAt(0).toUpperCase() + String(m).slice(1).replace(/_/g, ' ') : 'Not set');
export const POST_TUNING_PLAIN = 'Checked after tuning, not independently';
const strategyName = s => (/^[A-Z]\d?[AB]?$/.test(String(s.scenario || '')) ? scenarioName(s.scenario) : runTitle(s.id));
const tuningWords = t => (/post-initial-tuning|not independent validation/i.test(String(t || '')) ? POST_TUNING_PLAIN : isoDaysInWords(t));

const SOURCE = 'System › Settings (options lane: collector, lane log, scenario settings, research registry)';
const LEVEL = {act: 'act', watch: 'watch', info: 'info'};
const n = v => (Number.isFinite(Number(v)) ? Number(v).toLocaleString('en-IN') : '—');
const ok = b => b && b.status === 'ok';
const age = s => (Number.isFinite(Number(s)) ? (Number(s) < 90 ? `${Math.round(Number(s))} s ago` : `${Math.round(Number(s) / 60)} min ago`) : '—');

/** The KPI strip: the verdict, the session's alerts and refusals, coverage and NIFTY's regime. */
export function strategyKpis(body, {failed = false, reason = '', loading = false} = {}) {
  const ids = [['verdict', 'Lane now'], ['alerts', 'Alerts'], ['refused', 'Not alerted'], ['coverage', 'Subscribed'], ['regime', 'NIFTY regime']];
  if (loading) return ids.map(([id, label]) => ({id, label, value: null, loading: true, source: SOURCE}));
  if (!body) return ids.map(([id, label]) => ({id, label, value: null, reason: failed ? reason || 'could not be read' : 'not built yet', source: SOURCE}));
  const v = body.verdict || {};
  const when = body.session_is_today ? 'today' : body.session ? `on ${dayWords(body.session) || body.session}` : 'today';
  const cov = ok(body.collector) ? body.collector.coverage : null;
  const regime = body.regime || {};
  // T-4139: every tile carries the time the service computed this read (its popup's "As of")
  const at = body.computed_at ? {asOf: body.computed_at, closed: false} : {};
  return [
    {id: 'verdict', label: 'Lane now', value: v.word || '—', state: v.tone === 'act' ? 'crit' : v.tone === 'watch' ? 'act' : 'ok', help: v.text, source: SOURCE},
    {id: 'alerts', label: 'Alerts', value: n(v.alerts ?? 0), change: when, state: 'info', help: `Lane alerts ${when}.`, source: SOURCE},
    {id: 'refused', label: 'Not alerted', value: n(v.refusals ?? 0), change: v.data_refusals ? `${n(v.data_refusals)} for data` : when,
      state: v.data_refusals ? 'act' : 'info', help: `Setups judged and not alerted ${when}; ${n(v.data_refusals ?? 0)} of them because data could not be read.`, source: SOURCE},
    cov ? {id: 'coverage', label: 'Subscribed', value: `${cov.pct ?? '—'}%`, change: `${n(cov.subscribed)} of ${n(cov.intended)}`,
      state: cov.not_subscribed ? 'act' : 'ok', help: `${n(cov.subscribed)} of ${n(cov.intended)} intended F&O contracts subscribed; ${n(cov.received)} updated today.`, source: SOURCE}
      : {id: 'coverage', label: 'Subscribed', value: null, reason: ok(body.collector) ? body.collector.text || 'not reported' : body.collector?.reason || 'could not be read', source: SOURCE},
    ok(regime) ? {id: 'regime', label: 'NIFTY regime', value: regime.word || '—', change: regime.last_change ? `since ${istClock(regime.last_change.at) || ''}`.trim() : '',
      state: regime.tone === 'act' ? 'crit' : 'info', help: regime.reason || regime.text, source: SOURCE}
      : {id: 'regime', label: 'NIFTY regime', value: null, reason: regime.reason || 'could not be read', source: SOURCE},
  ].map(k => (k.value === null ? k : {...k, ...at}));
}

const reasonRows = (reasons, key) => (reasons || []).map((r, i) => ({key: `${key}-${i}`, label: r.text, value: n(r.count), level: 'info', sentence: `${r.text}: ${n(r.count)}`}));

/** Ticks that came after their minute's bar closed (dropped from the bar), this collector run: total + top symbols. */
function lateRow(late) {
  if (!late.total) return {key: 'late', label: 'Late ticks', value: '0', level: 'info', sentence: 'No tick came after its bar closed'};
  const parts = (late.top || []).map(t => `${t.symbol} ${n(t.count)}`);
  let shown = parts.length;   // the top 10 symbols, as many as fit in one short line (under 100 characters)
  const line = k => `After the bar closed: ${parts.slice(0, k).join(', ')}${k < parts.length ? `, +${parts.length - k} more` : ''}`;
  while (shown > 1 && line(shown).length >= 100) shown -= 1;
  return {key: 'late', label: 'Late ticks', value: n(late.total), level: 'info', sentence: line(shown)};
}

/** The cards: what the lane says now, then the data, regime, scenarios, maturity, capacity and research. */
export function strategyCards(body) {
  const v = body.verdict || {};
  const head = {id: 'now', title: 'Lane now', urgency: LEVEL[v.tone] || 'info', rows: [
    {key: 'verdict', label: 'Verdict', value: v.word, level: LEVEL[v.tone] || 'info', sentence: v.text},
    ...reasonRows(body.top_reasons, 'reason'),
  ], note: body.session_is_today === false && body.session ? `Last session with a decision: ${dayWords(body.session) || body.session}` : null};
  const cards = [head];
  const col = body.collector;
  // T-3710: outside the session the sockets are idle by design; a row only watches in session
  const inSession = body.phase === 'session';
  cards.push(ok(col) ? {id: 'collector', title: 'Collector and coverage', urgency: LEVEL[col.tone] || 'info', rows: [
    {key: 'capture', label: 'Capture', value: col.word, level: LEVEL[col.tone] || 'info', sentence: col.text},
    ...(col.coverage ? [{key: 'updated', label: 'Updated today', value: `${n(col.coverage.received)} of ${n(col.coverage.intended)}`,
      level: inSession && col.coverage.not_subscribed ? 'watch' : 'info',
      sentence: `${n(col.coverage.received)} of ${n(col.coverage.intended)} intended F&O contracts updated today; ${n(col.coverage.subscribed)} subscribed now${inSession ? '' : ' (market closed)'}`}] : []),
    ...(col.coverage?.rotation ? [{key: 'rotation', label: 'Rotating today', value: `${n(col.coverage.rotation.today)} of ${n(col.coverage.rotation.pool)}`,
      level: 'info', sentence: `${n(col.coverage.rotation.today)} of the ${n(col.coverage.rotation.pool)} contracts the plan cannot hold are captured today (${n(col.coverage.rotation.subscribed)} subscribed, ${n(col.coverage.rotation.seen)} updated); all of them take about ${n(col.coverage.rotation.cycle_sessions)} sessions`}] : []),
    ...(col.ws ? [{key: 'ws', label: 'Connection', value: col.ws, level: col.ws === 'connected' || !inSession ? 'info' : 'watch',
      sentence: `Kite connection ${col.ws}; ${n(col.reconnects_today ?? 0)} reconnects today`}] : []),
    ...(col.late_ticks ? [lateRow(col.late_ticks)] : []),
    ...(col.gaps || []).map((g, i) => ({key: `gap-${i}`, label: g.label || 'Contracts not watched', value: `${n(g.count)} contracts not watched`,
      level: inSession ? 'watch' : 'info', sentence: g.text})),
  ]} : failedCard('collector', 'Collector and coverage', col));
  const fr = body.freshness;
  cards.push(ok(fr) ? {id: 'freshness', title: 'Data freshness', urgency: LEVEL[fr.tone] || 'info', rows: [
    {key: 'state', label: 'Market data', value: fr.word, level: LEVEL[fr.tone] || 'info', sentence: fr.text},
    ...(fr.last_update_age_s !== undefined ? [{key: 'age', label: 'Last update', value: age(fr.last_update_age_s), level: 'info'}] : []),
    ...(fr.missing ? [{key: 'missing', label: 'Minutes with no update', value: n(fr.missing.count), level: fr.missing.count ? 'watch' : 'info',
      sentence: fr.missing.count ? `Session minutes with no update at all: ${fr.missing.sample.join(', ')}` : 'Every session minute had an update'}] : []),
    ...(fr.gap_open ? [{key: 'gap-open', label: 'Symbols with a gap', value: n(fr.gap_open), level: 'watch', sentence: fr.gap_sample.join(', ')}] : []),
  ]} : failedCard('freshness', 'Data freshness', fr));
  const rg = body.regime;
  cards.push(ok(rg) ? {id: 'regime', title: 'NIFTY regime', urgency: LEVEL[rg.tone] || 'info', rows: [
    {key: 'state', label: 'State', value: rg.word, level: LEVEL[rg.tone] || 'info', sentence: rg.reason || rg.text},
    ...(rg.read_at ? [{key: 'read', label: 'Read at', value: istClock(rg.read_at) || '—', level: 'info'}] : []),
    {key: 'change', label: 'Last change', value: rg.last_change ? `${rg.last_change.from} → ${rg.last_change.to}` : 'None today', level: 'info',
      sentence: rg.last_change ? `${rg.last_change.from} to ${rg.last_change.to} at ${istClock(rg.last_change.at) || rg.last_change.at}` : 'No change at the lane’s reads today'},
  ]} : failedCard('regime', 'NIFTY regime', rg));
  const sc = body.scenarios;
  cards.push(ok(sc) ? {id: 'scenarios', title: 'Scenarios', urgency: sc.rows.some(r => r.problem && r.enabled) ? 'act' : 'info',
    note: sc.baseline && !sc.baseline.matches ? sc.baseline.text : null, empty: sc.rows.length ? null : sc.text,
    rows: [...sc.rows.map(r => ({key: r.id, label: scenarioName(r.id, r.name), value: scenarioValue(r), level: r.problem ? 'act' : r.data_refusals ? 'watch' : 'info',
      title: r.name, scenario: r, sentence: scenarioSentence(r)})),
    ...(sc.other ? [{key: 'other', label: 'No scenario', value: `${n(sc.other.refusals)} not alerted`, level: sc.other.data_refusals ? 'watch' : 'info',
      sentence: `${sc.other.name}: ${sc.other.top_reasons.map(t => `${t.text} ${n(t.count)}`).join('; ') || 'none'}`}] : [])]}
    : failedCard('scenarios', 'Scenarios', sc));
  const mt = body.maturity;
  cards.push(ok(mt) ? {id: 'maturity', title: 'Experimental and approved', urgency: 'info', rows: mt.groups.map(g => ({key: g.maturity, label: maturityWords(g.maturity),
    value: `${n(g.scenarios.length)} · ${n(g.on)} on`, level: 'info',
    sentence: g.scenarios.length ? g.scenarios.map(s => `${scenarioName(s.id, s.name)}${s.enabled ? ' (on)' : ''}`).join(', ') : 'none'})), note: tuningWords(mt.text)}
    : failedCard('maturity', 'Experimental and approved', mt));
  const cp = body.capacity;
  const cap = ok(cp) ? capWords(cp) : null;
  cards.push(ok(cp) ? {id: 'capacity', title: 'Capacity', urgency: cap.full || cp.budgets.some(b => b.full) ? 'watch' : 'info', rows: [
    {key: 'open', label: 'Open lane alerts', value: `${n(cp.open)} · ${cap.words}`, level: cap.level,
      sentence: `${n(cp.open)} open${cp.open_rows.length ? ` (${cp.open_rows.map(r => r.text).join(', ')})` : ''}; ${cp.cap_text}${cap.held}`},
    ...(cap.refused === null ? [] : [{key: 'cap-refused', label: 'Refused by the cap', value: `${n(cap.refused)} this session`,
      level: cap.refused ? 'watch' : 'info', sentence: cap.refused
        ? `${n(cap.refused)} ${cap.refused === 1 ? 'alert was' : 'alerts were'} not sent this session because every slot was held`
        : 'No alert was held back by the cap this session'}]),
    ...cp.budgets.map(budgetRow),
  ]} : failedCard('capacity', 'Capacity', cp));
  const tm = body.timing;   // T-4012: how fast the lane's alerts arrived (p50 / p95 against the 10 s target and the 20 s hard limit)
  if (tm) {
    cards.push(ok(tm) ? {id: 'timing', title: 'Alert speed', urgency: tm.over_hard ? 'watch' : 'info', note: tm.label, rows: [
      {key: 'alert', label: 'Candle close to alert (half · 95 %)', value: tm.candle_to_alert.n ? `${tm.candle_to_alert.p50_s} s · ${tm.candle_to_alert.p95_s} s` : '—',
        level: tm.candle_to_alert.p95_s > tm.hard_s ? 'watch' : 'info', sentence: tm.text},
      ...tm.chain.filter(c => c.n).map(c => ({key: `t-${c.key}`, label: `${c.label} (half · 95 %)`, value: `${c.p50_s} s · ${c.p95_s} s`, level: 'info',
        sentence: `${c.label}: half within ${c.p50_s} s, 95 % within ${c.p95_s} s (${n(c.n)} alerts)`})),
    ]} : failedCard('timing', 'Alert speed', tm));
  }
  const pf = body.performance;
  cards.push(ok(pf) ? {id: 'performance', title: 'Research results', urgency: 'info', note: tuningWords(pf.label), empty: pf.strategies.length || pf.experiments.length ? null : pf.text,
    rows: [...pf.strategies.map(s => ({key: `s-${s.id}`, label: strategyName(s), value: maturityWords(s.maturity), level: 'info',
      sentence: `${strategyName(s)} · version ${s.version ?? 1}${s.regime ? ` · ${s.regime}` : ''} · ${s.validation}`})),
    ...pf.experiments.map((e, i) => {
      const title = `${runTitle(e.name)}${e.recorded_at && !/\d{8}T|\d{4}-\d{2}-\d{2}/.test(String(e.name)) ? ` · ${dayWords(e.recorded_at)}` : ''}`;
      return {key: `e-${i}`, label: title, value: e.results[0] ? `${n(e.results[0].trades)} trades` : e.status === 'OK' ? 'Recorded' : 'Failed',
        level: 'info', title: e.name, sentence: `${title}: ${isoDaysInWords(e.decision || '')} · ${tuningWords(e.validation || '')}`, results: e.results};
    })]}
    : {...failedCard('performance', 'Research results', pf), note: tuningWords(pf?.label)});
  return cards;
}

/** T-3894 (live 17 Nov 2026: the row said "no cap" while the lane refused alerts at its cap of 3): the lane's cap as the
 *  service read it: the slots held of the cap, the alerts it refused this session, "no cap" only when the service read
 *  the setting and it has none, and "cap not read" when it could not (or an older read carries no answer). */
function capWords(cp) {
  const refused = Number.isFinite(cp.cap_refusals) ? cp.cap_refusals : null;
  if (Number.isFinite(cp.cap)) {
    const taken = cp.slots?.taken ?? 0, rows = cp.slots?.rows || [];
    const full = taken >= cp.cap;
    return {words: `${n(taken)} of ${n(cp.cap)} slots held`, level: full ? 'watch' : 'info', full, refused,
      held: rows.length ? `. Holding a slot: ${rows.map(r => r.words).join('; ')}` : ''};
  }
  if (cp.cap_known === true) return {words: 'no cap', level: 'info', full: false, refused, held: ''};
  return {words: 'cap not read', level: 'watch', full: false, refused, held: ''};
}

/** T-3699: a scenario's alert budget counts per index and side (T-3693): its most used one, never a sum across them. */
function budgetRow(b) {
  const by = b.by || [];
  const name = scenarioName(b.id, b.name);
  return {key: `budget-${b.id}`, label: name, value: b.most ? `${b.most.words} ${n(b.most.used)} of ${n(b.limit)}` : `0 of ${n(b.limit)} each`,
    level: b.full ? 'watch' : 'info',
    sentence: `${name}: up to ${n(b.limit)} alerts a session on each index and side; ${by.length ? `used: ${by.map(r => `${r.words} ${n(r.used)}`).join(', ')}` : 'none used yet'}`};
}

function failedCard(id, title, block) {
  return {id, title, urgency: 'watch', state: 'na', rows: [], reason: block?.reason || `${title} could not be read`};
}

function scenarioValue(r) {
  if (r.problem) return 'Unavailable';
  if (!r.enabled) return 'Off';
  if (r.decisions_read === false) return 'On';
  return `On · ${n(r.alerts)} alerts`;
}

function scenarioSentence(r) {
  const parts = [scenarioName(r.id, r.name), maturityWords(r.maturity), `version ${r.version}`, r.enabled ? 'switched on' : 'switched off'];
  if (r.problem) parts.push(`unavailable: ${r.problem}`);
  if (r.decisions_read) {
    parts.push(`${n(r.alerts)} alerts, ${n(r.refusals)} not alerted (${n(r.data_refusals)} for data)`);
    if (r.top_reasons?.length) parts.push(`top reasons: ${r.top_reasons.map(t => `${t.text} ${n(t.count)}`).join('; ')}`);
  } else if (r.decisions_read === false) parts.push('today’s decisions could not be read');
  return parts.join(' · ');
}
