import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'settings'
canvas(F, 'Settings Redesign', STD_BOARDS(1100))
CSS = '''
.snav{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:2px}
.snav .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:8px 8px 2px;font-weight:600}
.snav button{display:flex;justify-content:space-between;gap:8px;text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer;font-size:13.5px}
.snav button[aria-current="true"]{background:var(--s3);font-weight:600}
.steps{display:grid;gap:8px}
.stp{display:grid;grid-template-columns:28px minmax(0,1fr);gap:10px;align-items:start;border:1px solid var(--line);border-radius:8px;padding:10px;background:var(--s2)}
.stp.done{border-color:var(--decL)}
.stp .n{width:24px;height:24px;border-radius:50%;border:1px solid var(--line2);display:flex;align-items:center;justify-content:center;font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--mu)}
.field{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--mu);margin-top:6px}
.field input{background:var(--s1);border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:7px 9px;max-width:420px}
.set{border-top:1px solid var(--line);padding:10px 2px;display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr) minmax(0,1.6fr);gap:12px;font-size:13px;overflow-wrap:anywhere}
.set b{display:block}
.set small{display:block;color:var(--dim);font-size:12px}
.code{font-family:"IBM Plex Mono",monospace;background:var(--s1);border:1px solid var(--line);border-radius:6px;padding:4px 8px;display:inline-block;overflow-wrap:anywhere}
@media (max-width:900px){.set{grid-template-columns:1fr}}
'''
body = '''<div class="page">
  <header class="strip"><b>Live machine</b><span class="pill">from the environment (MIA_MACHINE_ROLE=live)</span><span class="{{kitePill}}">{{kiteStateText}}</span>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{times}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <div class="spacer"></div><button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(220px,260px) minmax(0,1fr)">
    <nav class="snav" aria-label="Settings sections"><sc-for list="{{nav}}" as="n" hint-placeholder-count="9"><sc-if value="{{n.isLbl}}" hint-placeholder-val="{{false}}"><span class="lbl">{{n.l}}</span></sc-if><sc-if value="{{n.isItem}}" hint-placeholder-val="{{true}}"><button type="button" aria-current="{{n.cur}}" onClick="{{n.go}}"><span>{{n.l}}</span><span class="{{n.tagCls}}">{{n.tag}}</span></button></sc-if></sc-for></nav>
    <div class="stack">
      <sc-if value="{{isKite}}" hint-placeholder-val="{{true}}">
        <section class="card"><h3>Zerodha Kite connection <span class="{{kiteTagCls}}">{{kiteTag}}</span><span class="grow"></span><button type="button" class="why" aria-expanded="{{whyP}}" onClick="{{toggleWhy}}">why?</button></h3>
          <sc-if value="{{why}}" hint-placeholder-val="{{false}}"><p class="whytext">Kite gives one session per API key; the live machine owns it, and a login on the development PC logs it out. MarketMind reads only (a 15-tool read-only allowlist; order tools are excluded). Static-IP registration under SEBI's retail-API framework concerns order APIs: not needed here (no order tools), UNVERIFIED against the circular.</p></sc-if>
          <sc-if value="{{banner}}" hint-placeholder-val="{{false}}"><div class="{{bannerCls}}"><strong>{{bannerWord}}</strong><span class="grow">{{bannerText}}</span></div></sc-if>
          <dl class="kv" style="margin-top:8px"><div><dt>User</dt><dd>AB••12 (masked, to catch a wrong account)</dd></div><div><dt>API key</dt><dd>abcd···· (first 4 characters shown)</dd></div><div><dt>Session</dt><dd>{{sessionLine}}</dd></div><div><dt>Today's start-of-day cash</dt><dd>{{cashLine}}</dd></div></dl>
          <div class="steps" style="margin-top:10px">
            <div class="stp done"><span class="n">1</span><div><b>API key and secret</b><div class="note">From developers.kite.trade. Saved on this machine only; the secret is never shown again. Saving a new key and secret ends the current session.</div>
              <div class="field">Redirect URL (from Athena configuration; must match your Kite app's redirect URL exactly)<span><span class="code">http://localhost:3000/kite-callback</span> <button type="button" class="btn" onClick="{{copyUrl}}">Copy</button></span></div></div></div>
            <div class="{{s2Cls}}"><span class="n">2</span><div><b>Log in on Kite</b><div class="note">Opens the Kite login in a new tab; Kite returns to this PC and the connection completes. The request token is never shown, kept in the address bar or pasted (it lives only a few minutes).</div><button type="button" class="btn btn-pri" style="margin-top:6px" onClick="{{login}}">{{loginLabel}}</button></div></div>
            <div class="stp"><span class="n">3</span><div><b>Check the permissions</b><div class="note">Profile, margins, quote, LTP and historical candles are probed read-only.</div><button type="button" class="btn" style="margin-top:6px" onClick="{{diag}}">Run checks</button>
              <sc-if value="{{diagRan}}" hint-placeholder-val="{{false}}"><table class="tbl" style="margin-top:8px"><thead><tr><th>Check</th><th>Result</th><th class="n">HTTP</th><th>Likely cause</th></tr></thead><tbody><sc-for list="{{diagRows}}" as="d" hint-placeholder-count="5"><tr><td>{{d.n}}</td><td><span class="{{d.cls}}">{{d.r}}</span></td><td class="n">{{d.h}}</td><td>{{d.c}}</td></tr></sc-for></tbody></table></sc-if></div></div>
          </div>
          <div class="chips" style="margin-top:10px"><button type="button" class="btn btn-neg" onClick="{{disconnect}}">Disconnect</button><span class="note">Ends the API session and keeps the key and secret; prices and fills stop until step 2. Asks to confirm.</span></div>
          <p class="note">Over the home Wi-Fi the gateway refuses every credential, connect, disconnect, account, holdings-import, margins and diagnostics request, over HTTP and HTTPS alike; no form field is rendered there.</p>
          <sc-if value="{{msg}}" hint-placeholder-val="{{false}}"><p class="note c-ok" role="status">{{msgText}}</p></sc-if></section>
      </sc-if>

      <sc-if value="{{isRules}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>Change risk per trade: the effect in money <span class="from">from today's base; nothing changes until the release window</span></h3>
          <div class="chips"><span class="note" style="margin:0">Proposed:</span><sc-for list="{{props}}" as="p" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{p.p}}" onClick="{{p.pick}}">{{p.l}}</button></sc-for><button type="button" class="chip" aria-pressed="{{noCashP}}" onClick="{{toggleCash}}">preview: no margins read</button></div>
          <table class="tbl" style="margin-top:8px"><thead><tr><th></th><th class="n">Now (2%)</th><th class="n">Proposed ({{propLabel}})</th></tr></thead><tbody><sc-for list="{{effect}}" as="e" hint-placeholder-count="4"><tr><td>{{e.k}}</td><td class="n">{{e.a}}</td><td class="n">{{e.b}}</td></tr></sc-for></tbody></table>
          <p class="note">Base ₹3,00,000 = lower of the Kite opening balance ₹3,42,500 (collateral relation UNVERIFIED) and your cap ₹3,00,000 · binding: your cap. Lots are recalculated; the stop never moves (R-083). Takes effect from the next session's first margins read; today's 1R stays frozen. The change goes through the validated route in the 15:45-20:00 window; values are never clamped; the recommended range is shown.</p></section>
        <section class="card"><h3>Rules and limits · {{count}} settings <span class="from">read-only here · each with its enforcement and source</span></h3>
          <div class="chips"><sc-for list="{{groups}}" as="g" hint-placeholder-count="6"><button type="button" class="chip" aria-pressed="{{g.p}}" onClick="{{g.pick}}">{{g.l}}</button></sc-for></div>
          <div class="set" style="color:var(--dim);font-size:11px;text-transform:uppercase;letter-spacing:.06em"><span>Setting</span><span>Value now</span><span>Meaning · enforcement · source</span></div>
          <sc-for list="{{settings}}" as="x" hint-placeholder-count="12"><div class="set"><div><b>{{x.n}}</b><small>{{x.group}}</small></div><div class="num">{{x.v}}<small>{{x.rec}}</small></div><div>{{x.m}} <span class="{{x.enfCls}}">{{x.enf}}</span><small>{{x.src}}</small></div></div></sc-for>
          <p class="note">ENFORCED · override with written reason: a gate blocks, and approval needs a reason of 10+ characters (risk.yaml min_override_chars). ENFORCED · never: no override (risk.yaml non_overridable_checks). ADVISORY: shown, never blocks (D-006). NOT ENFORCED: not a protection. Retired settings are removed (T-400 section 10).</p></section>
      </sc-if>

      <sc-if value="{{isData}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>Market data sources <span class="from">moved here from the dashboard</span></h3>
          <table class="tbl"><thead><tr><th>Data</th><th>Source now</th><th>Health</th><th>Note</th></tr></thead><tbody><tr><td>Index quotes</td><td>Kite</td><td><span class="tag t-ok">OK · as of 11:42:07</span></td><td class="note">one source today</td></tr><tr><td>Option chain</td><td>Kite via Insight data (:8004)</td><td><span class="tag t-ok">OK · as of 11:42:05</span></td><td class="note">Kite-derived</td></tr><tr><td>Candles</td><td>Kite</td><td><span class="tag t-ok">synced 07 Oct 20:10</span></td><td class="note">—</td></tr><tr><td>Contract facts</td><td>Kite instruments</td><td><span class="tag t-ok">read 08:30</span></td><td class="note">lots unchanged since yesterday</td></tr></tbody></table>
          <p class="note">With one provider there is nothing to switch; the selector returns when a second source exists (R-067).</p></section>
        <section class="card"><h3>Holdings import (manual) and mutual funds</h3><p class="note" style="color:var(--mu);font-size:13px">Used by Portfolio only; never by trading decisions. This PC only.</p></section>
      </sc-if>

      <sc-if value="{{isSystem}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>System status</h3><dl class="kv" style="grid-template-columns:repeat(auto-fill,minmax(240px,1fr))"><div><dt>AI</dt><dd>local Qwen (AIAD) · advisory only</dd></div><div><dt>Scheduler</dt><dd>running · next batch 16:00</dd></div><div><dt>Database size</dt><dd>2.4 GB of 20 GB cap</dd></div><div><dt>Calibration profile</dt><dd>UNCALIBRATED defaults (labelled)</dd></div></dl></section>
        <section class="card"><h3>Broker accounts (MCP, read-only)</h3><p class="note" style="color:var(--mu);font-size:13px">Nickname and MCP server only; no credentials are stored in this section. Kept only if it adds something the Kite API does not (today it duplicates holdings).</p></section>
      </sc-if>
    </div>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-397 (revised after the trader review)</span><span>Secrets never leave this machine and are never displayed.</span></div>
</div>'''
SETTINGS = [
    ['Risk per trade (1R)', 'Risk and sizing', '2%', 'your setting · recommended 0.5-1%', '1R = this percent of the base (start-of-day cash, capped).', 'ADV', 'risk_budget.yaml risk_pct'],
    ['Daily budget', 'Risk and sizing', '3 R', 'your setting · recommended 2-3 R', 'Used = realised net loss + loss if every stop fills, from entry, charges included. An alert at use, never a block.', 'ADV', 'risk_budget.yaml daily_limit_r; T-400 review M1'],
    ['Capital cap per trade', 'Risk and sizing', '4%', 'your setting · no published standard', 'Limits premium per trade; the worst case is shown beside it.', 'ADV', 'risk_budget.yaml max_capital_per_trade_pct'],
    ['Trading capital cap', 'Risk and sizing', '₹3,00,000', 'your setting', 'Base = the lower of the Kite opening balance and this figure.', 'ADV', 'risk_budget.yaml trading_capital_cap_rupees'],
    ['Personal guardrails', 'Risk and sizing', 'off', 'D-006', 'Optional advisory warnings; nothing is blocked.', 'ADVOFF', 'guardrails.yaml enabled false'],
    ['Idea gate mode', 'Idea gate', 'enforce', 'fail closed', 'A FAIL or UNAVAILABLE check blocks approval.', 'ENFORCED', 'risk.yaml idea_gate.mode'],
    ['F&O ban', 'Idea gate', 'NSE file', 'indices exempt', 'A banned underlying fails; an unloaded list is UNAVAILABLE.', 'NEVER', 'risk.yaml fo_ban; non_overridable_checks'],
    ['Expiry', 'Idea gate', '1 day', 'min_days_to_expiry', 'No fresh entry on the expiry day; an expired contract always fails.', 'NEVER', 'risk.yaml option_quality.min_days_to_expiry'],
    ['Market session', 'Idea gate', 'schedule', 'NSE-CAS-2026-08', 'No approval outside the session.', 'NEVER', 'risk.yaml market_session'],
    ['Quote vs levels', 'Idea gate', 'live quote', 'void card', 'A card whose levels contradict the live quote is never approvable.', 'NEVER', 'risk.yaml quote_vs_levels'],
    ['Max premium chase', 'Idea gate', '10%', 'UNVALIDATED', 'Ask above the card entry by more than this blocks approval.', 'OVR', 'risk.yaml entry.max_premium_chase_percent'],
    ['Last new entry', 'Idea gate', '14:45', 'policy', 'No new entries after this time.', 'OVR', 'risk.yaml entry.last_new_entry_time_ist'],
    ['Equity entry cut-off', 'Idea gate', '15:00', 'CAS close - 15 min', 'No stock idea approval after this time.', 'OVR', 'risk.yaml equity_entry_cutoff_minutes_before_close'],
    ['Opening window', 'Idea gate', '15 min', 'from 09:15', 'No new entries 09:15-09:30.', 'OVR', 'risk.yaml session_rules'],
    ['Bid-ask spread', 'Idea gate', '2.0%', 'UNVALIDATED', 'Spread as % of premium.', 'OVR', 'risk.yaml option_quality'],
    ['Option volume / OI', 'Idea gate', '100 / 500', 'contracts', 'Minimum traded and open contracts.', 'OVR', 'risk.yaml min_option_volume, min_option_oi'],
    ['Reward : risk', 'Idea gate', '1.5 to T2', 'rr_basis t2', 'Shown on the card; not blocking.', 'NOT', 'risk.yaml non_blocking_checks'],
    ['Backtest gate', 'Idea gate', 'advisory', 'switching needs T-187 + you', 'Verdict shown; holds nothing in advisory mode.', 'NOT', 'risk.yaml backtest_gate.mode'],
    ['Quote stale after', 'Alerts', '120 s', 'monitoring', 'Prices older than this grey out and stop alerts pause; a pause is itself a risk (the desk shows a stale banner).', 'APPLIED', 'ideas.yaml monitoring.quote_stale_seconds'],
    ['Plan exit (time stop)', 'Session', '15:15', 'policy (D-001)', 'Intraday options plan to be flat by then; PLAN_EXIT_REACHED is critical.', 'APPLIED', 'early_exit.yaml time_stop'],
    ['F&O session', 'Session', '09:15-15:40', 'NSE schedule', 'Options trade to 15:40; spot and F&O stocks frozen 15:15-15:35.', 'APPLIED', 'session_schedule.yaml'],
    ['Zerodha MIS square-off (F&O)', 'Session', '15:26', 'the broker\'s, not MarketMind\'s', 'Zerodha may adjust it; shown as a fact.', 'BROKER', 'Zerodha support page, read 6 Oct 2026'],
    ['Trading mode', 'Safety', 'SHADOW', 'environment only', 'Calculate everything, send nothing, never order.', 'NEVER', 'ORCHESTRATOR_TRADING_MODE'],
]
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { sec: 'kite', time: 'ok', diag: false, why: false, msg: '', group: 'All', learn: false, prop: '1%', noCash: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, S = __S__;
    var ok = st.time === 'ok';
    var N = [['l', 'Connection'], ['kite', 'Zerodha Kite', ok ? 'CONNECTED' : 'LOG IN'], ['l', 'Rules'], ['rules', 'Rules and limits', String(S.length)], ['l', 'Data'], ['data', 'Market data and imports', ''], ['l', 'System'], ['system', 'Status and broker accounts', '']];
    var groups = ['All', 'Risk and sizing', 'Idea gate', 'Alerts', 'Session', 'Safety'];
    var rows = S.filter(function (x) { return st.group === 'All' || x[1] === st.group; });
    var ENF = { ADV: ['ADVISORY', 'tag t-dec'], ADVOFF: ['ADVISORY · OFF', 'tag t-mute'], ENFORCED: ['ENFORCED · fail closed', 'tag t-ok'], NEVER: ['ENFORCED · never overridable', 'tag t-crit'], OVR: ['ENFORCED · override with written reason', 'tag t-ok'], NOT: ['NOT ENFORCED', 'tag t-act'], APPLIED: ['APPLIED (policy)', 'tag t-info'], BROKER: ['BROKER FACT', 'tag t-mute'] };
    var T = { early: ['pill', 'Kite session expired at 06:00 · log in before 09:00', 'LOG IN', 'tag t-act', 'expired 06:00 · log in before 09:00 so today\\'s start-of-day cash can be read', 'not read yet (first margins read at or after 09:00)', 'warn', 'BEFORE 09:00', 'Log in before 09:00 so today\\'s start-of-day cash can be read.', 'Open Kite login'],
      ok: ['pill', 'Kite connected 08:52 · valid until 06:00 tomorrow', 'CONNECTED', 'tag t-ok', 'connected 08:52 · valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)', '₹3,42,500 opening balance · read 09:02', '', '', '', 'Log in again'],
      dead: ['pill', 'Kite session ended 11:02', 'ENDED', 'tag t-crit', 'ended 11:02 (invalidated during the session)', 'read 09:02 · today\\'s 1R stays frozen', 'crit', 'SESSION ENDED', 'Kite session ended 11:02 · quotes, fills and positions stopped · today\\'s 1R stays frozen from 09:02 · log in again now (step 2, live PC).', 'Log in again now'] }[st.time];
    var pct = { '0.5%': 0.5, '1%': 1, '1.5%': 1.5, '2%': 2 }[st.prop];
    var base = st.noCash ? null : 300000;
    var money = function (v) { return v === null ? 'UNAVAILABLE (no margins read)' : '₹' + v.toLocaleString('en-IN'); };
    var streak = { 1: '6.2%', 2: '12.1%' };
    var effect = [['1R', money(base && base * 0.02), money(base && base * pct / 100)], ['Daily budget (3 R)', money(base && base * 0.06), money(base && base * pct * 3 / 100)], ['Capital cap (4%, unchanged)', money(base && base * 0.04), money(base && base * 0.04)], ['6-loss streak (risk_budget.yaml note)', '12.1% of the base', streak[pct] ? streak[pct] + ' of the base' : 'not in the note']];
    return {
      nav: N.map(function (n) { var isL = n[0] === 'l'; return { isLbl: isL, isItem: !isL, l: n[1], tag: isL ? '' : n[2], tagCls: n[2] === 'LOG IN' ? 'tag t-act' : n[2] === 'CONNECTED' ? 'tag t-ok' : 'tag t-mute', cur: st.sec === n[0] ? 'true' : 'false', go: function () { put({ sec: n[0] }); } }; }),
      isKite: st.sec === 'kite', isRules: st.sec === 'rules', isData: st.sec === 'data', isSystem: st.sec === 'system',
      times: [['early', '07:30'], ['ok', '08:52'], ['dead', '11:02']].map(function (t) { return { l: t[1], p: st.time === t[0] ? 'true' : 'false', pick: function () { put({ time: t[0] }); } }; }),
      kitePill: T[0], kiteStateText: T[1], kiteTag: T[2], kiteTagCls: T[3], sessionLine: T[4], cashLine: T[5],
      banner: Boolean(T[6]), bannerCls: 'banner ' + (T[6] || 'info'), bannerWord: T[7], bannerText: T[8],
      s2Cls: ok ? 'stp done' : 'stp', loginLabel: T[9],
      copyUrl: function () { put({ msg: 'Redirect URL copied. Paste it into your Kite app settings if they differ.' }); },
      login: function () { put({ time: 'ok', msg: 'Kite returned to this PC: connected. The request token was used and discarded.' }); },
      diag: function () { put({ diag: true }); }, diagRan: st.diag,
      diagRows: [['Profile', 'PASS', '200', ''], ['Margins', 'PASS', '200', ''], ['Quote', 'PASS', '200', ''], ['LTP', 'PASS', '200', ''], ['Historical candles', ok ? 'PASS' : 'FAIL', ok ? '200' : '403', ok ? '' : 'session ended, or the Kite Connect plan may not include historical data (plan contents UNVERIFIED; see kite.trade)']].map(function (d) { return { n: d[0], r: d[1], h: d[2], c: d[3] || '—', cls: 'tag ' + (d[1] === 'PASS' ? 't-ok' : 't-crit') }; }),
      disconnect: function () { put({ time: 'early', msg: 'Disconnected after your confirmation: key and secret kept; prices and fills stop until step 2.' }); },
      why: st.why, whyP: st.why ? 'true' : 'false', toggleWhy: function () { put({ why: !st.why }); },
      msg: Boolean(st.msg), msgText: st.msg,
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      props: ['0.5%', '1%', '1.5%', '2%'].map(function (p) { return { l: p, p: st.prop === p ? 'true' : 'false', pick: function () { put({ prop: p }); } }; }), propLabel: st.prop,
      noCashP: st.noCash ? 'true' : 'false', toggleCash: function () { put({ noCash: !st.noCash }); },
      effect: effect.map(function (e) { return { k: e[0], a: e[1], b: e[2] }; }),
      count: String(S.length), groups: groups.map(function (g) { return { l: g, p: st.group === g ? 'true' : 'false', pick: function () { put({ group: g }); } }; }),
      settings: rows.map(function (x) { var e = ENF[x[5]]; return { n: x[0], group: x[1], v: x[2], rec: x[3], m: x[4], enf: e[0], enfCls: e[1], src: x[6] }; })
    };
  }
}'''.replace('__S__', json.dumps(SETTINGS, ensure_ascii=False))
write(F, 'Main.dc.html', page('Settings', body, script, 1440, 1100, CSS))

pbody = '''<div class="app"><header class="ptop"><b>Settings</b><div class="chips" style="margin-top:6px"><span class="pill">Connected 08:52</span><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header>
  <div class="plist"><div class="pcard"><b>Zerodha Kite</b><div class="note">Connected 08:52 · valid until 06:00 tomorrow · log in only on the live PC</div></div><sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><div class="pcard"><div style="display:flex;justify-content:space-between"><b>{{r.n}}</b><span class="num">{{r.v}}</span></div><div class="note">{{r.e}}</div></div></sc-for><div class="empty">No user ID, cash or key hint over the Wi-Fi. Changes are made on the desk PC.</div></div><div class="pfoot">DEMO DATA</div></div>'''
pscript = '''class Component extends DCLogic { renderVals() { var S = __S__; var E = { ADV: 'ADVISORY', ADVOFF: 'ADVISORY · OFF', ENFORCED: 'ENFORCED', NEVER: 'ENFORCED · never', OVR: 'ENFORCED · override with reason', NOT: 'NOT ENFORCED', APPLIED: 'APPLIED', BROKER: 'BROKER FACT' };
  return { rows: S.filter(function (x) { return x[0] !== 'Trading capital cap'; }).slice(0, 8).map(function (x) { return { n: x[0], v: x[2], e: E[x[5]] }; }) }; } }'''.replace('__S__', json.dumps(SETTINGS, ensure_ascii=False))
write(F, 'Phone.dc.html', page('Settings phone', pbody, pscript, 390, 844))

gen_states.write(F, {'title': 'Settings states', 'h1': 'Settings: connection and registry states', 'intro': 'Settings opens on the Kite connection when it needs attention, otherwise on Rules and limits. No secret, request token, user ID or cash figure is shown over the home Wi-Fi.',
    'lanes_title': 'Kite connection lifecycle', 'lanes': [['Connection', 'live machine only', True, [['NOT CONNECTED', 'step 1: key and secret', 'end'], ['BEFORE 09:00', 'log in so start-of-day cash can be read', 'act'], ['CONNECTED', 'valid until 06:00 tomorrow', 'ok'], ['ENDED IN SESSION', 'log in again now; 1R stays frozen', 'crit'], ['EXPIRED 06:00', 'next trading day starts at step 2', 'act']]]],
    'tiles_title': 'States', 'tiles': [
        ['Development PC', 'DO NOT LOG IN', 't-act', 'Development PC: never log in here', 'amber', 'Set by the environment, not a browser setting. Step 2 is hidden; a login here logs the live machine out.', 'CLAUDE.md.'],
        ['Session ended mid-day', 'ENDED', 't-crit', 'Kite session ended 11:02', 'red', 'Quotes, fills and positions stopped; today\'s 1R stays frozen from 09:02; log in again now (step 2).', ''],
        ['Login failed', 'RETRY', 't-act', 'Kite returned an error', 'amber', '"Open Kite login again" with the error; the request token is never shown or pasted.', 'kite.trade/docs/connect/v3/user/.'],
        ['LAN request for credentials', 'REFUSED', 't-crit', 'HTTP 403 over HTTP and HTTPS', 'red', 'The gateway refuses credential, connect, disconnect, account, import, margins and diagnostics calls from the LAN.', 'T-397.1 acceptance tests.'],
        ['Risk change preview, no cash read', 'UNAVAILABLE', 't-act', 'no margins read today', 'amber', 'The effect panel reads UNAVAILABLE; it never falls back to a default figure.', 'T-400.'],
        ['Setting changed since start', 'RESTART NEEDED', 't-act', 'edited 18:10 · applies after a restart outside market hours', 'amber', 'Shown on the setting row.', 'docs/PROCESS.md.'],
        ['Phone', 'READ-ONLY', 't-info', 'Connected 08:52', 'blue', 'Connection state and the registry only.', '']]})

gen_teaching.write(F, {
    'title': 'Settings teaching', 'h1': 'Settings: teaching the user',
    'intro': 'Settings teaches what each rule protects, whether a gate can be overridden, and what a risk change does in money, from the settings registry, risk.yaml and T-400.',
    'why': {'chip': 'ENFORCED · NEVER', 'chipCls': 'chip t-act', 'text': 'The F&O ban check is in risk.yaml non_overridable_checks: no written reason can approve an idea on a banned stock.'},
    'gl0': {'pre': 'Max premium chase', 'term': 'override with written reason', 'post': '· 10+ characters', 'plain': 'A gate blocks approval, but you may approve with a written reason that is logged and reviewed.', 'source': 'risk.yaml min_override_chars'},
    'review': [['Risk per trade', '2% now · 1% proposed'], ['1R', '₹6,000 → ₹3,000'], ['Daily budget (3 R)', '₹18,000 → ₹9,000'], ['6-loss streak', '12.1% → 6.2% of the base'], ['Takes effect', 'next session, first margins read']],
    'cmp': {'title': 'Rules and limits row', 'rows': [['Max premium chase', '10% · UNVALIDATED'], ['Enforcement', 'ENFORCED · override with written reason'], ['Source', 'risk.yaml entry.max_premium_chase_percent']],
            'learn': 'Read the chip first: "never" means no override; "override with written reason" means you may approve with a logged reason; advisory never blocks.', 'look': 'the enforcement chip, then the value and its source.'},
    'glossary': [
        ['ENFORCED · never overridable', 'A gate that blocks with no override.', 'fo_ban, quote_vs_levels, expiry, market_session (risk.yaml non_overridable_checks).', 'risk.yaml'],
        ['ENFORCED · override with written reason', 'A gate that blocks unless you write a reason (10+ characters).', 'Logged and reviewed; e.g. the chase limit or spread.', 'risk.yaml min_override_chars'],
        ['Advisory', 'Shown, never blocks.', 'Personal figures and guardrails (D-006).', 'D-006'],
        ['Not enforced', 'Shown, and not a protection.', 'e.g. reward:risk to T2, the backtest gate in advisory mode.', 'risk.yaml non_blocking_checks'],
        ['1R', 'The rupee risk of one standard trade.', 'Your risk percent of the base; frozen each day at the first margins read.', 'T-400'],
        ['Base', 'What 1R is a percent of.', 'The lower of the Kite opening balance and your trading capital cap.', 'risk_budget.yaml'],
        ['Daily budget', 'A number of R per day, shown for information.', 'Used = realised net loss + loss if every stop fills, from entry, charges included.', 'T-400 review M1'],
        ['Capital cap', 'The most premium in one trade, as a percent of the base.', 'No published standard; your preference.', 'risk_budget.yaml'],
    ],
    'tour': [['Machine', 'Live machine or development PC, set by the environment.'], ['Kite', 'Valid until 06:00 tomorrow; log in before 09:00; a mid-day end says what stopped.'], ['Risk change', 'The effect in money before anything changes.'], ['Rules', 'Each rule with whether it can be overridden and its source.']],
})
