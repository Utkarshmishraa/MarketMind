import json
from ds_build import page, write, canvas
import gen_teaching

F = 'design-system'
canvas(F, 'MarketMind Design System', [
    ('Main.dc.html', 0, 0, 1440, 1500, 'Overview: tokens', True, True),
    ('Components.dc.html', 1520, 0, 1440, 2200, 'Components', True, False),
    ('States.dc.html', 0, 1620, 1440, 1300, 'Status semantics and states', True, False),
    ('Teaching.dc.html', 1520, 2320, 1440, 1500, 'Teaching patterns', True, False),
])

TOK = json.load(open(r'C:\DONOTDELETE\MarketMind\docs\designs\design-system\tokens.json', encoding='utf-8'))

DENSITY_CSS = '''
.compact .row{min-height:40px;padding:4px 10px}.compact .r-name{font-size:13px}.compact .kpi b{font-size:15px}.compact .card{padding:8px 10px}.compact .tbl th,.compact .tbl td{padding:4px 6px}
.sw{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.sw div{border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--s1)}
.sw i{display:block;height:38px}
.sw span{display:block;padding:5px 8px;font-size:11.5px}
.sw code{display:block;padding:0 8px 6px;font-family:"IBM Plex Mono",monospace;font-size:11px;color:var(--dim)}
.typerow{display:grid;grid-template-columns:120px 90px minmax(0,1fr);gap:12px;align-items:baseline;border-top:1px solid var(--line);padding:6px 0}
.typerow code{font-family:"IBM Plex Mono",monospace;font-size:11.5px;color:var(--dim)}
.spacebar{display:flex;align-items:flex-end;gap:10px;flex-wrap:wrap}
.spacebar div{display:flex;flex-direction:column;align-items:center;gap:4px;font-size:11px;color:var(--dim)}
.spacebar i{display:block;background:var(--dec)}
.radii{display:flex;gap:12px;flex-wrap:wrap}
.radii div{width:70px;height:46px;border:2px solid var(--line2);display:flex;align-items:center;justify-content:center;font-size:11px;color:var(--mu)}
.tierrow{display:grid;grid-template-columns:30px 120px minmax(0,1fr);gap:10px;align-items:center;border-top:1px solid var(--line);padding:7px 0;font-size:13px}
h2.sec{font-size:12px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;margin:22px 0 10px;font-weight:600}
'''

main_body = '''<div class="{{rootCls}}"><div class="page">
  <header class="strip"><h1 class="pt">MarketMind design system · tokens</h1><span class="pill">v1.0.0 · docs/designs/design-system/tokens.json</span><div class="spacer"></div>
    <div class="seg" role="group" aria-label="Theme"><button type="button" aria-pressed="{{darkP}}" onClick="{{setDark}}">Dark (default)</button><button type="button" aria-pressed="{{lightP}}" onClick="{{setLight}}">Light</button></div>
    <div class="seg" role="group" aria-label="Density"><button type="button" aria-pressed="{{comfP}}" onClick="{{setComf}}">Comfort</button><button type="button" aria-pressed="{{compP}}" onClick="{{setComp}}">Compact</button></div>
    <span class="pill demo">DEMO</span></header>
  <p class="note" style="font-size:13px;color:var(--mu)">One calm dark palette for long market hours, a complete light theme, IBM Plex Sans with IBM Plex Mono tabular numerals, a 4-point spacing scale and two densities that change size only, never content. Status is always a word or a shape first; colour confirms it.</p>

  <h2 class="sec">Colour: surfaces and text</h2>
  <div class="sw"><sc-for list="{{surf}}" as="c" hint-placeholder-count="8"><div><i style="{{c.style}}"></i><span>{{c.name}}</span><code>{{c.hex}}</code></div></sc-for></div>
  <h2 class="sec">Colour: semantic (each with its background)</h2>
  <div class="sw"><sc-for list="{{sem}}" as="c" hint-placeholder-count="8"><div><i style="{{c.style}}"></i><span style="{{c.txt}}">{{c.name}}</span><code>{{c.hex}}</code></div></sc-for></div>
  <p class="note">Up and down are blue and orange, always with a sign or arrow: <span class="num up">▲ +0.42%</span> · <span class="num down">▼ -0.18%</span> · <span class="num up">+₹871</span> · <span class="num down">-₹693</span>. Red is kept for critical states, green for "rules kept / OK" only.</p>

  <div class="grid2">
    <div><h2 class="sec">Type scale ({{densWord}})</h2>
      <sc-for list="{{types}}" as="t" hint-placeholder-count="8"><div class="typerow"><code>{{t.name}}</code><code>{{t.spec}}</code><span style="{{t.style}}">{{t.sample}}</span></div></sc-for>
      <p class="note">Minimum 11 px. Numbers use Plex Mono with tabular numerals so columns align and digits do not jump when they update.</p></div>
    <div><h2 class="sec">Spacing (4-point)</h2>
      <div class="spacebar"><sc-for list="{{space}}" as="s" hint-placeholder-count="8"><div><i style="{{s.style}}"></i>{{s.k}} · {{s.v}}</div></sc-for></div>
      <h2 class="sec">Radii</h2>
      <div class="radii"><sc-for list="{{radii}}" as="r" hint-placeholder-count="6"><div style="{{r.style}}">{{r.k}} {{r.v}}</div></sc-for></div>
      <h2 class="sec">Elevation</h2>
      <dl class="kv"><sc-for list="{{elev}}" as="e" hint-placeholder-count="4"><div><dt>{{e.k}}</dt><dd style="font-family:IBM Plex Sans,sans-serif;font-size:12.5px">{{e.v}}</dd></div></sc-for></dl></div>
  </div>

  <div class="grid2">
    <div><h2 class="sec">Alert tiers: shape first, colour second</h2>
      <div class="tierrow"><span class="g g-crit"></span><b>CRITICAL</b><span>held trade only · banner, sound (rate-limited), never grouped, capped or snoozed</span></div>
      <div class="tierrow"><span class="g g-act"></span><b>ACTION</b><span>held trade only · row chip, quiet dot, no sound</span></div>
      <div class="tierrow"><span class="g g-dec"></span><b>DECIDE</b><span>an idea waits for your decision · highlight once</span></div>
      <div class="tierrow"><span class="g g-info"></span><b>INFO</b><span>never interrupts</span></div>
      <div class="tierrow"><span class="g g-acked"></span><b>ACKED</b><span>seen; the state itself stays on the row</span></div></div>
    <div><h2 class="sec">Density: {{densWord}}</h2>
      <dl class="kv"><sc-for list="{{dens}}" as="d" hint-placeholder-count="6"><div><dt>{{d.k}}</dt><dd>{{d.v}}</dd></div></sc-for></dl>
      <div class="card" style="margin-top:10px;padding:0"><div class="lanehead"><span>Row sample</span><span>{{rowH}}</span></div>
        <button type="button" class="row"><span class="g g-act"></span><span class="r-main"><span class="r-name">NIFTY 13th w OCT 25200 CE</span><span class="r-sub">1 lot (65) · 11:12 · LTP 131.60 · 3 s</span></span><span class="r-side"><span class="r-metric up">+₹871</span><span class="tag t-act">EARLY EXIT</span></span></button></div>
      <h2 class="sec">Breakpoints and motion</h2>
      <p class="note" style="font-size:12.5px;color:var(--mu)">Phone 390 · stack below 780 · case file one column below 1180 · laptop 1366 · desktop 1920. Motion: none decorative; a state flash at most 3/s for 5 s, then static; 120 ms fades for popovers and drawers; reduced motion = none.</p></div>
  </div>
  <div class="foot"><span>Tokens: docs/designs/design-system/tokens.json · spec T-393</span><span>Contrast: every text/background pair at least 4.5:1 in both themes.</span></div>
</div></div>'''

surf_keys = ['bg', 'surface1', 'surface2', 'surface3', 'plot', 'line', 'lineStrong', 'text', 'textMuted', 'textDim', 'focus', 'primary']
sem_keys = [('critical', 'criticalBg'), ('action', 'actionBg'), ('decide', 'decideBg'), ('info', 'infoBg'), ('ok', 'okBg'), ('learn', 'learnBg'), ('up', None), ('down', None), ('demo', None)]
main_script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { light: false, compact: false }; }
  renderVals() {
    var self = this, st = this.state, T = __TOK__;
    var pal = st.light ? T.color.light : T.color.dark;
    var surfKeys = __SURF__, semKeys = __SEM__;
    var ty = st.compact ? T.type.compact : T.type.comfort;
    var samples = { caption: 'MY TRADES · OPEN', small: '1 lot (65) · 11:12 · LTP 131.60 · 3 s', body: 'Review the position; this is not a stop.', bodyStrong: 'BANKNIFTY OCT 56500 PE', num: '205.50 x 30 · -₹693.00', numLarge: '+₹1,078.91', title: 'Case file title', display: 'Page display' };
    var dens = st.compact ? T.density.compact : T.density.comfort;
    return {
      rootCls: (st.light ? 'light' : '') + (st.compact ? ' compact' : ''),
      darkP: st.light ? 'false' : 'true', lightP: st.light ? 'true' : 'false', comfP: st.compact ? 'false' : 'true', compP: st.compact ? 'true' : 'false',
      setDark: function () { self.setState({ light: false }); }, setLight: function () { self.setState({ light: true }); },
      setComf: function () { self.setState({ compact: false }); }, setComp: function () { self.setState({ compact: true }); },
      densWord: st.compact ? 'Compact' : 'Comfort',
      surf: surfKeys.map(function (k) { return { name: k, hex: pal[k], style: 'background:' + pal[k] }; }),
      sem: semKeys.map(function (p) { return { name: p[0] + (p[1] ? ' on ' + p[1] : ''), hex: pal[p[0]] + (p[1] ? ' / ' + pal[p[1]] : ''), style: 'background:' + (p[1] ? pal[p[1]] : pal[p[0]]) + ';border-bottom:4px solid ' + pal[p[0]], txt: 'color:' + pal[p[0]] }; }),
      types: Object.keys(ty).map(function (k) { var t = ty[k]; return { name: k, spec: t.size + '/' + t.line + ' ' + t.weight, sample: samples[k] || k,
        style: 'font-size:' + t.size + 'px;line-height:' + t.line + 'px;font-weight:' + t.weight + ';' + (t.family === 'mono' ? 'font-family:IBM Plex Mono,monospace;font-variant-numeric:tabular-nums;' : '') + (t.case === 'upper' ? 'letter-spacing:.07em;' : '') }; }),
      space: ['1', '2', '3', '4', '5', '6', '7', '8'].map(function (k) { return { k: k, v: T.space[k] + 'px', style: 'width:12px;height:' + Math.max(2, T.space[k] * 2) + 'px' }; }),
      radii: Object.keys(T.radius).map(function (k) { return { k: k, v: T.radius[k], style: 'border-radius:' + Math.min(T.radius[k], 23) + 'px' }; }),
      elev: ['0', '1', '2', '3'].map(function (k) { return { k: 'Level ' + k, v: T.elevation[k] }; }),
      dens: Object.keys(dens).map(function (k) { return { k: k, v: String(dens[k]) + 'px' }; }),
      rowH: (st.compact ? 40 : 52) + ' px'
    };
  }
}'''.replace('__TOK__', json.dumps({'color': TOK['color'], 'type': TOK['type'], 'density': TOK['density'], 'space': TOK['space'], 'radius': TOK['radius'], 'elevation': TOK['elevation']}, ensure_ascii=False)) \
    .replace('__SURF__', json.dumps(surf_keys)).replace('__SEM__', json.dumps(sem_keys))
write(F, 'Main.dc.html', page('Design tokens', main_body, main_script, 1440, 1500, DENSITY_CSS))

# ---------------- Components
comp_body = '''<div class="{{rootCls}}"><div class="page">
  <header class="strip"><h1 class="pt">Components</h1><span class="pill">every page uses these; nothing page-specific</span><div class="spacer"></div>
    <div class="seg" role="group" aria-label="Theme"><button type="button" aria-pressed="{{darkP}}" onClick="{{setDark}}">Dark</button><button type="button" aria-pressed="{{lightP}}" onClick="{{setLight}}">Light</button></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn mode {{learnWord}}</button>
    <span class="pill demo">DEMO</span></header>

  <h2 class="sec">Buttons</h2>
  <div class="chips" style="gap:10px;align-items:center">
    <button type="button" class="btn btn-pri">Approve (recorded only)</button><button type="button" class="btn">Copy Kite symbol</button><button type="button" class="btn btn-neg">Reject</button>
    <button type="button" class="btn btn-crit">Acknowledge</button><span class="btn btn-off" aria-disabled="true">Approve · blocked</span><button type="button" class="btn btn-ghost">Cancel</button>
    <button type="button" class="btn" aria-label="Open chart"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M4 19V5"></path><path d="M4 19h16"></path><path d="M7 15l4-5 3 3 5-6"></path></svg>Open chart (F)</button></div>
  <p class="note">Primary = the one decision on the screen (blue, never green). Destructive or refusing actions are outlined. Disabled actions stay visible, dashed, with the reason in the tooltip and next to them. Never "Buy" or "Sell": MarketMind places no orders.</p>

  <div class="grid2">
    <div><h2 class="sec">Chips, tags and status pills</h2>
      <div class="chips"><span class="tag t-crit">STOP REACHED</span><span class="tag t-act">EARLY EXIT</span><span class="tag t-dec">DECIDE</span><span class="tag t-info">WAITING</span><span class="tag t-ok">KEPT RULES</span><span class="tag t-mute">CLOSED</span><span class="tag t-demo">DEMO</span><span class="tag t-crit t-out">UNAVAILABLE</span></div>
      <div class="chips" style="margin-top:8px"><span class="pill"><span class="dot"></span>Kite 3 s</span><span class="pill"><span class="dot stale"></span>Insight STALE 2 min 10 s</span><span class="pill"><span class="dot bad"></span>Tracker UNAVAILABLE</span><span class="pill">SHADOW · no orders</span><span class="pill ro">Read-only (LAN)</span><span class="pill demo">DEMO DATA</span></div>
      <div class="chips" style="margin-top:8px" role="group" aria-label="Filter"><sc-for list="{{filters}}" as="f" hint-placeholder-count="4"><button type="button" class="chip" aria-pressed="{{f.p}}" onClick="{{f.pick}}"><span class="{{f.g}}" aria-hidden="true"></span>{{f.l}}</button></sc-for></div></div>
    <div><h2 class="sec">KPI tiles (number, unit, basis, age)</h2>
      <div class="kpis"><div class="kpi"><span>Net today</span><b class="down">-₹331.96</b><small>2 closed · after charges</small></div><div class="kpi"><span>Open P&amp;L</span><b class="up">+₹357.00</b><small>3 open · gross · Kite 3 s</small></div><div class="kpi"><span>Open risk to stops</span><b>₹1,794</b><small>0.30 R · 1 without stop</small></div><div class="kpi"><span>Win rate</span><b>52%</b><small>n 21 · 32%-72%</small></div></div>
      <p class="note">A KPI always carries its basis or n. Below the minimum sample it reads "needs n 20", never a number.</p></div>
  </div>

  <div class="grid2">
    <div><h2 class="sec">Row (52 px comfort, 40 px compact) and list lanes</h2>
      <div class="card" style="padding:0"><div class="lanehead"><span>My trades · open</span><span class="num">2</span></div>
        <sc-for list="{{rows}}" as="r" hint-placeholder-count="2"><button type="button" class="{{r.cls}}" onClick="{{r.pick}}" aria-current="{{r.cur}}"><span class="{{r.g}}" aria-hidden="true"></span><span class="r-main"><span class="r-name">{{r.name}}</span><span class="r-sub">{{r.sub}}</span></span><span class="r-side"><span class="{{r.mc}}">{{r.m}}</span><span class="{{r.tc}}">{{r.t}}</span></span></button></sc-for></div>
      <p class="note">Fixed height, two lines, tier shape first. State changes recolour in place; a row moves only when it enters or leaves a lane. Never a coloured left border.</p></div>
    <div><h2 class="sec">Case-file step with "why?" and Learn line</h2>
      <section class="step st-warn"><div class="st-head"><span class="st-n">4</span><h3>Risk and size</h3><span class="tag t-act">LOOK</span><button type="button" class="why" aria-expanded="{{whyP}}" onClick="{{toggleWhy}}">why?</button></div>
        <sc-if value="{{whyOpen}}" hint-placeholder-val="{{false}}"><p class="whytext">Lots that fit = the smaller of 1R / risk per lot (9) and the capital cap / premium per lot (1), from risk_budget.yaml. <button type="button" class="term" onClick="{{openTerm}}">Learn more</button></p></sc-if>
        <sc-if value="{{learn}}" hint-placeholder-val="{{true}}"><p class="learnline">Risk = (entry - stop) x quantity, also shown in R. Information only; it never changes the stop.</p></sc-if>
        <dl class="kv" style="margin-top:8px"><div><dt>1 lot to stop</dt><dd>₹645 = 0.11 R</dd></div><div><dt>Lots by risk / cap</dt><dd>9 / 1</dd></div><div><dt>Fits</dt><dd>1 lot</dd></div></dl></section>
      <sc-if value="{{termOpen}}" hint-placeholder-val="{{false}}"><div class="pop" role="note" aria-label="Glossary"><h4>1R and the capital cap</h4><p>1R is the rupee risk of one standard trade, a percent of capital. The cap limits premium in one trade.</p><p><strong>In MarketMind:</strong> 1R = your risk percent of Kite start-of-day cash (demo ₹6,000 of ₹3,00,000); cap 4% = ₹12,000. Information only (D-006, T-400).</p><p class="src">Source: risk_budget.yaml; D-006</p><button type="button" class="why x" onClick="{{closeTerm}}" aria-label="Close the glossary card">Close</button></div></sc-if></div>
  </div>

  <h2 class="sec">Table (tabular numerals, units in the header, right-aligned numbers)</h2>
  <div class="card wrapx" style="padding:0"><table class="tbl"><thead><tr><th>Contract</th><th class="n">Entry ₹</th><th class="n">Exit ₹</th><th class="n">Qty</th><th class="n">Gross ₹</th><th class="n">Charges ₹</th><th class="n">Net ₹</th><th class="n">Trade R</th><th>Outcome</th></tr></thead>
    <tbody><tr><td>NIFTY 13th w OCT 25050 PE</td><td class="n">80.75</td><td class="n">98.30</td><td class="n">65</td><td class="n up">+1,140.75</td><td class="n">61.84</td><td class="n up">+1,078.91</td><td class="n up">+1.90</td><td><span class="tag t-ok">T1 FIRST</span></td></tr>
      <tr class="sel"><td>NIFTY 13th w OCT 25150 CE</td><td class="n">92.60</td><td class="n">71.80</td><td class="n">65</td><td class="n down">-1,352.00</td><td class="n">58.87</td><td class="n down">-1,410.87</td><td class="n down">-1.36</td><td><span class="tag t-crit">STOP FIRST</span></td></tr></tbody></table></div>

  <div class="grid2">
    <div><h2 class="sec">Chart frame (reference only, opened on request)</h2>
      <div class="ondemand"><span>Chart, reference only. Nothing loads until you open it. Key F.</span><button type="button" class="btn" onClick="{{openChart}}">Open chart</button></div>
      <p class="note">Except the Live chart page, no page shows or loads a chart by default. Drawer from the right, Esc closes, the list stays visible. Plain wheel never zooms; Ctrl + wheel zooms; levels are read-only lines with labels on the axis.</p></div>
    <div><h2 class="sec">Banners (one slot, under the strip)</h2>
      <div class="banner crit" role="alert"><span class="g g-crit"></span><strong>CRITICAL</strong><span class="grow">BANKNIFTY OCT 56500 PE · rule stop reached · your decision</span><button type="button" class="btn btn-crit">Show</button></div>
      <div class="banner warn"><strong>STALE</strong><span class="grow">Kite prices as of 11:41:10 (2 min 10 s). Stop alerts paused.</span></div>
      <div class="banner test"><strong>TEST DATA</strong><span class="grow">Replay of 03 Oct. Never approvable.</span></div>
      <div class="banner info"><strong>READ-ONLY</strong><span class="grow">Over Wi-Fi: changes are made on the desk PC.</span></div></div>
  </div>

  <div class="grid2">
    <div><h2 class="sec">Tour step (non-modal)</h2>
      <sc-if value="{{tourOn}}" hint-placeholder-val="{{true}}"><div class="tour" role="dialog" aria-modal="false" aria-label="Tour"><strong>Tour {{tourN}} of 3</strong><span class="grow">{{tourText}}</span><button type="button" class="btn" onClick="{{tourNext}}">{{tourNextLabel}}</button><button type="button" class="btn" onClick="{{tourSkip}}">Skip</button></div></sc-if>
      <sc-if value="{{tourOff}}" hint-placeholder-val="{{false}}"><button type="button" class="btn" onClick="{{tourStart}}">Replay the tour</button></sc-if>
      <p class="note">Never starts by itself between 09:15 and 15:40. Skip on every step. Replay from the ? menu.</p></div>
    <div><h2 class="sec">Empty and error states</h2>
      <div class="empty"><b>No open trades</b>Either nothing is open, or Kite is not logged in on this machine. <a class="c-dec" href="#settings">Settings</a></div>
      <div class="empty" style="margin-top:8px;border-color:var(--critL)"><b class="c-crit">UNAVAILABLE: Tracker not answering</b>The last known rows stay with an amber frame since 11:38. Nothing is inferred.</div></div>
  </div>
  <sc-if value="{{chartOpen}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Chart"><h3 style="margin:0">Chart · NIFTY 13th w OCT 25200 CE · 5m</h3>
    <svg viewBox="0 0 640 240" role="img" aria-label="Premium line with entry and stop lines (DEMO)"><rect x="0" y="0" width="640" height="240" rx="4" style="fill:var(--plot)"></rect><line x1="8" x2="560" y1="70" y2="70" style="stroke:var(--up)" stroke-dasharray="2 3"></line><line x1="8" x2="560" y1="130" y2="130" style="stroke:var(--info)" stroke-dasharray="5 3"></line><line x1="8" x2="560" y1="200" y2="200" style="stroke:var(--crit)"></line><polyline points="8,140 60,132 112,138 164,120 216,112 268,118 320,100 372,96 424,90 476,84 556,80" fill="none" style="stroke:var(--tx)" stroke-width="1.6"></polyline></svg>
    <div class="drawer-foot"><span>Reference only. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close chart</button></div></div></sc-if>
</div></div>'''

comp_script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { light: false, learn: true, why: false, term: false, sel: 0, filter: 'all', tour: 1, chart: false }; }
  renderVals() {
    var self = this, st = this.state, put = function (p) { self.setState(p); };
    var TOUR = ['The list holds one row per trade or idea; the shape is the alert tier.', 'Select a row for its case file: the same steps every time.', 'Press why? for the rule behind any state.'];
    var R = [['g g-crit', 'BANKNIFTY OCT 56500 PE', '1 lot (30) · 10:58 · LTP 182.40 · 3 s', '-₹693', 'r-metric down', 'STOP REACHED', 'tag t-crit'], ['g g-act', 'NIFTY 13th w OCT 25200 CE', '1 lot (65) · 11:12 · LTP 131.60 · 3 s', '+₹871', 'r-metric up', 'EARLY EXIT', 'tag t-act']];
    return {
      rootCls: st.light ? 'light' : '', darkP: st.light ? 'false' : 'true', lightP: st.light ? 'true' : 'false',
      setDark: function () { put({ light: false }); }, setLight: function () { put({ light: true }); },
      learn: st.learn, learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', toggleLearn: function () { put({ learn: !st.learn }); },
      whyOpen: st.why, whyP: st.why ? 'true' : 'false', toggleWhy: function () { put({ why: !st.why }); },
      termOpen: st.term, openTerm: function () { put({ term: true }); }, closeTerm: function () { put({ term: false }); },
      rows: R.map(function (r, i) { return { g: r[0], name: r[1], sub: r[2], m: r[3], mc: r[4], t: r[5], tc: r[6], cls: 'row' + (st.sel === i ? ' is-sel' : ''), cur: st.sel === i ? 'true' : 'false', pick: function () { put({ sel: i }); } }; }),
      filters: [['all', 'All', 'g g-none'], ['crit', 'Critical', 'g g-crit'], ['act', 'Action', 'g g-act'], ['dec', 'Decide', 'g g-dec']].map(function (f) { return { l: f[1], g: f[2], p: st.filter === f[0] ? 'true' : 'false', pick: function () { put({ filter: f[0] }); } }; }),
      tourOn: st.tour > 0, tourOff: st.tour === 0, tourN: String(st.tour), tourText: st.tour ? TOUR[st.tour - 1] : '', tourNextLabel: st.tour >= 3 ? 'Done' : 'Next',
      tourNext: function () { put({ tour: st.tour >= 3 ? 0 : st.tour + 1 }); }, tourSkip: function () { put({ tour: 0 }); }, tourStart: function () { put({ tour: 1 }); },
      chartOpen: st.chart, openChart: function () { put({ chart: true }); }, closeChart: function () { put({ chart: false }); }
    };
  }
}'''
write(F, 'Components.dc.html', page('Components', comp_body, comp_script, 1440, 2200, DENSITY_CSS))

# ---------------- States (status semantics in context)
states_body = '''<div class="{{rootCls}}"><div class="page">
  <header class="strip"><h1 class="pt">Status semantics</h1><span class="pill">one vocabulary for every page</span><div class="spacer"></div>
    <div class="seg" role="group" aria-label="Theme"><button type="button" aria-pressed="{{darkP}}" onClick="{{setDark}}">Dark</button><button type="button" aria-pressed="{{lightP}}" onClick="{{setLight}}">Light</button></div><span class="pill demo">DEMO</span></header>
  <div class="grid3" style="margin-top:12px">
    <sc-for list="{{states}}" as="s" hint-placeholder-count="9">
      <div class="card"><h3><span class="{{s.tagCls}}">{{s.word}}</span><span class="grow"></span></h3>
        <div class="{{s.mockCls}}" style="border-radius:6px;padding:8px 10px;border:1px solid var(--line)"><span class="num" style="{{s.numStyle}}">{{s.num}}</span> <span class="c-dim" style="font-size:12px">{{s.meta}}</span></div>
        <p class="note" style="color:var(--mu);font-size:12.5px">{{s.rule}}</p><p class="note">Source: {{s.src}}</p></div>
    </sc-for>
  </div>
  <div class="card" style="margin-top:12px"><h3>Rules that hold everywhere</h3>
    <dl class="kv" style="grid-template-columns:repeat(auto-fill,minmax(300px,1fr))"><div><dt>Unknown is never zero</dt><dd style="font-family:IBM Plex Sans,sans-serif">A missing value reads UNKNOWN or UNAVAILABLE with its reason; a missing P&amp;L is never ₹0.</dd></div><div><dt>Age travels with the number</dt><dd style="font-family:IBM Plex Sans,sans-serif">Every live number has its source age within one glance; stale numbers grey with "as of".</dd></div><div><dt>Word or shape first</dt><dd style="font-family:IBM Plex Sans,sans-serif">Colour confirms; it never carries the meaning alone.</dd></div><div><dt>Nothing moves under the cursor</dt><dd style="font-family:IBM Plex Sans,sans-serif">Inserts wait behind an "N new" pill while the pointer is over a list.</dd></div></dl></div>
</div></div>'''
STATES = [
    ['LIVE', 'tag t-ok', '', 'color:var(--tx)', '182.40', 'Kite 3 s', 'Live only when the source says so and the age is under its stale limit.', 'monitoring.quote_stale_seconds; Insight STALE_AFTER_SECONDS'],
    ['STALE', 'tag t-act', '', 'color:var(--dim)', '182.40', 'as of 11:41:10 (2 min 10 s) · stop alerts paused', 'Greyed, with the "as of" time; dependent alerts say they are paused.', 'ideas.yaml monitoring.quote_stale_seconds (120 s)'],
    ['FROZEN', 'tag t-act', '', 'color:var(--dim)', '25,184.30', 'NIFTY spot frozen 15:15 · closing auction', 'Index spot 15:15-15:35; spot-based values read UNAVAILABLE; premiums stay live.', 'RULES-VERIFICATION RV-003; session_schedule.yaml'],
    ['UNAVAILABLE', 'tag t-crit t-out', '', 'color:var(--crit)', 'UNAVAILABLE', 'ban list not loaded', 'Never PASS, never blank; a fail-closed gate treats it as not passed.', 'risk.yaml idea_gate; D-006'],
    ['UNKNOWN', 'tag t-act', '', 'color:var(--act)', 'R unknown', 'no stop recorded', 'A value that cannot be measured; never guessed afterwards.', 'Tracker analytics limitations'],
    ['TEST DATA', 'tag t-act', 'hatch', 'color:var(--tT)', '₹1,450', 'replay of 03 Oct', 'Hatched frame; never approvable; never in live totals.', 'T-254 FT-05'],
    ['DEMO DATA', 'tag t-demo', '', 'color:var(--tx)', '₹6,000', 'illustrative', 'Solid yellow pill on the page; every number labelled.', 'CLAUDE.md honest data'],
    ['SHADOW', 'tag t-info', '', 'color:var(--tx)', 'SHADOW', 'forwarding OFF · no orders', 'The trading mode; a glossary button; cannot be changed from a page.', 'risk.yaml mode; CLAUDE.md'],
    ['READ-ONLY (LAN)', 'tag t-dec', '', 'color:var(--tx)', 'Copy', 'no write control rendered', 'Phone and LAN sessions read everything, write nothing (HTTP 403); Copy is allowed.', 'T-381'],
]
states_script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { light: false }; }
  renderVals() {
    var self = this, S = __S__;
    return { rootCls: this.state.light ? 'light' : '', darkP: this.state.light ? 'false' : 'true', lightP: this.state.light ? 'true' : 'false',
      setDark: function () { self.setState({ light: false }); }, setLight: function () { self.setState({ light: true }); },
      states: S.map(function (s) { return { word: s[0], tagCls: s[1], mockCls: s[2], numStyle: s[3], num: s[4], meta: s[5], rule: s[6], src: s[7] }; }) };
  }
}'''.replace('__S__', json.dumps(STATES, ensure_ascii=False))
write(F, 'States.dc.html', page('Status semantics', states_body, states_script, 1440, 1300, DENSITY_CSS))

gen_teaching.write(F, {
    'title': 'Teaching patterns', 'h1': 'Design system: the teaching layer',
    'intro': 'The five teaching components every page uses. They explain the rule behind the number on screen, from the product\'s own decisions and config, and never slow a click during market hours.',
    'why': {'chip': 'CHASE +12.8%', 'chipCls': 'chip t-act', 'text': 'The ask is 12.8% above the idea\'s entry, over the 10% chase limit (risk.yaml entry.max_premium_chase_percent), so approving needs a written reason.'},
    'gl0': {'pre': 'Open risk', 'term': 'account R', 'post': '· 0.30 R', 'plain': 'Rupees divided by your 1R: your risk percent of Kite start-of-day cash, frozen for the day (T-400).', 'source': 'risk_budget.yaml'},
    'review': [['Result', '-1.36 trade R net'], ['Entry vs chase limit 10%', '+11.8% · broken', 'bad'], ['Exit at the stop', '4.80 pts past', 'bad'], ['To learn', 'Two rules broken: chase limit and stop.']],
    'cmp': {'title': 'Any section', 'rows': [['Value', 'number · unit · age']], 'learn': 'One explanation line, in reserved space, so Learn mode never moves a row or a button.', 'look': 'the number first, then its unit and age.'},
    'glossary': gen_teaching.COMMON_GLOSSARY,
    'tour': [['Strip', 'Status words and ages first.'], ['List', 'One row per subject; the shape is the tier.'], ['Detail', 'The same steps every time.'], ['Why', 'The rule behind any state.'], ['Learn', 'Explanation lines on or off.']],
})
