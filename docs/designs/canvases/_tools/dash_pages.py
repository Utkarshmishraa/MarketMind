import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'dashboard'
canvas(F, 'Dashboard Redesign', STD_BOARDS(1000))

# symbol, sector, % vs previous close, % vs open, last price
STOCKS = [
    ['HDFCBANK', 'Financials', 0.42, 0.10, 1001.80], ['ICICIBANK', 'Financials', 0.85, 0.31, 1388.20], ['SBIN', 'Financials', -0.31, -0.52, 871.20], ['KOTAKBANK', 'Financials', 0.12, -0.20, 2140.50], ['AXISBANK', 'Financials', 1.24, 0.66, 1192.40],
    ['RELIANCE', 'Energy', 0.66, 0.40, 1416.50], ['ONGC', 'Energy', -0.92, -0.35, 244.10], ['NTPC', 'Utilities', -0.18, 0.02, 338.60], ['POWERGRID', 'Utilities', 0.05, 0.11, 297.40],
    ['TCS', 'IT', -0.74, -0.20, 3540.20], ['INFY', 'IT', -1.12, -0.48, 1548.30], ['HCLTECH', 'IT', -0.48, -0.10, 1612.00], ['WIPRO', 'IT', -0.21, 0.05, 251.30],
    ['LT', 'Capital goods', 1.62, 0.92, 3625.50], ['BEL', 'Capital goods', 2.05, -0.40, 412.70], ['MARUTI', 'Auto', 0.38, 0.12, 12840.00], ['M&M', 'Auto', 1.04, 0.70, 3204.10], ['TATASTEEL', 'Metals', -1.46, -0.90, 158.20], ['JSWSTEEL', 'Metals', -0.88, -0.41, 1052.30],
    ['ITC', 'FMCG', 0.21, 0.08, 418.60], ['HINDUNILVR', 'FMCG', -0.15, -0.05, 2510.40], ['SUNPHARMA', 'Pharma', 0.57, 0.20, 1688.90], ['BHARTIARTL', 'Telecom', 0.94, 0.50, 1952.00], ['ASIANPAINT', 'Consumer', -0.63, -0.30, 2302.80],
]
CSS = '''
.dgrid{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:12px;margin-top:10px}
.dgrid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px}
.heat{display:grid;grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:4px;max-height:28vh;min-height:150px;overflow:auto}
.tile{border:0;border-radius:4px;padding:6px 7px;text-align:left;cursor:pointer;display:flex;flex-direction:column;gap:1px;min-height:44px;color:var(--tx)}
.tile b{font-size:12px}.tile span{font-family:"IBM Plex Mono",monospace;font-size:12px}
.frozen .tile,.frozen td{opacity:.55}
.sech{grid-column:1/-1;font-size:11px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase;padding:4px 2px 0}
.rng{position:relative;height:6px;background:var(--s3);border-radius:3px;min-width:80px}
.rng i{position:absolute;top:-3px;width:2px;height:12px;background:var(--tx)}
.rng em{position:absolute;top:-2px;width:2px;height:10px;background:var(--dim)}
.rng u{position:absolute;top:-2px;width:0;height:0;border-left:4px solid transparent;border-right:4px solid transparent;border-top:6px solid var(--act);transform:translateX(-4px)}
@media (max-width:1100px){.dgrid,.dgrid3{grid-template-columns:minmax(0,1fr)}}
'''
body = '''<div class="page">
  <header class="strip"><span class="pill">{{phaseLabel}}</span>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{phases}}" as="p" hint-placeholder-count="6"><button type="button" aria-pressed="{{p.pr}}" onClick="{{p.pick}}">{{p.l}}</button></sc-for></div>
    <span class="pill"><span class="{{ageDot}}"></span>{{ageText}}</span><div class="spacer"></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><button type="button" class="pill pill-btn" onClick="{{startTour}}">Tour</button><span class="pill demo">DEMO DATA</span></header>
  <sc-if value="{{auction}}" hint-placeholder-val="{{false}}"><div class="banner warn"><strong>CLOSING AUCTION</strong><span class="grow">15:15-15:35: index spot and every F&amp;O stock price are frozen (official close after 15:35). Options trade to 15:40 · Zerodha MIS square-off 15:26 (Zerodha support, read 6 Oct 2026).</span></div></sc-if>
  <sc-if value="{{tourOn}}" hint-placeholder-val="{{false}}"><div class="tour" role="dialog" aria-modal="false" aria-label="Tour"><strong>Tour {{tourN}} of 4</strong><span class="grow">{{tourText}}</span><button type="button" class="btn" onClick="{{tourNext}}">{{tourNextLabel}}</button><button type="button" class="btn" onClick="{{tourSkip}}">Skip</button></div></sc-if>

  <section class="kpis" style="margin-top:10px" aria-label="Market at a glance">
    <sc-for list="{{kpis}}" as="k" hint-placeholder-count="6"><div class="kpi" style="position:relative"><span>{{k.h}} <button type="button" class="why" aria-expanded="{{k.whyP}}" onClick="{{k.whyClick}}" aria-label="{{k.whyAria}}">why?</button></span><b class="{{k.cls}}">{{k.v}}</b><small>{{k.s}}</small><sc-if value="{{k.showWhy}}" hint-placeholder-val="{{false}}"><p class="whytext" style="position:absolute;left:4px;right:4px;top:100%;z-index:6;margin:4px 0 0">{{k.why}}</p></sc-if></div></sc-for>
  </section>
  <sc-if value="{{showPre}}" hint-placeholder-val="{{false}}">
    <section class="card" style="margin-top:10px"><h3>Before the open · market facts<span class="grow"></span><a class="btn" href="#session">Checks 6/7 · F&amp;O ban list FAIL → Session and checks</a></h3>
      <dl class="kv"><sc-for list="{{pre}}" as="x" hint-placeholder-count="6"><div><dt>{{x.k}}</dt><dd class="{{x.c}}">{{x.v}}</dd></div></sc-for></dl>
      <p class="note">Market facts only. Readiness (Kite, ban list, expiries) is owned by Session and checks; the game plan with levels is the desk's "Today's plan" row.</p></section>
  </sc-if>

  <div class="dgrid">
    <section class="card" aria-label="Indices"><h3>Indices <span class="from">{{idxNote}}</span></h3>
      <div class="wrapx"><table class="tbl"><thead><tr><th>Index</th><th class="n">Last</th><th class="n">vs prev close</th><th class="n">vs open</th><th>Day range</th></tr></thead>
        <tbody><sc-for list="{{indices}}" as="x" hint-placeholder-count="6"><tr class="{{x.rowCls}}"><td><button type="button" class="term" style="border:0" onClick="{{x.pick}}">{{x.n}}</button></td><td class="n">{{x.last}}</td><td class="{{x.cCls}}">{{x.chg}}</td><td class="{{x.oCls}}">{{x.fromOpen}}</td><td><div class="rng" role="img" aria-label="{{x.rangeAria}}"><em style="{{x.prev}}"></em><u style="{{x.open}}"></u><i style="{{x.pos}}"></i></div></td></tr></sc-for></tbody></table></div>
      <p class="note">Range bar: grey = previous close, orange mark = today's open, white = last price, inside the day's low-high. Click an index to load its companies.</p></section>
    <section class="{{heatCls}}" aria-label="Heatmap"><h3>{{heatTitle}} · price move only, not a recommendation<span class="grow"></span>
      <div class="seg" role="group" aria-label="Arrange"><button type="button" aria-pressed="{{bySecP}}" onClick="{{bySec}}">By sector</button><button type="button" aria-pressed="{{byRankP}}" onClick="{{byRank}}">By move</button></div></h3>
      <div class="heat" role="list"><sc-for list="{{tiles}}" as="t" hint-placeholder-count="12"><sc-if value="{{t.isHead}}" hint-placeholder-val="{{false}}"><div class="sech">{{t.label}}</div></sc-if><sc-if value="{{t.isTile}}" hint-placeholder-val="{{true}}"><button type="button" role="listitem" class="tile" style="{{t.style}}" onClick="{{t.open}}" aria-label="{{t.aria}}"><b>{{t.sym}}</b><span>{{t.pct}}</span></button></sc-if></sc-for></div>
      <p class="note">{{heatNote}}</p></section>
  </div>

  <div class="dgrid3">
    <section class="{{movCls}}" aria-label="Movers"><h3>Movers · NIFTY 50<span class="grow"></span><div class="seg" role="group" aria-label="Basis"><button type="button" aria-pressed="{{pcP}}" onClick="{{basisPc}}">vs prev close</button><button type="button" aria-pressed="{{opP}}" onClick="{{basisOp}}">vs open</button></div><div class="seg" role="group" aria-label="Direction"><button type="button" aria-pressed="{{upP}}" onClick="{{showUp}}">Rising</button><button type="button" aria-pressed="{{dnP}}" onClick="{{showDn}}">Falling</button></div></h3>
      <table class="tbl"><thead><tr><th>Symbol</th><th class="n">{{basisLabel}}</th><th>Sector</th></tr></thead><tbody><sc-for list="{{movers}}" as="m" hint-placeholder-count="5"><tr><td><button type="button" class="term" style="border:0" onClick="{{m.open}}">{{m.sym}}</button></td><td class="{{m.cls}}">{{m.pct}}</td><td>{{m.sec}}</td></tr></sc-for></tbody></table>
      <p class="note">A ranking of moves, not a signal.</p></section>
    <section class="card" aria-label="From the desk"><h3>From the desk <span class="from">decisions happen on the desk</span></h3>
      <dl class="kv"><div><dt>Your day</dt><dd><span class="down">-₹331.96</span> realised net · <span class="up">+₹356.75</span> open gross</dd></div><div><dt>Daily budget used (3 R = ₹18,000)</dt><dd class="c-act">UNAVAILABLE · at least ₹2,026.96 · NIFTY 25100 PE has no stop</dd></div><div><dt>Needs you</dt><dd><span class="g g-crit"></span> 1 critical · 3 to decide</dd></div></dl>
      <table class="tbl" style="margin-top:8px"><thead><tr><th>To approve · top 2 of 3</th><th class="n">Now vs entry</th><th>State</th></tr></thead><tbody><tr><td>RELIANCE OCT 1420 CE</td><td class="n">30.10 vs 31.20 (-3.5%) · 3 s</td><td><span class="tag t-dec">DECIDE</span></td></tr><tr><td>HDFCBANK OCT 1000 PE</td><td class="n c-act">16.70 vs 14.80 (+12.8%) · 2 s</td><td><span class="tag t-act">CHASE</span></td></tr></tbody></table>
      <p class="note">Daily budget used = realised net loss + loss if every stop fills, measured from entry, charges included (T-400, review M1). With any position lacking a stop the total is UNAVAILABLE, shown as a floor.</p>
      <a class="btn" style="margin-top:4px" href="#desk">Open the desk</a></section>
    <section class="{{secCls}}" aria-label="Sectors and breadth"><h3>Sectors · breadth</h3>
      <dl class="kv"><div><dt>Breadth (NIFTY 50, 49 quoted)</dt><dd>31 ▲ · 18 ▼ · A/D 1.72</dd></div><div><dt>Best sector</dt><dd class="up">{{bestSec}}</dd></div><div><dt>Worst sector</dt><dd class="down">{{worstSec}}</dd></div></dl>
      <table class="tbl" style="margin-top:8px"><thead><tr><th>Sector</th><th class="n">Avg % vs prev close</th><th class="n">n</th></tr></thead><tbody><sc-for list="{{sectors}}" as="s" hint-placeholder-count="5"><tr><td>{{s.n}}</td><td class="{{s.cls}}">{{s.v}}</td><td class="n">{{s.c}}</td></tr></sc-for></tbody></table>
      <p class="note">Equal-weighted average of priced companies; index points contributed would need free-float weights, which no source provides today.</p></section>
  </div>
  <sc-if value="{{drawer}}" hint-placeholder-val="{{false}}">
    <div class="drawer" role="dialog" aria-modal="false" aria-label="Company research">
      <h3 style="margin:0">{{co.sym}} · {{co.sec}} · company research</h3>
      <dl class="kv"><div><dt>Price</dt><dd>₹{{co.price}} · as of 11:42:07</dd></div><div><dt>vs previous close</dt><dd class="{{co.cls}}">{{co.pct}}</dd></div><div><dt>vs open</dt><dd>{{co.op}}</dd></div></dl>
      <div class="card inset"><h3>Research summary (cited sources)</h3><p style="margin:0;font-size:13px">Indexed documents with their publication time and a link to the original.</p><p class="note">Research evidence is context; it does not approve a trade or validate a risk check.</p></div>
      <div class="ondemand"><span>Price chart, reference only.</span><a class="btn" href="#chart">Open in Live chart</a></div>
      <div class="drawer-foot"><span>Ask a follow-up in AIAD (this PC only). Esc closes.</span><button type="button" class="btn" onClick="{{closeDrawer}}">Close</button></div>
    </div>
  </sc-if>
  <div class="foot"><span>DEMO DATA · prototype of T-395 (revised after the trader review)</span><span>Decision support only.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { phase: 'in', idx: 'NIFTY 50', bySector: true, up: true, basis: 'pc', learn: false, why: '', tour: 0, co: '' }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); }, S = __S__;
    var ph = st.phase, frozen = ph === 'late', closed = ph === 'closed', early = ph === 'early', pre = ph === 'pre';
    var IDX = [['NIFTY 50', '25,184.30', '+104.70', '+0.42%', 25061, 25201, 25079.6, 25184.3, 25078.0, '+0.43%'], ['NIFTY BANK', '56,412.10', '-101.60', '-0.18%', 56280, 56650, 56513.7, 56412.1, 56480.0, '-0.12%'], ['NIFTY NEXT 50', '68,940.25', '+372.10', '+0.54%', 68520, 69010, 68568.15, 68940.25, 68610.0, '+0.48%'], ['NIFTY FINANCIAL SERVICES', '26,210.40', '+18.30', '+0.07%', 26150, 26290, 26192.1, 26210.4, 26201.0, '+0.04%'], ['NIFTY MIDCAP SELECT', '13,082.55', '+64.20', '+0.49%', 13010, 13110, 13018.35, 13082.55, 13030.0, '+0.40%'], ['INDIA VIX', '12.84', '-0.28', '-2.13%', 12.6, 13.4, 13.12, 12.84, 13.05, '-1.61%']];
    var tone = function (p) { var a = Math.min(1, Math.abs(p) / 2); return p >= 0 ? 'background:rgba(121,184,255,' + (0.15 + a * 0.55).toFixed(2) + ')' : 'background:rgba(240,136,62,' + (0.15 + a * 0.55).toFixed(2) + ')'; };
    var fmt = function (p) { return (p >= 0 ? '+' : '') + p.toFixed(2) + '%'; };
    var bi = st.basis === 'pc' ? 2 : 3;
    var tiles = [], list = S.slice();
    function mk(s) { return { isHead: false, isTile: true, sym: s[0], pct: fmt(s[2]), style: tone(s[2]), aria: s[0] + ' ' + fmt(s[2]) + ' vs previous close, ' + s[1], label: '', open: function () { put({ co: s[0] }); } }; }
    if (st.bySector) { var secs = []; list.forEach(function (s) { if (secs.indexOf(s[1]) < 0) secs.push(s[1]); });
      secs.forEach(function (sec) { tiles.push({ isHead: true, isTile: false, label: sec }); list.filter(function (s) { return s[1] === sec; }).forEach(function (s) { tiles.push(mk(s)); }); }); }
    else list.sort(function (a, b) { return b[2] - a[2]; }).forEach(function (s) { tiles.push(mk(s)); });
    var movers = S.slice().sort(function (a, b) { return st.up ? b[bi] - a[bi] : a[bi] - b[bi]; }).slice(0, 6);
    var secAvg = {}; S.forEach(function (s) { (secAvg[s[1]] = secAvg[s[1]] || []).push(s[2]); });
    var sectors = Object.keys(secAvg).map(function (k) { var a = secAvg[k]; return [k, a.reduce(function (x, y) { return x + y; }, 0) / a.length, a.length]; }).sort(function (a, b) { return b[1] - a[1]; });
    var co = S.filter(function (s) { return s[0] === st.co; })[0];
    var PH = { early: 'EARLY 08:55 · pre-open 09:00-09:08 (F&O) · 09:00-09:15 (stocks)', pre: 'PRE-OPEN 09:10 · opens 09:15', open: 'OPENING 09:16 · no new entries until 09:30 (risk.yaml opening_session_no_trade_minutes 15)', in: 'IN SESSION 11:42 · entries to 14:45 · F&O to 15:40', late: 'AUCTION 15:20 · options trade to 15:40 · spot and F&O stocks frozen · Zerodha MIS 15:26', closed: 'CLOSED · index close 15:35 · F&O closed 15:40 · 08 Oct' };
    var age = { early: ['dot stale', 'Kite: previous session values · 07 Oct'], pre: ['dot', 'pre-open prices as of 09:08:02'], open: ['dot', 'as of 09:16:04 · 2 s'], in: ['dot', 'as of 11:42:07 · 38 s · stale after 120 s'], late: ['dot stale', 'spot frozen since 15:15 · options as of 15:20:03'], closed: ['dot stale', 'last session close · 08 Oct'] }[ph];
    var preRows = early ? [['Gap (pre-open vs previous close)', 'UNAVAILABLE · pre-open prices from about 09:08', 'c-act'], ['India VIX', 'previous close 13.12 · updates from 09:15 (options have no pre-open)', ''], ['NIFTY FUT pre-open', 'from 09:08 (F&O pre-open 09:00-09:08)', ''], ['Previous day H / L / C', '25,236 / 25,051 / 25,079.60', ''], ['GIFT Nifty', 'not available from Kite', 'c-mu'], ['Events today', 'none in event_calendar.yaml (updated 07 Oct; covers results of F&O names, RBI, Budget)', ''], ['Expiries', 'NIFTY weekly Tue 13 Oct (4 trading days, counting today and the expiry day) · BANKNIFTY and stock F&O monthly Tue 27 Oct', '']]
      : [['Gap (pre-open vs previous close)', 'NIFTY +0.02% · BANKNIFTY -0.11% · at 09:08', ''], ['India VIX', 'previous close 13.12 · updates from 09:15', ''], ['NIFTY FUT pre-open', '25,092.40 · basis +7.60 at 09:08', ''], ['Previous day H / L / C', '25,236 / 25,051 / 25,079.60', ''], ['GIFT Nifty', 'not available from Kite', 'c-mu'], ['Events today', 'none in event_calendar.yaml (updated 07 Oct)', ''], ['Expiries', 'NIFTY weekly Tue 13 Oct · monthly Tue 27 Oct · next weekly Mon 19 Oct (Tue 20 Oct holiday)', '']];
    var K = [['NIFTY 50', early ? '25,079.60' : '25,184.30', early ? '' : 'up', early ? 'previous close · 07 Oct' : (frozen ? 'frozen 15:15 · ' : '') + '▲ +104.70 · +0.42% vs prev close', 'Change against the previous close 25,079.60; the day-range bar also marks today\\'s open.'],
      ['India VIX', early || pre ? '13.12' : '12.84', early || pre ? '' : 'down', early || pre ? 'previous close · updates from 09:15' : '▼ -2.13% · context only (D-005)', 'Computed from NIFTY option quotes, so it has no pre-open value. Context only: the regime layer has no decision value (D-005).'],
      ['Breadth', early || pre ? '—' : '31 ▲ · 18 ▼', '', early || pre ? 'from 09:15' : (frozen ? 'frozen (auction) · ' : '') + 'NIFTY 50 · 49 quoted', 'Advancing vs declining NIFTY 50 constituents with a live quote. During the 15:15-15:35 auction their prices are frozen.'],
      ['Best / worst sector', early || pre ? '—' : 'Cap goods / Metals', '', early || pre ? 'from 09:15' : '+1.84% / -1.17% vs prev close', 'Equal-weighted average move of priced companies per sector.'],
      ['Your day', '-₹331.96', 'down', 'realised net · open +₹356.75 gross', 'From Personal trades (Kite fills). Open P&L is gross; charges are taken at the close.'],
      ['Needs you', '1 critical · 3 decide', 'c-crit', 'on the desk', 'Counts from the desk lanes. Decisions happen on the desk.']];
    var TOUR = ['The strip and KPIs: the market in one line; ages come from the quote timestamps.', 'Indices: change vs the previous close and vs the open; click one to load its companies.', 'Movers and sectors rank moves; they are not signals. During the closing auction they are frozen.', 'From the desk: your day, the daily budget used, and what needs you; decisions happen on the desk.'];
    var preLike = early || pre;
    return {
      phaseLabel: PH[ph], ageDot: age[0], ageText: age[1], auction: frozen, showPre: preLike,
      phases: [['early', '08:55'], ['pre', '09:10'], ['open', '09:16'], ['in', '11:42'], ['late', '15:20'], ['closed', 'closed']].map(function (p) { return { l: p[1], pr: ph === p[0] ? 'true' : 'false', pick: function () { put({ phase: p[0] }); } }; }),
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      tourOn: st.tour > 0, tourN: String(st.tour), tourText: st.tour ? TOUR[st.tour - 1] : '', tourNextLabel: st.tour >= 4 ? 'Done' : 'Next',
      startTour: function () { put({ tour: 1 }); }, tourNext: function () { put({ tour: st.tour >= 4 ? 0 : st.tour + 1 }); }, tourSkip: function () { put({ tour: 0 }); },
      kpis: K.map(function (k, i) { return { h: k[0], v: k[1], cls: k[2], s: k[3], why: k[4], showWhy: st.why === String(i), whyP: st.why === String(i) ? 'true' : 'false', whyAria: 'Why: ' + k[0], whyClick: function () { put({ why: st.why === String(i) ? '' : String(i) }); } }; }),
      pre: preRows.map(function (x) { return { k: x[0], v: x[1], c: x[2] }; }),
      idxNote: early ? 'previous session values · 07 Oct' : closed ? 'index close 15:35 · 08 Oct' : frozen ? 'frozen 15:15 (closing auction)' : 'Kite · ' + age[1],
      indices: IDX.map(function (x) { var span = x[5] - x[4]; var f = function (v) { return 'left:' + ((v - x[4]) / span * 100).toFixed(1) + '%'; };
        return { n: x[0], last: early ? '—' : x[1], chg: early ? '—' : x[2] + ' (' + x[3] + ')', fromOpen: preLike ? '—' : x[9], cCls: 'n ' + (x[2].charAt(0) === '+' ? 'up' : 'down'), oCls: 'n ' + (x[9].charAt(0) === '+' ? 'up' : 'down'), prev: f(x[6]), open: f(x[8]), pos: f(x[7]), rangeAria: 'Day range ' + x[4] + ' to ' + x[5] + ', open ' + x[8] + ', last ' + x[1], rowCls: st.idx === x[0] ? 'sel' : '', pick: function () { put({ idx: x[0] }); } }; }),
      heatCls: 'card' + (frozen ? ' frozen' : ''), movCls: 'card' + (frozen ? ' frozen' : ''), secCls: 'card' + (frozen ? ' frozen' : ''),
      heatTitle: st.idx + ' companies', tiles: tiles,
      heatNote: frozen ? 'Frozen: F&O stocks are in the closing auction 15:15-15:35; official closes after 15:35.' : preLike ? 'Tiles show the previous session until 09:15 (stocks pre-open 09:00-09:15).' : 'Band height 28% of the screen. Colour = size and direction of the move vs the previous close (blue up, orange down); the sign is printed.',
      bySecP: st.bySector ? 'true' : 'false', byRankP: st.bySector ? 'false' : 'true', bySec: function () { put({ bySector: true }); }, byRank: function () { put({ bySector: false }); },
      pcP: st.basis === 'pc' ? 'true' : 'false', opP: st.basis === 'op' ? 'true' : 'false', basisPc: function () { put({ basis: 'pc' }); }, basisOp: function () { put({ basis: 'op' }); }, basisLabel: st.basis === 'pc' ? 'vs prev close' : 'vs open',
      upP: st.up ? 'true' : 'false', dnP: st.up ? 'false' : 'true', showUp: function () { put({ up: true }); }, showDn: function () { put({ up: false }); },
      movers: movers.map(function (m) { return { sym: m[0], pct: fmt(m[bi]), cls: 'n ' + (m[bi] >= 0 ? 'up' : 'down'), sec: m[1], open: function () { put({ co: m[0] }); } }; }),
      sectors: sectors.slice(0, 6).map(function (s) { return { n: s[0], v: fmt(s[1]), cls: 'n ' + (s[1] >= 0 ? 'up' : 'down'), c: String(s[2]) }; }),
      bestSec: sectors[0][0] + ' ' + fmt(sectors[0][1]), worstSec: sectors[sectors.length - 1][0] + ' ' + fmt(sectors[sectors.length - 1][1]),
      drawer: Boolean(co), closeDrawer: function () { put({ co: '' }); },
      co: co ? { sym: co[0], sec: co[1], pct: fmt(co[2]), op: fmt(co[3]), cls: co[2] >= 0 ? 'up' : 'down', price: co[4].toLocaleString('en-IN', { minimumFractionDigits: 2 }) } : { sym: '', sec: '', pct: '', op: '', cls: '', price: '' }
    };
  }
}'''.replace('__S__', json.dumps(STOCKS))
write(F, 'Main.dc.html', page('Dashboard', body, script, 1440, 1000, CSS))

pbody = '''<div class="app"><header class="ptop"><div style="display:flex;justify-content:space-between"><b>Dashboard</b><span class="num">11:42 IST</span></div><div class="chips" style="margin-top:6px"><span class="pill"><span class="dot"></span>as of 11:42:07 · 38 s</span><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header>
  <div class="kpis" style="padding:10px 16px;grid-template-columns:1fr 1fr"><div class="kpi"><span>Needs you</span><b class="c-crit">1 critical</b><small>3 to decide · on the desk</small></div><div class="kpi"><span>NIFTY 50 · 38 s</span><b class="up">25,184.30</b><small>+0.42% vs prev close</small></div><div class="kpi"><span>India VIX · 38 s</span><b>12.84</b><small>-2.13% · context only</small></div><div class="kpi"><span>Your day</span><b class="down">-₹331.96</b><small>realised net · open +₹356.75</small></div></div>
  <div class="ptabs" role="group" aria-label="Section"><sc-for list="{{tabs}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
  <div class="plist"><sc-for list="{{rows}}" as="r" hint-placeholder-count="5"><div class="pcard" style="display:flex;justify-content:space-between"><span>{{r.a}}</span><span class="{{r.cls}}">{{r.b}}</span></div></sc-for></div>
  <div class="pfoot">DEMO DATA · heatmap on the PC</div></div>'''
pscript = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { tab: 'idx' }; }
  renderVals() {
    var self = this, st = this.state;
    var D = { idx: [['NIFTY 50', '25,184.30 +0.42%', 'num up'], ['NIFTY BANK', '56,412.10 -0.18%', 'num down'], ['NIFTY FINANCIAL SERVICES', '26,210.40 +0.07%', 'num up'], ['INDIA VIX', '12.84 -2.13%', 'num down']],
      mov: [['BEL', '+2.05%', 'num up'], ['LT', '+1.62%', 'num up'], ['AXISBANK', '+1.24%', 'num up'], ['TATASTEEL', '-1.46%', 'num down'], ['INFY', '-1.12%', 'num down']],
      desk: [['Critical', '1 · BANKNIFTY OCT 56500 PE', 'c-crit'], ['To decide', '3 ideas', 'c-dec'], ['Daily budget used', 'UNAVAILABLE (a trade has no stop)', 'c-act']] };
    return { tabs: [['idx', 'Indices'], ['mov', 'Movers'], ['desk', 'Desk']].map(function (t) { return { l: t[1], p: st.tab === t[0] ? 'true' : 'false', pick: function () { self.setState({ tab: t[0] }); } }; }),
      rows: D[st.tab].map(function (r) { return { a: r[0], b: r[1], cls: r[2] }; }) };
  }
}'''
write(F, 'Phone.dc.html', page('Dashboard phone', pbody, pscript, 390, 844))

gen_states.write(F, {
    'title': 'Dashboard states', 'h1': 'Dashboard: phases and data states', 'intro': 'The dashboard follows the exchange clock: nothing discovered is shown before 09:08, the whole cash market freezes in the closing auction, and every age comes from a quote timestamp.',
    'lanes_title': 'What the dashboard leads with',
    'lanes': [['Trading day', 'session_schedule.yaml era NSE-CAS-2026-08', True, [['EARLY 06:00-09:00', 'previous session values, gap UNAVAILABLE', 'end'], ['PRE-OPEN 09:00-09:15', 'gap from 09:08 with its time', 'dec'], ['OPENING 09:15-09:30', 'vs open column; no new entries until 09:30', 'act'], ['IN SESSION', 'indices, heatmap band, movers, desk summary', 'ok'], ['AUCTION 15:15-15:35', 'spot and F&O stocks frozen; options to 15:40', 'act'], ['CLOSED', 'index close 15:35 · F&O 15:40', 'end']]]],
    'tiles_title': 'States',
    'tiles': [
        ['08:55 before pre-open', 'EARLY', 't-mute', 'previous session values · 07 Oct', 'grey', 'Gap: UNAVAILABLE until pre-open prices (about 09:08). India VIX shows its previous close: it is computed from option quotes, and options have no pre-open.', 'session_schedule.yaml FO pre-open 09:00-09:08.'],
        ['Quotes stale', 'STALE', 't-act', 'as of 11:40:05 · 2 min 2 s', 'amber', 'The age counts up from the quote timestamp between polls; values grey at 120 s.', 'ideas.yaml monitoring.quote_stale_seconds.'],
        ['Closing auction', 'FROZEN', 't-act', '15:20 · auction 15:15-15:35', 'amber', 'Index spot and every F&O stock (heatmap, movers, breadth, sectors) are frozen; official closes after 15:35. Options trade to 15:40.', 'CM_CAS auction; RV-003.'],
        ['Kite not logged in', 'NO QUOTES', 't-act', 'Kite expired 06:00', 'amber', 'Heatmap shows membership only; never a substitute list. Readiness → Session and checks.', 'Kite access tokens expire at 06:00 the next day.'],
        ['No company list', 'UNAVAILABLE', 't-crit', 'NIFTY 100 · no verified list', 'red', 'The index button is disabled with the reason.', ''],
        ['After close', 'CLOSED', 't-mute', 'index close 15:35 · F&O 15:40 · 08 Oct', 'grey', 'Values labelled with the official-close time of their segment.', 'session_schedule.yaml official_close_known_at.'],
        ['Holiday', 'HOLIDAY', 't-mute', 'Tue 20 Oct · next session Wed 21 Oct', 'grey', 'Last session shown with its date.', 'market_calendar.json.'],
        ['Phone', 'READ-ONLY', 't-info', 'Read-only (LAN)', 'blue', 'Needs you first, then NIFTY, VIX and your day, each with its age; heatmap on the PC.', ''],
    ],
})

gen_teaching.write(F, {
    'title': 'Dashboard teaching', 'h1': 'Dashboard: teaching the user',
    'intro': 'The dashboard teaches how to read the market at a glance: what each figure is measured against (previous close or open), what breadth counts, why VIX has no pre-open, and why the whole cash market freezes in the closing auction. Learn mode is offered, never switched on or off automatically.',
    'why': {'chip': 'BREADTH 31 / 18', 'chipCls': 'chip t-dec', 'text': 'Advancing vs declining NIFTY 50 constituents with a live quote: 31 up, 18 down, 49 of 50 quoted. One figure for the whole app.'},
    'gl0': {'pre': 'NIFTY', 'term': 'gap', 'post': '· +0.02% at 09:08', 'plain': 'The pre-open price vs the previous close. Unavailable before the pre-open discovers a price (about 09:08 for F&O).', 'source': 'session_schedule.yaml'},
    'review': [['Your entry', 'NIFTY 25200 CE at 11:12'], ['NIFTY then', '+0.31% vs prev close · +0.32% vs open'], ['Breadth then', '29 ▲ · 20 ▼'], ['Counted as a reason?', 'no: market context is recorded, not scored'], ['Reading', 'facts only']],
    'cmp': {'title': 'Indices', 'rows': [['NIFTY 50', '25,184.30 · +0.42% vs prev close'], ['vs open', '+0.43%'], ['India VIX', '12.84 · context only']],
            'learn': 'On a gap day the change vs the previous close hides the direction since the open; read both columns.', 'look': 'vs open first after a gap, then the day range.'},
    'glossary': [
        ['India VIX', 'The market\'s 30-day implied volatility for NIFTY, computed from option quotes.', 'Context only (D-005); no pre-open value: before 09:15 it shows the previous close.', 'D-005; NSE methodology (to confirm)'],
        ['Breadth', 'How many index constituents are up vs down.', 'NIFTY 50 with the number quoted (e.g. 49 of 50); one figure for the app.', 'dashboard KPI'],
        ['Previous close', 'The official close of the last session.', 'Index close known at 15:35; F&O at 15:40 (closing-auction era).', 'session_schedule.yaml official_close_known_at'],
        ['Gap (open vs previous close)', 'Where the market opens relative to yesterday\'s close.', 'Shown from the pre-open price (about 09:08) with its time; UNAVAILABLE before.', 'session_schedule.yaml pre-open'],
        ['Day range', 'Today\'s low to high.', 'The bar marks the previous close, today\'s open and the last price.', 'IndexStrip'],
        ['Closing auction', '15:15-15:35: F&O stocks trade in an auction instead of continuously.', 'Index spot and stock prices freeze; options keep trading to 15:40.', 'NSE CMTR/74466; RV-003'],
        ['A colour is a move', 'Heatmap colour = size and direction of the move vs the previous close.', 'Never a recommendation; the sign is printed.', 'T-395'],
        ['Data age', 'How old the price on screen is.', 'Counted from the quote timestamp, not from the last poll; grey at 120 s.', 'ideas.yaml monitoring.quote_stale_seconds'],
    ],
    'tour': [['KPIs', 'The market in one line; each age comes from the quote timestamp.'], ['Indices', 'Change vs the previous close and vs the open; click to load its companies.'], ['Movers and sectors', 'Rankings of moves, not signals; frozen in the auction.'], ['From the desk', 'Your day, the daily budget used, what needs you.']],
})
