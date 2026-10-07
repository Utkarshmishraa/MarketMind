import os, re
R = os.path.dirname(os.path.abspath(__file__))


def edit(path, pairs, regex=False):
    p = os.path.join(R, path)
    s = open(p, encoding='utf-8').read()
    for old, new in pairs:
        if regex:
            s2 = re.sub(old, new, s)
            assert s2 != s, (path, old)
            s = s2
        else:
            assert old in s, (path, old[:90])
            s = s.replace(old, new)
    open(p, 'w', encoding='utf-8').write(s)
    print('ok', path)


edit('desk-design/project/Phone.dc.html', [("'GATE PASS'", "'CHECKS PASS'"), ('Feed live 3 s', 'Kite 3 s · Insight 4 s')])

STALE_TILE = ("['Feed stale while trades are open', 'STALE', 't-act', 'Kite STALE · last quote 11:41:10 (2 min 10 s) · Insight 4 s', 'msg amber', "
              "'P&L greyed \"as of 11:41:10\". Stop and target alerts are PAUSED until prices return. Rows show the last known values.', "
              "'Stale after monitoring.quote_stale_seconds (ideas.yaml, 120 s today). With a trade open this is CRITICAL with one sound at alerts.yaml stale.critical_after_seconds (new key; default = the same 120 s). Suppressed outside the F&O session. Kite and Insight ages are separate.'],")
edit('desk-design/project/States.dc.html', [
    ("['HELD', 'gate held; Approve anyway needs a written reason', 'act'], ['BLOCKED', 'fail-closed gate; no override', 'crit'], ['UNAVAILABLE', 'a check could not run; shown as UNAVAILABLE, never PASS', 'act'],",
     "['BLOCK (overridable)', 'a failed check such as the chase limit: approve only with a written reason of 10+ characters', 'act'], ['BLOCKED (no override)', 'ban, expiry, session, void levels, illiquid or no quote', 'crit'], ['UNAVAILABLE', 'a check could not run; never PASS; written-reason override', 'act'], ['BACKTEST HOLD', 'shadow mode: verdict shown, idea stays pending; enforce mode: not approvable (allow_override false)', 'act'],"),
    ("'PRE-OPEN · opens in 23 min · Feed live'", "'PRE-OPEN 09:08 · opens 09:15 · Kite logged in 08:52 · ban list 07 Oct'"),
    ("'IN SESSION 12:10 · Feed live 2 s'", "'IN SESSION 12:10 · Kite 2 s · Insight 3 s'"),
    ("Approve anyway needs a written reason.'", "Approve only with a written reason (10+ characters).'"),
    ("'CLOSED · last prices 15:30 · no stale warnings'", "'CLOSED · F&O closed 15:40 · no stale warnings'"),
    ("and the broker MIS square-off time (15:26).", "and the broker MIS square-off (Zerodha F&O 15:26, Zerodha support page read 6 Oct 2026)."),
    ("broker MIS square-off 15:26\". Theta and gamma are largest today.'", "broker MIS square-off 15:26 (Zerodha support, read 6 Oct 2026)\". Time and expiry exits on held trades are CRITICAL. Theta and gamma are largest today.'"),
])
edit('desk-design/project/States.dc.html', [(r"\['Feed stale while trades are open'.*?\],\n", STALE_TILE + "\n")], regex=True)

# PT: replace retired amounts with 1R / capital cap (risk_budget.yaml)
edit('pt-design/project/Main.dc.html', [
    ('<p class="note">Your per-trade amount (₹1,500) and daily amount (₹2,500) are advisory: shown for information, never a limit. Days above your daily amount: 1 (05 Oct).</p>',
     '<p class="note">1R = ₹6,000 (2% of ₹3,00,000) and the capital cap ₹12,000 (4%) come from risk_budget.yaml; the daily figure 3R = ₹18,000 is information only, never a limit. Worst day: -₹2,140 (06 Oct) = 0.36 R.</p>'),
    ("[['Stop', '184.00 · MIA rule stop'], ['Risk at stop', '₹645 (21.50 x 30)'], ['Per-trade amount', '₹1,500 · advisory'], ['Lots', '1']]",
     "[['Stop', '184.00 · MIA rule stop'], ['Risk at stop', '₹645 (21.50 x 30) = 0.11 R'], ['Lots by risk / by capital cap', '9 / 1 (1 lot = ₹6,165)'], ['Lots held', '1']]"),
    ("[['Stop', '104.00 · your stop'], ['Risk at stop', '₹923 (14.20 x 65)'], ['Per-trade amount', '₹1,500 · advisory']]",
     "[['Stop', '104.00 · your stop'], ['Risk at stop', '₹923 (14.20 x 65) = 0.15 R'], ['Lots by risk / by capital cap', '6 / 1 (1 lot = ₹7,683)'], ['Facts', 'stop moved 108.00 → 104.00 at 11:30 (away from price) · trade 4 of today']]"),
    ("[['Stop', '72.00 · your stop'], ['Risk at stop', '₹569'], ['Per-trade amount', '₹1,500 · advisory']]",
     "[['Stop', '72.00 · your stop'], ['Risk at stop', '₹568.75 (8.75 x 65) = 0.09 R'], ['Lots by risk / by capital cap', '10 / 2 (1 lot = ₹5,249) · held 1']]"),
    ("[['Stop', '76.60 · MIA rule stop'], ['Risk at stop (your fill)', '₹1,040 (16.00 x 65)'], ['Per-trade amount', '₹1,500 · advisory']]",
     "[['Stop', '76.60 · MIA rule stop'], ['Risk at stop (your fill)', '₹1,040 (16.00 x 65) = 0.17 R'], ['Lots by risk / by capital cap', '5 / 1 (1 lot = ₹6,019)']]"),
    ("rows = [['Stop', '70.00 · your stop (saved 11:43)'], ['Risk at stop', '₹266.50 (4.10 x 65)'], ['Per-trade amount', '₹1,500 · advisory']];",
     "rows = [['Stop', '70.00 · your stop (saved 11:43)'], ['Risk at stop', '₹266.50 (4.10 x 65) = 0.04 R'], ['Lots by risk / by capital cap', '22 / 2 (1 lot = ₹4,817)']];"),
    ("risk: 'Risk = (entry - stop) x quantity. The per-trade amount is advisory: it sets how many lots fit, never the stop.',",
     "risk: 'Risk = (entry - stop) x quantity, also shown as account R (1R = ₹6,000 from risk_budget.yaml). Lots that fit = the smaller of the risk count and the capital-cap count. Information only.',"),
    ("advisory: ['Advisory limit', 'An amount you chose per trade or per day.', 'Shown for information; never blocks anything or counts against you.', 'D-006'],",
     "advisory: ['1R and the capital cap', '1R is the rupee risk of one standard trade, a percent of capital; the cap limits premium per trade.', 'risk_budget.yaml: 1R = 2% of ₹3,00,000 = ₹6,000; cap 4% = ₹12,000. Information only, never a limit (D-006).', 'risk_budget.yaml; D-006'],"),
    ("rmult: ['R-multiple', 'Your result divided by the risk you planned (entry minus stop, times quantity). +1R = you made what you risked.', 'R needs a stop recorded at entry; without one it shows \"R unknown\", never guessed later.', 'Tracker analytics limitations (T-353)'],",
     "rmult: ['Trade R and account R', 'Trade R = result divided by this trade\\'s own planned risk. Account R = rupees divided by your 1R (₹6,000).', 'Outcomes use trade R (needs a stop at entry; never guessed). Sizing and open risk use account R.', 'Tracker analytics (T-353); risk_budget.yaml'],"),
    ("'Display only; never moves your stop. A reason to look, not a rule to exit.'", "'Display only; never moves your stop. Review the position; it is not a stop.'"),
    ("'Today in one line: net, gross, charges and open P&L. Your limits are advisory, never limits.'", "'Today in one line: net, gross, charges and open P&L, each with its basis. Nothing here is a limit.'"),
])

edit('gen_states.py', [("'LTP 182.40 · 52 s old', 'amber', 'Open P&L and R so far are 52 s old; stop and target are not being watched until prices return.', 'Age always next to the price.'",
                        "'LTP 182.40 · as of 11:41:10 (2 min 10 s)', 'amber', 'Open P&L and R so far are greyed \"as of 11:41:10\"; stop and target alerts are paused until prices return.', 'Stale after monitoring.quote_stale_seconds (120 s). Age always next to the price.'")])
edit('gen_teaching.py', [
    ("never starts by itself between 09:15 and 15:30.", "never starts by itself during the session (09:15 to the F&O close 15:40)."),
    ("['R-multiple', 'Result divided by the risk you planned (entry minus stop, times quantity). +1R = you made what you risked.', 'Needs a stop recorded at entry; without one R is \"unknown\", never guessed later.', 'Tracker analytics limitations (T-353)'],",
     "['Trade R and account R', 'Trade R = result divided by this trade\\'s own planned risk. Account R = rupees divided by your 1R.', 'Outcomes use trade R (needs a stop at entry; never guessed). Sizing and open risk use account R: 1R = 2% of Rs 3,00,000 = Rs 6,000 (risk_budget.yaml).', 'T-353; risk_budget.yaml'],"),
    ("['Advisory limit', 'An amount you chose per trade or per day, shown for information.', 'Never a gate: nothing is blocked or counted against you. It sets how many lots fit.', 'D-006; risk_budget.yaml'],",
     "['1R and the capital cap', '1R is the rupee risk of one standard trade, a percent of capital. The cap limits the premium in one trade.', '1R = Rs 6,000 and cap = Rs 12,000 (4%) from risk_budget.yaml. Information only: nothing is blocked (D-006).', 'risk_budget.yaml; D-006'],"),
    ("'Display only; never moves the stop. Acting on every warning lost R in MIA\\'s small study: a reason to look.'", "'Display only; never moves the stop. Review the position; it is not a stop.'"),
    ("['Size vs per-trade amount (advisory)', '1 lot · within', 'ok']", "['Size vs 1R and the capital cap', '1 lot · fits', 'ok']"),
    ("'Today in one line: net, gross, charges, open P&L; your limits are advisory, never limits.'", "'Today in one line: net, gross, charges and open P&L, each with its basis.'"),
])
