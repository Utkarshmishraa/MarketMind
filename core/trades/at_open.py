"""T-2764 (owner 4 Nov 2026): each held position's expected value change at the implied NIFTY open.

ONE estimate: market-data's GIFT NIFTY implied open (GET /api/market/gift-nifty, market_data/gift_nifty.py), read here
and never recomputed. Per open leg, the underlying is moved by the implied gap and the leg is re-valued:
  * option: delta and gamma (Black-Scholes, shared.contracts.option_facts; the Greeks are MODELLED) at the leg's entry
    implied volatility the rule levels were priced with, or, when that is unknown, the IV solved from the leg's own last
    option price (``iv_source`` says which);
  * future: one point per point of the underlying; equity: the price moves by the gap.
The underlying's price is the data collector's live quote, or off-market market-data's last price (an index's
last-session close from GET /api/market/indices, a stock's last traded price from GET /api/market/quotes;
``spot_source`` says which). Market-data stays the one owner of prices: no Kite call here.
Beta (T-2813): the NIFTY gap moves another underlying by its measured gap beta (config/gap_beta.yaml, RESEARCH, a
2-year study; stocks shrunk halfway toward 1), and the leg's range widens by that underlying's residual band. An
underlying the file does not hold keeps an ASSUMED beta of 1, said on the leg (``assumption``) and counted on the
block (``legs_assumed_beta``); one whose gap NIFTY explains little (r2 below low_r2_below) says so on the leg.
The band is the same arithmetic at the two ends of the estimate's range (plus the residual band). RESEARCH until
the estimate is proven; advisory only: nothing here sizes, approves or places anything.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

import httpx

from shared.contracts import option_facts
from shared.contracts import market_data_client
from shared.contracts.kite_names import index_root, option_is_index
from shared.contracts.numeric import to_float

PATH = "/api/market/gift-nifty"
INDICES_PATH = "/api/market/indices"
QUOTES_PATH = "/api/market/quotes"
CACHE_SECONDS = 60.0         # technical bound: the estimate changes at most every 5 min (loop.gift_nifty)
BASIS = {"OPTION": "delta + gamma (modelled), underlying moved by the implied gap",
         "FUTURE": "one point per point of the underlying, moved by the implied gap",
         "EQUITY": "price moved by the implied gap"}
BETA_ASSUMPTION = "NIFTY's gap applied at an assumed beta of 1 (no beta is measured)"
LOW_R2_ASSUMPTION = "NIFTY's gap explains little of this stock's open"
GAP_BETA_PATH = Path(__file__).resolve().parents[1] / "config" / "gap_beta.yaml"
IV_ENTRY, IV_FROM_PRICE = "entry IV of the rule levels", "IV from last option price"


def _base() -> str:
    return market_data_client.base_url()   # T-2643: the one market-data URL rule


def _start_thread(fn) -> None:
    threading.Thread(target=fn, name="at-open-refresh", daemon=True).start()


class EstimateReader:
    """market-data's estimate, at most one read per CACHE_SECONDS (a failed read is its reason, kept as long).
    T-2774 (live 5 Nov: the positions read 301-379 ms p95 against 300 ms, p50 ~30 ms): an expired estimate made the
    positions build wait for market-data's answer once a minute. Now only the first read waits; afterwards the kept
    answer is served at once (its ``read_at`` says when it was read) while ONE background read replaces it."""

    def __init__(self, base: str | None = None, transport: httpx.BaseTransport | None = None, clock=time.monotonic,
                 spawn=_start_thread):
        self.base = (base or _base()).strip().rstrip("/")
        self.transport, self.clock, self.spawn = transport, clock, spawn
        self._kept: tuple[float, dict] | None = None
        self._lock = threading.Lock()
        self._refreshing = False

    def _read(self) -> dict:
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(3.0, connect=1.0)) as client:
                response = client.get(f"{self.base}{PATH}", headers={"X-MarketMind-Caller": "trades-at-open"})
            body = response.json() if response.status_code == 200 else {
                "status": "UNAVAILABLE", "reason": f"market-data answered HTTP {response.status_code}"}
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            body = {"status": "UNAVAILABLE", "reason": f"GIFT NIFTY estimate not readable ({type(exc).__name__})"}
        body = body if isinstance(body, dict) else {"status": "UNAVAILABLE"}
        return {**body, "read_at": datetime.now(timezone.utc).isoformat()}

    def _refresh(self) -> None:
        try:
            body = self._read()
            with self._lock:
                self._kept = (self.clock(), body)
        finally:
            with self._lock:
                self._refreshing = False

    def get(self) -> dict:
        with self._lock:
            kept = self._kept
            if kept is not None:
                if self.clock() - kept[0] >= CACHE_SECONDS and not self._refreshing:
                    self._refreshing = True
                    start = True
                else:
                    start = False
            else:
                start = False
        if kept is not None:
            if start:
                self.spawn(self._refresh)
            return kept[1]
        with self._lock:   # nothing held yet: this read waits for the first answer (one at a time)
            if self._kept is None:
                self._kept = (self.clock(), self._read())
            return self._kept[1]


class SpotReader:
    """Off-market underlying prices from market-data (no Kite call here): an index's last-session close from the index
    list, a stock's last traded price from the quote batch. Each answer {price, source} or {reason} is kept
    CACHE_SECONDS; a quote still being fetched by market-data is not kept (asked again on the next read)."""

    def __init__(self, base: str | None = None, transport: httpx.BaseTransport | None = None, clock=time.monotonic,
                 spawn=_start_thread):
        self.base = (base or _base()).strip().rstrip("/")
        self.transport, self.clock, self.spawn = transport, clock, spawn
        self._kept: dict[str, tuple[float, dict]] = {}
        self._lock = threading.Lock()
        self._refreshing: set[str] = set()

    def _client(self) -> httpx.Client:
        return httpx.Client(transport=self.transport, timeout=httpx.Timeout(3.0, connect=1.0),
                            headers={"X-MarketMind-Caller": "trades-at-open"})

    def _indices(self, roots: set[str]) -> dict[str, dict]:
        try:
            with self._client() as client:
                response = client.get(f"{self.base}{INDICES_PATH}")
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            return {r: {"reason": f"market-data index list not readable ({type(exc).__name__})"} for r in roots}
        if not isinstance(body, dict):
            return {r: {"reason": f"market-data index list answered HTTP {response.status_code}"} for r in roots}
        rows = {str(row.get("symbol") or "").upper(): row for row in body.get("indices") or [] if isinstance(row, dict)}
        out = {}
        for root in roots:
            row = rows.get(root) or {}
            last = row.get("last_session") if isinstance(row.get("last_session"), dict) else {}
            close = to_float(last.get("close"))
            out[root] = ({"price": close, "source": f"{root} last-session close {last.get('date')} (market-data)",
                          "kind": "close", "date": last.get("date")}
                         if close and close > 0 else
                         {"reason": row.get("last_session_reason") or f"market-data has no last close for {root}"})
        return out

    def _stocks(self, names: set[str]) -> tuple[dict[str, dict], set[str]]:
        wanted = {name: f"NSE:{name}" for name in names}
        try:
            with self._client() as client:
                response = client.get(f"{self.base}{QUOTES_PATH}", params=[("symbols", s) for s in wanted.values()])
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            return {n: {"reason": f"market-data quote not readable ({type(exc).__name__})"} for n in names}, set()
        if not isinstance(body, dict):
            return {n: {"reason": f"market-data quotes answered HTTP {response.status_code}"} for n in names}, set()
        quotes, pending = body.get("quotes") or {}, set(body.get("pending") or [])
        out, waiting = {}, set()
        for name, key in wanted.items():
            price = to_float((quotes.get(key) or {}).get("last_price"))
            if price and price > 0:
                out[name] = {"price": price, "source": f"{name} last traded price (market-data quote)", "kind": "last_trade"}
            elif key in pending:
                out[name] = {"reason": f"market-data is still fetching the {name} quote"}
                waiting.add(name)
            else:
                out[name] = {"reason": f"market-data has no last price for {name}"}
        return out, waiting

    def _fetch(self, names: set[str]) -> tuple[dict[str, dict], set[str]]:
        """market-data's answers for these names and the names it is still fetching (never kept)."""
        roots = {n: index_root(n) for n in names}
        got: dict[str, dict] = {}
        waiting: set[str] = set()
        if any(roots.values()):
            by_root = self._indices({r for r in roots.values() if r})
            got.update({n: by_root[r] for n, r in roots.items() if r})
        stocks = {n for n, r in roots.items() if not r}
        if stocks:
            answered, waiting = self._stocks(stocks)
            got.update(answered)
        return got, waiting

    def _keep(self, got: dict[str, dict], waiting: set[str], at: float) -> None:
        for name, answer in got.items():
            if name not in waiting:
                self._kept[name] = (at, answer)

    def _refresh(self, names: set[str]) -> None:
        try:
            got, waiting = self._fetch(names)
            with self._lock:
                self._keep(got, waiting, self.clock())
        finally:
            with self._lock:
                self._refreshing -= names

    def get(self, underlyings) -> dict[str, dict]:
        """{underlying: {price, source} | {reason}} for the names given (index aliases or NSE stock symbols).
        T-2774: a name held from an earlier read is served at once; when it is older than CACHE_SECONDS ONE background
        read replaces it. Only a name never answered yet (or still being fetched by market-data) is read while the
        caller waits."""
        names = {str(u).strip().upper() for u in underlyings if u}
        with self._lock:
            now = self.clock()
            held = {n: kept for n in names if (kept := self._kept.get(n))}
            expired = {n for n, kept in held.items() if now - kept[0] >= CACHE_SECONDS} - self._refreshing
            self._refreshing |= expired
            todo = names - set(held)
        if expired:
            self.spawn(lambda: self._refresh(expired))
        out = {n: kept[1] for n, kept in held.items()}
        if todo:
            with self._lock:
                got, waiting = self._fetch(todo)
                self._keep(got, waiting, self.clock())
            out.update(got)
        return out


def _direction(view: dict) -> tuple[float, float] | None:
    qty = to_float(view.get("quantity"))
    if not qty:
        return None
    sold = str(view.get("side") or "").upper() == "SELL" or qty < 0
    return (-1.0 if sold else 1.0), abs(qty)


def _expiry(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def leg_change(view: dict, gap_pct: float, now: datetime, rate: float,
               vol: float | None = None) -> tuple[float | None, str | None]:
    """(rupees, None) for ONE open leg if the underlying gaps by ``gap_pct`` %, or (None, why not). ``vol``: the leg's
    implied volatility (a fraction; see option_inputs)."""
    held = _direction(view)
    if held is None:
        return None, "no open quantity"
    sign, units = held
    kind = str(view.get("kind") or "").upper()
    if kind in ("EQUITY", "FUTURE"):
        price = to_float(view.get("ltp"))
        return (None, "no last price") if not price else (round(sign * units * price * gap_pct / 100, 2), None)
    if kind != "OPTION":
        return None, f"{kind or 'this'} leg is not modelled"
    spot, strike = to_float(view.get("underlying_ltp")), to_float(view.get("strike"))
    side, expiry = view.get("option_type"), _expiry(view.get("expiry"))
    vol = to_float(vol)
    if not (spot and strike and side in ("CE", "PE") and expiry):
        return None, "underlying price, strike or expiry unknown"
    if not vol or vol <= 0:
        return None, "no implied volatility for this leg (entry IV unknown): delta not modelled"
    index = option_is_index(view.get("underlying"), view.get("tradingsymbol"))   # T-3597
    if index is None:
        return None, "underlying unknown (index or stock option): expiry instant not known"
    years = option_facts.years_between(now, expiry, index=index)
    if years <= 0:
        return None, "the contract expires before the next open"
    delta = option_facts.bs_delta(spot, strike, years, vol, rate, side)
    gamma = option_facts.bs_gamma(spot, strike, years, vol, rate)
    move = spot * gap_pct / 100
    return round(sign * units * (delta * move + 0.5 * gamma * move * move), 2), None


def option_inputs(item: dict, entry_vol, spots: dict, now: datetime, rate: float) -> tuple[dict, dict]:
    """(the leg with its spot filled, the inputs block {spot, spot_source, spot_kind live / close / last_trade, spot_date
    of a close, iv, iv_source, ...}) for an option leg (owner 5 Nov 03:08: the page says "from its 4 Nov close" from
    these fields, never by reading the source sentence): the
    collector's live underlying price, else market-data's last price (``spots``); the entry IV, else the IV solved from
    the leg's own last option price at that spot. Missing pieces keep their reason."""
    leg, inputs = dict(item), {"price_basis": PRICE_BASIS}
    spot = to_float(item.get("underlying_ltp"))
    if spot and spot > 0:
        inputs.update(spot=spot, spot_source="live underlying quote (data collector)", spot_kind="live")
    else:
        answer = spots.get(str(item.get("underlying") or "").strip().upper()) or {}
        spot = to_float(answer.get("price"))
        if spot and spot > 0:
            leg["underlying_ltp"] = spot
            inputs.update(spot=spot, spot_source=answer.get("source"),
                          **{f"spot_{k}": answer[k] for k in ("kind", "date") if answer.get(k)})
        else:
            inputs["spot_reason"] = answer.get("reason") or item.get("underlying_reason") or "underlying price unknown"
    vol = to_float(entry_vol)
    if vol and vol > 0:
        inputs.update(iv=round(vol, 4), iv_source=IV_ENTRY)
    else:
        price, strike, expiry = to_float(item.get("ltp")), to_float(item.get("strike")), _expiry(item.get("expiry"))
        side = item.get("option_type")
        index = option_is_index(item.get("underlying"), item.get("tradingsymbol"))   # T-3597
        years = option_facts.years_between(now, expiry, index=index) if expiry and index is not None else 0.0
        solved = (option_facts.implied_vol(price, spot, strike, years, rate, side)
                  if price and price > 0 and spot and strike and side in ("CE", "PE") and years > 0 else None)
        if solved:
            inputs.update(iv=round(solved, 4), iv_source=IV_FROM_PRICE, option_price=price)
        else:
            inputs["iv_reason"] = ("entry IV unknown and no IV solves from the last option price"
                                   if spot else "entry IV unknown (no underlying price to solve one)")
    return leg, inputs


def gap_betas() -> dict:
    """config/gap_beta.yaml {underlyings: {NAME: {beta, band_pct, r2}}, low_r2_below, ...}: the shared read-only
    config view."""
    from config_cache import load_yaml_view
    return load_yaml_view(GAP_BETA_PATH) or {}


def underlying_name(item: dict) -> str:
    """The canonical underlying of a leg (an index root such as NIFTY, else the stock symbol), upper case."""
    kind = str(item.get("kind") or "").upper()
    name = item.get("underlying") if kind in ("OPTION", "FUTURE") else (item.get("underlying")
                                                                       or item.get("tradingsymbol"))
    root = index_root(name)
    return str(root or name or "").strip().upper()


def leg_beta(item: dict) -> tuple[float, list[float] | None, str | None, bool]:
    """(beta, residual band [lo, hi] in % or None, assumption text or None, assumed beta 1) for a leg: NIFTY moves by
    its own gap; an underlying in config/gap_beta.yaml by its measured beta (a low r2 said on the leg); any other at
    beta 1, said as assumed."""
    name = underlying_name(item)
    if name == "NIFTY":
        return 1.0, None, None, False
    cfg = gap_betas()
    row = (cfg.get("underlyings") or {}).get(name)
    beta = to_float((row or {}).get("beta"))
    if beta is None:
        return 1.0, None, BETA_ASSUMPTION, True
    band = row.get("band_pct")
    band = [float(band[0]), float(band[1])] if isinstance(band, (list, tuple)) and len(band) == 2 else None
    r2 = to_float(row.get("r2"))
    low = r2 is not None and r2 < float(cfg.get("low_r2_below", 0))
    return beta, band, (LOW_R2_ASSUMPTION if low else None), False


def needed_spots(items: list[dict]) -> set[str]:
    """The underlyings of open option legs that have no live underlying price (asked of SpotReader)."""
    return {str(i.get("underlying")).strip().upper() for i in items
            if i.get("status") == "OPEN" and str(i.get("kind") or "").upper() == "OPTION" and i.get("underlying")
            and not (to_float(i.get("underlying_ltp")) or 0) > 0}


UNDERLYING_AT_LABEL = "model estimate"
# T-3785: trades has no fresh call/put pair or future of the leg's expiry, and the entry IV it reuses was solved on the
# spot at the rate by the idea engine, so its option numbers stay on that basis and say so (approximate).
PRICE_BASIS = option_facts.FORWARD_WORDS[option_facts.FORWARD_SPOT]
UNDERLYING_AT_BASIS = ("the underlying level at which the option's Black-Scholes price equals the level (inverted at "
                       "the time now and the IV shown, shared.contracts.option_facts); changes with IV and time; "
                       + PRICE_BASIS)


def _ladder_prices(item: dict) -> list[float]:
    """Every premium the Targets & stop table shows for an open option leg (targets, the stop in force, the rule stop
    and its trail, the stop at entry, your plan / GTT levels, the entry and the price now)."""
    lv = item.get("levels") if isinstance(item.get("levels"), dict) else {}
    force = ((item.get("level_sources") or {}).get("in_force") or {}) if isinstance(item.get("level_sources"), dict) else {}
    plan = item.get("user_plan") if isinstance(item.get("user_plan"), dict) else {}
    gtt = item.get("broker_gtt") if isinstance(item.get("broker_gtt"), dict) else {}
    values = [*(lv.get("targets") or []), lv.get("stop"), lv.get("current_stop"), lv.get("trailing_stop"),
              force.get("stop"), plan.get("stop"), *(plan.get("targets") or []),
              *[t.get("trigger") for t in gtt.get("triggers") or [] if isinstance(t, dict)],
              item.get("avg_price"), item.get("ltp")]
    return sorted({round(v, 2) for v in (to_float(x) for x in values) if v is not None and v > 0})


def attach_underlying_at(items: list[dict], now: datetime, vols: dict | None = None, spots: dict | None = None) -> None:
    """Owner 5 Nov 2026 ("the value of NIFTY at which each target will be hit"): each OPEN option leg gains
    ``underlying_at`` {name, label, basis, inputs, levels: [{premium, underlying}]} — its OWN underlying (NIFTY,
    BANKNIFTY, a stock) at which the premium reaches each level of its table, from the same inputs as the expected
    open (option_inputs: the live or last underlying price, the entry IV else the IV from the last price) — or
    {name, unavailable} with the reason. MODELLED, information only."""
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    for item in items:
        if item.get("status") != "OPEN" or str(item.get("kind") or "").upper() != "OPTION":
            continue
        name = str(item.get("underlying") or "underlying")
        _, inputs = option_inputs(item, (vols or {}).get(item.get("id")), spots or {}, now, rate)
        strike, side, expiry = to_float(item.get("strike")), item.get("option_type"), _expiry(item.get("expiry"))
        index = option_is_index(item.get("underlying"), item.get("tradingsymbol"))   # T-3597
        vol = to_float(inputs.get("iv"))
        years = option_facts.years_between(now, expiry, index=index) if expiry and index is not None else 0.0
        why = (inputs.get("spot_reason") if not inputs.get("spot") else inputs.get("iv_reason") if not vol
               else "strike, option type or expiry unknown" if not (strike and side in ("CE", "PE") and years > 0)
               else None)
        if why:
            item["underlying_at"] = {"name": name, "label": UNDERLYING_AT_LABEL, "unavailable": why}
            continue
        # Owner 5 Nov 03:40 (live: the Now row read NIFTY 23,888 against its 23,960.60 close): the ladder is anchored on
        # the leg's own last price at the current underlying, so the Now row IS the underlying now; the IV that prices
        # the leg there (implied from its last premium) maps every other level. The entry IV only when that fails.
        ltp = to_float(item.get("ltp"))
        anchored = option_facts.implied_vol(ltp, inputs["spot"], strike, years, rate, side) if ltp else None
        if anchored:
            vol, inputs = anchored, {**inputs, "iv": round(anchored, 4), "iv_source": "IV from last option price"}
        levels = []
        for premium in _ladder_prices(item):
            spot = option_facts.spot_for_price(premium, strike, years, vol, rate, side)
            if spot is not None:
                levels.append({"premium": premium, "underlying": round(spot, 2)})
        item["underlying_at"] = {"name": name, "label": UNDERLYING_AT_LABEL, "basis": UNDERLYING_AT_BASIS,
                                 "inputs": inputs, "levels": levels}


def attach(items: list[dict], estimate: dict, now: datetime, vols: dict | None = None,
           spots: dict | None = None) -> dict:
    """Each OPEN item gains ``at_open`` {rupees, range_rupees, basis, label, inputs, assumption} or {unavailable}; the
    answer is the page's block: the estimate's line, label and the total of the legs that could be
    valued (with its band). ``spots``: SpotReader's answer for the legs without a live underlying price."""
    label = estimate.get("label") or "RESEARCH"
    block = {"status": estimate.get("status") or "UNAVAILABLE", "label": label, "line": estimate.get("line"),
             "reason": estimate.get("reason"), "target_session": estimate.get("target_session"),
             "basis_source": estimate.get("basis_source"),
             "read_at": estimate.get("read_at"),   # T-2774: when this service read the estimate (served while refreshed)
             "implied_gap_pct": estimate.get("implied_gap_pct"), "range_pct": estimate.get("range_pct"),
             "summary": estimate.get("summary"), "advisory": "advisory only, never an order",
             # owner 9 Nov 2026: the GIFT NIFTY price and its time for the Trades view's one GIFT line
             "gift_ltp": estimate.get("gift_ltp"), "gift_at": estimate.get("gift_at"),
             "rupees": None, "range_rupees": None, "legs_valued": 0, "legs_not_valued": 0, "legs_assumed_beta": 0}
    gap = to_float(estimate.get("implied_gap_pct"))
    if block["status"] != "OK" or gap is None:
        return block
    rng = estimate.get("range_pct") if isinstance(estimate.get("range_pct"), list) else None
    rate = option_facts.load_config()["model"]["risk_free_rate"]
    total, lo_sum, hi_sum, banded = 0.0, 0.0, 0.0, rng is not None
    for item in items:
        if item.get("status") != "OPEN":
            continue
        leg, inputs, vol = item, None, (vols or {}).get(item.get("id"))
        if str(item.get("kind") or "").upper() == "OPTION":
            leg, inputs = option_inputs(item, vol, spots or {}, now, rate)
            vol = inputs.get("iv")
        beta, band, assumed, beta_one = leg_beta(item)
        rupees, why = leg_change(leg, beta * gap, now, rate, vol)
        if rupees is None:
            if inputs and why and why.startswith("underlying") and inputs.get("spot_reason"):
                why = f"{why}: {inputs['spot_reason']}"
            elif inputs and why and why.startswith("no implied volatility") and inputs.get("iv_reason"):
                why = f"no implied volatility for this leg ({inputs['iv_reason']}): delta not modelled"
            item["at_open"] = {"unavailable": why, "label": label, **({"inputs": inputs} if inputs else {})}
            block["legs_not_valued"] += 1
            continue
        out = {"rupees": rupees, "range_rupees": None, "basis": BASIS.get(str(item.get("kind") or "").upper()),
               "label": label, "gap_pct": gap}
        if inputs:
            out["inputs"] = inputs
        if beta != 1.0 or band:
            out["beta"] = beta
            if band:
                out["band_pct"] = band
        if assumed is not None:
            out["assumption"] = assumed
        if beta_one:
            block["legs_assumed_beta"] += 1
        if rng:
            lo_hi = sorted(beta * float(end) for end in rng[:2])
            if band:
                lo_hi = [lo_hi[0] + band[0], lo_hi[1] + band[1]]
            ends = sorted(v for v in (leg_change(leg, end, now, rate, vol)[0] for end in lo_hi) if v is not None)
            if len(ends) == 2:
                out["range_rupees"] = ends
                lo_sum, hi_sum = lo_sum + ends[0], hi_sum + ends[1]
            else:
                banded = False
        item["at_open"] = out
        total += rupees
        block["legs_valued"] += 1
    if block["legs_valued"]:
        block["rupees"] = round(total, 2)
        block["range_rupees"] = [round(lo_sum, 2), round(hi_sum, 2)] if banded else None
    return block


# -- T-2959 (T-2767 remainder): the Holdings page's expected-open line --------------------------------------------------
# The demat holdings are equity legs of the same estimate: shares held (the server's ``quantity``, shares sold and not
# settled already excluded, T-2389) x last price x the underlying's gap, NIFTY's implied gap moved by the stock's own
# gap beta (leg_beta: config/gap_beta.yaml, RESEARCH; an unknown stock at an ASSUMED beta of 1, said and counted).
# ONE computation: each holding goes through attach() like an open equity leg; no second arithmetic.
HOLDINGS_AT_OPEN_PATH = "/api/trades/personal/holdings/at-open"


def holding_legs(rows: list[dict]) -> list[dict]:
    """Each holding with shares held as an OPEN equity leg for attach() (symbol, shares held, last price)."""
    legs = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or row.get("tradingsymbol") or "").strip().upper()
        qty = to_float(row.get("quantity"))
        if symbol and qty and qty > 0:
            legs.append({"id": f"holding:{symbol}", "status": "OPEN", "kind": "EQUITY", "side": "BUY",
                         "tradingsymbol": symbol, "quantity": qty, "ltp": row.get("ltp")})
    return legs


def holdings_at_open(rows: list[dict] | None, estimate: dict, now: datetime, read_error: str | None = None) -> dict:
    """The Holdings page's block: attach()'s total over the holdings (``rupees``, ``range_rupees``, ``legs_valued`` ...)
    plus ``holdings`` [{symbol, rupees, range_rupees, beta, assumption, ...} | {symbol, unavailable}]. A failed holdings
    read is the block's reason (no figure). RESEARCH, advisory only: nothing here sizes, approves or places anything."""
    if rows is None:
        block = attach([], {**estimate, "status": "UNAVAILABLE",
                            "reason": f"your holdings were not read ({read_error or 'no answer'})"}, now)
        block["holdings"] = []
        return block
    legs = holding_legs(rows)
    block = attach(legs, estimate, now)
    block["holdings"] = [{"symbol": leg["tradingsymbol"], **leg["at_open"]} for leg in legs if "at_open" in leg]
    return block


def holdings_router(tracker):
    """GET HOLDINGS_AT_OPEN_PATH: the server's holdings read (read-only, the Tracker's own _read_holdings) valued at the
    GIFT NIFTY implied open, through the Tracker's one cached estimate reader (PersonalTracker._at_open_reader)."""
    import asyncio
    from datetime import timezone

    from fastapi import APIRouter
    router = APIRouter()

    @router.get(HOLDINGS_AT_OPEN_PATH)
    async def holdings_expected_open() -> dict:
        owner = type(tracker)
        if getattr(owner, "_at_open_reader", None) is None:
            owner._at_open_reader, owner._at_open_spots = EstimateReader(), SpotReader()
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=1.0),
                                     headers={"X-MarketMind-Caller": "trades-at-open"}) as client:
            rows, error = await tracker._read_holdings(client)
        estimate = await asyncio.to_thread(owner._at_open_reader.get)
        return holdings_at_open(rows, estimate, datetime.now(timezone.utc), error)

    return router
