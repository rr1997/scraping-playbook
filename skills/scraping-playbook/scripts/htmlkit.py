"""A small HTML toolkit on the Python standard library: parse a page into a tree, select elements with CSS
selectors (a useful subset), and pull out visible text, links, tables, meta tags and repeated items.

It exists because BeautifulSoup and lxml come from PyPI. Supported selectors: tag, *, #id, .class,
[attr], [attr=v], [attr~=v], [attr|=v], [attr^=v], [attr$=v], [attr*=v], :first-child, :last-child,
:nth-child(N), :nth-of-type(N), descendant (space) and child (>) combinators, and comma groups.

Field specs (shared with browser/extract_items.js):
    name=css            text of the first match inside the item
    name=css@attr       an attribute of the first match (href and src become absolute URLs)
    name=@attr          an attribute of the item itself
    name[]=css          a list: every match, not just the first
"""
from __future__ import annotations

import functools
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "canvas"}
BLOCK = {"address", "article", "aside", "blockquote", "br", "caption", "dd", "details", "div", "dl", "dt",
         "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
         "li", "main", "nav", "ol", "option", "p", "pre", "section", "summary", "table", "tbody", "tfoot", "thead",
         "tr", "ul"}
CLOSES_P = {"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset", "figure", "footer",
            "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav", "ol", "p", "pre", "section",
            "table", "ul"}
# Start tag -> open elements it closes implicitly (only while they are the innermost open element).
AUTO_CLOSE = {"li": {"li"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"},
              "th": {"td", "th"}, "option": {"option"}, "thead": {"tbody", "tfoot", "tr", "td", "th"},
              "tbody": {"thead", "tbody", "tr", "td", "th"}, "tfoot": {"thead", "tbody", "tr", "td", "th"}}
URL_ATTRS = {"href", "src", "action", "data-src", "data-href", "poster"}


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs=None, parent=None):
        self.tag, self.attrs, self.children, self.parent = tag, attrs or {}, [], parent

    def __repr__(self):
        return f"<{self.tag} {self.attrs}>"

    def iter(self):
        """Descendant elements in document order (iterative, so deep pages cannot hit the recursion limit)."""
        stack = [iter(self.children)]
        while stack:
            for child in stack[-1]:
                if isinstance(child, Node):
                    yield child
                    stack.append(iter(child.children))
                    break
            else:
                stack.pop()

    def element_children(self):
        return [c for c in self.children if isinstance(c, Node)]

    def text(self):
        """Visible text with line breaks around blocks (scripts, styles and the like are skipped)."""
        parts, skip = [], 0
        for kind, n in _walk(self):
            if kind == "text":
                if not skip:
                    parts.append(n)
            elif n.tag in SKIP_TEXT and n is not self:
                skip += 1 if kind == "start" else -1
            elif not skip:
                if n.tag in BLOCK:
                    parts.append("\n")
                elif n.tag in ("td", "th"):
                    parts.append(" ")
        text = re.sub(r"[ \t\r\f\v\u00a0]+", " ", "".join(parts))
        lines = [ln.strip() for ln in text.split("\n")]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()

    def text_inline(self):
        return re.sub(r"\s+", " ", self.text()).strip()

    def get(self, attr, default=None):
        return self.attrs.get(attr, default)


def _walk(node):
    """Yield ("start", el), ("text", str) and ("end", el) events in document order, without recursion."""
    stack = [(node, False)]
    while stack:
        n, done = stack.pop()
        if isinstance(n, str):
            yield "text", n
        elif done:
            yield "end", n
        else:
            yield "start", n
            stack.append((n, True))
            stack.extend((c, False) for c in reversed(n.children))


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        closes = AUTO_CLOSE.get(tag)
        while closes and len(self.stack) > 1 and self.stack[-1].tag in closes:
            self.stack.pop()
        if tag in CLOSES_P and self.stack[-1].tag == "p":
            self.stack.pop()
        node = Node(tag, {k.lower(): ("" if v is None else v) for k, v in attrs}, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in VOID and self.stack[-1].tag == tag.lower():
            self.stack.pop()

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def parse(html: str) -> Node:
    b = _Builder()
    b.feed(html)
    b.close()
    return b.root


# ---------------------------------------------------------------- CSS selectors

class SelectorError(ValueError):
    pass


_TAG = re.compile(r"\*|[a-zA-Z][\w-]*")
_ID = re.compile(r"#([\w-]+)")
_CLS = re.compile(r"\.([\w-]+)")
_ATTR = re.compile(r"""\[\s*([\w:-]+)\s*(?:([~|^$*]?=)\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[^\]\s]+)\s*)?\]""")
_PSEUDO = re.compile(r":(first-child|last-child|nth-child|nth-of-type)(?:\(\s*(\d+)\s*\))?")


def _split_groups(sel):
    out, depth, quote, cur = [], 0, None, []
    for ch in sel:
        if quote:
            quote = None if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return out


def _compound(s, i):
    comp = {"tag": None, "id": None, "classes": [], "attrs": [], "pseudo": []}
    start = i
    m = _TAG.match(s, i)
    if m:
        comp["tag"] = None if m.group() == "*" else m.group().lower()
        i = m.end()
    while i < len(s):
        ch = s[i]
        if ch == "#" and (m := _ID.match(s, i)):
            comp["id"] = m.group(1)
        elif ch == "." and (m := _CLS.match(s, i)):
            comp["classes"].append(m.group(1))
        elif ch == "[" and (m := _ATTR.match(s, i)):
            val = m.group(3)
            if val and val[0] in "\"'":
                val = val[1:-1]
            comp["attrs"].append((m.group(1).lower(), m.group(2), val))
        elif ch == ":" and (m := _PSEUDO.match(s, i)):
            name, num = m.group(1), m.group(2)
            if name.startswith("nth") and num is None:
                raise SelectorError(f":{name}() needs a number, e.g. :{name}(2)")
            comp["pseudo"].append((name, int(num) if num else None))
        elif ch in "#.[:":
            raise SelectorError(f"cannot read {s[i:i + 25]!r} (supported: tag, #id, .class, [attr op value], "
                                ":first-child, :last-child, :nth-child(N), :nth-of-type(N))")
        else:
            break
        i = m.end()
    if i == start:
        raise SelectorError(f"unexpected {s[i:i + 15]!r} in selector {s!r}")
    return comp, i


@functools.lru_cache(maxsize=256)
def compile_selector(sel: str):
    groups = []
    for part in _split_groups(sel):
        part = part.strip()
        if not part:
            raise SelectorError(f"empty selector in {sel!r}")
        seq, i, comb = [], 0, None
        while True:
            comp, i = _compound(part, i)
            seq.append((comb, comp))
            j = i
            while j < len(part) and part[j].isspace():
                j += 1
            if j >= len(part):
                break
            if part[j] in "+~":
                raise SelectorError("sibling combinators (+ and ~) are not supported")
            if part[j] == ">":
                comb, j = ">", j + 1
                while j < len(part) and part[j].isspace():
                    j += 1
            elif j > i:
                comb = " "
            else:
                raise SelectorError(f"unexpected {part[j:j + 15]!r} in selector {part!r}")
            i = j
        groups.append(tuple(seq))
    return tuple(groups)


def _position_ok(el, name, num):
    parent = el.parent
    sibs = parent.element_children() if parent is not None else [el]
    if name == "first-child":
        return sibs[0] is el
    if name == "last-child":
        return sibs[-1] is el
    if name == "nth-child":
        return num >= 1 and len(sibs) >= num and sibs[num - 1] is el
    same = [s for s in sibs if s.tag == el.tag]
    return num >= 1 and len(same) >= num and same[num - 1] is el


def _match_compound(el, c):
    if c["tag"] and el.tag != c["tag"]:
        return False
    if c["id"] and el.attrs.get("id") != c["id"]:
        return False
    if c["classes"]:
        have = set(el.attrs.get("class", "").split())
        if not all(x in have for x in c["classes"]):
            return False
    for name, op, val in c["attrs"]:
        if name not in el.attrs:
            return False
        v = el.attrs[name]
        if op is None:
            continue
        if op == "=" and v != val:
            return False
        if op == "~=" and val not in v.split():
            return False
        if op == "|=" and not (v == val or v.startswith(val + "-")):
            return False
        if op == "^=" and not (val and v.startswith(val)):
            return False
        if op == "$=" and not (val and v.endswith(val)):
            return False
        if op == "*=" and not (val and val in v):
            return False
    return all(_position_ok(el, name, num) for name, num in c["pseudo"])


def _matches(el, seq, k):
    comb, comp = seq[k]
    if not _match_compound(el, comp):
        return False
    if k == 0:
        return True
    p = el.parent
    if seq[k][0] == ">":
        return p is not None and p.tag != "#document" and _matches(p, seq, k - 1)
    while p is not None and p.tag != "#document":
        if _matches(p, seq, k - 1):
            return True
        p = p.parent
    return False


def select(root: Node, selector: str, limit: int | None = None) -> list[Node]:
    """Elements under `root` matching the selector, in document order (like querySelectorAll)."""
    groups = compile_selector(selector)
    out = []
    for el in root.iter():
        if any(_matches(el, seq, len(seq) - 1) for seq in groups):
            out.append(el)
            if limit and len(out) >= limit:
                break
    return out


def select_one(root: Node, selector: str) -> Node | None:
    found = select(root, selector, limit=1)
    return found[0] if found else None


# ---------------------------------------------------------------- extraction

def parse_field(spec: str):
    """'name=css@attr' -> (name, css, attr, many). See the module docstring."""
    if "=" not in spec:
        raise ValueError(f"field {spec!r} must look like name=css or name=css@attr")
    name, rhs = spec.split("=", 1)
    name = name.strip()
    many = name.endswith("[]")
    if many:
        name = name[:-2]
    css, attr = rhs.strip(), "text"
    m = re.match(r"^(.*?)@([\w:-]+)$", css)
    if m:
        css, attr = m.group(1).strip(), m.group(2).lower()
    if css:
        compile_selector(css)  # fail early on a bad selector
    if not name:
        raise ValueError(f"field {spec!r} has no name")
    return name, css, attr, many


def value_of(el: Node, attr: str, base_url: str | None = None):
    if attr == "text":
        return el.text_inline()
    v = el.attrs.get(attr)
    if v is not None and attr in URL_ATTRS and base_url:
        v = urljoin(base_url, v.strip())
    return v


def extract_fields(scope: Node, fields, base_url=None) -> dict:
    out = {}
    for name, css, attr, many in fields:
        targets = [scope] if not css else (select(scope, css) if many else select(scope, css, limit=1))
        vals = [value_of(t, attr, base_url) for t in targets]
        out[name] = [v for v in vals if v not in (None, "")] if many else (vals[0] if vals else None)
    return out


def extract_items(root: Node, item_selector: str, fields, base_url=None, limit=None) -> list[dict]:
    return [extract_fields(el, fields, base_url) for el in select(root, item_selector, limit=limit)]


def links(root: Node, base_url: str | None = None, pattern: str | None = None, limit: int = 2000) -> list[dict]:
    rx = re.compile(pattern) if pattern else None
    out, seen = [], set()
    for a in select(root, "a[href]"):
        href = a.attrs["href"].strip()
        if not href or href.startswith(("javascript:", "#")):
            continue
        if base_url and not href.startswith(("mailto:", "tel:")):
            href = urljoin(base_url, href)
        href = href.split("#", 1)[0] if href.startswith("http") else href
        if href in seen or (rx and not rx.search(href)):
            continue
        seen.add(href)
        out.append({"text": a.text_inline()[:200], "href": href})
        if len(out) >= limit:
            break
    return out


def _nearest(el, tag):
    p = el.parent
    while p is not None and p.tag != tag:
        p = p.parent
    return p


def tables(root: Node, max_tables: int = 30, max_rows: int = 1000) -> list[list[list[str]]]:
    out = []
    for t in select(root, "table", limit=max_tables):
        rows = []
        for tr in select(t, "tr"):
            if _nearest(tr, "table") is not t:
                continue  # a row of a nested table
            cells = [c.text_inline() for c in tr.element_children() if c.tag in ("td", "th")]
            if cells:
                rows.append(cells)
            if len(rows) >= max_rows:
                break
        if rows:
            out.append(rows)
    return out


def meta(root: Node, base_url: str | None = None) -> dict:
    m = {}
    t = select_one(root, "title")
    m["title"] = t.text_inline() if t else ""
    for el in select(root, "meta[content]"):
        key = (el.attrs.get("name") or el.attrs.get("property") or "").lower()
        if key in ("description", "og:title", "og:description", "og:type", "og:site_name", "keywords") and key not in m:
            m[key] = el.attrs["content"].strip()
    c = select_one(root, "link[rel=canonical][href]")
    if c:
        m["canonical"] = urljoin(base_url or "", c.attrs["href"])
    h1 = select_one(root, "h1")
    if h1:
        m["h1"] = h1.text_inline()[:300]
    return m
