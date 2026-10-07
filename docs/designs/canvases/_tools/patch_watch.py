from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\trade_tracker\personal_trades.py")
t = p.read_text(encoding="utf-8")


def rep(old, new):
    global t
    assert t.count(old) == 1, old[:80]
    t = t.replace(old, new)


rep('''               "USER_STOP_MOVED")''', '''               "USER_STOP_MOVED", "WATCH_LOST")''')
rep('''               "POSITION_ADDED": "INFO", "USER_STOP_MOVED": "INFO"}''',
    '''               "POSITION_ADDED": "INFO", "USER_STOP_MOVED": "INFO", "WATCH_LOST": "ACTION"}''')
rep('''                except Exception as exc:  # fail-safe: nothing closes, nothing is emitted
                    self.state.update(last_sync_at=_iso(now), last_sync_status="DEGRADED", last_error=str(exc)[:300])
                    log.warning("personal_positions_unavailable error=%s", type(exc).__name__)
                    return dict(self.state)''', '''                except Exception as exc:  # fail-safe: nothing closes; only the WATCH_LOST fact below
                    first = self.state.get("last_sync_status") != "DEGRADED"
                    self.state.update(last_sync_at=_iso(now), last_sync_status="DEGRADED", last_error=str(exc)[:300])
                    log.warning("personal_positions_unavailable error=%s", type(exc).__name__)
                    if first:
                        self._watch_lost(now, exc)
                    await self.deliver_pending()
                    return dict(self.state)''')
rep('''    def _position_added(self, pos: dict, old_qty: float, old_avg: float | None, now: datetime) -> None:''',
    '''    def _watch_lost(self, now: datetime, exc: Exception) -> None:
        """Review should-fix 12: the positions read failed (for example the Kite session is invalid) while positions
        are open: money at risk with no watcher. ONE action event per outage; nothing is closed or invented."""
        with self.repo.connect() as conn:
            held = len(self._open_rows(conn))
        if not held:
            return
        pseudo = {"id": f"DAY-{now.astimezone(IST).date().isoformat()}", "tradingsymbol": "ACCOUNT", "exchange": "ALL",
                  "kind": None, "levels": {}}
        reason = "Kite session not valid" if "SESSION" in str(exc).upper() or "T-207" in str(exc) else "positions unreadable"
        with self.repo.connect() as conn:
            self._emit(conn, pseudo, "WATCH_LOST", _iso(now) or "", None, now,
                       f"Your {held} open position{'s are' if held != 1 else ' is'} NOT being watched: {reason} "
                       f"(Athena positions read failed). Stops, targets and the daily budget cannot be checked until it "
                       f"recovers. Information only; nothing is closed and no order is placed.")

    def _position_added(self, pos: dict, old_qty: float, old_avg: float | None, now: datetime) -> None:''')
p.write_text(t, encoding="utf-8", newline="\n")
print("ok")
