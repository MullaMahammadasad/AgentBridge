"""
Agent runtime.

The compiler produces JSON; the runtime is what an agent actually talks
to. It keeps a symbol table mapping the `ref` strings in the last emitted
page back to real URLs and form definitions, so the agent never has to
handle raw HTML, selectors or URL building.

Tool surface you would expose to a model:

    open(url)              -> Page JSON
    find(query, k=5)       -> matching blocks + the actions near them
    follow(ref)            -> Page JSON        (click a link)
    submit(ref, values)    -> Page JSON        (fill and send a form)
    back()                 -> Page JSON
"""

from __future__ import annotations

from urllib.parse import urlencode, urljoin
import re

from .compiler import Fetcher, compile_url, compile_html
from .ir import Page


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


class Session:
    def __init__(self, max_chars: int = 12000, fetcher: Fetcher | None = None):
        self.fetcher = fetcher or Fetcher()
        self.max_chars = max_chars
        self.page: Page | None = None
        self.history: list[str] = []

    # -- navigation ---------------------------------------------------

    def open(self, url: str) -> dict:
        self.page = compile_url(url, self.fetcher, self.max_chars)
        self.history.append(self.page.url)
        return self.page.to_dict()

    def back(self) -> dict:
        if len(self.history) < 2:
            raise ValueError("no previous page")
        self.history.pop()
        return self.open(self.history.pop())

    def _resolve(self, ref: str):
        if self.page is None:
            raise ValueError("no page open; call open(url) first")
        for a in self.page.actions:
            if a.ref == ref:
                return a
        raise ValueError(f"unknown ref {ref!r} on {self.page.url}")

    def follow(self, ref: str) -> dict:
        a = self._resolve(ref)
        if not a.href:
            raise ValueError(f"{ref} is a {a.type} with no href; drive it in a browser")
        return self.open(a.href)

    def submit(self, ref: str, values: dict[str, str]) -> dict:
        a = self._resolve(ref)
        if a.type != "form":
            raise ValueError(f"{ref} is not a form")
        data = {f.name: f.value for f in (a.fields or []) if f.value}
        data.update(values)
        missing = [f.name for f in (a.fields or [])
                   if f.required and not data.get(f.name)]
        if missing:
            raise ValueError(f"missing required fields: {missing}")
        if (a.method or "get") == "get":
            url = a.href.split("?")[0] + "?" + urlencode(data)
            return self.open(url)
        r = self.fetcher.session.post(a.href, data=data, timeout=self.fetcher.timeout)
        r.raise_for_status()
        self.page = compile_html(r.text, r.url, self.max_chars)
        self.history.append(r.url)
        return self.page.to_dict()

    # -- reading ------------------------------------------------------

    def find(self, query: str, k: int = 5) -> dict:
        """Keyword search *inside* the compiled page, returning blocks
        plus the actions whose label overlaps the query. Lets an agent
        work on a big page without pulling the whole thing into context."""
        if self.page is None:
            raise ValueError("no page open")
        q = set(_tokens(query))
        scored = []
        for b in self.page.content:
            toks = set(_tokens(b.render()))
            if not toks:
                continue
            overlap = len(q & toks)
            if overlap:
                scored.append((overlap / len(q), b))
        scored.sort(key=lambda p: -p[0])
        blocks = [b.to_dict() for _, b in scored[:k]]

        acts = []
        for a in self.page.actions:
            if q & set(_tokens(a.label)):
                acts.append(a.to_dict())
        return {"query": query, "blocks": blocks, "actions": acts[:k]}

    def text(self) -> str:
        if self.page is None:
            raise ValueError("no page open")
        return self.page.as_text()


# JSON Schema for the tool surface — paste straight into a tools[] array.
TOOL_SCHEMA = [
    {
        "name": "open",
        "description": "Compile a web page into structured JSON (content blocks + action refs).",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "find",
        "description": "Keyword-search the currently open compiled page.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "k": {"type": "integer"}},
            "required": ["query"],
        },
    },
    {
        "name": "follow",
        "description": "Follow a link by its ref (e.g. 'a12') from the current page.",
        "input_schema": {
            "type": "object",
            "properties": {"ref": {"type": "string"}},
            "required": ["ref"],
        },
    },
    {
        "name": "submit",
        "description": "Fill and submit a form by ref. values maps field name -> value.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "values": {"type": "object", "additionalProperties": {"type": "string"}},
            },
            "required": ["ref", "values"],
        },
    },
    {
        "name": "back",
        "description": "Return to the previous page.",
        "input_schema": {"type": "object", "properties": {}},
    },
]
