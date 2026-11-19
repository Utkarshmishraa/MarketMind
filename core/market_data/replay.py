"""T-827: Insight data in REPLAY: serves one recorded live session's option quotes at a replay clock, off-hours.

It answers the same option-quote routes and /health as the live service (the Orchestrator needs no new client), but
every body is labelled KITE_REPLAY / provider REPLAY with the recorded session date, /health says REPLAY (never a
VALID Kite token), and the module never imports the Kite client: no login, no token file, no broker call is possible
from this process. A contract that is not on the tape is ``invalid`` with the reason, never invented.

Run: ``uvicorn market_data.replay:app_from_env --factory`` with MIA_REPLAY_SESSION=YYYY-MM-DD, MIA_REPLAY_TAPE_DIR
(the live_sessions folder), optional MIA_REPLAY_START=HH:MM (default: that day's F&O open from shared.session) and
MIA_REPLAY_SPEED (default 1)."""
from __future__ import annotations

import os
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

import shared.session

from market_data.options import IST
from quote_tape import REPLAY_SOURCE, TAPE_FILES, TapeReplay
from shared.observability.http_chain import install_http_chain

MAX_REPLAY_QUOTES = 100   # the live route's per-call limit (chain.MAX_OPTION_QUOTES)


class ReplayClock:
    """Session time = start + elapsed wall time x speed. Monotonic, so a wall-clock change cannot move it."""

    def __init__(self, session: date, start: dtime | None = None, speed: float = 1.0, monotonic=time.monotonic):
        if speed <= 0:
            raise ValueError("replay speed must be positive")
        start = start or shared.session.load().open_time(session, "FO")
        if start is None:
            raise ValueError(f"no verified F&O session on {session}: give MIA_REPLAY_START")
        self.session, self.speed, self._monotonic = session, float(speed), monotonic
        self.start = datetime.combine(session, start, tzinfo=IST)
        self._t0 = monotonic()

    def now(self) -> datetime:
        return self.start + timedelta(seconds=(self._monotonic() - self._t0) * self.speed)


def create_replay_app(tape_dir: Path | str, clock: ReplayClock) -> FastAPI:
    session = clock.session.isoformat()
    folder = Path(tape_dir) / session
    paths = [folder / name for name in TAPE_FILES if (folder / name).exists()]   # Insight's and the Desk gate's tapes
    if not paths:
        raise FileNotFoundError(f"no recorded option-quote tape for {session} in {folder}")
    tape = TapeReplay(paths)
    label = f"REPLAY of {session}: recorded quotes, Kite is never contacted"
    app = FastAPI(title="Insight data (REPLAY)")
    # T-4131: the first app on the one HTTP chain (request lines, route budgets, error shape, security headers, body
    # limit); no telemetry client: the REPLAY process writes no Operations rows
    install_http_chain(app, service="market-data")
    app.state.tape, app.state.clock = tape, clock

    def replay_meta() -> dict:
        span = tape.span()
        return {"session": session, "clock": clock.now().isoformat(), "speed": clock.speed, "label": label,
                "contracts": len(tape.symbols), "bad_lines": tape.bad_lines,
                "recorded_from": span[0].isoformat() if span else None,
                "recorded_to": span[1].isoformat() if span else None}

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "insight-data", "provider": "REPLAY", "mode": "REPLAY",
                "kite_logged_in": False, "kite_token_present": False, "kite_token_state": "REPLAY",
                "kite_token_detail": label, "kite_login_timing": None, "last_error": None, "replay": replay_meta()}

    def quotes_for(symbols: list[str]) -> dict:
        wanted = list(dict.fromkeys(str(s or "").strip().upper() for s in symbols if str(s or "").strip()))
        if len(wanted) > MAX_REPLAY_QUOTES:
            raise HTTPException(400, f"At most {MAX_REPLAY_QUOTES} contracts per option-quotes call")
        now = clock.now()
        quotes, invalid, missing = {}, [], []
        for symbol in wanted:
            body = tape.quote_at(symbol, now)
            if body is not None:
                quotes[symbol] = body
            elif symbol in tape.symbols:
                missing.append(symbol)   # on the tape, but not yet at this replay time
            else:
                invalid.append({"tradingsymbol": symbol, "reason": f"{symbol} is not on the {session} tape"})
        return {"source": REPLAY_SOURCE if quotes else None, "provider": "REPLAY", "quotes": quotes,
                "invalid": invalid, "missing": missing, "pending": [], "replay": replay_meta()}

    @app.get("/api/market/option-quotes")
    async def option_quotes(ts: str = Query(default="", max_length=4096)):
        return quotes_for(ts.split(","))

    @app.get("/api/market/option-quote/{tradingsymbol}")
    async def option_quote(tradingsymbol: str):
        result = quotes_for([tradingsymbol])
        if result["invalid"]:
            raise HTTPException(400, result["invalid"][0]["reason"])
        if not result["quotes"]:
            raise HTTPException(404, f"No recorded quote for {tradingsymbol.upper()} yet at {result['replay']['clock']}")
        return next(iter(result["quotes"].values()))

    return app


def app_from_env() -> FastAPI:
    session = os.getenv("MIA_REPLAY_SESSION", "").strip()
    tape_dir = os.getenv("MIA_REPLAY_TAPE_DIR", "").strip()
    if not session or not tape_dir:
        raise RuntimeError("MIA_REPLAY_SESSION and MIA_REPLAY_TAPE_DIR are required for the REPLAY service")
    start_env = os.getenv("MIA_REPLAY_START", "").strip()
    start = dtime.fromisoformat(start_env) if start_env else None
    clock = ReplayClock(date.fromisoformat(session), start, float(os.getenv("MIA_REPLAY_SPEED", "1") or 1))
    return create_replay_app(tape_dir, clock)
