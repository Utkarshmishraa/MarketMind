"use strict";
// T-389.2 (docs/designs/T-389-orchestrator-desk-redesign.md sections 4.1, 6, 7, 8; trader review
// docs/reviews/2026-10/ux-T-389-trader-review.md): the PURE row model of desk v2. No DOM, no fetch, no storage, no clock of
// its own (the caller passes `now`). It turns the EXISTING endpoint payloads (/monitor, /inbox, /picks, /observed-signals,
// /premarket-plan, /ideas, /risk-budget, /session/mode) into one row per subject in five fixed lanes, and builds the seven
// case-file steps of a row. Decision support only: nothing here approves, sizes for execution, or orders anything; the
// "approval" field only says whether the UI may SHOW an Approve button (the server decides and records).
(function () {
  const F = require('./desk-format.js');
  const {percentOf, sentenceMoney, signedNumber} = require('../ui-core/money.js');   // T-2507: the shared rupee format (whole rupees, true minus)
  const {moneyFromEntry} = require('./fmt-core.js');   // T-2376: the one per-lot money rule
  const TF = require('../trade-focus.js');   // where an alert on your own trade opens (shared with the alert rail)
  const {num, price, words, istClock, tsOf, kiteName, kiteExpiry, lotOf, queueKind, itemTimeIso,
    gateVerdict, gateValue, approveBlockReason, istDay} = F;
  // T-1655: the Desk list's row model (buildDesk and everything it uses) lives in desk-rows.js, shared with the Charts list
  const R = require('./desk-rows.js');
  const {stamp, SETTINGS, SECTION_OF, sectionOf, FOLDED_BY_DEFAULT, FOLDED_ON_PHONE, tierOfAlert, RETIRED_ALERT_TYPES,
    SERVICE_ALERT_KINDS, serviceKindOf, groupAlerts, rText, premiumFacts,
    hardToExitLine, levelsOfItem, displayName, phaseOf, expiryFacts,
    PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, pastResults, watchingRows, entryWaitRows,
    ideaStage, endedCounts, closedRows, orderLane, OPTION_SYM, FUTURE_SYM, sellMarked, ideaSideOf,
    INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, VERDICT_WORDS,
    familyEvidence, joinBacktestFamilies, joinSharedFacts, decidedEntriesToday, capFold, floodGroups, marketClosed,
    closedReview, kv, decisionNote, ageText, setDeskNow, indexQuoteOf} = R;
  // T-2507 B2 (lead, 31 Oct 2026): the Desk decides on ideas only. Your open trades have one home, Trades
  // (/personal-trades); the shared row model (desk-rows.js) still builds them for the Charts rail and so that an alert on a
  // trade sits on its trade (never on the Desk's "alerts not on a row" line). The Desk's lanes are the rest, in order.
  const OWN_TRADES = 'active';
  const DESK_LANES = Object.freeze(R.LANES.filter(l => l.id !== OWN_TRADES));
  const ownTrade = r => Boolean(r && r.lane === OWN_TRADES);
  /** The Desk's model: desk-rows.js buildDesk without your trades (no lane, no row to select). Every CRITICAL alert stays
   *  in `critical` (tab title, focus), whatever row it sits on. */
  function buildDesk(src, opts) {
    const d = R.buildDesk(src, opts);
    const rows = d.rows.filter(r => !ownTrade(r));
    const byKey = new Map([...d.byKey].filter(([, r]) => !ownTrade(r)));
    const flood = d.flood ? {...d.flood, groups: d.flood.groups.map(g => ({...g, firstKey: byKey.has(g.firstKey) ? g.firstKey : null}))} : null;
    return {...d, lanes: d.lanes.filter(l => l.id !== OWN_TRADES), rows, byKey, criticalRows: d.criticalRows.filter(r => !ownTrade(r)), flood};
  }
  // T-1601: a section's empty line, one text for its list and its KPI drawer on both Desks
  const laneEmpty = id => (DESK_LANES.find(l => l.id === id) || {}).empty || '';
  // The display order of the sections, which is also the j / k order and the "g then 1-4" numbering
  const laneOrder = () => DESK_LANES.map(l => l.id);
  const MONITORING_CAUSES = Object.freeze({
    PASS_FAILED: 'the Desk check could not run',
    POSITIONS_UNREADABLE: 'your open positions could not be read',
    APPROVED_DATA_STALE: 'every approved trade has a stale price',
  });
  const alertKindOf = a => serviceKindOf(a) || String(a && a.event_type || '').toUpperCase();
  const levelWord = v => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : F.price(Number(v)));
  // One plain-language line per service kind; null for every other kind (the caller keeps its own words).
  function serviceAlertText(a) {
    const kind = serviceKindOf(a), d = (a && a.alert_detail) || {};
    if (kind === 'SIGNAL_INVALIDATED') {
      // ideas/staged.py: detail.invalidation = the level, detail.underlying = the underlying's close that broke it
      const und = String(a.symbol || 'the underlying'), lvl = levelWord(d.invalidation), close = levelWord(d.underlying);
      return `idea cancelled: ${und} broke ${lvl || 'its invalidation level (level not reported)'}${close ? ` (closed ${close})` : ''}`;
    }
    if (kind === 'LIQUIDITY_WORSENED' || kind === 'LIQUIDITY_IMPROVED') {
      // alerts/facts.liquidity_watch: detail = the judged quote (read FRESH) or why no fresh read holds it (UNAVAILABLE)
      const lim = d.limits || {}, n = v => (v === null || v === undefined || !Number.isFinite(Number(v)) ? null : Number(v));
      const head = kind === 'LIQUIDITY_WORSENED' ? 'harder to exit' : 'easier to exit';
      if (d.read === 'UNAVAILABLE') return `${head}: still open, no fresh quote (UNAVAILABLE: ${d.reason || 'reason not reported'}${n(d.age_s) !== null ? `; last quote ${Math.round(d.age_s)} s old` : ''})`;
      const bits = [n(d.bid) !== null && n(d.bid) > 0 ? `bid ${F.price(n(d.bid))}` : 'no bid',
        n(d.spread_pct) !== null ? `spread ${n(d.spread_pct).toFixed(1)}%${n(lim.max_spread_pct) !== null ? ` (max ${n(lim.max_spread_pct)}%)` : ''}` : null,
        n(d.volume_lots) !== null ? `volume ${Math.round(n(d.volume_lots))} lots${n(lim.min_volume_lots) !== null ? ` (min ${n(lim.min_volume_lots)})` : ''}` : null,
        n(d.oi_lots) !== null ? `OI ${Math.round(n(d.oi_lots))} lots${n(lim.min_oi_lots) !== null ? ` (min ${n(lim.min_oi_lots)})` : ''}` : null].filter(Boolean);
      return `${head}: ${bits.join(' · ')}${n(d.age_s) !== null ? ` · quote ${Math.round(d.age_s)} s old` : ''}`;
    }
    if (kind === 'MONITORING_FAILED') {
      const causes = (Array.isArray(d.causes) ? d.causes : []).map(c => MONITORING_CAUSES[String(c).toUpperCase()] || String(c).toLowerCase().replace(/_/g, ' '));
      return `monitoring failed: ${causes.length ? causes.join('; ') : 'reason not reported'}`;
    }
    return null;
  }
  const severityTone = tier => (tier === 'critical' ? 't-crit' : tier === 'action' ? 't-act' : 't-info');

  // ── money layer (trader review must-fix 2 and 3) ───────────────────────────────────────────────────────────────────
  // Every level in points and in ₹ per lot. Option buying: a level below entry is a loss. `side` SELL (stock short) flips
  // the sign. T-887 (owner 16 Oct 2026: no personal rules): `r` stays in the shape and is always null; there is no 1R to
  // measure a level against (a caller's `oneR` is ignored).
  // T-1529: `all` keeps every target (the ticket's full ladder); the default keeps T1-T3 (the case file's line)
  function levelFacts({entry, stop, targets, lotSize, side, all = false}) {
    const sign = side === 'SELL' ? -1 : 1;
    const one = (label, level) => {
      if (!num(level) || !num(entry)) return {label, level: num(level) ? level : null, points: null, perLot: null, r: null};
      const points = (level - entry) * sign;
      return {label, level, points, perLot: moneyFromEntry(level, entry, lotSize, sign), r: null};
    };
    return [one('SL', stop), ...(all ? targets || [] : (targets || []).slice(0, 3)).map((t, i) => one(`T${i + 1}`, t))];
  }
  function levelText(f) {
    if (!num(f.level)) return `${f.label} —`;
    if (!num(f.points)) return `${f.label} ${price(f.level)}`;
    const rupees = num(f.perLot) ? ` = ${sentenceMoney(f.perLot, {sign: true})}/lot` : ' (lot size unknown)';
    return `${f.label} ${price(f.level)} (${signedNumber(f.points)}${rupees})`;   // T-887: points and rupees only
  }
  // T-400 sizing (design 5.1-5.6 and 9.1; review M1-M8), facts only since T-882 / T-887. The server's own block
  // (item.sizing from risk_budget.idea_sizing: all-in loss with charges and slippage, cash per lot, the lots the Kite cash
  // covers) is the only source of "lots that fit". Without it (a waiting row, an older server) nothing "fits" (review M3).
  // `oneR`, `oneRAvailable`, `cap`, `oneRText` and `capText` stay in the shape and are always null: no personal 1R or
  // capital cap exists, even when an older server body still carries one. Information only (D-006).
  function sizingFacts({entry, stop, lotSize, budget, server}) {
    const src = 'sizing facts (/api/orchestrator/risk-budget, config/risk_budget.yaml; T-400, T-882)';
    const s = server && typeof server === 'object' && ('lots_that_fit' in server || 'lots_that_fit_by_risk' in server || 'fit' in server) ? server : null;
    const oneR = null, cap = null, oneRText = null, capText = null;   // T-887: no personal 1R or capital cap
    if (s) {
      const binding = Array.isArray(s.binding) ? s.binding.join(' and ') : s.binding || s.binding_text || null;
      const parts = [['Kite cash', s.lots_that_fit_by_cash], ['margin', s.lots_that_fit_by_margin]]   // T-882: facts only
        .filter(([, v]) => num(v)).map(([k, v]) => `by ${k} ${v}`).join(' · ');
      const un = s.unavailable || {};
      let text = s.text;
      if (s.fit === 'DOES_NOT_FIT') text = `Lots that fit: 0 (${parts}) · binding: ${binding}. Less than one lot fits: skip, or pick a contract whose stop fits. The stop is never tightened.`;
      else if (!text && s.fit === 'UNAVAILABLE') text = `Lots that fit: UNAVAILABLE (${Object.entries(un).map(([k, v]) => `${k}: ${v}`).join('; ') || 'unknown'})${s.at_most ? `. At most ${s.at_most.lots} by ${s.at_most.by}.` : ''}`;
      return {server: true, fit: s.fit || null, fits: num(s.lots_that_fit) ? s.lots_that_fit : null, byRisk: null, byCash: s.lots_that_fit_by_cash ?? null,
        byCap: null, binding, atMost: s.at_most || null, lossAtStop: s.loss_per_lot_at_stop ?? null, costs: s.costs_per_lot ?? null,
        slippage: s.slippage_per_lot ?? null, slippageBasis: s.slippage_basis || null, lossPerLot: s.loss_per_lot_all_in ?? null, lossR: null,
        planned: s.planned_risk_per_lot ?? null, sizedOn: s.sized_on || null, modelled: s.modelled_risk_per_lot ?? null, notional: s.one_lot_notional ?? null,
        cashPerLot: s.cash_per_lot ?? null, worstCase: s.worst_case_per_lot ?? null, worstCaseR: null, breakEvenPremium: s.break_even_premium ?? null,
        beAfter: s.break_even_hit_rate_after_costs ?? null, beBefore: s.break_even_hit_rate_before_costs ?? null, beTarget: s.break_even_target || null,
        oneR, oneRAvailable: null, cap, unavailable: un, notes: s.notes || [], source: src, oneRText, capText,
        text: text || `Lots that fit: ${num(s.lots_that_fit) ? s.lots_that_fit : 'UNAVAILABLE'}${parts ? ` (${parts})` : ''}${binding ? ` · binding: ${binding}` : ''}`};
    }
    // no server block: the loss per lot at the stop is still a fact; nothing "fits" without the Kite cash (T-882)
    const lossAtStop = num(entry) && num(stop) && num(lotSize) ? Math.abs(entry - stop) * lotSize : null;
    const notional = num(entry) && num(lotSize) ? entry * lotSize : null;
    const byCap = null;
    const atMost = null;
    return {server: false, fit: 'UNAVAILABLE', fits: null, byRisk: null, byCash: null, byCap, binding: null, atMost, lossAtStop, costs: null, slippage: null,
      lossPerLot: null, lossR: null, notional, cashPerLot: null, worstCase: null, worstCaseR: null, breakEvenPremium: null, beAfter: null, beBefore: null, beTarget: null,
      oneR, oneRAvailable: null, cap, unavailable: {sizing: 'no server sizing block for this row'}, notes: [], source: src, oneRText, capText,
      text: 'Lots that fit: UNAVAILABLE (no server sizing for this row: Kite cash and charges unknown)'};
  }
  // T-373: the round trip at the stop and the premium break-even of 1 lot, in plain words, from the server's sizing block
  // only (risk_budget.idea_sizing: loss_per_lot_at_stop, costs_per_lot = option_charges.round_trip entry -> stop,
  // break_even_premium = option_facts.premium_for_net); no charge is computed here. Slippage stays on the "1 lot" line.
  function stopFillFacts(sz) {
    const z = sz || {};
    const be = num(z.breakEvenPremium) ? ` · break-even premium ${price(z.breakEvenPremium)}` : '';
    if (num(z.lossAtStop) && num(z.costs)) {
      return {text: `−${sentenceMoney(z.lossAtStop + z.costs)} after charges (${sentenceMoney(z.costs)} round-trip charges)${be}`, tone: ''};
    }
    if (num(z.lossAtStop)) return {text: `−${sentenceMoney(z.lossAtStop)} before charges; charges UNAVAILABLE${be}`, tone: 'act'};
    return {text: `UNAVAILABLE${z.server === false ? ' (no server sizing)' : ''}${be}`, tone: 'act'};
  }
  // T-882 (owner 16 Oct: no personal rules): no daily budget. The desk shows the open risk at the current stops of your
  // tracked trades (GET /api/orchestrator/risk-day) and never a P&L figure (owner decision Q3, T-612.7: P&L is on Trades).
  function riskDayFacts(rd) {
    if (!rd || typeof rd !== 'object') return {ok: false, text: 'Open risk UNAVAILABLE: /risk-day not loaded', strip: 'Open risk UNAVAILABLE (not loaded)', reason: 'not loaded'};
    const un = rd.unavailable || {};
    const known = num(rd.open_risk);
    const text = known ? `Open risk at the stops ${sentenceMoney(rd.open_risk)} (your tracked trades)` : `Open risk UNAVAILABLE: ${un.used || 'unknown'}`;
    const strip = known ? `Open risk ${sentenceMoney(rd.open_risk)}` : `Open risk UNAVAILABLE: ${un.used || 'unknown'}`;
    return {ok: known, text, strip, openR: null, reason: known ? null : (un.used || 'unknown'), usedPct: null};
  }
  // design 9.1 lines from the T-400 card facts (item.stop_check, item.time_facts, item.exposure); UNAVAILABLE with reasons
  function cardFactLines(item) {
    const out = [];
    const sc = item?.stop_check;
    if (sc) out.push(kv('Stop vs vol', sc.text || `UNAVAILABLE: ${sc.reason || 'not computed'}`, sc.label && !['OK', 'UNAVAILABLE'].includes(sc.label) ? 'act' : ''));
    const tf = item?.time_facts;
    if (tf) {
      const un = tf.unavailable || {};
      const bits = [tf.plan_exit_at ? `plan exit ${istClock(tf.plan_exit_at)}${num(tf.minutes_to_plan_exit) ? ` (${tf.minutes_to_plan_exit} min)` : ''}` : `plan exit UNAVAILABLE (${un.plan_exit || 'unknown'})`,
        tf.mis_square_off_at ? `Zerodha MIS square-off ${tf.mis_square_off_at} (MIS only)` : null,
        tf.fo_close_at ? `F&O close ${tf.fo_close_at}` : null,
        // T-1450 (left from T-878): days to expiry in words, calendar and trading days named
        num(tf.dte_calendar) ? `${tf.dte_calendar} calendar day${tf.dte_calendar === 1 ? '' : 's'} to expiry${num(tf.dte_trading) ? ` (${tf.dte_trading} trading day${tf.dte_trading === 1 ? '' : 's'})` : ''}` : `days to expiry not available (${un.expiry || 'unknown'})`,
        tf.expires_today ? 'EXPIRES TODAY' : null].filter(Boolean);
      out.push(kv('Time', bits.join(' · '), tf.expires_today ? 'act' : ''));
      out.push(kv('Theta', num(tf.theta_to_plan_exit_rupees_per_lot)
        ? `${sentenceMoney(tf.theta_to_plan_exit_rupees_per_lot)}/lot to plan exit (MODELLED)${num(tf.theta_per_day_points) ? ` · ${signedNumber(tf.theta_per_day_points)} pts/day` : ''}`
        : `UNAVAILABLE: ${un.theta || 'not computed'}`));
    }
    const ex = item?.exposure;
    if (ex) {
      if (ex.status === 'NONE') out.push(kv('Related', 'no open position of yours on a related underlying'));
      else if (ex.status === 'RELATED') {
        const rel = (ex.related || []).slice(0, 3).map(r => `you hold ${r.name} (${r.same_direction === false ? 'opposite direction' : r.same_direction ? 'same direction' : 'direction unknown'}${r.same_underlying ? ', same underlying' : ''})${num(r.rho) && !r.same_underlying ? ` · ρ ${r.rho.toFixed(2)}` : ''}`);
        out.push(kv('Related', `${rel.join(' · ')}${(ex.related || []).length > 3 ? ` · +${ex.related.length - 3} more` : ''}${num(ex.window_sessions) ? ` (${ex.window_sessions} sessions)` : ''} · together ${num(ex.combined_open_risk_r) ? rText(ex.combined_open_risk_r, {signed: false}) : `UNAVAILABLE${ex.reason ? ` (${ex.reason})` : ''}`}`, 'act'));
      } else out.push(kv('Related', `UNAVAILABLE: ${ex.reason || 'your positions could not be read'}`));
    }
    return out;
  }
  // Liquidity as numbers: bid/ask, spread in ₹ and ₹ per lot (and as % of the one-lot risk), volume and OI in lots.
  function liquidityFacts(item) {
    const q = item && item.liquidity && typeof item.liquidity === 'object' ? item.liquidity : null;
    if (!q) return null;
    const lv = levelsOfItem(item);
    const lot = lotOf(lv.c?.lot_size, q.lot_size);
    const spread = num(q.bid) && num(q.ask) ? q.ask - q.bid : null;
    const perLot = num(spread) && lot ? spread * lot : null;
    const lotRisk = num(lv.entry) && num(lv.stop) && lot ? Math.abs(lv.entry - lv.stop) * lot : null;
    const lim = q.limits || {};
    return {verdict: String(q.verdict || 'NO_QUOTE').toUpperCase(), bid: num(q.bid) ? q.bid : null, ask: num(q.ask) ? q.ask : null, spread, perLot,
      pctOfRisk: num(perLot) && num(lotRisk) && lotRisk > 0 ? perLot / lotRisk * 100 : null, spreadPct: num(q.spread_pct) ? q.spread_pct : null,
      volumeLots: num(q.volume_lots) ? q.volume_lots : null, oiLots: num(q.oi_lots) ? q.oi_lots : null, limits: lim, asOf: q.as_of || null, reasons: q.reasons || []};
  }
  // T-976: the quote's exit facts (best bid, best ask, spread % of premium, day volume, OI, minutes since the last trade),
  // each with its as-of, or UNAVAILABLE with the server's reason. [{label, text, tone}] in the server's order.
  // Short labels: a desk fact line is at most 12 words (desk-view.js fit); the server's full label stays in `full`.
  const EXIT_LABELS = {bid: 'Exit bid', ask: 'Exit ask', spread_pct: 'Exit spread', volume_lots: 'Exit volume', oi_lots: 'Exit OI', minutes_since_last_trade: 'Last trade'};
  function exitFactLines(facts) {
    const list = Array.isArray(facts) ? facts : [];
    return list.map(f => {
      const label = EXIT_LABELS[f.key] || f.label || f.key, full = f.label || f.key;
      const at = f.as_of ? ` · as of ${istClock(f.as_of)}` : '';
      if (f.state !== 'OK' || !num(f.value)) return {label, full, text: `UNAVAILABLE: ${f.reason || 'no value'}`, tone: 'act'};
      const v = Number(f.value);
      const text = f.key === 'bid' || f.key === 'ask' ? price(v)
        : f.key === 'spread_pct' ? `${v.toFixed(2)}% of premium`
        : f.key === 'minutes_since_last_trade' ? `${v < 1 ? 'under 1' : v.toFixed(v < 10 ? 1 : 0)} min ago${f.last_trade_at ? ` at ${istClock(f.last_trade_at)}` : ''}`
        : `${v.toLocaleString('en-IN', {maximumFractionDigits: 1})} lots`;
      return {label, full, text: `${text}${at}`, tone: ''};
    });
  }
  // T-1288: what an APPROACHING option row's entry and stop are, in words from the payload only (staged.py: the premium
  // entry and stop are set when the underlying breaks its previous-day level; a CE breaks above, a PE below). Null when
  // the row is not APPROACHING.
  // T-2394: {watch: true} also reads a contract watch event (queue.watch WATCHLIST: the same underlying trigger, no entry yet)
  function approachPlan(item, idea, {watch = false} = {}) {
    const lv = levelsOfItem(item, idea);
    if (!lv.approaching && !(watch && lv.c)) return null;
    const und = lv.c?.underlying || lv.pay.symbol || idea?.symbol || 'the underlying';
    const type = String(lv.c?.option_type || '').toUpperCase();
    const dir = type === 'PE' ? 'below' : type === 'CE' ? 'above' : 'past';
    const lvl = num(lv.trigger) ? `${dir} ${price(lv.trigger)}` : `${dir} its level (level not in this payload)`;
    return {trigger: lv.trigger, underlying: und, dir,
      entryText: `not set yet: the engine posts the premium entry only if ${und} breaks ${lvl} (previous-day ${type === 'PE' ? 'low' : type === 'CE' ? 'high' : 'level'}, underlying points)`,
      stopText: 'not set yet: set with the entry',
      riskText: `not measured yet: an APPROACHING notice has no premium entry or stop; the 1-lot risk is shown once ${und} breaks ${lvl} and the engine posts the entry`};
  }

  // ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const optType = s => { const m = /(CE|PE)$/.exec(String(s || '')); return m ? m[1] : null; };
  // ── T-1359 (owner 22 Oct 2026: "user is not market expert"): the plain-language layer the server puts on each idea card
  // (item.plain: four traffic-light answers, the next step, rupees per lot). Read defensively: list reads may carry a
  // compact form, and an older server none (then null: the card shows what it showed before). ONE colour language:
  // GREEN fine, AMBER careful, RED against you, GREY unknown. Never a score.
  // T-2009 (owner 26 Oct: "none of the legends is showing green or orange"): the tones are the Desk's one tone vocabulary
  // (ok green, act orange, crit red: Desk.module.css .dot / .money, ui-core .ui-chip); the old words good / care / bad
  // matched no rule of the React Desk, so every dot drew grey
  const PLAIN_TONE = Object.freeze({GREEN: 'ok', AMBER: 'act', RED: 'crit', GREY: 'unk'});
  const PLAIN_QUESTIONS = Object.freeze({made_money: 'Has this kind of setup made money before?', gain_vs_loss: 'Is the possible gain bigger than the possible loss?',
    exit_easily: 'Can you get out easily?', on_time: 'Is it still on time?'});
  function plainOf(src, glossary) {
    const p = src && typeof src === 'object' ? (src.plain || src.payload?.plain || null) : null;
    if (!p || typeof p !== 'object') return null;
    // list reads carry the compact form {q: [[colour, answer] x4 in PLAIN_QUESTIONS order], next, rs: [at_stop, at_t1,
    // at_t2, lots]}; the detail read the full {questions: [{id, question, answer_text, colour, basis}], next_text, rupees}
    const ids = Object.keys(PLAIN_QUESTIONS);
    const qs = Array.isArray(p.questions) ? p.questions
      : Array.isArray(p.q) ? p.q.map((a, i) => (Array.isArray(a) ? {id: ids[i], colour: a[0], answer_text: a[1]} : a)) : [];
    const names = (glossary && glossary.questions) || PLAIN_QUESTIONS;
    const answers = qs.filter(q => q && typeof q === 'object').map(q => {
      const colour = String(q.colour || q.color || q.c || 'GREY').toUpperCase();
      return {id: String(q.id || ''), colour: PLAIN_TONE[colour] ? colour : 'GREY', tone: PLAIN_TONE[colour] || 'unk',
        question: String(q.question || names[q.id] || q.id || ''), text: String(q.answer_text || q.text || q.a || 'Unknown'), basis: q.basis ? String(q.basis) : ''};
    });
    // T-2507: the rupees at each level are the Trade levels card's and the money per lot the Size card's (the Money card
    // and its rupee lines are gone); the four answers fold into the Decision card
    return {answers, next: String(p.next_text || p.next || ''), label: String(p.label || 'Facts in plain words - not advice')};
  }
  // The '?' marks: the server's one glossary (GET /desk/day-policy `glossary`); without it this small local copy of the
  // same terms, so a mark never shows blank. Facts only, never what to do.
  const LOCAL_GLOSSARY = Object.freeze([
    ['premium', ['option price', 'LTP', 'NOW'], 'The price of one option unit. One lot costs the premium times the lot size.'],
    ['stop', ['SL', 'stop loss'], 'The price at which the idea is wrong. If the option price falls to it, the plan ends at a loss.'],
    ['targets', ['T1', 'T2', 'T3'], 'The prices the plan aims for: T1 is the first, T2 the second, T3 the third.'],
    ['entry', ['E'], 'The price at which the plan buys.'],
    ['open interest', ['OI'], 'How many contracts of this option are still open in the market.'],
    ['spread', ['bid', 'ask'], 'The gap between the best price buyers offer (bid) and sellers ask (ask). A wide gap costs money to exit.'],
    ['reward:risk', ['R:R', 'RR'], 'The possible gain at a target divided by the possible loss at the stop.'],
    ['expiry', ['expiry date'], 'The last day the option exists.'],
    ['lot', ['lot size'], 'The fixed number of units the exchange lets you trade in one go for this contract.']]);
  function glossaryText(term, glossary) {
    const t = String(term || '').trim().toLowerCase();
    if (!t) return '';
    const hit = (glossary && Array.isArray(glossary.terms) ? glossary.terms : []).find(g => g && (String(g.term).toLowerCase() === t || (g.aka || []).some(a => String(a).toLowerCase() === t)));
    if (hit && hit.text) return `${hit.term}: ${hit.text}`;
    const loc = LOCAL_GLOSSARY.find(([k, aka]) => k === t || aka.some(a => a.toLowerCase() === t));
    return loc ? `${loc[0]}: ${loc[2]}` : '';
  }
  function heldInstrument(r) {   // a /monitor position or a closed-today leg
    const ts = String(r.tradingsymbol || ''), ex = String(r.exchange || '').toUpperCase(), k = String(r.kind || '').toUpperCase();
    const short = (num(r.quantity) && r.quantity < 0) || String(r.side || '').toUpperCase() === 'SELL';
    if (k === 'EQUITY' || ex === 'NSE' || ex === 'BSE') return {kind: 'EQUITY', short: false};
    if (k === 'OPTION' || OPTION_SYM.test(ts)) return {kind: 'OPTION', short: Boolean(short)};
    if (k === 'FUTURE' || FUTURE_SYM.test(ts)) return {kind: 'FUTURE', short: Boolean(short)};
    return {kind: null, short: false};
  }
  function itemInstrument(item) {   // an inbox / queue row (idea to approve, decided today)
    const p = item.payload || {}, c = p.contract || {};
    if (sellMarked(item)) return {kind: 'OPTION', short: true};
    if (item.category === 'STOCK_IDEA' || item.segment === 'STOCK' || String(p.kind || '').toUpperCase() === 'EQUITY') return {kind: 'EQUITY', short: false};
    if (/^(CE|PE)$/.test(String(c.option_type || '')) || String(p.kind || '').toUpperCase() === 'OPTION' || item.category === 'OPTION_IDEA' || item.segment === 'FNO') return {kind: 'OPTION', short: false};
    return {kind: null, short: false};
  }
  function instrumentOf(row) {
    const s = (row && row.src) || {};
    switch (row && row.kind) {
      case 'closed': return heldInstrument(s);
      case 'ended': return itemInstrument(s);
      case 'waiting': {
        const k = String(s.idea?.kind || '').toUpperCase();
        if (k === 'EQUITY') return {kind: 'EQUITY', short: false};
        return k === 'OPTION' || s.idea?.contract || OPTION_SYM.test(String(s.tradingsymbol || '')) ? {kind: 'OPTION', short: false} : {kind: null, short: false};
      }
      case 'idea': case 'decided': return itemInstrument(s);
      case 'watch': return s.payload?.contract ? {kind: 'OPTION', short: false} : {kind: 'INDEX', short: false};   // a contract watch, or index levels
      case 'pick': return {kind: String(s.kind || '').toUpperCase() === 'OPTION' ? 'OPTION' : 'EQUITY', short: false};
      case 'observed': return s.option_type || s.contract || /^(CE|PE)$/.test(String(s.side || '')) ? {kind: 'OPTION', short: false} : {kind: 'EQUITY', short: false};
      case 'approaching': {
        const k = String(s.kind || '').toUpperCase();
        return k === 'OPTION' || (!k && s.contract) ? {kind: 'OPTION', short: false} : k === 'EQUITY' || !s.contract ? {kind: 'EQUITY', short: false} : {kind: null, short: false};
      }
      default: return {kind: null, short: false};
    }
  }
  // T-603: the unit of a row's figures, named on its levels line (title): premium for options, price for stocks
  const UNIT_WORDS = {OPTION: 'option premium ₹', EQUITY: 'stock price ₹', INDEX: 'index points', FUTURE: 'futures price ₹'};
  const unitOf = row => UNIT_WORDS[instrumentOf(row).kind] || 'unit unknown';
  // On load: the first unacknowledged CRITICAL row on the Desk, else the first row.
  function defaultSelection(desk) {
    const flat = viewRows(desk);
    const shown = new Set(flat.map(r => r.key));   // T-603: a CRITICAL row on another tab is not selected here (its banner shows on every tab)
    return (desk.criticalRows.find(r => shown.has(r.key)) || flat[0] || null)?.key || null;
  }
  // j / k across lanes in display order; never wraps. `order` (T-606) is the lane-id display order (laneOrder()); without
  // it the Desk's lane order is used.
  const lanesInOrder = (desk, order) => (Array.isArray(order) && order.length
    ? order.map(id => desk.lanes.find(l => l.id === id)).filter(Boolean) : desk.lanes);
  // T-2009: the rows in the list's on-screen order: the Options section's lanes, then the Stocks (equity) section's
  // (desk-rows.js assetSections); T-541: the fold row is a toggle, not a case
  const viewRows = (desk, order) => R.assetSections(lanesInOrder(desk, order)).flatMap(s => s.lanes.flatMap(l => l.rows)).filter(r => r.kind !== 'closedGroup');
  function neighbour(desk, key, step, order) {
    const flat = viewRows(desk, order).map(r => r.key);
    const i = flat.indexOf(key);
    if (i < 0) return flat[0] || null;
    return flat[Math.max(0, Math.min(flat.length - 1, i + step))];
  }
  function insightPill(statusText, tone, phase) {
    const t = String(statusText || '').trim();
    if (marketClosed(phase) && tone === 'warn') return {text: 'Insight closed', tone: '', title: `Market closed: the last Insight check said ${t || 'unknown'}; checks run with each decision in market hours.`};
    return {text: `Insight ${t || (tone === 'ok' ? 'OK' : 'unknown')}`, tone, title: null};
  }
  function stripFacts(src, now, phase) {
    const m = src.monitor || {};
    const day = m.closed_today?.day || {};
    const closed = marketClosed(phase);
    const open = (m.active || []).filter(r => !r.closing);
    // T-400 review M1: the open risk comes from GET /risk-day (average entry to the current stop, charges included);
    // never recomputed here from the LTP. A missing stop makes it UNAVAILABLE with the position named.
    const rd = riskDayFacts(src.riskDay);
    const ages = open.map(r => r.quote_age_seconds).filter(num);
    const oneR = null;   // T-887: in the shape, always null (no personal 1R)
    // T-2260: realised / open are the Tracker's day net parts (day.day_net closed_gross / open_gross: each leg from its
    // own average price, the figure Dashboard and Trades show), never the day block's previous-close realised / unrealised
    const dn = day.day_net && typeof day.day_net === 'object' ? day.day_net : {};
    return {realised: num(dn.closed_gross) ? dn.closed_gross : null, unrealised: num(dn.open_gross) ? dn.open_gross : null,
      basis: day.basis || m.closed_today?.basis || null, riskDay: rd, oneR,
      kiteAge: ages.length ? Math.max(...ages) : null, staleLimit: m.config?.quote_stale_seconds ?? null, marketClosed: closed,
      anyStale: !closed && open.some(r => r.quote_stale && r.quote_state !== 'MARKET_CLOSED'),
      entriesToday: num(day.entries_today) ? day.entries_today : null, openCount: open.length,
      discipline: dayStripFacts(m.closed_today?.day || null)};
  }

  // ── day strip discipline facts (user 8 Oct 2026, second risk opinion §3; D-006: facts, no threshold, nothing blocked) ─
  // day = the Tracker day block (GET /monitor closed_today.day). Give-back from today's peak realised net (closed legs,
  // exit order, net of charges) and entries today vs the advisory guardrails.yaml trades_per_day, with the Tracker's flag
  // text from the 10th entry. Unknown figures say so in words; nothing is recomputed here.
  function dayStripFacts(day) {
    const d = day && typeof day === 'object' ? day : null;
    const peak = d && num(d.peak_realised_net) ? d.peak_realised_net : null, given = d && num(d.given_back_from_peak) ? d.given_back_from_peak : null;
    const basis = (d && d.give_back_basis) || "today's closed legs, exit order, net of charges";
    let giveBack;
    if (peak === null || given === null) {
      giveBack = {ok: false, text: 'Given back —', title: `Given back from today's peak UNAVAILABLE: ${(d && d.give_back_reason) || 'not in the Tracker day block'}.`};
    } else {
      const r = null, pct = num(d.given_back_pct_of_peak) ? d.given_back_pct_of_peak : null;   // T-887: no R against a 1R
      const at = d.peak_realised_net_at ? istClock(d.peak_realised_net_at) : null;
      giveBack = {ok: true, value: given, peak, r, pct, at,
        text: `Back ${sentenceMoney(given)}`,   // short so the strip stays one row at 1920; % and the peak are in the title
        title: `Given back from today's peak: ${sentenceMoney(given)}${pct !== null ? `, ${pct} % of the peak` : ''}. Peak realised net ${sentenceMoney(peak, {sign: true})}${at ? ` at ${at} IST` : ' (start of day)'}. Basis: ${basis}. A fact: no threshold, nothing is blocked (D-006).`};
    }
    const a = d && d.entries_advisory && typeof d.entries_advisory === 'object' ? d.entries_advisory : null;
    const limit = a && num(a.limit) ? a.limit : null, entries = d && num(d.entries_today) ? d.entries_today : null;
    const reached = !!(a && a.reached === true);
    const entriesFact = {entries, limit, reached, flag: reached ? a.text || null : null,
      text: entries === null ? 'Entries —' : `Entries ${entries}${limit !== null ? `/${limit}` : ''}${reached ? ' !' : ''}`,
      title: [reached && a.text ? a.text : null,
        `Counting basis: ${(a && a.basis) || 'entry = a leg opened today (first fill); carried legs are not entries'}.`,
        limit !== null ? `Advisory limit ${limit} (${a.source || 'guardrails.yaml trades_per_day'}); information only, nothing is blocked (D-006).` : 'No advisory trades-per-day limit in the day block.',
        a && a.history && a.history.basis ? `History basis: ${a.history.basis}.` : null].filter(Boolean).join(' ')};
    return {giveBack, entries: entriesFact};
  }

  // ── discipline facts (trader review 9): plain, silent text; only what the payloads let us compute ──────────────────
  function disciplineFacts(row, src, now) {
    const out = [];
    const m = src.monitor || {};
    const day = m.closed_today?.day || {};
    const maxTrades = num(src.limits?.max_trades_per_day) ? src.limits.max_trades_per_day : null;
    if (num(day.entries_today)) out.push(`${day.entries_today} ${day.entries_today === 1 ? 'entry' : 'entries'}${row.kind === 'idea' ? ' so far' : ''} today (from your fills)${maxTrades ? ` · your advisory limit ${maxTrades}${day.entries_today > maxTrades ? ' (over; advisory, nothing is blocked)' : ''}` : ''}`);
    const losses = (Array.isArray(m.closed_today?.items) ? m.closed_today.items : []).filter(c => num(c.pnl) && c.pnl < 0 && c.closed_at).sort((a, b) => tsOf(b.closed_at) - tsOf(a.closed_at));
    if (losses.length) out.push(`last loss closed ${Math.max(0, Math.round((now - tsOf(losses[0].closed_at)) / 60000))} min ago (${losses[0].name || losses[0].tradingsymbol || ''})`);
    if (row.kind === 'idea' || row.kind === 'waiting') {
      const c = row.kind === 'idea' ? levelsOfItem(row.src, row.idea).c : row.src.idea?.contract;
      const mineType = optType(c?.tradingsymbol || row.symbol), under = c?.underlying || row.src.payload?.symbol;
      const buckets = new Map();   // one line per relation; names listed up to 2, then a count
      for (const r of (m.active || []).filter(x => !x.closing)) {
        const t = optType(r.tradingsymbol);
        if (!t || !mineType) continue;
        const same = r.underlying && under && r.underlying === under;
        const index = /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY)$/.test(String(r.underlying || '')) && /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY)$/.test(String(under || ''));
        const rel = same ? `${t !== mineType ? 'opposite direction' : 'same direction'}, same underlying` : index ? `${t !== mineType ? 'opposite direction' : 'same direction'}, correlated index` : null;
        if (rel) { if (!buckets.has(rel)) buckets.set(rel, []); buckets.get(rel).push(r.name || r.tradingsymbol); }
      }
      for (const [rel, names] of [...buckets].sort(([a], [b]) => (a.startsWith('opposite') ? 0 : 1) - (b.startsWith('opposite') ? 0 : 1))) {
        out.push(`you hold ${names.slice(0, 2).join(', ')}${names.length > 2 ? ` and ${names.length - 2} more` : ''} (${rel})`);
      }
    }
    return out;
  }

  // ── case file: 7 steps, same order every time; a step that does not apply says N/A ─────────────────────────────────
  // T-611.1: a step that does not apply carries no headline and a short chip text (`short`, the words after the step name in
  // the case file's chip row, e.g. "My trade · not entered"); its full reason stays in notes (tooltip and expanded chip).
  const NA = (n, id, title, text, short) => ({n, id, title, state: 'na', na: true, chip: {text: 'N/A', tone: 'mute'}, lines: [], notes: [text], actions: [],
    headline: [], chipText: `${title} · ${short || 'N/A'}`});
  function caseSteps(row, src, opts) {
    const o = opts || {};
    const now = num(o.now) ? o.now : Date.now();
    setDeskNow(now);
    const isAcked = typeof o.isAcked === 'function' ? o.isAcked : () => false;
    const isSnoozed = typeof o.isSnoozed === 'function' ? o.isSnoozed : () => false;
    const budget = src.budget || {};
    const readOnly = Boolean(o.readOnly);
    const kind = row.kind;
    const steps = [];
    // 1 Alert
    const open = row.alerts.filter(g => !isAcked(g));
    const newest = open[0] || row.alerts[0] || null;
    if (newest) {
      const a = newest.latest, crit = newest.tier === 'critical';
      const acts = [];
      if (!readOnly && !isAcked(newest) && (newest.tier === 'critical' || newest.tier === 'action')) acts.push({id: 'ack', label: 'Acknowledge', group: newest.id});
      if (!readOnly && !isAcked(newest) && newest.tier === 'action') { acts.push({id: 'snooze', label: 'Snooze 5 min', minutes: 5, group: newest.id}); acts.push({id: 'snooze', label: 'Snooze 15 min', minutes: 15, group: newest.id}); }
      steps.push({n: 1, id: 'alert', title: 'Alert', state: crit && !isAcked(newest) ? 'now' : newest.tier === 'action' && !isAcked(newest) ? 'warn' : 'done',
        chip: {text: isAcked(newest) ? 'ACKNOWLEDGED' : newest.tier.toUpperCase(), tone: crit ? 'crit' : newest.tier === 'action' ? 'act' : 'info'},
        lines: [kv('Event', `${F.eventWords(a.event_type)}${newest.count > 1 ? ` ×${newest.count}` : ''}`, crit ? 'crit' : ''), kv('Time', stamp(a.event_at)), ...(num(a.price) ? [kv('Price', price(a.price))] : [])],
        notes: [crit ? 'Rule stop reached. Your decision; MarketMind places no orders.' + (readOnly ? '' : ' A CRITICAL alert can be acknowledged, never snoozed.') : '',
          isSnoozed(newest.id) ? 'Snoozed: quiet until the snooze ends.' : '', row.alerts.length > 1 ? `${row.alerts.length} alert groups on this row; all are in "this row's events".` : ''].filter(Boolean),
        actions: acts, group: newest,
        headline: [kv('Event', `${F.eventWords(a.event_type)}${newest.count > 1 ? ` ×${newest.count}` : ''}`, crit ? 'crit' : newest.tier === 'action' ? 'act' : ''), kv('Time', istClock(a.event_at)),
          ...(num(a.price) ? [kv('Price', price(a.price))] : []), ...(isAcked(newest) ? [kv('Status', 'ACKNOWLEDGED')] : isSnoozed(newest.id) ? [kv('Status', 'SNOOZED')] : [])]});
    } else if (kind === 'idea') steps.push({n: 1, id: 'alert', title: 'Alert', state: row.approvable ? 'dec' : 'done', chip: {text: row.chip.text, tone: row.chip.tone}, lines: [kv('Event', `${F.eventWords(row.src.payload?.event_type || 'new idea')} · ${stamp(itemTimeIso(row.src))}`)], notes: [row.approvable ? 'New idea to approve (needs decision; no sound).' : 'Information.'], actions: [],
      headline: [kv('Event', F.eventWords(row.src.payload?.event_type || 'new idea')), kv('Detected', istClock(itemTimeIso(row.src))),
        kv('Tier', row.approvable ? 'Decide now (no siren)' : row.chip.text, row.approvable ? '' : row.chip.tone === 'crit' ? 'crit' : row.chip.tone === 'act' ? 'act' : ''),
        ...(row.soundNote ? [kv('Sound', row.soundNote)] : [])]});
    else if (row.lane === 'ended' && row.stage) steps.push({n: 1, id: 'alert', title: 'Ended', state: 'done', chip: {text: row.stage.label, tone: row.chip.tone}, lines: [kv('Ended', `${row.stage.label}${row.stage.at ? ` ${istClock(row.stage.at)}` : ''}`), ...(row.stage.reason ? [kv('Reason', row.stage.reason)] : []), ...(row.stage.paperText ? [kv('Paper', row.stage.paperText)] : [])],
      notes: ['Ended today: read-only. It stays listed in the time order it first fired (D-05).', row.stage.paper ? 'Paper: the engine kept tracking an idea you did not approve; its result is information only and never sounds.' : ''].filter(Boolean), actions: [],
      headline: [kv('Ended', `${row.stage.label}${row.stage.at ? ` ${istClock(row.stage.at)}` : ''}`, row.chip.tone === 'crit' ? 'crit' : ''), ...(row.stage.reason ? [kv('Reason', row.stage.reason)] : []), ...(row.stage.paperText ? [kv('Paper', row.stage.paperText)] : []), kv('First fired', row.sortAt > 0 ? istClock(new Date(row.sortAt).toISOString()) : 'UNKNOWN')]});
    else steps.push({n: 1, id: 'alert', title: 'Alert', state: 'done', chip: {text: 'NONE', tone: 'mute'}, lines: [], notes: [kind === 'pick' || kind === 'observed' || kind === 'watch' || kind === 'approaching' ? 'Information only; no acknowledgement needed.' : 'No alert on this row.'], actions: [],
      headline: [], chipText: 'Alert · none'});
    const watchKind = ['watch', 'pick', 'observed', 'approaching'].includes(kind);
    // 2 Idea
    if (kind === 'idea' || kind === 'waiting' || kind === 'decided' || kind === 'ended') {
      const it = kind === 'idea' || kind === 'decided' || kind === 'ended' ? levelsOfItem(row.src, row.idea) : null;
      const idea = kind === 'idea' || kind === 'ended' ? row.idea || {} : row.src.idea || {};
      const entry = it ? it.entry : idea.entry, stop = it ? it.stop : idea.stop, targets = it ? it.targets : idea.targets || [];
      const c = it ? it.c : idea.contract;
      const lot = lotOf(c?.lot_size, row.src.liquidity?.lot_size, row.src.lot_size);
      // T-652: an option idea is a long option (entry above, loss below the entry, profit at the targets) even when the
      // engine's payload side says SELL (= a bearish long PE); only a stock short or a short-marked option is SELL
      const sd = ideaSideOf(row.src, {...idea, contract: c});
      const side = sd.side, below = side === 'SELL';
      const facts = levelFacts({entry, stop, targets, lotSize: lot, side});
      const reasons = (it?.d?.reasons || idea?.reasons || []).slice(0, 5);
      const knownSide = sd.option || (it?.pay?.side ?? idea?.side) != null;
      const appr = kind === 'idea' ? approachPlan(row.src, row.idea) : null;   // T-1288
      steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: knownSide ? sd.label : 'IDEA', tone: 'info'},
        lines: [kv('Side', sd.label),
          kv('Entry condition', num(entry) ? `only if the ${c ? 'premium' : 'price'} trades ${below ? 'below' : 'above'} ${price(entry)} (stop-limit: trigger ${price(entry)}, limit a little ${below ? 'below' : 'above'})` : appr ? appr.entryText : '—'),
          ...(appr ? [kv('Stop', appr.stopText)] : []),
          ...facts.map(f => kv(f.label, levelText(f), f.label === 'SL' ? 'crit' : 'up')),
          ...(num(idea?.underlying_invalidation) ? [kv('Invalid if', `${idea.symbol || c?.underlying || 'underlying'} crosses ${price(idea.underlying_invalidation)} (points)${row.flags.includes('INDEX FROZEN') ? ' · UNAVAILABLE while the index is frozen' : ''}`)] : []),
          kv('Horizon', horizonOf(row.src, idea, c))],
        notes: reasons.map(r => `why: ${r}`),   // T-887: no R against a personal 1R
        actions: [], message: messageOf(row.src, idea),
        headline: ideaHeadline({entry, stop, targets, facts, unit: c ? 'premium' : 'price', side, horizon: horizonOf(row.src, idea, c)}),
        ladder: {unit: c ? 'premium' : 'price', entry: num(entry) ? entry : null, stop: num(stop) ? stop : null, targets: (targets || []).filter(num).slice(0, 3),
          ltp: null, ltpLabel: null}});
    } else if (watchKind) steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: 'INFORMATION ONLY', tone: 'info'}, lines: watchLines(row), notes: ['Information only: nothing to approve.'], actions: [],
      headline: watchLines(row).slice(0, 4)});
    else steps.push(NA(2, 'idea', 'Idea', 'No idea for this row.', 'none'));
    // 3 Evidence
    if (kind === 'idea') {
      const item = row.src, g = item.risk_gate;
      const lines = [], hl = [];   // T-611.1: hl = the box's 2-4 headline facts, picked from the same values as the lines
      if (g && g.verdict !== 'N/A') {
        const v = gateVerdict(g);
        hl.push(kv('Checks', `${v.text} ${v.ran}/${v.total}${v.unavailable ? ` (${v.unavailable} UNAVAILABLE)` : ''}`, v.cls === 'block' ? 'crit' : v.cls === 'pass' ? '' : 'act'));
        lines.push(kv('Quality checks', `${v.text} · ${v.ran} of ${v.total} evaluated${v.unavailable ? ` · ${v.unavailable} UNAVAILABLE (INCOMPLETE)` : ''} · edge NONE SHOWN`, v.cls === 'block' ? 'crit' : v.cls === 'pass' ? '' : 'act'));
        // user 9 Oct 2026: a PASS against the previous trading day's ban list is shown too, amber, with its label
        for (const c of (g.checks || []).filter(x => x.basis === 'PREVIOUS_DAY' && x.status === 'PASS')) lines.push(kv(c.label || words(c.name), `PASS · ${c.basis_label || "previous day's ban list"}`, 'act'));
        for (const c of (g.checks || []).filter(x => x.status === 'FAIL' || x.status === 'UNAVAILABLE')) lines.push(kv(c.label || words(c.name), `${c.status}${c.value != null ? ` · ${gateValue(c.value, c.unit)} vs limit ${gateValue(c.limit, c.unit)}` : ''} · ${c.reason || ''}`, c.status === 'FAIL' ? 'crit' : 'act'));
      } else { lines.push(kv('Quality checks', 'not run for this item')); hl.push(kv('Checks', 'not run for this item', 'act')); }
      const bt = item.backtest;
      // T-602: the desk polls /monitor?view=desk, which leaves the card's evidence for GET /inbox/{event_id}; while that
      // read is in flight the card says so, and a failed read says UNAVAILABLE with its reason, never "not in this payload"
      const pending = item._detail === 'loading', failed = item._detail === 'error';
      if (!bt && pending) {
        lines.push(kv('Backtest', "loading this card's evidence…"));
        hl.push(kv('Backtest', 'loading…'));
      } else if (!bt && failed) {
        lines.push(kv('Backtest', `UNAVAILABLE: the evidence read failed (${item._detail_reason || 'network'}); retrying`, 'act'));
        hl.push(kv('Backtest', 'UNAVAILABLE: evidence read failed', 'act'));
      } else if (bt) {
        const key = bt.primary || Object.keys(bt.layers || {})[0];
        const layer = key ? bt.layers?.[key] : null;
        const dev = layer?.symbol?.development;
        const family = layer?.universe?.development;
        const familyName = [bt.family, bt.side].filter(Boolean).join(' ');
        const stats = family?.n
          ? `family${familyName ? ` ${familyName}` : ''} · ${F.btStats(family)}${dev?.n ? ` · symbol ${F.btStats(dev)}` : ' · no symbol trades'}`
          : dev?.n ? `symbol ${F.btStats(dev)}` : (bt.reason || 'unavailable');
        const losing = (family?.n && family.expectancy_rupees < 0) || (dev?.n && dev.expectancy_rupees < 0);
        lines.push(kv('Backtest', `${stats} · UNPROVEN${losing ? ' · LOSES MONEY in this backtest' : ''}`,
          losing ? 'crit' : ''));
        hl.push(kv('Backtest', family?.n ? `${familyName || 'family'} · ${F.btStats(family)} · UNPROVEN`
          : dev?.n ? `symbol · ${F.btStats(dev)} · UNPROVEN` : `UNAVAILABLE${bt.reason ? `: ${bt.reason}` : ''}`,
          losing ? 'crit' : family?.n || dev?.n ? '' : 'act'));
      } else hl.push(kv('Backtest', 'UNAVAILABLE: not in this payload', 'act'));
      const bg = item.payload?.backtest_gate;
      // T-2111: a held card is Watch only (its backtest loses or is unproven): never approvable on the Desk
      const heldTag = 'watch only, not approvable';
      // T-1586: Skip / Paper / Eligible and its three facts (server-built, display only; the gate line follows)
      // The list row carries the word and reason; the three facts come with the case file's detail read (CASE_DETAIL_KEYS)
      const st = item.idea_status && typeof item.idea_status.word === 'string' ? item.idea_status : null;
      if (st) {
        (Array.isArray(st.lines) ? st.lines : []).forEach(l => lines.push({...kv(l.k, l.v, l.k === 'Status' && st.status !== 'ELIGIBLE' ? 'act' : ''), whole: true}));   // never cut
        hl.push(kv('Status', st.word, st.status === 'ELIGIBLE' ? '' : 'act'));
      }
      // T-1591: a positional stock idea's dated red-flag facts (results, F&O ban; what is unknown or not collected), never a score
      const rf = item.red_flags && Array.isArray(item.red_flags.lines) ? item.red_flags : null;
      if (rf) {
        rf.lines.forEach(l => lines.push({...kv(l.k, l.v, l.label === 'Red flag' ? 'act' : ''), label: l.label || l.k, whole: true}));
        if (rf.flags && rf.flags.length) hl.push(kv('Red flag', rf.flags[0].text, 'act'));
      }
      // T-991: NSE's MWPL level of the underlying (server-built, dated, advice only); absent = unknown, nothing shown
      const nb = item.near_ban && typeof item.near_ban.text === 'string' ? item.near_ban : null;
      if (nb) {
        lines.push({...kv('F&O ban level', nb.text, 'act'), whole: true});
        hl.push(kv('F&O ban level', nb.text, 'act'));
      }
      if (bg && bg.verdict !== 'N/A') lines.push(kv('Backtest gate', `${bg.verdict} · ${bg.reason || bg.code || ''} · mode ${bg.mode || '?'}${row.queueKind === 'held' ? ` · HELD: ${heldTag}` : ''}`, row.queueKind === 'held' ? 'info' : ''));
      else if (row.queueKind === 'held') {
        const hold = item.payload?.backtest_hold || {};
        lines.push(kv('Backtest gate', `HELD · ${hold.reason || hold.code || 'no reason recorded'} · HELD: ${heldTag}`, 'info'));
      }
      if (row.queueKind === 'held') hl.push(kv('Backtest gate', `HELD · ${heldTag}`, 'info'));
      const liq = liquidityFacts(item);
      if (liq) {
        lines.push(kv('Quote', `${liq.verdict} · bid ${price(liq.bid)} / ask ${price(liq.ask)}${liq.asOf ? ` · as of ${stamp(liq.asOf)}` : ''}`, liq.verdict === 'OK' ? '' : 'act'));
        lines.push(kv('Spread', num(liq.spread) ? `${price(liq.spread)} = ${sentenceMoney(liq.perLot)}/lot${num(liq.pctOfRisk) ? ` (${liq.pctOfRisk.toFixed(1)}% of the 1-lot risk)` : ''}${num(liq.spreadPct) ? ` · ${liq.spreadPct.toFixed(2)}%${num(liq.limits.max_spread_pct) ? ` (limit ≤ ${liq.limits.max_spread_pct}%)` : ''}` : ''}` : 'no two-sided quote'));
        if (hl.length < 4) hl.push(liq.verdict !== 'OK' ? kv('Quote', liq.verdict, 'act')
          : kv('Spread', num(liq.pctOfRisk) ? `${liq.pctOfRisk.toFixed(1)} % of 1-lot risk · OK` : num(liq.spread) ? `${price(liq.spread)} · OK` : 'no two-sided quote', num(liq.spread) ? '' : 'act'));
        lines.push(kv('Volume / OI', `${num(liq.volumeLots) ? liq.volumeLots.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—'} lots (limit ≥ ${liq.limits.min_volume_lots ?? '—'} lots) · OI ${num(liq.oiLots) ? liq.oiLots.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—'} lots (limit ≥ ${liq.limits.min_oi_lots ?? '—'} lots)`));
        // T-976: every exit fact with its own as-of (UNAVAILABLE with the reason); the THIN line first
        if (row.hardToExit) { const why = row.hardToExit.replace(/^hard to exit: /, ''); lines.unshift(kv('Hard to exit', why, 'act')); hl.unshift(kv('Hard to exit', why, 'act')); }
        for (const f of exitFactLines(item.liquidity.facts)) lines.push(kv(f.label, f.text, f.tone));
      }
      // T-495: results / RBI / Budget in the card's window and the India VIX backdrop (annotation only, never a gate)
      const ev = item.event_check;
      if (ev && typeof ev === 'object') lines.push(kv('Events', ev.flag ? `${ev.detail || 'event in the window'} · information only` : ev.detail || words(ev.state || ''),
        ev.flag || ev.state === 'UNAVAILABLE' ? 'act' : ''));
      const vx = item.vix;
      if (vx && typeof vx === 'object') lines.push(kv('India VIX', vx.state === 'OK'
        ? `${price(vx.close)} (${vx.session ? `close ${vx.session}` : 'last close'})${num(vx.change_pct) ? ` · ${vx.change_pct > 0 ? '+' : vx.change_pct < 0 ? '−' : ''}${Math.abs(vx.change_pct).toFixed(2)} % 1-day` : ''} · ${num(vx.percentile_1y) ? `1-year percentile ${Math.round(vx.percentile_1y)} (n ${vx.n})` : 'percentile UNAVAILABLE'} · context only`
        : `UNAVAILABLE: ${vx.reason || 'not read'}`, vx.state === 'OK' ? '' : 'act'));
      if (row.conflict) lines.push(kv('Conflict', `engines disagree on ${row.conflict.underlying}: bullish ${row.conflict.bullish.join(', ')} · bearish ${row.conflict.bearish.join(', ')} · information only, nothing is blocked`, 'act'));
      const p = row.premium;
      // T-603 (units stay honest): a cash stock idea has no option premium, so its evidence never shows a premium line
      if (p && instrumentOf(row).kind !== 'EQUITY') {
        lines.push(kv('Premium now', `${p.text}${p.basis ? ` (${p.basis})` : ''}${num(p.limit) ? ` · chase limit ${p.limit}%` : ' · chase limit not in this payload'}`, p.chase ? 'act' : ''));
        if (hl.length < 4) hl.push(kv('Premium', num(p.vsEntry) ? `${p.vsEntry > 0 ? '+' : p.vsEntry < 0 ? '−' : ''}${Math.abs(p.vsEntry).toFixed(1)} % vs entry${num(p.limit) ? ` (chase ${p.limit} %)` : ''}${p.chase ? ' · price ran past entry' : ''}` : p.text, p.chase ? 'act' : ''));
      }
      // T-872 / T-870: the rule's basis and its family's measured edge (study result, never a gate)
      const fev = row.familyEvidence;
      if (fev) {
        lines.push(kv('Rule basis', fev.basis || 'not recorded for this family', fev.basis ? '' : 'act'));
        lines.push(kv('Measured', fev.text.replace(/^Measured: /, ''), fev.tone === 'act' ? 'act' : ''));
        if (hl.length < 4) hl.push(kv('Measured', fev.text.replace(/^Measured: /, ''), fev.tone === 'act' ? 'act' : ''));
      }
      steps.push({n: 3, id: 'evidence', title: 'Evidence', state: row.chip.text === 'BLOCKED' ? 'now' : ['BACKTEST SAYS THIS LOSES', 'UNAVAILABLE', 'GATE BLOCK', 'NO QUOTE · KITE SESSION'].includes(row.chip.text) ? 'warn' : 'done',
        chip: {text: row.chip.text === 'DECIDE' ? 'RULE-MATCH UNPROVEN' : row.chip.text, tone: row.chip.tone === 'dec' ? 'info' : row.chip.tone}, lines, notes: [], actions: [], headline: hl.slice(0, 4)});
    } else if (kind === 'pick' || kind === 'observed' || kind === 'approaching') steps.push(NA(3, 'evidence', 'Evidence', 'Selection rule UNPROVEN; no gate runs on watch rows.', 'UNPROVEN, no gate'));
    else steps.push(NA(3, 'evidence', 'Evidence', 'Not applicable to this row.'));
    // 4 Risk and size
    if (kind === 'idea' && row.src?._detail === 'loading') {
      // T-602: the sizing facts, open risk and card facts arrive with the case file's evidence read; no partial figures meanwhile
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: 'done', chip: {text: 'LOADING', tone: 'info'},
        lines: [kv('Status', "Loading this card's sizing facts, open risk and card facts…")], notes: [], actions: [],
        headline: [kv('Risk', 'loading…')]});
    } else if (kind === 'idea' && approachPlan(row.src, row.idea)) {
      // T-1288: an APPROACHING notice has no entry or stop yet, so there is no risk to measure (not "UNAVAILABLE")
      const ap = approachPlan(row.src, row.idea);
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: 'done', chip: {text: 'NOT SET YET', tone: 'info'},
        lines: [kv('1 lot', ap.riskText)], notes: ['Facts only: nothing is sized, enforced or ordered.'], actions: [],
        headline: [kv('Risk', 'not set yet: entry and stop come at the trigger')]});
    } else if (kind === 'idea' || kind === 'waiting') {
      const it = kind === 'idea' ? levelsOfItem(row.src, row.idea) : {entry: row.src.idea?.entry, stop: row.src.idea?.stop, c: row.src.idea?.contract};
      const lot = lotOf(it.c?.lot_size, row.src.liquidity?.lot_size, row.src.idea?.lot_size);
      const sz = sizingFacts({entry: it.entry, stop: it.stop, lotSize: lot, budget, server: row.src.sizing});
      const rd = riskDayFacts(row.src.risk_day || src.riskDay);
      const disc = disciplineFacts(row, src, now).filter(t => !(row.src.exposure && /^you hold /.test(t)));   // the exposure block says it with ρ
      const oneLot = num(sz.lossPerLot)
        ? `risk to stop ${sentenceMoney(sz.lossAtStop)} + charges ${sentenceMoney(sz.costs)} + slippage ${sentenceMoney(sz.slippage)} = ${sentenceMoney(sz.lossPerLot)}`
        : num(sz.lossAtStop) ? `risk to stop ${sentenceMoney(sz.lossAtStop)}; all-in loss UNAVAILABLE (${sz.unavailable.costs || sz.unavailable.slippage || sz.unavailable.sizing || 'charges unknown'})` : `UNAVAILABLE: ${sz.unavailable.levels || 'entry, stop or lot size missing'}`;
      const be = num(sz.beAfter) ? `${percentOf(sz.beAfter, 1)} after costs${num(sz.beBefore) ? ` (${percentOf(sz.beBefore, 1)} before)` : ''}${sz.beTarget ? ` at ${sz.beTarget}` : ''}`
        : `UNAVAILABLE: ${sz.server ? 'all-in loss or target unknown' : 'no server sizing for this row'}`;
      // T-1120 (owner 23 Oct): the server's one plain line of account facts (risk_budget.entry_facts); never a size
      const ef = row.src.sizing && typeof row.src.sizing.entry_facts?.text === 'string' ? row.src.sizing.entry_facts : null;
      const factsLine = ef ? ef.text : `unknown: ${row.src?._detail === 'error' ? "the card's evidence read failed" : ['PENDING_APPROVAL', 'HELD_BACKTEST'].includes(row.src?.status) ? 'the server sent no sizing facts (its Kite cash read failed)' : 'sizing facts are built for cards waiting for your decision only'}`;
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: sz.fit === 'DOES_NOT_FIT' ? 'warn' : 'done', chip: {text: 'ADVISORY', tone: 'info'},
        // T-882 / T-887 (owner 16 Oct: no personal rules): facts only
        lines: [...(kind === 'idea' ? [kv('Sizing facts', factsLine, ef && !Object.keys(ef.unknown || {}).length ? '' : 'act')] : []),
          kv('Open risk', rd.text, rd.ok ? '' : 'act'),
          kv('1 lot', oneLot),
          kv('Kite cash', num(budget?.live_cash) ? `${sentenceMoney(budget.live_cash)}${budget.capital?.live_cash_as_of ? ` (${istClock(budget.capital.live_cash_as_of)})` : ''}` : `UNAVAILABLE (${(budget?.unavailable || {}).live_cash || 'not read'})`, num(budget?.live_cash) ? '' : 'act'),
          ...(num(sz.modelled) ? [kv('Sized on', `${sz.sizedOn || 'the larger loss'} · modelled invalidation loss ${sentenceMoney(sz.modelled)} (MODELLED)`)] : []),
          kv('Lots that fit', sz.text, sz.fit === 'DOES_NOT_FIT' ? 'act' : sz.fit === 'UNAVAILABLE' ? 'act' : ''),
          kv('Worst case', num(sz.worstCase) ? `${sentenceMoney(sz.worstCase)} per lot if the premium goes to zero` : `UNAVAILABLE${sz.server ? ' (buy charges unknown)' : ' (no server sizing)'}`),
          ...(it.c ? [(f => kv('If the stop fills', f.text, f.tone))(stopFillFacts(sz))] : []),   // T-373
          kv('Break-even', be),
          ...cardFactLines(row.src),
          kv('Capital', `1 lot ${sentenceMoney(sz.notional)}`)],
        notes: [`Source: ${sz.source}; today GET /api/orchestrator/risk-day. Facts only (T-882): no personal limit applies; nothing is enforced or ordered. The stop is never tightened to fit.`,
          ...(row.src?._detail === 'error' ? [`The card's evidence read failed (${row.src._detail_reason || 'network'}): server sizing and card facts are missing until it answers (retrying).`] : []),
          ...(sz.notes || []), ...disc], actions: [],
        headline: [
          kv('1 lot loses', num(sz.lossPerLot) ? `${sentenceMoney(sz.lossPerLot)} all-in` : num(sz.lossAtStop) ? `${sentenceMoney(sz.lossAtStop)} to stop · charges UNAVAILABLE` : 'UNAVAILABLE', num(sz.lossPerLot) ? '' : 'act'),
          kv('Lots that fit', sz.fit === 'DOES_NOT_FIT' ? '0 (less than one lot)' : num(sz.fits) ? `${sz.fits}${sz.binding ? ` · ${sz.binding}` : ''}` : `UNAVAILABLE${sz.atMost ? ` · at most ${sz.atMost.lots}` : ''}`, num(sz.fits) && sz.fit !== 'DOES_NOT_FIT' ? '' : 'act'),
          kv('Kite cash', num(budget?.live_cash) ? sentenceMoney(budget.live_cash) : 'UNAVAILABLE', num(budget?.live_cash) ? '' : 'act'),
          kv('Worst case', num(sz.worstCase) ? `${sentenceMoney(sz.worstCase)}/lot (${it.c ? 'premium' : 'price'} to 0)` : 'UNAVAILABLE', num(sz.worstCase) ? '' : 'act')]});
    } else steps.push(NA(4, 'risk', 'Risk and size', 'Not applicable to this row.'));
    // 5 Decision. T-1184 (owner 24 Oct, spec 7.3): approving = "I want MarketMind to monitor this system alert"; never an
    // order, never "you own the position", never a way past the gates
    if (kind === 'idea') {
      const acts = [];
      if (!readOnly && row.approval.mode === 'approve') acts.push({id: 'approve', label: APPROVE_LABEL, title: `${APPROVE_LABEL}: ${APPROVE_MEANS}`, item: row.src});
      if (!readOnly && row.approval.mode !== 'none') acts.push({id: 'reject', label: 'Reject', item: row.src});
      steps.push({n: 5, id: 'decision', title: 'Decision', state: row.approval.mode !== 'none' ? 'dec' : 'done', chip: {text: row.approval.mode !== 'none' ? 'YOUR DECISION' : 'NOT APPROVABLE', tone: row.approval.mode !== 'none' ? 'dec' : 'mute'},
        lines: [], notes: [row.approval.reason, readOnly && row.approval.mode !== 'none' ? 'Read-only here: approve or reject on the desk PC (remote writes are refused).' : '', `${APPROVE_LABEL}: ${APPROVE_MEANS}.`].filter(Boolean), actions: acts,
        headline: row.approval.mode !== 'none'
          ? [kv('Status', readOnly ? 'YOUR DECISION · on the desk PC' : 'YOUR DECISION', 'dec'),
            ...(row.approval.short ? [kv('Note', row.approval.short, 'act')] : []), kv('Records', 'your decision only · nothing is ordered')]
          : [kv('Status', row.chip.text, row.chip.tone === 'crit' ? 'crit' : row.chip.tone === 'act' ? 'act' : ''), kv('Why', row.approval.short || row.approval.reason)]});
    } else if (kind === 'waiting') {
      const at = row.src.approved_at;
      steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: 'APPROVED', tone: 'info'}, lines: [], notes: [`Approved by you${at ? ` (${stamp(at)})` : ''} · recorded only.`], actions: [],
        headline: [kv('Approved', at ? istClock(at) : 'time UNKNOWN'), kv('Records', 'your decision only · nothing is ordered')]});
    } else if (kind === 'decided' || kind === 'ended') steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: words(row.src.status), tone: 'mute'}, lines: [], notes: [decisionNote(row.src)], actions: [],
      headline: [kv('Status', `${words(row.src.status)}${row.src.decided_at ? ` ${istClock(row.src.decided_at)}` : ''}`), ...(row.src.decision_note ? [kv('Reason', decisionNote(row.src).replace(/^[a-z ]+:\s*/, ''))] : []),
        ...(kind === 'ended' && row.stage?.approved != null ? [kv('Approved', row.stage.approved ? 'yes' : 'no (paper)')] : [])]});
    else if (watchKind) steps.push(NA(5, 'decision', 'Decision', 'No Monitor / Reject: information only, watch only.', 'information only'));
    else steps.push(NA(5, 'decision', 'Decision', 'Nothing to approve.', 'nothing to approve'));
    // 6 My trade
    if (kind === 'waiting') {
      const acts = readOnly ? [] : [{id: 'took', label: 'I took this', link: row.src.link_id}, {id: 'skip', label: 'Skip', link: row.src.link_id}];
      steps.push({n: 6, id: 'trade', title: 'My trade', state: 'dec', chip: {text: 'NOT ENTERED', tone: 'info'}, lines: [kv('Lapses', F.leftText(row.src.lapse_at))],
        notes: ['Buy in Kite (you place the order); an exact-symbol buy links automatically, otherwise use "I took this". Bookkeeping only.'], actions: acts,
        headline: [kv('Status', 'NOT ENTERED'), kv('Lapses', F.leftText(row.src.lapse_at), 'act')]});
    } else if (kind === 'closed') steps.push({n: 6, id: 'trade', title: 'My trade', state: 'done', chip: {text: 'CLOSED', tone: 'mute'}, lines: [kv('Fills', `${price(row.src.avg_price)} → ${price(row.src.exit_price)}`), kv('P&L', `${sentenceMoney(row.src.pnl, {sign: true})} (gross)`)], notes: [], actions: [],
      headline: [kv('Closed', istClock(row.src.closed_at)), kv('Exit', `${price(row.src.avg_price)} → ${price(row.src.exit_price)}`)]});
    else steps.push(NA(6, 'trade', 'My trade', kind === 'idea' ? 'Not entered.' : 'No trade of yours on this row.', kind === 'idea' ? 'not entered' : 'none'));
    // 7 Outcome
    const oc = row.ideaId && src.outcomes ? (src.outcomes.items || []).find(x => x.idea_id === row.ideaId) : null;
    if (oc) steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'done', chip: {text: words(oc.outcome || oc.status || 'RECORDED'), tone: 'info'}, lines: Object.entries(oc).filter(([k, v]) => ['outcome', 'r_multiple', 'net_rupees_1_lot', 'reason'].includes(k) && v != null).map(([k, v]) => kv(words(k), String(v))), notes: ['From your own rules and fills, not advice.'], actions: [],
      headline: Object.entries(oc).filter(([k, v]) => ['outcome', 'r_multiple', 'net_rupees_1_lot', 'reason'].includes(k) && v != null).slice(0, 4).map(([k, v]) => kv({outcome: 'Outcome', r_multiple: 'Trade R', net_rupees_1_lot: 'Net, 1 lot', reason: 'Reason'}[k], k === 'net_rupees_1_lot' && num(v) ? `${sentenceMoney(v, {sign: true})} (after costs)` : k === 'r_multiple' && num(v) ? rText(v) : words(String(v))))});
    else if (kind === 'closed') {
      const rv = closedReview(row, src, {now});
      steps.push({n: 7, id: 'outcome', title: 'Outcome and what to learn', state: rv.broken.length ? 'warn' : 'done', chip: rv.badge, lines: rv.lines, notes: [rv.note], actions: [],
        headline: [kv('Review', rv.badge.text, rv.broken.length ? 'act' : '')]});
    }
    else if (kind === 'pick' || kind === 'observed') steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'open', chip: {text: words(row.src.outcome || row.src.state || row.src.status || 'RUNNING'), tone: 'mute'}, lines: [], notes: ['Folded into the evening session outcomes.'], actions: [],
      headline: [], chipText: `Outcome · ${words(row.src.outcome || row.src.state || row.src.status || 'running').toLowerCase()}`});
    else steps.push(NA(7, 'outcome', 'Outcome', 'Written at the close (Review → Session outcomes).', 'written at the close'));
    if ((kind === 'idea' || kind === 'decided' || kind === 'ended') && LIFECYCLE_UPDATE.test(String(row.src?.payload?.event_type || ''))) lifecycleSteps(steps, row, src);
    return steps.map(boxFacts);
  }
  // T-611.1 (case file as boxes): every step carries `headline` = at most 4 {k, v, tone} picked from what the step already
  // shows (no new number is computed), and `chipText` for a step shown as a chip (N/A, or nothing to show yet). A missing
  // value reads UNKNOWN, never 0 or blank. The full lines and notes stay for the expanded box.
  const HEADLINE_MAX = 4;
  function boxFacts(st) {
    const hl = (Array.isArray(st.headline) ? st.headline : []).filter(h => h && h.k).slice(0, HEADLINE_MAX)
      .map(h => ({k: String(h.k), v: h.v == null || String(h.v).trim() === '' || String(h.v) === '—' ? 'UNKNOWN' : String(h.v), tone: h.tone || (h.v == null || String(h.v).trim() === '' ? 'act' : '')}));
    const chipOnly = Boolean(st.na) || (!hl.length && !(st.actions || []).length);
    return {...st, headline: hl, chipOnly, chipText: st.chipText || `${st.title} · ${st.na ? 'N/A' : String(st.chip?.text || '').toLowerCase()}`};
  }
  // Box 2 headline of an idea / waiting / linked row: entry condition with its unit, stop with the one-lot loss, the
  // targets and the horizon. Labels never dropped (premium vs price).
  function ideaHeadline({entry, stop, targets, facts, unit, side, horizon}) {
    const sl = (facts || []).find(f => f.label === 'SL') || {};
    const tg = (targets || []).filter(num).slice(0, 3);
    return [kv('Entry', num(entry) ? `${unit} ${side === 'SELL' ? 'below' : 'above'} ${price(entry)}` : 'UNKNOWN', num(entry) ? '' : 'act'),
      kv('Stop', num(stop) ? `${price(stop)}${num(sl.perLot) ? ` · ${sentenceMoney(sl.perLot, {sign: true})}/lot` : ''}` : 'UNKNOWN', num(stop) ? 'crit' : 'act'),
      kv('Targets', tg.length ? tg.map((t, i) => `T${i + 1} ${price(t)}`).join(' · ') : 'UNKNOWN', tg.length ? 'up' : 'act'),
      kv('Horizon', horizon === CARRY_NEUTRAL ? 'OPTION (may be carried)' : horizon || 'UNKNOWN')];
  }
  // ── 8 Oct 2026 (live, PETRONET CONVERTED): a lifecycle update of an earlier idea is not a new entry ───────────────────
  const LIFECYCLE_UPDATE = /^(CONVERTED|TARGET(_\d+)?_HIT|STOP_TRAILED|STOP_HIT|TRAILING_STOP_HIT|IDEA_WITHDRAWN|IDEA_CANCELLED)$/;
  // 8 Oct 2026 (user: overnight carry allowed for option ideas): an option idea is never labelled intraday-only
  const CARRY_NEUTRAL = 'OPTION (may be carried; see the overnight risk)';
  // T-871 (owner 16 Oct: 'with sl, target and vision like short term long term'): FLASH is POSITIONAL 0-10 sessions
  // (ideas.yaml equity.flash, lifecycle.py), never intraday (the old label was wrong); SHORT_TERM is 1-3 months. No
  // long-term (> 3 months) rule exists, so nothing is labelled long term.
  const HORIZON_TEXT = {FLASH: 'SHORT TERM (0-10 sessions)', SHORT_TERM: 'POSITIONAL (1-3 months)', INTRADAY: 'INTRADAY (squared off today)', OPTION: CARRY_NEUTRAL, POSITIONAL: 'POSITIONAL'};
  function horizonOf(item, idea, c) {
    const msg = messageOf(item, idea) || '';
    if (/Short Term\s*\(/i.test(msg)) return HORIZON_TEXT.SHORT_TERM;   // T-871: one name per horizon
    const h = String(item?.payload?.detail?.horizon || item?.payload?.horizon || idea?.horizon || '').toUpperCase();
    if (h) return HORIZON_TEXT[h] || words(h);
    return c ? CARRY_NEUTRAL : 'see the notification text';
  }
  // The stored notification text (inbox `message`; else the idea's), shown in the disclosure
  function messageOf(item, idea) {
    const t = [item?.message, item?.payload?.message, idea?.message].find(v => typeof v === 'string' && v.trim());
    return t ? t.trim() : null;
  }
  function lifecycleSteps(steps, row, src) {
    const item = row.src, pay = item.payload || {}, d = pay.detail || {}, type = String(pay.event_type || '');
    const ideaId = pay.idea_id || row.ideaId || null;
    const idea = row.idea || (ideaId ? (src.ideas || []).find(i => i && i.idea_id === ideaId) : null) || null;
    const c = pay.contract || idea?.contract || null, what = c ? 'premium' : 'price';
    const lines = [kv('Update', `${words(type)} · ${stamp(itemTimeIso(item))}`)];
    if (d.reason) lines.push(kv('Reason', words(d.reason).toLowerCase()));
    const oldStop = d.old_stop ?? d.previous_stop ?? d.flash_stop ?? idea?.initial_stop ?? null;
    const newStop = d.new_stop ?? (type === 'STOP_TRAILED' ? d.stop : null);
    if (type === 'CONVERTED') {
      if (num(d.flash_stop)) lines.push(kv('Flash leg', `flash stop ${price(d.flash_stop)} breached${num(d.flash_leg_return_pct) ? ` · flash leg ${d.flash_leg_return_pct > 0 ? '+' : ''}${d.flash_leg_return_pct.toFixed(2)} %` : ''}`, num(d.flash_leg_return_pct) && d.flash_leg_return_pct < 0 ? 'crit' : ''));
      if (num(newStop)) lines.push(kv('SL', `${num(d.flash_stop) ? `${price(d.flash_stop)} → ` : ''}${price(newStop)}${num(d.trend_level) && d.trend_level === newStop ? ' (trend level)' : ''}`, 'crit'));
      if (num(d.new_target)) lines.push(kv('Target', `→ ${price(d.new_target)}`, 'up'));
      if (num(d.ema50)) lines.push(kv('EMA 50', price(d.ema50)));
    } else if (/STOP_TRAILED/.test(type)) {
      lines.push(kv('SL', `${num(oldStop) ? `${price(oldStop)} → ` : ''}${num(newStop) ? price(newStop) : '—'}`, 'crit'));
    } else if (/TARGET/.test(type) || /STOP_HIT/.test(type)) {
      if (num(pay.price)) lines.push(kv(/TARGET/.test(type) ? 'Reached at' : 'Stop reached at', `${price(pay.price)} (${what})`, /TARGET/.test(type) ? 'up' : 'crit'));
      if (num(d.stop)) lines.push(kv('SL now', price(d.stop), 'crit'));
    }
    lines.push(kv('Horizon', horizonOf(item, idea, c)));
    const original = idea ? {id: 'open-idea', label: 'Open the original idea', ideaId: idea.idea_id} : null;
    const at = s => steps.findIndex(x => x.n === s);
    steps[at(2)] = {n: 2, id: 'idea', title: 'Idea update', state: 'done', chip: {text: words(type).toUpperCase(), tone: 'info'}, lines, headline: lines.slice(0, 4),
      notes: [`Update to an earlier ${c ? 'option' : 'stock'} idea${ideaId ? ` (${ideaId})` : ''}: not a new entry. Levels above are what changed; MarketMind places no orders.`],
      actions: original ? [original] : [], message: messageOf(item, idea)};
    const why = `Update to an earlier idea: evidence and size are on the original idea${idea ? '' : ideaId ? ' (not in today\'s ideas list)' : ''}.`;
    steps[at(3)] = {...NA(3, 'evidence', 'Evidence', why, 'on the original idea'), actions: original ? [original] : []};
    steps[at(4)] = {...NA(4, 'risk', 'Risk and size', why, 'on the original idea'), actions: []};
  }
  function watchLines(row) {
    const s = row.src;
    if (row.kind === 'pick') {
      const score = F.plainPick(s).cards.find(c => c.label === 'Score');
      return [kv('Trigger', `${words(s.trigger?.kind || '')} ${price(s.trigger?.level)}`), kv('Levels', `E ${price(s.levels?.entry)} · SL ${price(s.levels?.stop)} · T1 ${price((s.levels?.targets || [])[0])}`),
        kv('Status', `${words(s.status)}${(s.blocked_by || []).length ? ` · ${s.blocked_by.map(words).join(', ').toLowerCase()}` : ''}`),
        ...(score ? [kv('Score', score.value, score.tone)] : []), ...((s.why || []).slice(0, 3).map(w => kv('Why', w)))];
    }
    if (row.kind === 'observed') return [kv('Signal', `${words(s.state || s.status || '')} · ${s.family || ''}`), kv('Levels', `E ${price(s.entry)} · SL ${price(s.stop)} · T1 ${price((s.targets || [])[0])}`)];
    if (row.kind === 'watch' && s.payload?.contract) {   // T-1348: a contract waiting for its trigger (queue.watch WATCHLIST)
      const p = s.payload, d = p.detail || {};
      const f = row.waitFacts || {};
      return [kv('Trigger', num(d.level) && d.level > 0 ? `${price(d.level)} (${p.symbol || 'underlying'}, underlying)` : 'not in this answer'),
        kv('Premium now', f.premium ? premiumLine(f.premium) : 'no live quote', f.premium?.stale || !num(f.premium?.live) ? 'act' : ''),
        kv('Spot', f.spotText || '—'), kv('Distance', row.dist || '—'), kv('Entry', 'not set yet: the engine posts the entry only when the trigger breaks'),
        kv('Entry window', f.window || 'not in this answer'),
        ...(f.targets && f.targets.length ? [kv('Targets', f.targets.map((t, n) => `T${n + 1} ${price(t)}`).join(' · '))] : []),
        ...(num(f.stop) ? [kv('Stop', price(f.stop))] : []),
        ...(num(f.voidAt) ? [kv('Void if', `${f.sym || 'underlying'} crosses ${price(f.voidAt)} (underlying)`)] : []),
        ...((d.reasons || []).slice(0, 2).map(w => kv('Why', w)))];
    }
    if (row.kind === 'watch') {
      const p = s.payload || {};
      return [['CE', 'above', p.bullish_above, p.upside], ['PE', 'below', p.bearish_below, p.downside]].filter(x => num(x[2]))
        .map(([side, word, level, path]) => kv(`${side} ${word}`, `${price(level)}${(path || []).length ? ` → ${path.map(price).join(' → ')}` : ''}${p.contracts?.[side] ? ` · ${kiteName(p.contracts[side])}` : ''}`));
    }
    return [kv('Status', words(s.status)), kv('Entry', price(s.entry))];
  }
  // ── teaching (Teaching.dc.html): why-sentences from the rule behind a state, a glossary, Learn-mode lines ──────────────
  // Explanations name their source key; they explain the rule behind the number on screen and never advise or rank.
  const GLOSSARY = Object.freeze([
    ['Trade R', 'Trade R = result divided by this trade\'s own planned risk (entry to the stop recorded at entry).', 'Sizing and open risk on this desk are in rupees (no personal risk unit, T-882). Outcomes use trade R and need a stop at entry; never guessed.', 'T-353; T-887'],
    ['Stop and trail', 'The stop is where the plan says the trade is wrong. A trail moves the stop towards profit after a target.', 'Only the rule stop and its trail. Never tightened to fit the cash; the cash changes the lot count.', 'R-083; ideas.yaml exits.trailing'],
    ['Approval vs acknowledge', 'Monitor this idea = your recorded decision that MarketMind monitors a system alert (no order, not your trade). Acknowledge = "I have seen this alert".', 'Neither places an order. Acknowledging stops the highlight and the banner; the state stays.', 'T-283; alerts.yaml'],
    ['No orders', 'Decision support only: MarketMind never places orders.', 'There is no order code; Kite is read through a read-only allowlist.', 'CLAUDE.md non-negotiable rules'],
    ['UNAVAILABLE / fail-closed', 'A check that could not run. Fail-closed means it counts as not passed.', 'Alert-quality gates never show PASS with an UNAVAILABLE check; approving needs a written reason, or is impossible if BLOCKED.', 'D-006; risk_gate.py'],
    ['Lots that fit', 'How many lots your Kite cash covers at one lot\'s cash cost (premium + buy charges).', 'Facts only: no personal limit applies (T-882). Information only.', 'risk_budget.py idea_sizing; T-882'],
    ['Alert tiers', 'CRITICAL interrupts; ACTION is visible and quiet; Decide now is a highlight; INFO never interrupts.', 'Only alerts about trades you hold can be CRITICAL or ACTION. Square, triangle, diamond, circle: the shape carries the tier, not only the colour.', 'alerts.yaml tiers'],
    ['Early-exit warning', 'A prompt that something moved against an open trade before the stop.', 'Display only; never moves the stop. Review the position; it is not a stop.', 'T-331; early_exit.yaml'],
    ['Rule match (unproven)', 'A rule found the setup; that does not mean it makes money.', 'Shown with backtest n and the after-cost result; "edge NONE SHOWN" is the default.', 'D-008, D-009; T-363'],
    ['Stop-limit entry', 'Buy only if the premium trades up to a trigger; the limit caps the price paid.', '"Above 96.00" means a stop-limit trigger at 96.00, never a plain limit (which fills at once below).', 'Trader review 7 Oct, item 2'],
    ['Price ran past entry', 'The live premium is further above the entry than the chase limit allows.', 'The limit is the risk gate\'s premium_chase check (risk.yaml entry.max_premium_chase_percent); the desk never uses a number of its own.', 'risk.yaml; risk_gate.py'],
  ]);
  const WHY_BY_CHIP = {
    DECIDE: ['A rule matched and every risk check ran without a block, so it waits for your decision. No sound.', 'risk.yaml idea_gate', 'Rule match (unproven)'],
    UNAVAILABLE: ['At least one risk check could not run, so the verdict is not PASS. The card is not takeable now until every check runs; read step 3.', 'risk_gate.py (fail-closed)', 'UNAVAILABLE / fail-closed'],
    'GATE BLOCK': ['A risk check failed. The card is not takeable now: no written reason releases it.', 'risk.yaml idea_gate', 'UNAVAILABLE / fail-closed'],
    BLOCKED: ['A server blocker (thin or missing quote, invalid levels, or a non-overridable check) stops approval. No override.', 'risk.yaml idea_gate.non_overridable_checks', 'UNAVAILABLE / fail-closed'],
    'BACKTEST SAYS THIS LOSES': ['The backtest gate held this idea: its family loses money after costs in the backtest. It never chimes and is not takeable now: no written reason releases it.', 'risk.yaml backtest_gate', 'Rule match (unproven)'],
    'RULES BROKEN': ['This trade of yours closed today with at least one of your own rules broken; "what happened, what to learn" is in step 7.', 'your Kite fills; risk gate limits; early_exit.yaml', 'Stop and trail'],
    TEST: ['Replayed from recorded sessions. TEST data is never forwarded and never approvable.', 'test-mode (FT-07)', 'No orders'],
  };
  const STEP_LEARN = {
    alert: 'Only alerts about trades you hold can interrupt. Acknowledge means "seen"; it changes no state.',
    idea: 'Points and ₹ per lot are read from the idea\'s own levels; the entry is a stop-limit trigger.',
    evidence: 'Gates check alert quality (ban list, time, spread, volume). A check that cannot run is UNAVAILABLE and never counts as PASS. Look at the backtest n and the after-cost result first.',
    risk: 'Lots that fit = what your Kite cash covers (T-882: no personal risk budget). The stop is never tightened to fit.',
    decision: 'Monitor this idea records your decision only. There is no plain key for it, on purpose.',
    trade: 'Fills, the live price with its age, the current stop and the targets. A stale price pauses stop and target alerts. Profit and loss is on Personal trades (T-612).',
    outcome: 'Written from your own rules and fills after the close; it is not advice.',
  };
  function whyLine(row) {
    const c = row.chip && WHY_BY_CHIP[row.chip.text];
    if (c) return {text: c[0], source: c[1], term: c[2]};
    return whyFromReason(row);
  }
  // "Why am I seeing this": one line from the existing reason fields (glossary hook: `term` names the glossary entry).
  function whyFromReason(row) {
    const s = row.src || {};
    if (row.kind === 'idea') return {text: (s.payload?.detail?.reasons || row.idea?.reasons || [])[0] || `${words(s.payload?.event_type || 'idea')} rule matched (UNPROVEN).`, term: 'Rule match (unproven)', source: 'idea reasons'};
    if (row.kind === 'waiting') return {text: s.entry_condition || 'You approved this idea; it waits for your entry in Kite.', term: 'Stop-limit entry', source: 'ideas.yaml monitoring.approval_lapse'};
    if (row.kind === 'pick') return {text: (s.why || [])[0] || 'Daily-scan pick.', term: 'Rule match (unproven)', source: 'picks rules'};
    if (row.kind === 'observed') return {text: 'Seen by the signal engine; watch only, not proven yet, not trackable.', term: 'Rule match (unproven)', source: 'signal engine'};
    // T-525 (user 9 Oct: "clicking a card should load Why am I seeing this"): index watch and paper-idea rows say why too
    if (row.kind === 'watch' && s.payload?.contract) return {text: `${(s.payload.detail?.reasons || [])[0] || 'Watching the level'}. The entry alert follows only if the rule confirms; information only, nothing to approve yet.`, term: 'Rule match (unproven)', source: 'ideas.yaml staged (watchlist)'};
    if (row.kind === 'watch') { const p = s.payload || {}; return {text: `${p.symbol || s.symbol || 'NIFTY'} index levels from today's staged plan${num(p.bullish_above) ? `: above ${price(p.bullish_above)} the call (CE) levels apply` : ''}${num(p.bearish_below) ? `; below ${price(p.bearish_below)} the put (PE) levels apply` : ''}. Information only; nothing to approve.`, term: null, source: 'ideas.yaml staged (index plan)'}; }
    if (row.kind === 'approaching') return {text: `Paper idea in the ${words(s.status || 'watch').toLowerCase()} stage: the price is near its level. The engine posts the entry only on its own rule; information only, not your trade.`, term: 'Rule match (unproven)', source: 'ideas.yaml staged'};
    return {text: s.decision_note || s.title || '', term: null, source: null};
  }

  // ── 8 Oct 2026 (live: "F&O notifications were missing completely") ─────────────────────────────────────────────────
  // One line for INFO alerts (never silent AND invisible): '' when there are none.
  function infoAlertLine(desk) {
    const n = desk && desk.infoAlerts ? desk.infoAlerts.events : 0;
    return n ? `${n} info alert${n === 1 ? '' : 's'} today (no sound, no banner; information only)` : '';
  }
  // GET /monitor `silenced` (read-only): today's entry ideas that reached the inbox vs were held back, by rule. User
  // decision 8 Oct 2026: F&O has no count limit (ideas.yaml notifications.fno_count_limits: false); every gate still
  // decides, so the F&O line says how many were alerted, how many failed a gate (still listed for review: To decide ->
  // Blocked / Held, from monitor.queue) and how many were duplicates of an earlier alert. Nothing here changes a setting.
  const REASON_TEXT = {session_budget: 'over the session count limit', window: 'one per 15-min window', sector: 'one per sector', duplicate_option: 'duplicate of an earlier alert',
    follows_silenced_idea: 'follows a held-back idea', min_score: 'score below the minimum', levels_invalid: 'levels did not check out',
    contract_expired: 'contract already expired', contract_invalid_contract: 'contract not in the Kite list of today', unknown: 'reason not recorded'};
  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || `${one}s`)}`;
  function silencedLine(silenced, segment, queue) {
    if (!silenced || typeof silenced !== 'object' || !silenced.by_segment) return null;
    const segs = segment && segment !== 'ALL' ? [segment] : ['FNO', 'STOCK'];
    const out = [];
    for (const seg of segs) {
      const s = silenced.by_segment[seg];
      if (!s || (!s.shown && !s.silenced)) continue;
      const reasons = {...(s.by_reason || {})};
      const dup = reasons.duplicate_option || 0; delete reasons.duplicate_option;
      const inSeg = i => (i && (i.segment || 'FNO')) === seg;
      // T-1348 (owner 22 Oct ~15:15): a hard-to-exit card is skipped (queue.hard_to_exit), so it failed a gate too
      const gateFailed = [...((queue && queue.blocked) || []), ...((queue && queue.hard_to_exit) || []), ...((queue && queue.held) || [])].filter(inSeg).length;
      const others = Object.entries(reasons).sort((a, b) => b[1] - a[1]);
      const otherText = others.map(([r, n]) => r === 'session_budget'
        ? `${n} ${REASON_TEXT[r]}${num(s.budget_cap) ? ` of ${s.budget_cap}` : ''}${s.budget_full_at ? ` (from ${istClock(s.budget_full_at)})` : ''}`
        : `${n} ${REASON_TEXT[r] || words(r).toLowerCase()}`).join('; ');
      const otherCount = others.reduce((n, [, c]) => n + c, 0);
      const alerted = Math.max(0, (s.shown || 0) - gateFailed);
      const text = seg === 'FNO'
        ? `F&O today: ${alerted} alerted, ${gateFailed} failed a gate (kept for review), ${plural(dup, 'duplicate')}${otherCount ? ` · ${otherCount} held back (${otherText})` : ''}`
        : `Stock ideas today: ${alerted} alerted, ${gateFailed} failed a gate (kept for review)${dup + otherCount ? ` · ${dup + otherCount} not sent (${[dup ? `${dup} ${REASON_TEXT.duplicate_option}` : '', otherText].filter(Boolean).join('; ')})` : ''}`;
      const limitsOn = Boolean(reasons.session_budget || reasons.window || reasons.sector);
      const why = seg === 'FNO'
        ? (limitsOn ? 'F&O count limits are ON (session cap, one per 15-minute window, one per sector), so some ideas were held back. ' : 'F&O has no count limit (your decision, 8 Oct): every idea whose gates all pass is alerted. ')
          + 'An idea that fails a check (risk, ban list, liquidity, entry not reached, time window) is never dropped: it is listed under Not takeable now with its one blocking reason. The backtest result is shown on every card as advice, never as a block (owner, 29 Oct). '
          + 'Only an idea that passes every check is Ready, and only that change makes a sound. '
          + 'A duplicate is the same underlying and option type already alerted this session. Held-back ideas are still tracked (Review -> Paper ideas). '
          + 'The count-limit switch is notifications.fno_count_limits in config/ideas.yaml (off since 8 Oct). Counts start from when this record was added.'
        : 'Stock ideas need the minimum score in config/ideas.yaml (notifications.min_equity_score); the per-session count cap is off unless notifications.equity_count_limits is on. Held-back ideas are still tracked (Review -> Paper ideas).';
      out.push({segment: seg, alerted, gateFailed, duplicates: dup, heldBack: otherCount, text, why});
    }
    return out.length ? out : null;
  }
  // T-1348 (owner 22 Oct ~15:00: "one day strip ... no duplicate counts"): the ONE line of the day: ideas ready and the
  // alerts that reached you today; the per-segment counts, the kept-for-review list and the info-alert count are its
  // details (the Alerts today drawer). T-2507: the open-trade count left it (a Trades fact; the header carries it).
  function deskDayLine(desk, monitor) {
    const lane = id => (desk && desk.lanes ? desk.lanes.find(l => l.id === id) : null);
    const decide = lane('decide') ? lane('decide').toDecide : 0;
    const segs = silencedLine(monitor?.silenced, 'ALL', monitor?.queue) || [];
    const alerted = segs.length ? segs.reduce((n, l) => n + l.alerted, 0) : null;
    const info = infoAlertLine(desk);
    const text = `${decide} ready · ${alerted === null ? 'alerts —' : `${alerted} alerts today`}`;
    return {decide, alerted, text, details: segs, info, kept: keptForReview(monitor?.silenced, 'ALL'),
      title: [text, ...segs.map(l => l.text), info].filter(Boolean).join(' · ')};
  }
  // Alert-flow audit 9 Oct 2026: the entries kept out of the inbox today, one line each with the rule that kept them out
  // (GET /monitor silenced.items, newest first, bounded by the server). Read-only; nothing here sends or approves.
  function keptForReview(silenced, segment) {
    const items = silenced && Array.isArray(silenced.items) ? silenced.items : [];
    const rows = items.filter(i => i && (!segment || segment === 'ALL' || (i.segment || 'FNO') === segment)).map(i => ({
      key: String(i.event_id || ''), at: i.at || null,
      text: `${istClock(i.at)} · ${words(String(i.type || 'IDEA'))} · ${i.label || i.symbol || i.idea_id || '—'} — ${REASON_TEXT[i.reason] || words(String(i.reason || 'unknown')).toLowerCase()}`}));
    const more = num(silenced?.total) && silenced.total > items.length ? silenced.total - items.length : 0;
    return {rows, more};
  }
  // Tab title: alerts-fx owns the flashing "(!)" title while a CRITICAL event flashes in a hidden tab; the desk then only
  // updates the base title alerts-fx restores afterwards (fx.setBaseTitle), instead of overwriting the flash.
  // T-1607: `base` = the page's own name (the React Desk: the app's "Desk · MarketMind"; its fx = alerts-global/tab-title.js)
  function composeTitle(critCount, fx, base = 'Orchestrator desk') {
    const title = critCount ? `(${critCount}) ${base}` : base;
    let flashing = false;
    try { flashing = Boolean(fx && typeof fx.titleFlashing === 'function' && fx.titleFlashing()); } catch { flashing = false; }
    if (flashing && typeof fx.setBaseTitle === 'function') { fx.setBaseTitle(title); return {title, write: false}; }
    return {title, write: true};
  }

  // T-1833: the day, carry and context facts live in desk-day.js (re-exported in the api below)
  const {GAP_TEXT, carryFacts, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT, niftyContextCard, ADVISORY_TEXT, lossPatternBanner, weakEntryOf, chaseOf, guardWarnings, dayReviewView} = require('./desk-day.js');

  // owner 23 Oct: one sticky verdict per card. state: Map key -> {shown, cand, n, seq}; seq = the data refresh counter.
  // The shown verdict changes only after the opposite raw verdict is seen on 2 consecutive refreshes.
  function stickyVerdict(state, key, raw, seq) {
    const st = state.get(key);
    if (!st) { state.set(key, {shown: raw, cand: raw, n: 0, seq}); return raw; }
    if (st.seq === seq) return st.shown;   // same refresh, rendered again: no new evidence
    st.seq = seq;
    if (raw === st.shown) { st.cand = raw; st.n = 0; return st.shown; }
    if (st.cand === raw) st.n += 1; else { st.cand = raw; st.n = 1; }
    if (st.n >= 2) { st.shown = raw; st.n = 0; }
    return st.shown;
  }
  // T-1574 (owner 24 Oct: the Desk moves into the web app, staged): what the old Desk (desk-v2.js) and the React Desk
  // (mia/web/components/desk) share for the case file and the KPI strip, pure, so both draw the same facts.
  // An entry card's evidence (server ideas/router.py DESK_DETAIL_KEYS) is left out of /monitor?view=desk and read from
  // GET /inbox/{event_id} when the case opens. caseDetailNeeded says whether a row needs that read; withCaseDetail merges
  // its answer ({state: 'loading' | 'ok' | 'error', body, reason}) into the row: only these keys, so the list fields
  // (status, gate verdict, liquidity, approval) stay the fresher /monitor row's. A held card also gets its full backtest
  // records (T-1563).
  // T-1261: the card an Alerts-button focus request opens: the alert group with that id (or 'latest' = the newest
  // unacknowledged CRITICAL, else the newest open CRITICAL / ACTION on a row). {key, row, group} or null.
  // T-1261 (owner 30 Oct: action-tier alerts, a new idea or an activated one, drive the Alerts button): an Alert box NEW
  // IDEA item carries the idea's queue event id, so the card of that idea (key q:<id>) is the target too (group null).
  function focusTarget(model, id, isAcked) {
    const acked = typeof isAcked === 'function' ? isAcked : () => false;
    const atOf = g => Date.parse(g?.latest?.event_at || '') || 0;
    const hit = g => g && !acked(g) && (String(g.id) === id || (g.ids || []).map(String).includes(id));
    const crit = [...(model.critical || [])].sort((x, y) => atOf(y.group) - atOf(x.group));
    const byId = id !== 'latest' && crit.find(c => hit(c.group));
    if (byId) return byId;
    const open = model.rows.filter(r => r.lane !== 'ended').flatMap(r => (r.alerts || []).filter(g => !acked(g) && (g.tier === 'critical' || g.tier === 'action')).map(g => ({key: r.key, row: r, group: g})));
    const idea = id !== 'latest' ? model.rows.find(r => r.lane !== 'ended' && r.kind === 'idea' && String(r.src?.event_id ?? '') === id) : null;
    return (id !== 'latest' && open.find(o => hit(o.group))) || (idea ? {key: idea.key, row: idea, group: null} : null)
      || crit[0] || open.sort((x, y) => atOf(y.group) - atOf(x.group))[0] || null;
  }
  // T-2507 B2: where a focus request opens when its alert is on a trade of yours: that trade on Trades (?trade=<position id>,
  // components/personal PersonalTrades), else Trades sorted by risk. null = an idea's alert, opened on the Desk. The
  // address and the own-trade test of an alert are lib/trade-focus.js (shared with the shell's alert rail).
  function tradeFocusHref(hit) {
    if (!hit) return null;
    const a = hit.group && hit.group.latest || {};
    const own = ownTrade(hit.row) || Boolean(hit.closed) || (!hit.row && TF.alertOnOwnTrade(a));
    if (!own) return null;
    return TF.tradeHref((hit.row && hit.row.positionId) || (hit.closed && hit.closed.src && hit.closed.src.position_id) || a.position_id || null);
  }
  // This row's events, newest first, at most 40: its alert groups (T-1270: a service kind in plain words) and the
  // idea's own lifecycle events. {at, tier ('acked' once acknowledged), text}.
  function caseEvents(row, isAcked) {
    const acked = typeof isAcked === 'function' ? isAcked : () => false;
    const items = [];
    (row.alerts || []).forEach(g => items.push({at: g.latest.event_at, tier: acked(g) ? 'acked' : g.tier, text: `${serviceAlertText(g.latest) || words(g.latest.event_type).toLowerCase()}${g.count > 1 ? ` ×${g.count}` : ''}${num(g.latest.price) ? ` at ${price(g.latest.price)}` : ''}`}));
    if (row.idea?.events) row.idea.events.forEach(e => items.push({at: e.at, tier: 'info', text: `${words(e.type).toLowerCase()}${num(e.price) ? ` at ${price(e.price)}` : ''}`}));
    items.sort((a, b) => tsOf(b.at) - tsOf(a.at));
    return items.slice(0, 40);
  }
  // T-1348: what one list card shows (four lines in a fixed-height card), for both Desks. Line 1 the contract; line 2 the
  // price with its age and source and the distance to the entry; line 3 E / SL / T1 (a held card: its backtest numbers,
  // T-1357); line 4 the side, the weak-entry chip (T-1322), the four plain answers as dots (T-1359) and at most two chips,
  // the row's own status chip always among them (audit 9 Oct).
  const STATUS_TONE = Object.freeze({ELIGIBLE: 'ok', PAPER: 'info', SKIP: 'mute'});
  const CHIP_TONE = f => (f === PAST_SL ? 'crit' : /^Price ran/.test(f) || /EXIT/.test(f) ? 'act' : 'info');
  function rowView(row, glossary, selected) {
    const weak = row.kind === 'idea' ? weakEntryOf(row.src) : null;
    const plain = row.kind === 'idea' ? plainOf(row.src, glossary || null) : null;
    const chips = [...(row.flags || []).map(f => [f, CHIP_TONE(f)]), ...(row.chip ? [[row.chip.text, row.chip.tone]] : []),
      ...(row.snoozed ? [['SNOOZED', 'mute']] : []), ...(row.capped ? [['CAPPED', 'mute']] : [])].slice(0, 2);
    if (row.chip && !chips.some(([t]) => t === row.chip.text)) chips[chips.length - 1] = [row.chip.text, row.chip.tone];
    const line2 = row.line2 || row.sub || '';
    const answers = plain && plain.answers.length ? plain.answers : [];
    return {
      weak, line2, subTitle: row.sub || line2, dist: row.dist || '',
      distTone: row.pastSl ? 'crit' : typeof row.distPct === 'number' && row.distPct <= 0.5 ? 'near' : '',
      // T-1580: a held card shows its levels like any card; the chip says the backtest loses, its figures are the tooltip
      // and the case file's Backtest gate line (T-2111: it is Watch only with that reason)
      line3: row.lvl || row.holdLine || '',
      line3Title: row.holdLine ? `Backtest: ${row.holdLine}${row.lvl ? ` · ${row.lvl} (${unitOf(row)})` : ''}` : row.lvl ? `${row.lvl} (${unitOf(row)})` : '',
      metric: row.metric, side: row.side || '',
      // T-2111: Ready to take says why (the passing checks), the risk for 1 lot and since when; Watch only says so with its
      // one blocking reason; T-2112: a watched idea's paper result and distances (labelled paper)
      take: row.desk && row.desk.action === 'TAKE' && !row.test ? {why: R.verdictText(row).why, risk: row.desk.risk,
        since: row.desk.readySince ? `Ready since ${istClock(row.desk.readySince)}` : 'Ready now'} : null,
      watch: R.verdictText(row).watch,
      paper: row.desk && row.desk.action !== 'TAKE' ? row.desk.paper || '' : '',
      // T-2261 (owner 29 Oct 2026): the backtest verdict as advice on every card (amber when it loses or has no figure,
      // green when it makes money after costs); it never decides the lane
      backtest: row.desk && row.desk.backtest && !row.test ? row.desk.backtest : null,
      // T-1586: the one status word (Skip / Paper / Eligible) with its reason as the tooltip; display only
      // T-2243: a held list card has no status reason (case file only); its tooltip is the card's own backtest line
      status: row.ideaStatus ? {word: row.ideaStatus.word, tone: STATUS_TONE[row.ideaStatus.status] || 'mute', title: row.ideaStatus.reason || (row.holdLine ? `Backtest: ${row.holdLine}` : 'meets every backtest minimum')} : null,
      glyph: row.tier === 'acked' ? 'acked' : row.tier || 'none',
      glyphTitle: row.tier === 'acked' ? 'alert acknowledged' : row.tier ? `${row.tier} tier` : 'no alert',
      dots: answers.map(a => ({id: a.id, tone: a.tone})),
      dotsTitle: answers.map(a => `${a.question} ${a.text}`).join('\n'),
      dotsLabel: answers.map(a => `${a.question} ${a.colour.toLowerCase()}: ${a.text}`).join('. '),
      chips: chips.map(([text, tone]) => ({text, tone})),
      dim: Boolean(row.dim), test: Boolean(row.test), capped: Boolean(row.capped), pastSl: Boolean(row.pastSl),
      // T-2507 (design 8.4.1): days to expiry on every row with a contract ("Expires in 2 sessions", "Expires today")
      dte: row.expiry ? {text: row.expiry.text.split(' · ')[0], today: Boolean(row.expiry.today)} : null,
      ariaLabel: `${row.name}${row.side ? ` · ${row.side}` : ''}. ${row.chip ? row.chip.text : ''}${row.pastSl ? `. ${PAST_SL}` : ''}${weak ? `. ${weak.text}` : ''}`,
      sig: [row.name, row.side, line2, row.sub, row.dist, row.desk && [row.desk.action, row.desk.reason, row.desk.why, row.desk.risk, row.desk.readySince, row.desk.paper, row.desk.backtest && row.desk.backtest.text], row.lvl || row.holdLine || '', row.metric, row.chip, row.ideaStatus && row.ideaStatus.word, row.tier, row.flags, row.dim, row.test, row.snoozed, row.capped, selected, weak && weak.text, plain && plain.answers.map(a => [a.colour, a.text])],
    };
  }
  // T-2083 / T-2111: Watch only keeps its first three cards (newest first) at every desktop width; expanding reveals the
  // remainder. Phones keep their complete list.
  const WATCH_SHOWN = 3;
  function watchLaneView(rows, {phone, all} = {}) {
    const list = Array.isArray(rows) ? rows : [];
    const shown = phone || all ? list.length : Math.min(list.length, WATCH_SHOWN);
    const head = shown < list.length ? `all (${list.length}) ▸` : all && list.length > WATCH_SHOWN ? 'fewer ▴' : '';
    return {shown, head, hidden: !head, expanded: shown === list.length};
  }
  // T-1401: a folded footer section's short title (its full title, with the newest time, is the tooltip)
  const FOOTER_SHORT = Object.freeze({done: 'Done today'});
  // The read bundle buildDesk / caseSteps / ticketOf take, from the Desk's reads (one shape for both Desks)
  function srcBundle(d) {
    const r = d || {};
    return {monitor: r.monitor || null, testQueue: r.testQueue || null, picks: r.picks || null, observed: r.observed || null,
      ideas: r.ideas || null, history: r.history || null, budget: r.budget || null, session: r.session || null, limits: r.limits || {},
      outcomes: r.outcomes || null, riskDay: r.riskDay || null, seen: r.seen || new Map(), alertHistory: r.alertHistory || null,
      dayPolicy: r.dayPolicy || null, sessionDays: r.sessionDays || null, familyEvidence: r.familyEvidence || null, indices: r.indices || null, soundNote: typeof r.soundNote === 'function' ? r.soundNote : () => ''};
  }
  // The Desk's same-origin reads and their poll periods (ms), one list for both Desks.
  const API_BASE = '/api/orchestrator';
  const SOURCES = Object.freeze({
    // T-602: view=desk leaves each entry card's evidence out (CASE_DETAIL_KEYS); the case file reads it from
    // GET /inbox/{event_id} when the card opens. alerts-fx.js polls this SAME url.
    monitor: {url: `${API_BASE}/monitor?mode=live&view=desk`, ms: 15000},
    picks: {url: `${API_BASE}/picks`, ms: 10000}, observed: {url: `${API_BASE}/observed-signals`, ms: 10000},
    // the Against the plan line (against-plan.js, T-2507) is the Desk's only use of this read: no plan row or strip (T-2486)
    plan: {url: `${API_BASE}/premarket-plan`, ms: 60000}, session: {url: `${API_BASE}/session/mode`, ms: 30000},
    budget: {url: `${API_BASE}/risk-budget`, ms: 60000}, riskDay: {url: `${API_BASE}/risk-day`, ms: 30000},
    ideas: {url: `${API_BASE}/ideas?mode=live&limit=400&notified_only=true&session=latest&carry=true`, ms: 60000}, config: {url: `${API_BASE}/ideas/config`, ms: 300000},
    history: {url: `${API_BASE}/inbox?mode=live&limit=200&view=history`, ms: 60000}, testMode: {url: `${API_BASE}/test-mode`, ms: 60000},
    outcomes: {url: `${API_BASE}/session-outcomes`, ms: 60000},
    // the SAME source key alert-acks.js polls (60 s); its loader adds today's IST date (?date=)
    alertHistory: {url: `${API_BASE}/alerts/history`, ms: 60000},
    // 8 Oct 2026: the SAME source key alerts-fx.js polls (new-idea sound policy, ranked shortlist, NSE calendar for carried ideas)
    dayPolicy: {url: `${API_BASE}/desk/day-policy`, ms: 300000},
    // T-409 / U1: the NIFTY market-context card (read-only)
    niftyCtx: {url: `${API_BASE}/nifty-context`, ms: 30000},
    // T-870 / T-872: each idea family's rule basis and latest measured edge (read-only; changes nightly at most)
    familyEvidence: {url: `${API_BASE}/family-evidence`, ms: 600000},
    // T-1401: the NIFTY side KPI (the SAME source key desk-watch.js polls: no extra request)
    watch: {url: `${API_BASE}/desk/watch`, ms: 15000},
    // alert-acks.js's source: which alert groups are acknowledged / snoozed
    acks: {url: `${API_BASE}/alerts/acks`, ms: 60000},
    // R-101 (T-1601: the React Desk reads it too): the daily new-idea alert cap (alert-acks.js polls the same url)
    alertCap: {url: `${API_BASE}/ui-prefs/alert-cap`, ms: 60000},
  });
  const CASE_DETAIL_KEYS = Object.freeze(['sizing', 'risk_day', 'time_facts', 'stop_check', 'exposure', 'guardrails', 'message', 'history', 'backtest', 'idea_status']);   // idea_status: the list row has its word only (T-1586)
  // T-373 / T-2243 (live 29 Oct): a view=desk entry row carries idea_status in its list form (word and reason, no
  // `lines`), so since 25 Oct no case file of an entry card read its detail (no sizing, charges or break-even shown).
  // idea_status counts as detail only with its lines.
  const hasCaseDetail = s => CASE_DETAIL_KEYS.some(k => k in s && (k !== 'idea_status' || Array.isArray(s.idea_status?.lines)));
  function caseDetailNeeded(row, monitorView) {
    const s = row && row.kind === 'idea' ? row.src : null;
    return Boolean(s && s.event_id && monitorView === 'desk' && !hasCaseDetail(s));
  }
  function withCaseDetail(row, detail, monitorView) {
    if (!caseDetailNeeded(row, monitorView)) return row;
    const s = row.src;
    if (detail && detail.body) {
      const merged = {...s, _detail: 'ok'};
      for (const k of CASE_DETAIL_KEYS) if (k in detail.body) merged[k] = detail.body[k];
      const dp = detail.body.payload;
      // a held card's list form is cut (T-1563 backtest records; T-2243 read_views DESK_HELD_LIST_CUT: the idea's later
      // reasons, the plain block's next step and rupees): the case file takes the full ones
      const held = row.queueKind === 'held';
      if (s.payload && (held || typeof s.payload.backtest_family === 'string') && dp && typeof dp === 'object') {
        merged.payload = {...s.payload};
        for (const k of ['backtest_gate', 'backtest_hold', ...(held ? ['detail'] : [])]) if (dp[k] && typeof dp[k] === 'object') merged.payload[k] = dp[k];
      }
      if (held && detail.body.plain && typeof detail.body.plain === 'object') merged.plain = detail.body.plain;
      return {...row, src: merged};
    }
    return {...row, src: {...s, _detail: (detail && detail.state) || 'loading', _detail_reason: (detail && detail.reason) || null}};
  }
  // T-1184 (spec 7.3): the approve button's words, one place
  const APPROVE_LABEL = 'Monitor this idea';
  const APPROVE_MEANS = 'MarketMind monitors this alert for you (entry, stop, targets). It records your decision only: no order is placed, it is not a trade of yours and the gates still apply';
  // T-2507 (design 8.2 Desk, owner 31 Oct 2026): the strip answers "which idea do I take, watch or reject": Ready, Not
  // takeable now (with its most common reason), Alerts today and Favoured side; the page adds Room today (lib/room-today.js).
  // Open trades, the day net and losses in a row are Trades facts (the header carries the open count; the losses warning
  // banner stays on the Desk).
  // the short head of a blocking reason ("No live price: no quote" -> "no live price") and the most common one
  const reasonHead = r => { const t = String(r || '').split(/:| — | · /)[0].trim(); return t ? t[0].toLowerCase() + t.slice(1) : ''; };
  function topReason(rows) {
    const n = new Map();
    for (const r of rows) { const h = reasonHead(r.desk && r.desk.reason); if (h) n.set(h, (n.get(h) || 0) + 1); }
    return [...n.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] || '';
  }
  // T-1401: each KPI from one field the Desk already reads, with the age of that read and its basis. `reads`: {monitor,
  // monitorError, watch, niftyCtx, at: {source: epoch ms}, err: {source: message}}. The drawer body is the caller's (by id).
  function deskKpiFacts(desk, reads, now) {
    const d = reads || {}, at = d.at || {}, err = d.err || {};
    const lane = id => (desk && desk.lanes ? desk.lanes.find(l => l.id === id) : null) || {rows: [], total: 0};
    const mon = !d.monitorError && d.monitor ? at.monitor || null : null;
    const monReason = d.monitorError ? `Orchestrator not answering (${d.monitorError})` : '';
    const loading = !d.monitor && !d.monitorError;
    const dec = lane('decide'), wat = lane('watch');
    const newest = Math.max(0, ...dec.rows.map(r => r.sortAt || 0));
    const k = [];
    k.push({id: 'decide', label: 'Ready', loading, value: String(dec.total), unit: dec.total === 1 ? 'idea' : 'ideas', reason: monReason,
      change: newest ? `newest ${istClock(new Date(newest).toISOString())}` : '', state: dec.total ? 'dec' : 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor queue desk_action TAKE: every check passes (server verdict)', help: 'Ideas on which every check passes; nothing else is ever listed here'});
    const top = topReason(wat.rows);
    k.push({id: 'watch', label: 'Not takeable now', loading, value: String(wat.total), reason: monReason,
      change: wat.total && top ? top : '', state: 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor queue desk_action WATCH: each with its one blocking reason', help: 'Ideas you cannot take now; each row says what blocks it'});
    const day = deskDayLine(desk, d.monitor);
    k.push({id: 'alerts', label: 'Alerts today', loading, value: day.alerted === null ? null : String(day.alerted),
      reason: monReason || 'GET /monitor has no notification summary', change: day.info || '', state: 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor silenced (alerts that reached you today)', help: 'Idea alerts that reached you today; Review › Alert history lists every one'});
    const b = d.watch?.bias || null;
    const side = b && b.state !== 'UNAVAILABLE' && b.side ? ({CALLS: 'Calls', PUTS: 'Puts', NONE: 'None'}[b.side] || words(b.side)) : null;
    const watchAt = at.watch || null;
    const context = niftyContextCard(d.niftyCtx, {now, receivedAt: at.niftyCtx || null, error: err.niftyCtx, phase: desk.phase});
    const closedContext = !side && context.state === 'closed';
    k.push({id: 'nifty', label: 'Favoured side', loading: !watchAt && !err.watch && !closedContext, value: side || (closedContext ? 'Closed' : null),
      reason: closedContext ? context.line : b ? (b.reason || 'NIFTY bias unavailable') : 'GET /desk/watch not readable',
      change: closedContext ? context.age.text : b && b.since_ist ? `since ${b.since_ist}` : '', state: b && b.state === 'STALE' ? 'act' : 'info',
      asOf: closedContext ? now : watchAt && b && num(b.age_seconds) ? watchAt - b.age_seconds * 1000 : watchAt, staleAfterS: 600,
      source: 'GET /desk/watch bias (NIFTY context rule, closed 5-minute bars): context, not a price and not a signal', help: 'Which side the NIFTY context rule favours today; context only'});
    return k;
  }
  const api = Object.freeze({RETIRED_ALERT_TYPES, INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, SETTINGS, LANES: DESK_LANES, laneEmpty, SECTION_OF, sectionOf, FOLDED_BY_DEFAULT, FOLDED_ON_PHONE, ideaStage, endedCounts, laneOrder, lanesInOrder, viewRows, assetSections: R.assetSections, orderLane, stickyVerdict, groupAlerts, tierOfAlert, SERVICE_ALERT_KINDS, MONITORING_CAUSES, alertKindOf, serviceAlertText, severityTone, levelFacts, levelText, ideaSideOf, sizingFacts, stopFillFacts, premiumFacts, approachPlan, liquidityFacts, hardToExitLine, exitFactLines,
    unitOf, instrumentOf, plainOf, PLAIN_TONE, glossaryText, watchingRows, entryWaitRows, PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, pastResults, deskDayLine,
    levelsOfItem, displayName, phaseOf, expiryFacts, decidedEntriesToday, buildDesk, defaultSelection, neighbour, stripFacts, insightPill, dayStripFacts, disciplineFacts, caseSteps, whyLine,
    capFold, floodGroups, closedReview, riskDayFacts, cardFactLines, GLOSSARY, STEP_LEARN, decisionNote, horizonOf, infoAlertLine, silencedLine, keptForReview, composeTitle,
    carryFacts, GAP_TEXT,
    niftyContextCard, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT, familyEvidence, VERDICT_WORDS,
    ADVISORY_TEXT, lossPatternBanner, weakEntryOf, guardWarnings, dayReviewView, chaseOf, joinBacktestFamilies, joinSharedFacts,
    focusTarget, tradeFocusHref, srcBundle, caseEvents, indexQuoteOf, rowView, watchLaneView, FOOTER_SHORT, API_BASE, SOURCES, CASE_DETAIL_KEYS, caseDetailNeeded, withCaseDetail, deskKpiFacts});
  module.exports = api;
})();
