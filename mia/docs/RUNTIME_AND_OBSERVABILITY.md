# Runtime and observability decision — 2 October 2026

## Runtime recommendation

Keep the current independently runnable applications under one managed launcher. Do not combine AI/research, live decision processing, trade monitoring and Telegram networking into one process. Modularity alone would permit independent unit tests in one process, but it would not isolate a stalled AI job or failed network delivery from trade monitoring. No separate logging runtime is needed: Orchestrator hosts the Operations collector.

| Application | Port | Owner |
|---|---|---|
| web client | 3000 | Shared UI; existing Next production server |
| Server API | 8000 | Research, AI, portfolio and informational news |
| Project Insight | 4173 | Existing independent workspace; source unchanged |
| Orchestrator | 8001 | Decisions, charts, replay, central operational records and performance batch |
| Trade Tracker | 8002 | Monitor accepted purchased-option setups |
| Notification Service | 8003 | Durable Telegram inbox and delivery |

These are five logical applications, with the server's UI/API requiring two listeners. Windows venv Python executables can show a parent and a child; the child owns the listener. That is not two instances of the application. The stop launcher now verifies matching children as well as the recorded parent. Existing worktrees are neither used nor deleted.

The full launcher has been exercised successfully. It reuses healthy services and starts Tracker/Notifier independently. Telegram delivery defaults to disabled; `-NotificationDelivery` is an explicit startup choice and credentials must be configured. Reusing an already-running Notifier does not change its startup environment: its `/api/telegram/status` reports the actual delivery setting.

## Central logging

`market_observability` is the shared transport and ASGI request policy. Orchestrator owns the SQLite operational tables. The server's old rotating file logger, formatters and duplicate request middleware were replaced; the event API facade remains for call-site compatibility. The unused browser fetch monkey patch and duplicate console request logging were removed. Tracker and Notifier use the same transport. Insight is unchanged; its own internal diagnostics are not rewritten.

Records contain UTC timestamp, service, request/correlation identifier, endpoint, method, status, bytes and full response duration. Selected trade/event endpoints can capture bounded sanitized JSON (4 KB); auth, portfolio, research and arbitrary bodies are metadata only. URL query strings, authorization/cookie headers and raw exception/format arguments are not captured. Instrument tokens are public contract identity and are distinct from access tokens. Queues are bounded; overflow counts are exposed. Telemetry is best-effort during a collector outage and must never replace durable trading evidence.

Native process startup stdout/stderr remains as minimal crash diagnostics for Node/Uvicorn/Insight. It is not another business logging pipeline. Existing historical log files are not destructively erased.

Stored operational events and reports have 14-day retention. `GET /api/operations/events` returns at most 100 recent records. `GET /api/operations/summary` calculates observed p50/p95/p99 over at most 10,000 requests from the preceding hour; long-lived SSE connection durations are excluded. The batch runs every 60 seconds; `POST /api/operations/batch` runs it on demand. The Operations dashboard exposes these records and metrics.

Python runtime samples include PID, working set, CPU time, telemetry queue depth and drops. CPU percent is the difference between two samples relative to one CPU core and can exceed 100% for parallel work. UI and Insight memory/CPU are explicitly unmeasured; their HTTP reachability and probe latency are measured. Reachability is not broker authentication, feed freshness or strategy accuracy.

Example live point samples: Server about 179 MB, Orchestrator 133 MB, Tracker 65 MB, Notifier 62 MB. These are not controlled load benchmarks or evidence that one process is slower. The choice above is based on failure boundaries; retained measurements make later consolidation assessable.

## Chart context and trade alarm

Above contract panels, exact underlying context opens at 5m and 15m. Stock contracts show their NSE underlying plus NIFTY benchmark. Index roots use explicit mappings. Unknown roots do not get a guessed sector relationship. Trigger/invalidation lines are placed only on the matching underlying, never on an unrelated benchmark. Closed candles refresh every 60 seconds; separate quote lines poll every five seconds with provider status. This is polling, not a broker tick WebSocket, and no synthetic intrabar OHLC is generated.

Approved PAPER/ALERT entries use an SSE decision stream, with history polling for disconnect recovery. Audio requires clicking **Enable trade sound**. The repeated alarm and visible banner persist until acknowledgement. Acknowledged event IDs are saved locally and duplicates are ignored. WATCH, SHADOW and SIMULATED events cannot activate it. Browser sleep/background restrictions and audio output availability are outside this UI's control; the durable external notification pipeline remains separate.

## Remaining release gates

- Live option-chain/independent stock evidence, point-in-time membership history, calibrated signal strategy and validation report.
- Wire trusted derivatives-ban/event sources and settlement-aware exit deadlines into stock evidence. Planned cash risk uses `(entry premium - stop premium) × lot size × lots`; it is not a guarantee against gaps or slippage.
- Autonomous Tracker quote subscription, persistent account-wide risk statistics and outcome/slippage analysis.
- Immutable evidence chart image delivered with the entry event. Current charts do not substitute for that trigger-time image.
- Authorized real Telegram delivery test with configured credentials; fake transport tests are complete.

The new durable entry handoff and stock-specific hard gate are implemented and tested, but these missing inputs remain explicit live-entry blocks. Do not present operational regression tests as trading accuracy.
