"use strict";
// T-2288: the Desk formatters the list's row model (desk-rows.js) needs, split out of desk-format.js the way T-1724 split
// fmt-core.js, so the Charts page (components/chart/desk-list.js -> desk-rows.js) no longer downloads the whole Desk
// formatting file (plain-words layer, copy helper, backtest stats, AI chip, served-session walk) for these helpers.
// desk-format.js reads these bindings from here (never a copy) and re-exports them, so its API is unchanged. Pure
// functions only: no DOM, fetch or storage. Decision support only: nothing here sizes, approves or orders anything.
(function () {
  const {coarseDuration} = require('../ui-core/age.js');   // T-1524: the ONE age rule of web and Desk
  const {num, dateOf, price} = require('./fmt-core.js');   // T-1724
  // Age labels: "45 s", "2 min", "1 h 57 min"; after 24 h, the source's IST date. T-1524: the web's own ageLabel
  // (lib/ist-format.js), no second copy; whole minutes floored like lib/ui-core/age.js.
  const {ageLabel, istClock} = require('../ist-format.js');
  const {sentenceMoney} = require('../ui-core/money.js');   // T-2507: the shared rupee format (whole rupees, true minus)   // T-2507: the one HH:MM (IST) of the app
  // T-389 performance: the formatters are built once (Intl objects are costly to create). Same locales and options as
  // the toLocale*String calls they replace, so the output is identical (ECMA-402: toLocaleString = Intl.*Format.format).
  const NF_WHOLE = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 0});
  const DT_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'});
  // T-960 (gate fix, 17 Oct): the day has no leading zero ("8 Oct"), the same as the client's one IST format
  // (lib/ist-format.js istDate: "5 Oct"), so the Desk and the app print one date and ageLabel matches the client after 24 h.
  const DT_DDMON = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'});
  const wholeText = v => NF_WHOLE.format(v);   // a whole number in Indian grouping ("1,20,000"); desk-format's lot words
  const words = s => String(s || '').replaceAll('_', ' ');
  // T-254: one date/time vocabulary (IST). HH:MM today, "5 Oct 11:35" on another day; never a bare time that could
  // belong to two sessions (FT-18).
  // T-1607 (gate: Desk render median over its 4 ms budget): the IST day of a timestamp was formatted afresh for every row
  // on every render (Intl format ~ 20 us each; istClock, expiryFacts and stampAt were a quarter of a render). The same
  // instant always has the same IST day, so the answers are kept (bounded); output unchanged.
  const DAY_MEMO = new Map();
  const dayOfMs = ms => {
    let v = DAY_MEMO.get(ms);
    if (v === undefined) { if (DAY_MEMO.size > 4000) DAY_MEMO.clear(); v = DT_DAY.format(new Date(ms)); DAY_MEMO.set(ms, v); }
    return v;
  };
  const istDay = iso => { const date = dateOf(iso); return date ? dayOfMs(date.getTime()) : ''; };
  const todayIst = nowMs => dayOfMs(num(nowMs) ? nowMs : Date.now());
  // T-802: "today" comes from the caller's clock when it has one (the desk model's opts.now), else the wall clock.
  const stampAt = (iso, nowMs) => {
    if (!dateOf(iso)) return '—';
    return istDay(iso) === todayIst(nowMs) ? istClock(iso)
      : `${DT_DDMON.format(dateOf(iso))} ${istClock(iso)}`;
  };
  const tsOf = iso => Date.parse(iso) || 0;
  // User 5 Oct: names as Zerodha Kite shows them.
  const kiteName = c => (c && (c.display_name || c.label)) || '';
  const kiteExpiry = iso => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
    if (!m) return null;
    const day = Number(m[3]);
    const suffix = day % 100 >= 11 && day % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[day % 10] || 'th');
    return `${day}${suffix} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]}`;
  };
  // Queue classification (mirrors monitor.queue_kind on the server; the replay queue comes straight from /inbox).
  const LIFECYCLE_RE = /(TARGET(?:_\d+)?_HIT|STOP_HIT|TRAILING|TRAIL_|EXPIRED|INVALID|STOP_MOVED|STOP_TRAIL)/;
  const queueKind = item => {
    const type = String(item.payload?.event_type || '');
    if (item.category === 'INDEX_PLAN' || item.category === 'WATCHLIST' || type === 'WATCHLIST') return 'watch';
    return LIFECYCLE_RE.test(type) ? 'lifecycle' : 'entry';
  };
  const itemTimeIso = item => item.event_at || item.received_at;
  // Contract lot size straight from the payload (contract.lot_size / lot_size / the quote block's lot size); never assumed.
  const lotOf = (...cands) => { for (const v of cands) { const n = Number(v); if (Number.isFinite(n) && n > 0) return n; } return null; };
  // T-181 / T-198 / T-363 (S-013): the REAL risk-gate verdict. PASS only when every check ran; any unavailable check makes
  // it UNAVAILABLE (incomplete), never green. BLOCKED when a check failed.
  function gateVerdict(g) {
    const checks = g.checks || [];
    // T-852 (owner 16 Oct: "all the ideas to approve are either blocked or unavailable"): a check the server marks
    // non_blocking (risk.yaml idea_gate.non_blocking_checks: historical_expectancy, risk_reward) never decides the
    // verdict there, so it never turns a PASS card into UNAVAILABLE here (it stays on the card as information)
    const unavailable = checks.filter(c => c.status === 'UNAVAILABLE' && !c.non_blocking).length;
    const ran = checks.filter(c => c.status === 'PASS' || c.status === 'FAIL').length;
    if (g.verdict === 'BLOCK') return {text: 'BLOCKED', cls: 'block', unavailable, ran, total: checks.length};
    if (unavailable || g.verdict === 'UNAVAILABLE') return {text: 'UNAVAILABLE', cls: 'na', unavailable, ran, total: checks.length};
    if (g.verdict === 'PASS') return {text: 'PASS', cls: 'pass', unavailable, ran, total: checks.length};
    return {text: String(g.verdict || 'UNAVAILABLE'), cls: 'na', unavailable, ran, total: checks.length};
  }
  const gateValue = (v, unit) => v == null ? '—' : unit === 'rupees' ? sentenceMoney(v) : unit === 'percent' ? `${v}%`
    : unit === 'ratio' && typeof v === 'number' ? v.toFixed(2) : `${typeof v === 'number' ? v.toLocaleString('en-IN') : v}${unit && unit !== 'IST' ? ` ${unit}` : ''}`;
  // T-278 / T-318 / T-335: server blockers (blocked_by LIQUIDITY_NO_QUOTE / INVALID_LEVELS); no override. Since the owner
  // decision of 22 Oct 2026 the server no longer sends LIQUIDITY_THIN (a THIN quote is a gate BLOCK approvable with a
  // written reason); the 'Quote too thin' text stays only for the desk fixtures that still use it (follow-up ticket).
  function approveBlockReason(item) {
    const codes = Array.isArray(item.blocked_by) ? item.blocked_by.filter(Boolean) : [];
    if (!codes.length) return '';
    return codes.map(code => {
      if (code === 'INVALID_LEVELS') return `Invalid levels${item.levels_issue ? `: ${words(item.levels_issue).toLowerCase()}` : ''} (stop below entry below Target 1 for a buy)`;
      if (code.startsWith('LIQUIDITY_')) {
        const why = (item.liquidity?.reasons || []).filter(Boolean).join('; ');
        return `${code === 'LIQUIDITY_NO_QUOTE' ? 'No usable live quote' : 'Quote too thin'}${why ? `: ${why}` : ''}`;
      }
      return words(code).toLowerCase();
    }).join(' · ');
  }
  // T-1445 / T-1524: a stale value's age in whole minutes ("STALE · 3 min"), the web's ageChip words
  const staleAge = seconds => (num(seconds) ? `STALE · ${coarseDuration(seconds)}` : 'STALE');
  const leftText = iso => {
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return 'no lapse time';
    const mins = Math.round((t - Date.now()) / 60000);
    return mins > 0 ? `lapses ${istClock(iso)} · ${mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins} min`} left` : `lapses ${istClock(iso)} · due now`;
  };
  // T-652 (user 10 Oct: "buy sell options are coming together"): the side an idea is TRADED on. Every option idea the
  // engine posts is a long option (T-049: buy CE = bullish, buy PE = bearish; orchestrator/ideas/service.py); its payload
  // side "SELL" means a bearish long PE, never option writing. An option is SELL only on an explicit short marker
  // (short = true: a short option position, quantity < 0, or an option-selling idea); a stock idea keeps its own side
  // (SELL = a cash short). Used for the entry direction, the P&L sign and every side label on the desk.
  const OPTION_TYPE = ot => (/^(CE|PE)$/.test(String(ot || '').toUpperCase()) ? String(ot).toUpperCase() : '');
  function tradeSide({side, option, optionType, short} = {}) {
    if (option || OPTION_TYPE(optionType)) return short ? 'SELL' : 'BUY';
    return String(side || '').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
  }
  /** The side label of an idea (cards, lanes, case header, AI text); same words as ideas-view.js cardSummary. */
  function sideLabel({side, option, optionType, short} = {}) {
    const ot = OPTION_TYPE(optionType);
    if (option || ot) {
      if (short) return ot ? `SELL ${ot} · option selling` : 'SELL option · option selling';
      return ot ? `BUY ${ot} · ${ot === 'PE' ? 'bearish' : 'bullish'}` : 'BUY option · type unavailable';
    }
    return tradeSide({side}) === 'SELL' ? 'SELL · stock idea' : 'BUY · stock';
  }
  // T-1525: the Tracker builds a closed leg's rule review once (trade_tracker/personal_trades.py closed_rule_review:
  // review.checks [{id, label, status KEPT | BROKEN | N/A | UNAVAILABLE, detail}], verdict, learn); the Desk renders it
  // here, never re-judges a rule. A record without it (an older Tracker) says so: no check is guessed.
  const REVIEW_STATUS_WORD = Object.freeze({KEPT: 'kept', BROKEN: 'broken', 'N/A': 'N/A', UNAVAILABLE: 'UNAVAILABLE'});
  const REVIEW_BADGE = Object.freeze({RULES_BROKEN: {text: 'RULES BROKEN', tone: 'act'}, PARTLY_CHECKED: {text: 'PARTLY CHECKED', tone: 'mute'},
    RULES_KEPT: {text: 'RULES KEPT', tone: 'info'}, MISSING: {text: 'NOT REVIEWED', tone: 'mute'},
    NOT_A_TRADE: {text: 'SOLD FROM HOLDINGS', tone: 'mute'}});   // T-2389: a sale from holdings has no trade rules
  function reviewLines(review) {
    const checks = review && Array.isArray(review.checks) ? review.checks : null;
    if (!checks) {
      return {available: false, lines: [{k: 'Rule review', v: 'UNAVAILABLE: the Tracker sent no rule review for this leg', tone: 'act'}],
        broken: [], unchecked: [], toLearn: 'Rule review UNAVAILABLE.', badge: REVIEW_BADGE.MISSING};
    }
    const broken = checks.filter(c => c.status === 'BROKEN'), unchecked = checks.filter(c => c.status === 'UNAVAILABLE');
    const lines = checks.map(c => ({k: c.label, v: `${REVIEW_STATUS_WORD[c.status] || c.status}: ${c.detail}`,
      tone: c.status === 'BROKEN' ? 'crit' : c.status === 'KEPT' ? 'ok' : ''}));
    lines.push({k: 'Rules broken', v: broken.length ? broken.map(c => c.label).join(', ') : `none${unchecked.length ? ` (${unchecked.length} not checked: UNAVAILABLE)` : ''}`, tone: broken.length ? 'crit' : ''});
    lines.push({k: 'To learn', v: review.learn || '—', tone: broken.length ? 'act' : ''});
    return {available: true, lines, broken: broken.map(c => c.id), unchecked: unchecked.map(c => c.id), toLearn: review.learn || '',
      badge: REVIEW_BADGE[review.verdict] || REVIEW_BADGE.MISSING};
  }
  // T-935 (FT-42): a T1 rate is shown only from enough trades. The floor is the stats block's own replay_lab baseline
  // (baseline.min_n / baseline.sufficient = config/validation.yaml reporting.min_n, "every T1 rate shown to a user");
  // a block without that baseline (the list summary leaves it out) uses the desk's existing FT-42 floor, the one the
  // backtest-gate line in ideas-view.js applies. Below it: "too few trades to judge (n=N)", the count kept visible.
  // T-2887: here (not desk-format.js) so the row model's Past results chip and held line read the same rule.
  const BT_FT42_MIN_N = 20;
  const btTooFew = s => {
    const base = s && s.baseline && typeof s.baseline === 'object' ? s.baseline : null;
    if (base && typeof base.sufficient === 'boolean') return !base.sufficient;
    return s.n < (base && num(base.min_n) ? base.min_n : BT_FT42_MIN_N);
  };
  const MIA_FMT_DESK_CORE = Object.freeze({num, dateOf, price, istClock, wholeText, words, istDay, todayIst, stampAt, tsOf,
    kiteName, kiteExpiry, LIFECYCLE_RE, queueKind, itemTimeIso, lotOf, gateVerdict, gateValue, approveBlockReason, ageLabel, coarseDuration,
    staleAge, leftText, tradeSide, sideLabel, reviewLines, btTooFew});
  module.exports = MIA_FMT_DESK_CORE;
})();
