"""Scheduled market event calendar (T-012).

Downloads corporate results / board meetings (NSE), the F&O ban list (NSE archives), RBI MPC dates (reviewed data),
Kite-listed expiries and scheduled macro releases into JSON files with `known_at` timestamps, and answers as-of
queries through :func:`market_events.service.events_between`. Context only: nothing here approves trades.

T-4131: one role per module (docs/ARCHITECTURE.md "Target map"): controllers ``cli`` and ``combined_oi`` (command
lines), services ``service``, ``mwpl_service`` and ``ban_retry`` (the rules), the repository ``repository`` (the
files), the DTOs ``dto`` (the shapes), the adapters ``sources`` and ``releases`` (NSE and the release calendars).
Guard: tests/ops/architecture/test_t4131_layers.py.
"""
