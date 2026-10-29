"use strict";
// T-1833 (split of desk-model.js along its seams, behaviour-neutral): the Desk's day, carry and context facts - the
// overnight carry facts, the daily summary and its counting basis, the NIFTY context card, the loss-pattern banner, the
// chase / weak-entry / guard warnings and the Day Review view. Pure (the caller passes now); desk-model.js re-exports
// these names in its one api, so its callers are unchanged.
(function () {
  const F = require('./desk-format.js');
  const {num, price, words, hhmm, tsOf, istDay} = F;
  const R = require('./desk-rows.js');
  const {marketClosed, HHMM_RE, dayLabel, ageText} = R;

  // ── 8 Oct 2026 (user: overnight carry ALLOWED for option and paper ideas; DECISION-LEDGER NOTE 8 Oct) ───────────────────
  // Carried option idea = an OPTION idea opened in an earlier IST session that is still open (entered, not closed). It shows:
  // the overnight gap warning; a weekend / NSE-holiday warning when the next session is after one; and the trading days left
  // to expiry (sessions after today up to and including the expiry day, the convention of orchestrator/option_guide.py
  // trading_days_between), highlighted at 2 or fewer. Days = the server schedule reader's answers (the config/context read's
  // schedule.session_days.days, desk-format.js servedSession; time-awareness G10 #3: was GET /desk/day-policy's holiday list
  // with its own weekday rule, so the Muhurat session Sun 8 Nov was missing: a Fri 6 Nov carry said "Next session Mon 9 Nov").
  // A missing answer or a day it does not cover says UNKNOWN, never a guess. Pure (the caller passes now).
  // T-1760: the ONE ended list, shared with the decisions service's carry view (mia/config/idea_carry.json)
  const CARRY_ENDED = new Set(require('../../../config/idea_carry.json').ended);
  const CARRY_NOT_ENTERED = new Set(['PENDING', 'WATCH_ONLY', 'APPROACHING', 'WATCH', 'NOT_ENTERED']);
  const GAP_TEXT = 'Carried overnight: the price can open beyond the stop (gap); the stop does not protect overnight.';
  const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;
  const {dayAddIso: dayAdd, servedDayState, servedClosed, servedSession} = F;
  /** Sessions after start up to and including end; null when a day on the way is not covered (UNKNOWN). */
  function tradingDaysBetween(startIso, endIso, days) {
    let n = 0, d = startIso;
    for (let i = 0; i < 400 && d < endIso; i += 1) {
      d = dayAdd(d, 1);
      const st = servedDayState(days, d);
      if (st === 'OPEN') n += 1;
      else if (!servedClosed(st)) return null;
    }
    return n;
  }
  function carryFacts(idea, days, now) {
    if (!idea || idea.kind !== 'OPTION') return null;
    const status = String(idea.status || '').toUpperCase();
    if (CARRY_ENDED.has(status) || CARRY_NOT_ENTERED.has(status)) return null;
    const today = istDay(new Date(now).toISOString());
    const opened = ISO_DAY.test(String(idea.opened_session || '')) ? String(idea.opened_session) : istDay(idea.entry_at || idea.events?.[0]?.at || '');
    if (!opened || !today || opened >= today) return null;
    const c = days && typeof days === 'object' ? days : null, notes = [GAP_TEXT];
    const out = {carried: true, openedSession: opened, gap: GAP_TEXT, weekend: null, nextSession: null, dte: null, dteLow: false, dteText: null, notes};
    if (!c) { out.weekend = 'Next session UNKNOWN: the exchange calendar is not loaded'; notes.push(out.weekend); }
    else {
      const {day: next, missing} = servedSession(c, today, 1);
      if (!next) { out.weekend = `Next session UNKNOWN: the exchange calendar for ${missing ? missing.slice(0, 4) : 'the coming days'} is not loaded`; notes.push(out.weekend); }
      else {
        out.nextSession = next;
        const between = [];
        for (let d = dayAdd(today, 1); d < next; d = dayAdd(d, 1)) between.push(d);
        const hols = between.filter(d => servedDayState(c, d) === 'HOLIDAY'), weekend = between.some(d => servedDayState(c, d) === 'WEEKEND');
        if (between.length) {
          const what = [weekend ? 'the weekend' : '', hols.length ? `the NSE holiday${hols.length > 1 ? 's' : ''} ${hols.map(dayLabel).join(', ')}` : ''].filter(Boolean).join(' and ');
          out.weekend = `Next session ${dayLabel(next)}, after ${what} (${between.length} non-trading day${between.length > 1 ? 's' : ''}): more time decay and a bigger gap risk.`;
          notes.push(out.weekend);
        }
      }
    }
    const expiry = String(idea.contract?.expiry || '').slice(0, 10);
    if (!ISO_DAY.test(expiry)) out.dteText = 'Trading days to expiry not known: no expiry on the contract';
    else if (!c) out.dteText = `Trading days to expiry not known: the exchange calendar is not loaded (expiry ${expiry})`;
    else if (expiry < today) out.dteText = `Contract expired on ${expiry}`;
    else if (tradingDaysBetween(today, expiry, c) === null) out.dteText = `Trading days to expiry not known: the exchange calendar does not cover the days to ${expiry}`;
    else {
      out.dte = tradingDaysBetween(today, expiry, c);
      out.dteLow = out.dte <= 2;
      out.dteText = out.dte === 0 ? `Expires today (${expiry})` : `${out.dte} trading day${out.dte === 1 ? '' : 's'} to expiry (${dayLabel(expiry)})`;
    }
    notes.push(out.dteText);
    return out;
  }

  // ── 8 Oct 2026 (user decision, panel Q4): "Today's summary" from 15:45 IST, read-only ───────────────────────────────────
  // Inputs (the payloads the desk already reads): src.monitor (silenced, queue.blocked / held, closed_today.day + items,
  // active), src.outcomes (GET /session-outcomes: paper outcome per idea), src.closed (GET /personal/closed: the Tracker's
  // closed legs), src.limits (last_entry_time); policy = GET /desk/day-policy (summary time, ranked
  // shortlist); rankOf(subject, ranking) = alerts-fx.js rankOf (passed in so this file stays standalone). Nothing is sent
  // outside the app. Counting basis stated: a trade = a COMPLETED leg (FIFO from fills); an entry = a leg opened today.
  const PAPER_LABEL = 'paper, UNPROVEN rules, gross; not your trades';
  const OUTCOME_KEY = {T1_BEFORE_STOP: 't1', STOP_FIRST: 'stop', OPEN: 'open', EXPIRED: 'timeExit', NOT_ENTERED: 'notEntered'};
  const istHm = ms => { try { return hhmm(ms); } catch { return ''; } };
  function summaryGate(policy, now) {
    const from = policy?.new_idea_sound?.summary_from_ist || null;
    if (!policy) return {available: false, from, text: "Today's summary UNAVAILABLE: the day policy (GET /desk/day-policy) is not loaded"};
    if (!from) return {available: false, from, text: `Today's summary UNAVAILABLE: ${policy.new_idea_sound?.reason || 'daily_summary_from is not set in alerts.yaml'}`};
    const t = istHm(now);
    return t >= from ? {available: true, from, text: ''} : {available: false, from, text: `Today's summary is available after ${from} IST.`};
  }
  // "33 completed legs incl. 1 carried from an earlier day; 32 entries today" (item C). day = the Tracker day block.
  function countingBasis(day, closedLegs, now) {
    if (!day || typeof day !== 'object') return null;
    const today = istDay(new Date(now).toISOString());
    const legs = Array.isArray(closedLegs) ? closedLegs : [];
    const carriedLegs = legs.filter(l => l && (l.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' || !l.opened_at || istDay(l.opened_at) < today));
    const trades = num(day.trades) ? day.trades : null, entries = num(day.entries_today) ? day.entries_today : null;
    const carriedKnown = legs.length > 0 || trades === 0;
    const parts = [trades === null ? 'completed legs —' : `${trades} completed leg${trades === 1 ? '' : 's'}${carriedKnown && carriedLegs.length ? ` incl. ${carriedLegs.length} carried from an earlier day` : ''}`,
      entries === null ? 'entries today —' : `${entries} entr${entries === 1 ? 'y' : 'ies'} today`];
    return {text: parts.join('; '), trades, entries, carried: carriedKnown ? carriedLegs.length : null,
      carriedNames: carriedLegs.map(l => l.display_name || l.name || l.tradingsymbol).filter(Boolean),
      winsBasis: 'wins and losses count completed legs (gross, before charges); a carried leg counts on the day it closes'};
  }
  // ranking direction (which list of the daily scan to look in), not a trade side: a PE is bearish = the scan's "sell"
  // (bearish) list even though the trade is BUY PE (T-652); never shown as text
  function directionOf(row) {
    const ts = String(row?.tradingsymbol || '').toUpperCase();
    return /PE$/.test(ts) ? 'SELL' : /CE$/.test(ts) ? 'BUY' : String(row?.side || 'BUY').toUpperCase() === 'SELL' ? 'SELL' : 'BUY';
  }
  function dailySummary(src, policy, now, rankOf) {
    const s = src || {}, m = s.monitor || {};
    const gate = summaryGate(policy, now);
    const out = {...gate, paperLabel: PAPER_LABEL, alerts: null, paper: null, mine: null, rules: null};
    // 1. alerts: alerted / failed a gate (kept for review) / duplicates, per segment (the same counts as silencedLine)
    const sil = m.silenced;
    if (sil && sil.by_segment) {
      const q = m.queue || {};
      const segs = ['FNO', 'STOCK'].map(seg => {
        const x = sil.by_segment[seg] || {shown: 0, silenced: 0, by_reason: {}};
        const reasons = {...(x.by_reason || {})}; const dup = reasons.duplicate_option || 0; delete reasons.duplicate_option;
        const gateFailed = [...(q.blocked || []), ...(q.hard_to_exit || []), ...(q.held || [])].filter(i => (i && (i.segment || 'FNO')) === seg).length;   // T-1348: hard to exit is skipped
        return {segment: seg, alerted: Math.max(0, (x.shown || 0) - gateFailed), gateFailed, duplicates: dup, heldBack: Object.values(reasons).reduce((a, b) => a + b, 0)};
      });
      out.alerts = {segments: segs, total: segs.reduce((a, r) => ({alerted: a.alerted + r.alerted, gateFailed: a.gateFailed + r.gateFailed, duplicates: a.duplicates + r.duplicates, heldBack: a.heldBack + r.heldBack}), {alerted: 0, gateFailed: 0, duplicates: 0, heldBack: 0}),
        note: "Gate-failed ideas are kept for review and never sounded; hard-to-exit ideas (thin quote only) are alerted. Counts start from when the notification log was added (GET /monitor 'silenced')."};
    } else out.alerts = {unavailable: 'alert counts UNAVAILABLE: GET /monitor has no notification summary'};
    // 2. paper ideas per ranked tier (session outcomes, LIVE rows only)
    const rows = (Array.isArray(s.outcomes?.items) ? s.outcomes.items : []).filter(r => r && r.provenance === 'LIVE');
    const ranking = policy?.ranking || null, rankable = ranking && ranking.available === true && typeof rankOf === 'function';
    const tier = (id, title) => ({id, title, ideas: 0, entered: 0, t1: 0, stop: 0, open: 0, timeExit: 0, notEntered: 0, gross: 0, grossKnown: 0, grossMissing: 0});
    const tiers = rankable ? {top: tier('top', `Top-ranked (index ideas + top ${ranking.top_n} scan per side)`), rest: tier('rest', 'Rest')} : {all: tier('all', 'All ideas (rank UNAVAILABLE)')};
    for (const r of rows) {
      const t = rankable ? (rankOf({symbol: String(r.symbol || '').toUpperCase(), direction: directionOf(r)}, ranking).top ? tiers.top : tiers.rest) : tiers.all;
      t.ideas += 1;
      t[OUTCOME_KEY[r.outcome] || 'open'] += 1;
      if (r.outcome !== 'NOT_ENTERED') t.entered += 1;
      if (r.outcome !== 'NOT_ENTERED' && r.outcome !== 'OPEN') { if (num(r.gross_rupees_1_lot)) { t.gross += r.gross_rupees_1_lot; t.grossKnown += 1; } else t.grossMissing += 1; }
    }
    Object.values(tiers).forEach(t => { t.gross = t.grossKnown ? Math.round(t.gross * 100) / 100 : null; });
    out.paper = {tiers: Object.values(tiers), label: PAPER_LABEL, unavailable: s.outcomes ? null : 'paper outcomes UNAVAILABLE: GET /session-outcomes not loaded',
      rankNote: rankable ? `Rank = the day's ranked shortlist (${ranking.source}); the rank itself is UNPROVEN.` : `Rank UNAVAILABLE: ${ranking?.reason || 'the day policy is not loaded'}.`,
      basis: 'Outcome = first of target 1 / stop after the entry alert; time exit = closed another way (time / expiry); gross rupees for 1 lot, before costs, settled ideas only.'};
    // 3. your trades of the day (the Tracker day block; nothing recomputed)
    const day = m.closed_today?.day || null;
    const legs = Array.isArray(s.closed?.items) ? s.closed.items : (Array.isArray(m.closed_today?.items) ? m.closed_today.items : []);
    if (day) {
      const basis = countingBasis(day, legs, now);
      const dn = day.day_net && typeof day.day_net === 'object' ? day.day_net : null;
      out.mine = {entries: num(day.entries_today) ? day.entries_today : null, completed: num(day.trades) ? day.trades : null, openLegs: num(day.open_legs) ? day.open_legs : null,
        wins: num(day.wins) ? day.wins : null, losses: num(day.losses) ? day.losses : null,
        gross: dn ? (num(dn.closed_gross) ? dn.closed_gross : null) : num(day.closed_gross) ? day.closed_gross : null,
        // T-2113: the day net is the Tracker's ONE figure (day.day_net V2: Kite positions P&L from each leg's entry -
        // charges paid today; m2m = the move from the previous close, apart), the same as the Dashboard and Trades
        open: dn && num(dn.open_gross) ? dn.open_gross : null,
        m2m: dn && dn.m2m && num(dn.m2m.gross) ? dn.m2m.gross : null, charges: dn && num(dn.charges) ? dn.charges : null,
        net: dn && num(dn.value) ? dn.value : null, netReason: dn ? dn.reason || null : 'this Trade Tracker build sends no day net (T-2113)',
        netLabel: dn ? dn.label || '' : '', netAsOf: dn ? dn.as_of || null : null, netStale: dn ? dn.stale === true : true,
        basis, source: `${day.note || 'Trade Tracker day block (FIFO from fills)'}${dn && dn.source ? ` · day net: ${dn.source}` : ''}`};
    } else out.mine = {unavailable: 'your trades UNAVAILABLE: the Tracker day block is not in GET /monitor'};
    // 4. advisory rules broken (D-006: information, never a block)
    const today = istDay(new Date(now).toISOString());
    const lastEntry = HHMM_RE.test(String(s.limits?.last_entry_time || '')) ? String(s.limits.last_entry_time) : null;
    const firstFill = l => l && l.opened_at && l.opened_at_basis !== 'CARRIED_FROM_EARLIER_SESSION' && istDay(l.opened_at) === today;
    const open = (Array.isArray(m.active) ? m.active : []).filter(r => r && !r.closing);
    const todays = [...legs.filter(firstFill), ...open.filter(firstFill)];
    const late = lastEntry ? todays.filter(l => hhmm(l.opened_at) > lastEntry) : null;
    const limit = num(day?.entries_limit) ? day.entries_limit : null, entries = num(day?.entries_today) ? day.entries_today : null;
    out.rules = {
      late: late === null ? {n: null, text: 'Late entries UNKNOWN: the last entry time is not in GET /ideas/config'} : {n: late.length, text: `${late.length} entr${late.length === 1 ? 'y' : 'ies'} after the last entry time ${lastEntry}`, names: late.map(l => l.display_name || l.name || l.tradingsymbol)},
      // T-887: the key stays in the shape; no per-trade personal limit exists to count legs against (T-882)
      above1R: {n: null, text: 'No per-trade personal limit (removed, T-882): nothing to count'},
      overLimit: limit === null || entries === null ? {n: null, text: 'Trades over the advisory limit: no advisory trades-per-day limit in the day block'} : {n: Math.max(0, entries - limit), text: `${Math.max(0, entries - limit)} entr${Math.max(0, entries - limit) === 1 ? 'y' : 'ies'} over the advisory limit of ${limit} per day (${entries} entries)`},
      note: 'Facts only (D-006, T-882): information only, nothing was blocked.'};
    return out;
  }

  // ── T-409 / U1 (user 8 Oct 2026): the NIFTY market-context card (GET /api/orchestrator/nifty-context, read-only) ──
  // Context, not a signal: the NIFTY engine does not alert; the staged NIFTY ideas are the alert source. The idea labels
  // are AGREES / DISAGREES / UNAVAILABLE exactly as the server sends them (never turned into a verdict or an order here).
  const NIFTY_CONTEXT_WHY = 'What this is: a read-only NIFTY market context from the last decision cycle on Kite data: direction, '
    + 'key levels, Kite-derived option-chain levels and the data checks: context, not a signal. The NIFTY engine does not alert '
    + '(user decision 8 Oct); the staged NIFTY ideas are the alert source. AGREES / DISAGREES is a context label only: it never '
    + 'changes, gates or sounds an idea. Source: the read-only NIFTY context design.';
  const CONTEXT_DECISION_TEXT = 'Context only — the NIFTY engine does not alert (user decision 8 Oct)';
  const FORECAST_WORDS = {NO_SETUP: 'no setup', WATCH_CE: 'watching the upside (context)', WATCH_PE: 'watching the downside (context)',
    ARMED_CE: 'near the upside level (context)', ARMED_PE: 'near the downside level (context)'};
  const BIAS_WORDS = {BULLISH: 'Trend up', BEARISH: 'Trend down', NEUTRAL: 'No clear direction'};
  const ageAgoText = (seconds, now) => {   // the Desk clock default lives in desk-rows ageText (setDeskNow); deskNow is not in scope here
    const label = ageText(seconds, now);
    return num(seconds) ? `${label}${seconds < 86400 ? ' ago' : ''}` : label;
  };
  const strikeOf = v => (v && typeof v === 'object') ? (num(v.strike) ? v.strike : null) : (num(v) ? v : null);
  const CHECK_TONE = {PASS: 'ok', FAIL: 'bad', UNAVAILABLE: 'mute', REPORT_ONLY: 'info'};
  // payload: the endpoint body (undefined = not loaded yet); opts: {now, receivedAt, error}. Pure: returns the collapsed
  // line and the expanded sections. Missing data is said in words; it never renders blank.
  function niftyContextCard(payload, opts = {}) {
    const now = num(opts.now) ? opts.now : null;
    const why = NIFTY_CONTEXT_WHY;
    if (opts.error) {
      return {state: 'unavailable', tone: 'warn', why, sections: [], notice: null, age: null,
        line: 'NIFTY context is unavailable right now',
        detail: 'The latest NIFTY context could not be loaded. Nothing is inferred.'};
    }
    if (payload === undefined || payload === null) {
      return {state: 'loading', tone: '', why, sections: [], notice: null, age: null, line: 'NIFTY context: loading…', detail: ''};
    }
    const p = payload && typeof payload === 'object' ? payload : {};
    const none = p.available === false;
    const elapsed = now !== null && num(opts.receivedAt) ? Math.max(0, (now - opts.receivedAt) / 1000) : 0;
    const ageS = num(p.age_seconds) ? p.age_seconds + elapsed : null;
    // T-589: after the close the last context of the session is not a fault: 'closed · last 15:29' in the neutral tone
    // (Kite shows a session label, not STALE, once the market is closed). With no context at all it stays a warning.
    const closedNow = marketClosed(opts.phase) && !none && Boolean(p.as_of);
    const stale = !closedNow && (none || p.stale === true || ageS === null);
    const lastAt = closedNow ? `${now !== null && istDay(p.as_of) !== istDay(new Date(now).toISOString()) ? `${new Date(p.as_of).toLocaleDateString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'})} ` : ''}${hhmm(p.as_of)}` : null;
    const age = {seconds: ageS, text: closedNow ? `closed · last ${lastAt}` : ageText(ageS), stale, closed: closedNow, asOf: p.as_of || null};
    const s = p.summary || {};
    const bias = BIAS_WORDS[s.bias] ? s.bias : null;
    const direction = none ? 'no context recorded yet' : (s.text || (bias ? BIAS_WORDS[bias] : 'direction unknown'));
    const integ = p.integrity || {};
    const iStatus = integ.status || 'UNKNOWN';
    const ideas = Array.isArray(p.staged_nifty_ideas) ? p.staged_nifty_ideas : [];
    const counts = {AGREES: 0, DISAGREES: 0, UNAVAILABLE: 0};
    ideas.forEach(i => { const a = i?.context?.agreement; counts[a in counts ? a : 'UNAVAILABLE'] += 1; });
    const ideaPart = ideas.length
      ? `staged NIFTY ideas: ${[['AGREES', 'agrees'], ['DISAGREES', 'disagrees'], ['UNAVAILABLE', 'unavailable']].filter(([k]) => counts[k]).map(([k, w]) => `${counts[k]} ${w}`).join(', ')}`
      : 'no staged NIFTY idea open';
    const notice = p.pre_break_notice && p.pre_break_notice.text ? {kind: p.pre_break_notice.kind || 'NOTICE', text: String(p.pre_break_notice.text)} : null;
    const line = [`NIFTY context · ${direction}`, none ? null : `checks ${iStatus}`, ideaPart, notice ? 'exit-before-break notice' : null].filter(Boolean).join(' · ');
    const sections = [];
    // 1. direction in plain words (context words, never an entry state)
    sections.push({id: 'direction', title: 'Direction (context, not a signal)', rows: none
      ? [['State', `No NIFTY context recorded yet (${p.reason || 'NO_CONTEXT_YET'}): the decision cycle publishes one each run in market hours.`, 'mute']]
      : [['Direction', direction], ['Bias', bias ? `${words(bias)}${num(s.strength) ? ` · strength ${s.strength}` : ''}` : 'unknown'],
        ['Last close', num(s.close) ? price(s.close) : '—'],
        ['Regime', s.regime ? `${words(s.regime)}${s.regime_confidence ? ` (${words(s.regime_confidence).toLowerCase()})` : ''}` : 'unknown'],
        ['15-minute regime', s.regime_15m ? words(s.regime_15m) : 'unavailable'], ['60-minute trend', s.trend_60m ? words(s.trend_60m) : 'unavailable'],
        ['Forecast state', s.forecast_state ? (FORECAST_WORDS[s.forecast_state] || words(s.forecast_state).toLowerCase()) : 'unknown'],
        ['Breadth', s.breadth ? words(s.breadth) : 'unavailable']]});
    // 2. key levels from Kite 5-minute index bars
    const lv = p.levels || {}, pd = lv.previous_day, or = lv.opening_range;
    sections.push({id: 'levels', title: 'Key levels · Kite 5-minute index bars', rows: none ? [['Levels', 'unavailable until the first context', 'mute']] : [
      ['Previous day', pd ? `${pd.date || ''} H ${price(pd.high)} · L ${price(pd.low)} · C ${price(pd.close)}`.trim() : 'unavailable', pd ? '' : 'mute'],
      ['Opening range', or ? `${num(or.minutes) ? `${or.minutes} min ` : ''}H ${price(or.high)} · L ${price(or.low)}${or.complete ? '' : ' (forming)'}` : 'not formed yet', or ? '' : 'mute'],
      ['Day open', num(lv.day_open) ? price(lv.day_open) : '—'],
      ['Nearest support / resistance', `${num(lv.nearest_support) ? price(lv.nearest_support) : '—'} / ${num(lv.nearest_resistance) ? price(lv.nearest_resistance) : '—'}`],
      ['ATR (5 min)', num(lv.atr_5m) ? price(lv.atr_5m) : '—']], notes: pd && pd.basis ? [pd.basis] : []});
    // 3. Insight OI levels: Kite-derived, never an independent source
    const ins = p.insight || {};
    const insLabel = ins.source_label || 'Insight (computed from Kite data: not an independent source)';
    sections.push({id: 'insight', title: 'Option-chain levels · Kite-derived', rows: ins.available ? [
      ['OI support wall', strikeOf(ins.oi_support) !== null ? price(strikeOf(ins.oi_support)) : '—'],
      ['OI resistance wall', strikeOf(ins.oi_resistance) !== null ? price(strikeOf(ins.oi_resistance)) : '—'],
      ['PCR', ins.pcr && num(ins.pcr.value) ? `${ins.pcr.value}${ins.pcr.band ? ` (${words(ins.pcr.band).toLowerCase()})` : ''}` : (num(ins.pcr) ? String(ins.pcr) : '—')],
      ['Max pain', strikeOf(ins.max_pain) !== null ? price(strikeOf(ins.max_pain)) : '—'],
      ['As of', `${ins.as_of ? hhmm(ins.as_of) : '—'}${ins.stale ? (closedNow ? ' · market closed' : ' · STALE') : ''}${ins.expiry ? ` · expiry ${ins.expiry}` : ''}`, ins.stale && !closedNow ? 'warn' : '']]
      : [['Option-chain levels', `UNAVAILABLE (${words(ins.reason || 'not supplied')})`, 'mute']], notes: [insLabel]});
    // 4. integrity checks (single live source: Kite); report-only checks are marked and never block
    const checks = Array.isArray(integ.checks) ? integ.checks : [];
    sections.push({id: 'integrity', title: `Data checks · ${iStatus}${integ.phase ? ` · ${words(integ.phase).toLowerCase()}` : ''}`,
      tone: iStatus === 'PASS' ? 'ok' : iStatus === 'FAIL' ? 'bad' : 'warn',
      rows: checks.length ? checks.map(c => [`${words(c.name)}${c.mode === 'report' ? ' (report-only, never blocks)' : ''}`,
        `${c.status === 'REPORT_ONLY' ? 'REPORTED' : c.status || 'UNKNOWN'}${c.detail ? `: ${c.detail}` : ''}`, CHECK_TONE[c.status] || 'mute'])
        : [['Checks', none ? 'not run yet' : 'not supplied', 'mute']],
      notes: [/^Single live source: Kite/.test(String(integ.source_line || '')) ? integ.source_line : 'Single live source: Kite', integ.limits || null].filter(Boolean)});
    // 5. staged NIFTY ideas with the context label (labels only)
    sections.push({id: 'ideas', title: 'Staged NIFTY ideas · context label', rows: ideas.length ? ideas.map(i => {
      const a = ['AGREES', 'DISAGREES', 'UNAVAILABLE'].includes(i?.context?.agreement) ? i.context.agreement : 'UNAVAILABLE';
      return [`${i.contract || i.idea_id || 'NIFTY idea'}${i.side ? ` · ${String(i.side).toLowerCase()}` : ''}${i.carried ? ' · carried' : ''}`,
        `${a}${i?.context?.why ? `: ${i.context.why}` : ''}${i.status ? ` · ${words(i.status).toLowerCase()}` : ''}`, a === 'AGREES' ? 'ok' : a === 'DISAGREES' ? 'warn' : 'mute', a];
    }) : [['Staged NIFTY ideas', 'none open now', 'mute']], notes: [p.label_note || 'Context label only.']});
    // 6. findings of the last cycle (information only) and the data age
    const notes = Array.isArray(p.notes) ? p.notes.filter(Boolean).map(words) : [];
    sections.push({id: 'age', title: 'Data age', tone: stale ? 'warn' : '', rows: [
      ['Context as of', !p.as_of ? 'no context recorded yet' : closedNow ? `${lastAt} IST · market closed: the last context of the session (${ageAgoText(ageS, now)})`
        : `${hhmm(p.as_of)} IST · ${age.text} old${stale ? ' · STALE' : ''}`, stale ? 'warn' : ''],
      ...(notes.length ? [['Findings (information only)', notes.join(' · '), 'mute']] : [])]});
    return {state: none ? 'none' : stale ? 'stale' : closedNow ? 'closed' : 'ok', tone: stale ? 'warn' : '', line, age, why, notice, sections, counts,
      detail: none ? 'No NIFTY context recorded yet.' : ''};
  }

  // T-1320 / T-1321 / T-1322 / T-1323 (owner 22 Oct 2026, after 14 of 15 trades lost): ADVISORY loss warnings. Display
  // only: nothing here blocks, gates, sizes or changes an approval (D-006). Server shapes: GET /risk-day `pattern` and an
  // entry card's `guardrails` block (orchestrator/guardrails.py rows {name, label, status, value, limit, text}).
  const ADVISORY_TEXT = 'Advisory — nothing is blocked';
  const rupeesSigned = v => (num(v) ? `${v < 0 ? '−' : v > 0 ? '+' : ''}₹${Math.abs(v).toLocaleString('en-IN', {maximumFractionDigits: 0})}` : '—');
  const minutesText = m => (m < 1 ? 'under 1 min' : `${Math.round(m)} min`);
  const limitText = v => String(Math.round(v * 100) / 100);   // 1.5 -> "1.5", 30 -> "30"
  // The Desk-wide line from risk-day `pattern`: WARN = the facts (an exception the owner asked for: the realised net shows
  // here only, never on the strip, Q3 / T-612.7); UNKNOWN = the trades could not be read; OK / OFF / absent = nothing.
  function lossPatternBanner(pattern, now) {
    const p = pattern && typeof pattern === 'object' ? pattern : null;
    if (!p || p.enabled === false || !['WARN', 'UNKNOWN'].includes(p.status)) return null;
    const checks = (Array.isArray(p.checks) ? p.checks : []).filter(c => c && typeof c === 'object');
    const warnings = (Array.isArray(p.warnings) ? p.warnings : []).filter(Boolean).map(String);
    const tipEnd = 'Your own preferences (config/guardrails.yaml); advisory only: nothing is blocked, gated or changed (D-006).';
    if (p.status === 'UNKNOWN') {
      const why = checks.map(c => String(c.text || '').replace(/^unknown:\s*/i, '')).find(Boolean) || warnings[0] || 'no reason given';
      const text = `Loss warnings unavailable: your trades today could not be read (${why})`;
      return {state: 'UNKNOWN', tone: 'info', text, advisory: ADVISORY_TEXT, tip: `${text}. ${tipEnd}`};
    }
    const f = p.facts && typeof p.facts === 'object' ? p.facts : {};
    const chk = n => checks.find(c => c.name === n) || null;
    const parts = [];
    if (num(f.losses_in_a_row) && f.losses_in_a_row > 0) parts.push(`${f.losses_in_a_row} losing trade${f.losses_in_a_row === 1 ? '' : 's'} in a row today`);
    else if (num(f.losses) && num(f.trades_today)) parts.push(`${f.losses} of ${f.trades_today} trades lost today`);
    if (num(f.realised_net)) parts.push(`closed trades net ${rupeesSigned(f.realised_net)}`);   // T-2113: not the day net (that includes open trades)
    const lastAt = f.last_loss_at ? tsOf(f.last_loss_at) : null;
    const since = num(lastAt) && num(now) ? Math.max(0, (now - lastAt) / 60000) : num(f.minutes_since_last_loss) ? f.minutes_since_last_loss : null;
    if (since !== null) parts.push(`last loss ${minutesText(since)} ago`);
    const cool = chk('cooldown');
    if (cool && num(cool.limit)) parts.push(`cool-down preference ${limitText(cool.limit)} min${since !== null && since < cool.limit ? ` (${Math.ceil(cool.limit - since)} min left)` : ''}`);
    const flip = chk('flip');
    if (flip && flip.status === 'WARN' && flip.text) parts.push(String(flip.text));
    if (!parts.length && warnings.length) parts.push(warnings[0]);
    const text = parts.join(' · ');
    return {state: 'WARN', tone: 'warn', head: 'Losing streak', text, advisory: ADVISORY_TEXT,
      tip: `${[text, ...warnings.filter(w => !text.includes(w))].join('. ')}. ${tipEnd}`};
  }
  // The weak-entry chip next to a contract: the card's guardrails weak_entry row when the block is there; else the card's
  // own reward:risk check (risk_gate.checks risk_reward FAIL) or, on your own position, levels.risk.checks at entry.
  function weakEntryOf(src) {
    if (!src || typeof src !== 'object') return null;
    const g = src.guardrails && Array.isArray(src.guardrails.checks) ? src.guardrails.checks.find(c => c && c.name === 'weak_entry') : null;
    const c = g || [...(src.risk_gate?.checks || []), ...(src.levels?.risk?.checks || [])].find(x => x && x.name === 'risk_reward' && x.status === 'FAIL');
    if (!c || (g && g.status !== 'WARN')) return null;
    const lim = num(c.limit) ? limitText(c.limit) : null;
    const text = num(c.value) && lim ? `Weak entry · reward:risk ${c.value.toFixed(2)} < ${lim}` : lim ? `Weak entry · reward:risk below ${lim}` : 'Weak entry · reward:risk below the minimum';
    const why = String(g ? g.text || '' : c.reason || '').trim();
    return {text, short: num(c.value) ? `Weak R:R ${c.value.toFixed(2)}` : 'Weak R:R', value: num(c.value) ? c.value : null, limit: num(c.limit) ? c.limit : null, source: g ? 'guardrails' : src.risk_gate?.checks?.includes(c) ? 'risk_gate' : 'levels',
      tip: `${text}: at entry the reward to the first target was under the minimum reward:risk (risk.yaml entry.min_risk_reward).${why ? ` ${why}.` : ''} ${ADVISORY_TEXT}.`};
  }
  // T-1337: the chase warning. An entry card carries plain.chase (detail read) or plain.ch (list form, ideas/chase.py
  // compact); your own trade linked or matched to an idea carries chase (your average fill vs MIA's entry). Shown only
  // when the price is past MIA's entry, or when the quote is too old to say (never a fresh-looking number). Rupees, not
  // points. A label only: nothing is blocked (D-006).
  const CHASE_KEYS = Object.freeze(['state', 'price', 'entry', 'moved', 'per_lot', 'pct', 'share_of_t1', 'rr_t1', 'rr_t2', 'tone', 'basis', 'age_s']);
  function chaseOf(src) {
    if (!src || typeof src !== 'object') return null;
    const p = src.plain || src.payload?.plain || null;
    let c = p && typeof p === 'object' ? (p.chase || (Array.isArray(p.ch) ? Object.fromEntries(CHASE_KEYS.map((k, i) => [k, p.ch[i]])) : null)) : null;
    if (!c && src.chase && typeof src.chase === 'object') c = src.chase;
    if (!c || typeof c !== 'object') return null;
    const inr = v => `₹${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
    const whole = v => `₹${Math.round(Math.abs(v)).toLocaleString('en-IN')}`;
    if (c.state === 'STALE') {
      const age = num(c.age_s) ? `Price ${F.coarseDuration(c.age_s)} old` : 'Price age unknown';   // T-1445 / T-1524: whole minutes, floored
      const text = `${age}: how far it is past MIA's entry${num(c.entry) ? ` ${inr(c.entry)}` : ''} is not worked out from an old price`;
      return {state: 'STALE', tone: 'info', text, short: age, tip: `${text}. ${ADVISORY_TEXT}.`};
    }
    if (c.state !== 'PAST_ENTRY' || !num(c.moved) || !num(c.price) || !num(c.entry)) return null;
    const mine = c.basis === 'your average fill';
    const what = mine ? `Your average fill ${inr(c.price)}` : `Live buy price ${inr(c.price)}`;
    const parts = [`${what} is ${inr(c.moved)} past MIA's entry ${inr(c.entry)}`];
    if (num(c.per_lot)) parts.push(`${whole(c.per_lot)} per lot`);
    if (num(c.share_of_t1)) parts.push(`${Math.round(c.share_of_t1)}% of the way to T1`);
    const rr = [num(c.rr_t1) && `${c.rr_t1.toFixed(2)} to T1`, num(c.rr_t2) && `${c.rr_t2.toFixed(2)} to T2`].filter(Boolean);
    const text = `${parts.join(' · ')}${rr.length ? ` · reward:risk from ${mine ? 'your fill' : 'here'} ${rr.join(', ')} (MIA's stop)` : ''}`;
    const short = num(c.per_lot) ? `Chased ${whole(c.per_lot)}/lot` : `Chased ${inr(c.moved)}`;
    return {state: 'PAST_ENTRY', tone: c.tone === 'act' ? 'act' : 'info', text, short, mine, perLot: num(c.per_lot) ? c.per_lot : null, tip: `${text}. ${ADVISORY_TEXT}.`};
  }
  // The card's other advisory rows that WARN (flip, losing streak, cool-down, ...): amber chips and one note on the case file
  const GUARD_CHIP = Object.freeze({flip: 'Flip', loss_streak: 'Losing streak', cooldown: 'Cool-down', trades_today: 'Trades today'});
  function guardWarnings(src) {
    const rows = src && src.guardrails && Array.isArray(src.guardrails.checks) ? src.guardrails.checks : [];
    return rows.filter(c => c && c.status === 'WARN' && c.name !== 'weak_entry')
      .map(c => ({name: c.name, chip: GUARD_CHIP[c.name] || c.label || words(c.name), text: String(c.text || c.label || words(c.name))}));
  }
  // T-1323: the evening review (GET /personal/day-review): your trades | MIA's paper ideas, the facts, the unavailable parts
  function dayReviewView(body) {
    if (!body || typeof body !== 'object') return {available: false, text: 'The day review could not be read.'};
    const unavailable = (Array.isArray(body.unavailable) ? body.unavailable : []).filter(u => u && typeof u === 'object')
      .map(u => ({part: String(u.part || 'part'), reason: String(u.reason || 'no reason given')}));
    const missing = re => unavailable.find(u => re.test(u.part)) || null;
    const n = v => (num(v) ? String(v) : '—');
    const y = body.yours && typeof body.yours === 'object' ? body.yours : null, m = body.mia && typeof body.mia === 'object' ? body.mia : null;
    const yours = {title: 'Your trades', tag: 'YOUR FILLS', unavailable: y ? null : (missing(/your|trade/i)?.reason || 'not reported'),
      rows: y ? [{k: 'Trades', v: n(y.trades)}, {k: 'Wins / losses', v: `${n(y.wins)} / ${n(y.losses)}`},
        {k: 'Net after costs', v: rupeesSigned(y.net), tone: num(y.net) ? (y.net < 0 ? 'crit' : 'up') : ''},
        {k: 'Weak entries (reward:risk under the minimum)', v: n(y.weak_entries), tone: num(y.weak_entries) && y.weak_entries > 0 ? 'act' : ''},
        {k: 'Flips (opposite side soon after a loss)', v: n(y.flips), tone: num(y.flips) && y.flips > 0 ? 'act' : ''}] : [],
      byUnderlying: y && Array.isArray(y.by_underlying) ? y.by_underlying.filter(Boolean).map(u => ({k: String(u.underlying || '—'), v: `${n(u.trades)} trade${u.trades === 1 ? '' : 's'} · ${rupeesSigned(u.net)}`, tone: num(u.net) && u.net < 0 ? 'crit' : ''})) : []};
    const mia = {title: "MIA's paper ideas", tag: 'SIMULATED · PAPER', unavailable: m ? null : (missing(/mia|idea|paper/i)?.reason || 'not reported'),
      label: m ? [m.label, m.source].filter(Boolean).join(' · ') : '',
      rows: m ? [{k: 'Ideas alerted', v: n(m.ideas_alerted)}, {k: 'T1 before stop', v: n(m.t1_before_stop)}, {k: 'Stopped', v: n(m.stopped)}, {k: 'Still open', v: n(m.open)},
        {k: 'Net after costs (paper, 1 lot)', v: rupeesSigned(m.net_after_costs), tone: num(m.net_after_costs) ? (m.net_after_costs < 0 ? 'crit' : 'up') : ''}] : []};
    const overlap = (Array.isArray(body.overlap) ? body.overlap : []).filter(Boolean)
      .map(o => (typeof o === 'string' ? o : String(o.text || [o.underlying || o.symbol || o.contract, o.note || o.outcome].filter(Boolean).join(' · ') || '—')));
    return {available: true, date: body.date || null, asOf: body.as_of || null, label: body.label || 'Facts, not advice', yours, mia, overlap,
      facts: (Array.isArray(body.facts) ? body.facts : []).filter(Boolean).map(String), unavailable};
  }

  module.exports = Object.freeze({GAP_TEXT, tradingDaysBetween, carryFacts, PAPER_LABEL, summaryGate, countingBasis, dailySummary, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT, niftyContextCard, ADVISORY_TEXT, lossPatternBanner, weakEntryOf, chaseOf, guardWarnings, dayReviewView});
})();
