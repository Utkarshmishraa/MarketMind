from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'aiad'
canvas(F, 'AIAD Redesign', STD_BOARDS(1000))
CSS = '''
.anav{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:2px}
.anav .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:8px 8px 2px;font-weight:600}
.anav button{text-align:left;background:transparent;border:0;color:var(--tx);padding:7px 10px;border-radius:6px;cursor:pointer;font-size:13.5px}
.anav button[aria-current="true"]{background:var(--s3);font-weight:600}
.msg{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-top:8px;background:var(--s2)}
.msg.me{background:var(--s1)}
.msg .who{font-size:11.5px;color:var(--dim);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.prov{font-size:10.5px;font-weight:700;letter-spacing:.04em;border-radius:4px;padding:1px 6px}
.prov.local{color:var(--ok);background:var(--okBg)}.prov.cloud{color:var(--act);background:var(--actBg)}
'''
body = '''<div class="page">
  <header class="strip"><b>AIAD</b><span class="pill">local first · explains evidence, never decides</span><span class="pill"><span class="dot"></span>Ollama · qwen3:14b loaded · VRAM 11.2/16 GB</span><span class="pill">cloud CLIs: {{cloudText}}</span><div class="spacer"></div>
    <button type="button" class="pill pill-btn" onClick="{{toggleCloud}}">Preview: {{cloudWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(200px,230px) minmax(0,1fr)">
    <nav class="anav" aria-label="AIAD sections"><sc-for list="{{nav}}" as="n" hint-placeholder-count="10"><sc-if value="{{n.isLbl}}" hint-placeholder-val="{{false}}"><span class="lbl">{{n.l}}</span></sc-if><sc-if value="{{n.isItem}}" hint-placeholder-val="{{true}}"><button type="button" aria-current="{{n.cur}}" onClick="{{n.go}}">{{n.l}}</button></sc-if></sc-for></nav>
    <div class="stack">
      <sc-if value="{{isChat}}" hint-placeholder-val="{{true}}"><section class="card"><h3>Chat <span class="from">local model only · messages are not stored · nothing goes to a cloud provider</span></h3>
        <div class="msg me"><div class="who">You · 11:40</div>What does a short build-up at the ATM call mean?</div>
        <div class="msg"><div class="who">Answered by <span class="prov local">qwen3:14b · LOCAL</span> · 18 tok/s · 3.2 s</div>Price down with open interest up at that strike, compared with the previous session. It is consistent with new call writing; open interest cannot show who traded.</div>
        <div class="chips" style="margin-top:8px"><input class="pill" style="flex:1;border-radius:6px;padding:7px 9px;background:var(--s2)" value="Ask the local model…"></input><button type="button" class="btn btn-pri">Send</button></div></section></sc-if>

      <sc-if value="{{isExplain}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Explain an MIA decision <span class="from">evidence in, explanation out; MIA decides, AIAD never does</span></h3>
        <dl class="kv"><div><dt>Decision</dt><dd>IDEA I-0436 · RELIANCE OCT 1420 CE</dd></div><div><dt>Gate</dt><dd>checks PASS · backtest HOLD (shadow)</dd></div><div><dt>Data quality</dt><dd>Kite 3 s · Insight 4 min (stale)</dd></div></dl>
        <button type="button" class="btn" style="margin-top:8px" onClick="{{explain}}">Explain this decision</button>
        <sc-if value="{{explained}}" hint-placeholder-val="{{false}}"><div class="msg"><div class="who">Answered by <span class="{{provCls}}">{{provText}}</span> · attempts: {{attempts}}</div>The idea met a previous-day-high breakout rule with an acceptable spread. The backtest shows no edge (n 38, -₹21 per lot after costs). Insight context is 4 minutes old and stale. Nothing here is a recommendation.
          <div class="note">Format checks passed (schema, citations present): this is not a factual verification. Missing information: IV percentile (needs 20 sessions).</div></div></sc-if></section></sc-if>

      <sc-if value="{{isReq}}" hint-placeholder-val="{{false}}"><section class="card" style="padding:0"><div class="lanehead"><span>Requests · today</span><span>who answered each one</span></div>
        <table class="tbl"><thead><tr><th>Time</th><th>Client</th><th>Capability</th><th>Answered by</th><th class="n">Seconds</th><th>Attempts</th><th>Status</th></tr></thead><tbody>
          <tr><td class="n">11:41</td><td>MIA</td><td>market/explain</td><td><span class="prov local">qwen3:14b · local</span></td><td class="n">6.1</td><td>1</td><td><span class="tag t-ok">DONE</span></td></tr>
          <tr><td class="n">10:12</td><td>MIA</td><td>market/ask</td><td><span class="prov cloud">claude-cli · cloud (opted in on this PC)</span></td><td class="n">14.8</td><td>qwen3:8b → claude-cli</td><td><span class="tag t-ok">DONE</span></td></tr>
          <tr><td class="n">09:30</td><td>Athena</td><td>knowledge/search</td><td>retrieval only</td><td class="n">0.4</td><td>—</td><td><span class="tag t-ok">DONE</span></td></tr></tbody></table></section></sc-if>

      <sc-if value="{{isModels}}" hint-placeholder-val="{{false}}"><section class="card"><h3>Models and routing</h3><table class="tbl"><thead><tr><th>Model</th><th>Where</th><th>State</th><th>Evidence level</th></tr></thead><tbody>
          <tr><td>qwen3:14b</td><td>local</td><td><span class="tag t-ok">loaded</span></td><td>42 validated runs in "explain" · 3 infra errors</td></tr><tr><td>qwen3:8b</td><td>local</td><td>on disk</td><td>18 runs in "ask"</td></tr><tr><td>claude-cli / codex-cli</td><td>cloud</td><td>{{cloudState}}</td><td>enabled only where AIAD_ANALYSIS_PROVIDERS opts in</td></tr></tbody></table>
        <p class="note">"Evidence level" replaces "TRUSTED FOR CATEGORY": it counts validated runs; it is not a guarantee of correctness.</p></section></sc-if>

      <sc-if value="{{isOther}}" hint-placeholder-val="{{false}}"><section class="card"><h3>{{otherTitle}}</h3><p class="note" style="color:var(--mu);font-size:13px">{{otherText}}</p></section></sc-if>
    </div>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-404</span><span>AI never approves, sizes or executes a trade. Every answer names the model and where it ran.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { sec: 'chat', cloud: false, explained: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var N = [['l', 'Ask'], ['chat', 'Chat (local)'], ['kb', 'Knowledge search'], ['l', 'Market (from MIA)'], ['explain', 'Explain a decision'], ['desk', 'Ask about the desk'], ['an', 'Trade analytics'], ['l', 'Work'], ['repo', 'Repository proposals'], ['l', 'Operations'], ['req', 'Requests'], ['hist', 'Run history'], ['models', 'Models and routing'], ['store', 'Storage and retention']];
    var OTHER = { kb: ['Knowledge search', 'Question, symbol, source type and "as of" time; results show title, date and two cited excerpts with links. Retrieval relevance is not factual confidence.'], desk: ['Ask about the desk', 'Ideas and decisions from MIA with a question box; every answer names its model and where it ran.'], an: ['Trade analytics', 'Closed trades, expectancy with its interval and n, profit factor, drawdown; win rate only beside its n and the break-even rate (R-087). The full view is Personal trades → Performance.'], repo: ['Repository proposals', 'Propose a patch in an attached repository; apply needs a confirm step and writes to the repository. Proposing writes nothing.'], hist: ['Run history', 'Model, category, outcome, speed, tokens, time, peak VRAM, reviewed.'], store: ['Storage and retention', 'Stores, free disk, days until full; retention change previewed before applying.'] };
    var o = OTHER[st.sec];
    return {
      nav: N.map(function (n) { var isL = n[0] === 'l'; return { isLbl: isL, isItem: !isL, l: n[1], cur: st.sec === n[0] ? 'true' : 'false', go: function () { put({ sec: n[0], explained: false }); } }; }),
      isChat: st.sec === 'chat', isExplain: st.sec === 'explain', isReq: st.sec === 'req', isModels: st.sec === 'models', isOther: Boolean(o),
      otherTitle: o ? o[0] : '', otherText: o ? o[1] : '',
      cloudText: st.cloud ? 'opted in on this PC (AIAD_ANALYSIS_PROVIDERS)' : 'off on this PC', cloudWord: st.cloud ? 'cloud opted in' : 'local only', toggleCloud: function () { put({ cloud: !st.cloud, explained: false }); },
      cloudState: st.cloud ? 'available (opted in)' : 'off',
      explain: function () { put({ explained: true }); }, explained: st.explained,
      provCls: st.cloud ? 'prov cloud' : 'prov local', provText: st.cloud ? 'claude-cli · CLOUD (opted in on this PC)' : 'qwen3:14b · LOCAL', attempts: st.cloud ? 'qwen3:14b (timed out) → claude-cli' : 'qwen3:14b'
    };
  }
}'''
write(F, 'Main.dc.html', page('AIAD', body, script, 1440, 1000, CSS))
pbody = '''<div class="app"><header class="ptop"><b>AIAD</b><div class="chips" style="margin-top:6px"><span class="pill">this PC only</span><span class="pill demo">DEMO</span></div></header><div style="padding:16px"><div class="empty"><b>AIAD runs on the desk PC only</b>It binds to this PC for safety, so phones and the home Wi-Fi cannot reach it. Open it on the PC. MarketMind keeps working without it.</div></div><div class="pfoot">DEMO DATA</div></div>'''
write(F, 'Phone.dc.html', page('AIAD phone', pbody, 'class Component extends DCLogic { renderVals() { return {}; } }', 390, 844))
gen_states.write(F, {'title': 'AIAD states', 'h1': 'AIAD: states', 'intro': 'Every answer names its model and where it ran. MIA works unchanged when AIAD is down (R-069).', 'lanes_title': 'An answer',
    'lanes': [['Routing', 'local first', True, [['LOCAL', 'answered by a local model', 'ok'], ['ESCALATED', 'local failed or timed out; cloud CLI opted in on this PC', 'act'], ['REFUSED', 'privacy mode LOCAL_ONLY or no capacity', 'end'], ['FAILED', 'reason shown', 'crit']]]],
    'tiles_title': 'States', 'tiles': [['Backend down', 'UNAVAILABLE', 't-crit', 'AIAD API not answering', 'red', 'The start command is shown; MIA is unaffected.', 'R-069.'], ['No model loaded', 'IDLE', 't-mute', 'Ollama · no model loaded', 'grey', 'The first request loads the routed model.', ''], ['VRAM tight', 'ADMISSION', 't-act', 'needs ~9 GB · 4.8 GB free', 'amber', 'Admission refuses with the numbers.', ''], ['Phone', 'THIS PC ONLY', 't-info', 'not reachable over Wi-Fi', 'blue', 'An explanatory page, not a dead link.', '']]})
t = dict(gen_teaching.PAGES['desk-design'])
t.update({'title': 'AIAD teaching', 'h1': 'AIAD: teaching the user', 'intro': 'AIAD teaches what an AI answer is: an explanation of MIA evidence by a named model, local first, never a decision.',
          'why': {'chip': 'CLOUD', 'chipCls': 'chip t-act', 'text': 'This answer came from claude-cli because the local model timed out and this PC opts in to cloud CLIs (AIAD_ANALYSIS_PROVIDERS). Only evidence was sent, never credentials.'},
          'tour': [['Strip', 'Model loaded, VRAM and whether cloud CLIs are allowed on this PC.'], ['Answers', 'Every answer names the model and LOCAL or CLOUD.'], ['Explain', 'Explains an MIA decision from its evidence; never changes it.'], ['Requests', 'Who answered each request and the attempt path.']]})
gen_teaching.write(F, t)
