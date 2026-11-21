"""The record chip on every idea alert: how past alerts of the same kind did after the fact (decision support only).

A kind is four plain facts of an idea: its rule (the idea family), index or stock, call / put / future / shares, and
bought or sold. The record is MarketMind's own measured outcome of each past idea of that kind: the stored outcome
records (ideas/outcome_records.py, table ``idea_outcome_records`` in the paper-ledger file, built each night from the
idea store and the paper ledger). Nothing is re-simulated here and no cost is invented: the result is the ledger's
``net_rupees_1_lot`` (one lot, after its costs) and "target 1 before the stop" is a target event on the idea's own
stored stages (shared.contracts.event_kinds: TARGET_HIT or any numbered target). A record counts once the ledger has
closed and priced it (``paper_status`` CLOSED, a net result) and its horizon is complete.

Two lines, never mixed:

* ``sent``  ideas whose card reached you as an approvable alert (the record's path passed READY_FOR_REVIEW and no
            notification filter held it back), taken or not;
* ``paper`` every other scored idea of that kind (watch only, held back, not shown): a paper result only.

Under the reporting minimum (config/validation.yaml ``reporting.min_n``, read by ideas.family_evidence.min_n_of) a line
says "not enough alerts of this kind yet (n of 30)" and shows no rate and no average. No grade word is given: no grading
code grades this record. Every line names the last session it covers and the record its build time; a kind with no
scored idea says "no record yet". The chip never says what to do, never approves, gates or ranks, and is not a
prediction; the alert's sound and priority are untouched (nothing in the alert service reads it).

Read model: ``table(path)`` reads the store once per change of the ledger file (its size and modification time, and
its write-ahead log's) and keeps the grouped table; ``view(table, key)`` is pure.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

from shared.contracts.money import rupees
from shared.contracts.numeric import to_float
from shared.observability.packed_read import packed_rows

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

SENT, PAPER = "sent", "paper"
NOT_PRICED = ("REPLAY", "TEST")   # outcome_records provenance that is never a record of a live alert
MODELLED = "MODELLED"
SEND_STEP = "READY_FOR_REVIEW"
LINE_WORDS = {SENT: "Past sent alerts", PAPER: "Past paper alerts"}
NO_RECORD = "Past alerts of this kind: no record yet"
NOTE = "What past alerts of this kind did after the fact. Not a prediction."
CLOSED = "CLOSED"   # ideas.paper_ledger status of a priced, finished paper trade
COLUMNS = ("session", "family", "side", "kind", "symbol", "tradingsymbol", "provenance", "paper_status",
           "horizon_complete", "path_json", "filter_reason", "net_rupees_1_lot", "stages_json", "built_at")

_cache: dict[str, Any] = {}
_lock = threading.Lock()


# ── a kind ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _contract(kind: Any, tradingsymbol: Any, option_type: Any = None) -> str | None:
    word = str(kind or "").upper()
    if word.startswith("OPTION"):
        suffix = str(option_type or "").upper() or str(tradingsymbol or "").upper()[-2:]
        return {"CE": "call", "PE": "put"}.get(suffix)
    if word.startswith("FUT"):
        return "future"
    if word in ("EQUITY", "STOCK", "CASH"):
        return "shares"
    return None


def kind_key(family: Any, index: bool | None, contract: str | None, sold: bool) -> str | None:
    """'FAMILY|index|call|bought'; None when a part is unknown (no record is joined on a guess)."""
    if not family or index is None or contract is None:
        return None
    return f"{str(family).upper()}|{'index' if index else 'stock'}|{contract}|{'sold' if sold else 'bought'}"


def record_kind(rec: Mapping) -> str | None:
    """The kind of one stored outcome record."""
    from shared.contracts.kite_names import is_index
    return kind_key(rec.get("family"), is_index(rec.get("symbol")), _contract(rec.get("kind"), rec.get("tradingsymbol")),
                    str(rec.get("side") or "BUY").upper() in ("SELL", "SHORT"))


def item_kind(item: Mapping) -> str | None:
    """The kind of one Ideas queue item (an idea alert's inbox row)."""
    from ideas.ideas import desk_row_kinds
    from ideas.ideas.priority_list import family_of
    pay = desk_row_kinds._pay(dict(item))
    contract = pay.get("contract") if isinstance(pay.get("contract"), dict) else {}
    lane = desk_row_kinds.asset_lane(dict(item))
    index = True if lane == desk_row_kinds.INDEX_OPTION else False if lane in (desk_row_kinds.STOCK_OPTION, desk_row_kinds.STOCK) else None
    kind = desk_row_kinds.kind_of(dict(item))
    return kind_key(family_of(dict(item)), index, _contract(kind, contract.get("tradingsymbol"), contract.get("option_type")),
                    desk_row_kinds.sign_of(dict(item)) < 0)


# ── the grouped table (pure) ─────────────────────────────────────────────────────────────────────────────────────
def _loads(value: Any) -> Any:
    if isinstance(value, (list, dict)) or value is None:
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _line_of(rec: Mapping) -> str | None:
    """SENT, PAPER, or None when the record is not a scored result of a live idea after costs."""
    if str(rec.get("provenance") or "").upper() in NOT_PRICED or rec.get("paper_status") != CLOSED             or not rec.get("horizon_complete"):
        return None
    if to_float(rec.get("net_rupees_1_lot")) is None:
        return None
    path = _loads(rec.get("path_json", rec.get("path"))) or []
    return SENT if SEND_STEP in path and not rec.get("filter_reason") else PAPER


def _reached_t1(rec: Mapping) -> bool:
    from shared.contracts.event_kinds import target_number
    stages = _loads(rec.get("stages_json", rec.get("stages"))) or []
    return any(isinstance(s, dict) and (s.get("type") == "TARGET_HIT" or target_number(s.get("type")) is not None)
               for s in stages)


def group(records: Iterable[Mapping]) -> dict:
    """{kinds: {key: {sent|paper: {n, t1, net_rs, modelled, last}}}, as_of}: each scored record once, in its own line."""
    kinds: dict[str, dict[str, dict]] = {}
    built = ""
    for rec in records:
        built = max(built, str(rec.get("built_at") or ""))
        line, key = _line_of(rec), record_kind(rec)
        if line is None or key is None:
            continue
        cell = kinds.setdefault(key, {}).setdefault(line, {"n": 0, "t1": 0, "net_rs": 0.0, "modelled": 0, "last": ""})
        cell["n"] += 1
        cell["t1"] += int(_reached_t1(rec))
        cell["net_rs"] += float(to_float(rec["net_rupees_1_lot"]))
        cell["modelled"] += int(str(rec.get("provenance") or "").upper() == MODELLED)
        cell["last"] = max(cell["last"], str(rec.get("session") or ""))
    return {"kinds": kinds, "as_of": built or None}


# T-3975 slice (the 17 Nov channel study: 42 % of that channel's ideas end with no posted price; our edge is the FULL record): per
# idea family, EVERY alert that was sent, counted by how it ended, losers and cancelled-before-entry included, with the net after
# costs of the ones the ledger priced. Pure over the same stored outcome records; the Results page reads it next.
CANCEL_STAGES = frozenset({"IDEA_CANCELLED", "IDEA_WITHDRAWN", "SIGNAL_INVALIDATED"})
ENTRY_STAGES = frozenset({"ACTIVATED", "ENTRY_REACHED"})
END_WORDS = (("reached_target_1", "reached target 1"), ("stopped", "stopped"),
             ("cancelled_before_entry", "cancelled before entry"), ("ended_other", "ended another way"),
             ("still_open", "still open"))


def _how_it_ended(rec: Mapping) -> str:
    from shared.contracts.event_kinds import STOP_HIT_KINDS
    types = {str(s.get("type")) for s in (_loads(rec.get("stages_json", rec.get("stages"))) or []) if isinstance(s, dict)}
    if _reached_t1(rec):
        return "reached_target_1"
    if types & STOP_HIT_KINDS:
        return "stopped"
    if types & CANCEL_STAGES and not types & ENTRY_STAGES:
        return "cancelled_before_entry"
    if types & CANCEL_STAGES or types & {"TIME_EXIT", "EXPIRY_EXIT", "IDEA_EXPIRED"}:
        return "ended_other"
    return "still_open"


def family_record(records: Iterable[Mapping]) -> dict[str, dict]:
    """{family: {sent, reached_target_1, stopped, cancelled_before_entry, ended_other, still_open, priced, net_after_costs,
    modelled, last}}: each alert that reached you (SEND_STEP in its path, no filter) once, whatever became of it; ``net_after_costs``
    is the sum of the ledger's one-lot net over the ones it priced (``priced`` of them), never a figure for an unpriced one."""
    out: dict[str, dict] = {}
    for rec in records:
        if str(rec.get("provenance") or "").upper() in NOT_PRICED or not rec.get("family"):
            continue
        path = _loads(rec.get("path_json", rec.get("path"))) or []
        if SEND_STEP not in path or rec.get("filter_reason"):
            continue
        cell = out.setdefault(str(rec["family"]).upper(), {"sent": 0, "reached_target_1": 0, "stopped": 0,
                                                           "cancelled_before_entry": 0, "ended_other": 0, "still_open": 0,
                                                           "priced": 0, "net_after_costs": 0.0, "modelled": 0, "last": ""})
        cell["sent"] += 1
        cell[_how_it_ended(rec)] += 1
        cell["last"] = max(cell["last"], str(rec.get("session") or ""))
        if _line_of(rec) == SENT:
            cell["priced"] += 1
            cell["net_after_costs"] = round(cell["net_after_costs"] + float(to_float(rec["net_rupees_1_lot"])), 2)
            cell["modelled"] += int(str(rec.get("provenance") or "").upper() == MODELLED)
    return out


def family_words(cell: Mapping, name: str) -> str:
    """'Bank NIFTY breakout: 12 sent, 5 reached target 1, 4 stopped, 2 cancelled before entry, 1 still open; net after costs
    -Rs 1,200 over 9 priced (one lot each)'. Parts with a zero count are left out; a family with nothing priced says so."""
    parts = [f"{cell[key]} {words}" for key, words in END_WORDS if cell.get(key)]
    money = (f"net after costs {rupees(cell['net_after_costs'], signed=True)} over {cell['priced']} priced (one lot each)"
             if cell.get("priced") else "none priced yet, so no net figure")
    return f"{name}: {cell['sent']} sent, {', '.join(parts)}; {money}" if parts else f"{name}: {cell['sent']} sent; {money}"


def _day(iso: str) -> str:
    try:
        d = date.fromisoformat(iso[:10])
    except (TypeError, ValueError):
        return ""
    return f"{d.day} {d:%b}"


def _clock(iso: str | None) -> str:
    try:
        at = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return ""
    from shared.session import IST
    at = at.astimezone(IST) if at.tzinfo else at
    return f"{at.day} {at:%b %H:%M} IST"


def line_words(which: str, cell: Mapping, min_n: int) -> tuple[str, str]:
    """(chip text, full sentence) of one line. Under ``min_n``: the count only, no rate and no average."""
    head, n, upto = LINE_WORDS[which], int(cell["n"]), _day(str(cell.get("last") or ""))
    when = f", to {upto}" if upto else ""
    modelled = int(cell.get("modelled") or 0)
    priced = f" {modelled} of them on a modelled premium." if modelled else ""
    if n < min_n:
        return (f"{head}: not enough of this kind yet ({n} of {min_n}{when})",
                f"{head}: not enough alerts of this kind yet ({n} of {min_n}){when}.{priced}")
    avg = rupees(cell["net_rs"] / n, signed=True)
    return (f"{head}: target 1 first {cell['t1']} of {n}, {avg} a lot{when}",
            f"{head}: {cell['t1']} of {n} reached target 1 before the stop; average {avg} a lot after costs{when}.{priced}")


def view(table: Mapping | None, key: str | None, min_n: int) -> dict:
    """{chips: [{text, tone, title}], as_of} of one kind: a chip per line that has records (sent first), else one
    "no record yet" chip. Every chip's title holds the full sentences, the build time and the note."""
    cells = ((table or {}).get("kinds") or {}).get(key or "") or {}
    as_of = (table or {}).get("as_of")
    parts = [line_words(w, cells[w], min_n) for w in (SENT, PAPER) if cells.get(w)]
    stamp = f"As of {_clock(as_of)}." if _clock(as_of) else "Build time unknown."
    if not parts:
        return {"chips": [{"text": NO_RECORD, "tone": "mute", "title": f"{NO_RECORD}. {stamp} {NOTE}"}], "as_of": as_of,
                "empty": True}
    title = " ".join([*(full for _, full in parts), stamp, NOTE])
    return {"chips": [{"text": text, "tone": "mute", "title": title} for text, _ in parts], "as_of": as_of, "empty": False}


# ── the store read (cached on the ledger file's change) ──────────────────────────────────────────────────────────
def _stamp(path: Path) -> tuple | None:
    out = []
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            s = p.stat()
            out.append((s.st_size, s.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out) if out[0] is not None else None


def read_rows(path: Path) -> list[dict]:
    """The outcome records' columns this read needs (read only; [] before the first build)."""
    from ideas.paper_ledger import PaperLedger
    ledger = PaperLedger(path)
    if not ledger.exists():
        return []
    with ledger.read() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='idea_outcome_records'").fetchone():
            return []
        # T-4303 / T-3589: one SQLite step, not one interpreter turn per row (shared.observability.packed_read: on a copy of the
        # live ledger this read took 0.04 s alone and 17.7 s beside one busy thread, which is how a monitor build's
        # 'stamp ideas' step took 0.04 s on one refresh and 3.1 s on the next)
        return [dict(zip(COLUMNS, r)) for r in packed_rows(
            conn, f"SELECT {', '.join(COLUMNS)} FROM idea_outcome_records", (), len(COLUMNS))]


def table(path: str | Path) -> dict | None:
    """The grouped table of the ledger file at ``path``, rebuilt only when the file changed; None when unreadable."""
    path = Path(path)
    stamp = _stamp(path)
    with _lock:
        if _cache.get("path") == path and _cache.get("stamp") == stamp and stamp is not None:
            return _cache["table"]
    if stamp is None:
        return {"kinds": {}, "as_of": None}
    try:
        built = group(read_rows(path))
    except Exception:  # noqa: BLE001 - an unreadable store: no chip is drawn, the alert is unchanged
        _log.warning("alert_record_unreadable", exc_info=True)
        return None
    with _lock:
        _cache.update(path=path, stamp=stamp, table=built)
    return built


def min_n() -> int:
    """validation.yaml ``reporting.min_n`` (ideas.family_evidence.min_n_of), parsed again only when the file changed."""
    from ideas.family_evidence import VALIDATION_PATH, min_n_of
    try:
        stamp = VALIDATION_PATH.stat().st_mtime_ns
    except OSError:
        stamp = None
    with _lock:
        if stamp is not None and _cache.get("min_n_stamp") == stamp:
            return _cache["min_n"]
    value = min_n_of()[0]
    with _lock:
        _cache.update(min_n_stamp=stamp, min_n=value)
    return value


def refresh(path: str | Path) -> bool:
    """Called once per monitor build: reads the store again only when it changed (a stat otherwise) and keeps it as
    the current table the Ideas rows and alert cards are worded from. False when the store is unreadable (then no
    record is drawn, never a stale one)."""
    got = table(path)
    floor = min_n() if got is not None else None
    with _lock:
        _cache.update(current=got, current_min_n=floor)
    return got is not None


def current_cells(key: str | None) -> dict | None:
    """T-4239: the grouped cells of one kind from the current table ({sent, paper: {n, t1, net_rs, modelled, last}, min_n}), the
    figures the chips are worded from, for the idea alert's message facts (ideas/alerts/notice.py). None before the first refresh,
    when unreadable, or when the kind has no scored idea."""
    with _lock:
        got, floor = _cache.get("current"), _cache.get("current_min_n")
    cells = ((got or {}).get("kinds") or {}).get(key or "")
    return {**cells, "min_n": floor} if cells and floor is not None else None


def current_view(item: Mapping) -> dict | None:
    """view() of an Ideas queue item from the current table; None before the first refresh or when unreadable. The
    rows carry nothing extra: the served /monitor body keeps its size (each row is worded where it is drawn)."""
    with _lock:
        got, floor = _cache.get("current"), _cache.get("current_min_n")
    if got is None or floor is None or not isinstance(item, Mapping):
        return None
    return view(got, item_kind(item), floor)
