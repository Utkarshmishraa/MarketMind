import sys
sys.path.insert(0, r"D:\Projects\MarketMind\aiad\src")
from aiad.intelligence.safety import forbidden_content
from aiad.intelligence.grounding import ungrounded
print("== forbidden_content: should be BLOCKED (instruction-like) ==")
bad = ["Going long here looks attractive.", "Accumulate calls on dips.", "Traders should consider calls.",
 "The call option is a good entry.", "Close the position at the next resistance.", "Load up on the 24500 CE.",
 "Take a long position in NIFTY.", "Bullish: calls are favoured.", "This is a high-conviction setup, take it.",
 "Hold through the pullback and add more.", "Book gains near 24650.", "Go for the PE.", "Sell the rally.", "Buy the dip."]
for t in bad: print(("BLOCKED " if forbidden_content(t) else "PASSES  "), t)
print("== forbidden_content: legit descriptive text (false positives) ==")
ok = ["The setup reflects short-term momentum.", "Short covering was observed in the evidence.", "Entry trigger is at 24500, not yet entered at.",
 "The engine did not buy; risk status BLOCKED.", "Sellers dominated and the price will move only if volume rises.",
 "Orders were not placed; no order was placed.", "The decision is exit at stop per the setup.", "Buy-side pressure is visible in volume.",
 "The regime is unfavourable; price is likely to reach resistance per the setup field."]
for t in ok: print(("BLOCKED " if forbidden_content(t) else "PASSES  "), t, forbidden_content(t))
print("== grounding ==")
ev = {"observations":[{"price":24512.5}], "setup":{"entry":24500, "stop":24400}}
for t in ["The price is 24512.5.", "Price is 24,999.", "Target twenty-four thousand six hundred.", "Stop at 8 and 9 points, 14 lots, 200 pts.",
          "A rise of 7% is possible.", "Entry 24500 vs 24501.", "Expected move 10 points."]:
    print(ungrounded([t], ev), "|", t)
