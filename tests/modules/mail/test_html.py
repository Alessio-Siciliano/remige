"""Il testo semplice ricavato dall'HTML."""

from __future__ import annotations

import pytest

from remige.modules.mail import html_to_text


@pytest.mark.parametrize(
    ("html", "testo"),
    [
        ("<p>Ciao</p><p>Ada</p>", "Ciao\n\nAda"),
        ("<h1>Titolo</h1>Testo", "Titolo\n\nTesto"),
        ("riga<br>sotto<br/>ancora", "riga\nsotto\nancora"),
        ("<p>  tanti   spazi\n e a capo  </p>", "tanti spazi e a capo"),
        ("<ul><li>uno</li><li>due</li></ul>", "- uno\n- due"),
        ("<ol><li>uno</li><li>due</li></ol>", "1. uno\n2. due"),
        ('<ol start="4"><li>quattro</li></ol>', "4. quattro"),
        ('<ol start="x"><li>uno</li></ol>', "1. uno"),
        ("<ul><li>a<ol><li>b</li></ol></li></ul>", "- a\n\n1. b"),
        ('<a href="https://x.it/f">la fattura</a>', "la fattura (https://x.it/f)"),
        ('<a href="https://x.it">https://x.it</a>', "https://x.it"),
        ('<a href="mailto:ada@x.it?subject=Ciao">ada@x.it</a>', "ada@x.it"),
        ('<a href="mailto:ada@x.it">scrivici</a>', "scrivici (ada@x.it)"),
        ('<a href="#sopra">torna su</a>', "torna su"),
        ('<a href="javascript:void(0)">clic</a>', "clic"),
        ('<a href="https://x.it"><img src="logo.png"></a>', "https://x.it"),
        ("<a>senza href</a>", "senza href"),
        ('<img src="cid:logo" alt="Negozio"> e <img src="pixel.gif">', "Negozio e"),
        ("<style>p { color: red }</style><script>alert(1)</script><p>visibile</p>", "visibile"),
        ("<head><title>Titolo</title></head><body>corpo</body>", "corpo"),
        ("<pre>  a\n    b</pre>", "  a\n    b"),
        ("Tom &amp; Jerry &egrave; &lt;bello&gt;&nbsp;!", "Tom & Jerry è <bello> !"),
        ("<p>sopra</p><hr><p>sotto</p>", "sopra\n\n-----\n\nsotto"),
        ("<table><tr><td>Totale</td><td>12 €</td></tr></table>", "Totale\n12 €"),
        ("<div>uno</div><div>due</div>", "uno\ndue"),
        ("<br/><p></p>", ""),
        ("<head><meta charset='utf-8'><b>nascosto</b></head>visibile", "visibile"),
        ("<noscript/>dopo", "dopo"),
        ("<div>a</div> <div>b</div> <p>c</p>", "a\nb\n\nc"),
        ("</ul></p></a>", ""),
    ],
)
def test_html_to_text(html: str, testo: str) -> None:
    assert html_to_text(html) == testo
