# T-404 AIAD redesign: trader and UX review

Date: 8 Oct 2026. Read: `T-404-aiad-redesign.md`, `canvases/aiad/project/*` (Main, Phone, States, Teaching), all of `aiad/apps/web` (page, 11 components, lib), `cli_agents.py`, `runner.py:100-371`, `AIAD_PAID_ESCALATION.md`, `RTX5070TI_SETUP.md`, MIA `lib/aiad.js`, `tokens.json`. Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The direction is right. Every answer gets a provider label, "validated" becomes "format checks passed: not a factual verification", and the Requests table puts "Answered by" first. The design also keeps "nothing here is a recommendation" and admission refusals that show their numbers. Four things are not yet right:
- The label appears only after the fact. The design does not stop or announce a cloud send.
- The evidence views that exist today are dropped.
- The phone page cannot be served by AIAD.
- The teaching canvas belongs to the desk.

## 2. Must-fix

1. **Never a silent cloud send. Show the real provider order.**
   - Why: the strip's "local first" is fixed text. On an opted-in PC the order can be `claude,codex,local`, which tries cloud first (`cli_agents.py:12`, `RTX5070TI_SETUP.md:52`). There is no per-request approval today (`AIAD_PAID_ESCALATION.md:22-25`). `_cloud_chain` sends no stage event, so the UI cannot announce the switch (`runner.py:325-343`).
   - Change:
     - the strip prints the order from `provider_order()`: "local → claude → codex", or "CLOUD FIRST on this PC" in amber;
     - add a backend stage event for the switch, announced in `role=status`: "qwen3:14b failed format checks → sending evidence to claude-cli (cloud)";
     - answer Q2 with yes: ASK_BEFORE_CLOUD as the default for UI requests. The routing explorer already defaults to it (`Overview.tsx:140`).
2. **Keep the evidence views and add a preview before sending.**
   - Why: today the desk has "Evidence the model was given" (`TradeDesk.tsx:244`) and Requests has "Evidence sent" (`Requests.tsx:168`), with each attempt's `failure_type`. The canvas shows neither. Redaction works by key name (`01-architecture.md:441` S9).
   - Change:
     - before a cloud send, show "Will send: N items, x KB of MIA evidence; keys redacted by name; no credentials or account data";
     - after the answer, keep "Evidence sent" on every answer and in the Requests detail.
3. **One fixed answer header everywhere.**
   - Why: the Chat answer has no answer time. The Explain card gives data age only in the model's own prose ("Insight context is 4 minutes old"). Today's data-quality badge (STALE, CONFLICT, NON_LIVE with reasons) has no place in the design.
   - Change:
     - every answer shows: model · LOCAL/CLOUD · machine · answered HH:MM · evidence as of HH:MM (computed) · data quality with reasons · attempt path with failure types;
     - the same line appears in Requests, in any Copy, and in Run history. Run history records local runs only today (`History.tsx:102`), so add a Where column or say "local runs only".
4. **Make streaming accessible.**
   - Why: `role=log aria-live=polite` wraps the whole conversation (`Chat.tsx:156`), so a screen reader announces every token chunk. The canvas specifies nothing and shows no Stop button.
   - Change:
     - set `aria-busy` on the message while it streams;
     - announce once at the end: "Answer complete · qwen3:14b · local · 3.2 s";
     - Esc and a visible Stop end the stream, and focus stays in the composer.
5. **MIA must serve the phone page.**
   - Why: AIAD binds to 127.0.0.1, and `T-381:252` expects port 3100 to be closed on the LAN. MIA's `aiadBaseFor` (`lib/aiad.js`) sends a phone to `http://<lan-host>:3100`, which refuses the connection. The canvas page can never render, and §10 has no ticket for it.
   - Change: add a ticket in MIA's Athena client to render "AIAD runs on the desk PC only" for LAN hosts. The page shows no provider state.
6. **Rebuild the teaching for AIAD.**
   - Why: the Teaching glossary is the desk's: trade R, stop and trail, alert tiers, stop-limit entry. The review card says "+2.0 R net" (the T-389 review corrected it to +1.90 R). Its "daily budget … counting realised loss and open risk" is the basis T-400 review M1 rejects. The §5 terms are missing.
   - Change: build the glossary from local vs cloud, provider order, evidence sent, format checks vs verification, evidence level, retrieval relevance and data quality, with AIAD's own examples.
7. **Nothing dropped.**
   - Ask about the desk loses the Live / Replay (test) switch and the session date (`TradeDesk.tsx:132`). Replay must stay labelled TEST.
   - Models and routing loses:
     - the admission table per context size;
     - the read-only routing explorer;
     - the Applications registry;
     - RAM and CPU;
     - the warnings;
     - the Ollama-on-Windows note;
     - the trust pass % and the reviewed count.
   - The old `?tab=knowledge&symbol=`, `?tab=market&idea=` / `&decision=` and `?mode=replay` links used by MIA must keep working.
8. **Honest GPU and load state.**
   - Why: "No model loaded: the first request loads the routed model" gives no wait time. The strip does not name the machine. A local shadow run (`runner.py:346-371`) uses the GPU unseen.
   - Change:
     - the strip shows machine, GPU and resident model ("kept loaded in session", `warm.py:45-53`);
     - when no model is loaded: "loading qwen3:14b · last cold load N s (measured)", or UNAVAILABLE when there is no measurement;
     - a "local shadow running" chip while a shadow run is active.

## 3. Should-fix

- "42 validated runs" breaks the canvas's own "Never: validated" rule and fails T-404.2's grep. Use "format-checked runs" and keep the pass %.
- Trade analytics reads MIA's **paper** trades (`Market.tsx:276`), not your fills. The premise of Q5 ("duplicates Personal trades") is wrong. Label it "paper (SHADOW) trades", and replace "pts" expectancy (it mixes instruments) with R.
- Repository Apply writes to attached repositories, including `mia/config` (MASTER-LEDGER X-001). Disable it during the 08:30–15:45 freeze. For Q4, move it out.
- Explain and Ask are stored in Requests for the retention window. Say so. "Not stored" applies to Chat only.
- The "Preview: cloud opted in" pill is a prototype control. The build shows the state read-only and never offers a switch.
- The hidden-tab pause must also cover Admission (15 s) and Storage (60 s), as well as status (10 s) and Requests (15 s).
- The "Kite 3 s" age should count up between polls.
- On the 20 Oct holiday, the desk should read "latest session Mon 19 Oct".
- `package.json` still runs `127.0.0.1:3000`, but the service uses 3100.
- `.why` min-height is 22 px, below the 24 px WCAG 2.2 minimum.

## 4. Domain and accessibility errors

- "local first" stated as a fact: `cli_agents.py:42` honours any order.
- The States lane "ESCALATED: local failed or timed out" leaves out cloud-before-local and admission refusal (`runner.py:122,138-140`).
- The Teaching glossary's 1R entry uses the rejected open-risk basis (T-400 review M1). "+2.0 R net" should be +1.90 R (T-389 review).
- VRAM "/16 GB" is typed in, while `MONDAY_RUNBOOK.md:13` says "RTX 5070 Ti 12 GB target". Read the total from the GPU and never hard-code it.
- Contrast, computed from `tokens.json`:

  | Pair | Dark | Light | Result |
  |---|---|---|---|
  | LOCAL tag | 8.35:1 | 5.56:1 | pass |
  | CLOUD tag | 7.83:1 | 5.29:1 | pass |
  | textDim on s3 | 5.01:1 | 4.57:1 | light is marginal |
  | `.why` border | 1.75:1 | – | acceptable only because its text label carries it |

- Colour is not the only signal: LOCAL and CLOUD are printed as words.

## 5. Keep

- "Answered by <model> · LOCAL/CLOUD" and the attempt path.
- Format checks described as "not a factual verification".
- Chat stays local only.
- "Nothing here is a recommendation".
- Win rate shown only beside its n and break-even.
- VRAM admission refusals with numbers; the backend-down state with its start command; MIA unaffected (R-069).
- The loopback binding and the proxy allowlist.
- The grouped navigation.
- One design system with dark as the default.
