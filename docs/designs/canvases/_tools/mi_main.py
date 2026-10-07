import json
from ds_build import page, write

F = 'mi-design'
CSS = '''
.band{margin-top:10px;display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px}
.bc{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:9px 11px;display:flex;flex-direction:column;gap:3px;min-width:0;position:relative}
.bc .h{display:flex;align-items:center;gap:6px;font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;font-weight:600}
.bc .h .why{margin-left:auto}
.bc b{font-family:"IBM Plex Mono",monospace;font-size:15.5px;font-weight:600}
.bc small{font-size:12px;color:var(--mu)}
.bc .whytext{position:absolute;top:36px;left:6px;right:6px;z-index:6;margin:0;box-shadow:0 6px 18px rgba(0,0,0,.45)}
.layout{display:grid;grid-template-columns:minmax(220px,270px) minmax(0,1fr);gap:12px;margin-top:10px;align-items:start}
.qnav{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:6px;display:flex;flex-direction:column;gap:4px}
.qnav .lbl{font-size:11px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;padding:6px 8px 2px;font-weight:600}
.q{display:block;width:100%;text-align:left;background:transparent;border:1px solid transparent;color:var(--tx);border-radius:6px;padding:8px 10px;cursor:pointer}
.q:hover{background:var(--s2)}.q[aria-current="true"]{background:var(--s3);border-color:var(--decL)}
.q b{display:block;font-size:13.5px}.q span{display:block;font-size:12px;color:var(--mu)}
.answer{background:var(--s1);border:1px solid var(--decL);border-radius:8px;padding:12px 14px;position:relative}
.answer h2{margin:0 0 6px;font-size:17px;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.answer .lead{margin:0;font-size:14px}
.answer .meta{margin-top:8px;font-size:12px;color:var(--dim);display:flex;flex-wrap:wrap;gap:4px 14px}
.pop{position:fixed;right:16px;bottom:16px;width:min(440px,92vw);z-index:25;margin:0}
.cls{font-family:"IBM Plex Sans",sans-serif;font-size:11px;font-weight:700;border-radius:4px;padding:1px 5px}
.c-LB{color:var(--up);background:var(--decBg)}.c-SB{color:var(--down);background:var(--actBg)}.c-SC{color:var(--up);background:var(--s2)}.c-LU{color:var(--down);background:var(--s2)}.c-UN{color:var(--dim);background:var(--s2)}
.tbl tr.atm td{background:var(--s3)}
.tbl td.k{text-align:center;font-family:"IBM Plex Mono",monospace;font-weight:600}
.shadeL{background:linear-gradient(to left,rgba(240,136,62,.28) var(--w),transparent var(--w))}
.shadeR{background:linear-gradient(to right,rgba(121,184,255,.28) var(--w),transparent var(--w))}
.pills2{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.pills2 button{background:var(--s2);border:1px solid var(--line);color:var(--mu);border-radius:999px;padding:3px 10px;cursor:pointer;font-family:"IBM Plex Mono",monospace;font-size:12px}
.pills2 button[aria-pressed="true"]{background:var(--s3);color:var(--tx);border-color:var(--line2)}
details.ref{background:var(--s1);border:1px solid var(--line);border-radius:8px;padding:8px 12px}
details.ref summary{cursor:pointer;color:var(--mu)}
@media (max-width:780px){.layout{grid-template-columns:minmax(0,1fr)}.qnav{flex-direction:row;overflow-x:auto}.q{min-width:190px}}
'''

body = '''<div class="page">
  <header class="strip" aria-label="Insight status">
    <div class="seg" role="group" aria-label="Index"><sc-for list="{{indices}}" as="x" hint-placeholder-count="2"><button type="button" aria-pressed="{{x.p}}" onClick="{{x.pick}}">{{x.l}}</button></sc-for></div>
    <div class="seg" role="group" aria-label="Preview the time"><sc-for list="{{times}}" as="t" hint-placeholder-count="3"><button type="button" aria-pressed="{{t.p}}" onClick="{{t.pick}}">{{t.l}}</button></sc-for></div>
    <span class="pill">{{sessionText}}</span>
    <span class="{{srcCls}}"><span class="{{dotCls}}"></span>{{srcText}}</span>
    <button type="button" class="pill pill-btn" onClick="{{termKite}}">Kite-derived: not independent confirmation</button>
    <div class="spacer"></div>
    <button type="button" class="pill pill-btn learnbtn" aria-pressed="{{learnP}}" onClick="{{toggleLearn}}">Learn {{learnWord}}</button><button type="button" class="pill pill-btn" onClick="{{startTour}}">Tour</button><span class="pill demo">DEMO DATA</span>
  </header>
  <sc-if value="{{frozen}}" hint-placeholder-val="{{false}}"><div class="banner warn"><strong>SPOT FROZEN</strong><span class="grow">Index spot is frozen from 15:15 (closing auction). Spot-based values read UNAVAILABLE. The expiring series settles on the 15:30 index close; options trade to 15:40. NIFTY FUT 25,196.40 shown as a labelled live proxy.</span></div></sc-if>
  <sc-if value="{{tourOn}}" hint-placeholder-val="{{false}}"><div class="tour" role="dialog" aria-modal="false" aria-label="Tour"><strong>Tour {{tourN}} of 5</strong><span class="grow">{{tourText}}</span><button type="button" class="btn" onClick="{{tourNext}}">{{tourNextLabel}}</button><button type="button" class="btn" onClick="{{tourSkip}}">Skip</button></div></sc-if>

  <section class="band" aria-label="Market context now">
    <sc-for list="{{band}}" as="b" hint-placeholder-count="6"><div class="bc"><div class="h">{{b.h}}<button type="button" class="why" aria-expanded="{{b.whyP}}" onClick="{{b.whyClick}}" aria-label="{{b.whyAria}}">why?</button></div><b class="{{b.cls}}">{{b.v}}</b><small>{{b.s}}</small><sc-if value="{{b.showWhy}}" hint-placeholder-val="{{false}}"><p class="whytext">{{b.why}}</p></sc-if></div></sc-for>
  </section>

  <div class="layout">
    <nav class="qnav" aria-label="Questions"><span class="lbl">Ask a question</span>
      <sc-for list="{{qs}}" as="q" hint-placeholder-count="5"><button type="button" class="q" aria-current="{{q.cur}}" onClick="{{q.pick}}"><b>{{q.title}}</b><span>{{q.sub}}</span></button></sc-for></nav>
    <div class="stack">
      <section class="answer" aria-label="Answer"><h2>{{a.title}} <button type="button" class="why" aria-expanded="{{aWhyP}}" onClick="{{toggleAWhy}}">why these readings?</button></h2>
        <p class="lead">{{a.lead}}</p>
        <sc-if value="{{aWhy}}" hint-placeholder-val="{{false}}"><p class="whytext">{{a.why}}</p></sc-if>
        <sc-if value="{{learn}}" hint-placeholder-val="{{false}}"><p class="learnline">{{a.learn}}</p></sc-if>
        <div class="chips" style="margin-top:8px"><span class="c-dim" style="font-size:12px">Terms:</span><sc-for list="{{a.terms}}" as="g" hint-placeholder-count="3"><button type="button" class="gchip" onClick="{{g.open}}">{{g.label}}</button></sc-for></div>
        <div class="meta"><span>{{a.meta}}</span><span>Readings are context, never a recommendation.</span></div></section>
      <sc-if value="{{notNifty}}" hint-placeholder-val="{{false}}"><p class="note">DEMO: detail tables are filled for NIFTY; the band shows BANKNIFTY.</p></sc-if>

      <sc-if value="{{isQ1}}" hint-placeholder-val="{{true}}">
        <section class="card"><h3>Open interest by strike · recorded ATM ±20 window · L units and lots · ΔOI vs previous session (06 Oct) <span class="from">from Call vs put OI analytics, Option chain</span></h3>
          <div class="wrapx"><table class="tbl"><thead><tr><th class="n">CE ΔOI</th><th class="n">CE OI (lots)</th><th class="n">CE OI (L)</th><th>Strike</th><th class="n">PE OI (L)</th><th class="n">PE OI (lots)</th><th class="n">PE ΔOI</th></tr></thead>
            <tbody><sc-for list="{{oiRows}}" as="r" hint-placeholder-count="9"><tr class="{{r.rowCls}}"><td class="n">{{r.ced}}</td><td class="n">{{r.cel}}</td><td class="n shadeL" style="{{r.ceW}}">{{r.ce}}</td><td class="k">{{r.k}}</td><td class="n shadeR" style="{{r.peW}}">{{r.pe}}</td><td class="n">{{r.pel}}</td><td class="n">{{r.ped}}</td></tr></sc-for></tbody></table></div>
          <p class="note">Shading is proportional to OI; no chart is drawn. Lots = units ÷ 65.</p></section>
        <div class="grid2">
          <section class="card"><h3>Largest OI per side <span class="from">from Smart money &amp; walls</span></h3>
            <dl class="kv"><div><dt>Largest put OI</dt><dd>25,000 · 95.0 L · runner-up 25,050 80.2 L · margin 15.6%</dd></div><div><dt>Largest call OI</dt><dd class="c-act">25,300 · 92.5 L · runner-up 25,200 88.4 L · margin 4.4% · WEAK</dd></div><div><dt>Distance from spot</dt><dd>-184.3 / +115.7 pts</dd></div><div><dt>Max pain</dt><dd>25,150 · descriptive only</dd></div><div><dt>Movement through the day</dt><dd>UNAVAILABLE (migration velocity not computed)</dd></div></dl>
            <p class="note">No evidence that the largest-OI strike acts as support or resistance: the holder side is not observable, and a wall flips when its margin over the runner-up is under 15% (WEAK). Source: options.py WALLS_CAVEAT.</p></section>
          <section class="card"><h3>Intraday OI timeline <span class="from">chart, reference only</span></h3><div class="ondemand"><span>Put OI, call OI and spot through the day. Not loaded until you open it.</span><button type="button" class="btn" onClick="{{openOi}}">Open chart</button></div></section>
        </div>
      </sc-if>

      <sc-if value="{{isQ2}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>Build-up near the money · ATM ±2 · vs previous session (06 Oct) <span class="from">from Live ATM ± 2 signals, Option chain</span></h3>
          <div class="wrapx"><table class="tbl"><thead><tr><th class="n">CE OI (L)</th><th class="n">CE ΔOI</th><th class="n">CE LTP</th><th>CE class</th><th>Strike</th><th>PE class</th><th class="n">PE LTP</th><th class="n">PE ΔOI</th><th class="n">PE OI (L)</th><th class="n">Strike PCR</th></tr></thead>
            <tbody><sc-for list="{{chain}}" as="c" hint-placeholder-count="5"><tr class="{{c.rowCls}}"><td class="n">{{c.ceOi}}</td><td class="n">{{c.ceD}}</td><td class="n">{{c.ceL}}</td><td><span class="{{c.ceCls}}">{{c.ceC}}</span></td><td class="k">{{c.k}}</td><td><span class="{{c.peCls}}">{{c.peC}}</span></td><td class="n">{{c.peL}}</td><td class="n">{{c.peD}}</td><td class="n">{{c.peOi}}</td><td class="n">{{c.pcr}}</td></tr></sc-for></tbody></table></div>
          <p class="note">Counts: calls 3 long build-up · 1 short covering · 1 unclassified; puts 2 short build-up · 2 long unwinding · 1 unclassified. OI change status: LOADED (06 Oct snapshot).</p></section>
        <div class="grid2">
          <section class="card"><h3>OI-change premium flow <span class="from">from Smart money &amp; walls</span></h3>
            <dl class="kv"><div><dt>Flow agreement index</dt><dd>64 / 100 · not a probability</dd></div><div><dt>Net classed premium flow</dt><dd>+₹1.25 Cr</dd></div><div><dt>PE short-build-up premium</dt><dd>₹2.10 Cr (consistent with put writing)</dd></div><div><dt>CE short-build-up premium</dt><dd>₹0.85 Cr (consistent with call writing)</dd></div><div><dt>Writer pressure (OI share)</dt><dd>52.8% PE : 47.2% CE</dd></div><div><dt>Dominant writer at ATM</dt><dd>balanced OI</dd></div></dl></section>
          <section class="card"><h3>Strike build-up lab · Smart OI trends <span class="from">charts, reference only</span></h3><div class="ondemand"><span>The strike quadrant (OI change % vs price change %, with play) and the Smart OI flow over the day.</span><button type="button" class="btn" onClick="{{openLab}}">Open chart</button></div></section>
        </div>
      </sc-if>

      <sc-if value="{{isQ3}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>Pick a contract · ATM ±2 (a deep-linked strike is added to the list) <span class="from">from Option chain, Price vs OI</span></h3>
          <div class="pills2" role="group" aria-label="Contract"><sc-for list="{{strikes}}" as="s" hint-placeholder-count="7"><button type="button" aria-pressed="{{s.p}}" onClick="{{s.pick}}">{{s.l}}</button></sc-for></div>
          <dl class="kv"><sc-for list="{{liq}}" as="l" hint-placeholder-count="10"><div><dt>{{l.k}}</dt><dd class="{{l.cls}}">{{l.v}}</dd></div></sc-for></dl>
          <p class="note">Bid and ask come from Kite market depth (options.py best bid/ask). Delta and theta are model values at the shown IV; IV percentile reads n/a until 20 sessions are recorded (T-320).</p></section>
        <section class="card"><h3>Price vs OI · option chart <span class="from">charts, reference only</span></h3><div class="ondemand"><span>CE and PE price vs OI, straddle and strike PCR through the day; 5-minute option chart with OTT and ADX/DMI.</span><button type="button" class="btn" onClick="{{openOpt}}">Open chart</button></div></section>
      </sc-if>

      <sc-if value="{{isQ4}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>Rule readings · ATM ±2 <span class="from">from Live ATM ± 2 signals, Option confluence, Signal radar</span></h3>
          <div class="wrapx"><table class="tbl"><thead><tr><th>Contract</th><th>Reading</th><th class="n">Score (uncalibrated)</th><th>Why</th></tr></thead><tbody><sc-for list="{{rules}}" as="r" hint-placeholder-count="4"><tr><td>{{r.k}}</td><td>{{r.read}}</td><td class="n">{{r.score}}</td><td>{{r.why}}</td></tr></sc-for></tbody></table></div></section>
        <section class="card"><h3>Confluence and radar <span class="from">uncalibrated</span></h3>
          <dl class="kv"><div><dt>Rule agreement index</dt><dd>38 / 100 · not a probability</dd></div><div><dt>Corridor confluence (uncalibrated)</dt><dd>62.5 / 100</dd></div><div><dt>Radar weights (uncalibrated)</dt><dd>positioning 35 · price 30 · straddle 20 · walls 15</dd></div><div><dt>State</dt><dd>WATCH</dd></div><div><dt>AlphaTrend / TrendDir</dt><dd>BULLISH / +0.31</dd></div><div><dt>Shonya / proximity</dt><dd>ABOVE / 37%</dd></div></dl></section>
      </sc-if>

      <sc-if value="{{isQ5}}" hint-placeholder-val="{{false}}">
        <section class="card"><h3>NIFTY · numbers first <span class="from">from Index chart, ticker</span></h3>
          <dl class="kv"><div><dt>Last · vs previous close</dt><dd class="up">{{q5.last}}</dd></div><div><dt>Open / high / low</dt><dd>25,078 / 25,201 / 25,061</dd></div><div><dt>Previous session H / L / C</dt><dd>25,236 / 25,051 / 25,079.60</dd></div><div><dt>Between the largest OI strikes</dt><dd>25,000 (-184) and 25,300 (+116)</dd></div><div><dt>India VIX</dt><dd>12.84 · -2.1% · context only (D-005)</dd></div><div><dt>Breadth (NIFTY 50)</dt><dd>31 up / 18 down · 49 quoted</dd></div><div><dt>NIFTY FUT (Oct)</dt><dd>25,196.40 · basis +12.10</dd></div><div><dt>Index VWAP</dt><dd>UNAVAILABLE (D-002) · futures VWAP later</dd></div><div><dt>Event today</dt><dd>none in event_calendar.yaml</dd></div></dl>
          <div class="ondemand" style="margin-top:8px"><span>Index chart, reference only.</span><span style="display:flex;gap:8px"><button type="button" class="btn" onClick="{{openIdx}}">Open chart</button><a class="btn" href="#chart">Open in Live chart</a></span></div></section>
      </sc-if>

      <sc-if value="{{isRef}}" hint-placeholder-val="{{false}}">
        <details class="ref" open="open"><summary>Seller view (reference, not MarketMind's ideas)</summary>
          <p class="note" style="color:var(--mu);font-size:13px">Short strangle: sell 24900 PE and 25300 CE (two legs; not an iron condor). Model POP 61% (risk-neutral model), not a measured hit rate. Net credit, cushion, theta, max risk, target exit and stop as the original radar listed them. MarketMind's ideas are long options only.</p></details>
        <details class="ref" style="margin-top:8px"><summary>Smart trade bot (paper trading) · not applicable</summary><p class="note" style="color:var(--mu);font-size:13px">The original Insight paper bot's statistics and journal (with MAE and MFE), read-only. MarketMind never trades.</p></details>
      </sc-if>
      <div class="ondemand" style="border-style:solid"><span><b style="color:var(--tx)">Feeds the Orchestrator case file.</b> The same context summary (corridor PCR with its window, the largest OI strikes with runner-up and WEAK, build-up at the idea's strike, the flow agreement index, one data age) fills the desk's "Market context" card. Context, never confirmation.</span></div>
    </div>
  </div>
  <sc-if value="{{hasTerm}}" hint-placeholder-val="{{false}}"><div class="pop" role="note" aria-label="Glossary"><h4>{{term.title}}</h4><p>{{term.plain}}</p><p><strong>In MarketMind:</strong> {{term.product}}</p><p class="src">Source: {{term.source}}</p><button type="button" class="why x" onClick="{{closeTerm}}" aria-label="Close the glossary card">Close</button></div></sc-if>
  <sc-if value="{{chartOpen}}" hint-placeholder-val="{{false}}"><div class="drawer" role="dialog" aria-modal="false" aria-label="Chart"><h3 style="margin:0">{{chartTitle}}</h3>
    <svg viewBox="0 0 640 240" role="img" aria-label="{{chartTitle}} (DEMO shape)"><rect x="0" y="0" width="640" height="240" rx="4" style="fill:var(--plot)"></rect><polyline points="8,190 60,180 112,170 164,160 216,140 268,146 320,130 372,120 424,112 476,102 528,96 632,90" fill="none" style="stroke:var(--up)" stroke-width="1.8"></polyline><polyline points="8,110 60,114 112,120 164,118 216,130 268,140 320,138 372,150 424,154 476,160 528,166 632,170" fill="none" style="stroke:var(--down)" stroke-width="1.8"></polyline></svg>
    <div class="drawer-foot"><span>Reference only. Kite-derived. Esc closes.</span><button type="button" class="btn" onClick="{{closeChart}}">Close chart</button></div></div></sc-if>
  <div class="foot"><span>DEMO DATA · illustrative OI and prices · prototype of T-392 (revised after the trader review)</span><span>Decision support only.</span></div>
</div>'''

DATA = {
    'oi': [[25000, 30.1, '+0.4', 95.0, '+3.1'], [25050, 33.4, '+0.6', 80.2, '+2.4'], [25100, 41.2, '-2.1', 72.6, '+6.8'], [25150, 52.0, '+3.4', 68.1, '+5.2'], [25200, 88.4, '+4.6', 60.3, '-1.8'], [25250, 71.0, '+5.9', 44.0, '-0.9'], [25300, 92.5, '+0.3', 30.2, '+0.2'], [25350, 64.0, '+1.1', 18.4, '+0.1'], [25400, 58.2, '+0.8', 12.1, '+0.0']],
    'chain': [[25100, '41.2', '-2.1', '142.60', 'SC', 'SB', '58.40', '+6.8', '72.6', '1.76'], [25150, '52.0', '+3.4', '108.90', 'LB', 'SB', '74.20', '+5.2', '68.1', '1.31'], [25200, '88.4', '+4.6', '79.60', 'LB', 'LU', '96.20', '-1.8', '60.3', '0.68'], [25250, '71.0', '+5.9', '57.10', 'LB', 'LU', '123.40', '-0.9', '44.0', '0.62'], [25300, '92.5', '+0.3', '39.80', 'UN', 'UN', '155.10', '+0.2', '30.2', '0.33']],
    # contract: ltp, bid, ask, vol lots, oi lots, iv, delta, theta pts/day
    'liq': {'25100 CE': [142.60, 142.50, 142.70, 612000, 63380, 12.6, 0.62, -6.1], '25150 CE': [108.90, 108.85, 108.95, 741000, 80000, 12.3, 0.54, -6.6], '25200 CE': [79.60, 79.55, 79.65, 984000, 136000, 12.1, 0.45, -6.8],
            '25250 CE': [57.10, 57.05, 57.15, 896000, 109230, 11.9, 0.37, -6.5], '25300 CE': [39.80, 39.75, 39.85, 1120000, 142310, 11.8, 0.29, -5.9], '25100 PE': [58.40, 58.35, 58.45, 830000, 111690, 13.8, -0.38, -5.7], '25200 PE': [96.20, 96.10, 96.30, 595000, 92770, 13.2, -0.55, -6.4]},
}
script = '''class Component extends DCLogic {
  constructor(props) { super(props); this.state = { idx: 'NIFTY', time: 'in', q: 'q1', learn: false, term: '', bandWhy: '', aWhy: false, tour: 0, strike: '25200 CE', chart: '' }; }
  gloss() {
    return {
      kite: ['Kite-derived', 'Every Insight number comes from Kite data, reshaped by the Insight data service.', 'Never counted as independent confirmation of Kite in a gate or in idea evidence.', 'ARCHITECTURE.md; labels.js PROVIDER_NOTE'],
      pcr: ['PCR and its window', 'Put OI divided by call OI over a named set of strikes. A high PCR can mean put writing or put hedging; OI cannot tell which.', 'Every PCR names its window: ATM ±2 corridor, one strike, or the recorded ATM ±20 window (never all listed strikes).', 'options.py ALL_RECORDED; T-372'],
      buildup: ['OI build-up', 'Price change with OI change at a strike, vs the previous session: long build-up, short build-up, short covering, long unwinding.', 'As the service classes it, with counts per side; Unclassified below materiality. One trade can open or close a position for either side: "consistent with", never proof.', 'options.py; labels.js'],
      wall: ['OI concentration (wall)', 'The strike with the largest put or call OI in the recorded window.', 'No evidence it acts as support or resistance; the holder side is unobservable. Shown with its runner-up and WEAK when the margin is under 15%.', 'options.py WALLS_CAVEAT'],
      maxpain: ['Max pain', 'The strike at which the summed intrinsic value of all open options at expiry is smallest.', 'Descriptive only: no evidence it attracts the index.', 'options.py MAX_PAIN_DEFINITION'],
      flow: ['Flow agreement index', 'How one-sided the OI-change premium flow is, 0-100.', 'Uncalibrated; not a probability. A different number from the rule agreement index.', 'labels.js AGREEMENT_NOTE'],
      rule: ['Rule agreement index', 'How one-sided the rule readings are, 0-100.', 'Uncalibrated; not a probability. Rule matches are unvalidated.', 'labels.js; T-363'],
      atm: ['ATM ±2', 'The at-the-money strike and two strikes on each side: five strikes, 200 points on NIFTY.', 'The corridor most panels use.', 'market_context.yaml buildup'],
      iv: ['IV, delta, theta', 'IV: the volatility that makes the model match the premium. Delta: premium change per index point. Theta: premium lost per day.', 'Model values at the shown IV; unstable on expiry day (under 1 day to the 15:30 settlement instant).', 'options.py years_to_expiry; T-320'],
      vol: ['Volatility context', 'India VIX: the market\\'s 30-day implied volatility for NIFTY.', 'Context only: the regime layer has no decision value (D-005).', 'D-005']
    };
  }
  renderVals() {
    var self = this, st = this.state, G = this.gloss(), put = function (p) { self.setState(p); }, D = __D__;
    var frozen = st.time === 'late';
    var age = st.time === 'stale' ? '2 min 10 s · STALE' : '4 s';
    var CTX = {
      NIFTY: [['Spot · expiry', frozen ? 'FROZEN 25,184.30' : '25,184.30', frozen ? 'c-act' : 'up', frozen ? 'since 15:15 · NIFTY FUT 25,196.40 live proxy' : '▲ +104.70 vs previous close · ATM 25,200', 'ATM is the strike nearest spot (step 50). From 15:15 spot is frozen by the closing auction; the futures price is shown as a labelled proxy.', 'atm'],
        ['Expiry', 'Tue 13 Oct', '', '4 trading days · next weekly Mon 19 Oct (20 Oct holiday)', 'Weekly NIFTY expires on Tuesday; a holiday Tuesday moves it to the previous trading day (NSE/FAOP/68747). No automatic switch to the next series.', 'atm'],
        ['PCR by window', '0.80 · 0.94', '', 'ATM ±2 corridor · recorded ATM ±20 window', '0.80 puts per call near the money; 0.94 over the recorded ATM ±20 window. Two windows, two numbers; neither is a signal.', 'pcr'],
        ['Largest OI', '25,000 / 25,300', '', 'put -184 pts · call +116 pts (WEAK, margin 4.4%)', 'Largest put OI 25,000 (margin 15.6% over 25,050) and call OI 25,300 (margin 4.4% over 25,200: WEAK, it can flip). Not support or resistance.', 'wall'],
        ['Build-up ATM ±2', 'C 3·1·1 · P 2·2·1', '', 'calls LB·SC·UN · puts SB·LU·UN · vs 06 Oct', 'Calls: 3 long build-up (25,150-25,250), 1 short covering (25,100), 1 unclassified (25,300). Puts: 2 short build-up (25,100-25,150), 2 long unwinding (25,200-25,250), 1 unclassified.', 'buildup'],
        ['Flow agreement · data', '64 / 100', '', 'flow index, not a probability · KITE_LIVE ' + age, 'The flow agreement index measures how one-sided the OI-change premium flow is. The rule agreement index (Q4) is a different number.', 'flow']],
      BANKNIFTY: [['Spot · expiry', '56,412.10', 'down', '▼ -101.60 vs previous close · ATM 56,400', 'BANKNIFTY step 100.', 'atm'], ['Expiry', 'Tue 27 Oct', '', 'monthly · 13 trading days', 'BANKNIFTY has monthly expiries only.', 'atm'],
        ['PCR by window', '1.24 · 1.06', '', 'ATM ±2 corridor · recorded ATM ±20 window', '1.24 puts per call near the money.', 'pcr'], ['Largest OI', '56,000 / 57,000', '', 'put -412 · call +588 pts', 'Margins 18% and 22% over the runner-ups.', 'wall'],
        ['Build-up ATM ±2', 'C 1·2·2 · P 3·1·1', '', 'vs 06 Oct', 'Counts per side.', 'buildup'], ['Flow agreement · data', '41 / 100', '', 'KITE_LIVE ' + age, 'Flow index.', 'flow']]
    };
    var band = CTX[st.idx].map(function (b, i) { var key = st.idx + i;
      return { h: b[0], v: b[1], cls: b[2], s: b[3], why: b[4], showWhy: st.bandWhy === key, whyP: st.bandWhy === key ? 'true' : 'false', whyAria: 'Why: ' + b[0], whyClick: function () { put({ bandWhy: st.bandWhy === key ? '' : key }); } }; });
    var Q = [['q1', 'Where is open interest concentrated?', 'largest OI per side, by strike', 'Put OI is largest at 25,000 (95.0 L, margin 15.6%) and call OI at 25,300 (92.5 L, margin only 4.4% over 25,200: WEAK). Spot sits 116 points under the call concentration. Max pain 25,150 (descriptive).', 'The table lists OI per strike over the recorded ATM ±20 window with change vs the previous session; the walls are the top strike per side with their runner-up.', 'OI shows where contracts are open, not who holds them or where price must turn. Read the margin to the runner-up before trusting a "wall".', ['wall', 'maxpain', 'pcr']],
      ['q2', 'Who is building positions?', 'build-up near the money, flow', 'Near the money vs 06 Oct: calls 3 long build-up, 1 short covering, 1 unclassified; puts 2 short build-up, 2 long unwinding, 1 unclassified. Consistent with call buying and put writing; not proof.', 'Each class pairs the price change and the OI change at one strike vs the previous session, as the Insight service classes it.', 'One trade can open or close a position for either side. Read the counts on both sides, not one strike.', ['buildup', 'flow', 'atm']],
      ['q3', 'Is this option liquid, and what does it cost?', 'bid/ask, spread per lot, delta, theta', 'NIFTY 13th w OCT ' + st.strike + ': see the card below for bid/ask, the spread per lot, volume and OI in lots, and delta and theta per lot.', 'Bid/ask from Kite depth; spread checked against the 2.0% limit the desk uses; delta and theta are model values.', 'What one lot costs to enter and exit: the spread per lot, then how much the premium moves per 10 index points and per day.', ['iv', 'atm']],
      ['q4', 'What do the rules read?', 'rule matches (unvalidated)', 'At 25200 CE a rule condition is met (option above its OTT, OI rising). Rule agreement index 38/100: readings are mixed. No rule here is validated.', 'Original Insight rules; scores are uncalibrated and carry no measured edge.', 'A rule match is a condition, not a forecast. Read the reason column, not the score.', ['rule']],
      ['q5', 'How is the index moving?', 'numbers first; chart on request', 'NIFTY is +104.70 vs the previous close, between the largest OI strikes 25,000 and 25,300; VIX 12.84 is 2.1% lower.', 'Kite index values; the index has no volume, so its VWAP is unavailable (D-002).', 'Numbers answer the question; the chart is reference, on request.', ['vol', 'wall']],
      ['ref', 'Reference', 'seller view · original paper bot', 'Material kept for comparison, not used in session.', 'MarketMind ideas are long options only; the paper bot is not applicable.', 'Reference only.', ['kite']]];
    var q = Q.filter(function (x) { return x[0] === st.q; })[0];
    var L = D.liq[st.strike], lot = 65, sp = L[2] - L[1];
    var fmt = function (n) { return n.toLocaleString('en-IN'); };
    var liq = [['Bid / ask', L[1].toFixed(2) + ' / ' + L[2].toFixed(2) + ' · Kite ' + age, ''], ['Spread', sp.toFixed(2) + ' = ₹' + (sp * lot).toFixed(2) + '/lot · ' + (sp / L[0] * 100).toFixed(2) + '% of premium (limit 2.0%)', 'c-ok'],
      ['Volume today', fmt(L[3]) + ' lots', ''], ['Open interest', fmt(L[4]) + ' lots', ''], ['IV', frozen ? 'UNAVAILABLE after 15:15 (spot frozen)' : L[5].toFixed(1) + '% · percentile n/a (20 sessions)', frozen ? 'c-act' : ''],
      ['Delta (model)', frozen ? 'UNAVAILABLE after 15:15' : L[6].toFixed(2) + ' → ₹' + Math.abs(L[6] * 10 * lot).toFixed(2) + '/lot per 10 index points', frozen ? 'c-act' : ''],
      ['Theta (model, IV ' + L[5].toFixed(1) + '%)', (L[7]).toFixed(1) + ' pts/day = ₹' + Math.abs(L[7] * lot).toFixed(2) + '/lot per day', 'down'],
      ['Cost of 1 lot', '₹' + (L[0] * lot).toFixed(2) + ' · capital cap ₹12,000 fits ' + Math.floor(12000 / (L[0] * lot)), ''], ['Largest OI in the way', st.strike.indexOf('CE') > 0 ? 'call 25,300 (WEAK) · ' + (25300 - Number(st.strike.slice(0, 5))) + ' pts above the strike' : 'put 25,000 · ' + (Number(st.strike.slice(0, 5)) - 25000) + ' pts below the strike', ''],
      ['Expiry', 'Tue 13 Oct · 4 trading days · on expiry day IV and theta are unstable (under 1 day to the 15:30 settlement instant)', '']];
    var tg = st.term && G[st.term] ? G[st.term] : null;
    var TOUR = ['The band: spot and expiry, PCR by named window, the largest OI strikes, build-up counts, the flow agreement index and the data age.', 'Ask a question on the left instead of hunting through twelve tabs; every old field is inside one question.', 'Each question opens with a factual answer, its baseline (vs the previous session) and its age.', 'Charts are reference only and open on request; numbers answer first.', 'The same context feeds the desk case file. Dotted terms and why? explain each reading from the service\\'s own definitions.'];
    var CH = { oi: 'Intraday OI timeline · NIFTY', lab: 'Strike build-up lab and Smart OI flow · NIFTY', opt: 'NIFTY 13th w OCT ' + st.strike + ' · price vs OI · 5m option chart', idx: 'NIFTY 5m · index chart' };
    var TIMES = { pre: 'PRE-OPEN 09:10 · option data dated previous session (06 Oct)', in: 'OPEN 11:42:05 IST', stale: 'OPEN 11:44:15 IST', late: 'OPEN 15:20 · F&O to 15:40' };
    return {
      indices: ['NIFTY', 'BANKNIFTY'].map(function (x) { return { l: x, p: st.idx === x ? 'true' : 'false', pick: function () { put({ idx: x, bandWhy: '' }); } }; }),
      times: [['pre', '09:10'], ['in', '11:42'], ['stale', 'stale'], ['late', '15:20']].map(function (t) { return { l: t[1], p: st.time === t[0] ? 'true' : 'false', pick: function () { put({ time: t[0] }); } }; }),
      sessionText: TIMES[st.time], srcText: 'KITE_LIVE · ' + (st.time === 'pre' ? 'previous session snapshot' : age), srcCls: st.time === 'stale' ? 'pill' : 'pill', dotCls: st.time === 'stale' ? 'dot stale' : 'dot', frozen: frozen,
      band: band, notNifty: st.idx !== 'NIFTY',
      learnP: st.learn ? 'true' : 'false', learnWord: st.learn ? 'ON' : 'OFF', learn: st.learn, toggleLearn: function () { put({ learn: !st.learn }); },
      tourOn: st.tour > 0, tourN: String(st.tour), tourText: st.tour ? TOUR[st.tour - 1] : '', tourNextLabel: st.tour >= 5 ? 'Done' : 'Next',
      startTour: function () { put({ tour: 1 }); }, tourNext: function () { put({ tour: st.tour >= 5 ? 0 : st.tour + 1 }); }, tourSkip: function () { put({ tour: 0 }); },
      termKite: function () { put({ term: 'kite' }); }, closeTerm: function () { put({ term: '' }); },
      hasTerm: Boolean(tg), term: tg ? { title: tg[0], plain: tg[1], product: tg[2], source: tg[3] } : { title: '', plain: '', product: '', source: '' },
      qs: Q.map(function (x) { return { title: x[1], sub: x[2], cur: st.q === x[0] ? 'true' : 'false', pick: function () { put({ q: x[0], aWhy: false }); } }; }),
      a: { title: q[1], lead: q[3], why: q[4], learn: q[5], meta: 'NIFTY · KITE_LIVE · ' + age + ' · Δ vs previous session (06 Oct) · Kite-derived', terms: q[6].map(function (k) { return { label: G[k][0], open: function () { put({ term: k }); } }; }) },
      aWhy: st.aWhy, aWhyP: st.aWhy ? 'true' : 'false', toggleAWhy: function () { put({ aWhy: !st.aWhy }); },
      isQ1: st.q === 'q1', isQ2: st.q === 'q2', isQ3: st.q === 'q3', isQ4: st.q === 'q4', isQ5: st.q === 'q5', isRef: st.q === 'ref',
      oiRows: D.oi.map(function (r) { return { k: String(r[0]), ce: r[1].toFixed(1), cel: fmt(Math.round(r[1] * 100000 / lot)), ced: r[2], pe: r[3].toFixed(1), pel: fmt(Math.round(r[3] * 100000 / lot)), ped: r[4],
        ceW: '--w:' + (r[1] / 95 * 100).toFixed(0) + '%', peW: '--w:' + (r[3] / 95 * 100).toFixed(0) + '%', rowCls: r[0] === 25200 ? 'atm' : '' }; }),
      chain: D.chain.map(function (c) { var N = { LB: 'Long build-up', SB: 'Short build-up', SC: 'Short covering', LU: 'Long unwinding', UN: 'Unclassified' };
        return { k: String(c[0]), ceOi: c[1], ceD: c[2], ceL: c[3], ceC: N[c[4]], ceCls: 'cls c-' + c[4], peC: N[c[5]], peCls: 'cls c-' + c[5], peL: c[6], peD: c[7], peOi: c[8], pcr: c[9], rowCls: c[0] === 25200 ? 'atm' : '' }; }),
      strikes: Object.keys(D.liq).map(function (s) { return { l: s, p: st.strike === s ? 'true' : 'false', pick: function () { put({ strike: s }); } }; }),
      liq: liq.map(function (l) { return { k: l[0], v: l[1], cls: l[2] }; }),
      rules: [['25200 CE', 'Rule match (unvalidated): option above its OTT', '72', 'premium 3.25 above OTT; OI +4.6 L (long build-up vs 06 Oct)'], ['25150 PE', 'Rule match (unvalidated): short build-up', '58', 'OI +5.2 L while premium falls'], ['25250 CE', 'No rule met', '55', 'below its OTT'], ['25100 PE', 'No rule met', '49', 'mixed readings']].map(function (r) { return { k: r[0], read: r[1], score: r[2] + ' /100', why: r[3] }; }),
      q5: { last: frozen ? 'FROZEN 25,184.30 (15:15)' : '25,184.30 · +104.70 (+0.42%)' },
      chartOpen: Boolean(st.chart), chartTitle: st.chart ? CH[st.chart] : '', closeChart: function () { put({ chart: '' }); },
      openOi: function () { put({ chart: 'oi' }); }, openLab: function () { put({ chart: 'lab' }); }, openOpt: function () { put({ chart: 'opt' }); }, openIdx: function () { put({ chart: 'idx' }); }
    };
  }
}'''.replace('__D__', json.dumps(DATA))
write(F, 'Main.dc.html', page('Market Insight', body, script, 1440, 1100, CSS))
