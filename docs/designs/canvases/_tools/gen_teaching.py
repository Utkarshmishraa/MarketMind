"""Writes Teaching.dc.html for the three canvases (desk, personal trades, market insight) from one template."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the canvases folder (same as ds_build.ROOT)

TEMPLATE = r'''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title><script src="./support.js"></script></head><body><x-dc><helmet><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&amp;family=IBM+Plex+Sans:wght@400;500;600;700&amp;display=swap"></link><style>
body{margin:0;background:#0e1116;color:#e7eaef;font-family:"IBM Plex Sans",system-ui,sans-serif;font-size:13.5px;line-height:1.45}
*{box-sizing:border-box}
:root{--s1:#151a21;--s2:#1b212a;--s3:#232a35;--line:#2b3340;--mu:#a9b2bf;--dim:#8f99a8;--crit:#ff8a80;--act:#f2b544;--dec:#c9b3ff;--ok:#7fd8b4}
button{font:inherit}
button:focus-visible{outline:2px solid #f6f0a0;outline-offset:2px}
.wrap{max-width:1440px;margin:0 auto;padding:18px 16px 26px}
h1{font-size:19px;margin:0 0 4px}
h2{font-size:13px;letter-spacing:.07em;color:var(--dim);text-transform:uppercase;margin:24px 0 10px;font-weight:600}
.sub{color:var(--mu);margin:0;max-width:980px}
.demo{display:inline-block;background:#f2d16b;color:#1a1300;font-weight:700;font-size:11px;letter-spacing:.05em;border-radius:999px;padding:1px 8px;margin-left:8px;vertical-align:middle}
.grid5{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.pat{background:var(--s1);border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:8px}
.pat h3{margin:0;font-size:14px}
.pat .mock{background:#12161c;border:1px solid var(--line);border-radius:8px;padding:10px}
.pat dl{margin:0;display:grid;gap:4px}
.pat dt{font-size:11px;letter-spacing:.06em;color:var(--dim);text-transform:uppercase}
.pat dd{margin:0 0 4px;color:#d5dde8;font-size:12.5px}
.chip{font-size:11px;font-weight:700;letter-spacing:.05em;border-radius:4px;padding:1px 6px}
.t-crit{color:var(--crit);background:#3b1c1e}.t-act{color:var(--act);background:#33290f}.t-dec{color:var(--dec);background:#241a3a}
.why{background:transparent;border:1px solid #3a4352;color:var(--mu);border-radius:999px;font-size:11.5px;padding:0 9px;min-height:24px;min-width:24px;margin-left:6px}
.whytext{margin:8px 0 0;font-size:12.5px;color:#d9e2ee;background:#17212c;border:1px solid #2c3e52;border-radius:6px;padding:7px 10px}
.term{border-bottom:1px dotted #8fa3bf}
.pop{margin-top:8px;background:#18202b;border:1px solid #34506c;border-radius:8px;padding:8px 10px;font-size:12.5px}
.pop b{display:block;margin-bottom:2px}
.pop .src{font-family:"IBM Plex Mono",monospace;font-size:11px;color:var(--dim)}
.learnline{margin:6px 0 0;font-size:12.5px;color:#bfe9d8;background:#132620;border:1px solid #23463b;border-radius:6px;padding:6px 10px}
.tourmark{background:#16222f;border:1px solid #2d4f70;border-radius:8px;padding:8px 10px;color:#d6ebff;font-size:12.5px}
.review div{display:flex;justify-content:space-between;gap:10px;font-size:12.5px;border-top:1px solid #222a35;padding:3px 0}
.review div span:last-child{font-family:"IBM Plex Mono",monospace;text-align:right}
.ok{color:var(--ok)}.bad{color:var(--crit)}.mu{color:var(--mu)}
table{width:100%;border-collapse:collapse;background:var(--s1);border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:8px 10px;border-top:1px solid var(--line);font-size:12.5px}
th{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);border-top:0;background:#171c24}
td.k{font-weight:600;white-space:nowrap}
td.src{font-family:"IBM Plex Mono",monospace;font-size:11.5px;color:var(--mu)}
.tourlist{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px;list-style:none;margin:0;padding:0}
.tourlist li{background:var(--s1);border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.tourlist b{display:block;font-family:"IBM Plex Mono",monospace;color:var(--dec);font-size:12px;margin-bottom:4px}
.cmp{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.cmp .pat{min-height:180px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden;margin-bottom:10px}
.seg button{background:var(--s2);color:var(--mu);border:0;padding:5px 12px;cursor:pointer}
.seg button[aria-pressed="true"]{background:var(--s3);color:#e7eaef;font-weight:600}
.rules{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.rules ul{margin:0;padding-left:18px;color:#d5dde8;font-size:12.5px}
.rules li{margin:3px 0}
@media (max-width:820px){.cmp,.rules{grid-template-columns:1fr}}
</style></helmet>
<div class="wrap">
  <h1>__H1__<span class="demo">DEMO DATA</span></h1>
  <p class="sub">__INTRO__</p>

  <h2>The five teaching patterns</h2>
  <div class="grid5">
    <div class="pat"><h3>1 · "Why am I seeing this?"</h3>
      <div class="mock"><span class="{{why.chipCls}}">{{why.chip}}</span><button type="button" class="why" aria-expanded="true">why?</button><p class="whytext">{{why.text}} <span class="term">Learn more</span></p></div>
      <dl><dt>Where</dt><dd>Every alert, state chip and verdict.</dd><dt>Rule</dt><dd>One plain sentence, built from the rule that produced the state, with its config key. Opens on click, hover or focus; Esc closes; never covers an action button.</dd></dl></div>
    <div class="pat"><h3>2 · Glossary term</h3>
      <div class="mock">{{gl0.pre}} <span class="term">{{gl0.term}}</span> {{gl0.post}}<div class="pop"><b>{{gl0.term}}</b>{{gl0.plain}}<div class="src">Source: {{gl0.source}}</div></div></div>
      <dl><dt>Where</dt><dd>A dotted underline on a term the first time it appears in a view; the full list is in the ? menu.</dd><dt>Rule</dt><dd>Two sentences plus "In MarketMind" and an example with the page's own numbers. Never a wall of text.</dd></dl></div>
    <div class="pat"><h3>3 · First-run tour</h3>
      <div class="mock"><div class="tourmark"><b>Tour 1 of {{tourCount}}</b> {{tour0}}</div></div>
      <dl><dt>When</dt><dd>Offered once per page version, outside market hours; during the session it waits as a chip ("Take the tour after the close"). Replay from the ? menu.</dd><dt>Rule</dt><dd>Non-modal, 4-6 steps, Skip on every step, never starts by itself on a trading day from the 09:00 pre-open to the F&O close 15:40.</dd></dl></div>
    <div class="pat"><h3>4 · Learn mode</h3>
      <div class="mock"><span class="chip t-dec">Learn mode ON</span><p class="learnline">{{learn0}}</p></div>
      <dl><dt>ON</dt><dd>Adds one explanation line per section, the "Look at" coach and the glossary chips.</dd><dt>OFF</dt><dd>Lines hidden; why-buttons and glossary stay on hover / focus. At 09:15 with Learn ON, a one-line offer to switch; never automatic, never a modal.</dd></dl></div>
    <div class="pat"><h3>5 · After the close: what happened, what to learn</h3>
      <div class="mock review"><sc-for list="{{review}}" as="r" hint-placeholder-count="5"><div><span>{{r.k}}</span><span class="{{r.cls}}">{{r.v}}</span></div></sc-for></div>
      <dl><dt>Rule</dt><dd>Only checks the product can measure from your own fills and rules. The "to learn" line names the broken rule; no generic tips, no advice.</dd></dl></div>
  </div>

  <h2>Learn mode ON vs OFF (same section)</h2>
  <div class="seg" role="group" aria-label="Compare"><button type="button" aria-pressed="{{onP}}" onClick="{{setOn}}">Show ON</button><button type="button" aria-pressed="{{offP}}" onClick="{{setOff}}">Show OFF</button></div>
  <div class="cmp">
    <div class="pat"><h3>{{cmp.title}} <span class="chip t-dec">{{modeWord}}</span></h3>
      <div class="mock"><sc-for list="{{cmp.rows}}" as="r" hint-placeholder-count="3"><div class="review"><div><span>{{r.k}}</span><span>{{r.v}}</span></div></div></sc-for>
      <sc-if value="{{isOn}}" hint-placeholder-val="{{true}}"><p class="learnline">{{cmp.learn}}</p><p class="mu" style="margin:6px 0 0;font-size:12px">Look at: {{cmp.look}}</p></sc-if>
      <sc-if value="{{isOff}}" hint-placeholder-val="{{false}}"><p class="mu" style="margin:6px 0 0;font-size:12px">Learn OFF: explanation lines hidden. "why?" and the glossary still open on click or focus. (Density, Comfort or Compact, is a separate switch and never changes content.)</p></sc-if></div></div>
    <div class="pat"><h3>What never changes with Learn mode</h3>
      <dl><dt>Speed</dt><dd>No extra network call per click; content is one cached file. No popover opens by itself; nothing blocks a click.</dd>
      <dt>Layout</dt><dd>Learn lines are reserved under each section header, so turning Learn on or off never moves a row or a button.</dd>
      <dt>Safety</dt><dd>Teaching text never approves, ranks or recommends. It explains the rule that produced the number on screen.</dd></dl></div>
  </div>

  <h2>Glossary for this page</h2>
  <table><thead><tr><th>Term</th><th>Plain meaning</th><th>In MarketMind</th><th>Source of the explanation</th></tr></thead>
    <tbody><sc-for list="{{glossary}}" as="g" hint-placeholder-count="8"><tr><td class="k">{{g.term}}</td><td>{{g.plain}}</td><td>{{g.product}}</td><td class="src">{{g.source}}</td></tr></sc-for></tbody></table>

  <h2>Tour for this page</h2>
  <ol class="tourlist"><sc-for list="{{tour}}" as="t" hint-placeholder-count="5"><li><b>{{t.n}} · {{t.where}}</b>{{t.text}}</li></sc-for></ol>

  <h2>Content rules (honest teaching)</h2>
  <div class="rules">
    <div class="pat"><h3>Always</h3><ul><li>Explain from the product's own rules: DECISIONS.md, risk / alerts / early-exit config, Tracker methodology. Each entry carries its source key.</li><li>Numbers in explanations are read from live config (for example the chase limit), never typed into the text.</li><li>Say what a value is not: "not a probability", "not a stop", "not independent confirmation".</li><li>Use the trader's own numbers in examples, labelled DEMO in the prototype.</li></ul></div>
    <div class="pat"><h3>Never</h3><ul><li>Advice ("you should buy", "book now"), certainty ("high probability", "sure"), or generic trading tips not backed by a product rule.</li><li>STRONG BUY, certainty %, AI TOP PICK, conviction, "validated" (T-363 grep test covers teaching content too).</li><li>A modal, an auto-opening popover or a tour during market hours.</li><li>Teaching text that hides or replaces a state, a number or a warning.</li></ul></div>
  </div>
</div>
</x-dc><script type="text/x-dc" data-dc-script data-props='{"$preview":{"width":1440,"height":1500}}'>class Component extends DCLogic {
  constructor(props) { super(props); this.state = { on: true }; }
  renderVals() {
    var self = this, D = __DATA__;
    return {
      why: D.why, gl0: D.gl0, tourCount: String(D.tour.length), tour0: D.tour[0][1], learn0: D.cmp.learn,
      review: D.review.map(function (r) { return { k: r[0], v: r[1], cls: r[2] || '' }; }),
      cmp: { title: D.cmp.title, learn: D.cmp.learn, look: D.cmp.look, rows: D.cmp.rows.map(function (r) { return { k: r[0], v: r[1] }; }) },
      isOn: this.state.on, isOff: !this.state.on, modeWord: this.state.on ? 'Learn ON' : 'Learn OFF',
      onP: this.state.on ? 'true' : 'false', offP: this.state.on ? 'false' : 'true',
      setOn: function () { self.setState({ on: true }); }, setOff: function () { self.setState({ on: false }); },
      glossary: D.glossary.map(function (g) { return { term: g[0], plain: g[1], product: g[2], source: g[3] }; }),
      tour: D.tour.map(function (t, i) { return { n: String(i + 1), where: t[0], text: t[1] }; })
    };
  }
}</script></body></html>
'''

COMMON_GLOSSARY = [
    ['Trade R and account R', 'Trade R = result divided by this trade\'s own planned risk. Account R = rupees divided by your 1R.', 'Outcomes use trade R (needs a stop at entry; never guessed). Sizing and the daily budget use account R: 1R = your risk percent of the day\'s base, frozen for the day (T-400).', 'T-353; risk_budget.yaml'],
    ['Stop and trail', 'The stop is where the plan says the trade is wrong. A trail moves the stop towards profit after a target.', 'Only the rule stop and its trail. Never tightened to fit a budget; the budget changes the lot count.', 'R-083; ideas.yaml exits.trailing'],
    ['Approval vs acknowledge', 'Approve = your recorded decision on an idea. Acknowledge = "I have seen this alert".', 'Neither places an order. Acknowledging stops the sound and banner; the state stays.', 'T-283; alerts.yaml'],
    ['SHADOW mode', 'Signals are recorded and analysed; nothing is sent to Telegram, nothing is traded.', 'The default; cannot be changed from a page.', 'CLAUDE.md safe defaults; risk.yaml'],
    ['UNAVAILABLE / fail-closed', 'A check that could not run. Fail-closed means it counts as not passed.', 'Alert-quality gates never show PASS with an UNAVAILABLE check; approve needs a written reason, or is impossible if BLOCKED.', 'D-006; risk_gate.py'],
    ['1R and the capital cap', '1R is the rupee risk of one standard trade, a percent of capital. The cap limits the premium in one trade.', '1R = your risk percent of the day\'s base: the lower of Kite opening balance minus collateral (whether the opening balance includes collateral is UNVERIFIED) and your capital cap, frozen for the day. Daily budget used = realised net loss + loss if every stop fills, from entry, charges included; UNAVAILABLE while any open leg has no stop (T-400 review M1, M3, M8). Information only (D-006).', 'risk_budget.yaml; D-006'],
]

PAGES = {
    'desk-design': {
        'title': 'Desk teaching', 'h1': 'Orchestrator desk: teaching the user',
        'intro': 'The desk teaches in place: a why-sentence on every alert and step, glossary terms with dotted underlines, a replayable tour, a Learn mode switch and an after-the-close review on every closed trade. Built on the existing coach (T-340, coach-content.json) and Learn mode.',
        'why': {'chip': 'STOP REACHED', 'chipCls': 'chip t-crit', 'text': 'You hold this trade and its price reached the rule stop, so it is CRITICAL (alerts.yaml tiers.critical). The decision to exit is yours.'},
        'gl0': {'pre': 'Risk gate', 'term': 'UNAVAILABLE', 'post': '· ban list not loaded', 'plain': 'A check that could not run. The gate fails closed: it never shows PASS.', 'source': 'D-006; risk_gate.py'},
        'review': [['Result', '+2.0 R net'], ['Stop set at entry', 'yes', 'ok'], ['Entry inside 09:30-14:45', 'yes · 09:31', 'ok'], ['Alert time vs your fill', 'alert 10:51 · fill 10:58 (+7 min, premium +2.4%)'], ['Chase limit (risk.yaml 10%)', 'within', 'ok'], ['Exit before 15:15', 'yes', 'ok'], ['To learn', 'Nothing broken.']],
        'cmp': {'title': '3 Evidence', 'rows': [['Risk gate', 'PASS 6 of 6'], ['Backtest', 'n 41 · -0.06 R after costs'], ['Edge', 'NONE SHOWN']],
                'learn': 'Gates check alert quality (ban list, time, spread, volume). A check that cannot run is UNAVAILABLE and never counts as PASS.',
                'look': 'backtest n and the after-cost result first; a small n means the result says little.'},
        'glossary': COMMON_GLOSSARY + [
            ['Alert tiers', 'CRITICAL interrupts; ACTION is visible and quiet; DECIDE is a highlight; INFO never interrupts.', 'Only alerts about trades you hold can be CRITICAL or ACTION.', 'alerts.yaml tiers'],
            ['Early-exit warning', 'A prompt that something moved against an open trade before the stop.', 'Display only; never moves the stop. Review the position; it is not a stop.', 'T-331; early_exit.yaml'],
            ['Rule match (unproven)', 'A rule found the setup; that does not mean it makes money.', 'Shown with backtest n, after-cost R and interval; "no edge shown" is the default.', 'D-008, D-009; T-363'],
            ['Stop-limit entry', 'Buy only if the premium trades up to a trigger; the limit caps the price paid.', '"Above 96.00" means stop-limit trigger 96.00, never a plain limit (which fills at once below).', 'Trader review 7 Oct, item 2'],
        ],
        'tour': [['List', 'Everything today, one row per trade or idea, in five fixed lanes. Nothing moves by itself.'],
                 ['Tier shapes', 'Square = critical, triangle = action, diamond = needs your decision, circle = info.'],
                 ['Case file', 'Select a row: the same seven steps, top to bottom. A step that does not apply says N/A.'],
                 ['Why and glossary', 'Press "why?" for the rule behind a state; dotted words open the glossary.'],
                 ['Learn mode', 'Learn mode adds explanation lines. Switch it off for a compact desk during the session.']],
    },
    'pt-design': {
        'title': 'Trades teaching', 'h1': 'Personal trades: teaching the user',
        'intro': 'Personal trades is where the trader learns most: every closed trade gets a review built from its fills and the product\'s rules, every figure says its basis, and the performance view explains n, intervals and why a small sample says little.',
        'why': {'chip': 'NO STOP', 'chipCls': 'chip t-act', 'text': 'This trade has no stop recorded, so its risk and its R cannot be measured. Set your stop to record them; no order is placed.'},
        'gl0': {'pre': 'Open P&L', 'term': 'fills basis', 'post': '· gross', 'plain': 'P&L computed from your actual Kite fills (FIFO), not from an average price. Gross = before charges.', 'source': 'fills_basis.py; T-270'},
        'review': [['Result', '-1.30 trade R gross · -1.36 net (-₹1,410.87)'], ['Stop set at entry', 'yes · rule stop 76.60', 'ok'], ['Idea entry / your fill', '82.80 / 92.60 (+11.8%) · risk per lot ₹403 → ₹1,040', 'bad'], ['Exited at or before the stop', 'no · 4.80 pts past (₹312)', 'bad'], ['Alert → fill', '3 min'], ['To learn', 'Two rules broken: the chased fill raised the risk per lot 2.6x; the slip past the stop cost 0.30 trade R.']],
        'cmp': {'title': 'Closed trade · charges', 'rows': [['Gross', '+₹1,140.00'], ['Charges', '₹58.10'], ['Net', '+₹1,081.90']],
                'learn': 'Net = gross minus charges from config/costs.yaml (brokerage per executed order, STT, exchange, SEBI, stamp, GST). Hover Charges for the breakdown.',
                'look': 'net, then R; a winning gross can be a small net on one lot.'},
        'glossary': COMMON_GLOSSARY + [
            ['Fills basis (gross / net)', 'P&L from your actual fills, FIFO. Gross before charges, net after.', 'One P&L figure per position, always with its basis.', 'T-253, T-270; fills_basis.py'],
            ['Charges', 'Brokerage, STT, exchange, SEBI, stamp duty and GST on each order.', 'A model from config/costs.yaml, versioned; reconciled with Console where available.', 'costs.yaml; T-376'],
            ['MAE / MFE', 'Worst and best price move against / for you while the trade was open, in R.', 'Shown when minute bars exist; otherwise "not measurable".', 'T-353 design'],
            ['n and interval', 'n = how many trades a figure uses. The interval shows how far the true value could be.', 'Headline figures need n of at least 20; below that they say "needs n of 20".', 'analytics.py minimum samples'],
            ['What to fix', 'Behaviour checks measured on your own trades (revenge sizing, averaging down, exits past the stop...).', 'Shown only when the sample is big enough and the impact is negative; descriptive, not advice.', 'analytics.py behaviour()'],
        ],
        'tour': [['Strip', 'Today in one line: net, gross, charges and open P&L, each with its basis.'],
                 ['Trade list', 'Open trades first, then closed today, then earlier ones. One row per trade (per leg).'],
                 ['Trade file', 'Select a trade: the same steps as the Orchestrator case file, from the alert that led to it to its outcome.'],
                 ['Review', 'After a trade closes: which of your rules held, alert timing against your fill, outcome in R.'],
                 ['Performance', 'Your results over a period, each figure with its n and interval, and the measured "what to fix".']],
    },
    'mi-design': {
        'title': 'Insight teaching', 'h1': 'Market insight: teaching the user',
        'intro': 'Market insight is full of jargon. The page answers questions first and teaches each term where it appears: what it measures, its strike window and baseline (vs the previous session), what it is not (a probability, support or resistance, confirmation of Kite), and where the definition comes from. No PCR threshold is taught as a signal.',
        'why': {'chip': 'PCR 1.24', 'chipCls': 'chip t-dec', 'text': 'Corridor PCR (ATM ±2) is 1.24: 1.24 puts open for each call near the money. It can mean put writing or put hedging; OI alone cannot tell which.'},
        'gl0': {'pre': 'PCR', 'term': 'window', 'post': '· ATM ±2 corridor', 'plain': 'The set of strikes the ratio is computed over. ATM ±2 and all quoted strikes can give different answers.', 'source': 'T-372; labels.js'},
        'review': [['Context at your entry 10:58', 'corridor PCR (ATM ±2) 1.08 · largest put OI 25,000'], ['Context at your exit 13:05', 'corridor PCR (ATM ±2) 0.91 · calls ATM ±2: 3 long build-up'], ['Counted as confirmation?', 'no: Kite-derived'], ['Reading', 'facts only: context is recorded, not scored against the outcome']],
        'cmp': {'title': 'Who is building positions? · ATM ±2 · vs previous session', 'rows': [['Calls', '3 long build-up · 1 short covering · 1 unclassified'], ['Puts', '2 short build-up · 2 long unwinding · 1 unclassified'], ['Flow agreement index', '64 / 100']],
                'learn': 'Short build-up = price down with OI up vs the previous session: consistent with new writing, not proof of who traded. The flow agreement index is how one-sided the flow is, not a probability.',
                'look': 'the class at the strikes nearest spot, and whether CE and PE agree.'},
        'glossary': COMMON_GLOSSARY[:1] + COMMON_GLOSSARY[4:5] + [
            ['Open interest (OI)', 'Positions still open at a strike. Kite reports units; NSE counts a lot as one contract.', 'Shown in lakh units and in lots (units ÷ lot size); change is vs the previous session.', 'insight_data; options.py'],
            ['OI build-up', 'Long build-up (price up, OI up), short build-up (price down, OI up), short covering (price up, OI down), long unwinding (price down, OI down), each vs the previous session.', 'Shown exactly as the service classes it, with counts per side; below materiality it is "Unclassified". One trade can open or close a position for either side, so it is "consistent with", never proof.', 'options.py; labels.js buildupLabel'],
            ['PCR window', 'Put OI divided by call OI over a named set of strikes. A high PCR can mean put writing (support built by sellers) or put buying as a hedge; OI cannot tell which.', 'Every PCR names its window: ATM ±2 corridor, one strike, or the recorded ATM ±20 window (never all listed strikes).', 'options.py ALL_RECORDED; T-372'],
            ['IV', 'Implied volatility: the volatility that makes the option model match the market premium. Higher IV = dearer options.', 'Shown per strike in the chain; IV can fall sharply after an event.', 'Option chain (Kite)'],
            ['ATM ±2', 'The at-the-money strike (nearest to spot) and two strikes either side: five strikes.', 'The corridor most panels use; strike step from the instrument list.', 'market_context.yaml buildup'],
            ['OI concentration (wall)', 'The strike with the largest put or call OI in the recorded window.', 'There is no evidence it acts as support or resistance; the holder side is not observable. Shown with the runner-up and WEAK when the margin is under 15%.', 'options.py WALLS_CAVEAT'],
            ['Max pain', 'The strike at which the summed intrinsic value of all open options at expiry is smallest.', 'Descriptive only: no evidence it attracts the index.', 'options.py MAX_PAIN_DEFINITION'],
            ['Rule agreement index / Flow agreement index', 'Two different 0-100 measures: how one-sided the rule readings are, and how one-sided the OI-change premium flow is.', 'Each is named on screen with its source; uncalibrated; not a probability or conviction.', 'labels.js AGREEMENT_NOTE; D-009'],
            ['Kite-derived', 'Every Insight number comes from Kite data.', 'Never counted as independent confirmation of Kite in any gate or evidence.', 'ARCHITECTURE.md insight_data'],
            ['Model POP', 'Probability of profit from a risk-neutral option model.', 'A model output, not a measured hit rate.', 'Signal radar labels'],
        ],
        'tour': [['Context band', 'The market in one band: volatility, PCR by window, OI walls, agreement index and the data state.'],
                 ['Questions', 'Pick a question: support and resistance, who is building positions, is this option liquid and fair, what the rules read, how the index moves.'],
                 ['Answer card', 'Each question opens with a short factual answer, its source and age, then the detailed panels.'],
                 ['Terms', 'Dotted words open the glossary: what it measures, its window, what it is not.'],
                 ['To the desk', 'The same context feeds the Orchestrator case file; "Open in Market insight" brings you back here for that strike.']],
    },
}

def write(folder, c):
    data = {'why': c['why'], 'gl0': c['gl0'], 'review': c['review'], 'cmp': c['cmp'], 'glossary': c['glossary'], 'tour': c['tour']}
    html = (TEMPLATE.replace('__TITLE__', c['title']).replace('__H1__', c['h1']).replace('__INTRO__', c['intro'])
            .replace('__DATA__', json.dumps(data, ensure_ascii=False)))
    out = os.path.join(ROOT, folder, 'project', 'Teaching.dc.html')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, 'w', encoding='utf-8').write(html)
    print('wrote', out)


if __name__ == '__main__':
    for folder, c in PAGES.items():
        write(folder, c)
