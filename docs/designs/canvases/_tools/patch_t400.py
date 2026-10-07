"""Retrofit T-400 (risk and sizing) into the desk and Personal trades prototypes."""
import os, re
R = os.path.dirname(os.path.abspath(__file__))


def edit(path, pairs, must=True):
    p = os.path.join(R, path)
    s = open(p, encoding='utf-8').read()
    for old, new in pairs:
        if old not in s:
            if must:
                raise AssertionError((path, old[:100]))
            continue
        s = s.replace(old, new)
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', path)


ONE_R = "['1R (T-400)', '₹6,000 = your setting 2% (recommended 0.5-1%) of Kite start-of-day cash ₹3,00,000 (read 09:02)']"
DAILY = "['Daily budget', '₹18,000 (3 R) · used UNAVAILABLE: no stop on NIFTY 25100 PE · realised net loss ₹331.96']"

edit('desk-design/project/Main.dc.html', [
    # strip
    ('<span class="pill">Day P&amp;L <span class="num down">-₹331.96</span> realised net · <span class="num up">+₹357</span> open gross</span><span class="pill">Open risk to stops <span class="num">₹1,794 = 0.30 R</span> · 1 trade no stop</span>',
     '<span class="pill">Realised net <span class="num down">-₹331.96</span> · open <span class="num up">+₹357</span> gross</span><span class="pill">Open risk UNAVAILABLE: no stop on 25100 PE <span class="c-dim">(known legs ₹1,794 = 0.30 R)</span></span><span class="pill">Daily budget 3 R = ₹18,000 · used UNAVAILABLE</span>'),
    # P1 step 4
    ("{ k: 'risk', t: 'Risk and size', st: 'done', rows: [['1R (risk_budget.yaml)', '₹6,000 = 2% of ₹3,00,000'], ['1 lot to stop', '₹645 = 0.11 R'], ['Lots by risk / by capital cap', '9 / 1 (cap 4% = ₹12,000; 1 lot = ₹6,165)'], ['Fits', '1 lot · you hold 1']] }",
     "{ k: 'risk', t: 'Risk and size', st: 'done', rows: [" + ONE_R + ", ['At entry: 1 lot all-in to stop', '₹645 + charges ₹50 + slippage ₹15 = ₹710 (0.12 R)'], ['At entry: lots that fit', '1 (by risk 8 · by cash 46 · by your capital cap 1) · binding: capital cap'], ['Now: risk at the stop', 'stop already reached · loss if exited now ₹693 + exit charges ≈ ₹720 (0.12 R)'], ['You hold', '1 lot']] }"),
    # A1 step 4
    ("{ k: 'risk', t: 'Risk and size', st: 'done', rows: [['1R (risk_budget.yaml)', '₹6,000 = 2% of ₹3,00,000'], ['1 lot to stop', '₹1,450 = 0.24 R'], ['Lots by risk / by capital cap', '4 / 1 (cap ₹12,000; 1 lot = ₹7,800)'], ['Fits', '1 lot'], ['Round trip charges, 1 lot', 'about ₹60'], ['Break-even hit rate to T1', 'about 40% after costs (38% before)']] }",
     "{ k: 'risk', t: 'Risk and size', st: 'done', rows: [" + ONE_R + ", " + DAILY + ", ['1 lot all-in to stop', '₹1,450 + charges ₹60 + slippage ₹25 = ₹1,535 (0.26 R)'], ['Lots that fit', '1 (by risk 3 · by cash 36 · by your capital cap 1) · binding: capital cap'], ['Worst case', '₹7,827 per lot (1.30 R) if the premium goes to zero'], ['Break-even', '34.1% after costs (32.3% before) at R:R 2.10 to T2'], ['Time', 'plan exit 15:15 (3 h 33 m) · Zerodha MIS square-off 15:26 · F&O close 15:40']] }"),
    # A1 line2
    ("line2: '11:40 · E 31.20 · SL -₹1,450/lot (0.24 R) · now 30.10 (-3.5%) · 3 s',", "line2: '11:40 · E 31.20 · SL -₹1,535/lot all-in (0.26 R) · now 30.10 (-3.5%) · 3 s',"),
    ("['Stop', '25.40 · -5.80 pts · -₹1,450/lot · 0.24 R (acct)', 'c-down']", "['Stop', '25.40 · -5.80 pts · -₹1,450/lot (₹1,535 all-in) · 0.26 R', 'c-down']"),
    # W1 step 4
    ("[['1 lot to stop', '₹1,040 = 0.17 R (1R ₹6,000)'], ['Lots by risk / by capital cap', '5 / 1 (1 lot = ₹6,240 at 96.00)'],",
     "[" + ONE_R + ", ['1 lot all-in to stop', '₹1,040 + ₹55 + ₹7 = ₹1,102 (0.18 R)'], ['Lots that fit', '1 (by risk 5 · by cash 45 · by your capital cap 1) · binding: capital cap'], ['Worst case', '₹6,267 per lot (1.04 R)'],"),
    # A2 step 4
    ("[['1 lot to stop at entry', '₹1,595 = 0.27 R'], ['At the ask now', '4.80 pts to the stop = ₹2,640/lot = 0.44 R'], ['Lots by risk / by capital cap', '3 / 1 (1 lot = ₹8,140)']]",
     "[" + ONE_R + ", ['1 lot all-in to stop at entry', '₹1,595 + charges ₹60 + slippage ₹55 = ₹1,710 (0.29 R)'], ['At the ask now', '4.80 pts to the stop = ₹2,640/lot = 0.44 R'], ['Lots that fit at the ask', '1 (by risk 2 · by cash 30 · by your capital cap 1)']]"),
    # glossary 1R
    ("'From risk_budget.yaml: 1R = 2% of Rs 3,00,000 = Rs 6,000; cap 4% = Rs 12,000. Information only: nothing is blocked (D-006).'",
     "'1R = your setting 2% (recommended 0.5-1%) of Kite start-of-day cash, frozen for the day (T-400). Demo: Rs 6,000 of Rs 3,00,000. Cap 4% = Rs 12,000. The daily budget is 3R, counting realised net loss plus open risk to stops. Information only (D-006).'"),
    ("'1 lot of RELIANCE 1420 CE risks Rs 1,450 = 0.24 R; by risk 4 lots fit, by the cap 1 lot.'", "'1 lot of RELIANCE 1420 CE risks Rs 1,535 all-in = 0.26 R; by risk 3 lots fit, by cash 36, by the cap 1.'"),
    ("'risk_budget.yaml; D-006'],", "'T-400 (pending review); risk_budget.yaml; D-006'],"),
    ("Account R = rupees divided by your 1R (Rs 6,000).", "Account R = rupees divided by your 1R (Rs 6,000 in the demo, from Kite start-of-day cash)."),
    ("risk: 'Lots that fit = the smaller of 1R divided by the risk per lot and the capital cap divided by the premium per lot. Information only; it never changes the stop.',",
     "risk: 'Lots that fit = the smallest of: 1R available / all-in loss per lot, cash / premium per lot, capital cap / premium per lot. 1R comes from Kite start-of-day cash (T-400). Information only; the stop is never tightened.',"),
])

edit('desk-design/project/Phone.dc.html', [
    ("['Risk and size', 'ok', '1 LOT', [['1 lot to stop', '₹1,450 = 0.24 R'], ['Fits', '1 lot (capital cap ₹12,000)']], '']",
     "['Risk and size', 'ok', '1 LOT', [['1 lot all-in to stop', '₹1,535 = 0.26 R'], ['Fits', '1 (risk 3 · cash 36 · cap 1)']], '']"),
], must=False)

edit('pt-design/project/Main.dc.html', [
    ('<div class="k"><span>Open risk to stops</span><b>₹1,794</b><small>0.30 R · 1 trade no stop</small></div>',
     '<div class="k"><span>Open risk to stops</span><b class="c-act">UNAVAILABLE</b><small>no stop on 25100 PE · known ₹1,794</small></div>\n    <div class="k"><span>Daily budget 3 R</span><b>₹18,000</b><small>used UNAVAILABLE · realised loss ₹331.96</small></div>'),
    ('<p class="note">1R = ₹6,000 (2% of ₹3,00,000) and the capital cap ₹12,000 (4%) come from risk_budget.yaml; the daily figure 3R = ₹18,000 is information only, never a limit. Worst day: -₹2,140 (06 Oct) = 0.36 R.</p>',
     '<p class="note">1R = your setting 2% (recommended 0.5-1%) of Kite start-of-day cash, frozen each morning (T-400); demo ₹6,000 of ₹3,00,000. Capital cap 4% = ₹12,000. Daily budget 3 R = ₹18,000 counts realised net loss plus open risk to stops; information only, never a limit. Worst day: -₹2,140 (06 Oct) = 0.36 R.</p>'),
    ("advisory: ['1R and the capital cap', '1R is the rupee risk of one standard trade, a percent of capital; the cap limits premium per trade.', 'risk_budget.yaml: 1R = 2% of ₹3,00,000 = ₹6,000; cap 4% = ₹12,000. Information only, never a limit (D-006).', 'risk_budget.yaml; D-006'],",
     "advisory: ['1R, daily budget and the capital cap', '1R is the rupee risk of one standard trade, a percent of Kite start-of-day cash. The daily budget is a number of R; the cap limits premium per trade.', 'T-400: 1R = your 2% (recommended 0.5-1%) of start-of-day cash, frozen for the day; daily budget 3 R counts realised net loss plus open risk. Information only (D-006).', 'T-400 (pending review); risk_budget.yaml; D-006'],"),
    ("risk: 'Risk = (entry - stop) x quantity, also shown as account R (1R = ₹6,000 from risk_budget.yaml). Lots that fit = the smaller of the risk count and the capital-cap count. Information only.',",
     "risk: 'Risk at the stop includes exit charges and slippage, shown in ₹ and in R (1R from Kite start-of-day cash, T-400). Lots that fit = the smallest of risk, cash and capital cap. Information only.',"),
])

for f in ['gen_teaching.py']:
    edit(f, [
        ("'Outcomes use trade R (needs a stop at entry; never guessed). Sizing and open risk use account R: 1R = 2% of Rs 3,00,000 = Rs 6,000 (risk_budget.yaml).'",
         "'Outcomes use trade R (needs a stop at entry; never guessed). Sizing and open risk use account R: 1R = your risk percent of Kite start-of-day cash (T-400).'"),
        ("'1R = Rs 6,000 and cap = Rs 12,000 (4%) from risk_budget.yaml. Information only: nothing is blocked (D-006).'",
         "'1R = your risk percent of Kite start-of-day cash, frozen for the day; daily budget = N x 1R counting realised loss and open risk (T-400). Information only (D-006).'"),
    ])
edit('ds_pages.py', [("'Rupees divided by your 1R (Rs 6,000 = 2% of Rs 3,00,000 from risk_budget.yaml).'", "'Rupees divided by your 1R: your risk percent of Kite start-of-day cash, frozen for the day (T-400).'"),
                     ('1R = 2% of ₹3,00,000 = ₹6,000; cap 4% = ₹12,000. Information only (D-006).', '1R = your risk percent of Kite start-of-day cash (demo ₹6,000 of ₹3,00,000); cap 4% = ₹12,000. Information only (D-006, T-400).')], must=False)
