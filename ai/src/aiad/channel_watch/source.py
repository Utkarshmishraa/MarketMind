"""Where the channel's posts come from: one interface, two sources (owner 19 Nov 2026: no bot, no Telegram login of ours).

The live source is the owner's own Chrome: the extension in tools/channel-extension reads the one channel's DOM in the
owner's logged-in web.telegram.org and POSTs each new message to the app's owner-only ingest route (ideas ->
``POST /v1/channel-watch/posts``). It is not a class here: posts arrive through ``aiad.channel_watch.ingest``. No Telegram
credential exists anywhere in MarketMind.

``RecordedSource`` replays posts from a list or a file: the tests, and a replay of a past day through the whole chain.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from aiad.channel_watch.contracts import Post

OnPost = Callable[[Post], None]


class ChannelSource(Protocol):
    """A source of channel posts. ``run`` blocks, calling ``on_post`` for each post in order, until the source is
    exhausted or ``should_stop()`` is true."""
    label: str

    def run(self, on_post: OnPost, should_stop: Callable[[], bool]) -> None:
        """Deliver posts to ``on_post`` until exhausted or stopped."""


def load_recorded(path: str | Path) -> list[Post]:
    """Posts from a JSON file (a list of post rows) or a JSON-lines file, oldest first."""
    text = Path(path).read_text(encoding="utf-8")
    rows = json.loads(text) if text.lstrip().startswith("[") else [json.loads(line) for line in text.splitlines() if line.strip()]
    return sorted((Post.from_dict(r) for r in rows), key=lambda p: (p.at, p.post_id))


class RecordedSource:
    """Replays recorded posts (a list or a file). Used by the tests and by a replay of a past day."""
    label = "recorded"

    def __init__(self, posts: list[Post] | str | Path) -> None:
        self.posts = sorted(posts, key=lambda p: (p.at, p.post_id)) if isinstance(posts, list) else load_recorded(posts)

    def run(self, on_post: OnPost, should_stop: Callable[[], bool]) -> None:
        """Deliver every post in time order (stops early when asked)."""
        for post in self.posts:
            if should_stop():
                return
            on_post(post)
