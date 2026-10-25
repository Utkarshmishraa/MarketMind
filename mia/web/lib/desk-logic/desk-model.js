"use strict";
// T-389.2 (docs/designs/T-389-orchestrator-desk-redesign.md sections 4.1, 6, 7, 8; trader review
// docs/reviews/2026-10/ux-T-389-trader-review.md): the PURE row model of desk v2. No DOM, no fetch, no storage, no clock of
// its own (the caller passes `now`). It turns the EXISTING endpoint payloads (/monitor, /inbox, /picks, /observed-signals,
// /premarket-plan, /ideas, /risk-budget, /session/mode) into one row per subject in five fixed lanes, and builds the seven
// case-file steps of a row. Decision support only: nothing here approves, sizes for execution, or orders anything; the
// "approval" field only says whether the UI may SHOW an Approve button (the server decides and records).
(function () {
  const F = require('./desk-format.js');
  const {num, money, price, signedMoney, words, hhmm, tsOf, kiteName, kiteExpiry, lotOf, queueKind, itemTimeIso,
    gateVerdict, gateValue, approveBlockReason, istDay} = F;
  // T-1655: the Desk list's row model (buildDesk and everything it uses) lives in desk-rows.js, shared with the Charts list
  const R = require('./desk-rows.js');
  const {stamp, SETTINGS, LANES, SECTION_OF, sectionOf, FOLDED_BY_DEFAULT, tierOfAlert, RETIRED_ALERT_TYPES,
    SERVICE_ALERT_KINDS, serviceKindOf, groupAlerts, signedNum, rText, premiumFacts,
    hardToExitLine, levelsOfItem, displayName, istClock, phaseOf, expiryFacts, positionLevels, LEVELS_UNAVAILABLE, positionPriceWord,
    PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, watchingRows, entryWaitRows,
    ideaStage, endedCounts, closedRows, orderLane, OPTION_SYM, FUTURE_SYM, sellMarked, ideaSideOf,
    INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, VERDICT_WORDS,
    familyEvidence, joinBacktestFamilies, decidedEntriesToday, buildDesk, capFold, floodGroups, marketClosed,
    productTag, HHMM_RE, closedReview, kv, decisionNote, dayLabel, ageText, setDeskNow} = R;
  // T-1348 (owner 22 Oct ~15:00: "redo the entire desk left section"): ONE list, in LANES order, on every layout; the footer
  // section folds (folded by default). T-1580: Take with care is never folded.
  const FOLDABLE_LANES = Object.freeze(['done']);
  // T-1601: a section's empty line, one text for its list and its KPI drawer on both Desks
  const laneEmpty = id => (LANES.find(l => l.id === id) || {}).empty || '';
  // The display order of the sections, which is also the j / k order and the "g then 1-4" numbering
  const laneOrder = () => LANES.map(l => l.id);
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
      const perLot = num(lotSize) ? points * lotSize : null;
      return {label, level, points, perLot, r: null};
    };
    return [one('SL', stop), ...(all ? targets || [] : (targets || []).slice(0, 3)).map((t, i) => one(`T${i + 1}`, t))];
  }
  function levelText(f) {
    if (!num(f.level)) return `${f.label} —`;
    if (!num(f.points)) return `${f.label} ${price(f.level)}`;
    const rupees = num(f.perLot) ? ` = ${signedMoney(f.perLot)}/lot` : ' (lot size unknown)';
    return `${f.label} ${price(f.level)} (${signedNum(f.points)}${rupees})`;   // T-887: points and rupees only
  }
  // T-400 sizing (design 5.1-5.6 and 9.1; review M1-M8), facts only since T-882 / T-887. The server's own block
  // (item.sizing from risk_budget.idea_sizing: all-in loss with charges and slippage, cash per lot, the lots the Kite cash
  // covers) is the only source of "lots that fit". Without it (a waiting row, an older server) nothing "fits" (review M3).
  // `oneR`, `oneRAvailable`, `cap`, `oneRText` and `capText` stay in the shape and are always null: no personal 1R or
  // capital cap exists, even when an older server body still carries one. Information only (D-006).
  const pctText = v => (num(v) ? `${(v * 100).toFixed(1)} %` : null);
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
        cashPerLot: s.cash_per_lot ?? null, worstCase: s.worst_case_per_lot ?? null, worstCaseR: null,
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
      lossPerLot: null, lossR: null, notional, cashPerLot: null, worstCase: null, worstCaseR: null, beAfter: null, beBefore: null, beTarget: null,
      oneR, oneRAvailable: null, cap, unavailable: {sizing: 'no server sizing block for this row'}, notes: [], source: src, oneRText, capText,
      text: 'Lots that fit: UNAVAILABLE (no server sizing for this row: Kite cash and charges unknown)'};
  }
  // T-882 (owner 16 Oct: no personal rules): no daily budget. The desk shows the open risk at the current stops of your
  // tracked trades (GET /api/orchestrator/risk-day) and never a P&L figure (owner decision Q3, T-612.7: P&L is on Trades).
  function riskDayFacts(rd) {
    if (!rd || typeof rd !== 'object') return {ok: false, text: 'Open risk UNAVAILABLE: /risk-day not loaded', strip: 'Open risk UNAVAILABLE (not loaded)', reason: 'not loaded'};
    const un = rd.unavailable || {};
    const known = num(rd.open_risk);
    const text = known ? `Open risk at the stops ${money(rd.open_risk)} (your tracked trades)` : `Open risk UNAVAILABLE: ${un.used || 'unknown'}`;
    const strip = known ? `Open risk ${money(rd.open_risk)}` : `Open risk UNAVAILABLE: ${un.used || 'unknown'}`;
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
      const bits = [tf.plan_exit_at ? `plan exit ${hhmm(tf.plan_exit_at)}${num(tf.minutes_to_plan_exit) ? ` (${tf.minutes_to_plan_exit} min)` : ''}` : `plan exit UNAVAILABLE (${un.plan_exit || 'unknown'})`,
        tf.mis_square_off_at ? `Zerodha MIS square-off ${tf.mis_square_off_at} (MIS only)` : null,
        tf.fo_close_at ? `F&O close ${tf.fo_close_at}` : null,
        // T-1450 (left from T-878): days to expiry in words, calendar and trading days named
        num(tf.dte_calendar) ? `${tf.dte_calendar} calendar day${tf.dte_calendar === 1 ? '' : 's'} to expiry${num(tf.dte_trading) ? ` (${tf.dte_trading} trading day${tf.dte_trading === 1 ? '' : 's'})` : ''}` : `days to expiry not available (${un.expiry || 'unknown'})`,
        tf.expires_today ? 'EXPIRES TODAY' : null].filter(Boolean);
      out.push(kv('Time', bits.join(' · '), tf.expires_today ? 'act' : ''));
      out.push(kv('Theta', num(tf.theta_to_plan_exit_rupees_per_lot)
        ? `${money(tf.theta_to_plan_exit_rupees_per_lot)}/lot to plan exit (MODELLED)${num(tf.theta_per_day_points) ? ` · ${signedNum(tf.theta_per_day_points)} pts/day` : ''}`
        : `UNAVAILABLE: ${un.theta || 'not computed'}`));
    }
    const ex = item?.exposure;
    if (ex) {
      if (ex.status === 'NONE') out.push(kv('Related', 'no open position of yours on a related underlying'));
      else if (ex.status === 'RELATED') {
        const rel = (ex.related || []).slice(0, 3).map(r => `you hold ${r.name} (${r.same_direction === false ? 'opposite direction' : r.same_direction ? 'same direction' : 'direction unknown'}${r.same_underlying ? ', same underlying' : ''})${num(r.rho) && !r.same_underlying ? ` · ρ ${r.rho.toFixed(2)}` : ''}`);
        out.push(kv('Related', `${rel.join(' · ')}${(ex.related || []).length > 3 ? ` · +${ex.related.length - 3} more` : ''}${num(ex.window_sessions) ? ` (${ex.window_sessions} sessions)` : ''} · together ${num(ex.combined_open_risk_r) ? `${ex.combined_open_risk_r.toFixed(2)} R` : `UNAVAILABLE${ex.reason ? ` (${ex.reason})` : ''}`}`, 'act'));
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
      const at = f.as_of ? ` · as of ${hhmm(f.as_of)}` : '';
      if (f.state !== 'OK' || !num(f.value)) return {label, full, text: `UNAVAILABLE: ${f.reason || 'no value'}`, tone: 'act'};
      const v = Number(f.value);
      const text = f.key === 'bid' || f.key === 'ask' ? price(v)
        : f.key === 'spread_pct' ? `${v.toFixed(2)}% of premium`
        : f.key === 'minutes_since_last_trade' ? `${v < 1 ? 'under 1' : v.toFixed(v < 10 ? 1 : 0)} min ago${f.last_trade_at ? ` at ${hhmm(f.last_trade_at)}` : ''}`
        : `${v.toLocaleString('en-IN', {maximumFractionDigits: 1})} lots`;
      return {label, full, text: `${text}${at}`, tone: ''};
    });
  }
  // T-976: an open option leg's exit value: the fresh best bid (a short leg: best ask), else the LTP labelled with why.
  function exitValueText(ev) {
    if (!ev || typeof ev !== 'object') return '';
    const side = ev.side === 'ask' ? 'best ask' : 'best bid';
    if (ev.basis === 'BEST_BID' || ev.basis === 'BEST_ASK') {
      return `${side} ${price(ev.price)}${num(ev.ltp) ? ` · LTP ${price(ev.ltp)}` : ''}${ev.as_of ? ` · as of ${hhmm(ev.as_of)}` : ''}`;
    }
    return `LTP ${num(ev.price) ? price(ev.price) : '—'} · ${side} ${ev.reason ? `UNAVAILABLE: ${String(ev.reason).replace(/^best (bid|ask) unavailable: /, '')}` : 'UNAVAILABLE'}`;
  }
  // T-1288: what an APPROACHING option row's entry and stop are, in words from the payload only (staged.py: the premium
  // entry and stop are set when the underlying breaks its previous-day level; a CE breaks above, a PE below). Null when
  // the row is not APPROACHING.
  function approachPlan(item, idea) {
    const lv = levelsOfItem(item, idea);
    if (!lv.approaching) return null;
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
  // T-501 (T-389): an unlinked fill with no stop of its own names the approved idea's stop, labelled, reference only
  function ideaStopText(r) { return num(r?.idea_stop?.stop) ? `NO STOP · idea stop ${price(r.idea_stop.stop)} (not yours)` : 'NO STOP'; }
  // the stream's last trade is its own state (keyed on the source, never the age): not delayed, not stale / alerts paused
  const isLastStreamTrade = r => (r?.price_source || r?.price?.source) === 'KITE_WS_TICK_LAST';
  // ── T-1359 (owner 22 Oct 2026: "user is not market expert"): the plain-language layer the server puts on each idea card
  // (item.plain: four traffic-light answers, the next step, rupees per lot). Read defensively: list reads may carry a
  // compact form, and an older server none (then null: the card shows what it showed before). ONE colour language:
  // GREEN fine, AMBER careful, RED against you, GREY unknown. Never a score.
  const PLAIN_TONE = Object.freeze({GREEN: 'good', AMBER: 'care', RED: 'bad', GREY: 'unk'});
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
    const r = p.rupees && typeof p.rupees === 'object' ? p.rupees
      : Array.isArray(p.rs) ? {at_stop: p.rs[0], at_t1: p.rs[1], at_t2: p.rs[2], lots_cash_allows: p.rs[3]} : {};
    const rs = v => (num(v) ? `${v < 0 ? '−' : '+'}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}` : '—');
    const rupees = [num(r.at_stop) && `at the stop ${rs(r.at_stop)}`, num(r.at_t1) && `at T1 ${rs(r.at_t1)}`, num(r.at_t2) && `at T2 ${rs(r.at_t2)}`].filter(Boolean);
    // the Money card (T-1361 spec 2.1 card 2): one line per level, a loss in red, a gain in green
    const rupeeLines = [[`Lose at the stop`, r.at_stop, 'bad'], ['Make at T1', r.at_t1, 'good'], ['Make at T2', r.at_t2, 'good']]
      .filter(([, v]) => num(v)).map(([k, v]) => [k, `${rs(v)} per lot`, v < 0 ? 'bad' : 'good']);
    return {answers, next: String(p.next_text || p.next || ''), rupeeLines, per: r.per ? `Per ${r.per}` : '', rupees: rupees.length ? `${rupees.join(' · ')}${r.per ? ` (${r.per})` : ' per lot'}` : '',
      lots: Number.isInteger(r.lots_cash_allows) ? `your cash allows ${r.lots_cash_allows} lot${r.lots_cash_allows === 1 ? '' : 's'}` : '',
      label: String(p.label || 'Facts in plain words - not advice')};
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
      case 'position': case 'closed': return heldInstrument(s);
      case 'ended': return itemInstrument(s);
      case 'waiting': {
        const k = String(s.idea?.kind || '').toUpperCase();
        if (k === 'EQUITY') return {kind: 'EQUITY', short: false};
        return k === 'OPTION' || s.idea?.contract || OPTION_SYM.test(String(s.tradingsymbol || '')) ? {kind: 'OPTION', short: false} : {kind: null, short: false};
      }
      case 'idea': case 'decided': return itemInstrument(s);
      case 'watch': return s.payload?.contract ? {kind: 'OPTION', short: false} : {kind: 'INDEX', short: false};   // a contract watch, or index levels
      case 'plan': return {kind: 'INDEX', short: false};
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
  // On load: first unacknowledged CRITICAL row, else the first open trade, else (pre-open) Today's plan, else the first row.
  function defaultSelection(desk) {
    const flat = desk.lanes.flatMap(l => l.rows).filter(r => r.kind !== 'closedGroup');
    const shown = new Set(flat.map(r => r.key));   // T-603: a CRITICAL row on another tab is not selected here (its banner shows on every tab)
    return (desk.criticalRows.find(r => shown.has(r.key)) || flat.find(r => r.lane === 'active') || (desk.phase.id === 'pre' && flat.find(r => r.kind === 'plan')) || flat[0] || null)?.key || null;
  }
  // j / k across lanes in display order; never wraps. `order` (T-606) is the lane-id display order (laneOrder()); without
  // it the model's LANES order is used.
  const lanesInOrder = (desk, order) => (Array.isArray(order) && order.length
    ? order.map(id => desk.lanes.find(l => l.id === id)).filter(Boolean) : desk.lanes);
  function neighbour(desk, key, step, order) {
    const flat = lanesInOrder(desk, order).flatMap(l => l.rows).filter(r => r.kind !== 'closedGroup').map(r => r.key);   // T-541: the fold row is a toggle, not a case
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
    return {realised: num(day.realised) ? day.realised : null, unrealised: num(day.unrealised) ? day.unrealised : null,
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
      const at = d.peak_realised_net_at ? hhmm(d.peak_realised_net_at) : null;
      giveBack = {ok: true, value: given, peak, r, pct, at,
        text: `Back ${money(given)}`,   // short so the strip stays one row at 1920; % and the peak are in the title
        title: `Given back from today's peak: ${money(given)}${pct !== null ? `, ${pct} % of the peak` : ''}. Peak realised net ${signedMoney(peak)}${at ? ` at ${at} IST` : ' (start of day)'}. Basis: ${basis}. A fact: no threshold, nothing is blocked (D-006).`};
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
    if (row.kind === 'position') {
      const r = row.src;
      for (const a of (r.alerts || [])) {
        if (/STOP_TRAIL|STOP_MOVED|TRAIL_MOVED|STOP_TO_COST/.test(String(a.type || ''))) out.push(`stop moved${num(a.price) ? ` to ${price(a.price)}` : ''} at ${hhmm(a.at)} (${words(a.type).toLowerCase()})`);
      }
      if (r.stop_trailed && num(r.initial_stop) && num(r.current_stop) && r.initial_stop !== r.current_stop) out.push(`stop ${price(r.initial_stop)} → ${price(r.current_stop)} (current stop)`);
    }
    const maxTrades = num(src.limits?.max_trades_per_day) ? src.limits.max_trades_per_day : null;
    if (num(day.entries_today)) out.push(`${day.entries_today} ${day.entries_today === 1 ? 'entry' : 'entries'}${row.kind === 'idea' ? ' so far' : ''} today (from your fills)${maxTrades ? ` · your advisory limit ${maxTrades}${day.entries_today > maxTrades ? ' (over; advisory, nothing is blocked)' : ''}` : ''}`);
    if (row.kind === 'position') {
      const r = row.src, last = src.limits?.last_entry_time;
      if (r.opened_at && typeof last === 'string' && HHMM_RE.test(last) && hhmm(r.opened_at) > last) out.push(`entered ${hhmm(r.opened_at)}, after the last entry time ${last} (advisory)`);
      if (/^(NRML|CNC)$/.test(String(r.product || '').toUpperCase()) && row.marketClosed) out.push(`${String(r.product).toUpperCase()} · carried overnight (not auto squared off)`);
      for (const b of (Array.isArray(r.verdict?.broken) ? r.verdict.broken : [])) {   // Tracker advisory rules (D-006): facts, never advice, never blocking
        const t = typeof b === 'string' ? words(b).toLowerCase() : (b && (b.text || b.label || words(b.code || b.rule || '').toLowerCase()));
        if (t && !out.some(x => x.toLowerCase() === String(t).toLowerCase())) out.push(`${t} (advisory rule)`);
      }
    }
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

  // 8 Oct 2026: this row's Tracker events, newest first; an event before this leg opened belongs to an earlier leg and
  // says so (e.g. the 14:45 "personal closed" of the leg before the 15:15 re-entry)
  function legEvents(r) {
    const opened = tsOf(r?.opened_at), leg = num(r?.leg_no) ? r.leg_no : null;
    return (Array.isArray(r?.alerts) ? r.alerts : []).filter(a => a && a.at).map(a => {
      const earlier = num(opened) && tsOf(a.at) < opened;
      return {at: a.at, tier: 'info', text: `${words(a.type).toLowerCase()}${num(a.price) ? ` at ${price(a.price)}` : ''}${earlier ? ` · earlier leg${leg && leg > 1 ? ` (leg ${leg - 1})` : ''}` : leg ? ` · leg ${leg}` : ''}`};
    }).sort((a, b) => tsOf(b.at) - tsOf(a.at));
  }
  // T-513 (re-review D-02/D-03): THE risk at the stop of an open leg, one field on every page = the Tracker's
  // risk_now.risk_at_stop (current open quantity x average entry to the CURRENT stop, entry + exit charges and exit
  // slippage). GET /risk-day serves the same figure per leg as -pnl_at_stop (daily_budget.compute, clipped at 0), which
  // is what /monitor rows (no risk_now) are matched to. Not this: risk.rupees_to_stop (first fill, entry stop, not
  // refreshed on adds) and sizing.risk_at_stop / one_lot_risk (entry stop, gross: an entry-size check).
  function riskAtStopNow(r, riskDay) {
    if (num(r?.risk_now?.risk_at_stop)) return Math.max(0, r.risk_now.risk_at_stop);
    const leg = ((riskDay || {}).legs || []).find(l => l && r && (l.name === r.name || l.name === r.tradingsymbol || l.name === r.display_name)) || null;
    return leg && num(leg.pnl_at_stop) ? Math.max(0, -leg.pnl_at_stop) : null;
  }
  // The Tracker's sizing record of a held leg (personal_trades.sizing_for): FACTS only (T-887), the rupees one lot and
  // the held quantity risk at the entry stop, gross. An older record's 1R, lot count or OVER_BUDGET / SKIP_SIZE flag is
  // ignored (no personal rule exists, T-882); `budget` is accepted and not read.
  function heldSizing(r) {
    const z = r?.sizing;
    if (!z || typeof z !== 'object') return '';
    const bits = [num(z.one_lot_risk) ? `1 lot ${money(z.one_lot_risk)}` : null, num(z.risk_at_stop) ? `held quantity ${money(z.risk_at_stop)}` : null].filter(Boolean);
    return bits.length ? `Entry size: ${bits.join(', ')} to the entry stop, before charges (information only, D-006).` : '';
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
        lines: [kv('Event', `${words(a.event_type)}${newest.count > 1 ? ` ×${newest.count}` : ''}`, crit ? 'crit' : ''), kv('Time', stamp(a.event_at)), ...(num(a.price) ? [kv('Price', price(a.price))] : [])],
        notes: [crit ? 'Rule stop reached. Your decision; MarketMind places no orders.' + (readOnly ? '' : ' A CRITICAL alert can be acknowledged, never snoozed.') : '',
          isSnoozed(newest.id) ? 'Snoozed: quiet until the snooze ends.' : '', row.alerts.length > 1 ? `${row.alerts.length} alert groups on this row; all are in "this row's events".` : ''].filter(Boolean),
        actions: acts, group: newest,
        headline: [kv('Event', `${words(a.event_type)}${newest.count > 1 ? ` ×${newest.count}` : ''}`, crit ? 'crit' : newest.tier === 'action' ? 'act' : ''), kv('Time', hhmm(a.event_at)),
          ...(num(a.price) ? [kv('Price', price(a.price))] : []), ...(isAcked(newest) ? [kv('Status', 'ACKNOWLEDGED')] : isSnoozed(newest.id) ? [kv('Status', 'SNOOZED')] : [])]});
    } else if (kind === 'idea') steps.push({n: 1, id: 'alert', title: 'Alert', state: row.approvable ? 'dec' : 'done', chip: {text: row.chip.text, tone: row.chip.tone}, lines: [kv('Event', `${words(row.src.payload?.event_type || 'new idea')} · ${stamp(itemTimeIso(row.src))}`)], notes: [row.approvable ? 'New idea to approve (needs decision; no sound).' : 'Information.'], actions: [],
      headline: [kv('Event', words(row.src.payload?.event_type || 'new idea')), kv('Detected', hhmm(itemTimeIso(row.src))),
        kv('Tier', row.approvable ? 'DECIDE (no siren)' : row.chip.text, row.approvable ? '' : row.chip.tone === 'crit' ? 'crit' : row.chip.tone === 'act' ? 'act' : ''),
        ...(row.soundNote ? [kv('Sound', row.soundNote)] : [])]});
    else if (row.lane === 'ended' && row.stage) steps.push({n: 1, id: 'alert', title: 'Ended', state: 'done', chip: {text: row.stage.label, tone: row.chip.tone}, lines: [kv('Ended', `${row.stage.label}${row.stage.at ? ` ${hhmm(row.stage.at)}` : ''}`), ...(row.stage.reason ? [kv('Reason', row.stage.reason)] : []), ...(row.stage.paperText ? [kv('Paper', row.stage.paperText)] : [])],
      notes: ['Ended today: read-only. It stays listed in the time order it first fired (D-05).', row.stage.paper ? 'Paper: the engine kept tracking an idea you did not approve; its result is information only and never sounds.' : ''].filter(Boolean), actions: [],
      headline: [kv('Ended', `${row.stage.label}${row.stage.at ? ` ${hhmm(row.stage.at)}` : ''}`, row.chip.tone === 'crit' ? 'crit' : ''), ...(row.stage.reason ? [kv('Reason', row.stage.reason)] : []), ...(row.stage.paperText ? [kv('Paper', row.stage.paperText)] : []), kv('First fired', row.sortAt > 0 ? hhmm(new Date(row.sortAt).toISOString()) : 'UNKNOWN')]});
    else steps.push({n: 1, id: 'alert', title: 'Alert', state: 'done', chip: {text: 'NONE', tone: 'mute'}, lines: [], notes: [kind === 'pick' || kind === 'observed' || kind === 'watch' || kind === 'plan' || kind === 'approaching' ? 'Information only; no acknowledgement needed.' : 'No alert on this row.'], actions: [],
      headline: [], chipText: 'Alert · none'});
    const watchKind = ['watch', 'pick', 'observed', 'plan', 'approaching'].includes(kind);
    // 2 Idea
    if (kind === 'idea' || kind === 'waiting' || (kind === 'position' && row.src.idea) || kind === 'decided' || kind === 'ended') {
      const it = kind === 'idea' || kind === 'decided' || kind === 'ended' ? levelsOfItem(row.src, row.idea) : null;
      const idea = kind === 'idea' || kind === 'ended' ? row.idea || {} : row.src.idea || {};
      const entry = it ? it.entry : idea.entry, stop = it ? it.stop : idea.stop, targets = it ? it.targets : idea.targets || [];
      const c = it ? it.c : idea.contract;
      const lot = lotOf(c?.lot_size, row.src.liquidity?.lot_size, row.src.lot_size);
      // T-652: an option idea is a long option (entry above, loss below the entry, profit at the targets) even when the
      // engine's payload side says SELL (= a bearish long PE); only a stock short or a short-marked option is SELL
      const sd = ideaSideOf(row.src, {...idea, contract: c}, kind === 'position' && num(row.src.quantity) && row.src.quantity < 0);
      const side = sd.side, below = side === 'SELL';
      const facts = levelFacts({entry, stop, targets, lotSize: lot, side});
      const reasons = (it?.d?.reasons || idea?.reasons || []).slice(0, 5);
      const knownSide = sd.option || (it?.pay?.side ?? idea?.side) != null;
      const appr = kind === 'idea' ? approachPlan(row.src, row.idea) : null;   // T-1288
      steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: kind === 'position' ? 'AS APPROVED' : knownSide ? sd.label : 'IDEA', tone: 'info'},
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
    } else if (kind === 'position') {
      const ideaStep = NA(2, 'idea', 'Idea', `Personal trade; no MIA idea linked${row.src.hint ? ` · ${row.src.hint.note || 'matches an MIA idea'} (not approved)` : ''}.`, 'personal trade, no MIA idea');
      if (!readOnly && row.adoptableIdeaId) ideaStep.actions = [{id: 'adopt', label: 'Track with this plan', ideaId: row.adoptableIdeaId, positionId: row.positionId}];
      steps.push(ideaStep);
    }
    else if (watchKind) steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: 'INFORMATION ONLY', tone: 'info'}, lines: watchLines(row), notes: ['Information only: nothing to approve.'], actions: [],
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
      // T-1578: a held card says what approving it needs (row.approval, heldApproval), never a fixed "not approvable"
      const heldTag = row.approvable ? 'approve needs a written reason' : 'not approvable';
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
      if (bg && bg.verdict !== 'N/A') lines.push(kv('Backtest gate', `${bg.verdict} · ${bg.reason || bg.code || ''} · mode ${bg.mode || '?'}${row.queueKind === 'held' ? ` · HELD: ${heldTag}` : ''}`, row.queueKind === 'held' ? 'act' : ''));
      else if (row.queueKind === 'held') {
        const hold = item.payload?.backtest_hold || {};
        lines.push(kv('Backtest gate', `HELD · ${hold.reason || hold.code || 'no reason recorded'} · HELD: ${heldTag}`, 'act'));
      }
      if (row.queueKind === 'held') hl.push(kv('Backtest gate', `HELD · ${heldTag}`, 'act'));
      const liq = liquidityFacts(item);
      if (liq) {
        lines.push(kv('Quote', `${liq.verdict} · bid ${price(liq.bid)} / ask ${price(liq.ask)}${liq.asOf ? ` · as of ${stamp(liq.asOf)}` : ''}`, liq.verdict === 'OK' ? '' : 'act'));
        lines.push(kv('Spread', num(liq.spread) ? `${price(liq.spread)} = ${money(liq.perLot)}/lot${num(liq.pctOfRisk) ? ` (${liq.pctOfRisk.toFixed(1)}% of the 1-lot risk)` : ''}${num(liq.spreadPct) ? ` · ${liq.spreadPct.toFixed(2)}%${num(liq.limits.max_spread_pct) ? ` (limit ≤ ${liq.limits.max_spread_pct}%)` : ''}` : ''}` : 'no two-sided quote'));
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
        if (hl.length < 4) hl.push(kv('Premium', num(p.vsEntry) ? `${p.vsEntry > 0 ? '+' : p.vsEntry < 0 ? '−' : ''}${Math.abs(p.vsEntry).toFixed(1)} % vs entry${num(p.limit) ? ` (chase ${p.limit} %)` : ''}${p.chase ? ' · CHASE' : ''}` : p.text, p.chase ? 'act' : ''));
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
    } else if (kind === 'position' && row.src.idea) steps.push({n: 3, id: 'evidence', title: 'Evidence', state: 'done', chip: {text: 'AS AT APPROVAL', tone: 'info'}, lines: [], notes: ['The checks ran when you approved the idea; see the idea in Review → Session outcomes.'], actions: [],
      headline: [], chipText: 'Evidence · as at approval'});
    else if (kind === 'position') steps.push(NA(3, 'evidence', 'Evidence', 'No gate ran: you took this trade yourself.', 'no gate (your own trade)'));
    else if (kind === 'pick' || kind === 'observed' || kind === 'approaching') steps.push(NA(3, 'evidence', 'Evidence', 'Selection rule UNPROVEN; no gate runs on watch rows.', 'UNPROVEN, no gate'));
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
        ? `risk to stop ${money(sz.lossAtStop)} + charges ${money(sz.costs)} + slippage ${money(sz.slippage)} = ${money(sz.lossPerLot)}`
        : num(sz.lossAtStop) ? `risk to stop ${money(sz.lossAtStop)}; all-in loss UNAVAILABLE (${sz.unavailable.costs || sz.unavailable.slippage || sz.unavailable.sizing || 'charges unknown'})` : `UNAVAILABLE: ${sz.unavailable.levels || 'entry, stop or lot size missing'}`;
      const be = num(sz.beAfter) ? `${pctText(sz.beAfter)} after costs${num(sz.beBefore) ? ` (${pctText(sz.beBefore)} before)` : ''}${sz.beTarget ? ` at ${sz.beTarget}` : ''}`
        : `UNAVAILABLE: ${sz.server ? 'all-in loss or target unknown' : 'no server sizing for this row'}`;
      // T-1120 (owner 23 Oct): the server's one plain line of account facts (risk_budget.entry_facts); never a size
      const ef = row.src.sizing && typeof row.src.sizing.entry_facts?.text === 'string' ? row.src.sizing.entry_facts : null;
      const factsLine = ef ? ef.text : `unknown: ${row.src?._detail === 'error' ? "the card's evidence read failed" : ['PENDING_APPROVAL', 'HELD_BACKTEST'].includes(row.src?.status) ? 'the server sent no sizing facts (its Kite cash read failed)' : 'sizing facts are built for cards waiting for your decision only'}`;
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: sz.fit === 'DOES_NOT_FIT' ? 'warn' : 'done', chip: {text: 'ADVISORY', tone: 'info'},
        // T-882 / T-887 (owner 16 Oct: no personal rules): facts only
        lines: [...(kind === 'idea' ? [kv('Sizing facts', factsLine, ef && !Object.keys(ef.unknown || {}).length ? '' : 'act')] : []),
          kv('Open risk', rd.text, rd.ok ? '' : 'act'),
          kv('1 lot', oneLot),
          kv('Kite cash', num(budget?.live_cash) ? `${money(budget.live_cash)}${budget.capital?.live_cash_as_of ? ` (${hhmm(budget.capital.live_cash_as_of)})` : ''}` : `UNAVAILABLE (${(budget?.unavailable || {}).live_cash || 'not read'})`, num(budget?.live_cash) ? '' : 'act'),
          ...(num(sz.modelled) ? [kv('Sized on', `${sz.sizedOn || 'the larger loss'} · modelled invalidation loss ${money(sz.modelled)} (MODELLED)`)] : []),
          kv('Lots that fit', sz.text, sz.fit === 'DOES_NOT_FIT' ? 'act' : sz.fit === 'UNAVAILABLE' ? 'act' : ''),
          kv('Worst case', num(sz.worstCase) ? `${money(sz.worstCase)} per lot if the premium goes to zero` : `UNAVAILABLE${sz.server ? ' (buy charges unknown)' : ' (no server sizing)'}`),
          kv('Break-even', be),
          ...cardFactLines(row.src),
          kv('Capital', `1 lot ${money(sz.notional)}`)],
        notes: [`Source: ${sz.source}; today GET /api/orchestrator/risk-day. Facts only (T-882): no personal limit applies; nothing is enforced or ordered. The stop is never tightened to fit.`,
          ...(row.src?._detail === 'error' ? [`The card's evidence read failed (${row.src._detail_reason || 'network'}): server sizing and card facts are missing until it answers (retrying).`] : []),
          ...(sz.notes || []), ...disc], actions: [],
        headline: [
          kv('1 lot loses', num(sz.lossPerLot) ? `${money(sz.lossPerLot)} all-in` : num(sz.lossAtStop) ? `${money(sz.lossAtStop)} to stop · charges UNAVAILABLE` : 'UNAVAILABLE', num(sz.lossPerLot) ? '' : 'act'),
          kv('Lots that fit', sz.fit === 'DOES_NOT_FIT' ? '0 (less than one lot)' : num(sz.fits) ? `${sz.fits}${sz.binding ? ` · ${sz.binding}` : ''}` : `UNAVAILABLE${sz.atMost ? ` · at most ${sz.atMost.lots}` : ''}`, num(sz.fits) && sz.fit !== 'DOES_NOT_FIT' ? '' : 'act'),
          kv('Kite cash', num(budget?.live_cash) ? money(budget.live_cash) : 'UNAVAILABLE', num(budget?.live_cash) ? '' : 'act'),
          kv('Worst case', num(sz.worstCase) ? `${money(sz.worstCase)}/lot (${it.c ? 'premium' : 'price'} to 0)` : 'UNAVAILABLE', num(sz.worstCase) ? '' : 'act')]});
    } else if (kind === 'position') {
      // T-400 review M1: risk at the current stop is measured from the AVERAGE ENTRY (with charges, from /risk-day when it
      // has this leg), never from the LTP; a missing stop is UNKNOWN, never zero.
      const r = row.src, stop = r.current_stop ?? r.stop;
      const leg = ((src.riskDay || {}).legs || []).find(l => l && (l.name === r.name || l.name === r.tradingsymbol)) || null;
      const sign = r.side === 'SELL' ? -1 : 1;
      const gross = num(stop) && num(r.avg_price) && num(r.quantity) ? sign * (stop - r.avg_price) * Math.abs(r.quantity) : null;
      // T-887: rupees only (no R against a personal 1R); the trade's own R is the separate "Trade R now"
      const atStop = leg && num(leg.pnl_at_stop) ? `${signedMoney(leg.pnl_at_stop)} if the stop ${price(stop)} fills (from entry ${price(r.avg_price)}, charges and slippage included)`
        : num(gross) ? `${signedMoney(gross)} if the stop ${price(stop)} fills (from entry ${price(r.avg_price)}, gross: charges not included${leg?.reason ? `: ${leg.reason}` : ''})` : 'UNKNOWN: no stop set';
      const tradeRNow = num(r.r_multiple_now) ? r.r_multiple_now : null;   // the Tracker's risk_now.r_multiple_now: one trade R everywhere (9 Oct)
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: num(stop) ? 'done' : 'warn', chip: {text: num(stop) ? 'AT CURRENT STOP' : 'UNKNOWN', tone: num(stop) ? 'info' : 'act'},
        lines: [kv('At current stop', atStop, num(stop) ? '' : 'act'), kv('Trade R now', num(tradeRNow) ? `${rText(tradeRNow).replace(' R', '')} (LTP ${price(r.ltp)})` : 'R unknown (no stop at entry)'),
          // T-976: what an exit gets now: the fresh best bid (short: best ask), the LTP only as a labelled fallback
          ...(r.exit_value ? [kv('Exit value', exitValueText(r.exit_value), /^BEST_/.test(r.exit_value.basis) ? '' : 'act'),
            ...(num(r.exit_value.value) ? [kv('Exit total', `${money(r.exit_value.value)} for ${Math.abs(r.quantity)} qty at the ${r.exit_value.basis === 'LTP' ? 'LTP' : r.exit_value.side}`)] : [])] : []),
          ...(r.exit_liquidity ? exitFactLines(r.exit_liquidity.facts).map(f => kv(f.label, f.text, f.tone)) : [])],
        notes: [heldSizing(r) || 'Entry sizing: not in this record (the stop is unknown).', ...disciplineFacts(row, src, now)], actions: [],
        headline: [
          kv('At current stop', leg && num(leg.pnl_at_stop) ? `${signedMoney(leg.pnl_at_stop)} (with charges)` : num(gross) ? `${signedMoney(gross)} (gross)` : 'UNKNOWN: no stop set', num(stop) ? '' : 'act'),
          kv('Trade R now', num(tradeRNow) ? rText(tradeRNow) : 'UNKNOWN (no stop at entry)', num(tradeRNow) ? (tradeRNow > 0 ? 'up' : tradeRNow < 0 ? 'down' : '') : 'act'),
          kv('Stop', num(stop) ? `${price(stop)}${r.stop_trailed ? ' (trailed)' : ''}` : ideaStopText(r), num(stop) ? 'crit' : 'act'),
          ...(r.exit_value ? [kv('Exit value', exitValueText(r.exit_value), /^BEST_/.test(r.exit_value.basis) ? '' : 'act')] : [])]});
    } else steps.push(NA(4, 'risk', 'Risk and size', 'Not applicable to this row.'));
    // 5 Decision. T-1184 (owner 24 Oct, spec 7.3): approving = "I want MarketMind to monitor this system alert"; never an
    // order, never "you own the position", never a way past the gates
    if (kind === 'idea') {
      const acts = [];
      if (!readOnly && row.approval.mode === 'approve') acts.push({id: 'approve', label: APPROVE_LABEL, title: `${APPROVE_LABEL}: ${APPROVE_MEANS}`, item: row.src});
      if (!readOnly && row.approval.mode === 'override') acts.push({id: 'override', label: 'Monitor anyway (write a reason)', title: 'Recorded only; nothing is ordered. The server checks the reason.', item: row.src, minChars: src.limits?.idea_gate?.min_override_chars ?? 1});
      if (!readOnly && row.approval.mode !== 'none') acts.push({id: 'reject', label: 'Reject', item: row.src});
      steps.push({n: 5, id: 'decision', title: 'Decision', state: row.approval.mode !== 'none' ? 'dec' : 'done', chip: {text: row.approval.mode !== 'none' ? 'YOUR DECISION' : 'NOT APPROVABLE', tone: row.approval.mode !== 'none' ? 'dec' : 'mute'},
        lines: [], notes: [row.approval.reason, readOnly && row.approval.mode !== 'none' ? 'Read-only here: approve or reject on the desk PC (remote writes are refused).' : '', `${APPROVE_LABEL}: ${APPROVE_MEANS}.`].filter(Boolean), actions: acts,
        headline: row.approval.mode !== 'none'
          ? [kv('Status', readOnly ? 'YOUR DECISION · on the desk PC' : 'YOUR DECISION', 'dec'),
            ...(row.approval.mode === 'override' ? [kv('Needs', `a written reason (≥ ${src.limits?.idea_gate?.min_override_chars ?? '?'} characters)`, 'act')] : []),
            ...(row.approval.short ? [kv('Note', row.approval.short, 'act')] : []), kv('Records', 'your decision only · nothing is ordered')]
          : [kv('Status', row.chip.text, row.chip.tone === 'crit' ? 'crit' : row.chip.tone === 'act' ? 'act' : ''), kv('Why', row.approval.short || row.approval.reason)]});
    } else if (kind === 'waiting' || (kind === 'position' && row.src.link)) {
      const at = kind === 'waiting' ? row.src.approved_at : row.src.link?.entered_at;
      steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: 'APPROVED', tone: 'info'}, lines: [], notes: [`Approved by you${at ? ` (${stamp(at)})` : ''} · recorded only.`], actions: [],
        headline: [kv(kind === 'waiting' ? 'Approved' : 'Approved · entered', at ? hhmm(at) : 'time UNKNOWN'), kv('Records', 'your decision only · nothing is ordered')]});
    } else if (kind === 'decided' || kind === 'ended') steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: words(row.src.status), tone: 'mute'}, lines: [], notes: [decisionNote(row.src)], actions: [],
      headline: [kv('Status', `${words(row.src.status)}${row.src.decided_at ? ` ${hhmm(row.src.decided_at)}` : ''}`), ...(row.src.decision_note ? [kv('Reason', decisionNote(row.src).replace(/^[a-z ]+:\s*/, ''))] : []),
        ...(kind === 'ended' && row.stage?.approved != null ? [kv('Approved', row.stage.approved ? 'yes' : 'no (paper)')] : [])]});
    else if (watchKind) steps.push(NA(5, 'decision', 'Decision', 'No Monitor / Reject: information only, watch only.', 'information only'));
    else steps.push(NA(5, 'decision', 'Decision', 'Nothing to approve.', 'nothing to approve'));
    // 6 My trade
    if (kind === 'position') {
      const r = row.src, lv = positionLevels(r), t = lv.targets, stop = lv.stop;
      const stale = row.stale;
      const asOfText = row.asOf ? hhmm(row.asOf) : '?';
      const exits = row.alerts.filter(g => /TIME_EXIT|EXPIRY_EXIT/.test(String(g.latest.event_type)));
      steps.push({n: 6, id: 'trade', title: 'My trade', state: stale ? 'warn' : row.chip.tone === 'crit' ? 'now' : 'done', chip: {text: row.chip.text, tone: row.chip.tone},
        lines: [kv('Fills', `${r.side || ''} ${r.quantity ?? '—'}${num(r.lots) ? ` (${r.lots} lot × ${lotOf(r.lot_size) ?? '?'})` : ''} @ ${price(r.avg_price)}${r.opened_at ? ` · ${stamp(r.opened_at)}` : ' · carried'}`),
          kv('LTP', `${price(r.ltp)}${row.marketClosed ? ' · market closed (last price at the close)' : stale ? ` · STALE as of ${asOfText}` : ''}`, stale ? 'stale' : ''),
          kv('Current stop', num(stop) ? `${price(stop)}${r.stop_trailed && num(r.initial_stop) ? ` (initial ${price(r.initial_stop)}, trailed)` : ''}` : lv.unavailable ? LEVELS_UNAVAILABLE : ideaStopText(r), num(stop) ? '' : 'act'),
          kv('Targets', t.map(price).join(' / ') || '—'),
          // T-758: the broker's own GTT exit plan as a visible line beside MIA's stop (the full wording stays in the note)
          ...(r.broker_gtt?.status === 'AVAILABLE' && (r.broker_gtt.triggers || []).length ? [kv('Broker GTT', [...(r.broker_gtt.triggers || []).map(g =>
            `${/STOP/.test(String(g.label)) ? 'SL' : /TARGET/.test(String(g.label)) ? 'Target' : words(g.label)} ${price(g.trigger)}${g.covers_position ? '' : ' (partial)'}`),
            `qty ${r.broker_gtt.triggers[0].quantity ?? '—'}`].join(' · '))] : []),
          ...(exits.length ? [kv('Exit rule', `${words(exits[0].latest.event_type)} at ${stamp(exits[0].latest.event_at)} · your decision`, 'act')] : [])],
        notes: [row.marketClosed ? `Market closed · last price ${price(r.ltp)} at the close; alerts resume at the next open.` : '', stale ? `Prices ${num(r.quote_age_seconds) ? Math.round(r.quote_age_seconds) : '?'} s old (limit ${src.monitor?.config?.quote_stale_seconds ?? '?'} s): stop/target alerts paused (the Tracker raises no price alert from a stale quote).` : '',
          r.broker_gtt?.status === 'AVAILABLE' ? `Broker GTT: ${(r.broker_gtt.triggers || []).map(t => `${words(t.label)} ${price(t.trigger)} · limit ${price(t.price)} · qty ${t.quantity}${t.covers_position ? '' : ' (partial)'}`).join(' / ')}. Broker triggers are separate from MIA rules; execution is not guaranteed.` : '',
          Array.isArray(r.early_exit?.active) && r.early_exit.active.length ? `Early-exit warning: ${r.early_exit.active[0].reason}. Review the position; this is not a stop.` : '',
          r.link ? `${r.link.adopted_after_entry ? 'Adopted after entry · ' : 'Linked to '}MIA idea ${r.idea?.name || r.link.idea_id}.` : ''].filter(Boolean),
        actions: [], bar: {stop, entry: r.avg_price, ltp: r.ltp, t1: t[0]},
        ladder: {unit: instrumentOf(row).kind === 'EQUITY' ? 'price' : 'premium', entry: num(r.avg_price) ? r.avg_price : null, stop: num(stop) ? stop : null, targets: t.filter(num).slice(0, 3),
          ltp: num(r.ltp) ? r.ltp : null, ltpLabel: stale ? 'LTP (STALE)' : 'LTP'},
        headline: [kv('Fills', `${r.side || ''} ${r.quantity ?? '—'}${num(r.lots) ? ` (${r.lots} lot)` : ''} @ ${price(r.avg_price)}`.trim()),
          kv('LTP', `${price(r.ltp)}${row.marketClosed ? ' · market closed' : stale ? ` · STALE as of ${asOfText}` : num(r.quote_age_seconds) ? '' : ' · age UNKNOWN'}`, stale ? 'stale' : ''),
          kv('Stop', num(stop) ? `${price(stop)}${r.stop_trailed ? ' (trailed)' : ''}` : ideaStopText(r), num(stop) ? 'crit' : 'act'),
          exits.length ? kv('Exit rule', `${words(exits[0].latest.event_type)} ${hhmm(exits[0].latest.event_at)}`, 'act') : kv('Targets', t.map(price).join(' / ') || 'none set', t.length ? 'up' : 'act')]});
    } else if (kind === 'waiting') {
      const acts = readOnly ? [] : [{id: 'took', label: 'I took this', link: row.src.link_id}, {id: 'skip', label: 'Skip', link: row.src.link_id}];
      steps.push({n: 6, id: 'trade', title: 'My trade', state: 'dec', chip: {text: 'NOT ENTERED', tone: 'info'}, lines: [kv('Lapses', F.leftText(row.src.lapse_at))],
        notes: ['Buy in Kite (you place the order); an exact-symbol buy links automatically, otherwise use "I took this". Bookkeeping only.'], actions: acts,
        headline: [kv('Status', 'NOT ENTERED'), kv('Lapses', F.leftText(row.src.lapse_at), 'act')]});
    } else if (kind === 'closed') steps.push({n: 6, id: 'trade', title: 'My trade', state: 'done', chip: {text: 'CLOSED', tone: 'mute'}, lines: [kv('Fills', `${price(row.src.avg_price)} → ${price(row.src.exit_price)}`), kv('P&L', `${signedMoney(row.src.pnl)} (gross)`)], notes: [], actions: [],
      headline: [kv('Closed', hhmm(row.src.closed_at)), kv('Exit', `${price(row.src.avg_price)} → ${price(row.src.exit_price)}`)]});
    else steps.push(NA(6, 'trade', 'My trade', kind === 'idea' ? 'Not entered.' : 'No trade of yours on this row.', kind === 'idea' ? 'not entered' : 'none'));
    // 7 Outcome
    const oc = row.ideaId && src.outcomes ? (src.outcomes.items || []).find(x => x.idea_id === row.ideaId) : null;
    if (oc) steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'done', chip: {text: words(oc.outcome || oc.status || 'RECORDED'), tone: 'info'}, lines: Object.entries(oc).filter(([k, v]) => ['outcome', 'r_multiple', 'net_rupees_1_lot', 'reason'].includes(k) && v != null).map(([k, v]) => kv(words(k), String(v))), notes: ['From your own rules and fills, not advice.'], actions: [],
      headline: Object.entries(oc).filter(([k, v]) => ['outcome', 'r_multiple', 'net_rupees_1_lot', 'reason'].includes(k) && v != null).slice(0, 4).map(([k, v]) => kv({outcome: 'Outcome', r_multiple: 'Trade R', net_rupees_1_lot: 'Net, 1 lot', reason: 'Reason'}[k], k === 'net_rupees_1_lot' && num(v) ? `${signedMoney(v)} (after costs)` : k === 'r_multiple' && num(v) ? rText(v) : words(String(v))))});
    else if (kind === 'position') steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'open', chip: {text: 'OPEN', tone: 'mute'}, lines: [], notes: ['Written after the trade closes.'], actions: [],
      headline: [], chipText: 'Outcome · open (written after it closes)'});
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
      kv('Stop', num(stop) ? `${price(stop)}${num(sl.perLot) ? ` · ${signedMoney(sl.perLot)}/lot` : ''}` : 'UNKNOWN', num(stop) ? 'crit' : 'act'),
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
    if (row.kind === 'plan') {
      const n = s.backdrop?.indices?.NIFTY || {};
      return [kv('NIFTY', `${price(n.spot)}${num(n.gap_pct) ? ` · gap ${n.gap_pct.toFixed(2)}%` : ''} · PDH ${price(n.pdh)} · PDL ${price(n.pdl)}`),
        kv('Regime', `${words(s.backdrop?.regime?.canonical || 'unknown')} (${words(s.backdrop?.regime?.confidence || '?').toLowerCase()})`),
        kv('India VIX', num(s.backdrop?.india_vix?.value) ? price(s.backdrop.india_vix.value) : `UNAVAILABLE${s.backdrop?.india_vix?.reasons?.value ? `: ${s.backdrop.india_vix.reasons.value}` : ''}`),
        kv('F&O ban', s.calendar?.fno_ban == null ? `UNKNOWN: ${s.calendar?.reasons?.fno_ban || 'not loaded'}` : `${String((s.calendar.fno_ban || []).length ?? s.calendar.fno_ban)}${s.calendar?.fno_ban_label ? ` · ${s.calendar.fno_ban_label}` : ''}`, s.calendar?.fno_ban_label ? 'act' : ''),
        kv('Risk budget', s.risk?.words || '—'),
        ...(s.checklist || []).map(c => kv(c.label, `${c.state}${c.detail ? ` · ${c.detail}` : ''}`, c.state === 'BLOCK' ? 'act' : ''))];
    }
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
    ['SHADOW mode', 'Signals are recorded and analysed; nothing is sent outside the app, nothing is traded.', 'The default; it cannot be changed from a page.', 'CLAUDE.md safe defaults; risk.yaml'],
    ['UNAVAILABLE / fail-closed', 'A check that could not run. Fail-closed means it counts as not passed.', 'Alert-quality gates never show PASS with an UNAVAILABLE check; approving needs a written reason, or is impossible if BLOCKED.', 'D-006; risk_gate.py'],
    ['Lots that fit', 'How many lots your Kite cash covers at one lot\'s cash cost (premium + buy charges).', 'Facts only: no personal limit applies (T-882). Information only.', 'risk_budget.py idea_sizing; T-882'],
    ['Alert tiers', 'CRITICAL interrupts; ACTION is visible and quiet; DECIDE is a highlight; INFO never interrupts.', 'Only alerts about trades you hold can be CRITICAL or ACTION. Square, triangle, diamond, circle: the shape carries the tier, not only the colour.', 'alerts.yaml tiers'],
    ['Early-exit warning', 'A prompt that something moved against an open trade before the stop.', 'Display only; never moves the stop. Review the position; it is not a stop.', 'T-331; early_exit.yaml'],
    ['Rule match (unproven)', 'A rule found the setup; that does not mean it makes money.', 'Shown with backtest n and the after-cost result; "edge NONE SHOWN" is the default.', 'D-008, D-009; T-363'],
    ['Stop-limit entry', 'Buy only if the premium trades up to a trigger; the limit caps the price paid.', '"Above 96.00" means a stop-limit trigger at 96.00, never a plain limit (which fills at once below).', 'Trader review 7 Oct, item 2'],
    ['CHASE', 'The live premium is further above the entry than the chase limit allows.', 'The limit is the risk gate\'s premium_chase check (risk.yaml entry.max_premium_chase_percent); the desk never uses a number of its own.', 'risk.yaml; risk_gate.py'],
  ]);
  const WHY_BY_CHIP = {
    'STOP REACHED': ['You hold this trade and its price reached the rule stop, so it is CRITICAL. The decision to exit is yours.', 'alerts.yaml tiers.critical', 'Stop and trail'],
    'T1 HIT': ['Plan rule: Target 1 was reached on a trade you hold. Your decision.', 'alerts.yaml tiers.action', 'Stop and trail'],
    'STOP NEAR': ['The price is close to the rule stop of a trade you hold.', 'alerts.yaml tiers.action', 'Stop and trail'],
    'EARLY EXIT': ['An early-exit condition fired on this trade before its stop. Review the position; it is not a stop.', 'early_exit.yaml (T-331)', 'Early-exit warning'],
    'NO STOP': ['No stop is set for this position, so its risk is UNKNOWN and no stop alert can fire.', 'Tracker levels (T-335)', 'Stop and trail'],
    'TIME EXIT': ['The plan\'s time rule for this trade was reached. Your decision; its tier is unchanged until you decide (Q3).', 'ideas.yaml exits / alerts.yaml', 'Alert tiers'],
    'EXPIRY EXIT': ['The contract is near its expiry rule. Your decision; its tier is unchanged until you decide (Q3).', 'ideas.yaml options (expiry week: exit at the F&O close, T-1610)', 'Alert tiers'],
    'CONTRACT?': ['The contract you hold is not listed as valid any more. It is still shown because you hold it.', 'contract_validity.py', 'UNAVAILABLE / fail-closed'],
    DECIDE: ['A rule matched and every risk check ran without a block, so it waits for your decision. No sound.', 'risk.yaml idea_gate', 'Rule match (unproven)'],
    UNAVAILABLE: ['At least one risk check could not run, so the verdict is not PASS. Approving is possible; read step 3 first.', 'risk_gate.py (fail-closed)', 'UNAVAILABLE / fail-closed'],
    'GATE BLOCK': ['A risk check failed. In enforce mode approving needs a written reason; the server checks it.', 'risk.yaml idea_gate', 'UNAVAILABLE / fail-closed'],
    BLOCKED: ['A server blocker (thin or missing quote, invalid levels, or a non-overridable check) stops approval. No override.', 'risk.yaml idea_gate.non_overridable_checks', 'UNAVAILABLE / fail-closed'],
    'BACKTEST SAYS THIS LOSES': ['The backtest gate held this idea: its family loses money after costs in the backtest. It never chimes. Approving needs a written reason (owner, 22 Oct); the server checks it.', 'risk.yaml backtest_gate (enforce_negative, allow_override)', 'Rule match (unproven)'],
    'RULES BROKEN': ['This trade of yours closed today with at least one of your own rules broken; "what happened, what to learn" is in step 7.', 'your Kite fills; risk gate limits; early_exit.yaml', 'Stop and trail'],
    TEST: ['Replayed from recorded sessions. TEST data is never forwarded and never approvable.', 'test-mode (FT-07)', 'SHADOW mode'],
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
    if (row.kind === 'position') return {text: s.verdict?.headline || 'Your open position from Kite fills.', term: 'Stop and trail', source: 'Tracker verdict'};
    if (row.kind === 'idea') return {text: (s.payload?.detail?.reasons || row.idea?.reasons || [])[0] || `${words(s.payload?.event_type || 'idea')} rule matched (UNPROVEN).`, term: 'Rule match (unproven)', source: 'idea reasons'};
    if (row.kind === 'waiting') return {text: s.entry_condition || 'You approved this idea; it waits for your entry in Kite.', term: 'Stop-limit entry', source: 'ideas.yaml monitoring.approval_lapse'};
    if (row.kind === 'pick') return {text: (s.why || [])[0] || 'Daily-scan pick.', term: 'Rule match (unproven)', source: 'picks rules'};
    if (row.kind === 'observed') return {text: 'Seen by the signal engine; watch only, not proven yet, not trackable.', term: 'Rule match (unproven)', source: 'signal engine'};
    if (row.kind === 'plan') return {text: (s.notes || [])[0] || "Today's plan from the pre-market data.", term: 'Lots that fit', source: 'premarket plan'};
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
        ? `${n} ${REASON_TEXT[r]}${num(s.budget_cap) ? ` of ${s.budget_cap}` : ''}${s.budget_full_at ? ` (from ${hhmm(s.budget_full_at)})` : ''}`
        : `${n} ${REASON_TEXT[r] || words(r).toLowerCase()}`).join('; ');
      const otherCount = others.reduce((n, [, c]) => n + c, 0);
      const alerted = Math.max(0, (s.shown || 0) - gateFailed);
      const text = seg === 'FNO'
        ? `F&O today: ${alerted} alerted, ${gateFailed} failed a gate (kept for review), ${plural(dup, 'duplicate')}${otherCount ? ` · ${otherCount} held back (${otherText})` : ''}`
        : `Stock ideas today: ${alerted} alerted, ${gateFailed} failed a gate (kept for review)${dup + otherCount ? ` · ${dup + otherCount} not sent (${[dup ? `${dup} ${REASON_TEXT.duplicate_option}` : '', otherText].filter(Boolean).join('; ')})` : ''}`;
      const limitsOn = Boolean(reasons.session_budget || reasons.window || reasons.sector);
      const why = seg === 'FNO'
        ? (limitsOn ? 'F&O count limits are ON (session cap, one per 15-minute window, one per sector), so some ideas were held back. ' : 'F&O has no count limit (your decision, 8 Oct): every idea whose gates all pass is alerted. ')
          + 'An idea that fails a gate (risk, ban list, backtest, data quality) is never dropped: it stays listed with its reason (Take with care when approving needs a written reason, else Watch only). '
          + 'An idea whose only failed checks are its thin quote (spread, volume, open interest) is skipped: it never sounds and is listed under Take with care with the chip HARD TO EXIT; approving it needs a written reason. '
          + 'A duplicate is the same underlying and option type already alerted this session. Held-back ideas are still tracked (Review -> Paper ideas). '
          + 'The count-limit switch is notifications.fno_count_limits in config/ideas.yaml (off since 8 Oct). Counts start from when this record was added.'
        : 'Stock ideas need the minimum score in config/ideas.yaml (notifications.min_equity_score); the per-session count cap is off unless notifications.equity_count_limits is on. Held-back ideas are still tracked (Review -> Paper ideas).';
      out.push({segment: seg, alerted, gateFailed, duplicates: dup, heldBack: otherCount, text, why});
    }
    return out.length ? out : null;
  }
  // T-1348 (owner 22 Oct ~15:00: "one day strip ... no duplicate counts"): the ONE line over the sections: open trades, ideas
  // to decide and the alerts that reached you today; the per-segment gate / duplicate counts, the kept-for-review list and
  // the info-alert count are its details (behind "why?"). Replaces the stage chips and the F&O / info notice lines.
  function dayLine(desk, monitor) {
    const lane = id => (desk && desk.lanes ? desk.lanes.find(l => l.id === id) : null);
    const open = lane('active') ? lane('active').total : 0, decide = lane('decide') ? lane('decide').toDecide : 0;
    const segs = silencedLine(monitor?.silenced, 'ALL', monitor?.queue) || [];
    const alerted = segs.length ? segs.reduce((n, l) => n + l.alerted, 0) : null;
    const info = infoAlertLine(desk);
    const text = `${open} open · ${decide} to decide · ${alerted === null ? 'alerts —' : `${alerted} alerts today`}`;
    return {open, decide, alerted, text, details: segs, info, kept: keptForReview(monitor?.silenced, 'ALL'),
      title: [text, ...segs.map(l => l.text), info].filter(Boolean).join(' · ')};
  }
  // Alert-flow audit 9 Oct 2026: the entries kept out of the inbox today, one line each with the rule that kept them out
  // (GET /monitor silenced.items, newest first, bounded by the server). Read-only; nothing here sends or approves.
  function keptForReview(silenced, segment) {
    const items = silenced && Array.isArray(silenced.items) ? silenced.items : [];
    const rows = items.filter(i => i && (!segment || segment === 'ALL' || (i.segment || 'FNO') === segment)).map(i => ({
      key: String(i.event_id || ''), at: i.at || null,
      text: `${hhmm(i.at)} · ${words(String(i.type || 'IDEA'))} · ${i.label || i.symbol || i.idea_id || '—'} — ${REASON_TEXT[i.reason] || words(String(i.reason || 'unknown')).toLowerCase()}`}));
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
      out.mine = {entries: num(day.entries_today) ? day.entries_today : null, completed: num(day.trades) ? day.trades : null, openLegs: num(day.open_legs) ? day.open_legs : null,
        wins: num(day.wins) ? day.wins : null, losses: num(day.losses) ? day.losses : null,
        gross: num(day.closed_gross) ? day.closed_gross : null, charges: num(day.costs) ? day.costs : null, net: num(day.closed_net) ? day.closed_net : null,
        basis, source: day.note || 'Trade Tracker day block (FIFO from fills)'};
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
  const ageAgoText = (seconds, now = deskNow ?? Date.now()) => {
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
    if (num(f.realised_net)) parts.push(`net ${rupeesSigned(f.realised_net)}`);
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
  function focusTarget(model, id, isAcked) {
    const acked = typeof isAcked === 'function' ? isAcked : () => false;
    const atOf = g => Date.parse(g?.latest?.event_at || '') || 0;
    const hit = g => g && !acked(g) && (String(g.id) === id || (g.ids || []).map(String).includes(id));
    const crit = [...(model.critical || [])].sort((x, y) => atOf(y.group) - atOf(x.group));
    const byId = id !== 'latest' && crit.find(c => hit(c.group));
    if (byId) return byId;
    const open = model.rows.filter(r => r.lane !== 'ended').flatMap(r => (r.alerts || []).filter(g => !acked(g) && (g.tier === 'critical' || g.tier === 'action')).map(g => ({key: r.key, row: r, group: g})));
    return (id !== 'latest' && open.find(o => hit(o.group))) || crit[0] || open.sort((x, y) => atOf(y.group) - atOf(x.group))[0] || null;
  }
  // This row's events, newest first, at most 40: its alert groups (T-1270: a service kind in plain words), a position's
  // leg events and the idea's own lifecycle events. {at, tier ('acked' once acknowledged), text}.
  function caseEvents(row, isAcked) {
    const acked = typeof isAcked === 'function' ? isAcked : () => false;
    const items = [];
    (row.alerts || []).forEach(g => items.push({at: g.latest.event_at, tier: acked(g) ? 'acked' : g.tier, text: `${serviceAlertText(g.latest) || words(g.latest.event_type).toLowerCase()}${g.count > 1 ? ` ×${g.count}` : ''}${num(g.latest.price) ? ` at ${price(g.latest.price)}` : ''}`}));
    if (row.kind === 'position') items.push(...legEvents(row.src).filter(e => !items.some(i => i.at === e.at)));
    if (row.idea?.events) row.idea.events.forEach(e => items.push({at: e.at, tier: 'info', text: `${words(e.type).toLowerCase()}${num(e.price) ? ` at ${price(e.price)}` : ''}`}));
    items.sort((a, b) => tsOf(b.at) - tsOf(a.at));
    return items.slice(0, 40);
  }
  // T-1348: what one list card shows (four lines in a fixed-height card), for both Desks. Line 1 the contract; line 2 the
  // price with its age and source and the distance to the entry; line 3 E / SL / T1 (a held card: its backtest numbers,
  // T-1357); line 4 the side, the weak-entry chip (T-1322), the four plain answers as dots (T-1359) and at most two chips,
  // the row's own status chip always among them (audit 9 Oct).
  const STATUS_TONE = Object.freeze({ELIGIBLE: 'ok', PAPER: 'info', SKIP: 'mute'});
  const CHIP_TONE = f => (f === PAST_SL ? 'crit' : f === 'CHASE' || /EXIT|EXPIRES/.test(f) ? 'act' : 'info');
  function rowView(row, glossary, selected) {
    const weak = row.kind === 'idea' || row.kind === 'position' ? weakEntryOf(row.src) : null;
    const plain = row.kind === 'idea' ? plainOf(row.src, glossary || null) : null;
    const chips = [...(row.flags || []).map(f => [f, CHIP_TONE(f)]), ...(row.chip ? [[row.chip.text, row.chip.tone]] : []),
      ...(row.snoozed ? [['SNOOZED', 'mute']] : []), ...(row.capped ? [['CAPPED', 'mute']] : [])].slice(0, 2);
    if (row.chip && !chips.some(([t]) => t === row.chip.text)) chips[chips.length - 1] = [row.chip.text, row.chip.tone];
    const line2 = row.line2 || row.sub || '';
    const answers = plain && plain.answers.length ? plain.answers : [];
    return {
      weak, line2, subTitle: row.sub || line2, dist: row.dist || '',
      distTone: row.pastSl ? 'crit' : typeof row.distPct === 'number' && row.distPct <= 0.5 ? 'near' : '',
      // T-1580: a held card sits in Take with care among the cards you can take, so it shows its levels like them; the
      // chip says the backtest loses, its figures are the tooltip and the case file's Backtest gate line
      line3: row.lvl || row.holdLine || '',
      line3Title: row.holdLine ? `Backtest: ${row.holdLine}${row.lvl ? ` · ${row.lvl} (${unitOf(row)})` : ''}` : row.lvl ? `${row.lvl} (${unitOf(row)})` : '',
      metric: row.metric, metricTone: row.metricTone || '', side: row.side || '',
      // T-1586: the one status word (Skip / Paper / Eligible) with its reason as the tooltip; display only
      status: row.ideaStatus ? {word: row.ideaStatus.word, tone: STATUS_TONE[row.ideaStatus.status] || 'mute', title: row.ideaStatus.reason || 'meets every backtest minimum'} : null,
      glyph: row.tier === 'acked' ? 'acked' : row.tier || 'none',
      glyphTitle: row.tier === 'acked' ? 'alert acknowledged' : row.tier ? `${row.tier} tier` : 'no alert',
      dots: answers.map(a => ({id: a.id, tone: a.tone})),
      dotsTitle: answers.map(a => `${a.question} ${a.text}`).join('\n'),
      dotsLabel: answers.map(a => `${a.question} ${a.colour.toLowerCase()}: ${a.text}`).join('. '),
      chips: chips.map(([text, tone]) => ({text, tone})),
      dim: Boolean(row.dim), test: Boolean(row.test), capped: Boolean(row.capped), pastSl: Boolean(row.pastSl),
      ariaLabel: `${row.name}${row.side ? ` · ${row.side}` : ''}. ${row.chip ? row.chip.text : ''}${row.pastSl ? `. ${PAST_SL}` : ''}${weak ? `. ${weak.text}` : ''}`,
      sig: [row.name, row.side, line2, row.sub, row.dist, row.lvl || row.holdLine || '', row.metric, row.metricTone, row.chip, row.ideaStatus && row.ideaStatus.word, row.tier, row.flags, row.dim, row.test, row.snoozed, row.capped, selected, weak && weak.text, plain && plain.answers.map(a => [a.colour, a.text])],
    };
  }
  // T-1401: the Waiting-for-entry section: how many rows show (all on a phone or when opened; none at the 1366
  // breakpoint, the nearest 3 wider) and its head ("nearest NIFTY 0.4% · all (5) ▸"). bp = ui-core breakpointFor's key.
  function entryLaneView(rows, {bp, phone, all} = {}) {
    const list = Array.isArray(rows) ? rows : [];
    const shown = phone || all ? list.length : Math.min(list.length, bp === '1366' || !bp ? 0 : 3);
    const first = list[0];
    const head = !list.length ? '' : `${first && first.dist ? `nearest ${String(first.name || '').split(' ')[0]} ${first.dist}` : ''}${shown < list.length ? ` · all (${list.length}) ▸` : all ? ' · fewer ▴' : ''}`;
    return {shown, head, hidden: !list.length || Boolean(phone && !first?.dist), expanded: shown === list.length};
  }
  // T-1401: a folded footer section's short title (its full title, with the newest time, is the tooltip)
  const FOOTER_SHORT = Object.freeze({done: 'Finished'});   // T-1580 / T-1601: Finished is the one folded section
  // The read bundle buildDesk / caseSteps / ticketOf take, from the Desk's reads (one shape for both Desks)
  function srcBundle(d) {
    const r = d || {};
    return {monitor: r.monitor || null, testQueue: r.testQueue || null, picks: r.picks || null, observed: r.observed || null, plan: r.plan || null,
      ideas: r.ideas || null, history: r.history || null, budget: r.budget || null, session: r.session || null, limits: r.limits || {},
      outcomes: r.outcomes || null, riskDay: r.riskDay || null, seen: r.seen || new Map(), alertHistory: r.alertHistory || null,
      dayPolicy: r.dayPolicy || null, sessionDays: r.sessionDays || null, familyEvidence: r.familyEvidence || null, soundNote: typeof r.soundNote === 'function' ? r.soundNote : () => ''};
  }
  // The Desk's same-origin reads and their poll periods (ms), one list for both Desks.
  const API_BASE = '/api/orchestrator';
  const SOURCES = Object.freeze({
    // T-602: view=desk leaves each entry card's evidence out (CASE_DETAIL_KEYS); the case file reads it from
    // GET /inbox/{event_id} when the card opens. alerts-fx.js polls this SAME url.
    monitor: {url: `${API_BASE}/monitor?mode=live&view=desk`, ms: 15000},
    picks: {url: `${API_BASE}/picks`, ms: 10000}, observed: {url: `${API_BASE}/observed-signals`, ms: 10000},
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
  function caseDetailNeeded(row, monitorView) {
    const s = row && row.kind === 'idea' ? row.src : null;
    return Boolean(s && s.event_id && monitorView === 'desk' && !CASE_DETAIL_KEYS.some(k => k in s));
  }
  function withCaseDetail(row, detail, monitorView) {
    if (!caseDetailNeeded(row, monitorView)) return row;
    const s = row.src;
    if (detail && detail.body) {
      const merged = {...s, _detail: 'ok'};
      for (const k of CASE_DETAIL_KEYS) if (k in detail.body) merged[k] = detail.body[k];
      const dp = detail.body.payload;
      if (s.payload && typeof s.payload.backtest_family === 'string' && dp && typeof dp === 'object') {
        merged.payload = {...s.payload};
        for (const k of ['backtest_gate', 'backtest_hold']) if (dp[k] && typeof dp[k] === 'object') merged.payload[k] = dp[k];
      }
      return {...row, src: merged};
    }
    return {...row, src: {...s, _detail: (detail && detail.state) || 'loading', _detail_reason: (detail && detail.reason) || null}};
  }
  // T-1401 (T-1394 section 6.2): the KPI strip's six facts in priority order, each from one field the Desk already reads,
  // with the age of that read and its basis. `reads`: {monitor, monitorError, riskDay, watch, at: {source: epoch ms},
  // err: {source: message}}. The drawer body of each KPI is the caller's (by id); `loss` rides on the losses KPI.
  // T-1184 (spec 7.3): the approve button's words, one place
  const APPROVE_LABEL = 'Monitor this idea';
  const APPROVE_MEANS = 'MarketMind monitors this alert for you (entry, stop, targets). It records your decision only: no order is placed, it is not a trade of yours and the gates still apply';
  function deskKpiFacts(desk, reads, now) {
    const d = reads || {}, at = d.at || {}, err = d.err || {};
    const lane = id => (desk && desk.lanes ? desk.lanes.find(l => l.id === id) : null) || {rows: [], total: 0};
    const pct = v => (num(v) ? `${Math.abs(v) < 1 ? v.toFixed(2) : v.toFixed(1)}%` : '');
    const mon = !d.monitorError && d.monitor ? at.monitor || null : null;
    const monReason = d.monitorError ? `Orchestrator not answering (${d.monitorError})` : '';
    const loading = !d.monitor && !d.monitorError;
    const act = lane('active'), dec = lane('decide'), ent = lane('entry'), done = lane('done');
    const atStop = act.rows.filter(r => r.chip?.text === 'STOP REACHED' || r.pastSl).length;
    const near = act.rows.filter(r => r.chip?.text === 'STOP NEAR').length;
    const newest = Math.max(0, ...dec.rows.map(r => r.sortAt || 0));
    const nearest = ent.rows[0] || null;
    const k = [];
    k.push({id: 'open', label: 'Open trades', loading, value: desk.trackerDown ? null : String(act.total), reason: desk.trackerDown ? 'Trade Tracker unavailable: positions UNKNOWN' : monReason,
      change: atStop ? `${atStop} at its stop` : near ? `${near} near stop` : '', state: atStop ? 'crit' : near ? 'act' : 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor active (Tracker positions)', help: 'Your open trades; red when one is at its stop'});
    k.push({id: 'decide', label: 'Ready to take', loading, value: String(dec.total), unit: dec.total === 1 ? 'idea' : 'ideas', reason: monReason,
      change: newest ? `newest ${hhmm(new Date(newest).toISOString())}` : '', state: dec.total ? 'dec' : 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor queue: entry reached, and the ideas you approved (MarketMind monitors them)', help: 'Ideas whose entry is reached and the ideas you approved for monitoring'});
    k.push({id: 'waiting', label: 'Waiting for entry price', loading, value: String(ent.total), reason: monReason,
      change: nearest && num(nearest.distPct) ? `nearest ${pct(nearest.distPct)}` : '', state: 'info',
      asOf: mon, staleAfterS: 60, source: 'GET /monitor watch: ideas waiting for their entry, nearest first', help: 'Ideas still waiting for their trigger or entry price'});
    const pat = d.riskDay?.pattern || null, streak = (Array.isArray(pat?.checks) ? pat.checks : []).find(c => c && c.name === 'loss_streak') || null;
    const loss = lossPatternBanner(pat, now);
    const lossN = num(pat?.facts?.losses_in_a_row) ? pat.facts.losses_in_a_row : num(streak?.value) ? streak.value : null;
    k.push({id: 'losses', label: 'Losses in a row', loading: !at.riskDay && !err.riskDay, value: lossN === null ? null : String(lossN),
      reason: !d.riskDay ? 'risk-day not readable' : pat?.status === 'UNKNOWN' ? 'your trades today could not be read' : pat?.enabled === false ? 'loss warnings are off' : 'not in the risk-day answer',
      change: num(streak?.limit) ? `warns at ${streak.limit}` : '', state: loss && loss.state === 'WARN' ? 'act' : 'info',
      asOf: at.riskDay || null, staleAfterS: 120, source: 'GET /risk-day pattern.facts.losses_in_a_row (your preference, advisory)', help: 'Losing trades in a row today; advisory only, nothing is blocked', loss});
    const b = d.watch?.bias || null;
    const side = b && b.state !== 'UNAVAILABLE' && b.side ? ({CALLS: 'Calls', PUTS: 'Puts', NONE: 'None'}[b.side] || words(b.side)) : null;
    const watchAt = at.watch || null;
    k.push({id: 'nifty', label: 'NIFTY side', loading: !watchAt && !err.watch, value: side, reason: b ? (b.reason || 'NIFTY bias unavailable') : 'GET /desk/watch not readable',
      change: b && b.since_ist ? `since ${b.since_ist}` : '', state: b && b.state === 'STALE' ? 'act' : 'info',
      asOf: watchAt && b && num(b.age_seconds) ? watchAt - b.age_seconds * 1000 : watchAt, staleAfterS: 600,
      source: 'GET /desk/watch bias (NIFTY context, closed 5-minute bars): context, not a price and not a signal', help: 'Which side the NIFTY context favours; context only'});
    const closed = desk.closedRows ? desk.closedRows.length : 0;
    k.push({id: 'done', label: 'Finished', loading, value: String(closed + done.total), reason: monReason,
      change: `${closed} exit${closed === 1 ? '' : 's'} · ${done.total} ended`, state: 'info',
      asOf: mon, staleAfterS: 120, source: 'closed trades today (Tracker) + ideas that ended today', help: 'Your exits today and the ideas that ended'});
    return k;
  }
  const api = Object.freeze({RETIRED_ALERT_TYPES, INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, positionLevels, positionPriceWord, isLastStreamTrade, newestEntryPerIdea, ideaStopText, SETTINGS, LANES, laneEmpty, SECTION_OF, sectionOf, FOLDABLE_LANES, FOLDED_BY_DEFAULT, ideaStage, endedCounts, laneOrder, lanesInOrder, orderLane, stickyVerdict, groupAlerts, tierOfAlert, SERVICE_ALERT_KINDS, MONITORING_CAUSES, alertKindOf, serviceAlertText, severityTone, levelFacts, levelText, ideaSideOf, sizingFacts, premiumFacts, approachPlan, liquidityFacts, hardToExitLine, exitFactLines, exitValueText,
    unitOf, instrumentOf, plainOf, PLAIN_TONE, glossaryText, watchingRows, entryWaitRows, PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, dayLine,
    levelsOfItem, displayName, phaseOf, expiryFacts, decidedEntriesToday, buildDesk, defaultSelection, neighbour, stripFacts, insightPill, dayStripFacts, disciplineFacts, caseSteps, whyLine, istClock,
    capFold, floodGroups, closedReview, productTag, heldSizing, riskAtStopNow, legEvents, riskDayFacts, cardFactLines, GLOSSARY, STEP_LEARN, decisionNote, horizonOf, infoAlertLine, silencedLine, keptForReview, composeTitle,
    carryFacts, tradingDaysBetween, dailySummary, summaryGate, countingBasis, GAP_TEXT, PAPER_LABEL,
    niftyContextCard, NIFTY_CONTEXT_WHY, CONTEXT_DECISION_TEXT, familyEvidence, VERDICT_WORDS,
    ADVISORY_TEXT, lossPatternBanner, weakEntryOf, guardWarnings, dayReviewView, chaseOf, joinBacktestFamilies,
    focusTarget, srcBundle, caseEvents, rowView, entryLaneView, FOOTER_SHORT, API_BASE, SOURCES, CASE_DETAIL_KEYS, caseDetailNeeded, withCaseDetail, deskKpiFacts});
  module.exports = api;
})();
