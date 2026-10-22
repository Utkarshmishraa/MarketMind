"""T-1159 (owner 22 Oct: "one writer at a time"): for every value of MARKETMIND_NEWS_WRITER exactly one of AIAD and
MIA's server registers the news writer. Both sides resolve the switch in a dependency-free module (separate images,
so they cannot share one); this test loads both and proves they agree, and that each registration uses its switch."""
import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
AIAD = ROOT / "aiad" / "src" / "aiad" / "news" / "writer.py"
SERVER = ROOT / "mia" / "server" / "src" / "services" / "news_writer.py"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("env", [{}, {"MARKETMIND_NEWS_WRITER": ""}, {"MARKETMIND_NEWS_WRITER": "aiad"},
                                 {"MARKETMIND_NEWS_WRITER": "AIAD"}, {"MARKETMIND_NEWS_WRITER": "server"},
                                 {"MARKETMIND_NEWS_WRITER": " Server\n"}, {"MARKETMIND_NEWS_WRITER": "both"},
                                 {"MARKETMIND_NEWS_WRITER": "none"}, {"MARKETMIND_NEWS_WRITER": "server,aiad"}])
def test_exactly_one_news_writer_for_every_configuration(env):
    aiad, server = load(AIAD, "t1159_aiad_writer"), load(SERVER, "t1159_server_writer")
    assert aiad.ENV == server.ENV == "MARKETMIND_NEWS_WRITER"
    assert aiad.news_writer(env) == server.news_writer(env)
    assert aiad.aiad_writes(env) != server.server_writes(env)        # exactly one, never both, never none


def test_each_registration_goes_through_its_switch():
    factory = (ROOT / "mia" / "server" / "src" / "app_factory.py").read_text(encoding="utf-8")
    assert "news_writer.server_writes()" in factory and "news_scheduler_enabled(settings)" in factory
    feed = (ROOT / "mia" / "server" / "src" / "services" / "market_feed.py").read_text(encoding="utf-8")
    for guarded in ("def start_news_ingestion_scheduler", "def start_news_refresh", "def _run_refresh_cycle"):
        body = feed[feed.index(guarded):]
        assert "_server_writes()" in body[: body.index("\ndef ", 1)], guarded
    job = (ROOT / "aiad" / "src" / "aiad" / "news" / "job.py").read_text(encoding="utf-8")
    assert "if not aiad_writes(env):" in job
    serve = (ROOT / "aiad" / "src" / "aiad" / "cli" / "main.py").read_text(encoding="utf-8")
    assert "news_job.register_writer()" in serve


def test_owners_file_names_aiad_the_news_owner_and_the_server_a_reader():
    owners = yaml.safe_load((ROOT / "docs" / "architecture" / "owners.yaml").read_text(encoding="utf-8"))
    news = next(d for d in owners["domains"] if d["id"] == "news")
    assert news["owner"]["service"] == "ai" and news["writers"] == ["aiad/src/aiad/news/"]
    assert "server" in news["readers"] and "STALE" in news["readers"]
