"""T-404 AIAD canvas (Main, Phone, States, Teaching). Revised 8 Oct 2026 for docs/reviews/2026-10/ux-T-404-review.md.
Run from this folder: python aiad_pages.py. Writes ../aiad/project/*. All figures are DEMO data.
The provider orders shown are the forms AIAD_ANALYSIS_PROVIDERS accepts (aiad/providers/cli_agents.py provider_order:
default "local" = cloud off); the canvas lets the reviewer preview three machines, the build shows the real one read-only."""
import os

import ds_build
import gen_teaching
import gen_states
from ds_build import page, write, canvas, STD_BOARDS

_CANVASES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ds_build.ROOT = gen_teaching.ROOT = gen_states.ROOT = _CANVASES   # write into canvases/<folder>/project

F = 'aiad'
canvas(F, 'AIAD Redesign', STD_BOARDS(1250))
CSS = '''
.anav{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:2px}
.anav .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:8px 8px 2px;font-weight:600}
.anav button{text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer;font-size:13.5px;min-height:32px}
.anav button[aria-current="true"]{background:var(--s3);font-weight:600;box-shadow:inset 3px 0 0 var(--dec)}
.msg{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-top:8px;background:var(--s2)}
.msg.me{background:var(--s1)}
.ahead{font-size:11.5px;color:var(--mu);display:flex;gap:4px 10px;flex-wrap:wrap;align-items:center;border-bottom:1px solid var(--line);padding-bottom:5px;margin-bottom:6px;font-family:"IBM Plex Mono",monospace}
.prov{font-size:10.5px;font-weight:700;letter-spacing:.04em;border-radius:4px;padding:1px 6px;font-family:"IBM Plex Sans",sans-serif}
.prov.local{color:var(--ok);background:var(--okBg)}.prov.cloud{color:var(--act);background:var(--actBg)}
.statusline{font-size:12.5px;border:1px solid var(--line2);border-radius:6px;padding:6px 10px;margin-top:8px;background:var(--s1)}
.composer{display:flex;gap:8px;margin-top:8px;align-items:center}
.composer input{flex:1;background:var(--s2);border-radius:6px;padding:7px 9px;min-height:36px}
details.ev summary{cursor:pointer;font-size:12px;color:var(--mu);margin-top:6px}
details.ev pre{white-space:pre-wrap;font-size:11.5px;background:var(--s1);border:1px solid var(--line);border-radius:6px;padding:6px 8px;margin:4px 0 0}
'''
HEADER = '''<div class="ahead"><span class="{{a.pc}}">{{a.model}} · {{a.where}}</span><span>machine {{a.machine}}</span><span>answered {{a.at}}</span><span>evidence as of {{a.ev}}</span><span>data quality {{a.dq}}</span><span>attempts {{a.path}}</span></div>'''
EVSENT = '''<details class="ev"><summary>Evidence sent ({{a.evn}})</summary><pre>{{a.evtext}}</pre></details>'''

body = '''<div class="page">
  <header class="strip"><b>AIAD</b><span class="{{orderCls}}">order: {{orderText}}</span><span class="pill"><span class="dot"></span>machine RTX5070TI-PC · GPU RTX 5070 Ti · VRAM 11.2 of 16.0 GB (total read from the GPU)</span><span class="pill">{{resident}}</span>
    <sc-if value="{{shadow}}" hint-placeholder-val="{{false}}"><span class="pill" style="color:var(--act)">local shadow running</span></sc-if><span class="pill">explains evidence, never decides</span><div class="spacer"></div><span class="pill demo">DEMO DATA</span></header>
  <div class="chips" style="margin-top:6px"><span class="note" style="margin:0">Prototype only (the build shows the real state read-only, never a switch):</span><sc-for list="{{machines}}" as="m" hint-placeholder-count="3"><button type="button" class="chip" aria-pressed="{{m.p}}" onClick="{{m.pick}}">{{m.l}}</button></sc-for><button type="button" class="chip" aria-pressed="{{coldP}}" onClick="{{toggleCold}}">no model loaded</button><button type="button" class="chip" aria-pressed="{{shadowP}}" onClick="{{toggleShadow}}">shadow run active</button></div>
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(200px,230px) minmax(0,1fr)">
    <nav class="anav" aria-label="AIAD sections"><sc-for list="{{nav}}" as="n" hint-placeholder-count="14"><sc-if value="{{n.isLbl}}" hint-placeholder-val="{{false}}"><span class="lbl">{{n.l}}</span></sc-if><sc-if value="{{n.isItem}}" hint-placeholder-val="{{true}}"><button type="button" aria-current="{{n.cur}}" onClick="{{n.go}}">{{n.l}}</button></sc-if></sc-for></nav>
    <div class="stack">
      <sc-if value="{{isChat}}" hint-placeholder-val="{{true}}"><section class="card"><h3>Chat <span class="from">local model only, whatever the order · messages are not stored · nothing goes to a cloud provider</span></h3>
        <div role="log" aria-label="Conversation"><div class="msg me"><div class="ahead">You · 11:40</div>What does a short build-up at the ATM call mean?</div>
        <div class="msg" aria-busy="{{busy}}"><div class="ahead"><span class="prov local">qwen3:14b · LOCAL</span><span>machine RTX5070TI-PC</span><span>{{chatAt}}</span><span>evidence: none (general question)</span></div>Price down with open interest up at that strike, compared with the previous session. It is consistent with new call writing; open interest cannot show who traded.{{streamTail}}</div></div>
        <p class="sr" role="status">{{announce}}</p>
        <sc-if value="{{streaming}}" hint-placeholder-val="{{false}}"><div class="statusline">Streaming… the reply is marked busy and is read out once when complete. <b>Esc</b> or Stop ends it; focus stays in the box.</div></sc-if>
        <sc-if value="{{done}}" hint-placeholder-val="{{true}}"><div class="statusline">Announced once: "{{announce}}"</div></sc-if>
        <div class="composer"><input placeholder="Ask the local model…" aria-label="Message"></input><sc-if value="{{streaming}}" hint-placeholder-val="{{false}}"><button type="button" class="btn btn-neg" onClick="{{stop}}">Stop (Esc)</button></sc-if><sc-if value="{{done}}" hint-placeholder-val="{{true}}"><button type="button" class="btn btn-pri" onClick="{{send}}">Send</button></sc-if></div></section></sc-if>

      <sc-if value="{{isExplain}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Explain an MIA decision <span class="from">evidence in, explanation out; MIA decides, AIAD never does · stored in Requests for the retention window</span></h3>
        <dl class="kv"><div><dt>Decision</dt><dd>IDEA I-0436 · RELIANCE OCT 1420 CE</dd></div><div><dt>Gate</dt><dd>checks PASS · backtest HOLD (shadow)</dd></div><div><dt>Data quality</dt><dd>STALE: Insight snapshot 4 min old (limit 2 min)</dd></div><div><dt>Evidence as of</dt><dd>11:36:12 IST (oldest item)</dd></div></dl>
        <button type="button" class="btn" style="margin-top:8px" onClick="{{explain}}">Explain this decision</button>
        <sc-if value="{{askCloud}}" hint-placeholder-val="{{false}}"><div class="banner warn" role="alertdialog" aria-label="Send to cloud?"><strong>ASK BEFORE CLOUD</strong><span class="grow">qwen3:14b failed format checks (missing citation). Next in the order: claude-cli (cloud). Will send: 7 evidence items, 4.1 KB of MIA evidence; keys redacted by name; no credentials or account data.</span><button type="button" class="btn btn-pri" onClick="{{sendCloud}}">Send to claude-cli</button><button type="button" class="btn" onClick="{{keepLocal}}">Keep local only</button></div></sc-if>
        <sc-if value="{{statusOn}}" hint-placeholder-val="{{false}}"><p class="statusline" role="status">{{statusText}}</p></sc-if>
        <sc-if value="{{explained}}" hint-placeholder-val="{{false}}"><div class="msg">''' + HEADER + '''The idea met a previous-day-high breakout rule with an acceptable spread. The backtest shows no edge (n 38, -₹21 per lot after costs). The Insight context is stale (4 min). Nothing here is a recommendation.
          <div class="note">Format checks passed (schema, citations present): this is not a factual verification. Missing information: IV percentile (needs 20 sessions).</div>''' + EVSENT + '''<div class="chips" style="margin-top:6px"><button type="button" class="btn">Copy (with this header)</button></div></div></sc-if></section></sc-if>

      <sc-if value="{{isDesk}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Ask about the desk <span class="from">stored in Requests for the retention window</span></h3>
        <div class="chips"><div class="seg" role="group" aria-label="Data source"><sc-for list="{{deskModes}}" as="m" hint-placeholder-count="2"><button type="button" aria-pressed="{{m.p}}" onClick="{{m.pick}}">{{m.l}}</button></sc-for></div><span class="pill">{{deskDate}}</span></div>
        <sc-if value="{{replay}}" hint-placeholder-val="{{false}}"><div class="banner test"><strong>TEST · REPLAY</strong><span class="grow">Replayed session data, not live. Answers are labelled TEST.</span></div></sc-if>
        <p class="note">Ideas and decisions from MIA (Kite age counts up between polls: 7 s), a question box, and every answer with the fixed header. Links from MIA keep working: ?tab=market&amp;idea=…, &amp;decision=…, ?mode=replay.</p></section></sc-if>

      <sc-if value="{{isAn}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Trade analytics <span class="tag t-mute">paper (SHADOW) trades</span></h3><dl class="kv"><div><dt>Closed paper trades</dt><dd>n 46</dd></div><div><dt>Expectancy</dt><dd>-0.08 R (interval -0.31 to +0.15)</dd></div><div><dt>Win rate</dt><dd>41% · n 46 · break-even 38%</dd></div><div><dt>Max drawdown</dt><dd>-4.2 R</dd></div></dl>
        <p class="note">These are MIA's paper (SHADOW) trades, not your fills; your own results are in Personal trades → Performance. Expectancy in R, never points (points mix instruments).</p></section></sc-if>

      <sc-if value="{{isKb}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Knowledge search <span class="from">?tab=knowledge&amp;symbol= links from MIA keep working</span></h3><p class="note" style="color:var(--mu);font-size:13px">Question, symbol, source type and "as of" time; results show title, date and two cited excerpts with links. Retrieval relevance is how close the text is to the question, not factual confidence.</p></section></sc-if>

      <sc-if value="{{isRepo}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Repository proposals</h3><p class="note" style="color:var(--mu);font-size:13px;margin:0 0 8px">Propose a patch in an attached repository. Proposing writes nothing. Apply writes to the repository (it can include mia/config).</p><button type="button" class="btn btn-off" aria-disabled="true">Apply: disabled during the change freeze 08:30-15:45 IST</button></section></sc-if>

      <sc-if value="{{isReq}}" hint-placeholder-val="{{false}}"><section class="card" style="padding:0"><div class="lanehead"><span>Requests · today</span><span>Explain and Ask are kept for the retention window; Chat is not stored</span></div>
        <table class="tbl"><thead><tr><th>Time</th><th>Client</th><th>Capability</th><th>Answered by</th><th>Evidence as of</th><th>Data quality</th><th class="n">Seconds</th><th>Attempt path</th><th>Status</th></tr></thead><tbody>
          <tr><td class="n">11:41</td><td>MIA</td><td>market/explain</td><td><span class="prov local">qwen3:14b · local</span></td><td class="n">11:36</td><td>STALE (Insight 4 min)</td><td class="n">6.1</td><td>qwen3:14b</td><td><span class="tag t-ok">DONE</span></td></tr>
          <tr><td class="n">10:12</td><td>MIA</td><td>market/ask</td><td><span class="prov cloud">claude-cli · cloud</span></td><td class="n">10:11</td><td>OK</td><td class="n">14.8</td><td>qwen3:8b FORMAT_FAILED → asked → claude-cli</td><td><span class="tag t-ok">DONE</span></td></tr>
          <tr><td class="n">09:30</td><td>Athena</td><td>knowledge/search</td><td>retrieval only</td><td class="n">09:30</td><td>—</td><td class="n">0.4</td><td>—</td><td><span class="tag t-ok">DONE</span></td></tr></tbody></table>
        <div style="padding:8px 12px"><b style="font-size:13px">Detail · 10:12 market/ask</b>
          <div class="ahead" style="margin-top:6px"><span class="prov cloud">claude-cli · CLOUD</span><span>machine RTX5070TI-PC</span><span>answered 10:12</span><span>evidence as of 10:11</span><span>data quality OK</span><span>attempts qwen3:8b (FORMAT_FAILED) → claude-cli</span></div>
          <details class="ev" open><summary>Evidence sent (5 items, 3.2 KB; keys redacted by name)</summary><pre>idea I-0431 · gate verdicts · last 30 bars · option chain ATM ±2 · spread</pre></details></div></section></sc-if>

      <sc-if value="{{isHist}}" hint-placeholder-val="{{false}}"><section class="card" style="padding:0"><div class="lanehead"><span>Run history</span><span>local runs only today; the Where column is added (proposed)</span></div><table class="tbl"><thead><tr><th>When</th><th>Model</th><th>Where</th><th>Category</th><th>Outcome</th><th class="n">Speed</th><th class="n">Tokens</th><th class="n">Time</th><th class="n">Peak VRAM</th><th>Reviewed</th></tr></thead><tbody>
          <tr><td class="n">11:41</td><td>qwen3:14b</td><td><span class="prov local">LOCAL</span></td><td>explain</td><td>format checks passed</td><td class="n">18 tok/s</td><td class="n">612</td><td class="n">6.1 s</td><td class="n">10.9 GB</td><td>no</td></tr>
          <tr><td class="n">10:12</td><td>qwen3:8b</td><td><span class="prov local">LOCAL</span></td><td>ask</td><td>FORMAT_FAILED</td><td class="n">31 tok/s</td><td class="n">402</td><td class="n">4.0 s</td><td class="n">6.8 GB</td><td>no</td></tr></tbody></table></section></sc-if>

      <sc-if value="{{isModels}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Models and routing <span class="from">read-only; routing lives in the backend</span></h3>
        <dl class="kv"><div><dt>Provider order (this PC)</dt><dd>{{orderText}}</dd></div><div><dt>UI requests</dt><dd>ASK_BEFORE_CLOUD (default)</dd></div><div><dt>RAM</dt><dd>21.4 of 31.8 GB</dd></div><div><dt>CPU</dt><dd>model as reported by the machine · load 18%</dd></div><div><dt>Inference</dt><dd>Ollama on Windows (served to WSL): see the note in RTX5070TI_SETUP.md</dd></div></dl>
        <table class="tbl" style="margin-top:8px"><thead><tr><th>Model</th><th>Where</th><th>State</th><th>Format-checked runs</th><th class="n">Pass</th><th class="n">Reviewed</th><th class="n">Infra errors</th></tr></thead><tbody>
          <tr><td>qwen3:14b</td><td>local</td><td><span class="tag t-ok">kept loaded in session</span></td><td>42 in explain</td><td class="n">88%</td><td class="n">9</td><td class="n">3</td></tr><tr><td>qwen3:8b</td><td>local</td><td>on disk</td><td>18 in ask</td><td class="n">72%</td><td class="n">4</td><td class="n">0</td></tr><tr><td>claude-cli / codex-cli</td><td>cloud</td><td>{{cloudState}}</td><td>—</td><td class="n">—</td><td class="n">—</td><td class="n">—</td></tr></tbody></table>
        <h3 style="margin-top:12px">Admission per context size <span class="from">needs vs free VRAM; refusals show the numbers</span></h3><table class="tbl"><thead><tr><th>Model</th><th class="n">4,096 ctx</th><th class="n">8,192 ctx</th><th class="n">16,384 ctx</th></tr></thead><tbody><tr><td>qwen3:14b</td><td class="n">fits · 9.6 GB</td><td class="n">fits · 10.4 GB</td><td class="n">refused · needs 12.1 GB, 4.8 free</td></tr><tr><td>qwen3:8b</td><td class="n">fits · 5.9 GB</td><td class="n">fits · 6.4 GB</td><td class="n">fits · 7.5 GB</td></tr></tbody></table>
        <h3 style="margin-top:12px">Routing explorer (read-only)</h3><p class="note" style="margin:0">Pick a capability, privacy (default ASK_BEFORE_CLOUD) and context size; the page shows the route the backend would take. It changes nothing.</p>
        <h3 style="margin-top:12px">Applications</h3><table class="tbl"><thead><tr><th>Application</th><th>State</th><th>Allowed capabilities</th><th>Last used</th><th class="n">Requests (7 days)</th></tr></thead><tbody><tr><td>MIA</td><td>active</td><td>market/explain, market/ask, knowledge/search</td><td>11:41</td><td class="n">212</td></tr></tbody></table>
        <div class="banner warn"><strong>WARNING</strong><span class="grow">Disk for the evidence store: 41 days until full at the current rate.</span></div></section></sc-if>

      <sc-if value="{{isStore}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Storage and retention</h3><p class="note" style="color:var(--mu);font-size:13px">Stores, free disk, days until full; a retention change is previewed before it is applied. Polls pause while the tab is hidden (status 10 s, Requests 15 s, Admission 15 s, Storage 60 s).</p></section></sc-if>
    </div>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-404 (revised after the 8 Oct review)</span><span>AI never approves, sizes or executes a trade. Every answer names the model, where it ran, its evidence time and data quality.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { sec: 'explain', m: 'local', step: 0, cold: false, shadow: false, stream: false, replay: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var ORD = { local: ['local', 'local only (cloud off on this PC)'], lc: ['local,claude,codex', 'local → claude → codex'], cf: ['claude,codex,local', 'CLOUD FIRST on this PC: claude → codex → local'] };
    var cloudOn = st.m !== 'local', cloudFirst = st.m === 'cf';
    var N = [['l', 'Ask'], ['chat', 'Chat (local)'], ['kb', 'Knowledge search'], ['l', 'Market (from MIA)'], ['explain', 'Explain a decision'], ['desk', 'Ask about the desk'], ['an', 'Trade analytics (paper)'], ['l', 'Work'], ['repo', 'Repository proposals'], ['l', 'Operations'], ['req', 'Requests'], ['hist', 'Run history'], ['models', 'Models and routing'], ['store', 'Storage and retention']];
    // Explain flow: 0 idle -> local attempt; cloud on -> 1 format failed, ask; 2 sent; 3 kept local; local only -> 4 answered locally
    var s = st.step, cloudAns = s === 2 || (cloudFirst && s === 4);
    var a = cloudAns ? { pc: 'prov cloud', model: 'claude-cli', where: 'CLOUD', path: cloudFirst ? 'claude-cli' : 'qwen3:14b (FORMAT_FAILED) → asked → claude-cli' } : { pc: 'prov local', model: 'qwen3:14b', where: 'LOCAL', path: s === 3 ? 'qwen3:14b (FORMAT_FAILED, shown with that label) → kept local' : 'qwen3:14b' };
    a.machine = 'RTX5070TI-PC'; a.at = '11:42'; a.ev = '11:36 (oldest item)'; a.dq = 'STALE: Insight 4 min'; a.evn = cloudAns ? '7 items, 4.1 KB, keys redacted by name' : '7 items (stayed on this PC)';
    a.evtext = 'decision I-0436 · gate verdicts (6) · last 30 bars RELIANCE · option chain ATM ±2 · spread 0.33% · backtest n 38 · Insight context (4 min old)';
    return {
      orderText: ORD[st.m][1], orderCls: 'pill' + (cloudFirst ? ' t-act' : ''),
      resident: st.cold ? 'no model loaded · loading qwen3:14b · last cold load 14 s (measured)' : 'qwen3:14b kept loaded in session',
      shadow: st.shadow, shadowP: st.shadow ? 'true' : 'false', toggleShadow: function () { put({ shadow: !st.shadow }); },
      coldP: st.cold ? 'true' : 'false', toggleCold: function () { put({ cold: !st.cold }); },
      machines: [['local', 'PC: local'], ['lc', 'PC: local,claude,codex'], ['cf', 'PC: claude,codex,local']].map(function (m) { return { l: m[1], p: st.m === m[0] ? 'true' : 'false', pick: function () { put({ m: m[0], step: 0 }); } }; }),
      nav: N.map(function (n) { var isL = n[0] === 'l'; return { isLbl: isL, isItem: !isL, l: n[1], cur: st.sec === n[0] ? 'true' : 'false', go: function () { put({ sec: n[0], step: 0 }); } }; }),
      isChat: st.sec === 'chat', isExplain: st.sec === 'explain', isReq: st.sec === 'req', isModels: st.sec === 'models', isDesk: st.sec === 'desk', isAn: st.sec === 'an', isKb: st.sec === 'kb', isRepo: st.sec === 'repo', isHist: st.sec === 'hist', isStore: st.sec === 'store',
      cloudState: cloudOn ? 'available (opted in on this PC)' : 'off on this PC',
      busy: st.stream ? 'true' : 'false', streaming: st.stream, done: !st.stream, streamTail: st.stream ? ' …' : '', chatAt: st.stream ? 'streaming' : 'answered 11:40 · 3.2 s',
      announce: 'Answer complete · qwen3:14b · local · 3.2 s', send: function () { put({ stream: true }); }, stop: function () { put({ stream: false }); },
      explain: function () { put({ step: cloudFirst ? 4 : cloudOn ? 1 : 4 }); }, askCloud: s === 1, explained: s >= 2,
      sendCloud: function () { put({ step: 2 }); }, keepLocal: function () { put({ step: 3 }); },
      statusOn: s >= 1, statusText: cloudFirst && s === 4 ? 'Order is cloud first on this PC: evidence sent to claude-cli (cloud) without a local attempt. Shown before the send in the build (ASK_BEFORE_CLOUD).' : s === 1 ? 'qwen3:14b failed format checks → asking before sending evidence to claude-cli (cloud)' : s === 2 ? 'qwen3:14b failed format checks → sent evidence to claude-cli (cloud)' : s === 3 ? 'Kept local: the qwen3:14b answer is shown with its format-check failure.' : 'Answered locally by qwen3:14b.',
      a: a,
      deskModes: [['live', 'Live'], ['replay', 'Replay (TEST)']].map(function (m) { return { l: m[1], p: (st.replay ? 'replay' : 'live') === m[0] ? 'true' : 'false', pick: function () { put({ replay: m[0] === 'replay' }); } }; }),
      replay: st.replay, deskDate: st.replay ? 'session Fri 03 Oct 2026 (replay)' : 'session Thu 08 Oct 2026 · on a holiday: "latest session <date>"'
    };
  }
}'''
write(F, 'Main.dc.html', page('AIAD', body, script, 1440, 1250, CSS))

# Phone: rendered by MIA's Athena client for LAN hosts (AIAD binds 127.0.0.1 and cannot serve it). No provider state.
pbody = '''<div class="app"><header class="ptop"><b>AI (AIAD)</b><div class="chips" style="margin-top:6px"><span class="pill">served by MarketMind</span><span class="pill demo">DEMO</span></div></header><div style="padding:16px"><div class="empty"><b>AIAD runs on the desk PC only</b>It binds to the PC for safety, so phones and the home Wi-Fi cannot reach it. Open it on the PC. MarketMind keeps working without it.</div><p class="note">This page is rendered by MarketMind (MIA) for any LAN host, instead of a link to :3100 that would be refused. It shows no provider, model or GPU state.</p></div><div class="pfoot">DEMO DATA</div></div>'''
write(F, 'Phone.dc.html', page('AIAD phone', pbody, 'class Component extends DCLogic { renderVals() { return {}; } }', 390, 844, CSS))

gen_states.write(F, {'title': 'AIAD states', 'h1': 'AIAD: states', 'intro': 'Every answer names its model, where it ran, the time of its evidence and the data quality. The provider order is printed from this PC\'s configuration; a cloud send is announced and, for UI requests, asked first. MIA works unchanged when AIAD is down (R-069).', 'lanes_title': 'An answer',
    'lanes': [['Routing', 'order from AIAD_ANALYSIS_PROVIDERS (default "local")', True, [['LOCAL', 'answered by a local model', 'ok'], ['ASK', 'local failed: "send evidence to claude-cli?" with what will be sent', 'dec'], ['CLOUD', 'you said yes; announced in the status line', 'act'], ['CLOUD FIRST', 'this PC\'s order starts with a cloud CLI; shown in amber on the strip', 'act'], ['REFUSED', 'privacy LOCAL_ONLY, you said no, or admission refused', 'end'], ['FAILED', 'reason and attempt path shown', 'crit']]],
              ['Streaming (Chat)', 'one announcement at the end', True, [['STREAMING', 'aria-busy on the message; Stop and Esc', 'dec'], ['COMPLETE', '"Answer complete · model · where · seconds"', 'ok'], ['STOPPED', 'partial answer kept, labelled stopped', 'end']]]],
    'tiles_title': 'States', 'tiles': [
        ['Backend down', 'UNAVAILABLE', 't-crit', 'AIAD API not answering', 'red', 'The start command is shown; MIA is unaffected.', 'R-069.'],
        ['No model loaded', 'LOADING', 't-mute', 'loading qwen3:14b · last cold load 14 s (measured)', 'grey', 'With no measurement yet: "cold load time UNAVAILABLE".', 'warm.py keeps the model loaded in session.'],
        ['Local shadow run', 'SHADOW', 't-act', 'local shadow running · GPU busy', 'amber', 'Chip on the strip while a shadow run uses the GPU.', 'runner.py shadow run.'],
        ['Cloud first', 'CLOUD FIRST', 't-act', 'order: claude → codex → local', 'amber', 'Printed from provider_order(); never "local first" as fixed text.', 'cli_agents.py provider_order().'],
        ['VRAM tight', 'ADMISSION', 't-act', 'needs 12.1 GB · 4.8 GB free', 'amber', 'Admission refuses with the numbers; total VRAM is read from the GPU, never typed.', ''],
        ['Data stale', 'STALE', 't-act', 'data quality STALE: Insight 4 min (limit 2 min)', 'amber', 'Data-quality reasons (STALE, CONFLICT, NON_LIVE) in every answer header.', ''],
        ['Replay', 'TEST', 't-act', 'Ask about the desk · Replay · session 03 Oct', 'amber', 'Replay data labelled TEST on the desk and in every answer.', ''],
        ['Phone', 'THIS PC ONLY', 't-info', 'served by MarketMind for LAN hosts', 'blue', 'An explanatory page, not a dead link; no provider state.', 'Proposed MIA ticket.']]})

gen_teaching.write(F, {
    'title': 'AIAD teaching', 'h1': 'AIAD: teaching the user',
    'intro': 'AIAD teaches what an AI answer is: an explanation of MIA evidence by a named model, on this PC or in the cloud, with the time of its evidence and its data quality. Never a decision, never a verification.',
    'why': {'chip': 'CLOUD', 'chipCls': 'chip t-act', 'text': 'This answer came from claude-cli because qwen3:14b failed its format checks, this PC opts in to cloud CLIs (AIAD_ANALYSIS_PROVIDERS), and you said yes when asked. Seven evidence items were sent, keys redacted by name; never credentials.'},
    'gl0': {'pre': 'Format checks', 'term': 'passed', 'post': '· not a factual verification', 'plain': 'The answer has the required structure and cites its evidence. Nobody checked that what it says is true.', 'source': 'AIAD validation (schema, citations)'},
    'review': [['Answers today', '14 local · 1 cloud (you approved)'], ['Cloud sends without asking', '0', 'ok'], ['Answers with stale evidence', '3 (labelled)'], ['Format-check failures', '2 (qwen3:8b)'], ['To learn', 'Read the data quality before the answer; a stale input makes an old explanation.']],
    'cmp': {'title': 'Answer header', 'rows': [['Answered by', 'qwen3:14b · LOCAL · RTX5070TI-PC'], ['Evidence as of', '11:36 (oldest item)'], ['Data quality', 'STALE: Insight 4 min']],
            'learn': 'The header is the same on every answer, in Requests, in Run history and in anything you copy: who answered, where, when, from evidence how old, of what quality.',
            'look': 'where it ran and the data quality first; then the answer.'},
    'glossary': [
        ['Local vs cloud', 'Local = a model on this PC (Ollama). Cloud = the Claude or Codex command-line tool, run with your own subscription.', 'Every answer says LOCAL or CLOUD in words. Chat is always local.', 'cli_agents.py; CLAUDE.md AI rules'],
        ['Provider order', 'The order AIAD tries providers on this PC, from AIAD_ANALYSIS_PROVIDERS.', 'Printed on the strip; "local" (default) means cloud is off. Cloud first is shown in amber.', 'cli_agents.py provider_order()'],
        ['Ask before cloud', 'Before evidence leaves this PC you are asked, with what would be sent.', 'The default for UI requests; "Keep local only" shows the local answer with its failure.', 'Overview.tsx privacy ASK_BEFORE_CLOUD'],
        ['Evidence sent', 'The MIA facts given to the model (decision, gate verdicts, bars, chain).', 'Previewed before a cloud send; listed under every answer and in Requests. Keys are redacted by name; credentials never.', '01-architecture.md S9'],
        ['Format checks vs verification', 'Format checks test structure and citations. Verification would test the facts.', 'AIAD does format checks only, and says so on every answer.', 'AIAD validation'],
        ['Evidence level', 'How many format-checked runs a model has in a category, their pass % and how many you reviewed.', 'Not a guarantee of correctness; replaces "trusted".', 'Overview.tsx Evidence and trust'],
        ['Retrieval relevance', 'How close a found text is to your question.', 'Not confidence that the text is true.', 'Knowledge search'],
        ['Data quality', 'Whether the evidence was fresh, consistent and live: STALE, CONFLICT, NON_LIVE with reasons.', 'In every answer header; a stale input is named, not hidden.', 'MIA evidence data-quality badge'],
    ],
    'tour': [['Strip', 'Provider order on this PC, machine, GPU, the resident model, and a chip when a shadow run is using the GPU.'], ['Answer header', 'Model, LOCAL or CLOUD, machine, answer time, evidence time, data quality and the attempt path.'],
             ['Before a cloud send', 'You are asked, with the number and size of the evidence items; nothing leaves without it.'], ['Explain', 'Explains an MIA decision from its evidence; never changes it.'], ['Requests and history', 'Who answered each request, what was sent, and where each run ran.']]})
