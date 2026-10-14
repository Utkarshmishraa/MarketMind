# Transformation implementation ledger

One row per task. Design and evidence: [`README.md`](README.md). Status values: PROPOSED → APPROVED → IN PROGRESS →
IN REVIEW (commit + test evidence) → DONE (owner acceptance on the running host). Board rows in `docs/BOARD.md` remain
the ticket of record once the owner approves them.

| Task | Owner | Files affected | Decision | Test evidence | Status | Remaining risks | Next action |
|---|---|---|---|---|---|---|---|
| A-00 Stage A audit + Stage B draft | Claude | `docs/transformation/*` | ADR-C1..C8 approved by owner 15 Oct | Read-only audit; key defects spot-checked in code (503 mapping, 2026-only calendar, no-op retry) | DONE (owner approval 15 Oct) | Findings marked [I] are untested | Work C-05, C-01 |
| C-01 (T-759) Linux Docker runner, SHA-tagged images, data-dir ownership | Claude | `deploy/docker/run-docker.sh`, `compose.yaml`, `tests/ops/test_docker_linux_runner.py`, `docs/DOCKER-LOCAL.md` | ADR-C1, C3 | 7 runner + 22 compose tests pass; Linux precheck ops PASSED; WSL drill: up A, up B, rollback to A, all 6 containers healthy each time | IN REVIEW | Each deploy keeps ~4 GB of images (prune in C-07); arm64 unverified (C-03) | Owner acceptance; repeat on the Oracle VM |
| C-02 (T-760, f1769825) Per-host Kite redirect; client cache mount fix | Claude | `deploy/docker/compose.yaml`, `run-docker.sh`, `Run-Docker.ps1`, `tests/ops/*docker*`, `docs/DOCKER-LOCAL.md` | ADR-C4 | ops tests + precheck ops PASSED; Docker drill showed URL in Settings and a writable cache | IN REVIEW | Laptop must save its URL once (`-KiteRedirectUrl`) before its next Docker login | Owner registers the VM URL in Kite at cutover |
| C-03 (T-761) arm64 image build check | Claude | build scripts only | ADR-C3 | — | TODO | numba/llvmlite, duckdb, curl_cffi wheels for aarch64 cp310 | Board ticket |
| C-04 (T-762) Scheduler for Docker mode (batches, ban list, recorder, pre-open) | Claude | `deploy/systemd/*` (new docker-run units), `mia/batch_scheduler`, `compose.yaml` | ADR-C1 | — | TODO | Batch CPU load on 2 OCPU | Board ticket |
| C-05 (T-763, 6a79873a) Kite session-expiry propagation | Claude | `mia/insight_data/api.py`, `replay_lab/kite_session.py`, `orchestrator/candles.py`, `signal_engine/service.py`, athena `chart_history_service.py` + tests | One shared rule (market_contracts/kite_session.py); Insight mapping unchanged | 6 new tests + parity pass; Linux precheck python + ops PASSED (45986329) | IN REVIEW | Callers relying on 503 semantics | Board ticket |
| C-06 (T-764) Backup + restore drill for Docker data root | Claude | `scripts/` (reuse `runtime_state.py`, `state_transfer.py`) | ADR-C7 | — | TODO | Restore never rehearsed on Docker data | Board ticket |
| C-07 (T-765) Docker-aware watchdog + `df` disk guard + image pruning beyond current/previous | Claude | `scripts/watchdog.sh`, `scripts/disk_guard.py`, `deploy/ops.conf`, `deploy/docker/run-docker.sh` | ops | — | TODO | Alert channel (Telegram stays OFF); images grow ~4 GB per deploy | Board ticket |
| C-08 (T-766) 2027 holiday calendar + coverage warning | Claude | `mia/config/market_calendar.json`, `mia/market_schedule.py` + test | D-003, D-004 | — | TODO | NSE 2027 circular may not be published yet | Check NSE |
| C-09 (T-767) Laptop archive receiver, disk budget, external-disk export | Claude | new `scripts/` receiver + tests | ADR-C7 | — | TODO | Laptop disk filled at 400 GB (owner, 15 Oct) | Board ticket |
| C-10 (T-768) Local AI GPU-only loading | Claude | `aiad/` model loading | ADR-C8 | — | TODO | RAM reached 90 %+ | Board ticket |
