"use strict";
// Desk watch (user 9 Oct 2026, live client demo). PRESENTATION ONLY: it reads GET /api/orchestrator/desk/watch
// (orchestrator/desk_watch.py) and fills two mount points that desk-v2.js creates:
//   #dv-watchslot  - one fixed-height chip in the header row: "NIFTY bias: calls side since 10:05" + why? + details popover
//                    (the staged rule's contract, Market Insight cross-check, truth checks, 1-lot risk in R)
//   #dv-watchpanel - the morning watchlist: today's staged rows with trigger, distance, entry window, live price + age and
//                    a plain "Check: ..." line. Fixed height while shown (rows scroll inside), so polls never move the desk.
// Context, not a signal: the staged ideas engine is the alert source. Nothing here approves, sizes, orders or sounds (the
// APPROACHING flash + chime belongs to alerts-fx.js). Unverified data is shown greyed with "not verified: reason" and
// never as live. Server text is written with textContent only.
(function (root) {
  const F = (typeof module !== 'undefined' && module.exports) ? require('./desk-format.js') : root.MIA_FMT;
  const str = v => (v === null || v === undefined ? '' : String(v));
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => (fin(v) ? `₹${v.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : '—');
  const ageText = s => (!fin(s) ? 'age unknown' : F.ageLabel(s));
  const SIDE_TONE = {CALLS: 'up', PUTS: 'down', NONE: 'mute'};
  const STATUS_TONE = {AGREES: 'up', DISAGREES: 'down', NEUTRAL: 'mute', UNAVAILABLE: 'mute', PASS: 'up', FAIL: 'down'};

  // ── pure view model (node-tested: tests/test_desk_watch.js) ─────────────────────────────────────────────────────────
  function biasView(b) {
    if (!b || typeof b !== 'object') return {text: 'NIFTY bias: loading…', tone: 'mute', state: 'LOADING', why: '', sub: ''};
    const tone = b.state === 'OK' ? SIDE_TONE[b.side] || 'mute' : b.state === 'STALE' ? 'warn' : 'mute';
    const reason = b.reason ? ` (${b.reason})` : '';
    return {text: `${str(b.text) || 'NIFTY bias unavailable'}${b.state === 'OK' ? '' : reason}`, tone, state: str(b.state), side: b.side || null,
      why: `${str(b.why)}.${b.constants ? ` Confirmation: ${b.constants.confirm_bars} closed ${b.constants.bar_minutes}-minute bars and a move of ${b.constants.band_atr} × ATR(5m) beyond where the shown side was set (${b.constants.status}).` : ''}`,
      sub: str(b.pending_text)};
  }
  function contractView(rc) {
    if (!rc || typeof rc !== 'object') return null;
    if (!rc.available) return {line: str(rc.reason) || 'No contract', verified: false, tone: 'mute', label: str(rc.label), risk: '', checks: [], insight: null};
    const p = rc.premium || {}, t = rc.truth || {verified: false, checks: []};
    const verified = Boolean(t.verified);
    const prem = verified ? `premium ${money(p.ltp)} · age ${ageText(p.age_seconds)}` : `not verified: ${str(t.reason) || 'checks failed'}`;
    const r = rc.risk || {};
    const risk = verified && r.available ? `1 lot (${r.lot_size}) risks ${money(r.risk_per_lot)} at the rule's stop ${money(r.stop)}${fin(r.r) ? ` = ${r.r.toFixed(2)} R` : ` (R unavailable: ${str(r.r_reason)})`}`
      : verified ? `R not computed: ${str(r.reason)}` : 'no R figure (not verified)';
    return {line: `${str(rc.text)} · ${prem}`, verified, tone: verified ? '' : 'mute', label: str(rc.label), risk, lot: rc.lot_size,
      checks: (t.checks || []).map(c => ({name: str(c.name), status: str(c.status), detail: str(c.detail), tone: STATUS_TONE[c.status] || 'mute'})),
      insight: insightView(rc.insight)};
  }
  function insightView(ins) {
    if (!ins || typeof ins !== 'object') return null;
    const items = (ins.items || []).map(i => ({name: str(i.name), status: str(i.status), tone: STATUS_TONE[i.status] || 'mute',
      text: `${str(i.value)} · ${i.status === 'UNAVAILABLE' ? 'unavailable' : str(i.why)}`}));
    const head = items.length ? `Market Insight: ${['AGREES', 'DISAGREES', 'NEUTRAL', 'UNAVAILABLE'].map(k => [k, items.filter(i => i.status === k).length]).filter(([, n]) => n).map(([k, n]) => `${n} ${k.toLowerCase()}`).join(' · ')}`
      : `Market Insight: ${str(ins.reason) || 'unavailable'}`;
    return {head, items, label: str(ins.label)};
  }
  // Compact one-line "Checks" summary next to the bias (truth checks first: any failure is what the user must see).
  function checksLine(cv) {
    if (!cv || !cv.checks) return '';
    const failed = cv.checks.filter(c => c.status === 'FAIL');
    const truth = !cv.checks.length ? '' : failed.length ? `Checks: ${failed.length} failed (${failed.map(c => c.name).join(', ')})` : `Checks: ${cv.checks.length}/${cv.checks.length} pass`;
    return [truth, cv.insight ? cv.insight.head : ''].filter(Boolean).join(' · ');
  }
  // T-612.5: a staged idea whose entry level is set but not yet triggered says TRIGGER SET (desk stage S2, desk-model ideaStage)
  const STAGE = {PENDING: 'TRIGGER SET', WATCHLIST: 'WATCHLIST', APPROACHING: 'APPROACHING', PLAN: 'PLAN'};
  function rowView(r) {
    const d = r.distance || {}, p = r.price || {};
    const dist = fin(d.pct) ? (d.reached ? `beyond by ${Math.abs(d.pct).toFixed(2)}% (${money(Math.abs(d.rupees))})` : `${d.pct.toFixed(2)}% (${money(d.rupees)}) to go`) : 'distance —';
    const price = fin(p.value) ? `${money(p.value)} · ${ageText(p.age_seconds)}${p.age_seconds < 86400 ? ' old' : ''} · ${str(p.basis)}` : `price UNAVAILABLE${p.reason ? ` (${p.reason})` : ''}`;
    const w = r.window || {};
    const win = w.state === 'BEFORE' ? `window opens ${w.earliest}` : w.state === 'OPEN' ? `window open until ${w.closes}` : `window closed ${w.closes}`;
    const near = fin(d.pct) && !d.reached && d.pct <= 0.5 && w.state !== 'CLOSED';
    return {key: str(r.key), idea: str(r.idea_id), stage: STAGE[r.stage] || str(r.stage), title: `${str(r.contract) || str(r.symbol)}`, symbol: str(r.symbol),
      trigger: str(r.trigger_text), dist, price, win, instruction: str(r.instruction), tone: w.state === 'CLOSED' ? 'mute' : near || d.reached ? 'act' : '',
      check: cardCheck(r), values: valuesView(r), raw: r};
  }
  // T-525 (user 9 Oct): Current / Stop / Target 1 on every card. Index prices are points, option premiums and stocks are ₹.
  // A level the server does not have yet is '—' with its reason (never a made-up number).
  const INDEX = /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX|BANKEX)$/;
  const pts = v => (fin(v) ? `${v.toLocaleString('en-IN', {maximumFractionDigits: 2})} pts` : '—');
  // T-525 (user 9 Oct 11:20, MAZDOCK 1980 PE shown with the stock's ₹1,995.60): every price says which instrument it is
  // for. The underlying is "SYMBOL (stock|index)", the contract's premium is "<contract> premium", and the premium is NEVER
  // filled from the underlying (no quote = "premium: no live quote yet"). Stop / Target 1 say premium, index or stock.
  // T-603: a cash-equity card (no contract, no CE / PE side, a stock underlying, or the server says STOCK / EQUITY) shows
  // the STOCK PRICE and price levels, never a premium.
  const isEquityCard = r => Boolean(r) && (r.segment === 'STOCK' || str(r.instrument_kind).toUpperCase() === 'EQUITY'
    || (!r.contract && !/^(CE|PE)$/.test(str(r.side)) && r.stage !== 'PLAN' && (!r.underlying || r.underlying.kind === 'stock') && !INDEX.test(str(r.symbol))));
  const shortContract = (label, sym) => { const l = str(label); return sym && l.toUpperCase().startsWith(`${sym.toUpperCase()} `) ? l.slice(sym.length + 1) : l; };
  function valuesView(r) {
    const p = (r && r.price) || {}, lv = (r && r.levels) || {}, sym = str(r && r.symbol);
    const basis = str(p.basis);
    const kind = r && r.underlying && r.underlying.kind ? r.underlying.kind : INDEX.test(sym) || (r && r.stage === 'PLAN') ? 'index' : 'stock';
    const fu = kind === 'index' ? pts : money;
    // underlying: the server's own block, or (older answer) the distance price when its basis is the underlying / spot
    const u = r && r.underlying ? r.underlying : /underlying|spot/i.test(basis) ? {value: p.value, age_seconds: p.age_seconds, reason: p.reason} : null;
    const equity = isEquityCard(r);
    const uName = equity ? `${str(u && u.symbol) || sym || 'Stock'} stock price` : `${str(u && u.symbol) || sym || 'Underlying'} (${kind})`;
    const und = !u ? null : fin(u.value) ? `${uName} ${fu(u.value)} · ${ageText(u.age_seconds)}` : `${uName}: no live price${u.reason ? ` (${u.reason})` : ''}`;
    // premium: the server's block, or (older answer) the distance price only when its basis IS the option premium
    const contract = str(r && r.contract);
    const pr = equity ? null : r && r.premium !== undefined ? r.premium : /premium/i.test(basis) ? {label: contract, value: p.value, age_seconds: p.age_seconds, reason: p.reason} : (contract ? {label: contract, value: null, reason: 'no live quote yet'} : null);
    const pName = pr ? `${shortContract(pr.label || contract, sym) || 'contract'} premium` : '';
    const prem = !pr ? null : fin(pr.value) ? `${pName} ${money(pr.value)} · ${ageText(pr.age_seconds)}` : `${pName}: no live quote yet${pr.reason && pr.reason !== 'no live quote yet' ? ` (${pr.reason})` : ''}`;
    const lvUnit = lv.unit === 'points' ? 'index' : equity ? 'price' : 'premium';
    const fl = lv.unit === 'points' ? pts : money;
    const live = u ? fin(u.value) : fin(p.value);
    const split = (txt, name) => (txt ? [name, txt.slice(name.length)] : null);   // name part may ellipsize, the value part never
    // T-619 (narrow right column): with no live price the card shows the short state; the full text with its reason is the
    // value's title (und / prem keep it), as the levels column does with its short reasons
    const undShow = !u ? null : fin(u.value) ? und : `${uName}: no live price`;
    const premShow = !pr ? null : fin(pr.value) ? prem : `${pName}: no quote yet`;
    return {und, undTone: u && fin(u.value) ? '' : 'mute', prem, premTone: pr && fin(pr.value) ? '' : 'mute', undParts: split(undShow, uName), premParts: split(premShow, pName.replace(/ premium$/, '')),
      current: und || prem || `UNAVAILABLE${p.reason ? ` (${p.reason})` : ''}`, currentTone: live ? '' : 'mute',
      stop: fin(lv.stop) ? fl(lv.stop) : '—', t1: fin(lv.target1) ? fl(lv.target1) : '—', levelUnit: lvUnit,
      stopLabel: `SL ${lvUnit === 'index' ? 'index' : lvUnit === 'price' ? 'price' : 'prem'}`, t1Label: `T1 ${lvUnit === 'index' ? 'index' : lvUnit === 'price' ? 'price' : 'prem'}`, equity,
      note: (!fin(lv.stop) || !fin(lv.target1)) ? str(lv.reason) || (r && r.levels ? '' : 'levels not in this answer') : '',
      levels: levelsView(r, kind), trig: trigView(r, kind)};
  }
  // T-531 (user 9 Oct: "all the required details on one side and targets on the other"): the card's right column, always
  // five rows in this order: Stop, T1, T2, T3 (premium ₹ or index points, named in the column head) and the underlying
  // invalidation (index points or stock ₹, with the side it breaks on). A level the server does not have is "—" with a
  // short reason on the card and the full reason in the title; never a made-up number.
  const SHORT_REASON = [[/engine posts the entry/i, 'set at entry'], [/plan sets no|plan has no/i, 'not in plan'], [/rule sets (\d+) target/i, m => `rule has ${m[1]}`],
    [/no underlying invalidation/i, 'not set yet'], [/not in this answer/i, 'not sent']];
  function shortReason(reason) {
    const s = str(reason);
    for (const [re, out] of SHORT_REASON) { const m = re.exec(s); if (m) return typeof out === 'function' ? out(m) : out; }
    return 'not set';
  }
  function levelsView(r, kind) {
    const lv = (r && r.levels) || {}, why = lv.reasons || {};
    const index = lv.unit === 'points';
    const fl = index ? pts : money;
    const missing = k => why[k] || lv.reason || (r && r.levels ? 'not set yet' : 'levels not in this answer');
    const cell = (k, label, value, tone, unitWord) => fin(value)
      ? {k, label, value: fl(value), tone, reason: '', title: `${label} (${unitWord}): ${fl(value)}`}
      : {k, label, value: '—', tone: 'mute', reason: shortReason(missing(k)), title: `${label} (${unitWord}): not set: ${missing(k)}`};
    const equity = isEquityCard(r);
    const unitWord = index ? 'index level' : equity ? 'stock price' : 'option premium';
    const rows = [cell('stop', 'Stop', lv.stop, 'stop', unitWord), cell('target1', 'T1', lv.target1, 'target', unitWord),
      cell('target2', 'T2', lv.target2, 'target', unitWord), cell('target3', 'T3', lv.target3, 'target', unitWord)];
    const invKind = lv.invalidation_unit || kind || 'index';
    const fi = invKind === 'index' ? pts : money;
    const sym = str(r && r.symbol) || 'the underlying';
    const breakWord = r && r.side === 'PE' ? 'above' : 'below';
    if (fin(lv.invalidation)) rows.push({k: 'invalidation', label: `Void if ${breakWord === 'above' ? '▲' : '▼'}`, value: fi(lv.invalidation), tone: 'inv', reason: '',   // T-842: was 'Invalid. ▲ x', read as a status
      title: `Invalidation (${sym} ${invKind} level): the idea is wrong if ${sym} trades ${breakWord} ${fi(lv.invalidation)}`});
    else rows.push({k: 'invalidation', label: 'Void if', value: '—', tone: 'mute', reason: shortReason(missing('invalidation')), title: `Invalidation (${sym} ${invKind} level): not set: ${missing('invalidation')}`});
    return {head: index ? 'Levels · index pts' : equity ? 'Levels · price ₹' : 'Levels · premium ₹', unit: index ? 'index' : equity ? 'price' : 'premium', rows};
  }
  // T-531 D3: the trigger as one short labelled value ("above ₹120.00") instead of the run-on server sentence (the full
  // sentence stays in the card title, the modal and the case file). A premium trigger is ₹, an underlying one index pts / ₹.
  function trigView(r, kind) {
    const t = r && r.trigger;
    const m = /\b(above|below)\b/i.exec(str(r && r.trigger_text));
    const word = m ? m[1].toLowerCase() : '';
    if (!fin(t)) return {text: str(r && r.trigger_text) ? 'see the case file' : '—', basis: ''};
    const premium = r.stage === 'PENDING';
    const f = premium ? money : kind === 'index' ? pts : money;
    return {text: `${word ? `${word} ` : ''}${f(t)}`, basis: premium ? 'premium' : kind === 'index' ? 'index' : 'stock'};
  }
  // T-531 D3: the card's Check line, short enough for two lines on the narrowest card (no ellipsis). Built from the row's
  // own fields, so it never cuts a server sentence; the full server sentence stays in the title, the modal and the case.
  function cardCheck(r) {
    const d = (r && r.distance) || {}, w = (r && r.window) || {}, p = (r && r.price) || {};
    const what = r && r.stage === 'PENDING' ? 'trigger' : 'level';
    const stale = /stale/i.test(str(r && r.instruction)) ? ' Quote stale.' : '';
    const win = w.state === 'BEFORE' ? ` · window opens ${w.earliest}` : w.state === 'OPEN' ? ` · window to ${w.closes}` : '';
    if (w.state === 'CLOSED') return `No check needed: the entry window closed at ${w.closes}.`;
    if (!fin(p.value)) return `Live price UNAVAILABLE: check it in Kite${win}.`;
    if (!fin(d.pct)) return `Distance unavailable: check it in Kite${win}.${stale}`;
    if (d.reached) return `Check now: ${Math.abs(d.pct).toFixed(2)}% beyond the ${what}${win}.${stale}`;
    return `Check: ${d.pct.toFixed(2)}% (${money(d.rupees)}) to the ${what}${win}.${stale}`;
  }
  // T-525: stable card order. Tracked cards first, then the order each card first appeared (this browser session), then
  // symbol / key. Never by distance or price, so a card moves only when a card appears or leaves.
  function orderRows(rows, st, tracked) {
    const seen = st.seen || (st.seen = new Map());
    st.tick = (st.tick || 0) + 1;
    for (const r of rows) if (!seen.has(r.key)) seen.set(r.key, st.tick);
    const t = k => (tracked && tracked.has(k) ? 0 : 1);
    const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
    return rows.slice().sort((a, b) => t(a.key) - t(b.key) || seen.get(a.key) - seen.get(b.key) || cmp(a.symbol || a.title, b.symbol || b.title) || cmp(a.title, b.title) || cmp(a.key, b.key));
  }
  // T-525: the desk row a card opens (same case file as clicking that row in the lists). Idea cards: the approvable idea
  // first (so the decision bar shows), then your trade, the waiting approval, the paper idea, any other row of that idea.
  // Plan cards: the index-watch row. Cards without an idea (pick / observed): the watching row of the same symbol.
  // null = no desk row: the caller opens caseRow(card) instead (never a no-op).
  function deskKeyFor(card, rows) {
    if (!card) return null;
    const live = (Array.isArray(rows) ? rows : []).filter(r => r && r.lane !== 'done' && r.lane !== 'ended' && !r.test);   // T-612: an ended idea is not a live case
    const id = card.idea_id;
    if (id) {
      const mine = live.filter(r => r.ideaId === id || r.key === `appr:${id}`);
      const hit = mine.find(r => r.approvable) || mine.find(r => r.kind === 'position') || mine.find(r => r.kind === 'waiting') || mine.find(r => r.key === `appr:${id}`) || mine[0];
      return hit ? hit.key : null;
    }
    if (card.stage === 'PLAN') { const w = live.find(r => r.kind === 'watch'); return w ? w.key : null; }
    if (card.symbol) { const s = live.find(r => ['pick', 'observed', 'approaching'].includes(r.kind) && r.symbol === card.symbol); return s ? s.key : null; }
    return null;
  }
  // T-525: a desk row model built from the card itself (desk-model.js watchLines / whyLine read src.watch_card + src.view).
  function caseRow(card) {
    const v = rowView(card);
    return {key: `dw:${v.key}`, lane: 'watching', kind: 'watch', kindLabel: v.stage === 'PLAN' ? 'Index plan · watchlist card' : 'Watchlist card · information only',
      src: {watch_card: card, view: {stage: v.stage, trigger: v.trigger, dist: v.dist, win: v.win, instruction: v.instruction, values: v.values}},
      alerts: [], tier: 'info', chip: {text: v.stage || 'WATCH', tone: 'info'}, metric: '', metricTone: '', test: false, approvable: false,
      approval: {mode: 'none', reason: 'A watchlist card is information only.'}, dim: false, positionId: null, symbol: v.symbol || null, exchange: null,
      ideaId: null, token: null, segment: 'FNO', group: 'watchcard', flags: [], name: v.title || v.symbol || 'Watchlist card', sub: v.trigger, fromWatch: true};
  }
  function watchView(wl) {
    if (!wl || typeof wl !== 'object' || !wl.available || !wl.shown) return {shown: false, rows: [], title: '', empty: '', note: ''};
    const w = wl.window || {};
    return {shown: true, title: str(wl.title) || 'Morning watchlist', rows: (wl.rows || []).map(rowView), empty: str(wl.empty),
      note: `Entry window ${w.earliest}–${w.latest_watch} (ideas expire ${w.idea_expiry}) from ideas.yaml staged. Check the price yourself before acting; the staged engine posts the alert.`};
  }
  // T-540 (T-538 D-A, user 9 Oct): why there is no index idea today, from the staged rule's own previous-day levels
  // (GET /desk/watch index_why_none). Only an inside day / no close beyond renders; a breakout, an idea or unknown says nothing.
  function indexNoneView(x) {
    if (!x || typeof x !== 'object' || !['INSIDE', 'NO_CLOSE_BEYOND'].includes(x.state) || !str(x.text)) return null;
    const t = Date.parse(str(x.as_of)), asOf = Number.isFinite(t) ? ` (to ${new Date(t).toLocaleTimeString('en-GB', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false})} IST)` : '';
    return {text: str(x.text), title: `${str(x.rule)}. Read from today's closed index 1-minute bars (staged.index_targets)${asOf}; previous day ${str(x.prev_session) || 'unknown'}. Information only.`};
  }
  // T-1220 (Liquide study 22 Oct): "Options to watch": every staged contract the engine tracks today, waiting / triggered /
  // ended, with the level, the event that set it, its source and age (GET /desk/watch tracking, desk_watch.tracking_list).
  // The server computes every value; this only words and tones it. Information only: no click here approves or orders.
  const OTW_TONE = {waiting: '', triggered: 'up', ended: 'mute'};
  function trackingView(t) {
    if (!t || typeof t !== 'object' || !Array.isArray(t.rows)) return null;
    if (t.available === false) return {rows: [], head: `Options to watch: unavailable (${str(t.reason) || 'no answer'})`, empty: '', source: ''};
    const c = t.counts || {};
    const rows = t.rows.map(r => ({key: str(r.key), state: str(r.state), group: str(r.group), tone: r.state === 'APPROACHING' ? 'act' : OTW_TONE[r.group] || '',
      name: str(r.contract) || str(r.symbol), waits: str(r.waits_for), since: r.since ? `${r.since} · ${ageText(r.age_seconds)} ago` : 'time unknown',
      source: str(r.source), watchOnly: Boolean(r.watch_only)}));
    return {rows, head: `Options to watch · ${c.waiting || 0} waiting · ${c.triggered || 0} triggered · ${c.ended || 0} ended`,
      empty: str(t.empty), source: str(t.source)};
  }
  function view(payload) {
    const p = payload && typeof payload === 'object' ? payload : {};
    const cv = contractView(p.rule_contract);
    let watch = watchView(p.watchlist);
    const tracking = trackingView(p.tracking);
    // T-1220: after the watchlist window (or before 08:00) the panel still lists today's tracked contracts
    if (!watch.shown && tracking && tracking.rows.length) watch = {shown: true, rows: [], title: 'Options to watch', empty: '', note: 'Watchlist cards are shown during the entry window; today’s tracked contracts stay listed.', trackingOnly: true};
    watch.tracking = tracking;
    watch.indexNone = indexNoneView(p.index_why_none);
    return {bias: biasView(p.bias), contract: cv, checks: checksLine(cv), watch};
  }
  // T-531 D7: the chip shows the checks without the failed names (they stay in the title and the details popover)
  const chipChecksText = s => str(s).replace(/ failed \([^)]*\)/, ' failed');
  const api = {isEquityCard, view, trackingView, indexNoneView, biasView, contractView, insightView, checksLine, rowView, watchView, valuesView, levelsView, trigView, cardCheck, chipChecksText, orderRows, deskKeyFor, caseRow};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  if (typeof document === 'undefined') return;

  // ── browser layer ──────────────────────────────────────────────────────────────────────────────────────────────────
  const URL_WATCH = '/api/orchestrator/desk/watch', POLL_MS = 15000;
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/desk-watch.css'; document.head.appendChild(css);
  // T-883: the desk stays hidden until this sheet has loaded too (cards laid out unstyled moved the desk when it landed)
  if (root.MIA_DESK_V2 && root.MIA_DESK_V2.holdForCss) root.MIA_DESK_V2.holdForCss(css);
  // T-531 D4 (audit 9 Oct: at 1366x768 the 12 approaching ideas were hidden behind a collapsed line): the panel starts
  // expanded on every desk screen, the web frame included; only the phone starts collapsed. The user's own choice is
  // remembered on this device (UI preference only).
  const PREF = 'mia-dw-collapsed';
  const savedCollapsed = (() => { try { const v = root.localStorage.getItem(PREF); return v === null ? null : v === '1'; } catch { return null; } })();
  const phoneScreen = () => document.body.classList.contains('desk-v2-phone');
  let slot = null, panel = null, payload = null, error = null, sig = '', openPop = false, collapsed = savedCollapsed === null ? phoneScreen() : savedCollapsed;
  // T-525: "Track" = a UI watch preference on this browser only (pinned first + highlighted). Nothing is ordered or approved.
  const TRACK = 'mia-dw-tracked';
  const tracked = new Set((() => { try { const v = JSON.parse(root.localStorage.getItem(TRACK) || '[]'); return Array.isArray(v) ? v.map(String) : []; } catch { return []; } })());
  const saveTracked = () => { try { root.localStorage.setItem(TRACK, JSON.stringify([...tracked])); } catch { /* preference only */ } };
  const orderState = {seen: new Map(), tick: 0};
  let selCard = null, selDeskKey = null;   // the card last opened and the desk key it opened
  const desk = () => root.MIA_DESK_V2 || null;
  // Card click = select its desk row (or a case built from the card when there is none). Never a no-op.
  // T-546 (BLOCKER, user 9 Oct): the case file in the centre column replaces the card modal on a card click / Enter / Space;
  // the T-525 modal (both charts) opens only from the card's own "Charts" button (withCharts).
  function openCard(r, withCharts) {
    const D = desk();
    if (!D || !D.select) return;
    const model = D.model && D.model();
    const key = deskKeyFor(r.raw, model ? model.rows : []);
    if (key) { selDeskKey = key; D.api && D.api.select ? D.api.select(key, {scroll: true}) : D.select(key, {scroll: true}); }
    else { const row = caseRow(r.raw); selDeskKey = row.key; if (D.putRow) D.putRow(row); D.api && D.api.select ? D.api.select(row.key, {scroll: false}) : D.select(row.key, {scroll: false}); }
    selCard = r.key; sig = ''; paint();
    // T-525 (user 9 Oct 11:00): the card modal (both charts + values + decision bar when approvable), on the Charts button only
    if (withCharts && D.openCardModal) D.openCardModal({card: r.raw, view: r, deskKey: selDeskKey});
  }
  const chip = el('button', 'dw-chip'); chip.type = 'button'; chip.setAttribute('aria-expanded', 'false'); chip.setAttribute('aria-haspopup', 'dialog');
  const chipText = el('span', 'dw-chiptext', 'NIFTY bias: loading…'), chipChecks = el('span', 'dw-chipchecks');
  chip.append(chipText, chipChecks);
  const whyBtn = el('button', 'dw-why', 'why?'); whyBtn.type = 'button'; whyBtn.title = 'What this is and is not';
  const pop = el('div', 'dw-pop'); pop.hidden = true; pop.setAttribute('role', 'dialog'); pop.setAttribute('aria-label', 'NIFTY bias details');
  chip.addEventListener('click', () => { openPop = !openPop; sig = ''; paint(); });
  whyBtn.addEventListener('click', () => { openPop = true; sig = ''; paint(); const w = pop.querySelector('.dw-whytext'); if (w) w.scrollIntoView({block: 'nearest'}); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && openPop) { openPop = false; paint(); } });
  document.addEventListener('click', () => setTimeout(() => paint(), 0));   // the selected-card mark follows a row click in the lists (paint is sig-gated)

  function mount() {
    slot = document.getElementById('dv-watchslot'); panel = document.getElementById('dv-watchpanel');
    if (!slot || slot.dataset.dw) return Boolean(slot);
    slot.dataset.dw = '1';
    slot.append(chip, whyBtn, pop);
    return true;
  }
  function kv(list, rows) {
    for (const [k, v, tone] of rows) { const dd = el('dd', null, v); if (tone) dd.dataset.tone = tone; list.append(el('dt', null, k), dd); }
  }
  function paintPop(v) {
    pop.replaceChildren();
    const b = v.bias;
    pop.append(el('h4', null, b.text));
    if (b.sub) pop.append(el('p', 'dw-sub', b.sub));
    const c = v.contract;
    if (c) {
      const box = el('div', `dw-contract${c.verified ? '' : ' is-unverified'}`);
      box.append(el('p', 'dw-cline', c.line), el('p', 'dw-risk', c.risk), el('p', 'dw-label', c.label));
      if (c.checks.length) { const dl = el('dl', 'dw-kv'); kv(dl, c.checks.map(x => [`${x.name} ${x.status}`, x.detail, x.tone])); box.append(el('h5', null, 'Truth checks (fail closed)'), dl); }
      if (c.insight) {
        box.append(el('h5', null, c.insight.head));
        const dl = el('dl', 'dw-kv'); kv(dl, c.insight.items.map(x => [`${x.name} ${x.status}`, x.text, x.tone])); box.append(dl, el('p', 'dw-label', c.insight.label));
      }
      pop.append(box);
    }
    pop.append(el('p', 'dw-whytext', b.why), el('p', 'dw-label', 'Read-only: GET /api/orchestrator/desk/watch. Nothing here places an order, raises an alert or changes an idea.'));
  }
  function paintPanel(w) {
    if (!panel) return;
    const want = w.shown;
    if (panel.hidden === want) panel.hidden = !want;   // toggles only at the window edges (08:00 / idea_expiry) or on the first answer
    if (!want) return;
    panel.replaceChildren();
    const head = el('div', 'dw-head');
    const toggle = el('button', 'dw-collapse', collapsed ? '▸' : '▾'); toggle.type = 'button'; toggle.setAttribute('aria-expanded', String(!collapsed));
    toggle.title = collapsed ? 'Show the watchlist' : 'Hide the watchlist rows';
    toggle.addEventListener('click', () => { collapsed = !collapsed; try { root.localStorage.setItem(PREF, collapsed ? '1' : '0'); } catch { /* preference only */ } sig = ''; paint(); });
    head.append(toggle, el('strong', null, w.title), el('span', 'dw-count num', `${w.rows.length}${w.otherTabs ? ` · +${w.otherTabs} other tabs` : ''}`), el('span', 'dw-note', w.note));
    panel.append(head);
    if (w.indexNone) { const n = el('p', 'dw-indexnone', w.indexNone.text); n.title = w.indexNone.title; panel.append(n); }
    panel.classList.toggle('is-collapsed', collapsed);
    if (collapsed) { holdHeight(); return; }
    const list = el('div', 'dw-rows'); list.setAttribute('role', 'list');
    const D = desk(), deskSel = D && D.state ? D.state.selected : null;
    if (!w.rows.length && !w.trackingOnly) list.append(el('p', 'dw-empty', w.tabEmpty || w.empty || 'No staged watchlist rows yet today.'));
    for (const r of w.rows) {
      const row = el('div', 'dw-row'); row.setAttribute('role', 'listitem'); row.dataset.key = r.key; if (r.idea) row.dataset.idea = r.idea; if (r.tone) row.dataset.tone = r.tone;
      const isT = tracked.has(r.key);
      if (isT) row.dataset.tracked = '1';
      if (selCard === r.key && deskSel && deskSel === selDeskKey) row.dataset.selected = '1';
      // T-525 / T-546: the card opens its case file in the centre (click, Enter or Space); Track and Charts inside do not
      const hit = el('div', 'dw-hit'); hit.tabIndex = 0; hit.setAttribute('role', 'button'); hit.setAttribute('aria-label', `Open the case file: ${r.stage} ${r.title}`);
      hit.addEventListener('click', () => openCard(r));
      hit.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); openCard(r); } });
      const tr = el('button', 'dw-track'); tr.type = 'button'; tr.setAttribute('aria-pressed', String(isT));
      tr.append(el('span', 'dw-trackg', isT ? '★' : '☆'), el('span', 'dw-tracklbl', isT ? ' Tracked' : ' Track'));   // T-546: the label hides in the narrow right column
      tr.setAttribute('aria-label', isT ? `Tracked: ${r.title}` : `Track: ${r.title}`);
      tr.title = isT ? 'Stop tracking (this browser only)' : 'Track: pin to the top and highlight (this browser only; nothing is ordered or approved)';
      tr.addEventListener('click', ev => { ev.stopPropagation(); if (tracked.has(r.key)) tracked.delete(r.key); else tracked.add(r.key); saveTracked(); sig = ''; paint(); });
      // T-531 (user 9 Oct): two columns with aligned 18 px rows. LEFT = contract + Track, the labelled underlying, the
      // labelled premium, the trigger, the Check line (two lines, wraps, never "…"). RIGHT = the levels column: its unit in
      // the head, then Stop, T1, T2, T3, Void if (always five rows, "—" + a short reason when not set).
      const v = r.values;
      const top = el('div', 'dw-rtop');
      const name = el('b', null, r.title); name.title = r.title;
      const charts = el('button', 'dw-charts'); charts.type = 'button';
      charts.append(el('span', 'dw-chartsg', '▦'), el('span', 'dw-chartslbl', ' Charts'));   // T-619: the narrow right column shows the glyph only (label in title / aria-label)
      charts.title = 'Open both charts (underlying + contract) over the desk; reference only, Esc closes';
      charts.setAttribute('aria-label', `Charts: ${r.title}`);
      charts.addEventListener('click', ev => { ev.stopPropagation(); openCard(r, true); });
      charts.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') ev.stopPropagation(); });   // the card's own Enter / Space must not also fire
      top.append(el('span', 'dw-stage', r.stage), name, charts, tr);
      const prices = el('div', 'dw-vals dw-prices num');
      for (const [k, val, tone] of [['Underlying', v.und, v.undTone], ['Premium', v.prem, v.premTone]]) {
        if (!val) {   // keep the row (alignment): the index plan names no contract; a cash stock card has no premium (T-603)
          if (k === 'Premium') { const c = el('span', 'dw-val dw-none', v.equity ? 'Cash stock: no option premium' : 'Premium: no contract on this card'); c.dataset.tone = 'mute'; prices.append(c); }
          continue;
        }
        const parts = k === 'Underlying' ? v.undParts : v.premParts;
        const c = el('span', 'dw-val'); c.dataset.v = k; if (tone) c.dataset.tone = tone; c.title = val;
        if (parts) c.append(el('span', 'dw-pname', parts[0]), el('span', 'dw-pval', parts[1])); else c.textContent = val;
        prices.append(c);
      }
      const trig = el('div', 'dw-trigrow'); trig.dataset.v = 'Trigger'; trig.title = r.trigger;
      const tl = el('i', null, 'Trigger'); if (v.trig.basis) tl.append(el('span', 'dw-trigbasis', ` (${v.trig.basis})`));   // T-619: the basis hides in the narrow right column (the value names its unit)
      trig.append(tl, el('span', 'dw-trigv num', v.trig.text));
      const check = el('div', 'dw-check', r.check); check.title = r.instruction;
      const left = el('div', 'dw-left');
      left.append(top, prices, trig, check);
      const lv = v.levels;
      const right = el('div', 'dw-levels num'); right.setAttribute('role', 'group'); right.setAttribute('aria-label', lv.head);
      right.append(el('div', 'dw-lvhead', lv.head));
      for (const c of lv.rows) {
        const n = el('div', 'dw-lv'); n.dataset.v = {stop: 'Stop', target1: 'Target 1', target2: 'Target 2', target3: 'Target 3', invalidation: 'Invalidation'}[c.k]; n.dataset.tone = c.tone; n.title = c.title;
        n.append(el('i', null, c.label), el('span', 'dw-lvv', c.value));
        if (c.reason) n.append(el('small', 'dw-lvwhy', c.reason));
        right.append(n);
      }
      const body = el('div', 'dw-card'); body.append(left, right);
      hit.append(body);
      row.append(hit);
      row.title = [r.stage, r.title, r.trigger, [v.und, v.prem].filter(Boolean).join(' · '), lv.rows.map(c => c.title).join(' · '), [r.dist, r.win].filter(Boolean).join(" · "), r.instruction, "Click to open the case file in the centre; Charts opens both charts"].filter(Boolean).join(' | ');   // T-520: full text on hover
      list.append(row);
    }
    if (!w.trackingOnly) panel.append(list);
    paintTracking(w.tracking);
    holdHeight();
  }
  function paintTracking(t) {   // T-1220: compact list under the cards; server text via textContent only
    panel.classList.toggle('has-otw', Boolean(t));
    if (!t) return;
    const box = el('section', 'dw-otw'); box.dataset.testid = 'watch-tracking'; box.setAttribute('aria-label', 'Options to watch');
    const head = el('h5', 'dw-otwhead', t.head); head.title = `${t.source}. Information only: nothing here approves or places an order.`;
    box.append(head);
    const ul = el('ul', 'dw-otwlist');
    if (!t.rows.length && t.empty) ul.append(el('li', 'dw-otwempty', t.empty));
    for (const r of t.rows) {
      const li = el('li', 'dw-otwrow'); li.dataset.key = r.key; li.dataset.state = r.state; li.dataset.group = r.group; if (r.tone) li.dataset.tone = r.tone;
      li.title = [r.state, r.name, r.waits, `since ${r.since}`, r.source, r.watchOnly ? 'watch only: the live quote was thin' : ''].filter(Boolean).join(' | ');
      li.append(el('span', 'dw-otwstate', r.state), el('b', 'dw-otwname', r.name), el('span', 'dw-otwwait', r.waits), el('span', 'dw-otwage', r.since));
      ul.append(li);
    }
    box.append(ul);
    panel.append(box);
  }
  // T-520: on the wide desk (#desk-v2.dv-3col) the card grid shows every row; its height only grows while shown (high-water
  // mark), so a poll that drops a row never pulls the case file up and down (CLS 0). Reset on collapse and on resize.
  let highWater = 0;
  function holdHeight() {
    // T-612: the panel lives in .dv-right since T-546, so the three-column test is on an ancestor (the parentNode test was
    // always false there: the high-water mark never held and the panel shrank and grew with the rotating card count)
    const wide = Boolean(panel && panel.closest && panel.closest('#desk-v2.dv-3col'));
    if (!wide || collapsed || panel.hidden) { highWater = 0; if (panel && panel.style.minHeight) panel.style.minHeight = ''; return; }
    panel.style.minHeight = '';
    highWater = Math.max(highWater, Math.ceil(panel.getBoundingClientRect().height));
    panel.style.minHeight = `${highWater}px`;
  }
  if (root.addEventListener) root.addEventListener('resize', () => { clearTimeout(holdHeight.t); holdHeight.t = setTimeout(() => { highWater = 0; sig = ''; paint(); }, 250); });
  function paint() {
    if (!mount()) return;
    const v = error && !payload ? {bias: {text: `NIFTY bias unavailable (${error})`, tone: 'mute', state: 'ERROR', why: 'GET /api/orchestrator/desk/watch failed; nothing is inferred.', sub: ''}, contract: null, checks: '', watch: {shown: false, rows: []}}
      : view(payload);
    if (v.watch && v.watch.rows) v.watch.rows = orderRows(v.watch.rows, orderState, tracked);
    const D = desk();
    // T-603: the shown desk tab's cards only (desk-model.js tabOfCard); the other tabs' cards stay counted in the head
    const tab = D && D.state ? D.state.tab : null, M = root.MIA_DESK_MODEL;
    if (tab && tab !== 'all' && M && M.tabOfCard && v.watch && v.watch.rows) {
      const all = v.watch.rows;
      v.watch.rows = all.filter(r => M.tabOfCard(r.raw) === tab);
      const other = all.length - v.watch.rows.length;
      v.watch.tab = tab;
      v.watch.tabEmpty = `No ${(M.tabDef(tab) || {label: tab}).label} watchlist cards today${other ? ` (${other} on other tabs)` : ''}.`;
      v.watch.otherTabs = other;
    }
    if (D && D.putRow && v.watch && v.watch.rows) for (const r of v.watch.rows) D.putRow(caseRow(r.raw));   // card-built case files stay current
    const s = JSON.stringify([v, openPop, collapsed, [...tracked], selCard, D && D.state ? D.state.selected === selDeskKey : false]);
    if (D && D.updateCardModal && v.watch && v.watch.rows) for (const r of v.watch.rows) D.updateCardModal({card: r.raw, view: r});
    if (s === sig) return;
    sig = s;
    chipText.textContent = v.bias.text;
    chipChecks.textContent = v.checks ? `· ${chipChecksText(v.checks)}` : '';
    chip.dataset.tone = v.bias.tone;
    chip.title = `${v.bias.text}${v.contract ? ` · ${v.contract.line}` : ''}${v.checks ? ` · ${v.checks}` : ''} · click for the rule's contract and checks (context, not a signal)`;
    chip.setAttribute('aria-expanded', String(openPop));
    pop.hidden = !openPop;
    if (openPop) paintPop(v);
    paintPanel(v.watch);
  }
  const onData = d => { payload = d && typeof d === 'object' ? d : null; error = null; paint(); try { root.dispatchEvent(new CustomEvent('mia-desk-watch')); } catch { /* the strip recounts on the next render */ } };
  const onErr = e => { error = (e && e.message) || 'unavailable'; if (payload) payload = {...payload, bias: {...(payload.bias || {}), state: 'STALE', text: 'NIFTY bias: last answer (refresh failed)', reason: error}}; paint(); };
  function start() {
    if (!mount()) return false;
    const POLL = root.MIA_DESK_POLL;
    if (POLL && POLL.subscribe) POLL.subscribe(URL_WATCH, POLL_MS, onData, onErr);
    else {
      const get = async () => { try { const r = await fetch(URL_WATCH, {cache: 'no-store', headers: {Accept: 'application/json'}}); if (!r.ok) throw new Error(`HTTP ${r.status}`); onData(await r.json()); } catch (e) { onErr(e); } };
      get(); setInterval(get, POLL_MS);
    }
    paint();
    return true;
  }
  if (root.addEventListener) root.addEventListener('mia-desk-tab', () => { highWater = 0; sig = ''; paint(); });   // T-603
  root.MIA_DESK_WATCH = {view, payload: () => payload, refresh: () => root.MIA_DESK_POLL && root.MIA_DESK_POLL.refreshNow(URL_WATCH)};
  if (!start()) { let tries = 0; const t = setInterval(() => { if (start() || ++tries > 40) clearInterval(t); }, 250); }
})(typeof window !== 'undefined' ? window : globalThis);
