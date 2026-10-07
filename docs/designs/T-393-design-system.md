# T-393: MarketMind design system

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL** for the user's sign-off on the UX design page.
Tokens: `docs/designs/design-system/tokens.json` (machine-readable, v1.0.0). Canvas:
`docs/designs/canvases/design-system/` (`Main` tokens overview, `Components`, `States`, `Teaching`). Every page
design from T-389 onwards uses these tokens and components. DEMO figures only.

---

## 0. Summary

1. **One palette instead of four.** Today the client uses a lime accent (`globals.css` `--accent #c6f277`) and a
   navy card set (`#182332`). The Orchestrator dashboard stacks three palettes with four greens (`04-ui-ux.md` O-19).
   The system has one calm dark default for long market hours and a complete light theme. Both are defined as tokens.
2. **Numbers are the product.** IBM Plex Sans for text, IBM Plex Mono with tabular numerals for every number. The
   rule is the number first, then its unit, then its age. The minimum size is 11 px.
3. **Status is a word or a shape first; colour confirms it.** The vocabulary is LIVE / STALE / FROZEN / UNAVAILABLE /
   UNKNOWN / TEST / DEMO / SHADOW / READ-ONLY. The alert tiers are square / triangle / diamond / circle.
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
- **Colour never alone.** Values that must be told apart also differ in lightness and come with a word, sign,
  arrow or shape. Up and down are **blue and orange** with a sign (`▲ +0.42%`, `-₹693`). Red is reserved for critical
  states, green for "OK / rules kept".
- **WCAG 2.1 AA.** Text contrast is at least 4.5:1 in both themes (checked pairs: `textDim` on `surface2`, `action`
  on `actionBg`, `critical` on `criticalBg`, `ok` on `okBg`). Every control has a visible focus ring (`focus` token)
  and a 32 px minimum hit area, 44 px on the phone. Icon-only buttons have `aria-label`.

---

## 2. Tokens (summary; `tokens.json` is the source)

| Group | Content |
|---|---|
| Colour, dark | `bg #0e1116`, surfaces `#151a21 / #1b212a / #232a35`, plot `#12161c`, lines `#2b3340 / #3a4352`, text `#e7eaef / #a9b2bf / #8f99a8`, focus `#f6f0a0`, primary `#1f4f7a`, up `#79b8ff`, down `#f0883e`, critical `#ff8a80` on `#3b1c1e`, action `#f2b544` on `#33290f`, decide `#86c5ff` on `#142738`, info `#9aa9bd`, ok `#7fd8b4`, learn `#bfe9d8` on `#132620`, demo `#f2d16b`, test stripes |
| Colour, light | the same roles: `bg #f6f7f9`, surfaces white / `#f0f2f5` / `#e6e9ee`, text `#161b22 / #4a5462 / #5f6977`, critical `#b3261e`, action `#8a5a00`, decide/up `#1f5f99`, down `#b0520f`, ok `#1d6b4f` |
| Type | Comfort: caption 11/14 600 uppercase, small 12/16, body 14/20, num 13/18 mono, numLarge 17/22 mono, title 19/24, display 24/30. Compact: one step smaller |
| Space | 2, 4, 6, 8, 12, 16, 24, 32 px; gutter 12; phone gutter 16 |
| Radius | 3, 4, 6, 8, 10, pill |
| Elevation | 0 flat; 1 rows; 2 popovers; 3 drawers and the command palette |
| Density | Comfort: row 52, table row 36, control 32. Compact: row 40, table row 28, control 28. Touch 44 in both |
| Breakpoints | phone 390; stack below 780; case file one column below 1180; laptop 1366; desktop 1920 |
| Motion | none decorative; a state flash at most 3/s for ≤ 5 s, then static; 120 ms fades; reduced motion = none |
| z-index | sticky 10, drawer 20, popover 30, banner 40, palette 50, toast 60 |

CSS delivery: tokens become CSS custom properties on `:root` (dark) and `.light` / `[data-theme=light]`, and
density on `.compact`. One file, `athena/app/client/app/tokens.css`, generated from `tokens.json`. The static
Orchestrator dashboard imports the same file.

---

## 3. Status semantics

| Status | Looks like | Rule | Source of the threshold |
|---|---|---|---|
| LIVE | green dot + `source · age` | only when the source says so and the age is under its limit | `monitoring.quote_stale_seconds`, Insight `STALE_AFTER_SECONDS` |
| STALE | amber, value greyed, "as of HH:MM:SS (age)" | dependent alerts say they are paused | the same keys |
| FROZEN | amber, "frozen: closing auction" | index spot 15:15-15:35; spot-based values UNAVAILABLE | `session_schedule.yaml`; RV-003 |
| UNAVAILABLE | red outline tag + reason | never PASS, never blank; fail-closed | `risk.yaml idea_gate` |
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
| Button | label (+ optional 15 px stroke icon) | primary, secondary, negative (outlined), critical (ack), disabled (dashed + reason), ghost | one primary per view; never "Buy"/"Sell"; disabled actions stay visible with the reason |
| Chip / filter | shape + label + count | pressed / not | `aria-pressed`; filters keep lane headers visible |
| Tag | uppercase word on its tone background | crit, act, dec, info, ok, mute, demo, outline | words, not colours alone |
| Status pill | dot + source + age | live, stale, bad, demo, read-only, mode | ages separate per source (Kite, Insight, Tracker) |
| Row | tier shape · name / line 2 · metric / tag | default, hover, selected (inset outline), dim (done) | fixed height 52/40 px; two lines; no left border; patched in place |
| Lane | uppercase title + count | empty text with the reason; "x of y" when filtered | fixed order, never hidden |
| Case-file step | number · title · status tag · "why?" · Learn line · key/value grid · actions | now (critical), warn, decide, done, wait, N/A (dashed) | the same seven steps everywhere a subject is shown |
| KPI tile | label · number · basis or n | normal, unknown, small sample ("needs n 20") | every KPI states its basis or n |
| Table | header with units · rows · footer totals | selected row, empty, error | numbers right-aligned in mono; horizontal scroll inside its card on the phone |
| Chart frame | "Open chart" on-demand block → drawer | closed (nothing loaded), loading, live, stale (amber last-price line), TEST (hatched) | reference only everywhere except the Live chart page; wheel never zooms; Ctrl+wheel zooms; levels read-only |
| Banner | shape · word · sentence · action | critical, warn (stale), test (hatched), info (read-only) | one slot under the strip; max 3 lines, then "+N" |
| "why?" | small text button → one sentence + config key + "Learn more" | closed / open | non-modal; Esc closes; never covers an action |
| Glossary popover | term · plain meaning · "In MarketMind" · example · source · Close | open / closed | two sentences max; numbers from live config |
| Learn line | one sentence in reserved space | shown when Learn mode is ON | toggling never moves a row |
| Tour step | "Tour n of N" · text · Next · Skip | per page, replayable | never starts by itself 09:15-15:40 |
| Drawer | title · content · footer with Close | open / closed | from the right; Esc closes; list stays visible |
| Empty / error | bold title · reason · one link | empty, unavailable, unknown | never "all clear" when the reason is "not logged in" |

The **Components** artboard shows each one live, in dark and light, with Learn mode on and off.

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
of the system. Content comes from one versioned file, proposed as `mia/config/teach-content.yaml`, shared by the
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
| T-393.3 | Component kit (Button, Tag, Pill, Row, Lane, Step, Kpi, Table, Banner, Drawer, Empty) | `components/ui/*` | vitest snapshots in both themes; axe contrast check | vitest + axe |
| T-393.4 | Teaching components (Why, Glossary, LearnLine, TourStep) + `teach-content.yaml` loader | `components/ui/teach/*` | sources exist; no layout shift on toggle | vitest |
| T-393.5 | Static dashboard imports the token file *Codex* | `mia/orchestrator/dashboard/index.html`, `dashboard.css` | three palettes removed | headless smoke |
| T-393.6 | Contrast and focus audit | all pages | 4.5:1 in both themes; visible focus | axe in the release gate |
