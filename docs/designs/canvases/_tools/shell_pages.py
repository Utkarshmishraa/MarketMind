"""T-394 app shell canvas (Main, Phone, States, Teaching). Revised 8 Oct 2026 for docs/reviews/2026-10/ux-T-394-review.md
and the shipped shell v2 phase 1 (core/athena/app/client/components/shell-v2). Run from this folder: python shell_pages.py.
Writes ../app-shell/project/*. All figures are DEMO data; every time and rule is read from core/config (cited inline)."""
import json

import ds_build
import gen_teaching
import gen_states
from ds_build import page, write, canvas

gen_teaching.ROOT = gen_states.ROOT = ds_build.ROOT

F = 'app-shell'
canvas(F, 'App Shell Redesign', [
    ('Main.dc.html', 0, 0, 1440, 1000, 'Desktop', True, True),
    ('Phone.dc.html', 1520, 0, 390, 844, 'Phone (LAN, read-only)', True, False),
    ('States.dc.html', 0, 1120, 1440, 1900, 'States', False, False),
    ('Teaching.dc.html', 0, 3140, 1440, 1500, 'Teaching the user', True, False),
])

CSS = '''
.hdr{position:sticky;top:0;z-index:10;background:var(--bg)}
.nav{display:flex;align-items:center;gap:4px 10px;flex-wrap:wrap;background:var(--s1);border:1px solid var(--line);border-radius:8px 8px 0 0;padding:6px 10px;position:relative}
.brand{font-weight:700;letter-spacing:.02em;margin-right:8px;display:flex;align-items:center;gap:8px}
.brand i{display:inline-block;width:18px;height:18px;border-radius:4px;background:var(--pri)}
.nl{background:transparent;border:1px solid transparent;color:var(--mu);padding:6px 10px;border-radius:6px;cursor:pointer;font-size:13.5px;min-height:32px;position:relative}
.nl:hover{color:var(--tx);background:var(--s2)}
.nl[aria-current="page"]{color:var(--tx);background:var(--s3);font-weight:600;box-shadow:inset 0 -2px 0 var(--sel)}
.nl .badge{position:absolute;top:2px;right:2px}
.grp{display:flex;align-items:center;gap:2px;padding-right:8px;margin-right:4px;border-right:1px solid var(--line)}
.grp .gl{font-size:11px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase;margin-right:4px}
.more{position:absolute;top:48px;left:760px;z-index:30;background:var(--s1);border:1px solid var(--line2);border-radius:8px;padding:8px 10px;min-width:300px;box-shadow:0 6px 18px rgba(0,0,0,.35)}
.more h2{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;margin:6px 0 2px;font-weight:600}
.more ul{list-style:none;margin:0;padding:0}
.more a{display:flex;align-items:center;min-height:32px;padding:4px 8px;border-radius:6px;color:var(--tx);text-decoration:none;font-size:13.5px}
.more a:hover{background:var(--s2)}
.more small{color:var(--dim);margin-left:6px}
.sbar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;background:var(--s1);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;padding:6px 10px}
.pname{font-weight:700;font-size:15px;margin-right:6px}
.clock{font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;font-size:13px}
.ctl{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line2);border-radius:6px;background:var(--s3);color:var(--tx);padding:3px 11px;font-size:12.5px;min-height:32px;cursor:pointer;box-shadow:0 1px 0 rgba(0,0,0,.25)}
.ctl[aria-pressed="true"]{background:var(--learnBg);border-color:var(--learnL);color:var(--learn)}
.pill.p-act{color:var(--act);background:var(--actBg);border-color:var(--actL)}
.pill.p-crit{color:var(--crit);background:var(--critBg);border-color:var(--critL)}
.pill.p-ok{color:var(--ok);background:var(--okBg)}
a.pill{text-decoration:none;min-height:24px}
.preview{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;margin-top:8px;border:1px dashed var(--line2);border-radius:8px;padding:6px 10px;font-size:12px;color:var(--dim)}
.preview .seg button{font-size:12px}
.body{margin-top:10px;min-height:300px}
.ph{border:1px dashed var(--line2);border-radius:8px;padding:16px;color:var(--mu)}
.ph h2{margin:0 0 6px;color:var(--tx);font-size:16px}
.palette{position:fixed;top:12vh;left:50%;transform:translateX(-50%);width:min(620px,92vw);z-index:50;background:var(--s1);border:1px solid var(--line2);border-radius:10px;box-shadow:0 16px 48px rgba(0,0,0,.55);padding:10px}
.palette .q{display:flex;gap:8px;align-items:center;border:1px solid var(--line2);border-radius:6px;padding:8px 10px;background:var(--s2)}
.palette .q span{color:var(--dim)}
.palette ul{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:2px}
.palette li button{display:grid;grid-template-columns:110px minmax(0,1fr) auto;gap:10px;width:100%;text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer;min-height:32px}
.palette li button:hover,.palette li button[aria-selected="true"]{background:var(--s3);box-shadow:inset 0 0 0 2px var(--sel)}
.palette .kind{font-size:11px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase}
.scrim{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:45}
'''

# Strip content per preview time. Every time comes from core/config: session_schedule.yaml era NSE-CAS-2026-08
# (CM_CAS preopen 09:00-09:15, continuous to 15:15, auction 15:15-15:35; FO preopen 09:00-09:08, continuous to 15:40;
# INDEX frozen 15:15-15:35, close known 15:35; index_option_expiry_instant 15:30), risk.yaml (opening no-trade 15 min,
# last_new_entry_time_ist 14:45), early_exit.yaml last_exit_ist 15:15 (policy), broker_rules.yaml MIS F&O 15:26
# (Zerodha), market_calendar.json (20 Oct 2026 holiday), Kite token expiry 06:00 (kite.trade/docs/connect/v3/user/).
# [key, button label, phase word, phase css, phase line, countdown, clock, day, kite (live PC), kite tone, checks]
TIMES = [
    ['early', '07:10', 'EARLY', 'p-pre', "EARLY · yesterday's Kite token ended 06:00 · log in on the live PC · pre-open 09:00", '', '07:10:04', 'Wed 7 Oct',
     'Kite expired (token ends 06:00) · log in on the live PC', 'act', ''],
    ['pre', '09:05', 'PRE-OPEN', 'p-pre', 'PRE-OPEN · F&O pre-open 09:00-09:08 · cash pre-open to 09:15 · opens 09:15', 'opens in 9 min 56 s', '09:05:04', 'Wed 7 Oct',
     'Kite logged in 08:52 · last quotes from Tue 15:40 (before the open)', 'info', 'Checks 6/7 · 1 FAIL'],
    ['opening', '09:20', 'OPENING', 'p-open', 'OPENING (quiet) · no new entries until 09:30', 'continuous session ends in 5 h 54 min', '09:20:31', 'Wed 7 Oct',
     'Kite logged in 08:52 · oldest quote 2 s', 'ok', 'Checks 6/7 · 1 FAIL'],
    ['cont', '11:42', 'CONTINUOUS', 'p-cont', 'CONTINUOUS · entries to 14:45 · auction 15:15 · F&O to 15:40', 'continuous session ends in 3 h 32 min', '11:42:07', 'Wed 7 Oct',
     'Kite logged in 08:52 · oldest quote 3 s', 'ok', ''],
    ['late', '14:52', 'CONTINUOUS', 'p-cont', 'CONTINUOUS · entries closed 14:45 · plan exit 15:15 · auction 15:15 · F&O to 15:40', 'continuous session ends in 22 min', '14:52:40', 'Wed 7 Oct',
     'Kite logged in 08:52 · oldest quote 4 s', 'ok', ''],
    ['auction', '15:22', 'AUCTION', 'p-auct', 'AUCTION 15:15-15:35 · cash and index frozen · options trade to 15:40 · Zerodha MIS ~15:26', 'F&O closes in 17 min 45 s', '15:22:15', 'Wed 7 Oct',
     'Kite logged in 08:52 · quotes frozen (auction)', 'info', ''],
    ['expiry', '15:22 expiry', 'AUCTION', 'p-auct', 'AUCTION 15:15-15:35 · cash and index frozen · options trade to 15:40 · expiring NIFTY weekly: expiry instant 15:30, settles on the official index close (known 15:35)', 'F&O closes in 17 min 45 s', '15:22:15', 'Tue 13 Oct',
     'Kite logged in 08:49 · quotes frozen (auction)', 'info', ''],
    ['after', '15:37', 'AFTER AUCTION', 'p-auct', 'AFTER AUCTION · index close known · F&O to 15:40', 'F&O closes in 2 min 50 s', '15:37:10', 'Wed 7 Oct',
     'Kite logged in 08:52 · oldest quote 2 s', 'ok', ''],
    ['closed', '16:10', 'CLOSED', 'p-closed', 'CLOSED · session of Wed 7 Oct over · next session Thu 8 Oct', '', '16:10:00', 'Wed 7 Oct',
     'Kite logged in 08:52 · last quotes 30 min old (market closed)', 'info', ''],
    ['holiday', 'Holiday', 'HOLIDAY', 'p-closed', 'HOLIDAY · next session Wed 21 Oct', '', '10:00:00', 'Tue 20 Oct',
     'Kite logged in 07:30 · last quotes from Mon 19 Oct 15:40 (market closed)', 'info', ''],
    ['unv', 'Unverified', 'UNVERIFIED', 'p-unv', 'UNVERIFIED · no new alerts · the exchange calendar (Orchestrator session mode) could not be read', '', '11:42:07', 'Wed 7 Oct',
     'Kite logged in 08:52 · oldest quote 3 s', 'ok', ''],
]

body = '''<div class="page" style="position:relative">
  <a href="#shell-content" class="{{skipCls}}">Skip to content</a>
  <div class="hdr">
    <nav class="nav" aria-label="Primary">
      <span class="brand"><i aria-hidden="true"></i>MarketMind</span>
      <sc-for list="{{groups}}" as="g" hint-placeholder-count="2"><div class="grp" role="group" aria-label="{{g.label}}"><span class="gl" aria-hidden="true">{{g.label}}</span><sc-for list="{{g.items}}" as="it" hint-placeholder-count="3"><button type="button" class="nl" aria-current="{{it.cur}}" onClick="{{it.go}}">{{it.label}}<sc-if value="{{it.hasBadge}}" hint-placeholder-val="{{false}}"><span class="badge g g-crit" aria-label="critical alert"></span></sc-if></button></sc-for></div></sc-for>
      <button type="button" class="nl" aria-expanded="{{moreP}}" aria-controls="shell-more" onClick="{{toggleMore}}">More &#9662;</button>
      <div class="spacer"></div>
      <button type="button" class="ctl" onClick="{{openPalette}}" aria-keyshortcuts="Control+K">Go to or find… <kbd>Ctrl K</kbd></button>
      <sc-if value="{{remote}}" hint-placeholder-val="{{false}}"><button type="button" class="ctl">Log out</button></sc-if>
      <sc-if value="{{moreOpen}}" hint-placeholder-val="{{false}}">
        <div class="more" id="shell-more">
          <sc-for list="{{more}}" as="sec" hint-placeholder-count="3"><h2>{{sec.label}}</h2><ul><sc-for list="{{sec.items}}" as="m" hint-placeholder-count="4"><li><a href="#" onClick="{{m.go}}">{{m.label}}<small>{{m.note}}</small></a></li></sc-for></ul></sc-for>
          <p class="note">A disclosure (button + links), not a menu: Tab moves through the links, Esc closes and returns focus to More. * this PC only. MarketMind never places orders.</p>
        </div>
      </sc-if>
    </nav>
    <div class="sbar" role="region" aria-label="Status">
      <span class="pname">{{pageName}}</span>
      <span class="{{phaseCls}}">{{phaseLine}}</span><sc-if value="{{hasCountdown}}" hint-placeholder-val="{{true}}"><span class="c-dim" style="font-size:12px">{{countdown}}</span></sc-if><button type="button" class="why" aria-expanded="false">why?</button>
      <sc-if value="{{hasChecks}}" hint-placeholder-val="{{false}}"><a class="pill p-crit" href="#session" onClick="{{goSession}}">{{checks}} &#8594; Session and checks</a></sc-if>
      <span class="clock">{{clock}} <span class="c-dim">IST · {{day}}</span></span>
      <span class="{{kiteCls}}"><span class="{{kiteDot}}"></span>{{kite}}</span><button type="button" class="why" aria-expanded="false">why?</button>
      <sc-if value="{{remoteData}}" hint-placeholder-val="{{false}}"><span class="pill p-act">Data: REMOTE Insight (Fyers-backed reference) · not Kite</span><button type="button" class="why" aria-expanded="false">why?</button></sc-if>
      <span class="pill">SHADOW · forwarding OFF · no orders</span><button type="button" class="why" aria-expanded="false">why?</button>
      <sc-if value="{{readOnly}}" hint-placeholder-val="{{false}}"><span class="pill ro">Read-only (LAN) · this device does not sound</span></sc-if>
      <div class="spacer"></div>
      <button type="button" class="ctl" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button>
      <button type="button" class="ctl" aria-expanded="false">Tour</button>
      <button type="button" class="ctl" aria-label="Refresh this page's data (read-only)">Refresh · 4 s ago</button>
      <div class="seg" role="group" aria-label="Density"><button type="button" aria-pressed="{{comfP}}" onClick="{{setComf}}">Comfort</button><button type="button" aria-pressed="{{compP}}" onClick="{{setComp}}">Compact</button></div>
      <span class="pill demo">DEMO</span>
    </div>
    <sc-if value="{{showCrit}}" hint-placeholder-val="{{true}}">
      <div class="banner crit" role="alert"><span class="g g-crit" aria-hidden="true"></span><strong>CRITICAL</strong><span class="grow">BANKNIFTY OCT 56500 PE · rule stop 184.00 reached · LTP 182.40 · 3 s · your decision</span><button type="button" class="btn btn-crit" onClick="{{showOnDesk}}">Show on the desk</button><sc-if value="{{canWrite}}" hint-placeholder-val="{{true}}"><button type="button" class="btn" onClick="{{ack}}">Acknowledge</button></sc-if></div>
    </sc-if>
  </div>
  <div class="preview" aria-label="Canvas preview controls (not part of the design)"><b>Preview</b>
    <span>time</span><div class="seg" role="group" aria-label="Preview time"><sc-for list="{{times}}" as="t" hint-placeholder-count="11"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <span>machine</span><div class="seg" role="group" aria-label="Preview machine"><button type="button" aria-pressed="{{liveP}}" onClick="{{setLive}}">live PC</button><button type="button" aria-pressed="{{devP}}" onClick="{{setDev}}">dev PC</button></div>
    <span>session</span><div class="seg" role="group" aria-label="Preview session"><sc-for list="{{sessions}}" as="s" hint-placeholder-count="3"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
    <span>data</span><div class="seg" role="group" aria-label="Preview data source"><button type="button" aria-pressed="{{kiteDataP}}" onClick="{{setKiteData}}">Kite</button><button type="button" aria-pressed="{{remoteDataP}}" onClick="{{setRemoteData}}">remote</button></div>
    <button type="button" class="ctl" onClick="{{toggleSkip}}">Show skip link</button>
  </div>
  <main class="body" id="shell-content" tabindex="-1"><div class="ph"><h2>{{pageName}}</h2><p>{{pageNote}}</p><p class="note">The page body is designed in its own canvas. The shell gives every page the same strip, banner slot, Learn, Tour, refresh and the one page name (browser tab: "{{tabTitle}}").</p>
    <p class="note">{{sessionNote}}</p>
    <p class="note">Alerts and sound: one alerts source (the desk's T-389.1 bus), no second /monitor poll. The tab that owns sound keeps polling alerts while hidden (the trader works in the Kite tab), so a new STOP_HIT still beeps and the hidden-tab title still changes; every other tab pauses. The desk is served same-origin (or hands sound to the shell), so the shell and the desk never double-beep or both stay silent. The banner is announced once per new alert, not on every route change.</p></div></main>
  <sc-if value="{{palette}}" hint-placeholder-val="{{false}}">
    <div class="scrim" onClick="{{closePalette}}"></div>
    <div class="palette" role="dialog" aria-modal="true" aria-label="Go to or find">
      <div class="q"><span>Search pages, symbols, terms…</span><span class="num" style="margin-left:auto">{{palQuery}}</span></div>
      <div class="chips" style="margin-top:8px"><sc-for list="{{palTabs}}" as="t" hint-placeholder-count="3"><button type="button" class="chip" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
      <ul role="listbox"><sc-for list="{{palItems}}" as="p" hint-placeholder-count="5"><li><button type="button" role="option" aria-selected="{{p.sel}}" onClick="{{p.go}}"><span class="kind">{{p.kind}}</span><span>{{p.label}}</span><span class="c-dim" style="font-size:12px">{{p.hint}}</span></button></li></sc-for></ul>
      <p class="note">Read-only: the palette navigates and finds; it never approves, acknowledges or changes a setting. Esc closes and returns focus to "Go to or find".</p>
    </div>
  </sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-394</span><span>Decision support only.</span><span>Times: session_schedule.yaml era NSE-CAS-2026-08, risk.yaml, early_exit.yaml, broker_rules.yaml, market_calendar.json.</span></div>
</div>'''

PAGES = {
    'desk': ['Desk', 'Orchestrator desk: one row per trade or idea, one case file (T-389).'],
    'trades': ['Personal trades', 'Your trades from Kite fills, reviews and performance (T-391).'],
    'insight': ['Market insight', 'Context first, then questions (T-392).'],
    'dashboard': ['Dashboard', 'Market at a glance: indices, movers, heatmap band, research (T-395).'],
    'chart': ['Live chart', 'The one chart-first page (T-398).'],
    'news': ['News', 'Headlines with publication time and source (T-402).'],
    'portfolio': ['Portfolio', 'Holdings, read-only from Kite (T-401).'],
    'research': ['Research lab', 'Backtests with sample size and costs first (T-399).'],
    'session': ['Session and checks', 'Pre-open checks (the one owner of readiness), notes, controls that are safe to change (T-396).'],
    'settings': ['Settings', 'Zerodha connection first (Kite detail lives here, no second state pill), then rules and limits (T-397).'],
    'system': ['System links', 'Service links, audit and ledger maintenance sections (T-403).'],
    'batches': ['Batch jobs', 'Scheduled batches and their last runs (T-403).'],
    'insightOrig': ['Insight original', 'The embedded original Insight UI, kept for side-by-side comparison (T-387).'],
    'dev': ['Development', 'Developer tools, this PC only (T-403).'],
    'ux': ['UX designs', 'Design review and approval, this PC only (T-403).'],
}
MORE = [['Review', [['portfolio', ''], ['research', '']]],
        ['Set-up', [['session', 'pre-open checks'], ['settings', 'Zerodha first']]],
        ['System', [['system', 'audit, ledger'], ['batches', ''], ['insightOrig', 'comparison'], ['dev', '*'], ['ux', '*'], ['aiad', '* separate app']]]]

script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { page: 'dashboard', more: false, palette: false, learn: true, compact: false, sess: 'pc', acked: false, palTab: 'all', t: 'cont', dev: false, remoteData: false, skip: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, P = __P__, TIMES = __T__, MORE = __M__;
    var go = function (k) { return function () { put({ page: k, more: false, palette: false }); }; };
    var G = [['Trade', ['desk', 'trades']], ['Market', ['insight', 'dashboard', 'chart', 'news']]];
    var remote = st.sess !== 'pc', readOnly = st.sess === 'lanHttp', canWrite = !readOnly;
    var T = TIMES.filter(function (x) { return x[0] === st.t; })[0];
    var kite = st.dev ? 'dev PC · never logs in to Kite' : T[8], ktone = st.dev ? 'info' : T[9];
    var groups = G.map(function (g) { return { label: g[0], items: g[1].map(function (k) { return { label: P[k][0], cur: st.page === k ? 'page' : 'false', go: go(k), hasBadge: k === 'desk' && !st.acked }; }) }; });
    var more = MORE.map(function (s) { return { label: s[0], items: s[1].filter(function (m) { return !(remote && m[1].charAt(0) === '*'); }).map(function (m) {
      return { label: m[0] === 'aiad' ? 'AIAD ↗' : P[m[0]][0], note: m[1], go: m[0] === 'aiad' ? function () { put({ more: false }); } : go(m[0]) }; }) }; });
    var ITEMS = [['Page', 'Desk', 'g d', 'desk'], ['Page', 'Personal trades', 'g t', 'trades'], ['Page', 'Market insight', 'g i', 'insight'], ['Symbol', 'NIFTY 13 OCT 25200 CE (weekly)', 'open on the desk', 'desk'], ['Symbol', 'RELIANCE', 'open in Live chart', 'chart'], ['Term', 'Closing auction freeze', 'glossary', ''], ['Term', 'Trade R and account R', 'glossary', '']];
    var tabs = [['all', 'All'], ['Page', 'Pages'], ['Symbol', 'Symbols'], ['Term', 'Terms']];
    var items = ITEMS.filter(function (i) { return st.palTab === 'all' || i[0] === st.palTab; });
    var SN = { pc: 'Session: this PC. Every control is rendered.', lanHttp: 'Session: home Wi-Fi over plain HTTP. The server\\'s read-only flag is on, so write controls (Acknowledge, approvals, settings forms) are not rendered and Log out is shown. Kite login, Settings credential forms and /kite-callback are this-PC-only on every remote session.', lanHttps: 'Session: home Wi-Fi over HTTPS (or MIA_WEB_PHONE_WRITES=allow). The server lifts read-only, so controls render; the pill follows the server flag, never "is it LAN". Kite login, credential forms and /kite-callback stay this-PC-only even here.' };
    var sessions = [['pc', 'this PC'], ['lanHttp', 'Wi-Fi HTTP (read-only)'], ['lanHttps', 'Wi-Fi HTTPS']];
    var critN = !st.acked ? '(1) ' : '';
    return {
      skipCls: 'skip' + (st.skip ? ' shown' : ''), toggleSkip: function () { put({ skip: !st.skip }); },
      groups: groups, moreOpen: st.more, moreP: st.more ? 'true' : 'false', toggleMore: function () { put({ more: !st.more }); }, more: more,
      pageName: P[st.page][0], pageNote: P[st.page][1], tabTitle: critN + P[st.page][0] + ' · MarketMind',
      phaseCls: 'phase ' + T[3], phaseLine: T[4], hasCountdown: !!T[5], countdown: T[5] ? '· ' + T[5] : '',
      hasChecks: !!T[10], checks: T[10], goSession: go('session'), clock: T[6], day: T[7],
      kite: kite, kiteCls: 'pill' + (ktone === 'act' ? ' p-act' : ktone === 'ok' ? ' p-ok' : ''), kiteDot: ktone === 'act' ? 'dot stale' : ktone === 'ok' ? 'dot' : 'g g-none',
      remote: remote, readOnly: readOnly, canWrite: canWrite, sessionNote: SN[st.sess],
      sessions: sessions.map(function (s) { return { l: s[1], p: st.sess === s[0] ? 'true' : 'false', pick: function () { put({ sess: s[0], more: false }); } }; }),
      times: TIMES.map(function (x) { return { l: x[1], p: st.t === x[0] ? 'true' : 'false', pick: function () { put({ t: x[0] }); } }; }),
      liveP: st.dev ? 'false' : 'true', devP: st.dev ? 'true' : 'false', setLive: function () { put({ dev: false }); }, setDev: function () { put({ dev: true }); },
      remoteData: st.remoteData, kiteDataP: st.remoteData ? 'false' : 'true', remoteDataP: st.remoteData ? 'true' : 'false',
      setKiteData: function () { put({ remoteData: false }); }, setRemoteData: function () { put({ remoteData: true }); },
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      comfP: st.compact ? 'false' : 'true', compP: st.compact ? 'true' : 'false', setComf: function () { put({ compact: false }); }, setComp: function () { put({ compact: true }); },
      showCrit: !st.acked && st.page !== 'desk', showOnDesk: go('desk'), ack: function () { put({ acked: true }); },
      palette: st.palette, openPalette: function () { put({ palette: true, more: false }); }, closePalette: function () { put({ palette: false }); }, palQuery: 'type to filter',
      palTabs: tabs.map(function (t) { return { l: t[1], p: st.palTab === t[0] ? 'true' : 'false', pick: function () { put({ palTab: t[0] }); } }; }),
      palItems: items.map(function (i, n) { return { kind: i[0], label: i[1], hint: i[2], sel: n === 0 ? 'true' : 'false', go: i[3] ? go(i[3]) : function () { put({ palette: false }); } }; })
    };
  }
}'''.replace('__P__', json.dumps(PAGES, ensure_ascii=False)).replace('__T__', json.dumps(TIMES, ensure_ascii=False)).replace('__M__', json.dumps(MORE, ensure_ascii=False))
write(F, 'Main.dc.html', page('App shell', body, script, 1440, 1000, CSS))

# ---------------------------------------------------------------- phone
pbody = '''<div class="app">
  <a href="#pmain" class="skip">Skip to content</a>
  <header class="ptop"><div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px"><b>{{pageName}}</b><span class="phase p-cont">CONTINUOUS</span><span class="num">11:42 IST</span></div>
    <div class="chips" style="margin-top:6px"><span class="pill"><span class="dot"></span>Kite · oldest quote 3 s</span><span class="pill">SHADOW · no orders</span><span class="pill ro">Read-only · no sound</span><span class="pill demo">DEMO</span></div></header>
  <sc-if value="{{showCrit}}" hint-placeholder-val="{{true}}"><div class="banner crit" style="margin:10px 16px 0" role="alert"><span class="g g-crit" aria-hidden="true"></span><span class="grow">CRITICAL · BANKNIFTY OCT 56500 PE · stop 184.00 reached · LTP 182.40 · 3 s</span><button type="button" class="btn btn-crit tgt44" onClick="{{toDesk}}">Show</button></div></sc-if>
  <main id="pmain" style="padding:12px 16px;flex:1"><div class="empty"><b>{{pageName}}</b>{{pageNote}}</div>
    <sc-if value="{{sheet}}" hint-placeholder-val="{{false}}"><div class="card" style="margin-top:12px" role="dialog" aria-modal="true" aria-label="More pages"><h3>More</h3>
      <sc-for list="{{moreItems}}" as="m" hint-placeholder-count="10"><sc-if value="{{m.isHead}}" hint-placeholder-val="{{false}}"><div class="lanehead" style="padding:8px 0 2px">{{m.label}}</div></sc-if><sc-if value="{{m.isItem}}" hint-placeholder-val="{{true}}"><button type="button" class="pcard" style="margin-top:6px" onClick="{{m.go}}">{{m.label}}</button></sc-if></sc-for>
      <p class="note">Over Wi-Fi: Development, UX designs and AIAD are this-PC only, and so are the Kite login, Settings credential forms and /kite-callback. Learn, Refresh and density are here on the phone.</p>
      <button type="button" class="pcard" style="margin-top:6px">Log out</button><button type="button" class="pcard" style="margin-top:6px" onClick="{{closeSheet}}">Close</button></div></sc-if></main>
  <nav style="position:sticky;bottom:0;display:grid;grid-template-columns:repeat(4,1fr);background:var(--s1);border-top:1px solid var(--line)" aria-label="Phone navigation">
    <sc-for list="{{tabs}}" as="t" hint-placeholder-count="4"><button type="button" aria-current="{{t.cur}}" onClick="{{t.go}}" style="{{t.style}}">{{t.label}}</button></sc-for></nav>
</div>'''
pscript = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { page: 'desk', sheet: false }; }
  renderVals() {
    var self = this, st = this.state, P = __P__;
    var go = function (k) { return function () { self.setState({ page: k, sheet: false }); }; };
    var base = 'background:transparent;border:0;min-height:56px;font-size:13px;cursor:pointer;';
    var M = [['h', 'Market'], ['dashboard'], ['chart'], ['news'], ['h', 'Review'], ['portfolio'], ['research'], ['h', 'Set-up'], ['session'], ['settings'], ['h', 'System'], ['system'], ['batches'], ['insightOrig']];
    return {
      pageName: P[st.page][0], pageNote: P[st.page][1], showCrit: st.page !== 'desk', toDesk: go('desk'), sheet: st.sheet, closeSheet: function () { self.setState({ sheet: false }); },
      tabs: [['desk', 'Desk'], ['trades', 'Trades'], ['insight', 'Insight'], ['more', 'More']].map(function (t) { var cur = t[0] === 'more' ? st.sheet : st.page === t[0] && !st.sheet;
        return { label: t[1], cur: cur ? 'page' : 'false', style: base + (cur ? 'color:var(--tx);font-weight:600;box-shadow:inset 0 3px 0 var(--sel)' : 'color:var(--mu)'), go: t[0] === 'more' ? function () { self.setState({ sheet: !st.sheet }); } : go(t[0]) }; }),
      moreItems: M.map(function (m) { var h = m[0] === 'h'; return { isHead: h, isItem: !h, label: h ? m[1] : P[m[0]][0], go: h ? null : go(m[0]) }; })
    };
  }
}'''.replace('__P__', json.dumps(PAGES, ensure_ascii=False))
write(F, 'Phone.dc.html', page('Shell phone', pbody, pscript, 390, 844))

# ---------------------------------------------------------------- states
gen_states.write(F, {
    'title': 'Shell states', 'h1': 'App shell: states of the strip and navigation',
    'intro': 'The shell is the one place that tells the trader whether the system can be trusted right now: the session phase from the exchange calendar, the Kite login, the oldest quote age, the mode and the device. Every page inherits these states. Times are read from core/config, never typed into the UI.',
    'lanes_title': 'Session phase in the strip (from the exchange calendar, never the browser clock alone)',
    'lanes': [
        ['Trading day', 'session_schedule.yaml era NSE-CAS-2026-08 · risk.yaml · early_exit.yaml · broker_rules.yaml', True, [
            ['EARLY', '06:00-09:00 · yesterday\'s Kite token ended 06:00 · log in on the live PC', 'dec'],
            ['PRE-OPEN', '09:00-09:15 cash · F&O pre-open 09:00-09:08', 'dec'],
            ['OPENING', '09:15-09:30 quiet · no new entries (risk.yaml 15 min)', 'act'],
            ['CONTINUOUS', 'entries to 14:45 (risk.yaml) · plan exit 15:15 (early_exit.yaml)', 'ok'],
            ['AUCTION', '15:15-15:35 · cash and index frozen · options trade to 15:40 · Zerodha MIS ~15:26', 'act'],
            ['AFTER AUCTION', '15:35-15:40 · index close known · F&O to 15:40', 'act'],
            ['CLOSED', 'from 15:40 · batches run', 'end']]],
        ['Expiry day (NIFTY weekly, Tuesday)', 'session_schedule.yaml index_option_expiry_instant', True, [
            ['CONTINUOUS', 'as any day · "expires today" on held contracts', 'ok'],
            ['AUCTION', 'index frozen 15:15 · expiry instant 15:30', 'act'],
            ['AFTER AUCTION', 'expiring options settle on the official index close (known 15:35)', 'act'],
            ['CLOSED', 'from 15:40', 'end']]],
        ['Other days', 'market_calendar.json', False, [
            ['HOLIDAY', 'named, with the next trading day from the calendar', 'end'],
            ['CLOSED · weekend', 'next session date', 'end'],
            ['UNVERIFIED', 'calendar unreadable, or the two calendars disagree: no new alerts', 'act'],
            ['SPECIAL SESSION', 'e.g. Muhurat, only when notified', 'dec']]],
        ['Not a phase', 'no config key names it', False, [
            ['LAST HOUR', 'not shown: no config key says where it starts. After 14:45 the strip says "entries closed 14:45" (risk.yaml last_new_entry_time_ist) instead.', 'end']]],
    ],
    'tiles_title': 'Shell states',
    'tiles': [
        ['Kite logged in', 'LIVE', 't-ok', 'Kite logged in 08:52 · oldest quote 3 s', 'grey', 'The age counts up from the quote\'s own timestamp, every second, and shows the OLDEST quote the page uses: a newest quote would hide a stale one.', 'Strip polls every 15 s; the age keeps counting between polls.'],
        ['Quotes frozen in the auction', 'FROZEN', 't-act', 'Kite logged in · quotes frozen (auction)', 'grey', '15:15-15:35 the cash LTP of CAS stocks and the index stop by design. The strip says "frozen (auction)", never STALE, although the age passes 120 s.', 'session_schedule.yaml CM_CAS auction, INDEX frozen; NSE/CMTR/73362 6.5.'],
        ['Quotes stale', 'STALE', 't-act', 'Kite logged in · quotes 2 min 10 s · STALE (over 120 s)', 'amber', 'Numbers grey with "as of"; the desk pauses stop alerts and the banner says so.', 'ideas.yaml monitoring.quote_stale_seconds (120 s).'],
        ['Kite token expired (live PC)', 'EXPIRED', 't-act', 'Kite expired (token ends 06:00) · log in on the live PC', 'amber', 'Amber before the open; red once the session runs. Every page shows prices as "—" with the reason; Settings opens on the Zerodha connection. A login before 06:00 does not last.', 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026). Kite allows one session per API key.'],
        ['Development PC', 'DEV PC', 't-mute', 'dev PC · never logs in to Kite', 'grey', 'Neutral, not amber: on the dev PC "not logged in" is the rule, not a fault.', 'CLAUDE.md: a login there would log the live PC out.'],
        ['Data source not Kite', 'REMOTE', 't-act', 'Data: REMOTE Insight (Fyers-backed reference) · not Kite', 'amber', 'A pill stays on the strip whenever any data family is not read from Kite; "why?" names the family and the source.', 'HeaderStatus.jsx data-source chip; Settings → Market data sources.'],
        ['Readiness', 'CHECKS', 't-crit', 'Checks 6/7 · 1 FAIL → Session and checks', 'red', 'One line, read from T-396\'s result, never recomputed by the shell. Shown while any pre-open check FAILs. Settings shows Kite detail, not a second state pill; the dashboard does not repeat the checks.', 'One owner: Session and checks (T-396).'],
        ['Critical while the tab is hidden', 'CRITICAL', 't-crit', '(1) Desk · MarketMind', 'red', 'The trader is in the Kite tab. The sound-owner tab keeps polling alerts while hidden, beeps and changes the tab title; other tabs pause. One alerts source (the desk bus), no second /monitor poll.', 'alerts-fx.js hidden-tab title; e2e: two tabs + the desk iframe, exactly one beep.'],
        ['Critical on another page', 'CRITICAL', 't-crit', 'Market insight · banner', 'red', 'Banner on every page: contract, "rule stop 184.00 reached", LTP with its age, "Show on the desk", Acknowledge (not on a read-only session). Announced once per new alert.', 'Never steals the page.'],
        ['Orchestrator unreachable', 'UNVERIFIED', 't-act', 'UNVERIFIED · no new alerts · calendar could not be read', 'amber', 'Desk, alerts and the phase say why; other pages keep working.', 'Phase is never "open" on failure.'],
        ['Read-only session', 'READ-ONLY', 't-dec', 'Read-only (LAN) · this device does not sound', 'blue', 'From the server\'s read-only flag: LAN over plain HTTP with MIA_WEB_PHONE_WRITES not "allow". Over HTTPS (or allow) controls render and the pill is not shown. Write controls are not rendered (not just disabled). Log out shown.', 'lib/web-access.mjs gateRemoteRequest; T-381: refused writes get HTTP 403.'],
        ['PC-only, always', 'THIS PC', 't-mute', 'Kite login · Settings credentials · /kite-callback', 'grey', 'Refused on every remote session, HTTPS or not, like the margins route; /kite-callback can show a request token, so it never loads over Wi-Fi. Development, UX designs and AIAD are hidden too.', 'lib/web-access.mjs LAN_DENIED_ROUTES / LAN_DENIED_PAGES.'],
        ['Holiday', 'HOLIDAY', 't-mute', 'HOLIDAY · Tue 20 Oct · next session Wed 21 Oct', 'grey', 'No stale warnings; pages show the last session with its date.', '20 Oct 2026 is a Tuesday holiday (market_calendar.json); NIFTY weekly moves to Mon 19 Oct.'],
        ['Pre-open', 'PRE-OPEN', 't-dec', 'PRE-OPEN · F&O pre-open 09:00-09:08 · opens 09:15', 'blue', 'Countdown to the open from the server\'s opens_in_seconds; the phase is recomputed at the boundaries the server returns.', 'session_schedule.yaml FO preopen.'],
        ['After close', 'CLOSED', 't-mute', 'CLOSED · session of Wed 7 Oct over · next session Thu 8 Oct', 'grey', 'Review views come first on the desk.', ''],
        ['Demo', 'DEMO', 't-act', 'DEMO DATA', 'hatch', 'A demo build shows the pill on every page.', ''],
        ['Release in progress', 'UPDATING', 't-act', 'Update running · release window 15:45-20:00', 'amber', 'Shown only during an update; never in market hours (change freeze).', 'docs/PROCESS.md.'],
    ],
})

# ---------------------------------------------------------------- teaching (built for the shell)
gen_teaching.write(F, {
    'title': 'Shell teaching', 'h1': 'App shell: teaching that every page shares',
    'intro': 'The shell teaches what the strip says: the session phase and the closing-auction freeze, quote age, the 06:00 Kite token expiry, SHADOW, the read-only Wi-Fi session, acknowledge vs approve, and Ctrl K. It owns Learn mode (one switch for the app), the Tour button and the "why?" on every strip pill.',
    'why': {'chip': 'AUCTION', 'chipCls': 'chip t-act', 'text': 'From 15:15 to 15:35 stocks with derivatives are in the closing auction, so their last price stops and the published index (computed from those prices) is frozen until the official close is known at 15:35. Spot-based values are stale by design; options keep trading to 15:40 (session_schedule.yaml; NSE/CMTR/73362 section 6.5).'},
    'gl0': {'pre': 'Kite', 'term': 'quote age', 'post': '· oldest quote 3 s', 'plain': 'Seconds since the oldest quote the page uses was stamped by the source. It counts up between polls; past 120 s it reads STALE, except during the auction, where it reads "frozen (auction)".', 'source': 'ideas.yaml monitoring.quote_stale_seconds'},
    'review': [['Kite login', '08:52 · after 06:00 · held all day', 'ok'], ['Pre-open checks', '6/7 at 09:05 · ban list FAIL, fixed 09:11'], ['Quotes STALE', '11:39-11:41 · stop alerts paused 2 min 10 s', 'bad'], ['Auction freeze', '15:15-15:35 · expected, not STALE', 'ok'], ['To learn', 'A STALE spell pauses stop alerts; the banner says so. Nothing else to fix.']],
    'cmp': {'title': 'Status strip', 'rows': [['Phase', 'CONTINUOUS · entries to 14:45'], ['Kite', 'logged in 08:52 · oldest quote 3 s'], ['Mode', 'SHADOW · forwarding OFF · no orders']],
            'learn': 'The phase comes from the exchange calendar; the quote age is the oldest quote on this page; SHADOW means nothing is sent and nothing is traded.',
            'look': 'the phase and the quote age first: they decide whether the numbers below can be trusted.'},
    'glossary': [
        ['Session phase', 'Where the trading day is: EARLY, PRE-OPEN, OPENING (quiet), CONTINUOUS, AUCTION, AFTER AUCTION, CLOSED, HOLIDAY.', 'Read from the Orchestrator\'s exchange calendar; UNVERIFIED (no new alerts) when it cannot be read, never "open".', 'session_schedule.yaml; session_mode.py'],
        ['Closing auction freeze', 'Stocks with derivatives stop continuous trading at 15:15 for the closing auction; the index is computed from their prices.', 'Cash LTP of CAS stocks and the index are FROZEN 15:15-15:35; the official close is known after 15:35; options trade to 15:40. Expiring options settle on that index close (expiry instant 15:30).', 'session_schedule.yaml; NSE/CMTR/73362 6.5'],
        ['Quote age', 'How old the oldest quote on the page is, from its own timestamp.', 'STALE after 120 s (stop alerts pause), except FROZEN in the auction.', 'ideas.yaml monitoring.quote_stale_seconds'],
        ['Kite token expiry', 'A Kite Connect access token is valid until 06:00 the next day.', 'Log in on the live PC after 06:00 (a login before 06:00 does not last). The dev PC never logs in: one session per API key.', 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026); CLAUDE.md'],
        ['SHADOW mode', 'Signals are recorded and analysed; nothing is sent to Telegram, nothing is traded.', 'The default; cannot be changed from a page. MarketMind never places, modifies or cancels an order.', 'CLAUDE.md safe defaults; risk.yaml'],
        ['Read-only (LAN)', 'A page opened over the home Wi-Fi on plain HTTP.', 'The server refuses every change (HTTP 403), so write controls are not rendered; Copy works. Kite login and credentials are this-PC-only on every remote session.', 'lib/web-access.mjs; T-381'],
        ['Approval vs acknowledge', 'Approve = your recorded decision on an idea. Acknowledge = "I have seen this alert".', 'Neither places an order. Acknowledging stops the sound and banner; the state stays on the desk.', 'T-283; alerts.yaml'],
        ['Go to or find (Ctrl K)', 'A search box for pages, symbols and glossary terms.', 'Read-only: it navigates and explains, never approves, acknowledges or changes a setting.', 'T-394 section 6'],
    ],
    'tour': [['Navigation', 'Trade: the desk and your trades. Market: insight, dashboard, chart, news. Everything else is under More.'],
             ['Phase and clock', 'The page name once, then the session phase with its next boundary, from the exchange calendar.'],
             ['Kite and quote age', 'Whether Kite is logged in and how old the oldest quote is. The token ends at 06:00 every day.'],
             ['Banner', 'A critical alert on a trade you hold shows on every page, with "Show on the desk".'],
             ['Ctrl K, Learn and Tour', 'Go to a page, find a symbol or look up a term; Learn adds explanations; Tour replays this tour.']],
})
