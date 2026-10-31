# ai (once AIAD) — Local-first intelligence orchestrator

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

## Screens live in the web app (backend only)

AIAD is backend only (T-1225, owner 22 Oct 2026): models, news ingestion, knowledge/RAG and the AI JSON APIs. It serves
no web pages. Every AI screen (the AI board, News & knowledge) is a page of the web app (`core/web`) under `/ai`; in Docker the
`ai` service starts on demand with `scripts/mm.ps1 ai on`. A guard (`tests/ops/architecture`) fails if a web app or an
HTML route comes back here.
