"""T-2502 (from the T-2498 audit): the RSS/Atom parser ran every article link through the prose cleaner, which removes
http(s) URLs from text, so every news item was stored with an empty link. A link is now kept when it is one absolute
http(s) URL and dropped (empty) for any other scheme. SIMULATED feed only, no network."""
from src.services import market_feed

SOURCE = {"id": "test", "name": "Publisher", "url": "https://publisher.test/rss", "region": "GLOBAL"}


def fetch(monkeypatch, body: bytes) -> list[dict]:
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return body

    monkeypatch.setattr(market_feed.urllib.request, "urlopen", lambda *args, **kwargs: Response())
    rows, _, _ = market_feed._fetch_source(SOURCE)
    return rows


def test_rss_and_atom_items_keep_their_https_link(monkeypatch):
    rss = (b"<rss><channel><item><title>SIMULATED Ltd wins order</title>"
           b"<link>https://publisher.test/a?x=1&amp;y=2</link></item></channel></rss>")
    assert [r["link"] for r in fetch(monkeypatch, rss)] == ["https://publisher.test/a?x=1&y=2"]
    atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>SIMULATED board meets</title>'
            b'<link href="http://publisher.test/b"/></entry></feed>')
    assert [r["link"] for r in fetch(monkeypatch, atom)] == ["http://publisher.test/b"]


def test_a_link_that_is_not_one_http_url_is_dropped_not_rewritten(monkeypatch):
    rss = (b"<rss><channel>"
           b"<item><title>SIMULATED one</title><link>javascript:alert(1)</link></item>"
           b"<item><title>SIMULATED two</title><link>/relative/path</link></item>"
           b"<item><title>SIMULATED three</title><link>https://publisher.test/a b</link></item>"
           b"<item><title>SIMULATED four</title><link>data:text/html,x</link></item>"
           b"</channel></rss>")
    assert [r["link"] for r in fetch(monkeypatch, rss)] == ["", "", "", ""]
    assert market_feed._sanitize_link("https://publisher.test/" + "a" * 800) == ""   # too long: dropped, never cut
