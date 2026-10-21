# AIAD — Local-first intelligence orchestrator

Architecture review package, 3 October 2026. No application runtime has been implemented.

The project is standalone at `D:\Projects\AIAD`; the MIA server and Market Inteli Assist remain consumers of its future intelligence API.

Start with [the architecture report](docs/ARCHITECTURE_REPORT.md), [Server reuse audit](docs/audits/SERVER_REUSE_AUDIT.md), [contracts](docs/CORE_CONTRACTS.md), [threat model](docs/THREAT_MODEL.md), [initial board](docs/INITIAL_BOARD.md), and [Qwen onboarding](docs/QWEN_ONBOARDING.md).

The supplied specification is preserved in [MASTER_BUILD_SPECIFICATION.md](docs/MASTER_BUILD_SPECIFICATION.md). It remains authoritative; proposals here do not relax its constraints.

Review status: Codex proposal and implementation assessment prepared. Claude architecture review, Claude approval of Qwen onboarding, and user architecture acceptance are pending. No Claude or Qwen work is claimed.

Initial repository discovery found an empty directory inheriting the parent `D:/Projects` Git repository. AIAD now has its own checkout with origin `https://github.com/Utkarshmishraa/AIAD.git`, based on the existing `develop` branch. The parent repository configuration was left unchanged. The architecture package is the initial AIAD contribution; implementation remains pending review.

## Running the local sample

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"
ai-router doctor      # hardware + Ollama + installed models (read-only)
ai-router health      # bounded JSON-validated trial on a local Qwen; records an observation
ai-router local "Write is_palindrome(s) in Python"   # planner -> local model, no cloud
ai-router evidence    # recorded observations per model/category (sample sizes only)
```

Nothing here calls a cloud provider, downloads a model, or unloads a model. Requests to a model that is
already resident (for example, loaded by another application) can make Ollama reload it with different
placement; the run reports that when observed.

## Quick start: chat with a local model from the browser

Prerequisites: Ollama running with at least one model (for example `qwen3:8b`), Python 3.11+, Node 20+.

```bash
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"
cd apps/web && npm install --ignore-scripts && cd ../..
powershell -File scripts/start-aiad.ps1
```

This starts the backend and the web UI and opens http://127.0.0.1:3100. Stop everything with `powershell -File scripts/stop-aiad.ps1`.

- **Chat**: talk to a local model (Qwen3 8B is preselected; Auto lets the router choose). Streams as it generates; Stop works. Local only, messages are not stored.
- **Repository**: attach a repo with `ai-router attach PATH`, describe a bug, review the proposed diff, and optionally Apply it (hash-checked, never committed).
- **History**: every local run with its model, speed and result (no prompts or replies).
- **Overview**: hardware, models, routing explorer and measured trust.
