"""AI chip on the AIAD web UI (user, 8 Oct 2026): every block a language model wrote carries ONE shared chip whose text
is just "AI" with the tooltip "AI-written — please verify."; computed values (statistics, checks, retrieval, router
previews) never carry it. The web app has no JS test runner, so these checks read the component sources."""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "apps" / "web"
COMPONENTS = WEB / "components"

# component -> the AI-written block the chip must sit with (a regex over the line that renders the chip)
AI_SURFACES = {
    "TradeDesk.tsx": r"answer\.result\?\.text && <AiChip />",          # grounded answer about trades/ideas/decisions
    "Market.tsx": r"explanation\.result && <AiChip />",                # explanation of the latest decision
    "Chat.tsx": r"Local model \{t\.content && <AiChip />\}",           # assistant chat bubbles
    "Repository.tsx": r"result\.passed && <AiChip />",                 # model-proposed patch + explanation
    "Requests.tsx": r"<h3>Answer .*status === \"ok\" && <AiChip />",   # stored answer in the request log
}
NON_AI = ["Overview.tsx", "Knowledge.tsx", "History.tsx", "Storage.tsx", "Registry.tsx", "Admission.tsx"]


def _src(name: str) -> str:
    return (COMPONENTS / name).read_text(encoding="utf-8")


def test_shared_chip_says_just_ai_with_the_short_tooltip():
    src = (WEB / "lib" / "ai.tsx").read_text(encoding="utf-8")
    assert 'export const AI_LABEL = "AI";' in src
    assert 'export const AI_TOOLTIP = "AI-written — please verify.";' in src
    assert "title={AI_TOOLTIP}" in src and "{AI_LABEL}" in src and "tabIndex={0}" in src
    # the chip never prints a model or provider name
    assert not re.search(r"model|provider|location", src.split("export function AiChip")[1])


def test_every_ai_surface_renders_the_shared_chip_next_to_the_ai_block():
    for name, pattern in AI_SURFACES.items():
        src = _src(name)
        assert 'import { AiChip } from "@/lib/ai";' in src, name
        assert re.search(pattern, src), f"{name}: chip not next to the AI block"


def test_ai_answer_heads_no_longer_print_the_model_name():
    assert "m.model_id}{m.location" not in _src("TradeDesk.tsx")
    assert "explanation.model_path[0].model_id" not in _src("Market.tsx")
    assert "result.route.model_id && <span" not in _src("Repository.tsx")


def test_computed_values_never_carry_the_chip():
    for name in NON_AI:
        assert "AiChip" not in _src(name), name
    market = _src("Market.tsx")
    analytics = market[market.index("Computed by code"):]
    assert "AiChip" not in analytics            # paper-trade statistics are computed, not written by a model
    desk = _src("TradeDesk.tsx")
    assert desk.count("<AiChip") == 1           # not on the ideas/decisions tables or the validation checks
