// Owner 22 Oct 2026: Settings lists every rule and strategy with how well it is doing and how it is being improved.
// View model for the strategy register rows the Research page's families tab receives inside its one prepared read
// (GET /api/ideas/backtest/view/families, ideas/backtest_view.py -> strategy_register.compute; the register has no route
// of its own since T-3273). MAPPING ONLY: every stage,
// interval, verdict and trend arrives from the server; this file turns them into words and formatted numbers and never
// computes a statistic. Ticket ids in server text go to tooltips (owner R-105), never into visible text.
import {plainWords, refsTitle} from '@/components/settings/model';
import {horizonText} from '@/components/backtesting/evidence-model';
import {exactMoney, fixed, percentOf, signedNumber} from '@/lib/ui-core/money.js';


// stage -> StatusChip props (one state per stage).
// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
type Chip = {state: string; label?: string};
const STAGE_CHIP: Record<string, Chip> = {
  LIVE: {state: 'LIVE'},
  UNCALIBRATED: {state: 'UNCALIBRATED'},
  SHADOW: {state: 'SHADOW'},
  RESEARCH: {state: 'RESEARCH'},
  PAPER: {state: 'RESEARCH', label: 'ON PAPER'},   // T-3075: a forward paper trial
  OFF: {state: 'OFF'},
};
export const STAGE_WORDS: Record<string, string> = {
  LIVE: 'reaches the inbox with a certified backtest',
  UNCALIBRATED: 'reaches the inbox, not certified yet',
  SHADOW: 'watched only, never an inbox item',
  RESEARCH: 'research, not evaluated live',
  PAPER: 'tested on paper: nothing to approve, never Ready to take',
  OFF: 'switched off',
};
/** T-2532: a stage in a few words (the card's glance row; STAGE_WORDS and the server's reason are its sentence). */
export const STAGE_SHORT: Record<string, string> = {LIVE: 'Live, certified', UNCALIBRATED: 'Live, not certified', SHADOW: 'Watched only', RESEARCH: 'Research', PAPER: 'On paper', OFF: 'Off'};
const TREND_WORDS: Record<string, {text: string; short: string; direction: string}> = {
  IMPROVING: {text: 'better than the previous rules', short: 'Better', direction: 'up'},
  DEGRADING: {text: 'worse than the previous rules', short: 'Worse', direction: 'down'},
  FLAT: {text: 'no measurable change', short: 'No change', direction: 'flat'},
};
// T-2532: a backtest side's test result in words (never the code)
const CERT_WORDS: Record<string, string> = {CERTIFIED: 'passed', NOT_CERTIFIED: 'not passed', REJECTED: 'failed holdout', FAILED: 'failed'};
const certWords = (c: unknown): string => CERT_WORDS[c as string] || String(c || 'not known').replace(/_/g, ' ').toLowerCase();

// T-3042 (owner 5 Nov 16:10: no shadow mode): the server's stage word in its reason and change notes reads in the current
// plain words on every screen; the stage code itself stays the data's.
const plain = (text: unknown): Served => {
  const words = plainWords(text ?? '');
  return {...words, text: String(words.text).replace(/ [(]SHADOW[)]/g, '').replace(/SHADOW/g, 'watched only')};
};
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);
/** A shared format (lib/ui-core/money.js) of a value, or null when it is missing (the line is then left out). */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const orNull = (v: unknown, format: (value: any) => string): string | null => (num(v) === null ? null : format(v));
const ci = (pair: unknown): unknown[] | null => (Array.isArray(pair) && pair.length === 2 && pair.every(x => num(x) !== null) ? pair : null);

export function stageChip(stage: unknown): Chip {
  return STAGE_CHIP[stage as string] || {state: 'UNAVAILABLE', label: stage ? String(stage) : undefined};
}

/** Live paper results of the current rule version: a scored headline, INSUFFICIENT with its n, or the reason. `short` =
 *  the glance row's answer (T-2532), `line` its sentence. */
export function liveView(live: Served = {}): Served {
  const state = live?.state;
  if (state === 'NOT_APPLICABLE') return {chip: {state: 'SHADOW', label: 'NO LIVE RESULT'}, short: 'No live result', line: plain(live.reason).text, cells: []};
  if (state !== 'OK' && state !== 'INSUFFICIENT') return {chip: {state: 'UNAVAILABLE'}, short: 'Not available', line: plain(live?.reason || 'no answer').text, cells: []};
  const cells = (live.cells || []).map(cellView);
  const head: Served | null = live.headline ? cellView(live.headline) : null;
  if (state === 'INSUFFICIENT') {
    const n = head?.n ?? 0;
    const need = head?.minN ?? live.min_n;
    return {chip: {state: 'INSUFFICIENT'}, short: head ? `${n} of ${need ?? '?'} decided` : 'Too few', line: head ? `${n} decided of ${need ?? 'the minimum'} needed: no rate shown yet` : plain(live.reason).text, cells};
  }
  return {chip: {state: 'LIVE', label: 'SCORED'}, short: (head as Served).hitText ? `T1 first ${(head as Served).hitText}` : `n ${(head as Served).n}`, line: (head as Served).summary, head, cells};
}

function cellView(c: Served = {}): Served {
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
export const goLivePath = (family: string, side: string): string => `${GO_LIVE_PATH}/${encodeURIComponent(family)}/${encodeURIComponent(side)}`;
export const NOT_CERTIFIED_REASON = 'Not certified yet: needs a passing backtest certificate';
const HOLD_WORDS: Record<string, string> = {WITHDRAWN: 'withdrawn by you', SUSPENDED: 'suspended by you', ROLLED_BACK: 'rolled back by you'};

/** What the go-live button of one side shows and does: state words, whether it can be pressed, why not, the confirm. */
export function goLiveView(family: unknown, side: unknown, sw: Served | null | undefined, certification: unknown): Served {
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

export function backtestView(bt: Served = {}, family: unknown = ''): Served {
  if (bt?.state === 'NOT_APPLICABLE') return {state: 'NOT_APPLICABLE', short: 'Not in the nightly backtest', line: plain(bt.reason).text, sides: []};
  if (!bt || !['OK', 'OLDER_VERSION', 'RECENT_ONLY', 'NONE', 'EMPTY'].includes(bt.state)) return {state: 'UNAVAILABLE', short: 'Not available', line: plain(bt?.reason || 'no answer').text, sides: []};
  const sides = (bt.sides || []).map((s: Served) => ({
    side: s.side, basis: s.basis || 'LONG_RUN', trades: num(s.trades), perTrade: num(s.expectancy_rs), sessions: num(s.sessions), minimum: s.minimum || null,
    from: s.from_session || null, to: s.to_session || null, modelledBound: Boolean(s.upper_bound),
    certification: s.certification || 'NOT_CERTIFIED', result: certWords(s.certification || 'NOT_CERTIFIED'),
    line: [`${s.trades ?? 0} modelled trades`, num(s.expectancy_rs) !== null ? `${exactMoney(num(s.expectancy_rs), {sign: true, digits: 1})} per trade after costs` : null,
      orNull(s.t1_rate, percentOf) ? `T1 ${orNull(s.t1_rate, percentOf)}` : null].filter(Boolean).join(' · '),
    goLive: goLiveView(family, s.side, s.owner_go_live, s.certification),
  }));
  // T-2874: how long its backtest trades are held (the server's horizon, config), also before any backtest result
  return {hold: horizonText(bt.horizon), state: bt.state, short: bt.state === 'RECENT_ONLY' ? 'Recent sessions only' : sides.length ? sides.map((s: Served) => `${s.side} ${s.result}`).join(' · ') : 'No backtest yet',
    line: sides.length ? (bt.state === 'OLDER_VERSION' ? 'built for an older rules version' : '') : plain(bt.reason || 'no backtest yet').text, sides};
}

export function shadowView(sh: Served = {}): Served {
  const out = sh?.outcomes;
  const parts: string[] = [];
  const short = sh?.observed_state === 'UNAVAILABLE' ? 'Not available' : `${sh?.observed ?? 0} observed`;
  if (sh?.observed_state === 'UNAVAILABLE') parts.push(`observed signals: ${plain(sh.observed_reason).text}`);
  else parts.push(`${sh?.observed ?? 0} observed signals`);
  if (out && out.n) parts.push(`${out.hit_1r} of ${out.n} reached 1R before the stop${orNull(out.rate, percentOf) ? ` (${orNull(out.rate, percentOf)})` : ''}${out.note ? ` · ${out.note}` : ''}`);
  const ledger = sh?.ledger;
  let ledgerLine: string | null = null;
  if (ledger) ledgerLine = ledger.state === 'OK'
    ? `research ledger: ${ledger.candidates} candidates, ${ledger.rejected} rejected over ${ledger.sessions} sessions`
    : `research ledger: ${plain(ledger.reason).text}`;
  return {short, line: parts.join(' · '), ledgerLine};
}

export function trendView(t: Served = {}): Served {
  const words = TREND_WORDS[t?.state];
  if (!words) return {state: 'INSUFFICIENT', chip: {state: 'INSUFFICIENT'}, short: 'Too few to say', line: plain(t?.reason || 'not enough data').text, basis: t?.basis || ''};
  return {state: t.state, delta: words, short: words.short, line: t.reason ? plain(t.reason).text : words.text, basis: t.basis || ''};
}

export function evidenceView(ev: Served = {}): Served {
  const cls = ev?.class || {};
  const reg = ev?.registry || {};
  const counts = Object.entries((reg.counts || {}) as Record<string, number>);
  const classLine = cls.state === 'OK'
    ? `${cls.status === 'PUBLISHED_PRIOR' ? 'Published prior' : 'No published rule set'}${cls.class_name ? `: ${cls.class_name}` : cls.nearest_class ? ` (nearest: ${cls.nearest_class})` : ''}${cls.state === 'OK' ? ` · citations ${cls.citation_verified ? 'verified' : 'not verified'}` : ''}`
    : plain(cls.reason || 'not listed').text;
  const registryLine = reg.state === 'UNAVAILABLE' ? `settings: ${plain(reg.reason).text}`
    : counts.length ? `${counts.reduce((a, [, n]) => a + n, 0)} settings: ${counts.map(([k, n]) => `${n} ${k.replace(/_/g, ' ').toLowerCase()}`).join(', ')}` : 'no registered settings';
  const edge = ev?.measured_edge || {};
  const edgeWord = ({ABOVE_CHANCE: 'above chance', AT_CHANCE: 'no edge shown (at chance)', BELOW_CHANCE: 'below chance',
    NOT_MEASURED: 'not measured yet', NOT_LISTED: 'not studied', UNAVAILABLE: 'unavailable'} as Record<string, string>)[edge.verdict] || 'unavailable';
  const short = ({ABOVE_CHANCE: 'Edge above chance', AT_CHANCE: 'No edge shown', BELOW_CHANCE: 'Below chance', NOT_MEASURED: 'Not measured',
    NOT_LISTED: 'Not studied'} as Record<string, string>)[edge.verdict] || 'Not available';
  const basis = plain(edge.basis);
  return {short, classLine, registryLine, edgeLine: `measured edge: ${edgeWord}`, edgeTitle: plain(edge.reason).text || undefined,
    basis: basis.text, basisTitle: refsTitle(basis.refs) || undefined};
}

export function changelogView(entries: Served[] = []): Served[] {
  return (entries || []).map((e: Served) => {
    const what = plain(e.what), why = plain(e.why), evidence = plain(e.evidence), approval = plain(e.approval_ref);
    const refs = [...what.refs, ...why.refs, ...evidence.refs, ...approval.refs];
    return {key: `${e.to_version}`, date: e.date, from: e.from_version || null, to: e.to_version, what: what.text,
      why: why.text, approval: approval.text, evidence: evidence.text, title: refsTitle(refs) || undefined};
  });
}

// T-3100 (owner 6 Nov 2026: "why many says not tested and watch only"): the card's chip says what was tested, from the
// server's test_status (ideas/strategy_register.py test_status). The old chip was the stage's word: "NOT YET TESTED" on
// every card that reaches the inbox without a certificate, even with thousands of modelled trades.
const STATUS_CHIP: Record<string, Chip> = {
  RECENT_ONLY: {state: 'UNCALIBRATED', label: 'RECENT SESSIONS ONLY'},
  WAITING_REBUILD: {state: 'UNCALIBRATED', label: 'WAITING FOR THE REBUILD'},
  NO_TRADES: {state: 'UNCALIBRATED', label: 'TESTED, NO TRADES'},
  NO_ENGINE: {state: 'UNCALIBRATED', label: 'CANNOT BE TESTED YET'},
  WATCHED_ONLY: {state: 'SHADOW'},
  SWITCHED_OFF: {state: 'OFF'},
  PROVEN_ON_PAPER: {state: 'SHADOW', label: 'PROVEN ON PAPER: YOUR REVIEW'},   // T-3075: the next step is the owner's
};
function statusChip(status: Served | null, backtest: Served, stage: unknown): Chip {
  if (status?.state === 'LONG_RUN') {
    if (backtest.sides.some((s: Served) => s.certification === 'CERTIFIED')) return {state: 'APPROVED', label: 'PASSED'};
    return {state: 'UNCALIBRATED', label: backtest.state === 'OLDER_VERSION' ? 'TESTED ON OLDER RULES' : 'TESTED, NOT PASSED'};
  }
  return STATUS_CHIP[status?.state] || stageChip(stage);
}

const perTrade = (s: Served): string => (s.perTrade === null ? `${s.side} unknown` : `${s.side} ${exactMoney(s.perTrade, {sign: true, digits: 0})} a trade`);
const yearOf = (d: unknown): string => String(d || '').slice(0, 4);

/** What a trader reads first: the result and its sample, from the backtest sides or, for a watched rule, its live record. */
export function resultView(backtest: Served, shadow: Served | null | undefined): Served {
  const {sides} = backtest;
  if (sides.length) {
    const recent = sides.some((s: Served) => s.basis === 'RECENT_ONLY');
    const least = sides.find((s: Served) => s.minimum)?.minimum;
    const bound = sides.some((s: Served) => s.modelledBound) ? ' Modelled option prices: an upper bound.' : '';
    return {result: sides.map(perTrade).join(' · '), resultWhy: `Backtest result after costs: ${sides.map(perTrade).join(', ')}.${bound}`,
      sample: sides.map((s: Served) => `${fixed(s.trades ?? 0, 0)} trades${recent ? ` · ${s.sessions ?? 0} days` : ''}`).join(' · '),
      sampleWhy: recent ? `Recent sessions only${least ? `; the certification minimum is ${least.min_trades} trades over ${least.min_sessions} sessions` : ''}.`
        : `Modelled trades on the development sessions${sides[0].from ? `, ${yearOf(sides[0].from)} to ${yearOf(sides[0].to)}` : ''}.`};
  }
  const out = shadow?.outcomes;
  if (out?.n) return {result: `1R first ${orNull(out.rate, percentOf) ?? `${out.hit_1r} of ${out.n}`}`, resultWhy: `${out.hit_1r} of ${out.n} watched signals reached 1R before the stop. Live record, not a backtest.`,
    sample: `${out.n} of ${shadow?.observed ?? 0} scored`, sampleWhy: `${shadow?.observed ?? 0} signals watched live, ${out.n} with a scored outcome.`};
  return {result: 'No result yet', resultWhy: 'No backtest result and no scored live record yet.', sample: `${shadow?.observed ?? 0} watched`, sampleWhy: `${shadow?.observed ?? 0} signals watched live.`};
}

/** One card per family, in the server's order (stage, then name). */
export function registerView(body: Served | null | undefined): Served {
  const families = Array.isArray(body?.families) ? body.families : [];
  const rows = families.map((f: Served) => {
    const reason = plain(f.stage_reason);
    const backtest = backtestView(f.backtest, f.family);
    const status = f.test_status || null;
    return {
      id: f.family, label: plain(f.label || f.family).text, stage: f.stage, chip: statusChip(status, backtest, f.stage),
      status: status ? {short: status.short, why: status.why, next: status.next, nextShort: status.next_short, owner: status.owner || null} : null,
      ...resultView(backtest, f.shadow),
      stageWords: STAGE_WORDS[f.stage] || '', stageReason: reason.text,
      version: f.rule_version?.label || f.rule_version?.version || 'UNVERSIONED', hash: f.rule_version?.hash || null,
      live: liveView(f.live), backtest, shadow: shadowView(f.shadow), trend: trendView(f.trend),
      evidence: evidenceView(f.evidence), changelog: changelogView(f.changelog), changelogMissing: f.changelog_state === 'MISSING',
    };
  });
  // T-3100: the strip counts what the cards' chips say, in the stage order of the server's rows
  const counts = [...rows.reduce((m: Map<string, [string, number, Chip]>, r: Served) => { const k = r.chip.label || r.chip.state; m.set(k, [k, (m.get(k)?.[1] || 0) + 1, r.chip]); return m; }, new Map<string, [string, number, Chip]>()).values()];
  const unavailable = Object.entries(body?.sources || {}).filter(([, v]) => v === 'UNAVAILABLE').map(([k]) => k.replace(/_/g, ' '));
  return {rows, counts, unavailable, stageRule: body?.stage_rule || '', trendBasis: body?.trend_basis || '',
    minN: body?.min_n ?? null, paperLabel: body?.paper_label || 'PAPER / SIMULATED'};
}
