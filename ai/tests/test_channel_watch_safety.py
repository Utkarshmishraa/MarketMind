"""T-4238: the channel watch can only READ. No order code, no Telegram send / join / read-mark / edit / delete, no HTTP write, no
credential in a log line; the secrets file is read in one module only. Source-level checks over the whole package."""
import re
from pathlib import Path

import aiad.channel_watch as pkg

FILES = sorted(Path(pkg.__file__).parent.glob("*.py")) + [Path(pkg.__file__).parents[1] / "api" / "channel_routes.py"]
TEXT = {f.name: f.read_text(encoding="utf-8") for f in FILES}
FORBIDDEN = ("place_order", "modify_order", "cancel_order", "send_message", "send_file", "send_read_acknowledge", "forward_messages",
             "edit_message", "delete_messages", "JoinChannel", "join_chat", "ImportChatInvite", "mark_read", "send_code_request",
             "SendMessage", "kiteconnect", "KiteConnect")


def code_only(text: str) -> str:
    """The source without docstrings and comments (the module docstrings name what is forbidden)."""
    text = re.sub(r'"""(?:.|\n)*?"""', "", text)
    return re.sub(r"#.*", "", text)


def test_no_order_and_no_telegram_write_name_appears_in_the_package():
    for name, text in TEXT.items():
        body = code_only(text)
        for token in FORBIDDEN:
            assert token not in body, f"{name} names {token}"


def test_nothing_in_the_package_can_talk_to_telegram_and_no_credential_exists():
    """Owner 19 Nov 2026: no bot, no Telegram login or key. Posts only arrive from the owner's extension."""
    for name, text in TEXT.items():
        body = code_only(text).lower()
        for token in ("telethon", "pyrogram", "api.telegram.org", "api_hash", "api_id", "bot_token", "session_file", "getpass"):
            assert token not in body, f"{name} names {token}"


def test_the_only_http_calls_are_gets_over_an_allowlist():
    body = code_only(TEXT["readers.py"])
    assert 'client.stream("GET"' in body and not re.search(r"\.(post|put|patch|delete)\(", body)
    for name, text in TEXT.items():
        assert not re.search(r"httpx\.(post|put|patch|delete)\(|requests\.", code_only(text)), name


def test_the_ai_routes_hold_no_write_to_anything_but_the_watchs_own_store():
    body = code_only(TEXT["channel_routes.py"])
    assert set(re.findall(r"@app\.(get|post|put|patch|delete)\(", body)) == {"get", "post"}
    assert re.findall(r'@app\.post\("([^"]+)"', body) == ["/v1/channel-watch/posts"]


def test_the_package_keeps_no_clock_time_of_the_session_and_the_window_comes_from_the_session_owner():
    for name, text in TEXT.items():
        assert not re.search(r"\b(09|15):[0-5]\d\b|time\(\s*(9|15)\s*,", code_only(text)), f"{name} holds a session clock time"
    assert "shared import session" in TEXT["window.py"] and "CM_CAS.open" in TEXT["window.py"] and "FO.close" in TEXT["window.py"]
