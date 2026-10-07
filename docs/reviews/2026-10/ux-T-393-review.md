# T-393 Design system: trader and UX review

Date: 8 Oct 2026. Read: `docs/designs/T-393-design-system.md`, `canvases/design-system/project/*` (Main, Components, States, Teaching), `design-system/tokens.json`, today's `app/globals.css`, `AppShell.jsx`, `components/ui/*`, T-400 and its review. I computed the contrast ratios with a script (WCAG 2.x formula) from `tokens.json`. Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The base is sound. Text pairs pass 4.5:1 almost everywhere, in both themes. Numbers are mono with tabular figures. P&L carries a sign as well as a colour, and tiers have shapes. But the status vocabulary is missing states that the page designs already use. FROZEN is scoped wrongly. Blue means five different things. State indicators (selected, disabled, pressed) are below 3:1. Every page copies these components, so the risk KPI template spreads the formula T-400 rejects.

## 2. Must-fix

1. **The vocabulary is missing states the pages already use.**
   - Why: T-397 needs ENFORCED / ADVISORY / NOT ENFORCED, plus "override with written reason" vs "never". T-404 P1 needs a provider label on every AI answer. T-395/T-396/T-398 need the session phase, and T-397 needs Kite EXPIRED. None of these has a token or a tag.
   - Change: add `ADVISORY` (neutral, never red: D-006), `ENFORCED·override`, `ENFORCED·never`, `PROVIDER` ("Local Qwen" / "Claude CLI (opt-in)") and a phase pill. The phases are PRE-OPEN, OPENING, CONTINUOUS, AUCTION, CLOSED, HOLIDAY. Also add `PAUSED` (alerts), `EXPIRED` (Kite), `REPLAY` (as distinct from TEST) and a `disabled` colour token.
2. **FROZEN covers the CAS stocks, not only the index.**
   - Why: `tokens.json` and the States canvas say "Index spot 15:15-15:35". But `session_schedule.yaml:16,74-77` puts every MIA F&O stock in CM_CAS, with an auction from 15:15 to 15:35. Their cash LTPs freeze too.
   - Change: the FROZEN rule should read "cash LTP of CAS stocks and the published index, 15:15-15:35; official close after 15:35; options trade to 15:40".
3. **State indicators below 3:1, and light `down` fails on selection.**
   - Light `down #b0520f` on `surface3 #e6e9ee` gives **4.25:1**. The canvas uses exactly this pair: the selected table row "-1,352.00" (`Components.dc.html:181`) and the selected row "-₹693".
   - The selection outline `decideLine` on `surface3` is **1.69** (dark) and **1.52** (light). The background step from s1 to s3 is 1.21.
   - The disabled cue is a dashed `line` border at **1.37** (dark) and **1.41** (light). A pressed chip differs from an unpressed one by 1.1:1 in background.
   - Change: darken light `down` to at least 4.5:1 on s3. Selected, pressed and disabled each get a 3:1 cue: a 2 px `focus`-weight bar or `lineStrong` raised to 3:1, plus `aria-current` / `aria-pressed`.
4. **Blue carries five meanings, and the warm colours have the same lightness.**
   - Why: in light, `up`, `decide`, `primary`, `focus` and READ-ONLY are all `#1f5f99` (**1.00:1** between them). In dark, `up` vs `decide` is **1.13**.
   - A "+₹871" next to a DECIDE tag reads as one signal. The spec says states "differ in lightness". They do not: in dark, critical vs down is **1.11**, down vs action **1.38**, critical vs action **1.25**.
   - Change: give `decide` and `focus` a hue and lightness of their own. Correct the claim in §1 and in the `tokens.json` `$schema_note`.
5. **Hit areas and type size break the spec's own minimums.**
   - Why: `.why` and the glossary Close button are 22 px high, below WCAG 2.2's 24 px and the spec's 32 px. The Learn pill is about 23 px, chips about 25 px and segmented buttons 30 px.
   - `.tag` is 10.5 px, and so is `compact.caption`. Both are below `minimumSize: 11`.
   - There is no phone artboard showing the 44 px rule.
   - Change: make 24 px the absolute floor and 32 px for desktop controls. Add a `(pointer:coarse)` rule that raises controls to 44 px, add a phone artboard, and set tags and captions to 11 px.
6. **The risk templates follow the corrected T-400 basis.**
   - Why: the KPI exemplar "Open risk to stops ₹1,794 · 0.30 R · 1 without stop" uses the LTP-to-stop formula (M1). It also prints a total while one leg has no stop (M3).
   - The Teaching glossary says "daily budget = N x 1R counting realised loss and open risk" (M1). It also says "1R = … Kite start-of-day cash" without the base rule (M8).
   - Change: the KPI becomes "Daily budget used: UNAVAILABLE · RELIANCE has no stop". The glossary uses "realised net loss + loss if every stop fills, from entry, charges included", with the base defined as the T-397 review states it.

## 3. Should-fix

- UNAVAILABLE is always a red outline. A pre-open "Gap: UNAVAILABLE" would then shout like a failed gate. Use red only when a fail-closed gate depends on the value, and neutral otherwise.
- In light, the DEMO pill `#f2d16b` on `bg` is 1.39:1, so the pill edge disappears. Add a 1 px `onDemo` border.
- In light, disabled text (`textMuted` at opacity 0.8 on s2) is 4.23:1. The reason text must be at least 4.5:1.
- The drawer: on open, move focus into it, trap Tab only if it is modal, and on Esc return focus to "Open chart".
- The focus rule leaves out `summary` and `textarea`. Today's `globals.css:2628` covers them.
- Today's Comfort has a 15 px body, 36 px controls and `--muted #bcc6b4` (`globals.css:2729-2743`). T-393 Comfort has a 14 px body and 32 px controls, which is a step back. Keep today's values.
- Keep the existing `html[data-density]` / `data-theme` attributes and `DENSITY_KEY` (`AppShell.jsx:95-117`) instead of new `.compact` / `.light` classes.
- T-393.3 writes `components/ui/*`, which already holds `Icon`, `IconButton`, `KeyValueRows` and `PageHeader`. Map them; do not overwrite.
- Teaching canvas: "OFF (compact)" and "Compact" conflate Learn mode with density (density never changes content). The canvas is also dark-only with hard-coded hex, so the light theme of the teaching components is unreviewed.
- Add chart-series tokens: candles, EMA 1/2, entry/stop/target, grid and the frozen zone. T-398 reuses `--dec` and `--act` for EMAs (`live-chart/project/Main.dc.html:168`), which collides with DECIDE and STALE.
- Win-rate KPI: add "your closed trades · not a forecast".
- Add a rule for zero or flat values: no sign, muted colour.

## 4. Domain and accessibility errors

- FROZEN index-only: `session_schedule.yaml:16,77,102` (must-fix 2).
- "Tour never starts by itself 09:15-15:40" (`Components.dc.html:198`, spec §4). The FO pre-open starts at 09:00 (`session_schedule.yaml`), so the window should start at 09:00.
- M1/M3/M8 wording: `Components.dc.html:161`, `Teaching.dc.html` glossary.
- Contrast failures: light down on s3 is 4.25; UI state cues are 1.37-1.69 (must-fix 3). The light primary-button fill vs `focus` is 1.00. This is acceptable only because of the 2 px offset, so never use an inset ring on primary.
- Verified correct: NIFTY weekly Tue 13 Oct and lots of 65 / 30. Table: 17.55 x 65 = 1,140.75, and less 61.84 = 1,078.91. 1R ₹6,000 = 2% of ₹3,00,000; ₹645 = 0.11 R; 9 lots by risk. The Wilson interval for 11/21 is 32-72%. The chase limit of 10% matches `risk.yaml:21`, and the 120 s stale limit matches `ideas.yaml:154`.

## 5. Keep

- A word or shape first; the tier shapes; the sign on every P&L value (`+₹871`, `▼ -0.18%`).
- Blue/orange for up/down, with red reserved for critical. This is defensible next to Kite's green/red, provided the sign stays mandatory.
- Every text pair at 4.5:1 or above in dark (lowest: textDim on s3, 5.01).
- A visible 2 px focus ring, 16:1 in dark.
- Density changes size, not content; the motion limits; reduced motion = none.
- No Buy/Sell component; disabled controls stay visible with a reason.
- "Unknown is never zero"; the age travels with the number.
- One token file shared by the client and the static dashboard.
