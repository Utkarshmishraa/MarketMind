# T-341: urgent-event effects (flash, banner, tone)

Request (user, 6 Oct 2026): the UI should start flashing or making sound when something urgent needs attention (target approaching or hit, stop approaching, ...), usable by pros and newbies. Presentation only: no trading value, level, approval or order is touched; every number is an UNCALIBRATED first guess (top of `alerts-fx.js`, overridable with `window.MIA_FX_CONFIG`).

## Files
- `core/orchestrator/dashboard/alerts-fx.js` (logic + browser layer), `alerts-fx.css` (classes only). Loaded by `trade-alarm.js` (no `index.html` edit). Allowlisted in `orchestrator-routes.cjs` `ROOT_FILES` and `api.py` (`/{name}.js` set + an explicit `/alerts-fx.css` route).
- `trade-alarm.js` now also honours the header mute / volume.
- Tests: `core/tests/test_t341_alerts_fx.js` (decision logic + static checks), `tests/e2e/alerts-fx-ui.cjs` (headless Chromium, stubbed AudioContext, screenshots in `evidence/private/ui-review/fx/`).

## Inputs (read-only GETs, same endpoints as the panels)
`/api/orchestrator/monitor?mode=live` (alerts, active rows, `queue.items`, `alerts_policy`, `alert_stats.flood`) every 15 s. ideas-view.js emits nothing per alert, so this file polls. Acknowledge goes through `MIA_ALERT_ACKS.ack` (alert-acks.js, `/alerts/ack`); derived events (approach) are acknowledged locally (sessionStorage).

## Events, effects, sounds
| Event | Source | Row | Banner | Tone (WebAudio) |
|---|---|---|---|---|
| STOP_HIT (STOP_HIT, TRAILING_STOP_HIT, LIMIT_LOSS_EXIT) | alert | red, strong pulse then static | yes, until acknowledged | harsh sawtooth siren, repeats every 20 s, 3 plays max |
| STOP_APPROACHING | STOP_NEAR alert or live row within 25% of the entry-to-stop distance | amber | no | falling two-tone |
| EARLY_EXIT_WARNING (T-331) | alert | amber | no | one low calm tone |
| TARGET_APPROACHING | live row within 15% of the next target | soft green | no | soft rising chime |
| TARGET_HIT (T1/T2/T3) | alert | green flash | "T1 hit: consider booking / trailing" | short double chime |
| DAILY_LIMIT_NEAR / HIT | alert | CRITICAL | yes | two-tone / siren |

**Scope (user decision 6 Oct): effects apply ONLY to trades the user has taken** (open positions / own-trade alerts from `/monitor`). Picks (the earlier PICK_NEAR_TRIGGER / PICK_TRIGGERED tick, now superseded and removed) and ideas that merely land on the page get no sound and no flash; picks keep only their normal status chip. A stale quote or a closing row never makes an effect.

## Approval queue: "Needs your decision"
An entry idea in `monitor.queue.items` with status `PENDING_APPROVAL` gets the class `fx-decide` on its existing `.queue-row[data-key]`: a static blue tint and outline, a subtle 3 s (0.33 Hz) background pulse (none under reduced motion), and a `Needs your decision` marker drawn by CSS (`summary::after`). No sound, no fast flashing. It stays until the user acts (Approve / Skip through the existing buttons, or acknowledge) and clears as soon as the item is no longer pending. Rows are never rebuilt or reordered; the existing tab-title counter in ideas-view.js is untouched.

## Header
Below 1500 px the sound controls collapse to two icon buttons (enable, mute); volume and Sound test open in a small drop-down on hover or focus. Fixes the header overflow (177 px at 1366, 28 px at 390) that broke picks-ui and ideas-view-ui.

## Load control (alerts.yaml, R-090)
- Once per event id: ids are kept in sessionStorage, so a poll or a reload never repeats a flash or a tone; a CRITICAL banner is restored after a reload without a second siren. An event older than 10 min is static only.
- Opening quiet window (`alerts_policy.quiet_from/until`): no flash, no sound, static highlight only; stop-related events (stop, stop near, early exit, daily limit) are exempt.
- Flood mode (`alert_stats.flood`): sound for CRITICAL only; flashes slow to a 1.6 s period.
- Non-CRITICAL sounds: at least 8 s apart, at most 6 per 5 min, one per position + kind per 5 min. CRITICAL is never gap-limited (it protects money) but plays a bounded number of times.
- A browser tab title toggles "(!) STOP HIT" once per second only while the tab is hidden and a CRITICAL event is unacknowledged. No Notification API.

## Accessibility
- Flash period >= 334 ms (under 3 per second, WCAG 2.3.1); a sequence lasts at most 5 s, then a static outline + tint stays until acknowledged.
- `prefers-reduced-motion`: no animation, a 3-4 px static outline plus the banner; sound is unchanged.
- Colour is never the only cue: banner text, URGENT / NOTE label and distinct tones.
- Header control: Enable sound chip until the first click (browser autoplay policy), Sound on / Muted, volume, Sound test; stored in localStorage (`mia-fx-prefs`, UI preference only).

## Not done / notes
- Picks and ideas intentionally have no effect (see Scope).
- Per-row acknowledge is in the banner (one Acknowledge per event) and the existing Ack button on the feed row; no button is injected into the position row (ideas-view owns that markup).
- Rows are decorated by CSS classes found through `tr.mon-row[data-key]`, `.alert-row[data-group-id]` and `.pk-row .kite-symbol`; owners rewrite `className` on their own updates, so decoration is re-applied every second.
- The thresholds above need calibration from the evening "Alert load" report before they are trusted.
