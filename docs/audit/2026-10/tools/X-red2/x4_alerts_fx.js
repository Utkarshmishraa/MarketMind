// Red team 2, attack X4: alerts-fx.js pure layer (classify + plan) with hostile but realistic /monitor payloads.
// Run: node D:/Projects/MarketMind/docs/audit/2026-10/tools/X-red2/x4_alerts_fx.js
// X4a: a STOP_HIT alert from Friday 10:00 is still in the 30-row alerts feed on Monday 09:20 (build_monitor selects
//      ALERT_ONLY rows with no date filter, monitor.py:692); the server ack row is older than the 36 h ack lookback
//      (alert_acks.py DEFAULT_LOOKBACK_HOURS) and the local ack lived in sessionStorage -> URGENT banner again, for a
//      position that is no longer open (classify does not require the position to be in `active`).
// X4b: a long position whose stop has been trailed above the average price, Tracker row without `side`:
//      isLong() infers SHORT from stop > avg -> no STOP_APPROACHING while price falls toward the trailed stop.
// X4c: volume slider at 0: plan() treats it as muted but the header button text is derived from prefs.muted only
//      ("Sound on") -> a stop siren is silently dropped while the control says Sound on (alerts-fx.js:207, 362).
const path = 'D:/Projects/MarketMind/mia/orchestrator/dashboard/alerts-fx.js';
const fx = require(path);
const out = x => console.log(JSON.stringify(x));

// X4a
const monday = Date.parse('2026-10-12T09:20:00+05:30');
const friAlert = {event_id: 'TRK-STOP-P77', event_type: 'STOP_HIT', category: 'PERSONAL_TRADE', position_id: 'P77',
  event_at: '2026-10-09T10:00:00+05:30', name: 'TATAMOTORS 26OCT 700 CE', status: 'ALERT_ONLY'};
const ev = fx.classify({now: monday, alerts: [friAlert], active: []});
const eff = fx.plan(ev, {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true});
out({case: 'X4a-stale-stop-banner', active_positions: 0, ageHours: Math.round(ev[0].ageS / 3600),
  banner: eff[0].banner, severity: eff[0].severity, visual: eff[0].visual, text: eff[0].text, why: eff[0].why});

// X4b: long, avg 100, trailed stop 110, ltp falling 125 -> 112 (2 points above the stop)
for (const ltp of [125, 115, 112]) {
  const row = {position_id: 'P5', name: 'LT', avg_price: 100, current_stop: 110, ltp, targets: [130, 140], quote_stale: false};
  const c = fx.classify({now: monday, alerts: [], active: [row]});
  const withSide = fx.classify({now: monday, alerts: [], active: [{...row, side: 'BUY'}]});
  out({case: 'X4b-trailed-long-no-side', ltp, isLong: fx.isLong(row), events_without_side: c.map(e => e.event),
    events_with_side_BUY: withSide.map(e => e.event)});
}

// X4c: muted flag false, volume 0
const stopEv = fx.classify({now: monday, alerts: [{...friAlert, event_id: 'TRK-STOP-P78', event_at: '2026-10-12T09:19:50+05:30'}], active: []});
const prefs = {muted: false, volume: 0};
const e2 = fx.plan(stopEv, {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false,
  muted: prefs.muted || prefs.volume <= 0, soundReady: true});
out({case: 'X4c-volume-zero', header_button_text: prefs.muted ? 'Muted' : 'Sound on', sound: e2[0].sound, why: e2[0].why});
