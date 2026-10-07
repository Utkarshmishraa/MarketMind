import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'portfolio'
canvas(F, 'Portfolio Redesign', STD_BOARDS(1000))
H = [['RELIANCE', 'Energy', 40, 1288.40, 1416.50], ['HDFCBANK', 'Financials', 60, 912.10, 1001.80], ['TCS', 'IT', 12, 4105.00, 3540.20], ['LT', 'Capital goods', 10, 3320.00, 3625.50], ['ITC', 'FMCG', 150, 402.30, 418.60], ['INFY', 'IT', 25, 1720.00, 1548.30]]
body = '''<div class="page">
  <header class="strip"><div class="seg" role="group" aria-label="Source"><sc-for list="{{sources}}" as="s" hint-placeholder-count="2"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
    <span class="pill">{{srcNote}}</span><span class="pill"><span class="dot"></span>prices Kite 3 s</span><div class="spacer"></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <section class="kpis" style="margin-top:10px"><sc-for list="{{kpis}}" as="k" hint-placeholder-count="6"><div class="kpi"><span>{{k.h}}</span><b class="{{k.c}}">{{k.v}}</b><small>{{k.s}}</small></div></sc-for></section>
  <div class="split" style="margin-top:12px;grid-template-columns:minmax(0,8fr) minmax(0,4fr)">
    <section class="card" style="padding:0"><div class="wrapx"><table class="tbl"><thead><tr><th>Instrument</th><th class="n">Qty</th><th class="n">Avg ₹</th><th class="n">LTP ₹</th><th class="n">Invested ₹</th><th class="n">Current ₹</th><th class="n">P&amp;L ₹</th><th class="n">P&amp;L %</th><th class="n">Weight</th></tr></thead>
      <tbody><sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><tr class="{{r.cls}}"><td><button type="button" class="term" style="border:0;font-weight:600" onClick="{{r.open}}">{{r.sym}}</button><div class="note" style="margin:0">{{r.sec}}</div></td><td class="n">{{r.q}}</td><td class="n">{{r.avg}}</td><td class="n">{{r.ltp}}</td><td class="n">{{r.inv}}</td><td class="n">{{r.cur}}</td><td class="{{r.pc}}">{{r.pnl}}</td><td class="{{r.pc}}">{{r.pct}}</td><td class="n">{{r.w}}</td></tr></sc-for></tbody></table></div></section>
    <div class="stack"><section class="card"><h3>Concentration and sectors</h3><dl class="kv"><div><dt>Top 3 holdings</dt><dd>{{top3}}</dd></div><div><dt>In profit / in loss</dt><dd>{{wl}}</dd></div></dl>
      <table class="tbl" style="margin-top:8px"><thead><tr><th>Sector</th><th class="n">Weight</th></tr></thead><tbody><sc-for list="{{secs}}" as="s" hint-placeholder-count="5"><tr><td>{{s.n}}</td><td class="n">{{s.w}}</td></tr></sc-for></tbody></table>
      <p class="note">Facts only. No "health", "action" or probability is computed for a holding (D-008, D-009).</p></section></div>
  </div>
  <sc-if value="{{drawer}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Holding detail"><h3 style="margin:0">{{d.sym}} · {{d.sec}} · facts</h3>
    <dl class="kv"><sc-for list="{{d.facts}}" as="f" hint-placeholder-count="8"><div><dt>{{f.k}}</dt><dd>{{f.v}}</dd></div></sc-for></dl>
    <div class="card inset"><h3>Third-party and rule readings</h3><p class="note" style="color:var(--mu);font-size:13px">Analyst consensus is third-party data with its date and coverage; it is not a MarketMind forecast. Technical readings (RSI, MACD, Supertrend) are rule-based and unproven; no strategy win rate is shown (D-008).</p></div>
    <div class="ondemand"><span>Price chart, reference only.</span><a class="btn" href="#chart">Open in Live chart</a></div>
    <div class="drawer-foot"><span>Esc closes.</span><button type="button" class="btn" onClick="{{close}}">Close</button></div></div></sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-401</span><span>Read-only from Kite; nothing is sent to the broker.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { src: 'kite', sel: '', learn: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, H = __H__;
    var f2 = function (v) { return v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
    var inv = 0, cur = 0; H.forEach(function (h) { inv += h[2] * h[3]; cur += h[2] * h[4]; });
    var rows = H.map(function (h) { var i = h[2] * h[3], c = h[2] * h[4], p = c - i; return { sym: h[0], sec: h[1], q: String(h[2]), avg: f2(h[3]), ltp: f2(h[4]), inv: f2(i), cur: f2(c), pnl: (p >= 0 ? '+' : '-') + f2(Math.abs(p)), pct: (p >= 0 ? '+' : '') + (p / i * 100).toFixed(2) + '%', pc: 'n ' + (p >= 0 ? 'up' : 'down'), w: (c / cur * 100).toFixed(1) + '%', cls: st.sel === h[0] ? 'sel' : '', open: function () { put({ sel: h[0] }); }, _c: c }; });
    var sorted = rows.slice().sort(function (a, b) { return b._c - a._c; });
    var secW = {}; rows.forEach(function (r) { secW[r.sec] = (secW[r.sec] || 0) + r._c; });
    var pnl = cur - inv, win = rows.filter(function (r) { return r.pnl.charAt(0) === '+'; }).length;
    var h = H.filter(function (x) { return x[0] === st.sel; })[0];
    return {
      sources: [['kite', 'Kite holdings'], ['import', 'My imported list']].map(function (s) { return { l: s[1], p: st.src === s[0] ? 'true' : 'false', pick: function () { put({ src: s[0] }); } }; }),
      srcNote: st.src === 'kite' ? 'Kite holdings · read-only · synced 09:05' : 'Imported list · kept in this browser · separate from Kite',
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      kpis: [['Invested', '₹' + f2(inv), '', '6 holdings'], ['Current value', '₹' + f2(cur), '', 'Kite LTP 3 s'], ['Total P&L', (pnl >= 0 ? '+₹' : '-₹') + f2(Math.abs(pnl)), pnl >= 0 ? 'up' : 'down', (pnl / inv * 100).toFixed(2) + '% overall'], ['Day change', '+₹1,842.30', 'up', 'vs previous close'], ['In profit / in loss', win + ' / ' + (rows.length - win), '', 'count, not a rate']].map(function (k) { return { h: k[0], v: k[1], c: k[2], s: k[3] }; }),
      rows: rows, top3: sorted.slice(0, 3).map(function (r) { return r.sym; }).join(', ') + ' = ' + (sorted.slice(0, 3).reduce(function (a, r) { return a + r._c; }, 0) / cur * 100).toFixed(1) + '%', wl: win + ' / ' + (rows.length - win),
      secs: Object.keys(secW).map(function (k) { return { n: k, w: (secW[k] / cur * 100).toFixed(1) + '%' }; }),
      drawer: Boolean(h), close: function () { put({ sel: '' }); },
      d: h ? { sym: h[0], sec: h[1], facts: [['Holding', h[2] + ' @ ' + f2(h[3])], ['LTP', f2(h[4]) + ' · Kite 3 s'], ['Distance from your average', ((h[4] / h[3] - 1) * 100).toFixed(2) + '%'], ['52-week high / low', f2(h[4] * 1.18) + ' / ' + f2(h[4] * 0.82)], ['From the 52-week high', '-15.3%'], ['Results date', 'not announced (exchange filings)'], ['Analyst coverage (third-party)', '28 analysts · as of 30 Sep'], ['Sector', h[1]]].map(function (f) { return { k: f[0], v: f[1] }; }) } : { sym: '', sec: '', facts: [] }
    };
  }
}'''.replace('__H__', json.dumps(H))
write(F, 'Main.dc.html', page('Portfolio', body, script, 1440, 1000))
pbody = '''<div class="app"><header class="ptop"><b>Portfolio</b><div class="chips" style="margin-top:6px"><span class="pill">Kite holdings · read-only</span><span class="pill demo">DEMO</span></div></header><div class="plist">
  <sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><div class="pcard"><div style="display:flex;justify-content:space-between"><b>{{r.s}}</b><span class="{{r.c}}">{{r.p}}</span></div><div class="note">{{r.d}}</div></div></sc-for></div><div class="pfoot">DEMO DATA · facts only</div></div>'''
pscript = '''class Component extends DCLogic { renderVals() { var H = __H__; return { rows: H.map(function (h) { var p = h[2] * (h[4] - h[3]); return { s: h[0], p: (p >= 0 ? '+₹' : '-₹') + Math.abs(p).toFixed(2), c: 'num ' + (p >= 0 ? 'up' : 'down'), d: h[2] + ' @ ' + h[3].toFixed(2) + ' · LTP ' + h[4].toFixed(2) }; }) }; } }'''.replace('__H__', json.dumps(H))
write(F, 'Phone.dc.html', page('Portfolio phone', pbody, pscript, 390, 844))
gen_states.write(F, {'title': 'Portfolio states', 'h1': 'Portfolio: sources and states', 'intro': 'Two clearly separate sources: Kite holdings (read-only, primary) and an imported list kept in this browser. No advice, no probabilities.', 'lanes_title': 'Sources',
    'lanes': [['Kite holdings', 'read-only from Kite', True, [['NOT LOGGED IN', 'log in on the live PC', 'act'], ['SYNCED', 'with the sync time', 'ok'], ['UNREADABLE', 'reason shown', 'crit']]], ['Imported list', 'this browser only', True, [['EMPTY', 'import CSV/Excel or add', 'end'], ['LOADED', 'labelled separate from Kite', 'dec']]]],
    'tiles_title': 'States', 'tiles': [['Market closed', 'CLOSED', 't-mute', 'last session prices · 07 Oct', 'grey', 'Prices labelled with the session date.', ''], ['Live prices failed', 'STALE', 't-act', 'cached values · as of 15:29', 'amber', 'Cached prices shown with their time.', ''], ['Mutual funds skipped', 'INFO', 't-info', '3 MF rows skipped on import', 'blue', 'Dismissible note.', ''], ['Phone', 'READ-ONLY', 't-info', 'read-only', 'blue', 'Holdings as cards.', '']]})
t = dict(gen_teaching.PAGES['dashboard'] if 'dashboard' in gen_teaching.PAGES else gen_teaching.PAGES['mi-design'])
t.update({'title': 'Portfolio teaching', 'h1': 'Portfolio: teaching the user', 'intro': 'Portfolio teaches reading holdings as facts: weight, distance from your average, drawdown from the high; third-party data is labelled as such.',
          'why': {'chip': 'WEIGHT 19.1%', 'chipCls': 'chip t-dec', 'text': 'RELIANCE is 19.1% of the current value (₹56,660 of ₹2,97,002.90). Shown as a fact about concentration, not a call to act.'},
          'tour': [['Source', 'Kite holdings or your imported list; never mixed.'], ['Table', 'Units in the header; P&L with sign.'], ['Detail', 'Facts, third-party data with its date, chart on request.']]})
gen_teaching.write(F, t)
