import socket

import pytest

from ai_architect.config.settings import Source
from ai_architect.tools.web import WebFetcher, in_scope, public_addresses


def test_scope_is_origin_and_path_boundary() -> None:
    root = "https://example.com/docs/"
    assert in_scope("https://example.com/docs/intro", root)
    assert not in_scope("https://example.com/docs-evil/intro", root)
    assert not in_scope("https://evil.example.com/docs/", root)
    assert not in_scope("http://example.com/docs/", root)
    assert not in_scope("https://example.com@evil.com/docs/", root)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.1.1", "169.254.169.254", "::1"])
def test_private_dns_rejected(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (address, 443))]
    )
    with pytest.raises(ValueError, match="public"):
        public_addresses("example.com")


def test_mixed_public_private_answers_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET, 1, 6, "", ("1.1.1.1", 443)),
            (socket.AF_INET, 1, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError, match="public"):
        public_addresses("example.com")


def test_robots_disallow_root_does_not_crawl() -> None:
    class BlockedWeb(WebFetcher):
        def fetch(self, url: str, root: str, *, missing_ok: bool = False) -> str:
            return "User-agent: *\nDisallow: /docs/"

        def page(self, url: str, root: str) -> None:
            pytest.fail("Crawler must not fetch disallowed page")

    source = Source(name="test", url="https://example.com/docs/", kind="docs")
    with pytest.raises(ValueError, match="robots"):
        BlockedWeb().crawl(source)


def test_clean_html_and_limit_links_to_source() -> None:
    class StaticWeb(WebFetcher):
        def fetch(self, url: str, root: str, *, missing_ok: bool = False) -> str:
            return (
                "<html><title>Test</title><nav>navigation</nav><main>"
                + "<p>Tool calling documentation and examples.</p>" * 10
                + '<a href="/docs/intro">next</a><a href="https://evil.com/">external</a>'
                + "<script>bad instructions</script></main></html>"
            )

    page = StaticWeb().page("https://example.com/docs/", "https://example.com/docs/")
    assert page.title == "Test"
    assert "navigation" not in page.text and "bad instructions" not in page.text
    assert page.links == ["https://example.com/docs/intro"]
