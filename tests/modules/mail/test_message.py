"""Message e Attachment: i controlli, i tipi dei file e l'email MIME che ne esce."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from remige.modules.mail import MIME_TYPES, Address, Attachment, InvalidMessage, Message, guess_mimetype
from remige.modules.mail.message import new_message_id

PDF = b"%PDF-1.7\n..."
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
ICS = b"BEGIN:VCALENDAR\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"


def messaggio(**campi: object) -> Message:
    valori: dict[str, object] = {"to": "ada@example.com", "subject": "Prova", "text": "Ciao"}
    valori.update(campi)
    return Message(**valori)  # type: ignore[arg-type]


# -- i campi ---------------------------------------------------------------------------------


def test_i_destinatari_diventano_address() -> None:
    email = messaggio(
        to="Ada <ada@example.com>, bob@example.com",
        cc=["c@example.com"],
        bcc=Address("d@example.com"),
        reply_to="aiuto@example.com",
        sender="Negozio <noreply@negozio.it>",
    )
    assert email.to == (Address("ada@example.com", "Ada"), Address("bob@example.com"))
    assert email.cc == (Address("c@example.com"),)
    assert email.bcc == (Address("d@example.com"),)
    assert email.reply_to == (Address("aiuto@example.com"),)
    assert email.sender == Address("noreply@negozio.it", "Negozio")
    assert email.recipients == ["ada@example.com", "bob@example.com", "c@example.com", "d@example.com"]
    assert messaggio(reply_to=None).reply_to == ()


def test_basta_un_destinatario_anche_solo_in_ccn() -> None:
    assert messaggio(to=(), bcc="ada@example.com").recipients == ["ada@example.com"]
    with pytest.raises(InvalidMessage, match="non ha destinatari"):
        messaggio(to=())


def test_il_testo_si_ricava_dall_html() -> None:
    email = Message(to="ada@example.com", subject="Ciao", html="<p>Ciao <b>Ada</b></p><p>a presto</p>")
    assert email.text == "Ciao Ada\n\na presto"
    assert messaggio(html="<p>altro</p>").text == "Ciao"  # il testo scritto a mano vince
    assert Message(to="ada@example.com", subject="Solo testo", text="ciao").html is None


@pytest.mark.parametrize(
    ("campi", "errore"),
    [
        ({"subject": "a\nb"}, "L'oggetto non può andare a capo"),
        ({"subject": 7}, "L'oggetto dev'essere un testo"),
        ({"text": None}, "L'email è vuota"),
        ({"text": b"ciao"}, "text dev'essere un testo"),
        ({"html": 7}, "html dev'essere un testo"),
        ({"sender": "ada@example.com, bob@example.com"}, "un solo indirizzo"),
        ({"attachments": Attachment("a.txt", b"x")}, "attachments è una lista"),
        ({"attachments": ["a.txt"]}, "non è un Attachment"),
        ({"attachments": [Attachment.inline("logo", PNG)]}, "si mostra solo nell'HTML"),
        ({"headers": [("X-A", "1")]}, "headers è un dizionario"),
        ({"headers": {"X A": "1"}}, "Intestazione non valida"),
        ({"headers": {7: "1"}}, "Intestazione non valida"),
        ({"headers": {"X-A": "1\r\nBcc: x@y.it"}}, "su una riga"),
        ({"headers": {"X-A": 1}}, "su una riga"),
        ({"headers": {"Subject": "x"}}, "usa il campo subject del Message"),
        ({"headers": {"bcc": "x@y.it"}}, "usa il campo bcc del Message"),
        ({"headers": {"Date": "ieri"}}, "la scrive Remige"),
        ({"headers": {"List-Unsubscribe": "<https://x.it>"}}, "usa il campo unsubscribe"),
        ({"unsubscribe": "http://x.it/u"}, "deve iniziare con https://"),
        ({"unsubscribe": "https://x.it/u u"}, "non è un indirizzo valido"),
        ({"unsubscribe": [7]}, "non è un indirizzo valido"),
        ({"tags": [""]}, "non è un'etichetta valida"),
        ({"tags": ["a\nb"]}, "non è un'etichetta valida"),
        ({"message_id": "senza-chiocciola"}, "message_id"),
        ({"message_id": "<a b@x.it>"}, "message_id"),
    ],
)
def test_errori_subito_alla_creazione(campi: dict[str, object], errore: str) -> None:
    with pytest.raises(InvalidMessage, match=re.escape(errore)):
        messaggio(**campi)


def test_due_immagini_inline_con_lo_stesso_nome() -> None:
    with pytest.raises(InvalidMessage, match="stesso content_id 'logo'"):
        messaggio(html="<img src='cid:logo'>", attachments=[Attachment.inline("logo", PNG)] * 2)


def test_tag_disiscrizione_e_intestazioni_normalizzati() -> None:
    email = messaggio(tags="fatture", unsubscribe="https://x.it/u", headers={"X-Campagna": "marzo"})
    assert (email.tags, email.unsubscribe, email.headers) == (
        ("fatture",),
        ("https://x.it/u",),
        {"X-Campagna": "marzo"},
    )
    assert messaggio(tags=["a", "b"], unsubscribe=["https://x.it/u", "mailto:u@x.it"]).unsubscribe == (
        "https://x.it/u",
        "mailto:u@x.it",
    )


def test_new_message_id() -> None:
    assert re.fullmatch(r"<[0-9a-f]{32}@negozio\.it>", new_message_id("negozio.it"))
    assert new_message_id("caffè.it").endswith("@xn--caff-8oa.it>")
    assert new_message_id().endswith("@localhost>")
    assert new_message_id() != new_message_id()


# -- i tipi dei file ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("nome", "tipo"),
    [
        ("fattura.pdf", "application/pdf"),
        ("FATTURA.PDF", "application/pdf"),
        ("note.txt", "text/plain"),
        ("dati.csv", "text/csv"),
        ("invito.ics", "text/calendar"),
        ("contatto.vcf", "text/vcard"),
        ("lettera.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        ("conti.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("archivio.tar.gz", "application/gzip"),
        ("foto.JPG", "image/jpeg"),
        ("foto.webp", "image/webp"),
        ("foto.heic", "image/heic"),
        ("video.mp4", "video/mp4"),
        ("stampa.ps", "application/postscript"),  # non in MIME_TYPES: lo sa Python
        ("sconosciuto.qwerty", "application/octet-stream"),
        ("senza-estensione", "application/octet-stream"),
    ],
)
def test_guess_mimetype_dal_nome(nome: str, tipo: str) -> None:
    assert guess_mimetype(nome) == tipo


@pytest.mark.parametrize(
    ("contenuto", "tipo"),
    [
        (PDF, "application/pdf"),
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"GIF89a...", "image/gif"),
        (b"GIF87a...", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVE", "application/octet-stream"),
        (b"qualcosa", "application/octet-stream"),
    ],
)
def test_guess_mimetype_dai_primi_byte(contenuto: bytes, tipo: str) -> None:
    assert guess_mimetype("documento", contenuto) == tipo
    assert guess_mimetype("foto.png", PDF) == "image/png"  # il nome, se dice qualcosa, vince


def test_mime_types_sono_scritti_bene() -> None:
    for estensione, tipo in MIME_TYPES.items():
        assert estensione.startswith(".") and estensione == estensione.lower()
        assert re.fullmatch(r"[a-z]+/[a-z0-9.+-]+", tipo), tipo


# -- gli allegati ------------------------------------------------------------------------------


def test_attachment_dal_contenuto() -> None:
    pdf = Attachment("fattura.pdf", PDF)
    assert (pdf.mimetype, pdf.size, pdf.is_inline, pdf.load()) == ("application/pdf", len(PDF), False, pdf)
    assert Attachment("note.txt", "già").content == "già".encode()  # type: ignore[arg-type]
    assert Attachment("dati.bin", bytearray(b"ab")).content == b"ab"  # type: ignore[arg-type]
    assert Attachment("a.bin", memoryview(b"ab")).content == b"ab"  # type: ignore[arg-type]
    assert Attachment(" a.pdf ", PDF).filename == "a.pdf"
    assert Attachment("a.dat", b"x", "Application/X-Mio").mimetype == "application/x-mio"
    assert (
        Attachment("a.ics", ICS, "text/calendar;  method=REQUEST ").mimetype
        == "text/calendar; method=REQUEST"
    )
    assert Attachment("a.ics", ICS, "text/calendar;").mimetype == "text/calendar"


@pytest.mark.parametrize(
    ("argomenti", "errore"),
    [
        (("", b"x"), "deve avere un nome di file"),
        ((7, b"x"), "deve avere un nome di file"),
        (("cartella/a.pdf", b"x"), "non può contenere cartelle"),
        (("c:\\a.pdf", b"x"), "non può contenere cartelle"),
        (("a\r\n.pdf", b"x"), "non può contenere cartelle"),
        (("a.pdf", 7), "dev'essere bytes"),
        (("a.pdf",), "una sola fonte"),
        (("a.pdf", b"x", "pdf"), "Serve tipo/sottotipo"),
        (("a.pdf", b"x", "application/pdf\r\nX: y"), "non è valido"),
        (("a.pdf", b"x", 7), "non è valido"),
    ],
)
def test_attachment_errori(argomenti: tuple[object, ...], errore: str) -> None:
    with pytest.raises(InvalidMessage, match=re.escape(errore)):
        Attachment(*argomenti)  # type: ignore[arg-type]


def test_attachment_con_due_fonti() -> None:
    with pytest.raises(InvalidMessage, match="una sola fonte .* \\(ne ha 2\\)"):
        Attachment("a.pdf", PDF, path="a.pdf")


def test_attachment_content_id_non_valido() -> None:
    with pytest.raises(InvalidMessage, match="content_id '<logo>' non valido"):
        Attachment.inline("<logo>", PNG)


def test_attachment_from_path(tmp_path: Path) -> None:
    file = tmp_path / "Fattura Marzo.pdf"
    file.write_bytes(PDF)
    allegato = Attachment.from_path(file)
    assert (allegato.filename, allegato.mimetype, allegato.content, allegato.path) == (
        "Fattura Marzo.pdf",
        "application/pdf",
        None,
        str(file),
    )
    letto = allegato.load()
    assert (letto.content, letto.path, letto.mimetype) == (PDF, None, "application/pdf")
    rinominato = Attachment.from_path(str(file), "fattura.pdf", content_id="f")
    assert (rinominato.filename, rinominato.content_id) == ("fattura.pdf", "f")
    with pytest.raises(InvalidMessage, match="Allegato non trovato"):
        Attachment.from_path(tmp_path / "manca.pdf")
    file.unlink()
    with pytest.raises(InvalidMessage, match="non si trova più"):
        allegato.load()


def test_attachment_from_storage() -> None:
    allegato = Attachment.from_storage("fatture/2026/marzo.pdf")
    assert (allegato.filename, allegato.storage_path, allegato.mimetype, allegato.size) == (
        "marzo.pdf",
        "fatture/2026/marzo.pdf",
        "application/pdf",
        None,
    )
    assert Attachment.from_storage("a\\b.pdf").filename == "b.pdf"
    assert Attachment.from_storage("x.bin", "dati.csv").mimetype == "text/csv"
    assert allegato.load({"fatture/2026/marzo.pdf": PDF}.__getitem__).content == PDF
    with pytest.raises(InvalidMessage, match="viene dallo Storage"):
        allegato.load()

    def manca(path: str) -> bytes:
        raise FileNotFoundError(path)

    with pytest.raises(InvalidMessage, match=r"non si trova più: fatture/2026/marzo.pdf \(nello Storage\)"):
        allegato.load(manca)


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


# -- l'email MIME ------------------------------------------------------------------------------


def tipi(email: Message, **opzioni: object) -> list[str]:
    return [part.get_content_type() for part in email.to_email(**opzioni).walk()]  # type: ignore[arg-type]


def test_solo_testo() -> None:
    mime = messaggio(sender="noreply@negozio.it").to_email()
    assert mime.get_content_type() == "text/plain"
    assert mime.get_content().strip() == "Ciao"
    assert mime["From"] == "noreply@negozio.it"
    assert mime["To"] == "ada@example.com"
    assert re.fullmatch(r"<[0-9a-f]{32}@negozio\.it>", mime["Message-ID"])
    assert re.fullmatch(r"\w{3}, \d{2} \w{3} \d{4} \d{2}:\d{2}:\d{2} [+-]\d{4}", mime["Date"])
    for assente in ("Cc", "Bcc", "Reply-To", "List-Unsubscribe"):
        assert assente not in mime


def test_intestazioni() -> None:
    email = messaggio(
        to="Ada Lovelace <ada@example.com>",
        cc=["c@example.com", "Dà <d@caffè.it>"],
        bcc="segreto@example.com",
        reply_to=["aiuto@example.com"],
        sender="Négozio <noreply@negozio.it>",
        subject="Fattura è pronta",
        headers={"X-Campagna": "marzo"},
        unsubscribe=["https://x.it/u?t=1", "mailto:u@x.it"],
        message_id="<fisso@negozio.it>",
    )
    mime = email.to_email()
    assert mime["To"] == "Ada Lovelace <ada@example.com>"
    assert mime["Cc"] == "c@example.com, Dà <d@xn--caff-8oa.it>"
    assert "Bcc" not in mime  # i destinatari nascosti restano nascosti
    assert mime["Reply-To"] == "aiuto@example.com"
    assert mime["From"] == "Négozio <noreply@negozio.it>"
    assert "=?utf-8?" in mime.as_string()  # i caratteri accentati codificati come vuole lo standard
    assert mime["Subject"] == "Fattura è pronta"
    assert mime["Message-ID"] == "<fisso@negozio.it>"
    assert mime["X-Campagna"] == "marzo"
    assert mime["List-Unsubscribe"] == "<https://x.it/u?t=1>, <mailto:u@x.it>"
    assert mime["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert email.to_email(include_bcc=True)["Bcc"] == "segreto@example.com"


def test_disiscrizione_solo_mailto_senza_un_clic() -> None:
    mime = messaggio(unsubscribe="mailto:u@x.it").to_email()
    assert mime["List-Unsubscribe"] == "<mailto:u@x.it>"
    assert "List-Unsubscribe-Post" not in mime


def test_solo_ccn_e_mittente_predefinito() -> None:
    mime = messaggio(to=(), bcc="a@example.com").to_email("Negozio <noreply@negozio.it>")
    assert mime["To"] == "undisclosed-recipients:;"
    assert mime["From"] == "Negozio <noreply@negozio.it>"
    assert "From" not in messaggio().to_email()
    assert messaggio(sender="a@x.it").to_email("b@x.it")["From"] == "a@x.it"


def test_html_con_testo_alternativo() -> None:
    mime = Message(to="ada@example.com", subject="Ciao", html="<p>Ciao <b>Ada</b></p>").to_email()
    assert tipi(Message(to="ada@example.com", subject="Ciao", html="<p>Ciao</p>")) == [
        "multipart/alternative",
        "text/plain",
        "text/html",
    ]
    assert mime.get_body(("plain",)).get_content().strip() == "Ciao Ada"  # type: ignore[union-attr]
    assert mime.get_body(("html",)).get_content().strip() == "<p>Ciao <b>Ada</b></p>"  # type: ignore[union-attr]


def test_struttura_completa_con_inline_e_allegati(tmp_path: Path) -> None:
    file = tmp_path / "note.txt"
    file.write_text("già letto", encoding="utf-8")
    email = Message(
        to="ada@example.com",
        subject="Tutto",
        html='<p>Logo:</p><img src="cid:logo">',
        attachments=[
            Attachment("fattura.pdf", PDF),
            Attachment.inline("logo", PNG),
            Attachment.from_path(file),
            Attachment("invito.ics", ICS),
            Attachment("dati.bin", b"\xff\xfe"),
        ],
    )
    assert tipi(email) == [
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
    parti = {part.get_filename(): part for part in mime.walk() if part.get_filename()}
    assert parti["logo"]["Content-ID"] == "<logo>"
    assert parti["logo"].get_content_disposition() == "inline"
    assert parti["fattura.pdf"].get_content_disposition() == "attachment"
    assert parti["fattura.pdf"].get_content() == PDF
    assert parti["note.txt"].get_param("charset") == "utf-8"
    assert parti["note.txt"].get_content() == "già letto"
    assert parti["invito.ics"].get_param("method") == "REQUEST"  # i pulsanti dell'invito
    assert parti["invito.ics"].get_param("charset") == "utf-8"
    assert parti["dati.bin"].get_param("charset") is None


def test_parametri_scelti_a_mano_vincono() -> None:
    email = messaggio(
        attachments=[
            Attachment("invito.ics", ICS, "text/calendar; method=CANCEL"),
            Attachment("vecchio.txt", "àè".encode("latin-1"), "text/plain; charset=latin-1"),
            Attachment("vuoto.ics", b"BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"),
        ]
    )
    parti = {part.get_filename(): part for part in email.to_email().walk() if part.get_filename()}
    assert parti["invito.ics"].get_param("method") == "CANCEL"
    assert parti["vecchio.txt"].get_param("charset") == "latin-1"
    assert parti["vuoto.ics"].get_param("method") is None
    latino = messaggio(attachments=[Attachment("vecchio.txt", "àè".encode("latin-1"))]).to_email()
    [parte] = [part for part in latino.walk() if part.get_filename()]
    assert parte.get_param("charset") is None  # non è UTF-8: non lo dichiariamo


def test_un_nome_di_file_accentato() -> None:
    email = messaggio(attachments=[Attachment("ricevuta di marzo è.pdf", PDF)])
    [parte] = [part for part in email.to_email().walk() if part.get_filename()]
    assert parte.get_filename() == "ricevuta di marzo è.pdf"


def test_un_allegato_dello_storage_va_letto_prima() -> None:
    email = messaggio(attachments=[Attachment.from_storage("fatture/1.pdf")])
    with pytest.raises(InvalidMessage, match="non è stato ancora letto"):
        email.to_email()
