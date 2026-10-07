import os
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'desk-design', 'project', 'States.dc.html')
s = open(p, encoding='utf-8').read()
old = "      ['Kite session expired',"
new = """      ['Expiry Tuesday, 15:20', 'EXPIRY DAY', 't-act', 'IN SESSION 15:20 · NIFTY weekly expires today · F&O trades to 15:40', 'msg amber', 'No fresh entry on the expiring series (risk.yaml min_days_to_expiry 1). Open trades on it show "expires today · exit by 15:15 (plan) · broker MIS square-off 15:26". Theta and gamma are largest today.', 'Holiday Tuesday: expiry moves to the previous trading day (20 Oct 2026 holiday -> 19 Oct), read from the calendar.'],
      ['Index spot frozen 15:15-15:35', 'SPOT FROZEN', 't-act', 'NIFTY spot 15:15 (frozen) · options live to 15:40', 'msg amber', 'During the closing auction the index uses frozen stock prices. Spot-based values (spot vs strike, IV, delta, VWAP) show UNAVAILABLE after 15:15; option premiums stay live.', 'NSE closing-auction rules since 3 Aug 2026 (RULES-VERIFICATION RV-003).'],
      ['Kite session expired',"""
assert old in s
s = s.replace(old, new, 1)
s = s.replace("'IN SESSION 14:52 · flat by 15:15 (plan) · 23 min', 'msg amber', 'No new approvals after 14:45. Every open trade shows \"exit by 15:15 · 23 min left\". A time-stop warning is ACTION.'",
              "'IN SESSION 14:52 · flat by 15:15 (plan) · 23 min', 'msg amber', 'No new entries after 14:45. Every open trade shows \"exit by 15:15 · 23 min left\" and the broker MIS square-off time (15:26). A time-stop warning is ACTION.'")
open(p, 'w', encoding='utf-8').write(s)
print('states ok')
