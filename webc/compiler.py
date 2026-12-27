"""Driver: URL or HTML string -> Page IR."""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests

from . import passes
from .ir import Page

UA = "webc/0.1 (+agent web compiler; contact: you@example.com)"
CACHE_DIR = os.path.expanduser("~/.cache/webc")


class Fetcher:
    """Polite HTTP front end. Swap for Playwright when a page needs JS."""

    def __init__(self, timeout: int = 20, cache: bool = True, ua: str = UA):
        self.timeout = timeout
        self.cache = cache
        self.session = requests.Session()
        self.session.headers["User-Agent"] = ua
        self.session.headers["Accept"] = "text/html,application/xhtml+xml"

    def get(self, url: str) -> tuple[str, str]:
        """Return (final_url, html)."""
        key = hashlib.sha256(url.encode()).hexdigest()[:20]
        path = os.path.join(CACHE_DIR, key + ".html")
        if self.cache and os.path.exists(path) and time.time() - os.path.getmtime(path) < 3600:
            with open(path, encoding="utf-8") as fh:
                head, _, body = fh.read().partition("\n")
                return head, body
        r = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        r.raise_for_status()
        html = r.text
        if self.cache:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(r.url + "\n" + html)
        return r.url, html


def compile_html(html: str, url: str = "", max_chars: int = 12000,
                 selectors: bool = False) -> Page:
    diag: list[str] = []
    soup = passes.parse(html)

    title = ""
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    lang = (soup.html.get("lang") if soup.html else None)
    desc = None
    meta = soup.find("meta", attrs={"name": "description"}) or \
        soup.find("meta", attrs={"property": "og:description"})
    if meta and meta.get("content"):
        desc = meta["content"].strip()
    canonical = soup.find("link", rel="canonical")
    canon_href = urljoin(url, canonical["href"]) if canonical and canonical.get("href") else None

    raw_len = len(html)

    # the action stream is collected from the *whole* document, because
    # navigation and forms usually live outside <main>
    soup = passes.strip(soup, diag)
    actions, nav = passes.link(soup, url, diag)

    main = passes.find_main(soup, diag)
    main = passes.flatten(main)
    content = passes.codegen(main, url, diag)

    if canon_href:
        nav["canonical"] = canon_href

    page = Page(
        url=url,
        title=title,
        lang=lang,
        description=desc,
        fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        content=content,
        actions=actions,
        nav=nav,
        diagnostics=diag,
        keep_selectors=selectors,
    )
    page.kind = passes.classify(page)
    page = passes.budget(page, max_chars)

    out_len = len(json.dumps(page.to_dict()))
    page.stats = {
        "input_bytes": raw_len,
        "output_bytes": out_len,
        "ratio": round(raw_len / max(1, out_len), 1),
        "blocks": len(page.content),
        "actions": len(page.actions),
    }
    return page


def compile_url(url: str, fetcher: Fetcher | None = None, max_chars: int = 12000,
                selectors: bool = False) -> Page:
    f = fetcher or Fetcher()
    final_url, html = f.get(url)
    return compile_html(html, final_url, max_chars=max_chars, selectors=selectors)
