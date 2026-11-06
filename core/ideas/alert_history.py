"""R-101 (user 6 Oct): an append-only history of EVERY alert the system generated in a day, for later study, and the
per-user daily alert cap preference shared by the phone and the PC.

Display and study state only: nothing here approves, sends, orders, suppresses or changes a trading value.

* ``alert_history``: one row per generated alert (all tiers: critical / action / info), keyed by the inbox event id and
  written with ``INSERT OR IGNORE`` (never updated or deleted). The rows are mirrored from the inbox with the same
  selection as the monitor's alerts feed and the same tiering (ideas/alert_budget.py, config/alerts.yaml), so an
  alert that was collapsed, capped or snoozed in the UI is still recorded. The mirror runs on every history read, every
  display report and every cap read, and can be re-run for any past date (the inbox keeps its rows).
* ``alert_history_marks``: append-only display facts reported by the dashboard (COLLAPSED / CAPPED / ACKED / SNOOZED),
  the first occurrence per alert and state. Acknowledge / snooze are read from ``alert_acks`` through the alert they
  name (T-3111: acks are stored by alert key, the row is keyed by the producer ref, so the old join found none: 0 acked
  while the service had 42). T-3111: the old SHOWN mark is gone: it meant a Desk model listed the row, even in a hidden
  tab, and nothing here can say a person saw an alert except a person pressing Seen (``acked``). Stored SHOWN rows stay.
* ``recorded_at`` is when this mirror copied the row, on the first read after the alert fired: never a delivery time.
  ``event_at`` is when the alert fired.
* ``ui_prefs``: append-only preference rows; the newest row of a preference wins. Holds ``alert_cap`` (null = no cap).
  CRITICAL alerts on taken trades are never capped (enforced by the dashboard and stated in every response); the alert
  budget's own load control (alerts.yaml tiers / grouping / flood) is unchanged.

All SQLite access goes through ``Repository.connect()`` (WAL + busy_timeout). Migrations are idempotent.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ideas import clock as clk
from ideas.ideas.series import IST
from ideas.alerts.model import RANK
from ideas.sqlite_rows import rows_at_once

ALERTS_CONFIG = Path(__file__).resolve().parents[1] / "config" / "alerts.yaml"
MARK_STATES = ("COLLAPSED", "CAPPED", "ACKED", "SNOOZED")
TIERS = ("critical", "action", "info")
SCAN_LIMIT = 20000
MAX_TEXT = 200
CSV_FIELDS = ("event_id", "session", "event_at", "tier", "event_type", "category", "status", "symbol", "tradingsymbol",
              "name", "position_id", "idea_id", "summary", "collapsed", "capped", "acked", "snoozed")
DEFAULT_CAP = {"default": None, "min": 1, "max": 200, "choices": [5, 10, 20, 30, 50]}


class HistoryError(ValueError):
    """Bad request (HTTP 400)."""


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _ist_day(value: Any) -> str | None:
    at = _parse(value)
    return at.astimezone(IST).date().isoformat() if at else None


def parse_day(value: str | None, now: datetime) -> str:
    if not value:
        return now.astimezone(IST).date().isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise HistoryError("date must be YYYY-MM-DD") from None


def cap_config(path: Path | None = None) -> dict:
    """``user_cap`` block of config/alerts.yaml; an unreadable or invalid block falls back to "no cap" defaults."""
    try:
        import yaml
        raw = (yaml.safe_load((path or ALERTS_CONFIG).read_text(encoding="utf-8")) or {}).get("user_cap") or {}
        lo, hi = int(raw.get("min", DEFAULT_CAP["min"])), int(raw.get("max", DEFAULT_CAP["max"]))
        default = raw.get("default")
        default = None if default in (None, 0, "off") else int(default)
        choices = sorted({int(c) for c in raw.get("choices") or DEFAULT_CAP["choices"] if lo <= int(c) <= hi})
        if not 1 <= lo <= hi or (default is not None and not lo <= default <= hi):
            raise ValueError("user_cap bounds")
        return {"default": default, "min": lo, "max": hi, "choices": choices}
    except Exception:
        return dict(DEFAULT_CAP)


def default_source(store) -> Callable[[str], list[dict]]:
    """T-1004 (R-110, one engine per job): the day's alerts come from the ONE alert service (ideas/alerts), every
    firing of every kind (idea and position facts, and the Desk checks it derives), with its own tier. This used to
    re-select inbox rows and re-tier them here, a second engine that also missed the server-derived Desk alerts.
    ``event_id`` stays the producer's evidence row (the id the history marks key on); an alert without one (a derived
    check) is keyed by its alert key, so each firing is one history row."""
    def collect(day: str) -> list[dict]:
        from ideas.alerts import service
        with store.connect() as conn:
            rows = service.read(conn, open_only=False, day=day, limit=5000)
        out = []
        for a in rows:
            out.append({"event_id": a.get("event_id") or a.get("alert_key"), "event_at": a.get("fired_at"),
                        "tier": a.get("tier") or "info", "event_type": a.get("event_type") or a.get("kind"),
                        "category": a.get("category") or "", "status": a.get("state") or "", "symbol": a.get("symbol") or "",
                        "tradingsymbol": a.get("tradingsymbol") or "", "name": a.get("title") or "",
                        "position_id": a.get("position_id") or "", "idea_id": a.get("idea_id") or "",
                        "summary": a.get("title") or ""})
        # T-502: an alert on an idea the user entered is a held position's; the live feed raises its tier with the same
        # shared rule (alert_budget.mark_held_ideas + tier_of) at read time, so history applies that rule too. It never
        # lowers the tier the service stored.
        from ideas import alert_budget
        from ideas.ideas import monitor
        try:
            acfg = alert_budget.load_config()
        except alert_budget.AlertConfigError:
            acfg = None
        if acfg and out:
            alert_budget.mark_held_ideas(out, monitor._idea_links(store, (a["idea_id"] for a in out if a["idea_id"])))
            rank = {"info": 0, "action": 1, "critical": 2}
            for a in out:
                policy = str(alert_budget.tier_of(a, acfg) or "info").lower()
                if rank.get(policy, 0) > rank.get(str(a["tier"]).lower(), 0):
                    a["tier"] = policy
        return out
    return collect


def default_states(store) -> Callable[[str], dict[str, dict]]:
    """T-2695 / T-2958: each history row's state and tier now, from the ONE alert service (alerts.service.firing_states,
    the state the day's alert list shows). The mirror row keeps what was true when it was first recorded (FIRING, the
    tier before the held-contract raise); the history read shows the alert's final state instead."""
    def states(day: str) -> dict[str, dict]:
        from ideas.alerts import service
        with store.connect() as conn:
            return service.firing_states(conn, day)
    return states


# T-2407 (perf sweep 30 Oct: alerts/history p95 0.76-0.9 s in the session, ~35 ms alone): every GET re-read ALL the
# day's alerts from the alert service (up to 5000 rows, the held-idea tier rule over their links) and re-inserted each
# one into the mirror, although a new history row exists only after an alert fired. The mirror is now synced again only
# when the change bus announced a new alert (alert_raised) since this day's last sync, or when that sync is older than
# SYNC_SECONDS (an alert written without a hint shows at most this late; the T-1564 read-revalidate window, technical).
SYNC_SECONDS = 30.0


HISTORY_COLUMNS = ("event_id", "session", "event_at", "recorded_at", "tier", "event_type", "category", "status", "symbol",
                   "tradingsymbol", "name", "position_id", "idea_id", "summary")


def _firing_marks(conn, rows: list[dict], names: list[tuple[str, str, str]]) -> dict[str, set[str]]:
    """T-3111: {history event id: states} from ``names`` = (key, state, when): each key is resolved to its alert through
    the alert service (service.resolve_keys: an alert id, an alert key ``id#n``, a producer ref), and the state goes to
    the firing it was given on: that alert's newest history row at or before ``when`` (an ack before a re-fire does not
    cover the new firing, service.ack_state's rule). A key that names no alert only marks a row keyed by it."""
    from ideas.alerts import service
    if not names:
        return {}
    mapping = service.resolve_keys(conn, [r["event_id"] for r in rows] + [n[0] for n in names])
    firings: dict[str, list[dict]] = {}
    for row in rows:
        aid = mapping.get(row["event_id"])
        if aid:
            firings.setdefault(aid, []).append(row)
    for list_ in firings.values():
        list_.sort(key=lambda r: _parse(r["event_at"]) or datetime.min.replace(tzinfo=timezone.utc))
    out: dict[str, set[str]] = {}
    for key, state, when in names:
        aid = mapping.get(key)
        if aid is None or aid not in firings:
            out.setdefault(key, set()).add(state)
            continue
        at = _parse(when)
        at_or_before = [r for r in firings[aid] if at is None or (_parse(r["event_at"]) or at) <= at]
        out.setdefault((at_or_before or firings[aid])[-1]["event_id"], set()).add(state)
    return out


def _session_start(day: str) -> str:
    """The IST day's first instant in UTC, the form acks and marks are stored in (a lower bound for their ``at``)."""
    start = datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=IST)
    return start.astimezone(timezone.utc).isoformat()


def idea_contracts(store) -> Callable[[list[str]], dict[str, dict]]:
    """T-3111: {idea id: its contract now}, from the idea rows (one owner of an idea's contract)."""
    def read(ids: list[str]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        with store.connect() as conn:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                for idea_id, symbol, shown, label in _pairs(
                        conn, "SELECT json_group_array(json_array(idea_id, json_extract(payload_json,'$.contract.tradingsymbol'),"
                              " json_extract(payload_json,'$.contract.display_name'), json_extract(payload_json,'$.contract.label')))"
                              f" FROM ideas WHERE idea_id IN ({','.join('?' * len(chunk))})", chunk):
                    if symbol:
                        out[idea_id] = {"tradingsymbol": symbol, "display_name": shown, "label": label}
        return out
    return read


def _with_current_contract(row: dict, contract: dict | None) -> None:
    """T-3111 (6 Nov: "APPROACHING · HAVELLS NOV 1080 CE" for an idea entered on 1090, BANKNIFTY 57600 for 57900: an early
    notice names the strike nearest at that moment; the entry picks its own later): the row reads the contract the idea
    has now and keeps the earlier one in ``first_contract``. The mirror row itself is never changed."""
    if not contract or row.get("tradingsymbol") == contract["tradingsymbol"] or not row.get("tradingsymbol"):
        return
    label = contract.get("display_name") or contract.get("label") or contract["tradingsymbol"]
    row["first_contract"] = row["tradingsymbol"]
    parts = str(row.get("summary") or "").split(" · ")
    if len(parts) > 1:   # "<what> · <contract>[ · <note>]": the title form of every idea row (ideas/store.py)
        parts[1] = label
        row["summary"] = " · ".join(parts)
    row.update(tradingsymbol=contract["tradingsymbol"], name=label)


def _pairs(conn, sql: str, params) -> list:
    """The [a, b] pairs of a ``SELECT json_group_array(json_array(a, b)) ...`` read (one sqlite3 step; text columns)."""
    return json.loads(conn.execute(sql, params).fetchone()[0])


def _known_ids(conn, event_ids: set[str]) -> set[str]:
    """Which of ``event_ids`` the mirror already holds, one sqlite3 step per 500 ids."""
    ids, known = sorted(event_ids), set()
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        known.update(json.loads(conn.execute(f"SELECT json_group_array(event_id) FROM alert_history WHERE event_id IN "
                                             f"({','.join('?' * len(chunk))})", chunk).fetchone()[0]))
    return known


class AlertHistory:
    def __init__(self, repo, source: Callable[[str], list[dict]] | None = None, clock=None, config_path: Path | None = None,
                 monotonic: Callable[[], float] | None = None, states: Callable[[str], dict[str, dict]] | None = None,
                 contracts: Callable[[list[str]], dict[str, dict]] | None = None):
        self.repo = repo
        self.source = source
        self.states = states                       # T-2695: event id -> the alert service's state and tier now
        self.contracts = contracts                 # T-3111: idea id -> the contract the idea has now
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._config_path = config_path
        self._ready = False
        self.change_bus = None                     # the app's DecisionEvents (api.py); None: every read syncs
        self._monotonic = monotonic or (lambda: clk.monotonic())
        self._synced: dict[str, tuple[tuple, float]] = {}   # day -> (alert_raised sequence, monotonic) of its last sync

    # ── migration ─────────────────────────────────────────────────────────────────────────────────────────────────
    def ensure(self) -> None:
        if self._ready:
            return
        with self.repo.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS alert_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                session TEXT NOT NULL,
                event_at TEXT,
                recorded_at TEXT NOT NULL,
                tier TEXT NOT NULL DEFAULT 'info',
                event_type TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT '',
                symbol TEXT NOT NULL DEFAULT '',
                tradingsymbol TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                position_id TEXT NOT NULL DEFAULT '',
                idea_id TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '')""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_alert_history_session ON alert_history(session, event_at)")
            c.execute("""CREATE TABLE IF NOT EXISTS alert_history_marks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('SHOWN','COLLAPSED','CAPPED','ACKED','SNOOZED')),
                marked_at TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'dashboard',
                UNIQUE (event_id, state))""")
            c.execute("""CREATE TABLE IF NOT EXISTS ui_prefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pref TEXT NOT NULL,
                value TEXT NOT NULL,
                set_at TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'dashboard')""")
            c.execute("CREATE INDEX IF NOT EXISTS idx_ui_prefs_pref ON ui_prefs(pref, id)")
        self._ready = True

    def _now(self) -> datetime:
        return self._clock().astimezone(timezone.utc)

    # ── recording ─────────────────────────────────────────────────────────────────────────────────────────────────
    def record(self, alerts: list[dict]) -> int:
        """Append the alerts not yet recorded; returns how many rows were new. Never updates an existing row."""
        self.ensure()
        now, new = self._now().isoformat(), 0
        with self.repo.connect() as c:
            # T-2673: every sync hands in the whole day (~400 alerts) and a firing becomes ONE new row, so the rows
            # already recorded are read in one step and skipped (an INSERT OR IGNORE per alert was one sqlite3 step,
            # i.e. one GIL hand-off, each). Never updating an existing row, as before.
            known = _known_ids(c, {_text(a.get("event_id")) for a in alerts} - {""})
            for a in alerts:
                event_id = _text(a.get("event_id"))
                at = a.get("event_at")
                day = _ist_day(at)
                if not event_id or not day or event_id in known:
                    continue
                tier = str(a.get("tier") or "info").lower()
                cur = c.execute(
                    "INSERT OR IGNORE INTO alert_history (event_id, session, event_at, recorded_at, tier, event_type, "
                    "category, status, symbol, tradingsymbol, name, position_id, idea_id, summary) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (event_id, day, str(at), now, tier if tier in TIERS else "info", _text(a.get("event_type")),
                     _text(a.get("category")), _text(a.get("status")), _text(a.get("symbol")),
                     _text(a.get("tradingsymbol")), _text(a.get("name")), _text(a.get("position_id")),
                     _text(a.get("idea_id")), _text(a.get("summary") or a.get("title"))))
                new += cur.rowcount or 0
        return new

    def sync(self, day: str) -> int:
        if self.source is None:
            return 0
        seq_for = getattr(self.change_bus, "seq_for", None)
        seq = seq_for(("alert_raised",)) if callable(seq_for) else None   # read BEFORE the source: no hint is lost
        last = self._synced.get(day)
        if seq is not None and last is not None and last[0] == seq and self._monotonic() - last[1] < SYNC_SECONDS:
            return 0
        started = self._monotonic()
        new = self.record(self.source(day))
        if seq is not None:
            self._synced[day] = (seq, started)
            while len(self._synced) > 8:   # a few days are ever read; the oldest day's mark goes first
                self._synced.pop(min(self._synced))
        return new

    def mark(self, items: list[dict], source: str = "dashboard") -> int:
        """Append display facts; the first (event_id, state) is kept. Unknown states are refused."""
        self.ensure()
        clean = []
        for item in items[:2000]:
            state, event_id = _text(item.get("state")).upper(), _text(item.get("event_id"))
            if state not in MARK_STATES:
                raise HistoryError(f"state must be one of {list(MARK_STATES)}")
            if event_id:
                clean.append((event_id, state))
        now, src, new = self._now().isoformat(), _text(source) or "dashboard", 0
        with self.repo.connect() as c:
            for event_id, state in clean:
                new += c.execute("INSERT OR IGNORE INTO alert_history_marks (event_id, state, marked_at, source) "
                                 "VALUES (?,?,?,?)", (event_id, state, now, src)).rowcount or 0
        return new

    # ── reading ───────────────────────────────────────────────────────────────────────────────────────────────────
    def day(self, day: str, sync: bool = True, steps=None) -> dict:
        """``steps`` (a StepTimer, T-3065): the sync, the stored rows, the states now, the contracts, the shaping."""
        lap = steps.lap if steps is not None else (lambda _name: None)
        if sync:
            try:
                self.sync(day)
            except Exception:   # the mirror is best effort; the rows already recorded are still returned
                pass
        lap("sync")
        self.ensure()
        # T-2673 (in session 0.55-1.3 s; the 4 Nov copy beside one busy thread: 1.5 ms alone -> 0.67 s, with the
        # sync 3.1 s): the day's rows and their marks come in one sqlite3 step each (ideas.sqlite_rows), not one per row
        with self.repo.connect() as c:
            rows = rows_at_once(c, "alert_history", HISTORY_COLUMNS, where="session=?", params=(day,),
                                order="event_at DESC, event_id DESC")
            ids = [r["event_id"] for r in rows]
            names: list[tuple[str, str, str]] = []
            has_acks = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_acks'").fetchone()
            since = _session_start(day)
            # T-3111: every mark and ack of the day in one read each; the alert service says which alert each key names
            for key, state, at in _pairs(c, "SELECT json_group_array(json_array(event_id, state, marked_at)) FROM "
                                            "alert_history_marks WHERE marked_at >= ?", (since,)):
                if state in MARK_STATES:
                    names.append((key, state, at))
            if has_acks:
                for key, action, at in _pairs(c, "SELECT json_group_array(json_array(alert_key, action, acked_at)) FROM "
                                                 "alert_acks WHERE acked_at >= ?", (since,)):
                    names.append((key, "ACKED" if action == "ACK" else "SNOOZED", at))
            marks = _firing_marks(c, rows, names)
        lap("rows")
        now_states: dict[str, dict] = {}
        if self.states is not None:
            try:
                now_states = self.states(day)
            except Exception:   # the stored rows are still returned (their first-recorded state)
                now_states = {}
        lap("states")
        contracts: dict[str, dict] = {}
        if self.contracts is not None:
            try:
                contracts = self.contracts(sorted({r["idea_id"] for r in rows if r["idea_id"]}))
            except Exception:   # the rows are still returned, each with the contract it fired on
                contracts = {}
        lap("contracts")
        by_tier = {t: 0 for t in TIERS}
        states = {s.lower(): 0 for s in MARK_STATES}
        for r in rows:
            _with_current_contract(r, contracts.get(r["idea_id"]))
            now_state = now_states.get(r["event_id"])
            if now_state:   # T-2695: the alert's state now, never the FIRING it had when first recorded
                r["status"] = now_state.get("status") or r["status"]
                tier = str(now_state.get("tier") or "").lower()   # T-2958: a raised tier shows; never lowered
                if RANK.get(tier, -1) > RANK.get(r["tier"], 0):   # the alert service's one tier order
                    r["tier"] = tier
            got = set(marks.get(r["event_id"], ()))
            if r["status"] == "DISMISSED":   # the user cleared it: a person's act like Seen (service.dismiss)
                got.add("ACKED")
            for s in MARK_STATES:
                r[s.lower()] = s in got
                states[s.lower()] += s in got
            by_tier[r["tier"] if r["tier"] in by_tier else "info"] += 1
        lap("shape")
        return {"date": day, "count": len(rows), "by_tier": by_tier, "by_state": states, "items": rows,
                "note": "Every alert the system generated on this day, including collapsed, capped and snoozed ones. "
                        "event_at is when it fired; recorded_at is when this list copied it, not when anyone received it. "
                        "acked is the only sign that a person saw it. "
                        "Study data only: nothing here approves or places an order."}

    def csv(self, day: str) -> str:
        body = self.day(day)
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for r in reversed(body["items"]):   # oldest first for study
            writer.writerow({k: ("1" if r[k] is True else "0" if r[k] is False else r[k]) for k in CSV_FIELDS})
        return buf.getvalue()

    # ── the per-user daily cap (UI preference shared by every device) ─────────────────────────────────────────────
    def cap(self) -> dict:
        self.ensure()
        cfg = cap_config(self._config_path)
        with self.repo.connect() as c:
            row = c.execute("SELECT value, set_at, source FROM ui_prefs WHERE pref='alert_cap' ORDER BY id DESC LIMIT 1").fetchone()
        value, set_at, source = cfg["default"], None, None
        if row is not None:
            try:
                stored = json.loads(row["value"])
                value = None if stored is None else int(stored)
                if value is not None and not cfg["min"] <= value <= cfg["max"]:
                    value = cfg["default"]
            except (TypeError, ValueError):
                value = cfg["default"]
            set_at, source = row["set_at"], row["source"]
        return {"value": value, "set_at": set_at, "source": source, **{k: cfg[k] for k in ("min", "max", "choices")},
                "default": cfg["default"],
                "rule": "A daily cap on new-idea style ACTION / INFO alerts shown in the feed; further alerts are collapsed "
                        "into one line and still recorded in the alert history. Alerts about your own open / taken trades "
                        "(targets, trails, early-exit warnings, stops) are never capped. The alert budget's own limits still apply."}

    def set_cap(self, value: Any, source: str = "dashboard") -> dict:
        cfg = cap_config(self._config_path)
        if value in (None, "", "off", 0):
            stored = None
        else:
            try:
                stored = int(value)
            except (TypeError, ValueError):
                raise HistoryError("value must be a whole number or null") from None
            if not cfg["min"] <= stored <= cfg["max"]:
                raise HistoryError(f"value must be between {cfg['min']} and {cfg['max']}, or null for no cap")
        self.ensure()
        with self.repo.connect() as c:
            c.execute("INSERT INTO ui_prefs (pref, value, set_at, source) VALUES ('alert_cap', ?, ?, ?)",
                      (json.dumps(stored), self._now().isoformat(), _text(source) or "dashboard"))
        return self.cap()
