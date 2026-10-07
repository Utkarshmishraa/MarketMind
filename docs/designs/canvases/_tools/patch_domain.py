import os
R = os.path.dirname(__file__)


def edit(path, pairs):
    p = os.path.join(R, path)
    s = open(p, encoding='utf-8').read()
    for old, new in pairs:
        assert old in s, (path, old[:80])
        s = s.replace(old, new)
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', path)


edit('desk-design/project/Main.dc.html', [
    ("var gate = [['F&O ban', 'PASS', 'c-ok'], ['Session / last entry 14:45', 'PASS', 'c-ok'], ['Expiry', 'PASS · 6 days', 'c-ok'], ['Spread', 'PASS · 0.6%', 'c-ok'], ['Option volume / OI', 'PASS', 'c-ok'], ['Reward : risk', '1.62 to T1 (min 1.5)', 'c-ok']];",
     "var gate = [['F&O ban', 'PASS · list of 07 Oct', 'c-ok'], ['Session · last entry 14:45', 'PASS', 'c-ok'], ['Expiry', 'PASS · 13 trading days', 'c-ok'], ['Spread', 'PASS · 0.6% (₹0.20) · limit 2.0%', 'c-ok'], ['Volume / OI', 'PASS · 4,210 / 18,900 lots', 'c-ok'], ['Premium now vs entry', 'PASS · -3.5% · chase limit +10%', 'c-ok'], ['Reward : risk', 'PASS · 1.62 to T2 · min 1.5', 'c-ok']];"),
    ("{ k: 'idea', t: 'Idea', st: 'done', badge: 'I-0436', rows: [['Setup', 'Previous-day-high breakout · BUY CE'], ['If you buy', 'only if premium trades above 31.20 (stop-limit: trigger 31.20)'], ['Underlying invalid if', 'RELIANCE below 1,404.0'], ['Price now vs trigger', 'premium 30.10 · 3.5% below trigger']] }",
     "{ k: 'idea', t: 'Idea', st: 'done', badge: 'I-0436', rows: [['Setup', 'Previous-day-high breakout · BUY CE'], ['If you buy', 'only if premium trades above 31.20 (stop-limit: trigger 31.20)'], ['Stop', '25.40 · -5.80 pts · -₹1,450/lot · -1R', 'c-down'], ['T1 / T2', '40.60 (+1.62R) / 43.40 (+2.1R) · +₹2,350 / +₹3,050 per lot', 'c-up'], ['Underlying invalid if', 'RELIANCE below 1,404.0 (spot 1,416.5)'], ['Premium now', '30.10 · 3 s old · 3.5% below trigger'], ['Time left', 'exp 27 Oct (13 trading days) · exit by 15:15 (3 h 33 m)']] }"),
    ("{ k: 'risk', t: 'Risk and size', st: 'done', rows: [['1 lot risk to stop', '₹1,450 (5.80 x 250)'], ['Per-trade amount (advisory)', '₹1,500 · 1 lot fits'], ['Capital for 1 lot', '₹7,800'], ['Break-even hit rate at 1.62', 'about 38% before costs']] }",
     "{ k: 'risk', t: 'Risk and size', st: 'done', rows: [['Lot', '250 (from Kite instruments)'], ['Premium for 1 lot', '₹7,800 at 31.20'], ['1 lot risk to stop = 1R', '₹1,450 (5.80 pts x 250)'], ['Per-trade amount (advisory)', '₹1,500 · 1 lot fits'], ['Round-trip charges, 1 lot', 'about ₹60 · 0.04R'], ['Break-even hit rate at 1.62R', 'about 38% before costs']] }"),
    ("['Charges', '₹58 · net +₹1,082']", "['Charges', '₹61.84 · net +₹1,078.91']"),
    ("metric: '+₹1,140', mtone: 'up', chip: 'CLOSED'", "metric: '+₹1,079', mtone: 'up', chip: 'CLOSED'"),
    ("['P&L (fills, gross)', '+₹1,140', 'c-up']", "['P&L (fills, gross)', '+₹1,140.75', 'c-up']"),
    ("['Charges', 'est. ₹62 (fills basis)']", "['Charges at close', 'about ₹55 (costs.yaml)']"),
    ("line2: '11:40 · E 31.20 · SL 25.40 · T1 40.60',", "line2: '11:40 · E 31.20 · SL -1R ₹1,450 · lot 250 · prem -3.5%',"),
])

edit('pt-design/project/Main.dc.html', [
    ('<b class="up">+₹369.80</b><small>2 closed · after charges</small>', '<b class="down">-₹331.96</b><small>2 closed · after charges</small>'),
    ('<b class="up">+₹486.00</b><small>closed · FIFO fills</small>', '<b class="down">-₹211.25</b><small>closed · FIFO fills</small>'),
    ('<b>₹116.20</b><small>costs.yaml model</small>', '<b>₹120.71</b><small>costs.yaml · STT 0.15% sell</small>'),
    ("charges: [['Brokerage', '₹40.00 (2 orders)'], ['STT (sell)', '₹6.39'], ['Exchange + SEBI', '₹4.54'], ['Stamp', '₹0.16'], ['GST', '₹8.02'], ['Total', '₹58.11']],",
     "charges: [['Brokerage', '₹40.00 (2 orders)'], ['STT 0.15% (sell)', '₹9.58'], ['Exchange 0.03553%', '₹4.14'], ['SEBI', '₹0.01'], ['Stamp (buy)', '₹0.16'], ['GST 18%', '₹7.95'], ['Total', '₹61.84']],"),
    ("[['Entry / exit', '80.75 / 98.30'], ['Gross', '+₹1,140.75', 'c-up'], ['Charges', '₹58.11'], ['Net', '+₹1,082.64', 'c-up']]",
     "[['Entry / exit', '80.75 / 98.30 · +17.55 pts'], ['Gross', '+₹1,140.75', 'c-up'], ['Charges', '₹61.84 (0.07R)'], ['Net', '+₹1,078.91 · +1.9 R', 'c-up']]"),
    ("charges: [['Brokerage', '₹40.00'], ['STT (sell)', '₹4.67'], ['Exchange + SEBI', '₹4.97'], ['GST', '₹8.09'], ['Total', '₹57.89']],",
     "charges: [['Brokerage', '₹40.00 (2 orders)'], ['STT 0.15% (sell)', '₹7.00'], ['Exchange 0.03553%', '₹3.80'], ['SEBI', '₹0.01'], ['Stamp (buy)', '₹0.18'], ['GST 18%', '₹7.88'], ['Total', '₹58.87']],"),
    ("[['Entry / exit', '92.60 / 71.80'], ['Gross', '-₹1,352.00', 'c-down'], ['Charges', '₹57.89'], ['Net', '-₹1,409.89', 'c-down']]",
     "[['Entry / exit', '92.60 / 71.80 · -20.80 pts'], ['Gross', '-₹1,352.00', 'c-down'], ['Charges', '₹58.87'], ['Net', '-₹1,410.87 · -1.36 R', 'c-down']]"),
    ("['Brokerage', '₹20.00 (1 order)'], ['Exchange + SEBI', '₹2.18'], ['Stamp', '₹0.19'], ['GST', '₹4.00'], ['STT', 'on sell, at close']]",
     "['Brokerage', '₹20.00 (1 order)'], ['Exchange 0.03553%', '₹2.19'], ['Stamp (buy)', '₹0.18'], ['GST 18%', '₹4.00'], ['STT 0.15%', 'on the sell, at close']]"),
    ("[['Avg (FIFO)', '205.50'], ['LTP', '182.40 · 3 s old', 'c-down'], ['Open P&L (fills, gross)', '-₹693.00', 'c-down'], ['Current stop', '184.00 reached', 'c-crit'], ['Targets', 'T1 246.00 · T2 270.00'], ['R so far', '-1.07 R', 'c-down']]",
     "[['Avg (FIFO)', '205.50 · lot 30'], ['LTP', '182.40 · 3 s old', 'c-down'], ['Open P&L (fills, gross)', '-₹693.00 · -23.10 pts · -1.07 R', 'c-down'], ['Current stop', '184.00 reached (-21.50 pts = -₹645 = -1R)', 'c-crit'], ['Targets', 'T1 246.00 (+₹1,215) · T2 270.00 (+₹1,935)'], ['Time left', 'exp 27 Oct · exit by 15:15 (3 h 33 m)']]"),
])
