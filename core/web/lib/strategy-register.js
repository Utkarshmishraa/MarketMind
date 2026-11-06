// Owner 22 Oct 2026: Settings lists every rule and strategy with how well it is doing and how it is being improved.
// View model for GET /api/ideas/strategy-register (orchestrator/strategy_register.py). MAPPING ONLY: every stage,
// interval, verdict and trend arrives from the server; this file turns them into words and formatted numbers and never
// computes a statistic. Ticket ids in server text go to tooltips (owner R-105), never into visible text.
import {plainWords, refsTitle} from '@/components/settings/model';
import {exactMoney, percentOf, signedNumber} from '@/lib/ui-core/money.js';

export const REGISTER_PATH = '/api/ideas/strategy-register';

// stage -> StatusChip props (one state per stage).
const STAGE_CHIP = {
  LIVE: {state: 'LIVE'},
  UNCALIBRATED: {state: 'UNCALIBRATED'},
  SHADOW: {state: 'SHADOW'},
  RESEARCH: {state: 'RESEARCH'},
  OFF: {state: 'OFF'},
};
export const STAGE_ORDER = ['LIVE', 'UNCALIBRATED', 'SHADOW', 'RESEARCH', 'OFF'];
export const STAGE_WORDS = {
  LIVE: 'reaches the inbox with a certified backtest',
  UNCALIBRATED: 'reaches the inbox, not certified yet',
  SHADOW: 'watched only, never an inbox item',
  RESEARCH: 'research, not evaluated live',
  OFF: 'switched off',
};
/** T-2532: a stage in a few words (the card's glance row; STAGE_WORDS and the server's reason are its sentence). */
export const STAGE_SHORT = {LIVE: 'Live, certified', UNCALIBRATED: 'Live, not certified', SHADOW: 'Watched only', RESEARCH: 'Research', OFF: 'Off'};
const TREND_WORDS = {
  IMPROVING: {text: 'better than the previous rules', short: 'Better', direction: 'up'},
  DEGRADING: {text: 'worse than the previous rules', short: 'Worse', direction: 'down'},
  FLAT: {text: 'no measurable change', short: 'No change', direction: 'flat'},
};
// T-2532: a backtest side's test result in words (never the code)
const CERT_WORDS = {CERTIFIED: 'passed', NOT_CERTIFIED: 'not passed', REJECTED: 'failed holdout', FAILED: 'failed'};
const certWords = c => CERT_WORDS[c] || String(c || 'not known').replace(/_/g, ' ').toLowerCase();

// T-3042 (owner 5 Nov 16:10: no shadow mode): the server's stage word in its reason and change notes reads in the current
// plain words on every screen; the stage code itself stays the data's.
const plain = text => {
  const words = plainWords(text ?? '');
  return {...words, text: String(words.text).replace(/ [(]SHADOW[)]/g, '').replace(/SHADOW/g, 'watched only')};
};
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
/** A shared format (lib/ui-core/money.js) of a value, or null when it is missing (the line is then left out). */
const orNull = (v, format) => (num(v) === null ? null : format(v));
const ci = pair => (Array.isArray(pair) && pair.length === 2 && pair.every(x => num(x) !== null) ? pair : null);

export function stageChip(stage) {
  return STAGE_CHIP[stage] || {state: 'UNAVAILABLE', label: stage ? String(stage) : undefined};
}

/** Live paper results of the current rule version: a scored headline, INSUFFICIENT with its n, or the reason. `short` =
 *  the glance row's answer (T-2532), `line` its sentence. */
export function liveView(live = {}) {
  const state = live?.state;
  if (state === 'NOT_APPLICABLE') return {chip: {state: 'SHADOW', label: 'NO LIVE RESULT'}, short: 'No live result', line: plain(live.reason).text, cells: []};
  if (state !== 'OK' && state !== 'INSUFFICIENT') return {chip: {state: 'UNAVAILABLE'}, short: 'Not available', line: plain(live?.reason || 'no answer').text, cells: []};
  const cells = (live.cells || []).map(cellView);
  const head = live.headline ? cellView(live.headline) : null;
  if (state === 'INSUFFICIENT') {
    const n = head?.n ?? 0;
    const need = head?.minN ?? live.min_n;
    return {chip: {state: 'INSUFFICIENT'}, short: head ? `${n} of ${need ?? '?'} decided` : 'Too few', line: head ? `${n} decided of ${need ?? 'the minimum'} needed: no rate shown yet` : plain(live.reason).text, cells};
  }
  return {chip: {state: 'LIVE', label: 'SCORED'}, short: head.hitText ? `T1 first ${head.hitText}` : `n ${head.n}`, line: head.summary, head, cells};
}

function cellView(c = {}) {
  const hit = ci(c.hit_rate_ci);
  const exp = ci(c.expectancy_r_ci);
  const ok = c.status === 'OK';
  const rate = ok && orNull(c.hit_rate, percentOf) ? `T1 before stop ${orNull(c.hit_rate, percentOf)}${hit ? ` (95% ${orNull(hit[0], percentOf)}–${orNull(hit[1], percentOf)})` : ''}` : null;
  const expectancy = ok && orNull(c.expectancy_r, signedNumber) ? `expectancy ${orNull(c.expectancy_r, signedNumber)} R after costs${exp ? ` (95% ${orNull(exp[0], signedNumber)} to ${orNull(exp[1], signedNumber)})` : ''}` : null;
  return {
    key: `${c.gate_verdict}|${c.split}`, gate: c.gate_verdict, split: c.split, n: c.n ?? 0, minN: c.min_n, ok,
    rate, expectancy, hitText: ok ? orNull(c.hit_rate, percentOf) : null, noSkill: orNull(c.no_skill_rate, percentOf), breakEven: orNull(c.break_even_after_costs, percentOf),
    summary: [rate, expectancy, `n ${c.n ?? 0}`].filter(Boolean).join(' · '),
  };
}

// T-2873 (owner 6 Nov 2026): the owner go-live button of one family x side, from the side's owner_go_live (the server's
// switch: ON only with a CERTIFIED holdout verdict, the owner's approval and no newer withdraw). Off by default; a press
// goes to POST /api/ideas/backtest/go-live/<family>/<side> (owner only; the server refuses an uncertified family).
export const GO_LIVE_PATH = '/api/ideas/backtest/go-live';
export const goLivePath = (family, side) => `${GO_LIVE_PATH}/${encodeURIComponent(family)}/${encodeURIComponent(side)}`;
export const NOT_CERTIFIED_REASON = 'Not certified yet: needs a passing backtest certificate';
const HOLD_WORDS = {WITHDRAWN: 'withdrawn by you', SUSPENDED: 'suspended by you', ROLLED_BACK: 'rolled back by you'};

/** What the go-live button of one side shows and does: state words, whether it can be pressed, why not, the confirm. */
export function goLiveView(family, side, sw, certification) {
  const on = sw?.switch === 'ON';
  const certified = sw && typeof sw === 'object' ? sw.certified === true : certification === 'CERTIFIED';
  const name = `${String(family || '').replace(/_/g, ' ').toLowerCase()} ${side || ''}`.trim();
  const hold = HOLD_WORDS[sw?.owner_hold] || null;
  if (!certified) return {on: false, canPress: false, label: 'Go live', state: 'Off', reason: NOT_CERTIFIED_REASON, action: null, confirm: null};
  if (sw?.owner_hold === 'ROLLED_BACK') return {on: false, canPress: false, label: 'Go live', state: `Off (${hold})`,
    reason: 'Rolled back: changed only from the command line', action: null, confirm: null};
  if (on) return {on: true, canPress: true, label: 'Withdraw go-live', state: 'On: approved by you', reason: null, action: 'WITHDRAW',
    confirm: `Withdraw go-live for ${name}? Its alerts stop counting as approved at once. Never an order.`};
  return {on: false, canPress: true, label: 'Go live', state: hold ? `Off (${hold})` : 'Off', reason: null, action: 'APPROVE',
    confirm: `Go live for ${name}? It passed its backtest certificate; your approval lets its alerts through the backtest check. Never an order.`};
}

export function backtestView(bt = {}, family = '') {
  if (bt?.state === 'NOT_APPLICABLE') return {state: 'NOT_APPLICABLE', short: 'Not applicable', line: plain(bt.reason).text, sides: []};
  if (!bt || !['OK', 'OLDER_VERSION', 'NONE', 'EMPTY'].includes(bt.state)) return {state: 'UNAVAILABLE', short: 'Not available', line: plain(bt?.reason || 'no answer').text, sides: []};
  const sides = (bt.sides || []).map(s => ({
    side: s.side, certification: s.certification || 'NOT_CERTIFIED', result: certWords(s.certification || 'NOT_CERTIFIED'),
    line: [`${s.trades ?? 0} modelled trades`, num(s.expectancy_rs) !== null ? `${exactMoney(num(s.expectancy_rs), {sign: true, digits: 1})} per trade after costs` : null,
      orNull(s.t1_rate, percentOf) ? `T1 ${orNull(s.t1_rate, percentOf)}` : null].filter(Boolean).join(' · '),
    goLive: goLiveView(family, s.side, s.owner_go_live, s.certification),
  }));
  return {state: bt.state, short: sides.length ? sides.map(s => `${s.side} ${s.result}`).join(' · ') : 'No backtest yet',
    line: sides.length ? (bt.state === 'OLDER_VERSION' ? 'built for an older rules version' : '') : plain(bt.reason || 'no backtest yet').text, sides};
}

export function shadowView(sh = {}) {
  const out = sh?.outcomes;
  const parts = [];
  const short = sh?.observed_state === 'UNAVAILABLE' ? 'Not available' : `${sh?.observed ?? 0} observed`;
  if (sh?.observed_state === 'UNAVAILABLE') parts.push(`observed signals: ${plain(sh.observed_reason).text}`);
  else parts.push(`${sh?.observed ?? 0} observed signals`);
  if (out && out.n) parts.push(`${out.hit_1r} of ${out.n} reached 1R before the stop${orNull(out.rate, percentOf) ? ` (${orNull(out.rate, percentOf)})` : ''}${out.note ? ` · ${out.note}` : ''}`);
  const ledger = sh?.ledger;
  let ledgerLine = null;
  if (ledger) ledgerLine = ledger.state === 'OK'
    ? `research ledger: ${ledger.candidates} candidates, ${ledger.rejected} rejected over ${ledger.sessions} sessions`
    : `research ledger: ${plain(ledger.reason).text}`;
  return {short, line: parts.join(' · '), ledgerLine};
}

export function trendView(t = {}) {
  const words = TREND_WORDS[t?.state];
  if (!words) return {state: 'INSUFFICIENT', chip: {state: 'INSUFFICIENT'}, short: 'Too few to say', line: plain(t?.reason || 'not enough data').text, basis: t?.basis || ''};
  return {state: t.state, delta: words, short: words.short, line: t.reason ? plain(t.reason).text : words.text, basis: t.basis || ''};
}

export function evidenceView(ev = {}) {
  const cls = ev?.class || {};
  const reg = ev?.registry || {};
  const counts = Object.entries(reg.counts || {});
  const classLine = cls.state === 'OK'
    ? `${cls.status === 'PUBLISHED_PRIOR' ? 'Published prior' : 'No published rule set'}${cls.class_name ? `: ${cls.class_name}` : cls.nearest_class ? ` (nearest: ${cls.nearest_class})` : ''}${cls.state === 'OK' ? ` · citations ${cls.citation_verified ? 'verified' : 'not verified'}` : ''}`
    : plain(cls.reason || 'not listed').text;
  const registryLine = reg.state === 'UNAVAILABLE' ? `settings: ${plain(reg.reason).text}`
    : counts.length ? `${counts.reduce((a, [, n]) => a + n, 0)} settings: ${counts.map(([k, n]) => `${n} ${k.replace(/_/g, ' ').toLowerCase()}`).join(', ')}` : 'no registered settings';
  const edge = ev?.measured_edge || {};
  const edgeWord = {ABOVE_CHANCE: 'above chance', AT_CHANCE: 'no edge shown (at chance)', BELOW_CHANCE: 'below chance',
    NOT_MEASURED: 'not measured yet', NOT_LISTED: 'not studied', UNAVAILABLE: 'unavailable'}[edge.verdict] || 'unavailable';
  const short = {ABOVE_CHANCE: 'Edge above chance', AT_CHANCE: 'No edge shown', BELOW_CHANCE: 'Below chance', NOT_MEASURED: 'Not measured',
    NOT_LISTED: 'Not studied'}[edge.verdict] || 'Not available';
  const basis = plain(edge.basis);
  return {short, classLine, registryLine, edgeLine: `measured edge: ${edgeWord}`, edgeTitle: plain(edge.reason).text || undefined,
    basis: basis.text, basisTitle: refsTitle(basis.refs) || undefined};
}

export function changelogView(entries = []) {
  return (entries || []).map(e => {
    const what = plain(e.what), why = plain(e.why), evidence = plain(e.evidence), approval = plain(e.approval_ref);
    const refs = [...what.refs, ...why.refs, ...evidence.refs, ...approval.refs];
    return {key: `${e.to_version}`, date: e.date, from: e.from_version || null, to: e.to_version, what: what.text,
      why: why.text, approval: approval.text, evidence: evidence.text, title: refsTitle(refs) || undefined};
  });
}

/** One card per family, in the server's order (stage, then name). */
export function registerView(body) {
  const families = Array.isArray(body?.families) ? body.families : [];
  const rows = families.map(f => {
    const reason = plain(f.stage_reason);
    return {
      id: f.family, label: plain(f.label || f.family).text, stage: f.stage, chip: stageChip(f.stage),
      stageWords: STAGE_WORDS[f.stage] || '', stageReason: reason.text,
      version: f.rule_version?.label || f.rule_version?.version || 'UNVERSIONED', hash: f.rule_version?.hash || null,
      live: liveView(f.live), backtest: backtestView(f.backtest, f.family), shadow: shadowView(f.shadow), trend: trendView(f.trend),
      evidence: evidenceView(f.evidence), changelog: changelogView(f.changelog), changelogMissing: f.changelog_state === 'MISSING',
    };
  });
  const counts = STAGE_ORDER.map(s => [s, rows.filter(r => r.stage === s).length]).filter(([, n]) => n);
  const unavailable = Object.entries(body?.sources || {}).filter(([, v]) => v === 'UNAVAILABLE').map(([k]) => k.replace(/_/g, ' '));
  return {rows, counts, unavailable, stageRule: body?.stage_rule || '', trendBasis: body?.trend_basis || '',
    minN: body?.min_n ?? null, paperLabel: body?.paper_label || 'PAPER / SIMULATED'};
}
