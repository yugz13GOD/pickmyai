"""Tools the research agents use: polite page fetching and HTML-to-text conversion."""
from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from ..config import settings


@dataclass
class FetchResult:
    url: str
    status: int
    text: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300 and bool(self.text.strip())

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


class Fetcher(Protocol):
    def __call__(self, url: str) -> FetchResult: ...


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "head"}
    BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "th",
             "ul", "ol", "table", "header", "footer", "main", "nav", "dd", "dt"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):  # noqa: ANN001
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    if "<" not in html:
        return html.strip()
    p = _TextExtractor()
    try:
        p.feed(html)
        p.close()
    except Exception:  # malformed HTML: keep what we parsed
        pass
    text = "".join(p.parts)
    text = re.sub(r"[ \t\r\f\v\u00a0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


class HttpFetcher:
    """Respects robots.txt, sends an identifying User-Agent, rate-limits per host."""

    def __init__(self, min_interval: float = 2.0, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=settings.fetch_timeout, follow_redirects=True,
                                             headers={"User-Agent": settings.user_agent,
                                                      "Accept": "text/html,application/xhtml+xml,text/plain"})
        self.min_interval = min_interval
        self._last: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}

    def _allowed(self, url: str) -> bool:
        host = urlparse(url).scheme + "://" + urlparse(url).netloc
        if host not in self._robots:
            rp = RobotFileParser()
            try:
                r = self.client.get(host + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[host] = rp
                else:
                    self._robots[host] = None
            except httpx.HTTPError:
                self._robots[host] = None
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(settings.user_agent, url)

    def __call__(self, url: str) -> FetchResult:
        host = urlparse(url).netloc
        wait = self.min_interval - (time.monotonic() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()
        try:
            if not self._allowed(url):
                return FetchResult(url, 0, "", "blocked by robots.txt")
            r = self.client.get(url)
            return FetchResult(str(r.url), r.status_code, html_to_text(r.text) if r.status_code < 400 else "",
                               "" if r.status_code < 400 else f"HTTP {r.status_code}")
        except httpx.HTTPError as e:
            return FetchResult(url, 0, "", f"{type(e).__name__}: {e}"[:300])


class StaticFetcher:
    """Serves fixed pages (tests, demos, replaying stored snapshots)."""

    def __init__(self, pages: dict[str, str] | Callable[[str], str | None]):
        self.pages = pages

    def __call__(self, url: str) -> FetchResult:
        html = self.pages(url) if callable(self.pages) else self.pages.get(url)
        if html is None:
            return FetchResult(url, 404, "", "HTTP 404")
        return FetchResult(url, 200, html_to_text(html))
