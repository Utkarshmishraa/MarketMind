"use strict";
// T-341 (user 6 Oct 2026): urgent-event effects for trades the user HAS TAKEN (open positions from /monitor): stop hit / approaching,
// early-exit warning, target approaching / hit, daily limit. The row pulses, a banner may stay until acknowledged and a short
// synthesised tone (WebAudio, no audio files) plays. Picks and ideas that merely appear get NO effect; an idea waiting in the approval
// queue only gets a highlighted background + "Needs your decision" (no sound, no fast flashing). PRESENTATION ONLY: it reads the same JSON the dashboard already
// (nothing below writes anything): it polls the same JSON the dashboard already
// polls (/monitor), never writes a trading value, never approves, orders or hides anything. Design:
// docs/designs/T-341-urgent-effects.md. Alert load control (config/alerts.yaml, R-090) is obeyed: opening quiet window (stop
// events excepted), flood mode (only CRITICAL events make sound, visuals slow down), one effect per event id, a sound rate cap.
// Safety of the effects themselves: never faster than 3 flashes/s (WCAG 2.3.1), a flash sequence ends after 5 s and settles to
// a static highlight, prefers-reduced-motion = static outline + the banner, no Notification API. Server text is written with
// textContent only (no HTML string building anywhere in this file).
(function (root) {
  // T-1724: only price and hhmm are used here, so the small fmt-core.js, not the whole Desk formatting file
  const F = (typeof module === 'object' && module.exports) ? require('./fmt-core.js') : root.MIA_FMT_CORE;
  // UNCALIBRATED defaults: every number below is a first guess, not tuned to any data. Edit here (or override with
  // window.MIA_FX_CONFIG before this file loads). Nothing here is a trading value or a stop / target rule.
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
      //   chime    | a NEW idea / ACTIVATED entry waiting for approval (stock and F&O); an       | a decision is waiting /
      //            | APPROACHING notice (staged row nearing its level, user 9 Oct 2026)         | check this row now
      //   (others) | TARGET_APPROACHING rise, QUOTE_STALE consider; INFO events stay silent     |
      // Several sounds inside COALESCE_MS: a lower or equal priority one is skipped (siren > coins > chime); a higher one
      // still plays at once (a siren is never delayed). This limits noise, never an alert: every visual stays.
      STOP_HIT:           {severity: 'critical', sound: 'siren',    repeat: {every_s: 20, times: 3}, banner: true,  hold: true,  stopRelated: true, label: 'Stop level reached: your plan says exit'},
      STOP_APPROACHING:   {severity: 'warn',     sound: 'siren',    banner: false, hold: false, stopRelated: true, label: 'Stop approaching'},
      EARLY_EXIT_WARNING: {severity: 'warn',     sound: 'siren',    banner: false, hold: true,  stopRelated: true, label: "Early-exit warning: review the position (not a stop; uncalibrated)"},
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
      WATCH_LOST:         {severity: 'warn',     sound: 'siren',     banner: true,  hold: true,  stopRelated: true, label: 'NOT WATCHED: your open positions could not be read'},
      // T-1270: the one alert service's MONITORING_FAILED (orchestrator/alerts/kinds.py): the Desk check could not watch the
      // approved trades this pass. Same treatment as WATCH_LOST (banner until acknowledged), the quieter 'consider' sound.
      MONITORING_FAILED:  {severity: 'warn',     sound: 'consider', banner: true,  hold: true,  stopRelated: true, label: 'MONITORING FAILED: approved trades are not being watched'},
      TRAIL_PROFIT:       {severity: 'good',     sound: 'coins',    banner: false, hold: false, label: 'Trailing stop moved: profit protected (your plan)'},
      POSITION_ADDED:     {severity: 'info',     sound: null,       banner: false, hold: false, label: 'Position added (more quantity)'},
      USER_STOP_MOVED:    {severity: 'info',     sound: null,       banner: false, hold: false, label: 'You moved your stop'},
      // 9 Oct 2026 (user): a staged row nearing its trigger (ideas.yaml entry_timing.approaching ON): row flash + one chime
      // (never the siren: the siren is for money at risk on a held / approved trade). Not approvable, no banner.
      APPROACHING:        {severity: 'good',     sound: 'chime',    banner: false, hold: false, label: 'Approaching its level: check this row (not an entry)'},
    },
    // server alert type -> effect event (types come from alerts.yaml tiers and early_exit.yaml)
    alert_types: {
      STOP_HIT: 'STOP_HIT', TRAILING_STOP_HIT: 'STOP_HIT', STOP_NEAR: 'STOP_APPROACHING',
      EARLY_EXIT_WARNING: 'EARLY_EXIT_WARNING', TARGET_1_HIT: 'TARGET_HIT', TARGET_2_HIT: 'TARGET_HIT', TARGET_3_HIT: 'TARGET_HIT',
      TARGET_HIT: 'TARGET_HIT', TARGET_REACHED: 'TARGET_HIT',
      // T-890: no DAILY_LIMIT_* / DAILY_BUDGET_* / LIMIT_LOSS_EXIT mapping: personal limits were removed (T-882 / T-887);
      // stored events of those types are history and make no sound, banner or flash
      PLAN_EXIT_REACHED: 'PLAN_EXIT_REACHED', PLAN_EXIT_NEAR: 'PLAN_EXIT_NEAR',
      // T-905: every alerts.yaml critical / action type has an effect (tests/test_t905_alert_types.js)
      TIME_EXIT: 'TIME_EXIT', EXPIRY_EXIT: 'EXPIRY_EXIT', STOP_TO_COST: 'TRAIL_PROFIT',
      WATCH_LOST: 'WATCH_LOST', MONITORING_FAILED: 'MONITORING_FAILED', TRAIL_MOVED: 'TRAIL_PROFIT', STOP_TRAILED: 'TRAIL_PROFIT', POSITION_ADDED: 'POSITION_ADDED', USER_STOP_MOVED: 'USER_STOP_MOVED',
    },
  };
  // Per-alert-type wording for stop-related events that share the STOP_HIT effect. The exit is the user's own plan, never an instruction.
  const TYPE_LABELS = {TRAILING_STOP_HIT: 'Trailing stop reached: your plan says exit',
    STOP_TO_COST: 'Stop moved to cost: risk removed (your plan)'};
  const isObj = v => v && typeof v === 'object' && !Array.isArray(v);
  const merge = (a, b) => { const o = {...a}; for (const k of Object.keys(b || {})) o[k] = isObj(b[k]) && isObj(a[k]) ? merge(a[k], b[k]) : b[k]; return o; };
  const CONFIG = merge(DEFAULT_CONFIG, root.MIA_FX_CONFIG || {});
  const num = v => (v === null || v === undefined || v === '' ? NaN : Number(v));
  const fin = v => Number.isFinite(num(v));
  const str = v => (v === null || v === undefined ? '' : String(v));

  // ── pure logic (node-tested: tests/test_t341_alerts_fx.js) ─────────────────────────────────────────────────────────
  function flashTiming(cfg, flood) {
    const f = cfg.flash, period = Math.max(f.min_period_ms, flood ? f.flood_period_ms : f.period_ms);
    return {period_ms: period, count: Math.max(1, Math.floor((f.max_seconds * 1000) / period))};   // count * period <= max_seconds
  }
  // IST calendar day (YYYY-MM-DD) of an instant; '' when it cannot be computed (then the day filter is skipped, the age cap stays).
  const istDayOf = ms => { try { return new Date(ms).toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}); } catch { return ''; } };
  const minutesText = s => { const m = Math.max(1, Math.round(s / 60)); return m >= 120 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };
  const levelOf = type => { const m = /TARGET_(\d)/.exec(type); return m ? Number(m[1]) : null; };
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
  function isLong(row) {
    const side = str(row.side).toUpperCase(), stop = num(row.current_stop ?? row.stop), avg = num(row.avg_price);
    if (side === 'BUY') return true;
    if (side === 'SELL') return false;
    return Number.isFinite(stop) && Number.isFinite(avg) ? stop < avg : true;
  }
  // T-803: the Desk runs in a frame of the app shell and a click in the shell is not a gesture for this frame (browser
  // autoplay rule), so the shell posts {mm: 'shell-gesture', v: 1} after its own first gesture. Believed only from the
  // same-origin parent window; it only resumes audio (the saved on / off stays as it is). Pure.
  function isShellGesture(ev, win) {
    return Boolean(ev && win && win.parent && win.parent !== win && ev.source === win.parent
      && ev.origin === (win.location && win.location.origin) && ev.data && ev.data.mm === 'shell-gesture' && ev.data.v === 1);
  }
  // T-803 RECURRING (16 Oct): the frame's own AudioContext needs a gesture INSIDE the frame on every visit (the Desk page is
  // a new document each time). The app shell's AudioContext lives for the whole app session and is unlocked by any
  // click in the app, so when framed the Desk plays through it: the shell answers {mm: 'shell-audio', v: 1, running, muted}
  // and plays {mm: 'shell-play', v: 1, name, times}. T-909: `muted` is the shell's one sound on / off button (null when an
  // older shell leaves it out). Believed only from the same-origin parent. Pure.
  function shellAudioState(ev, win) {
    if (!(ev && win && win.parent && win.parent !== win && ev.source === win.parent
      && ev.origin === (win.location && win.location.origin) && ev.data && ev.data.mm === 'shell-audio' && ev.data.v === 1)) return null;
    return {running: ev.data.running === true, muted: typeof ev.data.muted === 'boolean' ? ev.data.muted : null};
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
  // Candidate events from the monitor payload. Pure: no clock except input.now, no DOM.
  function classify(input, cfg = CONFIG) {
    const out = [], now = input.now, alerts = input.alerts || [], active = input.active || [], day = input.day || istDayOf(now);
    const byPos = new Map(active.map(r => [str(r.position_id || r.key), r]));
    const byIdea = new Map(active.filter(r => r.link && r.link.idea_id).map(r => [str(r.link.idea_id), r]));
    // T-801 (owner 15 Oct: "why am I seeing this when I have already exited"): the positions the Tracker reports CLOSED
    // today. A non-stop event (target reached, trail, approaching) on one of them is history, not something to act on.
    // Stop-related events still count until acknowledged (desk safety rule, T-612 expert review 1.3).
    const closed = new Set((input.closed || []).map(str).filter(Boolean));
    for (const a of alerts) {
      const type = str(a.event_type).toUpperCase(), ev = cfg.alert_types[type];
      if (!ev || !a.event_id) continue;
      const row = byPos.get(str(a.position_id)) || byIdea.get(str(a.idea_id));
      if (!row && a.position_id && closed.has(str(a.position_id)) && !(cfg.events[ev] || {}).stopRelated) continue;
      const held = Boolean(a.position_id) || Boolean(row) || a.category === 'PERSONAL_TRADE' || a.category === 'TRADE' || /^DAILY_(LIMIT|BUDGET)/.test(ev) || ev === 'WATCH_LOST' || ev === 'MONITORING_FAILED';
      if (!held || /EXPIRED/.test(type)) continue;
      const at = Date.parse(a.event_at);
      const ageS = Number.isFinite(at) ? Math.max(0, (now - at) / 1000) : Infinity;
      // T-366 (X4a): an event from an earlier session day, or older than the configured cap, never reaches the effects layer
      // (a Friday stop must not raise an URGENT banner on Monday). An unreadable time is kept but is never treated as fresh.
      if (Number.isFinite(at) && ((day && istDayOf(at) !== day) || ageS > cfg.max_event_age_seconds)) continue;
      const level = levelOf(type);
      const late = Number.isFinite(at) && ageS > cfg.late_seconds;
      const positionId = str(a.position_id || (row && (row.position_id || row.key)));
      // code review 23 Oct #3: the stop family (STOP_HIT and the Tracker's TRAILING_STOP_HIT, T-1115) carries the trail history
      const trail = ev === 'STOP_HIT' ? trailHistory(row, a) : '';
      const trailLabel = trail ? TYPE_LABELS.TRAILING_STOP_HIT : '';
      // T-911: the effect id is the alert's id from the one alert service (alert_key, "#n" after a re-fire): the desk
      // groups, the server acknowledgement and the app shell use the same id. A row stored before T-911 keeps its event id.
      out.push({id: str(a.alert_key || a.event_id), event: ev, source: 'alert', symbol: str((row && row.name) || a.name || a.tradingsymbol || a.symbol || a.title),
        positionId, tradingsymbol: str(a.tradingsymbol || (row && row.tradingsymbol)), ageS, level,
        type, at: Number.isFinite(at) ? at : null, ideaId: str(a.idea_id || (row && row.link && row.link.idea_id)),   // T-888: event identity for the one-line merge
        dedupe: `${positionId || a.tradingsymbol || a.symbol}|${ev}`,
        detail: trail ? `${trailLabel} · ${trail}` : ev === 'TARGET_HIT' && level ? `T${level} reached: time for the exit you planned (take profit or trail)` : '',
        label: trailLabel || TYPE_LABELS[type] || '',
        late, lateText: late ? `LATE: the event is ${minutesText(ageS)} old` : ''});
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
      const stop = num(r.current_stop ?? r.stop);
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
      const fresh = e.ageS <= cfg.fresh_seconds || (critical && e.source === 'alert' && Number.isFinite(e.ageS));
      const eff = {id: e.id, event: e.event, severity: def.severity, symbol: e.symbol, positionId: e.positionId, tradingsymbol: e.tradingsymbol, source: e.source,
        level: e.level || null, label: e.label || def.label, text: `${e.symbol ? e.symbol + ': ' : ''}${e.detail || e.label || def.label}${e.late ? ` · ${e.lateText}` : ''}`, banner: false, hold: Boolean(def.hold),
        // T-888: the banner line in parts (instrument, message, lateness), each a short run; the event identity for the merge
        parts: {subject: e.symbol ? `${e.symbol}:` : '', message: e.detail || e.label || def.label, late: e.late ? ` · ${e.lateText}` : ''},
        type: e.type || '', at: Number.isFinite(e.at) ? e.at : null, ideaId: e.ideaId || '', detail: e.detail || '',   // T-1115: the app banner reads a trailed stop's detail
        visual: 'none', sound: null, repeat: null, period_ms: timing.period_ms, count: timing.count, dedupe: e.dedupe, why: [], isNew};
      out.push(eff);
      if (ctx.acked(e.id)) { eff.why.push('acknowledged'); continue; }
      // server alerts: critical and target hit stay until acknowledged; everything else fades from the highlight after transient_hold_seconds
      const holdsUntilAck = e.source === 'alert' && def.hold && (critical || e.event === 'TARGET_HIT');
      if (e.source === 'alert' && !holdsUntilAck && e.ageS > cfg.transient_hold_seconds) { eff.why.push('too old'); continue; }
      eff.banner = Boolean(def.banner);
      eff.visual = 'static';
      if (!isNew) continue;
      if (def.severity === 'info') { eff.why.push('info: no flash, no sound'); continue; }   // alerts.yaml: INFO is collapsed and silent
      if (!fresh) { eff.why.push('stale event: static highlight only'); continue; }
      if (ctx.quiet && !def.stopRelated) { eff.why.push('opening quiet window: no flash, no sound'); continue; }   // stop-related events are never held back
      if (!ctx.reduced) eff.visual = 'flash'; else eff.why.push('reduced motion: static outline');
      if (ctx.muted) eff.why.push('muted');
      else if (ctx.flood && !critical) eff.why.push('flood mode: sound for CRITICAL only');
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
  const SOUND_PRIORITY = {siren: 3, coins: 2, chime: 1};
  const COALESCE_MS = 5000;   // default of CONFIG.sound.coalesce_ms
  // The bounded repeats of one CRITICAL event (repeat.times) are not coalesced: they are that event's own sound.
  function coalesce(state, now, sound, windowMs = COALESCE_MS) {
    const prio = SOUND_PRIORITY[sound] || 0;
    if (state.until && now < state.until && prio <= state.prio) return false;
    state.until = now + windowMs; state.prio = prio;
    return true;
  }
  // New ideas waiting for approval (monitor.queue.items: PENDING_APPROVAL entries; risk-gate BLOCKED and backtest HELD
  // rows are listed separately and never chime). The first payload only primes `seen` (a reload never chimes). Pure.
  // Owner 22 Oct ~15:15 (reverses T-1334's chime): "lets skip hard to exit trades as those are risky": a gate BLOCK row
  // never chimes, a thin-only (hard to exit) card included; the server lists those in queue.hard_to_exit, not in items.
  // A card whose live quote is NO_QUOTE is not chimed yet and not marked seen: it chimes once a quote judges it (fail
  // closed for sound; a new contract's first read is often still being fetched).
  const IDEA_ENTRY = /^(IDEA|NEW_IDEA|ACTIVATED)$/;
  function newIdeaIds(items, state) {
    const list = Array.isArray(items) ? items : [];
    const entry = i => i && i.status === 'PENDING_APPROVAL' && i.event_id && !i.test
      && /_IDEA$/.test(String(i.category || '')) && IDEA_ENTRY.test(String((i.payload && i.payload.event_type) || i.event_type || 'IDEA'))
      && !(i.risk_gate && i.risk_gate.verdict === 'BLOCK');
    const ids = list.filter(i => entry(i) && !(i.liquidity && i.liquidity.verdict === 'NO_QUOTE'))
      .map(i => String(i.event_id));
    state.seen = state.seen || new Set();
    if (!state.primed) list.filter(entry).forEach(i => state.seen.add(String(i.event_id)));   // a reload never chimes (NO_QUOTE too)
    const fresh = state.primed ? ids.filter(id => !state.seen.has(id)) : [];
    ids.forEach(id => state.seen.add(id));
    state.primed = true;
    return fresh;
  }
  // 9 Oct 2026 (user): APPROACHING notices (monitor.queue.items, event_type APPROACHING; never approvable). Same priming
  // rule as newIdeaIds (a reload never chimes); once per notice; TEST rows and lapsed / closed rows never count. Pure.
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
  // Whether the new-idea chime may play: sound off, the opening quiet window and flood mode keep it silent. Pure.
  const chimeAllowed = c => !(c.muted || c.quiet || c.flood);
  // ── New-idea sound policy (user decisions 8 Oct 2026, market expert panel Q4; DECISION-LEDGER NOTE 8 Oct) ─────────────
  // Only top-ranked new ideas chime, and none from new_idea_sound_until (14:45 IST) on. The values come from
  // config/alerts.yaml through GET /api/orchestrator/desk/day-policy (orchestrator/desk_day.py), never from this file.
  // A silent idea is still listed with its note; exit and stop sounds (plan() above) are never touched by this.
  // Top-ranked = the idea's underlying + direction (CE / long = BUY, PE / short = SELL) is in the day's ranked shortlist
  // (the daily scan ranked by score, cut to ideas.yaml ranking.top_n). Policy not loaded or invalid: the earlier behaviour
  // (every new idea may chime), so a config or network error never silences anything. Pure.
  const istHHMM = ms => { try { return F.hhmm(ms); } catch { return ''; } };
  function ideaSubject(item) {
    const p = (item && item.payload) || {}, c = p.contract || item?.contract || {};
    const ts = str(c.tradingsymbol || item?.tradingsymbol).toUpperCase();
    const ot = str(c.option_type || p.option_type).toUpperCase() || (/(CE|PE)$/.test(ts) ? ts.slice(-2) : '');
    const side = str(p.side || item?.side).toUpperCase();
    return {symbol: str(c.underlying || p.underlying || p.symbol || item?.symbol).toUpperCase(),
      direction: ot === 'CE' ? 'BUY' : ot === 'PE' ? 'SELL' : side === 'SELL' ? 'SELL' : 'BUY'};
  }
  // User decision 8 Oct 2026: an INDEX idea (underlying in ranking.index_underlyings = config/instruments.yaml segment INDEX)
  // is always top-ranked, also when the day's scan is missing; a stock idea needs its underlying + direction in the scan's top-N.
  function rankOf(subject, ranking) {
    const idx = ranking && Array.isArray(ranking.index_underlyings) ? ranking.index_underlyings.map(s => str(s).toUpperCase()) : [];
    if (subject && idx.includes(subject.symbol)) return {known: true, top: true, rank: null, index: true, reason: null};
    if (!ranking || ranking.available !== true) return {known: false, top: false, rank: null, reason: (ranking && ranking.reason) || 'ranked shortlist not loaded'};
    const list = subject.direction === 'SELL' ? ranking.sell : ranking.buy;
    const hit = (Array.isArray(list) ? list : []).find(r => r && str(r.symbol).toUpperCase() === subject.symbol);
    return {known: true, top: Boolean(hit), rank: hit ? hit.rank : null, reason: null};
  }
  function newIdeaSound(item, policy, atMs) {
    const p = policy && policy.new_idea_sound;
    if (!p || p.valid !== true) return {sound: true, note: '', rank: null, top: null, why: p ? `sound policy UNAVAILABLE: ${p.reason}` : 'sound policy not loaded'};
    const rk = rankOf(ideaSubject(item), policy.ranking);
    const base = {rank: rk.rank, top: rk.known ? rk.top : null, why: ''};
    if (p.mode === 'off') return {...base, sound: false, note: 'no sound: new-idea sound is off'};
    const t = istHHMM(atMs);
    if (p.until_ist && t && t >= p.until_ist) return {...base, sound: false, note: `no sound after ${p.until_ist}`};
    if (p.mode === 'all') return {...base, sound: true, note: ''};
    if (!rk.known) return {...base, sound: false, note: `no sound: rank unavailable (${rk.reason})`};
    if (rk.index) return {...base, sound: true, note: 'index idea: always sounds'};
    const n = policy.ranking && policy.ranking.top_n;
    return rk.top ? {...base, sound: true, note: `top-ranked #${rk.rank}`} : {...base, sound: false, note: `no sound: not in today's top-${n || 'N'} scan`};
  }
  // The note a listed idea carries (decided at the idea's own event time, so a 14:30 idea viewed at 15:00 says why it
  // did or did not chime then). '' when there is nothing to say. Pure.
  const ideaEventMs = item => { const t = Date.parse((item && (item.event_at || item.received_at)) || ''); return Number.isNaN(t) ? null : t; };
  function ideaSoundNote(item, policy, nowMs) {
    const id = String((item && item.event_id) || '');
    if (id && ideaChimeNotes.has(id)) return ideaChimeNotes.get(id);
    const at = ideaEventMs(item);
    return newIdeaSound(item, policy, at === null ? nowMs : at).note;
  }
  // Keep the actual runtime outcome beside the existing policy note shown on each pending idea row.
  const ideaChimeNotes = new Map();
  function rememberIdeaChime(ids, note) {
    for (const id of ids) ideaChimeNotes.set(String(id), note);
    while (ideaChimeNotes.size > 200) ideaChimeNotes.delete(ideaChimeNotes.keys().next().value);
  }
  function chimeSuppressionReason({muted, quiet, flood, audioReady, owner, rateAllowed, coalesced, played}) {
    if (muted) return 'no chime: sound is muted';
    if (quiet) return 'no chime: opening quiet window';
    if (flood) return 'no chime: flood mode';
    if (audioReady === false) return 'no chime: enable browser sound';
    if (owner !== true) return 'no chime: another tab owns sound';
    if (rateAllowed === false) return 'no chime: sound rate limit';
    if (coalesced === false) return 'no chime: merged into the current sound batch';
    if (played === false) return 'no chime: browser audio could not play';
    return '';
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
  // Exactly ONE MarketMind tab or frame plays alert sounds: a desk tab if one is open, otherwise the most recently focused
  // tab. Every participant (the web shell on any page, a stand-alone desk, the desk frame) writes one small record to
  // localStorage on its own origin and runs the same election, so all of them agree without a leader. The desk framed by
  // Server from another origin (:8001) follows its parent's verdict (postMessage, deskMayPlay) AND the election among the
  // desks of its own origin, so a stand-alone :8001 desk tab and the framed desk never both sound. Sound only: every
  // banner, flash and title change stays in every tab. No storage (blocked): each tab owns itself (never silent by error).
  const OWNER_PREFIX = 'mm-sound-peer:';
  const OWNER_STALE_MS = 90000;   // longer than Chrome's 1-minute timer alignment for long-hidden tabs; a closed tab removes its record
  const OWNER_BEAT_MS = 10000;
  const OWNER_GRACE_MS = 3000;    // a framed desk waits this long for its parent's verdict, then decides alone (older web shell)
  const DESK_STALE_MS = 90000;    // the shell treats its desk frame as gone after this long without a hello
  // Pure: the winning record id, or null. Desk records first; then the most recent focus; then the smaller id (stable tie).
  function electSoundOwner(peers, now, staleMs = OWNER_STALE_MS) {
    const live = (Array.isArray(peers) ? peers : []).filter(p => p && p.id && Number.isFinite(Number(p.seen)) && now - Number(p.seen) <= staleMs);
    if (!live.length) return null;
    const pool = live.some(p => p.desk) ? live.filter(p => p.desk) : live;
    pool.sort((a, b) => (Number(b.focusedAt) || 0) - (Number(a.focusedAt) || 0) || (String(a.id) < String(b.id) ? -1 : String(a.id) > String(b.id) ? 1 : 0));
    return String(pool[0].id);
  }
  // Pure: may the desk play? Framed with a parent verdict: both the parent's and the own-origin election. Otherwise the election.
  function deskMayPlay({embedded, parent, localOwner}) {
    if (!embedded || !parent) return Boolean(localOwner);
    return Boolean(parent.owner) && Boolean(localOwner);
  }
  // One participant. env = {storage, id, desk, focusedAt, now(), onChange(owner, winnerId), prefix, staleMs}. No timers inside:
  // the caller calls beat() on its own tick and onStorage() from the window 'storage' event (both tested in node).
  function createSoundOwner(env = {}) {
    const prefix = env.prefix || OWNER_PREFIX, staleMs = env.staleMs || OWNER_STALE_MS, now = env.now || (() => Date.now());
    const self = {id: str(env.id) || `t-${Math.random().toString(36).slice(2, 10)}`, desk: Boolean(env.desk), focusedAt: Number(env.focusedAt) || 0};
    let owner = false, winner = null, stopped = false, adopted = false;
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
      // patch: {desk, focusedAt, id}. A new id (a framed desk adopting its parent tab's id) replaces the old record.
      update(patch = {}) {
        if ('desk' in patch) self.desk = Boolean(patch.desk);
        if ('focusedAt' in patch) self.focusedAt = Number(patch.focusedAt) || 0;
        if (patch.id && String(patch.id) !== self.id) { if (!adopted) remove(prefix + self.id); self.id = String(patch.id); adopted = Boolean(patch.adopt); }
        return beat();
      },
      onStorage(ev) { if (!ev || !ev.key || String(ev.key).startsWith(prefix)) elect(); },
      isOwner: () => owner, winner: () => winner,
      // An adopted id belongs to the parent tab (same origin): its record is the parent's to remove.
      leave() { if (!adopted) remove(prefix + self.id); owner = false; },   // pagehide: the next beat() (a page restored from cache) re-joins
      stop() { stopped = true; if (!adopted) remove(prefix + self.id); owner = false; },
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
  // T-1181: the app-wide CRITICAL banner rule (web shell banner and the top-bar count): a critical event, or a stop
  // approaching on a held trade. Here, in the one alert rule module, so no page keeps its own copy. Pure.
  const isBannerEffect = e => Boolean(e) && e.visual !== 'none' && (e.severity === 'critical' || e.event === 'STOP_APPROACHING');
  const api = {isBannerEffect, isShellGesture, shellAudioState, PREFS_KEY, readSoundPrefs, soundPrefsValue, soundAction, soundButton, approachingIds, armRepeats, outputBus, toneLength, soundTimes, CONFIG, DEFAULT_CONFIG, TONES, classify, plan, flashTiming, soundBudget, isLong, istDayOf, bannerTone, marketOpenFor,
    SOUND_PRIORITY, COALESCE_MS, coalesce, newIdeaIds, chimeAllowed, istHHMM, ideaSubject, rankOf, newIdeaSound, ideaSoundNote, chimeSuppressionReason,
    OWNER_PREFIX, OWNER_STALE_MS, OWNER_BEAT_MS, OWNER_GRACE_MS, DESK_STALE_MS, electSoundOwner, deskMayPlay, createSoundOwner, synth,
    MERGE_WINDOW_MS, sameEvent, mergeAlertLines, capLines};
  if (typeof module === 'object' && module.exports) { module.exports = api; return; }
  if (typeof document === 'undefined') return;

  // ── browser layer ──────────────────────────────────────────────────────────────────────────────────────────────────
  const BASE = '/api/orchestrator';
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const load = (kind, key) => { try { return JSON.parse(root[kind].getItem(key) || 'null'); } catch { return null; } };
  const save = (kind, key, value) => { try { root[kind].setItem(key, JSON.stringify(value)); } catch { /* UI preference only */ } };
  // T-909: sound on / off only (readSoundPrefs: an old saved volume is ignored, an old mute is honoured)
  const prefs = readSoundPrefs(load('localStorage', PREFS_KEY));
  const savePrefs = () => { try { root.localStorage.setItem(PREFS_KEY, soundPrefsValue(prefs.muted)); } catch { /* UI preference only */ } };
  const fired = new Set(load('sessionStorage', 'mia-fx-fired') || []);
  const localAcks = new Set(load('sessionStorage', 'mia-fx-acked') || []);
  const persistFired = () => save('sessionStorage', 'mia-fx-fired', [...fired].slice(-500));
  const persistAcks = () => save('sessionStorage', 'mia-fx-acked', [...localAcks].slice(-500));
  const reducedQuery = root.matchMedia ? root.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const reduced = () => Boolean(reducedQuery && reducedQuery.matches);
  const istDay = () => { try { return new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Kolkata'}); } catch { return ''; } };
  if (reduced()) document.documentElement.classList.add('fx-reduced');
  if (reducedQuery && reducedQuery.addEventListener) reducedQuery.addEventListener('change', () => document.documentElement.classList.toggle('fx-reduced', reduced()));

  // audio
  let audio = null;
  let shellRunning = false;   // T-803: the app shell's audio is unlocked (framed Desk plays through it)
  const localReady = () => Boolean(audio && audio.state === 'running');
  const soundReady = () => localReady() || shellRunning;
  function ensureAudio() {
    if (!audio) {
      const Ctx = root.AudioContext || root.webkitAudioContext;
      if (!Ctx) return null;
      try { audio = new Ctx(); } catch { return null; }
    }
    if (audio.state !== 'running' && audio.resume) { try { const p = audio.resume(); if (p && p.catch) p.catch(() => {}); } catch { /* needs a gesture */ } }
    return audio;
  }
  // T-909: full level (the system volume decides loudness); the callers check the on / off button first
  function play(name, times = 1) {
    if (localReady()) return synth(audio, name, 1, times);
    if (!shellRunning || !TONES[name]) return false;
    try {   // T-803: the shell plays it (its audio survives page changes)
      root.parent.postMessage({mm: 'shell-play', v: 1, name, times}, root.location.origin);
      return true;
    } catch { return false; }
  }

  // T-394.3 sound ownership (browser). Framed by Server: the parent shell sends {mm: 'sound-owner'} verdicts and this desk
  // adopts the parent tab's id for the own-origin election; it says hello every few seconds (T-909: sound on / off belongs
  // to the shell's top-bar button, which tells this frame; the desk never sends its own). Not framed, or no verdict within OWNER_GRACE_MS: the own-origin election alone.
  const embedded = (() => { try { return Boolean(root.parent && root.parent !== root); } catch { return true; } })();
  const ownerStore = (() => { try { return root.localStorage || null; } catch { return null; } })();
  let parentVerdict = null, parentWin = null, parentOrigin = '*';
  const graceUntil = embedded ? Date.now() + OWNER_GRACE_MS : 0;
  const owner = createSoundOwner({storage: ownerStore, desk: true, focusedAt: document.hasFocus && document.hasFocus() ? Date.now() : 0});
  // true = this frame plays; false = another tab or frame plays; null = not decided yet (framed, waiting for the parent).
  const soundOwner = () => (embedded && !parentVerdict && Date.now() < graceUntil ? null
    : deskMayPlay({embedded, parent: parentVerdict, localOwner: owner.isOwner()}));
  function hello(focused) {
    if (!embedded) return;
    // fired: the shell must not re-sound what this desk already handled when sound moves to another tab
    try { root.parent.postMessage({mm: 'desk-hello', v: 1, focused: Boolean(focused), fired: [...fired].slice(-50)}, parentOrigin); } catch { /* parent gone */ }
  }
  root.addEventListener('message', ev => {
    const d = ev && ev.data;
    if (!embedded || ev.source !== root.parent || !d || d.mm !== 'sound-owner' || typeof d.owner !== 'boolean') return;
    parentWin = ev.source; parentOrigin = ev.origin && ev.origin !== 'null' ? ev.origin : '*';
    parentVerdict = {owner: d.owner, at: Date.now()};
    if (d.tabId) owner.update({id: String(d.tabId), adopt: true, focusedAt: Number(d.focusedAt) || 0});
  });
  const onFocus = () => {
    if (embedded && parentWin) { hello(true); return; }   // the parent owns the tab's focus time
    owner.update({focusedAt: Date.now()});
    hello(true);
  };
  root.addEventListener('focus', onFocus);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) onFocus(); });
  root.addEventListener('storage', ev => owner.onStorage(ev));
  root.addEventListener('pagehide', () => owner.leave());
  owner.beat(); hello(false);
  let ownerBeatAt = Date.now(), helloAt = Date.now();
  const budget = {}, coalesceState = {}, ideaState = {}, approachState = {};
  let dayPolicy = null;   // GET /desk/day-policy (new-idea sound policy, ranked shortlist, calendar); null until loaded
  // 8 Oct 2026 (user): a new idea waiting for approval chimes once (alert load control and mute obeyed; never repeats)
  // 8 Oct 2026 (user decision): only top-ranked new ideas, and none after new_idea_sound_until (newIdeaSound above).
  function ideaChime() {
    const items = monitor && monitor.queue && Array.isArray(monitor.queue.items) ? monitor.queue.items : [];
    const fresh = newIdeaIds(items, ideaState);
    if (!fresh.length) return false;
    const byId = new Map(items.map(i => [String(i && i.event_id), i])), now = Date.now();
    const loud = fresh.filter(id => newIdeaSound(byId.get(id), dayPolicy, now).sound);
    if (!loud.length) return false;
    const ctx = context(), owner = soundOwner();
    const initialReason = chimeSuppressionReason({muted: ctx.muted, quiet: ctx.quiet, flood: ctx.flood, audioReady: soundReady(), owner});
    if (initialReason) { rememberIdeaChime(loud, initialReason); return false; }
    if (!soundBudget(budget, Date.now(), 'warn', null)) {
      rememberIdeaChime(loud, chimeSuppressionReason({rateAllowed: false}));
      return false;
    }
    if (!coalesce(coalesceState, Date.now(), 'chime', coalesceMs())) {
      rememberIdeaChime(loud, chimeSuppressionReason({coalesced: false}));
      return false;
    }
    const played = play('chime');
    if (!played) rememberIdeaChime(loud, chimeSuppressionReason({played: false}));
    return played;
  }
  const coalesceMs = () => (Number.isFinite(Number(CONFIG.sound.coalesce_ms)) ? Number(CONFIG.sound.coalesce_ms) : COALESCE_MS);
  function maybePlay(eff, repeat = false) {
    if (prefs.muted || !eff.sound || !soundReady()) return false;
    if (soundOwner() !== true) return false;   // T-394.3: exactly one tab or frame sounds
    if (!soundBudget(budget, Date.now(), eff.severity, eff.dedupe)) return false;
    if (!repeat && !coalesce(coalesceState, Date.now(), eff.sound, coalesceMs())) return false;
    const ok = play(eff.sound, soundTimes(eff));   // 9 Oct: the CRITICAL siren plays twice back to back
    if (ok && eff.severity === 'critical') { const g = root.MIA_SOUND_GATE = root.MIA_SOUND_GATE || {last: 0, gap: null}; g.last = Date.now(); }
    return ok;
  }

  // state
  const live = new Map();   // effect id -> {eff, startedAt, flashUntil, plays, nextRepeat}
  let monitor = null, picks = null, prevPicks = new Map();
  const policy = () => (monitor && monitor.alerts_policy && monitor.alerts_policy.enabled ? monitor.alerts_policy : null);
  const inQuiet = () => { const p = policy(), n = Date.now(); return Boolean(p && p.quiet_from && p.quiet_until && n >= Date.parse(p.quiet_from) && n < Date.parse(p.quiet_until)); };
  const flooding = () => Boolean(policy() && monitor.alert_stats && monitor.alert_stats.flood);
  const serverAcks = () => root.MIA_ALERT_ACKS;
  const isAcked = id => localAcks.has(id) || Boolean(serverAcks() && serverAcks().isAcked && serverAcks().isAcked(id));
  const context = () => ({fired, acked: isAcked, quiet: inQuiet(), flood: flooding(), reduced: reduced(), muted: prefs.muted, soundReady: soundReady()});

  function ingest() {
    if (!monitor) return;
    const closed = (monitor.closed_today && Array.isArray(monitor.closed_today.items) ? monitor.closed_today.items : []).map(c => c.key || c.position_id);
    const effects = plan(classify({now: Date.now(), alerts: monitor.alerts || [], active: monitor.active || [], closed, day: istDay(), marketOpen: marketOpenFor(root.MIA_SESSION_MODE), derived: monitor.alerts_derived}), context());
    const seen = new Set();
    for (const eff of effects) {
      seen.add(eff.id);
      let rec = live.get(eff.id);
      if (eff.visual === 'none') { if (rec) live.delete(eff.id); continue; }
      if (!rec) {
        const now = Date.now();
        rec = {eff, startedAt: now, flashUntil: eff.visual === 'flash' ? now + eff.count * eff.period_ms : 0, plays: 0, nextRepeat: 0};
        live.set(eff.id, rec);
        if (eff.isNew) { fired.add(eff.id); persistFired(); }
        if (eff.sound && !soundReady()) rec.waitAudio = true;   // blocked only by the browser: played once if the user enables sound while the event is still fresh
        else if (eff.sound && soundOwner() === null) rec.waitOwner = true;   // T-394.3: framed, the parent's verdict is pending
        else if (eff.sound) armRepeats(rec, eff, maybePlay(eff), now);
      } else rec.eff = {...eff, sound: rec.eff.sound, repeat: rec.eff.repeat, isNew: rec.eff.isNew};
    }
    // a derived condition that no longer holds clears its own effect; a server alert clears on acknowledge or age
    for (const [id, rec] of live) {
      if (rec.eff.source === 'approach') { if (Date.now() - rec.startedAt > CONFIG.transient_hold_seconds * 1000) live.delete(id); continue; }   // 9 Oct: the highlight fades
      if (!seen.has(id) && rec.eff.source !== 'alert') live.delete(id);
    }
    ideaChime();
    approachFx();
    paint();
  }
  // 9 Oct 2026 (user): APPROACHING notices flash their row (desk v2 'appr:<idea_id>' rows, desk-watch rows and old-desk queue
  // rows) and play ONE chime per batch: sound off, the opening quiet window, flood mode, the new-idea sound policy
  // (14:45 IST rule, top-ranked / off), the non-critical rate cap and the coalescing window all apply. Never the siren.
  function approachFx() {
    // every queue list: an APPROACHING notice is never approvable, so the risk gate may list it under blocked / watch
    const q = (monitor && monitor.queue) || {};
    // T-1356: the server lists APPROACHING cards in queue.notices (Waiting for entry), one card per idea
    const items = ['items', 'blocked', 'watch', 'held', 'notices'].flatMap(k => (Array.isArray(q[k]) ? q[k] : []));
    const fresh = approachingIds(items, approachState);
    if (!fresh.length) return false;
    const byId = new Map(items.map(i => [String(i && i.event_id), i])), now = Date.now(), timing = flashTiming(CONFIG, flooding());
    const quiet = inQuiet();
    for (const id of fresh) {
      const it = byId.get(id) || {}, p = it.payload || {}, sym = str(p.symbol || it.symbol);
      const visual = quiet ? 'static' : reduced() ? 'static' : 'flash';   // the opening quiet window: highlight only
      const eff = {id: `appr:${id}`, event: 'APPROACHING', severity: 'good', symbol: sym, source: 'approach', positionId: '', tradingsymbol: '',
        ideaId: str(p.idea_id || it.idea_id), eventId: id, label: CONFIG.events.APPROACHING.label, text: `${sym}: ${CONFIG.events.APPROACHING.label}`,
        banner: false, hold: false, visual, sound: null, repeat: null, period_ms: timing.period_ms, count: timing.count, dedupe: `${id}|APPROACHING`, why: [], isNew: true};
      live.set(eff.id, {eff, startedAt: now, flashUntil: visual === 'flash' ? now + timing.count * timing.period_ms : 0, plays: 0, nextRepeat: 0});
    }
    const loud = fresh.filter(id => newIdeaSound(byId.get(id), dayPolicy, now).sound);
    if (!loud.length || !chimeAllowed(context()) || !soundReady()) return false;
    if (soundOwner() !== true) return false;   // T-394.3: exactly one tab or frame sounds
    if (!soundBudget(budget, now, 'warn', 'APPROACHING')) return false;
    if (!coalesce(coalesceState, now, 'chime', coalesceMs())) return false;
    return play('chime');
  }

  // DOM decoration: classes on existing elements, applied idempotently (rows are never re-rendered or reordered; the row
  // owners rewrite className on their own updates, so this runs every second and re-adds what is missing).
  const SEV = ['critical', 'warn', 'good', 'info'];
  const esc = s => (root.CSS && CSS.escape ? CSS.escape(s) : String(s).replace(/["\\]/g, '\\$&'));
  function rowsFor(eff) {
    const out = [];
    if (eff.positionId) document.querySelectorAll(`tr.mon-row[data-key="${esc(eff.positionId)}"], .dv-row[data-pos="${esc(eff.positionId)}"]`).forEach(n => out.push(n));   // audit 9 Oct: + desk v2 position rows
    if (eff.source === 'alert') document.querySelectorAll(`.alert-row[data-group-id="${esc(eff.id)}"]`).forEach(n => out.push(n));
    if (eff.source === 'approach') {   // 9 Oct: the desk v2 watch row, the desk-watch list row and the old queue row of the notice
      if (eff.ideaId) document.querySelectorAll(`.dv-row[data-key="appr:${esc(eff.ideaId)}"], .dw-row[data-idea="${esc(eff.ideaId)}"]`).forEach(n => out.push(n));
      document.querySelectorAll(`.queue-row[data-key="${esc(eff.eventId)}"], .dv-row[data-key="q:${esc(eff.eventId)}"]`).forEach(n => out.push(n));
    }
    return out;
  }
  function clearRow(n) {
    SEV.forEach(s => n.classList.remove('fx-' + s)); n.classList.remove('fx-on', 'fx-flash');
    n.style.removeProperty('--fx-period'); n.style.removeProperty('--fx-count'); delete n.dataset.fx; delete n.dataset.fxEvent;
  }
  function paint() {
    const now = Date.now(), want = new Map();
    for (const [id, rec] of live) {
      const eff = rec.eff;
      if (isAcked(id)) { live.delete(id); continue; }
      const flashing = rec.flashUntil > now && !reduced();
      for (const n of rowsFor(eff)) {
        const rank = SEV.indexOf(eff.severity), cur = want.get(n);
        if (!cur || rank < cur.rank || (rank === cur.rank && flashing && !cur.flashing)) want.set(n, {rank, sev: eff.severity, flashing, eff});
      }
    }
    document.querySelectorAll('.fx-on').forEach(n => { if (!want.has(n)) clearRow(n); });
    for (const [n, w] of want) {
      const cls = `fx-on fx-${w.sev}${w.flashing ? ' fx-flash' : ''}`;
      const present = n.classList.contains('fx-on') && n.classList.contains('fx-' + w.sev) && n.classList.contains('fx-flash') === w.flashing;
      if (n.dataset.fx === cls && present) continue;
      SEV.forEach(s => n.classList.remove('fx-' + s)); n.classList.remove('fx-flash');
      cls.split(' ').forEach(c => n.classList.add(c));
      n.style.setProperty('--fx-period', w.eff.period_ms + 'ms'); n.style.setProperty('--fx-count', String(w.eff.count));
      n.dataset.fx = cls; n.dataset.fxEvent = w.eff.event;
    }
    decide(); renderBanner(); title();
  }
  // Approval queue: an idea awaiting the user's decision gets a static tint, a slow pulse (CSS, off under reduced motion) and the
  // "Needs your decision" marker (CSS ::after) until it leaves PENDING_APPROVAL. Class only: no sound, no flash, rows never rebuilt.
  function decide() {
    const items = monitor && monitor.queue && Array.isArray(monitor.queue.items) ? monitor.queue.items : [];
    const pending = new Set(items.filter(i => i && i.status === 'PENDING_APPROVAL' && i.event_id).map(i => String(i.event_id)));
    document.querySelectorAll('.queue-row.fx-decide').forEach(n => { if (!pending.has(n.dataset.key)) n.classList.remove('fx-decide'); });
    pending.forEach(id => document.querySelectorAll(`.queue-row[data-key="${esc(id)}"]`).forEach(n => { if (!n.classList.contains('fx-decide')) n.classList.add('fx-decide'); }));
  }

  // banner (persistent until acknowledged) with per-event and global acknowledge
  const banner = el('aside', 'fx-banner');
  banner.id = 'fx-banner'; banner.hidden = true; banner.setAttribute('role', 'alert'); banner.setAttribute('aria-live', 'assertive');
  const bannerList = el('div', 'fx-banner-list'), ackAllBtn = el('button', 'btn fx-ack-all', 'Acknowledge all');
  ackAllBtn.type = 'button';
  // T-888: "+N more" (only when the desk caps the lines) opens and closes the full list in place
  const moreBtn = el('button', 'btn fx-more'); moreBtn.type = 'button'; moreBtn.hidden = true; moreBtn.setAttribute('aria-expanded', 'false');
  const sideActs = el('div', 'fx-banner-acts'); sideActs.append(ackAllBtn, moreBtn);
  banner.append(bannerList, sideActs);
  // T-888: set by the desk only ({cap, windowMs, critical: () => the desk's unacknowledged CRITICAL groups}); other hosts keep every line
  let deskLayout = null, expanded = false;
  const bannerEffects = () => [...live.values()].filter(r => r.eff.banner);
  const mergedAway = recs => {
    if (!deskLayout || typeof deskLayout.critical !== 'function') return new Set();
    let crit = [];
    try { crit = deskLayout.critical() || []; } catch { crit = []; }   // a desk error never hides a line: nothing is merged
    return mergeAlertLines(recs.map(r => r.eff), crit, deskLayout.windowMs || MERGE_WINDOW_MS).hidden;
  };
  function renderBanner() {
    const all = bannerEffects(), hidden = mergedAway(all);
    // most severe first (CRITICAL / URGENT, then STALE PRICE and warnings, then good news), so the cap keeps what matters
    const recs = all.filter(r => !hidden.has(r.eff.id)).sort((x, y) => SEV.indexOf(x.eff.severity) - SEV.indexOf(y.eff.severity)), items = recs.map(r => r.eff);
    const {shown, more} = capLines(items, deskLayout ? deskLayout.cap : 0, expanded);
    const capped = Boolean(deskLayout && deskLayout.cap > 0 && items.length > deskLayout.cap);
    if (!capped) expanded = false;
    const sig = shown.map(e => e.id + (e.why.some(w => /audio/.test(w)) && !soundReady() ? '!' : '')).join('|') + `#${more}#${expanded}`;
    banner.hidden = !items.length;
    const tone = bannerTone(shown);
    banner.dataset.sev = bannerTone(items).sev;
    banner.classList.toggle('fx-flash', banner.dataset.sev === 'critical' && recs.some(r => r.flashUntil > Date.now()) && !reduced());
    if (banner.dataset.sig === sig) return;
    banner.dataset.sig = sig;
    moreBtn.hidden = !capped;
    moreBtn.textContent = expanded ? 'Show fewer' : `+${more} more`;
    moreBtn.setAttribute('aria-expanded', String(expanded));
    moreBtn.title = expanded ? 'Show the first lines only' : `${more} more alert line${more === 1 ? '' : 's'}: open the full list`;
    bannerList.replaceChildren();
    for (const [i, e] of shown.entries()) {
      const line = el('div', `fx-banner-item fx-${e.severity}`), btn = el('button', 'btn fx-ack', 'Acknowledge');
      btn.type = 'button'; btn.dataset.fxId = e.id; btn.title = "Acknowledge: stops this row's highlight and sound (the alert stays in the feed)";
      // T-888: instrument, message and lateness are separate short runs (no 12-word cut ever lands inside the message)
      const p = e.parts || {subject: '', message: e.text, late: ''}, text = el('span', 'fx-banner-text');
      if (p.subject) text.append(el('span', 'fx-banner-sym', p.subject), document.createTextNode(' '));
      text.append(el('span', 'fx-banner-msg', p.message));
      if (p.late) text.append(el('span', 'fx-banner-late', p.late));
      line.append(el('strong', 'fx-banner-label', tone.labels[i]), text);
      if (!soundReady() && e.sound !== null) line.append(el('span', 'fx-banner-note', 'Sound blocked: click Enable sound'));
      line.append(btn);
      bannerList.appendChild(line);
    }
  }
  moreBtn.addEventListener('click', () => { expanded = !expanded; renderBanner(); });
  // opts.server false: the desk already acknowledged this same key on the server (its CRITICAL line), so only the local state
  function ack(id, opts = {}) {
    const rec = live.get(id), a = serverAcks();
    localAcks.add(id); persistAcks();
    if (opts.server !== false && rec && rec.eff.source === 'alert' && a && a.ack) {
      try { a.ack(id, {symbol: rec.eff.symbol, kind: rec.eff.event, tier: rec.eff.severity === 'critical' ? 'critical' : 'action'}); } catch { /* the local acknowledge still applies */ }
    }
    live.delete(id); paint();
  }
  // T-888: a line merged into a desk CRITICAL line is acknowledged from that line only (never by "Acknowledge all" here)
  const ackAll = () => { const away = mergedAway(bannerEffects()); [...live.keys()].filter(id => !away.has(id)).forEach(id => ack(id)); };
  bannerList.addEventListener('click', ev => { const b = ev.target instanceof Element ? ev.target.closest('.fx-ack') : null; if (b) ack(b.dataset.fxId); });
  ackAllBtn.addEventListener('click', () => ackAll());
  const app = document.getElementById('app') || document.body, topbar = document.querySelector('.topbar');
  app.insertBefore(banner, topbar && topbar.parentNode === app ? topbar.nextSibling : app.firstChild);

  // tab title for CRITICAL events while the tab is hidden (the Notification API is deliberately not used)
  let titleTimer = null, savedTitle = null, phase = false;
  const criticals = () => [...live.values()].map(r => r.eff).filter(e => e.severity === 'critical');
  function title() {
    const crit = criticals();
    if (document.hidden && crit.length) {
      if (savedTitle === null) savedTitle = document.title;
      if (!titleTimer) {
        phase = true;
        titleTimer = setInterval(() => {
          phase = !phase;
          const c = criticals();
          document.title = phase && c.length ? `(!) ${c[0].label}${c.length > 1 ? ` +${c.length - 1}` : ''} · ${c[0].symbol}` : (savedTitle || document.title);
        }, flooding() ? 2000 : 1000);   // one toggle per second (slower in flood mode), never near 3 per second
        document.title = `(!) ${crit[0].label} · ${crit[0].symbol}`;
      }
    } else if (titleTimer && !(document.hidden && crit.length)) {
      clearInterval(titleTimer); titleTimer = null;
      if (savedTitle !== null) { document.title = savedTitle; savedTitle = null; }
    }
  }
  document.addEventListener('visibilitychange', title);

  // T-909 (owner 17 Oct): ONE sound on / off button, no volume, no Sound test. Framed by the app, the shell's top bar has it
  // and tells this frame on / off and its audio state (below), so the desk shows none (one purpose, one control, R-110).
  // Stand-alone (:8001: its own origin, so its own saved preference) the desk shows the same single button, so a saved
  // mute there can always be undone. The page-wide unlock below never counts the button's own click, so the button acts
  // on the state the trader saw (Enable sound only unlocks; it never turns sound off by surprise).
  const ctl = embedded ? null : el('span', 'fx-ctl'), soundBtn = ctl ? el('button', 'fx-sound') : null;
  if (ctl) { ctl.id = 'fx-ctl'; soundBtn.type = 'button'; soundBtn.setAttribute('data-sound-toggle', ''); ctl.append(soundBtn); }
  function syncCtl() {
    if (!ctl) return;
    const b = soundButton({muted: prefs.muted, ready: soundReady()});
    if (soundBtn.textContent !== b.text) soundBtn.textContent = b.text;
    soundBtn.title = b.title; soundBtn.setAttribute('aria-pressed', String(b.pressed)); ctl.dataset.sound = b.state;
  }
  async function enable() {
    ensureAudio();
    if (audio && audio.resume) { try { await audio.resume(); } catch { /* retried on the next gesture */ } }
    syncCtl(); ingest(); tick();
  }
  if (soundBtn) soundBtn.addEventListener('click', async () => {
    const act = soundAction({muted: prefs.muted, ready: soundReady()});
    if (act === 'off') { prefs.muted = true; savePrefs(); syncCtl(); paint(); return; }
    if (act === 'on') { prefs.muted = false; savePrefs(); }
    await enable();
  });
  // the first gesture anywhere on the page unlocks audio (browser autoplay policy); the sound button decides itself (above)
  const onToggle = ev => Boolean(ev && ev.target && ev.target.closest && ev.target.closest('[data-sound-toggle]'));
  const unlock = ev => {
    if (onToggle(ev)) return;
    ensureAudio();
    // T-1052 (owner 18 Oct: "Sound button does not work"): a click in the framed Desk is also the app's audio gesture, so
    // the footer button turns from Enable to On (only shell -> Desk was wired before). Same origin only.
    if (embedded) { try { root.parent.postMessage({mm: 'desk-gesture', v: 1}, root.location.origin); } catch { /* parent gone */ } }
    setTimeout(() => { syncCtl(); if (soundReady()) ['pointerdown', 'keydown'].forEach(t => document.removeEventListener(t, unlock, true)); }, 60);
  };
  ['pointerdown', 'keydown'].forEach(t => document.addEventListener(t, unlock, true));
  root.addEventListener('message', ev => { if (isShellGesture(ev, root)) enable(); });   // T-803: a gesture in the app shell
  root.addEventListener('message', ev => {   // T-803 RECURRING: the shell's audio state; T-909: and its sound on / off
    const st = shellAudioState(ev, root);
    if (!st) return;
    const was = soundReady() && !prefs.muted;
    shellRunning = st.running;
    if (st.muted !== null) prefs.muted = st.muted;   // the shell saved it (same origin): not written again here
    syncCtl();
    if (!was && soundReady() && !prefs.muted) { ingest(); tick(); }
  });
  // T-909: the button in another tab of this origin (or the app shell around this frame) turned sound on / off
  root.addEventListener('storage', ev => { if (ev && ev.key === PREFS_KEY) { prefs.muted = readSoundPrefs(ev.newValue).muted; syncCtl(); } });
  // ask once at load; the shell also tells this frame the moment its audio unlocks
  if (embedded) { try { root.parent.postMessage({mm: 'shell-audio?', v: 1}, root.location.origin); } catch { /* parent gone */ } }
  if (ctl) (document.querySelector('.topbar-right') || document.querySelector('.topbar') || document.body).prepend(ctl);
  syncCtl();

  // polling (read-only GETs of the endpoints ideas-view.js already uses). T-389.1: through the shared desk poller, so a
  // second /monitor consumer on the page shares one request and one timer. It keeps polling while the tab is hidden
  // (whileHidden): a CRITICAL stop event must still sound and flash the tab title when the user is on another tab.
  const MONITOR_URL = BASE + '/monitor?mode=live&view=desk';   // T-602: the desk's url, so the shared poller sends one request
  const MONITOR_MS = Math.max(5, Number(CONFIG.poll_seconds.monitor) || 15) * 1000;
  const DESK_POLL = root.MIA_DESK_POLL || null;
  async function getJson(path) {
    const r = await fetch(BASE + path, {headers: {Accept: 'application/json'}, cache: 'no-store'});
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  }
  let busy = false;
  async function pollDirect() {   // only when desk-poll.js did not load
    if (busy) return;
    busy = true;
    try { monitor = await getJson('/monitor?mode=live&view=desk'); } catch { /* keep the last payload: nothing is inferred */ }
    busy = false; ingest();
  }
  const poll = () => (DESK_POLL ? DESK_POLL.refreshNow(MONITOR_URL) : pollDirect());
  function tick() {
    const now = Date.now();
    if (now - ownerBeatAt >= OWNER_BEAT_MS) { ownerBeatAt = now; owner.beat(); }
    if (embedded && now - helloAt >= 5000) { helloAt = now; hello(false); }
    for (const rec of live.values()) {
      const e = rec.eff;
      if (rec.waitOwner && soundOwner() !== null) {
        rec.waitOwner = false;   // decided: this frame plays it once if it is the owner, otherwise the owner tab already did
        if (soundOwner() === true && now - rec.startedAt <= CONFIG.fresh_seconds * 1000 && !isAcked(e.id) && maybePlay(e)) { rec.plays = 1; if (e.repeat) rec.nextRepeat = now + e.repeat.every_s * 1000; }
      }
      if (rec.waitAudio && soundReady()) {
        rec.waitAudio = false;
        if (now - rec.startedAt <= CONFIG.fresh_seconds * 1000 && !isAcked(e.id) && maybePlay(e)) { rec.plays = 1; if (e.repeat) rec.nextRepeat = now + e.repeat.every_s * 1000; }
      }
      if (e.repeat && rec.plays > 0 && rec.plays < e.repeat.times && rec.nextRepeat && now >= rec.nextRepeat && !isAcked(e.id)) {
        rec.nextRepeat = now + e.repeat.every_s * 1000;
        rec.plays += 1;   // a muted or blocked repeat is still spent: no surprise burst on unmute
        maybePlay(e, true);
      }
    }
    paint(); syncCtl();
  }
  root.MIA_ALERT_FX = {
    // T-909: prefs = {muted} only; soundOn = the button is on and the browser lets this page play (trade-alarm.js reads it)
    prefs: () => ({...prefs}), soundOn: () => !prefs.muted && soundReady(), active: () => [...live.values()].map(r => ({id: r.eff.id, event: r.eff.event, severity: r.eff.severity, plays: r.plays})),
    poll, ingest, ack, ackAll, enable, play, config: CONFIG,
    // 8 Oct 2026: the day policy (new-idea sound, ranked shortlist, calendar) and the note a listed idea carries
    dayPolicy: () => dayPolicy, ideaSoundNote: item => ideaSoundNote(item, dayPolicy, Date.now()), newIdeaSound, rankOf,
    // 8 Oct: desk v2 composes with the "(!)" title flash instead of overwriting it (desk-model.js composeTitle)
    titleFlashing: () => savedTitle !== null,
    // T-394.3: true = this tab / frame plays alert sounds; false = another one does; null = waiting for the web shell
    soundOwner, ownerId: () => owner.id,
    setBaseTitle: t => { if (savedTitle === null) return false; savedTitle = String(t); return true; },
    // T-888: the banner lines (event identity, for the desk's one-line merge) and the desk layout (cap + its CRITICAL groups)
    bannerLines: () => bannerEffects().map(r => ({id: r.eff.id, type: r.eff.type, positionId: r.eff.positionId, ideaId: r.eff.ideaId, at: r.eff.at,
      severity: r.eff.severity, event: r.eff.event, sound: r.eff.sound, soundBlocked: !soundReady() && r.eff.sound !== null})),
    setDeskLayout: layout => { deskLayout = layout && typeof layout === 'object' ? layout : null; renderBanner(); },
    mergeAlertLines, capLines,
  };
  root.addEventListener('mia-alert-acks', () => paint());
  if (DESK_POLL) {
    DESK_POLL.subscribe(MONITOR_URL, MONITOR_MS, data => { monitor = data; ingest(); }, () => ingest(),   // error: keep the last payload
      {delayMs: 1500, whileHidden: true});
  } else {
    setTimeout(pollDirect, 1500);
    setInterval(pollDirect, MONITOR_MS);
  }
  // 8 Oct 2026: the day policy (a slow source: the shortlist is the daily scan's). Error: keep the last payload; never loaded =
  // the earlier behaviour (every new idea may chime). Other views read it through MIA_ALERT_FX.dayPolicy() or the same key.
  const POLICY_URL = BASE + '/desk/day-policy';
  const setPolicy = d => { dayPolicy = d && typeof d === 'object' ? d : dayPolicy; try { root.dispatchEvent(new CustomEvent('mia-day-policy')); } catch { /* old browser */ } };
  if (DESK_POLL) DESK_POLL.subscribe(POLICY_URL, 300000, setPolicy, () => {}, {whileHidden: true});
  else {
    const pollPolicy = async () => { try { setPolicy(await getJson('/desk/day-policy')); } catch { /* keep the last payload */ } };
    pollPolicy(); setInterval(pollPolicy, 300000);
  }
  setInterval(tick, 1000);
})(typeof window !== 'undefined' ? window : globalThis);
