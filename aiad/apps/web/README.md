# AIAD web workspace

Next.js client for the AIAD backend. Three tabs:

- **Chat**: talk to a local model, streamed as it is generated, with a working **Stop**. The backend router picks the model and checks that the hardware can run it safely. Local only; messages are not stored (only token and speed numbers are recorded, never prompts or replies).
- **Repository**: pick an attached project, describe a bug, and get a checked diff back from the local model. The diff is **never applied**; your tests are **not run** in this path. Attach a repository from a terminal with `ai-router attach PATH` (the UI cannot choose folders, by design).
- **Overview**: hardware, installed models, the routing explorer, and measured per-category trust.

It makes **no** routing, admission, privacy or credential decisions: those live in the backend. One expensive local inference runs at a time; a second request is told the model is busy.

## How it is wired

```
Browser  ->  Next.js server (127.0.0.1:3100)  ->  AIAD backend (127.0.0.1:8766)
              /api/aiad/<endpoint> proxy            X-AIAD-Token required
              reads the token from a file
```

The browser never receives the session token. The proxy only forwards an allowlist: read-only `GET` endpoints (`status`, `evidence`, `trust`, `route`, `hardware`, `models`, `health`, `projects`) and two streaming `POST` endpoints (`chat`, `propose`). `POST` requires a same-origin `Origin` header and JSON, bodies are capped at 64 KB, cross-site requests and non-loopback hosts are refused, errors are generic, and a browser abort (Stop) is forwarded to the backend, which closes the model request.

## Run it (two terminals, from the repository root)

Backend (writes a fresh session token to the AIAD data directory and does not print it):

```bash
.venv/Scripts/ai-router serve --port 8766
```

UI:

```bash
cd apps/web && npm install --ignore-scripts && npm run dev
```

Open http://127.0.0.1:3100.

If the backend uses a non-default data directory (`AIAD_DATA_DIR`), point the UI at its token file, and use `AIAD_API_URL` for a non-default backend port:

```bash
AIAD_TOKEN_FILE=/path/to/session_token AIAD_API_URL=http://127.0.0.1:8766 npm run dev
```

## Notes

- Dependencies are pinned (`next` and `react` exactly; lockfile committed). Install with `--ignore-scripts` so no package runs install-time code.
- `agentRules: false` in `next.config.ts` stops Next.js generating `AGENTS.md`/`CLAUDE.md` into the repository; agent instruction files are governance-controlled.
- Codex's earlier `apps/workspace` is a separate Python preview of the repository index (default port 8765). It is not replaced by this app; wiring the repository explorer into this UI is queued in `docs/handoffs/CODEX_HANDOFF_002.md`.
