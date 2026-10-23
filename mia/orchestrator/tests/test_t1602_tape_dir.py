"""T-1602: one setting names the quote-tape folder for every writer and reader. 23 Oct production: the nightly paper
ledger and alert review in the jobs container recorded the tape UNAVAILABLE although the files were on disk (the reader
looked for per-service variables the container did not set). SIMULATED tape lines; no network."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

from orchestrator import session_outcomes
from quote_tape import DESK_TAPE_FILE, IST, TAPE_DIR_ENV, TAPE_FILE, QuoteTape

DAY = date(2026, 10, 23)
SYM = "NIFTY26OCT25000PE"


def body(hms: str) -> dict:
    return {"tradingsymbol": SYM, "source": "KITE_LIVE",
            "timestamp": datetime.combine(DAY, time.fromisoformat(hms), IST).isoformat(),
            "leg": {"bidprice": 101.0, "askPrice": 101.5, "lastPrice": 101.2, "totalTradedVolume": 9e5}}


@pytest.fixture(autouse=True)
def _fresh_cache():
    session_outcomes.clear_tape_cache()
    yield
    session_outcomes.clear_tape_cache()


def test_writers_and_the_nightly_reader_use_the_one_variable(tmp_path, monkeypatch):
    monkeypatch.setenv(TAPE_DIR_ENV, str(tmp_path))
    at = datetime.combine(DAY, time(10, 0), IST)
    assert QuoteTape.from_env().record(body("10:00:00"), at)                  # Insight's option_quotes
    assert QuoteTape.from_env(DESK_TAPE_FILE).record(body("10:00:05"), at)    # the liquidity gate's desk_quotes
    assert (tmp_path / DAY.isoformat() / TAPE_FILE).is_file() and (tmp_path / DAY.isoformat() / DESK_TAPE_FILE).is_file()
    tape, basis = session_outcomes.session_tape(DAY)
    assert basis["status"] == "OK" and basis["files"] == 2 and tape.symbols == [SYM]


def test_an_unconfigured_reader_says_the_folder_is_not_set_not_that_the_tape_is_missing(tmp_path, monkeypatch):
    monkeypatch.delenv(TAPE_DIR_ENV, raising=False)
    tape, basis = session_outcomes.session_tape(DAY)
    assert tape is None and basis["status"] == "UNAVAILABLE" and f"{TAPE_DIR_ENV} is not set" in basis["reason"]
    monkeypatch.setenv(TAPE_DIR_ENV, str(tmp_path))
    tape, basis = session_outcomes.session_tape(DAY)
    assert tape is None and basis["reason"] == "no quote tape for this session"
