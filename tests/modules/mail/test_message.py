"""Message and Attachment: the checks, the file types and the MIME email that comes out."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from remige.modules.mail import MIME_TYPES, Address, Attachment, InvalidMessage, Message, guess_mimetype
from remige.modules.mail.message import new_message_id

PDF = b"%PDF-1.7\n..."
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
ICS = b"BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"


def message(**fields: object) -> Message:
    values: dict[str, object] = {"to": "ada@example.com", "subject": "Test", "text": "Hi"}
    values.update(fields)
    return Message(**values)  # type: ignore[arg-type]


# -- the fields ------------------------------------------------------------------------------


def test_recipients_become_address() -> None:
    email = message(
        to="Ada <ada@example.com>, bob@example.com",
        cc=["c@example.com"],
        bcc=Address("d@example.com"),
        reply_to="help@example.com",
        sender="Shop <noreply@shop.com>",
    )
    assert email.to == (Address("ada@example.com", "Ada"), Address("bob@example.com"))
    assert email.cc == (Address("c@example.com"),)
    assert email.bcc == (Address("d@example.com"),)
    assert email.reply_to == (Address("help@example.com"),)
    assert email.sender == Address("noreply@shop.com", "Shop")
    assert email.recipients == ["ada@example.com", "bob@example.com", "c@example.com", "d@example.com"]
    assert message(reply_to=None).reply_to == ()


def test_one_recipient_is_enough_even_only_in_bcc() -> None:
    assert message(to=(), bcc="ada@example.com").recipients == ["ada@example.com"]
    with pytest.raises(InvalidMessage, match="has no recipients"):
        message(to=())


def test_text_is_derived_from_html() -> None:
    email = Message(to="ada@example.com", subject="Hi", html="<p>Hi <b>Ada</b></p><p>see you soon</p>")
    assert email.text == "Hi Ada\n\nsee you soon"
    assert message(html="<p>other</p>").text == "Hi"  # the hand-written text wins
    assert Message(to="ada@example.com", subject="Text only", text="hi").html is None


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"subject": "a\nb"}, "The subject cannot contain line breaks"),
        ({"subject": 7}, "The subject must be a string"),
        ({"text": None}, "The email is empty"),
        ({"text": b"hi"}, "text must be a string"),
        ({"html": 7}, "html must be a string"),
        ({"sender": "ada@example.com, bob@example.com"}, "Expected one address"),
        ({"attachments": Attachment("a.txt", b"x")}, "attachments is a list"),
        ({"attachments": ["a.txt"]}, "is not an Attachment"),
        ({"attachments": [Attachment.inline("logo", PNG)]}, "is only shown in the HTML"),
        ({"headers": [("X-A", "1")]}, "headers is a dictionary"),
        ({"headers": {"X A": "1"}}, "Invalid header"),
        ({"headers": {7: "1"}}, "Invalid header"),
        ({"headers": {"X-A": "1\r\nBcc: x@y.com"}}, "on one line"),
        ({"headers": {"X-A": 1}}, "on one line"),
        ({"headers": {"Subject": "x"}}, "use the subject field of the Message"),
        ({"headers": {"bcc": "x@y.com"}}, "use the bcc field of the Message"),
        ({"headers": {"Date": "yesterday"}}, "Remige writes it"),
        ({"headers": {"List-Unsubscribe": "<https://x.com>"}}, "use the unsubscribe field"),
        ({"unsubscribe": "http://x.com/u"}, "must start with https://"),
        ({"unsubscribe": "https://x.com/u u"}, "is not a valid address"),
        ({"unsubscribe": [7]}, "is not a valid address"),
        ({"tags": [""]}, "is not a valid tag"),
        ({"tags": ["a\nb"]}, "is not a valid tag"),
        ({"message_id": "no-at-sign"}, "message_id"),
        ({"message_id": "<a b@x.com>"}, "message_id"),
    ],
)
def test_errors_right_away_on_creation(fields: dict[str, object], error: str) -> None:
    with pytest.raises(InvalidMessage, match=re.escape(error)):
        message(**fields)


def test_two_inline_images_with_the_same_name() -> None:
    with pytest.raises(InvalidMessage, match="same content_id 'logo'"):
        message(html="<img src='cid:logo'>", attachments=[Attachment.inline("logo", PNG)] * 2)


def test_tags_unsubscribe_and_headers_normalized() -> None:
    email = message(tags="invoices", unsubscribe="https://x.com/u", headers={"X-Campaign": "march"})
    assert (email.tags, email.unsubscribe, email.headers) == (
        ("invoices",),
        ("https://x.com/u",),
        {"X-Campaign": "march"},
    )
    assert message(tags=["a", "b"], unsubscribe=["https://x.com/u", "mailto:u@x.com"]).unsubscribe == (
        "https://x.com/u",
        "mailto:u@x.com",
    )


def test_new_message_id() -> None:
    assert re.fullmatch(r"<[0-9a-f]{32}@shop\.com>", new_message_id("shop.com"))
    assert new_message_id("caffè.it").endswith("@xn--caff-8oa.it>")
    assert new_message_id().endswith("@localhost>")
    assert new_message_id() != new_message_id()


# -- the file types ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "mimetype"),
    [
        ("invoice.pdf", "application/pdf"),
        ("INVOICE.PDF", "application/pdf"),
        ("notes.txt", "text/plain"),
        ("data.csv", "text/csv"),
        ("invite.ics", "text/calendar"),
        ("contact.vcf", "text/vcard"),
        ("letter.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("accounts.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("archive.tar.gz", "application/gzip"),
        ("photo.JPG", "image/jpeg"),
        ("photo.webp", "image/webp"),
        ("photo.heic", "image/heic"),
        ("video.mp4", "video/mp4"),
        ("print.ps", "application/postscript"),  # not in MIME_TYPES: Python knows it
        ("unknown.qwerty", "application/octet-stream"),
        ("no-extension", "application/octet-stream"),
    ],
)
def test_guess_mimetype_from_the_name(name: str, mimetype: str) -> None:
    assert guess_mimetype(name) == mimetype


@pytest.mark.parametrize(
    ("content", "mimetype"),
    [
        (PDF, "application/pdf"),
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"GIF89a...", "image/gif"),
        (b"GIF87a...", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVE", "application/octet-stream"),
        (b"something", "application/octet-stream"),
    ],
)
def test_guess_mimetype_from_the_first_bytes(content: bytes, mimetype: str) -> None:
    assert guess_mimetype("document", content) == mimetype
    assert guess_mimetype("photo.png", PDF) == "image/png"  # the name, if it says something, wins


def test_mime_types_are_well_formed() -> None:
    for extension, mimetype in MIME_TYPES.items():
        assert extension.startswith(".") and extension == extension.lower()
        assert re.fullmatch(r"[a-z]+/[a-z0-9.+-]+", mimetype), mimetype


# -- the attachments ---------------------------------------------------------------------------


def test_attachment_from_content() -> None:
    pdf = Attachment("invoice.pdf", PDF)
    assert (pdf.mimetype, pdf.size, pdf.is_inline, pdf.load()) == ("application/pdf", len(PDF), False, pdf)
    assert Attachment("notes.txt", "déjà").content == "déjà".encode()  # type: ignore[arg-type]
    assert Attachment("data.bin", bytearray(b"ab")).content == b"ab"  # type: ignore[arg-type]
    assert Attachment("a.bin", memoryview(b"ab")).content == b"ab"  # type: ignore[arg-type]
    assert Attachment(" a.pdf ", PDF).filename == "a.pdf"
    assert Attachment("a.dat", b"x", "Application/X-Mine").mimetype == "application/x-mine"
    assert (
        Attachment("a.ics", ICS, "text/calendar;  method=REQUEST ").mimetype
        == "text/calendar; method=REQUEST"
    )
    assert Attachment("a.ics", ICS, "text/calendar;").mimetype == "text/calendar"


@pytest.mark.parametrize(
    ("arguments", "error"),
    [
        (("", b"x"), "must have a file name"),
        ((7, b"x"), "must have a file name"),
        (("folder/a.pdf", b"x"), "cannot contain folders"),
        (("c:\\a.pdf", b"x"), "cannot contain folders"),
        (("a\r\n.pdf", b"x"), "cannot contain folders"),
        (("a.pdf", 7), "must be bytes"),
        (("a.pdf",), "exactly one source"),
        (("a.pdf", b"x", "pdf"), "It needs type/subtype"),
        (("a.pdf", b"x", "application/pdf\r\nX: y"), "is not valid"),
        (("a.pdf", b"x", 7), "is not valid"),
    ],
)
def test_attachment_errors(arguments: tuple[object, ...], error: str) -> None:
    with pytest.raises(InvalidMessage, match=re.escape(error)):
        Attachment(*arguments)  # type: ignore[arg-type]


def test_attachment_with_two_sources() -> None:
    with pytest.raises(InvalidMessage, match="exactly one source .* \\(it has 2\\)"):
        Attachment("a.pdf", PDF, path="a.pdf")


def test_attachment_invalid_content_id() -> None:
    with pytest.raises(InvalidMessage, match="Invalid content_id '<logo>'"):
        Attachment.inline("<logo>", PNG)


def test_attachment_from_path(tmp_path: Path) -> None:
    file = tmp_path / "March Invoice.pdf"
    file.write_bytes(PDF)
    attachment = Attachment.from_path(file)
    assert (attachment.filename, attachment.mimetype, attachment.content, attachment.path) == (
        "March Invoice.pdf",
        "application/pdf",
        None,
        str(file),
    )
    loaded = attachment.load()
    assert (loaded.content, loaded.path, loaded.mimetype) == (PDF, None, "application/pdf")
    renamed = Attachment.from_path(str(file), "invoice.pdf", content_id="f")
    assert (renamed.filename, renamed.content_id) == ("invoice.pdf", "f")
    with pytest.raises(InvalidMessage, match="Attachment not found"):
        Attachment.from_path(tmp_path / "missing.pdf")
    file.unlink()
    with pytest.raises(InvalidMessage, match="can no longer be found"):
        attachment.load()


def test_attachment_from_storage() -> None:
    attachment = Attachment.from_storage("invoices/2026/march.pdf")
    assert (attachment.filename, attachment.storage_path, attachment.mimetype, attachment.size) == (
        "march.pdf",
        "invoices/2026/march.pdf",
        "application/pdf",
        None,
    )
    assert Attachment.from_storage("a\\b.pdf").filename == "b.pdf"
    assert Attachment.from_storage("x.bin", "data.csv").mimetype == "text/csv"
    assert attachment.load({"invoices/2026/march.pdf": PDF}.__getitem__).content == PDF
    with pytest.raises(InvalidMessage, match="comes from the Storage"):
        attachment.load()

    def missing(path: str) -> bytes:
        raise FileNotFoundError(path)

    with pytest.raises(
        InvalidMessage, match=r"can no longer be found: invoices/2026/march.pdf \(in the Storage\)"
    ):
        attachment.load(missing)


def test_attachment_inline() -> None:
    logo = Attachment.inline("logo", PNG)
    assert (logo.filename, logo.mimetype, logo.content_id, logo.is_inline) == (
        "logo",
        "image/png",
        "logo",
        True,
    )
    assert Attachment.inline("banner", b"...", filename="banner.webp").mimetype == "image/webp"
    assert Attachment.inline("x", b"...", "image/svg+xml").mimetype == "image/svg+xml"


# -- the MIME email ----------------------------------------------------------------------------


def types(email: Message, **options: object) -> list[str]:
    return [part.get_content_type() for part in email.to_email(**options).walk()]  # type: ignore[arg-type]


def test_text_only() -> None:
    mime = message(sender="noreply@shop.com").to_email()
    assert mime.get_content_type() == "text/plain"
    assert mime.get_content().strip() == "Hi"
    assert mime["From"] == "noreply@shop.com"
    assert mime["To"] == "ada@example.com"
    assert re.fullmatch(r"<[0-9a-f]{32}@shop\.com>", mime["Message-ID"])
    assert re.fullmatch(r"\w{3}, \d{2} \w{3} \d{4} \d{2}:\d{2}:\d{2} [+-]\d{4}", mime["Date"])
    for absent in ("Cc", "Bcc", "Reply-To", "List-Unsubscribe"):
        assert absent not in mime


def test_headers() -> None:
    email = message(
        to="Ada Lovelace <ada@example.com>",
        cc=["c@example.com", "Dà <d@caffè.it>"],
        bcc="secret@example.com",
        reply_to=["help@example.com"],
        sender="Café Shop <noreply@shop.com>",
        subject="Your café receipt",
        headers={"X-Campaign": "march"},
        unsubscribe=["https://x.com/u?t=1", "mailto:u@x.com"],
        message_id="<fixed@shop.com>",
    )
    mime = email.to_email()
    assert mime["To"] == "Ada Lovelace <ada@example.com>"
    assert mime["Cc"] == "c@example.com, Dà <d@xn--caff-8oa.it>"
    assert "Bcc" not in mime  # blind recipients stay hidden
    assert mime["Reply-To"] == "help@example.com"
    assert mime["From"] == "Café Shop <noreply@shop.com>"
    assert "=?utf-8?" in mime.as_string()  # accented characters encoded as the standard requires
    assert mime["Subject"] == "Your café receipt"
    assert mime["Message-ID"] == "<fixed@shop.com>"
    assert mime["X-Campaign"] == "march"
    assert mime["List-Unsubscribe"] == "<https://x.com/u?t=1>, <mailto:u@x.com>"
    assert mime["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert email.to_email(include_bcc=True)["Bcc"] == "secret@example.com"


def test_unsubscribe_mailto_only_without_one_click() -> None:
    mime = message(unsubscribe="mailto:u@x.com").to_email()
    assert mime["List-Unsubscribe"] == "<mailto:u@x.com>"
    assert "List-Unsubscribe-Post" not in mime


def test_bcc_only_and_default_sender() -> None:
    mime = message(to=(), bcc="a@example.com").to_email("Shop <noreply@shop.com>")
    assert mime["To"] == "undisclosed-recipients:;"
    assert mime["From"] == "Shop <noreply@shop.com>"
    assert "From" not in message().to_email()
    assert message(sender="a@x.com").to_email("b@x.com")["From"] == "a@x.com"


def test_html_with_alternative_text() -> None:
    mime = Message(to="ada@example.com", subject="Hi", html="<p>Hi <b>Ada</b></p>").to_email()
    assert types(Message(to="ada@example.com", subject="Hi", html="<p>Hi</p>")) == [
        "multipart/alternative",
        "text/plain",
        "text/html",
    ]
    assert mime.get_body(("plain",)).get_content().strip() == "Hi Ada"  # type: ignore[union-attr]
    assert mime.get_body(("html",)).get_content().strip() == "<p>Hi <b>Ada</b></p>"  # type: ignore[union-attr]


def test_full_structure_with_inline_and_attachments(tmp_path: Path) -> None:
    file = tmp_path / "notes.txt"
    file.write_text("déjà read", encoding="utf-8")
    email = Message(
        to="ada@example.com",
        subject="Everything",
        html='<p>Logo:</p><img src="cid:logo">',
        attachments=[
            Attachment("invoice.pdf", PDF),
            Attachment.inline("logo", PNG),
            Attachment.from_path(file),
            Attachment("invite.ics", ICS),
            Attachment("data.bin", b"\xff\xfe"),
        ],
    )
    assert types(email) == [
        "multipart/mixed",
        "multipart/alternative",
        "text/plain",
        "multipart/related",
        "text/html",
        "image/png",
        "application/pdf",
        "text/plain",
        "text/calendar",
        "application/octet-stream",
    ]
    mime = email.to_email()
    parts = {part.get_filename(): part for part in mime.walk() if part.get_filename()}
    assert parts["logo"]["Content-ID"] == "<logo>"
    assert parts["logo"].get_content_disposition() == "inline"
    assert parts["invoice.pdf"].get_content_disposition() == "attachment"
    assert parts["invoice.pdf"].get_content() == PDF
    assert parts["notes.txt"].get_param("charset") == "utf-8"
    assert parts["notes.txt"].get_content() == "déjà read"
    assert parts["invite.ics"].get_param("method") == "REQUEST"  # the invitation buttons
    assert parts["invite.ics"].get_param("charset") == "utf-8"
    assert parts["data.bin"].get_param("charset") is None


def test_parameters_chosen_by_hand_win() -> None:
    email = message(
        attachments=[
            Attachment("invite.ics", ICS, "text/calendar; method=CANCEL"),
            Attachment("old.txt", "àè".encode("latin-1"), "text/plain; charset=latin-1"),
            Attachment("empty.ics", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"),
        ]
    )
    parts = {part.get_filename(): part for part in email.to_email().walk() if part.get_filename()}
    assert parts["invite.ics"].get_param("method") == "CANCEL"
    assert parts["old.txt"].get_param("charset") == "latin-1"
    assert parts["empty.ics"].get_param("method") is None
    latin = message(attachments=[Attachment("old.txt", "àè".encode("latin-1"))]).to_email()
    [part] = [part for part in latin.walk() if part.get_filename()]
    assert part.get_param("charset") is None  # not UTF-8: we don't declare it


def test_an_accented_file_name() -> None:
    email = message(attachments=[Attachment("café receipt for march.pdf", PDF)])
    [part] = [part for part in email.to_email().walk() if part.get_filename()]
    assert part.get_filename() == "café receipt for march.pdf"


def test_an_attachment_from_the_storage_must_be_read_first() -> None:
    email = message(attachments=[Attachment.from_storage("invoices/1.pdf")])
    with pytest.raises(InvalidMessage, match="hasn't been read yet"):
        email.to_email()
