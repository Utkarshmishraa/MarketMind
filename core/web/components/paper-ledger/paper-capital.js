// Owner 19 Nov 2026 ("how much money is being used for paper trading? start with 1, 2, 3, 4, 5 lakh; initially, when
// automated trading starts, I will start with 1 lakh"): the words and figures of the paper-capital card, pure, from
// GET /api/ideas/paper-capital (ideas/paper_capital.py: the stored paper ledger replayed on each capital). Formatting
// only: every figure and every skip reason comes from the server. PAPER / SIMULATED.
import {sentenceMoney, signedNumber, fixed} from '@/lib/ui-core/money.js';
import {familyName} from '@/components/backtesting/model.js';
import {istDateWeekday} from '@/lib/ist-format';

export const CAPITAL_TITLE = 'What the last 25 sessions would have done with 1 to 5 lakh';
export const CAPITAL_HELP = 'Paper ideas replayed in time order on each capital · costs included · not an order';
export const PAPER_CAPITAL_LABEL = 'Simulated · paper · costs included';

const day = iso => (iso ? istDateWeekday(`${iso}T12:00:00+05:30`) || iso : '');
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const amountText = v => (isNum(v) ? sentenceMoney(v, {sign: true}) : '—');
const changeText = v => (isNum(v) ? signedNumber(v, 1, '%') : '—');
const plainPct = v => (isNum(v) ? `${fixed(v, 1)}%` : '—');
const tone = v => (!isNum(v) || v === 0 ? undefined : v > 0 ? 'gain' : 'loss');

/** 100000 -> "1 lakh", 250000 -> "2.5 lakh". */
export const capitalLabel = rupees => (isNum(rupees) ? `${Number((rupees / 1e5).toFixed(2))} lakh` : '—');

const skipText = (skipped = {}, reasons = {}) => Object.entries(skipped).filter(([, n]) => n > 0)
  .sort((a, b) => b[1] - a[1]).map(([code, n]) => `${n} ${reasons[code] || 'skipped'}`);

/** The selector's choices: the served capitals, the chosen one marked. */
export const capitalChoices = (body, chosen) => (Array.isArray(body?.scenario_rupees) ? body.scenario_rupees : [])
  .map(rupees => ({rupees, label: capitalLabel(rupees), pressed: rupees === chosen}));

function block(b) {
  const hasEntries = isNum(b.taken) && b.taken > 0;
  const hasWins = hasEntries && isNum(b.wins) && b.wins >= 0 && b.wins <= b.taken;
  return {taken: b.taken ?? 0, ideas: b.ideas ?? 0, perSession: isNum(b.taken_per_session) ? fixed(b.taken_per_session, 1) : '—',
    net: amountText(b.net_rupees), netTone: tone(b.net_rupees), ret: changeText(b.return_pct), fall: plainPct(b.max_drawdown_pct),
    winRate: hasWins ? plainPct(100 * b.wins / b.taken) : '—',
    winSample: hasWins ? `${b.wins} of ${b.taken} paper entries` : '',
    meanNet: hasEntries && isNum(b.net_rupees) ? amountText(b.net_rupees / b.taken) : '—',
    worst: b.worst_day ? `${amountText(b.worst_day.rupees)} (${changeText(b.worst_day.pct)}) on ${day(b.worst_day.session)}` : 'no losing day',
    month: amountText(b.net_rupees_per_month)};
}

/** One row per capital: by the risk rule (lots from the risk budget) and, apart, one lot of every idea. */
export function scenarioRows(body) {
  const reasons = body?.reasons || {};
  return (Array.isArray(body?.scenarios) ? body.scenarios : []).map(s => ({
    key: String(s.capital_rupees), label: capitalLabel(s.capital_rupees), budget: amountText(s.risk_budget_rupees).replace('+', ''),
    risk: {...block(s.risk_budget), skips: skipText(s.risk_budget?.skipped, reasons)},
    oneLot: {...block(s.one_lot_each), skips: skipText(s.one_lot_each?.skipped, reasons)}}));
}

/** The chosen capital's families (idea types), best first, with what was taken and what was not and why. */
export function familyRows(body) {
  const names = body?.family_names || {};
  const reasons = body?.reasons || {};
  return (Array.isArray(body?.families) ? body.families : []).map(f => ({
    key: f.family, title: names[f.family] || familyName(f.family), ideas: f.ideas, taken: f.taken,
    winRate: block(f).winRate,
    lots: [f.lots ? `${f.lots} lot${f.lots === 1 ? '' : 's'}` : '', f.shares ? `${f.shares} shares` : ''].filter(Boolean).join(' · ') || 'none',
    net: amountText(f.net_rupees), tone: tone(f.net_rupees), ret: changeText(f.return_pct), fall: plainPct(f.max_drawdown_pct),
    worst: f.worst_day ? `${amountText(f.worst_day.rupees)} on ${day(f.worst_day.session)}` : '—', skips: skipText(f.skipped, reasons)}));
}

/** The instruments table: what one lot costs and risks against the risk budget, and where it first fits. */
export function instrumentRows(body, capital) {
  const key = String(Math.round(capital || 0));
  return (Array.isArray(body?.instruments) ? body.instruments : []).map(i => ({
    key: i.symbol, name: i.symbol, ideas: i.ideas, lot: isNum(i.lot_size) ? `${i.lot_size} per lot` : '—',
    lotCheck: i.lot_check === 'differs' ? `The lot list says ${i.catalogue_lot}: check it` : '',
    cost: amountText(i.one_lot_cost_rupees).replace('+', ''), risk: amountText(i.one_lot_risk_rupees).replace('+', ''),
    needs: amountText(i.capital_for_one_lot_rupees).replace('+', ''), passes: i.pass_by_capital?.[key] ?? 0}));
}

/** Everything the card shows, from one served body. `null` body: the card shows its loading or error state. */
export function capitalView(body) {
  if (!body || body.status !== 'OK') return null;
  const rules = body.rules || {};
  const total = {...block({...body.total, ...(body.scenarios?.find(s => s.capital_rupees === body.capital_rupees)?.risk_budget || {})}),
    skips: skipText(body.total?.skipped, body.reasons || {})};
  return {
    capital: body.capital_rupees, capitalText: capitalLabel(body.capital_rupees), rows: scenarioRows(body), families: familyRows(body),
    instruments: instrumentRows(body, body.capital_rupees), total, budget: amountText(rules.risk_budget_rupees).replace('+', ''), tooBig: body.total?.skipped?.NOT_AFFORDABLE_RISK || 0,
    window: body.sessions ? `${body.sessions.count} sessions, ${day(body.sessions.from)} to ${day(body.sessions.to)}` : '',
    rules: [`Risk per trade ${plainPct(rules.risk_per_trade_pct)} of the capital = ${amountText(rules.risk_budget_rupees).replace('+', '')}`,
      "Lots = risk budget over one lot's stop risk, rounded down",
      `Most risk open at once ${plainPct(rules.heat_cap_pct)} · daily loss limit ${plainPct(rules.daily_loss_limit_pct)} (not calibrated: no exchange or broker figure)`],
    note: body.note, slippage: body.slippage, label: PAPER_CAPITAL_LABEL};
}
