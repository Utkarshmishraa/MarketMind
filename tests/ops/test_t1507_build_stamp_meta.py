"""T-1507 (23 Oct 2026): the post-deploy smoke looks for the deployed SHA in the Dashboard's HTML. The one-layout header
draws the version only inside the ? menu when it is opened, so the stamp was missing and a good deploy rolled back.
The root layout must always carry the stamp in a head meta tag, from the same build-time version the menu shows."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = ROOT / "mia" / "web" / "app" / "layout.jsx"
SMOKE = ROOT / "scripts" / "post-deploy-smoke.cjs"


def test_root_layout_puts_the_build_stamp_in_the_head():
    src = LAYOUT.read_text(encoding="utf-8")
    assert "from '@/lib/version'" in src and "MARKETMIND_VERSION" in src
    assert "'marketmind-build': MARKETMIND_VERSION" in src


def test_smoke_reads_the_whole_page_html_for_the_stamp():
    # page.content() includes <head>, so the meta tag satisfies the check without opening a menu
    assert "page.content()" in SMOKE.read_text(encoding="utf-8")
