"""Virtual clock reproduces delayed wakeups; no network or actual sleeping."""
import kite_limiter


def test_delayed_grant_cannot_be_followed_by_an_immediate_catchup(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setenv('MIA_KITE_LIMITER_DIR', str(tmp_path))
    monkeypatch.setenv('KITE_LIMIT_QUOTE_PER_SECOND', '20')  # virtual test clock only
    original_reserve = kite_limiter.reserve
    monkeypatch.setattr(kite_limiter, 'reserve', lambda family: original_reserve(family, now=lambda: clock[0]))
    monkeypatch.setattr(kite_limiter.time, 'time', lambda: clock[0])
    def delayed_wakeup(delay):
        clock[0] += delay + 0.1
    monkeypatch.setattr(kite_limiter.time, 'sleep', delayed_wakeup)
    grants = []
    for _ in range(3):
        kite_limiter.acquire_sync('quote')
        grants.append(clock[0])
    assert min(b-a for a,b in zip(grants, grants[1:])) >= 0.05 - 1e-9
