"""T-018: sector + market-cap bucket for stock cards (display only; cached catalogue files, no network)."""
import json

import httpx

from orchestrator.ideas import stock_profile
from orchestrator.ideas.stock_profile import build_profiles, cap_bucket_config, stock_profiles

BUCKETS = [{"bucket": "Large", "name": "nifty100"}, {"bucket": "Mid", "name": "niftymidcap150"},
           {"bucket": "Small", "name": "niftysmallcap250"}]


def _write(directory, name, rows):
    (directory / f"{name}.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")


def _total_market(directory):
    _write(directory, "nifty_total_market", [
        {"symbol": "RELIANCE", "industry": "Oil Gas & Consumable Fuels", "company": "Reliance Industries Ltd."},
        {"symbol": "AZAD", "industry": "Capital Goods", "company": "Azad Engineering Ltd."},
        {"symbol": "MARKSANS", "industry": "Healthcare", "company": "Marksans Pharma Ltd."},
        {"symbol": "TINYCO", "industry": "Textiles", "company": "Tiny Co Ltd."}])


def test_settings_configure_three_official_index_lists():
    buckets = cap_bucket_config()
    assert [b["bucket"] for b in buckets] == ["Large", "Mid", "Small"]
    assert all(b["url"].startswith("https://niftyindices.com/IndexConstituent/") for b in buckets)


def test_bucket_from_index_membership_and_micro_for_other_listed_stocks(tmp_path):
    _total_market(tmp_path)
    _write(tmp_path, "nifty100", [{"symbol": "RELIANCE"}])
    _write(tmp_path, "niftymidcap150", [{"symbol": "AZAD"}])
    _write(tmp_path, "niftysmallcap250", [{"symbol": "MARKSANS"}])
    built = build_profiles(tmp_path, BUCKETS)
    assert built["cap_bucket_available"] is True and built["missing"] == []
    buckets = {s: p["cap_bucket"] for s, p in built["profiles"].items()}
    assert buckets == {"RELIANCE": "Large", "AZAD": "Mid", "MARKSANS": "Small", "TINYCO": "Micro"}
    assert built["profiles"]["AZAD"]["industry"] == "Capital Goods"


def test_missing_membership_file_means_unknown_not_a_guess(tmp_path):
    _total_market(tmp_path)
    _write(tmp_path, "nifty100", [{"symbol": "RELIANCE"}])
    built = build_profiles(tmp_path, BUCKETS)
    assert built["cap_bucket_available"] is False
    assert set(built["missing"]) == {"niftymidcap150", "niftysmallcap250"}
    assert all(p["cap_bucket"] is None for p in built["profiles"].values())
    assert built["profiles"]["RELIANCE"]["industry"] == "Oil Gas & Consumable Fuels"   # sector still shown


def test_no_data_root_and_unknown_symbols(tmp_path):
    assert build_profiles(None, BUCKETS)["profiles"] == {}
    _total_market(tmp_path)
    out = stock_profiles(["azad", "NOPE", " "], directory=tmp_path)
    assert out["cap_bucket_available"] is False
    assert out["profiles"]["AZAD"]["industry"] == "Capital Goods"
    assert out["profiles"]["NOPE"] == {"company": None, "industry": None, "cap_bucket": None}
    assert " " not in out["profiles"]


def test_cap_bucket_download_is_best_effort(tmp_path, monkeypatch):
    from replay_lab.tools import catalogue
    csv_text = "Company Name,Industry,Symbol,Series,ISIN Code\nReliance Industries Ltd.,Oil,RELIANCE,EQ,INE002A01018\n"

    def handler(request):
        if "midcap" in str(request.url):
            return httpx.Response(503)
        return httpx.Response(200, text=csv_text)

    real_client = httpx.Client
    monkeypatch.setattr(catalogue.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(catalogue, "CATALOGUE_DIR", tmp_path)
    written = catalogue.download_cap_bucket_members()
    assert sorted(p.name for p in written) == ["nifty100.json", "niftysmallcap250.json"]
    rows = json.loads((tmp_path / "nifty100.json").read_text(encoding="utf-8"))["rows"]
    assert rows[0]["symbol"] == "RELIANCE"
    assert not (tmp_path / "niftymidcap150.json").exists()
    assert stock_profile.build_profiles(tmp_path, BUCKETS)["cap_bucket_available"] is False
