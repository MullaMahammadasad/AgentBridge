"""
Intermediate Representation for the web compiler.

The whole point of the IR: a human page mixes *things to read* with
*things to do*, plus a large amount of chrome that means nothing to an
agent. The IR splits a page into three disjoint streams:

    content[]  -> what the page says          (read)
    actions[]  -> what the page lets you do   (act)
    nav{}      -> where the page can take you (move)

Every action carries a stable `ref` so an agent can say "submit a2"
instead of inventing a CSS selector.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


# --------------------------------------------------------------------------
# content stream
# --------------------------------------------------------------------------

@dataclass
class Block:
    """One readable unit of the page."""
    id: str
    type: str                       # heading|text|list|table|code|quote|image|media
    text: str | None = None
    level: int | None = None        # heading depth
    items: list[str] | None = None  # list
    columns: list[str] | None = None
    rows: list[list[str]] | None = None
    lang: str | None = None         # code
    src: str | None = None          # image / media
    alt: str | None = None
    # provenance: lets a caller go back to the original document
    path: str | None = None         # css-ish path in the source DOM

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}

    def weight(self) -> int:
        """Rough cost in characters. Used by the budget pass."""
        return len(self.render())

    def render(self) -> str:
        if self.type == "heading":
            return f"{'#' * (self.level or 1)} {self.text or ''}"
        if self.type in ("text", "quote"):
            return self.text or ""
        if self.type == "list":
            return "\n".join(f"- {i}" for i in (self.items or []))
        if self.type == "code":
            return f"```{self.lang or ''}\n{self.text or ''}\n```"
        if self.type == "table":
            head = " | ".join(self.columns or [])
            body = "\n".join(" | ".join(r) for r in (self.rows or []))
            return f"{head}\n{body}"
        if self.type == "image":
            return f"[image: {self.alt or self.src or ''}]"
        return self.text or ""


# --------------------------------------------------------------------------
# action stream
# --------------------------------------------------------------------------

@dataclass
class Field:
    name: str
    type: str = "text"              # text|select|checkbox|radio|hidden|file|...
    label: str | None = None
    value: str | None = None
    required: bool = False
    options: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, False)}


@dataclass
class Action:
    """Something an agent can invoke. `ref` is stable within a page."""
    ref: str
    type: str                       # link|form|button
    label: str
    href: str | None = None
    method: str | None = None
    fields: list[Field] | None = None
    rel: str | None = None          # next|prev|canonical|search|download|auth|...
    selector: str | None = None     # for browser-driven execution

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in asdict(self).items() if v is not None}
        if self.fields is not None:
            d["fields"] = [f.to_dict() for f in self.fields]
        return d


# --------------------------------------------------------------------------
# page
# --------------------------------------------------------------------------

@dataclass
class Page:
    url: str
    title: str = ""
    kind: str = "document"          # article|listing|search_results|form|app|document
    lang: str | None = None
    description: str | None = None
    fetched_at: str | None = None
    content: list[Block] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    nav: dict[str, Any] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)
    keep_selectors: bool = False
    stats: dict[str, Any] = field(default_factory=dict)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "url": self.url,
            "title": self.title,
            "kind": self.kind,
        }
        if self.lang:
            out["lang"] = self.lang
        if self.description:
            out["description"] = self.description
        if self.fetched_at:
            out["fetched_at"] = self.fetched_at
        out["content"] = [b.to_dict() for b in self.content]
        acts = [a.to_dict() for a in self.actions]
        if not self.keep_selectors:
            for a in acts:
                a.pop("selector", None)
        out["actions"] = acts
        if self.nav:
            out["nav"] = self.nav
        if self.truncated:
            out["truncated"] = True
        if self.diagnostics:
            out["diagnostics"] = self.diagnostics
        if self.stats:
            out["stats"] = self.stats
        return out

    def as_text(self) -> str:
        """Markdown view of the same IR, for models that prefer prose."""
        lines = [f"# {self.title}", f"<{self.url}>", ""]
        lines += [b.render() for b in self.content]
        if self.actions:
            lines += ["", "## actions"]
            for a in self.actions:
                if a.type == "form":
                    names = ", ".join(f.name for f in (a.fields or []))
                    lines.append(f"[{a.ref}] form {a.label} ({names}) -> {a.href}")
                else:
                    lines.append(f"[{a.ref}] {a.type} {a.label} -> {a.href or ''}")
        return "\n".join(lines)
