import os
R = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(R, 'desk-design', 'project', 'Main.dc.html')
s = open(p, encoding='utf-8').read()
new_subjects = open(os.path.join(R, 'desk_subjects.js'), encoding='utf-8').read()

# 1. data block
a = s.index('  subjects() {')
b = s.index('  put(patch) { this.setState(patch); }')
d3 = """      { id: 'D3', lane: 'done', tier: 'none', name: 'NIFTY 13th w OCT 25150 CE', sym: 'NIFTY26O1325150CE', tradable: true,
        kind: 'My trade · closed 09:52 · linked to MIA idea I-0401', line2: 'closed 09:52 · stop first · -1.36 trade R net',
        metric: '-₹1,411', mtone: 'down', chip: 'RULES BROKEN', alert: 'Closed past the stop',
        tags: [['LINKED I-0401', 'tag blue']],
        chartWhat: 'premium', series: this.wave(92.6, 71.8, 30, 2, 25), levels: [['Entry 92.60', 92.6, 'entry'], ['SL 76.60', 76.6, 'stop'], ['Exit 71.80', 71.8, 'stop']],
        steps: [
          { k: 'alert', t: 'Alert', st: 'done', rows: [['MIA alert', '09:41 · idea I-0401'], ['Your fill', '09:44 (+3 min) · premium +11.8% vs entry 82.80', 'c-crit']] },
          { k: 'idea', t: 'Idea', st: 'done', badge: 'I-0401', rows: [['Setup', 'Opening-range breakout · BUY CE'], ['Entry condition', 'trigger 82.80, limit 83.80']] },
          { k: 'evid', t: 'Evidence (as at approval)', st: 'done', badge: 'CHECKS PASS · NO EDGE', rows: [['Premium vs entry at approval', '+1.2%'], ['Edge', 'NONE SHOWN', 'c-act']] },
          { k: 'risk', t: 'Risk and size', st: 'done', rows: [['Rule stop', '76.60 · from your fill -16.00 pts · -₹1,040/lot · 0.17 R (acct)']] },
          { k: 'dec', t: 'Approval', st: 'done', badge: 'APPROVED', rows: [['By you', '09:42']] },
          { k: 'trade', t: 'My trade (from Kite fills)', st: 'done', rows: [['Entry / exit', '92.60 / 71.80 · -20.80 pts'], ['Gross (fills)', '-₹1,352.00', 'c-down'], ['Charges', '₹58.87'], ['Net', '-₹1,410.87', 'c-down']] },
          { k: 'out', t: 'Outcome and what to learn', st: 'done', badge: 'STOP FIRST', rows: [['Result', '-1.30 trade R gross · -1.36 net'], ['Entry vs chase limit 10%', '+11.8% · broken', 'c-crit'], ['Exit at the stop', '4.80 pts past the stop = ₹312', 'c-crit'], ['To learn', 'Two rules broken: chase limit and stop. The slip past the stop cost 0.30 trade R.']], note: 'From your own rules and fills, not advice.' }
        ],
        timeline: [['09:52', 'info', 'Closed by you at 71.80'], ['09:49', 'crit', 'Rule stop reached · 76.60'], ['09:44', 'info', 'Opened from fills'], ['09:41', 'dec', 'Idea to approve']], context: [['Corridor PCR (NIFTY, ATM ±2)', '0.80']] },
"""
new_subjects = new_subjects.replace("      { id: 'D2', lane: 'done',", d3 + "      { id: 'D2', lane: 'done',")
new_subjects = new_subjects.replace("line2: '11:05 · spread 3.8% = ₹28.50/lot · 14 lots today'", "line2: '11:05 · spread 4.0% = ₹300/lot · 14 lots today'")
new_subjects = new_subjects.replace("['Bid / ask', '0.98 / 1.02 · spread 0.04 = ₹30/lot (3.8%, limit 2.0%)', 'c-crit']", "['Bid / ask', '9.80 / 10.20 · spread 0.40 = ₹300/lot (4.0%, limit 2.0%)', 'c-crit']")
new_subjects = new_subjects.replace("trade 4 of today · last loss closed 09:52 (1 h 49 m ago)", "trade 3 of today · last loss closed 09:52 (1 h 50 m ago)")
new_subjects = new_subjects.replace("(away from price) · trade 5 of today", "(away from price) · trade 4 of today")
s = s[:a] + new_subjects + s[b:]

pairs = [
 # strip: day P&L + open risk instead of "Risk used"; separate ages
 ('<span class="pill"><span class="dot"></span>Feed live · 3 s</span>', '<span class="pill"><span class="dot"></span>Kite 3 s · Insight 4 s</span>'),
 ('<span class="pill">Risk used (advisory) <span class="num">₹693 / ₹2,500</span></span>',
  '<span class="pill">Day P&amp;L <span class="num down">-₹331.96</span> realised net · <span class="num up">+₹357</span> open gross</span><span class="pill">Open risk to stops <span class="num">₹1,794 = 0.30 R</span> · 1 trade no stop</span>'),
 ('<span class="pill">entries 09:30-14:45 · flat by 15:15 (plan)</span>', '<span class="pill">entries 09:30-14:45 · plan exit 15:15 · F&amp;O close 15:40</span>'),
 # Kite symbol as text
 ('Copy Kite symbol</button>\n            <a class="btn"', 'Copy Kite symbol</button><span class="num" style="align-self:center;font-size:12.5px;color:var(--mu)">{{sel.sym}}</span>\n            <a class="btn"'),
 # keyboard legend
 ('<span><kbd>Esc</kbd> clear filter</span>', '<span><kbd>t</kbd> tier filter</span><span><kbd>Esc</kbd> close / clear filter</span>'),
 # decision: held -> override (written reason, idea_gate BLOCK on an overridable check)
 ("""        else if (s.held) {
          note = 'Held: the backtest sample is too small. Approving anyway needs a written reason (logged and reviewed).';
          actions.push({ on: true, off: false, label: 'Approve anyway (write a reason)', cls: 'btn', aria: 'Open the reason box to approve anyway', onClick: function () { self.put({ copied: 'REASON' }); } });""",
  """        else if (s.override) {
          note = 'Blocked by the chase check (overridable). Approving needs a written reason of at least 10 characters, logged and reviewed (risk.yaml idea_gate.min_override_chars). The backtest HOLD is shown only: the backtest gate runs in shadow mode.';
          actions.push({ on: true, off: false, label: 'Approve with a written reason', cls: 'btn', aria: 'Open the reason box to approve despite the failed chase check', onClick: function () { self.put({ copied: 'REASON' }); } });"""),
 ("var copiedText = st.copied === 'REASON' ? 'Reason box: type why you approve despite the hold, then Confirm override (prototype stops here).'",
  "var copiedText = st.copied === 'REASON' ? 'Reason box: type why you approve although the premium ran past the chase limit (min 10 characters), then Confirm (prototype stops here).'"),
 # keys: t = tier filter cycle
 ("      else if (k === 'f' || k === 'F') self.put({ chartOpen: true });",
  "      else if (k === 'f' || k === 'F') self.put({ chartOpen: true });\n      else if (k === 't') { var tiers = ['all', 'critical', 'action', 'decide', 'info']; self.put({ tier: tiers[(tiers.indexOf(st.tier) + 1) % tiers.length] }); }"),
 # glossary early
 ("'Display only; it never moves your stop. In MIA\\'s own study acting on every warning lost R (small sample), so it is a reason to look, not a rule to exit.'",
  "'Display only; it never moves your stop. Review the position; it is not a stop. The evidence page is 14-early-exit-study.md.'"),
 ("advisory: ['Advisory limit', 'An amount you chose (per trade, per day), shown for information.', 'Personal limits are never gates: nothing is blocked and your trade count is not policed. They decide how many lots fit, not whether you may trade.', 'Per-trade amount 1,500: 1 lot risks 1,450, so 1 lot fits.', 'D-006; risk_budget.yaml'],",
  "advisory: ['1R and the capital cap', '1R is the rupee risk of one standard trade: a percent of your capital. The capital cap limits the premium you put into one trade.', 'From risk_budget.yaml: 1R = 2% of Rs 3,00,000 = Rs 6,000; cap 4% = Rs 12,000. Information only: nothing is blocked (D-006).', '1 lot of RELIANCE 1420 CE risks Rs 1,450 = 0.24 R; by risk 4 lots fit, by the cap 1 lot.', 'risk_budget.yaml; D-006'],"),
 ("rmult: ['R-multiple', 'Your result divided by the risk you planned (entry minus stop, times quantity). +1R means you made what you risked; -1R means you lost it.', 'R needs a stop recorded at entry. Trades without one show \"R unknown\"; it is never guessed afterwards.', 'Entry 118.20, stop 104.00: 1R = 14.20 per unit. Exit at 132.40 = +1.0R.', 'Tracker analytics limitations; T-353'],",
  "rmult: ['R: trade R and account R', 'Trade R = result divided by this trade\\'s own planned risk (entry minus stop). Account R = rupees divided by your 1R (Rs 6,000).', 'Outcomes use trade R (Tracker r_multiple, needs a stop at entry; never guessed). Sizing and open risk use account R.', 'Entry 118.20, stop 104.00: trade risk 14.20 per unit. LTP 131.60 = +0.94 trade R. Risk Rs 923 = 0.15 R (acct).', 'Tracker analytics (T-353); risk_budget.yaml'],"),
 ("      A1: 'A rule matched and every quality check passed, so the idea waits for your decision. Approval records it only.',",
  "      A1: 'A rule matched and every quality check passed, so the idea waits for your decision. The backtest shows no edge. Approval records it only.',"),
 ("      A2: 'A rule matched but the backtest sample is too small (n 9 of 30), so the idea is HELD.',",
  "      A2: 'A rule matched but the premium has run 12.8% past its entry, over the 10% chase limit (risk.yaml), so the idea is blocked until you give a written reason.',"),
 ("      A3: 'A rule matched but the option is too illiquid (spread 3.8% over the 2.0% limit), so it cannot be approved.',",
  "      A3: 'A rule matched but the option is too illiquid (spread 4.0% over the 2.0% limit, 14 lots traded), so it cannot be approved.',\n      D3: 'This trade of yours closed today with two of your rules broken; the review is in step 7.',"),
 ("      sel: { why: WHY[s.id] || '',", "      sel: { sym: s.sym || 'no tradable contract', why: WHY[s.id] || '',"),
 ("D1: ['rmult', 'stop'], D2: ['unproven'] };", "D1: ['rmult', 'stop'], D2: ['unproven'], D3: ['rmult', 'stop', 'unproven'] };"),
 ("A2: ['unproven', 'unavail', 'advisory']", "A2: ['unproven', 'unavail', 'advisory', 'tiers']"),
 ("risk: 'Risk = (entry - stop) x quantity. Your per-trade amount is advisory: it changes how many lots fit, never the stop.',",
  "risk: 'Lots that fit = the smaller of 1R divided by the risk per lot and the capital cap divided by the premium per lot. Information only; it never changes the stop.',"),
]
for old, new in pairs:
    assert old in s, old[:90]
    s = s.replace(old, new)
open(p, 'w', encoding='utf-8').write(s)
print('desk main reviewed')

# Phone: drop chart block, allow Copy, no-sound note, BANKNIFTY in strip
p = os.path.join(R, 'desk-design', 'project', 'Phone.dc.html')
s = open(p, encoding='utf-8').read()
a = s.index('      <button type="button" class="back" style="margin-top:8px" onClick="{{openChart}}">Open chart</button>')
b = s.index('      </sc-if>', a) + len('      </sc-if>')
s = s[:a] + '      <button type="button" class="back" style="margin-top:8px" onClick="{{copy}}" aria-label="Copy the Kite trading symbol">Copy {{d.sym}}</button>\n      <sc-if value="{{copied}}" hint-placeholder-val="{{false}}"><p class="note" role="status">Copied. Paste it into Kite search; you place any order yourself.</p></sc-if>' + s[b:]
s = s.replace('<span class="num">NIFTY 25,184 <span class="up">▲ +0.42%</span></span>', '<span class="num">NIFTY 25,184 <span class="up">▲0.42%</span> · BNF 56,412 <span class="down">▼0.18%</span></span>')
s = s.replace('<span class="pill ro">Read-only (LAN)</span>', '<span class="pill ro">Read-only (LAN) · this phone does not sound</span>')
s = s.replace("this.state = { tab: 'trades', open: '', chart: false };", "this.state = { tab: 'trades', open: '', copied: false };")
s = s.replace("      chartOpen: st.chart, openChart: function () { self.setState({ chart: true }); }, closeChart: function () { self.setState({ chart: false }); },",
              "      copied: st.copied, copy: function () { self.setState({ copied: true }); },")
s = s.replace("open: function () { self.setState({ open: r.id, chart: false }); } };", "open: function () { self.setState({ open: r.id, copied: false }); } };")
s = s.replace("openCrit: function () { self.setState({ open: 'P1', chart: false }); },", "openCrit: function () { self.setState({ open: 'P1', copied: false }); },")
s = s.replace("close: function () { self.setState({ open: '', chart: false }); },", "close: function () { self.setState({ open: '', copied: false }); },")
s = s.replace("d: d ? { name: d.name, kind: d.kind, steps:", "d: d ? { sym: d.sym, name: d.name, kind: d.kind, steps:")
s = s.replace("}) } : { name: '', kind: '', steps: [] }", "}) } : { sym: '', name: '', kind: '', steps: [] }")
SYMS = {"'P1'": 'BANKNIFTY26OCT56500PE', "'P2'": 'NIFTY26O1325200CE', "'P3'": 'NIFTY26O1325100PE', "'A1'": 'RELIANCE26OCT1420CE', "'W1'": 'NIFTY26O1325300CE', "'X1'": '', "'X3'": ''}
for k, v in SYMS.items():
    s = s.replace("{ id: " + k + ", tab:", "{ id: " + k + ", sym: '" + v + "', tab:", 1)
s = s.replace("'Read-only over Wi-Fi: Acknowledge, Snooze, Approve and Reject are done on the desk PC. Writes from a remote session are refused (HTTP 403).'", "'Read-only over Wi-Fi: Acknowledge, Snooze, Approve and Reject are done on the desk PC. Copy works (the clipboard is not a write). Charts open on the desk PC.'")
s = s.replace('<div class="ro-act">Read-only over Wi-Fi: Acknowledge, Snooze, Approve and Reject are done on the desk PC. Writes from a remote session are refused (HTTP 403).</div>',
              '<div class="ro-act">Read-only over Wi-Fi: Acknowledge, Snooze, Approve and Reject are done on the desk PC (remote writes get HTTP 403). Copy works: the clipboard is not a write. Charts open on the desk PC.</div>')
s = s.replace("['Risk and size', 'ok', '1 LOT', [['1 lot to stop', '₹1,450'], ['Per-trade (advisory)', '₹1,500']], '']", "['Risk and size', 'ok', '1 LOT', [['1 lot to stop', '₹1,450 = 0.24 R'], ['Fits', '1 lot (capital cap ₹12,000)']], '']")
s = s.replace("['If you buy', 'above 31.20 (stop-limit)']", "['Entry condition', 'trigger 31.20, limit 31.50']")
open(p, 'w', encoding='utf-8').write(s)
print('desk phone reviewed', '{{copy}}' in s)
