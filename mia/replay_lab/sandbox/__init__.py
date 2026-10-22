"""Test a day (T-1383): the sandbox that runs one recorded session through the app at speed.

``day_snapshot`` (T-1386) freezes the session's LIVE record into ``live_sessions/<d>/live_day.sqlite3`` + ``manifest.json``;
``guard`` (T-1387) is the audit-hook fence a sandbox run installs before it touches anything. The sandbox reads only a
day snapshot and the recorded bars / quote tape, never the live stores, Kite or the network; it places no orders."""
