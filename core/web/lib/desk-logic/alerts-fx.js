"use strict";
// T-341 (user 6 Oct 2026): urgent-event effects for trades the user HAS TAKEN (open positions from /monitor): stop hit / approaching,
// early-exit warning, target approaching / hit, daily limit. The row pulses, a banner may stay until acknowledged and a short
// synthesised tone (WebAudio, no audio files) plays. Picks and ideas that merely appear get NO effect; an idea waiting in the approval
// queue only gets a highlighted background. T-3092 (owner decision 6 Nov 2026, reversing T-2953): every new idea, its entry
// reached and Ready, verified are alerts too (everyEvent below), held or not. PRESENTATION ONLY: it reads the same JSON the dashboard already
// (nothing below writes anything): it polls the same JSON the dashboard already
// polls (/monitor), never writes a trading value, never approves, orders or hides anything. Design:
// docs/designs/T-341-urgent-effects.md. Alert load control (config/alerts.yaml, R-090) is obeyed: opening quiet window (stop
// events excepted), flood mode (only CRITICAL events make sound, visuals slow down), one effect per event id, a sound rate cap.
// Safety of the effects themselves: never faster than 3 flashes/s (WCAG 2.3.1), a flash sequence ends after 5 s and settles to
// a static highlight, prefers-reduced-motion = static outline + the banner, no Notification API. Server text is written with
// textContent only (no HTML string building anywhere in this file).
(function () {
  // T-1724: only price is used here, so the small fmt-core.js, not the whole Desk formatting file; T-2507: HH:MM is
  // lib/ist-format.js istClock
  const F = require('./fmt-core.js');
  const {istClock} = require('../ist-format.js');
  const istHHMM = ms => { try { return istClock(ms); } catch { return ''; } };
  const {stopInForce} = require('../stop-in-force.js');   // T-2050: the one stop of an open leg
  const {ideaCostText} = require('../position-levels.js');   // T-3153: an idea's measured round trip in words
  // UNCALIBRATED defaults: every number below is a first guess, not tuned to any data. Edit here. Nothing here is a trading value or a stop / target rule.
  const DEFAULT_CONFIG = {
    uncalibrated: true,
    approach: {stop_fraction: 0.25, target_fraction: 0.15, min_denominator_pct: 0.03},  // share of the entry-to-level distance still left
    fresh_seconds: 600,           // a NON-critical event older than this never flashes or sounds (static highlight only while unacknowledged)
    late_seconds: 600,            // T-366 (Q-009): a CRITICAL stop event older than this STILL alerts, labelled LATE with the delay
    max_event_age_seconds: 43200, // T-366 (X4a): an event older than this, or from an earlier IST day, never produces a banner or a sound
    transient_hold_seconds: 1800, // non-critical server alerts keep their static highlight this long (CRITICAL / target hit: until acknowledged)
    flash: {period_ms: 800, flood_period_ms: 1600, max_seconds: 5, min_period_ms: 334},   // 334 ms = 2.99 flashes/s ceiling
    sound: {noncritical_min_gap_s: 8, noncritical_per_5min: 6, same_key_s: 300, coalesce_ms: 5000},
    // 9 Oct 2026 (user: "a bit louder so a person in the next room can hear it"): louder voices into a master gain ->
    // limiter (DynamicsCompressor) -> speakers, so overlapping voices never clip. The CRITICAL siren plays twice back to back.
    // UNCALIBRATED levels (no measurement of a room). T-909 (owner 17 Oct): no volume control; every sound plays at full
    // level and the system volume decides loudness; the one on / off button stays.
    loud: {master_gain: 1.0, levels: {siren: 0.85, coins: 0.7, chime: 0.75, other: 0.5},
      limiter: {threshold_db: -6, knee_db: 0, ratio: 20, attack_s: 0.003, release_s: 0.25}, critical_siren_times: 2, repeat_gap_s: 0.25},
    poll_seconds: {monitor: 15},
    events: {
      // 8 Oct 2026 (user): every desk event has a relevant sound. Three synthesised sound families (WebAudio, no files):
      //   sound    | events                                                                   | meaning
      //   -------- | ------------------------------------------------------------------------ | -------------------------
      //   siren    | STOP_HIT (incl. TRAILING_STOP_HIT), STOP_APPROACHING            | money at risk on a held
      //            | (STOP_NEAR / derived), EARLY_EXIT_WARNING, WATCH_LOST (T-890: no personal | trade: look now
      //            | daily limit / budget alerts any more)                                    |
      //   coins    | TARGET_HIT (TARGET_n_HIT, TARGET_REACHED), TRAIL_PROFIT (TRAIL_MOVED,       | time to book / exit as
      //            | STOP_TRAILED, STOP_TO_COST), PLAN_EXIT_NEAR, PLAN_EXIT_REACHED, an idea's   | planned
      //            | TIME_EXIT / EXPIRY_EXIT (T-905)                                          |
      //   chime    | a new idea (T-3092); an APPROACHING notice (staged row nearing its level,  | a decision is waiting /
      //            | user 9 Oct 2026)                                                           | check this row now
      //   rise     | an idea's entry reached (T-3092); TARGET_APPROACHING                       | its entry level traded
      //   double   | Ready, verified (T-3092): its own sound, every check passed                | every check passed
      //   (others) | TARGET_APPROACHING rise, QUOTE_STALE consider; INFO events stay silent     |
      // Several sounds inside COALESCE_MS: a lower or equal priority one is skipped (siren > coins > chime); a higher one
      // still plays at once (a siren is never delayed). This limits noise, never an alert: every visual stays.
      STOP_HIT:           {severity: 'critical', sound: 'siren',    repeat: {every_s: 20, times: 3}, banner: true,  hold: true,  stopRelated: true, label: 'Stop level reached: your plan says exit'},
      STOP_APPROACHING:   {severity: 'warn',     sound: 'siren',    banner: false, hold: false, stopRelated: true, label: 'Stop approaching'},
      EARLY_EXIT_WARNING: {severity: 'warn',     sound: 'siren',    banner: false, hold: true,  stopRelated: true, label: "Early-exit warning: review the position (not a stop; uncalibrated)"},
      // Owner 7 Nov 2026: one sound at a leg's first pullback read and one at each change of read; the answer itself
      // updates the panel quietly. Not a stop: nothing here says the money is at risk, the read is AI and labelled.
      PULLBACK_READ:      {severity: 'warn',     sound: 'consider', banner: false, hold: false, label: 'Pullback read (AI): at its 20 EMA'},
      TARGET_APPROACHING: {severity: 'good',     sound: 'rise',     banner: false, hold: false, label: 'Target approaching'},
      TARGET_HIT:         {severity: 'good',     sound: 'coins',    banner: true,  hold: true,  label: 'Target reached: time for the exit you planned (take profit or trail)'},
      // T-366 (Q-009): a held position whose quote is stale is NOT being watched: say so instead of staying silent
      QUOTE_STALE:        {severity: 'warn',     sound: 'consider', banner: true,  hold: false, stopRelated: true, label: 'STALE PRICE: this position is not being watched'},
      // T-400.10 (alerts.yaml tiers): CRITICAL interrupts = budget used and plan exit reached; ACTION = visible, no sound;
      // INFO = no flash, no sound, no banner. The exit is the user's own plan, never an instruction; nothing is blocked.
      PLAN_EXIT_REACHED:  {severity: 'critical', sound: 'coins',    banner: true,  hold: true,  stopRelated: true, label: 'Plan exit time reached, position still open: your plan says exit'},   // T-888: at most 12 words
      PLAN_EXIT_NEAR:     {severity: 'warn',     sound: 'coins',     banner: false, hold: false, stopRelated: true, label: 'Plan exit time near'},
      // T-905 / SSOT-03 (D-24 "exits always sound"; alerts.yaml critical tier, T-502): an MIA idea you hold (ENTERED idea
      // <-> position link) closed at its time limit or before expiry. Same CRITICAL treatment as PLAN_EXIT_REACHED (coins:
      // exit as planned; banner until acknowledged; sounds in the quiet window). They had no mapping: no sound, no banner.
      TIME_EXIT:          {severity: 'critical', sound: 'coins',    banner: true,  hold: true,  stopRelated: true, label: 'Idea time exit reached, position still open: the idea says exit'},
      EXPIRY_EXIT:        {severity: 'critical', sound: 'coins',    banner: true,  hold: true,  stopRelated: true, label: 'Idea expiry exit reached, position still open: the idea says exit'},
      // T-1040 (approve-to-track AT-6, UX table "Still holding N min later"): the one re-fire of a tracked trade still open
      // after its plan ended. CRITICAL like PLAN_EXIT_REACHED (coins, banner until acknowledged); the service fires it once.
      PLAN_EXIT_OVERDUE:  {severity: 'critical', sound: 'coins',    banner: true,  hold: true,  stopRelated: true, label: 'Still holding after your plan ended: your plan says exit'},
      WATCH_LOST:         {severity: 'warn',     sound: 'siren',     banner: true,  hold: true,  stopRelated: true, label: 'NOT WATCHED: your open positions could not be read'},
      // T-1270: the one alert service's MONITORING_FAILED (orchestrator/alerts/kinds.py): the Desk check could not watch the
      // approved trades this pass. Same treatment as WATCH_LOST (banner until acknowledged), the quieter 'consider' sound.
      MONITORING_FAILED:  {severity: 'warn',     sound: 'consider', banner: true,  hold: true,  stopRelated: true, label: 'MONITORING FAILED: approved trades are not being watched'},
      TRAIL_PROFIT:       {severity: 'good',     sound: 'coins',    banner: false, hold: false, label: 'Trailing stop moved: profit protected (your plan)'},
      POSITION_ADDED:     {severity: 'info',     sound: null,       banner: false, hold: false, label: 'Position added (more quantity)'},
      USER_STOP_MOVED:    {severity: 'info',     sound: null,       banner: false, hold: false, label: 'You moved your stop'},
      // T-2182 (T-2139): MIA's trailed / rule stop or invalidation crossed while YOUR plan / GTT stop is the stop in force.
      // INFO (alerts.yaml: no tier): no sound, no banner, no badge; MIA's level is a reference, your stop still holds.
      // T-3194: a price through your stop that is not believed: one warning, no siren (the stop itself still sirens if real)
      STOP_PRICE_DOUBT:   {severity: 'warn',     sound: 'consider', banner: false, hold: false, stopRelated: true, label: 'Price not believable: the stop is not reported yet; check it on Kite'},
      MIA_STOP_REACHED:   {severity: 'info',     sound: null,       banner: false, hold: false, label: 'Rule trail reached (your stop still holds)'},
      // 9 Oct 2026 (user): a staged row nearing its trigger (ideas.yaml entry_timing.approaching ON): row flash + one chime
      // (never the siren: the siren is for money at risk on a held / approved trade). Not approvable, no banner.
      APPROACHING:        {severity: 'good',     sound: 'chime',    banner: false, hold: false, label: 'Approaching its level: check this row (not an entry)'},
      // T-3092 (owner decision 6 Nov 2026, reversing T-2953): every idea notifies whatever its verification; the alert
      // states its status in plain words. everyEvent: not about a held trade, never silenced by flood or the quiet window,
      // no rate cap (when many arrive coalesce merges the SOUND; every row stays listed), kept until Seen. Decision support only.
      NEW_IDEA:           {severity: 'warn',     sound: 'chime',    banner: true,  hold: true,  everyEvent: true, label: 'New idea'},
      ENTRY_REACHED:      {severity: 'warn',     sound: 'rise',     banner: true,  hold: true,  everyEvent: true, label: 'Entry reached'},
      READY_VERIFIED:     {severity: 'good',     sound: 'double',   banner: true,  hold: true,  everyEvent: true, label: 'Ready, verified'},
      // T-1041 (approve-to-track AT-7): your buy of a tracked idea was linked. Quiet ACTION: shown, no sound, no banner.
      ENTRY_DETECTED:     {severity: 'info',     sound: null,       banner: false, hold: false, label: 'Entry found: your buy is now tracked with the plan'},
      // T-2001 (P0, owner 26 Oct): your buy of an idea the backtest holds, or of a contract that was thin when shown:
      // one CRITICAL warning (banner until acknowledged); the server title says why in plain words.
      ENTRY_AGAINST_EVIDENCE: {severity: 'critical', sound: 'siren', banner: true, hold: true, stopRelated: true, label: 'You bought into an idea the evidence is against: read why'},
      // T-2126 / T-2132 (alerts.yaml tiers.system): a service is down. CRITICAL whatever you hold: siren, banner, kept until
      // Seen. classify() never picks it (not about a held position); components/alerts-global/service-alerts.js plans it.
      SERVICE_DOWN:       {severity: 'critical', sound: 'siren',    banner: true,  hold: true,  stopRelated: true, label: 'A service is down'},
      // T-3201: a held leg crossed into hard to exit (no bid, or a spread far past the limit): one sound, no banner. Every other exit read is a word on its state line.
      HARD_TO_EXIT:       {severity: 'warn',     sound: 'siren',    banner: false, hold: false, label: 'Hard to exit'},
    },
    // server alert type -> effect event (types come from alerts.yaml tiers and early_exit.yaml)
    alert_types: {
      STOP_HIT: 'STOP_HIT', TRAILING_STOP_HIT: 'STOP_HIT', STOP_NEAR: 'STOP_APPROACHING',
      EARLY_EXIT_WARNING: 'EARLY_EXIT_WARNING', TARGET_1_HIT: 'TARGET_HIT', TARGET_2_HIT: 'TARGET_HIT', TARGET_3_HIT: 'TARGET_HIT',
      TARGET_HIT: 'TARGET_HIT', TARGET_REACHED: 'TARGET_HIT',
      // T-890: no DAILY_LIMIT_* / DAILY_BUDGET_* / LIMIT_LOSS_EXIT mapping: personal limits were removed (T-882 / T-887);
      // stored events of those types are history and make no sound, banner or flash
      PLAN_EXIT_REACHED: 'PLAN_EXIT_REACHED', PLAN_EXIT_NEAR: 'PLAN_EXIT_NEAR', PLAN_EXIT_OVERDUE: 'PLAN_EXIT_OVERDUE',
      // T-905: every alerts.yaml critical / action type has an effect (tests/test_t905_alert_types.js)
      TIME_EXIT: 'TIME_EXIT', EXPIRY_EXIT: 'EXPIRY_EXIT', STOP_TO_COST: 'TRAIL_PROFIT',
      WATCH_LOST: 'WATCH_LOST', MONITORING_FAILED: 'MONITORING_FAILED', TRAIL_MOVED: 'TRAIL_PROFIT', STOP_TRAILED: 'TRAIL_PROFIT', POSITION_ADDED: 'POSITION_ADDED', USER_STOP_MOVED: 'USER_STOP_MOVED',
      MIA_STOP_REACHED: 'MIA_STOP_REACHED',
      STOP_PRICE_DOUBT: 'STOP_PRICE_DOUBT', LIQUIDITY_WORSENED: 'HARD_TO_EXIT',
      ENTRY_DETECTED: 'ENTRY_DETECTED', ENTRY_AGAINST_EVIDENCE: 'ENTRY_AGAINST_EVIDENCE', SERVICE_DOWN: 'SERVICE_DOWN',
      PULLBACK_READ: 'PULLBACK_READ', PULLBACK_HOLDING: 'PULLBACK_READ', PULLBACK_FAILING: 'PULLBACK_READ', PULLBACK_UNCLEAR: 'PULLBACK_READ',
      IDEA: 'NEW_IDEA', NEW_IDEA: 'NEW_IDEA', ACTIVATED: 'ENTRY_REACHED', READY_TO_TAKE: 'READY_VERIFIED',
    },
  };
  // Per-alert-type wording for stop-related events that share the STOP_HIT effect. The exit is the user's own plan, never an instruction.
  const TYPE_LABELS = {TRAILING_STOP_HIT: 'Trailing stop reached: your plan says exit',
    STOP_TO_COST: 'Stop moved to cost: risk removed (your plan)'};
  const CONFIG = DEFAULT_CONFIG;
  const num = v => (v === null || v === undefined || v === '' ? NaN : Number(v));
  const fin = v => Number.isFinite(num(v));
  const str = v => (v === null || v === undefined ? '' : String(v));

  // ── pure logic (node-tested: tests/test_t341_alerts_fx.js) ─────────────────────────────────────────────────────────
  function flashTiming(cfg, flood) {
    const f = cfg.flash, period = Math.max(f.min_period_ms, flood ? f.flood_period_ms : f.period_ms);
    return {period_ms: period, count: Math.max(1, Math.floor((f.max_seconds * 1000) / period))};   // count * period <= max_seconds
  }
  // IST calendar day (YYYY-MM-DD) of an instant; '' when it cannot be computed (then the day filter is skipped, the age cap stays).
  // R11-32: the one IST day key (lib/ist-format.js istDateKey, the same key desk-format.js istDay gives)
  const {istDateKey} = require('../ist-format.js');
  const istDayOf = ms => istDateKey(ms) || '';
  const minutesText = require('../ui-core/age.js').coarseDuration;   // T-1524: the one age rule (lib/ui-core/age.js); F is the small fmt-core.js (T-1724)
  const levelOf = type => { const m = /TARGET_(\d+)/.exec(type); return m ? Number(m[1]) : null; };
  function trailHistory(row, alert) {
    if (!row || !Array.isArray(row.alerts)) return '';
    const stoppedAt = Date.parse(alert.event_at || '');
    const events = row.alerts.map(e => ({event: e, type: str(e && (e.event_type || e.type || e.kind)).toUpperCase(),
      at: Date.parse(e && (e.event_at || e.at || e.created_at) || '')}))
      .filter(e => ['STOP_TRAILED', 'TRAIL_MOVED', 'STOP_TO_COST'].includes(e.type)
        && Number.isFinite(e.at) && (!Number.isFinite(stoppedAt) || e.at <= stoppedAt))
      .sort((a, b) => b.at - a.at);
    const hit = events[0];
    if (!hit) return '';
    const detail = hit.event.detail || hit.event.payload || hit.event;
    const from = num(detail.previous_stop ?? detail.old_stop ?? detail.from);
    const to = num(detail.new_stop ?? detail.current_stop ?? detail.stop ?? detail.to);
    const movedAt = istHHMM(hit.at);
    const levels = Number.isFinite(from) && Number.isFinite(to) ? ` ${F.price(from)} → ${F.price(to)}` : '';
    return `Trail history:${levels}${movedAt ? ` at ${movedAt}` : ''}`;
  }
  // T-2050: the stop an approach / loss-at-stop alert measures is the stop IN FORCE (the Tracker's level_sources.in_force:
  // your plan > your GTT > MIA rule), never a tighter MIA trail; a row without an in-force answer keeps its own stop.
  const rowStop = row => (row && row.level_sources && row.level_sources.in_force ? num(stopInForce(row).stop) : num(row.current_stop ?? row.stop));
  function isLong(row) {
    const side = str(row.side).toUpperCase(), stop = rowStop(row), avg = num(row.avg_price);
    if (side === 'BUY') return true;
    if (side === 'SELL') return false;
    return Number.isFinite(stop) && Number.isFinite(avg) ? stop < avg : true;
  }
  // T-909 (owner 17 Oct: "just the button so sound volume control is not needed"): ONE sound on / off button, in the app's
  // top bar (a stand-alone desk shows the same one). Saved as {muted, v: 3} under mia-fx-prefs; an old saved volume is
  // ignored, an old mute is honoured. A click turns sound on (and is the browser's audio gesture); with sound on but the
  // browser still blocking audio it only unlocks; otherwise it turns sound off. CRITICAL banners and flashes never depend
  // on it. Pure.
  const PREFS_KEY = 'mia-fx-prefs';
  function readSoundPrefs(raw) {
    let p = raw;
    if (typeof raw === 'string') { try { p = JSON.parse(raw); } catch { p = null; } }
    return {muted: Boolean(p && typeof p === 'object' && p.muted === true)};
  }
  const soundPrefsValue = muted => JSON.stringify({muted: muted === true, v: 3});
  const soundAction = ({muted, ready}) => (muted ? 'on' : ready ? 'off' : 'unlock');
  const SOUND_BUTTON = {
    on: {text: 'Sound on', title: 'Alert sounds are on: click to turn them off. Loudness = your system volume. CRITICAL banners and flashes always show.'},
    off: {text: 'Sound off', title: 'Alert sounds are off: click to turn them on. CRITICAL banners and flashes still show.'},
    blocked: {text: 'Enable sound', title: 'Sound is on, but the browser blocks audio until one click: click here once.'},
  };
  function soundButton({muted, ready}) {
    const state = muted ? 'off' : ready ? 'on' : 'blocked';
    return {state, pressed: !muted, ...SOUND_BUTTON[state]};
  }
  // T-2921: a server type's effect event; an extended target hit (TARGET_4_HIT and up, trades/target_extension.py) has
  // the effect of T1-T3 (alerts.yaml tiers it ACTION like them since T-2921).
  const effectEvent = (type, cfg = CONFIG) => cfg.alert_types[type] || (/^TARGET_[1-9][0-9]*_HIT$/.test(type) ? cfg.alert_types.TARGET_1_HIT : undefined);
  // T-911: an alert's effect id: the one alert service's alert_key ("#n" after a re-fire), else the stored event id.
  const alertId = a => str(a && (a.alert_key || a.event_id));
  // Candidate events from the monitor payload. Pure: no clock except input.now, no DOM.
  // T-2404: input.receivedAt(id) -> ms is when this browser first received the alert (model.js stampReceipts). LATE is
  // the delay from the event to that receipt, frozen: an alert on time that stays in the box until acknowledged is not
  // "late" 20 minutes later (30 Oct: TARGET 11:02 recorded the same second, shown at 11:22 as "the event is 20 min
  // old"). Without a receipt time (the Desk, the first read) the receipt is now, as before.
  // Owner 7 Nov 2026: the one alert of a stock and side lists its setups (the server's signal_group, ideas/alerts/signal_groups.py). Pure.
  function setupsWords(group) {
    const setups = group && group.head && Array.isArray(group.setups) ? group.setups : [];
    if (setups.length < 2) return '';
    return `${setups.length} setups on this stock and side: ${setups.map(s => (s.weight ? `${s.name} (${s.weight})` : s.name)).join('; ')}`;
  }
  function classify(input, cfg = CONFIG) {
    const out = [], now = input.now, alerts = input.alerts || [], active = input.active || [], day = input.day || istDayOf(now);
    const byPos = new Map(active.map(r => [str(r.position_id || r.key), r]));
    const byIdea = new Map(active.filter(r => r.link && r.link.idea_id).map(r => [str(r.link.idea_id), r]));
    // T-801 (owner 15 Oct: "why am I seeing this when I have already exited"): the positions the Tracker reports CLOSED
    // today. A non-stop event (target reached, trail, approaching) on one of them is history, not something to act on.
    // Stop-related events still count until acknowledged (desk safety rule, T-612 expert review 1.3).
    const closed = new Set((input.closed || []).map(str).filter(Boolean));
    for (const a of alerts) {
      const type = str(a.event_type).toUpperCase(), ev = effectEvent(type, cfg);
      if (!ev || !a.event_id) continue;
      const row = byPos.get(str(a.position_id)) || byIdea.get(str(a.idea_id));
      if (!row && a.position_id && closed.has(str(a.position_id)) && !(cfg.events[ev] || {}).stopRelated) continue;
      const held = Boolean(a.position_id) || Boolean(row) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE' || /^DAILY_(LIMIT|BUDGET)/.test(ev) || ev === 'WATCH_LOST' || ev === 'MONITORING_FAILED';
      const everyEvent = Boolean((cfg.events[ev] || {}).everyEvent);   // T-3092: an idea notifies, held or not
      // T-3114: Ready is said only from the server's verification now (fails closed), never from the event's type
      const verified = everyEvent && Boolean(a.verification && a.verification.ready);
      const lapsed = ev === 'READY_VERIFIED' && !verified;
      if ((!held && !everyEvent) || /EXPIRED/.test(type)) continue;
      const at = Date.parse(a.event_at);
      const ageS = Number.isFinite(at) ? Math.max(0, (now - at) / 1000) : Infinity;
      // T-366 (X4a): an event from an earlier session day, or older than the configured cap, never reaches the effects layer
      // (a Friday stop must not raise an URGENT banner on Monday). An unreadable time is kept but is never treated as fresh.
      if (Number.isFinite(at) && ((day && istDayOf(at) !== day) || ageS > cfg.max_event_age_seconds)) continue;
      const level = levelOf(type);
      const got = typeof input.receivedAt === 'function' ? Number(input.receivedAt(alertId(a))) : NaN;
      const lateS = Number.isFinite(at) ? Math.max(0, ((Number.isFinite(got) ? Math.min(got, now) : now) - at) / 1000) : Infinity;
      const late = Number.isFinite(at) && lateS > cfg.late_seconds;
      const positionId = str(a.position_id || (row && (row.position_id || row.key)));
      // code review 23 Oct #3: the stop family (STOP_HIT and the Tracker's TRAILING_STOP_HIT, T-1115) carries the trail history
      const trail = ev === 'STOP_HIT' ? trailHistory(row, a) : '';
      const trailLabel = trail ? TYPE_LABELS.TRAILING_STOP_HIT : '';
      // T-911: the effect id is the alert's id from the one alert service (alert_key, "#n" after a re-fire): the desk
      // groups, the server acknowledgement and the app shell use the same id. A row stored before T-911 keeps its event id.
      out.push({id: alertId(a), event: ev, source: 'alert', symbol: str((row && row.name) || a.name || a.tradingsymbol || a.symbol || a.title),
        positionId, category: str(a.category), tradingsymbol: str(a.tradingsymbol || (row && row.tradingsymbol)), ageS, level,   // category: lib/trade-focus.js
        type, at: Number.isFinite(at) ? at : null, ideaId: str(a.idea_id || (row && row.link && row.link.idea_id)),   // T-888: event identity for the one-line merge
        dedupe: `${positionId || a.tradingsymbol || a.symbol}|${ev}`,
        detail: everyEvent ? [setupsWords(a.signal_group), str(a.verification && a.verification.text) || (lapsed ? NO_LONGER_READY : ''), ideaCostText(a.idea_cost)].filter(Boolean).join('. ') : trail ? `${trailLabel} · ${trail}` : ev === 'ENTRY_AGAINST_EVIDENCE' ? str(a.title) : ev === 'TARGET_HIT' && level ? `T${level} reached: time for the exit you planned (take profit or trail)` : '',
        label: lapsed ? NO_LONGER_READY : trailLabel || TYPE_LABELS[type] || '',
        late, lateText: late ? `LATE: reached you ${minutesText(lateS)} after the event` : '',
        // T-3092: an idea's rank and direction for applyFlow, its exposure line
        ...(everyEvent ? {group: a.signal_group || null, rank: fin(a.rank) ? Number(a.rank) : null, direction: str(a.direction), exposure: str(a.direction_exposure), orderNote: str(a.order_note), verified, lapsed,
          firedAt: Number.isFinite(Date.parse(a.fired_at)) ? Date.parse(a.fired_at) : (Number.isFinite(at) ? at : null)} : {})});
    }
    // T-911: the Desk checks are evaluated by the one alert service on the server (monitor alerts_derived: one id per
    // check and position, acknowledged on every device, cooldown and history). Only a payload without that list (an
    // older server, or the service unreadable) falls back to the browser rules below.
    if (Array.isArray(input.derived)) {
      for (const d of input.derived) {
        const ev = str(d && (d.kind || d.event_type)).toUpperCase(), k = str(d && d.position_id);
        if (!d || !d.alert_key || !k || !['QUOTE_STALE', 'STOP_APPROACHING', 'TARGET_APPROACHING'].includes(ev)) continue;
        if (ev === 'QUOTE_STALE' && input.marketOpen === false) continue;
        const r = byPos.get(k), det = d.detail || {}, age = num(det.quote_age_seconds), level = num(det.level);
        const symbol = str((r && (r.name || r.tradingsymbol)) || d.title || d.tradingsymbol);
        const detail = ev === 'QUOTE_STALE' ? `STALE PRICE${Number.isFinite(age) ? ` (${minutesText(age)} old)` : ' (age unknown)'}: stop and target NOT being watched`
          : ev === 'TARGET_APPROACHING' ? `Target ${Number.isFinite(level) ? level : ''} approaching`.replace('  ', ' ') : '';
        out.push({id: str(d.alert_key), event: ev, source: 'derived', symbol, positionId: k, tradingsymbol: str(d.tradingsymbol || (r && r.tradingsymbol)),
          ageS: 0, ...(ev === 'TARGET_APPROACHING' && Number.isFinite(level) ? {level} : {}), dedupe: `${k}|${ev}`, detail});
      }
      return out;
    }
    const ap = cfg.approach;
    for (const r of active) {
      if (r.closing) continue;
      if (r.quote_stale) {   // a stale quote is never trusted for approach logic, and the user is told that nothing is being watched (Q-009)
        // 2026-10-07 desk review item 3: the STALE PRICE warning only while the market is open (input.marketOpen false = closed)
        if (input.marketOpen === false) continue;
        const k = str(r.position_id || r.key), age = num(r.quote_age_seconds);
        out.push({id: `d:${k}:STALE`, event: 'QUOTE_STALE', source: 'derived', symbol: str(r.name || r.tradingsymbol), positionId: k, tradingsymbol: str(r.tradingsymbol),
          ageS: 0, dedupe: `${k}|QUOTE_STALE`, detail: `STALE PRICE${Number.isFinite(age) ? ` (${minutesText(age)} old)` : ' (age unknown)'}: stop and target NOT being watched`});   // T-888: a 12-word line (check the price yourself)
        continue;
      }
      if (!fin(r.ltp) || !fin(r.avg_price)) continue;
      const key = str(r.position_id || r.key), ltp = num(r.ltp), avg = num(r.avg_price), sgn = isLong(r) ? 1 : -1;
      const stop = rowStop(r);
      if (Number.isFinite(stop)) {
        const left = sgn * (ltp - stop), denom = Math.max(Math.abs(avg - stop), ltp * ap.min_denominator_pct);
        if (left > 0 && left / denom <= ap.stop_fraction) {
          out.push({id: `d:${key}:STOP:${stop}`, event: 'STOP_APPROACHING', source: 'derived', symbol: str(r.name || r.tradingsymbol), positionId: key,
            tradingsymbol: str(r.tradingsymbol), ageS: 0, dedupe: `${key}|STOP_APPROACHING`, detail: ''});
        }
      }
      const targets = (Array.isArray(r.targets) ? r.targets : []).map(num).filter(Number.isFinite).sort((x, y) => sgn * (x - y));
      const idx = targets.findIndex(t => sgn * (t - ltp) > 0);
      if (idx >= 0) {
        const t = targets[idx], gap = sgn * (t - ltp), denom = Math.max(Math.abs(t - avg), ltp * ap.min_denominator_pct);
        if (gap / denom <= ap.target_fraction) {
          out.push({id: `d:${key}:T${idx + 1}`, event: 'TARGET_APPROACHING', source: 'derived', symbol: str(r.name || r.tradingsymbol), positionId: key,
            tradingsymbol: str(r.tradingsymbol), ageS: 0, level: idx + 1, dedupe: `${key}|TARGET_APPROACHING`, detail: `Target ${idx + 1} approaching`});
        }
      }
    }
    return out;
  }
  // Effects for the candidates. ctx: {fired:Set, acked:fn(id), quiet, flood, reduced, muted, soundReady}. Pure.
  function plan(events, ctx, cfg = CONFIG) {
    const rank = {critical: 0, warn: 1, good: 2, info: 3}, out = [], timing = flashTiming(cfg, ctx.flood);
    for (const e of events) {
      const def = cfg.events[e.event];
      if (!def) continue;
      const critical = def.severity === 'critical', isNew = !ctx.fired.has(e.id);
      // a CRITICAL server event on a held position is never silenced for being late (Q-009): it alerts and says LATE
      const fresh = e.ageS <= cfg.fresh_seconds || ((critical || def.everyEvent) && e.source === 'alert' && Number.isFinite(e.ageS));
      const eff = {id: e.id, event: e.event, severity: def.severity, symbol: e.symbol, positionId: e.positionId, category: e.category || '', tradingsymbol: e.tradingsymbol, source: e.source,
        level: e.level || null, label: e.label || def.label, text: `${e.symbol ? e.symbol + ': ' : ''}${e.detail || e.label || def.label}${e.late ? ` · ${e.lateText}` : ''}`, banner: false, hold: Boolean(def.hold),
        // T-888: the banner line in parts (instrument, message, lateness), each a short run; the event identity for the merge
        parts: {subject: e.symbol ? `${e.symbol}:` : '', message: e.detail || e.label || def.label, late: e.late ? ` · ${e.lateText}` : ''},
        type: e.type || '', at: Number.isFinite(e.at) ? e.at : null, ideaId: e.ideaId || '', detail: e.detail || '',   // T-1115: the app banner reads a trailed stop's detail
        visual: 'none', sound: null, repeat: null, period_ms: timing.period_ms, count: timing.count, dedupe: e.dedupe, why: [], isNew, everyEvent: Boolean(def.everyEvent),
        ...(def.everyEvent ? {group: e.group || null, rank: e.rank ?? null, direction: e.direction || '', exposure: e.exposure || '', orderNote: e.orderNote || '', verified: Boolean(e.verified), lapsed: Boolean(e.lapsed), firedAt: e.firedAt ?? null} : {})};
      out.push(eff);
      if (ctx.acked(e.id)) { eff.why.push('acknowledged'); continue; }
      // server alerts: critical and target hit stay until acknowledged; everything else fades from the highlight after transient_hold_seconds
      const holdsUntilAck = e.source === 'alert' && def.hold && (critical || e.event === 'TARGET_HIT' || def.everyEvent);
      if (e.source === 'alert' && !holdsUntilAck && e.ageS > cfg.transient_hold_seconds) { eff.why.push('too old'); continue; }
      eff.banner = Boolean(def.banner);
      eff.visual = 'static';
      if (!isNew) continue;
      if (def.severity === 'info') { eff.why.push('info: no flash, no sound'); continue; }   // alerts.yaml: INFO is collapsed and silent
      if (e.lapsed) { eff.why.push('no longer ready: no sound'); continue; }   // T-3114: never a Ready sound on an idea that is not
      if (!fresh) { eff.why.push('stale event: static highlight only'); continue; }
      if (ctx.quiet && !def.stopRelated && !def.everyEvent) { eff.why.push('opening quiet window: no flash, no sound'); continue; }   // stop-related events are never held back
      if (!ctx.reduced) eff.visual = 'flash'; else eff.why.push('reduced motion: static outline');
      if (ctx.muted) eff.why.push('muted');
      else if (ctx.flood && !critical && !def.everyEvent) eff.why.push('flood mode: sound for CRITICAL only');
      else {
        eff.sound = def.sound;
        if (def.repeat) eff.repeat = {...def.repeat};
        if (!ctx.soundReady) eff.why.push('browser audio not enabled yet');
      }
    }
    return out.sort((a, b) => rank[a.severity] - rank[b.severity]);
  }
  // Non-CRITICAL sounds are rate limited (a flood must not become continuous beeping). CRITICAL events are never gap-limited
  // (they protect money) but each plays a bounded number of times. State is passed in so the logic is testable.
  function soundBudget(state, now, severity, key, cfg = CONFIG) {
    const s = cfg.sound;
    state.times = (state.times || []).filter(t => now - t < 300000);   // every sound: the gap applies after any tone
    state.soft = (state.soft || []).filter(t => now - t < 300000);     // non-CRITICAL sounds only: the 5-minute cap
    state.keys = state.keys || {};
    if (severity !== 'critical') {
      if (state.times.length && now - state.times[state.times.length - 1] < s.noncritical_min_gap_s * 1000) return false;
      if (state.soft.length >= s.noncritical_per_5min) return false;
      if (key && state.keys[key] !== undefined && now - state.keys[key] < s.same_key_s * 1000) return false;   // one chime per position + kind per window
    }
    state.times.push(now);
    if (severity !== 'critical') state.soft.push(now);
    if (key) state.keys[key] = now;
    return true;
  }
  // Tone recipes: [frequency Hz, start s, duration s, waveform]. Pitch and rhythm differ per severity so stop vs target is audible.
  const TONES = {
    stop:     [[880, 0, .16, 'sawtooth'], [622, .2, .16, 'sawtooth'], [880, .4, .16, 'sawtooth'], [622, .6, .26, 'sawtooth']],  // harsh alternating siren
    twotone:  [[660, 0, .2, 'triangle'], [494, .26, .3, 'triangle']],                                                              // falling warning pair
    consider: [[440, 0, .45, 'sine']],                                                                                             // one calm, low tone
    rise:     [[523, 0, .12, 'sine'], [659, .14, .12, 'sine'], [784, .28, .22, 'sine']],                                           // soft rising chime
    double:   [[784, 0, .14, 'sine'], [1047, .17, .3, 'sine'], [784, .6, .14, 'sine'], [1047, .77, .35, 'sine']],                  // short celebratory double chime
    tick:     [[1320, 0, .05, 'square']],
    // 8 Oct 2026 (user): siren = rising/falling two-tone ~1.5 s (5th value: glide target Hz); coins = short bright clinks;
    // chime = two soft notes
    // 9 Oct 2026 (user): the siren is a bit longer (~2.2 s, six sweeps); a CRITICAL event plays it twice (loud.critical_siren_times)
    siren:    [[620, 0, .36, 'sawtooth', 960], [960, .37, .36, 'sawtooth', 620], [620, .74, .36, 'sawtooth', 960], [960, 1.11, .36, 'sawtooth', 620],
               [620, 1.48, .36, 'sawtooth', 960], [960, 1.85, .36, 'sawtooth', 620]],
    coins:    [[2093, 0, .07, 'triangle'], [2637, .09, .07, 'triangle'], [2349, .2, .07, 'triangle'], [3136, .3, .09, 'triangle'], [2637, .45, .12, 'triangle']],
    chime:    [[659, 0, .3, 'sine'], [880, .32, .45, 'sine']],
  };
  // Coalescing (see the table above). Pure: state is passed in.
  const SOUND_PRIORITY = {siren: 3, coins: 2, double: 2, chime: 1, rise: 1, consider: 1};
  const COALESCE_MS = 5000;   // default of CONFIG.sound.coalesce_ms
  const NO_LONGER_READY = 'No longer ready';
  // The bounded repeats of one CRITICAL event (repeat.times) are not coalesced: they are that event's own sound.
  function coalesce(state, now, sound, windowMs = COALESCE_MS) {
    const prio = SOUND_PRIORITY[sound] || 0;
    if (state.until && now < state.until && prio <= state.prio) return false;
    state.until = now + windowMs; state.prio = prio;
    return true;
  }
  // T-3114: may this effect's sound start now? state = {coal, ideaCoal}. An idea's ring has its own coalesce state: it waits
  // while a sound about a held position is in its window and never writes to that state, so it can never cost an exit its
  // sound. ``budget()`` (optional) is the rate limit, asked last, so a refused sound spends nothing and can be retried. Pure.
  function trySound(state, now, eff, windowMs = COALESCE_MS, budget = null) {
    const key = eff.everyEvent ? 'ideaCoal' : 'coal';
    if (eff.everyEvent && state.coal.until && now < state.coal.until) return false;
    const next = {...state[key]};
    if (!coalesce(next, now, eff.sound, windowMs) || (budget && !budget())) return false;
    state[key] = next;
    return true;
  }
  // 9 Oct 2026 (user): APPROACHING notices (monitor.queue.items, event_type APPROACHING; never approvable). The first
  // payload only primes (a reload never chimes); once per notice; TEST rows and lapsed / closed rows never count. Pure.
  const APPROACH_DONE = /^(LAPSED|EXPIRED|REJECTED|DISMISSED|CLOSED|WITHDRAWN|VOID)/;
  const approachType = i => String((i && i.payload && i.payload.event_type) || (i && i.event_type) || '').toUpperCase();
  function approachingIds(items, state) {
    const ids = (Array.isArray(items) ? items : []).filter(i => i && i.event_id && !i.test && approachType(i) === 'APPROACHING'
      && !APPROACH_DONE.test(String(i.status || ''))).map(i => String(i.event_id));
    state.seen = state.seen || new Set();
    const fresh = state.primed ? ids.filter(id => !state.seen.has(id)) : [];
    ids.forEach(id => state.seen.add(id));
    state.primed = true;
    return fresh;
  }
  // Banner tone (2026-10-07 desk review item 3): CRITICAL is URGENT; any warn item (STALE PRICE: stop and target not watched)
  // is red DANGER, never a green NOTE; green only when every item is good news (target reached). Pure.
  function bannerTone(items) {
    const sev = !items.length ? '' : items.some(e => e.severity === 'critical') ? 'critical' : items.some(e => e.severity === 'warn') ? 'danger' : 'good';
    const label = e => e.severity === 'critical' ? 'URGENT' : e.event === 'QUOTE_STALE' ? 'STALE PRICE' : e.severity === 'warn' ? 'WARNING' : 'NOTE';
    return {sev, labels: items.map(label)};
  }
  // T-888 (lead decision 16 Oct, T-886 spec 11a: one event, one alert). A line of this file (URGENT, NOTE, ...) and a desk
  // CRITICAL line are the same event when they carry the same event id, or the same position (or idea) and the same event
  // type within the alert group window (alerts.yaml grouping.window_seconds, 300 s). The desk's CRITICAL line is the higher
  // severity, so it is the one line shown and its Acknowledge acknowledges both; this file's line is hidden while its flash,
  // tab title and sound stay (the sound plays once, from here: the siren for a stop). A CRITICAL line is never merged away,
  // grouped, capped or snoozed. Pure.
  const MERGE_WINDOW_MS = 300000;
  function sameEvent(f, d, windowMs = MERGE_WINDOW_MS) {
    if (!f || !d) return false;
    const ids = (Array.isArray(d.ids) ? d.ids : []).map(str).concat(str(d.id)).filter(Boolean);
    if (f.id && ids.includes(str(f.id))) return true;
    if (!f.type || str(f.type).toUpperCase() !== str(d.type).toUpperCase()) return false;
    const samePos = Boolean(f.positionId && d.positionId && str(f.positionId) === str(d.positionId));
    const sameIdea = Boolean(f.ideaId && d.ideaId && str(f.ideaId) === str(d.ideaId));
    if (!samePos && !sameIdea) return false;
    const a = num(f.at), b = num(d.at);
    return Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) <= windowMs;
  }
  // fxLines: this file's banner effects [{id, type, positionId, ideaId, at}]; deskCritical: the desk's unacknowledged CRITICAL
  // groups [{id, ids, type, positionId, ideaId, at}]. Returns byDesk (desk line id -> the merged effect ids) and hidden.
  function mergeAlertLines(fxLines, deskCritical, windowMs = MERGE_WINDOW_MS) {
    const byDesk = new Map(), hidden = new Set(), desk = Array.isArray(deskCritical) ? deskCritical : [];
    for (const f of (Array.isArray(fxLines) ? fxLines : [])) {
      const d = desk.find(x => sameEvent(f, x, windowMs));
      if (!d) continue;
      hidden.add(str(f.id));
      byDesk.set(str(d.id), [...(byDesk.get(str(d.id)) || []), str(f.id)]);
    }
    return {byDesk, hidden};
  }
  // T-888: at most `cap` of this file's lines (URGENT / NOTE / STALE PRICE, already in severity order) show; "+N more" opens
  // the rest. The desk's CRITICAL lines never pass through here. No cap (0 / unset) or expanded: every line. Pure.
  function capLines(items, cap, expanded) {
    const list = Array.isArray(items) ? items : [];
    if (expanded || !(Number(cap) > 0) || list.length <= cap) return {shown: list, more: 0};
    return {shown: list.slice(0, cap), more: list.length - cap};
  }
  // Session modes in which the market is closed (header badge from alert-acks.js); unknown counts as open (fail visible).
  const marketOpenFor = mode => !['PRE_OPEN', 'CLOSED', 'HOLIDAY'].includes(String(mode || 'UNKNOWN'));

  // ── T-394.3 sound ownership (docs/designs/T-394-app-shell.md §5; docs/reviews/2026-10/ux-T-394-review.md must-fix 3) ──
  // Exactly ONE MarketMind tab plays alert sounds: a tab that can sound first (T-3111: `audio`, its AudioContext is running: a
  // hidden Desk tab nobody clicked outranked a visible tab with sound on, so nothing played), then a Desk tab, then the most recently focused tab.
  // Every tab writes one small record to localStorage and runs the same election, so all of them agree without a leader
  // (T-1758: the framed Desk and its parent-verdict rule are gone with the old Desk, T-1645). Sound only: every banner,
  // flash and title change stays in every tab. No storage (blocked): each tab owns itself (never silent by error).
  const OWNER_PREFIX = 'mm-sound-peer:';
  const OWNER_STALE_MS = 90000;   // longer than Chrome's 1-minute timer alignment for long-hidden tabs; a closed tab removes its record
  const OWNER_BEAT_MS = 10000;
  // Pure: the winning record id, or null. Records whose audio runs first; then Desk records; then the most recent focus; then the smaller id (stable tie).
  function electSoundOwner(peers, now, staleMs = OWNER_STALE_MS) {
    const live = (Array.isArray(peers) ? peers : []).filter(p => p && p.id && Number.isFinite(Number(p.seen)) && now - Number(p.seen) <= staleMs);
    if (!live.length) return null;
    const heard = live.some(p => p.audio) ? live.filter(p => p.audio) : live;
    const pool = heard.some(p => p.desk) ? heard.filter(p => p.desk) : heard;
    pool.sort((a, b) => (Number(b.focusedAt) || 0) - (Number(a.focusedAt) || 0) || (String(a.id) < String(b.id) ? -1 : String(a.id) > String(b.id) ? 1 : 0));
    return String(pool[0].id);
  }
  // One participant. env = {storage, id, desk, focusedAt, now(), onChange(owner, winnerId), prefix, staleMs}. No timers inside:
  // the caller calls beat() on its own tick and onStorage() from the window 'storage' event (both tested in node).
  function createSoundOwner(env = {}) {
    const prefix = env.prefix || OWNER_PREFIX, staleMs = env.staleMs || OWNER_STALE_MS, now = env.now || (() => Date.now());
    const self = {id: str(env.id) || `t-${Math.random().toString(36).slice(2, 10)}`, desk: Boolean(env.desk), focusedAt: Number(env.focusedAt) || 0, audio: false};
    let owner = false, winner = null, stopped = false;
    const store = () => env.storage || null;
    const remove = key => { try { if (store()) store().removeItem(key); } catch { /* storage blocked */ } };
    function read() {
      const s = store(), out = [];
      if (!s) return out;
      try {
        const keys = [];
        for (let i = 0; i < s.length; i++) { const k = s.key(i); if (k && k.startsWith(prefix)) keys.push(k); }
        for (const k of keys) {
          let p = null;
          try { p = JSON.parse(s.getItem(k)); } catch { p = null; }
          if (!p || !p.id || now() - Number(p.seen) > staleMs * 4) { remove(k); continue; }   // a crashed tab's record is cleaned up
          out.push(p);
        }
      } catch { /* storage blocked: this tab decides alone */ }
      return out;
    }
    function elect() {
      const t = now();
      const peers = read().filter(p => String(p.id) !== self.id);
      const w = stopped ? null : electSoundOwner([...peers, {...self, seen: t}], t, staleMs);
      const was = owner, wasWinner = winner;
      winner = w; owner = !stopped && w === self.id;
      if ((owner !== was || winner !== wasWinner) && typeof env.onChange === 'function') { try { env.onChange(owner, winner); } catch { /* listener */ } }
      return owner;
    }
    function beat() {
      if (stopped) return false;
      try { if (store()) store().setItem(prefix + self.id, JSON.stringify({...self, seen: now()})); } catch { /* storage blocked */ }
      return elect();
    }
    return {
      get id() { return self.id; },
      beat, elect,
      // patch: {desk, focusedAt, audio}
      update(patch = {}) {
        if ('desk' in patch) self.desk = Boolean(patch.desk);
        if ('audio' in patch) self.audio = Boolean(patch.audio);
        if ('focusedAt' in patch) self.focusedAt = Number(patch.focusedAt) || 0;
        return beat();
      },
      onStorage(ev) { if (!ev || !ev.key || String(ev.key).startsWith(prefix)) elect(); },
      isOwner: () => owner, winner: () => winner,
      leave() { remove(prefix + self.id); owner = false; },   // pagehide: the next beat() (a page restored from cache) re-joins
      stop() { stopped = true; remove(prefix + self.id); owner = false; },
    };
  }
  // 9 Oct 2026: one output bus per AudioContext: master gain -> limiter (DynamicsCompressor, hard knee, ratio 20) -> speakers,
  // so louder voices that overlap are held under full scale instead of clipping. No compressor (old browser): the master
  // gain is lowered to 0.5 so the sum of two voices still stays under 1.
  function outputBus(ac, cfg = CONFIG) {
    if (ac.__mmBus) return ac.__mmBus;
    const L = cfg.loud || DEFAULT_CONFIG.loud, master = ac.createGain();
    let limiter = null;
    if (typeof ac.createDynamicsCompressor === 'function') {
      limiter = ac.createDynamicsCompressor();
      const set = (p, v) => { if (limiter[p] && typeof limiter[p] === 'object') limiter[p].value = v; };
      set('threshold', L.limiter.threshold_db); set('knee', L.limiter.knee_db); set('ratio', L.limiter.ratio);
      set('attack', L.limiter.attack_s); set('release', L.limiter.release_s);
      master.gain.value = L.master_gain; master.connect(limiter); limiter.connect(ac.destination);
    } else { master.gain.value = Math.min(L.master_gain, 0.5); master.connect(ac.destination); }
    ac.__mmBus = {master, limiter};
    return ac.__mmBus;
  }
  // Seconds one play of a tone lasts (for back-to-back repeats). Pure.
  const toneLength = name => Math.max(0, ...(TONES[name] || []).map(([, at, dur]) => at + dur));
  // How many times an effect's sound plays back to back: the CRITICAL siren twice (loud.critical_siren_times), else once. Pure.
  const soundTimes = (eff, cfg = CONFIG) => (eff && eff.sound === 'siren' && eff.severity === 'critical' ? Math.max(1, Number((cfg.loud || {}).critical_siren_times) || 1) : 1);
  // WebAudio tone player shared by the desk and the web shell. ac: a running AudioContext; volume 0..1; times: back-to-back
  // plays (CRITICAL siren 2). Every voice goes through outputBus (limiter). Returns played.
  function synth(ac, name, volume, times = 1) {
    if (!ac || ac.state !== 'running' || !TONES[name]) return false;
    const L = CONFIG.loud || DEFAULT_CONFIG.loud, level = (L.levels && (L.levels[name] ?? L.levels.other)) || 0.5;
    const vol = Math.max(0, Math.min(1, Number(volume) || 0)) * level, bus = outputBus(ac), t00 = ac.currentTime + 0.01;
    const n = Math.max(1, Math.min(3, Math.floor(Number(times) || 1))), step = toneLength(name) + (Number(L.repeat_gap_s) || 0.25);
    for (let k = 0; k < n; k++) {
      const t0 = t00 + k * step;
      for (const [freq, at, dur, wave, glide] of TONES[name]) {
        const osc = ac.createOscillator(), g = ac.createGain();
        osc.type = wave; osc.frequency.value = freq; osc.connect(g); g.connect(bus.master);
        if (glide && osc.frequency.linearRampToValueAtTime) { osc.frequency.setValueAtTime(freq, t0 + at); osc.frequency.linearRampToValueAtTime(glide, t0 + at + dur); }   // siren sweep
        g.gain.setValueAtTime(0, t0 + at); g.gain.linearRampToValueAtTime(vol, t0 + at + 0.015); g.gain.linearRampToValueAtTime(0, t0 + at + dur);
        osc.start(t0 + at); osc.stop(t0 + at + dur + 0.03);
      }
    }
    return true;
  }
  // Alert-flow audit 9 Oct 2026: a CRITICAL event whose first siren did not play (coalesced into another critical's siren
  // inside the 5 s window, or blocked for any other reason) still gets its own bounded repeats. Before, its plays stayed 0,
  // so its repeats never started and a second stop inside 5 s of the first was never heard on its own. Pure.
  function armRepeats(rec, eff, played, now) {
    if (played) rec.plays = 1;
    if (eff.repeat && (played || eff.severity === 'critical')) { rec.plays = 1; rec.nextRepeat = now + eff.repeat.every_s * 1000; }
    return rec;
  }
  // T-3092 (owner 6 Nov 2026: "control the flow but dont block them all"): how loudly ideas arrive, never whether they are
  // listed. Per window (alerts.yaml idea_flow) the rings_per_window ideas shown first (the server's order, not a quality
  // score: on screen 'shown first', never 'best') keep their own sound; a Ready,
  // verified idea always does and takes no place; the rest give up their sound to ONE notice per window that names the
  // count and direction ("+6 more bullish ideas"). Every effect stays in the list. No rank = last in the order, never silent.
  // No valid policy (alerts.yaml invalid or an old server): every idea rings. Stateless, so every tab and a reload agree. Pure.
  function groupWords(members) {
    const by = new Map();
    for (const m of members) by.set(m.direction || '', (by.get(m.direction || '') || 0) + 1);
    const parts = [...by].sort((a, b) => b[1] - a[1]).map(([word, n]) => `+${n} more${word ? ` ${word}` : ''}`);
    return `${parts.join(', ')} idea${members.length === 1 ? '' : 's'}`;
  }
  // Owner 7 Nov 2026: a signal that joined its stock and side's one alert is not new: no sound, whatever the policy, and it takes no place in
  // the window. Its row folds under the one that speaks for the group (group.head, the server's); its idea stays on the Desk.
  function foldJoined(effects) {
    for (const e of effects) {
      if (!e.everyEvent || !e.group || !e.group.joined) continue;
      e.sound = null;
      e.repeat = null;
      if (e.visual === 'flash') e.visual = 'static';
      if (!e.group.head) e.flow = 'joined';
    }
  }
  function applyFlow(effects, flow) {
    foldJoined(effects);
    const w = Number(flow && flow.window_seconds), max = Number(flow && flow.rings_per_window);
    if (!(w > 0) || !(max >= 0)) return effects;
    const buckets = new Map();
    for (const e of effects) {
      if (!e.everyEvent || e.verified || e.lapsed || !Number.isFinite(e.firedAt) || (e.group && e.group.joined)) continue;
      const key = Math.floor(e.firedAt / (w * 1000));
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(e);
    }
    const groups = [];
    for (const [key, list] of buckets) {
      const order = [...list].sort((a, b) => (b.rank ?? -Infinity) - (a.rank ?? -Infinity) || a.firedAt - b.firedAt || String(a.id).localeCompare(String(b.id)));
      const rest = order.slice(max);
      if (!rest.length) continue;
      const sound = rest.some(e => e.isNew && e.sound) ? 'chime' : null;
      for (const e of rest) { e.flow = 'grouped'; e.sound = null; }
      const id = `ideas:${key}`, text = groupWords(rest), first = rest[0];
      groups.push({id, event: 'IDEA_GROUP', severity: 'warn', symbol: '', positionId: '', category: '', tradingsymbol: '', source: 'group', level: null,
        label: text, text, banner: true, hold: false, parts: {subject: '', message: text, late: ''}, type: '', at: Math.max(...rest.map(e => e.firedAt)), ideaId: '',
        detail: text, visual: rest.every(e => e.visual === 'none') ? 'none' : 'static', sound, repeat: null, period_ms: first.period_ms, count: first.count,
        dedupe: id, why: [], isNew: Boolean(sound), everyEvent: true,   // T-3114: every member that gave up its sound rings the notice (each only once: it is then handled)
        flow: 'group',
        members: rest.map(e => ({id: e.id, direction: e.direction}))});
    }
    return groups.length ? [...effects, ...groups] : effects;
  }
  // T-3092: the ids an evaluation has handled, written to the day's fired set. A sound still queued (``waiting``: its turn has
  // not come, or the browser's audio is locked) is not handled yet: it plays then, also after a reload (T-3114: your trades'
  // sounds too). T-3114: a Ready alert no longer ready is not handled: it rings if it becomes Ready again. Pure.
  const handledIds = (effects, waiting) => (effects || [])
    .filter(e => e.isNew && e.visual !== 'none' && !e.lapsed && !(waiting && waiting.has(e.id))).map(e => e.id);
  // T-1181: the app-wide CRITICAL banner rule (web shell banner and the top-bar count): a critical event, or a stop
  // approaching on a held trade. Here, in the one alert rule module, so no page keeps its own copy. Pure.
  // T-3114: an effect still open: not resolved, acknowledged, snoozed or too old (plan). Pure.
  const isOpenEffect = e => Boolean(e) && e.visual !== 'none';
  const isBannerEffect = e => Boolean(e) && e.visual !== 'none' && (e.severity === 'critical' || e.event === 'STOP_APPROACHING' || (e.everyEvent === true && e.flow !== 'grouped' && e.flow !== 'joined'));
  const api = {rowStop, alertId, isBannerEffect, isOpenEffect, PREFS_KEY, readSoundPrefs, soundPrefsValue, soundAction, soundButton, approachingIds, armRepeats, outputBus, toneLength, soundTimes, CONFIG, DEFAULT_CONFIG, TONES, classify, plan, flashTiming, soundBudget, isLong, istDayOf, bannerTone, marketOpenFor,
    SOUND_PRIORITY, COALESCE_MS, coalesce, trySound, istHHMM, applyFlow, groupWords, setupsWords, handledIds,
    OWNER_PREFIX, OWNER_STALE_MS, OWNER_BEAT_MS, electSoundOwner, createSoundOwner, synth,
    MERGE_WINDOW_MS, sameEvent, mergeAlertLines, capLines};
  module.exports = api;
})();
