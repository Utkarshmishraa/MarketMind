import os
R = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(R, 'pt-design', 'project', 'Phone.dc.html')
s = open(p, encoding='utf-8').read()
pairs = [
    ("['Risk', 't-ok', '1R ₹645', [['Stop', '184.00 · rule']]]", "['Risk', 't-ok', '0.11 R (acct)', [['Stop at entry', '184.00 · rule'], ['Risk at stop', '₹645 = 0.11 R (acct)'], ['Past the stop', '1.60 pts · ₹48 · since 11:41', 'c-crit']]]"),
    ("big: '-₹693 · -1.07R'", "big: '-₹693 · -1.07 trade R'"),
    ("big: '+₹871 · +0.94R'", "big: '+₹871 · +1.31 trade R'"),
    ("sub: 'your stop 104.00 · personal'", "sub: 'MIS · stop at entry 108.00 · now 104.00 · personal'"),
    ("[['Cause', 'VWAP lost · 11:35 bar'], ['Meaning', 'review, not a stop']]", "[['Cause', 'NIFTY FUT VWAP lost · 11:35 bar'], ['Meaning', 'review, not a stop']]"),
    ("big: '+₹179 · R ?'", "big: '+₹178.75 · trade R ?'"),
    ("sub: 'no stop set: R cannot be measured'", "sub: 'MIS · no stop set: no stop alert can fire'"),
    ("big: '-1.3 R'", "big: '-1.36 trade R'"),
    ("[['Net', '-₹1,410.87 · -1.36 R', 'c-crit'], ['Charges', '₹58.87']]", "[['Net', '-₹1,410.87 · -1.36 trade R', 'c-crit'], ['Charges', '₹58.87']]"),
    ("[['Chase limit 10%', '+11.8% · broken', 'c-crit'], ['Exit at the stop', '4.80 pts past', 'c-crit']]", "[['Idea entry / fill', '82.80 / 92.60 (+11.8%)', 'c-crit'], ['Risk per lot', '₹403 → ₹1,040 (2.6x)', 'c-crit'], ['Exit at the stop', '4.80 pts past = ₹312', 'c-crit']]"),
    ("big: '+2.0 R'", "big: '+1.90 trade R'"),
    ("[['Net', '+₹1,078.91 · +1.9 R', 'c-ok'], ['MAE / MFE', '-0.3 R / +2.2 R']]", "[['Net', '+₹1,078.91 · +1.90 trade R', 'c-ok'], ['MAE / MFE', '-0.3 / +2.2 trade R']]"),
    ('<div class="ks"><div><span>Net today</span><b class="down">-₹331.96</b></div><div><span>Open P&amp;L</span><b class="up">+₹357.00</b></div><div><span>Trades</span><b>5</b></div></div>',
     '<div class="ks"><div><span>Realised today</span><b class="down">-₹331.96</b></div><div><span>Open P&amp;L</span><b class="up">+₹356.75</b></div><div><span>No stop</span><b class="c-act">1</b></div></div>'),
    ('<div><span>Net this month<small>n 21 priced · after charges</small></span><b class="num up">+₹4,212</b></div><div><span>Average R<small>n 17 with a stop · 4 R unknown</small></span><b class="num up">+0.18 R</b></div><div><span>Win rate<small>interval 32%-72%</small></span><b class="num">52%</b></div><div><span>Max drawdown</span><b class="num down">-₹2,940</b></div><div><span>What to fix<small>Exits past the stop · 3 of 17 · impact -₹4,110</small></span><b class="num">1</b></div>',
     '<div><span>Net this month<small>n 9 · after charges</small></span><b class="num down">-₹421.96</b></div><div><span>Average trade R (net)<small>n 7 with a stop · small sample</small></span><b class="num down">-0.05</b></div><div><span>Win rate<small>needs n 20 (have 9)</small></span><b class="num">—</b></div><div><span>Max drawdown</span><b class="num down">-₹2,471.96 = 0.41 R</b></div><div><span>What to fix<small>needs its minimum sample this month</small></span><b class="num">—</b></div>'),
    ('<div class="ro">Read-only over Wi-Fi: set your stop or add notes on the desk PC. Charts open there on request.</div>',
     '<button type="button" class="back" style="margin-top:12px" onClick="{{copy}}">Copy {{d.sym}}</button><sc-if value="{{copied}}" hint-placeholder-val="{{false}}"><p class="note" role="status">Copied. You place any order in Kite yourself.</p></sc-if><div class="ro">Read-only over Wi-Fi: set your stop or add notes on the desk PC. Copy works (the clipboard is not a write). Charts open on the PC.</div>'),
    ("this.state = { tab: 'open', open: '' };", "this.state = { tab: 'open', open: '', copied: false };"),
    ("close: function () { self.setState({ open: '' }); },", "close: function () { self.setState({ open: '', copied: false }); }, copied: st.copied, copy: function () { self.setState({ copied: true }); },"),
    ("d: d ? { name: d.name, kind: d.kind, steps:", "d: d ? { sym: d.sym || '', name: d.name, kind: d.kind, steps:"),
    ("}) } : { name: '', kind: '', steps: [] }", "}) } : { sym: '', name: '', kind: '', steps: [] }"),
]
for a, b in pairs:
    assert a in s, a[:90]
    s = s.replace(a, b)
for k, v in [("'T1'", 'BANKNIFTY26OCT56500PE'), ("'T2'", 'NIFTY26O1325200CE'), ("'T3'", 'NIFTY26O1325100PE'), ("'C2'", 'NIFTY26O1325150CE'), ("'C1'", 'NIFTY26O1325050PE')]:
    s = s.replace("{ id: " + k + ", tab:", "{ id: " + k + ", sym: '" + v + "', tab:", 1)
open(p, 'w', encoding='utf-8').write(s)
print('pt phone ok')
