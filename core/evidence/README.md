# Evidence register

Evidence that Claude or Codex received or produced, kept so either agent can re-check a claim later.
Screenshots of the external reference app are kept locally and are git-ignored (`evidence/**/*.png|jpg`); this
index is versioned. Transcriptions and verification notes live next to the analysis that used them.

Rules: add one row per file (or batch) the day it arrives; never edit an image; record who received it, where it is
analysed, and a SHA-256 prefix. Evidence from the external app is for comparison only and is never shown or
forwarded as a recommendation.

## External reference app screenshots — received 2 Oct 2026 by Claude

Folder: `evidence/external_app/2026-10-02/`. Transcription: kept outside Git on the PC,
`local-data/reference/reference_alerts.json`, read through `MIA_REFERENCE_ALERTS` (T-3505: the repository is public).
Analysis:
`docs/SIGNAL_REVERSE_ENGINEERING.md` (batches 1–3).

| File | SHA-256 (16) | Content |
|---|---|---|
| batch1_01.png | 58ee58a26de7694c | MARKSANS: flash → short-term conversion, updated target ₹356 (30 Sep) |
| batch1_02.png | 613c6cf11c841bc1 | AZAD: target hit, +3.17 %, book profit at ₹3,112.6 (30 Sep) |
| batch1_03.png | a99ccb1fb446eb3f | MARKSANS conversion (same message as batch1_01, wider crop) |
| batch2_01.png | 76e5c95f5b54c3f2 | AXISBANK 27 OCT 1260 CE at ₹22.5, T 27.5/31/35, SL 16.2 |
| batch2_02.png | d2317d614afb8332 | Monthly report: 65 trades (22 index, 43 stock options), 32 profitable / 26 SL / 7 C2C, accuracy 55.17 % |
| batch2_03.png | 34278cbf33ee215c | INDHOTEL 740 CE watchlist 12:46; TMPV 27 OCT 290 CE activated ₹8.1 13:01 (T 9.8/11.2/13.5, SL 6.3); UNOMINDA 1200 CE watchlist 13:16; TVSMOTOR 4200 CE watchlist |
| batch2_04.png | bea656e4af2344fe | NIFTY 6 OCT 22700 CE above ₹212 (12:36), T 245/265/295, SL 160; activated ₹212 |
| batch2_05.png | 04a1b6fc262cb165 | SHRIRAMFIN 27 OCT 960 PE above ₹26, T 29/32/35, SL 21.2 |
| batch2_06.png | ebc840c31acaa5ec | NIFTY 22700 CE exit alert 10:35 (1 Oct); SHRIRAMFIN 960 PE watchlist 10:50; NIFTY trendline commentary |
| batch2_07.png | 2fe55f89f5f60296 | APLAPOLLO 27 OCT 2240 CE above ₹65.7 (10:07), T 72/77/83, SL 55; "wait for entry, use LIMIT" (10:08); NIFTY 22700 CE activated ₹210, SL 170 |
| batch2_08.png | d5ca8df1d2545499 | NIFTY intraday levels 09:30 (above 22,750 → 22,808/22,853/22,940; below 22,650 → 22,600/22,580/22,554); TMPV 290 CE watchlist 09:47; APLAPOLLO 2240 CE watchlist 10:03; NIFTY 22700 CE above ₹210 |
| batch3_01.png | f1235859e210b5f0 | GOODLUCK medium-term card: ₹515 (post 2:1 bonus), Capital Goods, Small Cap, ~19 %, trade of 9 Jul |
| batch3_02.png | 6f9cbd7afe3c8763 | MUFIN medium-term card: ₹133, Financial Services, Small Cap, ~11 % |
| batch3_03.png | c679dc891993cc51 | EIMCOELECO medium-term card: ₹2,166, Capital Goods, Small Cap, ~22.3 % |
| batch3_04.png | 9cb214ae783bf20b | MUFIN card (duplicate of batch3_02) |
| batch3_05.png | 92f6db8d8f4f99b3 | PITTIENG medium-term card: ₹1,127, Capital Goods, Small Cap, ~17.1 % |
| batch3_06.png | 10ed7cbfbe9aef01 | CAMS "hit the target on 05 Jun '25, 11:22 am": recco ₹3,680, target ₹4,247, +15.4 % |
| batch3_07.png | 3d5772698c4569da | LLOYDSENGG "hit stop loss on 06 Aug '26, 12:13 pm": recco ₹93.65, stop ₹92, −1.8 % |
| batch3_08.png | 50208ea3e4249576 | FINCABLES cost-to-cost exit: recco ₹1,430, exit ₹1,448.3, +1.3 % |
| batch3_09.png | 20ecdde5c8d17f34 | VIYASH cost-to-cost exit (Short Term): recco ₹268, exit ₹265.55, −0.9 % |

Not stored as images: the APLAPOLLO 27 OCT 2140 PE idea and its "T2 hit, move SL to ₹60" update (first batch,
transcribed in `reference_alerts.json` → `alerts`).

## Codex evidence — archived 2 October 2026

All eleven original attachments copied without alteration to `external_app/2026-10-02/codex/`.
Full hashes, original attachment IDs, duplicate identity, provenance and analysis-output hashes are in
`local-data/non-public/core/evidence/external_app/2026-10-02/codex/manifest.json` (kept on the PC, not in Git). Capture times remain unknown; visible recommendation dates are
not image-capture dates. These images remain locally retained and git-ignored; the manifest is versioned.
Analysis: `docs/LIQUIDE_EQUITY_REFERENCE_REVIEW.md`. C-2 is IN REVIEW pending peer verification.

| Evidence ID / file | SHA-256 (16) | Content |
|---|---|---|
| CX-20261002-01 / reference_01.png | dd18e1bd6142aa93 | BELRISE target/book profit |
| CX-20261002-02 / reference_02.png | f14a76c29932b7c6 | DEEPINDS exit |
| CX-20261002-03 / reference_03.png | 7bff5c614bebc114 | Ather partial / revised stop, UNOMINDA exit and equity idea notice |
| CX-20261002-04 / reference_04.png | 27eb18c2be2a43fb | PITTIENG / EIMCOELECO medium-term cards |
| CX-20261002-05 / reference_05.png | 89654af86758a7a0 | GOODLUCK / MUFIN medium-term cards |
| CX-20261002-06 / reference_06.png | cd47efcb508fb3c0 | EBGNG / MEESHO positional history |
| CX-20261002-07 / reference_07.png | cd47efcb508fb3c0 | Exact duplicate of CX-20261002-06; not another outcome |
| CX-20261002-08 / reference_08.png | 2ec4c29060aed7d1 | HARSHA / VENUSPIPES history |
| CX-20261002-09 / reference_09.png | ad71053dc62f714b | SANGHVIMOV history |
| CX-20261002-10 / reference_10.png | c510025b2351ea30 | SGMART history |
| CX-20261002-11 / reference_11.png | e612c4d7a1860697 | POLYPLEX partial profit |

Daily analysis and reviewed dataset construction are tracked separately as T-028/T-029. Archiving is not
automatic transcription, daily job execution or training approval. Earlier Claude originals are indexed above;
the two missing first-batch APLAPOLLO originals remain a documented gap.

## Generated evidence (not screenshots)

WSL resume verification: `reviews/2026-10-03-wsl-ui-verification.md` records the branch/checkpoint, concurrent Claude commit, 65 frontend tests, three scoped board tests, limited viewport checks and Windows/WSL connectivity findings. This is not peer sign-off or live financial validation. External research scope/limitations and user-review proposals: `docs/VIDEO_RESEARCH_REVIEW.md` (T-048, T-052–T-055).

| Evidence | Where | Owner |
|---|---|---|
| Replay validation and reference comparison | `replay_lab/reports/*.json` (git-ignored, regenerable) | Claude |
| Staged calibration and reference events | `local-data/reference/reference_alerts.json` (on the PC, outside Git, T-3505), `config/ideas.yaml → staged` | Claude |
| RAG retrieval benchmark, equity reference check | `docs/evaluation/*.json` | Codex |
| Kite history used for checks | `replay_lab/data/` (git-ignored, regenerable with the replay_lab tools) | Claude |

All-page QA and repair: `reviews/2026-10-03-playwright-pages.md` records desktop/mobile results, root causes, independent review, current remaining integration failures and local-only JSON/PNG evidence. Fixture success is distinct from real-provider availability and financial validation.
`nUI reference 3 Oct: ui/2026-10-03/manifest.json records the original dashboard-density screenshot and full SHA-256; local-only PNG. T-066 redesign, capture time unknown.
