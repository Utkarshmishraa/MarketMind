"use strict";
// T-389.2 (docs/designs/T-389-orchestrator-desk-redesign.md sections 4.1, 6, 7, 8; trader review
// docs/reviews/2026-10/ux-T-389-trader-review.md): the PURE row model of desk v2. No DOM, no fetch, no storage, no clock of
// its own (the caller passes `now`). It turns the EXISTING endpoint payloads (/monitor, /inbox, /picks, /observed-signals,
// /premarket-plan, /ideas, /risk-budget, /session/mode) into one row per subject in five fixed lanes, and builds the seven
// case-file steps of a row. Decision support only: nothing here approves, sizes for execution, or orders anything; the
// "approval" field only says whether the UI may SHOW an Approve button (the server decides and records).
(function (root) {
  const F = (typeof module !== 'undefined' && module.exports) ? require('./desk-format.js') : root.MIA_FMT;
  const {num, money, price, signedMoney, words, hhmm, stamp, tsOf, kiteName, kiteExpiry, lotOf, queueKind, itemTimeIso,
    gateVerdict, gateValue, approveBlockReason, istDay} = F;

  // ── settings: each provisional answer is ONE constant (the user can change them later) ────────────────────────────
  const SETTINGS = Object.freeze({
    ROW_HEIGHT_PX: 52,                 // fixed two-line rows (layout shift 0)
    VIRTUALISE_ABOVE: 60,              // a lane above this many rows renders a window only (spec section 12)
    DONE_COLLAPSED_AFTER: 3,           // Done today shows 3 rows until expanded
    LAST_WINDOW_MINUTES: 30,           // "last 30 min" phase, counted back from the session close the schedule API gives
    CHART_OVERLAY: Object.freeze({width: 1100, height: 560}),   // user 7 Oct: charts are an overlay only, opened on demand
    CRITICAL_FROM_SERVER_ONLY: true,   // Q3: the CRITICAL set stays exactly as alerts.yaml stamps it (no new trading rule)
    DECIDE_SOUND: false,               // Q4: new ideas to approve are silent (highlight only)
    WATCHING_HOLDS_STOCKS_AND_OBSERVED: true,   // Q5: stock paper ideas and observed signals stay in Watching
    PHONE_MAX_WIDTH: 700,              // read-only phone layout at or below this width
  });
  const LANES = Object.freeze([
    {id: 'mine', title: 'My trades · open', empty: 'No open trades.'},
    {id: 'waiting', title: 'Approved · waiting for entry', empty: 'No approved idea is waiting for your entry.'},
    {id: 'approve', title: 'To approve · one row per idea', empty: 'Nothing to approve.'},
    {id: 'watching', title: 'Watching · plan, picks, observed', empty: 'Nothing on watch.'},
    {id: 'done', title: 'Done today', empty: 'Nothing closed or decided today.'},
  ]);
  const TIER_RANK = {critical: 4, action: 3, decide: 2, info: 1};
  const FILTERS = Object.freeze(['all', 'critical', 'action', 'decide', 'info']);

  const tierOfAlert = a => {
    const t = String(a.tier || '').toLowerCase();
    if (t === 'critical' || t === 'action' || t === 'info') return t;
    // fallback for an older server: fail towards visibility, held positions only (as ideas-view.js tierOf)
    const type = String(a.event_type || '').toUpperCase();
    const held = Boolean(a.position_id) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE';
    if (!held) return 'info';
    if (/(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|EXIT|STOPPED)/.test(type) && !/EXPIRED/.test(type)) return 'critical';
    return /(TARGET|TRAIL|BOOK|DAILY|LIMIT|STOP_NEAR|STOP_ADVISED|EARLY_EXIT)/.test(type) ? 'action' : 'info';
  };
  // Same grouping as the alerts feed: same row + type within the window; CRITICAL is never grouped.
  function groupAlerts(list, windowSeconds) {
    const win = (Number(windowSeconds) || 300) * 1000;
    const asc = (list || []).slice().sort((a, b) => tsOf(a.event_at) - tsOf(b.event_at) || String(a.event_id).localeCompare(String(b.event_id)));
    const open = new Map(), out = [];
    for (const a of asc) {
      const tier = tierOfAlert(a), key = `${a.position_id || a.tradingsymbol || a.symbol}|${a.event_type}`;
      const g = tier === 'critical' ? null : open.get(key);
      if (g && g.tier === tier && tsOf(a.event_at) - g.last <= win) { g.count += 1; g.last = tsOf(a.event_at); g.latest = a; g.ids.push(a.event_id); continue; }
      const fresh = {id: String(a.event_id), tier, first: tsOf(a.event_at), last: tsOf(a.event_at), count: 1, latest: a, ids: [a.event_id]};
      if (tier !== 'critical') open.set(key, fresh);
      out.push(fresh);
    }
    return out.sort((a, b) => b.first - a.first || String(b.id).localeCompare(String(a.id)));
  }

  // ── money layer (trader review must-fix 2 and 3) ───────────────────────────────────────────────────────────────────
  // Every level in points, in ₹ per lot and in R (relative to the confirmed 1R of /risk-budget). Option buying: a level
  // below entry is a loss. `side` SELL (stock short) flips the sign.
  function levelFacts({entry, stop, targets, lotSize, oneR, side}) {
    const sign = side === 'SELL' ? -1 : 1;
    const one = (label, level) => {
      if (!num(level) || !num(entry)) return {label, level: num(level) ? level : null, points: null, perLot: null, r: null};
      const points = (level - entry) * sign;
      const perLot = num(lotSize) ? points * lotSize : null;
      const r = num(perLot) && num(oneR) && oneR > 0 ? perLot / oneR : null;
      return {label, level, points, perLot, r};
    };
    return [one('SL', stop), ...(targets || []).slice(0, 3).map((t, i) => one(`T${i + 1}`, t))];
  }
  const signedNum = v => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
  const rText = r => (num(r) ? `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toFixed(2)} R` : 'R unknown (1R not confirmed)');
  function levelText(f) {
    if (!num(f.level)) return `${f.label} —`;
    if (!num(f.points)) return `${f.label} ${price(f.level)}`;
    const rupees = num(f.perLot) ? ` = ${signedMoney(f.perLot)}/lot` : ' (lot size unknown)';
    return `${f.label} ${price(f.level)} (${signedNum(f.points)}${rupees}, ${rText(f.r)})`;
  }
  // Lots that fit: by risk = budget ÷ loss per lot at the stop; by capital = capital cap ÷ one-lot notional; fits = min.
  // Prefers the server's own block (item.sizing from risk_budget.idea_sizing, which adds costs and slippage).
  function sizingFacts({entry, stop, lotSize, budget, server}) {
    const b = budget || {};
    const src = 'risk budget (/api/orchestrator/risk-budget, config/risk_budget.yaml)';
    const s = server && typeof server === 'object' && ('lots_that_fit_by_risk' in server || 'lots_that_fit_by_capital' in server) ? server : null;
    const perTrade = num(b.effective_per_trade) ? b.effective_per_trade : num(b.one_r) ? b.one_r : null;
    const cap = num(b.max_capital_per_trade_rupees) ? b.max_capital_per_trade_rupees : num(s?.capital_cap_rupees) ? s.capital_cap_rupees : null;
    const lossPerLot = s && num(s.loss_per_lot_all_in) ? s.loss_per_lot_all_in : num(entry) && num(stop) && num(lotSize) ? Math.abs(entry - stop) * lotSize : null;
    const notional = s && num(s.one_lot_notional) ? s.one_lot_notional : num(entry) && num(lotSize) ? entry * lotSize : null;
    let byRisk = s && num(s.lots_that_fit_by_risk) ? s.lots_that_fit_by_risk : (num(perTrade) && num(lossPerLot) && lossPerLot > 0 ? Math.floor(perTrade / lossPerLot) : null);
    let byCap = s && num(s.lots_that_fit_by_capital) ? s.lots_that_fit_by_capital : (num(cap) && num(notional) && notional > 0 ? Math.floor(cap / notional) : null);
    // the capital cap is always respected, also when the server block lacks it
    if (!num(byCap) && num(cap) && num(notional) && notional > 0) byCap = Math.floor(cap / notional);
    const fits = num(byRisk) && num(byCap) ? Math.min(byRisk, byCap) : num(byRisk) ? byRisk : num(byCap) ? byCap : null;
    const binding = num(byRisk) && num(byCap) ? (byCap < byRisk ? 'capital' : 'risk') : num(byCap) ? 'capital' : num(byRisk) ? 'risk' : null;
    const oneRText = num(b.one_r) ? `1R ${money(b.one_r)}${num(b.risk_pct) && num(b.equity) ? ` = ${b.risk_pct}% of ${money(b.equity)}` : ''}${b.confirmed === false ? ' (not confirmed)' : ''}` : '1R unknown';
    const capText = num(cap) ? `capital cap ${money(cap)}${num(b.max_capital_per_trade_pct) ? ` = ${b.max_capital_per_trade_pct}%` : ''}` : 'capital cap unknown';
    return {byRisk, byCap, fits, binding, lossPerLot, notional, perTrade, cap, oneR: num(b.one_r) ? b.one_r : null, source: src, oneRText, capText,
      text: fits === null ? 'Lots that fit: UNKNOWN (entry, stop, lot size or the risk budget is missing)'
        : `lots by risk ${num(byRisk) ? byRisk : '—'} · by capital ${num(byCap) ? byCap : '—'} → fits ${fits}${fits < 1 ? ' (one lot does not fit: skip, the stop is never tightened)' : ''}`};
  }
  // Live premium vs entry with its age, and CHASE when the ask is beyond the risk gate's own premium_chase limit
  // (config/risk.yaml entry.max_premium_chase_percent, carried in the check's `limit`; never a number of our own).
  function premiumFacts(item, now) {
    const q = item && item.liquidity && typeof item.liquidity === 'object' ? item.liquidity : null;
    const lv = levelsOfItem(item);
    const live = q ? (num(q.ask) ? q.ask : num(q.ltp) ? q.ltp : num(q.bid) ? q.bid : null) : null;
    const ageS = q && q.as_of && !Number.isNaN(Date.parse(q.as_of)) ? Math.max(0, Math.round((now - Date.parse(q.as_of)) / 1000)) : null;
    const chk = (item?.risk_gate?.checks || []).find(c => c.name === 'premium_chase') || null;
    const limit = chk && num(Number(chk.limit)) ? Number(chk.limit) : null;
    const vsEntry = num(live) && num(lv.entry) && lv.entry > 0 ? (live - lv.entry) / lv.entry * 100 : null;
    const chase = (num(vsEntry) && num(limit) && vsEntry > limit) || (chk ? chk.status === 'FAIL' : false);
    return {live, ageS, vsEntry, limit, chase, basis: q ? (num(q.ask) ? 'ask' : num(q.ltp) ? 'LTP' : 'bid') : null,
      text: num(live) ? `now ${price(live)}${num(vsEntry) ? ` (${vsEntry > 0 ? '+' : vsEntry < 0 ? '−' : ''}${Math.abs(vsEntry).toFixed(1)}%)` : ''}${num(ageS) ? ` · ${ageS} s` : ''}` : 'no live quote'};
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

  // The numbers of one queue item (entry, stop, targets, contract), as ideas-view.js itemLevels does.
  function levelsOfItem(item, idea) {
    const pay = (item && item.payload) || {};
    const c = pay.contract || idea?.contract || null;
    const d = pay.detail || {};
    const entry = idea?.entry ?? pay.price;
    const stop = d.stop ?? idea?.stop;
    const targets = d.targets ?? idea?.targets ?? [];
    // T-349: the server's reward_risk on the gate's basis; without it, to T1 (labelled so), as ideas-view.js does
    const rrT1 = num(entry) && num(stop) && num(targets[0]) && entry !== stop ? Math.abs(targets[0] - entry) / Math.abs(entry - stop) : null;
    const rr = num(item?.reward_risk) ? item.reward_risk : rrT1;
    return {pay, c, d, entry, stop, targets, rr, rrUsed: num(item?.reward_risk) ? (item?.rr_used || 'gate basis') : rrT1 !== null ? 'T1' : null};
  }
  // Kite name; a monthly contract carries its expiry date (weekly Kite names already say "13th w").
  function displayName(c, fallback) {
    const name = (c && (kiteName(c) || c.tradingsymbol)) || fallback || '—';
    if (!c || !c.expiry) return name;
    const weekly = /\d+(st|nd|rd|th)\b/.test(name);
    const exp = kiteExpiry(c.expiry);
    return weekly || !exp || name.includes(exp) ? name : `${name} · exp ${exp}`;
  }

  // ── session phase (T-389.11): times only from /session/mode and the schedule block it carries ──────────────────────
  const istClock = (now, hm) => {   // epoch ms of today's HH:MM IST
    const m = /^(\d{2}):(\d{2})$/.exec(String(hm || ''));
    if (!m) return null;
    const day = new Date(now).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
    const t = Date.parse(`${day}T${m[1]}:${m[2]}:00+05:30`);
    return Number.isNaN(t) ? null : t;
  };
  function phaseOf(session, policy, now) {
    const s = session || {};
    const seg = s.schedule?.segments || {};
    const foEnd = Array.isArray(seg.FO?.continuous) ? seg.FO.continuous[1] : null;
    const indexEnd = Array.isArray(seg.INDEX?.continuous) ? seg.INDEX.continuous[1] : null;
    const indexEndAt = istClock(now, indexEnd), foEndAt = istClock(now, foEnd);
    const quiet = Boolean(policy?.quiet_from && policy?.quiet_until && now >= Date.parse(policy.quiet_from) && now < Date.parse(policy.quiet_until));
    const closesIn = num(s.closes_in_seconds) ? s.closes_in_seconds : null;
    const mode = String(s.mode || 'UNKNOWN').toUpperCase();
    let id = 'unknown', label = s.label || 'Session unknown';
    if (mode === 'PRE_OPEN') { id = 'pre'; label = `PRE-OPEN${num(s.opens_in_seconds) ? ` · opens in ${Math.ceil(s.opens_in_seconds / 60)} min` : ''}`; }
    else if (mode === 'LIVE' || mode === 'CLOSING') {
      id = quiet ? 'opening' : (num(closesIn) && closesIn <= SETTINGS.LAST_WINDOW_MINUTES * 60) || mode === 'CLOSING' ? 'last' : 'live';
      label = id === 'opening' ? `IN SESSION · opening window: quiet until ${hhmm(policy.quiet_until)}`
        : id === 'last' ? `IN SESSION · ${s.label || 'closing'}${num(closesIn) ? ` · ${Math.ceil(closesIn / 60)} min to close` : ''}` : 'IN SESSION';
    } else if (mode === 'CLOSED' || mode === 'HOLIDAY') { id = 'closed'; label = mode === 'HOLIDAY' ? 'CLOSED · exchange holiday' : 'CLOSED'; }
    // Index spot is frozen once the index segment's continuous session ends before F&O (closing auction), per the schedule.
    const indexFrozen = num(indexEndAt) && num(foEndAt) && indexEndAt < foEndAt && now >= indexEndAt && (mode === 'LIVE' || mode === 'CLOSING');
    return {id, label, quiet, closesIn, foClose: foEnd, foCloseAt: foEndAt, indexClose: indexEnd, indexFrozen: Boolean(indexFrozen), verified: s.calendar_verified !== false && s.schedule?.verified !== false,
      newAlertsAllowed: s.schedule?.new_alerts_allowed !== false};
  }
  // EXPIRES TODAY with a countdown to the F&O close of the schedule (no broker auto-exit time is shown).
  function expiryFacts(expiryIso, phase, now) {
    if (!expiryIso) return null;
    const today = new Date(now).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'});
    const day = String(expiryIso).slice(0, 10);
    const daysLeft = Math.round((Date.parse(`${day}T00:00:00+05:30`) - Date.parse(`${today}T00:00:00+05:30`)) / 86400e3);
    if (!Number.isFinite(daysLeft)) return null;
    if (daysLeft !== 0) return {today: false, daysLeft, text: `exp ${kiteExpiry(day) || day} · ${daysLeft} day${daysLeft === 1 ? '' : 's'}`};
    const left = num(phase?.foCloseAt) ? Math.max(0, Math.round((phase.foCloseAt - now) / 60000)) : null;
    return {today: true, daysLeft: 0, minutesLeft: left, text: `EXPIRES TODAY${phase?.foClose ? ` · F&O close ${phase.foClose}` : ''}${num(left) ? ` · ${left} min` : ''}`};
  }

  // ── rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
  const optType = s => { const m = /(CE|PE)$/.exec(String(s || '')); return m ? m[1] : null; };
  function attachAlerts(rows, groups) {
    const byPos = new Map(), bySym = new Map();
    rows.forEach(r => { if (r.positionId) byPos.set(r.positionId, r); if (r.symbol && !bySym.has(r.symbol)) bySym.set(r.symbol, r); });
    const loose = [];
    for (const g of groups) {
      const a = g.latest;
      const row = (a.position_id && byPos.get(String(a.position_id))) || (a.tradingsymbol && bySym.get(a.tradingsymbol)) || null;
      if (row) row.alerts.push(g); else loose.push(g);
    }
    return loose;
  }
  const baseRow = (o) => ({alerts: [], tier: null, chip: null, metric: '', metricTone: '', test: false, approvable: false, approval: {mode: 'none', reason: ''},
    dim: false, positionId: null, symbol: null, exchange: null, ideaId: null, token: null, segment: 'FNO', group: null, flags: [], ...o});

  function positionRow(r, cfg, now) {
    const stale = Boolean(r.quote_stale);
    const asOf = num(r.quote_age_seconds) ? new Date(now - r.quote_age_seconds * 1000).toISOString() : null;
    const carried = r.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' || !r.opened_at;
    const stopNow = r.current_stop ?? r.stop;
    return baseRow({key: `pos:${r.key}`, lane: 'mine', kind: 'position', src: r, positionId: String(r.position_id || r.key), symbol: r.tradingsymbol,
      exchange: r.exchange || 'NFO', token: r.instrument_token, ideaId: r.link?.idea_id || null, segment: r.exchange === 'NSE' ? 'STOCK' : 'FNO',
      sortAt: tsOf(r.opened_at || r.first_seen), carried, group: carried ? 'carried' : null, name: r.name || r.tradingsymbol || '—',
      sub: `${num(r.lots) ? `${r.lots} lot` : num(r.quantity) ? `${r.quantity} qty` : ''}${r.opened_at ? ` · opened ${hhmm(r.opened_at)}` : ' · carried'} · LTP ${price(r.ltp)}${stale ? ` · STALE as of ${asOf ? new Date(asOf).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '?'}` : num(r.quote_age_seconds) ? ` · ${F.ageText(r.quote_age_seconds)}` : ''}`,
      metric: signedMoney(r.pnl), metricTone: stale ? 'stale' : num(r.pnl) ? (r.pnl > 0 ? 'up' : r.pnl < 0 ? 'down' : '') : '',
      stale, asOf, dim: Boolean(r.closing), closing: Boolean(r.closing), stopNow,
      noStop: !num(stopNow)});
  }
  function waitingRow(w) {
    const idea = w.idea || {};
    return baseRow({key: `wait:${w.key}`, lane: 'waiting', kind: 'waiting', src: w, symbol: w.tradingsymbol, exchange: 'NFO', ideaId: w.idea_id,
      token: idea.instrument_token, sortAt: tsOf(w.approved_at), name: idea.name || w.tradingsymbol || w.idea_id,
      sub: `approved ${hhmm(w.approved_at)} · ${F.leftText(w.lapse_at)}`, metric: price(idea.entry), chip: {text: 'WAITING', tone: 'info'}, tier: 'info'});
  }
  function ideaRow(item, kind, ctx) {
    const idea = ctx.ideasById.get(item.payload?.idea_id) || null;
    const lv = levelsOfItem(item, idea);
    const gate = item.risk_gate && item.risk_gate.verdict !== 'N/A' ? gateVerdict(item.risk_gate) : null;
    const blockWhy = approveBlockReason(item);
    const failed = (item.risk_gate?.checks || []).filter(c => c.status === 'FAIL').map(c => c.name);
    const nonOverridable = new Set(ctx.limits?.idea_gate?.non_overridable_checks || []);
    const hardFail = failed.filter(n => nonOverridable.has(n));
    const test = Boolean(ctx.test || item.test);
    let chip, approval;
    if (test) { chip = {text: 'TEST', tone: 'test'}; approval = {mode: 'none', reason: 'TEST data: never approvable.'}; }
    else if (blockWhy || hardFail.length) { chip = {text: 'BLOCKED', tone: 'crit'}; approval = {mode: 'none', reason: `Cannot be approved: ${blockWhy || hardFail.map(words).join(', ').toLowerCase()}. No override.`}; }
    else if (kind === 'held') {   // trader review 8: a backtest-HELD idea is NEVER offered "Approve anyway"
      const hold = item.payload?.backtest_hold || {};
      chip = {text: 'HELD', tone: 'act'}; approval = {mode: 'none', reason: `Held by the backtest gate: ${hold.reason || hold.code || 'no reason recorded'}. Not approvable (backtest gate allow_override is off).`};
    } else if (item.status !== 'PENDING_APPROVAL') { chip = {text: words(item.status), tone: 'mute'}; approval = {mode: 'none', reason: `Status ${words(item.status).toLowerCase()}: nothing to approve.`}; }
    else if (kind === 'blocked' || item.risk_gate?.verdict === 'BLOCK') {
      chip = {text: 'GATE BLOCK', tone: 'act'};
      approval = ctx.limits?.idea_gate?.mode === 'enforce' ? {mode: 'override', reason: `Risk gate BLOCK: ${(item.risk_gate?.reasons || []).join('; ') || 'see step 3'}. Approving needs a written reason (at least ${ctx.limits?.idea_gate?.min_override_chars ?? '?'} characters; the server checks it).`}
        : {mode: 'approve', reason: 'Risk gate BLOCK shown only (gate not enforced).'};
    } else if (gate && gate.text === 'UNAVAILABLE') { chip = {text: 'UNAVAILABLE', tone: 'act'}; approval = {mode: 'approve', reason: `${gate.unavailable} risk check(s) could not run; the verdict is not PASS.`}; }
    else { chip = {text: 'DECIDE', tone: 'dec'}; approval = {mode: 'approve', reason: ''}; }
    const prem = premiumFacts(item, ctx.now);
    const flags = [];
    if (prem.chase) flags.push('CHASE');
    const exp = expiryFacts(lv.c?.expiry, ctx.phase, ctx.now);
    if (exp?.today) flags.push('EXPIRES TODAY');
    if (ctx.phase.indexFrozen && /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY)$/.test(String(lv.c?.underlying || item.payload?.symbol || ''))) flags.push('INDEX FROZEN');
    const lvl = [num(lv.entry) && `E ${price(lv.entry)}`, num(lv.stop) && `SL ${price(lv.stop)}`, num(lv.targets[0]) && `T1 ${price(lv.targets[0])}`].filter(Boolean).join(' · ');
    return baseRow({key: `q:${item.event_id}`, lane: 'approve', kind: 'idea', queueKind: kind, src: item, idea, symbol: lv.c?.tradingsymbol || null,
      exchange: lv.c?.exchange || (lv.c ? 'NFO' : 'NSE'), ideaId: item.payload?.idea_id || null, token: lv.c?.instrument_token, segment: item.segment || (item.category === 'STOCK_IDEA' ? 'STOCK' : 'FNO'),
      sortAt: tsOf(itemTimeIso(item)), name: displayName(lv.c, item.payload?.symbol || item.symbol || item.title),
      sub: `${stamp(itemTimeIso(item))} · ${lvl || 'levels —'}${lv.c ? ` · ${prem.text}` : ''}`, metric: num(lv.rr) ? `R:R ${lv.rr.toFixed(2)}` : '—',
      chip, approval, approvable: approval.mode !== 'none', test, tier: approval.mode !== 'none' ? 'decide' : 'info', flags, premium: prem, expiry: exp});
  }
  function watchRows(src, ctx) {
    const out = [];
    const plan = src.plan;
    if (plan && typeof plan === 'object') {
      const n = plan.backdrop?.indices?.NIFTY || {};
      out.push(baseRow({key: 'plan:today', lane: 'watching', kind: 'plan', group: 'plan', src: plan, sortAt: tsOf(plan.as_of), name: "Today's plan",
        sub: `${plan.session || ''} · regime ${words(plan.backdrop?.regime?.canonical || 'unknown').toLowerCase()} · checklist ${(plan.checklist || []).filter(c => c.state === 'BLOCK').length} blocking`,
        metric: num(n.spot) ? price(n.spot) : '—', chip: {text: 'PLAN', tone: 'info'}, tier: 'info'}));
    }
    for (const item of (src.queueWatch || []).filter(i => queueKind(i) === 'watch').sort((a, b) => tsOf(itemTimeIso(b)) - tsOf(itemTimeIso(a)))) {
      const pay = item.payload || {};
      out.push(baseRow({key: `watch:${item.event_id}`, lane: 'watching', kind: 'watch', group: 'index', src: item, sortAt: tsOf(itemTimeIso(item)),
        name: `${pay.symbol || item.symbol || 'NIFTY'} levels`, sub: `${num(pay.bullish_above) ? `above ${price(pay.bullish_above)}` : ''}${num(pay.bearish_below) ? ` · below ${price(pay.bearish_below)}` : ''} · ${stamp(itemTimeIso(item))}`,
        metric: '', chip: {text: 'WATCH', tone: 'info'}, tier: 'info', test: Boolean(ctx.test)}));
    }
    const picks = (src.picks?.picks || []).slice().sort((a, b) => (a.slot ?? 99) - (b.slot ?? 99));
    for (const p of picks) {
      out.push(baseRow({key: `pick:${p.slot ?? p.symbol}`, lane: 'watching', kind: 'pick', group: 'picks', src: p, symbol: p.symbol, exchange: 'NSE', segment: 'STOCK',
        token: p.instrument_token, sortAt: -(p.slot ?? 99), name: `${p.symbol} · pick ${p.slot ?? ''}`.trim(),
        sub: `${p.side || ''} ${p.trigger?.kind ? words(p.trigger.kind) : ''} ${num(p.trigger?.level) ? price(p.trigger.level) : ''}${num(p.distance_pct) ? ` · ${p.distance_pct.toFixed(2)}% away` : ''}`.trim(),
        metric: num(p.ltp) ? price(p.ltp) : '—', chip: {text: p.status === 'TRIGGERED' ? 'TRIGGERED' : 'PICK', tone: 'info'}, tier: 'info'}));
    }
    for (const s of (src.observed?.signals || [])) {
      const id = s.signal_id || s.id || `${s.symbol}|${s.triggered_at || s.at}`;
      out.push(baseRow({key: `obs:${id}`, lane: 'watching', kind: 'observed', group: 'observed', src: s, symbol: s.tradingsymbol || s.symbol, exchange: 'NSE',
        sortAt: tsOf(s.triggered_at || s.at || s.as_of), name: `${s.symbol || '—'} · observed ${s.side || s.option_type || ''}`.trim(),
        sub: `${words(s.state || s.status || '')} · ${src.observed?.family_status || 'UNPROVEN'} · observe-only`, metric: num(s.entry) ? price(s.entry) : '—',
        chip: {text: 'OBSERVED', tone: 'info'}, tier: 'info'}));
    }
    for (const i of (src.ideas || []).filter(x => ['WATCHLIST', 'APPROACHING'].includes(String(x.status).toUpperCase()))) {
      out.push(baseRow({key: `appr:${i.idea_id}`, lane: 'watching', kind: 'approaching', group: 'approaching', src: i, symbol: i.contract?.tradingsymbol || i.symbol,
        exchange: i.contract ? 'NFO' : 'NSE', ideaId: i.idea_id, segment: i.kind === 'OPTION' ? 'FNO' : 'STOCK', sortAt: tsOf(i.events?.[0]?.at || i.entry_at),
        name: displayName(i.contract, i.symbol), sub: `${words(i.status)} · paper idea · not your trade`, metric: price(i.entry), chip: {text: 'WATCH', tone: 'info'}, tier: 'info'}));
    }
    return out;
  }
  function doneRows(src) {
    const out = [];
    for (const c of (Array.isArray(src.monitor?.closed_today?.items) ? src.monitor.closed_today.items : [])) {
      out.push(baseRow({key: `closed:${c.key || c.position_id || c.tradingsymbol}|${c.closed_at}`, lane: 'done', kind: 'closed', src: c, symbol: c.tradingsymbol,
        sortAt: tsOf(c.closed_at), name: c.name || c.tradingsymbol || '—', sub: `closed ${hhmm(c.closed_at)} · ${price(c.avg_price)} → ${price(c.exit_price)}`,
        metric: signedMoney(c.pnl), metricTone: num(c.pnl) ? (c.pnl > 0 ? 'up' : c.pnl < 0 ? 'down' : '') : '', chip: {text: 'CLOSED', tone: 'mute'}, tier: 'info', dim: true}));
    }
    for (const i of (src.history || [])) {
      const at = i.decided_at || itemTimeIso(i);
      out.push(baseRow({key: `hist:${i.event_id}`, lane: 'done', kind: 'decided', src: i, symbol: i.payload?.contract?.tradingsymbol || null, ideaId: i.payload?.idea_id || null,
        sortAt: tsOf(at), name: displayName(i.payload?.contract, i.title || i.symbol), sub: `${words(i.status).toLowerCase()} ${hhmm(at)}${i.decision_note ? ` · ${i.decision_note}` : ''}`,
        metric: '—', chip: {text: words(i.status), tone: 'mute'}, tier: 'info', dim: true, segment: i.segment || 'FNO'}));
    }
    return out;
  }

  // Row state chip + tier for My trades (after alerts are attached). Time / expiry exits are prominent on the row, but
  // their tier stays what the server stamps (Q3: the CRITICAL set is unchanged until the user decides).
  function positionState(row, isAcked) {
    const r = row.src;
    const open = row.alerts.filter(g => !isAcked(g));
    const types = open.map(g => String(g.latest.event_type || '').toUpperCase());
    const top = open.reduce((t, g) => (TIER_RANK[g.tier] > TIER_RANK[t] ? g.tier : t), 'info');
    row.tier = open.length ? top : row.alerts.length ? 'acked' : null;
    const has = re => types.some(t => re.test(t));
    if (row.closing) row.chip = {text: 'CLOSED', tone: 'mute'};
    else if (r.contract_state && !['VALID', 'UNVERIFIED'].includes(r.contract_state)) row.chip = {text: 'CONTRACT?', tone: 'crit'};
    else if (open.some(g => g.tier === 'critical')) row.chip = {text: 'STOP REACHED', tone: 'crit'};
    else if (has(/TIME_EXIT/)) row.chip = {text: 'TIME EXIT', tone: 'act'};
    else if (has(/EXPIRY_EXIT/)) row.chip = {text: 'EXPIRY EXIT', tone: 'act'};
    else if (Array.isArray(r.early_exit?.active) && r.early_exit.active.length) row.chip = {text: 'EARLY EXIT', tone: 'act'};
    else if (has(/TARGET/)) row.chip = {text: 'T1 HIT', tone: 'act'};
    else if (has(/STOP_NEAR/)) row.chip = {text: 'STOP NEAR', tone: 'act'};
    else if (row.noStop) row.chip = {text: 'NO STOP', tone: 'act'};
    else row.chip = {text: r.verdict?.action || 'OPEN', tone: 'mute'};
    if (types.some(t => /TIME_EXIT|EXPIRY_EXIT/.test(t))) row.flags.push(types.find(t => /TIME_EXIT|EXPIRY_EXIT/.test(t)).replace('_', ' '));
  }

  // Order: an immutable key, newest first; My trades: dated entries first, then carried (by first_seen).
  const byNewest = (a, b) => (b.sortAt - a.sortAt) || String(a.key).localeCompare(String(b.key));
  function orderLane(id, rows) {
    if (id === 'mine') return rows.slice().sort((a, b) => (a.carried ? 1 : 0) - (b.carried ? 1 : 0) || byNewest(a, b));
    if (id === 'watching') {
      const G = ['plan', 'index', 'picks', 'observed', 'approaching'];
      return rows.slice().sort((a, b) => G.indexOf(a.group) - G.indexOf(b.group) || byNewest(a, b));
    }
    return rows.slice().sort(byNewest);
  }
  const passesFilter = (row, filter) => filter === 'all' || !filter ? true
    : filter === 'decide' ? row.tier === 'decide' : filter === 'info' ? (row.tier === 'info' || row.tier === 'acked' || row.tier == null) : row.tier === filter;
  const inSegment = (row, seg) => !seg || seg === 'ALL' || row.lane === 'mine' || row.lane === 'watching' || row.segment === seg;

  // src = {monitor, testQueue, picks, observed, plan, ideas, history, budget, session, limits}; opts = {now, filter, segment,
  // test, isAcked(group), isSnoozed(groupId)}
  function buildDesk(src, opts) {
    const o = opts || {};
    const now = num(o.now) ? o.now : Date.now();
    const isAcked = typeof o.isAcked === 'function' ? o.isAcked : () => false;
    const isSnoozed = typeof o.isSnoozed === 'function' ? o.isSnoozed : () => false;
    const m = src.monitor || {};
    const phase = phaseOf(src.session, m.alerts_policy, now);
    const ideasById = new Map((src.ideas || []).map(i => [i.idea_id, i]));
    const ctx = {now, phase, ideasById, limits: src.limits || {}, test: false};
    const rows = [];
    const trackerDown = m.active == null && Boolean(src.monitor);
    (m.active || []).forEach(r => rows.push(positionRow(r, m.config || {}, now)));
    (m.waiting || []).forEach(w => rows.push(waitingRow(w)));
    const q = o.test ? src.testQueue : m.queue;
    const tctx = {...ctx, test: Boolean(o.test)};
    const seen = new Set();
    for (const [list, kind] of [[q?.items, 'pending'], [q?.blocked, 'blocked'], [q?.held, 'held']]) {
      for (const item of list || []) {
        if (queueKind(item) !== 'entry' || seen.has(item.event_id)) continue;
        seen.add(item.event_id);
        rows.push(ideaRow(item, kind, tctx));
      }
    }
    rows.push(...watchRows({plan: src.plan, queueWatch: q?.watch, picks: src.picks, observed: src.observed, ideas: src.ideas}, tctx));
    rows.push(...doneRows({monitor: m, history: src.history}));
    const groups = groupAlerts(m.alerts || [], m.alerts_policy?.group_window_seconds || m.config?.dedupe_seconds);
    const loose = attachAlerts(rows, groups);
    for (const row of rows) {
      if (row.kind === 'position') positionState(row, isAcked);
      else if (row.alerts.some(g => !isAcked(g) && (g.tier === 'critical' || g.tier === 'action')) && row.lane !== 'done') {
        row.tier = row.alerts.filter(g => !isAcked(g)).reduce((t, g) => (TIER_RANK[g.tier] > TIER_RANK[t] ? g.tier : t), row.tier || 'info');
      }
      row.snoozed = row.alerts.some(g => g.tier === 'action' && isSnoozed(g.id));
    }
    const lanes = LANES.map(def => {
      const all = orderLane(def.id, rows.filter(r => r.lane === def.id && inSegment(r, o.segment)));
      const shown = all.filter(r => passesFilter(r, o.filter));
      let more = 0, visible = shown;
      const cap = Number(m.alerts_policy?.queue_visible_max);
      if (def.id === 'approve' && m.alerts_policy?.enabled && cap > 0 && shown.length > cap && !o.showAll) { more = shown.length - cap; visible = shown.slice(0, cap); }
      let empty = def.empty;
      if (def.id === 'mine' && trackerDown) empty = `Positions UNKNOWN: Trade Tracker unavailable (${m.active_reason || 'no reason given'}). Never read this as "no positions".`;
      if (def.id === 'approve' && phase.id === 'pre') empty = 'Ideas start after the opening window.';
      if (def.id === 'approve' && !src.monitor) empty = 'Approval queue unavailable. No approval status is inferred.';
      return {...def, rows: visible, total: all.length, hidden: all.length - shown.length, more, empty};
    });
    const counts = {all: rows.length, critical: 0, action: 0, decide: 0, info: 0};
    rows.forEach(r => { if (r.tier && counts[r.tier] !== undefined) counts[r.tier] += 1; else counts.info += 1; });
    const criticalRows = rows.filter(r => r.alerts.some(g => g.tier === 'critical' && !isAcked(g)) && r.lane === 'mine');
    return {lanes, rows, byKey: new Map(rows.map(r => [r.key, r])), counts, phase, loose, criticalRows, trackerDown, now};
  }
  // On load: first unacknowledged CRITICAL row, else the first open trade, else (pre-open) Today's plan, else the first row.
  function defaultSelection(desk) {
    const flat = desk.lanes.flatMap(l => l.rows);
    return (desk.criticalRows[0] || flat.find(r => r.lane === 'mine' && !r.closing) || (desk.phase.id === 'pre' && flat.find(r => r.kind === 'plan')) || flat[0] || null)?.key || null;
  }
  // j / k across lanes in display order; never wraps.
  function neighbour(desk, key, step) {
    const flat = desk.lanes.flatMap(l => l.rows).map(r => r.key);
    const i = flat.indexOf(key);
    if (i < 0) return flat[0] || null;
    return flat[Math.max(0, Math.min(flat.length - 1, i + step))];
  }

  // ── strip facts (trader review 3 and 7) ─────────────────────────────────────────────────────────────────────────────
  function stripFacts(src, now) {
    const m = src.monitor || {};
    const b = src.budget || {};
    const day = m.closed_today?.day || {};
    const open = (m.active || []).filter(r => !r.closing);
    let risk = 0, unknown = 0;
    for (const r of open) {
      const stop = r.current_stop ?? r.stop;
      if (!num(stop) || !num(r.ltp) || !num(r.quantity)) { unknown += 1; continue; }
      const per = r.side === 'SELL' ? stop - r.ltp : r.ltp - stop;
      risk += Math.max(0, per) * Math.abs(r.quantity);
    }
    const ages = open.map(r => r.quote_age_seconds).filter(num);
    const oneR = num(b.one_r) ? b.one_r : null;
    return {realised: num(day.realised) ? day.realised : null, unrealised: num(day.unrealised) ? day.unrealised : null,
      basis: day.basis || m.closed_today?.basis || null, openRisk: open.length ? risk : 0, openRiskUnknown: unknown,
      openRiskR: oneR && open.length ? risk / oneR : open.length ? null : 0, oneR,
      kiteAge: ages.length ? Math.max(...ages) : null, anyStale: open.some(r => r.quote_stale), staleLimit: m.config?.quote_stale_seconds ?? null,
      entriesToday: num(day.entries_today) ? day.entries_today : null, openCount: open.length};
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
    if (num(day.entries_today)) out.push(`trade ${day.entries_today}${row.kind === 'idea' ? ' so far' : ''} today (entries from your fills)`);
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
  const NA = (n, id, title, text) => ({n, id, title, state: 'na', na: true, chip: {text: 'N/A', tone: 'mute'}, lines: [], notes: [text], actions: []});
  const kv = (k, v, tone) => ({k, v, tone: tone || ''});
  function caseSteps(row, src, opts) {
    const o = opts || {};
    const now = num(o.now) ? o.now : Date.now();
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
        actions: acts, group: newest});
    } else if (kind === 'idea') steps.push({n: 1, id: 'alert', title: 'Alert', state: row.approvable ? 'dec' : 'done', chip: {text: row.chip.text, tone: row.chip.tone}, lines: [kv('Event', `${words(row.src.payload?.event_type || 'new idea')} · ${stamp(itemTimeIso(row.src))}`)], notes: [row.approvable ? 'New idea to approve (needs decision; no sound).' : 'Information.'], actions: []});
    else steps.push({n: 1, id: 'alert', title: 'Alert', state: 'done', chip: {text: 'NONE', tone: 'mute'}, lines: [], notes: [kind === 'pick' || kind === 'observed' || kind === 'watch' || kind === 'plan' || kind === 'approaching' ? 'Information only; no acknowledgement needed.' : 'No alert on this row.'], actions: []});
    const watchKind = ['watch', 'pick', 'observed', 'plan', 'approaching'].includes(kind);
    // 2 Idea
    if (kind === 'idea' || kind === 'waiting' || (kind === 'position' && row.src.idea) || kind === 'decided') {
      const it = kind === 'idea' || kind === 'decided' ? levelsOfItem(row.src, row.idea) : null;
      const idea = kind === 'idea' ? row.idea : row.src.idea || {};
      const entry = it ? it.entry : idea.entry, stop = it ? it.stop : idea.stop, targets = it ? it.targets : idea.targets || [];
      const c = it ? it.c : idea.contract;
      const lot = lotOf(c?.lot_size, row.src.liquidity?.lot_size, row.src.lot_size);
      const facts = levelFacts({entry, stop, targets, lotSize: lot, oneR: budget.one_r, side: it?.pay?.side === 'SELL' ? 'SELL' : 'BUY'});
      const reasons = (it?.d?.reasons || idea?.reasons || []).slice(0, 5);
      const ot = c?.option_type;
      steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: kind === 'position' ? 'AS APPROVED' : ot ? `BUY ${ot}` : 'IDEA', tone: 'info'},
        lines: [kv('Entry condition', num(entry) ? `only if the premium trades above ${price(entry)} (stop-limit: trigger ${price(entry)}, limit a little above)` : '—'),
          ...facts.map(f => kv(f.label, levelText(f), f.label === 'SL' ? 'crit' : 'up')),
          ...(num(idea?.underlying_invalidation) ? [kv('Invalid if', `${idea.symbol || c?.underlying || 'underlying'} crosses ${price(idea.underlying_invalidation)} (points)${row.flags.includes('INDEX FROZEN') ? ' · UNAVAILABLE while the index is frozen' : ''}`)] : []),
          kv('Horizon', 'INTRADAY')],
        notes: [...reasons.map(r => `why: ${r}`), num(budget.one_r) ? `R is relative to ${money(budget.one_r)} (1R from the risk budget).` : 'R unknown: 1R is not available from the risk budget.'],
        actions: [], message: row.src.message || null});
    } else if (kind === 'position') steps.push(NA(2, 'idea', 'Idea', `Personal trade; no MIA idea linked${row.src.hint ? ` · ${row.src.hint.note || 'matches an MIA idea'} (not approved)` : ''}.`));
    else if (watchKind) steps.push({n: 2, id: 'idea', title: 'Idea', state: 'done', chip: {text: 'INFORMATION ONLY', tone: 'info'}, lines: watchLines(row), notes: ['Information only: nothing to approve.'], actions: []});
    else steps.push(NA(2, 'idea', 'Idea', 'No idea for this row.'));
    // 3 Evidence
    if (kind === 'idea') {
      const item = row.src, g = item.risk_gate;
      const lines = [];
      if (g && g.verdict !== 'N/A') {
        const v = gateVerdict(g);
        lines.push(kv('Quality checks', `${v.text} · ${v.ran} of ${v.total} evaluated${v.unavailable ? ` · ${v.unavailable} UNAVAILABLE (INCOMPLETE)` : ''} · edge NONE SHOWN`, v.cls === 'block' ? 'crit' : v.cls === 'pass' ? '' : 'act'));
        for (const c of (g.checks || []).filter(x => x.status === 'FAIL' || x.status === 'UNAVAILABLE')) lines.push(kv(c.label || words(c.name), `${c.status}${c.value != null ? ` · ${gateValue(c.value, c.unit)} vs limit ${gateValue(c.limit, c.unit)}` : ''} · ${c.reason || ''}`, c.status === 'FAIL' ? 'crit' : 'act'));
      } else lines.push(kv('Quality checks', 'not run for this item'));
      const bt = item.backtest;
      if (bt) {
        const key = bt.primary || Object.keys(bt.layers || {})[0];
        const dev = key ? bt.layers?.[key]?.symbol?.development : null;
        lines.push(kv('Backtest', dev?.n ? `n ${dev.n} · ${money(dev.expectancy_rupees)}/lot after costs · ${key && key.startsWith('REAL_OPTION') ? 'real option prices' : 'modelled option prices'} · UNPROVEN${dev.expectancy_rupees < 0 ? ' · LOSES MONEY in this backtest' : ''}` : (bt.reason || 'unavailable'), dev?.n && dev.expectancy_rupees < 0 ? 'crit' : ''));
      }
      const bg = item.payload?.backtest_gate;
      if (bg && bg.verdict !== 'N/A') lines.push(kv('Backtest gate', `${bg.verdict} · ${bg.reason || bg.code || ''} · mode ${bg.mode || '?'}${row.queueKind === 'held' ? ' · HELD: not approvable' : ''}`, row.queueKind === 'held' ? 'act' : ''));
      else if (row.queueKind === 'held') {
        const hold = item.payload?.backtest_hold || {};
        lines.push(kv('Backtest gate', `HELD · ${hold.reason || hold.code || 'no reason recorded'} · HELD: not approvable`, 'act'));
      }
      const liq = liquidityFacts(item);
      if (liq) {
        lines.push(kv('Quote', `${liq.verdict} · bid ${price(liq.bid)} / ask ${price(liq.ask)}${liq.asOf ? ` · as of ${stamp(liq.asOf)}` : ''}`, liq.verdict === 'OK' ? '' : 'act'));
        lines.push(kv('Spread', num(liq.spread) ? `${price(liq.spread)} = ${money(liq.perLot)}/lot${num(liq.pctOfRisk) ? ` (${liq.pctOfRisk.toFixed(1)}% of the 1-lot risk)` : ''}${num(liq.spreadPct) ? ` · ${liq.spreadPct.toFixed(2)}%${num(liq.limits.max_spread_pct) ? ` (limit ≤ ${liq.limits.max_spread_pct}%)` : ''}` : ''}` : 'no two-sided quote'));
        lines.push(kv('Volume / OI', `${num(liq.volumeLots) ? liq.volumeLots.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—'} lots (limit ≥ ${liq.limits.min_volume_lots ?? '—'} lots) · OI ${num(liq.oiLots) ? liq.oiLots.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—'} lots (limit ≥ ${liq.limits.min_oi_lots ?? '—'} lots)`));
      }
      const p = row.premium;
      if (p) lines.push(kv('Premium now', `${p.text}${p.basis ? ` (${p.basis})` : ''}${num(p.limit) ? ` · chase limit ${p.limit}%` : ' · chase limit not in this payload'}`, p.chase ? 'act' : ''));
      steps.push({n: 3, id: 'evidence', title: 'Evidence', state: row.chip.text === 'BLOCKED' ? 'now' : ['HELD', 'UNAVAILABLE', 'GATE BLOCK'].includes(row.chip.text) ? 'warn' : 'done',
        chip: {text: row.chip.text === 'DECIDE' ? 'RULE-MATCH UNPROVEN' : row.chip.text, tone: row.chip.tone === 'dec' ? 'info' : row.chip.tone}, lines, notes: [], actions: []});
    } else if (kind === 'position' && row.src.idea) steps.push({n: 3, id: 'evidence', title: 'Evidence', state: 'done', chip: {text: 'AS AT APPROVAL', tone: 'info'}, lines: [], notes: ['The checks ran when you approved the idea; see the idea in Review → Session outcomes.'], actions: []});
    else if (kind === 'position') steps.push(NA(3, 'evidence', 'Evidence', 'No gate ran: you took this trade yourself.'));
    else if (kind === 'pick' || kind === 'observed' || kind === 'approaching') steps.push(NA(3, 'evidence', 'Evidence', 'Selection rule UNPROVEN; no gate runs on watch rows.'));
    else steps.push(NA(3, 'evidence', 'Evidence', 'Not applicable to this row.'));
    // 4 Risk and size
    if (kind === 'idea' || kind === 'waiting') {
      const it = kind === 'idea' ? levelsOfItem(row.src, row.idea) : {entry: row.src.idea?.entry, stop: row.src.idea?.stop, c: row.src.idea?.contract};
      const lot = lotOf(it.c?.lot_size, row.src.liquidity?.lot_size, row.src.idea?.lot_size);
      const sz = sizingFacts({entry: it.entry, stop: it.stop, lotSize: lot, budget, server: row.src.sizing});
      const rr = num(row.src.reward_risk) ? row.src.reward_risk : null;
      const disc = disciplineFacts(row, src, now);
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: sz.fits === 0 ? 'warn' : 'done', chip: {text: 'ADVISORY', tone: 'info'},
        lines: [kv('1-lot risk to the stop', num(sz.lossPerLot) ? `${money(sz.lossPerLot)}${num(sz.oneR) ? ` = ${(sz.lossPerLot / sz.oneR).toFixed(2)} R` : ''}` : 'UNKNOWN'),
          kv('Capital for 1 lot', money(sz.notional)), kv('Lots that fit', sz.text, sz.fits === 0 ? 'act' : ''),
          kv('Budget', `${sz.oneRText} · ${sz.capText}`),
          ...(rr ? [kv('Break-even hit rate', `about ${Math.round(100 / (1 + rr))}% at R:R ${rr.toFixed(2)} before costs (higher after costs)`)] : [])],
        notes: [`Source: ${sz.source}. Information only: personal limits are advisory (D-006); nothing is enforced or ordered.`, ...disc], actions: []});
    } else if (kind === 'position') {
      const r = row.src, stop = r.current_stop ?? r.stop;
      const per = num(stop) && num(r.ltp) ? (r.side === 'SELL' ? stop - r.ltp : r.ltp - stop) : null;
      const risk = num(per) && num(r.quantity) ? Math.max(0, per) * Math.abs(r.quantity) : null;
      steps.push({n: 4, id: 'risk', title: 'Risk and size', state: num(stop) ? 'done' : 'warn', chip: {text: num(stop) ? 'AT CURRENT STOP' : 'UNKNOWN', tone: num(stop) ? 'info' : 'act'},
        lines: [kv('Risk at current stop', num(risk) ? `${money(risk)} for ${r.quantity} qty${num(budget.one_r) ? ` = ${(risk / budget.one_r).toFixed(2)} R` : ''}` : 'UNKNOWN: no stop set')],
        notes: ['Entry sizing is not shown on an open trade.', ...disciplineFacts(row, src, now)], actions: []});
    } else steps.push(NA(4, 'risk', 'Risk and size', 'Not applicable to this row.'));
    // 5 Decision
    if (kind === 'idea') {
      const acts = [];
      if (!readOnly && row.approval.mode === 'approve') acts.push({id: 'approve', label: 'Approve', title: 'Approve (recorded only; nothing is ordered)', item: row.src});
      if (!readOnly && row.approval.mode === 'override') acts.push({id: 'override', label: 'Approve anyway (write a reason)', title: 'Recorded only; nothing is ordered. The server checks the reason.', item: row.src, minChars: src.limits?.idea_gate?.min_override_chars ?? 1});
      if (!readOnly && row.approval.mode !== 'none') acts.push({id: 'reject', label: 'Reject', item: row.src});
      steps.push({n: 5, id: 'decision', title: 'Decision', state: row.approval.mode !== 'none' ? 'dec' : 'done', chip: {text: row.approval.mode !== 'none' ? 'YOUR DECISION' : 'NOT APPROVABLE', tone: row.approval.mode !== 'none' ? 'dec' : 'mute'},
        lines: [], notes: [row.approval.reason, readOnly && row.approval.mode !== 'none' ? 'Read-only here: approve or reject on the desk PC (remote writes are refused).' : '', 'Approve records your decision only; nothing is ordered.'].filter(Boolean), actions: acts});
    } else if (kind === 'waiting' || (kind === 'position' && row.src.link)) {
      const at = kind === 'waiting' ? row.src.approved_at : row.src.link?.entered_at;
      steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: 'APPROVED', tone: 'info'}, lines: [], notes: [`Approved by you${at ? ` (${stamp(at)})` : ''} · recorded only.`], actions: []});
    } else if (kind === 'decided') steps.push({n: 5, id: 'decision', title: 'Decision', state: 'done', chip: {text: words(row.src.status), tone: 'mute'}, lines: [], notes: [`${words(row.src.status).toLowerCase()}${row.src.decision_note ? `: ${row.src.decision_note}` : ''}`], actions: []});
    else if (watchKind) steps.push(NA(5, 'decision', 'Decision', 'No Approve / Reject: information only, observe-only.'));
    else steps.push(NA(5, 'decision', 'Decision', 'Nothing to approve.'));
    // 6 My trade
    if (kind === 'position') {
      const r = row.src, t = r.targets || [], stop = r.current_stop ?? r.stop;
      const stale = row.stale;
      const asOfText = row.asOf ? new Date(row.asOf).toLocaleTimeString('en-IN', {timeZone: 'Asia/Kolkata', hour12: false}) : '?';
      const exits = row.alerts.filter(g => /TIME_EXIT|EXPIRY_EXIT/.test(String(g.latest.event_type)));
      steps.push({n: 6, id: 'trade', title: 'My trade', state: stale ? 'warn' : row.chip.tone === 'crit' ? 'now' : 'done', chip: {text: row.chip.text, tone: row.chip.tone},
        lines: [kv('Fills', `${r.side || ''} ${r.quantity ?? '—'}${num(r.lots) ? ` (${r.lots} lot × ${lotOf(r.lot_size) ?? '?'})` : ''} @ ${price(r.avg_price)}${r.opened_at ? ` · ${stamp(r.opened_at)}` : ' · carried'}`),
          kv('LTP', `${price(r.ltp)}${stale ? ` · STALE as of ${asOfText}` : num(r.quote_age_seconds) ? ` · ${F.ageText(r.quote_age_seconds)} old` : ''}`, stale ? 'stale' : ''),
          kv('P&L', `${signedMoney(r.pnl)} (${r.pnl_basis === 'FILLS_FIFO_V1' ? 'fills, gross' : 'gross'})${stale ? ` · as of ${asOfText}` : ''}`, stale ? 'stale' : num(r.pnl) ? (r.pnl >= 0 ? 'up' : 'down') : ''),
          kv('Current stop', `${price(stop)}${r.stop_trailed && num(r.initial_stop) ? ` (initial ${price(r.initial_stop)}, trailed)` : ''}`),
          kv('Targets', t.map(price).join(' / ') || '—'),
          ...(exits.length ? [kv('Exit rule', `${words(exits[0].latest.event_type)} at ${stamp(exits[0].latest.event_at)} · your decision`, 'act')] : [])],
        notes: [stale ? `Prices ${num(r.quote_age_seconds) ? Math.round(r.quote_age_seconds) : '?'} s old (limit ${src.monitor?.config?.quote_stale_seconds ?? '?'} s): stop/target alerts paused (the Tracker raises no price alert from a stale quote).` : '',
          Array.isArray(r.early_exit?.active) && r.early_exit.active.length ? `Early-exit warning: ${r.early_exit.active[0].reason}. Review the position; this is not a stop.` : '',
          r.link ? `Linked to MIA idea ${r.idea?.name || r.link.idea_id}.` : ''].filter(Boolean),
        actions: [], bar: {stop, entry: r.avg_price, ltp: r.ltp, t1: t[0]}});
    } else if (kind === 'waiting') {
      const acts = readOnly ? [] : [{id: 'took', label: 'I took this', link: row.src.link_id}, {id: 'skip', label: 'Skip', link: row.src.link_id}];
      steps.push({n: 6, id: 'trade', title: 'My trade', state: 'dec', chip: {text: 'NOT ENTERED', tone: 'info'}, lines: [kv('Lapses', F.leftText(row.src.lapse_at))],
        notes: ['Buy in Kite (you place the order); an exact-symbol buy links automatically, otherwise use "I took this". Bookkeeping only.'], actions: acts});
    } else if (kind === 'closed') steps.push({n: 6, id: 'trade', title: 'My trade', state: 'done', chip: {text: 'CLOSED', tone: 'mute'}, lines: [kv('Fills', `${price(row.src.avg_price)} → ${price(row.src.exit_price)}`), kv('P&L', `${signedMoney(row.src.pnl)} (gross)`)], notes: [], actions: []});
    else steps.push(NA(6, 'trade', 'My trade', kind === 'idea' ? 'Not entered.' : 'No trade of yours on this row.'));
    // 7 Outcome
    const oc = row.ideaId && src.outcomes ? (src.outcomes.items || []).find(x => x.idea_id === row.ideaId) : null;
    if (oc) steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'done', chip: {text: words(oc.outcome || oc.status || 'RECORDED'), tone: 'info'}, lines: Object.entries(oc).filter(([k, v]) => ['outcome', 'r_multiple', 'net_rupees_1_lot', 'reason'].includes(k) && v != null).map(([k, v]) => kv(words(k), String(v))), notes: ['From your own rules and fills, not advice.'], actions: []});
    else if (kind === 'position') steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'open', chip: {text: 'OPEN', tone: 'mute'}, lines: [], notes: ['Written after the trade closes.'], actions: []});
    else if (kind === 'closed') steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'done', chip: {text: 'CLOSED', tone: 'mute'}, lines: [kv('Gross', signedMoney(row.src.pnl))], notes: [], actions: []});
    else if (kind === 'pick' || kind === 'observed') steps.push({n: 7, id: 'outcome', title: 'Outcome', state: 'open', chip: {text: words(row.src.outcome || row.src.state || row.src.status || 'RUNNING'), tone: 'mute'}, lines: [], notes: ['Folded into the evening session outcomes.'], actions: []});
    else steps.push(NA(7, 'outcome', 'Outcome', 'Written at the close (Review → Session outcomes).'));
    return steps;
  }
  function watchLines(row) {
    const s = row.src;
    if (row.kind === 'plan') {
      const n = s.backdrop?.indices?.NIFTY || {};
      return [kv('NIFTY', `${price(n.spot)}${num(n.gap_pct) ? ` · gap ${n.gap_pct.toFixed(2)}%` : ''} · PDH ${price(n.pdh)} · PDL ${price(n.pdl)}`),
        kv('Regime', `${words(s.backdrop?.regime?.canonical || 'unknown')} (${words(s.backdrop?.regime?.confidence || '?').toLowerCase()})`),
        kv('India VIX', num(s.backdrop?.india_vix?.value) ? price(s.backdrop.india_vix.value) : `UNAVAILABLE${s.backdrop?.india_vix?.reasons?.value ? `: ${s.backdrop.india_vix.reasons.value}` : ''}`),
        kv('F&O ban', s.calendar?.fno_ban == null ? `UNKNOWN: ${s.calendar?.reasons?.fno_ban || 'not loaded'}` : String((s.calendar.fno_ban || []).length ?? s.calendar.fno_ban)),
        kv('Risk budget', s.risk?.words || '—'),
        ...(s.checklist || []).map(c => kv(c.label, `${c.state}${c.detail ? ` · ${c.detail}` : ''}`, c.state === 'BLOCK' ? 'act' : ''))];
    }
    if (row.kind === 'pick') return [kv('Trigger', `${words(s.trigger?.kind || '')} ${price(s.trigger?.level)}`), kv('Levels', `E ${price(s.levels?.entry)} · SL ${price(s.levels?.stop)} · T1 ${price((s.levels?.targets || [])[0])}`),
      kv('Status', `${words(s.status)}${(s.blocked_by || []).length ? ` · ${s.blocked_by.map(words).join(', ').toLowerCase()}` : ''}`), ...((s.why || []).slice(0, 3).map(w => kv('Why', w)))];
    if (row.kind === 'observed') return [kv('Signal', `${words(s.state || s.status || '')} · ${s.family || ''}`), kv('Levels', `E ${price(s.entry)} · SL ${price(s.stop)} · T1 ${price((s.targets || [])[0])}`)];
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
    ['Trade R and account R', 'Trade R = result divided by this trade\'s own planned risk. Account R = rupees divided by your 1R.', 'Sizing and open risk on this desk use account R (1R from the risk budget). Outcomes use trade R and need a stop at entry; never guessed.', 'T-353; risk_budget.yaml'],
    ['Stop and trail', 'The stop is where the plan says the trade is wrong. A trail moves the stop towards profit after a target.', 'Only the rule stop and its trail. Never tightened to fit a budget; the budget changes the lot count.', 'R-083; ideas.yaml exits.trailing'],
    ['Approval vs acknowledge', 'Approve = your recorded decision on an idea. Acknowledge = "I have seen this alert".', 'Neither places an order. Acknowledging stops the highlight and the banner; the state stays.', 'T-283; alerts.yaml'],
    ['SHADOW mode', 'Signals are recorded and analysed; nothing is sent to Telegram, nothing is traded.', 'The default; it cannot be changed from a page.', 'CLAUDE.md safe defaults; risk.yaml'],
    ['UNAVAILABLE / fail-closed', 'A check that could not run. Fail-closed means it counts as not passed.', 'Alert-quality gates never show PASS with an UNAVAILABLE check; approving needs a written reason, or is impossible if BLOCKED.', 'D-006; risk_gate.py'],
    ['1R and the capital cap', '1R is the rupee risk of one standard trade, a percent of capital. The cap limits the premium paid in one trade.', 'Lots that fit = the smaller of "by risk" and "by capital". Information only (D-006).', 'risk_budget.yaml; D-006'],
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
    'EXPIRY EXIT': ['The contract is near its expiry rule. Your decision; its tier is unchanged until you decide (Q3).', 'ideas.yaml options.exit_days_before_expiry', 'Alert tiers'],
    'CONTRACT?': ['The contract you hold is not listed as valid any more. It is still shown because you hold it.', 'contract_validity.py', 'UNAVAILABLE / fail-closed'],
    DECIDE: ['A rule matched and every risk check ran without a block, so it waits for your decision. No sound.', 'risk.yaml idea_gate', 'Rule match (unproven)'],
    UNAVAILABLE: ['At least one risk check could not run, so the verdict is not PASS. Approving is possible; read step 3 first.', 'risk_gate.py (fail-closed)', 'UNAVAILABLE / fail-closed'],
    'GATE BLOCK': ['A risk check failed. In enforce mode approving needs a written reason; the server checks it.', 'risk.yaml idea_gate', 'UNAVAILABLE / fail-closed'],
    BLOCKED: ['A server blocker (thin or missing quote, invalid levels, or a non-overridable check) stops approval. No override.', 'risk.yaml idea_gate.non_overridable_checks', 'UNAVAILABLE / fail-closed'],
    HELD: ['The backtest gate held this idea. A held idea is not approvable (backtest_gate allow_override is off).', 'risk.yaml backtest_gate', 'Rule match (unproven)'],
    TEST: ['Replayed from recorded sessions. TEST data is never forwarded and never approvable.', 'test-mode (FT-07)', 'SHADOW mode'],
  };
  const STEP_LEARN = {
    alert: 'Only alerts about trades you hold can interrupt. Acknowledge means "seen"; it changes no state.',
    idea: 'Points, ₹ per lot and R are read from the idea\'s own levels and your 1R; the entry is a stop-limit trigger.',
    evidence: 'Gates check alert quality (ban list, time, spread, volume). A check that cannot run is UNAVAILABLE and never counts as PASS. Look at the backtest n and the after-cost result first.',
    risk: 'Lots that fit = the smaller of "by risk" and "by capital". The stop is never tightened to fit a budget.',
    decision: 'Approve records your decision only. There is no key for it, on purpose.',
    trade: 'P&L states its basis (fills, gross). A stale price pauses stop and target alerts.',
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
    if (row.kind === 'observed') return {text: 'Observed by the signal engine; observe-only, never approvable.', term: 'Rule match (unproven)', source: 'signal engine (observe mode)'};
    if (row.kind === 'plan') return {text: (s.notes || [])[0] || "Today's plan from the pre-market data.", term: '1R and the capital cap', source: 'premarket plan'};
    return {text: s.decision_note || s.title || '', term: null, source: null};
  }

  const api = Object.freeze({SETTINGS, LANES, FILTERS, groupAlerts, tierOfAlert, levelFacts, levelText, sizingFacts, premiumFacts, liquidityFacts,
    levelsOfItem, displayName, phaseOf, expiryFacts, buildDesk, defaultSelection, neighbour, stripFacts, disciplineFacts, caseSteps, whyLine, istClock,
    GLOSSARY, STEP_LEARN});
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.MIA_DESK_MODEL = api;
})(typeof window !== 'undefined' ? window : null);
