// Agent Q, attack Q5: urgent-event effects layer (alerts-fx.js, COMMITTED version) for events that should fire for a
// trade the user HAS TAKEN but do not. Pure functions only (classify + plan); SIMULATED events.
// Run: cd D:/Projects/MarketMind/mia && git show HEAD:mia/orchestrator/dashboard/alerts-fx.js > %TEMP%/fx.js (done below)
//      node ../docs/audit/2026-10/tools/Q/q5_alert_effects.js
const {execSync} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const src = execSync('git show HEAD:mia/orchestrator/dashboard/alerts-fx.js', {cwd: path.resolve(__dirname, '../../../../..')});
const file = path.join(os.tmpdir(), 'q5_alerts_fx_committed.js'); fs.writeFileSync(file, src);
const fx = require(file);
const NOW = Date.parse('2026-10-07T10:30:00+05:30');
const iso = s => new Date(NOW - s * 1000).toISOString();
const ctx = {fired: new Set(), acked: () => false, quiet: false, flood: false, reduced: false, muted: false, soundReady: true};
const run = (name, alerts, active = [], expect) => {
  const eff = fx.plan(fx.classify({now: NOW, alerts, active}), ctx);
  const e = eff[0];
  const out = {case: name, effects: eff.length, sound: e ? e.sound : null, visual: e ? e.visual : null, banner: e ? e.banner : null,
    why: e ? e.why : null, expected_safe: expect};
  out.SILENT_WHEN_IT_MUST_SPEAK = !e || !e.sound;
  console.log(JSON.stringify(out));
};
// E1: MIA idea the user approved and entered (link ENTERED), lifecycle STOP_HIT from the ideas engine: no position_id on the payload
run('E1 approved+entered idea: ideas-engine STOP_HIT (category OPTION_IDEA, no position_id)',
  [{event_id: 'i1', event_type: 'STOP_HIT', category: 'OPTION_IDEA', event_at: iso(20), symbol: 'NIFTY', tradingsymbol: 'NIFTY26O1325000CE'}],
  [], 'critical sound + banner (the user holds this trade)');
// E2: personal-trade STOP_HIT detected late (Tracker/Athena outage 11 min, catch-up stamps the bar time)
run('E2 held position STOP_HIT detected 11 min after the bar (catch-up after outage)',
  [{event_id: 'p1', event_type: 'STOP_HIT', category: 'PERSONAL_TRADE', position_id: 'P1', event_at: iso(660), name: 'NIFTY 25000 CE'}],
  [], 'critical sound: a missed stop on a held trade is MORE urgent');
// E3: control, fresh personal stop
run('E3 control: fresh personal STOP_HIT',
  [{event_id: 'p2', event_type: 'STOP_HIT', category: 'PERSONAL_TRADE', position_id: 'P2', event_at: iso(5), name: 'NIFTY 25000 CE'}],
  [], 'critical sound');
// E4: held position, quote stale (feed frozen) while LTP is already through the stop
run('E4 held position, quote_stale true, LTP below stop',
  [], [{position_id: 'P3', key: 'P3', side: 'BUY', ltp: 70, avg_price: 100, current_stop: 85, targets: [115], quote_stale: true, name: 'NIFTY 25000 CE'}],
  'warn: monitoring blind for a held trade');
// E5: held position, LTP already THROUGH the stop but no server STOP_HIT yet (derived layer only looks at "approaching")
run('E5 held position, fresh quote, LTP 80 already below stop 85, no server event yet',
  [], [{position_id: 'P4', key: 'P4', side: 'BUY', ltp: 80, avg_price: 100, current_stop: 85, targets: [115], name: 'NIFTY 25000 CE'}],
  'critical: stop breached');
