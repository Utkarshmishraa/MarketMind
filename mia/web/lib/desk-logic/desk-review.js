"use strict";
// T-389.12 / T-1923: the Desk Review shows Today, Why no alert and Alert history. Other evidence lives on its approved page;
// Watching stays in its own Desk drawer. These view builders use existing read-only endpoints and do not place orders.
// Charts open only on demand. Decision support only: nothing here approves, orders or hides anything. Server text is
// written with textContent only. Loaded after desk-v2.js; it does nothing unless desk v2 calls show().
(function () {
  const F = require('./desk-format.js');
  const P = require('../ui-core/plain-words.js');   // T-2080: a run's failure in words (MemoryError -> words)
  const SECTIONS = Object.freeze([
    {id: 'today', title: 'Today', blurb: 'Today\'s summary and results by day: alert counts, outcomes, paper results and your trades. Read-only.'},
    {id: 'quiet', title: 'Why no alert', blurb: 'Per idea family: ideas found, alerts that reached you, what held the rest back and the backtest gate. Read-only.'},
    {id: 'alerts', title: 'Alert history', blurb: 'Every alert today, including grouped, capped and snoozed ones. CSV for study.'},
  ]);
  // T-1281 / T-1923: the three remaining Review views stay on the Desk. Moved sections live on their destination pages;
  // tests/t1281-desk-review-homes.test.js guards both the three-item menu and its homes.
  const HOMES = Object.freeze({
    today: 'KEEP', quiet: 'KEEP', alerts: 'KEEP',
  });
  // ── Closed-trade review from the Tracker's closed-leg record (8 Oct 2026: the card said UNAVAILABLE for fields the
  // record carries). Pure: rec = one item of GET /personal/closed (Tracker personal positions, fills basis); opts =
  // {candles: 1-minute candles [{time, open, high, low, close}] | null, candlesReason, seen: the /monitor row this page
  // saw while open, now}. A field that is really missing says UNAVAILABLE with the specific reason. Formulas from
  // docs/designs/T-400-risk-and-sizing.md 5.5. T-1525: the KEPT / BROKEN rule checks are the record's own `review` (the
  // Tracker's closed_rule_review), rendered by F.reviewLines; this card judges no rule.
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
    // T-1813: the stop R is measured from, its entry and the R itself are the Tracker's (personal_trades.closed_r, passed
    // through by /personal/closed); this card keeps no stop rule of its own
    const stop0 = isNum(c.r_stop) ? c.r_stop : null;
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
    const lines = [];
    const kv = (k, v, tone) => lines.push({k, v, tone: tone || ''});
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
    // trade R (T-400 5.5; T-1813: read from the Tracker, never recomputed here)
    const base = isNum(c.r_anchor) ? c.r_anchor : null;
    const riskPts = isNum(c.risk_per_unit) && c.risk_per_unit > 0 ? c.risk_per_unit : null;
    const tradeR = isNum(c.r_multiple) ? c.r_multiple : null, rNet = isNum(c.r_net) ? c.r_net : null;
    const stopFrom = c.r_stop_source === 'USER_AT_ENTRY' ? 'your stop as first recorded' : 'the MIA rule stop at entry';
    if (!isNum(stop0)) kv('Trade R', `trade R ${U('the Tracker record carries no stop at entry and you set none')}`);
    else if (!isNum(tradeR)) kv('Trade R', `trade R ${U('the Tracker gives no trade R for this leg')}`);
    else {
      kv('Trade R', `R-multiple ${sNum(tradeR)} gross${isNum(rNet) ? ` · ${sNum(rNet)} net` : ' · net UNAVAILABLE (charges unknown)'}. From the Tracker: risk per unit = ${px(riskPts)} (entry ${px(base)}, ${stopFrom} ${px(stop0)})${c.r_basis ? `; ${c.r_basis}` : ''}.`,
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
    // the rules: T-1525, the Tracker's own review of this leg (review.checks), rendered once by F.reviewLines
    kv('Alert vs your entry', o.seen?.idea ? 'linked MIA idea: see the case file on the desk' : 'no MIA alert: personal trade');
    const rv = F.reviewLines(c.review);
    rv.lines.forEach(l => kv(l.k, l.v, l.tone));
    const {broken, unchecked, toLearn, badge} = rv;
    return {name, tradingsymbol: c.tradingsymbol || null, lines, broken, unchecked, toLearn, badge, tradeR, rNet, gross, net, charges, mae, mfe, stop0: isNum(stop0) ? stop0 : null,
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
        {k: 'Gross (completed legs, from entry)', v: sRupeesV(mi.gross)}, {k: 'Open P&L (from entry, latest price)', v: sRupeesV(mi.open)},
        {k: 'Charges paid today', v: isNum(mi.charges) ? `₹${mi.charges.toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` : '—'},
        {k: 'Day net (Kite positions P&L − charges)', v: isNum(mi.net) ? `${sRupeesV(mi.net)}${mi.netLabel ? ` · ${mi.netLabel}` : ''}` : `— ${mi.netReason || ''}`.trim(),
          tone: isNum(mi.net) ? (mi.net < 0 ? 'crit' : 'info') : ''},
        {k: 'Today\'s move from the previous close (not the day net)', v: sRupeesV(mi.m2m)}]});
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
  // T-1850: the OPEN alert candidates of the nightly search (GET /alert-review/candidates, REPLAY / SIMULATED). A card per
  // candidate: the flaw it targets, the one parameter it changes, development and holdout against the current rules.
  // Approve is disabled with the server's reason until the evidence bar is met (approve_allowed); Reject needs a
  // written reason. A decision is recorded only: nothing live changes (a ticket, the gate and a deploy follow).
  const CANDIDATE_TEXT = Object.freeze({none: 'No candidate waiting: the nightly search has found no parameter set that beat the current rules on the holdout.',
    saved: d => `Recorded: ${d === 'REJECT' ? 'rejected' : 'approved'}. Nothing live changed.`, failed: m => `Not recorded: ${m}`,
    reason: 'Write why (at least a few words)'});
  const periodText = p => {
    if (!p || !p.current || !p.candidate) return 'not scored';
    const e = v => F.signedMoney(v);   // "—" when not a number
    return `${p.candidate.trades} trades · expectancy ${e(p.candidate.expectancy_rupees)} vs ${e(p.current.expectancy_rupees)} now (per trade, after costs)`;
  };
  /** d = the candidates body (or null) -> {status, note, cards: [{id, title, lines: [{k, v}], approve: {disabled, title}}]}. */
  function candidatesView(d) {
    const list = Array.isArray(d?.candidates) ? d.candidates : [];
    return {status: d?.label || 'REPLAY / SIMULATED', note: d?.note || '', empty: list.length ? '' : CANDIDATE_TEXT.none,
      cards: list.map(c => {
        const r = c.result || {};
        return {id: c.evaluation_id, title: `${FLAW_TITLES[c.tag] || F.words(c.tag)}: ${c.param} → ${JSON.stringify(c.value)}`,
          lines: [{k: 'Development', v: periodText(r.development)}, {k: 'Holdout (scored once)', v: periodText(r.holdout)},
            {k: 'Holdout trades', v: String(c.holdout_trades ?? '—')}, {k: 'Forward paper track', v: (r.forward ? `${r.forward.sessions} sessions · ${r.forward.trades} trades` : 'not started')}],
          approve: {disabled: !c.approve_allowed, title: c.approve_allowed ? 'Records your approval only; a ticket, the gate and a deploy follow' : (c.approve_blocked_reason || 'not allowed yet')}};
      })};
  }
  // T-1346: the nightly candidate search's stored result, in the server's plain words (never 'not built')
  const CANDIDATE_TAGS = {OPEN: ['to decide', 'act'], NONE_OPEN: ['nothing to decide', 'mute'], UNAVAILABLE: ['not available', 'warn']};
  const candidatesCard = c => ({testid: 'flaw-candidates', title: 'Tuning candidates', tag: CANDIDATE_TAGS[c?.status] || CANDIDATE_TAGS.UNAVAILABLE,
    blocks: [{t: 'note', text: c?.note || 'The tuning-candidate results could not be read; check Operations.'}]});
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
    items.push(candidatesCard(d.candidates));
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

  // ── T-1392: Test a day (GET / POST /test-day/runs, GET .../desk?at=): the one runner, one view ─────────────────────
  const TEST_DAY_TEXT = Object.freeze({queued: 'Queued: the night worker starts it within a minute (never inside the change freeze).',
    failed: m => `The run did not start: ${m}`, none: 'No day tested yet. Pick a recorded day and press Run this day.',
    unconfigured: 'Test a day is not set up on this machine.', unavailable: m => `Test a day unavailable: ${m}`});
  const DAY_STATE = Object.freeze({QUEUED: 'waiting for the worker', RUNNING: 'running', DONE: 'finished', FAILED: 'failed', REFUSED: 'refused (change freeze)'});
  const countsText = o => Object.entries(o || {}).sort(([x], [y]) => x.localeCompare(y)).map(([k, n]) => `${F.words(k).toLowerCase()} ${n}`).join(' · ');
  /** body = GET /test-day/runs (or null), t = /test-mode, readOnly -> {blocks, days, run: {disabled, title}, rows}.
   *  The Run button is disabled with its reason: read-only screen, TEST off (the live session), not set up, inside the
   *  change freeze (the server's window), or a run already waiting / running. */
  function testDayView(body, t, readOnly) {
    const gate = F.testGate(t);
    const runs = Array.isArray(body?.runs) ? body.runs : [];
    const busy = runs.find(r => r.state === 'QUEUED' || r.state === 'RUNNING') || null;
    const fz = body?.freeze || null;
    const why = readOnly ? 'Read-only here: run it on the desk PC' : !gate.available ? (gate.reason || 'TEST data is off now')
      : body && body.configured === false ? TEST_DAY_TEXT.unconfigured
        : fz?.held ? `Runs outside ${fz.start}–${fz.end} IST on trading days (the change freeze): a run is heavy`
          : busy ? `One run at a time: ${busy.session} is ${DAY_STATE[busy.state]}` : '';
    const rows = runs.map(r => {
      const s = r.summary || null;
      const facts = s ? [`${s.alerts} alert${s.alerts === 1 ? '' : 's'}`, `${s.watch_only} watch only`, s.diff ? `vs live: ${countsText(s.diff)}` : (s.live_unavailable ? `vs live: ${s.live_unavailable}` : ''),
        s.status === 'CLEAR' ? 'data complete' : s.status === 'DATA_GAP' ? 'data gaps (see report)' : s.status ? String(s.status).toLowerCase() : ''].filter(Boolean).join(' · ') : '';
      return {id: r.run_id, session: r.session, state: r.state, window: r.window || null,
        text: `${r.session} · ${DAY_STATE[r.state] || String(r.state || 'unknown').toLowerCase()}${facts ? ` · ${facts}` : ''}${r.error ? ` · ${runError(r.error)}` : ''}`,
        canShow: r.state === 'DONE' && Boolean(r.window) && gate.available};
    });
    return {blocks: [{t: 'kv', rows: [{k: 'Label', v: body?.label || 'TEST / HISTORICAL REPLAY (SIMULATED)'},
      {k: 'Change freeze', v: fz ? (fz.held ? `now (${fz.start}–${fz.end} IST)` : fz.start ? `${fz.start}–${fz.end} IST on trading days` : 'not today') : '—'}]},
      ...(rows.length ? [] : [{t: 'empty', text: TEST_DAY_TEXT.none}])],
      days: (Array.isArray(body?.days) ? body.days : []), run: {disabled: Boolean(why), title: why || 'Runs the day in the jobs container (SIMULATED, temporary stores, no Kite, no orders)'}, rows};
  }
  /** T-2080: a run's failure reason in words (the shared plain-words map: "MemoryError" -> "ran out of its memory allowance"). */
  const runError = e => (e ? P.plainCode(String(e)) : '');
  /** T-1946 / T-2080: the run TEST data shows when none is picked: the newest finished run with a window ({id, session,
   *  window}), or null. `runs` = GET /test-day/runs body (newest first). */
  function testDayLatest(body) {
    const r = (Array.isArray(body?.runs) ? body.runs : []).find(x => x.state === 'DONE' && x.window && x.run_id);
    return r ? {id: r.run_id, session: r.session, window: r.window} : null;
  }
  /** T-1946: TEST data with no finished run: why (the newest run's failure, in words) and how to start one. */
  function testDayNoRun(body) {
    const last = (Array.isArray(body?.runs) ? body.runs : [])[0] || null;
    const why = !last ? '' : last.state === 'FAILED' || last.state === 'REFUSED'
      ? ` The last run (${F.sessionDay(last.session)}) ${last.state === 'REFUSED' ? 'was refused' : 'stopped'}: ${runError(last.error) || 'no reason recorded'}.`
      : ` A run of ${F.sessionDay(last.session)} is ${DAY_STATE[last.state] || String(last.state || '').toLowerCase()}.`;
    const fz = body?.freeze;   // the server's change-freeze window (market_schedule), never a time written here
    const when = fz?.start && fz?.end ? ` (outside ${fz.start}–${fz.end} IST on trading days)` : '';
    return `No finished Test-a-day run yet.${why} To start one: Backtest › Test a day, pick a recorded day and press Run this day${when}.`;
  }
  /** The slider's instants of a run: every minute of its window, as epoch ms. */
  function testDaySteps(window) {
    const a = Date.parse(window?.start || ''), b = Date.parse(window?.end || '');
    if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return [];
    const out = [];
    for (let t = a; t <= b; t += 60000) out.push(t);
    return out;
  }
  /** The TEST line while the Desk shows a Test-a-day run at the slider time. */
  const testDayBanner = (run, atMs) => `TEST DATA · Test a day of ${run.session} at ${F.hhmm(new Date(atMs).toISOString())} IST (SIMULATED) · never forwarded, never approvable · press Live to return`;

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
  /** The session before today (IST) that the Day replay offers first (YYYY-MM-DD), from the served session days
   *  (schedule.session_days.days); '' when they cannot say (the trader picks). Time-awareness G10 #3: was the UTC date of
   *  `now - 24 h` with a weekday skip (before 05:30 IST "yesterday" was two days back; holidays were offered). */
  function replayDefaultDate(nowMs, days) {
    return F.servedSession(days, F.todayIst(nowMs), -1).day || '';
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

  const VIEWS = {summaryView, outcomesView, outcomesFail, quietView, quietFail, flawsView, candidatesView, CANDIDATE_TEXT, alertsView, alertsCsvHref,
    watchingView, testDayView, testDaySteps, testDayLatest, testDayNoRun, testDayBanner, TEST_DAY_TEXT, REPLAY_TFS, REPLAY_TEXT, replayDefaultDate, replayBars, replayDetail, replaySummary};
  module.exports = {SECTIONS, HOMES, momentHref, spanText, contractName, closedTrackerReview, outcomeExitLines, counterfactualSummary, ...VIEWS};
})();
