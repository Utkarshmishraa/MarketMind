"use strict";
// T-389.12 Review view of desk v2 (docs/designs/T-389-orchestrator-desk-redesign.md sections 4 and 16). Desk | Review in the
// strip switches to it. Everything the old layout offers outside the desk lanes lives here, built on the EXISTING endpoints
// and panels: session outcomes, your closed trades (what happened, what to learn), alert history + CSV, day replay, TEST
// runs, paper ideas, scanner, markets (manual watch), diagnostics and operations. A section is built when first opened and
// its sources poll only while it is shown (shared desk-poll.js keys, so a source another panel already polls costs nothing).
// Charts open only on demand. Decision support only: nothing here approves, orders or hides anything. Server text is
// written with textContent only. Loaded after desk-v2.js; it does nothing unless desk v2 calls show().
(function (root) {
  const F = (typeof module !== 'undefined' && module.exports) ? require('./desk-format.js') : root.MIA_FMT;
  function paperLedgerHref(referrer, location) {
    try {
      const app = new URL(String(referrer));
      if (app.protocol === 'http:' || app.protocol === 'https:') return `${app.origin}/paper-ledger`;
    } catch { /* stand-alone Desk has no app referrer; the same-origin route is the safe fallback */ }
    if (location && /^(localhost|127\.0\.0\.1|\[::1\]|::1)$/i.test(location.hostname || '')) return `${location.protocol}//${location.hostname}:3000/paper-ledger`;
    return '/paper-ledger';
  }
  const SECTIONS = Object.freeze([
    {id: 'summary', title: "Today's summary", blurb: 'From 15:45 IST: alerts, gate failures and duplicates, paper outcomes by rank tier, your trades and advisory rules broken. Read-only; nothing is sent outside the app.'},
    {id: 'outcomes', title: 'Results by day', blurb: 'Every idea MIA triggered on a day and how it ended: entry to exit time, how long, the best move, why it ended, and a link to the moment (paper, 1 lot, after costs where known).'},
    {id: 'quiet', title: 'Why no alert', blurb: 'Per idea family: ideas found, alerts that reached you, what held the rest back and the backtest gate. Read-only.'},
    {id: 'closed', title: 'Your closed trades', blurb: 'What happened and what to learn, from your own fills and rules. Not advice.'},
    {id: 'dayreview', title: 'Your day vs MIA', blurb: "Evening review: your trades (wins, losses, net after costs, weak entries, flips) next to MIA's paper ideas the same day. Facts, not advice; MIA's figures are simulated (paper)."},
    {id: 'flaws', title: 'Alert flaws & tuning', blurb: 'Nightly alert review: which flaws MIA\'s alerts had this week (wick entries, premium-only triggers, levels out of scale, repeats, late entries or exits, chased fills) and how those alerts ended on paper. Review labels only: nothing changes a rule until you approve a change.'},
    {id: 'alerts', title: 'Alert history', blurb: 'Every alert today, including grouped, capped and snoozed ones. CSV for study.'},
    {id: 'replay', title: 'Day replay', blurb: 'NIFTY day replay from Kite candles against the recorded decisions. The chart opens when you load a session.'},
    {id: 'test', title: 'TEST runs', blurb: 'Historical replay of recorded sessions: TEST data, never forwarded, never approvable.'},
    {id: 'watching', title: 'Watching', blurb: "Today's plan, the daily-scan picks and the signal engine's observed signals (moved off the Desk, T-1348). Watch only: nothing here is an entry or approvable."},
    {id: 'paper', title: 'Paper ideas', blurb: 'MIA\'s recorded rule ideas (paper), the watchlist and the daily scan. Not your trades.'},
    {id: 'scanner', title: 'Scanner', blurb: 'Rising / falling stocks and price-action tags; per-stock indicators. UNPROVEN, watch only, not alerts.'},
    {id: 'markets', title: 'Markets (watch)', blurb: 'Manual watch charts for an index, a stock or a listed contract. Watching is never approval.'},
    {id: 'diagnostics', title: 'Diagnostics', blurb: 'Signal engine and the decision audit trail (the NIFTY engine\'s recorded cycles). The NIFTY context itself is the NIFTY side card.'},
    {id: 'operations', title: 'Operations', blurb: 'Release readiness, service health, after-close batches and service performance.'},
    {id: 'map', title: 'Where things moved', blurb: 'Every part of the old layout and its place in desk v2.'},
  ]);
  // Old layout -> the Desk. `where` is a Review section id or 'desk' (list, case file, KPI strip, state lines, ? menu) or
  // 'shell' (the web app's header, Market & status panel and Alert box, T-1401: the Desk lives only inside the web shell).
  const MAP = Object.freeze([
    ['Brand "Orchestrator" and the two-row top bar', 'shell', 'the web app header (Desk page); tab title "Orchestrator desk"'],
    ['Tabs Triggered / Markets / Replay / Evidence / Operations', 'desk', 'Desk | Review switch on the list column\'s tools line'],
    ['NIFTY, BANKNIFTY, session mode, IST clock', 'shell', 'Market & status panel (NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP, India VIX, session and time left); clock in the header'],
    ['Refresh button, refreshed-ago, countdown', 'shell', 'the header Refresh (it re-reads the Desk) and its refreshed time on hover'],
    ['Risk meter (loss / trades)', 'shell', 'Market & status panel: open risk at the stops (GET /risk-day); no P&L and no personal budget on the desk'],
    ['Provider badges Zerodha / Insight', 'shell', 'Market & status panel: Kite · Data age'],
    ['SHADOW mode badge', 'shell', 'Market & status panel: SHADOW'],
    ['Learn menu, Learn mode, tour, discipline sheet', 'desk', '? menu (Learn mode, Take the tour, glossary); discipline facts in steps 4 and 6'],
    ['Sound, density, Alerts/day cap', 'desk', 'sound: the header; density: the header ? menu; Alerts/day: the Desk ? sheet'],
    ['Demo / SIMULATED banner', 'desk', 'one state line over the case card, hatched'],
    ['Stale-price banner', 'desk', 'one amber state line over the case card; step 6 "as of"'],
    ['Trade monitor heading, segment F&O / Stocks', 'desk', 'list header segment F&O | Stocks | All'],
    ['Live / Test data toggle', 'desk', 'Live | TEST data on the list column\'s tools line'],
    ['Active trades table (name, side, qty, LTP, P&L, stop, T1, verdict, last alert)', 'desk', 'My trades (open positions; no P&L on the desk, T-612) + case file box 6'],
    ['Closed today', 'desk', 'Review › Your closed trades (closed trades left the desk, T-612)'],
    ['Approved, waiting (I took this / Skip)', 'desk', 'Decide now, phase TRACKED · BUY NOW; step 6'],
    ['Approval queue rows, chips, Blocked, Held, show more', 'desk', 'Ready to take (chips; "+N more (older)"), Take with care (hard to exit, backtest says this loses: approve with a written reason), Watch only (T-1580)'],
    ['Approval card (quote, sizing, gate, backtest, Insight, reasons, invalidation, notification text, override)', 'desk', 'case header and steps 2-5; side card market context'],
    ['TEST backlog in the queue', 'desk', 'TEST data mode (hatched rows, never approvable)'],
    ['Queue history (decided today)', 'desk', 'Finished (was Done today), folded under the list (label, time and reason; T-612.4) and its KPI'],
    ['Early-exit warning text', 'desk', 'steps 1 and 6'],
    ['Alerts feed rows, info summary, Ack, snooze menu', 'desk', 'row marks, "this row\'s events", Info filter; Acknowledge / Snooze in step 1; a, s keys'],
    ['Acknowledge all', 'desk', 'Shift+A (ACTION only; CRITICAL one by one)'],
    ['Flood-mode note and grouping', 'desk', 'one state line over the case card; its list opens in the drawer (ACTION grouped by type)'],
    ['"N more alerts today (cap reached)" line', 'desk', 'Decide now: "+N more today (cap reached)"'],
    ['Alert load meter', 'desk', 'tools line: Alerts AMBER / RED (green says nothing)'],
    ['Chart dock', 'desk', 'chart overlay on demand (F / Open chart)'],
    ['Game plan (pre-market plan)', 'watching', 'Today\'s plan (T-1348: off the Desk)'],
    ['Today\'s picks', 'watching', 'picks (5 fixed slots)'],
    ['Observed signals', 'watching', 'observed signals'],
    ['Desk stage chips, desk tabs, tier filter (T-1348)', 'desk', 'removed: the KPI strip (Open trades, Decide now, Waiting for entry, Losses in a row, NIFTY side, Done today); today\'s alert counts in the Decide now drawer'],
    ['Desk Watchlist cards and Options to watch (T-1348)', 'desk', 'Decide now (trigger set, approvable) and Waiting for entry (watching, approaching)'],
    ['Ended: earlier days (T-1348)', 'outcomes', 'Results by day (date picker)'],
    ['Your decision on an idea of an earlier day (approved, rejected, lapsed)', 'alerts', 'Alert history: every alert of that day with its decision (and the CSV)'],
    ['Market context (Insight)', 'desk', 'case file side card'],
    ['Session outcomes panel', 'outcomes', 'date picker, totals, by family, failures by reason, rows with detail'],
    ['Alert history + Download CSV', 'alerts', 'same table and the same CSV export'],
    ['Replay tab: NIFTY day replay, timeframe, slider, Download report', 'replay', 'the same panel; loads on your click only'],
    ['Run test replay and the replay report', 'test', 'Run, report, then TEST data on the desk'],
    ['MIA ideas (paper): live, history, Untracked, Short stock ideas, sector / cap chips', 'paper', 'tables with the same toggles; chart on demand'],
    ['Watchlist & pending setups, daily-scan approaching', 'paper', 'pending and daily-scan lists'],
    ['Scanner + indicators', 'scanner', 'rising / falling lists, filters, indicators on click'],
    ['Markets tab: watch controls, sample charts, option-alert workspace, personal and related charts', 'markets', 'the same panel; charts on your click only'],
    ['Signal engine strip + "Signals today"', 'diagnostics', 'engine health and today\'s signals with their conditions'],
    ['Evidence tab: regime, direction, technical snapshot, breadth, trade setup', 'diagnostics', 'the same cards'],
    ['Decision audit trail', 'diagnostics', 'the same table'],
    ['Session testing & alert release (release readiness)', 'operations', 'the same panel'],
    ['Service health bar', 'operations', 'the same chips'],
    ['Service performance, after-close batch health, Run performance batch, recent records', 'operations', 'the same panel and button'],
  ]);
  // ── Closed-trade review from the Tracker's closed-leg record (8 Oct 2026: the card said UNAVAILABLE for fields the
  // record carries). Pure: rec = one item of GET /personal/closed (Tracker personal positions, fills basis); opts =
  // {plan: plan_exit block, planReason, candles: 1-minute candles [{time, open, high, low, close}] | null,
  // candlesReason, rules: {openFrom, lastEntry}, seen: the /monitor row this page saw while open, now}. A field that is
  // really missing says UNAVAILABLE with the specific reason. Formulas from docs/designs/T-400-risk-and-sizing.md 5.5.
  const MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  const r2 = v => Math.round((v + Math.sign(v) * 1e-9) * 100) / 100;   // 262.725 -> 262.73 (binary-safe half up)
  const fix = (v, d = 2) => r2(v).toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d});
  const px = v => (isNum(v) ? fix(v) : '—');
  const rupees = v => (isNum(v) ? `₹${fix(Math.abs(v))}` : '—');
  const sRupees = v => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${fix(Math.abs(v))}` : '—');
  const sNum = (v, d = 2) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${fix(Math.abs(v), d)}` : '—');
  const tsOf = v => { const t = Date.parse(v || ''); return Number.isNaN(t) ? null : t; };
  const istHm = ms => (isNum(ms) ? F.hhmm(ms) : '—');
  const istDayHm = ms => (isNum(ms) ? F.stampAt(ms) : '—');
  const hm = iso => istHm(tsOf(iso));
  // "NIFTY 13 OCT 22550 PE (weekly)": NSE / Kite naming. Weekly vs monthly from the Kite tradingsymbol (weekly
  // NIFTY26O13..., monthly NIFTY26OCT...); Kite web's "13th w" shorthand also means weekly.
  function contractName(c) {
    const r = c || {}, sym = String(r.tradingsymbol || '');
    const und = r.underlying || (/^([A-Z&-]+?)\d/.exec(sym) || [])[1] || null;
    const rest = und && sym.startsWith(und) ? sym.slice(und.length) : '';
    const cycle = /^\d{2}[1-9OND]\d{2}\d/.test(rest) ? 'weekly' : new RegExp(`^\\d{2}(${MONTHS.join('|')})`).test(rest) ? 'monthly'
      : /\d+(st|nd|rd|th) w\b/.test(String(r.display_name || r.name || '')) ? 'weekly' : null;
    const exp = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(r.expiry || ''));
    const type = String(r.option_type || '').toUpperCase();
    if (und && exp && isNum(r.strike) && (type === 'CE' || type === 'PE')) {
      const strike = Number.isInteger(r.strike) ? String(r.strike) : String(r.strike);
      return `${und} ${Number(exp[3])} ${MONTHS[Number(exp[2]) - 1]} ${strike} ${type}${cycle ? ` (${cycle})` : ''}`;
    }
    const kite = /^(\S+) (\d+)(?:st|nd|rd|th) w ([A-Z]{3}) (.+)$/.exec(String(r.display_name || r.name || ''));
    if (kite) return `${kite[1]} ${kite[2]} ${kite[3]} ${kite[4]} (weekly)`;
    return r.display_name || r.name || sym || '—';
  }
  const EXIT_EVENTS = /^(STOP_HIT|TRAILING_STOP_HIT|TARGET_(\d+)_HIT|TARGET_HIT|TIME_EXIT|EXPIRY_EXIT|PLAN_EXIT)$/;
  function closedTrackerReview(rec, opts) {
    const c = rec || {}, o = opts || {}, lv = c.levels || {};
    const U = why => `UNAVAILABLE: ${why}`;
    const sign = String(c.side || 'BUY').toUpperCase() === 'SELL' ? -1 : 1;
    const qty = isNum(c.quantity) ? Math.abs(c.quantity) : null;
    const lot = isNum(c.lot_size) && c.lot_size > 0 ? c.lot_size : null;
    const avg = isNum(c.avg_price) ? c.avg_price : null, exit = isNum(c.exit_price) ? c.exit_price : null;
    const first = isNum(c.anchor_entry) ? c.anchor_entry : null;
    const plan = c.user_plan && typeof c.user_plan === 'object' ? c.user_plan : null;
    const ownStop = plan ? (isNum(plan.initial_stop) ? plan.initial_stop : isNum(plan.stop) ? plan.stop : null) : null;
    const ruleStop = isNum(lv.stop) ? lv.stop : null;
    // R is measured from the stop recorded first: your own if you set one in MarketMind, else the MIA rule stop
    const stop0 = isNum(ownStop) ? ownStop : ruleStop;
    const stopBasis = isNum(ownStop) ? `your own stop, set ${hm(plan.initial_set_at || plan.set_at)} in MarketMind${isNum(ruleStop) ? `; MIA rule stop at entry ${px(ruleStop)}` : ''}`
      : 'MIA rule stop at entry, not your own stop — you set none in MarketMind';
    const stopEnd = isNum(plan?.stop) ? plan.stop : isNum(lv.current_stop) ? lv.current_stop : stop0;
    const events = Array.isArray(c.events) ? c.events : [];
    const adds = events.filter(e => e.type === 'POSITION_ADDED');
    const openedMs = tsOf(c.opened_at), closedMs = tsOf(c.closed_at);
    // T-647 (T-620, D-04): gross, charges and net of the leg are READ from the Tracker's per-leg P&L contract
    // (TRACKER_PNL_CONTRACT_V1: trade_tracker/fills_basis.py pnl_contract, passed through by /personal/closed). The card
    // never derives one figure from another (the old gross − closed-trade net arithmetic gave a carried leg a second
    // charges figure). A figure the contract leaves null, or a record without the contract, stays UNAVAILABLE with its reason.
    const hasContract = !!c.pnl_contract;
    const pnlWhy = f => {
      const r = c[`${f}_reason`];
      if (typeof r === 'string' && r.trim()) return r.trim();
      return hasContract ? `the P&L contract gives no ${f.replace(/_/g, ' ')} and no reason` : 'the Tracker record carries no P&L contract (T-620); figure unknown';
    };
    const fig = f => (hasContract && isNum(c[f]) ? c[f] : null);
    const gross = fig('gross_since_entry'), charges = fig('charges_since_entry'), net = fig('net_since_entry');
    const lines = [], broken = [], kept = [], unchecked = [];
    const kv = (k, v, tone) => lines.push({k, v, tone: tone || ''});
    const rule = (name, label, status, text) => {
      (status === 'broken' ? broken : status === 'kept' ? kept : unchecked).push(name);
      kv(label, status === 'unavailable' ? U(text) : text, status === 'broken' ? 'crit' : status === 'kept' ? 'ok' : '');
    };
    const name = contractName(c);
    const lotsText = isNum(qty) && lot ? (Number.isInteger(qty / lot) ? ` = ${qty / lot} lot${qty / lot === 1 ? '' : 's'} of ${lot}` : ` (lot ${lot}; not a whole number of lots)`) : '';
    kv('Contract', `${name} · ${c.side || '—'} ${isNum(qty) ? qty : '—'} qty${lotsText} · tradingsymbol ${c.tradingsymbol || '—'}`);
    // what happened: gross, charges, net
    const contractTag = `Tracker P&L contract (${hasContract ? c.pnl_contract : 'missing'}), since entry`;
    const chargesText = isNum(charges) ? `${rupees(charges)} charges` : `charges ${U(pnlWhy('charges_since_entry'))}`;
    kv('Result', `${isNum(gross) ? sRupees(gross) : U(pnlWhy('gross_since_entry'))} gross (your fills, FIFO)`
      + (isNum(net) ? ` − ${chargesText} = ${sRupees(net)} net · ${contractTag}`
        : `${isNum(charges) ? ` − ${chargesText}` : ''} · net ${U(pnlWhy('net_since_entry'))} · ${contractTag}`),
    isNum(net) ? (net >= 0 ? 'up' : 'down') : isNum(gross) ? (gross >= 0 ? 'up' : 'down') : '');
    if (hasContract) {
      kv('P&L basis', `gross: ${c.gross_since_entry_basis || '—'} · charges: ${c.charges_source || '—'}${c.charges_since_entry_basis ? ` (${c.charges_since_entry_basis})` : ''} · net: ${c.net_since_entry_basis || '—'}`);
    }
    // trade R (T-400 5.5): risk per unit from the entry the stop was set from
    const base = isNum(ownStop) ? (isNum(plan.entry_at_set) ? plan.entry_at_set : first ?? avg) : first ?? avg;
    const baseLabel = isNum(ownStop) ? (isNum(plan.entry_at_set) ? 'entry when you set your stop' : 'first entry') : isNum(first) ? 'first entry' : 'average entry (first entry not recorded)';
    const riskPts = isNum(base) && isNum(stop0) ? (base - stop0) * sign : null;
    let tradeR = null, rNet = null;
    if (!isNum(stop0)) kv('Trade R', `trade R ${U('the Tracker record carries no stop at entry (levels.stop) and you set none')}`);
    else if (!isNum(base)) kv('Trade R', `trade R ${U('no entry price in the Tracker record')}`);
    else if (!(riskPts > 0)) kv('Trade R', `trade R ${U(`the stop at entry ${px(stop0)} is not on the loss side of the ${baseLabel} ${px(base)}`)}`);
    else if (!isNum(qty) || !isNum(gross)) kv('Trade R', `trade R ${U(!isNum(qty) ? 'no quantity in the Tracker record' : `no gross P&L: ${pnlWhy('gross_since_entry')}`)}`);
    else {
      const risk = riskPts * qty;
      tradeR = gross / risk; rNet = isNum(net) ? net / risk : null;
      const addText = adds.length ? ` With ${adds.length} add${adds.length === 1 ? '' : 's'} (average entry ${px(avg)}), the risk per unit stays measured from the ${baseLabel} the stop was set from and applies to the whole quantity ${qty}; MIA's levels stay anchored to that entry (adds never move the stop).` : '';
      kv('Trade R', `R-multiple ${sNum(tradeR)} gross${isNum(rNet) ? ` · ${sNum(rNet)} net` : ' · net UNAVAILABLE (charges unknown)'}. Formula (T-400 5.5): risk per unit = ${baseLabel} ${px(base)} − stop at entry ${px(stop0)} = ${px(riskPts)}; `
        + `trade risk = ${px(riskPts)} × ${qty} qty = ${rupees(risk)}; R = result ÷ trade risk (${sRupees(gross)} gross${isNum(net) ? `, ${sRupees(net)} net` : ''}).${addText}`,
        tradeR >= 0 ? 'up' : 'down');   // T-887: no "budget unit" line (no personal 1R, T-882)
    }
    // entries (fills basis): first entry and each add, with the R-multiple at the add
    if (openedMs) {
      const parts = [`first entry ${px(first ?? avg)} at ${istHm(openedMs)}${c.opened_at_basis === 'FIRST_FILL' ? ' (first fill)' : c.opened_at_basis ? ` (${String(c.opened_at_basis).toLowerCase().replace(/_/g, ' ')})` : ''}`];
      adds.forEach(e => parts.push(`add ${px(e.price)} at ${hm(e.at)}${isNum(e.price) && riskPts > 0 ? ` (R-multiple ${sNum((e.price - base) * sign / riskPts)} at the add)` : ''}`));
      const down = adds.filter(e => isNum(e.price) && isNum(first) && (e.price - first) * sign < 0).length;
      kv('Entries', `${parts.join(' · ')} · average ${px(avg)}${down ? ` · ${down} of ${adds.length} add${adds.length === 1 ? '' : 's'} below the first entry (averaging down)` : ''}`);
    }
    // exit, and the plan event it followed
    const exitEv = events.filter(e => EXIT_EVENTS.test(String(e.type || '')) && closedMs && tsOf(e.at) <= closedMs + 60000).sort((a, b) => tsOf(b.at) - tsOf(a.at));
    const evText = e => { const m = /^TARGET_(\d+)_HIT$/.exec(e.type); const t = m ? (lv.targets || [])[Number(m[1]) - 1] : null;
      return `${m ? `target ${m[1]}${isNum(t) ? ` (${px(t)})` : ''} hit` : String(e.type).toLowerCase().replace(/_/g, ' ')} at ${hm(e.at)}${isNum(e.price) ? ` (traded ${px(e.price)})` : ''}`; };
    kv('Exit', `${px(exit)} at ${istHm(closedMs)}${c.exit_price_basis === 'FILLS_AVERAGE_EXIT' ? ' (average of your exit fills)' : ''}`
      + (exitEv.length ? ` · after ${evText(exitEv[0])}${exitEv.slice(1).length ? `; earlier ${exitEv.slice(1).map(evText).join('; ')}` : ''}` : ' · no stop, target or time event recorded before the close'));
    // excursions and after the exit, from 1-minute candles
    const CANDLE_NOTE = 'from 1-minute candles (high/low), approximate';
    const bars = Array.isArray(o.candles) ? o.candles.filter(b => b && isNum(b.time) && isNum(b.high) && isNum(b.low)) : null;
    const minute = ms => Math.floor(ms / 60000) * 60;   // epoch s of the minute's open
    let mae = null, mfe = null;
    if (!bars) kv('MAE / MFE', U(o.candlesReason || '1-minute candles were not read'));
    else if (!openedMs || !closedMs) kv('MAE / MFE', U('the Tracker record has no entry or exit time'));
    else {
      const inTrade = bars.filter(b => b.time >= minute(openedMs) && b.time <= minute(closedMs));
      const span = bars.length ? `${istDayHm(bars[0].time * 1000)} to ${istDayHm(bars.at(-1).time * 1000)}` : 'none';
      if (!inTrade.length || bars[0].time > minute(openedMs)) kv('MAE / MFE', U(`the 1-minute candles returned (${span}) do not cover the trade ${istHm(openedMs)}–${istHm(closedMs)}`));
      else if (!isNum(avg)) kv('MAE / MFE', U('no average entry in the Tracker record'));
      else {
        const lo = inTrade.reduce((a, b) => (b.low < a.low ? b : a)), hi = inTrade.reduce((a, b) => (b.high > a.high ? b : a));
        const worst = sign > 0 ? lo : hi, best = sign > 0 ? hi : lo;
        const wp = sign > 0 ? worst.low : worst.high, bp = sign > 0 ? best.high : best.low;
        mae = (wp - avg) * sign; mfe = (bp - avg) * sign;
        const inR = v => (riskPts > 0 ? ` = ${sNum(v / riskPts)} R-multiple` : '');
        kv('MAE / MFE', `worst ${px(wp)} at ${istHm(worst.time * 1000)} (${sNum(mae)} pts vs your average ${px(avg)}${inR(mae)}) · best ${px(bp)} at ${istHm(best.time * 1000)} (${sNum(mfe)} pts${inR(mfe)}) · ${CANDLE_NOTE}; the first and last minute include prices just before your entry and after your exit`);
      }
    }
    if (!bars) kv('After your exit', U(o.candlesReason || '1-minute candles were not read'));
    else if (!closedMs || !isNum(exit)) kv('After your exit', U('the Tracker record has no exit time or price'));
    else {
      const endMs = closedMs + 30 * 60000;
      const after = bars.filter(b => b.time > minute(closedMs) && b.time < endMs / 1000);
      if (!after.length) kv('After your exit', U(bars.length && bars.at(-1).time <= minute(closedMs) ? `no closed 1-minute candle after ${istHm(closedMs)} yet` : `the 1-minute candles returned do not cover ${istHm(closedMs)}–${istHm(endMs)}`));
      else {
        const hi = after.reduce((a, b) => (b.high > a.high ? b : a)), lo = after.reduce((a, b) => (b.low < a.low ? b : a)), last = after.at(-1);
        const mins = Math.round((last.time + 60 - minute(closedMs) - 60) / 60);
        const best = sign > 0 ? hi.high : lo.low, move = (best - exit) * sign;
        kv('After your exit', `next ${mins} min (${istHm((minute(closedMs) + 60) * 1000)}–${istHm((last.time + 60) * 1000)}): high ${px(hi.high)} at ${istHm(hi.time * 1000)}, low ${px(lo.low)} at ${istHm(lo.time * 1000)}, last close ${px(last.close)} · `
          + `best price vs your exit ${px(exit)}: ${sNum(move)} pts${isNum(qty) ? ` (${sRupees(move * qty)} at ${qty} qty)` : ''} · ${CANDLE_NOTE}${mins < 30 ? `; only ${mins} of 30 min so far` : ''}`);
      }
    }
    // the rules
    if (isNum(stop0)) rule('stop at entry', 'Stop set at entry', 'kept', `${px(stop0)} · ${stopBasis}`);
    else rule('stop at entry', 'Stop set at entry', 'unavailable', `the Tracker record carries no stop (MIA levels ${String(lv.status || 'not recorded').toLowerCase()}) and you set none`);
    const tIn = openedMs && c.opened_at_basis !== 'CARRIED_FROM_EARLIER_SESSION' ? istHm(openedMs) : null;
    const rl = o.rules || {};
    if (!tIn) rule('entry window', 'Entry inside the window', 'unavailable', 'no entry time today (carried from an earlier session)');
    else if (!rl.lastEntry) rule('entry window', 'Entry before the last-entry time', 'unavailable', `entry ${tIn}; the last-entry limit is not in today's risk-gate checks`);
    else { const ok = tIn < rl.lastEntry && (!rl.openFrom || tIn >= rl.openFrom); rule('entry window', `Entry before ${rl.lastEntry}`, ok ? 'kept' : 'broken', `${ok ? 'yes' : 'no'} · ${tIn} (risk gate last_entry_time: the spot freezes at the continuous close)`); }   // T-874
    const idea = o.seen?.idea || null;
    if (!idea || !isNum(idea.entry)) kv('Chase limit', 'N/A: personal trade, no MIA entry to compare');
    else if (!isNum(rl.chase) || !isNum(first ?? avg)) rule('chase limit', 'Chase limit', 'unavailable', 'the chase limit is not in today\'s risk-gate checks');
    else { const pct = ((first ?? avg) - idea.entry) / idea.entry * 100 * sign; rule('chase limit', `Entry vs chase limit ${rl.chase}%`, pct > rl.chase ? 'broken' : 'kept', `${sNum(pct, 1)}% vs idea entry ${px(idea.entry)} · ${pct > rl.chase ? 'broken' : 'within'}`); }
    let slip = null;
    if (!isNum(exit)) rule('stop', 'Exit at the stop', 'unavailable', 'no exit price in the Tracker record');
    else if (!isNum(stopEnd)) rule('stop', 'Exit at the stop', 'unavailable', 'no stop in the Tracker record and you set none');
    else {
      const past = (stopEnd - exit) * sign;
      const which = isNum(plan?.stop) ? 'your stop' : stopEnd !== stop0 ? `the MIA trailing stop ${px(stopEnd)} (${px(stop0)} at entry)` : `the stop ${px(stopEnd)}`;
      if (past > 0) {
        slip = {pts: past, rupees: isNum(qty) ? past * qty : null, r: riskPts > 0 ? past / riskPts : null};
        rule('stop', 'Exit at the stop', 'broken', `${px(past)} pts past ${which}${isNum(slip.rupees) ? ` = ${rupees(slip.rupees)}` : ''}${isNum(slip.r) ? ` = ${slip.r.toFixed(2)} trade R` : ''}`);
      } else rule('stop', 'Exit at the stop', 'kept', `no · exit ${px(exit)} ${sign > 0 ? 'above' : 'below'} ${which} in force at the exit`);
    }
    const pe = o.plan && /^\d{2}:\d{2}$/.test(String(o.plan.last_exit_ist || '')) ? o.plan.last_exit_ist : null;
    if (!closedMs) rule('plan exit', 'Exit before the plan exit', 'unavailable', 'no close time in the Tracker record');
    else if (!pe) rule('plan exit', 'Exit before the plan exit', 'unavailable', o.plan?.reason || o.planReason || 'the plan exit time (exit-time settings) was not served');
    else { const ok = istHm(closedMs) <= pe; rule('plan exit', `Exit before the plan exit ${pe}`, ok ? 'kept' : 'broken', `${ok ? 'yes' : 'no'} · ${istHm(closedMs)} (${o.plan.source || 'early_exit.yaml time_stop.last_exit_ist'})`); }
    kv('Alert vs your entry', idea ? 'linked MIA idea: see the case file on the desk' : 'no MIA alert: personal trade');
    kv('Rules broken', broken.length ? broken.join(', ') : `none${unchecked.length ? ` (${unchecked.length} not checked: UNAVAILABLE)` : ''}`, broken.length ? 'crit' : '');
    const toLearn = broken.length
      ? `${broken.length === 1 ? 'One rule' : `${broken.length} rules`} broken: ${broken.join(' and ')}.${slip && isNum(slip.r) ? ` The slip past the stop cost ${slip.r.toFixed(2)} trade R.` : ''}`
      : unchecked.length ? `Nothing broken among the ${kept.length} rule${kept.length === 1 ? '' : 's'} that could be checked; ${unchecked.length} could not be checked (UNAVAILABLE).` : 'Nothing broken.';
    kv('To learn', toLearn, broken.length ? 'act' : '');
    const badge = broken.length ? {text: 'RULES BROKEN', tone: 'act'} : unchecked.length ? {text: 'PARTLY CHECKED', tone: 'mute'} : {text: 'RULES KEPT', tone: 'info'};
    return {name, tradingsymbol: c.tradingsymbol || null, lines, broken, kept, unchecked, toLearn, badge, slip, tradeR, rNet, gross, net, charges, mae, mfe, stop0: isNum(stop0) ? stop0 : null,
      note: 'From your own fills, the Tracker record and your rules; not advice.'};
  }
  // T-558 (review 9 Oct F5): the row's R / ₹ are the ACTUAL result at the idea's own exit; "if booked at T1" is a separate,
  // labelled COUNTERFACTUAL line, never mixed into what happened. Pure (tested in tests/test_t558_outcomes_honest.js).
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const sgn = (v, d, u) => (fin(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: d, maximumFractionDigits: d})}${u || ''}` : '—');
  const outcomeExitLines = r => {
    const out = [];
    if (r.exit_reason) out.push({k: 'Exit (actual)', v: `${r.exit_reason} · ${sgn(r.r_multiple, 2, ' R')}${fin(r.net_rupees_1_lot) ? ` · ₹ ${sgn(r.net_rupees_1_lot, 0)} after costs` : ''}`});
    else if (r.outcome === 'T1_BEFORE_STOP') out.push({k: 'Exit (actual)', v: 'still open after T1 (stop at cost, nothing booked yet)'});
    const ee = r.exit_efficiency;   // T-824: RESEARCH, never a gate
    if (ee && fin(ee.value)) out.push({k: 'Exit efficiency (research)', v: `${Math.round(ee.value * 100)}% of the best ${sgn(ee.best_r, 2, ' R')} kept (net ${sgn(ee.net_r, 2, ' R')} after costs) · RESEARCH`});
    else if (ee && ee.reason && !fin(ee.value)) out.push({k: 'Exit efficiency (research)', v: `not computable: ${ee.reason}`});
    if (r.outcome === 'T1_BEFORE_STOP' && fin(r.counterfactual_t1_exit_r)) {
      out.push({k: 'If booked at T1 (counterfactual)', v: `${sgn(r.counterfactual_t1_exit_r, 2, ' R')}${fin(r.counterfactual_t1_exit_net_rupees_1_lot) ? ` · ₹ ${sgn(r.counterfactual_t1_exit_net_rupees_1_lot, 0)} after costs` : ''} · COUNTERFACTUAL, not what the idea did`, tone: 'act'});
    }
    return out;
  };
  const counterfactualSummary = s => {
    const cf = s?.counterfactual_t1_exit || {}, act = s?.realised_r || {};
    const lines = [{k: 'Actual R (sum)', v: fin(act.sum) ? `${sgn(act.sum, 2, ' R')} over ${act.n} closed` : '—'}];
    if (fin(cf.r_sum)) lines.push({k: 'If every T1 had been booked (counterfactual)', v: `${sgn(cf.r_sum, 2, ' R')} over ${cf.n}${fin(cf.net_rupees_1_lot) ? ` · ₹ ${sgn(cf.net_rupees_1_lot, 0)} 1 lot after costs` : ''} · COUNTERFACTUAL, not part of the totals above`, tone: 'act'});
    const ee = s?.exit_efficiency;   // T-824: RESEARCH, with n; no number below the sample floor
    if (ee) lines.push({k: 'Exit efficiency (research)', v: fin(ee.median) ? `median ${Math.round(ee.median * 100)}% of the best move kept · n ${ee.n} · RESEARCH` : `${ee.state} · RESEARCH`});
    if (s?.t1_then_trailed_at_cost) lines.push({k: 'T1 then trailed at cost', v: `${s.t1_then_trailed_at_cost} idea(s) touched T1 and closed at about entry: nothing is booked at T1`});
    return lines;
  };
  // T-560 (review 9 Oct F9): "observed hit rate (n)" for the signal engine's OBSERVE-mode signals, from the bar outcomes the
  // Orchestrator records after the time exit (GET /observed-signals observed_hit_rate). Always with n; UNPROVEN, no costs.
  const pct = v => `${Math.round(v * 100)}%`;
  const observedHitRateLines = view => {
    const h = view?.observed_hit_rate;
    if (!h) return [{k: 'Observed hit rate', v: 'not available in this build', tone: 'act'}];
    const fmt = b => (b && b.n ? `${pct(b.rate)} (n=${b.n}: ${b.hit_1r} 1R first · ${b.stops} stop · ${b.time_exits} time exit${fin(b.mean_r_at_1r) ? ` · mean ${sgn(b.mean_r_at_1r, 2, ' R')}` : ''})${b.note ? ` · ${b.note}` : ''}` : 'no outcome recorded yet (n=0)');
    const pending = (view.signals || []).filter(s => !s.outcome && s.outcome_reason).map(s => s.outcome_reason);
    const why = [...new Set(pending)];
    return [{k: 'Observed hit rate, all sessions', v: fmt(h.all_sessions)},
      {k: `Observed hit rate, ${view.session || 'session'}`, v: `${fmt(h.session)}${why.length ? ` · ${pending.length} without an outcome yet (${why.join(', ').toLowerCase().replace(/_/g, ' ')})` : ''}`},
      {k: 'Basis', v: `${h.basis || ''}`.trim() || 'UNPROVEN · watch only', tone: 'act'}];
  };
  const paperIdeaTime = (idea, F) => {
    const events = Array.isArray(idea?.events) ? idea.events : [];
    const state = String(idea?.status || '').toUpperCase();
    const fired = events.find(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
    if (fired || state === 'ACTIVE') {
      const at = fired?.at || idea?.entry_at;
      return at ? `Triggered ${F.stamp(at)} IST` : 'Triggered · time unavailable';
    }
    const stateEvent = state === 'APPROACHING'
      ? [...events].reverse().find(e => e.type === 'APPROACHING')
      : ['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(state)
        ? [...events].reverse().find(e => ['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(e.type))
        : events.find(e => e.type === 'IDEA');
    const at = stateEvent?.at || (state === 'APPROACHING' ? idea?.approaching_at : null) ||
      (['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(state) ? idea?.first_seen || idea?.created_at : null);
    const label = state === 'APPROACHING' ? 'Approaching' : ['WATCH', 'WATCH_ONLY', 'WATCHLIST', 'PLAN'].includes(state) ? 'Watching' : 'Trigger set';
    return at ? `${label} ${F.stamp(at)} IST` : `${label} · time unavailable`;
  };
  // T-1059 (owner 19 Oct, from the friend's audit ledger) / T-1062: where a row's moment opens. An index option: Insight
  // Price vs OI on that day and strike, the entry minute pinned; anything else: the Charts page at the entry, with the
  // idea's levels only when they are prices of that chart (a stock idea, not an option premium). Pure (tested).
  const INDEX_ROOTS = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
  const finite = v => typeof v === 'number' && Number.isFinite(v);   // num() is defined after the test export below
  function momentHref(r) {
    const at = r && (r.entry_at || r.triggered_at);
    const t = Date.parse(String(at || '').replace(' ', 'T'));
    if (!r || !r.symbol || !Number.isFinite(t)) return null;
    const option = Boolean(r.tradingsymbol && r.tradingsymbol !== r.symbol);
    const ist = new Date(t + 19800000).toISOString();
    if (option && INDEX_ROOTS.has(r.symbol) && r.strike != null) {
      return `/market-insight?${new URLSearchParams({view: 'pvo', index: r.symbol, date: ist.slice(0, 10), strike: `${Number(r.strike)}${r.option_type || ''}`, at: ist.slice(11, 16)})}`;
    }
    const q = new URLSearchParams({symbol: r.symbol, kind: INDEX_ROOTS.has(r.symbol) ? 'index' : 'stock', at: new Date(t).toISOString(), replay: 'entry'});
    if (!option) [['entry', r.entry], ['stop', r.stop], ['t1', (r.targets || [])[0]]].forEach(([k, v]) => { if (finite(v)) q.set(k, String(v)); });
    return `/chart?${q}`;
  }
  // "09:30 → 11:00 · 1 h 30 min": the entry and exit times and how long the idea ran (null pieces left out)
  function spanText(r, F) {
    const a = r.entry_at || r.triggered_at, b = r.exit_at || r.outcome_at;
    const mins = finite(r.minutes_to_outcome) ? r.minutes_to_outcome : (a && b ? (Date.parse(String(b).replace(' ', 'T')) - Date.parse(String(a).replace(' ', 'T'))) / 60000 : null);
    const dur = finite(mins) && mins >= 0 ? (mins >= 60 ? `${Math.floor(mins / 60)} h ${Math.round(mins % 60)} min` : `${Math.round(mins)} min`) : null;
    return [a ? F.hhmm(a) : null, b ? `→ ${F.hhmm(b)}` : '→ still open', dur].filter(Boolean).join(' ');
  }
  // ── T-1601: the Review sections as pure views, one builder for both Desks (the BUILDERS below draw them with
  // renderBlocks; the React Desk's ReviewDrawer draws the same blocks). A view is {status, blocks}; a block is one of
  //   {t: 'h3' | 'note' | 'empty' | 'banner', text}   {t: 'kv', rows: [{k, v, tone}]}   {t: 'list', items: [text]}
  //   {t: 'table', headers, rows: [[cell]]}   {t: 'details', summary: [cell], blocks}   {t: 'fold', summary, items: [details]}
  //   {t: 'cards', items: [{title, tag: [text, tone], blocks}]}   {t: 'cols', items: [{blocks}]}
  // and a cell is a string, {text, strong, num} | {tag, tone} | {href, text} | {select: rowKey, text} | {action, text}.
  // Every testid the old Review carried rides on the block (`testid`, `kind`). Words only from the service and the model.
  const sRupeesV = v => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${fix(Math.abs(v))}` : '—');
  const cnt = v => (isNum(v) ? String(v) : '—');
  function summaryView(sm, today) {
    if (!sm || !sm.available) return {status: sm ? sm.text : '', blocks: []};
    const b = [{t: 'h3', text: 'Alerts today'}];
    if (sm.alerts.unavailable) b.push({t: 'empty', text: sm.alerts.unavailable});
    else {
      b.push({t: 'table', headers: ['Segment', 'Alerted', 'Failed a gate (kept for review)', 'Duplicates', 'Held back'],
        rows: [...sm.alerts.segments.map(r => [r.segment === 'FNO' ? 'F&O' : 'Stocks', r.alerted, r.gateFailed, r.duplicates, r.heldBack]),
          ['Total', sm.alerts.total.alerted, sm.alerts.total.gateFailed, sm.alerts.total.duplicates, sm.alerts.total.heldBack]]});
      b.push({t: 'note', text: sm.alerts.note});
    }
    b.push({t: 'h3', text: `Paper ideas by rank tier (${sm.paper.label})`});
    if (sm.paper.unavailable) b.push({t: 'empty', text: sm.paper.unavailable});
    else b.push({t: 'table', headers: ['Tier', 'Ideas', 'Entered', 'T1 hit', 'Stop hit', 'Open', 'Time exit', 'Gross ₹ 1 lot'],
      rows: sm.paper.tiers.map(t => [t.title, t.ideas, t.entered, t.t1, t.stop, t.open, t.timeExit, t.gross === null ? '—' : `${sRupeesV(t.gross)}${t.grossMissing ? ` (${t.grossMissing} without a figure)` : ''}`])});
    b.push({t: 'note', text: `${sm.paper.rankNote} ${sm.paper.basis}`});
    b.push({t: 'h3', text: 'Your trades today (Trade Tracker, from your Kite fills)'});
    if (sm.mine.unavailable) b.push({t: 'empty', text: sm.mine.unavailable});
    else {
      const mi = sm.mine;
      b.push({t: 'kv', rows: [{k: 'Counting basis', v: mi.basis ? mi.basis.text : '—'},
        {k: 'Entries today', v: cnt(mi.entries)}, {k: 'Completed legs', v: cnt(mi.completed)}, {k: 'Open legs', v: cnt(mi.openLegs)},
        {k: 'Wins / losses', v: `${cnt(mi.wins)} / ${cnt(mi.losses)} (${mi.basis ? mi.basis.winsBasis : 'completed legs'})`},
        {k: 'Carried legs closed today', v: mi.basis && mi.basis.carried !== null ? (mi.basis.carriedNames.length ? mi.basis.carriedNames.join(', ') : String(mi.basis.carried)) : 'UNKNOWN (no closed-leg records)'},
        {k: 'Gross (completed legs)', v: sRupeesV(mi.gross)}, {k: 'Charges', v: isNum(mi.charges) ? `₹${mi.charges.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : '—'},
        {k: 'Net (gross − charges)', v: sRupeesV(mi.net), tone: isNum(mi.net) ? (mi.net < 0 ? 'crit' : 'info') : ''}]});
      b.push({t: 'note', text: mi.source});
    }
    b.push({t: 'h3', text: 'Advisory rules broken'});
    // T-887: no "Above 1R" row (no per-trade personal limit exists, T-882)
    b.push({t: 'kv', rows: [{k: 'Late entries', v: sm.rules.late.text}, {k: 'Over the trades-per-day limit', v: sm.rules.overLimit.text}]});
    b.push({t: 'note', text: sm.rules.note});
    return {status: `Today's summary · ${today} · from ${sm.from} IST · read-only, nothing is sent outside the app.`, blocks: b};
  }

  // Results by day (GET /session-outcomes?date=)
  const OUTCOME = {T1_BEFORE_STOP: ['T1 before stop', 'info'], STOP_FIRST: ['Stop first', 'crit'], EXPIRED: ['Expired', 'act'], OPEN: ['Open', 'mute'], NOT_ENTERED: ['Not entered', 'mute']};
  const OUTCOME_INDEX = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
  function outcomesView(d, day) {
    const s = d.summary || {}, k = s.counts || {};
    const signed = (v, dd, u) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('en-IN', {minimumFractionDigits: dd, maximumFractionDigits: dd})}${u || ''}` : '—');
    const ex = Object.entries(s.excluded_from_live || {});
    const b = [];
    if (ex.length) b.push({t: 'banner', kind: 'test', text: `${ex.map(([p, n]) => `${n} ${p}`).join(' · ')} row(s) below are NOT live and are excluded from the totals.`});
    b.push({t: 'kv', rows: [{k: 'Triggered', v: String(k.triggered || 0)}, {k: 'T1 before stop', v: String(k.t1_before_stop || 0)}, {k: 'Stop first', v: String(k.stop_first || 0)},
      {k: 'Expired', v: String(k.expired || 0)}, {k: 'Open', v: String(k.open || 0)}, {k: 'Not entered', v: String(k.not_entered || 0)},
      {k: 'Win rate', v: isNum(s.win_rate) ? `${Math.round(s.win_rate * 100)}%` : '—'},
      {k: 'Net ₹ 1 lot (after costs)', v: isNum(s.net_rupees_1_lot) ? `${signed(s.net_rupees_1_lot, 0)} (known for ${s.rupees_known ?? '?'} of ${k.entered ?? '?'})` : '—'},
      ...counterfactualSummary(s)]});
    const fam = Object.entries(s.by_family || {}), why = Object.entries(s.by_reason || {});
    b.push({t: 'kv', rows: [{k: 'By family', v: fam.length ? fam.map(([f, x]) => `${F.words(f)}: ${x.t1} T1 · ${x.stop_first} stop · ${x.expired} expired · ${x.open} open`).join(' | ') : 'none yet'},
      {k: 'Failures by reason', v: why.length ? why.map(([c, n]) => `${F.words(c)}: ${n}`).join(' · ') : 'none'}]});
    const items = Array.isArray(d.items) ? d.items : [];
    if (!items.length) b.push({t: 'empty', text: 'No ideas triggered on this session.'});
    // owner 19 Oct ("sensible at a glance", live check): the ideas that traded lead in time order; ideas that never
    // reached an entry fold into one line at the end instead of opening the list with dozens of "not entered" rows
    const item = r => {
      const out = OUTCOME[r.outcome] || [F.words(r.outcome), 'mute'];
      const triggeredAt = r.triggered_at || r.entry_at;
      const sum = [{text: triggeredAt ? `Triggered ${F.stamp(triggeredAt)} IST` : 'Triggered · time unavailable', num: true}, {text: r.tradingsymbol || r.symbol || '—', strong: true}, F.words(r.family) || '—',
        {text: r.outcome === 'NOT_ENTERED' ? 'not entered' : spanText(r, F), num: true},
        {text: isNum(r.entry) && r.entry > 0 ? `${F.price(r.entry)} / ${F.price(r.stop)} / ${F.price((r.targets || [])[0])}` : 'levels set at entry', num: true}, {tag: out[0], tone: out[1]}, {text: signed(r.r_multiple, 2, ' R'), num: true},
        {text: isNum(r.net_rupees_1_lot) ? `₹ ${signed(r.net_rupees_1_lot, 0)}` : '₹ —', num: true}];
      if (r.exit_reason && r.outcome === 'T1_BEFORE_STOP') sum.push({tag: r.exit_reason, tone: 'mute'});
      if (isNum(r.mfe_r)) sum.push({text: `best ${signed(r.mfe_r, 2, ' R')}`, num: true});
      const href = momentHref(r);
      if (href) sum.push({href, text: r.tradingsymbol && r.tradingsymbol !== r.symbol && OUTCOME_INDEX.has(r.symbol) ? 'Price vs OI at entry ↗' : 'Chart at entry ↗'});
      if (r.provenance && r.provenance !== 'LIVE') sum.push({tag: r.provenance, tone: 'test'});
      const g = r.gates || {};
      return {t: 'details', summary: sum, blocks: [{t: 'kv', rows: [{k: 'Regime', v: F.words(r.regime_label || r.regime?.market_regime) || 'not recorded'},
        {k: 'Backtest gate', v: g.backtest ? [g.backtest.verdict, g.backtest.code, g.backtest.mode && `(${g.backtest.mode})`].filter(Boolean).join(' ') : 'not recorded'},
        {k: 'Risk gate at entry', v: g.risk ? [g.risk.verdict, (g.risk.failed || []).length ? `failed ${g.risk.failed.join(', ')}` : null].filter(Boolean).join(' · ') : 'not recorded'},
        {k: 'Targets · lot', v: `${(r.targets || []).map(F.price).join(' / ') || '—'} · lot ${isNum(r.lot_size) ? r.lot_size : '—'}`},
        {k: 'Excursion (paper)', v: `best ${signed(r.mfe_r, 2, ' R')} · worst ${signed(r.mae_r, 2, ' R')}`},
        ...outcomeExitLines(r),
        ...(r.failure_code ? [{k: 'Why it failed', v: `${F.words(r.failure_code)}: ${r.failure_reason || ''}`, tone: 'act'}] : []),
        {k: 'Rupees, 1 lot', v: isNum(r.net_rupees_1_lot) ? `gross ${signed(r.gross_rupees_1_lot, 2)} − costs ${F.price(r.costs_rupees_1_lot)} = ${signed(r.net_rupees_1_lot, 2)}` : 'not computable from the stored evidence'}]}]};
    };
    const entered = items.filter(r => r.outcome !== 'NOT_ENTERED'), never = items.filter(r => r.outcome === 'NOT_ENTERED');
    if (items.length) {
      const list = entered.map(item);
      if (never.length) list.push({t: 'fold', testid: 'never-entered', summary: `${never.length} idea${never.length === 1 ? '' : 's'} never reached an entry (no result)`, items: never.map(item)});
      b.push({t: 'rlist', items: list});
    }
    return {status: `Session ${d.session || day} · updated ${F.hhmm(d.as_of)} IST · ${d.note || ''} Decision support · outcome record · not orders.`, blocks: b};
  }
  const outcomesFail = e => (/404/.test(String(e && e.message)) ? 'Session outcomes not available in this build.' : `Could not refresh session outcomes (${(e && e.message) || 'network'}); the last data stays shown.`);

  // Why no alert, per idea family (GET /ideas/why-quiet?session=)
  function quietView(d, day) {
    if (d.state === 'UNAVAILABLE') return {status: null, blocks: [{t: 'empty', text: `Why-no-alert summary unavailable: ${d.reason || 'no reason given'}`}]};
    const gateText = g => (!g ? 'not recorded' : [g.verdict, g.code, g.mode && `(${g.mode})`].filter(Boolean).join(' ') || 'not recorded');
    const rows = Array.isArray(d.families) ? d.families : [];
    return {status: `Session ${d.session || day} · updated ${F.hhmm(d.as_of)} IST · ${d.basis || ''}`,
      blocks: rows.length ? [{t: 'table', testid: 'why-quiet', head: true, headers: ['Idea family', 'Ideas', 'Alerted', 'Held back', 'Backtest gate', 'Why'],
        rowData: rows.map(r => ({family: r.family})), rows: rows.map(r => [F.words(r.family), String(r.ideas || 0), String(r.alerted || 0), String(r.held || 0), r.gate_text || gateText(r.gate), r.verdict || ''])}]
        : [{t: 'empty', text: 'No idea family produced anything on this session yet.'}]};
  }
  const quietFail = e => (/404/.test(String(e && e.message)) ? 'Why-no-alert summary not available in this build.' : `Could not refresh (${(e && e.message) || 'network'}); the last data stays shown.`);

  // Alert flaws & tuning (GET /alert-review/board?weeks=)
  const FLAW_TITLES = {WICK_ACTIVATION: 'Wick entry', PREMIUM_ONLY_TRIGGER: 'Premium-only trigger', LEVELS_OUT_OF_SCALE: 'Levels out of scale',
    RR_FAIL_SHOWN: 'Shown with failed reward:risk', REGIME_UNMAPPED: 'Unknown market regime', LATE: 'Seen late', VERY_OLD_ENTRY: 'Very old entry',
    REPEAT_ALERT: 'Repeat alert', REENTRY_AFTER_STOP: 'Re-entry after stop', STALE_INPUT: 'Stale input', CHASED_FILL: 'Chased fill', EXIT_DETECTED_LATE: 'Exit seen late', EXIT_ILLIQUID: 'Illiquid exit'};
  const FLAW_KIND = {TUNABLE: ['tunable', 'info'], SELECTION: ['which alerts reach you', 'mute'], DEFECT: ['defect to fix', 'act']};
  function flawOutcome(c) {
    if (!c || !c.n) return 'no decided paper outcome yet';
    const counts = `${c.n} decided: ${c.hits} target 1 first · ${c.stops} stop first${c.expired ? ` · ${c.expired} expired` : ''}`;
    if (c.status !== 'OK') return `${counts} — too few for a rate (minimum ${c.min_n})`;
    const pc = v => `${Math.round(v * 100)}%`;
    const ci = Array.isArray(c.hit_rate_ci) ? `, ${Math.round(c.ci_level * 100)}% range ${pc(c.hit_rate_ci[0])}–${pc(c.hit_rate_ci[1])}` : '';
    return `${counts} (${pc(c.hit_rate)}${ci})${c.net_rupees_1_lot == null ? '' : ` · net ${F.signedMoney(c.net_rupees_1_lot)} (1 lot, paper)`}`;
  }
  function flawsView(d) {
    if (d.status !== 'OK') return {status: '', blocks: [{t: 'empty', text: `Not available yet: ${d.reason || 'no alert review stored'}`}]};
    const first = d.sessions[0], last = d.sessions[d.sessions.length - 1];
    const card = x => {
      const kind = FLAW_KIND[x.kind] || [x.kind, 'mute'];
      const checked = x.chains.TAGGED + x.chains.CLEAR;
      const blocks = [{t: 'note', text: x.meaning}, {t: 'kv', rows: [{k: 'Alerts with this flaw', v: `${x.chains.TAGGED} of ${checked} checked`, tone: x.chains.TAGGED ? 'act' : ''},
        {k: 'Could not check', v: String(x.chains.UNAVAILABLE)}, {k: 'Flagged alerts ended (paper)', v: flawOutcome(x.tagged)}, {k: 'Other alerts ended (paper)', v: flawOutcome(x.untagged)}]}];
      if (x.unavailable_reasons.length) blocks.push({t: 'list', kind: 'unavailable', testid: `flaw-${x.tag}-unavailable`, items: x.unavailable_reasons.map(u => `${u.n} × ${u.reason}`)});
      return {testid: `flaw-${x.tag}`, kind: x.kind, title: FLAW_TITLES[x.tag] || F.words(x.tag), tag: kind, blocks};
    };
    const items = d.tags.map(card);
    items.push({testid: 'flaw-candidates', title: 'Tuning candidates', tag: ['not built', 'mute'], blocks: [{t: 'note', text: d.candidates?.note || 'phase 2: not built yet'}]});
    return {status: `${d.label} · ${first === last ? first : `${first} to ${last}`} · ${d.chains} alerts (repeats counted once)`,
      blocks: [{t: 'cards', testid: 'flaw-cards', items}, {t: 'note', text: d.multiple_comparisons}, {t: 'note', text: d.note}]};
  }

  // Alert history (GET /alerts/history?date=): every alert today with how it was shown
  const shownAs = r => [r.shown && 'shown', r.collapsed && 'collapsed', r.capped && 'capped', r.acked && 'acked', r.snoozed && 'snoozed'].filter(Boolean).join(' · ') || 'recorded';
  function alertsView(d, cap) {
    const items = (d && d.items) || [];
    return {capText: `Alerts/day cap: ${cap ? cap : 'no cap'} (change it in the ? menu; your own-trade alerts are never capped)`,
      status: `Today: ${d?.count ?? items.length} · critical ${d?.by_tier?.critical ?? 0} · action ${d?.by_tier?.action ?? 0} · info ${d?.by_tier?.info ?? 0}. Study data: every alert generated today.`,
      blocks: [items.length ? {t: 'table', headers: ['Time', 'Tier', 'Type', 'Symbol', 'Shown as', 'Summary'],
        rows: items.map(r => [F.hhmm(r.event_at), r.tier, F.words(r.event_type).toLowerCase(), r.name || r.tradingsymbol || r.symbol || '—', shownAs(r), r.summary || ''])}
        : {t: 'empty', text: 'No alerts recorded today yet.'}]};
  }
  const alertsCsvHref = (api, day) => `${api}/alerts/history.csv?date=${encodeURIComponent(day)}`;

  // Watching (the Desk model's reviewRows: plan, picks, observed; a name opens that row's case file)
  const WATCH_KIND = {plan: "Today's plan", pick: 'Pick', observed: 'Observed'};
  function watchingView(rows) {
    const list = rows || [];
    if (!list.length) return {blocks: [{t: 'empty', text: 'Nothing on watch: no plan, picks or observed signals today (or their answers have not arrived).'}]};
    return {blocks: [{t: 'table', cls: 'dv-watchtable', headers: ['Kind', 'Name', 'Detail', 'Value', 'State'],
      rows: list.map(r => [WATCH_KIND[r.kind] || r.kind, {select: r.key, text: r.name}, r.sub, r.metric || '—', [r.chip ? r.chip.text : '', ...(r.flags || [])].filter(Boolean).join(' · ')])}]};
  }

  // Paper ideas (GET /ideas, /ideas/top, /ideas/stock-profiles). st = {segment, untracked, shorts, history, ideas, top,
  // profiles: Map, err}; M = the Desk model (displayName, carryFacts); cal = the NSE calendar of the day policy.
  const paperSegment = i => i.segment || (i.kind === 'OPTION' ? 'FNO' : 'STOCK');
  const paperTriggered = i => (i.events || []).some(e => e.type === 'ACTIVATED' || e.type === 'NEW_IDEA');
  const paperShortStock = i => i.kind !== 'OPTION' && String(i.side || '').toUpperCase() === 'SELL';
  const paperIdeasUrl = (api, untracked) => `${api}/ideas?mode=live&limit=400&notified_only=${!untracked}`;
  function paperView(st, M, cal, now) {
    if (st.err && !st.ideas) return {blocks: [{t: 'empty', text: `Paper ideas unavailable (${st.err}).`}], symbols: []};
    if (!st.ideas) return {blocks: [{t: 'empty', text: 'Loading…'}], symbols: []};
    const all = st.ideas.filter(i => paperSegment(i) === st.segment && (st.shorts || !paperShortStock(i)));
    const trig = all.filter(paperTriggered), pend = all.filter(i => !paperTriggered(i));
    const live = trig.filter(i => i.status === 'ACTIVE'), hist = trig.filter(i => i.status !== 'ACTIVE');
    const hiddenShorts = st.ideas.filter(i => paperSegment(i) === st.segment && paperShortStock(i)).length;
    const nameOf = i => M.displayName(i.contract, i.symbol);
    const stock = st.segment === 'STOCK';
    const row = i => {
      const p = st.profiles && st.profiles.get(String(i.symbol || '').toUpperCase());
      return [paperIdeaTime(i, F), nameOf(i), i.kind === 'OPTION' ? 'BUY' : (i.side || '—'), F.words(i.status), `${F.price(i.entry)} / ${F.price(i.stop)} / ${F.price((i.targets || [])[0])}`,
        F.words(i.family) || '—', stock ? `${p?.industry || 'sector —'} · ${p?.cap_bucket ? `${p.cap_bucket} cap` : 'cap bucket unknown'}` : (i.contract_reason || F.words(i.events?.at(-1)?.type) || '—'),
        {action: 'chart', idea: i, name: nameOf(i), text: 'Chart'}];
    };
    const headers = ['Trigger / state time', 'Instrument', 'Side', 'Status', 'Entry / Stop / T1', 'Family', stock ? 'Sector · cap' : 'Last event', ''];
    const b = [{t: 'note', text: 'Recorded ideas, not broker executions and not your trades. UNPROVEN rule matches.'},
      {t: 'h3', text: `Triggered (paper) · ${live.length} open`}, live.length ? {t: 'table', headers, rows: live.map(row)} : {t: 'empty', text: 'No open paper ideas in this segment.'}];
    // 8 Oct 2026 (user: overnight carry allowed): every carried option idea says the gap / weekend risk and trading days to expiry
    const carried = live.map(i => ({i, c: M.carryFacts ? M.carryFacts(i, cal, now) : null})).filter(x => x.c);
    if (carried.length) b.push({t: 'h3', text: `Carried overnight · ${carried.length}`}, {t: 'list', cls: 'dv-carry-list', items: carried.map(({i, c}) => `${nameOf(i)} (opened ${c.openedSession}): ${c.notes.join(' ')}`)});
    if (st.history) b.push({t: 'h3', text: `History (paper) · ${hist.length}`}, hist.length ? {t: 'table', headers, rows: hist.map(row)} : {t: 'empty', text: 'No paper ideas in history.'});
    b.push({t: 'h3', text: `Watchlist & pending (paper) · ${pend.length}`}, pend.length ? {t: 'table', headers, rows: pend.map(row)} : {t: 'empty', text: 'Nothing pending on watch.'});
    const appr = ['buy', 'sell'].flatMap(k => (st.top?.stocks?.[k] || []).filter(r => r.status === 'APPROACHING'));
    if (stock) b.push({t: 'h3', text: `Daily scan: approaching · ${appr.length}${st.top?.scan?.as_of ? ` (scan ${F.stamp(st.top.scan.as_of)})` : ''}`},
      appr.length ? {t: 'table', headers: ['Symbol', 'Side', 'Status', 'Scan time', 'Level', 'Why'], rows: appr.map(r => [r.symbol, r.side || '—', F.words(r.status), r.as_of ? `${F.stamp(r.as_of)} IST` : 'time unavailable', F.price(r.trigger ?? r.level ?? r.entry), (r.reasons || []).slice(0, 2).join(' · ')])}
        : {t: 'empty', text: st.top ? 'No approaching setups in the last daily scan.' : 'Daily scan unavailable.'});
    if (hiddenShorts && !st.shorts) b.push({t: 'note', text: `${hiddenShorts} short (SELL) stock idea(s) hidden: tick "Short stock ideas" to show.`});
    return {blocks: b, symbols: stock ? all.map(i => String(i.symbol || '').toUpperCase()) : []};
  }

  // Scanner (GET /scanner, /indicators/{symbol}): UNPROVEN, watch only
  const SCAN_TAG = {BREAKOUT_PDH: 'Breakout PDH', BREAKDOWN_PDL: 'Breakdown PDL', ORB_UP: 'ORB up', ORB_DOWN: 'ORB down', INSIDE: 'Inside day', GAP_UP: 'Gap up', GAP_DOWN: 'Gap down'};
  const scanTags = r => (Array.isArray(r.tags) ? r.tags : r.tag ? [r.tag] : []);
  const SCAN_FILTERS = Object.freeze([['all', 'All', () => true], ['breakouts', 'Breakouts', r => scanTags(r).some(t => t === 'BREAKOUT_PDH' || t === 'ORB_UP')],
    ['breakdowns', 'Breakdowns', r => scanTags(r).some(t => t === 'BREAKDOWN_PDL' || t === 'ORB_DOWN')], ['gapup', 'Gap up', r => scanTags(r).includes('GAP_UP')], ['gapdown', 'Gap down', r => scanTags(r).includes('GAP_DOWN')]]);
  const SCAN_NOTE = 'UNPROVEN · watch only · not alerts. Rising / falling = change from the previous close; the thresholds are settings not yet tested on past data.';
  const scanPct = (v, d = 2) => (isNum(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(d)}%` : '—');
  function scannerView(data, filter) {
    const test = (SCAN_FILTERS.find(f => f[0] === filter) || SCAN_FILTERS[0])[2];
    const c = data.counts || {};
    const status = data.engine === 'UNREACHABLE' ? 'Signal engine unreachable: no scan is running; nothing below is live.'
      : `${data.stale ? 'STALE · ' : data.session_open === false ? 'MARKET CLOSED · ' : ''}as of ${F.hhmm(data.as_of)} IST · ${data.ticking ?? '—'} of ${data.universe ?? '—'} stocks ticking · rising ${c.rising ?? '—'} · falling ${c.falling ?? '—'} · breakouts ${c.breakout ?? '—'} · breakdowns ${c.breakdown ?? '—'}`;
    const side = key => {
      const rows = (data[key] || []).filter(r => r && r.symbol && test(r));
      return {blocks: [{t: 'h3', text: `${key === 'rising' ? 'Rising' : 'Falling'} · ${rows.length}`}, rows.length ? {t: 'table', headers: ['Symbol', 'LTP', '% chg', 'Gap', 'vs PDH / PDL', 'Tag', 'Rel vol', ''],
        rows: rows.map(r => [r.symbol, F.price(r.ltp), scanPct(r.change_pct), scanPct(r.gap_pct, 1),
          isNum(r.ltp) && isNum(r.pdh) && r.ltp > r.pdh ? `▲ PDH ${scanPct((r.ltp / r.pdh - 1) * 100, 1)}` : isNum(r.ltp) && isNum(r.pdl) && r.ltp < r.pdl ? `▼ PDL ${scanPct((r.ltp / r.pdl - 1) * 100, 1)}` : isNum(r.pdh) ? 'inside range' : '—',
          r.tag ? (SCAN_TAG[r.tag] || F.words(r.tag)) : '—', isNum(r.rel_volume) ? `${r.rel_volume.toFixed(1)}×` : '—', {action: 'indicators', symbol: r.symbol, text: 'Indicators'}])} : {t: 'empty', text: `No ${key} stock matches.`}]};
    };
    const t = data.thresholds;
    return {status, blocks: [{t: 'cols', items: [side('rising'), side('falling')]}],
      note: t ? `Rising ≥ +${t.min_move_pct}% / falling ≤ −${t.min_move_pct}% · strong ≥ ${t.strong_move_pct}% · gap ≥ ${t.gap_min_pct}% · opening range ${t.orb_minutes} min · top ${t.top_n} each side. default settings not yet tested on past data, not alerts.` : ''};
  }
  const scannerFail = e => (/404|501/.test(String(e && e.message)) ? 'Scanner not available in this build.' : `The Orchestrator could not be reached (${e && e.message}); the last data, if any, is not current.`);
  function indicatorsView(d, sym) {
    const tfs = ['5m', '15m', '60m'], rowsDef = [['Close', 'close'], ['EMA 9', 'ema9'], ['EMA 21', 'ema21'], ['EMA 44', 'ema44'], ['EMA 200', 'ema200'], ['RSI 14', 'rsi14'], ['ATR 14', 'atr14'], ['VWAP (session)', 'vwap']];
    const p = d.price || {};
    const rules = ['ce', 'pe'].map(s => { const r = (d.rules || {})[s] || {}; return {k: `${s.toUpperCase()} rule ${r.state ? F.words(r.state) : '—'}`, v: (r.conditions || []).map(c => `${c.ok === true ? '✓' : c.ok === false ? '✗' : '?'} ${c.label || c.id}`).join(' · ') || 'no conditions reported'}; });
    return [{t: 'h3', text: `Indicators · ${d.symbol || sym} · as of ${F.hhmm(d.as_of)} IST`},
      {t: 'kv', rows: [{k: 'LTP · PDC · PDH · PDL', v: `${F.price(p.ltp)} · ${F.price(p.pdc)} · ${F.price(p.pdh)} · ${F.price(p.pdl)}`}, {k: '% chg · gap', v: `${scanPct(p.change_pct)} · ${scanPct(p.gap_pct, 1)}`}, ...rules]},
      {t: 'table', headers: ['', ...tfs.map(tf => ((d.warm || {})[tf] === false ? `${tf} · warming up` : tf))], rows: rowsDef.map(([label, key]) => [label, ...tfs.map(tf => { const v = ((d.tf || {})[tf] || {})[key]; return isNum(v) ? (key === 'rsi14' ? v.toFixed(1) : F.price(v)) : '—'; })])},
      {t: 'note', text: 'Values from closed bars only. Display only: the rule conditions are the signal engine\'s.'}];
  }

  // Diagnostics: the signal engine (GET /signal-engine) and its observed hit rate (GET /observed-signals)
  const ENGINE_DOWN = {health: {status: 'DISABLED', reason: 'ORCHESTRATOR_UNREACHABLE'}};
  const OBSERVED_FAIL = [{k: 'Observed hit rate', v: 'could not be read; the last value stays unknown', tone: 'act'}];
  function engineView(d) {
    const h = d?.health || {}, s = h.signals_today || {}, sig = d?.signals || {};
    const observe = (h.mode || sig.mode) !== 'submit';
    const rows = (sig.signals || []).map(r => ({t: 'details', summary: [`${F.hhmm(r.bar_open)} · ${r.symbol} ${r.side} · ${String(r.status).toUpperCase()} · trigger ${F.price(r.trigger_close)} · invalidation ${F.price(r.invalidation)}`],
      blocks: [{t: 'kv', rows: [...(r.reason ? [{k: 'Reason', v: r.reason}] : []), ...(r.would_be ? [{k: 'If submit were on', v: `${r.would_be.status}${r.would_be.reason ? `: ${r.would_be.reason}` : ''}`}] : []),
        ...(r.conditions || []).map(c => ({k: c.label || c.id, v: `${c.ok === true ? '✓ met' : c.ok === false ? '✗ not met' : '? unknown'}${c.value != null ? ` (value ${c.value}, threshold ${c.threshold})` : ''}`, tone: c.ok === false ? 'crit' : c.ok === true ? 'ok' : 'act'})),
        {k: 'Config · signal', v: `${r.config_hash || '—'} · ${r.signal_id}`}]}]}));
    return [{t: 'kv', rows: [{k: 'Status', v: `${h.status || 'DISABLED'}${h.reason ? ` · ${h.reason}` : ''}`, tone: h.status === 'READY' ? '' : 'act'},
      {k: 'Last tick · symbols', v: `${isNum(h.last_tick_age_s) ? `${h.last_tick_age_s.toFixed(1)} s` : '—'} · ${h.symbols?.ticking ?? 0}/${h.symbols?.subscribed ?? 0}`},
      {k: 'Signals today', v: `${s.observed ?? 0} observed · ${s.submitted ?? 0} submitted · mode ${observe ? 'OBSERVE' : 'SUBMIT'} · ${observe ? 'UNPROVEN · watch only' : 'UNPROVEN · UNCALIBRATED'}`}]},
    ...(rows.length ? rows : [{t: 'empty', text: 'No signals yet today. No alert is better than a false alarm.'}])];
  }

  // Where things moved (the mapping table); `title(where)` names the place
  const mapTitle = id => (id === 'desk' ? 'Desk' : id === 'shell' ? 'Web app shell' : `Review › ${SECTIONS.find(s => s.id === id)?.title || id}`);
  function mapView() {
    return {blocks: [{t: 'table', headers: ['Old layout', 'Desk v2', 'How'], rows: MAP.map(([old, where, how]) => [old, where === 'desk' || where === 'shell' ? mapTitle(where) : {open: where, text: mapTitle(where)}, how])},
      {t: 'note', text: 'The old layout is retired (21 Oct): this table only says where each old panel now lives.'}]};
  }
  // ── T-1607: TEST runs (GET /test-mode, POST /replay/ideas, GET /replay/ideas/report), one view for both Desks ─────────
  const TEST_RUN_TITLE = 'Replays the recorded sessions (TEST data, never forwarded, never approvable), then shows them on the desk';
  const TEST_RUN_TEXT = Object.freeze({running: 'Running the replay…', done: 'Replay finished: TEST data only, never forwarded. Press "Show TEST data on the desk".',
    failed: m => `Replay failed: ${m}`});
  /** t = the /test-mode body (or null) -> {blocks, run: {disabled, title}, show: {disabled, title}, sessions}. */
  function testRunsView(t, readOnly) {
    const gate = F.testGate(t);
    const sessions = (t && t.replay && t.replay.default_sessions) || [];
    const run = {disabled: Boolean(readOnly || !(t && t.enabled) || !(t && t.active)),
      title: readOnly ? 'Read-only here: run it on the desk PC' : !(t && t.enabled) ? 'Test mode is disabled on this machine'
        : !(t && t.active) ? (gate.reason || 'Test mode is not active') : TEST_RUN_TITLE};
    return {blocks: [{t: 'kv', rows: [{k: 'Test mode', v: t ? `${t.enabled ? 'enabled' : 'disabled'}${t.active ? ' · active' : ''} · ${t.label || ''}` : 'UNAVAILABLE (/test-mode not loaded)'},
      {k: 'Sessions', v: sessions.join(', ') || '—'}]}],
      run, show: {disabled: !gate.available, title: gate.available ? '' : gate.reason}, sessions};   // 8 Oct: TEST data never on the desk in session
  }
  /** d = the report body | {missing: true} (404) | {error} -> blocks. */
  function testReportView(d) {
    if (!d) return [];
    if (d.missing) return [{t: 'empty', text: 'No replay report yet. Run the test replay.'}];
    if (d.error) return [{t: 'empty', text: `Replay report unavailable (${d.error}).`}];
    const v = d.validation || {};
    const fmt = o => Object.entries(o || {}).sort(([x], [y]) => x.localeCompare(y)).map(([k, n]) => `${F.words(k).toLowerCase()} ${n}`).join(' · ') || '—';
    const total = Object.values(d.new_ideas_per_session || {}).reduce((x, y) => x + y, 0);
    const ref = d.reference_comparison || [];
    return [{t: 'h3', text: 'Last replay report (TEST DATA)'}, {t: 'kv', rows: [{k: 'Sessions', v: (d.sessions || []).join(', ')}, {k: 'Stocks with data', v: String(d.symbols_with_data ?? '—')},
      {k: 'Ideas', v: String(total)}, {k: 'Reference alerts reproduced', v: `${ref.filter(x => x.reproduced).length} / ${ref.length}`},
      {k: 'Missed triggers', v: String((v.missed_triggers || []).length)}, {k: 'New ideas per session', v: fmt(d.new_ideas_per_session)}, {k: 'Outcomes', v: fmt(d.outcomes)},
      {k: 'Point-in-time problems · duplicates', v: `${(v.point_in_time_and_ordering_problems || []).length} · ${(v.duplicate_ideas || []).length}`}]}];
  }

  // ── T-1607: Day replay (POST /replay/kite), one set of rules for both Desks (replay-view.js and the React Desk) ─────
  const REPLAY_TFS = Object.freeze([[5, '5m'], [15, '15m'], [60, '1h']]);
  const REPLAY_TEXT = Object.freeze({
    start: 'Pick a session date and press "Load session from Kite". The chart opens then (on demand); nothing loads by itself.',
    loading: 'Fetching session from Kite…', noTimeline: 'Replay response is missing its timeline',
    empty: s => `${s} · No closed session candles. Select an earlier session.`,
    emptyBox: s => `No closed session candles for ${s}. Pick an earlier session date.`,
    fail: m => `Kite replay unavailable: ${m}`,
    failBox: m => `No replay chart: the historical candles come from Kite and Kite is not available (${m}). Log in from MIA Settings → Connect Zerodha, then press Load. Recorded sessions can still be reviewed under Triggered → Replay.`,
  });
  /** The weekday before `nowMs` (UTC date), the session the Day replay offers first (YYYY-MM-DD). */
  function replayDefaultDate(nowMs) {
    const d = new Date(nowMs - 86400000);
    while ([0, 6].includes(d.getUTCDay())) d.setUTCDate(d.getUTCDate() - 1);
    return d.toISOString().slice(0, 10);
  }
  /** Bars {time, open, high, low, close} of the timeline up to `pos`, grouped by `minutes` from the 09:15 IST open. */
  function replayBars(timeline, pos, minutes) {
    const rows = (timeline || []).slice(0, Number(pos) + 1), groups = new Map();
    for (const row of rows) {
      const c = row.candle, ts = Date.parse(c.open_time) / 1000;
      const day = Math.floor((ts + 19800) / 86400) * 86400 - 19800, origin = day + 9 * 3600 + 15 * 60;   // NSE opens at 03:45 UTC
      const key = origin + Math.floor((ts - origin) / (minutes * 60)) * minutes * 60;
      const item = groups.get(key);
      if (item) { item.high = Math.max(item.high, c.high); item.low = Math.min(item.low, c.low); item.close = c.close; }
      else groups.set(key, {time: key, open: c.open, high: c.high, low: c.low, close: c.close});
    }
    return [...groups.values()].sort((a, b) => a.time - b.time);
  }
  /** The detail lines under the chart for the timeline row at the replay time. */
  function replayDetail(row) {
    if (!row) return '';
    const bc = row.broader_context || {};
    return `${F.hhmm(row.timestamp)} IST · NIFTY ${row.spot}\n5m ${row.regime} · 15m ${(bc['15m'] && bc['15m'].trend) || 'unavailable'} · 1h ${(bc['60m'] && bc['60m'].trend) || 'unavailable'}\nRecorded: ${(row.recorded_decisions || []).map(d => d.decision).join(', ') || 'none'} · eligibility ${row.trade_eligibility}\nMissing evidence: ${(row.blocks || []).join(', ')}\nHigher timeframe candles are reconstructed through the selected replay time; the last may be partial. Decisions remain based on closed original candles.`;
  }
  const replaySummary = (d, session) => `${session} · ${d.summary.candles_replayed} candles · ${d.summary.recorded_alerts} recorded alerts. Ctrl + scroll to zoom, drag to pan. ${(d.limitations || []).join(' ')}`;

  // ── T-1607: Operations (release readiness, service health, after-close batches, service performance) ──────────────────
  // One view for both Desks; the old Desk copied hidden panels (release-ui.js, dashboard.js health bar, operations.js).
  const SERVICE_NAMES = Object.freeze([['orchestrator', 'Orchestrator'], ['server', 'MarketMind server'], ['insight', 'Insight'], ['tracker', 'Tracker']]);
  function releaseView(d) {
    if (!d || typeof d !== 'object' || !Array.isArray(d.gates)) {
      return [{t: 'h3', text: 'Session testing & alert release'}, {t: 'note', text: 'Observation status: UNVERIFIED — readiness could not be refreshed.'}, {t: 'empty', text: 'Release status unavailable'}];
    }
    return [{t: 'h3', text: 'Session testing & alert release'},
      {t: 'note', text: `${d.mode} observation: ${(d.observation && d.observation.status) || 'UNVERIFIED'} · ${(d.observation && d.observation.detail) || 'Check market data before session testing.'}`},
      {t: 'kv', rows: [{k: 'Alert release', v: `${d.status} · ${(d.sample && d.sample.market_session) || '—'}`, tone: d.status === 'BLOCKED' ? 'warn' : 'calm'}]},
      {t: 'list', testid: 'release-gates', items: d.gates.map(g => `${g.passed ? '✓' : 'Blocked:'} ${String(g.code || '').replaceAll('_', ' ')} — ${g.detail}`)},
      {t: 'note', text: `${d.warning || ''} Simulated UI samples are disabled.`.trim()}];
  }
  function serviceHealthView(h) {
    return [{t: 'h3', text: 'Service health'}, {t: 'kv', rows: SERVICE_NAMES.map(([key, name]) => {
      const st = (h && h[key]) || 'unavailable', deferred = ['disabled', 'deferred', 'unconfigured'].includes(st);
      return {k: name, v: st, tone: st === 'healthy' ? 'good' : deferred ? 'calm' : 'bad'};
    })}, {t: 'note', text: 'Service availability is separate from market-data validity.'}];
  }
  function batchHealthView(health, error) {
    const head = {t: 'h3', text: 'After-close batches'};
    if (error || !health) return [head, {t: 'empty', text: `${error || 'Batch health unavailable'}: after-close job failures cannot be shown.`}];
    const alerts = health.alerts || [];
    if (!alerts.length) return [head, {t: 'note', text: 'After-close batches: no failed job, no unavailable source; F&O ban list loaded or not required today.'}];
    return [head, {t: 'list', testid: 'batch-health', items: alerts.map(a => {
      const at = a.at ? `${F.ist(a.at)} IST` : 'time not recorded';   // T-960: the one IST formatter
      return `${a.severity} · ${a.job || a.source || a.kind} · ${at}${a.attempts != null ? ` · ${a.attempts} attempt(s)` : ''} — ${a.message || a.reason || ''}`;
    })}];
  }
  function servicePerfView(summary, events, error) {
    const head = [{t: 'h3', text: 'Service performance'}, {t: 'note', text: 'Reachability probes every minute. Request timings measure application work, not strategy accuracy.'}];
    if (error || !summary) return [...head, {t: 'empty', text: error || 'Telemetry unavailable'}];
    const lines = ((summary.latest_batch && summary.latest_batch.services) || []).map(sv => {
      const m = (summary.request_metrics || {})[sv.service] || {};
      if (sv.status === 'NOT_DEPLOYED') return `${sv.service} · not deployed`;   // F7-10: expected, not a failure
      const ram = sv.runtime && sv.runtime.working_set_bytes ? `${Math.round(sv.runtime.working_set_bytes / 1048576)}MB` : 'unmeasured';
      return `${sv.service} · ${sv.status} · probe ${sv.probe_ms}ms · RAM ${ram} · CPU ${sv.cpu_percent_one_core ?? '—'}% of one core · requests ${m.sample_size || 0} · p50 ${m.p50_ms ?? '—'}ms · p95 ${m.p95_ms ?? '—'}ms · p99 ${m.p99_ms ?? '—'}ms · server errors ${m.errors ?? '—'}`;
    });
    const recs = ((events && events.items) || []).slice(0, 15);
    return [...head, lines.length ? {t: 'list', testid: 'service-performance', items: lines} : {t: 'empty', text: 'No performance batch yet: press Run performance batch.'},
      {t: 'fold', summary: `Recent centralized request / response records (${recs.length})`, items: [{t: 'list', items: recs.map(r => JSON.stringify(r))}]}];
  }
  const OPS_BATCH = Object.freeze({label: 'Run performance batch', running: 'Running…', readOnly: 'Read-only here: run it on the desk PC'});

  // ── T-1607: Diagnostics › decision audit trail (GET /history: the NIFTY engine's recorded decision cycles) ────────────
  // The old Desk copied the retired layout's evidence cards and audit table, which nothing filled after 21 Oct; this is
  // the audit trail on its own read, for both Desks. The NIFTY engine's context itself is the NIFTY side card.
  const CONTEXT_DECISION_TEXT = 'Context only — the NIFTY engine does not alert (user decision 8 Oct)';
  function decisionWord(token) {
    const t = String(token || 'NO_TRADE').toUpperCase();
    return t === 'CONTEXT' ? {text: 'CONTEXT ONLY', title: `${CONTEXT_DECISION_TEXT}. The staged NIFTY ideas are the alert source.`} : {text: t.replace(/_/g, ' '), title: ''};
  }
  function auditView(history) {
    const items = history && Array.isArray(history.items) ? history.items : null;
    const head = {t: 'h3', text: 'Decision audit trail'};
    if (!items) return [head, {t: 'empty', text: 'Decision audit trail unavailable (GET /history did not answer).'}];
    if (!items.length) return [head, {t: 'empty', text: 'No decision cycle recorded yet.'}];
    const shown = items.slice(0, 50);
    return [head, {t: 'note', text: `${items.length} decision${items.length === 1 ? '' : 's'} · newest first · the NIFTY context card is the NIFTY side (KPI strip)`},
      {t: 'table', testid: 'audit-trail', headers: ['Time (IST)', 'Decision', 'Confidence', 'Conflict', 'Reasons', 'Version'],
        rows: shown.map(d => [d.created_at ? F.hhmm(d.created_at) : '—',
          {text: decisionWord(d.decision).text, strong: true}, d.data_confidence || '—', d.data_conflict ? 'YES' : 'NO',
          (d.reasons || []).join(' · ').slice(0, 120) || '—', d.methodology_version || '—'])}];
  }

  // ── T-1607: Markets › option-alert workspace (GET /history/latest: the entry alerts trade-alarm.js accepts) ───────────
  /** The entry alerts the workspace lists (trade-alarm.js accept rule): CE / PE, paper or alert mode, risk allowed, a contract. */
  const isEntryAlert = e => Boolean(e && ['ALERT_CE', 'ALERT_PE'].includes(e.decision) && ['PAPER', 'ALERT'].includes(e.mode)
    && e.risk && e.risk.status === 'ALLOWED' && e.trade_setup && e.decision_id);
  function entryAlertsView(body) {
    const items = body && Array.isArray(body.items) ? body.items.filter(isEntryAlert) : null;
    if (!items) return {status: 'Entry alerts unavailable (GET /history/latest did not answer).', rows: []};
    if (!items.length) return {status: 'No entry alert yet today. Each triggered contract opens its chart here (reference only).', rows: []};
    return {status: `${items.length} entry alert${items.length === 1 ? '' : 's'} · reference charts only; watching is never approval`, rows: items.map(a => {
      const c = a.trade_setup || {};
      return {id: a.decision_id, title: `${a.mode || 'SHADOW'} · ${a.decision} · ${c.provider_symbol || 'contract not selected'} · ${a.created_at}`,
        line: c.option_type ? `${c.underlying} trigger: ${c.entry_trigger_level ?? (a.setup && a.setup.entry_trigger) ?? 'unavailable'} | Underlying invalidation: ${c.underlying_invalidation ?? 'unavailable'} | ${c.option_type} · strike ${c.strike} · expiry ${c.expiry}`
          : `${c.display_name || c.provider_symbol} · underlying chart · no option selected. Index volume and VWAP may be unavailable.`,
        // the shell's Contract quick view request (desk-quick-view.js contractOf shape)
        contract: c.provider_symbol ? {symbol: c.provider_symbol, exchange: c.option_type ? 'NFO' : (c.exchange || 'NSE'), label: c.display_name || c.provider_symbol,
          underlying: c.underlying || null, kind: c.option_type ? 'OPTION' : null} : null};
    })};
  }

  const VIEWS = {summaryView, outcomesView, outcomesFail, quietView, quietFail, flawOutcome, flawsView, FLAW_TITLES, FLAW_KIND, shownAs, alertsView, alertsCsvHref,
    watchingView, paperView, paperIdeasUrl, scannerView, scannerFail, SCAN_FILTERS, SCAN_NOTE, indicatorsView, engineView, ENGINE_DOWN, OBSERVED_FAIL, mapView, mapTitle,
    testRunsView, testReportView, TEST_RUN_TEXT, TEST_RUN_TITLE, REPLAY_TFS, REPLAY_TEXT, replayDefaultDate, replayBars, replayDetail, replaySummary,
    releaseView, serviceHealthView, batchHealthView, servicePerfView, OPS_BATCH, auditView, decisionWord, isEntryAlert, entryAlertsView};
  if (typeof module !== 'undefined' && module.exports) { module.exports = {SECTIONS, MAP, momentHref, spanText, contractName, closedTrackerReview, outcomeExitLines, counterfactualSummary, observedHitRateLines, paperIdeaTime, paperLedgerHref, ...VIEWS}; return; }
  if (!root) return;

  const KEY = 'mia.desk.review';   // last opened section: a per-viewer convenience only
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = text; return n; };
  const btn = (text, cls, onClick, title) => { const b = el('button', `dv-btn ${cls || ''}`.trim(), text); b.type = 'button'; if (title) b.title = title; if (onClick) b.addEventListener('click', onClick); return b; };
  const tag = (text, tone) => el('span', `dv-tag t-${tone || 'mute'}`, text);
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const pref = () => { try { return localStorage.getItem(KEY); } catch { return null; } };
  const setPref = v => { try { localStorage.setItem(KEY, v); } catch { /* preference only */ } };
  function kvList(pairs) {
    const dl = el('dl', 'dv-kv');
    // T-1473: server and config text in words (F.plainText = /ui-core/plain-words.js); the raw text stays in the tooltip
    pairs.forEach(p => { const d = el('div'); const v = F.plainText(p.v); const dd = el('dd', null, v); if (v !== p.v) dd.title = p.v; dd.dataset.tone = p.tone || ''; d.append(el('dt', null, p.k), dd); dl.appendChild(d); });
    return dl;
  }
  function table(headers, rows, cls) {
    const wrap = el('div', 'dv-rtablewrap'), t = el('table', `dv-rtable ${cls || ''}`.trim()), th = el('thead'), tr = el('tr');
    headers.forEach(h => tr.appendChild(el('th', null, h)));
    th.appendChild(tr);
    const tb = el('tbody');
    rows.forEach(r => { const row = el('tr'); r.forEach(c => { const td = el('td'); if (c instanceof Node) td.appendChild(c); else { const s = c == null ? '—' : String(c), v = F.plainText(s); td.textContent = v; if (v !== s) td.title = s; } row.appendChild(td); }); tb.appendChild(row); });
    t.append(th, tb); wrap.appendChild(t);
    return wrap;
  }
  const head = (pane, title, blurb) => { pane.append(el('h2', 'dv-rh', title), el('p', 'dv-note', blurb)); };
  // Old panels moved into Review as they are (Day replay, Markets: their scripts keep running and keep their element ids).

  // T-1601: the old Desk's drawing of the shared Review views (the React Desk draws the same blocks in ReviewDrawer).
  // ctx: {select(rowKey), open(sectionId), action(cell) -> Node | null} for the cells that act.
  function cellNode(c, ctx, inSummary) {
    if (c instanceof Node) return c;
    if (c === null || c === undefined || typeof c !== 'object') return inSummary ? el('span', null, c == null ? '—' : String(c)) : null;
    if (c.tag !== undefined) return tag(c.tag, c.tone);
    if (c.href) { const go = el('a', 'dv-link', c.text); go.href = c.href; go.target = '_top'; go.rel = 'noreferrer'; go.addEventListener('click', e => e.stopPropagation()); return go; }
    if (c.select !== undefined) { const b = btn(c.text, 'dv-link', () => ctx.select && ctx.select(c.select), 'Open its case file on the Desk'); b.dataset.key = c.select; return b; }
    if (c.open !== undefined) return btn(c.text, 'dv-btn-small dv-link', () => ctx.open && ctx.open(c.open));
    if (c.action) return ctx.action ? ctx.action(c) : el('span', null, '');
    return el(c.strong ? 'strong' : 'span', c.num ? 'num' : null, c.text);
  }
  function tableOf(b, ctx) {
    const wrap = el('div', 'dv-rtablewrap'), t = el('table', `dv-rtable ${b.cls || ''}`.trim()), th = el('thead'), tr = el('tr');
    if (b.testid) t.dataset.testid = b.testid;
    b.headers.forEach(h => tr.appendChild(el('th', null, h)));
    th.appendChild(tr);
    const tb = el('tbody');
    b.rows.forEach((r, i) => {
      const row = el('tr');
      Object.entries((b.rowData || [])[i] || {}).forEach(([k, v]) => { row.dataset[k] = v; });
      r.forEach((c, j) => {
        const td = el(b.head && j === 0 ? 'th' : 'td');
        const n = cellNode(c, ctx, false);
        if (n) td.appendChild(n); else { const s = c == null ? '—' : String(c), v = F.plainText(s); td.textContent = v; if (v !== s) td.title = s; }
        row.appendChild(td);
      });
      tb.appendChild(row);
    });
    t.append(th, tb); wrap.appendChild(t);
    return wrap;
  }
  function renderBlocks(blocks, ctx) {
    return (blocks || []).map(b => {
      if (b.t === 'h3') return el('h3', 'dv-rh3', b.text);
      if (b.t === 'note') return el('p', 'dv-note', b.text);
      if (b.t === 'empty') return el('p', 'dv-empty', b.text);
      if (b.t === 'banner') return el('p', `dv-banner${b.kind === 'test' ? ' is-test' : ''}`, b.text);
      if (b.t === 'kv') return kvList(b.rows);
      if (b.t === 'table') return tableOf(b, ctx);
      if (b.t === 'list') { const ul = el('ul', b.cls || 'dv-drlist'); if (b.kind) ul.dataset.kind = b.kind; if (b.testid) ul.dataset.testid = b.testid; b.items.forEach(x => ul.appendChild(el('li', b.cls === 'dv-carry-list' ? 'dv-carry' : null, x))); return ul; }
      if (b.t === 'details') { const det = el('details', 'dv-ritem'), sum = el('summary'); b.summary.forEach(c => sum.appendChild(cellNode(c, ctx, true))); det.append(sum, ...renderBlocks(b.blocks, ctx)); return det; }
      if (b.t === 'fold') { const det = el('details', 'dv-rnever'); if (b.testid) det.dataset.testid = b.testid; det.appendChild(el('summary', null, b.summary)); det.append(...renderBlocks(b.items, ctx)); return det; }
      if (b.t === 'rlist') { const d = el('div', 'dv-rlist'); d.append(...renderBlocks(b.items, ctx)); return d; }
      if (b.t === 'cols') { const d = el('div', 'dv-rcols'); b.items.forEach(x => { const s = el('section'); s.append(...renderBlocks(x.blocks, ctx)); d.appendChild(s); }); return d; }
      if (b.t === 'cards') {
        const d = el('div', 'dv-drcards'); if (b.testid) d.dataset.testid = b.testid;
        b.items.forEach(x => { const n = el('section', 'dv-drcard'); if (x.testid) n.dataset.testid = x.testid; if (x.kind) n.dataset.kind = x.kind; const h = el('h3', null, x.title); if (x.tag) h.appendChild(tag(x.tag[0], x.tag[1])); n.append(h, ...renderBlocks(x.blocks, ctx)); d.appendChild(n); });
        return d;
      }
      return el('p', 'dv-empty', '');
    });
  }

  let host = null, api = null, nav = null, pane = null, current = null, stopCurrent = null;
  function show(h, a) {
    api = a;
    if (host !== h) build(h);
    open(current || pref() || 'outcomes');
  }
  function hide() { if (stopCurrent) { try { stopCurrent(); } catch { /* ignore */ } stopCurrent = null; } }
  function build(h) {
    host = h;
    nav = el('nav', 'dv-rnav'); nav.setAttribute('aria-label', 'Review sections');
    SECTIONS.forEach(s => { const b = btn(s.title, 'dv-rnavbtn', () => open(s.id), s.blurb); b.dataset.section = s.id; nav.appendChild(b); });
    pane = el('div', 'dv-rpane'); pane.tabIndex = -1;
    host.replaceChildren(nav, pane);
  }
  const BUILDERS = {};
  function open(id) {
    if (!SECTIONS.some(s => s.id === id)) id = 'outcomes';
    hide();
    current = id; setPref(id);
    [...nav.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.section === id)));
    const s = SECTIONS.find(x => x.id === id);
    const box = el('section', 'dv-rsec'); box.dataset.section = id;
    head(box, s.title, s.blurb);
    pane.replaceChildren(box);
    pane.scrollTop = 0;
    try { stopCurrent = BUILDERS[id](box, api) || null; } catch (e) { box.appendChild(el('p', 'dv-empty', `This section could not be built (${e.message}).`)); }
  }

  // ── Today's summary (user decision 8 Oct 2026, market expert panel Q4): desk-model dailySummary over the payloads the desk
  // already reads (GET /monitor, /session-outcomes, /personal/closed, /risk-budget, /ideas/config) and GET /desk/day-policy
  // (summary time from alerts.yaml, the ranked shortlist). Before the configured time it says when it becomes available.
  BUILDERS.summary = (box, a) => {
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    box.append(status, body);
    let outcomes = null, closed = null, policy = window.MIA_ALERT_FX?.dayPolicy?.() || null, sig = '';
    const fx = window.MIA_ALERT_FX || null;
    const rankOf = (subject, ranking) => {   // alerts-fx.js rankOf when loaded; else the same rule inline (underlying + direction in the shortlist)
      const ext = fx && typeof fx.rankOf === 'function' ? fx.rankOf : null;
      if (ext) return ext(subject, ranking);
      const list = subject.direction === 'SELL' ? ranking?.sell : ranking?.buy;
      return {top: (ranking?.index_underlyings || []).map(x => String(x).toUpperCase()).includes(subject.symbol) || (list || []).some(r => String(r.symbol).toUpperCase() === subject.symbol)};
    };
    function paint() {
      const d = a.data();
      const src = {monitor: d.monitor, outcomes, closed, budget: d.budget, limits: d.limits || {}, riskDay: d.riskDay};
      const sm = a.M.dailySummary(src, policy, Date.now(), rankOf);
      const s2 = JSON.stringify(sm);
      if (s2 === sig) return;
      sig = s2;
      const v = summaryView(sm, a.F.todayIst());
      status.textContent = v.status;
      body.replaceChildren(...renderBlocks(v.blocks, {}));
    }
    const stops = [
      a.POLL.subscribe(`${a.API}/session-outcomes`, 60000, d => { outcomes = d; paint(); }, () => { outcomes = null; paint(); }),
      a.POLL.subscribe(`${a.API}/personal/closed`, 30000, d => { closed = d && d.available !== false ? d : null; paint(); }, () => { closed = null; paint(); }),
      a.POLL.subscribe(`${a.API}/desk/day-policy`, 300000, d => { policy = d; paint(); }, () => paint()),
    ];
    paint();
    const t = setInterval(() => { if (!document.hidden) paint(); }, 15000);   // the 15:45 switch and the desk's own polls
    return () => { clearInterval(t); stops.forEach(f => f()); };
  };

  // ── Session outcomes (GET /session-outcomes?date=; desk-review outcomesView) ─────────────────────────────────────────
  BUILDERS.outcomes = (box, a) => {
    const {F} = a;
    const tools = el('div', 'dv-rtools'), date = el('input'); date.type = 'date'; date.value = F.todayIst(); date.setAttribute('aria-label', 'Session date');
    const ledger = el('a', 'dv-link', 'Paper ledger ↗'); ledger.href = paperLedgerHref(document.referrer, window.location); ledger.target = '_top'; ledger.rel = 'noreferrer';
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    let stop = null, url = null;
    const paint = d => { const v = outcomesView(d, date.value); body.replaceChildren(...renderBlocks(v.blocks, {})); status.textContent = v.status; };
    const fail = e => { status.textContent = outcomesFail(e); };
    const sub = () => { if (stop) stop(); url = `${a.API}/session-outcomes?date=${encodeURIComponent(date.value || F.todayIst())}`; stop = a.POLL.subscribe(url, 30000, paint, fail); };
    date.addEventListener('change', sub);
    tools.append(el('label', null, 'Session '), date, btn('Refresh', 'dv-btn-small', () => a.POLL.refreshNow(url)), ledger);
    box.append(tools, status, body);
    sub();
    return () => { if (stop) stop(); };
  };

  // ── T-1060 (owner 19 Oct, from the friend's decision matrix): why no alert, per idea family (GET /ideas/why-quiet) ──
  BUILDERS.quiet = (box, a) => {
    const {F} = a;
    const tools = el('div', 'dv-rtools'), date = el('input'); date.type = 'date'; date.value = F.todayIst(); date.setAttribute('aria-label', 'Session date');
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    let stop = null, url = null;
    const paint = d => { const v = quietView(d, date.value); body.replaceChildren(...renderBlocks(v.blocks, {})); if (v.status !== null) status.textContent = v.status; };
    const fail = e => { status.textContent = quietFail(e); };
    const sub = () => { if (stop) stop(); url = `${a.API}/ideas/why-quiet?session=${encodeURIComponent(date.value || F.todayIst())}`; stop = a.POLL.subscribe(url, 60000, paint, fail); };
    date.addEventListener('change', sub);
    tools.append(el('label', null, 'Session '), date, btn('Refresh', 'dv-btn-small', () => a.POLL.refreshNow(url)));
    box.append(tools, status, body);
    sub();
    return () => { if (stop) stop(); };
  };

  // ── Your closed trades: "what happened, what to learn". The Tracker's closed-leg record (GET /personal/closed: stop at
  // entry, trail, targets, charges, events) + 1-minute candles of the contract from the desk chart's route (GET
  // /watch/chart, read once per trade, on demand); desk-model closedReview is the fallback when the record is missing.
  // ── Your day vs MIA (T-1323, owner 22 Oct 2026): GET /personal/day-review?date=, read once when the section opens, when
  // the day changes or on Refresh (no polling). Two cards side by side, the facts and every unavailable part with its reason.
  BUILDERS.dayreview = (box, a) => {
    const bar = el('div', 'dv-drhead'), day = el('input'), status = el('span', 'dv-note');
    day.type = 'date'; day.value = a.F.todayIst(); day.setAttribute('aria-label', 'Day to review'); day.dataset.testid = 'dayreview-date';
    status.setAttribute('role', 'status');
    const body = el('div');
    bar.append(el('label', 'dv-note', 'Day'), day, btn('Refresh', 'dv-btn-small', () => load(), 'Read the review again'), status);
    box.append(bar, body);
    let seq = 0, alive = true;
    const card = (part, c) => {
      const n = el('section', 'dv-drcard'); n.dataset.part = part; n.dataset.testid = `dayreview-${part}`;
      const h = el('h3', null, c.title); h.appendChild(tag(c.tag, part === 'mia' ? 'test' : 'info'));
      n.appendChild(h);
      if (c.label) n.appendChild(el('p', 'dv-note', c.label));
      if (c.unavailable) n.appendChild(el('p', 'dv-empty', `Unavailable: ${c.unavailable}`));
      else n.appendChild(kvList(c.rows));
      if (c.byUnderlying && c.byUnderlying.length) { n.appendChild(el('p', 'dv-note', 'By underlying')); n.appendChild(kvList(c.byUnderlying)); }
      return n;
    };
    function paint(v) {
      if (!v.available) { body.replaceChildren(el('p', 'dv-empty', v.text)); return; }
      status.textContent = `${v.label}${v.asOf ? ` · as of ${a.F.hhmm(v.asOf)} IST` : ''}`;
      const kids = [];
      const cards = el('div', 'dv-drcards'); cards.append(card('yours', v.yours), card('mia', v.mia)); kids.push(cards);
      if (v.overlap.length) { kids.push(el('h3', 'dv-rh3', 'Where you and MIA traded the same thing')); const ul = el('ul', 'dv-drlist'); v.overlap.forEach(t => ul.appendChild(el('li', null, t))); kids.push(ul); }
      kids.push(el('h3', 'dv-rh3', 'Facts (not advice)'));
      if (v.facts.length) { const ul = el('ul', 'dv-drlist'); ul.dataset.testid = 'dayreview-facts'; v.facts.forEach(t => ul.appendChild(el('li', null, t))); kids.push(ul); }
      else kids.push(el('p', 'dv-empty', 'No facts reported for this day.'));
      if (v.unavailable.length) {
        kids.push(el('h3', 'dv-rh3', 'Not available'));
        const ul = el('ul', 'dv-drlist'); ul.dataset.kind = 'unavailable'; ul.dataset.testid = 'dayreview-unavailable';
        v.unavailable.forEach(u => ul.appendChild(el('li', null, `${u.part}: ${u.reason}`))); kids.push(ul);
      }
      kids.push(el('p', 'dv-note', "Advisory review only: nothing here blocks, approves or orders anything. MIA's figures are paper results (simulated, 1 lot), not trades."));
      body.replaceChildren(...kids);
    }
    async function load() {
      const mine = ++seq;
      status.textContent = 'Loading…';
      try {
        const r = await fetch(`${a.API}/personal/day-review?date=${encodeURIComponent(day.value || a.F.todayIst())}`, {cache: 'no-store', headers: {Accept: 'application/json'}});
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json();
        if (alive && mine === seq) paint(a.M.dayReviewView(d));
      } catch (e) {
        if (alive && mine === seq) { status.textContent = ''; body.replaceChildren(el('p', 'dv-empty', `The day review could not be read (${e.message || 'network'}).`)); }
      }
    }
    day.addEventListener('change', () => load());
    load();
    return () => { alive = false; };
  };

  // ── Alert flaws & tuning (T-1343 phase 1, owner 22 Oct 2026): GET /alert-review/board?weeks=, read once when the
  // section opens, when the week span changes or on Refresh (no polling). One card per flaw tag in vertical columns; the
  // server computes every count and rate (counts only below the minimum sample). Candidates are phase 2 (T-1346).
  BUILDERS.flaws = (box, a) => {
    const bar = el('div', 'dv-drhead'), status = el('span', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    let weeks = 1, seq = 0, alive = true;
    const spans = [1, 2, 4].map(w => { const b = btn(`${w} week${w > 1 ? 's' : ''}`, 'dv-btn-small', () => { weeks = w; load(); }, `Review the last ${w} week(s)`); b.dataset.weeks = String(w); return b; });
    bar.append(el('label', 'dv-note', 'Span'), ...spans, btn('Refresh', 'dv-btn-small', () => load(), 'Read the review again'), status);
    box.append(bar, body);
    function paint(d) {
      spans.forEach(s => s.setAttribute('aria-pressed', String(s.dataset.weeks === String(weeks))));
      const v = flawsView(d);
      status.textContent = v.status;
      body.replaceChildren(...renderBlocks(v.blocks, {}));
    }
    async function load() {
      const mine = ++seq;
      status.textContent = 'Loading…';
      try {
        const r = await fetch(`${a.API}/alert-review/board?weeks=${weeks}`, {cache: 'no-store', headers: {Accept: 'application/json'}});
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json();
        if (alive && mine === seq) paint(d);
      } catch (e) {
        if (alive && mine === seq) { status.textContent = ''; body.replaceChildren(el('p', 'dv-empty', `The alert review could not be read (${e.message || 'network'}).`)); }
      }
    }
    load();
    return () => { alive = false; };
  };

  BUILDERS.closed = (box, a) => {
    const list = el('div', 'dv-rlist'), status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    box.appendChild(el('p', 'dv-note', 'Only checks MarketMind can measure from your own Kite fills, the Tracker record and your rules. A check whose input is missing says UNAVAILABLE with the reason. No generic tips, no advice.'));
    box.append(status, list);
    let sig = '', closed = null, closedErr = null;
    const candles = new Map();   // trade id -> {bars, reason, at, busy}
    const opened = new Set();
    const candleReason = (r, d) => (r.status === 404 ? `the chart route does not know this contract (${typeof d?.detail === 'string' ? d.detail : 'HTTP 404'}); Kite keeps no candles for an expired contract`
      : `the chart route answered HTTP ${r.status}${typeof d?.detail === 'string' ? `: ${d.detail}` : ''}`);
    async function loadCandles(rec) {
      const id = String(rec.id), have = candles.get(id), now = Date.now();
      const closedMs = Date.parse(rec.closed_at || '');
      const complete = have && !have.reason && Array.isArray(have.bars) && have.bars.length && have.bars.at(-1).time * 1000 >= closedMs + 29 * 60000;
      if (have && (have.busy || complete || now - have.at < 60000)) return;
      if (have && have.reason && now - have.at < 60000) return;
      const token = Number(rec.instrument_token);
      if (!(token > 0)) { candles.set(id, {bars: null, reason: 'the Tracker record has no instrument_token for this contract', at: now}); paint(); return; }
      candles.set(id, {...(have || {bars: null, reason: null}), busy: true, at: now});
      let next;
      try {
        const r = await fetch(`${a.API}/watch/chart?instrument_token=${token}&timeframe=1m`, {cache: 'no-store', headers: {Accept: 'application/json'}});
        let d = null; try { d = await r.json(); } catch { d = null; }
        if (!r.ok) next = {bars: null, reason: `1-minute candles could not be read: ${candleReason(r, d)}`};
        else if (!Array.isArray(d?.candles)) next = {bars: null, reason: '1-minute candles could not be read: the chart route returned no candle list'};
        else next = {bars: d.candles, reason: null};
      } catch (e) { next = {bars: null, reason: `1-minute candles could not be read: the Orchestrator chart route did not answer (${e?.message || 'network'})`}; }
      candles.set(id, {...next, at: Date.now(), busy: false});
      paint();
    }
    // 9 Oct 2026 clarity pass: one plain sentence and the key figures first; every line of the review (formulas,
    // sources, UNAVAILABLE reasons, rule checks) stays under its own "Details", whose open state survives a repaint.
    const openedDet = new Set();
    const plainBlock = (key, plain, rv) => {
      const frag = [];
      if (!plain) return frag;
      const lead = el('p', 'dv-lead', plain.sentence); lead.dataset.testid = 'review-lead'; frag.push(lead);
      const g = el('div', 'dv-sumgrid'), cards = el('dl', 'dv-cards'); cards.setAttribute('aria-label', 'Key figures');
      plain.cards.forEach(c => { const d = el('div', 'dv-cardk'); if (c.tone === 'act') d.dataset.unknown = 'true'; const v = el('dd', 'num dv-cardv', c.value); v.dataset.tone = c.tone || ''; d.append(el('dt', null, c.label), v, el('dd', 'dv-cardsub', c.sub)); cards.appendChild(d); });
      g.appendChild(cards);
      if (plain.ladder) {
        const box = el('div', 'dv-ladder'), head = el('div', 'dv-ladhead'), ol = el('ol');
        head.append(el('span', null, 'Price ladder'), el('span', null, '₹ / unit'), el('span', null, 'Whole position'));
        plain.ladder.forEach(r => { const li = el('li'); li.dataset.kind = r.kind; const lab = el('span', 'dv-ladlbl'); lab.append(document.createTextNode(r.label), el('small', null, r.note || '')); const rv2 = el('span', 'num', r.rupees); rv2.dataset.tone = r.tone || ''; li.append(el('span', 'dv-rung'), lab, el('span', 'num', r.value), rv2); ol.appendChild(li); });
        box.append(head, ol, el('p', 'dv-note', 'From the entry, before charges.')); g.appendChild(box);
      }
      frag.push(g);
      const learn = el('p', 'dv-lead', `To learn: ${rv.toLearn}`); learn.dataset.tone = rv.broken.length ? 'act' : ''; frag.push(learn);
      return frag;
    };
    const card = (key, name, sub, metric, rv, sym, selectKey, isOpen, plain) => {
      const det = el('details', 'dv-ritem'); det.open = isOpen;
      const sum = el('summary');
      sum.append(el('strong', null, name), el('span', 'num', sub), el('span', 'num', metric), tag(rv.badge.text, rv.badge.tone));
      det.append(sum, ...plainBlock(key, plain, rv));
      if (plain) {
        const more = el('details', 'dv-details'); more.open = openedDet.has(key);
        more.addEventListener('toggle', () => { if (more.open) openedDet.add(key); else openedDet.delete(key); });
        more.append(el('summary', null, 'Details: formulas, sources and rule checks'), kvList(rv.lines), el('p', 'dv-note', rv.note));
        det.appendChild(more);
      } else det.append(kvList(rv.lines), el('p', 'dv-note', rv.note));
      const tools = el('div', 'dv-rtools');
      if (sym) { const cp = btn('Copy tradingsymbol', 'dv-btn-small', () => a.copyText(sym, label => { cp.textContent = label; setTimeout(() => { cp.textContent = 'Copy tradingsymbol'; }, 1500); }), `Copies ${sym} (the Kite tradingsymbol)`); tools.appendChild(cp); }
      if (selectKey && a.model()?.byKey?.has(selectKey)) tools.appendChild(btn('Open on the desk', 'dv-btn-small', () => a.select(selectKey), 'Select this row on the desk'));   // T-612: a closed trade is no longer a desk row
      det.appendChild(tools);
      det.addEventListener('toggle', () => { if (det.open) opened.add(key); else opened.delete(key); });
      return det;
    };
    function paint() {
      const rows = a.closedRows(), src = a.src(), now = Date.now();
      const recs = closed?.items || [], byId = new Map(recs.map(r => [String(r.id), r]));
      const m = src.monitor || {};
      const rules = a.M.rulesFromItems ? a.M.rulesFromItems([...(m.queue?.items || []), ...(m.queue?.blocked || []), ...(m.queue?.hard_to_exit || []), ...(m.queue?.held || []), ...(src.history || [])], true) : {};
      const seenOf = id => (src.seen && typeof src.seen.get === 'function' ? src.seen.get(String(id)) || null : null);
      const items = [];
      const done = new Set();
      rows.forEach(r => {
        const rec = byId.get(String(r.src?.key));
        if (rec) { done.add(String(rec.id)); items.push({key: r.key, rec, row: r}); } else items.push({key: r.key, row: r});
      });
      recs.forEach(rec => { if (!done.has(String(rec.id))) items.push({key: `rec:${rec.id}`, rec}); });
      const many = items.length > 3;
      const built = items.map(it => {
        if (it.rec) {
          const cd = candles.get(String(it.rec.id));
          // T-647: the leg's gross / charges / net come from its own T-620 P&L contract (on the /personal/closed item)
          const rv = closedTrackerReview(it.rec, {plan: closed?.plan_exit, candles: cd && !cd.busy ? cd.bars : cd?.bars || null,
            candlesReason: cd ? (cd.busy && !cd.bars ? 'reading 1-minute candles…' : cd.reason) : 'reading 1-minute candles…', rules, seen: seenOf(it.rec.id), now});
          const rec = it.rec;
          return {it, rv, sig: [it.key, rv.lines], make: () => card(it.key, rv.name, `closed ${hmOf(rec.closed_at)} · ${px(rec.avg_price)} → ${px(rec.exit_price)}`,
            isNum(rv.gross) ? sRupees(rv.gross) : '—', rv, rec.tradingsymbol, it.row ? it.row.key : null, !many || opened.has(it.key),
            a.F.plainClosed ? a.F.plainClosed({name: rv.name, side: rec.side, qty: rec.quantity, lot: rec.lot_size, entry: rec.avg_price, exit: rec.exit_price, gross: rv.gross, net: rv.net, charges: rv.charges,
              tradeR: rv.tradeR, rNet: rv.rNet, stop0: rv.stop0, targets: rec.levels?.targets, openedAt: rec.opened_at, closedAt: rec.closed_at}) : null)};
        }
        const rv = a.M.closedReview(it.row, src, {now});
        const lines = [{k: 'Tracker record', v: `UNAVAILABLE: ${closedErr || 'the Tracker did not return this leg'}; the checks below use the desk's own data only`, tone: 'act'}, ...rv.lines];
        const rv2 = {...rv, lines};
        return {it, rv: rv2, sig: [it.key, lines], make: () => card(it.key, it.row.name, it.row.sub, it.row.metric, rv2, it.row.symbol, it.row.key, !many || opened.has(it.key))};
      });
      status.textContent = closed ? `Tracker closed legs for ${closed.date} · ${closed.available ? `${recs.length} leg${recs.length === 1 ? '' : 's'}` : `UNAVAILABLE: ${closed.reason}`}` : closedErr ? `Tracker closed legs UNAVAILABLE: ${closedErr}` : 'Reading the Tracker closed legs…';
      const s = JSON.stringify(built.map(b => b.sig));
      if (s !== sig) {
        sig = s;
        list.replaceChildren(...(built.length ? built.map(b => b.make()) : [el('p', 'dv-empty', 'No trade of yours closed today (from your Kite fills).')]));
      }
      built.forEach(b => { if (b.it.rec) loadCandles(b.it.rec); });
    }
    const hmOf = iso => { const t = Date.parse(iso || ''); return Number.isNaN(t) ? '—' : F.hhmm(t); };
    const stopClosed = a.POLL.subscribe(`${a.API}/personal/closed`, 30000, d => { closed = d; closedErr = null; paint(); },
      e => { closedErr = /404/.test(String(e?.message)) ? 'this Orchestrator build has no /personal/closed route yet' : `the Orchestrator did not answer /personal/closed (${e?.message || 'network'})`; paint(); });
    paint();
    const t = setInterval(() => { if (!document.hidden) paint(); }, 5000);
    return () => { clearInterval(t); stopClosed(); };
  };

  // ── Alert history (alert-acks.js endpoint and CSV; the same source key, so no second poll) ─────────────────────────────
  BUILDERS.alerts = (box, a) => {
    const {F} = a;
    const csv = el('a', 'dv-btn dv-btn-small', 'Download CSV'); csv.href = alertsCsvHref(a.API, F.todayIst()); csv.setAttribute('download', '');
    const cap = el('span', 'dv-note');
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const body = el('div');
    const tools = el('div', 'dv-rtools'); tools.append(csv, cap);
    box.append(tools, status, body);
    const paint = d => {
      const v = alertsView(d, a.alertCap());
      cap.textContent = v.capText;
      status.textContent = v.status;
      body.replaceChildren(...renderBlocks(v.blocks, {}));
    };
    // T-1564: the poller's conditional GET (If-None-Match; a 304 reuses the last body)
    const load = () => a.POLL.getJson(`${a.API}/alerts/history?date=${encodeURIComponent(F.todayIst())}`);
    const stop = a.POLL.subscribe(`${a.API}/alerts/history`, 60000, paint, e => { status.textContent = `Alert history unavailable (${e?.message || 'network'}).`; }, {load});
    a.POLL.refreshNow(`${a.API}/alerts/history`);
    return stop;
  };

  // ── Day replay (replay-view.js: the same panel, moved; loads only when you press Load) ─────────────────────────────────
  BUILDERS.replay = box => {
    const panel = document.querySelector('.replay-panel');
    if (!panel) { box.appendChild(el('p', 'dv-empty', 'Day replay is not available in this build.')); return null; }
    if (!panel.dataset.dvMoved) {
      panel.dataset.dvMoved = '1';
      const summary = document.getElementById('replay-summary'), date = document.getElementById('replay-date');
      if (summary && /first open this tab/.test(summary.textContent)) summary.textContent = REPLAY_TEXT.start;
      if (date && !date.value) date.value = replayDefaultDate(Date.now());   // T-1607: one rule with the React Desk
    }
    panel.hidden = false;
    panel.classList.add('dv-moved');
    box.appendChild(panel);
    return () => { panel.hidden = true; document.getElementById('app')?.appendChild(panel); };   // back to its home, kept for the next visit
  };

  // ── TEST runs (ideas-view.js endpoints: /test-mode, POST /replay/ideas, /replay/ideas/report) ───────────────────────────
  BUILDERS.test = (box, a) => {   // T-1607: words and rules are testRunsView / testReportView (shared with the React Desk)
    const info = el('div'), report = el('div'), state = el('p', 'dv-note'); state.setAttribute('role', 'status');
    const run = btn('▶ Run test replay', 'dv-btn-pri dv-btn-small', null, TEST_RUN_TITLE);
    const showBtn = btn('Show TEST data on the desk', 'dv-btn-small', () => { a.setTest(true); a.showView('desk'); });
    const paintInfo = () => {
      const v = testRunsView(a.data().testMode, a.readOnly());
      info.replaceChildren(...renderBlocks(v.blocks, {}));
      run.disabled = v.run.disabled; run.title = v.run.title;
      showBtn.disabled = v.show.disabled; showBtn.title = v.show.title;
    };
    const loadReport = async () => {
      let d;
      try {
        const r = await fetch(`${a.API}/replay/ideas/report`, {cache: 'no-store'});
        if (r.status === 404) d = {missing: true};
        else if (!r.ok) throw new Error(`HTTP ${r.status}`);
        else d = await r.json();
      } catch (e) { d = {error: e.message}; }
      report.replaceChildren(...renderBlocks(testReportView(d), {}));
    };
    run.addEventListener('click', async () => {
      if (run.disabled) return;
      run.disabled = true; state.textContent = TEST_RUN_TEXT.running;
      try {
        const r = await fetch(`${a.API}/replay/ideas`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({sessions: a.data().testMode?.replay?.default_sessions || []})});
        let d = {}; try { d = await r.json(); } catch { /* empty */ }
        if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
        state.textContent = TEST_RUN_TEXT.done;
        loadReport();
      } catch (e) { state.textContent = TEST_RUN_TEXT.failed(e.message); } finally { paintInfo(); }
    });
    const tools = el('div', 'dv-rtools'); tools.append(run, showBtn);
    box.append(info, tools, state, report);
    paintInfo(); loadReport();
    const t = setInterval(paintInfo, 5000);
    return () => clearInterval(t);
  };

  // ── Paper ideas (ideas-view.js endpoints: /ideas, /ideas/top, /ideas/stock-profiles) ──────────────────────────────────
  // T-1348 (owner 22 Oct ~15:00): the Desk's old Watching list (plan, picks, observed), the same rows (desk-model.js
  // watchingRows over the polls the Desk already runs); refreshed while shown. Read-only.
  BUILDERS.watching = (box, a) => {
    const body = el('div'); box.appendChild(body);
    let sig = '';
    function paint() {
      const rows = (a.model() && a.model().reviewRows) || [];
      const s2 = JSON.stringify(rows.map(r => [r.key, r.sub, r.metric, r.chip && r.chip.text, r.flags]));
      if (s2 === sig) return;
      sig = s2;
      // a name opens that row's case file on the Desk (the same case file the old Watching row opened)
      body.replaceChildren(...renderBlocks(watchingView(rows).blocks, {select: key => a.select(key)}));
    }
    paint();
    const t = setInterval(() => { if (!document.hidden) paint(); }, 5000);
    return () => clearInterval(t);
  };
  BUILDERS.paper = (box, a) => {
    const st = {segment: 'FNO', untracked: false, shorts: false, history: false, ideas: null, top: null, profiles: new Map(), err: null};
    try { st.shorts = localStorage.getItem('ideas-show-shorts') === '1'; } catch { /* preference only */ }
    const tools = el('div', 'dv-rtools'), body = el('div');
    const seg = el('span', 'dv-seg');
    [['FNO', 'F&O'], ['STOCK', 'Stocks']].forEach(([id, label]) => { const b = el('button', null, label); b.type = 'button'; b.dataset.id = id; b.addEventListener('click', () => { st.segment = id; paint(); }); seg.appendChild(b); });
    const check = (label, title, key, onChange) => { const l = el('label', 'dv-check'); const i = el('input'); i.type = 'checkbox'; i.checked = st[key]; i.addEventListener('change', () => { st[key] = i.checked; onChange(); }); l.title = title; l.append(i, document.createTextNode(` ${label}`)); return l; };
    tools.append(seg, check('Untracked', 'Also show MIA paper ideas not yet sent to the Trade Tracker', 'untracked', () => resub()),
      check('Short stock ideas', 'SELL ideas on stocks mean short selling (intraday only, unlimited risk if the price rises). Hidden by default.', 'shorts', () => { try { localStorage.setItem('ideas-show-shorts', st.shorts ? '1' : '0'); } catch { /* preference only */ } paint(); }),
      check('History', 'Closed, target, stop, expired and invalid-contract ideas, with the reason', 'history', () => paint()));
    box.append(tools, body);
    const chartBtn = c => btn('Chart', 'dv-btn-small', () => a.openChart({key: `paper:${c.idea.idea_id}`, kind: 'paper', name: c.name, ideaId: c.idea.idea_id, symbol: c.idea.contract?.tradingsymbol || c.idea.symbol,
      exchange: c.idea.contract ? 'NFO' : 'NSE', src: c.idea, test: false}), 'Reference only: opens the chart overlay (on demand)');
    async function profiles(symbols) {
      const want = [...new Set(symbols)].filter(s => s && !st.profiles.has(s)).slice(0, 150);
      if (!want.length) return;
      try { const r = await fetch(`${a.API}/ideas/stock-profiles?symbols=${encodeURIComponent(want.join(','))}`); if (r.ok) { const d = await r.json(); Object.entries(d.profiles || {}).forEach(([s, p]) => st.profiles.set(s, p)); want.forEach(s => { if (!st.profiles.has(s)) st.profiles.set(s, null); }); paint(); } } catch { /* chips say unknown */ }
    }
    function paint() {
      [...seg.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === st.segment)));
      const cal = a.data().dayPolicy?.calendar || window.MIA_ALERT_FX?.dayPolicy?.()?.calendar || null;
      const v = paperView(st, a.M, cal, Date.now());
      body.replaceChildren(...renderBlocks(v.blocks, {action: c => (c.action === 'chart' ? chartBtn(c) : null)}));
      if (v.symbols.length) profiles(v.symbols);
    }
    let stopIdeas = null;
    function resub() {
      if (stopIdeas) stopIdeas();
      st.ideas = null; paint();
      // with Untracked off this is the SAME source key the desk already polls (no extra request)
      stopIdeas = a.POLL.subscribe(paperIdeasUrl(a.API, st.untracked), 60000, d => { st.ideas = d?.items || []; st.err = null; paint(); }, e => { st.err = e?.message || 'network'; paint(); });
    }
    const stopTop = a.POLL.subscribe(`${a.API}/ideas/top?n=10`, 60000, d => { st.top = d; paint(); }, () => { st.top = null; });
    const onPolicy = () => paint();   // the NSE calendar for carried ideas arrives with the day policy
    window.addEventListener('mia-day-policy', onPolicy);
    resub();
    return () => { if (stopIdeas) stopIdeas(); stopTop(); window.removeEventListener('mia-day-policy', onPolicy); };
  };

  // ── Scanner (scanner-panel.js endpoints: /scanner, /indicators/{symbol}) ──────────────────────────────────────────────
  BUILDERS.scanner = (box, a) => {
    let filter = 'all', data = null, sym = null, stopInd = null;
    const status = el('p', 'dv-note'); status.setAttribute('role', 'status');
    const chips = el('div', 'dv-rtools'), lists = el('div'), ind = el('div'), note = el('p', 'dv-note');
    SCAN_FILTERS.forEach(([id, label]) => { const b = el('button', 'dv-chip', label); b.type = 'button'; b.dataset.id = id; b.addEventListener('click', () => { filter = id; paint(); }); chips.appendChild(b); });
    box.append(el('p', 'dv-note', SCAN_NOTE), status, chips, lists, note, ind);
    function paint() {
      [...chips.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === filter)));
      if (!data) return;
      const v = scannerView(data, filter);
      status.textContent = v.status;
      lists.replaceChildren(...renderBlocks(v.blocks, {action: c => btn(c.text, 'dv-btn-small', () => pick(c.symbol))}));
      note.textContent = v.note;
    }
    function pick(s) {
      sym = s; if (stopInd) stopInd();
      ind.replaceChildren(el('p', 'dv-note', `Loading indicators for ${s}…`));
      stopInd = a.POLL.subscribe(`${a.API}/indicators/${encodeURIComponent(s)}`, 15000, d => ind.replaceChildren(...renderBlocks(indicatorsView(d, sym), {})), e => { ind.replaceChildren(el('p', 'dv-empty', `No indicator data for ${s} (${e?.message || 'network'}).`)); });
    }
    const stop = a.POLL.subscribe(`${a.API}/scanner`, 15000, d => { data = d; paint(); }, e => { status.textContent = scannerFail(e); });
    paint();
    return () => { stop(); if (stopInd) stopInd(); };
  };

  // ── Markets (workspace.js / option-alerts.js / related-charts.js: the same panel, moved; charts on your click) ───────────
  BUILDERS.markets = box => {
    const panel = document.querySelector('.markets-panel');
    if (!panel) { box.appendChild(el('p', 'dv-empty', 'Markets (watch) is not available in this build.')); return null; }
    root.MIA_DV_WATCH = true;   // index.html lets "Watch chart" / "Add contract" through from now on (they were held back at load)
    panel.hidden = false; panel.classList.add('dv-moved');
    box.append(el('p', 'dv-note', 'WATCH ONLY: a watched chart is never a trade approval. Charts open when you press Watch chart / Add contract or open a panel below.'), panel);
    return () => { panel.hidden = true; document.getElementById('app')?.appendChild(panel); };
  };

  // ── Diagnostics: signal engine (engine-strip.js source) and the decision audit trail (T-1607: auditView, its own read) ─
  BUILDERS.diagnostics = (box, a) => {
    const eng = el('div'), obs = el('div'), audit = el('div');
    box.append(el('h3', 'dv-rh3', 'Signal engine'), eng, obs, audit);
    const stopObs = a.POLL.subscribe(`${a.API}/observed-signals`, 30000, d => obs.replaceChildren(kvList(observedHitRateLines(d))),
      () => obs.replaceChildren(kvList(OBSERVED_FAIL)));
    const paintEngine = d => eng.replaceChildren(...renderBlocks(engineView(d), {}));
    const stopEng = a.POLL.subscribe('/api/orchestrator/signal-engine', 30000, paintEngine, () => paintEngine(ENGINE_DOWN));
    const stopAudit = a.POLL.subscribe(`${a.API}/history?limit=20`, 30000, d => audit.replaceChildren(...renderBlocks(auditView(d), {})),
      () => audit.replaceChildren(...renderBlocks(auditView(null), {})));
    return () => { stopEng(); stopObs(); stopAudit(); };
  };

  // ── Operations (T-1607: one view with the React Desk; the hidden copies of release-ui.js / operations.js are gone) ────
  BUILDERS.operations = (box, a) => {
    const rel = el('div'), health = el('div'), batch = el('div'), perf = el('div'), state = el('p', 'dv-note'); state.setAttribute('role', 'status');
    const run = btn(OPS_BATCH.label, 'dv-btn-small', null, a.readOnly() ? OPS_BATCH.readOnly : 'Measures every service once (probes, RAM, CPU, request timings)');
    run.disabled = a.readOnly();
    let summary = null, events = null, perfErr = null;
    const paintPerf = () => perf.replaceChildren(...renderBlocks(servicePerfView(summary, events, perfErr), {}));
    box.append(rel, health, batch, perf, run, state);
    const stops = [
      a.POLL.subscribe(`${a.API}/release`, 60000, d => rel.replaceChildren(...renderBlocks(releaseView(d), {})), () => rel.replaceChildren(...renderBlocks(releaseView(null), {}))),
      a.POLL.subscribe(`${a.API}/health`, 30000, d => health.replaceChildren(...renderBlocks(serviceHealthView(d), {})), () => health.replaceChildren(...renderBlocks(serviceHealthView(null), {}))),
      a.POLL.subscribe(`${a.API}/batch-health`, 60000, d => batch.replaceChildren(...renderBlocks(batchHealthView(d, null), {})), e => batch.replaceChildren(...renderBlocks(batchHealthView(null, e && e.message), {}))),
      a.POLL.subscribe('/api/operations/summary', 15000, d => { summary = d; perfErr = null; paintPerf(); }, e => { perfErr = (e && e.message) || 'Telemetry unavailable'; paintPerf(); }),
      a.POLL.subscribe('/api/operations/events', 15000, d => { events = d; paintPerf(); }, () => paintPerf()),
    ];
    run.addEventListener('click', async () => {
      if (run.disabled) return;
      run.disabled = true; state.textContent = OPS_BATCH.running;
      try { await fetch('/api/operations/batch', {method: 'POST'}); state.textContent = ''; } catch (e) { state.textContent = `${OPS_BATCH.label} failed: ${e.message}`; }
      finally { run.disabled = a.readOnly(); }
    });
    return () => stops.forEach(f => f());
  };

  // ── Where things moved (the mapping table) ───────────────────────────────────────────────────────────────────────────
  BUILDERS.map = box => {
    box.append(...renderBlocks(mapView().blocks, {open: id => open(id)}));
    return null;
  };

  const reviewApi = {show, hide, open: id => open(id), SECTIONS, MAP, contractName, closedTrackerReview, outcomeExitLines, counterfactualSummary, observedHitRateLines, paperIdeaTime, paperLedgerHref, ...VIEWS};
  if (root) root.MIA_DESK_REVIEW = reviewApi;
  if (typeof module !== 'undefined' && module.exports) module.exports = reviewApi;
})(typeof window !== 'undefined' ? window : null);
