"""Il testo semplice di un'email HTML: :func:`html_to_text`.

Un'email con solo l'HTML è valida, ma la parte di testo serve ancora: la usano le anteprime
delle notifiche, i lettori di schermo, i programmi di posta solo testo, e alcuni filtri antispam
penalizzano le email senza. Quando un :class:`Message` ha solo ``html``, il testo viene ricavato
da qui.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

#: i tag il cui contenuto non è testo da leggere.
_HIDDEN = {"head", "script", "style", "title", "template", "noscript"}
#: i tag che separano paragrafi: una riga vuota prima e dopo.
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
#: i tag che vanno a capo.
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
_BREAK = "\x00"  # una riga vuota (se non c'è già)
_SOFT = "\x03"  # a capo (se la riga non è già vuota)


def html_to_text(html: str) -> str:
    """Il testo leggibile di ``html``: senza tag, con i link scritti per intero.

    - paragrafi e titoli separati da una riga vuota, ``<br>`` va a capo;
    - ``<a href="https://...">Apri</a>`` diventa ``Apri (https://...)``;
    - gli elenchi diventano righe con ``-`` (o ``1.``, ``2.`` per ``<ol>``);
    - le immagini lasciano il loro ``alt``, gli script e gli stili spariscono;
    - ``<pre>`` mantiene gli spazi; le entità (``&amp;``, ``&egrave;``) diventano caratteri.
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
        self.links: list[tuple[str | None, int]] = []  # href e posizione del testo del link
        self.lists: list[int | None] = []  # None: <ul>; un numero: il prossimo di <ol>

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
            )  # spazi e a capo di <pre> restano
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
    """Toglie gli spazi in fondo al testo raccolto finora."""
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
    """L'indirizzo da scrivere accanto al testo di un link (niente per ``#ancore`` e ``javascript:``)."""
    href = (href or "").strip()
    if not href or href.startswith("#") or href.lower().startswith("javascript:"):
        return ""
    if href.lower().startswith("mailto:"):
        return href[7:].split("?")[0]
    return href
