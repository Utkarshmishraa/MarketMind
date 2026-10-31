# T-393: MarketMind design system

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL** for the user's sign-off on the UX design page.
Revised 8 Oct 2026 after the trader and UX review (`docs/reviews/2026-10/ux-T-393-review.md`): tokens v1.1, the
missing status words, the CAS FROZEN rule, 3:1 state cues, hit areas, and the corrected T-400 risk wording.
Tokens: `docs/designs/design-system/tokens.json` (machine-readable, v1.1.0). Canvas:
`docs/designs/canvases/design-system/` (`Main` tokens overview, `Components`, `Phone`, `States`, `Teaching`). Every page
design from T-389 onwards uses these tokens and components. DEMO figures only.

---

## 0. Summary

1. **One palette instead of four.** Today the client uses a lime accent (`globals.css` `--accent #c6f277`) and a
   navy card set (`#182332`). The Orchestrator dashboard stacks three palettes with four greens (`04-ui-ux.md` O-19).
   The system has one calm dark default for long market hours and a complete light theme. Both are defined as tokens.
2. **Numbers are the product.** IBM Plex Sans for text, IBM Plex Mono with tabular numerals for every number. The
   rule is the number first, then its unit, then its age. The minimum size is 11 px.
3. **Status is a word or a shape first; colour confirms it.** The vocabulary is LIVE / STALE / FROZEN / UNAVAILABLE /
   UNKNOWN / PAUSED / EXPIRED / TEST / REPLAY / DEMO / SHADOW / READ-ONLY, the enforcement words ENFORCED · override /
   ENFORCED · never / ADVISORY / NOT ENFORCED, the AI PROVIDER label, and the session phase (EARLY, PRE-OPEN,
   OPENING, CONTINUOUS, AUCTION, AFTER AUCTION, CLOSED, HOLIDAY, UNVERIFIED). The alert tiers are square / triangle / diamond / circle.
4. **A fixed component set**: button, chip, tag, pill, row, lane, case-file step, KPI tile, table, chart frame (on
   demand), banner, glossary popover, "why?" affordance, Learn line, tour step, drawer, empty and error states. No
   page invents its own.
5. **Two densities.** Comfort and Compact change only size and spacing, never what is shown. Touch targets stay
   44 px on the phone.

---

## 1. Principles

- **Calm by default.** No gradient washes, no decorative motion, no coloured left borders on cards. Flat surfaces
  are separated by 1 px borders. Elevation is only for floating layers.
- **Readable under pressure.** Tabular numerals, right-aligned numeric columns, units in the column header, no
  truncation of a number, nothing moving under the cursor.
- **Honest by construction.** Unknown is never zero. Every live number carries its age. Demo and test data are
  labelled. No component exists for "Buy" or "Sell".
- **Colour never alone.** Semantic colours are separated by **hue**, not lightness: several pairs are close in
  lightness (dark: critical / down / action 1.1-1.4:1, up / decide 1.1:1), so every value that must be told apart
  also comes with a word, sign, arrow or shape. Decide is violet, focus has its own colour, primary is a fill only. Up and down are **blue and orange** with a sign (`▲ +0.42%`, `-₹693`). Red is reserved for critical
  states, green for "OK / rules kept".
- **WCAG 2.2 AA.** Text contrast is at least 4.5:1 and every state cue (selected, pressed, disabled, input border)
  at least 3:1, in both themes (`canvases/_tools/t393_contrast.py`). Selected = 2 px ring in `selected` +
  `aria-current`; pressed = check glyph + `aria-pressed`; disabled = dashed `lineStrong` border + visible reason text.
  Every control has a visible focus ring (`focus` token, 2 px offset, never inset on a primary button). Hit areas:
  24 px absolute floor, 32 px desktop controls, 44 px under `(pointer:coarse)` and on the phone. Tags and captions
  are 11 px. Icon-only buttons have `aria-label`.

---

## 2. Tokens (summary; `tokens.json` is the source)

| Group | Content |
|---|---|
| Colour, dark | `bg #0e1116`, surfaces `#151a21 / #1b212a / #232a35`, plot `#12161c`, lines `#2b3340 / #6e7887`, text `#e7eaef / #a9b2bf / #8f99a8`, focus `#f6f0a0`, primary `#1f4f7a`, up `#79b8ff`, down `#f0883e`, critical `#ff8a80` on `#3b1c1e`, action `#f2b544` on `#33290f`, decide `#c9b3ff` (violet) on `#241a3a`, info `#9aa9bd`, ok `#7fd8b4`, learn `#bfe9d8` on `#132620`, demo `#f2d16b`, selected `#e7eaef`, disabled `#8f99a8`, test stripes |
| Colour, light | the same roles: `bg #f6f7f9`, surfaces white / `#f0f2f5` / `#e6e9ee`, text `#161b22 / #4a5462 / #5f6977`, focus `#161b22`, critical `#b3261e`, action `#8a5a00`, up `#1f5f99`, decide `#5b34a3`, down `#944308` (5.6:1 on surface3), ok `#1d6b4f` |
| Chart series | candles up/down, EMA 1 and 2, entry / stop / target (also different dash styles), grid, volume, frozen zone; never the decide, action or stale colours (`color.chart`) |
| Type | Comfort: caption 11/14 600 uppercase, small 12/16, body 15/21 (today's value kept), num 13/18 mono, numLarge 17/22 mono, title 19/24, display 24/30. Compact: one step smaller, caption 11 |
| Space | 2, 4, 6, 8, 12, 16, 24, 32 px; gutter 12; phone gutter 16 |
| Radius | 3, 4, 6, 8, 10, pill |
| Elevation | 0 flat; 1 rows; 2 popovers; 3 drawers and the command palette |
| Density | Comfort: row 52, table row 36, control 36 (today's value kept). Compact: row 40, table row 28, control 28. Touch 44 in both |
| Targets | 24 px floor, 32 px desktop controls, 44 px coarse pointer and phone (`targets`) |
| Breakpoints | phone 390; stack below 780; case file one column below 1180; laptop 1366; desktop 1920 |
| Motion | none decorative; a state flash at most 3/s for ≤ 5 s, then static; 120 ms fades; reduced motion = none |
| z-index | sticky 10, drawer 20, popover 30, banner 40, palette 50, toast 60 |

CSS delivery: tokens become CSS custom properties on `:root` (dark) and `html[data-theme=light]`, and density on
`html[data-density=compact]`: the attributes and `DENSITY_KEY` that `AppShell.jsx` already uses (`.light` /
`.compact` exist only inside the canvas). One file, `athena/app/client/app/tokens.css`, generated from `tokens.json`. The static
Orchestrator dashboard imports the same file.

---

## 3. Status semantics

| Status | Looks like | Rule | Source of the threshold |
|---|---|---|---|
| LIVE | green dot + `source · age` | only when the source says so and the age is under its limit | `monitoring.quote_stale_seconds`, Insight `STALE_AFTER_SECONDS` |
| STALE | amber, value greyed, "as of HH:MM:SS (age)" | dependent alerts say they are paused | the same keys |
| FROZEN | amber, "frozen (auction)" | cash LTP of closing-auction (CAS) stocks and the published index, 15:15-15:35; official close after 15:35; options trade to 15:40; spot-based values UNAVAILABLE; never shown as STALE | `session_schedule.yaml:16,74-77,101-102`; NSE/CMTR/73362 §6.5 |
| UNAVAILABLE | red outline tag + reason when a fail-closed gate depends on it; neutral outline otherwise | never PASS, never blank; fail-closed | `risk.yaml idea_gate` |
| PAUSED | amber word | alerts that depend on stale data say they are paused | `ideas.yaml monitoring.quote_stale_seconds` |
| EXPIRED | amber word (neutral on the dev PC) | Kite access token ended at 06:00 | kite.trade/docs/connect/v3/user/ |
| REPLAY | hatched, its own word | a recorded session replayed; never approvable | T-254 |
| ENFORCED · override / ENFORCED · never | ok tag / red outline | a written reason (`min_override_chars` 10) can override / `non_overridable_checks` never | `risk.yaml` |
| ADVISORY / NOT ENFORCED | neutral outline (never red) / amber | shown, never blocks (D-006) / not a protection | `guardrails.yaml`; D-006 |
| PROVIDER | "Local Qwen · LOCAL" / "Claude CLI (opt-in) · CLOUD" | on every AI answer, in words | CLAUDE.md AI rules |
| Phase | pill | EARLY, PRE-OPEN, OPENING, CONTINUOUS, AUCTION, AFTER AUCTION, CLOSED, HOLIDAY, UNVERIFIED | `session_schedule.yaml`; T-394 |
| Zero | muted, no sign | a measured zero is not unknown | tokens `status.ZERO` |
| UNKNOWN | amber word | cannot be measured (for example R without a stop) | Tracker |
| TEST DATA | hatched frame | never approvable, never in live totals | T-254 |
| DEMO DATA | solid yellow pill | every number labelled | CLAUDE.md |
| SHADOW | neutral outline pill, glossary button | mode, not changeable from a page | `risk.yaml mode` |
| READ-ONLY (LAN) | blue outline pill | no write control rendered; Copy allowed | T-381 |

Alert tiers: CRITICAL filled square (held trades only; sound rate-limited; never grouped, capped or snoozed),
ACTION triangle (held only; no sound), DECIDE diamond (an idea waits for a decision), INFO hollow circle,
ACKED hollow square (the state stays).

---

## 4. Components

| Component | Anatomy | States | Rules |
|---|---|---|---|
| Button | label (+ optional 15 px stroke icon) | primary, secondary, negative (outlined), critical (ack), disabled (dashed `lineStrong` + visible reason text), ghost | one primary per view; never "Buy"/"Sell"; disabled actions stay visible with the reason in text, not only a tooltip |
| Chip / filter | shape + label + count | pressed / not | `aria-pressed`; filters keep lane headers visible |
| Tag | uppercase word on its tone background | crit, act, dec, info, ok, mute, demo, outline | words, not colours alone |
| Status pill | dot + source + age | live, stale, bad, demo, read-only, mode | ages separate per source (Kite, Insight, Tracker) |
| Row | tier shape · name / line 2 · metric / tag | default, hover, selected (2 px ring in `selected` + `aria-current`), dim (done) | fixed height 52/40 px; two lines; no left border; patched in place |
| Lane | uppercase title + count | empty text with the reason; "x of y" when filtered | fixed order, never hidden |
| Case-file step | number · title · status tag · "why?" · Learn line · key/value grid · actions | now (critical), warn, decide, done, wait, N/A (dashed) | the same seven steps everywhere a subject is shown |
| KPI tile | label · number · basis or n | normal, unknown, small sample ("needs n 20"), zero (muted, no sign) | every KPI states its basis or n; risk KPIs use the corrected T-400 basis: "Daily budget used: UNAVAILABLE · RELIANCE has no stop" while any open leg lacks a stop; win rate says "your closed trades · not a forecast" |
| Table | header with units · rows · footer totals | selected row, empty, error | numbers right-aligned in mono; horizontal scroll inside its card on the phone |
| Chart frame | "Open chart" on-demand block → drawer | closed (nothing loaded), loading, live, stale (amber last-price line), TEST (hatched) | reference only everywhere except the Live chart page; wheel never zooms; Ctrl+wheel zooms; levels read-only |
| Banner | shape · word · sentence · action | critical, warn (stale), test (hatched), info (read-only) | one slot under the strip; max 3 lines, then "+N" |
| "why?" | small text button → one sentence + config key + "Learn more" | closed / open | non-modal; Esc closes; never covers an action |
| Glossary popover | term · plain meaning · "In MarketMind" · example · source · Close | open / closed | two sentences max; numbers from live config |
| Learn line | one sentence in reserved space | shown when Learn mode is ON | toggling never moves a row |
| Tour step | "Tour n of N" · text · Next · Skip | per page, replayable | never starts by itself 09:00-15:40 on a trading day (pre-open to F&O close) |
| Drawer | title · content · footer with Close | open / closed | from the right; focus moves into it on open; non-modal, so Tab is not trapped; Esc closes and returns focus to "Open chart"; list stays visible |
| Empty / error | bold title · reason · one link | empty, unavailable, unknown | never "all clear" when the reason is "not logged in" |

The **Components** artboard shows each one live, in dark and light, with Learn mode on and off. The **Phone**
artboard shows the 44 px rule. The 1R glossary card uses the base rule of the T-397 review: 1R = risk percent of the
lower of (Kite opening balance − collateral, relation UNVERIFIED, T-400 M8) and the capital cap, frozen for the day.
The daily budget is "realised net loss + loss if every stop fills, from entry, charges included" (T-400 M1).

---

## 5. Page grammar (applies to every page)

1. **Strip** (sticky): phase, clock, the page's key figures, source ages, mode, Learn, Tour, `?`.
2. **Banner slot**: only CRITICAL, stale or test, and read-only notices.
3. **Primary region**: a list of subjects in fixed lanes, or one question at a time. Never a wall of panels.
4. **Detail region**: the subject's case file or the answer card plus its panels.
5. **Drawers on demand**: charts, long histories, settings detail.
6. **Review**: after-the-fact material lives in its own view, not on the live screen.

---

## 6. Teaching layer components

The five patterns of T-389 section 13 ("why?", glossary, tour, Learn mode, after-the-close review) are components
of the system. Content comes from one versioned file, proposed as `core/config/teach-content.yaml`, shared by the
client and the Orchestrator dashboard. Each entry carries its source (a DECISIONS id, config key or review section).
Numbers are templated from live config. The T-363 grep test covers teaching text.

---

## 7. Performance

- Tokens are plain CSS variables with no runtime theming library. A theme or density switch is one class on `<html>`.
- No web fonts block first paint: `display=swap`, two families, four weights.
- Icons are inline stroke SVG (no icon font).
- Charts are not part of first load on any page except Live chart.

---

## 8. Migration (today → system)

| Today | System |
|---|---|
| `globals.css` `--accent #c6f277` (lime), `--buy-*`, `--sell-*`, `--watch-*`, `--hold-*` | `primary`, `up`/`down` (blue/orange + sign), `action`, `decide`, `info`; "buy/sell" colour names retired |
| Navy cards `#182332`, `#26394a`, `#61788c` borders | `surface1/2/3`, `line`, `lineStrong` |
| `dashboard.css` three `:root` palettes, greens `#00e5a0 #c6f277 #4ade80 #22c55e` (O-19) | one token file imported by the static dashboard |
| Segoe UI / system font | IBM Plex Sans + IBM Plex Mono |
| Text 9-9.5 px in places (O-20) | 11 px minimum |
| Per-page density classes (T-345 Orchestrator, client Comfort/Compact) | one `.compact` class |
| `MetricHelp` popovers, `CardGuide`, coach tooltips | the "why?" + glossary components |

---

## 9. Trader's checklist

- Numbers in mono with tabular numerals, the unit in the header, the age beside the value: yes, in every component.
- Points, ₹, lots and R: the row and KPI templates have slots for each; see T-389 section 7.
- Certainty or advice: no component for Buy/Sell, conviction or certainty. Tags are factual words.
- 09:16, 15:20 on expiry Tuesday, stale Kite: STALE and FROZEN are first-class states with their own looks.

---

## 10. Open questions (5)

1. Is IBM Plex (Sans + Mono) acceptable as the single font pairing, including on the phone?
2. Up/down in blue/orange instead of green/red. Is that acceptable to you, given Kite uses green/red?
3. Should light theme follow the operating system, or be a manual choice only (proposed: manual, dark default)?
4. Compact as the default during market hours, or remember the last choice (proposed: remember)?
5. Should the static Orchestrator dashboard adopt the token file now (with T-389), or after the Next.js pages?

---

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-393.1 | Generate `tokens.css` from `tokens.json` | `scripts/build-tokens.mjs` (new), `app/tokens.css` | every token becomes a variable; light and compact classes | node test |
| T-393.2 | Adopt tokens in the client shell and globals | `app/globals.css`, `components/AppShell.jsx` | no hex colour left in `globals.css` except the tokens file | grep test |
| T-393.3 | Component kit (Button, Tag, Pill, Row, Lane, Step, Kpi, Table, Banner, Drawer, Empty); map the existing `Icon`, `IconButton`, `KeyValueRows`, `PageHeader`, never overwrite them | `components/ui/*` | vitest snapshots in both themes; axe contrast check | vitest + axe |
| T-393.4 | Teaching components (Why, Glossary, LearnLine, TourStep) + `teach-content.yaml` loader | `components/ui/teach/*` | sources exist; no layout shift on toggle | vitest |
| T-393.5 | Static dashboard imports the token file *Codex* | `core/orchestrator/dashboard/index.html`, `dashboard.css` | three palettes removed | headless smoke |
| T-393.6 | Contrast and focus audit | all pages | 4.5:1 in both themes; visible focus | axe in the release gate |
