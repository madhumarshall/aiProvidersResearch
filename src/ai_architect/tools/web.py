from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup, Tag

from ai_architect.config.settings import Source

USER_AGENT = "AIArchitect/0.1 (+local personal documentation research)"
MAX_BYTES = 2_000_000


def public_addresses(host: str, port: int = 443) -> list[str]:
    addresses = sorted(
        {str(record[4][0]) for record in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    )
    if not addresses or any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise ValueError("Web sources must resolve exclusively to public IP addresses")
    return addresses


def in_scope(url: str, root: str) -> bool:
    target, origin = urlsplit(url), urlsplit(root)
    prefix = origin.path.rstrip("/")
    return (
        target.scheme == origin.scheme == "https"
        and target.netloc == origin.netloc
        and (target.path == prefix or target.path.startswith(prefix + "/") or not prefix)
    )


class PinnedHTTPS(http.client.HTTPSConnection):
    """Resolve once, reject private IPs, connect to that IP with original TLS SNI."""

    def connect(self) -> None:
        address = public_addresses(self.host, self.port)[0]
        sock = socket.create_connection((address, self.port), self.timeout)
        try:
            self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[str]


class WebFetcher:
    def fetch(self, url: str, root: str, *, missing_ok: bool = False) -> str:
        current = url
        for _ in range(5):
            parts = urlsplit(current)
            if (
                not in_scope(current, root)
                or parts.username
                or parts.password
                or parts.port not in (None, 443)
                or not parts.hostname
            ):
                raise ValueError("URL or redirect outside approved HTTPS source scope")
            connection = PinnedHTTPS(parts.hostname, timeout=20)
            try:
                target = parts.path or "/"
                if parts.query:
                    target += "?" + parts.query
                connection.request(
                    "GET",
                    target,
                    headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
                )
                response = connection.getresponse()
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    if not location:
                        raise ValueError("Redirect without location")
                    current = urljoin(current, location)
                    continue
                if response.status in (404, 410) and missing_ok:
                    return ""
                if response.status != 200:
                    raise ValueError(f"Web source returned HTTP {response.status}")
                mime = response.getheader("Content-Type", "").lower()
                if not any(
                    t in mime for t in ("text/", "application/xhtml+xml", "application/xml")
                ):
                    raise ValueError("Source is not a supported text document")
                if response.getheader("Content-Encoding", "identity") != "identity":
                    raise ValueError(
                        "Compressed response rejected; server ignored identity request"
                    )
                data = response.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES:
                    raise ValueError("Source exceeds 2 MB response limit")
                charset = response.headers.get_content_charset() or "utf-8"
                return data.decode(charset, errors="replace")
            finally:
                connection.close()
        raise ValueError("Too many redirects")

    def page(self, url: str, root: str) -> Page:
        html = self.fetch(url, root)
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else url
        main_tag = soup.find("main") or soup.find("article")
        main = main_tag if isinstance(main_tag, Tag) else soup
        text = "\n".join(line.strip() for line in main.get_text("\n").splitlines() if line.strip())
        links = sorted(
            {
                urldefrag(urljoin(url, str(a["href"])))[0]
                for a in main.find_all("a", href=True)
                if in_scope(urldefrag(urljoin(url, str(a["href"])))[0], root)
                and not urlsplit(urljoin(url, str(a["href"]))).query
            }
        )
        if len(text) < 80:
            raise ValueError("Source has insufficient static text (possibly JavaScript-only)")
        return Page(url, title, text[:200000], links)

    def crawl(self, source: Source, max_pages: int = 5) -> list[Page]:
        if not 1 <= max_pages <= 25:
            raise ValueError("max_pages must be between 1 and 25")
        parts = urlsplit(source.url)
        origin = f"{parts.scheme}://{parts.netloc}/"
        robot_url = urljoin(origin, "robots.txt")
        robot = RobotFileParser()
        robot.parse(self.fetch(robot_url, origin, missing_ok=True).splitlines())
        delay = max(1.0, float(robot.crawl_delay("AIArchitect") or robot.crawl_delay("*") or 0))
        if delay > 30:
            raise ValueError("Source requests >30s crawl delay; use a manual approved export")
        queue = deque([source.url])
        seen: set[str] = set()
        pages: list[Page] = []
        while queue and len(pages) < max_pages:
            url = queue.popleft()
            if url in seen:
                continue
            seen.add(url)
            if not robot.can_fetch("AIArchitect", url):
                if url == source.url:
                    raise ValueError("Source disallows crawling in robots.txt")
                continue
            page = self.page(url, source.url)
            pages.append(page)
            queue.extend(link for link in page.links if link not in seen)
            if queue and len(pages) < max_pages:
                time.sleep(delay)
        return pages
