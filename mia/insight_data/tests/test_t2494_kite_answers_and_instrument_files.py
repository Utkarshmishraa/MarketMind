"""T-2494 (market-data ingestion audit, 31 Oct 2026): an unreadable Kite answer is a KiteError (callers handle it), an
empty instrument list is never stored as the day's, and the day's list and its compressed copy are written whole or not
at all. SIMULATED Kite (httpx.MockTransport / a scripted _get), fixed clocks, temporary folders."""
from __future__ import annotations

import asyncio
import gzip
from datetime import datetime

import httpx
import pytest

from insight_data import instrument_master
from insight_data import kite as kite_mod
from insight_data.kite import KiteClient, KiteError
from insight_data.options import IST
from insight_data.tests.test_t1767_g3_time_aware import DUMP, instruments  # noqa: F401 - fixture

MON_PREOPEN = datetime(2026, 10, 26, 9, 1, tzinfo=IST)


def _client(tmp_path, monkeypatch, body: bytes, content_type="application/json"):
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda: ("key", "token"))

    def answer(request):
        return httpx.Response(200, content=body, headers={"content-type": content_type})
    return KiteClient(tmp_path, client=httpx.AsyncClient(transport=httpx.MockTransport(answer)))


@pytest.mark.parametrize("body", [b"<html>502 Bad Gateway</html>", b'{"status": "succ', b'["not", "an", "object"]'])
def test_an_unreadable_kite_answer_is_a_kite_error(tmp_path, monkeypatch, body):
    client = _client(tmp_path, monkeypatch, body)
    # old code: ValueError / AttributeError escaped every caller that handles KiteError (the Recorder lost its minute)
    with pytest.raises(KiteError, match="unreadable"):
        asyncio.run(client._get("/quote", params=[("i", "NSE:INFY")]))


def test_an_empty_instrument_list_is_not_stored_as_the_days(instruments):
    client, state, calls, cache = instruments
    friday = cache / "instruments-NFO-2026-10-23.csv"
    friday.write_text(DUMP.format(lot=75), encoding="utf-8")
    state["now"], state["answer"] = MON_PREOPEN, "instrument_token,tradingsymbol,name,lot_size\n"   # header only
    rows = asyncio.run(client.instruments("NFO"))
    # old code: stored as Monday's file and served all day with no contract in it
    assert not (cache / "instruments-NFO-2026-10-26.csv").exists()
    assert rows[0]["lot_size"] == "75"
    assert client.instruments_list["NFO"] == {"day": "2026-10-23",
                                              "fallback_reason": "Kite returned an empty instrument list"}


def test_a_list_write_cut_off_leaves_no_days_file(instruments, monkeypatch):
    client, state, calls, cache = instruments
    state["now"] = MON_PREOPEN
    real_write = kite_mod.Path.write_text

    def cut_off(self, text, *args, **kwargs):
        real_write(self, text[: len(text) // 2], *args, **kwargs)
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(kite_mod.Path, "write_text", cut_off)
    with pytest.raises(OSError):
        asyncio.run(client.instruments("NFO"))
    monkeypatch.setattr(kite_mod.Path, "write_text", real_write)
    # old code: the half-written file was the day's list for every later read (and every restart) of the day
    assert not (cache / "instruments-NFO-2026-10-26.csv").exists()
    assert asyncio.run(client.instruments("NFO"))[0]["lot_size"] == "65"
    assert (cache / "instruments-NFO-2026-10-26.csv").read_text(encoding="utf-8") == DUMP.format(lot=65)


def test_a_compression_cut_off_keeps_the_complete_csv(tmp_path, monkeypatch):
    old = tmp_path / "instruments-NFO-2026-10-23.csv"
    old.write_text(DUMP.format(lot=75), encoding="utf-8")
    keep = tmp_path / "instruments-NFO-2026-10-26.csv"
    keep.write_text(DUMP.format(lot=65), encoding="utf-8")
    real_open = gzip.open
    calls = {"n": 0}

    class Broken:
        def __init__(self, path, mode):
            self.fh = real_open(path, mode)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()
            return False

        def write(self, data):
            self.fh.write(data[:5])
            raise OSError(28, "No space left on device")

    def broken_open(path, mode="rb", *args, **kwargs):
        calls["n"] += 1
        return Broken(path, mode)
    monkeypatch.setattr(instrument_master.gzip, "open", broken_open)
    with pytest.raises(OSError):
        instrument_master.compress_old_dumps(tmp_path, "NFO", keep)
    monkeypatch.setattr(instrument_master.gzip, "open", real_open)
    assert not (tmp_path / "instruments-NFO-2026-10-23.csv.gz").exists() and old.is_file()
    instrument_master.compress_old_dumps(tmp_path, "NFO", keep)      # the next run: old code deleted the .csv here
    with gzip.open(tmp_path / "instruments-NFO-2026-10-23.csv.gz", "rt", encoding="utf-8") as fh:
        assert fh.read() == DUMP.format(lot=75)
    assert not old.exists()
