"""The plain text derived from the HTML."""

from __future__ import annotations

import pytest

from remige.modules.mail import html_to_text


@pytest.mark.parametrize(
    ("html", "text"),
    [
        ("<p>Hi</p><p>Ada</p>", "Hi\n\nAda"),
        ("<h1>Title</h1>Text", "Title\n\nText"),
        ("line<br>below<br/>again", "line\nbelow\nagain"),
        ("<p>  many   spaces\n and line breaks  </p>", "many spaces and line breaks"),
        ("<ul><li>one</li><li>two</li></ul>", "- one\n- two"),
        ("<ol><li>one</li><li>two</li></ol>", "1. one\n2. two"),
        ('<ol start="4"><li>four</li></ol>', "4. four"),
        ('<ol start="x"><li>one</li></ol>', "1. one"),
        ("<ul><li>a<ol><li>b</li></ol></li></ul>", "- a\n\n1. b"),
        ('<a href="https://x.com/i">the invoice</a>', "the invoice (https://x.com/i)"),
        ('<a href="https://x.com">https://x.com</a>', "https://x.com"),
        ('<a href="mailto:ada@x.com?subject=Hi">ada@x.com</a>', "ada@x.com"),
        ('<a href="mailto:ada@x.com">write to us</a>', "write to us (ada@x.com)"),
        ('<a href="#top">back to top</a>', "back to top"),
        ('<a href="javascript:void(0)">click</a>', "click"),
        ('<a href="https://x.com"><img src="logo.png"></a>', "https://x.com"),
        ("<a>without href</a>", "without href"),
        ('<img src="cid:logo" alt="Shop"> and <img src="pixel.gif">', "Shop and"),
        ("<style>p { color: red }</style><script>alert(1)</script><p>visible</p>", "visible"),
        ("<head><title>Title</title></head><body>body</body>", "body"),
        ("<pre>  a\n    b</pre>", "  a\n    b"),
        ("Tom &amp; Jerry &egrave; &lt;nice&gt;&nbsp;!", "Tom & Jerry è <nice> !"),
        ("<p>above</p><hr><p>below</p>", "above\n\n-----\n\nbelow"),
        ("<table><tr><td>Total</td><td>12 €</td></tr></table>", "Total\n12 €"),
        ("<div>one</div><div>two</div>", "one\ntwo"),
        ("<br/><p></p>", ""),
        ("<head><meta charset='utf-8'><b>hidden</b></head>visible", "visible"),
        ("<noscript/>after", "after"),
        ("<div>a</div> <div>b</div> <p>c</p>", "a\nb\n\nc"),
        ("</ul></p></a>", ""),
    ],
)
def test_html_to_text(html: str, text: str) -> None:
    assert html_to_text(html) == text
