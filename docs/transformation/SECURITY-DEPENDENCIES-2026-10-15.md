# Dependency vulnerability scan — 15 Oct 2026 (master prompt Part 10)

Scanned what production installs, not the WSL test environment: `mia/requirements/runtime.lock.txt` and
`signal-engine.optional.txt` (the python-api and signal-engine images) with **pip-audit 2.10.1**, the client lockfiles
with **npm audit** (npm 10.8.2). The AIAD web app's lockfile has no advisories. Usage was checked inside the
production image (`pip show` Required-by) and by searching every `.py` file for imports.

## Python (runtime.lock.txt: 117 pinned packages, 7 with advisories)

| Package | Advisory | Exposure here | Action |
|---|---|---|---|
| lxml 5.4.0 | PYSEC-2026-87: default parser resolves entities, untrusted XML can read local files | **Unused**: only pulled in by trafilatura/htmldate/jusText, which nothing imports | **Removed** (T-821) |
| lxml-html-clean 0.4.4 | PYSEC-2026-2614: `javascript:` URLs in `xlink:href` not stripped | Unused | **Removed** (T-821) |
| diskcache 5.6.3 | PYSEC-2026-2447: pickle deserialisation by anyone who can write the cache dir | Unused | **Removed** (T-821) |
| starlette 0.37.2 (FastAPI 0.111.0) | 7 advisories: Host / path not validated when `request.url` is rebuilt; multipart and urlencoded form size limits; Windows StaticFiles UNC; HTTPEndpoint method lookup | Every Python service; services sit on the private Compose network behind the client, single user, but the host / path checks matter for the loopback and service-name guards | **T-823**: FastAPI + Starlette upgrade (>= 1.3.1 for all seven) behind the full release gate |
| autobahn 19.11.2 | PYSEC-2020-25 (redirect header injection), PYSEC-2026-4027 (permessage-deflate size check before inflation) | Pinned by `kiteconnect` 5.2.2 (KiteTicker); connects only to Kite's WebSocket | Accepted for now (a Kite-only peer); revisit when kiteconnect relaxes the pin |
| Twisted 26.4.0 | CVE-2026-106454 in `twisted.mail.imap4` | MarketMind never imports the IMAP module | Not applicable |
| pytest 8.3.2 | PYSEC-2026-1845: predictable `/tmp/pytest-of-{user}` (local users) | Test tool shipped in the runtime lock; only used when tests run | Accepted; move test tools out of the runtime image (T-823 note) |

**Pruned (T-821, commit 71e8ea25):** 23 packages that nothing imports and nothing else requires: aiosqlite,
APScheduler, babel, blinker, courlan, dateparser, diskcache, feedparser (+ feedparser-sgmllib), greenlet, htmldate,
jusText, lxml, lxml_html_clean, RapidFuzz, regex, SQLAlchemy, sqlmodel, structlog, tenacity, tld, trafilatura, tzlocal.
Verified by importing every non-test module (385) inside the rebuilt python-api and signal-engine images: 0 failures;
all eight containers healthy after the deploy (15 Oct ~22:50 IST).

## Client (mia/athena/app/client package-lock: 11 advisories)

| Package | Severity | Ships to production? | Action |
|---|---|---|---|
| next 14.2.5 | critical (cache poisoning; image-optimisation DoS) | yes | **T-822**: next 14.2.35 (patch level, same 14.2 line) |
| xlsx 0.18.5 | high (prototype pollution, ReDoS) | yes, browser-side parse of the holdings file the owner uploads | **T-822**: SheetJS 0.20.x from the vendor's own registry (npm has no fixed release) or a CSV-only import |
| postcss, nanoid, source-map-js | high | build-time / transitive | fixed by the next and audit-fix updates in T-822 |
| vitest, vite, esbuild, tinypool, @vitest/mocker, vite-node | critical / high / moderate | **no**: test tooling only | T-822 (separate step: vitest 4 is a major upgrade) |

## Re-run
`scratchpad` scripts were throwaway; the commands are: `npm audit --package-lock-only --json` in each client folder, and
`pip-audit -r mia/requirements/runtime.lock.txt --no-deps --disable-pip` (pip-audit installed in a throwaway venv,
never into the app images). Recommended monthly and before each promotion to main.
