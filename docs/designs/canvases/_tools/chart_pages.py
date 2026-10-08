"""Live chart canvas (T-398). Revision 2 (8 Oct 2026) applies docs/reviews/2026-10/ux-T-398-review.md: trade lines from
fills (open average, first entry, every fill, stop at entry and stop now, fills as of), the closing-auction freeze on
index, CAS stock and underlying views (zone ends at now, auction candles hollow, last continuous vs official close),
the shipped range x timeframe matrix with visible reasons, forming vs closed candles and a quote-time age, indicator
rules per series, a keyboard crosshair with an aria-live readout plus a levels / last-20-candles table, and teaching
built for this page. Wording follows the shipped chart v2 (components/chart-v2/model.js). All prices are DEMO."""
from ds_build import page, write, canvas, STD_BOARDS
import gen_teaching
import gen_states
import json
import os

# The canvases live one level above _tools: point every writer there (ds_build.ROOT is _tools itself).
import ds_build
_CANVASES = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ds_build.ROOT = gen_states.ROOT = gen_teaching.ROOT = _CANVASES

F = 'live-chart'
canvas(F, 'Live Chart Redesign', STD_BOARDS(1080))
CSS = '''
.cwrap{display:grid;grid-template-columns:minmax(200px,240px) minmax(0,1fr) minmax(220px,270px);gap:10px;margin-top:10px;align-items:stretch}
.rail{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:4px;min-width:0}
.rail .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:6px 4px 2px;font-weight:600}
.rail button{display:flex;justify-content:space-between;gap:6px;text-align:left;background:transparent;border:0;color:var(--tx);padding:6px 8px;border-radius:6px;cursor:pointer;font-size:13px;min-height:32px}
.rail button[aria-current="true"]{background:var(--s3);font-weight:600}
.rail button small{color:var(--dim);font-family:"IBM Plex Mono",monospace;text-align:right}
.tool{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;background:var(--s1);border:1px solid var(--line);border-radius:8px 8px 0 0;padding:6px 8px}
.seg button[aria-disabled="true"]{color:var(--dis);cursor:not-allowed;text-decoration:line-through;background:transparent}
.chip[aria-disabled="true"]{cursor:not-allowed;border-style:dashed;color:var(--dis)}
.tfwhy{margin:0;padding:4px 8px;background:var(--s1);border-left:1px solid var(--line);border-right:1px solid var(--line);font-size:12px;color:var(--mu)}
.plotbox{background:var(--plot);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px;position:relative;height:min(62vh,560px);min-height:380px;overflow:hidden}
.plotbox:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
.plot{position:absolute;left:8px;right:70px;top:10px}
.cdl{position:absolute;transform:translateX(-50%)}
.cdl i{position:absolute;left:50%;width:1px;background:var(--mu);transform:translateX(-50%)}
.cdl b{position:absolute;left:0;right:0;border-radius:1px}
.lvl{position:absolute;left:0;right:-62px;height:0;border-top:1px solid;pointer-events:none}
.lvl span{position:absolute;right:0;top:-9px;font-family:"IBM Plex Mono",monospace;font-size:10.5px;line-height:16px;padding:0 4px;border-radius:3px;background:var(--plot);white-space:nowrap}
.mk{position:absolute;transform:translate(-50%,-50%);font-size:12px;font-weight:700;line-height:1}
.frz{position:absolute;top:0;bottom:0;background:repeating-linear-gradient(135deg,rgba(242,181,68,.12) 0 6px,transparent 6px 12px);border-left:1px dashed var(--act);border-right:1px dashed var(--act)}
.frz span{position:absolute;top:4px;right:4px;font-size:10.5px;color:var(--act);background:var(--plot);padding:0 4px;border-radius:3px;white-space:nowrap}
.xh{position:absolute;top:0;bottom:0;width:0;border-left:1px dashed var(--line2);pointer-events:none}
.vol{position:absolute;left:8px;right:70px;height:40px;display:flex;align-items:flex-end;gap:0}
.vol i{display:block;background:var(--line2);position:absolute;bottom:0;transform:translateX(-50%)}
.pane{position:absolute;left:8px;right:70px;height:52px;border-top:1px solid var(--line)}
.pane span{position:absolute;left:4px;top:2px;font-family:"IBM Plex Mono",monospace;font-size:10.5px;color:var(--mu)}
.pane svg{position:absolute;inset:0;width:100%;height:100%}
.axis{position:absolute;right:4px;top:10px;width:60px;display:flex;flex-direction:column;justify-content:space-between;font-family:"IBM Plex Mono",monospace;font-size:10.5px;color:var(--dim);text-align:right}
.xaxis{position:absolute;left:8px;right:70px;height:14px;font-family:"IBM Plex Mono",monospace;font-size:10.5px;color:var(--dim)}
.xaxis span{position:absolute;transform:translateX(-50%)}
.legend{position:absolute;left:14px;top:12px;right:80px;font-family:"IBM Plex Mono",monospace;font-size:11.5px;color:var(--mu);background:var(--plot);padding:2px 6px;border-radius:4px;opacity:.94}
.readout{margin:0;padding:5px 8px;font-family:"IBM Plex Mono",monospace;font-size:12px;color:var(--tx);background:var(--s1);border:1px solid var(--line);border-top:0;border-radius:0 0 8px 8px}
.svgov{position:absolute;inset:0;width:100%;height:100%}
.frozenbar{margin:0;padding:6px 8px;font-size:12.5px;color:var(--act);background:var(--actBg);border-left:1px solid var(--actL);border-right:1px solid var(--actL)}
.ttl{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr);gap:10px;margin-top:8px}
.ctxnotes{margin:6px 0 0;padding-left:16px;font-size:12px;color:var(--mu)}
@media (max-width:1180px){.cwrap{grid-template-columns:minmax(0,1fr)}.ttl{grid-template-columns:minmax(0,1fr)}}
'''

# Shared JS: a DEMO price path pinned to anchor prices (so fills, LTP and levels agree), indicators on closed candles.
JS_HELP = r'''
function interp(anchors, x) { if (x <= anchors[0][0]) return anchors[0][1]; for (var k = 1; k < anchors.length; k++) { if (x <= anchors[k][0]) { var a = anchors[k - 1], b = anchors[k]; return a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]); } } return anchors[anchors.length - 1][1]; }
function pathFor(seed, n, anchors, amp) {
  var nz = function (i) { return (Math.sin(i * 0.7 + seed) + 0.8 * Math.sin(i * 0.23 + seed * 3) + 0.5 * Math.sin(i * 1.9 + seed * 0.5)) * amp * 0.5; };
  var na = anchors.map(function (a) { return [a[0], nz(a[0])]; });
  var out = [], prev = null;
  for (var i = 0; i < n; i++) { var c = interp(anchors, i + 1) + nz(i + 1) - interp(na, i + 1); var o = prev === null ? interp(anchors, i) : prev;
    var h = Math.max(o, c) + Math.abs(Math.sin(i * 1.1 + seed)) * amp * 0.6, l = Math.min(o, c) - Math.abs(Math.cos(i * 1.3 + seed)) * amp * 0.6;
    out.push([o, h, l, c, Math.round(800 + Math.abs(Math.sin(i * 0.5 + seed)) * 2400)]); prev = c; }
  return out;
}
function emaArr(C, k) { var a = 2 / (k + 1), e = null; return C.map(function (c) { e = e === null ? c[3] : c[3] * a + e * (1 - a); return e; }); }
function smaSd(C, k, i) { var s = 0, q = 0; for (var j = i - k + 1; j <= i; j++) { s += C[j][3]; } var m = s / k; for (var j2 = i - k + 1; j2 <= i; j2++) { q += Math.pow(C[j2][3] - m, 2); } return [m, Math.sqrt(q / k)]; }
function rsiArr(C, k) { var out = [], g = 0, l = 0; for (var i = 1; i < C.length; i++) { var d = C[i][3] - C[i - 1][3], up = Math.max(d, 0), dn = Math.max(-d, 0);
  if (i <= k) { g += up / k; l += dn / k; } else { g = (g * (k - 1) + up) / k; l = (l * (k - 1) + dn) / k; } out[i] = i >= k ? (l === 0 ? 100 : 100 - 100 / (1 + g / l)) : null; } return out; }
function trArr(C) { return C.map(function (c, i) { return i === 0 ? c[1] - c[2] : Math.max(c[1] - c[2], Math.abs(c[1] - C[i - 1][3]), Math.abs(c[2] - C[i - 1][3])); }); }
function atrArr(C, k) { var tr = trArr(C), out = [], a = 0; for (var i = 0; i < C.length; i++) { if (i < k) { a += tr[i] / k; out[i] = i === k - 1 ? a : null; } else { a = (a * (k - 1) + tr[i]) / k; out[i] = a; } } return out; }
function adxArr(C, k) { var tr = trArr(C), out = [], sTr = 0, sP = 0, sM = 0, dx = [], adx = null;
  for (var i = 1; i < C.length; i++) { var upM = C[i][1] - C[i - 1][1], dnM = C[i - 1][2] - C[i][2], p = upM > dnM && upM > 0 ? upM : 0, m = dnM > upM && dnM > 0 ? dnM : 0;
    if (i <= k) { sTr += tr[i]; sP += p; sM += m; } else { sTr = sTr - sTr / k + tr[i]; sP = sP - sP / k + p; sM = sM - sM / k + m; }
    if (i >= k) { var pdi = 100 * sP / sTr, mdi = 100 * sM / sTr, d = pdi + mdi === 0 ? 0 : 100 * Math.abs(pdi - mdi) / (pdi + mdi); dx.push(d);
      if (dx.length === k) adx = dx.reduce(function (s, v) { return s + v; }, 0) / k; else if (dx.length > k) adx = (adx * (k - 1) + d) / k; }
    out[i] = adx; } return out; }
function fmtP(v) { return Math.abs(v) >= 1000 ? v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : v.toFixed(2); }
function rupees(v) { return (v < 0 ? '-' : '+') + '₹' + Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
function hm(min) { var t = 555 + min, h = Math.floor(t / 60), m = Math.round(t % 60); return (h < 10 ? '0' : '') + h + ':' + (m < 10 ? '0' : '') + m; }
'''

# Symbols: name, kind line, series type (index | cas | option), DEMO anchors [session minute, price], noise amplitude,
# underlying key, lot, fills [minute, side, qty, price], my levels, idea levels. Session minute 0 = 09:15 IST.
SYM = {
    'OPT': {'name': 'NIFTY 13 Oct 25200 CE', 'rail': 'NIFTY 13 Oct 25200 CE', 'kind': 'option · weekly · exp Tue 13 Oct · lot 65', 'type': 'option', 'und': 'NIFTY',
            'anchors': [[0, 112.6], [60, 114.2], [117, 117.4], [131, 119.0], [147, 131.6], [200, 133.0], [360, 136.2], [385, 137.1]], 'amp': 1.1,
            'fills': [[117, 'BUY', 65, 117.40], [131, 'BUY', 65, 119.00]], 'mine': {'stopEntry': 108.00, 'stopNow': 104.00, 'targets': [140.00]},
            'undInv': ['MY INVALIDATION 25,120.00 (underlying points)', 25120.0]},
    'OPT2': {'name': 'BANKNIFTY 27 Oct 56500 PE', 'rail': 'BANKNIFTY 27 Oct 56500 PE', 'kind': 'option · monthly · exp Tue 27 Oct · lot 30', 'type': 'option', 'und': 'BANKNIFTY',
             'anchors': [[0, 200.4], [26, 198.0], [65, 203.6], [97, 205.5], [120, 192.0], [147, 182.4], [360, 179.8], [385, 179.1]], 'amp': 1.6,
             'fills': [[26, 'BUY', 30, 198.00], [65, 'SELL', 30, 203.60], [97, 'BUY', 30, 205.50]], 'mine': {'stopEntry': 184.00, 'stopNow': None, 'targets': [246.00]},
             'undInv': ['MY INVALIDATION 56,700.00 (underlying points)', 56700.0]},
    'RELIANCE': {'name': 'RELIANCE', 'rail': 'RELIANCE', 'kind': 'stock · NSE · F&O stock: closing auction 15:15-15:35', 'type': 'cas',
                 'anchors': [[0, 1401.2], [60, 1406.0], [147, 1416.5], [250, 1414.0], [360, 1419.2], [375, 1418.6]], 'amp': 1.4,
                 'idea': [['IDEA TRIGGER 1,418.00 (underlying)', 1418.0], ['IDEA INVALID BELOW 1,404.00', 1404.0]]},
    'NIFTY': {'name': 'NIFTY 50', 'rail': 'NIFTY 50', 'kind': 'index · Kite candles', 'type': 'index',
              'anchors': [[0, 25090.0], [60, 25121.0], [147, 25184.3], [250, 25171.0], [360, 25198.4], [375, 25201.0]], 'amp': 9},
    'BANKNIFTY': {'name': 'NIFTY BANK', 'rail': 'NIFTY BANK', 'kind': 'index · Kite candles', 'type': 'index',
                  'anchors': [[0, 56520.0], [60, 56488.0], [147, 56412.0], [250, 56380.0], [360, 56440.0], [375, 56452.0]], 'amp': 22},
    'FINNIFTY': {'name': 'NIFTY FIN SERVICE', 'rail': 'NIFTY FIN SERVICE', 'kind': 'index · Kite candles', 'type': 'index',
                 'anchors': [[0, 26810.0], [60, 26835.0], [147, 26862.0], [250, 26850.0], [360, 26871.0], [375, 26874.0]], 'amp': 10},
}
# Previous session H / L / official close (DEMO; NIFTY's match the Market insight canvas).
PREV = {'NIFTY': [25236.0, 25051.0, 25079.6], 'BANKNIFTY': [56610.0, 56290.0, 56498.0], 'FINNIFTY': [26920.0, 26780.0, 26801.0], 'RELIANCE': [1409.8, 1392.4, 1400.1],
        'OPT': [121.4, 101.2, 112.9], 'OPT2': [214.0, 188.5, 201.2]}

body = '''<div class="page">
  <header class="strip"><span class="pill">{{phaseText}}</span><span class="{{agePill}}"><span class="{{ageDot}}"></span>{{ageText}}</span>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{times}}" as="t" hint-placeholder-count="4"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <div class="spacer"></div><button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><span class="pill demo">DEMO DATA</span></header>
  <div class="cwrap">
    <nav class="rail" aria-label="Symbols"><label class="note" for="sym" style="margin:0 4px">Find a symbol (Ctrl K)</label><input id="sym" class="pill" style="border-radius:6px;padding:6px 8px;background:var(--s2)" value=""></input>
      <p class="note" style="margin:2px 4px">Opens on your most recent open trade, else NIFTY 50.</p>
      <sc-for list="{{groups}}" as="g" hint-placeholder-count="3"><span class="lbl">{{g.l}}</span><sc-for list="{{g.items}}" as="s" hint-placeholder-count="3"><button type="button" aria-current="{{s.cur}}" onClick="{{s.pick}}"><span>{{s.n}}</span><small>{{s.m}}</small></button></sc-for></sc-for>
      <p class="note" style="margin:4px">Trade P&amp;L is gross, before charges, from your Kite fills.</p></nav>
    <section aria-label="Chart">
      <div class="tool">
        <b style="font-size:14px">{{symName}}</b><span class="c-dim" style="font-size:12px">{{symKind}}</span>
        <sc-if value="{{isOption}}" hint-placeholder-val="{{false}}"><div class="seg" role="group" aria-label="Series"><button type="button" aria-pressed="{{premP}}" onClick="{{setPrem}}">Premium</button><button type="button" aria-pressed="{{undP}}" onClick="{{setUnd}}">Underlying</button></div></sc-if>
        <div class="seg" role="group" aria-label="Range"><sc-for list="{{ranges}}" as="r" hint-placeholder-count="8"><button type="button" aria-pressed="{{r.p}}" onClick="{{r.pick}}">{{r.l}}</button></sc-for></div>
        <div class="seg" role="group" aria-label="Timeframe"><sc-for list="{{tfs}}" as="t" hint-placeholder-count="6"><button type="button" aria-pressed="{{t.p}}" aria-disabled="{{t.dis}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
        <button type="button" class="btn" onClick="{{refresh}}">Refresh</button>
      </div>
      <p class="tfwhy" id="tfwhy">{{tfWhy}}</p>
      <sc-if value="{{frozenNote}}" hint-placeholder-val="{{false}}"><p class="frozenbar" role="status">{{frozenText}}</p></sc-if>
      <div class="plotbox" role="img" tabindex="0" aria-label="{{chartAria}}" aria-describedby="readout" onKeyDown="{{onKey}}">
        <div class="plot" style="{{plotStyle}}">
          <sc-if value="{{showFrozen}}" hint-placeholder-val="{{false}}"><div class="frz" style="{{frzStyle}}"><span>{{frzLabel}}</span></div></sc-if>
          <sc-for list="{{candles}}" as="c" hint-placeholder-count="29"><div class="cdl" style="{{c.pos}}"><i style="{{c.wick}}"></i><b style="{{c.body}}"></b></div></sc-for>
          <svg class="svgov" viewBox="0 0 1000 400" preserveAspectRatio="none" aria-hidden="true">''' + ''.join('<polyline points="{{l%d.pts}}" fill="none" style="{{l%d.st}}" stroke-width="1.4" vector-effect="non-scaling-stroke"></polyline>' % (i, i) for i in range(7)) + '''</svg>
          <sc-for list="{{levels}}" as="l" hint-placeholder-count="6"><div class="lvl" style="{{l.style}}"><span style="{{l.tstyle}}">{{l.label}}</span></div></sc-for>
          <sc-for list="{{marks}}" as="m" hint-placeholder-count="2"><span class="mk" style="{{m.style}}" title="{{m.title}}">{{m.ch}}</span></sc-for>
          <div class="xh" style="{{xhStyle}}"></div>
        </div>
        <div class="axis" style="{{axisStyle}}"><sc-for list="{{axis}}" as="a" hint-placeholder-count="5"><span>{{a.v}}</span></sc-for></div>
        <div class="xaxis" style="{{xaxisStyle}}"><sc-for list="{{xticks}}" as="x" hint-placeholder-count="5"><span style="{{x.s}}">{{x.l}}</span></sc-for></div>
        <sc-if value="{{showVol}}" hint-placeholder-val="{{true}}"><div class="vol" style="{{volStyle}}" aria-hidden="true"><sc-for list="{{vols}}" as="v" hint-placeholder-count="29"><i style="{{v.h}}"></i></sc-for></div></sc-if>
        <sc-for list="{{panes}}" as="p" hint-placeholder-count="1"><div class="pane" style="{{p.style}}" aria-hidden="true"><span>{{p.l}}</span><svg viewBox="0 0 1000 100" preserveAspectRatio="none"><polyline points="{{p.pts}}" fill="none" style="{{p.st}}" stroke-width="1.3" vector-effect="non-scaling-stroke"></polyline></svg></div></sc-for>
        <div class="legend">{{legend}}</div>
      </div>
      <p class="readout" id="readout" aria-live="polite">{{readout}}</p>
      <div class="chips" style="margin-top:6px"><button type="button" class="btn" aria-expanded="{{tableP}}" onClick="{{toggleTable}}">Levels and last 20 candles (table)</button><span class="note" style="margin:0;align-self:center">Click the chart (or Tab to it), then Left / Right step one candle, Home / End jump; the line above reads the candle.</span></div>
      <sc-if value="{{showTable}}" hint-placeholder-val="{{false}}"><div class="ttl">
        <section class="card"><h3>Levels <span class="from">read-only</span></h3><table class="tbl"><thead><tr><th>Level</th><th class="n">Price</th></tr></thead><tbody><sc-for list="{{lvlRows}}" as="r" hint-placeholder-count="6"><tr><td>{{r.k}}</td><td class="n">{{r.v}}</td></tr></sc-for></tbody></table></section>
        <section class="card"><h3>Last 20 closed candles <span class="from">{{tblFrom}}</span></h3><div class="wrapx"><table class="tbl"><thead><tr><th>Time</th><th class="n">Open</th><th class="n">High</th><th class="n">Low</th><th class="n">Close</th><th class="n">Volume</th></tr></thead><tbody><sc-for list="{{candleRows}}" as="r" hint-placeholder-count="8"><tr><td>{{r.t}}</td><td class="n">{{r.o}}</td><td class="n">{{r.h}}</td><td class="n">{{r.l}}</td><td class="n">{{r.c}}</td><td class="n">{{r.v}}</td></tr></sc-for></tbody></table></div></section>
      </div></sc-if>
      <sc-if value="{{learn}}" hint-placeholder-val="{{false}}"><p class="learnline">Candles are drawn only once closed; the line at the right edge is the last price with its age. Lines marked MY come from your Kite fills and the Tracker; they are read-only and never an instruction.</p></sc-if>
      <p class="note">Plain wheel scrolls the page; Ctrl + wheel zooms; click the chart to focus (Esc releases); drag right for older candles (on a phone, two fingers). Refreshes every 60 s on intraday candles and hourly on 1D and 1W while the tab is visible, and again when you come back to the tab. Levels are read-only.</p>
    </section>
    <aside class="stack" aria-label="Context">
      <section class="card"><h3>Indicators <span class="from">closed candles only</span></h3><div class="chips"><sc-for list="{{inds}}" as="i" hint-placeholder-count="11"><button type="button" class="chip" aria-pressed="{{i.p}}" aria-disabled="{{i.dis}}" onClick="{{i.pick}}">{{i.l}}</button></sc-for></div>
        <ul class="ctxnotes"><sc-for list="{{indNotes}}" as="n" hint-placeholder-count="2"><li>{{n.t}}</li></sc-for></ul></section>
      <section class="card"><h3>Levels</h3><div class="chips"><sc-for list="{{lvlGroups}}" as="g" hint-placeholder-count="7"><button type="button" class="chip" aria-pressed="{{g.p}}" onClick="{{g.pick}}">{{g.l}}</button></sc-for></div>
        <p class="note">A level outside the visible price range is listed in the table, not squeezed onto the chart.</p></section>
      <section class="card"><h3>On this symbol</h3><dl class="kv" style="grid-template-columns:1fr"><sc-for list="{{ctx}}" as="c" hint-placeholder-count="4"><div><dt>{{c.k}}</dt><dd>{{c.v}}</dd></div></sc-for></dl>
        <ul class="ctxnotes"><sc-for list="{{ctxNotes}}" as="n" hint-placeholder-count="1"><li>{{n.t}}</li></sc-for></ul><a class="btn" style="margin-top:6px" href="#desk">{{ctxLink}}</a></section>
    </aside>
  </div>
  <div class="foot"><span>DEMO DATA · prototype of T-398 (revision 2, after the trader and UX review)</span><span>Research and monitoring only; not a buy or sell signal. MarketMind places no orders.</span></div>
</div>'''

script = ('''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { sym: 'OPT', tf: '5minute', range: '1D', series: 'prem', inds: { ema9: true, ema20: true, ema50: false, ema200: false, vwap: true, bb: false, volume: true, rsi14: false, atr14: false, adx14: false }, lv: { prev: true, orb: true, swing: true, long: true, range: false, idea: true, mine: true }, time: 'in', learn: false, cx: -1, table: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var SYM = __SYM__, PREV = __PREV__;
''' + JS_HELP + '''
    var s = SYM[st.sym], isOpt = s.type === 'option', showUnd = isOpt && st.series === 'und';
    var key = showUnd ? s.und : st.sym, ser = SYM[key];
    var seriesIndex = ser.type === 'index', freezable = ser.type !== 'option';
    var TF = { minute: ['1m', 1], '5minute': ['5m', 5], '15minute': ['15m', 15], '60minute': ['1h', 60], day: ['1D', 0], week: ['1W (built from daily)', 0] };
    var RT = { '1D': ['minute', '5minute', '15minute', '60minute'], '5D': ['minute', '5minute', '15minute', '60minute', 'day'], '1M': ['5minute', '15minute', '60minute', 'day'], '3M': ['15minute', '60minute', 'day', 'week'], '6M': ['60minute', 'day', 'week'], '1Y': ['60minute', 'day', 'week'], '5Y': ['day', 'week'], MAX: ['day', 'week'] };
    var DEF = { '1D': '5minute', '5D': '15minute', '1M': '60minute', '3M': 'day', '6M': 'day', '1Y': 'day', '5Y': 'week', MAX: 'week' };
    var WHY = { minute: 'Kite limits intraday history per request', '5minute': 'Kite limits intraday history per request', '15minute': 'Kite limits intraday history per request', '60minute': 'Kite limits intraday history per request', day: 'a 1D range is a single day candle', week: 'weekly candles are built from day candles over longer ranges' };
    var T = { in: { now: 147, q: 147, qs: '11:41:58', age: '4 s', phase: 'IN SESSION 11:42' }, late: { now: 365, q: 364.95, qs: '15:19:57', age: '3 s', phase: '15:20 · closing auction 15:15-15:35 (index and F&O stocks) · F&O trades to 15:40' },
      post: { now: 395, q: 395, qs: '', age: '', phase: '15:50 · closed · official close known at 15:35 (CAS)' }, stale: { now: 149, q: 147, qs: '11:42:05', age: '2 min', phase: 'IN SESSION 11:44' } }[st.time];
    var tfId = RT[st.range].indexOf(st.tf) >= 0 ? st.tf : DEF[st.range], tfMin = TF[tfId][1], intraday1D = st.range === '1D' && tfMin > 0;
    var sessEnd = ser.type === 'option' ? 385 : 375;
    var nowMin = Math.min(T.now, sessEnd), auction = freezable && st.time === 'late';
    var C, xOf, slots, n, startMin = [];
    if (intraday1D) {
      n = Math.floor(nowMin / tfMin); if (st.time === 'post') n = Math.ceil(sessEnd / tfMin);
      slots = Math.ceil(sessEnd / tfMin); C = pathFor(key.length * 7 + tfMin, n, ser.anchors.map(function (a) { return [a[0] / tfMin, a[1]]; }), ser.amp * Math.sqrt(tfMin / 5));
      for (var i0 = 0; i0 < n; i0++) startMin.push(i0 * tfMin);
      xOf = function (i) { return (i + 0.5) / slots * 100; };
    } else {
      var sess = { '1D': 1, '5D': 5, '1M': 22, '3M': 63, '6M': 126, '1Y': 248, '5Y': 1240, MAX: 1240 }[st.range];
      var per = { minute: 375, '5minute': 75, '15minute': 25, '60minute': 7, day: 1, week: 0.2 }[tfId];
      n = Math.max(2, Math.min(90, Math.round(sess * per))); slots = n;
      var endP = interp(ser.anchors, nowMin), drift = { '5D': 0.012, '1M': 0.03, '3M': 0.06, '6M': 0.09, '1Y': 0.14, '5Y': 0.5, MAX: 0.6 }[st.range] || 0.01;
      C = pathFor(key.length * 5 + n, n, [[0, endP * (1 - drift)], [n * 0.6, endP * (1 + drift * 0.3)], [n, endP]], ser.amp * (tfId === 'day' ? 3 : tfId === 'week' ? 6 : 1.5));
      xOf = function (i) { return (i + 0.5) / n * 100; };
    }
    var ltp = interp(ser.anchors, T.q);
    var inAuction = function (i) { return intraday1D && freezable && startMin[i] >= 360; };
    // levels
    var LV = [], LVall = [];
    var addL = function (grp, label, price, color, style, w) { var r = { g: grp, label: label, p: price, color: color, style: style, w: w || 1 }; LVall.push(r); if (st.lv[grp]) LV.push(r); };
    var pv = PREV[key];
    if (pv) { addL('prev', 'PDH ' + fmtP(pv[0]), pv[0], 'var(--info)', 'dashed'); addL('prev', 'PDL ' + fmtP(pv[1]), pv[1], 'var(--info)', 'dashed'); addL('prev', 'PDC ' + fmtP(pv[2]) + ' (official close)', pv[2], 'var(--info)', 'dotted'); }
    if (intraday1D && n * tfMin >= 15) { var orH = -1e9, orL = 1e9; for (var j = 0; j < n && startMin[j] < 15; j++) { orH = Math.max(orH, C[j][1]); orL = Math.min(orL, C[j][2]); } addL('orb', 'OR HIGH ' + fmtP(orH) + ' (09:15-09:30)', orH, 'var(--mu)', 'dotted'); addL('orb', 'OR LOW ' + fmtP(orL), orL, 'var(--mu)', 'dotted'); }
    var sh = null, sl = null; for (var k2 = 2; k2 < n - 2; k2++) { if (C[k2][1] >= Math.max(C[k2 - 1][1], C[k2 - 2][1], C[k2 + 1][1], C[k2 + 2][1])) sh = C[k2][1]; if (C[k2][2] <= Math.min(C[k2 - 1][2], C[k2 - 2][2], C[k2 + 1][2], C[k2 + 2][2])) sl = C[k2][2]; }
    if (sh !== null) addL('swing', 'SH ' + fmtP(sh), sh, 'var(--dim)', 'dotted'); if (sl !== null) addL('swing', 'SL ' + fmtP(sl), sl, 'var(--dim)', 'dotted');
    if (pv) { addL('long', '20D H ' + fmtP(pv[0] * 1.021), pv[0] * 1.021, 'var(--dim)', 'dashed'); addL('long', '52W L ' + fmtP(pv[1] * 0.88), pv[1] * 0.88, 'var(--dim)', 'dashed'); }
    var vh = Math.max.apply(null, C.map(function (c) { return c[1]; })), vl = Math.min.apply(null, C.map(function (c) { return c[2]; }));
    addL('range', 'RANGE H ' + fmtP(vh), vh, 'var(--mu)', 'dashed'); addL('range', 'RANGE L ' + fmtP(vl), vl, 'var(--mu)', 'dashed');
    if (s.idea && !isOpt) s.idea.forEach(function (x, i) { addL('idea', x[0], x[1], i === 0 ? 'var(--act)' : 'var(--crit)', i === 0 ? 'dashed' : 'dotted'); });
    var fills = s.fills || [], openQty = 0, openCost = 0, firstEntry = null, closedLegs = [];
    if (isOpt) { var lots = []; fills.forEach(function (f) { if (f[0] > nowMin && st.time !== 'post') return; if (f[1] === 'BUY') { lots.push([f[2], f[3], f[0]]); } else { var q = f[2]; while (q > 0 && lots.length) { var l0 = lots[0], take = Math.min(q, l0[0]); closedLegs.push([take, l0[1], f[3], f[0]]); l0[0] -= take; q -= take; if (l0[0] === 0) lots.shift(); } } });
      lots.forEach(function (l) { openQty += l[0]; openCost += l[0] * l[1]; if (firstEntry === null) firstEntry = [l[1], l[2]]; }); }
    var openFills = isOpt ? fills.filter(function (f) { return f[1] === 'BUY' && (firstEntry && f[0] >= firstEntry[1]); }).length : 0;
    var avg = openQty ? openCost / openQty : null, m = s.mine;
    if (isOpt && !showUnd && avg !== null) {
      addL('mine', 'MY OPEN AVG ' + fmtP(avg) + ' (' + openFills + ' fill' + (openFills === 1 ? '' : 's') + ')', avg, 'var(--dec)', 'solid', 2);
      if (Math.abs(firstEntry[0] - avg) > 0.001) addL('mine', 'MY FIRST ENTRY ' + fmtP(firstEntry[0]), firstEntry[0], 'var(--dec)', 'dotted');
      addL('mine', 'MY STOP AT ENTRY ' + fmtP(m.stopEntry), m.stopEntry, 'var(--crit)', 'solid', 2);
      if (m.stopNow !== null) addL('mine', 'MY STOP NOW ' + fmtP(m.stopNow), m.stopNow, 'var(--crit)', 'dashed');
      m.targets.forEach(function (t, i) { addL('mine', 'MY T' + (i + 1) + ' ' + fmtP(t), t, 'var(--up)', 'dotted'); });
    }
    if (showUnd) addL('mine', s.undInv[0], s.undInv[1], 'var(--crit)', 'dotted');
    var closeMarks = intraday1D && freezable && st.time === 'post' && n > 0;
    if (closeMarks) { var cont = null; for (var q2 = 0; q2 < n; q2++) if (startMin[q2] + tfMin <= 360) cont = C[q2][3]; LVall.push({ g: 'prev', label: 'LAST CONTINUOUS 15:15 ' + fmtP(cont), p: cont, color: 'var(--mu)', style: 'dashed', w: 1 }); LV.push(LVall[LVall.length - 1]);
      LVall.push({ g: 'prev', label: 'OFFICIAL CLOSE 15:35 ' + fmtP(C[n - 1][3]), p: C[n - 1][3], color: 'var(--act)', style: 'solid', w: 1 }); LV.push(LVall[LVall.length - 1]); }
    var stale = st.time === 'stale';
    var ltpLine = st.time === 'post' ? null : { label: 'LAST ' + fmtP(ltp) + (auction ? ' · FROZEN' : stale ? ' · STALE' : ' · ' + T.age), p: ltp, color: stale || auction ? 'var(--act)' : 'var(--tx)', style: 'dashed', w: 1 };
    // y scale from candles plus drawn levels that sit near the candles
    var cand = []; C.forEach(function (c) { cand.push(c[1], c[2]); }); var lo0 = Math.min.apply(null, cand), hi0 = Math.max.apply(null, cand), span0 = hi0 - lo0;
    var near = LV.filter(function (l) { return l.p >= lo0 - span0 * 1.2 && l.p <= hi0 + span0 * 1.2; });
    var all = cand.concat(near.map(function (l) { return l.p; })); if (ltpLine) all.push(ltpLine.p);
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    var yp = function (v) { return (hi - v) / (hi - lo) * 100; };
    var bw = Math.max(0.25, Math.min(1.4, 70 / slots));
    var candles = C.map(function (c, i) { var up = c[3] >= c[0], au = inAuction(i);
      return { pos: 'left:' + xOf(i).toFixed(3) + '%;top:0;bottom:0;width:' + bw.toFixed(2) + '%', wick: 'top:' + yp(c[1]).toFixed(2) + '%;height:' + (yp(c[2]) - yp(c[1])).toFixed(2) + '%',
        body: 'top:' + yp(Math.max(c[0], c[3])).toFixed(2) + '%;height:' + Math.max(0.4, yp(Math.min(c[0], c[3])) - yp(Math.max(c[0], c[3]))).toFixed(2) + '%;' + (au ? 'background:transparent;border:1px dashed var(--act)' : 'background:' + (up ? 'var(--up)' : 'var(--down)')) }; });
    // indicators (closed candles; index series: no volume, no VWAP; VWAP intraday only; weekly: 1D only)
    var weekly = tfId === 'week';
    var rules = { volume: seriesIndex ? 'Volume: an index has no traded volume (T-364).' : '', vwap: seriesIndex ? 'VWAP: UNAVAILABLE for an index (no traded volume, T-364), also in an index option\\'s underlying view.' : (tfMin === 0 ? 'VWAP is intraday only (it restarts each IST session); not drawn on day or week candles.' : ''), other: weekly ? 'Weekly candles are built from daily: indicators are drawn on 1D only.' : '' };
    var IND = [['ema9', 'EMA 9', 'other', 9, 'var(--dec)'], ['ema20', 'EMA 20', 'other', 20, 'var(--act)'], ['ema50', 'EMA 50', 'other', 50, 'var(--info)'], ['ema200', 'EMA 200', 'other', 200, 'var(--ok)'], ['vwap', 'VWAP', 'vwap'], ['bb', 'Bollinger 20,2', 'other'], ['volume', 'Volume', 'volume'], ['rsi14', 'RSI 14 (pane)', 'other'], ['atr14', 'ATR 14 (pane)', 'other'], ['adx14', 'ADX 14 (pane)', 'other']];
    var on = function (id, r) { return st.inds[id] && !rules[r]; };
    var pts = function (arr) { var o = []; arr.forEach(function (v, i) { if (v !== null && v !== undefined) o.push((xOf(i) * 10).toFixed(1) + ',' + (yp(v) * 4).toFixed(1)); }); return o.join(' '); };
    var lines = [], notes = [], NOL = { pts: '', st: 'stroke:none' };
    IND.slice(0, 4).forEach(function (d) { if (!on(d[0], 'other')) return; if (n < d[3]) { notes.push(d[1] + ': needs ' + d[3] + ' closed candles; ' + n + ' in view (not drawn).'); return; } var e = emaArr(C, d[3]).map(function (v, i) { return i >= d[3] - 1 ? v : null; }); lines.push({ pts: pts(e), st: 'stroke:' + d[4] }); });
    if (on('vwap', 'vwap') && intraday1D) { var pv2 = 0, vv = 0; lines.push({ pts: pts(C.map(function (c) { pv2 += (c[1] + c[2] + c[3]) / 3 * c[4]; vv += c[4]; return pv2 / vv; })), st: 'stroke:var(--demo);stroke-dasharray:4 3' }); }
    if (on('bb', 'other')) { if (n < 20) notes.push('Bollinger 20,2: needs 20 closed candles; ' + n + ' in view.'); else { var up = [], dn = []; C.forEach(function (c, i) { if (i < 19) { up.push(null); dn.push(null); return; } var md = smaSd(C, 20, i); up.push(md[0] + 2 * md[1]); dn.push(md[0] - 2 * md[1]); }); lines.push({ pts: pts(up), st: 'stroke:var(--mu)' }); lines.push({ pts: pts(dn), st: 'stroke:var(--mu)' }); } }
    var paneDefs = [['rsi14', 'RSI 14 (0-100)', function () { return rsiArr(C, 14); }, [0, 100], 'var(--info)'], ['atr14', 'ATR 14', function () { return atrArr(C, 14); }, null, 'var(--down)'], ['adx14', 'ADX 14 (0-100)', function () { return adxArr(C, 14); }, [0, 100], 'var(--ok)']];
    var panesOn = paneDefs.filter(function (p) { return on(p[0], 'other'); });
    var showVol = on('volume', 'volume');
    var bottom = 26 + (showVol ? 44 : 0) + panesOn.length * 54;
    var panes = panesOn.map(function (p, i) { var a = p[2](), vals = a.filter(function (v) { return v !== null && v !== undefined; }); var mn = p[3] ? p[3][0] : Math.min.apply(null, vals), mx = p[3] ? p[3][1] : Math.max.apply(null, vals); if (mx === mn) mx = mn + 1;
      var o = []; a.forEach(function (v, k) { if (v !== null && v !== undefined) o.push((xOf(k) * 10).toFixed(1) + ',' + (100 - (v - mn) / (mx - mn) * 100).toFixed(1)); });
      var last = vals.length ? vals[vals.length - 1] : null; return { l: p[1] + (last === null ? ' · needs more closed candles' : ' · ' + last.toFixed(1)), pts: o.join(' '), st: 'stroke:' + p[4], style: 'bottom:' + (24 + i * 54) + 'px' }; });
    var volMax = Math.max.apply(null, C.map(function (c) { return c[4]; }));
    var vols = C.map(function (c, i) { return { h: 'left:' + xOf(i).toFixed(3) + '%;width:' + bw.toFixed(2) + '%;height:' + (c[4] / volMax * 100).toFixed(0) + '%' }; });
    // marks: every fill with side, quantity and Kite fill time (premium view, 1D intraday)
    var marks = [];
    if (isOpt && !showUnd && intraday1D) fills.forEach(function (f) { if (f[0] > nowMin && st.time !== 'post') return; var idx = Math.floor(f[0] / tfMin), buy = f[1] === 'BUY';
      marks.push({ ch: buy ? '▲' : '▼', style: 'left:' + xOf(idx).toFixed(2) + '%;top:' + (yp(f[3]) + (buy ? 3.5 : -3.5)).toFixed(1) + '%;color:' + (buy ? 'var(--up)' : 'var(--down)'), title: f[1] + ' ' + f[2] + ' @ ' + fmtP(f[3]) + ' · ' + hm(f[0]) + ' (Kite fill time)' + (buy ? '' : ' · exit') }); });
    var drawn = LV.filter(function (l) { return l.p >= lo && l.p <= hi; }); if (ltpLine) drawn.push(ltpLine);
    var cx = st.cx < 0 || st.cx >= n ? n - 1 : st.cx, cc = C[cx];
    var tLabel = function (i) { return intraday1D ? hm(startMin[i]) + '-' + hm(startMin[i] + tfMin) : (tfId === 'week' ? 'week ' : tfId === 'day' ? 'day ' : 'candle ') + (i - n + 1 === 0 ? 'latest' : (i - n + 1)); };
    var volTxt = function (c) { return seriesIndex ? 'no volume (index)' : 'V ' + c[4].toLocaleString('en-IN'); };
    var lastClosedEnd = intraday1D && n ? hm(startMin[n - 1] + tfMin) : '';
    var formingTxt = st.time === 'post' ? '' : intraday1D ? hm(n * tfMin) + '-' + hm(n * tfMin + tfMin) + ' forming, not drawn' : tfId === 'week' ? 'this week\\'s candle forming, not drawn' : tfId === 'day' ? 'today\\'s candle forming, not drawn' : 'latest candle forming, not drawn';
    var legend = ser.name + ' · ' + TF[tfId][0] + ' · ' + (intraday1D ? 'last closed ' + lastClosedEnd + ' · ' : '') + (formingTxt ? formingTxt + ' · ' : '') + n + ' candles' + (intraday1D ? ' · 09:15-' + lastClosedEnd + ' IST' : ' in view');
    var ageTxt, agePill = 'pill', ageDot = 'dot';
    if (st.time === 'post') ageTxt = 'market closed · as of ' + (isOpt && !showUnd ? '15:40:00' : '15:35:00');
    else if (auction) { ageTxt = 'FROZEN (closing auction) · last continuous print as of 15:15:00'; ageDot = 'dot stale'; }
    else if (stale) { ageTxt = 'STALE · as of 11:42:05 · 2 min ago (over 120 s)'; ageDot = 'dot stale'; }
    else ageTxt = 'LIVE · Kite quote as of ' + T.qs + ' · ' + T.age + ' ago';
    var frozenNote = st.time === 'late' && ((isOpt && !showUnd) || (s.idea && !isOpt));
    var frozenText = isOpt ? 'Underlying ' + SYM[s.und].name + ' frozen 15:15-15:35 (closing auction): trigger and invalidation are not checkable until the official close; the premium trades to 15:40.' : 'RELIANCE is in the closing auction 15:15-15:35: the idea trigger and invalidation are not checkable until the official close.';
    var showFrozen = intraday1D && freezable && (st.time === 'late' || st.time === 'post');
    var frzR = st.time === 'late' ? nowMin : Math.min(380, sessEnd);
    var frzStyle = 'left:' + (360 / tfMin / slots * 100).toFixed(2) + '%;width:' + ((frzR - 360) / tfMin / slots * 100).toFixed(2) + '%';
    var prem = isOpt ? interp(s.anchors, T.q) : null, pnl = isOpt ? (prem - avg) * openQty : null;
    var rNow = isOpt ? (prem - avg) / (avg - m.stopEntry) : null;
    var ctx, ctxNotes = [];
    if (isOpt) {
      var reached = prem <= m.stopEntry;
      ctx = [['My position', (openQty / (st.sym === 'OPT' ? 65 : 30)) + ' lot' + (openQty / (st.sym === 'OPT' ? 65 : 30) === 1 ? '' : 's') + ' (' + openQty + ') · open avg ' + fmtP(avg) + ' (' + openFills + ' fill' + (openFills === 1 ? '' : 's') + ') · first entry ' + fmtP(firstEntry[0]) + ' at ' + hm(firstEntry[1])],
        ['Last premium', fmtP(prem) + ' · ' + rupees(pnl) + ' gross, before charges · ' + (rNow >= 0 ? '+' : '') + rNow.toFixed(2) + ' trade R' + (reached ? ' · STOP REACHED (' + (m.stopEntry - prem).toFixed(2) + ' past)' : '')],
        ['Stop', 'at entry ' + fmtP(m.stopEntry) + (m.stopNow !== null ? ' · now ' + fmtP(m.stopNow) : ' · unchanged')],
        ['Plan exit', '15:15 · F&O close 15:40'], ['Fills', 'fills as of ' + (st.time === 'stale' ? '11:41' : st.time === 'in' ? '11:41' : st.time === 'late' ? '15:19' : '15:40') + ' (Kite trade journal)']];
      if (closedLegs.length) ctx.splice(1, 0, ['Closed today', closedLegs.map(function (l) { return l[0] + ' at ' + fmtP(l[1]) + ' -> ' + fmtP(l[2]) + ' (' + hm(l[3]) + ') · ' + rupees((l[2] - l[1]) * l[0]) + ' gross'; }).join('; ')]);
      ctxNotes = [{ t: 'Carried positions read "carried · price derived" (the entry price of a leg opened before today is derived, not a fill).' }];
    } else if (s.idea) ctx = [['Idea I-0436', 'RELIANCE OCT 1420 CE · DECIDE'], ['Trigger (underlying)', '1,418.00'], ['Invalid if below', '1,404.00']];
    else ctx = [['Largest OI (Insight)', key === 'NIFTY' ? '25,000 put / 25,300 call (WEAK)' : 'see Market insight'], ['Previous session H / L / official close', fmtP(pv[0]) + ' / ' + fmtP(pv[1]) + ' / ' + fmtP(pv[2])], ['Open trades on this index', key === 'NIFTY' ? '1 contract (25200 CE)' : key === 'BANKNIFTY' ? '1 contract (56500 PE)' : 'none']];
    var railPnl = function (k) { var x = SYM[k], lots = 0, cost = 0, q0 = 0; var l2 = []; x.fills.forEach(function (f) { if (f[0] > T.now && st.time !== 'post') return; if (f[1] === 'BUY') l2.push([f[2], f[3]]); else { var q = f[2]; while (q > 0 && l2.length) { var t0 = Math.min(q, l2[0][0]); l2[0][0] -= t0; q -= t0; if (!l2[0][0]) l2.shift(); } } });
      l2.forEach(function (l) { q0 += l[0]; cost += l[0] * l[1]; }); var p = interp(x.anchors, st.time === 'post' ? 385 : T.q); return q0 ? rupees((p - cost / q0) * q0).replace('.00', '') + ' gross' : 'flat'; };
    var groups = [['My trades', [['OPT', SYM.OPT.rail, railPnl('OPT')], ['OPT2', SYM.OPT2.rail, railPnl('OPT2')]]], ['Ideas', [['RELIANCE', 'RELIANCE', 'DECIDE']]], ['Indices', [['NIFTY', 'NIFTY 50', fmtP(interp(SYM.NIFTY.anchors, T.q))], ['BANKNIFTY', 'NIFTY BANK', fmtP(interp(SYM.BANKNIFTY.anchors, T.q))], ['FINNIFTY', 'NIFTY FIN SERVICE', fmtP(interp(SYM.FINNIFTY.anchors, T.q))]]]];
    var tfs = ['minute', '5minute', '15minute', '60minute', 'day', 'week'];
    var offered = function (t) { return Object.keys(RT).filter(function (r) { return RT[r].indexOf(t) >= 0; }).join(', '); };
    var tfWhy = tfs.filter(function (t) { return RT[st.range].indexOf(t) < 0; }).map(function (t) { return TF[t][0] + ' not offered for ' + st.range + ': ' + WHY[t] + '; offered for ' + offered(t) + '.'; }).join(' ') + ' 3m, 10m and 30m candles exist in Kite but are not offered here.';
    var keys = function (e) { var k = e && e.key; var cur = cx; if (k === 'ArrowLeft') cur = Math.max(0, cx - 1); else if (k === 'ArrowRight') cur = Math.min(n - 1, cx + 1); else if (k === 'Home') cur = 0; else if (k === 'End') cur = n - 1; else return; if (e.preventDefault) e.preventDefault(); put({ cx: cur }); };
    var axisBottom = bottom + 'px';
    var lvlRows = LVall.map(function (l) { return { k: l.label.replace(/ [0-9,.]+( \\(.*\\))?$/, '$1') + (st.lv[l.g] ? '' : ' (group off)') + (l.p < lo || l.p > hi ? ' · outside the view' : ''), v: fmtP(l.p) }; });
    if (ltpLine) lvlRows.push({ k: 'Last price (' + ageTxt + ')', v: fmtP(ltp) });
    var candleRows = []; for (var r0 = Math.max(0, n - 20); r0 < n; r0++) candleRows.push({ t: tLabel(r0) + (inAuction(r0) ? ' (auction)' : ''), o: fmtP(C[r0][0]), h: fmtP(C[r0][1]), l: fmtP(C[r0][2]), c: fmtP(C[r0][3]), v: seriesIndex ? 'n/a' : C[r0][4].toLocaleString('en-IN') });
    candleRows.reverse();
    return {
      phaseText: T.phase, ageText: ageTxt, agePill: agePill, ageDot: ageDot,
      times: [['in', '11:42'], ['late', '15:20'], ['post', '15:50'], ['stale', 'stale']].map(function (t) { return { l: t[1], p: st.time === t[0] ? 'true' : 'false', pick: function () { put({ time: t[0], cx: -1 }); } }; }),
      learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      groups: groups.map(function (g) { return { l: g[0], items: g[1].map(function (x) { return { n: x[1], m: x[2], cur: st.sym === x[0] ? 'true' : 'false', pick: function () { put({ sym: x[0], series: 'prem', cx: -1 }); } }; }) }; }),
      symName: s.name + (showUnd ? ' · underlying ' + ser.name : ''), symKind: s.kind, isOption: isOpt, premP: showUnd ? 'false' : 'true', undP: showUnd ? 'true' : 'false', setPrem: function () { put({ series: 'prem', cx: -1 }); }, setUnd: function () { put({ series: 'und', cx: -1 }); },
      ranges: ['1D', '5D', '1M', '3M', '6M', '1Y', '5Y', 'MAX'].map(function (r) { return { l: r, p: st.range === r ? 'true' : 'false', pick: function () { put({ range: r, tf: RT[r].indexOf(st.tf) >= 0 ? st.tf : DEF[r], cx: -1 }); } }; }),
      tfs: tfs.map(function (t) { var ok = RT[st.range].indexOf(t) >= 0; return { l: TF[t][0], p: tfId === t ? 'true' : 'false', dis: ok ? 'false' : 'true', pick: ok ? function () { put({ tf: t, cx: -1 }); } : function () {} }; }),
      tfWhy: tfWhy, refresh: function () { put({ cx: -1 }); },
      frozenNote: frozenNote, frozenText: frozenText, showFrozen: showFrozen, frzStyle: frzStyle, frzLabel: st.time === 'late' ? 'closing auction 15:15-now · ' + (seriesIndex ? 'index' : 'F&O stock') + ' frozen' : 'closing auction 15:15-15:35',
      plotStyle: 'bottom:' + bottom + 'px', axisStyle: 'bottom:' + axisBottom, xaxisStyle: 'bottom:' + (bottom - 18) + 'px', volStyle: 'bottom:' + (24 + panesOn.length * 54) + 'px',
      xticks: intraday1D ? [[0, '09:15'], [105, '11:00'], [225, '13:00'], [360, '15:15'], [sessEnd, hm(sessEnd)]].map(function (x) { return { l: x[1], s: 'left:' + (x[0] / tfMin / slots * 100).toFixed(1) + '%' }; }) : [],
      l0: lines[0] || NOL, l1: lines[1] || NOL, l2: lines[2] || NOL, l3: lines[3] || NOL, l4: lines[4] || NOL, l5: lines[5] || NOL, l6: lines[6] || NOL,
      candles: candles, showVol: showVol, vols: vols, panes: panes,
      levels: drawn.map(function (l) { return { label: l.label, style: 'top:' + yp(l.p).toFixed(2) + '%;border-top-style:' + l.style + ';border-top-width:' + l.w + 'px;border-color:' + l.color, tstyle: 'color:' + l.color }; }),
      marks: marks, xhStyle: 'left:' + xOf(cx).toFixed(3) + '%',
      axis: [0, 1, 2, 3, 4].map(function (k) { return { v: fmtP(hi - (hi - lo) * k / 4) }; }),
      legend: legend, onKey: keys,
      readout: tLabel(cx) + ' · O ' + fmtP(cc[0]) + ' H ' + fmtP(cc[1]) + ' L ' + fmtP(cc[2]) + ' C ' + fmtP(cc[3]) + ' · ' + volTxt(cc) + (inAuction(cx) ? ' · closing auction, not a continuous-trading candle' : ''),
      chartAria: ser.name + ' candles, ' + TF[tfId][0] + ', range ' + st.range + '. Levels: ' + LV.map(function (l) { return l.label; }).join(', ') + (ltpLine ? '. Last price ' + fmtP(ltp) + ', ' + ageTxt : '') + '. Arrow keys step through candles.',
      tableP: st.table ? 'true' : 'false', showTable: st.table, toggleTable: function () { put({ table: !st.table }); }, lvlRows: lvlRows, candleRows: candleRows, tblFrom: 'newest first · ' + TF[tfId][0],
      inds: IND.map(function (d) { var why = rules[d[2]]; return { l: d[1], dis: why ? 'true' : 'false', p: st.inds[d[0]] && !why ? 'true' : 'false', pick: why ? function () {} : function () { var o = {}; for (var k in st.inds) o[k] = st.inds[k]; o[d[0]] = !o[d[0]]; put({ inds: o }); } }; })
        .concat([{ l: 'All off', dis: 'false', p: 'false', pick: function () { var o = {}; for (var k in st.inds) o[k] = false; put({ inds: o }); } }, { l: 'Supertrend (7,3)', dis: 'true', p: 'false', pick: function () {} }]),
      indNotes: [rules.volume, rules.vwap, rules.other].filter(function (x) { return x; }).concat(notes).concat(['Supertrend (7,3): not offered; approved in T-174 but not built (open question Q1).']).map(function (t) { return { t: t }; }),
      lvlGroups: [['prev', 'Previous day (PDH / PDL / PDC)'], ['orb', 'Opening range (first 15 min)'], ['swing', 'Swing highs / lows'], ['long', '20-day and 52-week high / low'], ['range', 'Visible range high / low'], ['idea', 'Idea / pick levels'], ['mine', 'My trade (from fills)']].map(function (g) { return { l: g[1], p: st.lv[g[0]] ? 'true' : 'false', pick: function () { var o = {}; for (var k in st.lv) o[k] = st.lv[k]; o[g[0]] = !o[g[0]]; put({ lv: o }); } }; }),
      ctx: ctx.map(function (c) { return { k: c[0], v: c[1] }; }), ctxNotes: ctxNotes, ctxLink: isOpt ? 'Open the trade on the desk' : s.idea ? 'Open the idea on the desk' : 'Open Market insight for ' + ser.name
    };
  }
}''').replace('__SYM__', json.dumps(SYM, ensure_ascii=False)).replace('__PREV__', json.dumps(PREV))
write(F, 'Main.dc.html', page('Live chart', body, script, 1440, 1080, CSS))

# ---- Phone: candles with the trade lines, a quote-time age, the read-only pill (review should-fix)
PCSS = '''
.pbox{position:relative;height:260px;background:var(--plot);border-radius:6px;overflow:hidden}
.pin{position:absolute;left:4px;right:4px;top:8px;bottom:8px}
.cdl{position:absolute;top:0;bottom:0;transform:translateX(-50%)}
.cdl i{position:absolute;left:50%;width:1px;background:var(--mu);transform:translateX(-50%)}
.cdl b{position:absolute;left:0;right:0}
.lvl{position:absolute;left:0;right:0;height:0;border-top:1px solid;pointer-events:none}
.lvl span{position:absolute;right:0;top:-14px;font-family:"IBM Plex Mono",monospace;font-size:10px;padding:0 3px;background:var(--plot);border-radius:3px}
.mk{position:absolute;transform:translate(-50%,-50%);font-size:11px;line-height:1}
.ptf{display:flex;gap:6px;margin-top:6px}
'''
pbody = '''<div class="app"><header class="ptop"><div style="display:flex;justify-content:space-between"><b>Live chart</b><span class="num">11:42</span></div><div class="chips" style="margin-top:6px"><span class="pill"><span class="dot"></span>{{age}}</span><span class="pill ro">Read-only</span><span class="pill demo">DEMO</span></div></header>
  <div class="ptabs" role="group" aria-label="Symbol"><sc-for list="{{syms}}" as="s" hint-placeholder-count="3"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
  <div style="padding:8px 16px"><div class="seg ptf" role="group" aria-label="Timeframe"><sc-for list="{{tfs}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <div class="card" style="padding:6px;margin-top:6px"><div class="pbox" role="img" aria-label="{{aria}}"><div class="pin">
      <sc-for list="{{cd}}" as="c" hint-placeholder-count="29"><div class="cdl" style="{{c.pos}}"><i style="{{c.wick}}"></i><b style="{{c.body}}"></b></div></sc-for>
      <sc-for list="{{lv}}" as="l" hint-placeholder-count="4"><div class="lvl" style="{{l.style}}"><span style="{{l.tstyle}}">{{l.t}}</span></div></sc-for>
      <sc-for list="{{mk}}" as="m" hint-placeholder-count="2"><span class="mk" style="{{m.style}}">{{m.ch}}</span></sc-for></div></div></div>
    <p class="note">One finger scrolls the page; two fingers pan and zoom; long-press for the crosshair. Lines are read-only. Rotate for full screen.</p>
    <dl class="kv"><sc-for list="{{kv}}" as="x" hint-placeholder-count="4"><div><dt>{{x.k}}</dt><dd>{{x.v}}</dd></div></sc-for></dl></div><div class="pfoot">DEMO DATA · reference only · nothing here places an order</div></div>'''
pscript = ('''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { s: 'OPT', tf: 5 }; }
  renderVals() { var self = this, st = this.state, SYM = __SYM__;
''' + JS_HELP + '''
    var x = SYM[st.s], tf = st.tf, n = Math.floor(147 / tf), C = pathFor(st.s.length * 7 + tf, n, x.anchors.map(function (a) { return [a[0] / tf, a[1]]; }), x.amp * Math.sqrt(tf / 5));
    var ltp = interp(x.anchors, 147), L = [];
    if (x.fills) { var q = 0, c = 0; x.fills.forEach(function (f) { if (f[1] === 'BUY') { q += f[2]; c += f[2] * f[3]; } }); var avg = c / q;
      L.push(['OPEN AVG ' + fmtP(avg), avg, 'var(--dec)', ''], ['STOP AT ENTRY ' + fmtP(x.mine.stopEntry), x.mine.stopEntry, 'var(--crit)', ''], ['STOP NOW ' + fmtP(x.mine.stopNow), x.mine.stopNow, 'var(--crit)', '4 3'], ['T1 ' + fmtP(x.mine.targets[0]), x.mine.targets[0], 'var(--up)', '2 3']); }
    if (x.idea) x.idea.forEach(function (d, i) { L.push([d[0].replace(' (underlying)', ''), d[1], i ? 'var(--crit)' : 'var(--act)', '4 3']); });
    L.push(['LAST ' + fmtP(ltp), ltp, 'var(--tx)', '3 3']);
    var all = []; C.forEach(function (c) { all.push(c[1], c[2]); }); L.forEach(function (l) { all.push(l[1]); });
    var lo = Math.min.apply(null, all), hi = Math.max.apply(null, all), pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
    var y = function (v) { return (hi - v) / (hi - lo) * 100; }, slots = Math.ceil(385 / tf), xo = function (i) { return (i + 0.5) / slots * 100; }, bw = Math.max(0.4, 70 / slots);
    var cd = C.map(function (c, i) { var up = c[3] >= c[0]; return { pos: 'left:' + xo(i).toFixed(2) + '%;width:' + bw.toFixed(2) + '%', wick: 'top:' + y(c[1]).toFixed(2) + '%;height:' + (y(c[2]) - y(c[1])).toFixed(2) + '%', body: 'top:' + y(Math.max(c[0], c[3])).toFixed(2) + '%;height:' + Math.max(0.5, y(Math.min(c[0], c[3])) - y(Math.max(c[0], c[3]))).toFixed(2) + '%;background:' + (up ? 'var(--up)' : 'var(--down)') }; });
    var mk = (x.fills || []).filter(function (f) { return f[0] <= 147; }).map(function (f) { var buy = f[1] === 'BUY'; return { style: 'left:' + xo(Math.floor(f[0] / tf)).toFixed(2) + '%;top:' + (y(f[3]) + (buy ? 4 : -4)).toFixed(1) + '%;color:' + (buy ? 'var(--up)' : 'var(--down)'), ch: buy ? '▲' : '▼' }; });
    var kv = [['Last', fmtP(ltp)], ['Candles', n + ' closed · ' + hm(n * tf) + '-' + hm(n * tf + tf) + ' forming, not drawn']];
    if (x.fills) kv.push(['My trade', '2 lots · open avg 118.20 (2 fills) · ' + rupees((ltp - 118.2) * 130) + ' gross, before charges'], ['Stop', 'at entry 108.00 · now 104.00']);
    return { syms: [['OPT', '25200 CE'], ['NIFTY', 'NIFTY'], ['RELIANCE', 'RELIANCE']].map(function (k) { return { l: k[1], p: st.s === k[0] ? 'true' : 'false', pick: function () { self.setState({ s: k[0] }); } }; }),
      tfs: [[1, '1m'], [5, '5m'], [15, '15m']].map(function (t) { return { l: t[1], p: tf === t[0] ? 'true' : 'false', pick: function () { self.setState({ tf: t[0] }); } }; }),
      age: 'LIVE · quote 11:41:58 · 4 s ago', cd: cd, mk: mk,
      lv: L.map(function (l) { return { t: l[0], style: 'top:' + y(l[1]).toFixed(2) + '%;border-color:' + l[2] + ';border-top-style:' + (l[3] ? 'dashed' : 'solid'), tstyle: 'color:' + l[2] }; }),
      kv: kv.map(function (k) { return { k: k[0], v: k[1] }; }), aria: x.name + ', ' + tf + '-minute candles, ' + L.map(function (l) { return l[0]; }).join(', ') + ' (DEMO)' }; }
}''').replace('__SYM__', json.dumps(SYM, ensure_ascii=False))
write(F, 'Phone.dc.html', page('Chart phone', pbody, pscript, 390, 844, PCSS))

gen_states.write(F, {'title': 'Chart states', 'h1': 'Live chart: data states',
    'intro': 'The one chart-first page. It draws closed candles only, plus the last price with the age of the Kite quote. Index, F&O-stock and underlying views mark the 15:15-15:35 closing auction; option premiums trade to 15:40.',
    'lanes_title': 'Candle and last-price lifecycle', 'lanes': [
        ['Candle', 'Kite historical candles; indicators use closed candles only (T-361)', True, [['FORMING', 'not drawn; legend "11:40-11:45 forming, not drawn"', 'dec'], ['CLOSED', 'drawn; indicators include it', 'ok'], ['AUCTION', '15:15+ on index / F&O stock / underlying: hollow amber, never "closed"', 'act'], ['OFFICIAL CLOSE', 'after 15:35: line apart from "last continuous 15:15"', 'end']]],
        ['Last price', 'age from the Kite quote timestamp, counting up each second', True, [['LIVE', '"as of 11:41:58 · 4 s ago"', 'ok'], ['STALE', 'amber at 120 s (ideas.yaml quote_stale_seconds)', 'act'], ['FROZEN', '15:15-15:35 on index / F&O stock / underlying: FROZEN, not STALE', 'act'], ['CLOSED', 'after the close, "as of" the official close', 'end']]],
        ['My trade lines', 'from your Kite fills (Tracker basis FILLS_FIFO_V1), read-only', False, [['OPEN AVG', 'with the fill count', 'ok'], ['FIRST ENTRY', 'the anchor, when it differs', 'ok'], ['STOP AT ENTRY / STOP NOW', 'both drawn when they differ', 'act'], ['CARRIED', '"carried · price derived"', 'end']]]],
    'tiles_title': 'States', 'tiles': [
        ['No candles in the window', 'EMPTY', 't-info', 'NIFTY 50 · 1D · holiday', 'grey', 'Says why (holiday or weekend, with the next session) instead of always suggesting a Kite reconnect.', ''],
        ['Kite not logged in', 'NO DATA', 't-act', 'Kite expired', 'amber', 'Then, and only then, "Log in on the live PC (Settings)".', ''],
        ['Oldest candle reached', 'END', 't-mute', 'Reached the oldest candles Kite has', 'grey', 'Scroll-back stops with that note.', ''],
        ['Timeframe not offered', 'DISABLED', 't-mute', 'MAX · 1m 5m 15m 1h', 'grey', 'aria-disabled with the reason as visible text under the toolbar: "1m not offered for MAX: Kite limits intraday history per request; offered for 1D, 5D". 3m, 10m and 30m exist in Kite but are not offered.', 'lib/chart-history.js RANGE_TIMEFRAMES.'],
        ['Index or F&O stock after 15:15', 'FROZEN', 't-act', 'RELIANCE 15:20', 'amber', 'The zone 15:15-now is shaded "closing auction"; 15:15+ candles are hollow amber, never "closed". The age pill reads FROZEN, not STALE.', 'session_schedule.yaml CM_CAS (NSE/CMTR/74466).'],
        ['Option premium after 15:15', 'UNDERLYING FROZEN', 't-act', 'NIFTY 13 Oct 25200 CE · 15:20', 'amber', 'The premium stays live to 15:40; a bar says "underlying frozen: trigger and invalidation not checkable 15:15-15:35".', 'session_schedule.yaml FO.'],
        ['After 15:35', 'OFFICIAL CLOSE', 't-info', 'NIFTY 50 · 15:50', 'blue', 'Two lines: LAST CONTINUOUS 15:15 and OFFICIAL CLOSE 15:35. Tomorrow\'s PDC uses the official close.', 'official_close_known_at 15:35.'],
        ['Last price stale', 'STALE', 't-act', 'STALE · as of 11:42:05 · 2 min ago', 'amber', 'Amber from 120 s; the price line is labelled STALE.', 'ideas.yaml quote_stale_seconds.'],
        ['Carried position', 'CARRIED', 't-mute', 'MY OPEN AVG 96.40 (0 fills today + carried)', 'grey', 'A leg opened before today has no fill today: its price is derived and the line says "carried · price derived".', 'fills_basis.py.'],
        ['Index series', 'NO VOLUME', 't-mute', 'NIFTY 50 or an index option\'s underlying view', 'grey', 'No volume bars and VWAP UNAVAILABLE: an index has no traded volume.', 'T-364.'],
        ['Weekly candles', 'BUILT', 't-info', '1W (built from daily)', 'blue', 'Indicators are drawn on 1D only; the note says so.', ''],
        ['Phone', 'TOUCH', 't-info', 'two fingers pan', 'blue', 'One finger scrolls the page; long-press crosshair; scroll-back by two-finger drag.', '']]})

# ---- Teaching: built for this page (review must-fix 7). The shared template is used as is, with the 24 px why-button
# target (WCAG 2.5.8) applied here rather than in the shared generator.
TEACH = {'title': 'Chart teaching', 'h1': 'Live chart: teaching the user',
    'intro': 'The chart teaches what each line is (indicator, level, your trade) and what it is not (a signal). It explains forming vs closed candles, the closing-auction freeze, your open average vs your first entry, and why index VWAP is unavailable.',
    'why': {'chip': 'FROZEN', 'chipCls': 'chip t-act', 'text': 'NIFTY 50 is in the closing auction 15:15-15:35: the index is computed from auction prices, so the last price stops moving and the age reads FROZEN, not STALE. Your option premium keeps trading to 15:40.'},
    'gl0': {'pre': 'Legend: last closed 11:40 ·', 'term': 'forming', 'post': '11:40-11:45, not drawn', 'plain': 'The candle Kite is still building. It is not drawn and indicators ignore it until it closes, so no line moves with an unfinished candle.', 'source': 'T-361; components/chart-v2/model.js splitForming'},
    'review': [['Fills drawn', '2 buys: 65 at 117.40 (11:12), 65 at 119.00 (11:26)'], ['Open average vs first entry', '118.20 vs 117.40'], ['Stop at entry / stop now', '108.00 / 104.00 (moved away from price by 4.00)', 'bad'], ['Last premium 131.60', '+1.31 trade R · +₹1,742.00 gross, before charges'], ['Plan exit', '15:15'], ['Reading', 'facts from your fills and the Tracker; nothing here is an instruction']],
    'cmp': {'title': 'Indicators · NIFTY 50 · 5m', 'rows': [['EMA 9 / EMA 20', 'drawn on 29 closed candles'], ['VWAP', 'UNAVAILABLE: an index has no volume'], ['Volume', 'not drawn for an index']],
            'learn': 'An EMA is an average of closing prices that weights recent candles more. It is computed on closed candles only, so it never moves with the forming candle. A line, not a signal.',
            'look': 'where price closes against the EMA, and whether the last price is LIVE, STALE or FROZEN before reading anything.'},
    'glossary': [
        ['EMA (9, 20, 50, 200)', 'Exponential moving average of closes; recent candles weigh more. The number is how many candles it spans.', 'Closed candles only; needs at least that many closed candles in view, else "not drawn". A line, not a signal.', 'chart-history.js INDICATORS; T-361'],
        ['VWAP', 'Volume-weighted average price of the session: sum of price x volume divided by volume.', 'Intraday only, restarts each IST session. UNAVAILABLE for an index and an index option\'s underlying view (no traded volume).', 'T-364; D-002'],
        ['Supertrend (7,3)', 'A trailing line set ATR(7) x 3 away from price that flips side when price closes through it.', 'Not offered on this page: approved in T-174 but not built (open question Q1).', 'T-174'],
        ['RSI 14', 'Relative strength index (Wilder): average up-closes vs down-closes over 14 candles, scaled 0-100.', 'A pane, closed candles only. A reading, not an overbought or oversold signal.', 'Wilder (1978), New Concepts in Technical Trading Systems'],
        ['ATR 14', 'Average true range (Wilder): the average candle range including gaps, over 14 candles, in price units.', 'A pane; describes how much price moves per candle, not where it goes.', 'Wilder (1978)'],
        ['ADX 14', 'Average directional index (Wilder): how strongly price is trending, 0-100, without the direction.', 'A pane; trend strength only.', 'Wilder (1978)'],
        ['Bollinger 20,2', 'A 20-candle simple average with lines 2 standard deviations above and below.', 'Closed candles only; describes spread, not a target.', 'chart-history.js INDICATORS'],
        ['Forming vs closed candle', 'A candle is forming until its interval ends; then it is closed.', 'Only closed candles are drawn and used by indicators; the legend names the forming interval.', 'T-361; model.js splitForming'],
        ['Closing auction (frozen zone)', 'From 15:15 to 15:35, F&O stocks trade in a closing auction and the index is computed from it.', 'Index, F&O-stock and underlying charts shade 15:15-now; 15:15+ candles are hollow; the age reads FROZEN. Option premiums trade to 15:40.', 'session_schedule.yaml CM_CAS; NSE/CMTR/74466'],
        ['Last continuous vs official close', 'The last price of continuous trading (15:15) and the auction close known at 15:35.', 'Both drawn after 15:35; PDC (previous day close) uses the official close.', 'session_schedule.yaml official_close_known_at'],
        ['Open average vs first entry', 'Open average = the average price of the units you still hold (FIFO over your fills). First entry = your first fill of the open leg.', 'MY OPEN AVG (with the fill count) and MY FIRST ENTRY, both from Kite fills.', 'fills_basis.py FILLS_FIFO_V1'],
        ['Carried · price derived', 'A position opened before today has no fill today; its price is taken from the earlier leg.', 'The line says "carried · price derived".', 'fills_basis.py'],
        ['1W (built from daily)', 'Weekly candles are assembled from day candles in the browser.', 'Indicators are drawn on 1D only.', 'chart-history.js aggregateWeeks'],
        ['Last price age', 'Seconds since the Kite quote was stamped, counting up.', 'Amber STALE from 120 s; FROZEN in the closing auction.', 'ideas.yaml quote_stale_seconds'],
        ['Premium vs underlying', 'An option chart shows the option price (premium) or the index / stock it is on (underlying).', 'Your entry, stop and targets are premiums; the invalidation is in underlying points.', 'T-398 spec'],
    ],
    'tour': [['Rail', 'Your trades (with expiry, gross before charges) and ideas first, then indices; Ctrl K finds any symbol.'], ['Toolbar', 'Range and timeframe; a timeframe that is not offered says why, in text.'], ['Premium or underlying', 'For an option, switch to the underlying to see the invalidation in points.'], ['My trade', 'Open average, first entry, every fill, stop at entry and stop now: read-only lines from your fills.'], ['Keyboard', 'Tab to the chart, then the arrow keys step one candle and the line under the chart reads it; the table shows levels and the last 20 candles.']]}
html = (gen_teaching.TEMPLATE.replace('min-height:22px', 'min-height:24px').replace('__TITLE__', TEACH['title']).replace('__H1__', TEACH['h1']).replace('__INTRO__', TEACH['intro'])
        .replace('__DATA__', json.dumps({k: TEACH[k] for k in ('why', 'gl0', 'review', 'cmp', 'glossary', 'tour')}, ensure_ascii=False)))
out = os.path.join(gen_teaching.ROOT, F, 'project', 'Teaching.dc.html')
open(out, 'w', encoding='utf-8').write(html)
print('wrote', out)
