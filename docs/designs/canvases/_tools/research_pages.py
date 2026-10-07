from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'research-lab'
canvas(F, 'Research Lab Redesign', STD_BOARDS(1000))
CSS = '''
.form{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px}
.form label{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--mu)}
.form input,.form select{background:var(--s2);border:1px solid var(--line);color:var(--tx);border-radius:6px;padding:6px 8px}
.verdict{border:1px solid var(--actL);background:var(--actBg);color:var(--act);border-radius:8px;padding:10px 12px;font-size:13.5px}
.verdict b{display:block;font-size:14.5px}
'''
body = '''<div class="page">
  <header class="strip"><span class="pill">Backtests on recorded history · nothing here approves a trade</span><div class="spacer"></div>
    <div class="seg" role="group" aria-label="View"><sc-for list="{{views}}" as="v" hint-placeholder-count="3"><button type="button" aria-pressed="{{v.p}}" onClick="{{v.pick}}">{{v.l}}</button></sc-for></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <sc-if value="{{isRun}}" hint-placeholder-val="{{true}}">
  <div class="split" style="margin-top:10px;grid-template-columns:minmax(0,5fr) minmax(0,7fr)">
    <div class="stack">
      <section class="card"><h3>Run a backtest</h3>
        <div class="form"><label>Symbol<input value="RELIANCE"></input></label><label>Strategy<select><option>PDH breakout (staged)</option><option>44-EMA pullback</option><option>ORB</option></select></label><label>From<input type="date" value="2024-10-01"></input></label><label>To<input type="date" value="2026-09-30"></input></label><label>Candles<select><option>daily (this engine)</option></select></label><label>Costs<select><option>costs.yaml as of 06 Oct 2026</option></select></label></div>
        <details style="margin-top:8px"><summary class="note">Advanced: configuration JSON (horizon_days, signal_params)</summary><pre class="note">{ "horizon_days": 1 }</pre></details>
        <div class="chips" style="margin-top:8px"><button type="button" class="btn btn-pri" onClick="{{run}}">Run backtest</button><span class="note">Inspect sample and costs before the result. A run never approves a trade.</span></div></section>
      <section class="card"><h3>Saved runs <span class="from">newest first · compare two</span></h3>
        <table class="tbl"><thead><tr><th>Run</th><th>Symbol · strategy</th><th class="n">n</th><th class="n">Net/trade</th><th>Verdict</th></tr></thead><tbody><sc-for list="{{runs}}" as="r" hint-placeholder-count="4"><tr class="{{r.cls}}"><td><button type="button" class="term" style="border:0" onClick="{{r.open}}">{{r.id}}</button></td><td>{{r.s}}</td><td class="n">{{r.n}}</td><td class="n">{{r.e}}</td><td><span class="{{r.vc}}">{{r.v}}</span></td></tr></sc-for></tbody></table></section>
    </div>
    <section class="card" aria-label="Result"><h3>Result · {{res.title}}</h3>
      <div class="verdict"><b>{{res.verdict}}</b>{{res.verdictNote}}</div>
      <h3 style="margin-top:12px">1 · Sample</h3><dl class="kv"><sc-for list="{{res.sample}}" as="x" hint-placeholder-count="4"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl>
      <h3 style="margin-top:12px">2 · After costs (the headline)</h3><dl class="kv"><sc-for list="{{res.net}}" as="x" hint-placeholder-count="4"><div><dt>{{x.k}}</dt><dd class="{{x.c}}">{{x.v}}</dd></div></sc-for></dl>
      <h3 style="margin-top:12px">3 · Shape</h3><dl class="kv"><sc-for list="{{res.shape}}" as="x" hint-placeholder-count="4"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl>
      <sc-if value="{{learn}}" hint-placeholder-val="{{false}}"><p class="learnline">Read the sample first, then the after-cost expectancy and its interval. A win rate means little alone: compare it with the break-even hit rate for the same reward:risk.</p></sc-if>
      <div class="ondemand" style="margin-top:10px"><span>Equity curve and trade list, on request.</span><button type="button" class="btn" onClick="{{openChart}}">Open equity chart</button></div>
      <details style="margin-top:8px"><summary class="note">Full result and run settings (JSON)</summary><pre class="note">{ ... }</pre></details></section>
  </div>
  </sc-if>
  <sc-if value="{{isGate}}" hint-placeholder-val="{{false}}">
    <section class="card" style="margin-top:10px"><h3>Backtest gate evidence <span class="from">read-only · risk.yaml backtest_gate (mode shadow) · cache from the nightly backtest_run</span></h3>
      <table class="tbl"><thead><tr><th>Family · layer</th><th>Regime cell</th><th class="n">n (dev)</th><th class="n">T1 rate vs break-even</th><th class="n">Expectancy/lot (interval)</th><th>Verdict</th></tr></thead>
        <tbody><tr><td>Staged option · MODELLED 5m</td><td>low VIX · trend</td><td class="n">41</td><td class="n">39% vs 41%</td><td class="n">-₹38 (-₹160 to +₹70)</td><td><span class="tag t-act">HOLD · negative</span></td></tr><tr><td>ORB option · MODELLED 5m</td><td>low VIX · range</td><td class="n">63</td><td class="n">43% vs 42%</td><td class="n">+₹12 (-₹95 to +₹110)</td><td><span class="tag t-act">HOLD · CI low &lt; 0</span></td></tr><tr><td>PDL breakdown (stock option)</td><td>any</td><td class="n">9</td><td class="n">—</td><td class="n">—</td><td><span class="tag t-act">HOLD · n &lt; 30</span></td></tr></tbody></table>
      <p class="note">Shadow mode: verdicts are shown on cards and hold nothing. Every threshold is UNCALIBRATED (risk.yaml); changes go through T-187 and you.</p></section>
  </sc-if>
  <sc-if value="{{isKb}}" hint-placeholder-val="{{false}}">
    <section class="card" style="margin-top:10px"><h3>Knowledge (managed by AIAD)</h3><p class="note" style="color:var(--mu);font-size:13px">MarketMind publishes session bundles, outcomes and notes to AIAD for search. Evidence search and AI questions live in AIAD (this PC only).</p>
      <div class="chips"><button type="button" class="btn" onClick="{{publish}}">Publish MIA data to AIAD now</button><a class="btn" href="#aiad">Open AIAD Knowledge</a></div><p class="note">{{pubText}}</p></section>
  </sc-if>
  <sc-if value="{{chart}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Equity chart"><h3 style="margin:0">Equity after costs · {{res.title}}</h3><svg viewBox="0 0 640 220" role="img" aria-label="Equity line (DEMO)"><rect x="0" y="0" width="640" height="220" rx="4" style="fill:var(--plot)"></rect><polyline points="8,110 80,118 150,104 220,130 290,126 360,140 430,128 500,146 570,138 632,150" fill="none" style="stroke:var(--down)" stroke-width="1.6"></polyline></svg><div class="drawer-foot"><span>Reference only. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close</button></div></div></sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-399</span><span>No result here is an approval or a recommendation.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { view: 'run', sel: 'R-118', learn: false, chart: false, pub: '' }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var RUNS = { 'R-118': ['RELIANCE · PDH breakout', 38, '-₹21', 'NO EDGE SHOWN', 'tag t-act', 'RELIANCE · PDH breakout · 01 Oct 2024-30 Sep 2026', 'The after-cost expectancy is negative and its interval spans zero: nothing here supports taking this setup.'],
      'R-117': ['NIFTY · ORB', 63, '+₹9', 'NO EDGE SHOWN', 'tag t-act', 'NIFTY · ORB · 2 years', 'Positive on average, but the interval spans zero and the sample is small.'],
      'R-116': ['HDFCBANK · PDL breakdown', 9, '—', 'SAMPLE TOO SMALL', 'tag t-mute', 'HDFCBANK · PDL breakdown', 'n 9 is below the 30-trade minimum; no figure is shown as a result.'] };
    var r = RUNS[st.sel];
    var small = r[1] < 30;
    return {
      views: [['run', 'Backtests'], ['gate', 'Gate evidence'], ['kb', 'Knowledge']].map(function (v) { return { l: v[1], p: st.view === v[0] ? 'true' : 'false', pick: function () { put({ view: v[0] }); } }; }),
      isRun: st.view === 'run', isGate: st.view === 'gate', isKb: st.view === 'kb',
      learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      run: function () { put({ sel: 'R-118' }); },
      runs: Object.keys(RUNS).map(function (k) { var x = RUNS[k]; return { id: k, s: x[0], n: String(x[1]), e: x[2], v: x[3], vc: x[4], cls: st.sel === k ? 'sel' : '', open: function () { put({ sel: k }); } }; }),
      res: { title: r[5], verdict: r[3], verdictNote: ' ' + r[6],
        sample: [['Trades', String(r[1]) + (small ? ' (minimum 30)' : '')], ['Sessions', small ? '7' : '312'], ['Window', '01 Oct 2024 - 30 Sep 2026 · development sessions only'], ['Candles', 'daily (this engine); intraday families use the replay lab']],
        net: small ? [['Net expectancy per trade', 'not shown: sample too small', 'c-mu']] : [['Net expectancy per trade', r[2] + ' per lot', r[2].charAt(0) === '-' ? 'down' : 'up'], ['Interval (bootstrap 95%)', '-₹160 to +₹118', ''], ['In trade R (net)', '-0.03', 'down'], ['Costs included', 'costs.yaml 06 Oct 2026 · STT 0.15% sell · slippage 0.5% per side (UNCALIBRATED)', '']],
        shape: small ? [['Profit factor', '—'], ['Max drawdown', '—']] : [['Profit factor', '0.94'], ['Max drawdown', '-₹4,820 per lot'], ['Win rate', '41% (break-even at this R:R: 43% after costs)'], ['Longest losing streak', '6']] },
      chart: st.chart, openChart: function () { put({ chart: true }); }, closeChart: function () { put({ chart: false }); },
      publish: function () { put({ pub: 'Publishing… accepted 42 · rejected 0 · AIAD indexes them for search. Status is checked every 2 s while this tab is visible (max 3 min).' }); }, pubText: st.pub || 'Last publish 07 Oct 20:12 · accepted 40 · rejected 0'
    };
  }
}'''
write(F, 'Main.dc.html', page('Research lab', body, script, 1440, 1000, CSS))
pbody = '''<div class="app"><header class="ptop"><b>Research lab</b><div class="chips" style="margin-top:6px"><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header><div class="plist">
  <div class="pcard"><b>R-118 · RELIANCE PDH breakout</b><div class="note">n 38 · net -₹21/lot (interval -₹160 to +₹118) · NO EDGE SHOWN</div></div><div class="pcard"><b>R-117 · NIFTY ORB</b><div class="note">n 63 · net +₹9/lot · interval spans zero · NO EDGE SHOWN</div></div><div class="pcard"><b>R-116 · HDFCBANK PDL</b><div class="note">n 9 · sample too small</div></div><div class="empty">Runs start on the desk PC.</div></div><div class="pfoot">DEMO DATA</div></div>'''
write(F, 'Phone.dc.html', page('Research phone', pbody, 'class Component extends DCLogic { renderVals() { return {}; } }', 390, 844))
gen_states.write(F, {'title': 'Research states', 'h1': 'Research lab: result states', 'intro': 'A result is read sample first, costs second, shape third. Small samples show no headline number.', 'lanes_title': 'Run lifecycle',
    'lanes': [['Run', 'POST /api/backtest/run', True, [['QUEUED', 'form locked', 'dec'], ['RUNNING', 'progress', 'dec'], ['DONE', 'sample · net · shape', 'ok'], ['FAILED', 'reason; nothing inferred', 'crit']]], ['Verdict', 'from the numbers, never a recommendation', False, [['NO EDGE SHOWN', 'net <= 0 or interval spans zero', 'act'], ['SAMPLE TOO SMALL', 'n < 30', 'end'], ['POSITIVE, UNVALIDATED', 'interval above zero in development; needs out-of-sample', 'dec']]]],
    'tiles_title': 'States', 'tiles': [['Proxy error', 'UNAVAILABLE', 't-crit', 'backtest proxy HTTP 502', 'red', 'Retry; the saved runs list still loads.', ''], ['No runs yet', 'EMPTY', 't-info', 'Saved runs · 0', 'grey', 'No backtest runs returned yet.', ''], ['Costs missing', 'UNKNOWN', 't-act', 'costs not modelled', 'amber', 'No net figure is shown without costs.', 'R-087.'], ['Publish running', 'PUBLISHING', 't-info', 'accepted 12 / ...', 'blue', 'Polls every 2 s while visible, stops after 3 min.', ''], ['Phone', 'READ-ONLY', 't-info', 'Read-only', 'blue', 'Results visible; runs start on the PC.', '']]})
t = dict(gen_teaching.PAGES['pt-design'])
t.update({'title': 'Research teaching', 'h1': 'Research lab: teaching the user', 'intro': 'The lab teaches how to read a backtest honestly: sample, then after-cost expectancy with its interval, then shape. A win rate is always shown beside its break-even.',
          'why': {'chip': 'NO EDGE SHOWN', 'chipCls': 'chip t-act', 'text': 'The after-cost expectancy is -₹21 per lot and its interval (-₹160 to +₹118) spans zero, so the run does not show an edge.'},
          'tour': [['Run', 'Symbol, strategy, window and the costs version; JSON only in Advanced.'], ['Sample', 'How many trades and sessions; under 30 shows no headline.'], ['After costs', 'Expectancy per lot with its interval: the headline.'], ['Shape', 'Profit factor, drawdown, win rate beside break-even.'], ['Gate evidence', 'What the backtest gate would decide, shown in shadow mode.']]})
gen_teaching.write(F, t)
