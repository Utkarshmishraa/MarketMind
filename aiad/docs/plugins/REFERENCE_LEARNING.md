# Learning from Liquide reference alerts (AIAD side)

Status: IMPLEMENTED (ledger, daily comparison, archive, CLI, API). Decisions taken by Claude as project architect on 3 October 2026, per the owner's instruction to decide in cases like these.

## What MIA already does (kept exactly as it is)

MIA's alert logic was shaped from Liquide's notifications. That work is parameter fitting and rule design, not a trained neural model: the transcribed references live in `replay_lab/reference_alerts.json`, `replay_lab/staged_replay.py --calibrate` refits the staged-alert parameters, and the analyses are in MIA's `docs/`. **AIAD does not touch any of it.** No AIAD code writes to MIA, changes its parameters, or sits in front of its alerts.

## Decisions

1. **"Trained daily" means evidence that accumulates daily, not an automatic model update.** Each day AIAD records the reference alerts it has, compares them with what MIA produced, and stores the report. Over time this builds a measured picture (coverage, agreement, early or late) with honest sample sizes. A person decides whether any MIA parameter should change. An automatic loop that rewrites a trading system's thresholds from a handful of alerts a day would be unsafe and statistically meaningless.
2. **No model fine-tuning for now.** The data is a few alerts per day, and the machine has a 6 GB GPU. A fine-tune would memorise noise and could not be validated. When there is enough accumulated evidence (below), the useful next step is a calibration report that proposes parameter changes for a person to take to MIA, not a retrained model.
3. **Deterministic comparison, no model in the loop.** The numbers come from code (`aiad/reference/compare.py`). A model may later describe a report; it may not produce its figures.
4. **The reference is not ground truth.** Every report says so. "Reference only" means the reference alerted and MIA had no matching idea in the data pulled, which is a prompt to look, not a verdict.
5. **Failures are recorded, not thrown.** No reference alerts, MIA down or returning a bad shape, a malformed file, a missing drive: each ends as a stored status (`NO_REFERENCE`, `MIA_UNAVAILABLE`, counted `unreadable`) and a non-crashing exit.

## How it works

| Piece | Where | Notes |
| --- | --- | --- |
| Ledger | `aiad/reference/ledger.py`, table `reference_alerts` | one row per distinct alert (content hash, so repeats are ignored); symbol and event normalised; credential-like content refused; times without a UTC offset are dropped |
| Intake | `ai-router reference add`, `import`, `inbox`; `POST /v1/reference/alerts` | `import` reads MIA's `reference_alerts.json` shape directly |
| Screenshots | `ai-router reference inbox <folder>` | hashed, archived if a drive is configured, kept as `PENDING_TRANSCRIPTION` and never used in a comparison until transcribed |
| Comparison | `aiad/reference/compare.py` | per symbol: `MATCHED` (with outcome agree/disagree/not comparable and minutes early or late when both times are known), `REFERENCE_ONLY`, `MIA_ONLY`; sessions use India time |
| Daily job | `ai-router reference daily`, `scripts/run-daily-reference.ps1`, `POST /v1/reference/daily` | pulls MIA's ideas read-only; stores a report; re-running the same day replaces, not doubles |
| Cumulative view | `GET /v1/reference/status`, `ai-router reference status` | totals from the latest report of each session, with a reliability label |

## Storage

The database holds all facts and stays small (kilobytes per day). Only screenshots are bulky (a few hundred KB each), so even years of daily screenshots fit in a few GB on the normal drive. A large drive is optional: set `AIAD_ARCHIVE_DIR` (for example `F:\AIAD-archive`) and screenshots are copied there with their hash verified. If the drive is unplugged or full, AIAD keeps working and records the screenshot without an archived copy.

Note: at the time of writing, no 1.5 TB drive was visible to Windows (drives seen: C, D, E; E is about 300 GB in total). Plug it in and tell AIAD the path when it is needed. Nothing needs it today.

## Known limits

- **Screenshots cannot be read automatically yet.** The installed models are text-only. Until a local vision model is added (a download and a VRAM question for the owner), screenshots wait as `PENDING_TRANSCRIPTION` and someone enters the alert with `reference add` or an import file.
- **Past days depend on MIA's stored ideas.** MIA's live idea list has no date filter and keeps only the newest ones (ticket MIA-T-103), so a past day may show every alert as reference-only.
- **No times, no early/late.** Reference alerts without a UTC-offset time cannot be placed before or after MIA's (ticket MIA-T-106).
- **Small samples.** The report labels fewer than 10 alerts "insufficient", under 30 "low", under 100 "moderate". Treat anything below "moderate" as a lead, not a finding.

## Later (needs enough evidence, then an owner decision)

A calibration report that, given at least a "moderate" sample, shows which of MIA's staged-alert parameters correlate with the misses, written as proposals for MIA's own `--calibrate` workflow. Not built; it would be advisory only.
