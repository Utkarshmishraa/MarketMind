# Phase 0 — Security Audit

Date: 2026-08-03 · Status: Complete

This audit focuses on the current repository security posture without changing runtime
behavior. Findings are limited to issues visible in the working tree.

---

## 1. Findings

### S-01 — Tracked local secrets file

**Severity:** High

`app/ai/.env.local` was tracked in git and contained live broker credentials. That file
is intended for local-only secrets, so keeping it versioned risks accidental disclosure
and future propagation of sensitive values.

**Action taken:** the tracked file was removed from the repository and `.env.local` is
now ignored globally. The application already recreates or reads the file at runtime when
needed.

### S-02 — Local-only broker endpoints expose credential status to the UI

**Severity:** Medium

`app/ai/src/controllers/broker_controller.py` returns connection and diagnostics
information to the frontend, including a masked API key hint. This is acceptable for a
localhost-only desktop workflow, but it should remain bound to local trust boundaries and
must not be exposed through a public deployment without authentication.

### S-03 — Local trust boundary is implicit, not enforced

**Severity:** Medium

`app/ai/src/app_factory.py` allows only localhost CORS origins, but there is no
application-layer authentication guard on the API surface. The current design assumes the
service is not publicly reachable.

---

## 2. Positive controls preserved

- CORS is restricted to localhost origins.
- No cloud AI endpoints are present.
- Credential handling remains local to the machine and process environment.
- Sensitive token values are not logged by the Kite helper.

---

## 3. Follow-up recommendations

1. Keep `.env.local` untracked everywhere in the repo.
2. Preserve the localhost-only deployment assumption in documentation and startup
   scripts.
3. Add an explicit auth boundary before any future non-local deployment.

