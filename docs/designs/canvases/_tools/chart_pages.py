import json
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states

F = 'live-chart'
canvas(F, 'Live Chart Redesign', STD_BOARDS(1000))
CSS = '''
.cwrap{display:grid;grid-template-columns:minmax(200px,240px) minmax(0,1fr) minmax(220px,260px);gap:10px;margin-top:10px;align-items:stretch}
.rail{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:4px;min-width:0}
.rail .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:6px 4px 2px;font-weight:600}
.rail button{display:flex;justify-content:space-between;gap:6px;text-align:left;background:transparent;border:0;color:var(--tx);padding:6px 8px;border-radius:6px;cursor:pointer;font-size:13px}
.rail button[aria-current="true"]{background:var(--s3);font-weight:600}
.rail button small{color:var(--dim);font-family:"IBM Plex Mono",monospace}
.tool{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;background:var(--s1);border:1px solid var(--line);border-radius:8px 8px 0 0;padding:6px 8px}
.plotbox{background:var(--plot);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;position:relative;height:min(62vh,560px);min-height:360px;overflow:hidden}
.plot{position:absolute;left:8px;right:70px;top:10px;bottom:56px}
.cdl{position:absolute;width:0.9%;transform:translateX(-50%)}
.cdl i{position:absolute;left:50%;width:1px;background:var(--mu);transform:translateX(-50%)}
.cdl b{position:absolute;left:0;right:0;border-radius:1px}
.lvl{position:absolute;left:0;right:-62px;height:0;border-top:1px solid;pointer-events:none}
.lvl span{position:absolute;right:0;top:-9px;font-family:"IBM Plex Mono",monospace;font-size:10.5px;line-height:16px;padding:0 4px;border-radius:3px;background:var(--plot);white-space:nowrap}
.mk{position:absolute;transform:translate(-50%,-50%);font-size:12px;font-weight:700}
.frz{position:absolute;top:0;bottom:0;background:repeating-linear-gradient(135deg,rgba(242,181,68,.10) 0 6px,transparent 6px 12px);border-left:1px dashed var(--act)}
.frz span{position:absolute;top:4px;left:4px;font-size:10.5px;color:var(--act)}
.vol{position:absolute;left:8px;right:70px;bottom:6px;height:44px;display:flex;align-items:flex-end;gap:0.15%}
.vol i{flex:1;background:var(--line2);display:block}
.axis{position:absolute;right:4px;top:10px;bottom:56px;width:60px;display:flex;flex-direction:column;justify-content:space-between;font-family:"IBM Plex Mono",monospace;font-size:10.5px;color:var(--dim);text-align:right}
.legend{position:absolute;left:14px;top:12px;font-family:"IBM Plex Mono",monospace;font-size:11.5px;color:var(--mu);background:rgba(18,22,28,.7);padding:2px 6px;border-radius:4px}
.svgov{position:absolute;inset:0;width:100%;height:100%}
@media (max-width:1180px){.cwrap{grid-template-columns:minmax(0,1fr)}}
'''
body = '''<div class="page">
  <header class="strip"><span class="pill">{{phaseText}}</span><span class="{{agePill}}"><span class="{{ageDot}}"></span>{{ageText}}</span>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{times}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <div class="spacer"></div><button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="cwrap">
    <nav class="rail" aria-label="Symbols"><label class="note" for="sym" style="margin:0 4px">Find a symbol (Ctrl K)</label><input id="sym" class="pill" style="border-radius:6px;padding:6px 8px;background:var(--s2)" value="RELIANCE"></input>
      <sc-for list="{{groups}}" as="g" hint-placeholder-count="3"><span class="lbl">{{g.l}}</span><sc-for list="{{g.items}}" as="s" hint-placeholder-count="3"><button type="button" aria-current="{{s.cur}}" onClick="{{s.pick}}"><span>{{s.n}}</span><small>{{s.m}}</small></button></sc-for></sc-for></nav>
    <section aria-label="Chart">
      <div class="tool">
        <b style="font-size:14px">{{symName}}</b><span class="c-dim" style="font-size:12px">{{symKind}}</span>
        <sc-if value="{{isOption}}" hint-placeholder-val="{{false}}"><div class="seg" role="group" aria-label="Series"><button type="button" aria-pressed="{{premP}}" onClick="{{setPrem}}">Premium</button><button type="button" aria-pressed="{{undP}}" onClick="{{setUnd}}">Underlying</button></div></sc-if>
        <div class="seg" role="group" aria-label="Range"><sc-for list="{{ranges}}" as="r" hint-placeholder-count="8"><button type="button" aria-pressed="{{r.p}}" onClick="{{r.pick}}">{{r.l}}</button></sc-for></div>
        <div class="seg" role="group" aria-label="Timeframe"><sc-for list="{{tfs}}" as="t" hint-placeholder-count="6"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}" title="{{t.title}}">{{t.l}}</button></sc-for></div>
      </div>
      <div class="plotbox" role="img" aria-label="{{chartAria}}">
        <div class="plot">
          <sc-if value="{{showFrozen}}" hint-placeholder-val="{{false}}"><div class="frz" style="left:84%;right:0"><span>15:15-15:35 index frozen (closing auction)</span></div></sc-if>
          <sc-for list="{{candles}}" as="c" hint-placeholder-count="20"><div class="cdl" style="{{c.pos}}"><i style="{{c.wick}}"></i><b style="{{c.body}}"></b></div></sc-for>
          <svg class="svgov" viewBox="0 0 1000 400" preserveAspectRatio="none" aria-hidden="true"><polyline points="{{ema1}}" fill="none" style="stroke:var(--dec)" stroke-width="1.4" vector-effect="non-scaling-stroke" opacity="{{ema1Op}}"></polyline><polyline points="{{ema2}}" fill="none" style="stroke:var(--act)" stroke-width="1.4" vector-effect="non-scaling-stroke" opacity="{{ema2Op}}"></polyline></svg>
          <sc-for list="{{levels}}" as="l" hint-placeholder-count="5"><div class="lvl" style="{{l.style}}"><span style="{{l.tstyle}}">{{l.label}}</span></div></sc-for>
          <sc-for list="{{marks}}" as="m" hint-placeholder-count="2"><span class="mk" style="{{m.style}}" title="{{m.title}}">{{m.ch}}</span></sc-for>
        </div>
        <div class="axis"><sc-for list="{{axis}}" as="a" hint-placeholder-count="5"><span>{{a.v}}</span></sc-for></div>
        <div class="vol" aria-hidden="true"><sc-for list="{{vols}}" as="v" hint-placeholder-count="20"><i style="{{v.h}}"></i></sc-for></div>
        <div class="legend">{{legend}}</div>
      </div>
      <p class="note">Plain wheel scrolls the page; Ctrl + wheel zooms; click the chart to focus (Esc releases); drag right for older candles (on a phone, two fingers). Closed candles plus the last price with its age. Levels are read-only.</p>
    </section>
    <aside class="stack" aria-label="Context">
      <section class="card"><h3>Indicators</h3><div class="chips"><sc-for list="{{inds}}" as="i" hint-placeholder-count="7"><button type="button" class="chip" aria-pressed="{{i.p}}" onClick="{{i.pick}}" title="{{i.t}}">{{i.l}}</button></sc-for></div><p class="note">{{vwapNote}}</p></section>
      <section class="card"><h3>Levels</h3><div class="chips"><sc-for list="{{lvlGroups}}" as="g" hint-placeholder-count="6"><button type="button" class="chip" aria-pressed="{{g.p}}" onClick="{{g.pick}}">{{g.l}}</button></sc-for></div></section>
      <section class="card"><h3>On this symbol</h3><dl class="kv" style="grid-template-columns:1fr"><sc-for list="{{ctx}}" as="c" hint-placeholder-count="4"><div><dt>{{c.k}}</dt><dd>{{c.v}}</dd></div></sc-for></dl><a class="btn" style="margin-top:6px" href="#desk">{{ctxLink}}</a></section>
    </aside>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-398</span><span>Research and monitoring only; not a buy or sell signal. MarketMind places no orders.</span></div>
</div>'''
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { sym: 'NIFTY', tf: '5m', range: '1D', series: 'prem', inds: { e9: true, e20: true, st: false, vol: true, vwap: false, rsi: false }, lv: { pd: true, orb: true, trade: true, idea: true, swing: false }, time: 'in', learn: false }; }
  candlesFor(seed, n, start, drift, amp) {
    var out = [], p = start;
    for (var i = 0; i < n; i++) { var o = p, c = o + drift + Math.sin(i * 0.7 + seed) * amp + Math.sin(i * 0.23 + seed * 3) * amp * 0.8;
      var h = Math.max(o, c) + Math.abs(Math.sin(i + seed)) * amp * 0.9, l = Math.min(o, c) - Math.abs(Math.cos(i * 1.3 + seed)) * amp * 0.9; out.push([o, h, l, c, 40 + Math.abs(Math.sin(i * 0.5 + seed)) * 60]); p = c; }
    return out;
  }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var SYM = { NIFTY: ['NIFTY 50', 'index · Kite candles', 25078, 2.0, 9, false], BANKNIFTY: ['NIFTY BANK', 'index', 56510, -1.6, 22, false], RELIANCE: ['RELIANCE', 'stock · NSE', 1398, 0.35, 1.6, false],
      OPT: ['NIFTY 13th w OCT 25200 CE', 'option · weekly · exp Tue 13 Oct · lot 65', 118.2, 0.25, 1.1, true], OPT2: ['BANKNIFTY OCT 56500 PE', 'option · monthly · exp Tue 27 Oct · lot 30', 205.5, -0.4, 1.8, true] };
    var s = SYM[st.sym], isOpt = s[5], showUnd = isOpt && st.series === 'und';
    var base = showUnd ? (st.sym === 'OPT' ? 25078 : 56510) : s[2];
    var tfN = { '1m': 75, '5m': 64, '15m': 26, '1h': 7, '1D': 60, '1W': 52 }[st.tf] || 64;
    var C = this.candlesFor(st.sym.length + tfN, Math.min(tfN, 64), base, showUnd ? 1.8 : s[3], showUnd ? 9 : s[4]);
    var all = []; C.forEach(function (c) { all.push(c[1], c[2]); });
    var LV = [];
    if (st.lv.pd && !isOpt) LV.push(['PDH', base + 18 * (s[4] / 9), 'var(--info)', 'dashed'], ['PDL', base - 16 * (s[4] / 9), 'var(--info)', 'dashed']);
    if (st.lv.orb && !isOpt) LV.push(['OR high 09:30', base + 7 * (s[4] / 9), 'var(--mu)', 'dotted']);
    if (st.lv.trade && st.sym === 'OPT' && !showUnd) LV.push(['Entry 118.20', 118.2, 'var(--info)', 'dashed'], ['Stop at entry 108.00', 108, 'var(--crit)', 'solid'], ['T1 140.00', 140, 'var(--up)', 'dotted']);
    if (st.lv.trade && st.sym === 'OPT2' && !showUnd) LV.push(['Entry 205.50', 205.5, 'var(--info)', 'dashed'], ['Stop 184.00', 184, 'var(--crit)', 'solid'], ['T1 246.00', 246, 'var(--up)', 'dotted']);
    if (st.lv.idea && st.sym === 'RELIANCE') LV.push(['Idea trigger 1,418', 1418, 'var(--act)', 'dashed'], ['Invalid 1,404', 1404, 'var(--crit)', 'dotted']);
    if (showUnd) LV.push(['Invalid if below 25,120', 25120, 'var(--crit)', 'dotted']);
    LV.forEach(function (l) { all.push(l[1]); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    var yp = function (v) { return (hi - v) / (hi - lo) * 100; };
    var n = C.length;
    var candles = C.map(function (c, i) { var x = (i + 0.5) / n * 100, up = c[3] >= c[0];
      return { pos: 'left:' + x.toFixed(2) + '%;top:0;bottom:0', wick: 'top:' + yp(c[1]).toFixed(2) + '%;height:' + (yp(c[2]) - yp(c[1])).toFixed(2) + '%',
        body: 'top:' + yp(Math.max(c[0], c[3])).toFixed(2) + '%;height:' + Math.max(0.4, yp(Math.min(c[0], c[3])) - yp(Math.max(c[0], c[3]))).toFixed(2) + '%;background:' + (up ? 'var(--up)' : 'var(--down)') }; });
    var ema = function (k) { var a = 2 / (k + 1), e = C[0][3], pts = []; C.forEach(function (c, i) { e = c[3] * a + e * (1 - a); pts.push(((i + 0.5) / n * 1000).toFixed(1) + ',' + (yp(e) * 4).toFixed(1)); }); return pts.join(' '); };
    var last = C[n - 1][3];
    var fmt = function (v) { return v >= 1000 ? v.toLocaleString('en-IN', { maximumFractionDigits: 1 }) : v.toFixed(2); };
    var LT = { in: ['IN SESSION 11:42', 'Kite candles · last price 3 s', 'pill', 'dot'], late: ['15:20 · index frozen since 15:15 · F&O to 15:40', 'Kite · spot frozen; options live', 'pill', 'dot stale'], stale: ['IN SESSION 11:44', 'Kite last price 2 min 10 s · STALE', 'pill', 'dot stale'] }[st.time];
    var IND = [['e9', 'EMA 9', ''], ['e20', 'EMA 20', ''], ['st', 'Supertrend (7,3)', 'approved in T-174; not in today\\'s code'], ['vol', 'Volume', isOpt || !(['NIFTY', 'BANKNIFTY'].indexOf(st.sym) >= 0) ? '' : 'index has no volume'], ['vwap', 'VWAP', ''], ['rsi', 'RSI 14 (pane)', '']];
    var isIndex = ['NIFTY', 'BANKNIFTY'].indexOf(st.sym) >= 0;
    var ctx = st.sym === 'OPT' ? [['Your trade', '1 lot (65) · entry 118.20 · LTP 131.60 · +1.31 trade R'], ['Stop at entry', '108.00 (your stop now 104.00)'], ['Plan exit', '15:15 · F&O close 15:40']]
      : st.sym === 'OPT2' ? [['Your trade', '1 lot (30) · entry 205.50 · LTP 182.40 · STOP REACHED'], ['Stop', '184.00 · 1.60 past'], ['Plan exit', '15:15']]
      : st.sym === 'RELIANCE' ? [['Idea I-0436', 'RELIANCE OCT 1420 CE · DECIDE'], ['Trigger (underlying)', '1,418'], ['Invalid if below', '1,404']]
      : [['Largest OI (Insight)', '25,000 put / 25,300 call (WEAK)'], ['Previous session H / L / C', '25,236 / 25,051 / 25,079.60'], ['Open trades on NIFTY', '2 contracts']];
    var groups = [['My trades', [['OPT', 'NIFTY 25200 CE', '+₹871'], ['OPT2', 'BANKNIFTY 56500 PE', '-₹693']]], ['Ideas', [['RELIANCE', 'RELIANCE', 'DECIDE']]], ['Indices', [['NIFTY', 'NIFTY 50', '25,184'], ['BANKNIFTY', 'NIFTY BANK', '56,412']]]];
    return {
      phaseText: LT[0], ageText: LT[1], agePill: LT[2], ageDot: LT[3], showFrozen: st.time === 'late' && (isIndex || showUnd),
      times: [['in', '11:42'], ['late', '15:20'], ['stale', 'stale']].map(function (t) { return { l: t[1], p: st.time === t[0] ? 'true' : 'false', pick: function () { put({ time: t[0] }); } }; }),
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      groups: groups.map(function (g) { return { l: g[0], items: g[1].map(function (x) { return { n: x[1], m: x[2], cur: st.sym === x[0] ? 'true' : 'false', pick: function () { put({ sym: x[0], series: 'prem' }); } }; }) }; }),
      symName: s[0] + (showUnd ? ' · underlying NIFTY' : ''), symKind: s[1], isOption: isOpt, premP: showUnd ? 'false' : 'true', undP: showUnd ? 'true' : 'false', setPrem: function () { put({ series: 'prem' }); }, setUnd: function () { put({ series: 'und' }); },
      ranges: ['1D', '5D', '1M', '3M', '6M', '1Y', '5Y', 'MAX'].map(function (r) { return { l: r, p: st.range === r ? 'true' : 'false', pick: function () { put({ range: r }); } }; }),
      tfs: ['1m', '5m', '15m', '1h', '1D', '1W'].map(function (t) { var ok = !(st.range === 'MAX' && ['1m', '5m', '15m'].indexOf(t) >= 0); return { l: t, p: st.tf === t ? 'true' : 'false', title: ok ? '' : t + ' is not offered for ' + st.range + ' (Kite intraday history limit)', pick: ok ? function () { put({ tf: t }); } : function () {} }; }),
      candles: candles, ema1: ema(9), ema2: ema(20), ema1Op: st.inds.e9 ? '1' : '0', ema2Op: st.inds.e20 ? '1' : '0',
      levels: LV.map(function (l) { return { label: l[0], style: 'top:' + yp(l[1]).toFixed(2) + '%;border-top-style:' + l[3] + ';border-color:' + l[2], tstyle: 'color:' + l[2] }; }),
      marks: st.sym === 'OPT' && !showUnd ? [{ ch: '▲', style: 'left:' + (40.5 / 64 * 100).toFixed(1) + '%;top:' + yp(118.2).toFixed(1) + '%;color:var(--up)', title: 'Your fill 118.20 x 65 at 11:12' }] : [],
      axis: [0, 1, 2, 3, 4].map(function (k) { return { v: fmt(hi - (hi - lo) * k / 4) }; }),
      vols: C.map(function (c) { return { h: 'height:' + (st.inds.vol && !(isIndex && !isOpt) ? c[4] : 0).toFixed(0) + '%' }; }),
      legend: s[0] + ' · ' + st.tf + ' · last ' + fmt(last) + ' · ' + (st.time === 'stale' ? 'as of 11:42:05' : '3 s'),
      chartAria: s[0] + ' candles, ' + st.tf + ', range ' + st.range + ', with ' + LV.map(function (l) { return l[0]; }).join(', '),
      inds: IND.map(function (i) { return { l: i[1], t: i[2], p: st.inds[i[0]] ? 'true' : 'false', pick: function () { var o = {}; for (var k in st.inds) o[k] = st.inds[k]; o[i[0]] = !o[i[0]]; put({ inds: o }); } }; }),
      vwapNote: isIndex ? 'Index VWAP: UNAVAILABLE (an index has no volume, D-002); NIFTY FUT VWAP when futures are added.' : 'VWAP from this instrument\\'s own volume, intraday only.',
      lvlGroups: [['pd', 'Previous day H/L/C'], ['orb', 'Opening range (15 min)'], ['swing', 'Swings'], ['trade', 'My trade'], ['idea', 'Idea / pick']].map(function (g) { return { l: g[1], p: st.lv[g[0]] ? 'true' : 'false', pick: function () { var o = {}; for (var k in st.lv) o[k] = st.lv[k]; o[g[0]] = !o[g[0]]; put({ lv: o }); } }; }),
      ctx: ctx.map(function (c) { return { k: c[0], v: c[1] }; }), ctxLink: isOpt ? 'Open the trade on the desk' : st.sym === 'RELIANCE' ? 'Open the idea on the desk' : 'Open Market insight for NIFTY'
    };
  }
}'''
write(F, 'Main.dc.html', page('Live chart', body, script, 1440, 1000, CSS))

pbody = '''<div class="app"><header class="ptop"><div style="display:flex;justify-content:space-between"><b>Live chart</b><span class="num">11:42</span></div><div class="chips" style="margin-top:6px"><span class="pill"><span class="dot"></span>Kite 3 s</span><span class="pill demo">DEMO</span></div></header>
  <div class="ptabs" role="group" aria-label="Symbol"><sc-for list="{{syms}}" as="s" hint-placeholder-count="3"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
  <div style="padding:8px 16px"><div class="card" style="padding:6px"><svg viewBox="0 0 358 240" role="img" aria-label="{{aria}}" style="width:100%;height:auto;display:block"><rect x="0" y="0" width="358" height="240" rx="6" style="fill:var(--plot)"></rect><polyline points="{{pts}}" fill="none" style="stroke:var(--tx)" stroke-width="1.6"></polyline></svg></div>
    <p class="note">One finger scrolls the page; two fingers pan and zoom; long-press for the crosshair. Rotate for full screen.</p><dl class="kv"><div><dt>Last</dt><dd>{{last}}</dd></div><div><dt>Timeframe</dt><dd>5m · 1D</dd></div></dl></div><div class="pfoot">DEMO DATA · reference only</div></div>'''
pscript = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { s: 'NIFTY' }; }
  renderVals() { var self = this, st = this.state; var L = { NIFTY: '25,184.30', '25200 CE': '131.60', RELIANCE: '1,416.50' };
    var seed = st.s.length, pts = []; for (var i = 0; i < 40; i++) pts.push((6 + i * 8.8).toFixed(1) + ',' + (130 - i * 1.4 + Math.sin(i * 0.8 + seed) * 18).toFixed(1));
    return { syms: Object.keys(L).map(function (k) { return { l: k, p: st.s === k ? 'true' : 'false', pick: function () { self.setState({ s: k }); } }; }), pts: pts.join(' '), last: L[st.s], aria: st.s + ' 5-minute line (DEMO)' }; }
}'''
write(F, 'Phone.dc.html', page('Chart phone', pbody, pscript, 390, 844))

gen_states.write(F, {'title': 'Chart states', 'h1': 'Live chart: data states', 'intro': 'The one chart-first page. It shows closed candles plus the last price with its age, never an inferred intrabar candle, and marks the closing-auction freeze on index charts.',
    'lanes_title': 'Candle lifecycle', 'lanes': [['Candle', 'Kite historical + last price', True, [['FORMING', 'not drawn; last price line with age', 'dec'], ['CLOSED', 'drawn', 'ok'], ['STALE', 'last price line amber with "as of"', 'act'], ['FROZEN', 'index 15:15-15:35 shaded', 'act']]]],
    'tiles_title': 'States', 'tiles': [
        ['No candles in the window', 'EMPTY', 't-info', 'NIFTY · 1D · holiday', 'grey', 'Says why (holiday or weekend, with the next session) instead of always suggesting a Kite reconnect.', ''],
        ['Kite not logged in', 'NO DATA', 't-act', 'Kite expired', 'amber', 'Then, and only then, "Log in on the live PC (Settings)".', ''],
        ['Oldest candle reached', 'END', 't-mute', 'Reached the oldest candles Kite has', 'grey', 'Scroll-back stops with that note.', ''],
        ['Timeframe not offered', 'DISABLED', 't-mute', '1m for MAX', 'grey', 'Disabled with the reason: Kite intraday history limits.', 'lib/chart-history.js.'],
        ['Index after 15:15', 'FROZEN', 't-act', 'NIFTY 15:20', 'amber', 'The 15:15-15:35 zone is shaded "index frozen (closing auction)"; option charts keep trading to 15:40.', 'RV-003.'],
        ['Weekly candles', 'BUILT', 't-info', '1W from daily candles', 'blue', 'Indicators show on 1D only; the note says so.', ''],
        ['Phone', 'TOUCH', 't-info', 'two fingers pan', 'blue', 'One finger scrolls the page; long-press crosshair; scroll-back by two-finger drag.', '']]})
t = dict(gen_teaching.PAGES['mi-design'])
t.update({'title': 'Chart teaching', 'h1': 'Live chart: teaching the user', 'intro': 'The chart teaches what each line is (indicator, level, your trade) and what it is not (a signal). Index VWAP is explained as unavailable.',
          'why': {'chip': 'VWAP', 'chipCls': 'chip t-act', 'text': 'Index VWAP is unavailable: an index has no traded volume (D-002). VWAP is shown for stocks, futures and options from their own volume.'},
          'tour': [['Rail', 'Your trades and ideas first, then indices; Ctrl K finds any symbol.'], ['Toolbar', 'Range and timeframe; a disabled timeframe says why.'], ['Premium or underlying', 'For an option, switch to the underlying to see the trigger and invalidation.'], ['Levels', 'Previous day, opening range, your trade, the idea: read-only lines.'], ['Wheel', 'Plain wheel scrolls the page; Ctrl + wheel zooms.']]})
gen_teaching.write(F, t)
