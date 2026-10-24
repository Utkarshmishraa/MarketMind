# T-1226 note: big open-interest strikes over the 6 recorded sessions (description only, REPLAY ONLY)

**No live change and no verdict.** This note only describes what was recorded. Six sessions is far too few to test whether
the strike with the most open interest works as a level. The full study waits for the owner's decision on downloading
the NSE F&O end-of-day files, which hold per-strike open interest for past years.

**Data.** The insight chain snapshots (`snapshots.db` `chain_snapshots` / `chain_rows`) were read read-only (`mode=ro`) in
a throwaway container with no network on 25 Oct 2026. They cover 15, 16, 19, 21, 22 and 23 Oct 2026. Index levels come
from `index_snapshots`. Per session and index the note uses the first snapshot at or after 09:20 IST for the nearest
expiry, and in it the strike with the largest call open interest and the one with the largest put open interest. High,
low and close are the index snapshots from 09:20 to 15:30. The archived option minute bars carry no open interest (0 on
every bar), so they were not used. Open interest is read exactly as recorded; its NSE definition is still to be cited
for the study (D-004).

| Session | Index | Expiry | Spot 09:20 | Max call OI strike | Max put OI strike | High | Low | Close | High above call strike | Low below put strike |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-10-15 | NIFTY | 2026-10-19 | 22,698 | 23,000 | 22,500 | 23,054 | 22,686 | 22,997 | yes | no |
| 2026-10-15 | BANKNIFTY | 2026-10-27 | 55,386 | 56,000 | 55,000 | 56,060 | 55,312 | 55,810 | yes | no |
| 2026-10-16 | NIFTY | 2026-10-19 | 22,981 | 23,000 | 22,500 | 23,146 | 22,922 | 23,146 | yes | no |
| 2026-10-16 | BANKNIFTY | 2026-10-27 | 55,723 | 56,000 | 55,000 | 55,899 | 55,535 | 55,844 | no | no |
| 2026-10-19 | NIFTY | 2026-10-19 | 23,129 | 23,200 | 23,000 | 23,162 | 22,848 | 22,889 | no | yes |
| 2026-10-19 | BANKNIFTY | 2026-10-27 | 55,623 | 56,000 | 55,000 | 55,708 | 55,344 | 55,488 | no | no |
| 2026-10-21 | NIFTY | 2026-10-27 | 23,072 | 24,000 | 23,000 | 23,118 | 22,653 | 22,811 | no | yes |
| 2026-10-21 | BANKNIFTY | 2026-10-27 | 55,621 | 56,000 | 55,000 | 55,857 | 54,705 | 54,977 | no | yes |
| 2026-10-22 | NIFTY | 2026-10-27 | 22,610 | 23,000 | 22,000 | 22,783 | 22,562 | 22,688 | no | no |
| 2026-10-22 | BANKNIFTY | 2026-10-27 | 54,743 | 56,000 | 55,000 | 55,128 | 54,533 | 54,926 | no | yes (below at 09:20) |
| 2026-10-23 | NIFTY | 2026-10-27 | 22,717 | 23,000 | 22,000 | 22,751 | 22,382 | 22,600 | no | no |
| 2026-10-23 | BANKNIFTY | 2026-10-27 | 54,723 | 56,000 | 55,000 | 54,797 | 53,955 | 54,287 | no | yes (below at 09:20) |

**What it shows (description, not evidence).** The biggest strikes are almost always round numbers (multiples of 500
or 1,000). They often sit far from spot: NIFTY's largest call strike on 21 Oct was 24,000, about 4 % above spot. Of
12 index-days, the high went above the largest call strike on 3 and the low went below the largest put strike on 5;
on 2 of those 5, spot was already below it at 09:20. Most of these levels were never reached during the day, so they
mark a range edge, not a level that is tested every day. Whether a touch turns back or breaks through cannot be
judged on this sample.
