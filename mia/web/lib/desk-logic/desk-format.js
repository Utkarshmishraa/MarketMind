"use strict";
// T-389.3: shared formatting helpers of the Orchestrator desk. Moved out of ideas-view.js WITHOUT behaviour change so the
// current layout (ideas-view.js) and the new desk (desk-model.js / desk-v2.js, T-389) use the same words and numbers.
// Pure functions only (one exception: copyPlainText, with an injectable window/document): no fetch, no storage. Loaded before ideas-view.js (window.MIA_FMT); node tests require()
// it directly. Decision support only: nothing here sizes, approves or orders anything.
(function () {
  // T-1524: the ONE age rule of web and Desk (lib/ui-core/age.js): whole minutes, floored, never rounded up
  const {coarseDuration} = require('../ui-core/age.js');   // T-1524
  // T-1724: num, dateOf, price, hhmm and the test-mode gate live in fmt-core.js (the alert rules and the test-mode hook load
  // only that file); read here, never copied, and re-exported below.
  const {num, dateOf, price, hhmm, TEST_TITLE, TEST_LABEL, testGate} = require('./fmt-core.js');
  const {stopInForce} = require('../stop-in-force.js');   // T-2050: the one stop of an open leg
  const {rText} = require('../r-format.js');   // T-2155: the one R text
  // T-389 performance: the formatters are built once (Intl objects are costly to create). Same locales and options as
  // the toLocale*String calls they replace, so the output is identical (ECMA-402: toLocaleString = Intl.*Format.format).
  const NF_MONEY = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2});
  const NF_WHOLE = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 0});
  const DT_IST = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
  const DT_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'});
  // T-960 (gate fix, 17 Oct): the day has no leading zero ("8 Oct"), the same as the client's one IST format
  // (lib/ist-format.js istDate: "5 Oct"), so the Desk and the app print one date and ageLabel matches the client after 24 h.
  const DT_DDMON = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short'});
  // T-2080: a session day ("2026-10-26") as "Mon 26 Oct" (no comma, whatever the browser); a calendar date, so read in UTC
  const DT_WDAY = new Intl.DateTimeFormat('en-GB', {timeZone: 'UTC', weekday: 'short', day: 'numeric', month: 'short'});
  const sessionDay = iso => {
    const d = new Date(`${iso}T00:00:00Z`);
    if (!Number.isFinite(d.getTime())) return String(iso || 'an unknown day');
    const part = Object.fromEntries(DT_WDAY.formatToParts(d).map(x => [x.type, x.value]));
    return `${part.weekday} ${part.day} ${part.month}`;
  };
  const money = v => num(v) ? `₹${NF_MONEY.format(v)}` : '—';
  const signedMoney = v => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${NF_WHOLE.format(Math.abs(v))}` : '—';
  const ist = iso => { const date = dateOf(iso); return date ? DT_IST.format(date) : '—'; };
  const words = s => String(s || '').replaceAll('_', ' ');
  // live 29 Oct ("PLAN exit reached" on the Desk): an event code as a sentence-case phrase (PLAN_EXIT_REACHED -> 'Plan exit reached')
  const eventWords = s => { const w = words(s).toLowerCase().trim(); return w ? w.charAt(0).toUpperCase() + w.slice(1) : w; };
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
    return istDay(iso) === todayIst(nowMs) ? hhmm(iso)
      : `${DT_DDMON.format(dateOf(iso))} ${hhmm(iso)}`;
  };
  const stamp = iso => stampAt(iso);
  const tsOf = iso => Date.parse(iso) || 0;
  // User 5 Oct: names as Zerodha Kite shows them.
  const kiteName = c => (c && (c.display_name || c.label)) || '';
  // T-386 follow-up (CURRENT_STATE 7 Oct "the Kite symbol copy can still paste garbled text"): the clipboard gets
  // exactly the plain Kite tradingsymbol. Same rules as the server's lib/personal-trades.js kiteSymbol(): NFKC (full-width
  // letters), invisible / formatting characters removed (zero-width, BOM, soft hyphen, bidi marks and isolates), edge
  // and non-breaking spaces trimmed, upper case, an exchange prefix ("NFO:") dropped. Anything that is still not a
  // symbol gives '' (never a guessed symbol).
  const INVISIBLE = /[­؜᠎​-‏‪-‮⁠-⁤⁦-⁩﻿]/g;
  const EDGE_SPACE = /^[\s   　]+|[\s   　]+$/g;
  function kiteSymbolText(raw) {
    if (raw == null) return '';
    let text = String(raw);
    try { text = text.normalize('NFKC'); } catch { /* old engine: keep as is */ }
    text = text.replace(INVISIBLE, '').replace(EDGE_SPACE, '').toUpperCase();
    if (/^[A-Z]{2,4}:/.test(text)) text = text.slice(text.indexOf(':') + 1);
    return /^[A-Z0-9][A-Z0-9&._-]*$/.test(text) ? text : '';
  }
  const COPY_LABEL = Object.freeze({idle: 'Copy', done: 'Copied', failed: 'Copy failed - select and copy'});   // plain ASCII
  const COPY_MS = Object.freeze({done: 1500, failed: 4000});   // how long the label stays before it says Copy again
  // User 8 Oct 2026: tag every block a language model wrote with a chip that says just "AI" and a short tooltip; computed
  // values (rules, indicators, risk maths, the deterministic review) never carry it. The model name is not printed.
  const AI_CHIP = Object.freeze({text: 'AI', title: 'AI-written — please verify.'});
  const aiChip = doc => {   // doc injectable for node tests
    const node = doc.createElement('span');
    node.className = 'ai-chip';
    node.textContent = AI_CHIP.text;
    node.title = AI_CHIP.title;
    node.tabIndex = 0;
    node.setAttribute('aria-label', `AI: ${AI_CHIP.title}`);
    return node;
  };
  /**
   * Copy plain text; done(true) when it reached the clipboard, done(false) when the caller must offer manual selection.
   * navigator.clipboard exists only on secure pages (HTTPS, localhost); the plain-HTTP LAN page uses an off-screen
   * textarea + execCommand('copy') inside the same click (user gesture). The only DOM helper in this file: the window
   * and document are injectable so node tests can drive it.
   */
  function copyPlainText(text, done, env = {}) {
    const win = env.win !== undefined ? env.win : (typeof window !== 'undefined' ? window : undefined);
    const doc = env.doc !== undefined ? env.doc : (typeof document !== 'undefined' ? document : undefined);
    const value = String(text ?? '');
    const finish = ok => { try { done(Boolean(ok)); } catch { /* label update only */ } };
    if (!value) { finish(false); return; }
    const legacy = () => {
      if (!doc || typeof doc.createElement !== 'function' || typeof doc.execCommand !== 'function' || !doc.body) return false;
      const area = doc.createElement('textarea');
      area.value = value;
      area.setAttribute('readonly', '');
      area.setAttribute('aria-hidden', 'true');
      // Off-screen but rendered (display:none would copy nothing); 16px so iOS does not zoom.
      area.style.cssText = 'position:fixed;top:0;left:-9999px;width:1px;height:1px;padding:0;border:0;opacity:0;font-size:16px;';
      const active = doc.activeElement;
      doc.body.appendChild(area);
      let ok = false;
      try {
        if (typeof area.focus === 'function') area.focus();
        area.select();
        if (typeof area.setSelectionRange === 'function') area.setSelectionRange(0, value.length);
        ok = Boolean(doc.execCommand('copy'));
      } catch { ok = false; }
      finally {
        doc.body.removeChild(area);
        if (active && typeof active.focus === 'function') { try { active.focus(); } catch { /* ignore */ } }
      }
      return ok;
    };
    const api = win && win.isSecureContext && win.navigator && win.navigator.clipboard;
    if (!api || typeof api.writeText !== 'function') { finish(legacy()); return; }
    try { api.writeText(value).then(() => finish(true), () => finish(legacy())); } catch { finish(legacy()); }
  }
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
  // T-335: the idea / position `stop` is the CURRENT stop; the stop at entry is `initial_stop`.
  const initialStopText = o => (o && o.stop_trailed && num(o.initial_stop) ? `Initial stop ${price(o.initial_stop)}` : '');
  // 8 Oct 2026 (v1 paper ideas): the stop cell says whether it trailed and always shows the stop at entry beside it.
  const paperStop = idea => {
    const atEntry = num(idea?.initial_stop) ? idea.initial_stop : num(idea?.events?.[0]?.detail?.stop) ? idea.events[0].detail.stop : null;
    const trailed = Boolean(idea?.stop_trailed) || (num(atEntry) && num(idea?.stop) && atEntry !== idea.stop);
    return {label: trailed ? 'Current stop (trailed)' : 'Current stop', value: idea?.stop, sub: num(atEntry) ? `stop at entry ${price(atEntry)}` : 'stop at entry —'};
  };
  // newest trigger first (an immutable time), ties by id: the v1 paper-idea lists
  const newestEntryFirst = (a, b) => (Date.parse(b.entry_at) || 0) - (Date.parse(a.entry_at) || 0) || String(a.idea_id).localeCompare(String(b.idea_id));
  const levelsIssueText = o => (o && o.levels_valid === false && o.levels_issue
    ? (o.levels_issue === 'LEVELS_NOT_PRICED' ? 'Levels not priced yet' : `Invalid levels: ${words(o.levels_issue).toLowerCase()}`) : '');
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
  const gateValue = (v, unit) => v == null ? '—' : unit === 'rupees' ? money(v) : unit === 'percent' ? `${v}%`
    : unit === 'ratio' && typeof v === 'number' ? v.toFixed(2) : `${typeof v === 'number' ? v.toLocaleString('en-IN') : v}${unit && unit !== 'IST' ? ` ${unit}` : ''}`;
  // T-190 backtest wording helpers (REAL_OPTION and MODELLED numbers are never mixed).
  const BT_LAYER = {'REAL_OPTION|minute': 'Real option 1m', 'MODELLED|5minute': 'Modelled 5m', 'MODELLED|minute': 'Modelled 1m'};
  const btMonth = d => d ? new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', {month: 'short', year: '2-digit'}) : '?';
  // T-935 (FT-42): a T1 rate is shown only from enough trades. The floor is the stats block's own replay_lab baseline
  // (baseline.min_n / baseline.sufficient = config/validation.yaml reporting.min_n, "every T1 rate shown to a user");
  // a block without that baseline (the list summary leaves it out) uses the desk's existing FT-42 floor, the one the
  // backtest-gate line in ideas-view.js applies. Below it: "too few trades to judge (n=N)", the count kept visible.
  const BT_FT42_MIN_N = 20;
  const btTooFew = s => {
    const base = s && s.baseline && typeof s.baseline === 'object' ? s.baseline : null;
    if (base && typeof base.sufficient === 'boolean') return !base.sufficient;
    return s.n < (base && num(base.min_n) ? base.min_n : BT_FT42_MIN_N);
  };
  // 20 Oct gate (T-1119 cards): a stats block without t1_rate printed 'T1 NaN%', and a loss read '₹-128'; the T1 part is
  // shown only when the rate is a number, and a loss per lot reads −₹128 (a gain stays ₹420)
  const btT1 = s => (Number.isFinite(Number(s.t1_rate)) && s.t1_rate !== null ? ` · T1 ${Math.round(s.t1_rate * 100)}%` : '');
  const btMoney = v => (num(v) && v < 0 ? `−₹${NF_MONEY.format(Math.abs(v))}` : money(v));
  const btStats = s => !(s && s.n) ? 'n 0'
    : btTooFew(s) ? `too few trades to judge (n=${s.n}) · ${btMoney(s.expectancy_rupees)}/lot`
    : `n ${s.n}${btT1(s)} · ${btMoney(s.expectancy_rupees)}/lot`;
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
  const pctText = v => (num(v) ? `${v.toFixed(2)}%` : '—');
  const lotsText = v => (num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—');
  // Age labels: "45 s", "2 min", "1 h 57 min"; after 24 h, the source's IST date. T-1524: the web's own ageLabel
  // (lib/ist-format.js), no second copy; whole minutes floored like lib/ui-core/age.js.
  const {ageLabel} = require('../ist-format.js');
  // T-1445 / T-1524: a stale value's age in whole minutes ("STALE · 3 min"), the web's ageChip words
  const staleAge = seconds => (num(seconds) ? `STALE · ${coarseDuration(seconds)}` : 'STALE');
  const leftText = iso => {
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return 'no lapse time';
    const mins = Math.round((t - Date.now()) / 60000);
    return mins > 0 ? `lapses ${hhmm(iso)} · ${mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins} min`} left` : `lapses ${hhmm(iso)} · due now`;
  };

  // T-1724: the test-mode gate (TEST_TITLE, TEST_LABEL, testGate) is fmt-core.js's, re-exported below.

  // ── 9 Oct 2026 clarity pass (user: "numbers floating everywhere; the user is an inexperienced trader"). Pure helpers
  // that turn figures the case file already shows into ONE plain sentence, a few labelled key figures and a price
  // ladder. Nothing new is computed beyond simple differences of shown prices; unknown stays UNKNOWN, never zero.
  // Wording: facts only, never "approve", "size" or "order" advice. T-882 / T-924: no personal budget unit exists, so R is
  // only ever the trade's own multiple, written "trade R".
  const UNK = 'UNKNOWN';
  const rs = v => (num(v) ? `₹${price(v)}` : `a price ${UNK}`);
  const signR = v => rText(v, {unit: false});   // T-2155: the one R text (lib/r-format.js)
  const lotWords = (qty, lot, lots) => {
    const q = num(qty) ? Math.abs(qty) : null;
    const l = num(lots) ? lots : q != null && num(lot) && lot > 0 && Number.isInteger(q / lot) ? q / lot : null;
    if (l != null && q != null) return `${l} lot${l === 1 ? '' : 's'} (${NF_WHOLE.format(q)} qty)`;
    return q != null ? `${NF_WHOLE.format(q)} qty` : '';
  };
  const pnlWords = (v, basis) => (!num(v) ? `profit or loss ${UNK}` : v === 0 ? `no profit or loss ${basis}` : `${v > 0 ? 'profit' : 'loss'} ${money(Math.abs(v))} ${basis}`);
  const toneOf = v => (!num(v) || v === 0 ? '' : v > 0 ? 'up' : 'down');
  const keyCard = (label, value, sub, tone) => ({label, value, sub: sub || '', tone: tone || ''});
  /** Price ladder, highest first; each rung says what it means for the whole position in ₹ from the entry (gross). */
  function priceLadder(points, {entry, qty, side, paise} = {}) {
    const sign = side === 'SELL' ? -1 : 1;
    const q = num(qty) ? Math.abs(qty) : null;
    const rungs = points.filter(p => p && num(p.price));
    if (rungs.length < 3) return null;
    rungs.sort((a, b) => b.price - a.price);
    return rungs.map(p => {
      const rupees = p.kind !== 'entry' && num(entry) && q != null ? sign * (p.price - entry) * q : null;
      const fine = v => `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${price(Math.abs(v))}`;   // per-share rungs keep the paise
      return {...p, value: price(p.price), rupees: rupees == null ? '' : paise ? fine(rupees) : signedMoney(rupees), tone: toneOf(rupees)};
    });
  }
  /** An open position of yours (the desk row's /monitor record). leg = the risk-day leg (charges included) when present. */
  // T-612.7 (user Q3, 9 Oct): noPnl = the desk's version: no open P&L figure (sentence, card, the ladder's Now rung); Personal
  // trades keeps them. Risk at the stop stays (an input to the decision).
  function plainPosition(r, {leg, stale, asOf, marketClosed, noPnl} = {}) {   // T-924: no oneR (no personal 1R, T-882)
    const o = r || {};
    const sell = String(o.side || '').toUpperCase() === 'SELL';
    // T-2050: the stop in force (Tracker level_sources.in_force: your plan > your GTT > MIA rule); a tighter MIA trail is
    // its own labelled fact. A row without an in-force answer keeps its own stop.
    const force = o.level_sources && o.level_sources.in_force ? stopInForce(o) : null;
    const stop = force ? force.stop : num(o.current_stop) ? o.current_stop : num(o.stop) ? o.stop : null;
    const ruleStop = !force || force.source === 'MIA_RULE';
    const stop0 = num(o.initial_stop) ? o.initial_stop : num(o.stop) && !o.stop_trailed ? o.stop : null;
    const t = Array.isArray(o.targets) ? o.targets.filter(num) : [];
    const sign = sell ? -1 : 1;
    // 9 Oct rehearsal: ONE trade R, the Tracker's risk_now.r_multiple_now (passed through /monitor), never recomputed
    // here from the average and the rule stop (the desk said −0.43 while Personal trades said −0.15 for the same leg).
    const tradeR = num(o.r_multiple_now) ? o.r_multiple_now : null;
    // the open P&L is the Tracker's fills figure; when it is UNKNOWN (fills disagree with Kite) the average is not a
    // P&L basis either, so the ladder shows no rupees instead of a figure the P&L line calls UNKNOWN
    const pnlKnown = num(o.pnl);
    const size = lotWords(o.quantity, o.lot_size, o.lots);
    const nowWords = !num(o.ltp) ? `The price now is ${UNK}.`
      : `${stale ? `The last price was ${rs(o.ltp)} (STALE${asOf ? ` as of ${asOf}` : ''})` : marketClosed ? `The last price at the close was ${rs(o.ltp)}` : `It is now ${rs(o.ltp)}`}${noPnl ? '' : ` — open ${pnlWords(o.pnl, 'before charges')}`}${num(tradeR) ? ` (${signR(tradeR)} trade R)` : ''}.`;
    const sentence = `You ${sell ? 'sold' : 'bought'} ${size ? `${size} ` : ''}at ${rs(o.avg_price)} (average). ${nowWords}`;
    const move = sell ? 'rises' : 'falls';
    let risk;
    if (!num(stop)) risk = {text: 'No stop is set, so the possible loss cannot be measured and no stop alert can fire.', unknown: true};
    else {
      const withCharges = leg && num(leg.pnl_at_stop);
      const gross = num(o.avg_price) && num(o.quantity) ? sign * (stop - o.avg_price) * Math.abs(o.quantity) : null;
      const v = withCharges ? leg.pnl_at_stop : gross;
      risk = !num(v) ? {text: `If the price ${move} to the stop ${rs(stop)}, the loss is ${UNK}.`, unknown: true}
        : v >= 0 ? {text: `If the price ${move} to the stop ${rs(stop)}, you keep about ${money(v)} ${withCharges ? 'after charges' : 'before charges'}: the stop is past your entry.`, unknown: false}
          : {text: `If the price ${move} to the stop ${rs(stop)}, you lose about ${money(Math.abs(v))} ${withCharges ? 'including charges' : 'before charges'}.`, unknown: false};
    }
    const cards = [
      keyCard('Entry ₹', num(o.avg_price) ? price(o.avg_price) : UNK, 'your average price'),
      keyCard('Now ₹', num(o.ltp) ? price(o.ltp) : UNK, stale ? `STALE${asOf ? ` · ${asOf}` : ''}` : marketClosed ? 'last price at the close' : 'Kite price', stale ? 'stale' : ''),
      keyCard('Stop ₹', num(stop) ? price(stop) : UNK, num(stop) ? [ruleStop ? (o.stop_trailed && num(o.initial_stop) ? `trailed · at entry ${price(o.initial_stop)}` : 'current stop') : `in force · ${force.word}`,
        force && force.trail ? `${force.trail.word} ${price(force.trail.stop)}` : ''].filter(Boolean).join(' · ') : 'no stop set', num(stop) ? '' : 'act'),
      keyCard('Target ₹', t.length ? price(t[0]) : '—', t.length ? `T1${t[1] != null ? ` · T2 ${price(t[1])}` : ''}` : 'no target'),
      ...(noPnl ? [] : [keyCard('P&L now', num(o.pnl) ? signedMoney(o.pnl) : UNK, 'before charges', stale ? 'stale' : toneOf(o.pnl))]),
      keyCard('Trade R now', num(tradeR) ? signR(tradeR) : UNK, num(tradeR) ? 'from the stop at entry' : 'Tracker: no stop at entry', num(tradeR) ? '' : 'act'),
    ];
    const pts = [
      ...t.slice(0, 2).map((v, i) => ({key: `t${i + 1}`, label: `Target ${i + 1}`, price: v, kind: 'target', note: 'if reached'})),
      {key: 'now', label: 'Now', price: o.ltp, kind: 'now', note: stale ? 'STALE' : 'last price'},
      {key: 'entry', label: 'Entry', price: o.avg_price, kind: 'entry', note: 'your average'},
      {key: 'stop', label: 'Stop', price: stop, kind: 'stop', note: ruleStop ? (o.stop_trailed ? 'trailed' : 'current') : `in force · ${force.word}`},
      ...(force && force.trail ? [{key: 'trail', label: force.trail.word, price: force.trail.stop, kind: 'stop', note: 'not the stop in force'}] : []),
      ...(num(stop0) && stop0 !== stop ? [{key: 'stop0', label: 'Stop at entry', price: stop0, kind: 'stop', note: '−1 trade R here'}] : []),
    ];
    const ladder = priceLadder(pts, {entry: o.avg_price, qty: pnlKnown ? o.quantity : null, side: sell ? 'SELL' : 'BUY'});
    if (noPnl && ladder) ladder.forEach(r => { if (r.kind === 'now') { r.rupees = ''; r.tone = ''; } });
    return {sentence, risk, cards, ladder};
  }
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
  /** An idea's levels (entry trigger, stop, targets) for a beginner; per-lot rupees when the lot size is known. */
  function plainIdea({entry, stop, targets, lot, side, option, short} = {}) {
    const sell = tradeSide({side, option, short}) === 'SELL';
    const t = (targets || []).filter(num);
    const what = option ? 'premium' : 'price';
    const perLot = v => (num(v) && num(entry) && num(lot) ? (sell ? -1 : 1) * (v - entry) * lot : null);
    const loss = perLot(stop);
    const sentence = num(entry)
      ? `The idea: enter only if the ${what} trades ${sell ? 'below' : 'above'} ${rs(entry)}. Stop ${rs(stop)}${t.length ? `, first target ${rs(t[0])}` : ''}.${num(loss) ? ` If the stop is hit, 1 lot loses about ${money(Math.abs(loss))} before charges.` : ''}`
      : `The idea's entry price is ${UNK}.`;
    const cards = [
      keyCard('Entry ₹', num(entry) ? price(entry) : UNK, `only ${sell ? 'below' : 'above'} this`),
      keyCard('Stop ₹', num(stop) ? price(stop) : UNK, num(loss) ? `${signedMoney(loss)} per lot` : 'per-lot loss unknown', num(stop) ? '' : 'act'),
      keyCard('Target 1 ₹', t[0] != null ? price(t[0]) : '—', num(perLot(t[0])) ? `${signedMoney(perLot(t[0]))} per lot` : ''),
      ...(t[1] != null ? [keyCard('Target 2 ₹', price(t[1]), num(perLot(t[1])) ? `${signedMoney(perLot(t[1]))} per lot` : '')] : []),
    ];
    const pts = [...t.slice(0, 2).map((v, i) => ({key: `t${i + 1}`, label: `Target ${i + 1}`, price: v, kind: 'target', note: 'if reached'})),
      {key: 'entry', label: 'Entry', price: entry, kind: 'entry', note: 'trigger'}, {key: 'stop', label: 'Stop', price: stop, kind: 'stop', note: 'exit if reached'}];
    return {sentence, cards, ladder: priceLadder(pts, {entry, qty: lot, side: sell ? 'SELL' : 'BUY'}), ladderUnit: 'per lot'};
  }
  /** An idea's risk for ONE lot from the server's sizing block (T-400), in words; advisory, never a size to take. */
  function plainIdeaRisk(s) {   // T-924: facts only; no personal 1R (T-882), so no "= x R" against a budget unit
    const z = s && typeof s === 'object' ? s : {};
    const allIn = num(z.loss_per_lot_all_in) ? z.loss_per_lot_all_in : null;
    const sentence = num(allIn)
      ? `With 1 lot, if the stop is hit you lose about ${money(allIn)} including charges and slippage.`
      : num(z.loss_per_lot_at_stop) ? `With 1 lot, the loss to the stop is ${money(z.loss_per_lot_at_stop)} before charges; the all-in loss is ${UNK}.`
        : `The loss for 1 lot is ${UNK} (details below).`;
    const cards = [
      keyCard('Cash per lot', num(z.cash_per_lot) ? money(z.cash_per_lot) : UNK, 'premium + buy charges', num(z.cash_per_lot) ? '' : 'act'),   // T-882: no 1R
      keyCard('Loss at stop', num(allIn) ? money(allIn) : UNK, '1 lot, all-in', num(allIn) ? '' : 'act'),
      keyCard('Lots that fit', num(z.lots_that_fit) ? String(z.lots_that_fit) : UNK, 'advisory only', num(z.lots_that_fit) ? '' : 'act'),
      keyCard('Worst case', num(z.worst_case_per_lot) ? money(z.worst_case_per_lot) : UNK, 'per lot, premium to zero', num(z.worst_case_per_lot) ? '' : 'act'),
    ];
    return {sentence, cards};
  }
  /** A closed trade of yours: what you did, the prices and the result. f = figures the review already shows. */
  function plainClosed(f) {
    const o = f || {};
    const sell = String(o.side || '').toUpperCase() === 'SELL';
    const size = lotWords(o.qty, o.lot, null);
    const money2 = pnlWords(num(o.net) ? o.net : o.gross, num(o.net) ? 'after charges' : 'before charges');
    const r = num(o.rNet) ? `${signR(o.rNet)} trade R` : num(o.tradeR) ? `${signR(o.tradeR)} trade R before charges` : `trade R ${UNK}: ${o.rUnknown || 'no stop recorded at entry'}`;
    const did = !o.side ? `This trade went in at ${rs(o.entry)} and out at ${rs(o.exit)}`   // side not in the record: never guessed
      : `You ${sell ? 'sold' : 'bought'} ${size ? `${size} of ` : ''}${o.name || 'this contract'} at ${rs(o.entry)} and ${sell ? 'bought back' : 'sold'} at ${rs(o.exit)}`;
    const sentence = `${did} — ${money2} (${!num(o.net) && num(o.gross) ? `charges ${UNK}; ` : ''}${r}).`;
    const t = (o.targets || []).filter(num);
    const cards = [
      keyCard('Entry ₹', num(o.entry) ? price(o.entry) : UNK, o.openedAt ? `${sell ? 'sold' : 'bought'} at ${hhmm(o.openedAt)}` : (sell ? 'sold' : 'bought')),
      keyCard('Exit ₹', num(o.exit) ? price(o.exit) : UNK, o.closedAt ? `${sell ? 'bought back' : 'sold'} at ${hhmm(o.closedAt)}` : (sell ? 'bought back' : 'sold')),
      keyCard('Stop at entry ₹', num(o.stop0) ? price(o.stop0) : UNK, num(o.stop0) ? '−1 trade R there' : 'none recorded', num(o.stop0) ? '' : 'act'),
      keyCard('P&L', num(o.net) ? signedMoney(o.net) : num(o.gross) ? signedMoney(o.gross) : UNK, num(o.net) ? `after ${money(o.charges)} charges` : 'before charges', toneOf(num(o.net) ? o.net : o.gross)),
      keyCard('Trade R', num(o.rNet) ? signR(o.rNet) : num(o.tradeR) ? signR(o.tradeR) : UNK, num(o.rNet) ? 'after charges' : num(o.tradeR) ? 'before charges' : 'no stop at entry', num(o.rNet) || num(o.tradeR) ? toneOf(num(o.rNet) ? o.rNet : o.tradeR) : 'act'),
    ];
    const pts = [...t.slice(0, 2).map((v, i) => ({key: `t${i + 1}`, label: `Target ${i + 1}`, price: v, kind: 'target', note: 'if reached'})),
      {key: 'exit', label: 'Exit', price: o.exit, kind: 'now', note: 'you exited here'}, {key: 'entry', label: 'Entry', price: o.entry, kind: 'entry', note: 'you entered here'},
      {key: 'stop0', label: 'Stop at entry', price: o.stop0, kind: 'stop', note: '−1 trade R here'}];
    return {sentence, cards, ladder: priceLadder(pts, {entry: o.entry, qty: o.qty, side: sell ? 'SELL' : 'BUY'})};
  }
  // ── 9 Oct 2026 (user, INOXWIND pick case file): watch-only rows (picks, observed signals, paper ideas not yet
  // triggered, today's plan, index watch) get the same plain layer: one sentence that says what WOULD happen and that
  // there is nothing to approve, plain words for the trigger ("20D LOW" → "20-day low") and the distance to the trigger
  // in ₹ and % from the last price (never in ATR). Facts only; nothing here approves, sizes or orders.
  const TRIGGER_WORDS = Object.freeze({'20D_HIGH': '20-day high', '20D_LOW': '20-day low', PDH: "previous day's high", PDL: "previous day's low"});
  const triggerWords = kind => TRIGGER_WORDS[String(kind || '').toUpperCase()] || '';
  /**
   * Levels of a watch-only row in words. o = {name, side, trigger, triggerKind, stop, targets, ltp, distancePct, score,
   * scorePartial, status, triggeredPrice, option, lead, tail, unitWord}.
   */
  function plainWatchLevels(o = {}) {
    const sell = tradeSide({side: o.side, option: o.option, short: o.short}) === 'SELL';   // T-652: an option paper idea is a long option
    const trig = num(o.trigger) ? o.trigger : null;
    const t = (o.targets || []).filter(num);
    const name = o.name || 'this stock';
    const what = o.option ? 'premium' : 'price';
    const tw = triggerWords(o.triggerKind);
    const move = sell ? 'falls below' : 'rises above';
    const risk = num(trig) && num(o.stop) ? Math.abs(o.stop - trig) : null;
    const stopSide = num(trig) && num(o.stop) ? (o.stop > trig ? 'above' : 'below') : '';
    const tgtGap = num(trig) && t.length ? Math.abs(t[0] - trig) : null;
    const unit = o.unitWord || (o.option ? 'unit' : 'share');
    const status = String(o.status || '').toUpperCase();
    const triggered = status === 'TRIGGERED';
    const lead = o.lead || (triggered ? 'Triggered' : 'Watch only');
    const levels = `${num(o.stop) ? `a stop at ${rs(o.stop)}${num(risk) ? ` (${rs(risk)} ${stopSide}, risk per ${unit})` : ''}` : `a stop ${UNK}`}${t.length ? ` and a first target at ${rs(t[0])}` : ''}`;
    const tail = o.tail || (triggered ? 'Tracked on paper; nothing to approve.' : 'Nothing to approve now.');
    const sentence = !num(trig) ? `${lead}: the trigger price of ${name} is ${UNK}. ${tail}`
      : triggered
        ? `${lead}${num(o.triggeredPrice) ? ` at ${rs(o.triggeredPrice)}` : ''}: ${name} ${sell ? 'fell below' : 'rose above'} ${rs(trig)}${tw ? ` (its ${tw})` : ''}; the rule's ${sell ? 'SELL' : 'BUY'} has ${levels}. ${tail}`
        : `${lead}: if ${name} ${move} ${rs(trig)}${tw ? ` (its ${tw})` : ''}, the rule would ${sell ? 'SELL' : 'BUY'} with ${levels}. ${tail}`;
    // distance now: from the last price when there is one, else the scan's % from the last close (₹ then UNKNOWN)
    let dist;
    if (num(o.ltp) && o.ltp > 0 && num(trig)) {
      const gap = sell ? o.ltp - trig : trig - o.ltp;
      dist = gap <= 0 ? keyCard('Distance now', 'crossed', `last price ${rs(o.ltp)} is past the trigger`, 'act')
        : keyCard('Distance now', `₹${price(gap)} · ${(gap / o.ltp * 100).toFixed(2)}%`, `from the last price ${rs(o.ltp)}`);
    } else if (num(o.distancePct)) dist = keyCard('Distance now', `${o.distancePct.toFixed(2)}%`, 'from the last close (no live price; ₹ UNKNOWN)');
    else dist = keyCard('Distance now', UNK, 'no last price', 'act');
    const cards = [
      keyCard('Trigger ₹', num(trig) ? price(trig) : UNK, `${tw ? `${tw} · ` : ''}${sell ? 'sell below' : 'buy above'}`, num(trig) ? '' : 'act'),
      keyCard('Stop ₹', num(o.stop) ? price(o.stop) : UNK, num(risk) ? `₹${price(risk)} ${stopSide} · risk per ${unit}` : 'risk per share unknown', num(o.stop) ? '' : 'act'),
      keyCard('Target ₹', t.length ? price(t[0]) : '—', t.length ? `first target${num(tgtGap) ? ` · ₹${price(tgtGap)} ${sell ? 'below' : 'above'}` : ''}` : 'no target'),
      dist,
      ...(o.score !== undefined ? [keyCard('Score', num(o.score) ? o.score.toFixed(1) : 'not scored yet', num(o.score) ? (o.scorePartial ? 'PARTIAL: some parts unknown' : 'daily-scan score, 0-100') : 'not scored yet', num(o.score) && !o.scorePartial ? '' : 'act')] : []),
    ];
    const pts = [
      ...t.slice(0, 2).map((v, i) => ({key: `t${i + 1}`, label: `Target ${i + 1}`, price: v, kind: 'target', note: 'if reached'})),
      {key: 'entry', label: 'Trigger', price: trig, kind: 'entry', note: tw || 'entry'},
      {key: 'stop', label: 'Stop', price: o.stop, kind: 'stop', note: 'exit if reached'},
      ...(num(o.ltp) ? [{key: 'now', label: 'Now', price: o.ltp, kind: 'now', note: 'last price'}] : []),
    ];
    return {sentence, cards, ladder: priceLadder(pts, {entry: trig, qty: 1, side: sell ? 'SELL' : 'BUY', paise: true}), ladderUnit: `1 ${unit}`};
  }
  /** One of today's picks (GET /api/orchestrator/picks row). */
  function plainPick(p) {
    const s = p || {};
    return plainWatchLevels({name: s.symbol, side: s.side, trigger: num(s.trigger?.level) ? s.trigger.level : s.levels?.entry, triggerKind: s.trigger?.kind,
      stop: s.levels?.stop, targets: s.levels?.targets || [], ltp: s.ltp, distancePct: s.distance_pct, score: num(s.score) ? s.score : null,
      scorePartial: Boolean(s.score_is_partial), status: s.status, triggeredPrice: s.triggered_price});
  }
  /** A desk watch row (pick / observed / approaching / plan / index watch) in plain words; null when nothing to say. */
  function plainWatchRow(row) {
    const r = row || {}, s = r.src || {};
    if (r.kind === 'pick') return plainPick(s);
    if (r.kind === 'observed') {
      return plainWatchLevels({name: s.symbol || r.name, side: s.side === 'SELL' ? 'SELL' : 'BUY', trigger: s.entry, stop: s.stop, targets: s.targets || [], ltp: s.ltp,
        option: Boolean(s.option_type), lead: 'Observed only', tail: 'Observe-only signal: nothing to approve.'});
    }
    if (r.kind === 'approaching') {
      const c = s.contract || null;
      return plainWatchLevels({name: r.name || s.symbol, side: s.side === 'SELL' ? 'SELL' : 'BUY', trigger: s.entry, stop: s.stop, targets: s.targets || [], ltp: s.ltp,
        option: Boolean(c), lead: 'Paper idea, not triggered yet', tail: 'Not your trade; nothing to approve now.'});
    }
    if (r.kind === 'plan') {
      const b = s.backdrop || {}, n = b.indices?.NIFTY || {}, vix = b.india_vix?.value;
      const regime = words(b.regime?.canonical || '').toLowerCase();
      const sentence = `Today's plan (information only): NIFTY ${num(n.spot) ? `is at ${rs(n.spot)}` : `price ${UNK}`}${num(n.pdh) && num(n.pdl) ? `, between yesterday's low ${rs(n.pdl)} and high ${rs(n.pdh)}` : ''}; market regime ${regime || UNK}; India VIX ${num(vix) ? price(vix) : UNK}. Nothing to approve now.`;
      return {sentence, cards: [keyCard('NIFTY ₹', num(n.spot) ? price(n.spot) : UNK, num(n.gap_pct) ? `gap ${n.gap_pct.toFixed(2)}% at the open` : 'spot'),
        keyCard("Yesterday's high ₹", num(n.pdh) ? price(n.pdh) : UNK, 'PDH'), keyCard("Yesterday's low ₹", num(n.pdl) ? price(n.pdl) : UNK, 'PDL'),
        keyCard('India VIX', num(vix) ? price(vix) : UNK, 'expected volatility', num(vix) ? '' : 'act')]};
    }
    if (r.kind === 'watch') {
      const p = s.payload || {}, sym = p.symbol || s.symbol || 'NIFTY';
      const up = num(p.bullish_above), dn = num(p.bearish_below);
      if (!up && !dn) return null;
      const parts = [up ? `if ${sym} rises above ${rs(p.bullish_above)}, the call (CE) levels apply` : '', dn ? `if it falls below ${rs(p.bearish_below)}, the put (PE) levels apply` : ''].filter(Boolean);
      return {sentence: `Index watch: ${parts.join('; ')}. Information only; nothing to approve now.`,
        cards: [...(up ? [keyCard('Above ₹', price(p.bullish_above), 'call (CE) side')] : []), ...(dn ? [keyCard('Below ₹', price(p.bearish_below), 'put (PE) side')] : [])]};
    }
    return null;
  }
  // Steps that do not apply to a watch-only row collapse into ONE muted line instead of several N/A cards.
  const STEP_WORDS = Object.freeze({alert: 'alert', idea: 'idea', evidence: 'evidence', risk: 'risk', decision: 'decision', trade: 'your trade', outcome: 'outcome'});
  const KIND_WORDS = Object.freeze({pick: 'a watch-only pick', observed: 'a watch-only signal', approaching: 'a paper idea that has not triggered', plan: "today's plan", watch: 'an index watch'});
  function naLine(steps, kind) {
    const list = (steps || []).filter(Boolean);
    if (!list.length) return '';
    const w = list.map(s => STEP_WORDS[s.id] || String(s.title || s.id).toLowerCase());
    const joined = w.length === 1 ? w[0] : `${w.slice(0, -1).join(', ')} and ${w[w.length - 1]}`;
    const first = list[0].n, last = list[list.length - 1].n;
    return `${num(first) ? `Step${first === last ? '' : 's'} ${first === last ? first : `${first}–${last}`} · ` : ''}${joined.charAt(0).toUpperCase()}${joined.slice(1)} ${w.length === 1 ? "doesn't" : "don't"} apply to ${KIND_WORDS[kind] || 'this row'}.`;
  }
  // T-1559: why /market-context had no context (orchestrator/market_context.py reasons; context-panel.js waitState adds
  // NO_ANSWER / NETWORK / HTTP_<status>), in words; an unknown code is shown in words as it came
  const CONTEXT_REASON_WORDS = Object.freeze({NO_OPTION_DATA: 'it has no option data for this symbol',
    // T-2231: a stock's options trade, but market-data builds the option chain for index underlyings only
    CHAIN_NOT_SERVED: 'the option chain is not built for this stock (market-data builds index chains only)',
    KITE_SESSION_EXPIRED: 'the Kite session has expired; log in to Kite again', INSIGHT_UNREACHABLE: 'the Insight data service is not answering',
    INVALID_SYMBOL: 'the symbol is not valid', NOT_READ_YET: 'the first read is still running; the card reads again every 30 s',
    NO_ANSWER: 'no answer within 6 s; the card reads again every 30 s', NETWORK: 'the request did not reach the Orchestrator'});
  const contextReason = code => CONTEXT_REASON_WORDS[code] || (/^HTTP_\d+$/.test(code) ? `the request failed (${code.replace('_', ' ')})` : words(code));
  /** The side card's market-context line: never an empty header. state = loading | none | nopanel | nosymbol; reason = the
   * answer's code when there was one (T-1559). */
  function contextText(state, symbol, reason) {
    if (state === 'nosymbol' || !symbol) return 'Market context unavailable: this row has no underlying symbol to look up.';
    if (state === 'nopanel') return 'Market context unavailable: the Insight context reader is not loaded on this page.';
    if (state === 'loading') return `Reading the market context for ${symbol} from Insight…`;
    if (reason) return `Market context unavailable: Insight returned no context for ${symbol}: ${contextReason(String(reason))}. Nothing is inferred.`;
    return `Market context unavailable: Insight returned no context for ${symbol} (the Insight service is not answering, or it has no data for this symbol yet). Nothing is inferred.`;
  }

  /** One line per word, beginner wording (shown under the key figures). */
  const PLAIN_TERMS = Object.freeze({
    R: 'R = this trade\'s own risk at its stop (no personal 1R exists, T-882). 0.5 R = half of it.',
    tradeR: '1 trade R = what this trade loses if its stop at entry is hit. +2 trade R = a profit twice that size.',
    stopAtEntry: 'The stop when the trade was entered; trade R is measured from it even after the stop moves.',
    charges: 'Brokerage, STT, exchange fees, stamp duty and GST. Net = gross − charges.',
    maeMfe: 'MAE = how far the trade went against you at its worst; MFE = how far it went your way at its best.',
  });

  /** FT-07 + rehearsal 9 Oct: the TEST rows the desk shows. Today's replay rows when there are any; otherwise the LATEST
   *  replay day in the queue, with its date, so TEST is never empty until "Run test replay" is pressed today (rows are
   *  TEST data, never approvable either way). Lifecycle rows are dropped. Returns {items, watch, day, today}. */
  function testQueueRows(d, todayStr) {
    const today = todayStr || todayIst();
    const byDay = new Map();
    for (const i of d?.items || []) {
      const k = queueKind(i);
      if (k === 'lifecycle') continue;
      const day = istDay(i.received_at || i.event_at);
      if (!day) continue;
      if (!byDay.has(day)) byDay.set(day, {items: [], watch: []});
      byDay.get(day)[k === 'watch' ? 'watch' : 'items'].push({...i, test: true});
    }
    const day = byDay.has(today) ? today : [...byDay.keys()].sort().pop() || null;
    const rows = day ? byDay.get(day) : {items: [], watch: []};
    return {items: rows.items, watch: rows.watch, blocked: [], held: [], day, today: day === today};
  }

  // T-1525: the Tracker builds a closed leg's rule review once (trade_tracker/personal_trades.py closed_rule_review:
  // review.checks [{id, label, status KEPT | BROKEN | N/A | UNAVAILABLE, detail}], verdict, learn); the Desk renders it
  // here, never re-judges a rule. A record without it (an older Tracker) says so: no check is guessed.
  const REVIEW_STATUS_WORD = Object.freeze({KEPT: 'kept', BROKEN: 'broken', 'N/A': 'N/A', UNAVAILABLE: 'UNAVAILABLE'});
  const REVIEW_BADGE = Object.freeze({RULES_BROKEN: {text: 'RULES BROKEN', tone: 'act'}, PARTLY_CHECKED: {text: 'PARTLY CHECKED', tone: 'mute'},
    RULES_KEPT: {text: 'RULES KEPT', tone: 'info'}, MISSING: {text: 'NOT REVIEWED', tone: 'mute'}});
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

  // Time-awareness G10 #3: day facts are the server schedule reader's answers (the config/context read's
  // schedule.session_days.days: ISO day -> OPEN | WEEKEND | HOLIDAY | SPECIAL_PENDING, config/session_days.json from
  // mia/market_schedule.py), so a served special session (Muhurat Sun 8 Nov 2026) is a session and no weekday or holiday
  // rule lives here. The same walk as components/dashboard/schedule.js nearestSession (this file is CommonJS, node-tested).
  const dayAddIso = (iso, n) => { const d = new Date(`${iso}T00:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
  const servedDayState = (days, iso) => (days && typeof days === 'object' && typeof days[iso] === 'string' ? days[iso] : null);
  const servedClosed = st => st === 'WEEKEND' || st === 'HOLIDAY';
  /** The next (step 1) or previous (step -1) session from `iso`: {day} or {day: null, missing: the first day the answers
   *  do not cover or verify}. */
  function servedSession(days, iso, step = 1) {
    let d = iso;
    for (let i = 0; i < 20; i += 1) {
      d = dayAddIso(d, step);
      const st = servedDayState(days, d);
      if (st === 'OPEN') return {day: d, missing: null};
      if (!servedClosed(st)) return {day: null, missing: d};
    }
    return {day: null, missing: d};
  }

  // T-1473: the ONE plain-words map shared with the web (mia/web/lib/ui-core/plain-words.js, an ES module the page hands
  // over as globalThis.MIA_PLAIN). Read when text is rendered; without it (a page that does not load it) text passes unchanged.
  const plainText = s => { const P = globalThis.MIA_PLAIN; return P && typeof s === 'string' ? P.plainText(s) : s; };
  const MIA_FMT = Object.freeze({plainText, tradeSide, sideLabel, plainWatchLevels, plainPick, plainWatchRow, triggerWords, naLine, contextText, plainPosition, plainIdea, plainIdeaRisk, plainClosed, priceLadder, PLAIN_TERMS, testGate, TEST_LABEL, TEST_TITLE, num, money, price, signedMoney, ist, hhmm, words, eventWords, istDay, sessionDay, todayIst, stamp, stampAt, tsOf, kiteName, kiteExpiry,
    LIFECYCLE_RE, queueKind, itemTimeIso, lotOf, initialStopText, paperStop, newestEntryFirst, levelsIssueText, gateVerdict, gateValue, BT_LAYER, btMonth, btStats,
    approveBlockReason, pctText, lotsText, ageLabel, dayAddIso, servedDayState, servedClosed, servedSession, coarseDuration, staleAge, leftText, kiteSymbolText, COPY_LABEL, COPY_MS, copyPlainText, AI_CHIP, aiChip, testQueueRows, reviewLines});
  module.exports = MIA_FMT;
})();
