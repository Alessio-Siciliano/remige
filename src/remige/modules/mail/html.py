"""The plain text of an HTML email: :func:`html_to_text`.

An email with only HTML is valid, but the text part is still needed: notification previews,
screen readers and text-only mail programs use it, and some spam filters penalize emails without
it. When a :class:`Message` has only ``html``, the text is derived from here.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

#: the tags whose content is not text to read.
_HIDDEN = {"head", "script", "style", "title", "template", "noscript"}
#: the tags that separate paragraphs: a blank line before and after.
_PARAGRAPH = {
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "ul",
    "ol",
    "table",
    "pre",
    "address",
    "figure",
}
#: the tags that start a new line.
_LINE = {
    "div",
    "section",
    "article",
    "header",
    "footer",
    "main",
    "nav",
    "aside",
    "tr",
    "td",
    "th",
    "dt",
    "dd",
}
_BREAK = "\x00"  # a blank line (if there isn't one already)
_SOFT = "\x03"  # a line break (if the line isn't already empty)


def html_to_text(html: str) -> str:
    """The readable text of ``html``: without tags, with links written out in full.

    - paragraphs and headings separated by a blank line, ``<br>`` starts a new line;
    - ``<a href="https://...">Open</a>`` becomes ``Open (https://...)``;
    - lists become lines with ``-`` (or ``1.``, ``2.`` for ``<ol>``);
    - images leave their ``alt``, scripts and styles disappear;
    - ``<pre>`` keeps the spaces; entities (``&amp;``, ``&egrave;``) become characters.
    """
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    return parser.text()


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0
        self.pre = 0
        self.links: list[tuple[str | None, int]] = []  # href and position of the link text
        self.lists: list[int | None] = []  # None: <ul>; a number: the next one of <ol>

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag in _HIDDEN:
            self.hidden += 1
        elif self.hidden:
            return
        elif tag == "br":
            self.parts.append("\n")
        elif tag == "hr":
            self.parts.extend((_BREAK, "-----", _BREAK))
        elif tag == "img":
            alt = (values.get("alt") or "").strip()
            if alt:
                self.parts.append(alt)
        elif tag == "a":
            self.links.append((values.get("href"), len(self.parts)))
        elif tag in ("ul", "ol"):
            self.parts.append(_BREAK)
            self.lists.append(None if tag == "ul" else _start(values.get("start")))
        elif tag == "li":
            marker = "-"
            if self.lists and self.lists[-1] is not None:
                number = self.lists[-1]
                marker = f"{number}."
                self.lists[-1] = number + 1
            self.parts.extend((_SOFT, f"{marker} "))
        elif tag in _PARAGRAPH:
            self.parts.append(_BREAK)
            if tag == "pre":
                self.pre += 1
        elif tag in _LINE:
            self.parts.append(_SOFT)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in _HIDDEN:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif self.hidden:
            return
        elif tag == "a" and self.links:
            href, start = self.links.pop()
            label = re.sub(r"\s+", " ", re.sub(r"[\x00\x03]", "", "".join(self.parts[start:]))).strip()
            target = _link(href)
            if target and target != label:
                self.parts.append(f" ({target})" if label else target)
        elif tag in ("ul", "ol"):
            if self.lists:
                self.lists.pop()
            self.parts.append(_BREAK)
        elif tag in _PARAGRAPH:
            if tag == "pre":
                self.pre = max(0, self.pre - 1)
            self.parts.append(_BREAK)
        elif tag in _LINE:
            self.parts.append(_SOFT)

    def handle_data(self, data: str) -> None:
        if self.hidden:
            return
        data = data.replace("\xa0", " ")
        if self.pre:
            self.parts.append(
                data.replace("\n", "\x01").replace(" ", "\x02")
            )  # spaces and line breaks of <pre> stay
        else:
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        out: list[str] = []
        for part in self.parts:
            if part in (_BREAK, _SOFT):
                _trim(out)
                missing = (2 if part == _BREAK else 1) - _newlines_at_end(out)
                if out and missing > 0:
                    out.append("\n" * missing)
            else:
                out.append(part)
        lines = [line.strip(" \t") for line in "".join(out).split("\n")]
        text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")
        return text.replace("\x01", "\n").replace("\x02", " ")


def _trim(out: list[str]) -> None:
    """Remove the trailing spaces from the text collected so far."""
    while out:
        last = out[-1].rstrip(" \t")
        if last:
            out[-1] = last
            return
        out.pop()


def _newlines_at_end(out: list[str]) -> int:
    count = 0
    for chunk in reversed(out):
        stripped = chunk.rstrip("\n")
        count += len(chunk) - len(stripped)
        if stripped:
            break
    return count


def _start(value: str | None) -> int:
    try:
        return int(value) if value is not None else 1
    except ValueError:
        return 1


def _link(href: str | None) -> str:
    """The address to write next to the text of a link (nothing for ``#anchors`` and ``javascript:``)."""
    href = (href or "").strip()
    if not href or href.startswith("#") or href.lower().startswith("javascript:"):
        return ""
    if href.lower().startswith("mailto:"):
        return href[7:].split("?")[0]
    return href
