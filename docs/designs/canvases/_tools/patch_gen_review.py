import os
R = os.path.dirname(os.path.abspath(__file__))


def edit(fn, pairs):
    p = os.path.join(R, fn)
    s = open(p, encoding='utf-8').read()
    for a, b in pairs:
        assert a in s, (fn, a[:90])
        s = s.replace(a, b)
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', fn)


edit('gen_teaching.py', [
    ("'review': [['Result', '-1.1 R net (-₹712)'], ['Stop set at entry', 'yes · rule stop 184.00', 'ok'], ['Exited at or before the stop', 'no · exit 178.20, 5.80 past the stop', 'bad'], ['Alert time vs your fill', 'alert 10:51 · fill 10:58 (+7 min)'], ['Size vs 1R and the capital cap', '1 lot · fits', 'ok'], ['To learn', 'Rule broken: exit past the stop cost 0.3 R more than the plan.']],",
     "'review': [['Result', '-1.30 trade R gross · -1.36 net (-₹1,410.87)'], ['Stop set at entry', 'yes · rule stop 76.60', 'ok'], ['Idea entry / your fill', '82.80 / 92.60 (+11.8%) · risk per lot ₹403 → ₹1,040', 'bad'], ['Exited at or before the stop', 'no · 4.80 pts past (₹312)', 'bad'], ['Alert → fill', '3 min'], ['To learn', 'Two rules broken: the chased fill raised the risk per lot 2.6x; the slip past the stop cost 0.30 trade R.']],"),
    ("'review': [['Context at your entry', 'corridor PCR 1.08 · put wall 25,000'], ['Context at exit', 'corridor PCR 0.91 · call build-up at 25,200'], ['Changed against you', 'yes: PCR crossed below 1.0', 'bad'], ['Counted as confirmation?', 'no: Kite-derived'], ['To learn', 'Context turned before the exit; look at the PCR window, not one number.']],",
     "'review': [['Context at your entry 10:58', 'corridor PCR (ATM ±2) 1.08 · largest put OI 25,000'], ['Context at your exit 13:05', 'corridor PCR (ATM ±2) 0.91 · calls ATM ±2: 3 long build-up'], ['Counted as confirmation?', 'no: Kite-derived'], ['Reading', 'facts only: context is recorded, not scored against the outcome']],"),
    ("'why': {'chip': 'PUT HEAVY', 'chipCls': 'chip t-dec', 'text': 'Corridor PCR (ATM ±2) is 1.24, above the 1.2 band in market_context.yaml, so more put OI than call OI is open near the money. A convention, uncalibrated.'},",
     "'why': {'chip': 'PCR 1.24', 'chipCls': 'chip t-dec', 'text': 'Corridor PCR (ATM ±2) is 1.24: 1.24 puts open for each call near the money. It can mean put writing or put hedging; OI alone cannot tell which.'},"),
    ("            ['PCR window', 'Put OI divided by call OI over a named set of strikes.', 'Every PCR names its window (ATM ±2 corridor, strike, all quoted ATM ±20). Bands 0.7 / 1.2 are a convention.', 'market_context.yaml pcr; T-372'],",
     "            ['PCR window', 'Put OI divided by call OI over a named set of strikes. A high PCR can mean put writing (support built by sellers) or put buying as a hedge; OI cannot tell which.', 'Every PCR names its window: ATM ±2 corridor, one strike, or the recorded ATM ±20 window (never all listed strikes).', 'options.py ALL_RECORDED; T-372'],"),
    ("            ['OI build-up', 'Long build-up (price up, OI up), short build-up (price down, OI up), short covering (price up, OI down), long unwinding (price down, OI down).', 'Shown exactly as the service classes it; below the materiality threshold it is \"Unclassified\". \"Consistent with\", never proof.', 'T-372; labels.js buildupLabel'],",
     "            ['OI build-up', 'Long build-up (price up, OI up), short build-up (price down, OI up), short covering (price up, OI down), long unwinding (price down, OI down), each vs the previous session.', 'Shown exactly as the service classes it, with counts per side; below materiality it is \"Unclassified\". One trade can open or close a position for either side, so it is \"consistent with\", never proof.', 'options.py; labels.js buildupLabel'],"),
    ("            ['OI wall', 'The strike with the largest put OI (support) or call OI (resistance).', 'Where many contracts are open; not a price the market must respect.', 'market_context.yaml walls'],",
     "            ['OI concentration (wall)', 'The strike with the largest put or call OI in the recorded window.', 'There is no evidence it acts as support or resistance; the holder side is not observable. Shown with the runner-up and WEAK when the margin is under 15%.', 'options.py WALLS_CAVEAT'],"),
    ("            ['Max pain', 'The strike at which option buyers in total would lose most at expiry.', 'A reading of open positions, not a target.', 'Option chain'],",
     "            ['Max pain', 'The strike at which the summed intrinsic value of all open options at expiry is smallest.', 'Descriptive only: no evidence it attracts the index.', 'options.py MAX_PAIN_DEFINITION'],"),
    ("            ['Agreement index', 'How one-sided the rule readings are, 0-100.', 'Uncalibrated; not a probability, certainty or conviction.', 'labels.js AGREEMENT_NOTE; D-009'],",
     "            ['Rule agreement index / Flow agreement index', 'Two different 0-100 measures: how one-sided the rule readings are, and how one-sided the OI-change premium flow is.', 'Each is named on screen with its source; uncalibrated; not a probability or conviction.', 'labels.js AGREEMENT_NOTE; D-009'],"),
    ("            ['Open interest (OI)', 'Contracts still open at a strike, reported in units.', 'Changes in OI with price give the build-up class.', 'insight_data; labels.js'],",
     "            ['Open interest (OI)', 'Positions still open at a strike. Kite reports units; NSE counts a lot as one contract.', 'Shown in lakh units and in lots (units ÷ lot size); change is vs the previous session.', 'insight_data; options.py'],"),
    ("'cmp': {'title': 'Who is building positions? · ATM ±2', 'rows': [['25200 CE', 'Short build-up · OI +4.0 L'], ['25200 PE', 'Long unwinding · OI -1.2 L'], ['Agreement index', '38 / 100']],",
     "'cmp': {'title': 'Who is building positions? · ATM ±2 · vs previous session', 'rows': [['Calls', '3 long build-up · 1 short covering · 1 unclassified'], ['Puts', '2 short build-up · 2 long unwinding · 1 unclassified'], ['Flow agreement index', '64 / 100']],"),
    ("'learn': 'Short build-up = price down with OI up: consistent with new writing, not proof of who traded. Agreement index is how one-sided the readings are, not a probability.',",
     "'learn': 'Short build-up = price down with OI up vs the previous session: consistent with new writing, not proof of who traded. The flow agreement index is how one-sided the flow is, not a probability.',"),
    ("'Market insight is full of jargon. The page answers questions first and teaches each term where it appears: what it measures, which strike window, what it is not (a probability, a confirmation of Kite), and where the rule comes from.'",
     "'Market insight is full of jargon. The page answers questions first and teaches each term where it appears: what it measures, its strike window and baseline (vs the previous session), what it is not (a probability, support or resistance, confirmation of Kite), and where the definition comes from. No PCR threshold is taught as a signal.'"),
])
