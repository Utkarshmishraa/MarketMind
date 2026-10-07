import os
R = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(R, 'gen_states.py')
s = open(p, encoding='utf-8').read()
pairs = [
    ("[['LIVE', 'source KITE_LIVE, age under 120 s', 'ok'], ['STALE', 'older than 120 s: amber, age shown', 'act'], ['FROZEN', 'index spot 15:15-15:35 (closing auction)', 'act'], ['CLOSED', 'last snapshot, time shown', 'end'], ['UNAVAILABLE', 'service or field missing, reason shown', 'crit']]",
     "[['LIVE', 'source KITE_LIVE, age under the one shared stale limit (band and desk card)', 'ok'], ['STALE', 'older than that limit: amber, age shown', 'act'], ['FROZEN', 'index spot 15:15-15:35 (closing auction); NIFTY FUT as a labelled proxy', 'act'], ['CLOSED', 'last snapshot, time shown', 'end'], ['UNAVAILABLE', 'service or field missing, reason shown', 'crit']]"),
    ("['OI build-up class (per strike, as the service classes it)', 'consistent with, never proof of who traded', False,", "['OI build-up class (per strike, vs the previous session, as the service classes it)', 'counts per side shown; consistent with, never proof', False,"),
    ("['Pre-open 09:00-09:15', 'PRE-OPEN', 't-info', 'PRE-OPEN · 09:08 IST', 'blue', 'Yesterday\\'s OI and walls are shown with their date; today\\'s change starts at 09:15. Gap and VIX shown from the pre-open.', 'Nothing is labelled live before 09:15.'],",
     "['Pre-open 09:00-09:15', 'PRE-OPEN', 't-info', 'PRE-OPEN · 09:10 IST', 'blue', 'All option data is dated previous session (06 Oct); options have no pre-open. Previous-day high/low/close, the event flag and the expiry flag are shown.', 'India VIX before 09:15: UNVERIFIED (NSE VIX methodology to confirm, D-004).'],"),
    ("['Opening minutes 09:15-09:30', 'NOISY', 't-act', 'OPEN · 09:16 · first snapshot', 'amber', 'OI change since the open is small and noisy; build-up classes need materiality, so many strikes read Unclassified.', 'Shown, not hidden.'],",
     "['Opening minutes 09:15-09:30', 'OI CHANGE LOADING', 't-act', 'OPEN · 09:16 · oi_change_status LOADING', 'amber', 'OI change is measured vs the previous session OI; until that snapshot loads, classes read LOADING, never guessed.', 'options.py oi_change_status.'],"),
    ("['Data stale', 'STALE', 't-act', 'KITE_LIVE · last snapshot 11:39:40 (2 min 20 s)', 'amber', 'Every number dims to amber with its age; the context band says \"stale since 11:39\".', 'STALE_AFTER_SECONDS = 120.'],",
     "['Data stale', 'STALE', 't-act', 'KITE_LIVE · last snapshot 11:39:40 (2 min 20 s)', 'amber', 'Every number dims to amber with its age; the band and the desk card use one shared stale limit, so they turn stale together.', 'One threshold for the shared builder (today 120 s in labels.js vs 180 s in market_context.yaml: to unify).'],"),
    ("['Spot frozen after 15:15', 'SPOT FROZEN', 't-act', 'NIFTY spot frozen 15:15 · options live to 15:40', 'amber', 'Spot-based values (spot vs strike, ATM, IV, max pain distance) are UNAVAILABLE 15:15-15:35; OI and premiums stay live.', 'NSE closing auction since 3 Aug 2026 (RV-003).'],",
     "['Spot frozen after 15:15', 'SPOT FROZEN', 't-act', 'NIFTY spot frozen 15:15 · NIFTY FUT 25,196.40 (proxy) · options to 15:40', 'amber', 'Spot-based values (spot vs strike, ATM, IV, delta) are UNAVAILABLE 15:15-15:35; OI and premiums stay live. The expiring series settles on the 15:30 index close.', 'session_schedule.yaml; RV-003.'],"),
    ("['Expiry Tuesday', 'EXPIRY DAY', 't-act', 'NIFTY weekly expires today', 'amber', 'OI on the expiring series unwinds by design; build-up classes and walls on it are read with that caveat. Next series shown alongside.', 'Holiday Tuesday: the previous trading day.'],",
     "['Expiry Tuesday', 'EXPIRY DAY', 't-act', 'NIFTY weekly expires today · Tue 13 Oct', 'amber', 'OI on the expiring series is extinguished at settlement and often builds intraday from same-day writing. The next series is shown alongside; the page never switches series by itself.', 'Next weekly Mon 19 Oct (20 Oct holiday, NSE/FAOP/68747).'],"),
]
for a, b in pairs:
    assert a in s, a[:80]
    s = s.replace(a, b)
open(p, 'w', encoding='utf-8').write(s)
print('ok')
