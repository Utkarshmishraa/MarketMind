"use strict";
// T-389.12 / T-1923: the Desk Review shows Today, Why no alert and Alert history. Other evidence lives on its approved page;
// Watching stays in its own Desk drawer. These view builders use existing read-only endpoints and do not place orders.
// Charts open only on demand. Decision support only: nothing here approves, orders or hides anything. Server text is
// written with textContent only. Loaded after desk-v2.js; it does nothing unless desk v2 calls show().
(function () {
  const F = require('./desk-format.js');
  const P = require('../ui-core/plain-words.js');   // T-2080: a run's failure in words (MemoryError -> words)
  const SECTIONS = Object.freeze([
    // T-2507 (design 8.6): Today is the ideas' own outcomes only; paper results live on Backtest > Paper and your trades on Trades
    {id: 'today', title: 'Today', blurb: 'What each idea did, results by day: target 1 or stop first, R and rupees after costs per idea. Read-only.'},
    {id: 'quiet', title: 'Why no alert', blurb: 'Per idea family: ideas found, alerts that reached you, what held the rest back and the backtest gate. Read-only.'},
    {id: 'alerts', title: 'Alert history', blurb: 'Every alert today, including grouped, capped and snoozed ones. CSV for study.'},
  ]);
  // T-1281 / T-1923: the three remaining Review views stay on the Desk. Moved sections live on their destination pages;
  // tests/t1281-desk-review-homes.test.js guards both the three-item menu and its homes.
  const HOMES = Object.freeze({
    today: 'KEEP', quiet: 'KEEP', alerts: 'KEEP',
  });
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  // T-2507 wave 1 (audit M5): the shared number formats (lib/ui-core/money.js: half up and binary-safe, 262.725 -> 262.73;
  // the true minus sign; "—" for a missing value), no local copies
  const {sentenceMoney, signedNumber, percentOf} = require('../ui-core/money.js');
  const {sessionStep} = require('../market-calendar.js');
  const {alertChartHref} = require('../alert-chart-link.js');   // Part 9: the one alert -> Charts link
  // T-2642 Part 8: TEST rows are recorded sessions replayed: the one vocabulary's label (lib/ui-core/provenance.js)
  const {provenanceLabel} = require('../ui-core/provenance.js');
  const REPLAY_WORDS = provenanceLabel('TEST DATA', 'market');
  const TEST_DATA = `TEST DATA · ${REPLAY_WORDS}`;
  // T-558 (review 9 Oct F5): the row's R / ₹ are the ACTUAL result at the idea's own exit; "if booked at T1" is a separate,
  // labelled COUNTERFACTUAL line, never mixed into what happened. Pure (tested in tests/test_t558_outcomes_honest.js).
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  const outcomeExitLines = r => {
    const out = [];
    if (r.exit_reason) out.push({k: 'Exit (actual)', v: `${r.exit_reason} · ${signedNumber(r.r_multiple, 2, ' R')}${fin(r.net_rupees_1_lot) ? ` · ₹ ${signedNumber(r.net_rupees_1_lot, 0)} after costs` : ''}`});
    else if (r.outcome === 'T1_BEFORE_STOP') out.push({k: 'Exit (actual)', v: 'still open after T1 (stop at cost, nothing booked yet)'});
    const ee = r.exit_efficiency;   // T-824: RESEARCH, never a gate
    if (ee && fin(ee.value)) out.push({k: 'Exit efficiency (research)', v: `${Math.round(ee.value * 100)}% of the best ${signedNumber(ee.best_r, 2, ' R')} kept (net ${signedNumber(ee.net_r, 2, ' R')} after costs) · RESEARCH`});
    else if (ee && ee.reason && !fin(ee.value)) out.push({k: 'Exit efficiency (research)', v: `not computable: ${ee.reason}`});
    if (r.outcome === 'T1_BEFORE_STOP' && fin(r.counterfactual_t1_exit_r)) {
      out.push({k: 'If booked at T1 (counterfactual)', v: `${signedNumber(r.counterfactual_t1_exit_r, 2, ' R')}${fin(r.counterfactual_t1_exit_net_rupees_1_lot) ? ` · ₹ ${signedNumber(r.counterfactual_t1_exit_net_rupees_1_lot, 0)} after costs` : ''} · COUNTERFACTUAL, not what the idea did`, tone: 'act'});
    }
    return out;
  };
  const counterfactualSummary = s => {
    const cf = s?.counterfactual_t1_exit || {}, act = s?.realised_r || {};
    const lines = [{k: 'Actual R (sum)', v: fin(act.sum) ? `${signedNumber(act.sum, 2, ' R')} over ${act.n} closed` : '—'}];
    if (fin(cf.r_sum)) lines.push({k: 'If every T1 had been booked (counterfactual)', v: `${signedNumber(cf.r_sum, 2, ' R')} over ${cf.n}${fin(cf.net_rupees_1_lot) ? ` · ₹ ${signedNumber(cf.net_rupees_1_lot, 0)} 1 lot after costs` : ''} · COUNTERFACTUAL, not part of the totals above`, tone: 'act'});
    const ee = s?.exit_efficiency;   // T-824: RESEARCH, with n; no number below the sample floor
    if (ee) lines.push({k: 'Exit efficiency (research)', v: fin(ee.median) ? `median ${Math.round(ee.median * 100)}% of the best move kept · n ${ee.n} · RESEARCH` : `${ee.state} · RESEARCH`});
    if (s?.t1_then_trailed_at_cost) lines.push({k: 'T1 then trailed at cost', v: `${s.t1_then_trailed_at_cost} idea(s) touched T1 and closed at about entry: nothing is booked at T1`});
    return lines;
  };
  // T-1059 (owner 19 Oct, from the friend's audit ledger) / T-1062 / Part 9 (owner 4 Nov 2026: one navigation path):
  // where a row's moment opens: the Charts page through the one alert link (lib/alert-chart-link.js): the contract and
  // its underlying, the entry minute centred and marked, the idea's levels only when they are prices of the opened chart
  // (an option's premiums on its own chart, a stock idea's on the stock). Pure (tested).
  const finite = v => typeof v === 'number' && Number.isFinite(v);   // num() is defined after the test export below
  function momentHref(r) {
    if (!r || !r.symbol) return null;
    const contract = r.tradingsymbol && r.tradingsymbol !== r.symbol ? r.tradingsymbol : null;
    // an option's premium levels only on the option's own chart (never on the underlying's)
    const lv = contract || r.strike == null ? [r.entry, r.stop, (r.targets || [])[0]] : [];
    return alertChartHref({symbol: r.symbol, contract, exchange: r.exchange, strike: r.strike, optionType: r.option_type, expiry: r.expiry,
      timeframe: r.timeframe, at: r.entry_at || r.triggered_at, what: 'entry',
      entry: finite(lv[0]) ? lv[0] : null, stop: finite(lv[1]) ? lv[1] : null, t1: finite(lv[2]) ? lv[2] : null});
  }
  // "09:30 → 11:00 · 1 h 30 min": the entry and exit times and how long the idea ran (null pieces left out)
  function spanText(r, F) {
    const a = r.entry_at || r.triggered_at, b = r.exit_at || r.outcome_at;
    const mins = finite(r.minutes_to_outcome) ? r.minutes_to_outcome : (a && b ? (Date.parse(String(b).replace(' ', 'T')) - Date.parse(String(a).replace(' ', 'T'))) / 60000 : null);
    const dur = finite(mins) && mins >= 0 ? (mins >= 60 ? `${Math.floor(mins / 60)} h ${Math.round(mins % 60)} min` : `${Math.round(mins)} min`) : null;
    return [a ? F.istClock(a) : null, b ? `→ ${F.istClock(b)}` : '→ still open', dur].filter(Boolean).join(' ');
  }
  // ── T-1601: the Review sections as pure views, one builder for both Desks (the BUILDERS below draw them with
  // renderBlocks; the React Desk's ReviewDrawer draws the same blocks). A view is {status, blocks}; a block is one of
  //   {t: 'h3' | 'note' | 'empty' | 'banner', text}   {t: 'kv', rows: [{k, v, tone}]}   {t: 'list', items: [text]}
  //   {t: 'table', headers, rows: [[cell]]}   {t: 'details', summary: [cell], blocks}   {t: 'fold', summary, items: [details]}
  //   {t: 'cards', items: [{title, tag: [text, tone], blocks}]}   {t: 'cols', items: [{blocks}]}
  // and a cell is a string, {text, strong, num} | {tag, tone} | {href, text} | {select: rowKey, text} | {action, text}.
  // Every testid the old Review carried rides on the block (`testid`, `kind`). Words only from the service and the model.
  // Results by day (GET /session-outcomes?date=)
  const OUTCOME = {T1_BEFORE_STOP: ['T1 before stop', 'info'], STOP_FIRST: ['Stop first', 'crit'], EXPIRED: ['Expired', 'act'], OPEN: ['Open', 'mute'], NOT_ENTERED: ['Not entered', 'mute']};
  function outcomesView(d, day) {
    const s = d.summary || {}, k = s.counts || {};
    const ex = Object.entries(s.excluded_from_live || {});
    const b = [];
    if (ex.length) b.push({t: 'banner', kind: 'test', text: `${ex.map(([p, n]) => `${n} ${p}`).join(' · ')} row(s) below are NOT live and are excluded from the totals.`});
    b.push({t: 'kv', rows: [{k: 'Triggered', v: String(k.triggered || 0)}, {k: 'T1 before stop', v: String(k.t1_before_stop || 0)}, {k: 'Stop first', v: String(k.stop_first || 0)},
      {k: 'Expired', v: String(k.expired || 0)}, {k: 'Open', v: String(k.open || 0)}, {k: 'Not entered', v: String(k.not_entered || 0)},
      {k: 'Win rate', v: isNum(s.win_rate) ? `${Math.round(s.win_rate * 100)}%` : '—'},
      {k: 'Net ₹ 1 lot (after costs)', v: isNum(s.net_rupees_1_lot) ? `${signedNumber(s.net_rupees_1_lot, 0)} (known for ${s.rupees_known ?? '?'} of ${k.entered ?? '?'})` : '—'},
      ...counterfactualSummary(s)]});
    const fam = Object.entries(s.by_family || {}), why = Object.entries(s.by_reason || {});
    b.push({t: 'kv', rows: [{k: 'By idea type', v: fam.length ? fam.map(([f, x]) => `${F.words(f)}: ${x.t1} T1 · ${x.stop_first} stop · ${x.expired} expired · ${x.open} open`).join(' | ') : 'none yet'},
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
        {text: isNum(r.entry) && r.entry > 0 ? `${F.price(r.entry)} / ${F.price(r.stop)} / ${F.price((r.targets || [])[0])}` : 'levels set at entry', num: true}, {tag: out[0], tone: out[1]}, {text: signedNumber(r.r_multiple, 2, ' R'), num: true},
        {text: isNum(r.net_rupees_1_lot) ? `₹ ${signedNumber(r.net_rupees_1_lot, 0)}` : '₹ —', num: true}];
      if (r.exit_reason && r.outcome === 'T1_BEFORE_STOP') sum.push({tag: r.exit_reason, tone: 'mute'});
      if (isNum(r.mfe_r)) sum.push({text: `best ${signedNumber(r.mfe_r, 2, ' R')}`, num: true});
      const href = momentHref(r);
      if (href) sum.push({href, text: 'Chart at entry ↗'});
      if (r.provenance && r.provenance !== 'LIVE') sum.push({tag: r.provenance, tone: 'test'});
      const g = r.gates || {};
      return {t: 'details', summary: sum, blocks: [{t: 'kv', rows: [{k: 'Regime', v: F.words(r.regime_label || r.regime?.market_regime) || 'not recorded'},
        {k: 'Backtest gate', v: g.backtest ? [g.backtest.verdict, g.backtest.code, g.backtest.mode && `(${g.backtest.mode})`].filter(Boolean).join(' ') : 'not recorded'},
        {k: 'Risk gate at entry', v: g.risk ? [g.risk.verdict, (g.risk.failed || []).length ? `failed ${g.risk.failed.join(', ')}` : null].filter(Boolean).join(' · ') : 'not recorded'},
        {k: 'Targets · lot', v: `${(r.targets || []).map(F.price).join(' / ') || '—'} · lot ${isNum(r.lot_size) ? r.lot_size : '—'}`},
        {k: 'Excursion (paper)', v: `best ${signedNumber(r.mfe_r, 2, ' R')} · worst ${signedNumber(r.mae_r, 2, ' R')}`},
        ...outcomeExitLines(r),
        ...(r.failure_code ? [{k: 'Why it failed', v: `${F.words(r.failure_code)}: ${r.failure_reason || ''}`, tone: 'act'}] : []),
        {k: 'Rupees, 1 lot', v: isNum(r.net_rupees_1_lot) ? `gross ${signedNumber(r.gross_rupees_1_lot, 2)} − costs ${F.price(r.costs_rupees_1_lot)} = ${signedNumber(r.net_rupees_1_lot, 2)}` : 'not computable from the stored evidence'}]}]};
    };
    const entered = items.filter(r => r.outcome !== 'NOT_ENTERED'), never = items.filter(r => r.outcome === 'NOT_ENTERED');
    if (items.length) {
      const list = entered.map(item);
      if (never.length) list.push({t: 'fold', testid: 'never-entered', summary: `${never.length} idea${never.length === 1 ? '' : 's'} never reached an entry (no result)`, items: never.map(item)});
      b.push({t: 'rlist', items: list});
    }
    return {status: `Session ${d.session || day} · updated ${F.istClock(d.as_of)} IST · ${d.note || ''} Decision support · outcome record · not orders.`, blocks: b};
  }

  // Why no alert, per idea family (GET /ideas/why-quiet?session=)
  // T-3111: the end of the day (GET /list/why-quiet/day): what fired, what it did on paper, why anything was held
  const dayPaper = p => {
    if (!p) return 'not known';
    const r = Number.isFinite(p.net_r) ? `${p.net_r >= 0 ? '+' : ''}${p.net_r.toFixed(2)} R net` : null;
    const words = [r, p.last_event ? F.words(p.last_event).toLowerCase() : null, !r && !p.last_event && p.status ? F.words(p.status).toLowerCase() : null].filter(Boolean).join(' · ');
    return `${words || 'no result yet'} (paper)`;
  };
  function dayStoryView(d) {
    const rows = Array.isArray(d && d.ideas) ? d.ideas : [];
    const held = rows.filter(r => r.held && !r.held.ready).length;
    return {status: `${rows.length} idea${rows.length === 1 ? '' : 's'} · ${held} not ready at the last check. ${d?.ledger_built_at ? 'Paper figures: nightly ledger, simulated.' : "Tonight's paper ledger is not built yet; simulated."}`,
      blocks: rows.length ? [{t: 'table', testid: 'why-quiet-day', head: true, headers: ['First alert', 'Contract', 'What fired', 'On paper', 'Last check', 'Why'],
        rows: rows.map(r => [r.fired?.[0]?.at ? F.istClock(r.fired[0].at) : 'no alert', r.contract || r.symbol || '—',
          (r.fired || []).map(a => F.words(a.kind).toLowerCase()).join(', ') || 'nothing', dayPaper(r.paper), r.held?.words || 'not recorded', r.held?.reason || ''])}]
        : [{t: 'empty', text: 'No alert and no stored check for this session (checks are stored from 7 Nov 2026).'}]};
  }
  function quietView(d, day) {
    if (d.state === 'UNAVAILABLE') return {status: null, blocks: [{t: 'empty', text: `Why-no-alert summary unavailable: ${d.reason || 'no reason given'}`}]};
    const gateText = g => (!g ? 'not recorded' : [g.verdict, g.code, g.mode && `(${g.mode})`].filter(Boolean).join(' ') || 'not recorded');
    const rows = Array.isArray(d.families) ? d.families : [];
    // T-2920 (follow-up of T-2913, owner 5 Nov 12:40: "37 ideas vs 63 held back" did not add up): the row reads
    // setups found = alerted + held back + waiting (the server's fields); an answer without them shows "—", never a sum
    const count = v => (typeof v === 'number' && Number.isFinite(v) ? String(v) : '—');
    // T-2951: the same counts per asset lane first (the server's by_lane; index options first), so index ideas are never
    // buried among stock options; an answer without by_lane shows no lane table
    const LANE_ORDER = ['INDEX_OPTION', 'STOCK_OPTION', 'STOCK', 'OTHER'];
    const lanes = d.by_lane && typeof d.by_lane === 'object' ? LANE_ORDER.filter(k => d.by_lane[k]).map(k => [k, d.by_lane[k]]) : [];
    const laneBlock = lanes.length ? [{t: 'table', testid: 'why-quiet-lanes', head: true,
      headers: ['Asset', 'Setups found', 'Alerted', 'Held back', 'Waiting for entry'],
      rowData: lanes.map(([k]) => ({lane: k})),
      rows: lanes.map(([, l]) => [String(l.label || '').replace(/^./, c => c.toUpperCase()), count(l.setups), count(l.alerted), count(l.held), count(l.waiting)])}] : [];
    return {status: `Session ${d.session || day} · updated ${F.istClock(d.as_of)} IST · ${d.basis || ''}`,
      blocks: rows.length ? [...laneBlock, {t: 'table', testid: 'why-quiet', head: true,
        headers: ['Idea family', 'Setups found', 'Alerted', 'Held back', 'Waiting for entry', 'Backtest gate', 'Why'],
        rowData: rows.map(r => ({family: r.family})), rows: rows.map(r => [F.words(r.family), count(r.setups), String(r.alerted || 0), String(r.held || 0),
          count(r.waiting), r.gate_text || gateText(r.gate), r.verdict || ''])}]
        : [{t: 'empty', text: 'No idea family produced anything on this session yet.'}]};
  }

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
    return `${counts} (${pc(c.hit_rate)}${ci})${c.net_rupees_1_lot == null ? '' : ` · net ${sentenceMoney(c.net_rupees_1_lot, {sign: true})} (1 lot, paper)`}`;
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
    const e = v => sentenceMoney(v, {sign: true});   // "—" when not a number
    return `${p.candidate.trades} trades · expectancy ${e(p.candidate.expectancy_rupees)} vs ${e(p.current.expectancy_rupees)} now (per trade, after costs)`;
  };
  const periodShort = p => (!p || !p.current || !p.candidate ? 'Not scored' : `${p.candidate.trades} trades · ${sentenceMoney(p.candidate.expectancy_rupees, {sign: true})}`);
  /** d = the candidates body (or null) -> {status, note, cards: [{id, title, rows: [{k, label, value, sentence}], approve:
   *  {disabled, title}}]}. T-2532: each row is a glance row (a short value; the full line is its sentence). */
  function candidatesView(d) {
    const list = Array.isArray(d?.candidates) ? d.candidates : [];
    return {status: d?.label || 'REPLAY / SIMULATED', note: d?.note || '', empty: list.length ? '' : CANDIDATE_TEXT.none,
      cards: list.map(c => {
        const r = c.result || {};
        return {id: c.evaluation_id, title: `${FLAW_TITLES[c.tag] || F.words(c.tag)}: ${c.param} → ${JSON.stringify(c.value)}`,
          rows: [{k: 'dev', label: 'Development', value: periodShort(r.development), sentence: `Development: ${periodText(r.development)}`},
            {k: 'holdout', label: 'Holdout (scored once)', value: periodShort(r.holdout), sentence: `Holdout (scored once): ${periodText(r.holdout)}`},
            {k: 'holdout-n', label: 'Holdout trades', value: String(c.holdout_trades ?? '—')},
            {k: 'forward', label: 'Forward paper track', value: (r.forward ? `${r.forward.sessions} sessions · ${r.forward.trades} trades` : 'Not started')}],
          approve: {disabled: !c.approve_allowed, title: c.approve_allowed ? 'Records your approval only; a ticket, the gate and a deploy follow' : (c.approve_blocked_reason || 'not allowed yet')}};
      })};
  }
  // Owner 5 Nov 2026 ("Alert Flaws UI is too wide to display data which is not understandable"): ONE compact row per
  // flaw, ranked by harm. The figure the old cards called "ended" is the paper ledger's target-1-first rate: of the
  // decided paper outcomes (target 1 first / stop first / expired, one per successor chain), the share that hit target
  // 1 before the stop. The verdict is the server's (ideas/alert_review.py effects: a two-proportion test, Holm across
  // the testable flaws): "hurts" / "helps" with the point difference, "no clear effect", or "too few to tell" (no
  // difference shown when a side is below the minimum sample).
  const VERDICTS = Object.freeze({
    HURTS: {rank: 0, tone: 'act', text: e => `hurts · ${signedNumber(Math.round(e.diff_pts), 0, ' pts')}`},
    NO_CLEAR_EFFECT: {rank: 1, tone: 'mute', text: () => 'no clear effect'},
    HELPS: {rank: 2, tone: 'ok', text: e => `helps · ${signedNumber(Math.round(e.diff_pts), 0, ' pts')}`},
    TOO_FEW: {rank: 3, tone: 'mute', text: () => 'too few to tell'},
    NONE: {rank: 4, tone: 'mute', text: () => 'not compared yet'},
  });
  const sentenceCase = t => (t ? `${String(t).charAt(0).toUpperCase()}${String(t).slice(1)}` : '');
  /** One flaw of the board -> its compact row (pure). */
  function flawRow(x) {
    const checked = x.chains.TAGGED + x.chains.CLEAR;
    const e = x.effect || null;
    const key = e && VERDICTS[e.verdict] ? e.verdict : 'NONE';
    const v = VERDICTS[key];
    const both = x.tagged?.status === 'OK' && x.untagged?.status === 'OK';
    const short = c => (!c || !c.n ? 'none decided' : `${c.n} decided`);
    // two short parts (a card face holds at most layout.json glanceWords words an element): "hit target 1: 30%" "vs 43% without it"
    const compare = both ? [`hit target 1: ${percentOf(x.tagged.hit_rate)}`, `vs ${percentOf(x.untagged.hit_rate)} without it`]
      : [x.tagged?.status !== 'OK' ? `with it: ${short(x.tagged)}` : `without it: ${short(x.untagged)}`, 'too few to compare'];
    const verdictTitle = key === 'HURTS' || key === 'HELPS' ? `A real difference after allowing for many flaws tested at once (${e.basis}). It goes with the result; that does not prove it causes it.`
      : key === 'NO_CLEAR_EFFECT' ? `${signedNumber(e.diff_pts, 1, ' points')}: within what chance gives after allowing for many flaws tested at once (${e.basis}).`
        : key === 'TOO_FEW' ? `Not enough decided paper outcomes on both sides to compare (minimum ${x.tagged?.min_n ?? 'the review minimum'} each).`
          : 'The review has not compared this flaw yet.';
    return {tag: x.tag, testid: `flaw-${x.tag}`, title: FLAW_TITLES[x.tag] || F.words(x.tag), kind: (FLAW_KIND[x.kind] || [F.words(x.kind || '')])[0],
      meaning: x.meaning_short || '', meaningTitle: sentenceCase(x.meaning), count: `${x.chains.TAGGED} of ${checked} alerts`, compare,
      compareTitle: `With the flaw: ${flawOutcome(x.tagged)}. Without it: ${flawOutcome(x.untagged)}.`,
      verdict: {key, text: v.text(e), tone: v.tone, title: verdictTitle}, diff: e && isNum(e.diff_pts) ? e.diff_pts : 0, flagged: x.chains.TAGGED,
      unchecked: x.chains.UNAVAILABLE, uncheckedTitle: (x.unavailable_reasons || []).map(u => `${u.n} × ${u.reason}`).join('; ')};
  }
  /** Ranked by harm: hurts (largest drop first), no clear effect (larger drop first), helps, too few (most flagged
   *  first); the review's own order breaks ties. Pure. */
  function rankFlaws(rows) {
    const byCount = k => k === 'TOO_FEW' || k === 'NONE';
    return rows.map((r, i) => ({r, i})).sort((a, b) => (VERDICTS[a.r.verdict.key].rank - VERDICTS[b.r.verdict.key].rank)
      || (byCount(a.r.verdict.key) ? b.r.flagged - a.r.flagged : a.r.diff - b.r.diff) || a.i - b.i).map(x => x.r);
  }
  /** d = GET /alert-review/board -> {status, statusTitle, rows (ranked), notes}; {empty} when no review is stored. */
  function flawsView(d) {
    if (d.status !== 'OK') return {status: '', empty: `Not available yet: ${d.reason || 'no alert review stored'}`, rows: [], notes: []};
    const first = d.sessions[0], last = d.sessions[d.sessions.length - 1];
    const rows = rankFlaws(d.tags.map(flawRow));
    const basis = d.tags.find(t => t.effect?.basis)?.effect.basis;
    const notes = [{k: 'measure', label: 'What the comparison counts', sentence: 'Of the decided paper outcomes (target 1 first, stop first or expired; repeats counted once), the share that hit target 1 before the stop, for alerts with the flaw against alerts without it.'},
      {k: 'verdict', label: 'How the verdict is decided', sentence: basis ? sentenceCase(basis) : ''},
      {k: 'comparisons', label: 'Many flaws tested at once', sentence: d.multiple_comparisons}, {k: 'note', label: 'About this review', sentence: d.note}]
      .filter(r => r.sentence);
    // T-2532: the status on the face is short; the span and the repeats rule are its tooltip
    return {status: `${d.label} · ${d.chains} alerts`,
      statusTitle: `${d.label} · ${first === last ? first : `${first} to ${last}`} · ${d.chains} alerts (repeats counted once)`, rows, notes};
  }

  // Alert history (GET /alerts/history?date=): every alert today and what became of it. T-3111: "seen" = a person pressed Seen
  // or cleared it, the only proof anyone saw it; nothing is called "shown".
  const shownAs = r => [r.acked && 'seen', r.snoozed && 'snoozed', r.collapsed && 'grouped', r.capped && 'over the cap'].filter(Boolean).join(' · ') || 'no one marked it seen';
  function alertsView(d, cap) {
    const items = (d && d.items) || [];
    return {capText: `Alerts/day cap: ${cap ? cap : 'no cap'} (change it in the ? menu; your own-trade alerts are never capped)`,
      status: `Today: ${d?.count ?? items.length} · critical ${d?.by_tier?.critical ?? 0} · action ${d?.by_tier?.action ?? 0} · info ${d?.by_tier?.info ?? 0}. Study data: every alert generated today.`,
      blocks: [items.length ? {t: 'table', headers: ['Time', 'Tier', 'Type', 'Symbol', 'Seen', 'Summary', 'Chart'],
        rows: items.map(r => [F.istClock(r.event_at), r.tier, F.words(r.event_type).toLowerCase(), r.name || r.tradingsymbol || r.symbol || '—', shownAs(r), r.summary || '', alertChart(r)])}
        : {t: 'empty', text: 'No alerts recorded today yet.'}]};
  }
  /** Part 9: an alert history row's Chart cell: its contract (or symbol) on Charts at the alert time, or '—'. */
  function alertChart(r) {
    const href = alertChartHref({symbol: r.symbol || r.tradingsymbol, contract: r.tradingsymbol, at: r.event_at, what: F.words(r.event_type || 'alert').toLowerCase()});
    return href ? {href, text: 'Chart ›'} : '—';
  }
  const alertsCsvHref = (api, day) => `${api}/alerts/history.csv?date=${encodeURIComponent(day)}`;

  // Watching (the Desk model's reviewRows: picks, observed; a name opens that row's case file)
  const WATCH_KIND = {pick: 'Pick', observed: 'Observed'};
  function watchingView(rows) {
    const list = rows || [];
    if (!list.length) return {blocks: [{t: 'empty', text: 'Nothing on watch: no picks or observed signals today (or their answers have not arrived).'}]};
    return {blocks: [{t: 'table', cls: 'dv-watchtable', headers: ['Kind', 'Name', 'Detail', 'Value', 'State'],
      rows: list.map(r => [WATCH_KIND[r.kind] || r.kind, {select: r.key, text: r.name}, r.sub, r.metric || '—', [r.chip ? r.chip.text : '', ...(r.flags || [])].filter(Boolean).join(' · ')])}]};
  }

  // ── T-1392: Test a day (GET / POST /test-day/runs, GET .../desk?at=): the one runner, one view ─────────────────────
  const TEST_DAY_TEXT = Object.freeze({queued: 'Queued: the night worker starts it within a minute (never inside the change freeze).',
    failed: m => `The run did not start: ${m}`, none: 'No day tested yet. It runs by itself after each trading day\'s close; to test a day now, pick it and press Run this day.',
    unconfigured: 'Test a day is not set up on this machine.', unavailable: m => `Test a day unavailable: ${m}`});
  const DAY_STATE = Object.freeze({QUEUED: 'waiting for the worker', RUNNING: 'running', DONE: 'finished', FAILED: 'failed', REFUSED: 'refused', NOT_RUN: 'not run'});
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
    const runRow = r => {
      const s = r.summary || null;
      const facts = s ? [`${s.alerts} alert${s.alerts === 1 ? '' : 's'}`, `${s.watch_only} watch only`, s.diff ? `vs live: ${countsText(s.diff)}` : (s.live_unavailable ? `vs live: ${s.live_unavailable}` : ''),
        s.status === 'CLEAR' ? 'data complete' : s.status === 'DATA_GAP' ? 'data gaps (see report)' : s.status ? String(s.status).toLowerCase() : ''].filter(Boolean).join(' · ') : '';
      return {id: r.run_id || r.session, session: r.session, state: r.state, window: r.window || null,
        text: `${r.session} · ${DAY_STATE[r.state] || String(r.state || 'unknown').toLowerCase()}${facts ? ` · ${facts}` : ''}${r.error ? ` · ${runError(r.error)}` : ''}${r.reason ? `: ${r.reason}` : ''}`,
        // T-3101: an older run keeps its report, not its sandbox store (desk_store false): the Desk cannot open it
        canShow: r.state === 'DONE' && Boolean(r.window) && r.desk_store !== false && gate.available};
    };
    const rows = runs.map(runRow);
    // T-3101 (owner 6 Nov 2026: "are you not running it daily?"): one row per recorded day, a day with no run says why
    const dayRows = (Array.isArray(body?.daily) ? body.daily : []).map(runRow);
    return {blocks: [{t: 'kv', rows: [{k: 'Label', v: body?.label || 'TEST / HISTORICAL REPLAY (SIMULATED)'},
      {k: 'Change freeze', v: fz ? (fz.held ? `now (${fz.start}–${fz.end} IST)` : fz.start ? `${fz.start}–${fz.end} IST on trading days` : 'not today') : '—'}]},
      ...(rows.length ? [] : [{t: 'empty', text: TEST_DAY_TEXT.none}])],
      days: (Array.isArray(body?.days) ? body.days : []), run: {disabled: Boolean(why), title: why || 'Runs the day in the jobs container (SIMULATED, temporary stores, no Kite, no orders)'}, rows, dayRows};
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
  /** Part 9 (owner 4 Nov 2026, "Test Data shows nothing"): the slider minute the Desk opens a run at: the first minute at or
   *  after the run's first row (GET .../desk first_at), so the queue is not empty only because the window's start came
   *  before any idea. null when the run recorded no row or the first one is outside the steps. */
  function testDayFirstStep(body, steps) {
    const first = Date.parse(body?.first_at || '');
    if (!Number.isFinite(first) || !steps?.length) return null;
    return steps.find(t => t >= first) ?? null;
  }
  /** Part 9: why the TEST queue is empty at the slider minute, in words, with the run's day: the run recorded no idea, or
   *  none had arrived yet (when the first came), or every one was already decided, lapsed or ended. '' when rows show. */
  function testDayEmpty(body, run, atMs) {
    if (!body || !run || (Array.isArray(body.items) && body.items.length)) return '';
    const day = F.sessionDay(run.session || body.session || '');
    const at = Number.isFinite(atMs) ? F.istClock(new Date(atMs).toISOString()) : '';
    const total = Number(body.rows_total);
    if (total === 0) return `${TEST_DATA} · the Test-a-day run of ${day} recorded no idea, so there is nothing to show. Run another recorded day on Backtest › Test a day.`;
    const first = Date.parse(body.first_at || '');
    if (Number.isFinite(first) && Number.isFinite(atMs) && atMs < first) {
      return `${TEST_DATA} · no idea yet at ${at} IST in the run of ${day}: its first came at ${F.istClock(new Date(first).toISOString())} IST. Move the TEST time.`;
    }
    return `${TEST_DATA} · at ${at} IST every idea of the run of ${day} was already decided, lapsed or ended. Move the TEST time back.`;
  }
  /** The TEST line while the Desk shows a Test-a-day run at the slider time. */
  const testDayBanner = (run, atMs) => `TEST DATA · Test a day of ${run.session} at ${F.istClock(new Date(atMs).toISOString())} IST (${REPLAY_WORDS}) · never forwarded, never approvable · press Live to return`;

  // ── T-1607: Day replay (POST /replay/kite), one set of rules for both Desks (replay-view.js and the React Desk) ─────
  const REPLAY_TFS = Object.freeze([[5, '5m'], [15, '15m'], [60, '1h']]);
  const REPLAY_TEXT = Object.freeze({
    start: 'Pick a session date and press "Load session from Kite". The chart opens then (on demand); nothing loads by itself.',
    loading: 'Fetching session from Kite…', noTimeline: 'Replay response is missing its timeline',
    noOpen: s => `${s} · The session's open time is not known, so no candles are drawn.`,
    empty: s => `${s} · No closed session candles. Select an earlier session.`,
    emptyBox: s => `No closed session candles for ${s}. Pick an earlier session date.`,
    fail: m => `Kite replay unavailable: ${m}`,
    failBox: m => `No replay chart: the historical candles come from Kite and Kite is not available (${m}). Log in from Settings → Connect Zerodha, then press Load. Recorded sessions can still be reviewed under Triggered → Replay.`,
  });
  /** The session before today (IST) that the Day replay offers first (YYYY-MM-DD), from the served session days
   *  (schedule.session_days.days); '' when they cannot say (the trader picks). Time-awareness G10 #3: was the UTC date of
   *  `now - 24 h` with a weekday skip (before 05:30 IST "yesterday" was two days back; holidays were offered). */
  function replayDefaultDate(nowMs, days) {
    return sessionStep(days, F.todayIst(nowMs), -1).day || '';
  }
  /** Bars {time, open, high, low, close} of the timeline up to `pos`, grouped by `minutes` from `sessionOpen`, the day's
   *  real open 'HH:MM' IST the report names (shared.session.grid_open; T-3149: was a 09:15 literal, wrong on Muhurat 8 Nov
   *  2026, 14:20). No readable open: no bars (REPLAY_TEXT.noOpen says why), never an assumed grid. */
  function replayBars(timeline, pos, minutes, sessionOpen) {
    const clock = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(String(sessionOpen || ''));
    if (!clock) return [];
    const rows = (timeline || []).slice(0, Number(pos) + 1), groups = new Map();
    for (const row of rows) {
      const c = row.candle, ts = Date.parse(c.open_time) / 1000;
      const day = Math.floor((ts + 19800) / 86400) * 86400 - 19800, origin = day + Number(clock[1]) * 3600 + Number(clock[2]) * 60;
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
    return `${F.istClock(row.timestamp)} IST · NIFTY ${row.spot}\n5m ${row.regime} · 15m ${(bc['15m'] && bc['15m'].trend) || 'unavailable'} · 1h ${(bc['60m'] && bc['60m'].trend) || 'unavailable'}\nRecorded: ${(row.recorded_decisions || []).map(d => d.decision).join(', ') || 'none'} · eligibility ${row.trade_eligibility}\nMissing evidence: ${(row.blocks || []).join(', ')}\nHigher timeframe candles are reconstructed through the selected replay time; the last may be partial. Decisions remain based on closed original candles.`;
  }
  const replaySummary = (d, session) => `${session} · ${d.summary.candles_replayed} candles · ${d.summary.recorded_alerts} recorded alerts. Ctrl + scroll to zoom, drag to pan. ${(d.limitations || []).join(' ')}`;

  const VIEWS = {outcomesView, quietView, dayStoryView, flawsView, candidatesView, CANDIDATE_TEXT, alertsView, alertsCsvHref,
    watchingView, testDayView, testDaySteps, testDayLatest, testDayNoRun, testDayFirstStep, testDayEmpty, testDayBanner, TEST_DAY_TEXT, REPLAY_TFS, REPLAY_TEXT, replayDefaultDate, replayBars, replayDetail, replaySummary};
  // T-2507: `?review=alerts|today` (the alert rail's "see all", the Dashboard's "Ideas today") opens the Review on that
  // section; the id or null
  function sectionFromSearch(search) {
    let id = null;
    try { id = new URLSearchParams(String(search || '')).get('review'); } catch { id = null; }
    return SECTIONS.some(s => s.id === id) ? id : null;
  }
  module.exports = {SECTIONS, HOMES, sectionFromSearch, momentHref, spanText, outcomeExitLines, counterfactualSummary, ...VIEWS};
})();
