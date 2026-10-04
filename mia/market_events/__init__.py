"""Scheduled market event calendar (T-012).

Downloads corporate results / board meetings (NSE), the F&O ban list (NSE archives), RBI MPC dates
(reviewed data) and Kite-listed expiries into JSON files with `known_at` timestamps, and answers as-of
queries through :func:`market_events.store.events_between`. Context only: nothing here approves trades.
"""
from market_events.store import EventStore, events_between, load_config  # noqa: F401
