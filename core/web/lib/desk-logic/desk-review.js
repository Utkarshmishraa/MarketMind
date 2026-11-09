"use strict";
// T-389.12 / T-1923 / T-3266: the review views the Backtest pages still draw (the replay flaws, the test-day runs and a
// moment's Charts link); the old Desk Review's other views went with the old Desk. Read-only view builders: nothing
// here approves, orders or hides anything.
(function () {
  const F = require('./desk-format-core.js');
  const {testGate} = require('./fmt-core.js');
  const P = require('../ui-core/plain-words.js');   // T-2080: a run's failure in words (MemoryError -> words)
  const isNum = v => typeof v === 'number' && Number.isFinite(v);
  // T-2507 wave 1 (audit M5): the shared number formats (lib/ui-core/money.js: half up and binary-safe, 262.725 -> 262.73;
  // the true minus sign; "—" for a missing value), no local copies
  const {sentenceMoney, signedNumber, percentOf} = require('../ui-core/money.js');
  const {alertChartHref} = require('../alert-chart-link.js');   // Part 9: the one alert -> Charts link
  // T-2642 Part 8: TEST rows are recorded sessions replayed: the one vocabulary's label (lib/ui-core/provenance.js)
  // T-558 (review 9 Oct F5): the row's R / ₹ are the ACTUAL result at the idea's own exit; "if booked at T1" is a separate,
  // labelled COUNTERFACTUAL line, never mixed into what happened. Pure (tested in tests/test_t558_outcomes_honest.js).
  const fin = v => typeof v === 'number' && Number.isFinite(v);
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
    const gate = testGate(t);
    const runs = Array.isArray(body?.runs) ? body.runs : [];
    const busy = runs.find(r => r.state === 'QUEUED' || r.state === 'RUNNING') || null;
    const fz = body?.freeze || null;
    const why = readOnly ? 'Read-only here: run it on the desk PC' : !gate.available ? (gate.reason || 'TEST data is off now')
      : body && body.configured === false ? TEST_DAY_TEXT.unconfigured
        : fz?.held ? `Runs outside ${fz.start}–${fz.end} IST on trading days (the change freeze): a run is heavy`
          : busy ? `One run at a time: ${busy.session} is ${DAY_STATE[busy.state]}` : '';
    const runRow = r => {
      const s = r.summary || null;
      // T-3182: a run far from live, or one that never knew the ban list, says so first: "finished" alone reads as a good day
      const facts = s ? [...(s.warnings || []), `${s.alerts} alert${s.alerts === 1 ? '' : 's'}`, `${s.watch_only} watch only`, s.diff ? `vs live: ${countsText(s.diff)}` : (s.live_unavailable ? `vs live: ${s.live_unavailable}` : ''),
        s.data_gaps?.plain ? s.data_gaps.plain : s.status === 'CLEAR' ? 'data complete' : s.status === 'DATA_GAP' ? 'data gaps (see report)' : s.status ? String(s.status).toLowerCase() : ''].filter(Boolean).join(' · ') : '';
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

  module.exports = Object.freeze({momentHref, flawsView, testDayView, TEST_DAY_TEXT});
})();
