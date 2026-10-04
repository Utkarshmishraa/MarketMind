# WSL resume / UI verification — 3 October 2026

Reviewer: Codex. Result: **APPROVED WITH NOTES for scoped test/tracker fixes; UI integration remains BLOCKED by Windows-to-WSL API access.** This is author verification, not Claude peer sign-off or financial release validation.

## Checkout and concurrency

- Ubuntu-22.04 WSL2 is running. Source is the existing NTFS checkout at `/mnt/d/Projects/Market Inteli Assist`; branch `enable-notification`.
- Windows and WSL initially agreed on `40a82b61a3eb6c5964de6c001dac53f93026678c`. Claude committed `e8ea4ef` during this verification, covering ten runtime/WSL files. Those changes were left untouched.
- Frontend service runs its build copy from `/home/utkarsh/mia-client-build`; it is not a new Git checkout. Installed source AppShell matched repository AppShell when checked.
- WSL Git CRLF reporting differs from Windows. A command-local `-c core.autocrlf=true` made tracked dirty paths comparable; no Git configuration was persistently changed.
- Codex changed only its development-board test, canonical shared tracker, research note and this verification note. Existing generated `athena/app/client/test-results/.last-run.json` was not edited or reverted by Codex.

## Verification evidence

| Check | Result / scope |
|---|---|
| WSL native frontend `npm test -- --run` | 65 tests passed, 13 files; executed in `/home/utkarsh/mia-client-build` before e8ea4ef; that commit did not change frontend source |
| `/opt/mia-venv/bin/python -m pytest tests/test_development_workspace.py -q -p no:cacheprovider --disable-warnings --tb=short` | Initial 1-pass/1-fail: installed Starlette did not support TestClient `client=` argument. Test-only ASGI peer simulation added; final 3 passed, 2 deprecation warnings, 1.80s |
| Development-board security | Local allowed; remote denied even with forged forwarded header; production/disabled denied; POST denied. Production access policy unchanged |
| Canonical board task | T-049 now has the missing table scope cell; actual tracker regression confirms task, owner and scope are parsed |
| WSL service liveness | mia-client, mia-athena and mia-orchestrator active when checked; earlier tracker check active |
| WSL HTTP | `/development` on 3000 and `/development/board` on 8000 each HTTP 200, repeated after migration commit |
| Windows app browser | `http://127.0.0.1:3000/development` connection refused; no successful localhost integration claim |
| Browser via verified WSL IP | `http://172.27.97.47:3000/development` shell rendered, then explicit unavailable-board message; `/batches` shell rendered. Backend read models were not accessible from this browser path |
| Viewport | Both inspected page shells at 1280×720: document height 720 and width 1280. This is limited desktop shell verification, not all-page/mobile acceptance |
| Original layout reference | SHA-256 `f648fdf206ca79c5fb878731797c4bd1f03463e3f9ab33cf446a5120a584fd36` matches `evidence/ui/2026-10-02/manifest.json` |

No production build, deploy, service restart, broker call, Telegram delivery, firewall change or bind-address change was performed by Codex in this resumed batch. No performance percentile or strategy-accuracy conclusion follows from these checks.

## Findings / next ownership

1. **F-009, migration/API access:** WSL-local HTTP succeeds while Windows localhost fails. Direct WSL-IP frontend access cannot reach loopback-only APIs through the existing host-derived browser URL. Claude must verify the intended Windows/WSL access path before end-to-end UI acceptance. Do not solve this by exposing credentials or indiscriminately binding APIs publicly. Development board is intentionally local-only.
2. **F-010, deployment consistency:** Installed client WorkingDirectory is `/home/utkarsh/mia-client-build`, while source `wsl/units/mia-client.service` specifies `/root/mia-client-build`; installed and source npm paths also differ. Determine whether setup intentionally substitutes paths, then document/install consistently. Python is 3.10 in `/opt/mia-venv`; WSL README still describes 3.11+ and `.venv-wsl`.
3. **F-010, process-local jobs/state:** Athena and Orchestrator installed commands use two workers. News/RAG/capture status includes process-local workers/state. Audit singleton job ownership and cross-worker reporting before assuming duplicate runs or healthy scheduling; no duplication measurement was made here.
4. **F-011, shared tracker:** T-049 was silently skipped due to a malformed Markdown row. Scope cell and regression fixed; Claude should review the test and board output.
5. **UI follow-up:** `/batches` initially labels empty reports `NO_RECORDED_REPORTS` before fetch completion, and the unavailable development board retains its `Loading…` count label. Distinguish loading/unavailable/empty states in the next Codex UI batch. Do not infer absence of reports from a failed request.
6. **Browser regression follow-up:** Older `tests/e2e/new-pages.spec.ts` proxies/mocks and labels may no longer match direct API routing and new pages. Update in Codex's next UI batch once the intended WSL browser access is working; the 65 passing unit tests are not a replacement for this check.

## Concrete Claude handoff

Read AGENTS.md, SKILL.md, docs/PROJECT_TRACKER.md and docs/COLLABORATION.md. Review F-009/F-010 and Codex's scoped T-046 test/tracker changes. Source stayed in the same checkout; do not create a worktree. Establish intended Windows-browser-to-WSL frontend/API access while retaining development-board local-only policy and broker secret isolation. Reconcile installed/source unit and documented venv paths. Audit two-worker background-job/state ownership with measurements. Record tested resolution and file claims in the shared tracker, then hand browser verification back to Codex. Preserve trading gates and Insight source. Research T-052–T-055 is user review only; no model implementation authorised.
