"""
Zerodha Kite Connect OAuth helper.
Handles login URL generation, request_token exchange, and credential persistence.
No secrets are logged — access tokens are written to .env.local only.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time as _time
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from shared.data_dirs import BROKER_ENV_FILE

import httpx

_KITE_LOGIN_URL = "https://kite.zerodha.com/connect/login"
_KITE_TOKEN_URL = "https://api.kite.trade/session/token"
_KITE_PROFILE_URL = "https://api.kite.trade/user/profile"
_log = logging.getLogger(__name__)
# T-914: the Tracker's "read now" request after a login is best-effort and short; it never delays or fails the login.
_TRACKER_SYNC_PATH = "/api/tracker/personal/sync-request"
_TRACKER_SYNC_TIMEOUT_SECONDS = 2.0

# Save to core/server/.env.local (T-2508: the file keeps its place after the code moved to core/broker)
_ENV_LOCAL = Path(os.environ.get(
    "SERVER_KITE_ENV_FILE",
    str(BROKER_ENV_FILE),
)).expanduser()

# Token validity cache — avoid hammering the Kite API on every status call.
# A VALID answer is re-checked after 5 minutes; a REJECTED token is remembered until the credentials change (G1,
# time-awareness audit 24 Oct 2026: a token Kite rejected never becomes valid again, so re-asking every 5 min was
# 12 calls/h logged out for nothing).
_TOKEN_VALIDITY_CACHE: dict = {"valid": None, "at": 0.0}
_TOKEN_VALIDITY_CACHE["fingerprint"] = ""
_TOKEN_VALIDITY_TTL = 300  # seconds
# F7 (committee 5 Oct): True when the LAST live check could not reach Kite (network error, 5xx, 429). That is "not
# verified", not "expired": a short Kite outage must not tell the user to log in again.
_VERIFY_STATE: dict = {"unreachable": False}

# G1 failure memory (time-awareness audit, 24 Oct 2026): the first retry after a failed Kite read waits this long and
# every further failure doubles it up to the cap (OPERATIONS values, not market facts).
BACKOFF_FIRST_SECONDS = 30.0
BACKOFF_CAP_SECONDS = 900.0
_FAILURE_KEYS_MAX = 64


class FailureMemory:
    """THE failure memory of the server's Kite account readers (token check, holdings sync, fill capture, holdings
    day-close read): no hammering when logged out or when Kite is unreachable.

    ``key`` is the credential fingerprint (``current_fingerprint()``), optionally with a reader suffix.
    ``rejected(key)``: Kite rejected these credentials (HTTP 403 / TokenException): blocked until the credentials
    change (a new login is a new key). ``failed(key)``: any other failure: retry after ``first`` seconds, doubling up
    to ``cap``. ``succeeded(key)`` clears it. ``retry_in(key)``: seconds to wait before the next call (0 = may call
    now, ``math.inf`` = blocked until the credentials change). ``detail(key)``: what the failing reader stored."""

    def __init__(self, first: float = BACKOFF_FIRST_SECONDS, cap: float = BACKOFF_CAP_SECONDS, clock=None):
        self.first, self.cap = float(first), float(cap)
        self.clock = clock or _time.monotonic
        self._lock = threading.Lock()
        self._state: dict[str, dict] = {}

    def retry_in(self, key: str) -> float:
        with self._lock:
            entry = self._state.get(key)
            return 0.0 if entry is None else max(0.0, entry["until"] - self.clock())

    def _put(self, key: str, delay: float, detail: object) -> None:
        if key not in self._state and len(self._state) >= _FAILURE_KEYS_MAX:
            self._state.pop(next(iter(self._state)))   # old credentials' memory never grows without bound
        until = math.inf if delay == math.inf else self.clock() + delay
        self._state[key] = {"delay": delay, "until": until, "detail": detail}

    def failed(self, key: str, detail: object = None) -> float:
        with self._lock:
            previous = (self._state.get(key) or {}).get("delay", 0.0)
            delay = self.first if previous in (0.0, math.inf) else min(self.cap, previous * 2)
            self._put(key, delay, detail)
            return delay

    def rejected(self, key: str, detail: object = None) -> None:
        with self._lock:
            self._put(key, math.inf, detail)

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def detail(self, key: str) -> object:
        with self._lock:
            entry = self._state.get(key)
            return entry["detail"] if entry else None

    def clear(self) -> None:
        with self._lock:
            self._state.clear()


_VERIFY_FAILURES = FailureMemory()


def current_fingerprint() -> str:
    """Fingerprint (sha256) of the stored API key + access token, '' when either is missing. Never the values."""
    api_key = (_read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")).strip()
    access_token = (_read_env("ZERODHA_ACCESS_TOKEN") or _read_env("KITE_ACCESS_TOKEN")).strip()
    return _credential_fingerprint(api_key, access_token)


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

def verify_token() -> bool:
    """Return True if the stored access token is currently accepted by Kite.

    Result is cached for _TOKEN_VALIDITY_TTL seconds so frequent calls
    (e.g. page refreshes) don't burn API rate limits.
    """
    now = _time.time()
    api_key = _read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")
    access_token = _read_env("ZERODHA_ACCESS_TOKEN") or _read_env("KITE_ACCESS_TOKEN")
    fingerprint = _credential_fingerprint(api_key, access_token)
    same = _TOKEN_VALIDITY_CACHE["valid"] is not None and _TOKEN_VALIDITY_CACHE.get("fingerprint") == fingerprint
    age = now - _TOKEN_VALIDITY_CACHE["at"]
    if same and (_TOKEN_VALIDITY_CACHE["valid"] is False or age < _TOKEN_VALIDITY_TTL):
        _VERIFY_STATE["unreachable"] = False
        return bool(_TOKEN_VALIDITY_CACHE["valid"])
    # T-2317 (live 29 Oct: /broker/kite/status 0.52 s): every 5 minutes one status read waited for the live Kite
    # profile check. A VALID answer for these same credentials up to _TOKEN_VALIDITY_STALE old is now answered at once
    # while ONE background check replaces it (SWR, as src.core.swr): a rejection lands on the next read; a token never
    # checked, a new login, or an answer older than that still waits for the check.
    if same and _TOKEN_VALIDITY_CACHE["valid"] is True and age < _TOKEN_VALIDITY_STALE:
        with _RECHECK_LOCK:
            start = not _RECHECK["running"]
            _RECHECK["running"] = True
        if start:
            threading.Thread(target=_recheck, args=(api_key, access_token, fingerprint), name="kite-token-check",
                             daemon=True).start()
        _VERIFY_STATE["unreachable"] = False
        return True

    if not api_key or not access_token:
        _TOKEN_VALIDITY_CACHE["valid"] = False
        _TOKEN_VALIDITY_CACHE["at"] = _time.time()
        _TOKEN_VALIDITY_CACHE["fingerprint"] = ""
        return False
    return _check_live(api_key, access_token, fingerprint)


_TOKEN_VALIDITY_STALE = 2 * _TOKEN_VALIDITY_TTL   # T-2317: a VALID answer is served this long while it is re-checked
_RECHECK_LOCK = threading.Lock()
_RECHECK: dict = {"running": False}


def _recheck(api_key: str, access_token: str, fingerprint: str) -> None:
    """The background re-check of a held VALID answer (one at a time); its result replaces the cached one."""
    try:
        _check_live(api_key, access_token, fingerprint)
    finally:
        with _RECHECK_LOCK:
            _RECHECK["running"] = False


def _check_live(api_key: str, access_token: str, fingerprint: str) -> bool:
    """One live Kite profile call (behind the failure back-off); records and returns the verdict."""
    if _VERIFY_FAILURES.retry_in(fingerprint) > 0:   # Kite was unreachable a moment ago: back off, still "unverified"
        _VERIFY_STATE["unreachable"] = True
        return False
    try:
        resp = httpx.get(
            _KITE_PROFILE_URL,
            headers={
                "Authorization": f"token {api_key}:{access_token}",
                "X-Kite-Version": "3",
            },
            timeout=5,
        )
        if resp.status_code >= 500 or resp.status_code == 429:
            _VERIFY_STATE["unreachable"] = True      # Kite itself is failing: not an answer about the token
            _VERIFY_FAILURES.failed(fingerprint)
            return False
        valid = resp.status_code == 200 and resp.json().get("status") == "success"
    except Exception:
        # Network failure: not an answer about the token (never cached as invalid), but backed off
        _VERIFY_STATE["unreachable"] = True
        _VERIFY_FAILURES.failed(fingerprint)
        return False
    _VERIFY_STATE["unreachable"] = False
    _VERIFY_FAILURES.succeeded(fingerprint)

    _TOKEN_VALIDITY_CACHE["valid"] = valid
    _TOKEN_VALIDITY_CACHE["at"] = _time.time()
    _TOKEN_VALIDITY_CACHE["fingerprint"] = fingerprint
    return valid


def _invalidate_token_cache() -> None:
    """Reset the token validity cache (call after saving new credentials)."""
    _TOKEN_VALIDITY_CACHE["valid"] = None
    _TOKEN_VALIDITY_CACHE["at"] = 0.0
    _TOKEN_VALIDITY_CACHE["fingerprint"] = ""
    _VERIFY_FAILURES.clear()


def get_login_url(api_key: str) -> str:
    """Return the Kite login URL the user should open in their browser."""
    return f"{_KITE_LOGIN_URL}?api_key={api_key.strip()}&v=3"


def early_login_warning(now=None) -> str:
    """F1 follow-up (committee 5 Oct): Zerodha resets every access token at about 06:00 IST, so a login made between
    00:00 and 06:00 stops working within hours. Returns the warning text, or '' outside that window.

    The 06:00 is a broker fact, not a market-session time, so it is not read from shared.session: Kite Connect v3
    "User" docs, https://kite.trade/docs/connect/v3/user/ (retrieved 24 Oct 2026): the access token "will expire at
    6 AM on the next day (regulatory requirement)"."""
    from datetime import datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30))
    stamp = (now or datetime.now(ist)).astimezone(ist)
    if stamp.hour < 6:
        return ("This login was made before 06:00 IST. Zerodha resets access tokens at about 06:00, so it will "
                "expire shortly: log in again after 06:00 IST, before the market opens.")
    return ""


def exchange_request_token(api_key: str, api_secret: str, request_token: str) -> dict:
    """
    Exchange a one-time request_token for a persistent access_token.
    Saves the credentials to .env.local and sets them in the live process env.
    Returns {"access_token": "...", "user_id": "...", "user_name": "..."}
    """
    api_key = api_key.strip()
    api_secret = api_secret.strip()
    request_token = request_token.strip()

    stored_api_key = (_read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")).strip()
    if stored_api_key == api_key and verify_token():
        status = get_status()
        status.update({
            "connected": True,
            "already_connected": True,
            "user_id": status.get("user_id", ""),
            "user_name": status.get("user_name", ""),
            "message": "Kite is already connected; reusing the existing token.",
        })
        return status

    checksum = hashlib.sha256(
        f"{api_key}{request_token}{api_secret}".encode()
    ).hexdigest()

    try:
        resp = httpx.post(
            _KITE_TOKEN_URL,
            data={"api_key": api_key, "request_token": request_token, "checksum": checksum},
            headers={"X-Kite-Version": "3"},
            timeout=15,
        )
    except httpx.RequestError as exc:
        raise ValueError(f"Network error contacting Kite API: {exc}") from exc

    if resp.status_code != 200:
        try:
            msg = resp.json().get("message", resp.text)
        except Exception:
            msg = resp.text
        raise ValueError(f"Kite API returned {resp.status_code}: {msg}")

    body = resp.json()
    if body.get("status") != "success":
        raise ValueError(body.get("message", "Token exchange failed"))

    data = body["data"]
    # The access token is persisted server-side only; it is never returned to the browser.
    result = {
        "user_id": data.get("user_id", ""),
        "user_name": data.get("user_name", ""),
        "connected": True,
        "already_connected": False,
    }
    warning = early_login_warning()
    if warning:
        result["warning"] = warning
    _save_credentials(api_key, data["access_token"], api_secret=api_secret)
    notify_tracker_login()
    return result


def notify_tracker_login() -> bool:
    """T-914 (owner 17 Oct 2026): after a NEW token is saved, ask the Tracker to read positions now instead of on its
    off-hours timer (up to 15 min), so the Trades page stops saying "Kite has not completed a successful positions
    read" right after the login. A push from here (not the Tracker polling our status) adds no Kite call and keeps the
    Tracker the only positions reader (R-110); the Tracker debounces repeated requests. Fire-and-forget on a daemon
    thread with a 2 s timeout and no body (no credentials ever leave this process); any failure is logged and the login
    still succeeds. Returns whether a request was started. TRADE_TRACKER_URL (default the systemd loopback port;
    compose: http://trades:8002). T-2122: the never-set off switch is deleted; the test suite stubs the request."""
    base = (os.environ.get("TRADE_TRACKER_URL") or "http://127.0.0.1:8002").strip().rstrip("/")
    try:
        threading.Thread(target=_post_tracker_sync_request, args=(base,), name="tracker-login-sync",
                         daemon=True).start()
    except Exception as exc:   # noqa: BLE001 - never fail the login over the Tracker nudge
        _log.warning("tracker_login_sync_failed error=%s", type(exc).__name__)
        return False
    return True


def _post_tracker_sync_request(base: str) -> None:
    try:
        with httpx.Client(timeout=_TRACKER_SYNC_TIMEOUT_SECONDS) as client:
            from shared.observability.service_token import service_headers
            response = client.post(base + _TRACKER_SYNC_PATH, headers=service_headers())   # T-1190
        if response.status_code >= 400:
            _log.warning("tracker_login_sync_rejected status=%s", response.status_code)
    except Exception as exc:   # noqa: BLE001 - logged by class only; the Tracker's own timer still reads later
        _log.warning("tracker_login_sync_failed error=%s", type(exc).__name__)


def exchange_request_token_with_saved_secret(request_token: str) -> dict:
    """
    Exchange request_token using saved ZERODHA_API_KEY + ZERODHA_API_SECRET.
    Useful for callback auto-complete without re-entering credentials.
    """
    api_key = (_read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")).strip()
    api_secret = (_read_env("ZERODHA_API_SECRET") or _read_env("KITE_API_SECRET")).strip()
    if not api_key or not api_secret:
        raise ValueError("Saved Kite API key/secret not found. Enter credentials once in Settings.")
    return exchange_request_token(api_key, api_secret, request_token)


def get_status() -> dict:
    """Return whether Kite credentials are currently configured and valid.

    Performs a lightweight live token check (cached 5 min) so the UI can
    distinguish 'credentials present but expired' from 'connected and working'.
    """
    api_key = _read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")
    access_token = _read_env("ZERODHA_ACCESS_TOKEN") or _read_env("KITE_ACCESS_TOKEN")
    api_secret = _read_env("ZERODHA_API_SECRET") or _read_env("KITE_API_SECRET")

    has_credentials = bool(api_key and access_token)
    token_valid = verify_token() if has_credentials else False
    unverified = has_credentials and not token_valid and bool(_VERIFY_STATE["unreachable"])
    token_expired = has_credentials and not token_valid and not unverified

    return {
        # True when credentials exist AND token passes a live Kite check.
        "connected": token_valid,
        # True when credentials exist (even if the token is expired).
        "hasCredentials": has_credentials,
        "hasApiKey": bool(api_key),
        "hasApiSecret": bool(api_secret),
        "hasAccessToken": bool(access_token),
        # Token is present but rejected by Kite (expired or revoked).
        "tokenExpired": token_expired,
        # F7: Kite could not be reached to check the token (not the same as expired; try again shortly).
        "tokenUnverified": unverified,
        # Convenience: true only when the live check passed.
        "tokenValid": token_valid,
        # T-147: only a short hint ever reaches the browser, never the key itself.
        "apiKeyHint": api_key_hint(api_key),
        # T-839: when the current session was saved (the session file's time; metadata only, never its contents).
        "connectedSince": _login_at() if token_valid else None,
    }


def _login_at() -> str | None:
    """T-839: the recorded login time of the current session (ZERODHA_LOGIN_AT), or None when it was not recorded."""
    value = (_read_env("ZERODHA_LOGIN_AT") or "").strip()
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment.astimezone(timezone.utc).isoformat() if moment.tzinfo else None


def api_key_hint(api_key: str) -> str:
    """Return a display hint for the API key (first 4 characters + ellipsis), never the key."""
    api_key = (api_key or "").strip()
    return f"{api_key[:4]}…" if len(api_key) >= 8 else ("…" if api_key else "")


def _valid_credential(value: str) -> bool:
    # Kite app keys and secrets are short alphanumeric strings; rejecting anything else also
    # keeps newlines/'=' out of .env.local.
    return 0 < len(value) <= 128 and value.isascii() and value.isalnum()


def saved_login_url() -> str:
    """Return the Kite login URL built server-side from the saved API key ('' when none is saved)."""
    api_key = (_read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")).strip()
    return get_login_url(api_key) if api_key else ""


def save_app_credentials(api_key: str, api_secret: str) -> dict:
    """T-083: persist the Kite app key + secret server-side before the OAuth redirect.

    The browser posts them once; they are written to .env.local only (never echoed back), so the
    callback can complete with exchange_request_token_with_saved_secret(). A changed key drops the
    old access token, which belonged to the previous app.
    """
    api_key = (api_key or "").strip()
    api_secret = (api_secret or "").strip()
    if not _valid_credential(api_key) or not _valid_credential(api_secret):
        raise ValueError("Kite API key and secret must be non-empty alphanumeric values.")
    existing: dict[str, str] = {}
    if _ENV_LOCAL.exists():
        for line in _ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            existing[k.strip()] = v.strip()
    previous_key = (existing.get("ZERODHA_API_KEY") or existing.get("KITE_API_KEY") or os.environ.get("ZERODHA_API_KEY", "")).strip().strip('"').strip("'")
    key_changed = previous_key != api_key
    for alias in ("KITE_API_KEY", "KITE_API_SECRET"):
        existing.pop(alias, None)
    existing["ZERODHA_API_KEY"] = api_key
    existing["ZERODHA_API_SECRET"] = api_secret
    if key_changed:
        existing.pop("KITE_ACCESS_TOKEN", None)
        # Explicit empty value so a stale process env token is not revived by _read_env().
        existing["ZERODHA_ACCESS_TOKEN"] = ""
    payload = "\n".join(f"{k}={v}" for k, v in existing.items() if k) + "\n"
    _ENV_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n", dir=str(_ENV_LOCAL.parent), prefix=".kite-env-", suffix=".tmp") as tmp:
        tmp.write(payload)
        tmp_path = Path(tmp.name)
    tmp_path.replace(_ENV_LOCAL)
    os.environ["ZERODHA_API_KEY"] = api_key
    os.environ["ZERODHA_API_SECRET"] = api_secret
    if key_changed:
        os.environ.pop("ZERODHA_ACCESS_TOKEN", None)
        os.environ.pop("KITE_ACCESS_TOKEN", None)
    sync_insight_kite_session()
    _invalidate_token_cache()
    return {"saved": True, "hasApiKey": True, "hasApiSecret": True, "apiKeyHint": api_key_hint(api_key)}


def disconnect() -> None:
    """Remove Kite credentials from .env.local and process env."""
    for key in ("ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_API_SECRET", "KITE_ACCESS_TOKEN"):
        os.environ.pop(key, None)
    _remove_from_env_local(["ZERODHA_API_KEY", "ZERODHA_API_SECRET", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_API_SECRET", "KITE_ACCESS_TOKEN"])
    sync_insight_kite_session()
    _invalidate_token_cache()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _read_env(name: str) -> str:
    # Reconnect persists atomically, but updates only the handling worker's env.
    # Every worker must observe the persisted value before its startup snapshot.
    if _ENV_LOCAL.exists():
        for line in _ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return os.environ.get(name, "")


def _credential_fingerprint(api_key: str, access_token: str) -> str:
    if not api_key or not access_token:
        return ""
    return hashlib.sha256(f"{api_key}:{access_token}".encode()).hexdigest()


def _save_credentials(api_key: str, access_token: str, api_secret: str | None = None) -> None:
    """Write Kite credentials to .env.local and os.environ."""
    existing: dict[str, str] = {}
    if _ENV_LOCAL.exists():
        for line in _ENV_LOCAL.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            existing[k.strip()] = v.strip()
    # Always overwrite these two; remove stale aliases
    if existing.get("ZERODHA_ACCESS_TOKEN") != access_token:   # a new session (re-saving the same token is a no-op)
        # T-839: when this session was created (a time, not a credential); a file's mtime also moves on other writes
        existing["ZERODHA_LOGIN_AT"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    existing["ZERODHA_API_KEY"] = api_key
    if api_secret:
        existing["ZERODHA_API_SECRET"] = api_secret
    existing["ZERODHA_ACCESS_TOKEN"] = access_token
    existing.pop("KITE_API_KEY", None)
    existing.pop("KITE_API_SECRET", None)
    existing.pop("KITE_ACCESS_TOKEN", None)
    _ENV_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(f"{k}={v}" for k, v in existing.items() if k and v)
    payload = lines + "\n"
    current = _ENV_LOCAL.read_text(encoding="utf-8") if _ENV_LOCAL.exists() else None
    if current != payload:
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", dir=str(_ENV_LOCAL.parent), prefix=".kite-env-", suffix=".tmp") as tmp:
            tmp.write(payload)
            tmp_path = Path(tmp.name)
        tmp_path.replace(_ENV_LOCAL)
    # Verify write succeeded
    if _ENV_LOCAL.stat().st_size < 10:
        raise RuntimeError(f"Credential file write failed or produced empty output at {_ENV_LOCAL}")
    # Apply to running process immediately (survives until next restart)
    os.environ["ZERODHA_API_KEY"] = api_key
    if api_secret:
        os.environ["ZERODHA_API_SECRET"] = api_secret
    os.environ["ZERODHA_ACCESS_TOKEN"] = access_token
    sync_insight_kite_session()
    # Bust the token validity cache so the next status check uses the new token.
    _invalidate_token_cache()


def sync_insight_kite_session() -> None:
    """Publish only the read-only market-data credentials to Insight Data's isolated volume."""
    configured_path = os.environ.get("INSIGHT_KITE_SESSION_FILE", "").strip()
    if not configured_path:
        return
    path = Path(configured_path).expanduser()
    api_key = (_read_env("ZERODHA_API_KEY") or _read_env("KITE_API_KEY")).strip()
    access_token = (_read_env("ZERODHA_ACCESS_TOKEN") or _read_env("KITE_ACCESS_TOKEN")).strip()
    if not api_key or not access_token:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = f"ZERODHA_API_KEY={api_key}\nZERODHA_ACCESS_TOKEN={access_token}\n"
    login_at = _login_at()
    if login_at:   # T-839 / T-826: Insight reports the login time from this, not from the file's mtime
        payload += f"ZERODHA_LOGIN_AT={login_at}\n"
    try:
        if path.read_text(encoding="utf-8") == payload:
            return   # unchanged: a restart must not look like a new login
    except OSError:
        pass
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n", dir=str(path.parent),
                                     prefix=".kite-session-", suffix=".tmp") as tmp:
        tmp.write(payload)
        tmp_path = Path(tmp.name)
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(path)


def _remove_from_env_local(keys: list[str]) -> None:
    if not _ENV_LOCAL.exists():
        return
    lines = [
        line for line in _ENV_LOCAL.read_text(encoding="utf-8").splitlines()
        if not any(line.strip().startswith(f"{k}=") for k in keys)
    ]
    # Atomic like the save paths (review 5 Oct): an interrupted disconnect never leaves a truncated .env.local.
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n", dir=str(_ENV_LOCAL.parent),
                                     prefix=".kite-env-", suffix=".tmp") as tmp:
        tmp.write("\n".join(lines) + "\n")
        tmp_path = Path(tmp.name)
    tmp_path.replace(_ENV_LOCAL)
