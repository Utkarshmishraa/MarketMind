"""T-401 Portfolio canvas (Main, Phone, States, Teaching). Revised 8 Oct 2026 for docs/reviews/2026-10/ux-T-401-review.md.
Run from this folder: python portfolio_pages.py. Writes ../portfolio/project/*. All figures are DEMO data."""
import json
import os

import ds_build
import gen_teaching
import gen_states
from ds_build import page, write, canvas, STD_BOARDS

# Write into docs/designs/canvases/<folder>/project, not into _tools/ (page-script override; ds_build.py is shared).
_CANVASES = os.path.dirname(os.path.abspath(__file__)).rsplit(os.sep, 1)[0]
ds_build.ROOT = gen_teaching.ROOT = gen_states.ROOT = _CANVASES

F = 'portfolio'
canvas(F, 'Portfolio Redesign', STD_BOARDS(1100))

# DEMO holdings. Kite fields: quantity (realised, T+2), t1_quantity, collateral_quantity (pledged), average_price,
# last_price, close_price (https://kite.trade/docs/connect/v3/portfolio/, read 8 Oct 2026). Sector is NOT a Kite
# field: the source is still to be named (review should-fix), so one row shows "Unknown" as the backend writes today.
# [symbol, sector, quantity, t1_quantity, collateral_quantity, average_price, last_price, close_price]
H = [['RELIANCE', 'Energy', 40, 0, 0, 1288.40, 1416.50, 1402.10],
     ['HDFCBANK', 'Financials', 60, 0, 20, 912.10, 1001.80, 995.20],
     ['TCS', 'IT', 12, 0, 0, 4105.00, 3540.20, 3561.00],
     ['LT', 'Capital goods', 10, 0, 0, 3320.00, 3625.50, 3598.00],
     ['ITC', 'FMCG', 140, 10, 0, 402.30, 418.60, 415.90],
     ['INFY', 'Unknown', 25, 0, 0, 1720.00, 1548.30, 1552.10]]
# DEMO third-party facts (Yahoo Finance via yfinance, as news_controller.py / position_intelligence.py read them).
FACTS = {'RELIANCE': [0.92, 24.1, '28', 'none'], 'HDFCBANK': [0.81, 19.6, '34', 'none'], 'TCS': [0.55, 27.3, '41', 'Down 21.4% from the 52-week high'],
         'LT': [1.08, 33.0, '30', 'none'], 'ITC': [0.47, 25.8, '33', 'none'], 'INFY': [0.61, 22.9, '39', 'none']}

CSS = '''
.thb{background:none;border:0;padding:0;font:inherit;color:inherit;cursor:pointer;letter-spacing:inherit;display:inline-flex;gap:4px;align-items:center;min-height:24px}
.thb .ar{font-family:"IBM Plex Mono",monospace;color:var(--mu)}
.qtag{display:inline-block;margin-left:4px;font-size:10.5px;font-weight:700;letter-spacing:.03em;border:1px solid var(--line2);border-radius:4px;padding:0 4px;color:var(--mu);font-family:"IBM Plex Sans",sans-serif}
.tbl tr.cas td{color:var(--dim)}
.tbl tr.cas td.n.up,.tbl tr.cas td.n.down{color:var(--dim)}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:8px 10px;border-bottom:1px solid var(--line)}
.toolbar input{background:var(--s2);border-radius:6px;padding:6px 9px;min-height:32px;width:200px}
.learnbtn{min-height:28px;padding-top:4px;padding-bottom:4px}
.pos-note{font-size:12.5px;color:var(--mu);padding:8px 12px;border-top:1px solid var(--line)}
'''

body = '''<div class="page">
  <header class="strip"><div class="seg" role="group" aria-label="Source"><sc-for list="{{sources}}" as="s" hint-placeholder-count="2"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
    <span class="pill">{{srcNote}}</span><span class="pill"><span class="{{ageDot}}"></span>{{ageText}}</span>
    <div class="seg" role="group" aria-label="Preview time (prototype only)"><sc-for list="{{times}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <div class="spacer"></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <sc-if value="{{auction}}" hint-placeholder-val="{{false}}"><div class="banner info"><strong>CLOSING AUCTION</strong><span class="grow">{{auctionText}}</span></div></sc-if>
  <section class="kpis" style="margin-top:10px"><sc-for list="{{kpis}}" as="k" hint-placeholder-count="5"><div class="kpi"><span>{{k.h}}</span><b class="{{k.c}}">{{k.v}}</b><small>{{k.s}}</small></div></sc-for></section>
  <div class="split" style="margin-top:12px;grid-template-columns:minmax(0,8fr) minmax(0,4fr)">
    <section class="card" style="padding:0">
      <div class="toolbar"><label class="note" style="margin:0;display:flex;gap:6px;align-items:center">Ticker <input type="search" placeholder="Filter by ticker" aria-label="Filter by ticker"></input></label>
        <div class="chips" role="group" aria-label="Show"><sc-for list="{{filters}}" as="f" hint-placeholder-count="3"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}">{{f.l}}</button></sc-for></div>
        <div class="spacer"></div>
        <sc-if value="{{isImport}}" hint-placeholder-val="{{false}}"><div class="chips" aria-label="Imported list tools"><button type="button" class="btn">Upload CSV / Excel</button><button type="button" class="btn">Add a row</button><button type="button" class="btn btn-neg">Clear list</button></div></sc-if>
        <sc-if value="{{isKite}}" hint-placeholder-val="{{true}}"><button type="button" class="btn">Refresh from Kite</button></sc-if></div>
      <div class="wrapx"><table class="tbl"><thead><tr><sc-for list="{{cols}}" as="c" hint-placeholder-count="10"><th class="{{c.cls}}" aria-sort="{{c.sort}}"><button type="button" class="thb" onClick="{{c.pick}}">{{c.l}}<span class="ar" aria-hidden="true">{{c.ar}}</span></button></th></sc-for></tr></thead>
      <tbody><sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><tr class="{{r.cls}}"><td><button type="button" class="term" style="border:0;font-weight:600" onClick="{{r.open}}">{{r.sym}}</button><div class="note" style="margin:0">{{r.sec}}</div></td><td class="n">{{r.q}}<sc-if value="{{r.hasT1}}" hint-placeholder-val="{{false}}"><span class="qtag">T1 {{r.t1}}</span></sc-if><sc-if value="{{r.hasPl}}" hint-placeholder-val="{{false}}"><span class="qtag">pledged {{r.pl}}</span></sc-if></td><td class="n">{{r.avg}}</td><td class="n">{{r.ltp}}<div class="note" style="margin:0">{{r.ltpNote}}</div></td><td class="n">{{r.inv}}</td><td class="n">{{r.cur}}</td><td class="{{r.dc}}">{{r.day}}</td><td class="{{r.pc}}">{{r.pnl}}</td><td class="{{r.pc}}">{{r.pct}}</td><td class="n">{{r.w}}</td></tr></sc-for></tbody></table></div>
      <sc-if value="{{noRows}}" hint-placeholder-val="{{false}}"><div class="empty" style="margin:10px">No holding matches this filter.</div></sc-if>
      <div class="pos-note">Qty = Kite <span class="mono">quantity</span> (settled) + <span class="mono">t1_quantity</span> (bought, not yet settled). "pledged n" = <span class="mono">collateral_quantity</span>; no margin value is fetched here. <b>Bought today (CNC) and F&amp;O positions: Personal trades (T-391).</b></div>
    </section>
    <div class="stack"><section class="card"><h3>Concentration and sectors</h3><dl class="kv"><div><dt>Top 3 holdings</dt><dd>{{top3}}</dd></div><div><dt>In profit / in loss</dt><dd>{{wl}} (count)</dd></div><div><dt>Largest gain (₹)</dt><dd>{{best}}</dd></div><div><dt>Largest loss (₹)</dt><dd>{{worst}}</dd></div></dl>
      <table class="tbl" style="margin-top:8px"><thead><tr><th>Sector</th><th class="n">Weight</th></tr></thead><tbody><sc-for list="{{secs}}" as="s" hint-placeholder-count="5"><tr><td>{{s.n}}</td><td class="n">{{s.w}}</td></tr></sc-for></tbody></table>
      <p class="note">Kite holdings carry no sector. Sector source: not yet chosen (proposed T-401.9); until then a holding without one is counted as "Unknown", never guessed.</p>
      <p class="note">Facts only. No "health", "action" or probability is computed for a holding (D-008, D-009).</p></section></div>
  </div>
  <sc-if value="{{drawer}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Holding detail"><h3 style="margin:0">{{d.sym}} · {{d.sec}} · facts</h3>
    <dl class="kv"><sc-for list="{{d.facts}}" as="f" hint-placeholder-count="8"><div><dt>{{f.k}}</dt><dd>{{f.v}}</dd></div></sc-for></dl>
    <div class="card inset"><h3>Third-party data <span class="from">Yahoo Finance (via yfinance) · fetched 08 Oct 06:10 IST · not a MarketMind forecast</span></h3><dl class="kv"><sc-for list="{{d.tp}}" as="f" hint-placeholder-count="5"><div><dt>{{f.k}}</dt><dd>{{f.v}}</dd></div></sc-for></dl>
      <p class="note">A missing field shows "not available", never 0.</p></div>
    <div class="card inset"><h3>Fundamentals <span class="from">research store · as of the last filing date</span></h3><dl class="kv"><sc-for list="{{d.fund}}" as="f" hint-placeholder-count="4"><div><dt>{{f.k}}</dt><dd>{{f.v}}</dd></div></sc-for></dl></div>
    <div class="card inset"><h3>Peers <span class="from">same sector · facts only, no ranking</span></h3><p class="note" style="margin:0;color:var(--mu);font-size:13px">{{d.peers}}</p></div>
    <div class="card inset"><h3>Rule readings</h3><p class="note" style="color:var(--mu);font-size:13px;margin:0">Technical readings (RSI, MACD, Supertrend) are rule-based and unproven; no strategy win rate is shown (D-008). Keep or remove: open question 3.</p></div>
    <div class="ondemand"><span>Price chart, reference only.</span><a class="btn" href="#chart">Open in Live chart</a></div>
    <div class="drawer-foot"><span>Esc closes. Facts are loaded with GET only.</span><button type="button" class="btn" onClick="{{close}}">Close</button></div></div></sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-401 (revised after the 8 Oct review)</span><span>Read-only from Kite; nothing is sent to the broker.</span><span>The "Preview time" switch is a prototype control, not part of the build.</span></div>
</div>'''

script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { src: 'kite', sel: '', learn: false, f: 'all', sk: 'cur', sd: -1, tm: 'open' }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, H = __H__, FX = __FX__;
    var f2 = function (v) { return v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
    var sg = function (v) { return (v > 0 ? '+' : v < 0 ? '-' : '±') + f2(Math.abs(v)); };
    var auction = st.tm === 'auction', closed = st.tm === 'closed';
    var inv = 0, cur = 0, day = 0;
    var all = H.map(function (h) { var q = h[2] + h[3], i = q * h[5], c = q * h[6], p = c - i, dy = q * (h[6] - h[7]); inv += i; cur += c; day += dy;
      return { sym: h[0], sec: h[1], q: String(q), t1: String(h[3]), hasT1: h[3] > 0, pl: String(h[4]), hasPl: h[4] > 0, avg: f2(h[5]), ltp: f2(h[6]),
        ltpNote: auction ? 'frozen 15:15 · CAS' : closed ? 'close 15:35' : '', inv: f2(i), cur: f2(c), day: sg(dy), dc: 'n ' + (dy >= 0 ? 'up' : 'down'),
        pnl: sg(p), pct: (p >= 0 ? '+' : '-') + Math.abs(p / i * 100).toFixed(2) + '%', pc: 'n ' + (p >= 0 ? 'up' : 'down'), _c: c, _p: p, _i: i, _d: dy, _q: q, _h: h }; });
    all.forEach(function (r) { r.w = (r._c / cur * 100).toFixed(1) + '%'; r._w = r._c / cur; });
    var pnl = cur - inv, win = all.filter(function (r) { return r._p > 0; }).length;
    var KEY = { sym: function (r) { return r.sym; }, q: function (r) { return r._q; }, avg: function (r) { return r._h[5]; }, ltp: function (r) { return r._h[6]; }, inv: function (r) { return r._i; }, cur: function (r) { return r._c; }, day: function (r) { return r._d; }, pnl: function (r) { return r._p; }, pct: function (r) { return r._p / r._i; }, w: function (r) { return r._w; } };
    var rows = all.filter(function (r) { return st.f === 'all' || (st.f === 'up' && r._p > 0) || (st.f === 'down' && r._p < 0); });
    rows.sort(function (a, b) { var x = KEY[st.sk](a), y = KEY[st.sk](b); return (x > y ? 1 : x < y ? -1 : 0) * st.sd; });
    rows.forEach(function (r) { r.cls = (st.sel === r.sym ? 'sel' : '') + (auction ? ' cas' : ''); r.open = function () { put({ sel: r.sym }); }; });
    var byCur = all.slice().sort(function (a, b) { return b._c - a._c; }), byP = all.slice().sort(function (a, b) { return b._p - a._p; });
    var secW = {}; all.forEach(function (r) { secW[r.sec] = (secW[r.sec] || 0) + r._c; });
    var COLS = [['sym', 'Instrument', ''], ['q', 'Qty', 'n'], ['avg', 'Avg ₹ (Kite)', 'n'], ['ltp', 'LTP ₹', 'n'], ['inv', 'Invested ₹', 'n'], ['cur', 'Current ₹', 'n'], ['day', 'Day ₹ vs close', 'n'], ['pnl', 'P&L ₹', 'n'], ['pct', 'P&L %', 'n'], ['w', 'Weight', 'n']];
    var h = H.filter(function (x) { return x[0] === st.sel; })[0], fx = h ? FX[h[0]] : null;
    var ageText = auction ? 'prices: CAS stocks frozen since 15:15 · close after 15:35' : closed ? 'prices: official close 15:35 · 08 Oct' : 'prices as of 11:42:05 IST · 41 s old · polled every 60 s';
    return {
      sources: [['kite', 'Kite holdings'], ['import', 'My imported list']].map(function (s) { return { l: s[1], p: st.src === s[0] ? 'true' : 'false', pick: function () { put({ src: s[0] }); } }; }),
      srcNote: st.src === 'kite' ? 'Kite holdings · read-only · synced 09:05 IST' : 'Imported list · kept in this browser · separate from Kite',
      isImport: st.src === 'import', isKite: st.src === 'kite',
      ageText: ageText, ageDot: auction || closed ? 'dot stale' : 'dot',
      times: [['open', '11:42'], ['auction', '15:20'], ['closed', '16:10']].map(function (t) { return { l: 'Preview ' + t[1], p: st.tm === t[0] ? 'true' : 'false', pick: function () { put({ tm: t[0] }); } }; }),
      auction: auction, auctionText: 'All six holdings are NSE closing-auction (CAS) stocks: their LTP froze at 15:15 and the official close is known at 15:35 (session_schedule.yaml CM_CAS). Rows are greyed until then. Non-CAS stocks stay live to 15:30.',
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      filters: [['all', 'All'], ['up', 'In profit'], ['down', 'In loss']].map(function (f) { return { l: f[1], p: st.f === f[0] ? 'true' : 'false', pick: function () { put({ f: f[0] }); } }; }),
      cols: COLS.map(function (c) { var on = st.sk === c[0]; return { l: c[1], cls: c[2], sort: on ? (st.sd > 0 ? 'ascending' : 'descending') : 'none', ar: on ? (st.sd > 0 ? '▲' : '▼') : '↕', pick: function () { put({ sk: c[0], sd: on ? -st.sd : -1 }); } }; }),
      kpis: [['Invested', '₹' + f2(inv), '', all.length + ' holdings · at your Kite average'], ['Current value', '₹' + f2(cur), '', auction ? 'CAS prices frozen 15:15' : 'at Kite LTP'],
             ['Total P&L (unrealised)', (pnl >= 0 ? '+₹' : '-₹') + f2(Math.abs(pnl)), pnl >= 0 ? 'up' : 'down', (pnl >= 0 ? '+' : '-') + Math.abs(pnl / inv * 100).toFixed(2) + '% · vs your Kite average, before charges'],
             ['Day change', (day >= 0 ? '+₹' : '-₹') + f2(Math.abs(day)), day >= 0 ? 'up' : 'down', 'sum of rows · (Qty) x (LTP - Kite close_price); any row missing = UNAVAILABLE'],
             ['In profit / in loss', win + ' / ' + (all.length - win), '', 'count, not a rate']].map(function (k) { return { h: k[0], v: k[1], c: k[2], s: k[3] }; }),
      rows: rows, noRows: rows.length === 0,
      top3: byCur.slice(0, 3).map(function (r) { return r.sym; }).join(', ') + ' = ' + (byCur.slice(0, 3).reduce(function (a, r) { return a + r._c; }, 0) / cur * 100).toFixed(1) + '%', wl: win + ' / ' + (all.length - win),
      best: byP[0].sym + ' ' + sg(byP[0]._p), worst: byP[byP.length - 1].sym + ' ' + sg(byP[byP.length - 1]._p),
      secs: Object.keys(secW).sort(function (a, b) { return secW[b] - secW[a]; }).map(function (k) { return { n: k, w: (secW[k] / cur * 100).toFixed(1) + '%' }; }),
      drawer: Boolean(h), close: function () { put({ sel: '' }); },
      d: h ? { sym: h[0], sec: h[1],
        facts: [['Holding (Kite)', (h[2] + h[3]) + ' @ ' + f2(h[5]) + (h[3] ? ' · incl. T1 ' + h[3] : '') + (h[4] ? ' · pledged ' + h[4] : '')], ['LTP', f2(h[6]) + ' · as of 11:42:05 IST'], ['Kite close_price (previous session)', f2(h[7])],
                ['Distance from your average', (h[6] >= h[5] ? '+' : '') + ((h[6] / h[5] - 1) * 100).toFixed(2) + '%'], ['Results date', 'not in the event calendar']].map(function (f) { return { k: f[0], v: f[1] }; }),
        tp: [['52-week high / low', f2(h[6] * 1.18) + ' / ' + f2(h[6] * 0.82)], ['From the 52-week high', (1 / 1.18 * 100 - 100).toFixed(1) + '%'], ['Beta', fx[0].toFixed(2)], ['PE (trailing)', fx[1].toFixed(1)], ['Analyst coverage', fx[2] + ' analysts'], ['Red flags', fx[3]]].map(function (f) { return { k: f[0], v: f[1] }; }),
        fund: [['Revenue growth (y/y)', 'DEMO 6.2%'], ['Operating margin', 'DEMO 17.4%'], ['Debt / equity', 'DEMO 0.41'], ['Promoter holding', 'DEMO 50.3%']].map(function (f) { return { k: f[0], v: f[1] }; }),
        peers: h[1] === 'Unknown' ? 'Peers need a sector; this holding has none yet.' : 'Same-sector holdings and index peers, with the same facts (DEMO).' } : { sym: '', sec: '', facts: [], tp: [], fund: [], peers: '' }
    };
  }
}'''.replace('__H__', json.dumps(H)).replace('__FX__', json.dumps(FACTS))
write(F, 'Main.dc.html', page('Portfolio', body, script, 1440, 1100, CSS))

# ---- Phone: plain-HTTP LAN. The user decides (a) % and quantity only until HTTPS, or (b) ₹ values (review must-fix 4).
PCSS = '''
.pseg{display:flex;border:1px solid var(--line2);border-radius:8px;overflow:hidden;margin:8px 16px 0}
.pseg button{flex:1;min-height:44px;background:var(--s2);color:var(--mu);border:0;font-size:12.5px;cursor:pointer}
.pseg button[aria-pressed="true"]{background:var(--s3);color:var(--tx);font-weight:600}
.pseg button[aria-pressed="true"]::before{content:"✓ "}
.qtag{display:inline-block;margin-left:4px;font-size:10.5px;font-weight:700;border:1px solid var(--line2);border-radius:4px;padding:0 4px;color:var(--mu)}
'''
pbody = '''<div class="app"><header class="ptop"><b>Portfolio</b><div class="chips" style="margin-top:6px"><span class="pill ro">read-only · GET only</span><span class="pill">synced 09:05 · prices as of 11:42:05</span><span class="pill demo">DEMO</span></div></header>
  <div class="pseg" role="group" aria-label="Phone amounts: decision pending"><sc-for list="{{opts}}" as="o" hint-placeholder-count="2"><button type="button" aria-pressed="{{o.p}}" onClick="{{o.pick}}">{{o.l}}</button></sc-for></div>
  <p class="note" style="padding:0 16px">{{optNote}}</p>
  <div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="6"><div class="pcard"><div style="display:flex;justify-content:space-between"><b>{{r.s}}</b><span class="{{r.c}}">{{r.p}}</span></div><div class="note num">{{r.d}}</div></div></sc-for></div>
  <div class="pfoot">DEMO DATA · facts only · "Refresh facts" is not offered on the phone (writes are refused over the LAN).</div></div>'''
pscript = '''class Component extends DCLogic { constructor(p) { super(p); this.state = { o: 'a' }; } renderVals() { var self = this, H = __H__, a = this.state.o === 'a';
  var f2 = function (v) { return v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
  return { opts: [['a', '(a) % and qty only'], ['b', '(b) ₹ values too']].map(function (o) { return { l: o[1], p: self.state.o === o[0] ? 'true' : 'false', pick: function () { self.setState({ o: o[0] }); } }; }),
    optNote: a ? 'Option (a): until the phone link is HTTPS, rupee amounts stay on the PC (same rule as account balances, M6). Your decision, recorded in the spec.' : 'Option (b): rupee values shown over plain-HTTP Wi-Fi. Your decision, recorded in the spec.',
    rows: H.map(function (h) { var q = h[2] + h[3], p = q * (h[6] - h[5]), pct = p / (q * h[5]) * 100; return { s: h[0], p: a ? (pct >= 0 ? '+' : '-') + Math.abs(pct).toFixed(2) + '%' : (p >= 0 ? '+₹' : '-₹') + f2(Math.abs(p)), c: 'num ' + (p >= 0 ? 'up' : 'down'), d: a ? 'Qty ' + q + (h[3] ? ' (T1 ' + h[3] + ')' : '') + (h[4] ? ' · pledged ' + h[4] : '') : q + ' @ ' + f2(h[5]) + ' · LTP ' + f2(h[6]) + (h[3] ? ' · T1 ' + h[3] : '') }; }) }; } }'''.replace('__H__', json.dumps(H))
write(F, 'Phone.dc.html', page('Portfolio phone', pbody, pscript, 390, 844, PCSS))

gen_states.write(F, {'title': 'Portfolio states', 'h1': 'Portfolio: sources and states', 'intro': 'Two clearly separate sources: Kite holdings (read-only, primary) and an imported list kept in this browser. Prices follow the exchange session (closing auction for CAS stocks), and every price carries the time of its quote. No advice, no probabilities.', 'lanes_title': 'Sources and the price clock',
    'lanes': [['Kite holdings', 'read-only from Kite', True, [['NOT LOGGED IN', 'log in on the live PC', 'act'], ['SYNCED', 'with the sync time', 'ok'], ['LOGIN EXPIRED', 'Kite token expires 06:00; snapshot shown with its time', 'act'], ['UNREADABLE', 'reason shown', 'crit']]],
              ['Imported list', 'this browser only', True, [['EMPTY', 'import CSV/Excel or add', 'end'], ['LOADED', 'labelled separate from Kite', 'dec']]],
              ['Price clock (CAS stock)', 'session_schedule.yaml CM_CAS', True, [['PRE-OPEN', '09:00-09:15', 'end'], ['LIVE', '09:15-15:15 · age counts up from the quote time', 'ok'], ['AUCTION', '15:15-15:35 · rows greyed, LTP frozen', 'dec'], ['CLOSED', 'official close known 15:35', 'end']]],
              ['Price clock (non-CAS stock)', 'session_schedule.yaml CM_NONCAS', True, [['LIVE', '09:15-15:30', 'ok'], ['CLOSED', 'close (VWAP of the last 30 min) known 15:30', 'end']]]],
    'tiles_title': 'States', 'tiles': [
        ['Kite login expired', 'SNAPSHOT', 't-act', 'Kite login expired (06:00) · snapshot as of 07 Oct 15:52', 'amber', 'Holdings come from the last snapshot (X-Kite-Reauth-Required). Log in on the live PC; values are not live.', 'zerodha_service.py snapshot fallback.'],
        ['Closing auction (CAS)', 'AUCTION', 't-dec', '15:20 · CAS rows frozen since 15:15 · close after 15:35', 'blue', 'CAS rows greyed with "frozen 15:15 · CAS"; non-CAS rows stay live to 15:30.', 'session_schedule.yaml CM_CAS auction 15:15-15:35.'],
        ['Market closed', 'CLOSED', 't-mute', 'official close · 07 Oct (last session)', 'grey', 'Prices labelled with the session date.', 'Exchange calendar, not the browser clock.'],
        ['Live prices failed', 'STALE', 't-act', 'quote time 14:52:10 · 38 min old', 'amber', 'Cached prices shown with the time of their quote; the age keeps counting.', 'Never labelled with the time of the failed poll.'],
        ['Day change unknown', 'UNAVAILABLE', 't-crit', 'Day change: UNAVAILABLE · INFY close_price missing', 'red', 'A row without Kite close_price shows "—" and the total is UNAVAILABLE, never 0.', 'Fixes the backend default to 0 (proposed T-401.8).'],
        ['Mutual funds skipped', 'INFO', 't-info', '3 MF rows skipped on import', 'blue', 'Dismissible note.', ''],
        ['Phone', 'READ-ONLY', 't-info', 'synced 09:05 · prices as of 11:42:05 · GET only', 'blue', 'Holdings as cards. Rupee amounts on plain-HTTP Wi-Fi: your decision (option a or b).', 'web-access.mjs: LAN writes refused.']]})

# ---- Teaching built for this page (review must-fix 5). Not copied from Market insight.
KITE = 'Kite Connect v3 portfolio (kite.trade/docs/connect/v3/portfolio, read 8 Oct 2026)'
gen_teaching.write(F, {
    'title': 'Portfolio teaching', 'h1': 'Portfolio: teaching the user',
    'intro': 'Portfolio teaches reading holdings as facts: what Kite counts as a holding (settled, T1, pledged), weight, day change against the previous close, unrealised P&L against your Kite average, drawdown from the 52-week high, and third-party data labelled with its provider and date.',
    'why': {'chip': 'WEIGHT 19.1%', 'chipCls': 'chip t-dec', 'text': 'RELIANCE is 19.1% of the current value (₹56,660.00 of ₹2,97,002.90). Shown as a fact about concentration, not a call to act.'},
    'gl0': {'pre': 'ITC 150', 'term': 'T1', 'post': '10', 'plain': 'Shares bought on the previous trading day that are not yet settled into your demat. Kite reports them as t1_quantity, separate from quantity.', 'source': KITE},
    'review': [['Day change (sum of rows)', '+₹1,307.40 vs Kite close_price'], ['Rows with a close_price', '6 of 6', 'ok'], ['CAS prices after 15:35', 'official close', 'ok'], ['Holdings changed today', 'none (CNC buys today are positions: Personal trades)'], ['To learn', 'Facts only; nothing here is graded.']],
    'cmp': {'title': 'Concentration and sectors', 'rows': [['Top 3 holdings', 'ITC, HDFCBANK, RELIANCE = 60.5%'], ['In profit / in loss', '4 / 2 (count)'], ['Unknown sector', '13.0%']],
            'learn': 'Weight = this holding\'s current value ÷ the total current value. Top 3 adds the three largest weights. "In profit / in loss" counts holdings; it is not a win rate.',
            'look': 'the top-3 share first; then any sector above a third of the value.'},
    'glossary': [
        ['Holding vs position', 'A holding is delivery stock in your demat. A position is today\'s or an open F&O trade.', 'A CNC buy made today is a Kite position until it settles, so it is shown in Personal trades, not here.', KITE],
        ['Average cost (Kite)', 'Kite\'s average_price of your holding.', 'Invested and P&L use it. It can differ from your own fills record (Personal trades, FIFO).', KITE],
        ['T1', 'Bought on the previous trading day, not yet settled (t1_quantity).', 'Added to Qty with a "T1 n" tag, so value and weight include it.', KITE],
        ['Pledged', 'Shares pledged as collateral (collateral_quantity).', 'Shown as a "pledged n" tag; the quantity only. No margin value is fetched on this page (M6).', KITE],
        ['Weight', 'Current value of one holding ÷ current value of all holdings.', 'A fact about concentration; no target weight is suggested.', 'Computed in the page from Kite LTP'],
        ['Day change', 'Qty x (LTP − previous close).', 'Uses Kite close_price; any row without one makes the total UNAVAILABLE, never 0.', KITE],
        ['Unrealised P&L', 'Current value − invested, before charges.', 'Against your Kite average; realised P&L and charges live in Personal trades.', 'Computed in the page'],
        ['Drawdown from the 52-week high', 'How far the price is below its highest price of the last 52 weeks.', 'From third-party data with its date; not a target and not a signal.', 'Yahoo Finance via yfinance (fiftyTwoWeekHigh)'],
        ['Third-party consensus', 'Analysts\' published ratings and targets, collected by a data provider.', 'Shown with provider, date and analyst count; not a MarketMind forecast.', 'Yahoo Finance via yfinance (numberOfAnalystOpinions)'],
        ['Rule-based, unproven', 'A technical reading computed by a fixed rule.', 'No win rate or edge is claimed (D-008).', 'D-008, D-009'],
        ['Closing auction (CAS)', 'For CAS stocks NSE fixes the close in an auction from 15:15 to 15:35.', 'Prices freeze at 15:15; the close is shown after 15:35.', 'session_schedule.yaml CM_CAS (NSE closing auction session)'],
    ],
    'tour': [['Source', 'Kite holdings or your imported list; never mixed.'], ['Strip', 'Sync time and the age of the prices, counted from the quote time.'],
             ['Table', 'Qty includes T1; pledged is tagged; Day ₹ against the previous close; P&L with its sign. Sort any column.'],
             ['Detail', 'Facts, third-party data with its provider and date, chart on request in Live chart.']]})
