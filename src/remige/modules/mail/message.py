"""L'email da inviare: :class:`Message`, i suoi allegati (:class:`Attachment`) e la conversione in MIME."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

from .address import Address, Addresses, parse_addresses
from .errors import InvalidMessage
from .html import html_to_text

if TYPE_CHECKING:
    from email.message import EmailMessage

#: i tipi MIME per estensione. Hanno la precedenza su quelli di Python, che cambiano tra le
#: versioni (in Python 3.12 mancano .ics, .docx, .xlsx, .7z...): così il risultato è sempre uguale.
MIME_TYPES: dict[str, str] = {
    # documenti
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".md": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".ics": "text/calendar",
    ".vcf": "text/vcard",
    ".json": "application/json",
    ".xml": "application/xml",
    ".yaml": "application/yaml",
    ".yml": "application/yaml",
    ".rtf": "application/rtf",
    ".epub": "application/epub+zip",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".eml": "message/rfc822",
    ".p7s": "application/pkcs7-signature",
    ".p7m": "application/pkcs7-mime",
    # archivi
    ".zip": "application/zip",
    ".7z": "application/x-7z-compressed",
    ".rar": "application/vnd.rar",
    ".gz": "application/gzip",
    ".tgz": "application/gzip",
    ".tar": "application/x-tar",
    ".bz2": "application/x-bzip2",
    ".xz": "application/x-xz",
    # immagini
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".heic": "image/heic",
    ".heif": "image/heif",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".ico": "image/vnd.microsoft.icon",
    # audio e video
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}

#: le firme all'inizio di un file, per i nomi senza estensione.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
_TYPE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$")
_CONTENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@+-]*$")
_HEADER_NAME = re.compile(r"^[!-9;-~]+$")
_MESSAGE_ID = re.compile(r"^<[^<>\s@]+@[^<>\s@]+>$")
#: le intestazioni che Remige scrive da sé: si impostano con i campi del Message.
_RESERVED = {
    "from": "sender",
    "sender": "sender",
    "to": "to",
    "cc": "cc",
    "bcc": "bcc",
    "reply-to": "reply_to",
    "subject": "subject",
    "date": None,
    "message-id": "message_id",
    "mime-version": None,
    "content-type": None,
    "content-transfer-encoding": None,
    "content-disposition": None,
    "list-unsubscribe": "unsubscribe",
    "list-unsubscribe-post": "unsubscribe",
    "return-path": None,
}


def guess_mimetype(filename: str, content: bytes | None = None) -> str:
    """Il tipo MIME di un file dal suo nome (``fattura.pdf`` → ``application/pdf``).

    Senza un'estensione conosciuta guarda i primi byte del contenuto (PDF, PNG, JPEG, GIF, WebP);
    se ancora non lo sa, ``application/octet-stream`` ("dati qualunque").
    """
    suffix = PurePosixPath(filename.lower()).suffix
    if suffix in MIME_TYPES:
        return MIME_TYPES[suffix]
    import mimetypes

    guessed = mimetypes.MimeTypes().guess_type(filename, strict=False)[0]  # solo i tipi di Python, non /etc
    if guessed:
        return guessed
    if content:
        for signature, mimetype in _SIGNATURES:
            if content.startswith(signature):
                return mimetype
        if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
            return "image/webp"
    return "application/octet-stream"


def new_message_id(domain: str | None = None) -> str:
    """Un ``Message-ID`` nuovo e unico: ``<4f0c...@negozio.it>`` (il dominio del mittente)."""
    host = domain.encode("idna").decode("ascii") if domain else "localhost"
    return f"<{uuid.uuid4().hex}@{host}>"


@dataclass(frozen=True)
class Attachment:
    """Un allegato. Il contenuto viene da **una** di tre fonti:

    - ``content``: i byte in memoria, ``Attachment("report.csv", dati)``;
    - ``path``: un file sul disco, letto all'invio, con :meth:`from_path`;
    - ``storage_path``: un file dello Storage, letto all'invio, con :meth:`from_storage`.

    ``mimetype`` è il tipo (``application/pdf``): se manca lo ricava dal nome del file, con
    :func:`guess_mimetype`. Può avere parametri: ``"text/calendar; method=REQUEST"``.

    Con ``content_id`` l'allegato è **inline**: un'immagine mostrata dentro l'HTML con
    ``<img src="cid:logo">``, non nella lista degli allegati. Vedi :meth:`inline`.
    """

    filename: str
    content: bytes | None = None
    mimetype: str | None = None
    path: str | None = None
    storage_path: str | None = None
    content_id: str | None = None

    def __post_init__(self) -> None:
        filename = self.filename.strip() if isinstance(self.filename, str) else ""
        if not filename:
            raise InvalidMessage(f"Un allegato deve avere un nome di file, non {self.filename!r}.")
        if any(char in filename for char in "\r\n\0/\\"):
            raise InvalidMessage(
                f"Il nome dell'allegato '{filename}' non può contenere cartelle (/ o \\) né andare a capo."
            )
        object.__setattr__(self, "filename", filename)
        content = self.content
        if isinstance(content, str):
            content = content.encode("utf-8")
        elif isinstance(content, bytearray | memoryview):
            content = bytes(content)
        elif content is not None and not isinstance(content, bytes):
            raise InvalidMessage(
                f"Il contenuto di '{filename}' dev'essere bytes, non {type(content).__name__}."
            )
        object.__setattr__(self, "content", content)
        sources = [name for name in ("content", "path", "storage_path") if getattr(self, name) is not None]
        if len(sources) != 1:
            raise InvalidMessage(
                f"L'allegato '{filename}' deve avere una sola fonte tra content, path e storage_path "
                f"(ne ha {len(sources)}): usa Attachment(nome, byte), Attachment.from_path(...) o "
                "Attachment.from_storage(...)."
            )
        mimetype = self.mimetype if self.mimetype is not None else guess_mimetype(filename, content)
        object.__setattr__(self, "mimetype", _check_type(mimetype, filename))
        if self.content_id is not None and not _CONTENT_ID.match(self.content_id):
            raise InvalidMessage(
                f"content_id '{self.content_id}' non valido: lettere, numeri e . _ @ + -, senza < > né spazi."
            )

    # -- costruttori ------------------------------------------------------------------------

    @classmethod
    def from_path(
        cls,
        path: str | Path,
        filename: str | None = None,
        mimetype: str | None = None,
        *,
        content_id: str | None = None,
    ) -> Attachment:
        """Un file sul disco, letto **all'invio**. Il nome dell'allegato è quello del file.

        Raises:
            InvalidMessage: se il file non esiste (subito, non all'invio).
        """
        file = Path(path)
        if not file.is_file():
            raise InvalidMessage(f"Allegato non trovato: '{file}' non è un file.")
        return cls(filename or file.name, path=str(file), mimetype=mimetype, content_id=content_id)

    @classmethod
    def from_storage(
        cls,
        path: str,
        filename: str | None = None,
        mimetype: str | None = None,
        *,
        content_id: str | None = None,
    ) -> Attachment:
        """Un file dello Storage (``StorageProvider``), letto **all'invio**.

        È il modo giusto per un'email messa in coda: nel job va solo il percorso, non il file, e il
        worker lo legge dallo stesso Storage (su più pod: uno condiviso, es. un bucket).
        """
        name = filename or PureWindowsPath(PurePosixPath(path).name).name
        return cls(name, storage_path=path, mimetype=mimetype, content_id=content_id)

    @classmethod
    def inline(
        cls,
        content_id: str,
        content: bytes,
        mimetype: str | None = None,
        filename: str | None = None,
    ) -> Attachment:
        """Un'immagine dentro l'HTML: ``Attachment.inline("logo", png)`` e ``<img src="cid:logo">``.

        Il tipo, se manca, lo ricava dal nome del file o dai primi byte (PNG, JPEG, GIF, WebP).
        """
        return cls(filename or content_id, content, mimetype, content_id=content_id)

    # -- lettura ----------------------------------------------------------------------------

    @property
    def is_inline(self) -> bool:
        """``True`` per un'immagine mostrata dentro l'HTML (ha un ``content_id``)."""
        return self.content_id is not None

    @property
    def size(self) -> int | None:
        """I byte del contenuto, se è già in memoria."""
        return None if self.content is None else len(self.content)

    def load(self, storage: Callable[[str], bytes] | None = None) -> Attachment:
        """Lo stesso allegato con il contenuto in memoria, letto dal disco o dallo Storage.

        ``storage`` è la funzione che legge un file dello Storage (``storage.get``).
        """
        if self.content is not None:
            return self
        try:
            if self.path is not None:
                content = Path(self.path).read_bytes()
            else:
                if storage is None:
                    raise InvalidMessage(
                        f"L'allegato '{self.filename}' viene dallo Storage: si legge solo inviando con il "
                        "Mailer dell'applicazione, con StorageProvider attivo."
                    )
                content = storage(str(self.storage_path))
        except FileNotFoundError:
            where = self.path if self.path is not None else f"{self.storage_path} (nello Storage)"
            raise InvalidMessage(f"L'allegato '{self.filename}' non si trova più: {where}.") from None
        return Attachment(self.filename, content, self.mimetype, content_id=self.content_id)


@dataclass(frozen=True)
class Message:
    """Un'email: destinatari, oggetto, testo e/o HTML, allegati.

    Tutto viene controllato **subito**, quando la crei: un indirizzo non valido, un oggetto che va
    a capo o un'intestazione vietata danno :class:`InvalidMessage` qui, non all'invio.

    Args:
        to: i destinatari: ``"ada@example.com"``, ``"Ada Lovelace <ada@example.com>"``, una lista,
            o un testo con più indirizzi separati da virgole.
        subject: l'oggetto, su una riga.
        text: il testo semplice. Se manca e c'è ``html``, viene ricavato dall'HTML.
        html: la versione HTML. Con entrambi, il programma di posta mostra quella che preferisce.
        sender: il mittente. Se manca, il Mailer usa ``MAIL_FROM``.
        cc: in copia, visibili a tutti.
        bcc: in copia nascosta (ccn): ricevono l'email ma nessuno li vede.
        reply_to: a chi va la risposta, se diverso dal mittente. Se manca: ``MAIL_REPLY_TO``.
        attachments: gli allegati (:class:`Attachment`), anche le immagini inline.
        headers: altre intestazioni, es. ``{"X-Campagna": "fatture"}``. Quelle che Remige scrive da
            sé (From, To, Subject, Date...) si impostano con i campi qui sopra.
        unsubscribe: l'indirizzo per disiscriversi (``https://...`` e/o ``mailto:...``): diventa
            ``List-Unsubscribe``, il pulsante "Annulla iscrizione" di Gmail, Outlook e Apple Mail.
            Con un ``https://`` aggiunge anche la disiscrizione con un clic (RFC 8058).
        tags: etichette tue (``["fatture"]``), per i listener, i test e i driver che le usano; non
            finiscono nell'email inviata con SMTP.
        message_id: l'identificativo unico (``<...@dominio>``). Se manca, lo crea il Mailer.

    Dopo la creazione ``to``, ``cc``, ``bcc`` e ``reply_to`` sono tuple di :class:`Address`,
    ``sender`` un :class:`Address` (o ``None``), ``attachments``, ``unsubscribe`` e ``tags`` tuple.
    """

    to: Addresses
    subject: str
    text: str | None = None
    html: str | None = None
    sender: str | Address | None = None
    cc: Addresses = ()
    bcc: Addresses = ()
    reply_to: Addresses = ()
    attachments: Sequence[Attachment] = ()
    headers: Mapping[str, str] = field(default_factory=dict)
    unsubscribe: str | Sequence[str] = ()
    tags: Sequence[str] = ()
    message_id: str | None = None

    def __post_init__(self) -> None:
        to = parse_addresses(self.to, "to")
        cc = parse_addresses(self.cc, "cc")
        bcc = parse_addresses(self.bcc, "bcc")
        if not (to or cc or bcc):
            raise InvalidMessage("L'email non ha destinatari: indica almeno un indirizzo in to, cc o bcc.")
        set_ = object.__setattr__
        set_(self, "to", to)
        set_(self, "cc", cc)
        set_(self, "bcc", bcc)
        set_(self, "reply_to", parse_addresses(self.reply_to, "reply_to"))
        set_(self, "sender", None if self.sender is None else Address.parse(self.sender))
        if not isinstance(self.subject, str):
            raise InvalidMessage(f"L'oggetto dev'essere un testo, non {self.subject!r}.")
        if any(char in self.subject for char in "\r\n\0"):
            raise InvalidMessage(f"L'oggetto non può andare a capo: {self.subject!r}.")
        if self.text is None and self.html is None:
            raise InvalidMessage("L'email è vuota: serve text, html o entrambi.")
        for name in ("text", "html"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise InvalidMessage(f"{name} dev'essere un testo, non {type(value).__name__}.")
        if self.text is None and self.html is not None:
            set_(self, "text", html_to_text(self.html))
        set_(self, "attachments", self._attachments())
        set_(self, "headers", _headers(self.headers))
        set_(self, "unsubscribe", _unsubscribe(self.unsubscribe))
        set_(self, "tags", _tags(self.tags))
        if self.message_id is not None and not (
            isinstance(self.message_id, str) and _MESSAGE_ID.match(self.message_id)
        ):
            raise InvalidMessage(f"message_id '{self.message_id}' non valido: dev'essere come <id@dominio>.")

    def _attachments(self) -> tuple[Attachment, ...]:
        if isinstance(self.attachments, Attachment):
            raise InvalidMessage("attachments è una lista: attachments=[Attachment(...)].")
        attachments = tuple(self.attachments)
        content_ids: set[str] = set()
        for attachment in attachments:
            if not isinstance(attachment, Attachment):
                raise InvalidMessage(f"attachments: {attachment!r} non è un Attachment.")
            if attachment.content_id is not None:
                if self.html is None:
                    raise InvalidMessage(
                        f"L'immagine inline '{attachment.content_id}' si mostra solo nell'HTML, ma "
                        "l'email non ha html."
                    )
                if attachment.content_id in content_ids:
                    raise InvalidMessage(
                        f"Due allegati inline con lo stesso content_id '{attachment.content_id}'."
                    )
                content_ids.add(attachment.content_id)
        return attachments

    # -- lettura ----------------------------------------------------------------------------

    @property
    def recipients(self) -> list[str]:
        """Gli indirizzi di tutti i destinatari: ``to``, ``cc`` e ``bcc`` (senza nomi)."""
        return [address.email for address in self._all()]

    def _all(self) -> tuple[Address, ...]:
        return (*self._to, *self._cc, *self._bcc)

    @property
    def _to(self) -> tuple[Address, ...]:
        return self.to  # type: ignore[return-value]  # normalizzato in __post_init__

    @property
    def _cc(self) -> tuple[Address, ...]:
        return self.cc  # type: ignore[return-value]

    @property
    def _bcc(self) -> tuple[Address, ...]:
        return self.bcc  # type: ignore[return-value]

    @property
    def _reply_to(self) -> tuple[Address, ...]:
        return self.reply_to  # type: ignore[return-value]

    @property
    def _sender(self) -> Address | None:
        return self.sender  # type: ignore[return-value]

    @property
    def _attachment_list(self) -> tuple[Attachment, ...]:
        return self.attachments  # type: ignore[return-value]

    @property
    def _unsubscribe(self) -> tuple[str, ...]:
        return self.unsubscribe  # type: ignore[return-value]

    # -- MIME -------------------------------------------------------------------------------

    def to_email(
        self, default_sender: str | Address | None = None, *, include_bcc: bool = False
    ) -> EmailMessage:
        """L'email in formato MIME, come la libreria standard (:class:`email.message.EmailMessage`).

        La struttura è quella che si aspettano tutti i programmi di posta::

            multipart/mixed               (solo se ci sono allegati)
            ├── multipart/alternative     (solo se c'è l'HTML)
            │   ├── text/plain
            │   └── multipart/related     (solo se ci sono immagini inline)
            │       ├── text/html
            │       └── image/png         (cid:logo)
            └── application/pdf           (gli allegati)

        Ci sono sempre ``Date`` e ``Message-ID``. ``Bcc`` no, a meno di ``include_bcc``: i
        destinatari nascosti non devono comparire (serve solo per salvare l'email in un file).

        Raises:
            InvalidMessage: se un allegato dello Storage non è stato ancora letto (lo fa il Mailer).
        """
        from email.headerregistry import Address as HeaderAddress
        from email.headerregistry import Group
        from email.message import EmailMessage
        from email.utils import format_datetime

        def header(addresses: Sequence[Address]) -> list[HeaderAddress]:
            return [HeaderAddress(display_name=a.name, addr_spec=a.ascii_email) for a in addresses]

        email = EmailMessage()
        sender = self._sender or (None if default_sender is None else Address.parse(default_sender))
        if sender is not None:
            email["From"] = header([sender])
        email["To"] = header(self._to) if self._to else [Group("undisclosed-recipients")]
        if self._cc:
            email["Cc"] = header(self._cc)
        if include_bcc and self._bcc:
            email["Bcc"] = header(self._bcc)
        if self._reply_to:
            email["Reply-To"] = header(self._reply_to)
        email["Subject"] = self.subject
        email["Date"] = format_datetime(datetime.now().astimezone())
        email["Message-ID"] = self.message_id or new_message_id(sender.domain if sender else None)
        if self._unsubscribe:
            email["List-Unsubscribe"] = ", ".join(f"<{link}>" for link in self._unsubscribe)
            if any(link.startswith("https://") for link in self._unsubscribe):
                email["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        for name, value in self.headers.items():
            email[name] = value

        email.set_content(self.text or "")
        attachments = [
            attachment.load() if attachment.path else attachment for attachment in self._attachment_list
        ]
        if self.html is not None:
            email.add_alternative(self.html, subtype="html")
            html_part = email.get_body(("html",))
            assert html_part is not None
            for attachment in attachments:
                if attachment.is_inline:
                    _attach(html_part.add_related, attachment)
        for attachment in attachments:
            if not attachment.is_inline:
                _attach(email.add_attachment, attachment)
        return email


def _attach(add: Callable[..., None], attachment: Attachment) -> None:
    if attachment.content is None:
        raise InvalidMessage(
            f"L'allegato '{attachment.filename}' viene dallo Storage e non è stato ancora letto: invia "
            "l'email con il Mailer dell'applicazione."
        )
    maintype, subtype, params = _split_type(str(attachment.mimetype))
    if maintype == "text" and "charset" not in params and _is_utf8(attachment.content):
        params["charset"] = "utf-8"
    if (maintype, subtype) == ("text", "calendar") and "method" not in params:
        found = re.search(rb"^METHOD:([A-Za-z-]+)\s*$", attachment.content, re.MULTILINE)
        if found:  # senza method nel Content-Type, Gmail e Outlook non mostrano i pulsanti dell'invito
            params["method"] = found[1].decode("ascii").upper()
    options: dict[str, object] = {"filename": attachment.filename, "params": params}
    if attachment.content_id is not None:
        options.update(cid=f"<{attachment.content_id}>", disposition="inline")
    add(attachment.content, maintype=maintype, subtype=subtype, **options)


def _is_utf8(content: bytes) -> bool:
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _split_type(mimetype: str) -> tuple[str, str, dict[str, str]]:
    kind, _, rest = mimetype.partition(";")
    maintype, _, subtype = kind.strip().lower().partition("/")
    params: dict[str, str] = {}
    for piece in rest.split(";"):
        name, equals, value = piece.partition("=")
        if equals and name.strip():
            params[name.strip().lower()] = value.strip().strip('"')
    return maintype, subtype, params


def _check_type(mimetype: str, filename: str) -> str:
    if not isinstance(mimetype, str) or any(char in mimetype for char in "\r\n\0"):
        raise InvalidMessage(f"Il tipo dell'allegato '{filename}' non è valido: {mimetype!r}.")
    kind, semicolon, rest = mimetype.partition(";")
    kind = kind.strip().lower()
    if not _TYPE.match(kind):
        raise InvalidMessage(
            f"Il tipo dell'allegato '{filename}' non è valido: '{mimetype}'. Serve tipo/sottotipo, "
            "es. application/pdf."
        )
    return f"{kind}; {rest.strip()}" if semicolon and rest.strip() else kind


def _headers(headers: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        raise InvalidMessage(f"headers è un dizionario, non {type(headers).__name__}.")
    checked: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.match(name):
            raise InvalidMessage(
                f"Intestazione non valida: {name!r} (lettere, numeri e trattini, senza ':')."
            )
        if name.lower() in _RESERVED:
            use = _RESERVED[name.lower()]
            hint = f"usa il campo {use} del Message" if use else "la scrive Remige"
            raise InvalidMessage(f"L'intestazione {name} non si imposta in headers: {hint}.")
        if not isinstance(value, str) or any(char in value for char in "\r\n\0"):
            raise InvalidMessage(f"Il valore dell'intestazione {name} dev'essere un testo su una riga.")
        checked[name] = value
    return checked


def _unsubscribe(value: str | Sequence[str]) -> tuple[str, ...]:
    links = (value,) if isinstance(value, str) else tuple(value)
    for link in links:
        if not isinstance(link, str) or any(char in link for char in "\r\n\0<> "):
            raise InvalidMessage(f"unsubscribe: {link!r} non è un indirizzo valido.")
        if not (link.startswith("https://") or link.startswith("mailto:")):
            raise InvalidMessage(
                f"unsubscribe: '{link}' deve iniziare con https:// (disiscrizione con un clic) o mailto:."
            )
    return links


def _tags(value: Sequence[str]) -> tuple[str, ...]:
    tags = (value,) if isinstance(value, str) else tuple(value)
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or any(char in tag for char in "\r\n\0"):
            raise InvalidMessage(f"tags: {tag!r} non è un'etichetta valida (un testo su una riga).")
    return tags
