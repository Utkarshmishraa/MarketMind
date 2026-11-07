"use strict";
// T-1655: the Desk list's row model, moved verbatim out of desk-model.js (T-389.2: PURE, no DOM, fetch, storage or clock
// of its own) so the Charts symbol list (core/web/components/chart/desk-list.js) loads only what builds the list:
// buildDesk (the lanes and their rows), decidedEntriesToday and FOLDED_BY_DEFAULT, with everything they use.
// desk-model.js reads these bindings from here (never a copy) and re-exports them, so its API is unchanged; the framed
// Desk loads this file before desk-model.js. Decision support only: nothing here approves, sizes or orders anything.
(function () {
  const F = require('./desk-format-core.js');   // T-2288: only the helpers the row model uses (not the whole desk-format.js)
  const {trackerPriceWord} = require('../position-price-word.js');
  const {stopInForce} = require('../stop-in-force.js');   // T-2050: the one stop of an open leg (Tracker in_force)   // T-2100: a carried option's expiry, holding cost and gap note
  const {rText} = require('../r-format.js');   // T-2155: the one R text (a trade's own R)
  const {plainText: plainWords} = require('../ui-core/plain-words.js');   // T-2229: a server reason in words (no build hashes)
  const {percentOf, sentenceMoney, signedNumber} = require('../ui-core/money.js');   // T-2507: the shared money and percent formats
  const {provenanceLabel} = require('../ui-core/provenance.js');   // T-2642 Part 8: TEST rows are a historical replay
  const {dayLabel, expiryInfo, expiryWords} = require('../market-calendar.js');   // T-2507: the one day label ("Fri 9 Oct")
  const {levelsOfItem, riskText, ideaCostText} = require('../position-levels.js');   // T-2383: a card's levels, one place (shared with the Alert box)
  const {needsYou} = require('../alert-view.js');   // T-2592: the one alert view-model (needs you)
  const {num, price, words, istClock, tsOf, kiteName, kiteExpiry, lotOf, queueKind, itemTimeIso,
    gateVerdict, gateValue, approveBlockReason, istDay} = F;
  // T-802: the desk model's dates follow its own clock (opts.now), so a fixed clock in a test or replay never shows a
  // date on a same-day time. Set on every buildDesk / caseSteps call; null = the wall clock.
  let deskNow = null;
  const stamp = iso => F.stampAt(iso, deskNow);

  // ── settings: each provisional answer is ONE constant (the user can change them later) ────────────────────────────
  const SETTINGS = Object.freeze({
    VIRTUALISE_ABOVE: 60,              // a lane above this many rows renders a window only (spec section 12)
    DONE_COLLAPSED_AFTER: 3,           // (unused since T-612: Ended today is a fold)
    LAST_WINDOW_MINUTES: 30,           // "last 30 min" phase, counted back from the session close the schedule API gives
    CHART_OVERLAY: Object.freeze({width: 1100, height: 560}),   // user 7 Oct: charts are an overlay only, opened on demand
    CRITICAL_FROM_SERVER_ONLY: true,   // Q3: the CRITICAL set stays exactly as alerts.yaml stamps it (no new trading rule)
    DECIDE_SOUND: false,               // Q4: new ideas to approve are silent (highlight only)
  });
  // T-612 (user 9 Oct ~20:05, Q1-Q4, Q7, Q8; expert review docs/reviews/2026-10/postsession-2026-10-09/T-612-desk-ia.md): the
  // desk shows ideas and alerts at every stage, no P&L bookkeeping. Active = your OPEN positions (idea-linked ones are that
  // idea's Active stage; personal ones are tracked live with their alerts); a closed trade leaves the desk (Personal
  // trades). Ended today = the ideas that fired today and ended (lapsed, rejected, skipped, expired, stopped, target,
  // paper results), in the time order they first fired (D-05 / T-592). Stacked / phone order mirrors the old one.
  const NOTHING_READY = 'Nothing verified now.';
  const LANES = Object.freeze([
    // T-2507 B2 (lead, 31 Oct 2026): your open trades, for the Charts rail only (components/chart/desk-list.js, T-2196:
    // first in its list). The Desk shows no trades lane (desk-model.js buildDesk); open trades live on Trades.
    {id: 'active', title: 'My trades', empty: 'No open trades.'},
    // T-2111 (owner 28 Oct, docs/reviews/2026-10-28-ui-rethink.md A1-A3: "users take a trade the moment it lands on the
    // Desk; they cannot tell take from watch"): ONE action lane. Ready to take lists only the rows the server judged TAKE
    // (orchestrator/ideas/desk_action.py: every check passes), each with its Why take line and the risk for 1 lot. Every
    // other idea, notice, plan level or held card is Watch only ("Watch only - do not trade" and its one blocking reason,
    // no buy wording, no Approve). Take with care and Waiting for entry price are gone (their rows are Watch only).
    // Owner 5 Nov 2026 ("simplify: once an idea is verified it shows on the Desk"): the main list is the verified ideas
    // only (the server's TAKE: the idea type proven on paper per T-2688 AND every live check passes); everything else is
    // one folded line "Being tested on paper", read-only, each idea with its one-line reason (the paper ledger follows
    // every idea; nothing to approve).
    {id: 'decide', title: 'Ready - verified', empty: `${NOTHING_READY} An idea shows here only when its type is proven (paper record and backtest) and every live check passes.`},
    {id: 'watch', title: 'Being tested on paper', empty: 'No idea is being tested on paper now.'},
    {id: 'done', title: 'Done today', empty: 'No idea has ended today.', footer: true},
  ]);
  // T-1348: each row's phase (row.lane: active, waiting, approve, entrywait, ended, hardexit, held). My trades holds your
  // open trades; an ended idea is Done today; every other row, an idea you approved that waits for your entry included
  // (T-2507 B2), is Ready - verified only on the server's TAKE verdict (sectionOf), else Being tested on paper.
  const SECTION_OF = Object.freeze({active: 'active', ended: 'done'});
  // T-2111: the server's verdict on a queue row (desk_action.py): {action: 'TAKE' | 'WATCH', reason, why, risk, readySince,
  // paper}. A row without one (an older server) is Watch only: fails closed, never Ready to take.
  const NO_VERDICT = 'no take-or-watch verdict from the server on this card';
  // T-2261 (owner 29 Oct 2026: the backtest gate is advisory for every family): the server's backtest_advisory line
  // {text, tone}: "Backtest (managed exit): loses ₹186 / lot after costs (…) — advisory, not a block" in amber (tone warn), a positive
  // expectancy in green (tone good). Shown, never a reason to keep a card out of Ready to take (the server decides that).
  function backtestAdvisory(s) {
    const a = s && s.backtest_advisory;
    if (!a || typeof a !== 'object' || typeof a.text !== 'string' || !a.text) return null;
    return {text: plainWords(a.text), tone: a.tone === 'good' ? 'ok' : 'act'};
  }
  function deskVerdict(item) {
    const s = item && typeof item === 'object' ? item : {};
    const take = s.desk_action === 'TAKE';
    return {action: take ? 'TAKE' : 'WATCH', reason: take ? '' : plainWords(String(s.watch_reason || NO_VERDICT)),
      why: take ? String(s.why_take || '') : '', risk: take ? riskText(s) : '',
      readySince: take && s.ready_since ? String(s.ready_since) : null, paper: !take && typeof s.paper === 'string' ? s.paper : '',
      backtest: backtestAdvisory(s)};
  }
  const WATCH_ONLY = 'Being tested on paper';
  // T-2152: the one take-or-watch wording of a card, for the Desk card and the Charts rail alike: a Ready to take card says
  // why ("Why take: ..."), a Watch only card says so with its one blocking reason; a test card on TAKE says neither
  function verdictText(row) {
    const d = row && row.desk;
    if (!d) return {why: '', watch: ''};
    return {why: d.action === 'TAKE' && !row.test && d.why ? `Why verified: ${d.why}` : '', watch: d.action !== 'TAKE' ? `${WATCH_ONLY} · ${d.reason}` : ''};
  }
  // T-2111 ("no buy wording" on a Watch only card): its side names the direction, never the order word: "CE · bullish"
  // for a bought CE, "short CE · option selling", "long · stock" / "short · stock idea" for cash
  const watchSide = label => String(label || '').replace(/^BUY\s+(?=CE|PE|option)/, '').replace(/^SELL\s+(?=CE|PE|option)/, 'short ')
    .replace(/^BUY(?= ·)/, 'long').replace(/^SELL(?= ·)/, 'short');
  function sectionOf(row) {
    if (!row) return null;
    // T-2018: a paper-only idea is Watch only whatever its phase; your own trade and an ended idea keep their lane
    if (row.paperOnly && row.lane !== 'active' && row.lane !== 'ended') return 'watch';
    if (SECTION_OF[row.lane]) return SECTION_OF[row.lane];
    if (row.lane === 'review') return null;
    return row.desk && row.desk.action === 'TAKE' && !row.test ? 'decide' : 'watch';
  }
  // T-2009 (owner 26 Oct: "option buying and selling option should come under option and we have another section for
  // stock equity"): the Desk list is two top-level sections, Options first, then Stocks (equity), each holding the same
  // lanes in the same order with its own counts (T-1348 removed the filters, so no tabs or chips come back). A row's section
  // is its segment (FNO = option, CE or PE, buy or sell side; STOCK / EQUITY = stock; every row builder sets it), and the
  // row says "Option" or "Stock".
  // T-2951 (5 Nov: 19 index option ideas among 824 stock-option ideas): index options are their own first section (the
  // server's asset_lane INDEX_OPTION on each queue row: ideas only, an index plan row stays where it was), so they are
  // never buried under stock options.
  const ASSET_SECTIONS = Object.freeze([
    Object.freeze({id: 'index', title: 'Index options', label: 'Index option', empty: 'No index option rows here.'}),
    Object.freeze({id: 'option', title: 'Stock options', label: 'Option', empty: 'No stock option rows here.'}),
    Object.freeze({id: 'stock', title: 'Stocks (equity)', label: 'Stock', empty: 'No stock rows here.'}),
  ]);
  const assetOf = row => {
    if (/^(STOCK|EQUITY)$/.test(String(row && row.segment || '').toUpperCase())) return 'stock';
    const s = row && row.src && typeof row.src === 'object' ? row.src : null;
    if (s && s.asset_lane) return s.asset_lane === 'INDEX_OPTION' ? 'index' : 'option';
    // an idea row of the ideas list (no queue card, e.g. a paper trial's idea): its own option underlying
    const indexIdea = s && String(s.kind || '').toUpperCase() === 'OPTION' && s.idea_id && indexRoot((s.contract && s.contract.underlying) || s.symbol);
    return indexIdea ? 'index' : 'option';
  };
  // rows -> Options then Stocks, each in the given order: a lane's rows[0] is its first row on screen (g then 1-4)
  const byAssetOrder = rows => ASSET_SECTIONS.flatMap(s => (rows || []).filter(r => assetOf(r) === s.id));
  // lanes (in display order) -> [{id, title, label, total, lanes}]: every section has every lane, each with only that
  // section's rows and count (lane.assetTotals, capped rows included); a lane empty in one section says so in one line,
  // the lane's own empty line when the whole lane is empty
  function assetSections(lanes) {
    return ASSET_SECTIONS.map(s => {
      const own = (lanes || []).map(l => {
        const rows = (l.rows || []).filter(r => assetOf(r) === s.id);
        return {...l, rows, total: l.assetTotals ? l.assetTotals[s.id] || 0 : rows.length, empty: (l.rows || []).length ? s.empty : l.empty};
      });
      return {...s, lanes: own, total: own.reduce((n, l) => n + l.total, 0)};
    });
  }
  // T-1348 / T-2114 (owner 28-29 Oct): every lane folds (DeskList, remembered per viewer); until the viewer chooses,
  // Finished is folded, and on a phone Watch only too (My trades and Ready to take stay open everywhere).
  const FOLDED_BY_DEFAULT = Object.freeze(['watch', 'done']);   // owner 5 Nov: the paper line starts folded
  const FOLDED_ON_PHONE = Object.freeze(['watch', 'done']);
  const TIER_RANK = {critical: 4, action: 3, decide: 2, info: 1};

  const tierOfAlert = a => {
    const sev = String(a.severity || '').toLowerCase();   // T-1270: a service kind's tier is the severity it fired with
    if (serviceKindOf(a) && (sev === 'critical' || sev === 'action' || sev === 'info')) return sev;
    const t = String(a.tier || '').toLowerCase();
    if (t === 'critical' || t === 'action' || t === 'info') return t;
    // fallback for an older server: fail towards visibility, held positions only (as ideas-view.js tierOf)
    const type = String(a.event_type || '').toUpperCase();
    const held = Boolean(a.position_id) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE';
    if (!held) return 'info';
    if (/(STOP_HIT|LOSS_EXIT|LIMIT_LOSS|EXIT|STOPPED)/.test(type) && !/EXPIRED/.test(type)) return 'critical';
    return /(TARGET|TRAIL|BOOK|DAILY|LIMIT|STOP_NEAR|STOP_ADVISED|EARLY_EXIT)/.test(type) ? 'action' : 'info';
  };
  // Same grouping as the alerts feed: same row + type within the window; CRITICAL is never grouped. Flood mode
  // (alerts.yaml flood_threshold, carried as monitor.alert_stats.flood): ACTION alerts of the same row and type are grouped
  // for the whole day, whatever the window (spec section 9: "flood mode groups Action alerts by type"; nothing is dropped).
  // T-890 (owner 16 Oct: no personal rules; T-882 / T-887 removed the daily budget and the daily loss limit): alerts of
  // these types stored before the removal are history, never shown, counted or sounded on the Desk.
  // T-905 / SSOT-04: a copy of config/alerts.yaml retired.events (the one home, also read by the Tracker);
  // tests/test_t905_alert_types.js fails when they differ. LIMIT_STOP_ADVISED (retired R-083) was missing here.
  const RETIRED_ALERT_TYPES = Object.freeze(['LIMIT_STOP_ADVISED', 'LIMIT_LOSS_EXIT', 'DAILY_BUDGET_USED', 'DAILY_BUDGET_LOW',
    'DAILY_LIMIT_NEAR', 'DAILY_LIMIT_REACHED', 'DAILY_LIMIT_HIT', 'LIQUIDITY_IMPROVED']);
  const retiredAlert = a => RETIRED_ALERT_TYPES.includes(String(a && a.event_type || '').toUpperCase());
  // T-1270: the two alert kinds the one alert service raises itself (orchestrator/alerts/kinds.py, T-1187). Their feed
  // row carries the service's `kind`, `severity` and `alert_detail` (alerts/feed.py); the inbox event type of an
  // invalidated idea stays IDEA_CANCELLED, so the desk reads `kind`. Their tier is the service's severity (it fired them).
  const SERVICE_ALERT_KINDS = Object.freeze({
    SIGNAL_INVALIDATED: Object.freeze({label: 'Idea cancelled', css: 'k-signal-invalidated'}),
    MONITORING_FAILED: Object.freeze({label: 'Monitoring failed', css: 'k-monitoring-failed'}),
    // T-1335 (owner 22 Oct: "kept under check and watch for liquidity"): the liquidity watch, on the position or idea card
    LIQUIDITY_WORSENED: Object.freeze({label: 'Hard to exit', css: 'k-liquidity-worsened'}),
  });
  const serviceKindOf = a => { const k = String(a && a.kind || '').toUpperCase(); return SERVICE_ALERT_KINDS[k] ? k : ''; };
  function groupAlerts(list, windowSeconds, opts) {
    const win = (Number(windowSeconds) || 300) * 1000;
    const floodAction = Boolean(opts && opts.flood);
    const asc = (list || []).filter(a => !retiredAlert(a)).slice().sort((a, b) => tsOf(a.event_at) - tsOf(b.event_at) || String(a.event_id).localeCompare(String(b.event_id)));
    const open = new Map(), out = [];
    for (const a of asc) {
      // T-911: a row of the one alert service carries its alert_key (sha256(kind|subject|session), "#n" after a re-fire):
      // the group IS that alert (its id is the ack key the desk, alerts-fx and the app shell share; its count is the
      // service's report count), so a group id never drifts when its oldest row leaves the feed. A row without one
      // (stored before T-911) groups as before.
      const tier = tierOfAlert(a), ak = a.alert_key ? String(a.alert_key) : '';
      const key = ak ? `alert:${ak}` : `${a.position_id || a.tradingsymbol || a.symbol}|${a.event_type}`;
      const g = ak ? open.get(key) : tier === 'critical' ? null : open.get(key);
      if (g && (ak || (g.tier === tier && ((floodAction && tier === 'action') || tsOf(a.event_at) - g.last <= win)))) { g.count += 1; g.last = tsOf(a.event_at); g.latest = a; g.ids.push(a.event_id); continue; }
      const reports = Number(a.reports);
      const fresh = {id: ak || String(a.event_id), tier, first: tsOf(a.event_at), last: tsOf(a.event_at), count: ak && reports > 1 ? reports : 1, latest: a, ids: [a.event_id]};
      if (ak || tier !== 'critical') open.set(key, fresh);
      out.push(fresh);
    }
    return out.sort((a, b) => b.first - a.first || String(b.id).localeCompare(String(a.id)));
  }
  // Live premium vs entry with its age, and CHASE when the ask is beyond the risk gate's own premium_chase limit
  // (config/risk.yaml entry.max_premium_chase_percent, carried in the check's `limit`; never a number of our own).
  // T-1288: a row the gate never judges (APPROACHING notice, WATCHLIST) carries the server's display-only quote
  // (item.quote_display: state LIVE | STALE | UNAVAILABLE, its age and reason) instead; the gate's item.liquidity wins.
  // T-1524: limitS = the monitor answer's quote stale limit (config.quote_stale_seconds, ideas.yaml); no copy of it here.
  // Unknown limit: only the server's own STALE state shows an age.
  // T-2889 (live 5 Nov 09:46: 9 stock cards without 'alert price vs now' although each carried a live Kite equity_quote): a stock
  // card's gate quote is item.equity_quote (the price the gate's premium_chase judged); this reader knew only item.liquidity.
  function premiumFacts(item, now, limitS) {
    const eq = item && item.equity_quote && typeof item.equity_quote === 'object' && num(item.equity_quote.ltp) ? item.equity_quote : null;
    const gateQ = item && item.liquidity && typeof item.liquidity === 'object' ? item.liquidity : eq;
    // Closed-market fix: while the market is closed the server's display quote (state MARKET_CLOSED: the last premium and its time)
    // wins over a gate quote, which can only be NO_QUOTE then
    const shown = item && item.quote_display && typeof item.quote_display === 'object' ? item.quote_display : null;
    const closed = Boolean(shown && shown.state === 'MARKET_CLOSED');
    const disp = !gateQ || closed ? shown : null;
    const q = closed ? disp : gateQ || disp;
    const lv = levelsOfItem(item);
    const live = closed ? (num(q.ltp) ? q.ltp : null) : q ? (num(q.ask) ? q.ask : num(q.ltp) ? q.ltp : num(q.bid) ? q.bid : null) : null;
    const ageS = q && q.as_of && !Number.isNaN(Date.parse(q.as_of)) ? Math.max(0, Math.round((now - Date.parse(q.as_of)) / 1000)) : null;
    const chk = (item?.risk_gate?.checks || []).find(c => c.name === 'premium_chase') || null;
    const limit = chk && num(Number(chk.limit)) ? Number(chk.limit) : null;
    const vsEntry = num(live) && num(lv.entry) && lv.entry > 0 ? (live - lv.entry) / lv.entry * 100 : null;
    const chase = (num(vsEntry) && num(limit) && vsEntry > limit) || (chk ? chk.status === 'FAIL' : false);
    const stale = Boolean(disp && disp.state === 'STALE');
    const reason = disp && disp.state !== 'LIVE' && !(closed && num(live)) ? String(disp.reason || '') : '';
    // T-1445 (owner 23 Oct: "we dont want timer running everywhere"): a fresh quote shows NO age; the age (coarse, minutes, no
    // seconds) shows only once the quote is older than its stale budget, as STALE. The exact time is the tooltip (asOfText).
    const showAge = !closed && (stale || (num(ageS) && num(limitS) && ageS > limitS));
    const ageText = num(ageS) ? F.coarseDuration(ageS) : 'age UNKNOWN';
    const closedAt = closed && q.as_of && !Number.isNaN(Date.parse(q.as_of)) ? F.stampAt(q.as_of, now) : 'time UNKNOWN';
    const text = closed
      ? (num(live) ? `last premium ₹${price(live)} at ${closedAt} (market closed)${num(vsEntry) ? ` · ${toEntryText(vsEntry)}` : ''}` : `market closed · ${reason.replace(/^market closed:\s*/, '') || 'no last premium stored'}`)
      : num(live)
      ? `now ${price(live)}${num(vsEntry) ? ` (${vsEntry > 0 ? '+' : vsEntry < 0 ? '−' : ''}${Math.abs(vsEntry).toFixed(1)}%)` : ''}${showAge ? ` · STALE ${ageText}${stale && reason ? ` (${reason})` : ''}` : ''}`
      : `no live quote${reason ? ` (${reason})` : ''}`;
    const asOfText = q && q.as_of && !Number.isNaN(Date.parse(q.as_of)) ? `quote of ${istClock(q.as_of)} IST` : '';
    return {live, ageS, vsEntry, limit, chase, stale, showAge, asOfText, display: Boolean(disp), closed, reason, basis: closed ? null : q ? (num(q.ask) ? 'ask' : num(q.ltp) ? 'LTP' : 'bid') : null, text};
  }
  // T-976 warning, kept by the owner decision of 22 Oct 2026: the server's line ("hard to exit: <reasons>",
  // liquidity.hard_to_exit); without its line the quote's reasons say so. The card stays an entry (approvable with a reason).
  function hardToExitLine(item) {
    const w = item && item.hard_to_exit;
    if (w && w.line) return String(w.line);
    const why = (item?.liquidity?.reasons || []).filter(Boolean).join('; ');
    return `hard to exit: ${why || 'the live quote is thin'}`;
  }

  // T-976: preserve the monitor's exit facts as a complete, named set on THIN rows.
  // A missing field stays visible as UNAVAILABLE; never infer liquidity from another quote.
  function hardToExitFacts(item) {
    const q = item && item.liquidity && typeof item.liquidity === 'object' ? item.liquidity : {};
    const facts = Array.isArray(q.facts) ? q.facts : [];
    const byKey = new Map(facts.map(f => [f.key, f]));
    const fields = [
      ['bid', 'Bid', q.bid, '₹'], ['ask', 'Ask', q.ask, '₹'],
      ['spread_pct', 'Spread', q.spread_pct, '%'], ['volume_lots', 'Volume', q.volume_lots, ' lots'],
      ['oi_lots', 'Open interest', q.oi_lots, ' lots'], ['minutes_since_last_trade', 'Last trade', null, ''],
    ];
    return fields.map(([key, label, fallback, suffix]) => {
      const fact = byKey.get(key);
      const value = fact ? fact.value : fallback;
      const available = value !== null && value !== undefined && value !== '' && (fact ? fact.state === 'OK' && Number.isFinite(Number(value)) : Number.isFinite(Number(value)));
      const rendered = key === 'minutes_since_last_trade' && available
        ? `${Number(value) < 1 ? 'under 1' : `${Number(value).toFixed(Number(value) < 10 ? 1 : 0)}`} min ago`
        : available ? `${suffix === '₹' ? '₹' : ''}${Number(value).toLocaleString('en-IN', {maximumFractionDigits: 2})}${suffix === '₹' ? '' : suffix}` : '';
      return {key, label, value: available ? rendered : `UNAVAILABLE: ${fact?.reason || `monitor did not supply ${label.toLowerCase()}`}`, tone: available ? '' : 'act'};
    });
  }

  // T-863: what an APPROACHING idea is approaching (the PDH for a CE, the PDL for a PE: staged.py), never an entry.
  function approachText(trigger, spot, atr) {
    return [num(trigger) && `trigger ${price(trigger)}`, num(spot) && `spot ${price(spot)}`, num(atr) && `${atr.toFixed(2)} ATR away`,
      'entry not set yet'].filter(Boolean).join(' · ');
  }
  function lastApproach(idea) {
    const ev = [...(idea?.events || [])].reverse().find(e => /^APPROACHING$/i.test(String(e.type || '')));
    return ev?.detail || {};
  }
  // The numbers of one queue item (entry, stop, targets, contract), as ideas-view.js itemLevels does.
  // Kite name; a monthly contract carries its expiry date (weekly Kite names already say "13th w").
  function displayName(c, fallback) {
    const name = (c && (kiteName(c) || c.tradingsymbol)) || fallback || '—';
    if (!c || !c.expiry) return name;
    const weekly = /\d+(st|nd|rd|th)\b/.test(name);
    const exp = kiteExpiry(c.expiry);
    return weekly || !exp || name.includes(exp) ? name : `${name} · exp ${exp}`;
  }

  // ── session phase (T-389.11): times only from /session/mode and the schedule block it carries ──────────────────────
  const todayAtMs = (now, hm) => {   // epoch ms of today's HH:MM IST
    const m = /^(\d{2}):(\d{2})$/.exec(String(hm || ''));
    if (!m) return null;
    const day = F.todayIst(now);   // T-1607: the one kept IST-day formatter (same en-CA YYYY-MM-DD)
    const t = Date.parse(`${day}T${m[1]}:${m[2]}:00+05:30`);
    return Number.isNaN(t) ? null : t;
  };
  function phaseOf(session, policy, now) {
    const s = session || {};
    const seg = s.schedule?.segments || {};
    const foEnd = Array.isArray(seg.FO?.continuous) ? seg.FO.continuous[1] : null;
    const indexEnd = Array.isArray(seg.INDEX?.continuous) ? seg.INDEX.continuous[1] : null;
    const indexEndAt = todayAtMs(now, indexEnd), foEndAt = todayAtMs(now, foEnd);
    const quiet = Boolean(policy?.quiet_from && policy?.quiet_until && now >= Date.parse(policy.quiet_from) && now < Date.parse(policy.quiet_until));
    const closesIn = num(s.closes_in_seconds) ? s.closes_in_seconds : null;
    const mode = String(s.mode || 'UNKNOWN').toUpperCase();
    let id = 'unknown', label = s.label || 'Session unknown';
    if (mode === 'PRE_OPEN') { id = 'pre'; label = `PRE-OPEN${num(s.opens_in_seconds) ? ` · opens in ${Math.ceil(s.opens_in_seconds / 60)} min` : ''}`; }
    else if (mode === 'LIVE' || mode === 'CLOSING') {
      id = quiet ? 'opening' : (num(closesIn) && closesIn <= SETTINGS.LAST_WINDOW_MINUTES * 60) || mode === 'CLOSING' ? 'last' : 'live';
      label = id === 'opening' ? `IN SESSION · opening window: quiet until ${istClock(policy.quiet_until)}`
        : id === 'last' ? `IN SESSION · ${s.label || 'closing'}${num(closesIn) ? ` · ${Math.ceil(closesIn / 60)} min to close` : ''}` : 'IN SESSION';
    } else if (mode === 'CLOSED' || mode === 'HOLIDAY') { id = 'closed'; label = mode === 'HOLIDAY' ? 'CLOSED · exchange holiday' : 'CLOSED'; }
    // Index spot is frozen once the index segment's continuous session ends before F&O (closing auction), per the schedule.
    const indexFrozen = num(indexEndAt) && num(foEndAt) && indexEndAt < foEndAt && now >= indexEndAt && (mode === 'LIVE' || mode === 'CLOSING');
    // T-589: the strip shows a short phase (the full label is its title), so the strip stays one row at 1600 px and wider
    // in every phase (the server label of the closing auction alone is ~60 characters; "frozen" is on the index quotes)
    const short = id === 'opening' ? `QUIET TO ${istClock(policy.quiet_until)}`
      : id === 'last' ? (num(closesIn) ? `LAST ${Math.ceil(closesIn / 60)} MIN` : 'CLOSING') : label;
    // T-2847: before today's open on a trading day (pre-open, or closed earlier in the morning): the open time comes from
    // the served schedule (F&O continuous start), so the Desk's empty tiles say when they fill in; never a coded time
    const foOpen = Array.isArray(seg.FO?.continuous) ? seg.FO.continuous[0] : null;
    const foOpenAt = todayAtMs(now, foOpen);
    const beforeOpen = s.trading_day === true && (mode === 'PRE_OPEN' || (mode === 'CLOSED' && num(foOpenAt) && now < foOpenAt));
    return {id, label, short, quiet, closesIn, foClose: foEnd, foCloseAt: foEndAt, indexClose: indexEnd, indexFrozen: Boolean(indexFrozen), verified: s.calendar_verified !== false && s.schedule?.verified !== false,
      newAlertsAllowed: s.schedule?.new_alerts_allowed !== false, beforeOpen: Boolean(beforeOpen), foOpen, foOpenAt: num(foOpenAt) ? foOpenAt : null};
  }
  // EXPIRES TODAY with a countdown to the F&O close of the schedule (no broker auto-exit time is shown).
  // T-2507 (design 8.4.1): days to expiry in the one calendar's words (lib/market-calendar.js expiryWords: "Expires
  // tomorrow", "Expires in 3 sessions", the date when the verified calendar does not cover it); on the day itself the F&O
  // close and the minutes left. Segment-generic: any contract with an expiry (bought or sold option, future).
  function expiryFacts(expiryIso, phase, now, sessionDays = null) {
    if (!expiryIso) return null;
    const today = F.todayIst(now);   // T-1607: kept per instant
    const day = String(expiryIso).slice(0, 10);
    const info = expiryInfo({expiry: day, today, sessionDays});
    if (!info.known) return null;
    if (!info.isExpiryDay) return {today: false, sessionsLeft: info.sessionsLeft, text: expiryWords(info)};
    const left = num(phase?.foCloseAt) ? Math.max(0, Math.round((phase.foCloseAt - now) / 60000)) : null;
    return {today: true, sessionsLeft: 1, minutesLeft: left, text: `${expiryWords(info)}${phase?.foClose ? ` · F&O close ${phase.foClose}` : ''}${num(left) ? ` · ${left} min` : ''}`};
  }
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
  // T-531 D6 (audit 9 Oct: "My trades" rows showed no average, stop or target): one levels line per row, never cut
  const levelsLine = parts => parts.filter(Boolean).join(' · ');
  // T-2018 (owner 26 Oct, core/orchestrator/ideas/paper_only.py): the server stamps an option idea held to paper only with
  // paper_only {label, reason} and refuses its approval. Every row built from such an item carries it: the row shows the
  // label as a chip and its case header and quick view the reason; it is never approvable here.
  function paperOnlyOf(src) {
    const p = src && typeof src === 'object' ? src.paper_only : null;
    if (!p || typeof p !== 'object' || typeof p.label !== 'string' || !p.label.trim()) return null;
    return {label: p.label.trim(), reason: typeof p.reason === 'string' && p.reason.trim() ? p.reason.trim() : 'Paper only: this idea cannot be approved.'};
  }
  // T-2952 (owner decision 5 Nov 2026 16:10): the server's nifty_day check of an option card (desk_action: card_readiness
  // stamped from market_now.with_day, the T-2737 H4 rule) as {ok, text}; null for any other row. Display only: the
  // server's TAKE already holds a card that is not with the day.
  function niftyDayOf(item, test) {
    const d = item && item.nifty_day;
    if (test || !d || typeof d !== 'object' || typeof d.detail !== 'string' || !d.detail) return null;
    const ok = d.ok === true ? true : d.ok === false ? false : null;
    return {ok, answer: ok === true ? 'yes' : ok === false ? 'no' : 'unknown', detail: d.detail};
  }
  const baseRow = (o) => {
    const row = {lvl: '', alerts: [], tier: null, chip: null, metric: '', test: false, approvable: false, approval: {mode: 'none', reason: ''},
      dim: false, positionId: null, symbol: null, exchange: null, ideaId: null, token: null, segment: 'FNO', group: null, flags: [], triggerAt: null, desk: null, ...o};
    const paper = paperOnlyOf(row.src);
    row.paperOnly = paper;
    if (paper && row.chip?.text !== paper.label && !row.flags.includes(paper.label)) row.flags = [paper.label, ...row.flags];
    return row;
  };

  // T-1762: the Desk uses the one answer-age check of Personal Trades (lib/position-price-word.js trackerPriceWord) on the
  // Desk's own clock; a stale `live` word becomes `last trade`.
  function positionPriceWord(r, now = deskNow ?? Date.now()) { return trackerPriceWord(r, now); }
  // T-1445: a position's age shows only once it is stale, as STALE · N min (whole minutes, never seconds)
  const staleWord = F.staleAge;
  // T-2507 B2: an open trade as the Charts rail lists it (its name, the price line, the Tracker leg it opens); the trade
  // itself (levels, risk, P&L) is on Trades
  function positionRow(r, now, phase) {
    const closed = Boolean((phase && phase.id === 'closed') || r.quote_state === 'MARKET_CLOSED');   // 8 Oct: after the close an old quote is the closing price, not STALE
    const stale = Boolean(r.quote_stale) && !closed;   // code review 23 Oct #1: the Tracker's stale answer, never overridden by the source
    const priceWord = positionPriceWord(r, now);
    const priceTail = closed ? ' · market closed' : `${stale ? ` · ${staleWord(r.quote_age_seconds)}` : ''}${priceWord ? ` · ${priceWord}` : ''}`;
    return baseRow({key: `pos:${r.key}`, lane: 'active', kind: 'position', src: r, positionId: String(r.position_id || r.key), symbol: r.tradingsymbol,
      ideaId: r.link?.idea_id || null, segment: r.exchange === 'NSE' ? 'STOCK' : 'FNO',
      sortAt: tsOf(r.opened_at || r.first_seen), carried: r.opened_at_basis === 'CARRIED_FROM_EARLIER_SESSION' || !r.opened_at, name: r.name || r.tradingsymbol || '—',
      // T-1348: the price line: LTP, its age (or STALE / market closed), live or delayed; and who it is
      line2: `LTP ${price(r.ltp)}${r.exit_value && /^BEST_/.test(r.exit_value.basis) ? ` · exit ${r.exit_value.side} ${price(r.exit_value.price)}` : ''}${priceTail} · ${r.link ? 'idea' : 'personal'}${num(r.lots) ? ` · ${r.lots} lot` : ''}`});
  }
  const MONITORING = 'MONITORING';   // T-1184: the chip of an approved idea (spec 7.3)
  function waitingRow(w, ideasById) {
    const idea = (ideasById && ideasById.get(w.idea_id)) || w.idea || {};
    // T-2009: an approved stock idea is a Stock row (the default segment is FNO)
    const stock = !ideaSideOf(w, idea).option && (String(idea.kind || '').toUpperCase() === 'EQUITY' || String(idea.segment || '').toUpperCase() === 'STOCK');
    return baseRow({key: `wait:${w.key}`, lane: 'waiting', kind: 'waiting', src: w, symbol: w.tradingsymbol, exchange: stock ? 'NSE' : 'NFO', ideaId: w.idea_id, segment: stock ? 'STOCK' : 'FNO',
      token: idea.instrument_token, sortAt: tsOf(w.approved_at), triggerAt: triggerAtOf(ideaTime(idea, 'ACTIVE')), name: idea.name || w.tradingsymbol || w.idea_id,
      // T-1184 (owner 24 Oct, spec 7.3): approving means "MarketMind monitors this alert", never "you bought it"
      sub: `${ideaSideOf(w, idea).label} · ${ideaTimeLabel(idea, 'ACTIVE')} · monitoring since ${istClock(w.approved_at)} · ${F.leftText(w.lapse_at)}`, metric: price(idea.entry), chip: {text: MONITORING, tone: 'dec'}, tier: 'info',
      lvl: levelsLine([num(idea.entry) && `E ${price(idea.entry)}`, num(idea.stop) && `SL ${price(idea.stop)}`, num((idea.targets || [])[0]) && `T1 ${price(idea.targets[0])}`]) || 'levels —'});
  }
  // audit 9 Oct: a notice event (risk.yaml idea_gate.not_approvable_events, APPROACHING) or a card the server says is a
  // notice (approval.state REFUSED with that reason) is shown as a notice, never as DECIDE with an Approve button.
  function noticeOnly(item, ctx) {
    const ev = String(item.payload?.event_type || '').toUpperCase();
    const list = ctx.limits?.idea_gate?.not_approvable_events;
    if ((Array.isArray(list) ? list : ['APPROACHING']).map(e => String(e).toUpperCase()).includes(ev)) return true;
    return item.approval?.state === 'REFUSED' && (item.approval.never || []).some(r => /is a notice/.test(String(r)));
  }
  // ── T-1348 one row format (owner 22 Oct ~15:00): line 1 contract · side + chips, line 2 live price · age · source and the
  // distance to the entry (or trigger), line 3 E / SL / T1 · R:R. These helpers word the facts the payloads already carry.
  const PAST_SL = 'PAST SL before entry';
  // long option / stock buy: stop under the entry, so a live price at or under it is past the stop; a short the other way
  function pastStopBeforeEntry(live, entry, stop) {
    if (!num(live) || !num(stop) || !num(entry) || stop <= 0 || entry === stop) return false;
    return stop < entry ? live <= stop : live >= stop;
  }
  function premiumLine(prem) {
    if (prem && prem.closed) return prem.text;   // Closed-market fix: the last premium and its time (market closed)
    if (!prem || !num(prem.live)) return `no live quote${prem && prem.reason ? ` (${prem.reason})` : ''}`;
    // T-1445: no ticking age on a fresh quote; STALE + whole minutes once it is older than its budget
    const age = prem.showAge && num(prem.ageS) ? F.coarseDuration(prem.ageS) : '';
    return [price(prem.live), age ? `STALE ${age}` : '', prem.basis].filter(Boolean).join(' · ');
  }
  function toEntryText(vsEntry) {
    if (!num(vsEntry)) return '';
    const a = distText(Math.abs(vsEntry));
    return vsEntry < 0 ? `${a}% to entry` : vsEntry > 0 ? `${a}% above entry` : 'at entry';
  }
  const approachPct = (level, spot) => (num(level) && num(spot) && spot > 0 ? Math.abs(spot - level) / spot * 100 : null);
  const distText = p => p.toFixed(p < 1 ? 2 : 1);
  const waitChip = p => (num(p) ? `WAITING ${distText(p)}% away` : 'WAITING');
  const approachDist = (level, spot) => { const p = approachPct(level, spot); return num(p) ? `${distText(p)}% to trigger` : ''; };
  // T-1348 audit (lead 22 Oct): a watch event's spot is the spot AT that event, never a live price: it says its time and age
  const eventSpotText = (sym, spot, iso, now) => (num(spot) ? `${sym} ${price(spot)} at ${stamp(iso)} (event spot, ${tsOf(iso) ? `${F.ageLabel(Math.max(0, (now - tsOf(iso)) / 1000))} old` : 'age UNKNOWN'})` : `${sym} spot —`);
  // T-2394: an index's live price from the app's ONE index read (GET /api/market/indices, the shell's poll; the Desk reads
  // its cache, never a request of its own): {value, ageS, asOf} by its time, or null when that index is not served
  function indexQuoteOf(body, sym, now) {
    const root = indexRoot(sym);
    const row = (Array.isArray(body?.indices) ? body.indices : []).find(r => r && indexRoot(r.symbol) === root);
    if (!root || !row || !num(row.last) || row.last <= 0) return null;
    const asOf = row.timestamp || body.orchestrator?.observed_at || null;
    const t = tsOf(asOf);
    return {value: row.last, asOf, ageS: t ? Math.max(0, Math.round((now - t) / 1000)) : null};
  }
  // the staged entry window (GET /ideas/config parameters.staged; never a number of ours)
  const entryWindowText = staged => (staged && HHMM_RE.test(String(staged.earliest || '')) && HHMM_RE.test(String(staged.idea_expiry || ''))
    ? `${staged.earliest}–${staged.idea_expiry} IST${HHMM_RE.test(String(staged.latest_watch || '')) ? ` (no new watch after ${staged.latest_watch})` : ''}` : 'not in this answer');
  // T-1357: a card's backtest numbers (payload.backtest_hold, else the gate's own cell); a rate <= 1 is a fraction.
  // T-1572: the server sends the held card's numbers in backtest_hold.figures (backtest_gate.py hold_figures: n,
  // t1_rate, break_even_t1_rate, expectancy, stressed_expectancy, as_of); the top-level keys and the gate cell stay
  // fallbacks. The first figure that is a number wins; a missing one is said, never invented. T-2507: one reader for the
  // held line and the Past results chip.
  function backtestFigures(item) {
    const p = (item && item.payload) || {};
    const h = p.backtest_hold && typeof p.backtest_hold === 'object' ? p.backtest_hold : {};
    const cell = p.backtest_gate?.cell?.own || {};
    const g = h.figures && typeof h.figures === 'object' ? h.figures : {};
    const pick = (...vs) => vs.find(num);
    const rate = v => (num(v) && Math.abs(v) > 1 ? v / 100 : v);
    return {g, fam: g.family || h.family || p.backtest_gate?.family || p.family || null, n: pick(g.n, h.n, cell.n, p.backtest_gate?.n) ?? null,
      t1: rate(pick(g.t1_rate, h.t1_rate, cell.t1_rate)), be: rate(pick(g.break_even_t1_rate, h.break_even_rate, cell.break_even_t1_rate)),
      ex: pick(g.expectancy, h.expectancy_after_costs, cell.expectancy, p.backtest_gate?.expectancy) ?? null,
      st: pick(g.stressed_expectancy, h.stressed, cell.stressed_expectancy) ?? null,
      asOf: g.as_of || h.as_of || cell.to_session || p.backtest_gate?.as_of || null,
      // T-2997: figures from MODELLED option prices are an upper bound of the recorded prices (the server's words)
      bound: [g.upper_bound, p.backtest_gate?.upper_bound].map(b => (b && typeof b.text === 'string' ? b.text : null)).find(Boolean) || null,
      why: plainWords(String(h.reason || h.code || p.backtest_gate?.code || 'no reason recorded'))};
  }
  function backtestHoldLine(item) {
    const {g, fam, n, t1, be, ex, st, asOf, why, bound} = backtestFigures(item);
    const tail = bound ? ` · ${bound}` : '';
    if (n === null && !num(t1) && !num(ex)) return `${fam || 'type not stated'} · backtest numbers not in this answer (${why})`;
    // T-2887: below the T-935 floor (F.btTooFew) the cell's rate and rupee figure are not stated as fact
    if (num(n) && F.btTooFew({n})) return `${fam || 'type not stated'} · too few trades to judge (n=${n}) · as of ${asOf ? String(asOf).slice(0, 10) : '—'}${holdScope(g)}${tail}`;
    return `${fam || 'type not stated'} · n ${n ?? '—'} · T1 ${percentOf(t1)} vs break-even ${percentOf(be)} · expectancy ${sentenceMoney(ex)}/lot after costs (stressed ${sentenceMoney(st)}) · as of ${asOf ? String(asOf).slice(0, 10) : '—'}${holdScope(g)}${tail}`;
  }
  // T-2507 (design 8.1 / 8.2 Desk): the Past results chip of an idea: net per lot after costs, the number of past trades
  // and the date the results run to; `stale` = the Backtest page's own status of the results (lib/ui-core/backtest-status.js
  // backtestStatus) when they are not current. Advice only: it never moves a card between lanes.
  function pastResults(item, stale = null) {
    const {n, ex, asOf, bound} = backtestFigures(item);
    const as = asOf ? dayLabel(String(asOf).slice(0, 10)) : '';
    // T-2887 (live 5 Nov MUTHOOTFIN: "+₹2,062/lot, 1 trade" as fact): below the T-935 floor (F.btTooFew) the chip says
    // too few trades to judge, with the count, never the rupee figure
    const few = num(ex) && num(n) && F.btTooFew({n});
    const facts = [num(ex) && !few ? `${sentenceMoney(ex, {sign: true})}/lot after costs` : null, num(n) ? `${F.wholeText(n)} trades` : null, as ? `to ${as}` : null].filter(Boolean);
    // T-2997: a modelled-price figure says it is an upper bound on the chip; the tip gives the benchmark in words
    const text = few ? `Past results: too few trades to judge (n=${F.wholeText(n)})${as ? ` · to ${as}` : ''}`
      : num(ex) ? `Past results ${facts.join(' · ')}${bound ? ' · modelled prices, an upper bound' : ''}` : 'Past results: none yet';
    const staleText = stale && stale.kind !== 'current' ? stale.text : '';
    return {net: num(ex) && !few ? ex : null, trades: num(n) ? n : null, asOf, stale: Boolean(staleText), bound,
      text: staleText ? `${text} · not current` : text, tone: staleText || !num(ex) || few ? 'act' : ex > 0 ? 'ok' : 'act',
      tip: [text, bound, staleText, 'Advice only: never a block.'].filter(Boolean).join('. ')};
  }
  // T-1478 (one number for one fact): the held card's figures are the verdict's DECIDING cell (this symbol, or the
  // shrunk peer cell, in today's regime; backtest_gate.py hold_figures source / peer_source / regime_key), not the
  // family total the Backtest page shows over every cell. The line names which, so the two never read as one fact.
  function holdScope(g) {
    const regime = typeof g.regime_key === 'string' && g.regime_key ? g.regime_key.split('|').map(s => s.toLowerCase().replace(/_/g, ' ')).join(', ') : null;
    const cell = g.source === 'SYMBOL' ? `${g.symbol || 'this symbol'}'s own trades` : g.source === 'PEER' ? `similar stocks' trades${typeof g.peer_source === 'string' && /=([^ ]+)/.test(g.peer_source) ? ` (${/=([^ ]+)/.exec(g.peer_source)[1]})` : ''}` : null;
    if (!cell && !regime) return '';
    return ` · ${cell || 'the deciding cell'}${regime ? ` in today's regime (${regime})` : ''}, not the family total on the Backtest page`;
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
    const thinQuote = Boolean(item.hard_to_exit);   // the server's T-976 warning (router: liquidity.hard_to_exit)
    const entryAlertRaw = !test && item.hard_to_exit?.entry_alert === true;   // T-1334: monitor stamps thin-only cards
    // owner 23 Oct ("cards are disappearing"): a spread hovering at the threshold flipped the card between Hard to exit
    // and Ideas on alternate refreshes. The section is sticky (ctx.thinShown: the new verdict must hold for 2 refreshes);
    // display only - the sound decision below still uses the raw verdict, alert rules are unchanged
    const entryAlert = ctx.thinShown ? ctx.thinShown(`q:${item.event_id}`, entryAlertRaw) : entryAlertRaw;
    // The chip says the card's state in two words (tones kept). T-2111: what you may do is the server's take-or-watch
    // verdict alone (desk_action.py): a TAKE card has a plain Approve; every other card is Watch only with its one
    // blocking reason and no Approve (the held / gate-BLOCK "approve with a written reason" route left the Desk).
    let chip;
    const paper = paperOnlyOf(item);
    if (test) chip = {text: 'TEST', tone: 'test'};
    else if (paper) chip = {text: paper.label, tone: 'info'};
    else if (noticeOnly(item, ctx)) chip = {text: String(item.payload?.event_type || '') === 'APPROACHING' ? 'APPROACHING' : 'NOTICE', tone: 'info'};   // T-1348: its row adds WAITING x% away (flags)
    else if (item.already_approved) chip = {text: 'APPROVED', tone: 'info'};   // 9 Oct: the update of an idea you approved
    else if (ctx.quoteFeed?.state === 'UNAVAILABLE' && item.liquidity?.verdict === 'NO_QUOTE') chip = {text: 'NO QUOTE · KITE SESSION', tone: 'act'};   // T-826: the shared quote feed
    else if (blockWhy || hardFail.length) chip = {text: 'BLOCKED', tone: 'crit'};
    else if (kind === 'held' && item.after_close?.text) chip = {text: 'RUNNING ON PAPER', tone: 'info'};   // T-2049: after the close
    else if (kind === 'held') chip = {text: 'BACKTEST SAYS THIS LOSES', tone: 'act'};   // T-1357
    else if (item.status !== 'PENDING_APPROVAL') chip = {text: words(item.status), tone: 'mute'};
    else if (kind === 'blocked' || item.risk_gate?.verdict === 'BLOCK') chip = {text: entryAlert ? 'HARD TO EXIT' : 'GATE BLOCK', tone: 'act'};   // T-1334
    else if (gate && gate.text === 'UNAVAILABLE') chip = {text: 'UNAVAILABLE', tone: 'act'};
    else chip = {text: 'READY TO TAKE', tone: 'dec'};
    const desk = test ? null : deskVerdict(item);
    let approval;
    if (test) approval = {mode: 'none', reason: 'TEST data: never approvable.', short: 'TEST data, never approvable'};
    else if (desk.action === 'TAKE' && !paper) approval = {mode: 'approve', reason: ''};
    else {
      if (chip.text === 'READY TO TAKE') chip = {text: 'NOT TAKEABLE NOW', tone: 'mute'};
      // T-826: a shared quote feed outage names its cause (the Kite session), never this idea
      const feed = chip.text === 'NO QUOTE · KITE SESSION' ? ` No live option quote because ${ctx.quoteFeed.detail}; nothing is wrong with this idea itself.` : '';
      approval = {mode: 'none', reason: `${WATCH_ONLY}: ${paper ? paper.reason : desk.reason}.${feed}`, short: `watch only: ${desk.reason}`};
    }
    // T-2690 (2 Nov 2026: ETERNAL bought from a watch card, HINDZINC after its target alert, KEI after its premium ran):
    // the server's not_actionable marker (desk_action.py: target hit, against the market now, missed, too close to the
    // plan exit, premium already ran, watch card) greys the card and names it in its chip; no take wording
    const na = !test && approval.mode === 'none' && typeof item.not_actionable === 'string' && item.not_actionable ? item.not_actionable : '';
    if (na) chip = {text: na.toUpperCase(), tone: 'mute'};
    const prem = premiumFacts(item, ctx.now, ctx.quoteLimit);
    const flags = [];
    if (prem.chase) flags.push(num(prem.vsEntry) ? `Price ran ${distText(Math.abs(prem.vsEntry))}% past entry` : 'Price ran past entry');   // T-2507: was CHASE
    const exp = expiryFacts(lv.c?.expiry, ctx.phase, ctx.now, ctx.sessionDays);   // T-2507: the row's expiry chip (rowView dte)
    if (ctx.phase.indexFrozen && /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY)$/.test(String(lv.c?.underlying || item.payload?.symbol || ''))) flags.push('INDEX FROZEN');
    const lvl = lv.approaching ? approachText(lv.trigger, lv.spot, lv.d.distance_atr) : [num(lv.entry) && `E ${price(lv.entry)}`, num(lv.stop) && `SL ${price(lv.stop)}`, num(lv.targets[0]) && `T1 ${price(lv.targets[0])}`].filter(Boolean).join(' · ');
    // T-520 (user 9 Oct, live): a notice (APPROACHING) is never approvable, so it leaves "To decide" for "Watching"
    // (group 'approaching'): still listed, never hidden (alert-flow audit), and its alerts still attach to it.
    const notice = !test && approval.mode === 'none' && /^(APPROACHING|NOTICE)$/.test(chip.text);
    const thin = !test && thinQuote;   // T-976 warning (owner 22 Oct 2026: an entry card, approvable with a reason)
    if (thin && !entryAlert) flags.push('HARD TO EXIT');   // T-1334: an entry alert says it in its chip (no duplicate)
    // T-1348 (lead, live 22 Oct 14:49: DRREDDY 33.85 vs SL 35.60): a live premium already at or through the idea's own stop
    // before any entry says so in red and sorts last in To decide (display only; the engine decides what to cancel)
    if (notice && num(approachPct(lv.trigger, lv.spot))) flags.unshift(waitChip(approachPct(lv.trigger, lv.spot)));
    const pastSl = !notice && pastStopBeforeEntry(prem.live, lv.entry, lv.stop);
    if (pastSl) flags.unshift(PAST_SL);
    // T-1348: where the live premium is against the entry (the CHASE flag above already says "past" beyond the limit)
    else if (!notice && !na && !prem.chase && num(prem.vsEntry)) flags.unshift(prem.vsEntry < 0 ? `WAITING ${distText(Math.abs(prem.vsEntry))}% away` : 'ENTRY REACHED');
    if (!test && typeof item.levels_age === 'string' && item.levels_age) flags.push(item.levels_age.split(' (')[0].toUpperCase());   // T-2690: LEVELS ARE 142 MIN OLD
    // T-2778: the server's advisory "Stock in play" line (news in the last hours; RESEARCH, never a gate)
    const newsInPlay = !test && item.news_in_play && typeof item.news_in_play.text === 'string' ? item.news_in_play.text : '';
    if (newsInPlay) flags.push('STOCK IN PLAY');
    // T-2690: the alert price against the price now, on every entry card with both ("alert price 110.55, now 116.33 (+5.2%)")
    const alertNow = !notice && !prem.closed && num(lv.entry) && num(prem.live) && num(prem.vsEntry)
      ? `alert price ${price(lv.entry)}, now ${price(prem.live)} (${prem.vsEntry > 0 ? '+' : prem.vsEntry < 0 ? '−' : ''}${Math.abs(prem.vsEntry).toFixed(1)}%)` : '';
    const side = ideaSideOf(item, idea);
    const sideText = desk && desk.action !== 'TAKE' ? watchSide(side.label) : side.label;
    const held = kind === 'held';
    const whenAt = idea ? ideaTime(idea, String(item.payload?.event_type || idea.status).toUpperCase())
      : timeOf(/^APPROACHING$/i.test(String(item.payload?.event_type || '')) ? 'approaching at' : ENTRY_EVENT.test(String(item.payload?.event_type || '')) ? 'triggered' : 'updated', itemTimeIso(item));
    const when = ideaTimeText(whenAt.label, whenAt.at);
    return baseRow({desk, key: `q:${item.event_id}`, lane: notice ? 'entrywait' : held ? 'held' : entryAlert ? 'hardexit' : 'approve', group: notice ? 'approaching' : undefined, kind: 'idea', queueKind: kind, src: item, idea, symbol: lv.c?.tradingsymbol || null, hardToExit: thin ? hardToExitLine(item) : '', hardToExitFacts: thin ? hardToExitFacts(item) : [],
      side: sideText, pastSl, alertNow, dim: Boolean(na), notActionable: na, exposure: !test && typeof item.direction_exposure === 'string' ? item.direction_exposure : '', levelsAge: !test && typeof item.levels_age === 'string' ? item.levels_age : '',
      niftyDay: niftyDayOf(item, test),   // T-2952: the option card's "With the NIFTY day: yes / no" verification line
      // T-2961: the server's "No backtest support since BANKNIFTY weekly options ended ..." line (display only)
      backtestSupport: !test && typeof item.backtest_support === 'string' ? item.backtest_support : '',
      newsInPlay,   // T-2778 (display only)
      // T-3110: the plain lines the server states on the card whatever its verdict (stock score, another idea type agrees, minutes to the plan exit)
      ideaLines: test ? [] : [...(Array.isArray(item.idea_lines) ? item.idea_lines.map(String) : []), ideaCostText(item.idea_cost)].filter(Boolean),
      myStrategy: test ? '' : myStrategyOf(item.idea_lines),   // T-3144: the setup's name, from the line the server states
      dist: notice ? approachDist(lv.trigger, lv.spot) : toEntryText(prem.vsEntry), distPct: notice ? approachPct(lv.trigger, lv.spot) : (num(prem.vsEntry) ? Math.abs(prem.vsEntry) : null),
      holdLine: held ? backtestHoldLine(item) : '',
      ideaStatus: item.idea_status && typeof item.idea_status === 'object' ? item.idea_status : null,   // T-1586 (display only)
      exchange: lv.c?.exchange || (lv.c ? 'NFO' : 'NSE'), ideaId: item.payload?.idea_id || null, token: lv.c?.instrument_token, segment: item.segment || (item.category === 'STOCK_IDEA' ? 'STOCK' : 'FNO'),
      sortAt: tsOf(itemTimeIso(item)), triggerAt: triggerAtOf(whenAt), name: displayName(lv.c, item.payload?.symbol || item.symbol || item.title),
      sub: `${sideText} · ${when}${lv.c ? ` · ${prem.text}` : ''}`, line2: [notice ? (num(lv.spot) ? `${lv.c?.underlying || item.payload?.symbol || 'spot'} ${price(lv.spot)}` : 'spot —') : lv.c ? premiumLine(prem) : '', when].filter(Boolean).join(' · '),
      lvl: lvl || 'levels —', metric: num(lv.rr) ? `R:R ${lv.rr.toFixed(2)}` : '—',
      chip, approval, approvable: approval.mode !== 'none', test, tier: approval.mode !== 'none' ? 'decide' : 'info', flags, premium: prem, expiry: exp});
  }
  // T-1348 (owner 22 Oct ~15:00): picks and observed signals left the desk (their list moved to Review ›
  // Watching); built here so Review lists the same rows and the CONFLICT check still sees them. lane 'review' = no desk lane.
  function watchingRows(src, ctx) {
    const out = [];
    const isToday = iso => Boolean(iso) && istDay(iso) === istDay(new Date(ctx.now).toISOString());
    const picks = (src.picks?.picks || []).slice().sort((a, b) => (a.slot ?? 99) - (b.slot ?? 99));
    for (const p of picks) {
      out.push(baseRow({key: `pick:${p.slot ?? p.symbol}`, lane: 'review', kind: 'pick', group: 'picks', src: p, symbol: p.symbol, exchange: 'NSE', segment: 'STOCK',
        token: p.instrument_token, sortAt: -(p.slot ?? 99), name: `${p.symbol} · pick ${p.slot ?? ''}`.trim(),
        sub: `${p.side || ''} ${p.trigger?.kind ? words(p.trigger.kind) : ''} ${num(p.trigger?.level) ? price(p.trigger.level) : ''}${p.triggered_at ? ` · triggered ${stamp(p.triggered_at)} IST` : p.status === 'TRIGGERED' ? ' · trigger time unavailable' : p.as_of ? ` · scanned ${stamp(p.as_of)} IST` : ''}${num(p.distance_pct) ? ` · ${p.distance_pct.toFixed(2)}% away` : ''}`.trim(),
        metric: num(p.ltp) ? price(p.ltp) : '—', chip: {text: p.status === 'TRIGGERED' ? 'TRIGGERED' : 'PICK', tone: 'info'}, tier: 'info'}));
    }
    for (const s of (src.observed?.signals || []).filter(x => isToday(x.triggered_at || x.at || x.as_of))) {
      const id = s.signal_id || s.id || `${s.symbol}|${s.triggered_at || s.at}`;
      out.push(baseRow({key: `obs:${id}`, lane: 'review', kind: 'observed', group: 'observed', src: s, symbol: s.tradingsymbol || s.symbol, exchange: 'NSE',
        sortAt: tsOf(s.triggered_at || s.at || s.as_of), name: `${s.symbol || '—'} · observed ${s.side || s.option_type || ''}`.trim(),
        sub: `${words(s.state || s.status || '')} · ${s.triggered_at ? `triggered ${stamp(s.triggered_at)} IST · ` : /TRIGGER/.test(String(s.state || s.status || '').toUpperCase()) ? `trigger time unavailable${s.as_of ? ` · as of ${stamp(s.as_of)} IST` : ''} · ` : s.as_of ? `as of ${stamp(s.as_of)} IST · ` : ''}${src.observed?.family_status || 'UNPROVEN'} · watch only · not proven yet`, metric: num(s.entry) ? price(s.entry) : '—',
        chip: {text: 'OBSERVED', tone: 'info'}, tier: 'info'}));
    }
    return out;
  }
  // T-1348: "Waiting for entry": the engine's watch events (queue.watch WATCHLIST, index levels) and today's paper
  // WATCHLIST / APPROACHING ideas, ONE row per contract (newest event first), never a contract or an idea that already has
  // a row above (src.taken: tradingsymbols and 'idea:<id>' of To decide, waiting, Hard to exit, Held, My trades and the
  // APPROACHING notices already in this section). Information only: nothing here is approvable.
  const ENTRY_WAIT_STATUSES = Object.freeze(['WATCHLIST', 'APPROACHING', 'WATCH', 'WATCH_ONLY', 'PENDING']);
  // GET /monitor silenced reasons (and an idea's own silent_reasons, ideas notify budget) in plain words; desk-model.js
  // silencedLine and keptForReview read them from here
  const REASON_TEXT = Object.freeze({session_budget: 'over the session count limit', window: 'one per 15-min window', sector: 'one per sector', duplicate_option: 'duplicate of an earlier alert',
    follows_silenced_idea: 'follows a held-back idea', min_score: 'score below the minimum', levels_invalid: 'levels did not check out',
    contract_expired: 'contract already expired', contract_invalid_contract: 'contract not in the Kite list of today', unknown: 'reason not recorded'});   // T-3200: the alert filter's reasons come in plain words from the server
  // T-2877 (live 5 Nov 09:30, QPOWER PULLBACK: an ACTIVE idea the notify budget kept silent had no inbox card, and the
  // Desk's ideas read kept only notified ideas, so it was on no list). Owner 5 Nov: every idea is listed, Ready - verified
  // or Being tested on paper with its one reason. An idea the ideas service did not alert (idea.notify false, its
  // silent_reasons rule) says so.
  const LIVE_PAPER_STATUSES = Object.freeze(['ACTIVE']);
  // T-3144 (owner decision 6 Nov 2026): a My strategy card states "Strategy: <its name>" among its plain lines
  const MY_STRATEGY_PREFIX = 'Strategy: ';
  function myStrategyOf(lines) {
    const hit = (Array.isArray(lines) ? lines : []).map(String).find(l => l.startsWith(MY_STRATEGY_PREFIX));
    return hit ? hit.slice(MY_STRATEGY_PREFIX.length) : '';
  }
  function notAlertedReason(idea) {
    if (idea?.silent_reasons?.not_taken) return `Not taken: ${idea.silent_reasons.not_taken.why || 'a loss filter fails'}`;   // the verdict its entry would meet
    if (!idea || idea.notify !== false) return '';
    const r = idea.silent_reasons && typeof idea.silent_reasons === 'object' ? (idea.silent_reasons['*'] || Object.values(idea.silent_reasons)[0] || {}) : {};
    const code = String(r.reason || 'unknown');
    // T-2960 / T-2965 / T-2782 (owner 5 Nov 16:10, no shadow mode): a pre-registered forward paper trial's idea
    if (code === 'paper_trial') return `Being tested on paper: forward paper trial ${r.ticket || ''}`.trim() + ' (pre-registered); never Ready, judged by your proof rule after 30 paper ideas';
    return `Not alerted: ${REASON_TEXT[code] || r.words || words(code).toLowerCase()}${num(r.cap) ? ` (${r.cap})` : ''}`;
  }
  function entryWaitRows(src, ctx) {
    const out = [];
    const taken = src.taken || new Set();
    const isToday = iso => Boolean(iso) && istDay(iso) === istDay(new Date(ctx.now).toISOString());
    const claim = (...ids) => { const k = ids.filter(Boolean).map(String); if (k.some(x => taken.has(x))) return false; k.forEach(x => taken.add(x)); return true; };
    for (const item of (src.queueWatch || []).filter(i => queueKind(i) === 'watch' && isToday(itemTimeIso(i))).sort((a, b) => tsOf(itemTimeIso(b)) - tsOf(itemTimeIso(a)))) {
      const pay = item.payload || {}, c = pay.contract || null, d = pay.detail || {};
      if (!claim(c ? c.tradingsymbol : `watch:${item.event_id}`, pay.idea_id ? `idea:${pay.idea_id}` : null)) continue;
      const level = num(d.level) && d.level > 0 ? d.level : null, spot = num(d.spot) && d.spot > 0 ? d.spot : null;
      const since = `watching since ${stamp(itemTimeIso(item))} IST`;
      const idx = !c;   // an index-levels watch (above / below levels, no contract)
      const noStrike = idx && d.strike_pending ? String(d.strike_pending.text || 'No strike chosen yet') : '';   // a setup seen before a strike passed its quote check
      const side = idx ? '' : watchSide(ideaSideOf(item, null).label);
      // T-1348 audit: the live premium (item.quote_display: LIVE / STALE with its age, or why there is none) and the
      // event's spot labelled with its time and age (no live underlying is on this answer, so the distance is from it)
      const prem = c ? premiumFacts(item, ctx.now, ctx.quoteLimit) : null;
      const sym = pay.symbol || c?.underlying || 'spot';
      const idea = pay.idea_id ? (src.ideas || []).find(x => x && x.idea_id === pay.idea_id) || null : null;
      const indexQuote = idx ? indexQuoteOf(ctx.indices, pay.symbol || item.symbol || 'NIFTY', ctx.now) : null;   // T-2394
      const facts = idx ? null : {premium: prem, spotText: eventSpotText(sym, spot, itemTimeIso(item), ctx.now), window: entryWindowText(ctx.limits?.staged),
        targets: (idea?.targets || []).filter(num), stop: num(idea?.stop) ? idea.stop : null, voidAt: num(idea?.underlying_invalidation) ? idea.underlying_invalidation : null, sym};
      out.push(baseRow({key: `watch:${item.event_id}`, lane: 'entrywait', kind: 'watch', group: idx ? 'index' : 'watch', src: item, sortAt: tsOf(itemTimeIso(item)),
        symbol: c ? c.tradingsymbol : null, exchange: c ? (c.exchange || 'NFO') : 'NSE', ideaId: pay.idea_id || null, token: c ? c.instrument_token : null, segment: item.segment || 'FNO',
        name: noStrike ? `${pay.symbol || item.symbol} ${d.option_type || ''} setup` : idx ? `${pay.symbol || item.symbol || 'NIFTY'} levels` : displayName(c, pay.symbol || item.symbol), side,
        sub: noStrike ? `${noStrike} · ${since}` : idx ? `${num(pay.bullish_above) ? `above ${price(pay.bullish_above)}` : ''}${num(pay.bearish_below) ? ` · below ${price(pay.bearish_below)}` : ''} · ${since}`
          : `${side} · ${approachText(level, spot, null)} · ${since}`,
        line2: noStrike ? noStrike : idx ? '' : [`premium ${premiumLine(prem)}`, facts.spotText].join(' · '), waitFacts: facts, indexQuote,
        dist: approachDist(level, spot) ? `${approachDist(level, spot)} (from the ${stamp(itemTimeIso(item))} spot)` : '', distPct: approachPct(level, spot),
        lvl: idx && !noStrike ? '' : level !== null ? `trigger ${price(level)} (underlying) · entry not set yet` : 'trigger not in this answer',
        metric: indexQuote ? price(indexQuote.value) : '', chip: {text: waitChip(approachPct(level, spot)), tone: 'info'}, tier: 'info', test: Boolean(ctx.test), desk: deskVerdict(item)}));
    }
    const today = istDay(new Date(ctx.now).toISOString());
    // T-1348 audit: every status the engine counts as waiting for its entry (service.py ENTRY_PENDING_STATUSES) plus
    // the WATCHLIST notice; an idea with an inbox row is already claimed by its row above
    for (const i of (src.ideas || []).filter(x => ENTRY_WAIT_STATUSES.includes(String(x.status).toUpperCase())
      && (x.opened_session || istDay(x.events?.[0]?.at || x.entry_at || '')) === today)) {
      if (!claim(i.contract?.tradingsymbol, `idea:${i.idea_id}`)) continue;
      const ap = lastApproach(i), entrySet = num(i.entry) && i.entry > 0;
      const level = num(ap.level) && ap.level > 0 ? ap.level : null, spot = num(ap.spot) && ap.spot > 0 ? ap.spot : null;
      out.push(baseRow({key: `appr:${i.idea_id}`, lane: 'entrywait', kind: 'approaching', group: 'approaching', src: i, symbol: i.contract?.tradingsymbol || i.symbol,
        exchange: i.contract ? 'NFO' : 'NSE', ideaId: i.idea_id, segment: i.kind === 'OPTION' ? 'FNO' : 'STOCK', sortAt: tsOf(i.events?.[0]?.at || i.entry_at),
        name: displayName(i.contract, i.symbol), side: watchSide(ideaSideOf({payload: {}, ...i}, i).label), sub: `${words(i.status)} · ${ideaTimeLabel(i)} · paper idea · not your trade`,
        line2: `${words(i.status)} · ${ideaTimeLabel(i)} · paper idea`, dist: entrySet ? '' : approachDist(level, spot), distPct: entrySet ? null : approachPct(level, spot),
        lvl: entrySet ? `E ${price(i.entry)}` : approachText(level, spot, ap.distance_atr),
        metric: entrySet ? price(i.entry) : level !== null ? `trigger ${price(level)}` : '—', chip: {text: entrySet ? 'WAITING' : waitChip(approachPct(level, spot)), tone: 'info'}, tier: 'info',
        // T-2111: an idea with no Desk card yet is Watch only (its server verdict comes with its card)
        desk: {action: 'WATCH', reason: [entrySet ? `Entry not triggered: wait for ${price(i.entry)}` : 'Entry not set yet: approaching its trigger', notAlertedReason(i, ctx.limits)].filter(Boolean).join(' · '), why: '', risk: '', readySince: null, paper: ''}}));
    }
    // T-2877: a running (ACTIVE) paper idea of today with no card of its own: the ideas service did not alert it, so it
    // has no inbox card; listed under Being tested on paper with that reason (never Ready: it has no server verdict)
    for (const i of (src.ideas || []).filter(x => x && x.notify === false && LIVE_PAPER_STATUSES.includes(String(x.status).toUpperCase())
      && (x.opened_session || istDay(x.events?.[0]?.at || x.entry_at || '')) === today)) {
      if (!claim(i.contract?.tradingsymbol, `idea:${i.idea_id}`)) continue;
      const entrySet = num(i.entry) && i.entry > 0;
      const tgt = (Array.isArray(i.targets) ? i.targets : []).filter(num);
      const trial = String(((i.silent_reasons || {})['*'] || {}).reason || '') === 'paper_trial';   // T-2960
      const lvl = [entrySet ? `E ${price(i.entry)}` : '', num(i.stop) ? `SL ${price(i.stop)}` : '', tgt.length ? `T1 ${price(tgt[0])}` : ''].filter(Boolean).join(' · ');
      out.push(baseRow({key: `paper:${i.idea_id}`, lane: 'entrywait', kind: 'approaching', group: 'notalerted', src: i, symbol: i.contract?.tradingsymbol || i.symbol,
        exchange: i.contract ? 'NFO' : 'NSE', ideaId: i.idea_id, segment: i.kind === 'OPTION' ? 'FNO' : 'STOCK', sortAt: tsOf(i.entry_at || i.events?.[0]?.at),
        name: displayName(i.contract, i.symbol), side: watchSide(ideaSideOf({payload: {}, ...i}, i).label), notAlerted: true,
        sub: `${words(i.family || 'idea')} · ${ideaTimeLabel(i)} · ${trial ? 'paper trial' : 'paper idea · not alerted'} · not your trade`,
        line2: `paper: running · ${ideaTimeLabel(i)}`, dist: '', distPct: null, lvl,
        metric: entrySet ? price(i.entry) : '—', chip: {text: trial ? 'PAPER TRIAL' : 'NOT ALERTED', tone: 'info'}, tier: 'info',
        desk: {action: 'WATCH', reason: notAlertedReason(i), why: '', risk: '', readySince: null, paper: 'paper: running (not your trade)'}}));
    }
    // T-3214 (owner 7 Nov: "why is our equity section empty ... should the equity list not be kept as and when breakout
    // happens?"): a stock breakout runs for days (live Sat 7 Nov: 41 running stock ideas, every one opened on an earlier session),
    // but its card lapses at the end of its first session and the rows above take today's ideas only, so a running idea
    // of an earlier session was on no list: the Stocks (equity) section was empty although the ideas were open, and empty
    // off-market. Every running (ACTIVE) idea of an earlier session that has no row above (the Desk's carry=true read
    // already sends them) is listed under Being tested on paper, labelled CARRIED with the day it opened; any segment.
    for (const i of (src.ideas || []).filter(x => x && LIVE_PAPER_STATUSES.includes(String(x.status).toUpperCase()))) {
      const opened = i.opened_session || istDay(i.events?.[0]?.at || i.entry_at || '');
      if (!opened || opened >= today || !claim(i.contract?.tradingsymbol, `idea:${i.idea_id}`)) continue;
      const entrySet = num(i.entry) && i.entry > 0;
      const tgt = (Array.isArray(i.targets) ? i.targets : []).filter(num);
      const lvl = [entrySet ? `E ${price(i.entry)}` : '', num(i.stop) ? `SL ${price(i.stop)}` : '', tgt.length ? `T1 ${price(tgt[0])}` : ''].filter(Boolean).join(' · ');
      const since = `running since ${dayLabel(opened) || opened}`;
      const quiet = notAlertedReason(i);
      out.push(baseRow({key: `carry:${i.idea_id}`, lane: 'entrywait', kind: 'approaching', group: 'carried', src: i, symbol: i.contract?.tradingsymbol || i.symbol,
        exchange: i.contract ? (i.contract.exchange || 'NFO') : 'NSE', ideaId: i.idea_id, segment: i.segment || (i.kind === 'OPTION' ? 'FNO' : 'STOCK'),
        sortAt: tsOf(i.entry_at || i.events?.[0]?.at), name: displayName(i.contract, i.symbol), side: watchSide(ideaSideOf({payload: {}, ...i}, i).label), carried: true,
        sub: `${words(i.family || 'idea')} · ${since} · paper idea · not your trade`, line2: `paper: ${since}`, dist: '', distPct: null, lvl,
        metric: entrySet ? price(i.entry) : '—', chip: {text: 'CARRIED', tone: 'info'}, tier: 'info',
        desk: {action: 'WATCH', reason: [`Carried: opened ${dayLabel(opened) || opened}, still running on paper; its card was for that session`, quiet].filter(Boolean).join(' · '),
          why: '', risk: '', readySince: null, paper: `paper: ${since} (not your trade)`}}));
    }
    return out;
  }
  // ── T-612.1: one stage per idea, from the three records that carry its state (expert review table 2.1) ──────────────
  // idea = a GET /ideas item (status, compact events, approval {inbox_status, approved, link_state}); o.inbox / o.link
  // override the approval fields (a decided inbox row, a desk row). Returns {stage, sub, label, at, reason, paper,
  // approved}: stage is one of STAGES (watch, trigger, approve, waiting, active, ended). Precedence: your position (link
  // ENTERED, also a revived LAPSED -> ENTERED link) > a closed / lapsed / skipped link > waiting for entry > the inbox
  // decision > the idea's own status. An idea you did not approve is NEVER active (Q8): its result is a paper outcome.
  // An unknown state maps to the nearest earlier stage with sub 'UNKNOWN STATE', so nothing is hidden.
  const ENTRY_EVENT = /^(IDEA|ACTIVATED|NEW_IDEA)$/;
  const EXIT_LABEL = [[/^TARGET_(\d)_HIT$/, m => `T${m[1]} ✓`], [/^TARGET_HIT$/, () => 'TARGET ✓'], [/^TRAILING_STOP_HIT$/, () => 'TRAIL STOP'], [/^STOP_HIT$/, () => 'STOPPED'],
    [/^TIME_EXIT$/, () => 'TIME EXIT'], [/^EXPIRY_EXIT$/, () => 'EXPIRY EXIT'], [/^PLAN_EXIT$/, () => 'PLAN EXIT'], [/^CONVERTED$/, () => 'CONVERTED'], [/^IDEA_EXPIRED$/, () => 'EXPIRED'],
    [/^(IDEA_CANCELLED|CANCELLED)$/, () => 'CANCELLED'], [/^IDEA_WITHDRAWN$/, () => 'WITHDRAWN'], [/^UNDERLYING_INVALIDATION$/, () => 'STOPPED ON UNDERLYING'], [/^TRACKING_ENDED$/, () => 'NO LONGER TRACKED']];   // T-1886
  const exitOf = events => {
    for (const e of (Array.isArray(events) ? events : []).slice().reverse()) {
      const t = String(e && e.type || '').toUpperCase();
      if (t === 'IDEA_CANCELLED' && e.detail?.reason === 'LOSS_FILTER') return {label: 'NOT TAKEN', at: e.at || null, type: t};
      for (const [re, f] of EXIT_LABEL) { const m = re.exec(t); if (m) return {label: f(m), at: e.at || null, type: t}; }
    }
    return null;
  };
  const STOPPED_LABELS = new Set(['STOPPED', 'TRAIL STOP', 'CONVERTED']);
  const ENDED_STATUS = {EXPIRED: 'EXPIRED', CANCELLED: 'CANCELLED', WITHDRAWN: 'WITHDRAWN', UNDERLYING_INVALIDATION: 'STOPPED ON UNDERLYING', INVALID: 'INVALID', NOT_LISTED: 'NOT LISTED', INVALID_CONTRACT: 'INVALID CONTRACT'};
  function ideaStage(idea, o = {}) {
    const i = idea || {}, ap = i.approval || {};
    const st = String(i.status || '').toUpperCase();
    const inbox = String(o.inbox ?? ap.inbox_status ?? '').toUpperCase();
    const link = String(o.link ?? ap.link_state ?? '').toUpperCase();
    const exit = exitOf(i.events);
    const approved = Boolean(ap.approved) || ['WAITING_ENTRY', 'ENTERED', 'CLOSED', 'LAPSED', 'SKIPPED'].includes(link) || inbox === 'APPROVED';
    const out = (stage, label, extra) => ({stage, sub: null, label, at: null, reason: null, paper: false, paperText: '', approved, ...(extra || {})});
    const hits = (Array.isArray(i.events) ? i.events : []).filter(e => /^TARGET(_\d+)?_HIT$|^STOP_TO_COST$|^STOP_TRAILED$/.test(String(e && e.type || '').toUpperCase())).map(e => String(e.type).toUpperCase());
    if (link === 'ENTERED') return out('active', 'ACTIVE', {sub: hits.length ? hits.map(t => (/TARGET_(\d)/.exec(t) ? `T${/TARGET_(\d)/.exec(t)[1]} ✓` : t === 'STOP_TO_COST' ? 'stop at cost' : t === 'STOP_TRAILED' ? 'stop trailed' : 'target ✓')).join(' · ') : null});
    if (link === 'CLOSED') return out('ended', exit ? exit.label : 'CLOSED', {sub: exit && STOPPED_LABELS.has(exit.label) ? 'stopped' : 'win/exit', at: exit ? exit.at : null});
    if (link === 'WAITING_ENTRY') return out('waiting', 'WAITING');
    if (link === 'LAPSED' || link === 'SKIPPED') return out('ended', link, {sub: 'did not happen'});
    // T-2049: a held card whose idea has ended (expired, closed, cancelled, ...) is Finished, not a watch card
    const ended = st === 'CLOSED' || st === 'CONVERTED' || Boolean(ENDED_STATUS[st]);
    if (inbox === 'PENDING_APPROVAL' || (inbox === 'HELD_BACKTEST' && !ended)) return out('approve', 'TO APPROVE');
    // not approved: whatever the engine tracked afterwards is a PAPER result (Q8), shown with the decision, never as Active
    const paperOf = () => {
      if (approved) return {};
      if (exit && st !== 'ACTIVE') return {paper: true, paperText: `paper: ${exit.label}${exit.at ? ` ${istClock(exit.at)}` : ''}`};
      if (st === 'ACTIVE') return {paper: true, paperText: 'paper: running (not your trade)'};
      return {};
    };
    if (inbox === 'LAPSED' || inbox === 'REJECTED') return out('ended', inbox, {sub: 'did not happen', ...paperOf()});
    if (inbox === 'APPROVED') return out('waiting', 'APPROVED', {sub: link ? null : 'link state UNKNOWN'});
    if (['WATCH', 'WATCH_ONLY', 'APPROACHING', 'WATCHLIST'].includes(st)) return out('watch', st === 'APPROACHING' ? 'APPROACHING' : 'WATCH');
    if (st === 'PENDING') return out('trigger', 'TRIGGER SET');
    if (st === 'ACTIVE') return out('watch', 'RUNNING (paper)', {sub: 'not approved: information only', paper: true, paperText: 'paper: running (not your trade)'});
    if (st === 'CLOSED' || st === 'CONVERTED') {
      const label = exit ? exit.label : st === 'CONVERTED' ? 'CONVERTED' : 'CLOSED';
      return out('ended', label, {sub: STOPPED_LABELS.has(label) ? 'stopped' : 'win/exit', at: exit ? exit.at : null, ...(approved ? {} : {paper: true, paperText: `paper: ${label}${exit && exit.at ? ` ${istClock(exit.at)}` : ''}`})});
    }
    if (ENDED_STATUS[st]) return out('ended', exit?.label === 'NOT TAKEN' ? exit.label : ENDED_STATUS[st], {sub: 'did not happen', at: exit ? exit.at : null, ...(st === 'EXPIRED' ? {reason: 'entry not triggered'} : {})});
    if (inbox) return out('approve', inbox || 'UNKNOWN', {sub: 'UNKNOWN STATE'});
    return out('watch', st || 'UNKNOWN', {sub: 'UNKNOWN STATE'});
  }
  const firstFiredAt = idea => {
    const ev = (Array.isArray(idea?.events) ? idea.events : []).find(e => /^(ACTIVATED|NEW_IDEA)$/.test(String(e && e.type || '').toUpperCase()));
    return tsOf(ev?.at || idea?.entry_at) || 0;
  };
  const eventAt = (idea, re, last = false) => {
    const events = (Array.isArray(idea?.events) ? idea.events : []).filter(e => re.test(String(e?.type || '').toUpperCase()) && e.at);
    return (last ? events.at(-1) : events[0])?.at || null;
  };
  // A card's time line is {label, at}: ideaTimeText draws it ("triggered 14:10 IST"); triggerAtOf is the trigger / alert
  // time the lanes sort by (orderLane), null for any other label or an unknown time
  const timeOf = (label, at) => ({label, at: at || null});
  const ideaTimeText = (label, at) => `${label} ${at ? `${stamp(at)} IST` : 'time unavailable'}`;
  const TRIGGER_LABELS = new Set(['triggered', 'trigger set', 'entry detected']);
  const triggerAtOf = t => (t && TRIGGER_LABELS.has(t.label) && tsOf(t.at)) || null;
  function ideaTime(idea, status = '') {
    const st = String(status || idea?.status || '').toUpperCase();
    const detectedAt = eventAt(idea, /^ENTRY_DETECTED$/);
    if (st === 'ENTRY_DETECTED' || detectedAt) return timeOf('entry detected', detectedAt || idea?.entry_detected_at);
    const firedAt = eventAt(idea, /^(ACTIVATED|NEW_IDEA)$/) || (st === 'ACTIVE' || st === 'ENDED' || /^(T1|T2|T3|STOP|EXPIRED|INVALID)/.test(st) ? idea?.entry_at : null);
    if (firedAt) return timeOf('triggered', firedAt);
    if (st === 'ACTIVE' || st === 'WAITING_ENTRY' || st === 'ENDED' || /^(T1|T2|T3|STOP|TIME_EXIT|EXPIRY_EXIT|TRAILING_STOP|INVALIDATED)$/.test(st)) return timeOf('triggered', null);
    if (st === 'APPROACHING') return timeOf('approaching since', eventAt(idea, /^APPROACHING$/, true) || idea?.approaching_at);
    if (['WATCHLIST', 'WATCH', 'WATCH_ONLY', 'PLAN'].includes(st)) {
      return timeOf('watching since', eventAt(idea, /^(WATCHLIST|WATCH|WATCH_ONLY|PLAN)$/) || idea?.first_seen || idea?.created_at);
    }
    if (st === 'PENDING' || eventAt(idea, /^IDEA$/)) return timeOf('trigger set', eventAt(idea, /^IDEA$/));
    return timeOf('trigger time', null);
  }
  const ideaTimeLabel = (idea, status = '') => { const t = ideaTime(idea, status); return ideaTimeText(t.label, t.at); };
  const ENDED_TONE = l => (STOPPED_LABELS.has(l) ? 'act' : /✓/.test(l) ? 'info' : 'mute');
  // T-612.4 (= T-592, user D-05): the ideas that fired today and ended, one row per idea (keyed by idea_id), in the time
  // order they FIRST fired; label + time + reason ("LAPSED 11:55 · approval window passed"); a paper result rides along
  // ("paper: T1 ✓ 13:40"). Sources: today's decided inbox rows (GET /inbox history) and today's ideas (GET /ideas, with
  // their approval / link state). An idea still to approve, waiting or open is never here. No P&L figure (Q3).
  function endedRows(src, now) {
    const m = src.monitor || {};
    const today = istDay(new Date(num(now) ? now : Date.now()).toISOString());
    const live = new Set((src.rows || []).filter(r => r.ideaId && ['approve', 'waiting', 'hardexit', 'held', 'active'].includes(r.lane)).map(r => r.ideaId));
    const ideas = Array.isArray(src.ideas) ? src.ideas : [];
    const byIdea = new Map(ideas.map(i => [i.idea_id, i]));
    const closedBySym = new Map((Array.isArray(m.closed_today?.items) ? m.closed_today.items : []).map(c => [c.tradingsymbol, c]));
    const out = new Map();
    const put = (key, rec) => {
      const had = out.get(key);
      if (!had) { out.set(key, rec); return; }
      had.sortAt = Math.min(had.sortAt || Infinity, rec.sortAt || Infinity);
      if (tsOf(rec.decidedAt) >= tsOf(had.decidedAt)) Object.assign(had, {...rec, sortAt: had.sortAt});
    };
    for (const h of (Array.isArray(src.history) ? src.history : [])) {
      const ideaId = h.payload?.idea_id || null;
      if (ideaId && live.has(ideaId)) continue;
      const idea = ideaId ? byIdea.get(ideaId) || null : null;
      let stage = ideaStage(idea || {}, {inbox: h.status, link: idea?.approval?.link_state ?? undefined});
      if (stage.stage !== 'ended') stage = {...stage, stage: 'ended', label: words(h.status || 'DECIDED').toUpperCase(), sub: stage.stage === 'waiting' ? 'approved; not waiting or open now' : stage.sub};
      const note = decisionNote(h).replace(/^[a-z ]+:\s*/, '');
      put(`end:${ideaId || h.event_id}`, {item: h, idea, ideaId, stage: {...stage, at: stage.at || h.decided_at || null, reason: stage.reason || (h.decision_note ? note : null)},
        sortAt: Math.min(tsOf(itemTimeIso(h)) || Infinity, firstFiredAt(idea) || Infinity), decidedAt: h.decided_at || itemTimeIso(h)});
    }
    for (const idea of ideas) {
      if (!idea || !idea.idea_id || live.has(idea.idea_id) || out.has(`end:${idea.idea_id}`)) continue;
      const fired = firstFiredAt(idea);
      if (!fired || istDay(new Date(fired).toISOString()) !== today || !idea.approval?.inbox_status) continue;   // fired today, reached you
      const stage = ideaStage(idea);
      if (stage.stage !== 'ended') continue;
      const c = closedBySym.get(idea.contract?.tradingsymbol);
      if (String(idea.approval?.link_state || '').toUpperCase() === 'CLOSED' && c) Object.assign(stage, {at: c.closed_at || stage.at, reason: `closed ${istClock(c.closed_at)} · exit ${price(c.exit_price)} (your trade; its result is on Personal trades)`});
      const item = {event_id: `idea:${idea.idea_id}`, status: stage.label, category: idea.kind === 'EQUITY' ? 'STOCK_IDEA' : 'OPTION_IDEA', segment: idea.segment || (idea.contract ? 'FNO' : 'STOCK'),
        title: idea.symbol, event_at: new Date(fired).toISOString(), decided_at: stage.at, decision_note: stage.reason,
        payload: {idea_id: idea.idea_id, symbol: idea.symbol, event_type: 'IDEA', price: idea.entry, contract: idea.contract || null, kind: idea.kind, detail: {stop: idea.stop, targets: idea.targets || []}}};
      put(`end:${idea.idea_id}`, {item, idea, ideaId: idea.idea_id, stage, sortAt: fired, decidedAt: stage.at});
    }
    return [...out.entries()].map(([key, r]) => {
      const s = r.stage, lv = levelsOfItem(r.item, r.idea);
      const t = r.idea ? ideaTime(r.idea) : ENTRY_EVENT.test(String(r.item?.payload?.event_type || ''))
        ? timeOf('triggered', r.item.event_at || itemTimeIso(r.item)) : timeOf('trigger time', null);
      const triggerTime = ideaTimeText(t.label, t.at);
      return baseRow({key, lane: 'ended', kind: 'ended', src: r.item, idea: r.idea, ideaId: r.ideaId, symbol: lv.c?.tradingsymbol || null, segment: r.item.segment || 'FNO',
        sortAt: Number.isFinite(r.sortAt) ? r.sortAt : 0, triggerAt: triggerAtOf(t), name: displayName(lv.c, r.item.title || r.item.symbol || r.ideaId),
        sub: `${s.label}${s.at ? ` ${istClock(s.at)}` : ''} · ${triggerTime}${s.reason ? ` · ${s.reason}` : ''}${s.paperText ? ` · ${s.paperText}` : ''}`,
        lvl: [num(lv.entry) && `E ${price(lv.entry)}`, num(lv.stop) && `SL ${price(lv.stop)}`, num(lv.targets[0]) && `T1 ${price(lv.targets[0])}`].filter(Boolean).join(' · ') || 'levels —',
        metric: '', chip: {text: `ENDED · ${s.label}${s.at ? ` ${istClock(s.at)}` : ''}`, tone: ENDED_TONE(s.label)}, tier: 'info', dim: true, stage: s, flags: s.paper ? ['PAPER'] : []});
    });
  }
  // the fold header of Ended today: counts by label, every row of the lane on this tab
  const COUNT_WORD = l => (l === 'LAPSED' ? 'lapsed' : l === 'REJECTED' ? 'rejected' : l === 'SKIPPED' ? 'skipped' : STOPPED_LABELS.has(l) ? 'stopped' : /✓/.test(l) ? 'target'
    : ['EXPIRED', 'CANCELLED', 'NOT TAKEN', 'WITHDRAWN', 'STOPPED ON UNDERLYING', 'INVALID', 'NOT LISTED', 'INVALID CONTRACT'].includes(l) ? 'expired' : ['TIME EXIT', 'EXPIRY EXIT', 'PLAN EXIT', 'CLOSED'].includes(l) ? 'closed' : l === 'OPEN AT CLOSE' ? 'open at close' : 'other');
  function endedCounts(rows) {
    const by = {};
    for (const r of rows || []) if (r.lane === 'ended') { const w = COUNT_WORD(r.stage?.label || r.chip?.text || ''); by[w] = (by[w] || 0) + 1; }
    // results first (what happened), then what never became a result (owner 19 Oct: sensible at a glance)
    const order = ['target', 'stopped', 'closed', 'open at close', 'expired', 'lapsed', 'rejected', 'skipped', 'other'];
    return {by, text: order.filter(k => by[k]).map(k => `${by[k]} ${k}`).join(' · ')};
  }
  // Review › Your closed trades (desk-review.js) reads today's closed legs; since T-612 (Q4) they are never desk rows
  function closedRows(m) {
    return (Array.isArray(m?.closed_today?.items) ? m.closed_today.items : []).map(c => baseRow({key: `closed:${c.key || c.position_id || c.tradingsymbol}|${c.closed_at}`, lane: null, kind: 'closed', src: c, symbol: c.tradingsymbol,
      sortAt: tsOf(c.closed_at), name: c.name || c.tradingsymbol || '—', sub: `closed ${istClock(c.closed_at)} · ${price(c.avg_price)} → ${price(c.exit_price)}`,
      metric: sentenceMoney(c.pnl, {sign: true}), chip: {text: 'CLOSED', tone: 'mute'}, tier: 'info', dim: true}));
  }
  // T-2009 (owner 26 Oct: "the latest alert is always on top"): every lane lists its cards by the trigger / alert time the
  // card shows ("triggered 14:10 IST", "trigger set", "entry detected"; row.triggerAt), NEWEST FIRST; a card with no
  // trigger time comes after the timed ones, newest idea time (sortAt) first; the immutable key breaks ties. Nothing live
  // (price, distance) is read, so a card never moves on a price refresh, only when a newer alert lands above it (owner
  // 23 Oct "Desk cards are still shuffling"). My trades: dated entries first, then carried (by first_seen).
  const byNewest = (a, b) => (b.sortAt - a.sortAt) || String(a.key).localeCompare(String(b.key));
  const byTrigger = (a, b) => ((a.triggerAt ? 0 : 1) - (b.triggerAt ? 0 : 1)) || ((b.triggerAt || 0) - (a.triggerAt || 0)) || byNewest(a, b);
  function orderLane(id, rows) {
    // your open trades: dated entries first, then carried
    if (id === 'active') return rows.slice().sort((a, b) => (a.carried ? 1 : 0) - (b.carried ? 1 : 0) || byTrigger(a, b));
    return rows.slice().sort(byTrigger);
  }

  // ── T-603 desk tabs (user 9 Oct ~18:40: "options buying ideas and equity buying ideas are getting mixed up"; ~18:50: a
  // third tab for option selling, "we will add more to the list later"). A small REGISTRY: each tab has an id, a label, an
  // order and a classifier over the row's instrument (instrumentOf). A new tab is ONE entry here. A row no tab claims goes
  // to "Other" (always shown with its count, never hidden); "All" shows every row. Classification reads only the fields
  // the payloads already carry: inbox / monitor rows `category` + `segment` (inbox.segment_of) + payload.kind / contract,
  // positions `exchange` / `kind` / `quantity`, ideas `kind`, watch cards `contract` / `side` / `underlying.kind`.
  // Option SELLING is claimed only on an explicit marker (a short option position, quantity < 0; an idea with category
  // OPTION_SELL_IDEA, payload.kind OPTION_SELL or payload.position SHORT). The ideas engine posts long options only (T-049:
  // a "SELL" side on an option idea is a bearish long PE, never a short option), so the side field is never read as selling.
  const OPTION_SYM = /\d(CE|PE)$/, FUTURE_SYM = /FUT$/;
  const sellMarked = (item) => {
    const p = (item && item.payload) || item || {};
    return Boolean(item && (item.category === 'OPTION_SELL_IDEA' || String(p.kind || '').toUpperCase() === 'OPTION_SELL' || String(p.position || '').toUpperCase() === 'SHORT'));
  };
  // T-652 (user 10 Oct: bearish option ideas showed "SELL"): the traded side and the side label of an idea or an approved
  // waiting idea (desk-format.js tradeSide / sideLabel). An option idea is a long option (BUY CE · bullish / BUY PE ·
  // bearish) whatever its payload side says, unless it carries an explicit short marker (sellMarked); a stock idea keeps
  // its own side (SELL = a cash short). Used for the entry direction, the P&L sign of the levels and the labels.
  function ideaSideOf(item, idea, extraShort) {
    const p = (item && item.payload) || {}, c = p.contract || item?.contract || idea?.contract || null;
    const k = String(p.kind || idea?.kind || '').toUpperCase(), cat = String(item?.category || '');
    const ts = String(c?.tradingsymbol || item?.tradingsymbol || idea?.tradingsymbol || '').toUpperCase();
    const symType = OPTION_SYM.test(ts) ? ts.slice(-2) : '';   // a waiting row may carry only the Kite tradingsymbol
    const option = Boolean(c) || Boolean(symType) || k === 'OPTION' || k === 'OPTION_SELL' || cat === 'OPTION_IDEA' || cat === 'OPTION_SELL_IDEA';
    const spec = {side: p.side ?? item?.side ?? idea?.side, option, optionType: c?.option_type || symType, short: sellMarked(item) || Boolean(extraShort)};
    return {side: F.tradeSide(spec), label: F.sideLabel(spec), option};
  }
  // T-493: conflicting directions across signal engines. Presentation only: nothing is blocked, hidden or re-ranked.
  // Engine rows on one underlying (idea to approve, approved-waiting, approaching, observed signal, pick) that point
  // opposite ways each get the CONFLICT flag and `conflict` (both sides by name). Your own positions and ended rows are
  // not engine output and are left out. Bias: long CE / stock BUY / short PE = bullish; long PE / stock SELL / short CE =
  // bearish; anything without a readable direction is left out (never guessed).
  // T-905 / SSOT-02: a copy of core/market_contracts/kite_names.py INDEX_SPOT_NAMES (the one home; the desk is a static
  // page with no Python import) and the same alias rule as its INDEX_ROOT_ALIASES: root, spot name, spot with '_', and
  // the exchange-prefixed forms. tests/test_t905_index_names.js fails when this copy and the Python map differ. The old
  // three-entry map missed 'NIFTY FIN SERVICE' (the engine's FINNIFTY name since T-896), 'NIFTY MID SELECT', 'NIFTY_BANK'.
  const INDEX_SPOT_NAMES = Object.freeze({NIFTY: 'NIFTY 50', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'NIFTY FIN SERVICE',
    MIDCPNIFTY: 'NIFTY MID SELECT', NIFTYNXT50: 'NIFTY NEXT 50', SENSEX: 'SENSEX', BANKEX: 'BANKEX'});
  const INDEX_EXCHANGE = Object.freeze({SENSEX: 'BSE', BANKEX: 'BSE'});
  const UNDERLYING_ALIAS = Object.freeze(Object.fromEntries(Object.entries(INDEX_SPOT_NAMES).flatMap(([r, spot]) => {
    const ex = INDEX_EXCHANGE[r] || 'NSE';
    return [r, spot, spot.replace(/ /g, '_'), r.replace(/ /g, '_'), `${ex}:${r}`, `${ex}:${spot}`].map(f => [f, r]);
  })));
  const indexRoot = name => (name == null ? null : UNDERLYING_ALIAS[String(name).trim().toUpperCase()] || null);
  const ENGINE_KINDS = new Set(['idea', 'waiting', 'approaching', 'observed', 'pick']);
  function biasOf({side, option, optionType, short}) {
    const ot = String(optionType || '').toUpperCase();
    if (option || ot === 'CE' || ot === 'PE') {
      if (ot !== 'CE' && ot !== 'PE') return 0;
      return (ot === 'CE' ? 1 : -1) * (short ? -1 : 1);
    }
    const s = String(side || '').toUpperCase();
    return s === 'BUY' ? 1 : s === 'SELL' ? -1 : 0;
  }
  function engineDirection(row) {
    const s = row.src || {};
    if (row.kind === 'observed') {
      const t = String(s.side || s.option_type || '').toUpperCase();
      return {u: s.symbol, bias: t === 'CE' ? 1 : t === 'PE' ? -1 : 0};
    }
    if (row.kind === 'pick') return {u: s.symbol, bias: biasOf({side: s.side})};
    const idea = row.kind === 'idea' ? row.idea : row.kind === 'waiting' ? s.idea : s;
    const item = row.kind === 'approaching' ? {payload: {}, ...s} : s;
    const p = item.payload || {}, c = p.contract || item.contract || idea?.contract || null;
    const ts = String(c?.tradingsymbol || item.tradingsymbol || idea?.tradingsymbol || '').toUpperCase();
    const ot = c?.option_type || (OPTION_SYM.test(ts) ? ts.slice(-2) : '');
    const k = String(p.kind || idea?.kind || '').toUpperCase();
    const option = Boolean(c) || Boolean(ot) || /^OPTION/.test(k) || /OPTION/.test(String(item.category || ''));
    return {u: c?.underlying || p.symbol || idea?.symbol || item.symbol,
      bias: biasOf({side: p.side ?? item.side ?? idea?.side, option, optionType: ot, short: sellMarked(item)})};
  }
  // T-856: per idea, the newest entry event (by event time) and how many older pending entry events it replaces. Pure.
  function newestEntryPerIdea(items) {
    const out = new Map();
    for (const item of items || []) {
      const id = item?.payload?.idea_id;
      if (!id || queueKind(item) !== 'entry') continue;
      const at = Date.parse(itemTimeIso(item) || '') || 0, cur = out.get(id);
      if (!cur) out.set(id, {item, at, older: 0});
      else if (at > cur.at) out.set(id, {item, at, older: cur.older + 1});
      else if (cur.item.event_id !== item.event_id) cur.older += 1;
    }
    return out;
  }
  function markConflicts(rows) {
    const by = new Map();
    for (const row of rows) {
      if (!ENGINE_KINDS.has(row.kind) || row.lane === 'ended') continue;
      const d = engineDirection(row);
      const u = String(d.u || '').toUpperCase().trim();
      if (!u || !d.bias) continue;
      const key = indexRoot(u) || u;
      if (!by.has(key)) by.set(key, []);
      by.get(key).push({row, bias: d.bias});
    }
    for (const [u, list] of by) {
      const bull = list.filter(x => x.bias > 0), bear = list.filter(x => x.bias < 0);
      if (!bull.length || !bear.length) continue;
      const names = l => l.map(x => x.row.name || x.row.key);
      for (const {row} of list) {
        if (!row.flags.includes('CONFLICT')) row.flags.push('CONFLICT');
        row.conflict = {underlying: u, bullish: names(bull), bearish: names(bear)};
      }
    }
  }
  // ── T-870 / T-872: what an idea family's rule is based on and what it has measured ────────────────────────────────
  // fe = GET /api/ideas/family-evidence (orchestrator/family_evidence.py; undefined before its first answer,
  // {error} when it failed). Display only: never a gate, never hides or blocks a row (D-006). The chip is never blank
  // and never says "proven": loading / unavailable / family not stated / not measured / below chance / no edge shown /
  // above chance (the server's symmetric 95 % interval rule, family_evidence.py VERDICT_RULE).
  const INDEX_UNDERLYING = /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)$/;
  const VERDICT_WORDS = Object.freeze({BELOW_CHANCE: 'below chance', AT_CHANCE: 'no edge shown', ABOVE_CHANCE: 'above chance', NOT_MEASURED: 'not measured'});
  const splitWord = s => (s === 'held_out' ? 'held-out' : s === 'development' ? 'development' : 'unknown split');
  function edgeLine(e) {
    if (!e || !num(e.measure) || !num(e.no_skill_rate)) return null;
    return `${percentOf(e.measure, 1)} vs ${percentOf(e.no_skill_rate, 1)}${e.ci ? ` [${percentOf(e.ci[0], 1)}-${percentOf(e.ci[1], 1)}]` : ''} · ${splitWord(e.split)}${num(e.sessions) ? `, ${e.sessions} sessions` : ''}${num(e.n) ? `, n ${e.n}` : ', n not in the source'} · ${e.layer || 'layer unknown'} · as of ${e.as_of || 'unknown'}`;
  }
  function familyEvidence(family, fe, underlying) {
    const fam = family ? String(family) : '';
    const out = {family: fam || null, state: 'loading', basis: null, basisSource: null, status: null, verdict: null, edge: null, tone: 'mute'};
    const rule = 'Information only: never a gate; the card is shown either way.';
    if (fe === undefined || fe === null) return {...out, text: 'Measured: loading…', tip: `Loading the family's study result. ${rule}`};
    if (fe.error || typeof fe.families !== 'object' || !fe.families) {
      return {...out, state: 'unavailable', text: 'Measured: unavailable', tip: `GET /family-evidence failed (${fe.error || 'no families'}): nothing is inferred, never read as proven. ${rule}`};
    }
    if (!fam) return {...out, state: 'unknown', text: 'Measured: family not stated', tip: `This record names no rule family, so its basis and measured edge are unknown. ${rule}`};
    const f = fe.families[fam];
    if (!f) return {...out, state: 'unknown', basis: `basis not recorded (${fam})`, text: 'Measured: not measured', tip: `Family ${fam} is not in family_basis.yaml: no basis and no study recorded. ${rule}`};
    const key = INDEX_UNDERLYING.test(String(underlying || '')) ? String(underlying) : 'stock';
    const groups = f.groups || {};
    const edge = groups[key] || (key !== 'stock' && Object.keys(groups).length ? {verdict: 'NOT_MEASURED', verdict_reason: `no study of ${key} ideas of this family`, group: key} : f.edge) || null;
    const v = edge && VERDICT_WORDS[edge.verdict] ? edge.verdict : 'NOT_MEASURED';
    const line = v !== 'NOT_MEASURED' ? edgeLine(edge) : null;
    const text = line ? `Measured: ${VERDICT_WORDS[v]} (${percentOf(edge.measure, 1)} vs ${percentOf(edge.no_skill_rate, 1)}, ${num(edge.sessions) ? `${edge.sessions} ` : ''}${splitWord(edge.split)} sessions, ${edge.layer})` : 'Measured: not measured';
    const dev = edge && edge.development ? edgeLine(edge.development) : null;
    const tip = [`${f.label || fam}: ${f.basis} (source: ${f.source}).`,
      line ? `${edge.group_label || edge.group}: ${edge.measure_name || 'T1 before stop'} ${line}; no-skill = ${edge.no_skill_basis || 'driftless walk'}.${edge.verdict_reason ? ` Verdict: ${VERDICT_WORDS[v]}, ${edge.verdict_reason}.` : ''}` : `Not measured: ${edge?.verdict_reason || 'no study in the repo'}.`,
      dev ? `Development: ${dev} (${VERDICT_WORDS[edge.development.verdict] || 'not judged'}).` : null,
      edge && edge.source ? `Study: ${edge.study || ''} · ${edge.source}.` : null,
      fe.verdict_rule ? `Rule: ${fe.verdict_rule}` : null, rule].filter(Boolean).join('\n');
    return {...out, state: line ? 'measured' : 'not_measured', basis: f.basis, basisSource: f.source, status: f.status, verdict: v, edge,
      text, tip, tone: v === 'BELOW_CHANCE' || v === 'AT_CHANCE' ? 'act' : v === 'ABOVE_CHANCE' ? 'info' : 'mute'};
  }
  // the family and underlying of a desk row (GET /ideas idea first, then the inbox payload / its backtest-gate verdict)
  function rowFamily(row, ideasById) {
    const s = row.src || {};
    const idea = row.kind === 'waiting' ? (ideasById.get(row.ideaId) || s.idea || {}) : row.kind === 'approaching' ? s : (row.idea || ideasById.get(row.ideaId) || {});
    const family = idea.family || s.payload?.family || s.payload?.backtest_gate?.family || s.family || null;
    const c = idea.contract || s.payload?.contract || {};
    return {family, underlying: c.underlying || idea.symbol || s.payload?.symbol || null};
  }

  // T-1563: GET /monitor?view=desk sends the backtest values that a family's held cards share ONCE (body.backtest_families
  // {family: {backtest_gate, backtest_hold}}); each held card names its family in payload.backtest_family and keeps only
  // its own values. This puts every held card back together ({...family part, ...card part}, and for a mapping on both
  // sides, e.g. backtest_hold.figures, {...family[k], ...card[k]}: exact, the server moved only values every card of the
  // family had equal; ideas/router.py _shared). A body without the map (replay queue, older server) is returned as it
  // is. Pure; one join per body object (memo), the body itself is never changed.
  const joinedBodies = new WeakMap();
  function joinBacktestFamilies(body) {
    if (!body || typeof body !== 'object') return body;
    const fams = body.backtest_families;
    const held = body.queue && Array.isArray(body.queue.held) ? body.queue.held : null;
    if (!fams || typeof fams !== 'object' || !held) return body;
    if (joinedBodies.has(body)) return joinedBodies.get(body);
    const joinRow = item => {
      const p = item && item.payload;
      const fam = p && typeof p.backtest_family === 'string' ? fams[p.backtest_family] : null;
      if (!fam || typeof fam !== 'object') return item;
      const pay = {...p};
      for (const part of ['backtest_gate', 'backtest_hold']) {
        if (!fam[part] || typeof fam[part] !== 'object') continue;
        const own = p[part] && typeof p[part] === 'object' ? p[part] : {};
        const joined = {...fam[part], ...own};
        for (const k of Object.keys(own)) {
          const a = fam[part][k], b = own[k];
          if (a && b && typeof a === 'object' && typeof b === 'object' && !Array.isArray(a) && !Array.isArray(b)) joined[k] = {...a, ...b};
        }
        pay[part] = joined;
      }
      return {...item, payload: pay};
    };
    const out = {...body, queue: {...body.queue, held: held.map(joinRow)}};
    joinedBodies.set(body, out);
    return out;
  }

  // T-2128 / T-2131: GET /monitor (default and view=desk) sends market-wide facts ONCE (body.shared, the rule in
  // orchestrator/ideas/monitor_shared.py): facts[name] = {path, key, value} is the value a card block without `key`
  // carries (a block with the key keeps its own; null = the card has none), and event_check.events lists ids of
  // body.shared.events. This puts every queue card back together, so the VIX line, the Events line and the quote limits
  // read the card as before. A body without `shared` (replay queue, older server) is returned as it is. Pure; one join
  // per body object (memo), the body itself is never changed.
  const SHARED_LANES = ['items', 'blocked', 'hard_to_exit', 'held', 'notices', 'watch'];
  const sharedBodies = new WeakMap();
  function joinSharedFacts(body) {
    const sh = body && typeof body === 'object' ? body.shared : null;
    if (!sh || typeof sh !== 'object' || !body.queue || typeof body.queue !== 'object') return body;
    if (sharedBodies.has(body)) return sharedBodies.get(body);
    const facts = Object.values(sh.facts && typeof sh.facts === 'object' ? sh.facts : {}).filter(f => f && typeof f.key === 'string' && Array.isArray(f.path));
    const events = sh.events && typeof sh.events === 'object' ? sh.events : {};
    const checks = sh.checks && typeof sh.checks === 'object' ? sh.checks : {};   // T-3115: a gate check's words, sent once
    const fill =(block, path, key, value) => {   // a copy of the blocks on the path, the key put back where it was left out
      if (!block || typeof block !== 'object' || Array.isArray(block)) return block;
      if (!path.length) return key in block ? block : {...block, [key]: value};
      const inner = block[path[0]];
      const next = fill(inner, path.slice(1), key, value);
      return next === inner ? block : {...block, [path[0]]: next};
    };
    const joinRow = item => {
      if (!item || typeof item !== 'object') return item;
      let out = item;
      for (const f of facts) out = fill(out, f.path, f.key, f.value);
      const ev = out.event_check;
      if (ev && Array.isArray(ev.events) && ev.events.some(e => typeof e === 'string')) {
        out = {...out, event_check: {...ev, events: ev.events.map(e => (typeof e === 'string' ? events[e] : e)).filter(Boolean)}};
      }
      const gate = out.risk_gate;
      if (gate && Array.isArray(gate.checks) && gate.checks.some(c => c && checks[c.name])) {   // a check's own value wins
        out = {...out, risk_gate: {...gate, checks: gate.checks.map(c => (c && checks[c.name] ? {...checks[c.name], ...c} : c))}};
      }
      return out;
    };
    const queue = {...body.queue};
    for (const lane of SHARED_LANES) if (Array.isArray(queue[lane])) queue[lane] = queue[lane].map(joinRow);
    const out = {...body, queue};
    sharedBodies.set(body, out);
    return out;
  }

  // src = {monitor, testQueue, picks, observed, plan, ideas, history, budget, session, limits}; opts = {now, filter, segment,
  // test, isAcked(group), isSnoozed(groupId)}
  // T-1510 (owner 23 Oct 22:30: "the list of Desk ... in the charts, same; both should get the same data"): today's
  // decided entry cards of GET /inbox (the "history" source of buildDesk), one rule for the Desk and the Charts list.
  function decidedEntriesToday(items, now) {
    const today = F.todayIst(now);
    return (Array.isArray(items) ? items : []).filter(i => i.status !== 'PENDING_APPROVAL' && !['PERSONAL_TRADE', 'TRADE'].includes(i.category)
      && F.istDay(i.decided_at || F.itemTimeIso(i)) === today && F.queueKind(i) === 'entry');
  }

  function buildDesk(src, opts) {
    const o = opts || {};
    const now = num(o.now) ? o.now : Date.now();
    deskNow = now;
    const isAcked = typeof o.isAcked === 'function' ? o.isAcked : () => false;
    const isSnoozed = typeof o.isSnoozed === 'function' ? o.isSnoozed : () => false;
    const m = src.monitor || {};
    const phase = phaseOf(src.session, m.alerts_policy, now);
    const ideasById = new Map((src.ideas || []).map(i => [i.idea_id, i]));
    const ctx = {now, phase, ideasById, limits: src.limits || {}, test: false, thinShown: typeof o.thinShown === 'function' ? o.thinShown : null,
      quoteFeed: m.quote_feed || null, quoteLimit: m.config?.quote_stale_seconds ?? null, indices: src.indices || null, sessionDays: src.sessionDays || null};   // T-826: Insight's quote feed state (one shared cause for "no quote")
    const rows = [];
    const trackerDown = m.active == null && Boolean(src.monitor);
    // T-612 (Q2 / Q4): open positions only; a closed (or closing) leg leaves the desk for Personal trades
    (m.active || []).filter(r => !r.closing).forEach(r => rows.push(positionRow(r, now, phase)));
    // Part 9 (owner 4 Nov 2026: "never mix test records into live screens"): with TEST data on, the idea lanes hold only
    // the run's (SIMULATED) rows: today's live waiting, ended and watch-only ideas stay off them (your open trades and their
    // CRITICAL alerts stay, so a stop is never hidden by TEST)
    if (!o.test) (m.waiting || []).forEach(w => rows.push(waitingRow(w, ideasById)));
    // T-1563: held cards with their family's backtest values; T-2128: every card with the body's shared market-wide facts
    const q = o.test ? src.testQueue : joinBacktestFamilies(joinSharedFacts(m)).queue;
    const tctx = {...ctx, test: Boolean(o.test)};
    const seen = new Set();
    // T-1356: queue.notices = the server's APPROACHING cards (one card per idea; listed under Waiting for entry by ideaRow)
    const newest = newestEntryPerIdea([[q?.items], [q?.blocked], [q?.hard_to_exit], [q?.held], [q?.notices]].flatMap(([l]) => l || []));
    for (const [list, kind] of [[q?.items, 'pending'], [q?.blocked, 'blocked'], [q?.hard_to_exit, 'blocked'], [q?.held, 'held'], [q?.notices, 'pending']]) {
      for (const item of list || []) {
        if (queueKind(item) !== 'entry' || seen.has(item.event_id)) continue;
        const ideaId = item.payload?.idea_id;
        // T-856 (owner 16 Oct: CGPOWER OCT 850 CE twice in "To decide · one row per idea"): the server keeps every
        // pending event of an idea (IDEA 13:50 and ACTIVATED 14:00 both PENDING); the desk shows the idea once, on its
        // newest event (the one an approval acts on); the older one is counted on that row
        if (ideaId && newest.has(ideaId) && newest.get(ideaId).item.event_id !== item.event_id) continue;
        seen.add(item.event_id);
        const row = ideaRow(item, kind, tctx);
        // T-1356: the server lists an idea's other queue events on its one card (earlier_events)
        const older = (ideaId && newest.has(ideaId) ? newest.get(ideaId).older : 0) + (Array.isArray(item.earlier_events) ? item.earlier_events.length : 0);
        if (older) { row.olderEvents = older; const more = ` · +${older} earlier event${older === 1 ? '' : 's'}`; row.sub += more; if (row.line2) row.line2 += more; }
        rows.push(row);
      }
    }
    // T-1348 / T-863: Waiting for entry never repeats a contract or an idea that has a row above (or a notice row there)
    const taken = new Set();
    rows.forEach(r => { if (r.symbol) taken.add(String(r.symbol)); if (r.ideaId) taken.add(`idea:${r.ideaId}`); });
    const ended = o.test ? [] : endedRows({monitor: m, history: src.history, ideas: src.ideas, rows}, now);
    ended.forEach(r => { if (r.ideaId) taken.add(`idea:${r.ideaId}`); });   // an idea that ended is not waiting for its entry
    rows.push(...entryWaitRows({queueWatch: q?.watch, ideas: o.test ? [] : src.ideas, taken}, tctx), ...ended);
    const reviewRows = watchingRows({picks: src.picks, observed: src.observed}, tctx);   // Desk › Watching
    // T-870 / T-872: every idea row carries its family's basis and measured edge (new optional field; display only).
    // Waiting / paper / ended rows carry it when their family is known.
    for (const row of rows) {
      if (!['idea', 'waiting', 'approaching', 'ended'].includes(row.kind)) continue;
      const {family, underlying} = rowFamily(row, ideasById);
      if (row.kind === 'idea' || family) row.familyEvidence = familyEvidence(family, src.familyEvidence, underlying);
    }
    markConflicts([...rows, ...reviewRows]);   // T-493: a pick or observed signal still flags a conflicting idea
    // Review › Your closed trades still reads the closed legs (desk-v2 closedRows); they are never desk rows (T-612 Q4)
    const closedLegs = closedRows(m);
    const floodOn = Boolean(m.alerts_policy?.enabled && m.alert_stats?.flood);
    const groups = groupAlerts(m.alerts || [], m.alerts_policy?.group_window_seconds || m.config?.dedupe_seconds, {flood: floodOn});
    const loose = attachAlerts([...rows, ...closedLegs], groups);
    for (const row of rows) {
      if (row.alerts.some(g => needsYou(g, isAcked(g))) && row.lane !== 'ended') {
        row.tier = row.alerts.filter(g => !isAcked(g)).reduce((t, g) => (TIER_RANK[g.tier] > TIER_RANK[t] ? g.tier : t), row.tier || 'info');
      }
      row.snoozed = row.alerts.some(g => g.tier === 'action' && isSnoozed(g.id));
    }
    for (const row of closedLegs) {   // Teaching pattern 5 (Review › Your closed trades): a closed trade with a broken rule says so
      const rv = closedReview(row, src, {now});
      row.review = {broken: rv.broken.length, unchecked: rv.unchecked.length};
      if (rv.broken.length) row.chip = {text: 'RULES BROKEN', tone: 'act'};
    }
    // T-1348 (owner 22 Oct ~15:00: "remove unwanted filters"): no desk tabs, segment chips or tier filter; every lane
    // holds all of its rows (the daily cap and the "+N more (older)" line of To decide stay)
    const lanes = LANES.map(def => {
      const all = orderLane(def.id, rows.filter(r => sectionOf(r) === def.id));
      let more = 0, visible = all, capped = [];
      if (def.id === 'decide') {
        // R-101 daily cap: today's new approvable ideas past the cap fold into one line; the server's queue_visible_max
        // folds the older approvable ones behind "+N more (older)". Waiting and ended cards are never capped.
        const appr = all.filter(r => r.lane === 'approve');
        const over = new Set(o.test ? [] : capFold(appr, o.alertCap, now).capped.map(r => r.key));
        capped = appr.filter(r => over.has(r.key));
        let shownAppr = appr.filter(r => !over.has(r.key));
        const cap = Number(m.alerts_policy?.queue_visible_max);
        if (m.alerts_policy?.enabled && cap > 0 && shownAppr.length > cap && !o.showAll) {
          const keep = new Set(shownAppr.slice().sort(byNewest).slice(0, cap).map(r => r.key));
          more = shownAppr.length - cap; shownAppr = shownAppr.filter(r => keep.has(r.key));
        }
        const showA = new Set(shownAppr.map(r => r.key));
        capped.forEach(r => { r.capped = true; });
        visible = all.filter(r => r.lane !== 'approve' || showA.has(r.key));
        if (o.capOpen) visible = visible.concat(capped);   // R-101: the capped ideas open at the bottom
      }
      // T-612.4: the ended ideas counted by label ("5 lapsed · 3 rejected · 2 stopped"), the Ideas section's results line
      const labelCounts = def.id === 'done' ? endedCounts(all) : null;
      let empty = def.empty, title = def.title;
      // T-2431: with nothing Ready to take, the line says why: today's setups counted by what stopped them (the server's
      // one rule, queue.why_none.text; plain words, every segment). Information under the empty list, never a row.
      const whyNone = m.queue && m.queue.why_none && typeof m.queue.why_none.text === 'string' ? m.queue.why_none.text : '';
      // T-2951: the index options' own count after it (the server's queue.why_none.by_lane), so it is never buried
      const lanes = m.queue && m.queue.why_none && m.queue.why_none.by_lane;
      const idxLane = lanes && typeof lanes === 'object' ? lanes.INDEX_OPTION : null;
      const indexWhy = !lanes || typeof lanes !== 'object' ? '' : idxLane && typeof idxLane.text === 'string' ? ` Index options: ${idxLane.text}.` : ' Index options: no setups today yet.';
      if (def.id === 'decide' && !o.test && whyNone) empty = `${NOTHING_READY} ${whyNone}${indexWhy}`;
      if (def.id === 'active' && trackerDown) empty = `Positions UNKNOWN: Trade Tracker unavailable (${m.active_reason || 'no reason given'}). Never read this as "no positions".`;
      // T-2689 (2 Nov 2026: 99 of 104 activations bullish): the book's direction count under Ready ("Book today: 99 bullish / 5 bearish")
      const book = def.id === 'decide' && !o.test && m.queue && m.queue.book && typeof m.queue.book.text === 'string' ? `Book ${m.queue.book.text}` : '';
      // T-2688 (owner 2 Nov 2026 night): which idea types are proven on paper (the server's queue.proven_types.text);
      // every other type's cards are watch only
      const proven = def.id === 'decide' && !o.test && m.queue && m.queue.proven_types && typeof m.queue.proven_types.text === 'string' ? m.queue.proven_types.text : '';
      const note = book || proven ? [def.note, book, proven].filter(Boolean).join(' · ') : def.note;
      // T-3035 (live 6 Nov: the whole proof rule three times, once per asset section): the face says a few words per
      // section (proofShort); the full sentence (proofRule) sits one hover or press away; the book count is drawn once
      const provenList = proven && Array.isArray(m.queue.proven_types.proven) ? m.queue.proven_types.proven : [];
      const proofShort = !proven ? '' : provenList.length ? `${provenList.length} verified`
        : /: unknown/.test(proven) ? 'Proof record not readable' : 'None verified';
      if ((def.id === 'decide' || def.id === 'watch') && phase.id === 'pre') empty = 'Ideas start after the opening window.';
      if ((def.id === 'decide' || def.id === 'watch') && !src.monitor) empty = 'Approval queue unavailable. No approval status is inferred.';
      if (def.id === 'decide' && capped.length && !visible.length) empty = 'Every idea today is past your daily cap: see the line below.';
      // before the first /monitor answer nothing is known: "Loading…", never "No open trades" (8 Oct, framed desk)
      if (o.loading && !src.monitor) empty = 'Loading… (waiting for the first ideas service answer; nothing is inferred)';
      // T-1341 / T-1357: a folded footer section's head still says how many and when the newest came
      const newestAt = def.footer ? Math.max(0, ...all.map(r => r.sortAt || 0)) : 0;
      if (newestAt > 0) title = `${def.title} · newest ${istClock(new Date(newestAt).toISOString())}`;
      const summary = labelCounts && labelCounts.text ? `Ended today: ${labelCounts.text}` : '';
      // rehearsal 9 Oct: TEST data is a 4.5 MB replay queue (15-20 s); the lane says so instead of "Nothing to approve"
      if (def.id === 'watch' && o.test) {   // T-2111: TEST rows are never Ready to take
        if (o.testLoading) empty = 'Loading the Test-a-day run…';
        else if (o.testError) empty = `TEST data unavailable: ${o.testError}. Nothing is inferred.`;
        // T-1946: no finished run to show: why (useDeskTest testNoRun: the last run's failure in words) and how to start one
        else if (!src.testQueue) { empty = o.testNoRun || 'No finished Test-a-day run yet. To start one: Backtest › Test a day, pick a recorded day and press Run this day.'; title = `${def.title} · no finished Test-a-day run`; }
        // Part 9: an empty instant says why (no idea yet and when the first came, or all decided), with the run's day
        else if (!src.testQueue.day) empty = o.testEmpty || `TEST DATA · ${provenanceLabel('TEST DATA', 'market')} · no TEST rows in this run at this time. Move the TEST time.`;
        const tq = src.testQueue;
        if (tq?.day && !tq.today) title = `${def.title} · TEST of ${dayLabel(tq.day)} (latest replay; none today)`;
        else if (tq?.day) title = `${def.title} · TEST of today`;
      }
      // T-459 (alert-flow D11): the Done lane reads the newest 200 inbox rows; say so when that limit is reached
      const histRows = Array.isArray(src.history) ? src.history : (Array.isArray(src.history?.items) ? src.history.items : []);
      const historyCapped = def.id === 'done' && histRows.length >= 200;
      const assetTotals = Object.fromEntries(ASSET_SECTIONS.map(s => [s.id, all.filter(r => assetOf(r) === s.id).length]));   // T-2009
      return {...def, note, book, proofShort, proofRule: proven, title, summary, rows: byAssetOrder(visible), assetTotals, total: all.length, more, empty, capped: capped.length, labelCounts, historyCapped,
        toDecide: def.id === 'decide' ? all.filter(r => r.lane === 'approve' && r.approvable).length : 0,
        cappedEvents: capped.map(r => r.src?.event_id).filter(Boolean)};
    });
    // T-612.3 SAFETY (expert review 1.3): the CRITICAL set is built from the alert groups themselves, never from a lane. One
    // entry per row carrying an unacknowledged CRITICAL group (any lane: an Active idea-linked or personal position) plus one
    // per CRITICAL group that sits on no desk row (its position closed or is not tracked): fails closed, so a stop alert on
    // a position you hold (or held) still raises the banner, the tab-title count and stays until acknowledged.
    const critical = [];
    for (const r of rows) { const g = r.alerts.find(x => x.tier === 'critical' && !isAcked(x)); if (g) critical.push({key: r.key, row: r, group: g}); }
    for (const r of closedLegs) { const g = r.alerts.find(x => x.tier === 'critical' && !isAcked(x)); if (g) critical.push({key: `crit:${g.id}`, row: null, group: g, closed: r}); }
    for (const g of loose) if (g.tier === 'critical' && !isAcked(g)) critical.push({key: `crit:${g.id}`, row: null, group: g});
    const criticalRows = critical.filter(c => c.row).map(c => c.row);
    const flood = floodOn ? {threshold: m.alert_stats?.flood_threshold ?? m.alerts_policy?.flood_threshold ?? null,
      windowMinutes: m.alert_stats?.window_minutes ?? m.alerts_policy?.window_minutes ?? null, current: m.alert_stats?.current_window ?? null,
      groups: floodGroups(rows, loose, isAcked)} : null;
    // T-758 (live 17 Oct 00:40): a previous trading day's ACTION alert on no row is history (Review -> Alert history), not
    // open on the new day. CRITICAL is unchanged (T-612.3 SAFETY: stays until acknowledged, its banner shows the date).
    const today = istDay(new Date(now).toISOString());
    const looseOpen = loose.filter(g => !isAcked(g) && (g.tier === 'critical' || (g.tier === 'action' && istDay(g.latest.event_at || '') === today)));
    // 8 Oct (live): INFO alerts make no sound and no banner; v1 listed them in the feed, v2 had no trace of them. Counted here
    // (on rows or not) so the desk can say how many there are and point to Review -> Alert history.
    const infoGroups = groups.filter(g => g.tier === 'info');
    const infoAlerts = {groups: infoGroups.length, events: infoGroups.reduce((n, g) => n + g.count, 0), loose: loose.filter(g => g.tier === 'info').length};
    // byKey also finds the Desk › Watching rows (plan, picks, observed): no lane lists them
    return {lanes, rows, mySignals: m.alert_stats?.my_signals || null, byKey: new Map([...reviewRows, ...rows].map(r => [r.key, r])), phase, loose, looseOpen, criticalRows, critical, closedRows: closedLegs, trackerDown, flood, infoAlerts, now,
      reviewRows};
  }
  // R-101 (user 6 Oct) per-user daily cap, GET /api/ideas/ui-prefs/alert-cap: the first `cap` new ideas of today
  // (earliest first) stay rows; later ones fold into "+N more today (cap reached)" at the bottom of To decide. TEST rows
  // never count. Own-trade alerts are never capped: they live on Active rows, never in this lane. No cap = no fold.
  function capFold(rows, cap, now) {
    const n = Number(cap);
    if (!Number.isInteger(n) || n <= 0) return {visible: rows, capped: []};
    const today = istDay(new Date(num(now) ? now : Date.now()).toISOString());
    const eligible = rows.filter(r => r.kind === 'idea' && !r.test && r.sortAt > 0 && istDay(new Date(r.sortAt).toISOString()) === today)
      .sort((a, b) => a.sortAt - b.sortAt || String(a.key).localeCompare(String(b.key)));
    const over = new Set(eligible.slice(n).map(r => r.key));
    return {visible: rows.filter(r => !over.has(r.key)), capped: rows.filter(r => over.has(r.key))};
  }
  // Flood mode: unacknowledged ACTION alerts across the desk, one entry per type (CRITICAL is never grouped or hidden).
  function floodGroups(rows, loose, isAcked) {
    const by = new Map();
    const add = (g, key) => {
      if (g.tier !== 'action' || isAcked(g)) return;
      const type = String(g.latest.event_type || 'ALERT');
      const b = by.get(type) || {type, events: 0, keys: new Set(), firstKey: null};
      b.events += g.count;
      if (key) { b.keys.add(key); if (!b.firstKey) b.firstKey = key; }
      by.set(type, b);
    };
    rows.forEach(r => r.alerts.forEach(g => add(g, r.key)));
    (loose || []).forEach(g => add(g, null));
    return [...by.values()].sort((a, b) => b.events - a.events || a.type.localeCompare(b.type))
      .map(b => ({type: b.type, events: b.events, rows: b.keys.size, firstKey: b.firstKey}));
  }

  // ── strip facts (trader review 3 and 7) ─────────────────────────────────────────────────────────────────────────────
  // T-589: after the close an old age is the last value of the session, not a fault: the Kite and Insight pills read
  // 'closed' in the neutral tone (as positionRow does for an old quote); an error stays red at any time.
  const marketClosed = phase => Boolean(phase && phase.id === 'closed');
  // ── after the close: "what happened, what to learn" (Teaching pattern 5; Main.dc.html D1 / D3) ──────────────────────
  // T-1525: the rule checks (KEPT / BROKEN / N/A / UNAVAILABLE) are the Tracker's (closed_today item `review`, built once
  // in trade_tracker/personal_trades.py closed_rule_review) and rendered by F.reviewLines; this page judges no rule.
  // The fact lines around them (result, exit and the alert that came before it) come from the same endpoints as before.
  // Inputs (all optional): src.monitor (closed_today, alerts), src.seen (Map position key -> the last /monitor active[]
  // row this page saw while the trade was open: link, idea), src.ideas (/ideas: event times), src.alertHistory.
  const HHMM_RE = /^\d{2}:\d{2}$/;
  const EXIT_RE = /(STOP_HIT|TRAILING_STOP_HIT|TARGET_\d+_HIT|TARGET_HIT|TIME_EXIT|EXPIRY_EXIT|PLAN_EXIT)/;
  function closedReview(row, src, opts) {
    const c = row.src || {}, s = src || {}, o = opts || {};
    const m = s.monitor || {};
    const seen = s.seen && typeof s.seen.get === 'function' ? (s.seen.get(String(c.key)) || null) : null;
    const sign = String(c.side || seen?.side || 'BUY').toUpperCase() === 'SELL' ? -1 : 1;
    const entry = num(c.avg_price) ? c.avg_price : null, exit = num(c.exit_price) ? c.exit_price : null;
    const opened = c.opened_at || seen?.opened_at || null, closedAt = c.closed_at || null;
    const lines = [];
    // what happened
    const pts = num(entry) && num(exit) ? (exit - entry) * sign : null;
    lines.push(kv('Result', `${num(c.pnl) ? sentenceMoney(c.pnl, {sign: true}) : '—'} gross (your fills)${num(pts) ? ` · ${signedNumber(pts)} pts` : ''}`
      + `${num(c.net_since_entry) ? ` · ${sentenceMoney(c.net_since_entry, {sign: true})} net` : ''}`, num(c.pnl) ? (c.pnl >= 0 ? 'up' : 'down') : ''));
    const sym = c.tradingsymbol || seen?.tradingsymbol || null;
    const closeTs = tsOf(closedAt) || Infinity;
    const exitAlerts = [...(s.alertHistory || []), ...(m.alerts || [])]
      .filter(a => sym && (a.tradingsymbol === sym) && EXIT_RE.test(String(a.event_type || '')) && tsOf(a.event_at) <= closeTs + 60000)
      .concat((seen?.alerts || []).filter(a => EXIT_RE.test(String(a.type || '')) && tsOf(a.at) <= closeTs + 60000).map(a => ({event_type: a.type, event_at: a.at, price: a.price})))
      .sort((a, b) => tsOf(b.event_at) - tsOf(a.event_at));
    const ex = exitAlerts[0] || null;
    lines.push(kv('Exit', `${num(exit) ? price(exit) : '—'} at ${istClock(closedAt)}${ex ? ` · after ${words(ex.event_type).toLowerCase()} (${istClock(ex.event_at)})` : ' · no exit alert recorded before the close'}`));
    // alert time vs the fill (linked trades only)
    const idea = seen?.idea || null;
    const ideaId = seen?.link?.idea_id || idea?.idea_id || null;
    if (!ideaId) lines.push(kv('Alert vs your entry', 'no alert: personal trade'));
    else {
      const full = (s.ideas || []).find(i => i.idea_id === ideaId);
      const ev = (full?.events || []).find(e => ['ACTIVATED', 'NEW_IDEA'].includes(e.type)) || (full?.events || [])[0] || null;
      const lag = ev && opened ? Math.round((tsOf(opened) - tsOf(ev.at)) / 60000) : null;
      lines.push(kv('Alert vs your entry', ev ? `alert ${istClock(ev.at)} · your fill ${istClock(opened)}${num(lag) ? ` (${lag >= 0 ? '+' : '−'}${Math.abs(lag)} min)` : ''}` : 'UNAVAILABLE: the idea\'s alert time is not in the /ideas data this page has'));
    }
    // the rules: the Tracker's review, rendered
    const rv = F.reviewLines(c.review);
    lines.push(...rv.lines);
    return {lines, broken: rv.broken, unchecked: rv.unchecked, toLearn: rv.toLearn, badge: rv.badge, available: rv.available,
      seen: Boolean(seen), note: 'From your own rules and fills (the Tracker\'s rule review), not advice.', now: o.now};
  }
  const kv = (k, v, tone) => ({k, v, tone: tone || ''});
  // "lapsed: lapsed: end of session" -> "lapsed: end of session"
  function decisionNote(item) {
    const st = words(item?.status || '').toLowerCase();
    let note = String(item?.decision_note || '').trim();
    while (st && note.toLowerCase().startsWith(`${st}:`)) note = note.slice(st.length + 1).trim();
    return note ? `${st}: ${note}` : st;
  }
  const ageText = (seconds, now = deskNow ?? Date.now()) => num(seconds) ? F.ageLabel(seconds, now) : 'age unknown';
  // desk-model.js caseSteps sets the same clock as buildDesk (T-802)
  function setDeskNow(now) { deskNow = now; }
  const api = Object.freeze({stamp, paperOnlyOf, SETTINGS, LANES, SECTION_OF, sectionOf, deskVerdict, WATCH_ONLY, verdictText, ASSET_SECTIONS, assetOf, assetSections, FOLDED_BY_DEFAULT, FOLDED_ON_PHONE, tierOfAlert, RETIRED_ALERT_TYPES,
    SERVICE_ALERT_KINDS, serviceKindOf, groupAlerts, rText, premiumFacts,
    hardToExitLine, levelsOfItem, displayName, phaseOf, expiryFacts, positionPriceWord,
    PAST_SL, pastStopBeforeEntry, premiumLine, toEntryText, backtestHoldLine, backtestFigures, pastResults, watchingRows, entryWaitRows, REASON_TEXT, notAlertedReason,
    ideaStage, endedCounts, closedRows, orderLane, OPTION_SYM, FUTURE_SYM, sellMarked, ideaSideOf,
    INDEX_SPOT_NAMES, INDEX_EXCHANGE, UNDERLYING_ALIAS, indexRoot, newestEntryPerIdea, VERDICT_WORDS,
    familyEvidence, joinBacktestFamilies, joinSharedFacts, decidedEntriesToday, buildDesk, capFold, floodGroups, marketClosed,
    MONITORING, HHMM_RE, closedReview, kv, decisionNote, ageText, setDeskNow, ideaTimeLabel, indexQuoteOf});
  module.exports = api;
})();
