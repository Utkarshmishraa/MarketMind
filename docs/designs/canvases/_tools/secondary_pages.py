import json
from ds_build import page, write, canvas

F = 'secondary-pages'
names = ['SystemLinks', 'BatchJobs', 'Development', 'Audit', 'Ledger', 'Fno', 'Signals', 'Analysis', 'Chat', 'UxDesigns']
titles = ['System links', 'Batch jobs', 'Development', 'Audit', 'Ledger maintenance', 'F&O (route)', 'Signals (route)', 'Analysis (route)', 'Chat (route)', 'UX designs']
boards = []
for i, (n, t) in enumerate(zip(names, titles)):
    boards.append((n + '.dc.html', (i % 2) * 1520, (i // 2) * 1000, 1440, 900, t, True, False))
canvas(F, 'Secondary Pages Redesign', boards)

HEAD = '''<header class="strip"><b>{title}</b><span class="pill">{sub}</span><div class="spacer"></div><span class="pill ro">{lan}</span><span class="pill demo">DEMO DATA</span></header>'''


def art(name, title, sub, lan, inner, script, css=''):
    body = '<div class="page">' + HEAD.format(title=title, sub=sub, lan=lan) + inner + '<div class="foot"><span>DEMO DATA · prototype of T-403</span><span>Decision support only; nothing here places an order.</span></div></div>'
    write(F, name + '.dc.html', page(title, body, script, 1440, 900, css))


EMPTY = 'class Component extends DCLogic { renderVals() { return {}; } }'

# 1 System links
SL = [['MIA', 'Orchestrator', 'UP', '42 ms', 'Decisions, ideas, alerts'], ['MIA', 'Athena', 'UP', '35 ms', 'Kite session, quotes, research'], ['MIA', 'Trade tracker', 'UP', '28 ms', 'Your trades from fills'], ['MIA', 'Insight data', 'DEGRADED', '1.8 s', 'Option chain and OI'],
      ['MIA', 'Signal engine', 'UP', '51 ms', 'Observe-only collector'], ['MIA', 'Insight original (comparison)', 'UP', '60 ms', 'Original Insight UI, local only'], ['AIAD', 'AIAD web', 'UP', '80 ms', 'AI app · this PC only'], ['Local AI', 'Ollama', 'UP', '12 ms', 'Local Qwen models · this PC only']]
art('SystemLinks', 'System links', 'one health view for the whole app', 'LAN: reachable links only',
    '''<div class="chips" style="margin-top:10px"><sc-for list="{{fs}}" as="f" hint-placeholder-count="3"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div>
    <div class="grid3" style="margin-top:10px"><sc-for list="{{cards}}" as="c" hint-placeholder-count="8"><a class="card" href="#svc" style="text-decoration:none;color:inherit"><h3><span class="{{c.tc}}">{{c.s}}</span><span class="grow"></span><span class="from">{{c.g}}</span></h3><b>{{c.n}}</b><div class="note">{{c.d}} · {{c.ms}} · checked 11:42:05</div><div class="note">{{c.url}}</div></a></sc-for></div>
    <p class="note">Five health displays today become this one page plus the shell strip (04-ui-ux 3.1). Over the LAN, links use the gateway address or say "this PC only"; no 127.0.0.1 link is shown on a phone.</p>''',
    '''class Component extends DCLogic { constructor(p) { super(p); this.state = { f: 'all' }; } renderVals() { var self = this, S = __S__;
      return { fs: [['all', 'All'], ['bad', 'Needs attention'], ['MIA', 'MIA']].map(function (f) { return { l: f[1], p: self.state.f === f[0] ? 'true' : 'false', pick: function () { self.setState({ f: f[0] }); } }; }),
        cards: S.filter(function (s) { return self.state.f === 'all' || (self.state.f === 'bad' && s[2] !== 'UP') || s[0] === self.state.f; }).map(function (s) { return { g: s[0], n: s[1], s: s[2], tc: 'tag ' + (s[2] === 'UP' ? 't-ok' : s[2] === 'DEGRADED' ? 't-act' : 't-crit'), ms: s[3], d: s[4], url: s[0] === 'MIA' ? 'opens in a new tab' : 'this PC only' }; }) }; } }'''.replace('__S__', json.dumps(SL)))

# 2 Batch jobs
BJ = [['history_build', 'GREEN', '16:02 · 4 min', 'Kite candles to the history store'], ['backtest_run', 'GREEN', '16:40 · 22 min', 'Gate cache for the backtest gate'], ['scoreboard', 'GREEN', '17:10 · 3 min', 'Evening scoreboard'], ['session_bundle', 'AMBER', '19:30 · retried once', 'Evening bundle for review'], ['fills_capture', 'GREEN', 'every 60 s in session', 'Broker fills for the Tracker']]
art('BatchJobs', 'Batch jobs', 'incidents first; healthy jobs need no action', 'LAN: read-only',
    '''<div class="banner warn"><strong>1 WARNING</strong><span class="grow">session_bundle retried once at 19:30; the second run passed. No action needed.</span></div>
    <div class="split" style="margin-top:10px"><section class="card" style="padding:0"><div class="lanehead"><span>Jobs (last night)</span><span>11 jobs</span></div><sc-for list="{{jobs}}" as="j" hint-placeholder-count="5"><button type="button" class="{{j.cls}}" onClick="{{j.pick}}"><span class="{{j.g}}"></span><span class="r-main"><span class="r-name">{{j.n}}</span><span class="r-sub">{{j.w}}</span></span><span class="r-side"><span class="{{j.tc}}">{{j.s}}</span></span></button></sc-for></section>
      <section class="card"><h3>{{sel.n}} <span class="{{sel.tc}}">{{sel.s}}</span></h3><dl class="kv"><div><dt>Last run</dt><dd>{{sel.w}}</dd></div><div><dt>Covers</dt><dd>{{sel.d}}</dd></div><div><dt>Schedule</dt><dd>16:00-20:00 window (batches.yaml)</dd></div></dl><details style="margin-top:8px"><summary class="note">Latest result (JSON) and recorded runs</summary><pre class="note">{ "ok": true }</pre></details><p class="note">Counts are not win rates, net P&amp;L or verified strategy accuracy. The ban-list loader moved to Session and checks.</p></section></div>''',
    '''class Component extends DCLogic { constructor(p) { super(p); this.state = { sel: 0 }; } renderVals() { var self = this, B = __B__, s = B[this.state.sel];
      var tc = function (x) { return 'tag ' + (x === 'GREEN' ? 't-ok' : 't-act'); };
      return { jobs: B.map(function (b, i) { return { n: b[0], w: b[2], s: b[1], tc: tc(b[1]), g: b[1] === 'GREEN' ? 'g g-info' : 'g g-act', cls: 'row' + (self.state.sel === i ? ' is-sel' : ''), pick: function () { self.setState({ sel: i }); } }; }), sel: { n: s[0], s: s[1], tc: tc(s[1]), w: s[2], d: s[3] } }; } }'''.replace('__B__', json.dumps(BJ)))

# 3 Development
art('Development', 'Development board', 'read-only view of docs/BOARD.md', 'this PC only',
    '''<div class="chips" style="margin-top:10px"><sc-for list="{{st}}" as="s" hint-placeholder-count="6"><button type="button" class="chip" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
    <div class="grid3" style="margin-top:10px"><sc-for list="{{tix}}" as="t" hint-placeholder-count="6"><div class="card"><h3>{{t.id}} <span class="{{t.tc}}">{{t.s}}</span></h3><b style="font-size:13.5px">{{t.t}}</b><div class="note">owner {{t.o}} · "reported", not verified</div></div></sc-for></div>
    <p class="note">Counts come from scripts/board_summary.py so they match the board (fixes F7-04). The handoff text uses this checkout's path, not D:\\Projects.</p>''',
    '''class Component extends DCLogic { constructor(p) { super(p); this.state = { f: 'IN REVIEW' }; } renderVals() { var self = this;
      var T = [['T-389', 'Orchestrator desk redesign', 'Claude', 'IN REVIEW'], ['T-391', 'Personal trades redesign', 'Claude', 'IN REVIEW'], ['T-400', 'Risk and sizing', 'Claude', 'IN REVIEW'], ['T-376', 'Personal tracking audit', 'Claude', 'TODO'], ['T-368', 'Backtest split', 'Claude', 'IN PROGRESS'], ['T-385', 'User UI list 7 Oct', 'Claude', 'IN REVIEW']];
      return { st: ['All', 'TODO', 'IN PROGRESS', 'IN REVIEW', 'DONE'].map(function (s) { return { l: s, p: self.state.f === s ? 'true' : 'false', pick: function () { self.setState({ f: s }); } }; }),
        tix: T.filter(function (t) { return self.state.f === 'All' || t[3] === self.state.f; }).map(function (t) { return { id: t[0], t: t[1], o: t[2], s: t[3], tc: 'tag ' + (t[3] === 'IN REVIEW' ? 't-dec' : t[3] === 'TODO' ? 't-mute' : 't-act') }; }) }; } }''')

# 4 Audit
art('Audit', 'Audit', 'decision audit trail and release readiness (moved from the Orchestrator Operations tab)', 'LAN: read-only',
    '''<section class="card" style="margin-top:10px"><h3>Decision audit trail · today</h3><table class="tbl"><thead><tr><th>Time (IST)</th><th>Decision</th><th>Gate verdicts</th><th>Reasons</th><th>code · config</th></tr></thead><tbody>
      <tr><td class="n">11:40:00</td><td>IDEA I-0436</td><td>checks PASS · backtest HOLD (shadow)</td><td>PDH breakout; spread 0.33%</td><td class="n">5b3d17e · c-41</td></tr><tr><td class="n">11:26:00</td><td>IDEA I-0433</td><td>BLOCK premium_chase</td><td>ask +12.8% vs entry</td><td class="n">5b3d17e · c-41</td></tr><tr><td class="n">11:30:00</td><td>NO_TRADE</td><td>—</td><td>no setup</td><td class="n">5b3d17e · c-41</td></tr></tbody></table>
      <p class="note">Every decision is stamped with code_commit and config_id (T-365); past-dated rows in the live store are quarantined as REPLAYED_INTO_LIVE, never deleted.</p></section>
    <section class="card" style="margin-top:12px"><h3>Release readiness</h3><dl class="kv"><div><dt>Deployed</dt><dd>5b3d17e</dd></div><div><dt>Gate</dt><dd>PASS on 5b3d17e</dd></div><div><dt>Release window</dt><dd>15:45-20:00 (change freeze 08:30-15:45)</dd></div></dl></section>''', EMPTY)

# 5 Ledger maintenance
art('Ledger', 'Ledger maintenance', 'Tracker data checks (today /ledger-maintenance redirects to Settings)', 'this PC only for actions',
    '''<section class="card" style="margin-top:10px"><h3>Personal ledger health</h3><table class="tbl"><thead><tr><th>Check</th><th>Result</th><th>Action</th></tr></thead><tbody>
      <tr><td>Fills vs Console tradebook (nightly reconcile)</td><td><span class="tag t-act">05 Oct: 1 unmatched</span></td><td>Open in Personal trades → Reconcile</td></tr><tr><td>Legs without a stop recorded</td><td><span class="tag t-act">4 this month</span></td><td>shown as "trade R unknown"; never imputed</td></tr><tr><td>Days without a capture run</td><td><span class="tag t-ok">none</span></td><td>—</td></tr><tr><td>Charges model version</td><td><span class="tag t-ok">costs.yaml 06 Oct 2026</span></td><td>re-check after a rate change</td></tr></tbody></table>
      <p class="note">No row is ever corrected automatically; differences are shown (T-376). Repairs run only on this PC, outside market hours.</p></section>''', EMPTY)


def moved(name, title, route, to, why):
    art(name, title, route + ' has no page today', 'all devices',
        '''<section class="card" style="margin-top:40px;max-width:640px"><h3>This page moved</h3><p style="font-size:14px;margin:0 0 8px">''' + why + '''</p><a class="btn btn-pri" href="#to">Go to ''' + to + '''</a><p class="note">The route redirects there automatically; the old name is removed from the page list (T-394.8).</p></section>''', EMPTY)


moved('Fno', 'F&O (route)', '/fno', 'Market insight', 'F&amp;O analysis lives in Market insight (context first, then questions), and your F&amp;O trades on the desk and in Personal trades.')
moved('Signals', 'Signals (route)', '/signals', 'the desk (Watching → Observed)', 'Observed engine signals are tracked live on the desk (observe-only), and their evidence is in Research lab → Gate evidence.')
moved('Analysis', 'Analysis (route)', '/analysis', 'Live chart', 'Technical analysis of one symbol is the Live chart page, with indicators and level groups.')
moved('Chat', 'Chat (route)', '/chat', 'AIAD (this PC only)', 'Chat lives in the AIAD app. Over the home Wi-Fi it is not reachable (AIAD binds to this PC only), so the phone sees this note instead of a dead link.')

# 10 UX designs
art('UxDesigns', 'UX designs', 'review and approve every design before it is built (T-390)', 'reviews on this PC only',
    '''<div class="grid2" style="margin-top:10px"><sc-for list="{{ds}}" as="d" hint-placeholder-count="4"><div class="card"><h3>{{d.k}}<span class="grow"></span><span class="{{d.tc}}">{{d.s}}</span></h3><b>{{d.t}}</b><div class="note">version {{d.v}} · last change {{d.when}}</div>
      <div class="chips" style="margin-top:8px"><a class="btn" href="#canvas">Open design canvas</a><button type="button" class="btn" onClick="{{d.approve}}">Approve</button><button type="button" class="btn" onClick="{{d.change}}">Request changes</button></div></div></sc-for></div>
    <p class="note">Status uses a shape and a word: Draft · Waiting for your review · Approved · Changes requested · Being built · Built. Comments are required for "Request changes" (4,000 characters). On a phone the cards are read-only.</p>''',
    '''class Component extends DCLogic { constructor(p) { super(p); this.state = { s: {} }; } renderVals() { var self = this, st = this.state;
      var D = [['T-389', 'Orchestrator desk', '3'], ['T-391', 'Personal trades', '2'], ['T-392', 'Market insight', '2'], ['T-393', 'Design system', '1']];
      return { ds: D.map(function (d) { var s = st.s[d[0]] || 'Waiting for your review'; var set = function (v) { return function () { var o = {}; for (var k in st.s) o[k] = st.s[k]; o[d[0]] = v; self.setState({ s: o }); }; };
        return { k: d[0], t: d[1], v: d[2], s: s, when: '08 Oct', tc: 'tag ' + (s === 'Approved' ? 't-ok' : s === 'Changes requested' ? 't-act' : 't-dec'), approve: set('Approved'), change: set('Changes requested') }; }) }; } }''')
