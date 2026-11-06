"""T-3103: run a setup over the recorded ideas of a date range and write the result. RESEARCH ONLY: nothing here changes a
live rule, card or setting; no Kite; every database opens read-only (mode=ro) on an after-close copy.

The setup and its readings are ``backtest.alert_filter``; the tables ``backtest.alert_filter_report``. This file only
finds the data and prices the outcomes.

Underlying bars: the Kite 5-minute cache (RESEARCH_FROM on, bars only, for indicators and the usual volume), then for a
session after the cache's last one the Kite 1-minute archive, then our own recording (labelled per idea; own bars are not
exchange history). An index's volume is the near-month future's as the collector records it on the index's 1-minute bars
(collector.service joins them); a session with most of its minutes missing counts as no volume.

Outcomes, two samples, never mixed:
* AS RECORDED: the paper ledger's closed rows (real recorded premiums, a candle-touch paper fill); an option still open in
  the ledger is re-walked with the live lifecycle (step_option) on its recorded 1-minute bars, labelled REWALK; with no
  bars it is UNPRICED and counted as such.
* TODAY'S RULES: each option idea with recorded bars re-walked with today's targets, trailing on, flat by the plan exit.
No premium here is modelled. Entry fill basis FALLBACK = the card price plus the table's slippage, counted in the result.
T-3132 (finding 6): AS RECORDED is re-costed on one basis here (``recost``, the newest cost base, the measured friction
table), so old and new sessions pool; the stored row keeps its own session's basis.
Stress = measured, never assumed (T-3132, config/friction_table.json, ``stressed``): on a side with no quote, the cell's p90
half-spread instead of its mean; a side with a quote already paid its spread and pays no more of it; the measured
execution excess of real index market orders on each side of an index trade (stock not charged: its sample is
favourably selected, the table says so); and the MEAN overrun of the stops priced from quotes, only on a stop exit
that has no quote of its own. Label: Kite quotes, not independent, one rising market.

    python -m backtest.tools.alert_filter_lab --data <copy dir> --from 2026-11-06 --to 2026-11-06 --out result.json
    python -m backtest.tools.alert_filter_lab --data <copy dir> --from 2026-10-15 --to 2026-11-06 --report-day 2026-11-06
           --grid --out result.json --txt result.txt [--config setup.json]
    python -m backtest.tools.alert_filter_lab --register <12-hex gate version>   (the tried variants, trial register)

The Backtest page's 'Test a setup' job (``backtest.setup_runs``) calls ``run`` with ``single=True`` on the live volumes
(``DataPaths``, read-only): the edited config is the one reading, and 'Add nearby settings' is the grid around that config.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import product
from pathlib import Path
from statistics import mean

from backtest import alert_filter as af
from backtest import alert_filter_report as rep
from backtest.core import file_name
from backtest.core.recorded import KITE, RECORDED_LIVE
from ideas.ideas.lifecycle import Idea, step_option
from ideas.ideas.params import load_params
from ideas.ideas.series import IST, Bar, bars_from_kite
from jobs.store_move import _read_only
from option_charges import backtest_costs, costs_for, friction_for, load_costs, load_friction, trade_net
from shared.contracts.event_kinds import STOP_HIT_KINDS
from shared.contracts.kite_names import INDEX_SPOT_NAMES

TICKET = "T-3103"
FAMILY = "ALERT_FILTER_EMA_ST"
LABEL = ("RESEARCH, EXPLORATORY: setup chosen after looking at 6 Nov; defaults UNCALIBRATED; paper fills on real recorded "
         "premiums; not a market rule and not advice")
KITE_1M = "KITE_MINUTE_ARCHIVE"
FUT_VOLUME = "NEAR_MONTH_FUTURE_AS_RECORDED"
RESEARCH_FROM = "2026-08-31"         # first day of the 1-minute archive: indicator warm-up; nothing older is read
MIN_INDEX_VOLUME_MINUTES = 300       # of 360: 21 and 22 Oct NIFTY hold 275 and 95, so a partial day is not "volume"
QUOTED_EXIT = ("TAPE", "TAPE_BID_TOUCH", "TAPE_BID_AFTER")
ENTRY_EVENTS, CARD_EVENTS = ("ACTIVATED", "NEW_IDEA"), ("IDEA", "NEW_IDEA", "WATCHLIST")
TARGET_EVENTS = ("TARGET_1_HIT", "TARGET_2_HIT", "TARGET_3_HIT")
WINNERS_DAY = "2026-11-06"           # the day the owner named the winners below, and the day the setup was chosen after
WINNERS = (("NIFTY", "24500"), ("BANKNIFTY", "57900"), ("ICICIBANK", None), ("GLENMARK", None), ("HAVELLS", None),
           ("YESBANK", None))
GRID = {"ema_slow": (20, 21), "min_ratio": (1.2, 1.5, 2.0), "cross_within": (1, 2, 3),
        "supertrends": (((7, 3),), ((10, 3),), ((7, 3), (10, 3)))}
SINGLE_READING = "Your setup"
READINGS = {"A is green (default)": {},
            "B crossing: both flip within 1": {"supertrend": {"require_flip": True}},
            "B2 crossing: any flips within 3": {"supertrend": {"require_flip": True, "flip_scope": "any", "flip_within_bars": 3}}}


def grid_name(slow: int, ratio: float, within: int, sts, fast: int = 9) -> str:
    return f"EMA{fast}/{slow}|V{ratio:g}|X{within}|ST{'+'.join(f'{p},{m}' for p, m in sts)}|GREEN"


GRID_VARIANTS = [grid_name(*combo) for combo in product(*GRID.values())]
VARIANTS = GRID_VARIANTS + ["EMA9/20|V1.5|X1|ST7,3+10,3|FLIP_ALL_1", "EMA9/20|V1.5|X1|ST7,3+10,3|FLIP_ANY_3",
                            "EMA9/20|V1.5|X1|ST7,3+10,3|GREEN|AT_CARD"]


def grid_config(slow: int, ratio: float, within: int, sts) -> dict:
    return {"ema": {"slow": slow, "cross_within_bars": within}, "volume": {"min_ratio": ratio},
            "supertrend": {"settings": [list(s) for s in sts]}}


def nearby_grid(config: dict) -> dict:
    """The settings around ``config``, in GRID's shape; the defaults give GRID itself. The slow line and one above it; the
    volume bar 20 % lower, as set and a third higher; three cross windows from one below; each Supertrend alone and all."""
    low, high = af.RANGES["ema.slow"][1:]
    slow = config["ema"]["slow"]
    least, most = af.RANGES["volume.min_ratio"][1:]
    ratio = config["volume"]["min_ratio"]
    top = af.RANGES["ema.cross_within_bars"][2]
    start = max(1, config["ema"]["cross_within_bars"] - 1)
    settings = tuple(tuple(s) for s in config["supertrend"]["settings"])
    return {"ema_slow": tuple(v for v in (slow, slow + 1) if low <= v <= high),
            "min_ratio": tuple(sorted({v for v in (round(ratio * 0.8, 2), ratio, round(ratio * 4 / 3, 2)) if least <= v <= most})),
            "cross_within": tuple(v for v in (start, start + 1, start + 2) if v <= top),
            "supertrends": tuple(dict.fromkeys([*((s,) for s in settings), settings]))}


def with_grid(config: dict, combo: tuple) -> dict:
    """``config`` with one grid combination over it: the other settings (timeframe, extras) stay as the owner set them."""
    merged = copy.deepcopy(config)
    for group, values in grid_config(*combo).items():
        merged[group].update(values)
    return merged


def _parse(text) -> datetime | None:
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(str(text).replace(" ", "T", 1).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=IST)).astimezone(IST)


@dataclass(frozen=True)
class DataPaths:
    """Where one run reads from: an after-close copy (``paths_of(<copy dir>)``) or the jobs container's own mounts."""
    ideas_db: Path
    ledger_db: Path
    replay: Path


def paths_of(where) -> DataPaths:
    if isinstance(where, DataPaths):
        return where
    root = Path(where)
    return DataPaths(root / "orchestrator-state" / "data" / "orchestrator.sqlite3",
                     root / "jobs-state" / "data" / "orchestrator-paper-ledger.sqlite3", root / "replay-data" / "data")


def _ro(path: Path) -> sqlite3.Connection:
    conn = _read_only(Path(path).resolve())   # the one read-only open of a copy: no -wal or -shm written beside it
    conn.row_factory = sqlite3.Row
    return conn


def direction_of(kind: str, side: str | None, option_type: str | None) -> int:
    """+1 bullish, -1 bearish: a bought CE or stock is bullish; selling flips it; a bought PE is bearish."""
    sign = -1 if (side or "BUY").upper() == "SELL" else 1
    return -sign if kind == "OPTION" and option_type == "PE" else sign


def spread_at_entry(quote: dict, why: str, card_spread) -> float | None:
    """% of mid from the entry quote, else the execution check's recorded text, else the card's verdict."""
    bid, ask = quote.get("bid"), quote.get("ask")
    if bid and ask and ask > bid > 0:
        return (ask - bid) / ((ask + bid) / 2) * 100
    found = re.search(r"spread ([\d.]+)%", why or "")
    return float(found.group(1)) if found else card_spread


class RecordedBars:
    """Read-only bars of one after-close copy. Files per ``root``: replay-data/data/{backtest/5minute, minute_history/
    minute, market_minds/bars_1m}."""

    def __init__(self, root: Path, sessions: list[str]) -> None:
        self.data = paths_of(root).replay
        self.sessions = sessions
        self.sources: dict[str, dict[str, str]] = {}
        self._held: dict[str, list[Bar]] = {}

    def _recorded(self, name: str, day: str) -> list[Bar] | None:
        path = self.data / "market_minds" / "bars_1m" / f"symbol={name}" / f"date={day}" / "part.parquet"
        if not path.exists():
            return None
        import pyarrow.parquet as pq
        rows = pq.read_table(path, columns=["ts_open", "o", "h", "l", "c", "v"]).to_pylist()
        return sorted((Bar(r["ts_open"].astimezone(IST), r["o"], r["h"], r["l"], r["c"], r["v"]) for r in rows),
                      key=lambda b: b.ts)

    def option(self, tradingsymbol: str, day: str) -> list[Bar] | None:
        return self._recorded(file_name(tradingsymbol), day)

    def _cached_5m(self, name: str) -> list[list]:
        path = self.data / "backtest" / "5minute" / name / f"{RESEARCH_FROM[:4]}.json.gz"
        if not path.exists():
            return []
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            return [c for c in json.load(handle)["candles"] if c[0][:10] >= RESEARCH_FROM]

    def _archive_1m(self, name: str) -> list[list]:
        path = self.data / "minute_history" / "minute" / f"{name}.json"
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as handle:
            return json.load(handle).get("candles") or []

    def underlying(self, symbol: str) -> list[Bar]:
        """The symbol's bars from RESEARCH_FROM to the last session asked for, per-session source in ``self.sources``."""
        if symbol in self._held:
            return self._held[symbol]
        spot = INDEX_SPOT_NAMES.get(symbol)
        name = file_name(spot or symbol)
        rows = self._cached_5m(name)
        have = {c[0][:10] for c in rows}
        sources = {day: KITE for day in have}
        missing = [d for d in self.sessions if d not in have]
        bars = bars_from_kite(rows)
        if missing:
            archive = defaultdict(list)
            for c in self._archive_1m(name):
                archive[c[0][:10]].append(c)
            for day in missing:
                if archive.get(day):
                    bars += bars_from_kite(archive[day])
                    sources[day] = KITE_1M
                else:
                    recorded = self._recorded(name, day)
                    if recorded:
                        bars += recorded
                        sources[day] = RECORDED_LIVE
        bars.sort(key=lambda b: b.ts)
        if spot:
            bars = self._with_future_volume(name, bars)
        self.sources[symbol] = sources
        self._held[symbol] = bars
        return bars

    def _with_future_volume(self, name: str, bars: list[Bar]) -> list[Bar]:
        """Index bars with the recorded near-month future volume in place of their own zero; none = 0, read as no data."""
        minutes: dict[datetime, float] = {}
        for day in self.sessions:
            recorded = self._recorded(name, day) or []
            if len(recorded) >= MIN_INDEX_VOLUME_MINUTES:
                minutes.update((b.ts, float(b.volume)) for b in recorded)
        out = []
        for i, bar in enumerate(bars):
            gap = bars[i + 1].ts - bar.ts if i + 1 < len(bars) else bar.ts - bars[i - 1].ts if i else timedelta(minutes=1)
            span = min(int(gap.total_seconds() // 60), 5)
            total = sum(minutes.get(bar.ts + timedelta(minutes=k), 0.0) for k in range(max(span, 1)))
            out.append(Bar(bar.ts, bar.open, bar.high, bar.low, bar.close, total))
        return out


def walk_option(row: dict, bars: list[Bar], targets: list[float], params: dict, costs_cfg: dict) -> dict | None:
    """The live lifecycle over the idea's recorded 1-minute bars from entry; net of the same costs the review used."""
    entry_at, card, stop, lot = row["entry_at"], row["card"], row["stop"], row["lot"]
    if not (entry_at and card and stop and lot and targets):
        return None
    idea = Idea(idea_id=f"{TICKET}:{row['id']}", kind="OPTION", symbol=row["symbol"], side="BUY", family=row["family"] or "",
                horizon="OPTION", entry=card, entry_at=entry_at, stop=stop, targets=list(targets), reasons=[],
                opened_session=entry_at.date(), contract={"option_type": row["side"]}, status="ACTIVE", leg_entry=card)
    last_close = None
    for bar in bars:
        if bar.ts < entry_at:
            continue
        step_option(idea, bar, 1, params)
        last_close = bar.close
        if idea.status != "ACTIVE":
            break
    if idea.status == "ACTIVE":
        if last_close is None:
            return None
        exit_type, price, hits = "NO_MORE_BARS", last_close, idea.targets_hit
    else:
        last = idea.events[-1]
        exit_type, price, hits = last.type, last.price, idea.targets_hit
    fill = row["fill"] or card
    quoted = row["fill_basis"] in ("ALERT_QUOTE", "TAPE")
    at_exit = idea.events[-1].at if idea.events else entry_at
    charges = costs_for(fill, price, int(lot), 1, costs_cfg, {"entry": 0.0 if quoted else None, "exit": None},
                        symbol=row["tradingsymbol"], at_entry=entry_at, at_exit=at_exit)["total"]
    risk = row["risk"]
    if charges is None or not risk:
        return None
    net = (price - fill) * int(lot) - float(charges)
    return {"net_r": round(net / (risk * int(lot)), 4), "net_rs": round(net, 2), "exit_type": exit_type, "exit": price,
            "exit_basis": "TOUCH_NO_QUOTE" if str(exit_type).startswith("TARGET") else "CANDLE", "exit_at": at_exit, "hits": hits}


def recost(led: dict, costs_cfg: dict) -> dict | None:
    """T-3132 (finding 6): one stored ledger row's fills priced on one basis through the one net of a trade, so research
    never pools 0.5 % sessions with later ones. None when it cannot be priced. The stored row is not changed."""
    risk = led.get("risk_points") or (abs(led["card_entry"] - led["stop"]) if led.get("card_entry") and led.get("stop") else None)
    if not (led.get("entry_fill") and led.get("exit_fill") and led.get("lot_size") and risk):
        return None
    money = trade_net(led["entry_fill"], led["exit_fill"], int(led["lot_size"]), costs_cfg, risk=risk,
                      entry_quoted=led.get("entry_fill_basis") in ("ALERT_QUOTE", "TAPE"),
                      exit_quoted=led.get("exit_fill_basis") in QUOTED_EXIT, symbol=led.get("tradingsymbol"),
                      at_entry=led.get("entry_at"), at_exit=led.get("exit_at"))
    return None if money["net_rupees"] is None else {"net_r": money["net_r"], "net_rs": money["net_rupees"]}


def stop_overrun_mean(ledger: dict) -> float:
    """The MEAN R beyond the level of every stop priced from quotes (initial and trailing), because the tail is what it pays
    for: the old median of initial stops hid it (finding 7). 0 when no stop has a quote."""
    overruns = []
    for r in ledger.values():
        risk = r.get("risk_points")
        if r["kind"] != "OPTION" or r["exit_fill_basis"] != "TAPE" or r["exit_type"] not in STOP_HIT_KINDS or not risk:
            continue
        level = r.get("exit_level") or (r["stop"] if r["exit_type"] == "STOP_HIT" else None)   # rows before the column: initial stops
        if level is not None:
            overruns.append((level - r["exit_fill"]) / risk)
    return mean(overruns) if overruns else 0.0


def _side_extra(symbol: str | None, price: float, at, quoted: bool) -> float:
    """Rupees per unit one side's stress adds to what it already pays: p90 over mean of its cell on an unquoted side."""
    if quoted or not price:
        return 0.0
    cell = friction_for(symbol, price, at)
    return price * (cell["p90"] - cell["pct"]) / 100 if cell else 0.0


def execution_excess_pct(is_index: bool) -> float:
    """The table's measured excess of real orders, % of premium per side, only where the table charges it."""
    table = load_friction() or {}
    excess = table.get("execution_excess") or {}
    group = "INDEX|MARKET" if is_index else "STOCK|LIMIT"
    return max(((excess.get("groups") or {}).get(group) or {}).get("excess_mean", 0.0), 0.0) if group in (excess.get("charged") or ()) else 0.0


def _stressed(row: dict, p: dict, slip_r: float) -> dict:
    """p with st_r and st_rs: the measured stress on one priced option idea (module docstring). No double count: a quoted
    side's spread is in its fill; a stop with its own quote already holds its overrun."""
    lot, risk = row["lot"], row["risk"]
    if not (lot and risk) or row["kind"] != "OPTION":
        return {**p, "st_r": None, "st_rs": None}
    entry = row["fill"] or row["card"] or 0
    exit_price = p.get("exit") or 0
    in_quoted = row["fill_basis"] in ("ALERT_QUOTE", "TAPE")
    out_quoted = p.get("exit_basis") in QUOTED_EXIT
    extra = _side_extra(row["tradingsymbol"], entry, row["entry_at"], in_quoted) \
        + _side_extra(row["tradingsymbol"], exit_price, p.get("exit_at"), out_quoted)
    extra += (entry + exit_price) * execution_excess_pct(row["is_index"]) / 100
    slip = slip_r * risk * lot if p["exit_type"] in STOP_HIT_KINDS and not out_quoted else 0
    stressed = p["net_rs"] - extra * lot - slip
    return {**p, "st_r": round(stressed / (risk * lot), 4), "st_rs": round(stressed, 2)}


def load_ideas(root: Path, date_from: str, date_to: str, bars: RecordedBars | None = None) -> list[dict]:
    """One row per stored idea of the range with its facts and both outcome samples (read-only)."""
    paths = paths_of(root)
    main = _ro(paths.ideas_db)
    ledger_db = _ro(paths.ledger_db)
    span = (date_from, date_to)
    ideas = main.execute("select idea_id,kind,symbol,side,family,status,opened_session,entry_at,payload_json from ideas "
                         "where opened_session between ? and ?", span).fetchall()
    ledger = {r["idea_id"]: dict(r) for r in ledger_db.execute("select * from paper_ledger")}
    records = {r["idea_id"]: dict(r) for r in ledger_db.execute("select idea_id,quote_json,confirmations_json from idea_outcome_records")}
    events: dict[str, list] = defaultdict(list)
    for r in main.execute("select idea_id,type,at from idea_events order by at"):
        events[r["idea_id"]].append((r["type"], r["at"]))
    cards = {r["idea_id"]: r["spread_pct"] for r in main.execute("select idea_id,spread_pct from idea_card_verdicts order by recorded_at")}
    params = load_params()
    staged_r = params["staged"]["targets_r"]
    costs_cfg = backtest_costs(load_costs())
    slip_r = stop_overrun_mean(ledger)
    out = []
    for i in ideas:
        p = json.loads(i["payload_json"])
        contract = p.get("contract") or {}
        led = ledger.get(i["idea_id"])
        ev = events.get(i["idea_id"], [])
        first_card = next((_parse(at) for t, at in ev if t in CARD_EVENTS), None) or (_parse(ev[0][1]) if ev else None)
        option_type = contract.get("option_type")
        kind = i["kind"]
        side = option_type if kind == "OPTION" else f"STOCK_{(i['side'] or 'BUY').upper()}"
        rec = records.get(i["idea_id"]) or {}
        try:
            quote = json.loads(rec.get("quote_json") or "{}") or {}
            why = (json.loads(rec.get("confirmations_json") or "{}").get("group:execution") or {}).get("why") or ""
        except ValueError:
            quote, why = {}, ""
        lot = (led or {}).get("lot_size") or contract.get("lot_size")
        card = (led or {}).get("card_entry") or p.get("entry")
        stop = (led or {}).get("stop") or p.get("stop")
        row = {"id": i["idea_id"], "session": i["opened_session"], "symbol": i["symbol"], "kind": kind, "side": side,
               "label": contract.get("label") or i["symbol"], "strike": contract.get("strike"),
               "direction": direction_of(kind, i["side"], option_type), "is_index": i["symbol"] in INDEX_SPOT_NAMES,
               "family": i["family"], "status": i["status"], "entered": led is not None,
               "tradingsymbol": (led or {}).get("tradingsymbol") or contract.get("tradingsymbol"),
               "entry_at": _parse((led or {}).get("entry_at")), "card_at": first_card or _parse(i["entry_at"]),
               "card": card, "stop": stop, "lot": lot, "risk": abs(card - stop) if card and stop and card != stop else None,
               "fill": (led or {}).get("entry_fill"), "fill_basis": (led or {}).get("entry_fill_basis"),
               "spread_pct": spread_at_entry(quote if isinstance(quote, dict) else {}, why, cards.get(i["idea_id"])),
               "premium_per_lot": round(card * lot) if card and lot and kind == "OPTION" else None,
               "recorded": None, "todays": None}
        if led:
            hits = sum(t in TARGET_EVENTS for t, _ in ev) or (1 if any(t == "TARGET_HIT" for t, _ in ev) else 0)
            option_bars = None
            if kind == "OPTION" and bars is not None and row["tradingsymbol"] and row["entry_at"]:
                option_bars = bars.option(row["tradingsymbol"], row["entry_at"].date().isoformat())
            ledger_targets = json.loads(led["targets_json"] or "[]")
            recosted = recost(led, costs_cfg) if led["status"] == "CLOSED" and led["net_r"] is not None else None
            if recosted:
                row["recorded"] = {**recosted, "stored_net_r": led["net_r"], "exit_type": led["exit_type"],
                                   "exit": led["exit_fill"], "exit_basis": led["exit_fill_basis"], "exit_at": led.get("exit_at"),
                                   "hits": hits, "source": "LEDGER"}
            elif option_bars:
                walked = walk_option(row, option_bars, ledger_targets, params, costs_cfg)
                row["recorded"] = {**walked, "source": "REWALK"} if walked else None
            if option_bars and row["risk"]:
                staged = (i["family"] or "").startswith("STAGED")
                targets = [round(card + k * row["risk"], 2) for k in staged_r] if staged else ledger_targets
                walked = walk_option(row, option_bars, targets, params, costs_cfg)
                row["todays"] = {**walked, "source": "TODAYS_RULES"} if walked else None
            for key in ("recorded", "todays"):
                if row[key]:
                    row[key] = _stressed(row, row[key], slip_r)
        out.append(row)
    main.close()
    ledger_db.close()
    return out


def idea_sessions(root: Path, date_from: str, date_to: str) -> list[str]:
    """The sessions that hold stored ideas in the range."""
    main = _ro(Path(root) / "orchestrator-state" / "data" / "orchestrator.sqlite3")
    try:
        return [r[0] for r in main.execute("select distinct opened_session from ideas where opened_session between ? and ? "
                                           "order by 1", (date_from, date_to))]
    finally:
        main.close()


def card_facts(root: Path, date_from: str, date_to: str) -> dict[str, dict]:
    """T-3121: what the cards recorded beyond ``load_ideas``: {expiry, iv (the IV the reasons text states), oi (lots)}."""
    main = _ro(Path(root) / "orchestrator-state" / "data" / "orchestrator.sqlite3")
    try:
        out: dict[str, dict] = {"expiry": {}, "iv": {}, "oi": {}}
        for r in main.execute("select idea_id,payload_json from ideas where opened_session between ? and ?", (date_from, date_to)):
            p = json.loads(r["payload_json"])
            expiry = (p.get("contract") or {}).get("expiry")
            if expiry:
                out["expiry"][r["idea_id"]] = expiry
            found = re.search(r"\bIV (\d+(?:\.\d+)?)%", " ".join(p.get("reasons") or []))
            if found:
                out["iv"][r["idea_id"]] = float(found.group(1))
        for r in main.execute("select idea_id,oi_lots from idea_card_verdicts order by recorded_at"):
            if r["oi_lots"] is not None:
                out["oi"][r["idea_id"]] = float(r["oi_lots"])
        return out
    finally:
        main.close()


def attached_count(root: Path, date_from: str, date_to: str) -> int:
    """Ideas attached to a live idea (the notify log only): no symbol, contract or levels are stored, so none can run."""
    main = _ro(paths_of(root).ideas_db)
    try:
        return main.execute("select count(distinct idea_id) from idea_notify_log where reason='attached_to_live_idea' "
                            "and session between ? and ?", (date_from, date_to)).fetchone()[0]
    finally:
        main.close()


def facts_of(row: dict, config: dict) -> af.IdeaFacts | None:
    """The evaluator's input; None when the idea has no recorded time at all."""
    at = row["card_at"] if config["evaluate_at"] == "card" else (row["entry_at"] or row["card_at"])
    if at is None:
        return None
    return af.IdeaFacts(row["id"], row["symbol"], row["direction"], at, row["is_index"], row["spread_pct"], row["premium_per_lot"])


def evaluate_rows(rows: list[dict], bars_of, config: dict, nifty: list[Bar], memo: dict) -> list[dict]:
    """Each row with verdict, failed, no_data, conditions under ``config`` (validated here)."""
    cfg = af.validate_config(config)
    out = []
    for row in rows:
        facts = facts_of(row, cfg)
        if facts is None:
            result = {"verdict": af.UNKNOWN, "failed": [], "no_data": ["time"], "conditions": []}
        else:
            result = af.evaluate_idea(facts, bars_of(row["symbol"]), cfg, nifty, memo)
        out.append({**row, **result, "evaluated_at": facts.at.isoformat() if facts else None})
    return out


def _options(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["kind"] == "OPTION"]


def robustness(picked: list[dict], options: list[dict], report_day: str | None) -> dict:
    """The same figures without the day the setup was chosen on, without its best day, and without the single best idea
    of each sample."""
    out = {}
    for key in ("recorded", "todays"):
        priced = [r for r in picked if r.get(key)]
        rest = [r for r in priced if r["session"] != report_day]
        best = max(priced, key=lambda r: r[key]["net_r"]) if priced else None
        by_day: Counter = Counter()
        for r in priced:
            by_day[r["session"]] += r[key]["net_r"]
        best_day = max(by_day, key=by_day.get) if by_day else None
        out[key] = {"without_report_day": rep.group_line(rest, key),
                    "without_report_day_random": rep.random_pick_benchmark(rest, options, key),
                    "best_day": best_day,
                    "without_best_day": rep.group_line([r for r in priced if r["session"] != best_day], key),
                    "without_best_idea": rep.group_line([r for r in priced if r is not best], key)}
    return out


def reading_summary(rows: list[dict], report_day: str | None = None) -> dict:
    """One reading of the setup: the tables on both outcome samples, conditions, and the random-pick benchmark."""
    options = _options(rows)
    picked = [r for r in options if r["verdict"] == af.QUALIFIES]
    return {"verdicts": dict(Counter(r["verdict"] for r in rows)),
            "robustness": robustness(picked, options, report_day),
            "options_verdicts": dict(Counter(r["verdict"] for r in options)),
            "conditions": rep.condition_counts(rows),
            "as_recorded": rep.verdict_tables(options, "recorded"), "todays_rules": rep.verdict_tables(options, "todays"),
            "stocks_as_recorded": rep.group_line([r for r in rows if r["kind"] == "EQUITY" and r["verdict"] == af.QUALIFIES], "recorded"),
            "random_as_recorded": rep.random_pick_benchmark(picked, options, "recorded"),
            "random_todays_rules": rep.random_pick_benchmark(picked, options, "todays"),
            "fill_basis_qualifying": dict(Counter(r["fill_basis"] for r in picked if r["recorded"])),
            "outcome_source_qualifying": dict(Counter(r["recorded"]["source"] for r in picked if r["recorded"])),
            "unpriced_qualifying_entered": sum(1 for r in picked if r["entered"] and not r["recorded"]),
            "qualifying_not_entered": sum(1 for r in picked if not r["entered"]),
            "qualifying": [idea_line(r) for r in rows if r["verdict"] == af.QUALIFIES]}


def idea_line(r: dict) -> dict:
    rec, tod = r.get("recorded") or {}, r.get("todays") or {}
    return {"id": r["id"], "session": r["session"], "idea": r["label"], "side": r["side"], "family": r["family"],
            "at": r.get("evaluated_at"), "entered": r["entered"], "verdict": r["verdict"], "failed": r["failed"],
            "no_data": r["no_data"], "net_r": rec.get("net_r"), "net_rs": rec.get("net_rs"), "hits": rec.get("hits"),
            "exit": rec.get("exit_type"), "source": rec.get("source"), "fill_basis": r.get("fill_basis"),
            "todays_net_r": tod.get("net_r"), "todays_hits": tod.get("hits")}


def winners_check(rows: list[dict], day: str) -> list[dict]:
    """The owner's named winners of ``day``: every entered idea on each, with the condition states."""
    out = []
    for symbol, strike in WINNERS:
        for r in rows:
            if r["session"] != day or r["symbol"] != symbol or not r["entered"]:
                continue
            if strike is not None and str(int(r["strike"] or 0)) != strike:
                continue
            out.append({**idea_line(r), "conditions": {c["key"]: {"state": c["state"], "value": c["value"], "why": c["why"]}
                                                       for c in r["conditions"]}})
    return out


def run_grid(rows: list[dict], bars_of, nifty: list[Bar], memo: dict, report_day: str | None = None,
             base: dict | None = None) -> list[dict]:
    """The sensitivity grid on one sample of ideas; both outcome samples per combination. ``base``: a setup, whose nearby
    settings are the grid (the other settings stay as set); none = the fixed GRID on the defaults. A combination the setup
    makes impossible (slow line not above the fast one) is left out, not counted."""
    out = []
    config = base or af.DEFAULT_CONFIG
    fast = config["ema"]["fast"]
    for combo in product(*(nearby_grid(base) if base else GRID).values()):
        if combo[0] <= fast:
            continue
        evaluated = _options(evaluate_rows(rows, bars_of, with_grid(config, combo), nifty, memo))
        picked = [r for r in evaluated if r["verdict"] == af.QUALIFIES]
        rec, tod = rep.group_line(picked, "recorded"), rep.group_line(picked, "todays")
        rest = rep.group_line([r for r in picked if r["session"] != report_day], "recorded")
        out.append({"variant": grid_name(*combo, fast=fast), "qualify": len(picked),
                    "settings": {"slow": combo[0], "min_ratio": combo[1], "cross_within": combo[2],
                                 "supertrends": [list(s) for s in combo[3]]},
                    "without_report_day": {k: rest.get(k) for k in ("priced", "mean_r", "ci95")},
                    "winners_caught": [w["idea"] for w in winners_check(evaluated, report_day) if w["verdict"] == af.QUALIFIES]
                    if report_day else [],
                    "recorded": {k: rec.get(k) for k in ("priced", "sessions", "t1", "t2", "t3", "stopped", "mean_r", "ci95", "sum_r", "rs_total", "stress_r")},
                    "todays": {k: tod.get(k) for k in ("priced", "sessions", "mean_r", "ci95", "sum_r", "stress_r")},
                    "ce_mean_r": rep.group_line([r for r in picked if r["side"] == "CE"], "recorded").get("mean_r"),
                    "pe_mean_r": rep.group_line([r for r in picked if r["side"] == "PE"], "recorded").get("mean_r"),
                    "random": rep.random_pick_benchmark(picked, evaluated, "recorded", draws=500)})
    return out


def extras_coverage(rows: list[dict], bars_of, nifty: list[Bar], memo: dict) -> dict:
    """Is the data there for each extra filter? Condition counts only: no outcome is read, so this is not a trial."""
    cfg = copy.deepcopy(af.DEFAULT_CONFIG)
    for extra in cfg["extras"].values():
        extra["enabled"] = True
    counts = rep.condition_counts(evaluate_rows(rows, bars_of, cfg, nifty, memo))
    return {k: {s: v[s] for s in ("pass", "fail", "no data")} for k, v in counts.items() if k in cfg["extras"]}


def source_counts(rows: list[dict], bars: RecordedBars) -> dict:
    return dict(Counter((bars.sources.get(r["symbol"]) or {}).get(r["session"], "MISSING") for r in rows))


def run(root, date_from: str, date_to: str, config: dict | None = None, report_day: str | None = None,
        grid: bool = False, single: bool = False) -> dict:
    """The whole lab on one copy of the data; returns the result (the job's call; nothing is written here). ``root``: a
    copy's folder or ``DataPaths``. ``single``: ``config`` as it stands is the one reading, and the grid is the settings
    around it; otherwise the three fixed readings of the owner's sentence and the fixed grid."""
    cfg = af.validate_config(config)
    root = paths_of(root)
    main = _ro(root.ideas_db)
    sessions = [r[0] for r in main.execute("select distinct opened_session from ideas where opened_session between ? and ? "
                                           "order by 1", (date_from, date_to))]
    main.close()
    bars = RecordedBars(root, sessions)
    rows = load_ideas(root, date_from, date_to, bars)
    memo: dict = {}
    nifty = bars.underlying("NIFTY")
    bars_of = bars.underlying
    evaluated = {}
    readings = {SINGLE_READING: {}} if single else READINGS
    for name, change in readings.items():
        merged = copy.deepcopy(cfg)
        merged["supertrend"].update(change.get("supertrend", {}))
        evaluated[name] = evaluate_rows(rows, bars_of, merged, nifty, memo)
    default = next(iter(readings))
    result = {"label": LABEL, "ticket": TICKET, "from": date_from, "to": date_to, "sessions": sessions, "config": cfg,
              "counts": {"ideas": len(rows), "kinds": dict(Counter(r["kind"] for r in rows)),
                         "entered": sum(r["entered"] for r in rows),
                         "options_entered": sum(r["entered"] and r["kind"] == "OPTION" for r in rows),
                         "options_priced_recorded": sum(bool(r["recorded"]) and r["kind"] == "OPTION" for r in rows),
                         "options_priced_todays": sum(bool(r["todays"]) and r["kind"] == "OPTION" for r in rows),
                         "attached_not_evaluable": attached_count(root, date_from, date_to)},
              "bars_source_by_idea": source_counts(rows, bars),
              "premium_label": "REAL recorded option premiums (paper candle-touch fills); no modelled premium",
              "index_volume_label": FUT_VOLUME,
              "readings": {name: reading_summary(ev, report_day) for name, ev in evaluated.items()},
              "ideas": [idea_line(r) for r in evaluated[default]]}
    if report_day:
        day_rows = {name: [r for r in ev if r["session"] == report_day] for name, ev in evaluated.items()}
        result["day"] = {"session": report_day, "ideas": len(day_rows[default]),
                         "readings": {name: reading_summary(ev) for name, ev in day_rows.items()},
                         "winners": winners_check(day_rows[default], report_day),
                         "attached_not_evaluable": attached_count(root, report_day, report_day)}
    if grid:
        result["grid"] = run_grid(rows, bars_of, nifty, memo, report_day, cfg if single else None)
        at_card = evaluate_rows(rows, bars_of, {**cfg, "evaluate_at": "card"}, nifty, memo)
        result["at_card"] = {"verdicts": dict(Counter(r["verdict"] for r in _options(at_card))),
                             "as_recorded": rep.group_line([r for r in _options(at_card) if r["verdict"] == af.QUALIFIES], "recorded")}
        result["extras_coverage"] = extras_coverage(rows, bars_of, nifty, memo)
        result["combinations_tried"] = len(VARIANTS)
    return result


def _reading_text(summary: dict, lines: list[str]) -> None:
    lines.append(f"Verdicts, option ideas: {summary['options_verdicts']}")
    lines += rep.text_tables(summary["as_recorded"], "AS RECORDED (ledger, else re-walk; 1 lot)")
    lines += rep.text_tables({"all": summary["todays_rules"]["all"]}, "TODAY'S RULES (re-walk)")
    lines.append(f"Against random picks, same session and side: recorded {summary['random_as_recorded']}; "
                 f"today's rules {summary['random_todays_rules']}")
    robust = summary["robustness"]["recorded"]
    lines.append(rep.text_line("without the report day", robust["without_report_day"]))
    lines.append(rep.text_line("without the best idea", robust["without_best_idea"]))
    lines.append(f"Without the report day against random picks: {robust['without_report_day_random']}")
    lines.append(f"Stock (cash) ideas that qualify, as recorded: {rep.text_line('stocks', summary['stocks_as_recorded'])}")
    lines.append("Conditions (all ideas): pass / fail / no data / alone stopped the idea")
    for key, c in sorted(summary["conditions"].items()):
        lines.append(f"  {key:28}{c['pass']:>6}{c['fail']:>6}{c['no data']:>6}{c['only_failure']:>6}")
    lines.append(f"Qualifying entered without a price: {summary['unpriced_qualifying_entered']}; qualifying never entered: "
                 f"{summary['qualifying_not_entered']}; fills {summary['fill_basis_qualifying']}; outcome source {summary['outcome_source_qualifying']}")
    lines.append("Qualifying ideas:")
    for q in summary["qualifying"][:80]:
        lines.append(f"  {q['session']} {str(q['at'])[11:16]} {q['idea'][:26]:26} entered {str(q['entered'])[0]} hits {q['hits']} "
                     f"exit {q['exit']} netR {q['net_r']} Rs {q['net_rs']} today's netR {q['todays_net_r']}")


def to_text(result: dict) -> str:
    lines = [f"ALERT FILTER LAB ({TICKET}) {result['from']} .. {result['to']}", result["label"], "",
             f"Counts: {result['counts']}", f"Bars source per idea: {result['bars_source_by_idea']}",
             f"Premiums: {result['premium_label']}", f"Index volume: {result['index_volume_label']}", ""]
    if result.get("day"):
        day = result["day"]
        lines.append(f"=== {day['session']} alone ({day['ideas']} stored ideas, {day['attached_not_evaluable']} attached not evaluable) ===")
        for name, summary in day["readings"].items():
            lines += ["", f"--- Reading {name} ---"]
            _reading_text(summary, lines)
        lines += ["", "Named winners:"]
        for w in day["winners"]:
            states = ", ".join(f"{k} {v['state']}" + (f" {v['value']}" if k == "volume" and v["value"] else "")
                               for k, v in w["conditions"].items())
            lines.append(f"  {w['idea'][:26]:26} at {str(w['at'])[11:16]} {w['verdict']} netR {w['net_r']} Rs {w['net_rs']} | {states}")
        lines.append("")
    lines.append(f"=== All sessions ({len(result['sessions'])}) ===")
    for name, summary in result["readings"].items():
        lines += ["", f"--- Reading {name} ---"]
        _reading_text(summary, lines)
    if result.get("grid"):
        lines += ["", f"=== Sensitivity grid: {len(result['grid'])} combinations (of {result['combinations_tried']} tried in all), as recorded ==="]
        lines.append(f"{'variant':38}{'qual':>5}{'priced':>7}{'ses':>4}{'T1':>4}{'stop':>5}{'meanR':>8}{'95% CI':>16}{'sumR':>7}{'Rs':>9}{'stress':>8}{'todayR':>8}{'randR':>7}{'p>=':>6}{'exDayR':>8}{'won':>4}")
        for g in result["grid"]:
            r, t, b = g["recorded"], g["todays"], g["random"] or {}
            ci = f"[{r['ci95'][0]:+.2f},{r['ci95'][1]:+.2f}]" if r.get("ci95") else "-"
            lines.append(f"{g['variant']:38}{g['qualify']:>5}{r['priced']:>7}{r['sessions']:>4}{str(r.get('t1','-')):>4}{str(r.get('stopped','-')):>5}"
                         f"{str(r.get('mean_r','-')):>8}{ci:>16}{str(r.get('sum_r','-')):>7}{str(r.get('rs_total','-')):>9}{str(r.get('stress_r','-')):>8}"
                         f"{str(t.get('mean_r','-')):>8}{str(b.get('random_mean_r','-')):>7}{str(b.get('share_at_least','-')):>6}"
                         f"{str(g['without_report_day'].get('mean_r','-')):>8}{len(g['winners_caught']):>4}")
        lines += ["", f"At the first card instead of entry: {result['at_card']['verdicts']}; {result['at_card']['as_recorded']}",
                  f"Extras: data coverage only, no outcome read: {result['extras_coverage']}"]
    return "\n".join(lines) + "\n"


def register_trials(config_version: str, evaluated_at: str = "2026-11-06") -> int:
    """Every tried combination in the study register, marked exploratory (the setup was chosen after seeing 6 Nov)."""
    from backtest import trial_ledger
    rows = trial_ledger.study_rows_for(TICKET, "backtest.tools.alert_filter_lab", ["REAL_OPTION"], evaluated_at, config_version,
                                       FAMILY, VARIANTS)
    return trial_ledger.register([{**r, "exploratory": True} for r in rows])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path)
    parser.add_argument("--from", dest="date_from")
    parser.add_argument("--to", dest="date_to")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--report-day")
    parser.add_argument("--grid", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--txt", type=Path)
    parser.add_argument("--register")
    args = parser.parse_args()
    if args.register:
        print(f"registered {register_trials(args.register)} of {len(VARIANTS)} variants")
        return
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else None
    result = run(args.data, args.date_from, args.date_to, config, args.report_day, args.grid)
    args.out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    if args.txt:
        args.txt.write_text(to_text(result), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
