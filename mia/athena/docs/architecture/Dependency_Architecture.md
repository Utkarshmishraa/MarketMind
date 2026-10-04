# Athena Dependency Architecture

## Goal

Dependencies are grouped by capability owners so the AI orchestrator remains thin and deterministic services stay authoritative for financial logic.

## Layer Ownership

1. AI Orchestrator Layer
- Libraries: `anthropic`, `instructor`, `pydantic`, `pydantic-settings`, `tenacity`
- Responsibilities: intent handling, structured LLM output, retries, typed settings
- Explicitly excluded: financial math, risk math, tax math

2. News Intelligence Layer (Module A)
- Libraries: `httpx`, `feedparser`, `trafilatura`, `beautifulsoup4`, `lxml`, `rapidfuzz`, `newspaper4k`, `readability-lxml`, `lingua-language-detector`
- Responsibilities: ingest, extract, normalize, dedupe, cluster

3. Finance Engine Layer (Module B)
- Libraries: `pandas`, `numpy`, `python-dateutil`, `polars`, `pandera`
- Responsibilities: deterministic allocation and forecast computation
- AI role: explanation only

4. Portfolio Engine Layer (Module C)
- Libraries: `kiteconnect`, `mcp`
- Responsibilities: read-only holdings/positions/funds ingestion
- Constraint: no execution scopes

5. Storage and Memory Layer
- Libraries: `sqlalchemy`, `sqlmodel`, `aiosqlite`, `chromadb`, `sentence-transformers`, `orjson`, `diskcache`
- Responsibilities: structured persistence, vectors, serialization, local cache

6. Infrastructure Layer
- Libraries: `apscheduler`, `blinker`, `structlog`, `rich`
- Responsibilities: scheduling, event signaling, observability, developer diagnostics

7. Testing Layer
- Libraries: `pytest`, `pytest-asyncio`, `pytest-mock`, `respx`, `factory-boy`, `faker`
- Responsibilities: contract, async route, and integration mocking support

## Tool Registry Recommendation

AI should invoke capabilities, not libraries. Define tool-level contracts such as:
- `summarize_news()`
- `analyze_stock()`
- `forecast_cashflow()`
- `recommend_salary_allocation()`
- `get_portfolio()`
- `get_bank_balances()`

The implementation behind each tool may change (for example storage engine swaps) without changing orchestrator behavior.

The registry is the boundary: AI reasons over capability names and DTOs, while service owners decide which libraries, caches, storage engines, and external APIs implement those capabilities.

## Implementation Policy

- Add dependencies only when a module has a concrete owner and test coverage.
- Keep deterministic engines as single source of truth for all financial numbers.
- Route all external IO through retry wrappers.
- Prefer local-first storage and embedding for privacy and cost control.
