"""T-3415: the ai container reaches the central log store through shared.observability with the telemetry token only
(never the service token), and ideas reads the telemetry token. No Docker is called."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
TOKEN = "/run/marketmind-telemetry/telemetry-token"


def _binds(service):
    return {m["target"]: m["source"] for m in COMPOSE["services"][service].get("volumes", [])
            if isinstance(m, dict) and m.get("type") == "bind"}


def test_ai_gets_the_telemetry_token_and_the_transport_never_the_service_token():
    ai = COMPOSE["services"]["ai"]
    env = ai["environment"]
    assert env["MARKET_TELEMETRY_URL"] == "http://ideas:8001/api/ideas/operations/events"
    assert env["MARKETMIND_TELEMETRY_TOKEN_FILE"] == TOKEN and "MARKETMIND_SERVICE_TOKEN_FILE" not in env
    binds = _binds("ai")
    assert binds["/run/marketmind-telemetry"].endswith("/telemetry")
    assert not any(src.endswith("/secrets") for src in binds.values())   # the service token's folder stays out
    recipe = re.sub(r"\\\n\s*", "", ai["build"]["dockerfile_inline"])
    assert ai["build"]["additional_contexts"]["core"].endswith("/core")
    for line in ("COPY --from=core shared/__init__.py /opt/aiad-shared/shared/__init__.py",
                 "COPY --from=core shared/observability /opt/aiad-shared/shared/observability",
                 "COPY --from=core config/logging.yaml /opt/aiad-shared/config/logging.yaml",
                 "ENV PYTHONPATH=/opt/aiad-shared"):
        assert line in recipe
    assert "/opt/aiad-shared/shared/observability/tests" in recipe   # removed from the image


def test_ideas_reads_the_telemetry_token():
    assert COMPOSE["services"]["ideas"]["environment"]["MARKETMIND_TELEMETRY_TOKEN_FILE"] == TOKEN
    assert _binds("ideas")["/run/marketmind-telemetry"].endswith("/telemetry")


def test_the_context_check_reads_the_second_build_context(tmp_path):
    """The gate's context check (scripts/docker_context_check.py) skipped every `COPY --from=`; a copy from an
    additional_contexts folder is now checked in that folder."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("dcc", ROOT / "scripts" / "docker_context_check.py")
    dcc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dcc)
    ctx = "${MARKETMIND_DOCKER_CONTEXT:?x}"
    compose = {"services": {"ai": {"build": {"context": f"{ctx}/ai", "additional_contexts": {"core": f"{ctx}/core"},
                                             "dockerfile_inline": "FROM x AS b\nCOPY a.txt /a\nCOPY --from=core shared/o /o\n"
                                                                  "COPY --from=b /a /c\n"}}}}
    (tmp_path / "compose.yaml").write_text(yaml.safe_dump(compose), encoding="utf-8")
    (tmp_path / "ctx" / "ai").mkdir(parents=True)
    (tmp_path / "ctx" / "ai" / "a.txt").write_text("a", encoding="utf-8")
    bad, lines = dcc.check(str(tmp_path / "compose.yaml"), str(tmp_path / "ctx"))
    assert bad == 1 and "core:shared/o" in lines[0]
    (tmp_path / "ctx" / "core" / "shared" / "o").mkdir(parents=True)
    bad, lines = dcc.check(str(tmp_path / "compose.yaml"), str(tmp_path / "ctx"))
    assert bad == 0 and lines == ["ai: 2 COPY source(s) present"]


def test_the_ai_image_inputs_follow_what_it_copies_from_core():
    code = (ROOT / "deploy" / "docker" / "DeployImages.ps1").read_text(encoding="utf-8")
    block = code[code.index("elseif ($recipe -eq 'ai') {"):code.index("elseif ($path.StartsWith('core/')) {")]
    assert "'core/shared/__init__.py', 'core/config/logging.yaml'" in block and "core/shared/observability/" in block
