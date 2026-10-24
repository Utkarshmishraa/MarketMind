"""T-1631: the Nifty-500 keyword builder added each company's first word as a shorthand ("indian" -> INDIANB from
"Indian Bank", "bank" -> BANKBARODA from "Bank of Baroda"), so one common word tagged the wrong stock in news. The
builder now keeps the full name and the name without filler words; a first word only when it is a hand-made alias of
the same symbol in _STATIC_KEYWORD_MAP ("maruti"). AIAD reads this output as is (its fixture is the file below)."""
import json
from pathlib import Path

from src.services import market_config

FIXTURE = Path(__file__).resolve().parents[3] / "aiad" / "tests" / "fixtures" / "news" / "server_universe_v1.json"


def test_no_first_word_shorthand_unless_curated():
    assert market_config._name_to_keywords("Indian Bank", "INDIANB") == ["indian bank"]
    assert "bank" not in market_config._name_to_keywords("Bank of Baroda", "BANKBARODA")
    assert "tata" not in market_config._name_to_keywords("Tata Steel Limited", "TATASTEEL")
    assert "maruti" in market_config._name_to_keywords("Maruti Suzuki India Limited", "MARUTI")
    assert "maruti" not in market_config._name_to_keywords("Maruti Suzuki India Limited", "OTHER")
    # a one-word company name is the whole name, not a shorthand
    assert market_config._name_to_keywords("Bata India Limited", "BATAINDIA") == ["bata india limited", "bata"]
    assert market_config._name_to_keywords("Infosys Limited", "INFY") == ["infosys limited", "infosys"]


def test_builder_output_matches_the_fixture_aiad_reads():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cfg = market_config._build_from_nifty500(fixture["rows"])
    assert [list(p) for p in cfg.keyword_ticker_map] == fixture["keyword_ticker_map"]
    assert cfg.india_feed_queries == fixture["india_feed_queries"]
    keywords = {k for k, _ in cfg.keyword_ticker_map}
    assert not keywords & {"indian", "bank", "tata"}
