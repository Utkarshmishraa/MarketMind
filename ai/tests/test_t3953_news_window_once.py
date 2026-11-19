"""T-3953 (reopened, live 19 Nov 2026: the first switch to '7 days' once printed "AI news service unavailable" while
the AI page said the model was loaded). A window choice sends the feed read and the reads of your names together; each
found the new window not grouped yet and grouped it for itself at the same time (and, before T-4161, each sorted the
window's stories in the 64 MB temporary space at once). One read groups a window; the others wait and take its answer."""
import threading

from aiad.news import grouping, store
from tests.test_t3099_news_grouping import NOW, conn, put, report  # noqa: F401 (fixture and helpers)

READS = 3


def test_reads_that_arrive_together_group_a_new_window_once(conn, monkeypatch):  # noqa: F811
    put(conn, [report(f"Story number {i} about its own subject {i * 7}", hours=1 + i) for i in range(30)])
    all_in, grouped, answers, errors = threading.Event(), [], [], []
    arrived = threading.Lock()
    count = {"n": 0}
    real_window, real_group = store._window_groups, grouping.group_stories

    def window(*args):
        with arrived:
            count["n"] += 1
            if count["n"] == READS:
                all_in.set()
        return real_window(*args)

    def group(stories):
        grouped.append(len(stories))
        assert all_in.wait(timeout=20), "the other reads never arrived"   # held until every read is at the window
        return real_group(stories)

    monkeypatch.setattr(store, "_window_groups", window)
    monkeypatch.setattr(grouping, "group_stories", group)

    def read():
        own = store.connect()
        try:
            answers.append(store.page(own, region="ALL", window_hours=168, limit=5, now=NOW)["total"])
        except Exception as exc:  # noqa: BLE001 - reported below, on the test's thread
            errors.append(exc)
        finally:
            own.close()

    threads = [threading.Thread(target=read) for _ in range(READS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors and len(answers) == READS and len(set(answers)) == 1 and answers[0] > 0
    assert grouped == [30]                      # old: [30, 30, 30], each read grouped the window for itself
