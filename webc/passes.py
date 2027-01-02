"""
The pass pipeline.

Each pass mirrors a stage of a real compiler:

  1. parse        HTML -> DOM                        (front end)
  2. strip        drop non-semantic nodes            (dead code elimination)
  3. landmark     label header/nav/main/aside/footer (semantic analysis)
  4. dedupe       remove repeated chrome             (CSE)
  5. flatten      collapse wrapper-only elements     (constant folding)
  6. codegen      DOM subtree -> typed Blocks
  7. link         collect links/forms -> Actions with stable refs
  8. classify     infer page kind + nav relations
  9. budget       fit output to a character/token budget

Passes are plain functions so you can reorder, drop or add your own.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse, parse_qsl

from bs4 import BeautifulSoup, Tag, NavigableString, Comment

from .ir import Block, Action, Field, Page

# --------------------------------------------------------------------------
# tables of knowledge
# --------------------------------------------------------------------------

DROP_TAGS = {
    "script", "style", "noscript", "template", "svg", "canvas", "iframe",
    "link", "meta", "object", "embed", "param", "map", "area", "base",
}

# class/id substrings that almost always mean chrome, not content
CHROME_HINTS = (
    "cookie", "consent", "gdpr", "newsletter", "subscribe", "signup-modal",
    "advert", "-ads", "ads-", "adsbygoogle", "sponsor", "promo", "banner",
    "social-share", "share-buttons", "breadcrumb", "skip-link",
    "back-to-top", "modal", "popup", "overlay", "toast", "carousel-control",
)

BLOCK_LEVEL = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl", "table",
    "pre", "blockquote", "figure", "img", "hr", "article", "section",
    "div", "li", "td", "th", "tr", "main", "aside", "nav", "header",
    "footer", "form", "details", "video", "audio",
}

INLINE_WRAPPERS = {"span", "font", "b", "i", "u", "em", "strong", "small"}

REL_KEYWORDS = {
    "next": ("next", "older", "more", "›", "»", "siguiente"),
    "prev": ("prev", "previous", "newer", "‹", "«", "back"),
}

WS = re.compile(r"[\s\u00a0\u200b]+")


def _txt(node) -> str:
    return WS.sub(" ", node.get_text(" ", strip=True)).strip()


def _attr_blob(tag: Tag) -> str:
    cls = tag.get("class") or []
    if isinstance(cls, str):
        cls = [cls]
    return " ".join([*cls, tag.get("id") or "", tag.get("role") or "",
                     tag.get("data-testid") or ""]).lower()


# --------------------------------------------------------------------------
# 1. parse
# --------------------------------------------------------------------------

def parse(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


# --------------------------------------------------------------------------
# 2. strip  (dead code elimination)
# --------------------------------------------------------------------------

def strip(soup: BeautifulSoup, diag: list[str]) -> BeautifulSoup:
    removed = 0
    for tag in soup.find_all(list(DROP_TAGS)):
        tag.decompose()
        removed += 1

    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or getattr(tag, "decomposed", False):
            continue
        if tag.attrs is None:            # detached during an earlier decompose
            continue
        # explicitly hidden
        if tag.has_attr("hidden") or tag.get("aria-hidden") == "true":
            tag.decompose()
            removed += 1
            continue
        style = (tag.get("style") or "").replace(" ", "").lower()
        if "display:none" in style or "visibility:hidden" in style:
            tag.decompose()
            removed += 1
            continue
        blob = _attr_blob(tag)
        essential = tag.name in ("html", "body", "main", "h1") or tag.find(["main", "h1"])
        if blob and not essential and any(h in blob for h in CHROME_HINTS):
            # keep it only if it carries a lot of prose (false-positive guard)
            if len(_txt(tag)) < 400:
                tag.decompose()
                removed += 1

    diag.append(f"strip: removed {removed} nodes")
    return soup


# --------------------------------------------------------------------------
# 3. landmark  (semantic analysis)
# --------------------------------------------------------------------------

def find_main(soup: BeautifulSoup, diag: list[str]) -> Tag:
    """Pick the subtree that carries the page's actual message."""
    for sel in ("main", "[role=main]", "article", "#content", "#main",
                ".post-content", ".article-body", ".markdown-body"):
        node = soup.select_one(sel)
        if node and len(_txt(node)) > 120:
            diag.append(f"landmark: main = {sel}")
            return node

    # density heuristic: best text-to-tag ratio among candidates
    best, best_score = None, 0.0
    for tag in soup.find_all(["div", "section", "td"]):
        text = _txt(tag)
        if len(text) < 200:
            continue
        links = sum(len(_txt(a)) for a in tag.find_all("a"))
        ntags = max(1, len(tag.find_all(True)))
        score = (len(text) - links) / (ntags ** 0.5)
        if score > best_score:
            best, best_score = tag, score
    if best is not None:
        diag.append(f"landmark: main = density heuristic (score {best_score:.0f})")
        return best
    diag.append("landmark: main = <body> (fallback)")
    return soup.body or soup


def region_of(tag: Tag) -> str:
    """Nearest enclosing landmark: main|nav|header|footer|aside."""
    node = tag
    while node is not None and isinstance(node, Tag):
        name = node.name
        role = (node.get("role") or "").lower()
        if name in ("nav", "header", "footer", "aside", "main") :
            return "main" if name == "main" else name
        if role in ("navigation", "banner", "contentinfo", "complementary", "main"):
            return {"navigation": "nav", "banner": "header",
                    "contentinfo": "footer", "complementary": "aside",
                    "main": "main"}[role]
        node = node.parent
    return "body"


# --------------------------------------------------------------------------
# 4/5. dedupe + flatten
# --------------------------------------------------------------------------

def flatten(root: Tag) -> Tag:
    """Collapse wrapper elements that add nesting but no meaning."""
    for tag in root.find_all(list(INLINE_WRAPPERS)):
        tag.unwrap()
    changed = True
    while changed:
        changed = False
        for tag in root.find_all("div"):
            kids = [c for c in tag.children
                    if not (isinstance(c, NavigableString) and not c.strip())]
            if len(kids) == 1 and isinstance(kids[0], Tag) and kids[0].name in ("div", "section"):
                tag.unwrap()
                changed = True
                break
    return root


# --------------------------------------------------------------------------
# 6. codegen: DOM -> typed blocks
# --------------------------------------------------------------------------

def _lang_of(pre: Tag) -> str | None:
    blob = _attr_blob(pre) + " " + _attr_blob(pre.find("code") or pre)
    m = re.search(r"(?:language|lang|highlight)[-_]([a-z0-9+#]+)", blob)
    return m.group(1) if m else None


def codegen(root: Tag, base_url: str, diag: list[str]) -> list[Block]:
    blocks: list[Block] = []
    n = 0

    def emit(b: Block) -> None:
        nonlocal n
        key = b.render()
        if not key.strip() or (blocks and blocks[-1].render() == key):
            return
        n += 1
        b.id = f"c{n}"
        blocks.append(b)

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                t = WS.sub(" ", str(child)).strip()
                if len(t) > 1:
                    emit(Block(id="", type="text", text=t))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name

            if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                emit(Block(id="", type="heading", level=int(name[1]), text=_txt(child)))
            elif name == "p":
                t = _txt(child)
                if t:
                    emit(Block(id="", type="text", text=t))
            elif name in ("ul", "ol"):
                items = [_txt(li) for li in child.find_all("li", recursive=False)]
                items = [i for i in items if i]
                if items:
                    emit(Block(id="", type="list", items=items))
            elif name == "pre":
                emit(Block(id="", type="code", lang=_lang_of(child),
                           text=child.get_text().rstrip()))
            elif name == "blockquote":
                emit(Block(id="", type="quote", text=_txt(child)))
            elif name == "table":
                cols, rows = _table(child)
                if rows:
                    emit(Block(id="", type="table", columns=cols, rows=rows))
            elif name == "img":
                alt = child.get("alt") or ""
                src = child.get("src") or child.get("data-src")
                if src and (alt or "logo" not in (src or "").lower()):
                    emit(Block(id="", type="image", alt=alt or None,
                               src=urljoin(base_url, src)))
            elif name in ("video", "audio"):
                emit(Block(id="", type="media", text=name,
                           src=urljoin(base_url, child.get("src") or "")))
            elif name in ("form", "button", "input", "select", "textarea",
                          "label", "fieldset", "hr", "a"):
                # interactive: represented in the action stream, not content.
                # (inline links inside <p>/<li> are still captured as text,
                #  because those parents are serialised whole.)
                continue
            else:
                walk(child)

    walk(root)
    diag.append(f"codegen: {len(blocks)} blocks")
    return blocks


def _table(tbl: Tag) -> tuple[list[str], list[list[str]]]:
    rows_raw = tbl.find_all("tr")
    if not rows_raw:
        return [], []
    head = [_txt(c) for c in rows_raw[0].find_all(["th", "td"])]
    body = []
    for tr in rows_raw[1:]:
        cells = [_txt(c) for c in tr.find_all(["td", "th"])]
        if any(cells):
            body.append(cells)
    if not body:                     # single-row table
        body, head = [head], [f"col{i+1}" for i in range(len(head))]
    return head, body


# --------------------------------------------------------------------------
# 7. link: build the action stream
# --------------------------------------------------------------------------

def link(soup: BeautifulSoup, base_url: str, diag: list[str]) -> tuple[list[Action], dict]:
    actions: list[Action] = []
    nav: dict[str, object] = {}
    host = urlparse(base_url).netloc
    seen: set[tuple[str, str]] = set()
    n = 0

    def ref() -> str:
        nonlocal n
        n += 1
        return f"a{n}"

    # forms first: they are the highest-value affordance for an agent
    for form in soup.find_all("form"):
        fields: list[Field] = []
        for el in form.find_all(["input", "select", "textarea"]):
            name = el.get("name")
            if not name:
                continue
            ftype = el.get("type") or ("select" if el.name == "select" else "text")
            if ftype == "hidden":
                fields.append(Field(name=name, type="hidden", value=el.get("value")))
                continue
            opts = None
            if el.name == "select":
                opts = [_txt(o) for o in el.find_all("option")][:25]
            fields.append(Field(
                name=name,
                type=ftype,
                label=_label_for(form, el),
                value=el.get("value") or None,
                required=el.has_attr("required"),
                options=opts,
            ))
        if not fields:
            continue
        submit = form.find(["button", "input"], attrs={"type": "submit"})
        label = (_txt(submit) if submit else "") or _txt(form.find("legend") or form)[:60] or "submit"
        is_search = any(f.type == "search" or f.name in ("q", "query", "s", "search")
                        for f in fields)
        actions.append(Action(
            ref=ref(), type="form", label=label,
            href=urljoin(base_url, form.get("action") or base_url),
            method=(form.get("method") or "get").lower(),
            fields=fields,
            rel="search" if is_search else None,
            selector=_selector(form),
        ))

    # links
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("javascript:", "#")):
            continue
        abs_url = urljoin(base_url, href)
        label = _txt(a) or a.get("aria-label") or a.get("title") or ""
        if not label:
            continue
        key = (label.lower()[:60], abs_url)
        if key in seen:
            continue
        seen.add(key)

        rel = None
        rel_attr = " ".join(a.get("rel") or []).lower()
        low = label.lower()
        for r, words in REL_KEYWORDS.items():
            if r in rel_attr or any(low == w or low.startswith(w + " ") for w in words):
                rel = r
        if rel_attr in ("canonical",):
            rel = "canonical"
        if urlparse(abs_url).netloc != host:
            rel = rel or "external"

        actions.append(Action(ref=ref(), type="link", label=label[:120],
                              href=abs_url, rel=rel,
                              selector=_selector(a)))
        if rel in ("next", "prev"):
            nav.setdefault(rel, abs_url)

    # buttons that are not inside a form (SPA affordances)
    for b in soup.find_all("button"):
        if b.find_parent("form"):
            continue
        label = _txt(b) or b.get("aria-label") or ""
        if not label:
            continue
        actions.append(Action(ref=ref(), type="button", label=label[:80],
                              selector=_selector(b)))

    diag.append(f"link: {len(actions)} actions")
    return actions, nav


def _label_for(form: Tag, el: Tag) -> str | None:
    if el.get("aria-label"):
        return el["aria-label"]
    eid = el.get("id")
    if eid:
        lab = form.find("label", attrs={"for": eid})
        if lab:
            return _txt(lab)
    lab = el.find_parent("label")
    if lab:
        return _txt(lab)
    return el.get("placeholder") or None


def _selector(tag: Tag) -> str:
    """Cheap, reasonably stable CSS path for browser-driven execution."""
    if tag.get("id"):
        return f"#{tag['id']}"
    parts = []
    node = tag
    while isinstance(node, Tag) and node.name != "[document]" and len(parts) < 4:
        seg = node.name
        cls = node.get("class") or []
        if cls:
            seg += "." + ".".join(cls[:2])
        siblings = [s for s in (node.parent.find_all(node.name, recursive=False)
                                if node.parent else [])]
        if len(siblings) > 1:
            seg += f":nth-of-type({siblings.index(node) + 1})"
        parts.append(seg)
        node = node.parent
    return " > ".join(reversed(parts))


# --------------------------------------------------------------------------
# 8. classify
# --------------------------------------------------------------------------

def classify(page: Page) -> str:
    text_len = sum(len(b.text or "") for b in page.content if b.type == "text")
    headings = [b for b in page.content if b.type == "heading"]
    forms = [a for a in page.actions if a.type == "form"]
    links = [a for a in page.actions if a.type == "link"]

    if any(a.rel == "search" for a in forms) and text_len < 400:
        return "search_results" if len(links) > 25 else "form"
    if forms and text_len < 300:
        return "form"
    if text_len > 1200 and len(headings) >= 1:
        return "article"
    if len(links) > 30 and text_len < 1500:
        return "listing"
    return "document"


# --------------------------------------------------------------------------
# 9. budget
# --------------------------------------------------------------------------

def budget(page: Page, max_chars: int) -> Page:
    """Fit the page into a budget, dropping the least informative last.

    Priority: headings > early paragraphs > tables/code > later paragraphs
    > images. Actions are trimmed only after content, and navigation
    actions (next/prev/search) are never dropped.
    """
    if max_chars <= 0:
        return page

    def score(i: int, b: Block) -> float:
        base = {"heading": 100, "text": 60, "list": 55, "table": 70,
                "code": 65, "quote": 50, "image": 10, "media": 10}.get(b.type, 40)
        return base - i * 0.05

    total = sum(b.weight() for b in page.content)
    if total > max_chars:
        ranked = sorted(enumerate(page.content), key=lambda p: -score(*p))
        keep, used = set(), 0
        for i, b in ranked:
            w = b.weight()
            if used + w > max_chars:
                units = b.rows if b.type == "table" else b.items if b.type == "list" else None
                if not units:
                    continue
                full = len(units)
                while units and used + b.weight() > max_chars:
                    units.pop()
                if not units:
                    continue
                page.diagnostics.append(f"budget: {b.id} shows {len(units)} of {full} entries")
                w = b.weight()
            keep.add(i)
            used += w
        page.content = [b for i, b in enumerate(page.content) if i in keep]
        page.truncated = True

    hard = max(40, max_chars // 120)
    if len(page.actions) > hard:
        def keep_action(a: Action) -> int:
            if a.type == "form" or a.rel in ("next", "prev", "search"):
                return 0
            return 1
        page.diagnostics.append(f"budget: shows {hard} of {len(page.actions)} actions")
        page.actions = sorted(page.actions, key=keep_action)[:hard]
        page.actions.sort(key=lambda a: int(a.ref[1:]))
        page.truncated = True
    return page
