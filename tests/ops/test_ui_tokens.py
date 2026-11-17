"""T-1396 (T-1394 section 4, owner 22 Oct 2026: one UI layout): one token / layout / performance-budget config,
two generated outputs, one guard.

core/config/ui/{tokens,layout,perf-budget}.json are the only source; scripts/ui_tokens.py generates the web token CSS and
core/web/lib/ui-layout.js (T-1645: the old Desk's copy of the CSS went with the old Desk). This fails when an output was
edited by hand or not regenerated after a config change, or when a value the spec and the tests rely on is missing.
Fix: edit the JSON and run `python scripts/ui_tokens.py`; never edit the generated files."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("ui_tokens", ROOT / "scripts" / "ui_tokens.py")
ui_tokens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_tokens)
CONFIG = ROOT / "core" / "config" / "ui"


def _text(rel: str) -> str:
    return (ROOT / rel).read_bytes().decode("utf-8").replace("\r\n", "\n")


def _vars(css: str, selector: str) -> dict[str, str]:
    body = css.split(selector + " {", 1)[1].split("}", 1)[0]
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", body))


def test_generated_files_equal_a_fresh_generation():
    fresh = ui_tokens.render()
    assert set(fresh) == {ui_tokens.WEB_CSS, ui_tokens.LAYOUT_JS, ui_tokens.INDEX_JSON}   # T-3660: the web index list
    for rel, text in fresh.items():
        assert (ROOT / rel).is_file(), f"{rel} is missing; run python scripts/ui_tokens.py"
        assert _text(rel) == text, f"{rel} was edited by hand or not regenerated; run python scripts/ui_tokens.py"


def test_generation_is_deterministic():
    assert ui_tokens.render() == ui_tokens.render()


def test_every_output_says_it_is_generated():
    for rel in ui_tokens.render():
        first = _text(rel).splitlines()[0]
        assert "generated" in first and "do not edit" in first, rel


def test_both_themes_define_the_same_colour_names():
    tokens = json.loads((CONFIG / "tokens.json").read_text(encoding="utf-8"))
    dark, light = tokens["color"]["dark"], tokens["color"]["light"]
    assert set(dark) == set(light)
    assert all(re.fullmatch(r"#[0-9a-f]{6}", v) for v in [*dark.values(), *light.values()])
    css = _text(ui_tokens.WEB_CSS)
    assert set(_vars(css, ':root[data-theme="light"]')) == set(light)
    # the one colour language of T-1361 section 3.2 (word + colour, never colour alone)
    assert {"ok", "okBg", "act", "actBg", "actL", "crit", "critBg", "critL", "dec", "decBg", "info", "infoBg", "up",
            "down"} <= set(dark)


def test_layout_values_the_spec_relies_on():
    layout = json.loads((CONFIG / "layout.json").read_text(encoding="utf-8"))
    tokens = json.loads((CONFIG / "tokens.json").read_text(encoding="utf-8"))
    assert sorted(tokens["type"].values()) == [12, 14, 16, 20]   # the one type scale
    # T-2157 (owner 29 Oct: "UI looks bigger on phones"): every type size has a smaller phone end, written as one clamp()
    assert set(tokens["typePhone"]) == set(tokens["type"])
    assert all(tokens["typePhone"][k] < v for k, v in tokens["type"].items())
    bp = layout["bp"]
    assert {"1366", "1920", "phone"} <= set(bp)
    for key in (k for k in bp if k.isdigit()):
        # Part 9 (owner 4 Nov): one left-column width `side` replaces the separate list and picker widths
        assert {"box", "side"} <= set(bp[key]), key
        assert "list" not in bp[key] and "picker" not in bp[key], key
        # T-4030 (owner 17 Nov 2026: no per-width hard-coding): card columns and key-figure rows are fluid
        assert "cols" not in bp[key] and "kpis" not in bp[key], key
    assert layout["grid"]["colMinW"] > 0 and 0 < layout["kpiMinW"] and "cols" not in bp["phone"]
    # T-2115: cards are as tall as their content; the fixed card rows and the More cap are retired
    assert "rows" not in layout and "maxCards" not in layout and "listCards" not in layout
    css = _vars(_text(ui_tokens.WEB_CSS), ":root")
    assert css["f14"] == "clamp(13px, calc(13px + 1 * (100vw - 384px) / 982), 14px)"
    assert css["body-fs"].startswith("clamp(13.5px,") and css["body-fs"].endswith(", 15px)")
    assert css["top-h"] == f"{layout['topH']}px" and "grid-rows" not in css and "max-cards" not in css
    assert css["rail-w"] == f"{bp['1366']['box']}px" and "kpis" not in css and "cols-full" not in css
    assert css["col-min-w"] == f"{layout['grid']['colMinW']}px" and css["kpi-min-w"] == f"{layout['kpiMinW']}px"
    assert css["kpi-tiles"] == str(layout["kpiMax"])
    assert f"@media (max-width: {bp['phone']['maxWidth']}px)" in _text(ui_tokens.WEB_CSS)
    # T-1951: the one coarse-pointer tap floor (WCAG 2.5.5: 44 x 44 CSS px) is a token, and the one rule in ui.css reads it
    assert layout["touchTarget"] >= 44 and css["touch-target"] == f"{layout['touchTarget']}px"
    assert "var(--touch-target)" in _text("core/web/lib/ui-core/ui.css")
    # owner 22 Oct 19:05: the IST clock stays in the header (right end with Refresh and the ? menu holding Help, Learn,
    # Density and version from the old footer); the Market panel has no second clock
    header = layout["header"]
    # T-2116: the alert icon opens the alerts panel
    # owner 17 Nov 2026: ONE alert control ("alerts"); the live-list button is gone (two buttons showed the same number)
    assert header["end"] == ["clock", "refresh", "alerts", "help"]
    assert {"help", "learn", "density", "version"} <= set(header["helpMenu"])
    assert header["clock"]["timeZone"] == "Asia/Kolkata" and css["header-gap"] == f"{header['gap']}px"
    assert "clock" not in layout["marketPanel"]["slots"]
    # T-2116 (owner 29 Oct): the alerts rail never opens on load; the market strip is one thin row under the header
    assert layout["alertsRail"]["openOnLoad"] is False
    assert css["strip-h"] == f"{layout['stripH']}px" and "mktH" not in layout


def test_layout_module_carries_the_layout_config():
    js = _text(ui_tokens.LAYOUT_JS)
    literal = js.split("export const LAYOUT = deepFreeze(", 1)[1].rsplit(");\nexport default", 1)[0]
    layout = json.loads((CONFIG / "layout.json").read_text(encoding="utf-8"))
    assert json.loads(literal) == {k: v for k, v in layout.items() if not k.startswith("_")}
    assert not re.search(r"^\s*import\b", js, re.M) and "require(" not in js   # a plain ES module


def test_perf_budget_names_every_page_and_the_spec_metrics():
    budget = json.loads((CONFIG / "perf-budget.json").read_text(encoding="utf-8"))
    assert set(budget["pages"]) == {"home", "ideas", "trades", "option-chain", "charts", "news", "research", "system"}   # T-3633
    assert {"kpiReadyMs", "lcpMs", "cls", "transferKB", "interactionMs", "maxReadsPerUrl", "domNodes"} <= set(
        budget["defaults"])
    for name, page in budget["pages"].items():
        assert set(page) - set(budget["defaults"]) <= {"transferKBAfterT1380", "refreshP95Ms"}, name
    assert budget["app"]["indicesRequestsPerPoll"] == 1


def test_perf_budget_service_keys_are_the_compose_service_names():
    # R1/T-2508: the API budgets are keyed by the stack's service names (deploy/docker/services.json); a leftover old
    # name ("decisions", "server") left the probe and the smoke without a per-service budget
    services = {s["name"] for s in json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]}
    budget = json.loads((CONFIG / "perf-budget.json").read_text(encoding="utf-8"))
    assert set(budget["apiP95Ms"]) <= services, sorted(set(budget["apiP95Ms"]) - services)
    assert {r["service"] for r in budget["apiReads"]} <= set(budget["apiP95Ms"])
