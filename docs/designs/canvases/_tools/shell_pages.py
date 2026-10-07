import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'app-shell'
canvas(F, 'App Shell Redesign', STD_BOARDS(900))

CSS = '''
.hdr{position:sticky;top:0;z-index:10;background:var(--bg)}
.nav{display:flex;align-items:center;gap:4px 10px;flex-wrap:wrap;background:var(--s1);border:1px solid var(--line);border-radius:8px 8px 0 0;padding:6px 10px}
.brand{font-weight:700;letter-spacing:.02em;margin-right:8px;display:flex;align-items:center;gap:8px}
.brand i{display:inline-block;width:18px;height:18px;border-radius:4px;background:var(--pri)}
.nl{background:transparent;border:0;color:var(--mu);padding:6px 10px;border-radius:6px;cursor:pointer;font-size:13.5px;min-height:32px;position:relative}
.nl:hover{color:var(--tx);background:var(--s2)}
.nl[aria-current="page"]{color:var(--tx);background:var(--s3);font-weight:600}
.nl .badge{position:absolute;top:2px;right:2px}
.grp{display:flex;gap:2px;padding-right:8px;margin-right:4px;border-right:1px solid var(--line)}
.grp:last-of-type{border-right:0}
.menu{position:absolute;top:44px;right:120px;z-index:30;background:var(--s1);border:1px solid var(--line2);border-radius:8px;padding:6px;min-width:260px;box-shadow:0 6px 18px rgba(0,0,0,.35)}
.menu .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:6px 8px 2px}
.menu button{display:block;width:100%;text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer;font-size:13.5px}
.menu button:hover{background:var(--s2)}
.menu small{color:var(--dim)}
.sbar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;background:var(--s1);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;padding:6px 10px}
.pname{font-weight:700;font-size:15px;margin-right:6px}
.body{margin-top:10px;min-height:380px}
.ph{border:1px dashed var(--line2);border-radius:8px;padding:16px;color:var(--mu)}
.ph h2{margin:0 0 6px;color:var(--tx);font-size:16px}
.palette{position:fixed;top:12vh;left:50%;transform:translateX(-50%);width:min(620px,92vw);z-index:50;background:var(--s1);border:1px solid var(--line2);border-radius:10px;box-shadow:0 16px 48px rgba(0,0,0,.55);padding:10px}
.palette .q{display:flex;gap:8px;align-items:center;border:1px solid var(--line2);border-radius:6px;padding:8px 10px;background:var(--s2)}
.palette .q span{color:var(--dim)}
.palette ul{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:2px}
.palette li button{display:grid;grid-template-columns:110px minmax(0,1fr) auto;gap:10px;width:100%;text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer}
.palette li button:hover,.palette li button[aria-selected="true"]{background:var(--s3)}
.palette .kind{font-size:11px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase}
.scrim{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:45}
'''

body = '''<div class="page" style="position:relative">
  <div class="hdr">
    <nav class="nav" aria-label="Primary">
      <span class="brand"><i aria-hidden="true"></i>MarketMind</span>
      <sc-for list="{{groups}}" as="g" hint-placeholder-count="3"><div class="grp" role="group" aria-label="{{g.label}}"><sc-for list="{{g.items}}" as="it" hint-placeholder-count="3"><button type="button" class="nl" aria-current="{{it.cur}}" onClick="{{it.go}}">{{it.label}}<sc-if value="{{it.hasBadge}}" hint-placeholder-val="{{false}}"><span class="badge g g-crit" aria-label="critical alert"></span></sc-if></button></sc-for></div></sc-for>
      <button type="button" class="nl" aria-haspopup="true" aria-expanded="{{moreP}}" onClick="{{toggleMore}}">More ▾</button>
      <div class="spacer"></div>
      <button type="button" class="pill pill-btn" onClick="{{openPalette}}" aria-keyshortcuts="Control+K">Go to or find… <kbd>Ctrl K</kbd></button>
      <sc-if value="{{lan}}" hint-placeholder-val="{{false}}"><button type="button" class="nl">Log out</button></sc-if>
    </nav>
    <sc-if value="{{moreOpen}}" hint-placeholder-val="{{false}}">
      <div class="menu" role="menu" aria-label="More">
        <sc-for list="{{more}}" as="m" hint-placeholder-count="6"><sc-if value="{{m.isLbl}}" hint-placeholder-val="{{false}}"><div class="lbl">{{m.label}}</div></sc-if><sc-if value="{{m.isItem}}" hint-placeholder-val="{{true}}"><button type="button" role="menuitem" onClick="{{m.go}}">{{m.label}} <small>{{m.note}}</small></button></sc-if></sc-for>
        <div class="note" style="padding:6px 8px">Read-only · MarketMind never places orders</div>
      </div>
    </sc-if>
    <div class="sbar" role="region" aria-label="Status">
      <span class="pname">{{pageName}}</span>
      <span class="pill">{{phase}}</span>
      <span class="pill num">11:42:07 IST · Wed 7 Oct</span>
      <span class="pill"><span class="dot"></span>Kite logged in · quotes 3 s</span>
      <span class="pill">SHADOW · forwarding OFF · no orders</span>
      <sc-if value="{{lan}}" hint-placeholder-val="{{false}}"><span class="pill ro">Read-only (LAN) · this device does not sound</span></sc-if>
      <div class="spacer"></div>
      <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button>
      <button type="button" class="pill pill-btn">Tour</button>
      <button type="button" class="pill pill-btn" aria-label="Refresh this page's data (read-only)">Refresh · 4 s ago</button>
      <div class="seg" role="group" aria-label="Density"><button type="button" aria-pressed="{{comfP}}" onClick="{{setComf}}">Comfort</button><button type="button" aria-pressed="{{compP}}" onClick="{{setComp}}">Compact</button></div>
      <button type="button" class="pill pill-btn" onClick="{{toggleLan}}">Preview: {{lanWord}}</button>
      <span class="pill demo">DEMO</span>
    </div>
    <sc-if value="{{showCrit}}" hint-placeholder-val="{{true}}">
      <div class="banner crit" role="alert"><span class="g g-crit" aria-hidden="true"></span><strong>CRITICAL</strong><span class="grow">BANKNIFTY OCT 56500 PE · rule stop reached · LTP 182.40 (184.00) · your decision</span><button type="button" class="btn btn-crit" onClick="{{showOnDesk}}">Show on the desk</button><sc-if value="{{notLan}}" hint-placeholder-val="{{true}}"><button type="button" class="btn" onClick="{{ack}}">Acknowledge</button></sc-if></div>
    </sc-if>
  </div>
  <main class="body"><div class="ph"><h2>{{pageName}}</h2><p>{{pageNote}}</p><p class="note">The page body is designed in its own canvas. The shell gives every page the same strip, banner slot, Learn, Tour, refresh and the one page name.</p></div></main>
  <sc-if value="{{palette}}" hint-placeholder-val="{{false}}">
    <div class="scrim" onClick="{{closePalette}}"></div>
    <div class="palette" role="dialog" aria-modal="true" aria-label="Go to or find">
      <div class="q"><span>Search pages, symbols, terms…</span><span class="num" style="margin-left:auto">{{palQuery}}</span></div>
      <div class="chips" style="margin-top:8px"><sc-for list="{{palTabs}}" as="t" hint-placeholder-count="3"><button type="button" class="chip" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
      <ul role="listbox"><sc-for list="{{palItems}}" as="p" hint-placeholder-count="5"><li><button type="button" role="option" aria-selected="{{p.sel}}" onClick="{{p.go}}"><span class="kind">{{p.kind}}</span><span>{{p.label}}</span><span class="c-dim" style="font-size:12px">{{p.hint}}</span></button></li></sc-for></ul>
      <p class="note">Read-only: the palette navigates and finds; it never approves, acknowledges or changes a setting. Esc closes.</p>
    </div>
  </sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-394</span><span>Decision support only.</span></div>
</div>'''

PAGES = {
    'desk': ['Desk', 'Orchestrator desk: one row per trade or idea, one case file (T-389).'],
    'trades': ['Personal trades', 'Your trades from Kite fills, reviews and performance (T-391).'],
    'insight': ['Market insight', 'Context first, then questions (T-392).'],
    'dashboard': ['Dashboard', 'Market at a glance: indices, movers, heatmap band, research (T-395).'],
    'chart': ['Live chart', 'The one chart-first page (T-398).'],
    'news': ['News', 'Headlines with publication time and source (T-401).'],
    'portfolio': ['Portfolio', 'Holdings, read-only from Kite (T-400).'],
    'research': ['Research lab', 'Backtests with sample size and costs first (T-399).'],
    'session': ['Session and checks', 'Pre-open checks, notes, controls that are safe to change (T-396).'],
    'settings': ['Settings', 'Zerodha connection first, then rules and limits (T-397).'],
    'system': ['System', 'System links, batch jobs, audit, ledger maintenance (T-402).'],
    'ux': ['UX designs', 'Design review and approval, this PC only (T-402).'],
}
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { page: 'dashboard', more: false, palette: false, learn: true, compact: false, lan: false, acked: false, palTab: 'all' }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, P = __P__;
    var go = function (k) { return function () { put({ page: k, more: false, palette: false }); }; };
    var G = [['Trade', ['desk', 'trades']], ['Market', ['insight', 'dashboard', 'chart', 'news']]];
    var groups = G.map(function (g) { return { label: g[0], items: g[1].map(function (k) { return { label: P[k][0], cur: st.page === k ? 'page' : 'false', go: go(k), hasBadge: k === 'desk' && !st.acked }; }) }; });
    var more = [['l', 'Review'], ['portfolio', ''], ['research', ''], ['l', 'Set-up'], ['session', 'pre-open checks'], ['settings', 'Zerodha first'], ['l', 'System'], ['system', 'links, batches, audit, ledger']];
    if (!st.lan) more = more.concat([['ux', 'this PC only'], ['aiad', 'separate app ↗ · this PC only']]);
    var ITEMS = [['Page', 'Desk', 'g d', 'desk'], ['Page', 'Personal trades', 'g t', 'trades'], ['Page', 'Market insight', 'g i', 'insight'], ['Symbol', 'NIFTY 13th w OCT 25200 CE', 'open on the desk', 'desk'], ['Symbol', 'RELIANCE', 'open in Live chart', 'chart'], ['Term', 'Trade R and account R', 'glossary', ''], ['Term', 'PCR window', 'glossary', '']];
    var tabs = [['all', 'All'], ['Page', 'Pages'], ['Symbol', 'Symbols'], ['Term', 'Terms']];
    var items = ITEMS.filter(function (i) { return st.palTab === 'all' || i[0] === st.palTab; });
    var phase = 'IN SESSION · entries to 14:45 · F&O to 15:40';
    return {
      groups: groups, moreOpen: st.more, moreP: st.more ? 'true' : 'false', toggleMore: function () { put({ more: !st.more }); },
      more: more.map(function (m) { var isL = m[0] === 'l'; return { isLbl: isL, isItem: !isL, label: isL ? m[1] : (m[0] === 'aiad' ? 'AI & Data (AIAD)' : P[m[0]][0]), note: isL ? '' : m[1], go: isL || m[0] === 'aiad' ? function () { put({ more: false }); } : go(m[0]) }; }),
      pageName: P[st.page][0], pageNote: P[st.page][1], phase: phase,
      lan: st.lan, notLan: !st.lan, lanWord: st.lan ? 'phone/LAN session' : 'this PC', toggleLan: function () { put({ lan: !st.lan, more: false }); },
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      comfP: st.compact ? 'false' : 'true', compP: st.compact ? 'true' : 'false', setComf: function () { put({ compact: false }); }, setComp: function () { put({ compact: true }); },
      showCrit: !st.acked && st.page !== 'desk', showOnDesk: go('desk'), ack: function () { put({ acked: true }); },
      palette: st.palette, openPalette: function () { put({ palette: true, more: false }); }, closePalette: function () { put({ palette: false }); }, palQuery: 'type to filter',
      palTabs: tabs.map(function (t) { return { l: t[1], p: st.palTab === t[0] ? 'true' : 'false', pick: function () { put({ palTab: t[0] }); } }; }),
      palItems: items.map(function (i, n) { return { kind: i[0], label: i[1], hint: i[2], sel: n === 0 ? 'true' : 'false', go: i[3] ? go(i[3]) : function () { put({ palette: false }); } }; })
    };
  }
}'''.replace('__P__', json.dumps(PAGES, ensure_ascii=False))
write(F, 'Main.dc.html', page('App shell', body, script, 1440, 900, CSS))

# phone
pbody = '''<div class="app">
  <header class="ptop"><div style="display:flex;justify-content:space-between;align-items:baseline"><b>{{pageName}}</b><span class="num">11:42 IST</span></div>
    <div class="chips" style="margin-top:6px"><span class="pill"><span class="dot"></span>Kite 3 s</span><span class="pill">SHADOW</span><span class="pill ro">Read-only · no sound</span><span class="pill demo">DEMO</span></div></header>
  <sc-if value="{{showCrit}}" hint-placeholder-val="{{true}}"><div class="banner crit" style="margin:10px 16px 0" role="alert"><span class="g g-crit"></span><span class="grow">CRITICAL · BANKNIFTY OCT 56500 PE · stop reached</span><button type="button" class="btn btn-crit" onClick="{{toDesk}}">Show</button></div></sc-if>
  <main style="padding:12px 16px;flex:1"><div class="empty"><b>{{pageName}}</b>{{pageNote}}</div>
    <sc-if value="{{sheet}}" hint-placeholder-val="{{false}}"><div class="card" style="margin-top:12px" role="dialog" aria-label="More"><h3>More</h3>
      <sc-for list="{{moreItems}}" as="m" hint-placeholder-count="5"><button type="button" class="pcard" style="margin-top:6px" onClick="{{m.go}}">{{m.label}}</button></sc-for>
      <p class="note">Over Wi-Fi: Development, UX designs and AIAD are this-PC only. Log out is at the bottom.</p><button type="button" class="pcard" style="margin-top:6px">Log out</button></div></sc-if></main>
  <nav style="position:sticky;bottom:0;display:grid;grid-template-columns:repeat(4,1fr);background:var(--s1);border-top:1px solid var(--line)" aria-label="Primary">
    <sc-for list="{{tabs}}" as="t" hint-placeholder-count="4"><button type="button" aria-current="{{t.cur}}" onClick="{{t.go}}" style="{{t.style}}">{{t.label}}</button></sc-for></nav>
</div>'''
pscript = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { page: 'desk', sheet: false };
  }
  renderVals() {
    var self = this, st = this.state, P = __P__;
    var go = function (k) { return function () { self.setState({ page: k, sheet: false }); }; };
    var base = 'background:transparent;border:0;min-height:56px;font-size:13px;cursor:pointer;';
    return {
      pageName: P[st.page][0], pageNote: P[st.page][1], showCrit: st.page !== 'desk', toDesk: go('desk'), sheet: st.sheet,
      tabs: [['desk', 'Desk'], ['trades', 'Trades'], ['insight', 'Insight'], ['more', 'More']].map(function (t) { var cur = t[0] === 'more' ? st.sheet : st.page === t[0] && !st.sheet;
        return { label: t[1], cur: cur ? 'page' : 'false', style: base + (cur ? 'color:var(--tx);font-weight:600;box-shadow:inset 0 2px 0 var(--dec)' : 'color:var(--mu)'), go: t[0] === 'more' ? function () { self.setState({ sheet: !st.sheet }); } : go(t[0]) }; }),
      moreItems: ['dashboard', 'chart', 'news', 'portfolio', 'session', 'settings', 'system'].map(function (k) { return { label: P[k][0], go: go(k) }; })
    };
  }
}'''.replace('__P__', json.dumps(PAGES, ensure_ascii=False))
write(F, 'Phone.dc.html', page('Shell phone', pbody, pscript, 390, 844))

gen_states.write(F, {
    'title': 'Shell states', 'h1': 'App shell: states of the strip and navigation',
    'intro': 'The shell is the one place that tells the trader whether the system can be trusted right now: session phase from the exchange calendar, the Kite login, data ages, the mode and the device. Every page inherits these states.',
    'lanes_title': 'Session phase in the strip (from the exchange calendar, never the browser clock alone)',
    'lanes': [
        ['Trading day', 'session_schedule.yaml era NSE-CAS-2026-08', True, [['PRE-OPEN', '09:00-09:15', 'dec'], ['OPENING', '09:15-09:30 quiet window', 'act'], ['IN SESSION', 'entries to 14:45', 'ok'], ['LAST HOUR', 'plan exit 15:15 · F&O to 15:40', 'act'], ['CLOSED', 'after 15:40 · batches run', 'end']]],
        ['Other days', 'market_calendar.json', False, [['HOLIDAY', 'named, with the next trading day', 'end'], ['WEEKEND', 'next session date', 'end'], ['UNVERIFIED', 'calendar has no verified list for this year: no new alerts', 'act'], ['SPECIAL SESSION', 'e.g. Muhurat, only when notified', 'dec']]],
    ],
    'tiles_title': 'Shell states',
    'tiles': [
        ['Kite logged in', 'LIVE', 't-ok', 'Kite logged in 08:52 · quotes 3 s', 'grey', 'Normal. The age is the newest quote age the page uses.', ''],
        ['Kite token expired', 'EXPIRED', 't-act', 'Kite expired 06:00 · log in on the live PC before 09:00', 'amber', 'Every page shows prices as "—" with the reason; Settings opens on the Zerodha connection. On the dev PC this is normal: it never logs in.', 'Kite allows one session per API key.'],
        ['Quotes stale', 'STALE', 't-act', 'Kite quotes 2 min 10 s', 'amber', 'Numbers grey with "as of"; the desk pauses stop alerts.', 'monitoring.quote_stale_seconds (120 s).'],
        ['Critical on another page', 'CRITICAL', 't-crit', 'Market insight · banner', 'red', 'A critical alert on a held trade shows in the shell banner on every page with "Show on the desk". Sound plays from one tab only (the desk tab owns sound).', 'Never steals the page.'],
        ['Orchestrator unreachable', 'UNAVAILABLE', 't-crit', 'Orchestrator not answering', 'red', 'Desk, alerts and the session phase say UNAVAILABLE with the reason; other pages keep working.', 'Phase falls back to "calendar unknown", never "open".'],
        ['LAN / phone session', 'READ-ONLY', 't-dec', 'Read-only (LAN) · this device does not sound', 'blue', 'Write controls are not rendered (not just disabled). Log out shown. Development, UX designs and AIAD hidden.', 'T-381: remote writes get HTTP 403.'],
        ['Holiday', 'HOLIDAY', 't-mute', 'Holiday · Tue 20 Oct · next session Wed 21 Oct', 'grey', 'No stale warnings; pages show the last session with its date.', '20 Oct 2026 is a Tuesday holiday; NIFTY weekly moves to Mon 19 Oct.'],
        ['Calendar unverified', 'UNVERIFIED', 't-act', 'Exchange calendar not verified for today', 'amber', 'No new alerts (session_schedule rule); the strip says why.', ''],
        ['Pre-open', 'PRE-OPEN', 't-dec', 'PRE-OPEN 09:08 · opens 09:15', 'blue', 'The strip links to Session and checks while any pre-open check FAILs.', ''],
        ['After close', 'CLOSED', 't-mute', 'CLOSED · F&O closed 15:40 · batches 16:00-20:00', 'grey', 'Review views come first on the desk.', ''],
        ['Demo', 'DEMO', 't-act', 'DEMO DATA', 'hatch', 'A demo build shows the pill on every page.', ''],
        ['Release in progress', 'UPDATING', 't-act', 'Update running · release window 15:45-20:00', 'amber', 'Shown only during an update; never in market hours (change freeze).', 'docs/PROCESS.md.'],
    ],
})
t = dict(gen_teaching.PAGES['desk-design'])
t.update({'title': 'Shell teaching', 'h1': 'App shell: teaching that every page shares',
          'intro': 'The shell owns the shared teaching controls: Learn mode (one switch for the app), the tour button (page-specific tour), the glossary search in the command palette, and the "why?" on every strip pill.',
          'why': {'chip': 'SHADOW', 'chipCls': 'chip t-dec', 'text': 'SHADOW is the trading mode: signals are recorded and analysed, nothing is sent to Telegram and nothing is traded. It cannot be changed from a page.'},
          'tour': [['Navigation', 'Trade: the desk and your trades. Market: insight, dashboard, chart, news. Everything else is under More.'], ['Status strip', 'The page name once, the session phase, the Kite login and data age, and the mode.'], ['Banner', 'A critical alert on a trade you hold shows on every page, with "Show on the desk".'], ['Ctrl K', 'Go to a page, find a symbol, or look up a term.'], ['Learn and Tour', 'Learn mode adds explanations on every page; Tour replays the page tour.']]})
gen_teaching.write(F, t)
