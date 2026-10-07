import os, re
R = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(R, 'pt-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()
blk = open(os.path.join(R, 'pt_trades.js'), encoding='utf-8').read()
blk = blk.replace("['While open', 'held 1 of 2 lots after 12:48 · realised +₹420.00 gross · open then ₹x gross']",
                  "['While open', 'after 12:48: held 1 of 2 lots · realised +₹420.00 gross on 1 lot · open lot +₹420.00 gross at 224.00']")
blk = blk.replace("'Nothing broken. 0.3 trade R given back after the MFE.'", "'Nothing broken. 0.2 trade R given back after the MFE.'")
a = s.index('  trades() {')
b = s.index('  renderVals() {')
s = s[:a] + blk + s[b:]


def rep(old, new):
    global s
    assert old in s, old[:100]
    s = s.replace(old, new)


# strip: realised incl partials, open 356.75
rep('<div class="k"><span>Net today</span><b class="down">-₹331.96</b><small>2 closed · after charges</small></div>',
    '<div class="k"><span>Realised today</span><b class="down">-₹331.96</b><small>net · incl. partial exits</small></div>')
rep('<b class="up">+₹357.00</b><small>3 open · gross</small>', '<b class="up">+₹356.75</b><small>3 open · gross · Kite 3 s</small>')
rep('<div class="k"><span>Open risk to stops</span><b class="c-act">UNAVAILABLE</b><small>no stop on 25100 PE · known ₹1,794</small></div>',
    '<div class="k"><span>Open risk to stops</span><b class="c-act">₹1,794 + UNKNOWN</b><small>0.30 R (acct) known · 1 no stop · from LTP</small></div>')
rep('<div class="k"><span>Daily budget 3 R</span><b>₹18,000</b><small>used UNAVAILABLE · realised loss ₹331.96</small></div>\n', '')
rep('<span class="pill">Kite fills synced 11:42:03 · 4 s</span>', '<span class="pill">Kite logged in · fills synced 11:42:03 (4 s)</span><span class="pill">Reconcile 06 Oct: matched</span>')
# HOLD after stop -> state
rep("chip: fixed ? 'HOLD' : t.chip, chipCls: fixed ? 'tag t-info' : t.chipCls", "chip: fixed ? 'OPEN · STOP SET' : t.chip, chipCls: fixed ? 'tag t-info' : t.chipCls")
rep("sub: fixed ? '1 lot · 11:20 · your stop 70.00' : t.sub", "sub: fixed ? 'MIS · 1 lot (65) · 11:20 · your stop 70.00' : t.sub")
rep("chip: t.id === 'T3' && st.stopSaved ? 'HOLD' : t.chip", "chip: t.id === 'T3' && st.stopSaved ? 'OPEN · STOP SET' : t.chip")
rep("rows = [['Stop', '70.00 · your stop (saved 11:43)'], ['Risk at stop', '₹266.50 (4.10 x 65) = 0.04 R'], ['Lots that fit at entry', '2 (risk 18 · cash 58 · cap 2)']];",
    "rows = [['Stop recorded', '70.00 · your stop (saved 11:43; R uses this)'], ['Risk at stop', '₹266.50 (4.10 x 65) = 0.04 R (acct)'], ['Lots that fit at entry', '2 (risk 18 · cash 58 · cap 2)']];")
rep("saveStop: function () { put({ stopSaved: true, status: 'Your stop 70.00 is recorded for risk, R and the outcome. No order was placed.' }); },",
    "saveStop: function () { put({ stopSaved: true, status: 'Your stop 70.00 is recorded for risk, R and the stop alerts. No order was placed.' }); },")
# filter counting for nostop chip after fix uses t.chip === 'NO STOP' — keep
# Learn default OFF in session
rep("this.state = { view: 'trades', sel: 'T1', filter: 'all', learn: true,", "this.state = { view: 'trades', sel: 'T1', filter: 'all', learn: false,")
# glossary
rep("stop: ['Stop and trail', 'The stop is where the plan says the trade is wrong; a trail moves it towards profit after a target.', 'Rule stop or your own stop. MarketMind never tightens a stop to fit a budget.', 'R-083'],",
    "stop: ['Stop and trail', 'The stop is where the plan says the trade is wrong; a trail moves it towards profit after a target.', 'Either the MIA rule stop or your own stop (Set my stop). Trade R is measured on the stop recorded at entry; a later move is shown as a fact. MarketMind never tightens a stop to fit a budget.', 'R-083; personal_trades.py'],")
rep("early: ['Early-exit warning', 'A prompt that something moved against an open trade before the stop.',", "early: ['Early-exit warning', 'A prompt that something moved against an open trade before the stop (for example NIFTY futures losing their VWAP; index VWAP is unavailable, D-002).',")
# step why as overlay
rep('.whytext{margin:8px 0 0;font-size:12.5px;color:#d9e2ee;background:#17212c;border:1px solid #2c3e52;border-radius:6px;padding:7px 10px}',
    '.whytext{margin:8px 0 0;font-size:12.5px;color:#d9e2ee;background:#17212c;border:1px solid #2c3e52;border-radius:6px;padding:7px 10px}\n.step{position:relative}.step .whytext{position:absolute;top:30px;right:8px;width:min(440px,92%);z-index:6;margin:0;box-shadow:0 6px 18px rgba(0,0,0,.45)}\n.pop{position:fixed;right:16px;bottom:16px;width:min(420px,92vw);z-index:25;box-shadow:0 6px 18px rgba(0,0,0,.45)}')

# performance view: tables, charts on demand, two periods
a = s.index('  <sc-if value="{{isPerf}}"')
b = s.index('  <sc-if value="{{isJournal}}"')
perf = '''  <sc-if value="{{isPerf}}" hint-placeholder-val="{{false}}">
  <div class="perf">
    <section class="panel" aria-label="Performance figures">
      <h2>Performance · your own closed trades · net of charges · descriptive, not advice
        <span class="views" style="margin:0"><sc-for list="{{periods}}" as="p" hint-placeholder-count="4"><button type="button" aria-pressed="{{p.pressed}}" onClick="{{p.pick}}">{{p.label}}</button></sc-for></span>
      </h2>
      <p class="note">{{perf.coverage}}</p>
      <div class="kpis"><sc-for list="{{perf.kpis}}" as="k" hint-placeholder-count="6"><div class="kpi"><span>{{k.h}}</span><b class="{{k.cls}}">{{k.v}}</b><small>{{k.s}}</small></div></sc-for></div>
      <p class="note">{{perf.adherence}}</p>
    </section>
    <div class="two">
      <section class="panel"><h2>Equity by day · net · newest last</h2>
        <table class="fills"><thead><tr><th scope="col">Day</th><th scope="col">Net</th><th scope="col">Cumulative</th><th scope="col">Drawdown</th></tr></thead><tbody><sc-for list="{{perf.equity}}" as="e" hint-placeholder-count="4"><tr><td>{{e.d}}</td><td class="n">{{e.net}}</td><td class="n">{{e.cum}}</td><td class="n">{{e.dd}}</td></tr></sc-for></tbody></table>
        <div class="ondemand" style="margin-top:8px;display:flex;justify-content:space-between;gap:8px;border:1px dashed #3a4352;border-radius:6px;padding:8px 10px;font-size:12.5px;color:var(--mu)"><span>Equity and drawdown chart, reference only.</span><button type="button" class="btn" onClick="{{openChart}}">Open chart</button></div></section>
      <section class="panel"><h2>Trade R buckets (net, trades with a stop)</h2>
        <table class="fills"><thead><tr><th scope="col">Bucket</th><th scope="col">Trades</th></tr></thead><tbody><sc-for list="{{perf.buckets}}" as="r" hint-placeholder-count="5"><tr><td>{{r.b}}</td><td class="n">{{r.n}}</td></tr></sc-for></tbody></table>
        <p class="note">Below -1 trade R means an exit past the stop. Chart on request.</p></section>
    </div>
    <div class="two">
      <section class="panel"><h2>What to fix (measured on your trades)</h2>
        <sc-for list="{{perf.fixes}}" as="f" hint-placeholder-count="3"><div class="fix"><b>{{f.t}}</b>{{f.d}}</div></sc-for>
        <p class="note">Descriptive: each check names its rule, n and the trades behind it. Nothing is blocked.</p></section>
      <section class="panel"><h2>Calendar · net by day · Oct 2026 (NSE trading days)</h2>
        <div class="cal" role="table" aria-label="Net P&amp;L by day, October 2026"><span class="hd">Mon</span><span class="hd">Tue</span><span class="hd">Wed</span><span class="hd">Thu</span><span class="hd">Fri</span><span class="hd">Sat</span><span class="hd">Sun</span>
          <span></span><span></span><span></span><span class="pos">1 Thu<br></br>+1,210</span><span>2 Fri<br></br>HOLIDAY</span><span>3</span><span>4</span>
          <span class="pos">5<br></br>+840</span><span class="neg">6<br></br>-2,140</span><span class="neg">7<br></br>-331.96</span><span>8</span><span>9</span><span>10</span><span>11</span></div>
        <p class="note">Built from market_calendar.json: 2 Oct is an NSE holiday (Gandhi Jayanti); weekends blank. An empty trading day means "no trades recorded", not a confirmed zero.</p></section>
    </div>
  </div>
  </sc-if>

'''
s = s[:a] + perf + s[b:]
# journal: reconcile block
rep('    <section class="panel"><h2>Console tradebook import</h2><p class="note">Kite\'s API returns only today\'s orders and fills. For older history, download the tradebook from Console (CSV or XLSX, up to 365 days) and import it here. Imported rows are labelled with their source.</p><button type="button" class="btn">Choose tradebook file</button></section>',
    '''    <section class="panel"><h2>Reconcile the day (record of truth: Console tradebook and contract note)</h2>
      <table class="fills"><thead><tr><th scope="col">Day</th><th scope="col">Fills vs tradebook</th><th scope="col">Charges: modelled vs contract note</th><th scope="col">State</th></tr></thead>
        <tbody><tr><td>Tue 06 Oct</td><td class="n">14 / 14 matched by trade id, qty, price</td><td class="n">₹1,218.40 / ₹1,218.37 (₹0.03)</td><td>MATCHED</td></tr><tr><td>Wed 07 Oct</td><td class="n">pending · tradebook after the close</td><td class="n">₹120.71 / not yet</td><td>PENDING</td></tr><tr><td>Mon 05 Oct</td><td class="n">9 / 10 · 1 unmatched (manual fill on another account?)</td><td class="n">₹612.10 / ₹632.10 (₹20.00)</td><td>DIFFERENCE</td></tr></tbody></table>
      <p class="note">Differences are shown, never corrected automatically (T-376). An RMS auto square-off charge is not in costs.yaml yet: net for a trade closed by the broker reads "charges model may be incomplete".</p></section>
    <section class="panel"><h2>Console tradebook import</h2><p class="note">Kite's API returns only today's orders and fills. For older history, download the tradebook from Console and import it here (the export range is Zerodha's; check the current limit on Console, UNVERIFIED here). Imported rows are labelled with their source.</p><button type="button" class="btn">Choose tradebook file</button></section>''')
rep("[['trades', 'Trades'], ['perf', 'Performance'], ['journal', 'Journal and import']]", "[['trades', 'Trades'], ['perf', 'Performance'], ['journal', 'Journal, import and reconcile']]")
# perf data in renderVals
rep("      filters: filters, lanes: lanes,", """      perf: st.period === 'all' ? {
          coverage: 'All: 64 closed trades · 21 sessions · 08 Sep to 07 Oct · 2 without net P&L · 6 without a stop (trade R unknown)',
          kpis: [['Net P&L', '+₹4,102', 'up', 'n 62 priced · after charges'], ['Win rate', '52%', '', 'n 62 · interval 40%-64%'], ['Expectancy', '+₹68', 'up', 'per trade · interval -₹120 to +₹250'], ['Average trade R (net)', '+0.08', 'up', 'n 58 with a stop'], ['Max drawdown', '-₹5,880', 'down', '= 0.98 R (acct)'], ['Charges paid', '₹3,946', '', '28% of gross profit']].map(function (k) { return { h: k[0], v: k[1], cls: k[2], s: k[3] }; }),
          adherence: 'Rule adherence (all): stop at entry 58/64 · entry window 61/64 · fill within chase 19/24 (linked) · exit at or before the stop 42/48 · exit before 15:15 63/64.',
          equity: [['Thu 01 Oct', '+1,210.00', '+5,733.96', '0'], ['Mon 05 Oct', '+840.00', '+6,573.96', '0'], ['Tue 06 Oct', '-2,140.00', '+4,433.96', '-2,140.00 (0.36 R)'], ['Wed 07 Oct', '-331.96', '+4,102.00', '-2,471.96 (0.41 R)']].map(function (e) { return { d: e[0], net: e[1], cum: e[2], dd: e[3] }; }),
          buckets: [['below -1', 6], ['-1 to 0', 21], ['0 to 1', 16], ['1 to 2', 11], ['above 2', 4]].map(function (r) { return { b: r[0] + ' trade R', n: String(r[1]) }; }),
          fixes: [['Exits past the stop', '6 of 48 trades closed below -1.1 trade R (convention, unvalidated) · avg net -₹980 vs +₹160 for the rest (n 42) · impact -₹4,110'], ['Entries in the first minutes', '4 of 64 entries before 09:30 · avg net -₹410 vs +₹80 (n 60) · impact -₹1,960'], ['Bigger entries right after a loss', 'not enough data (need 5 cases, have 2)']].map(function (f) { return { t: f[0], d: f[1] }; }) }
        : {
          coverage: 'This month (Oct): 9 closed trades · 4 sessions · 7 with a stop · rates need n 20, so they show the sample instead',
          kpis: [['Net P&L', '-₹421.96', 'down', 'n 9 · after charges'], ['Win rate', 'needs n 20', 'c-mu', 'have 9'], ['Expectancy', 'needs n 20', 'c-mu', 'have 9'], ['Average trade R (net)', '-0.05', 'down', 'n 7 with a stop · small sample'], ['Max drawdown', '-₹2,471.96', 'down', '= 0.41 R (acct)'], ['Charges paid', '₹540.20', '', '9 trades']].map(function (k) { return { h: k[0], v: k[1], cls: k[2], s: k[3] }; }),
          adherence: 'Rule adherence (Oct): stop at entry 7/9 · entry window 9/9 · fill within chase 2/3 (linked) · exit at or before the stop 4/5 · exit before 15:15 9/9.',
          equity: [['Thu 01 Oct', '+1,210.00', '+1,210.00', '0'], ['Mon 05 Oct', '+840.00', '+2,050.00', '0'], ['Tue 06 Oct', '-2,140.00', '-90.00', '-2,140.00 (0.36 R)'], ['Wed 07 Oct', '-331.96', '-421.96', '-2,471.96 (0.41 R)']].map(function (e) { return { d: e[0], net: e[1], cum: e[2], dd: e[3] }; }),
          buckets: [['below -1', 1], ['-1 to 0', 3], ['0 to 1', 2], ['1 to 2', 1], ['above 2', 0]].map(function (r) { return { b: r[0] + ' trade R', n: String(r[1]) }; }),
          fixes: [['Not enough data this month', 'Every behaviour check needs its minimum sample; switch the period to All for the measured checks.']].map(function (f) { return { t: f[0], d: f[1] }; }) },
      filters: filters, lanes: lanes,""")
open(p, 'w', encoding='utf-8').write(s)
print('pt main reviewed')
