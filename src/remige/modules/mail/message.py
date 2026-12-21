"""The email to send: :class:`Message`, its attachments (:class:`Attachment`) and the conversion to MIME."""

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

#: MIME types by extension. They take precedence over Python's, which change between versions
#: (Python 3.12 lacks .ics, .docx, .xlsx, .7z...): this way the result is always the same.
MIME_TYPES: dict[str, str] = {
    # documents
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
    # archives
    ".zip": "application/zip",
    ".7z": "application/x-7z-compressed",
    ".rar": "application/vnd.rar",
    ".gz": "application/gzip",
    ".tgz": "application/gzip",
    ".tar": "application/x-tar",
    ".bz2": "application/x-bzip2",
    ".xz": "application/x-xz",
    # images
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
    # audio and video
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}

#: the signatures at the start of a file, for names without an extension.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*")
_CONTENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]*")
_HEADER_NAME = re.compile(r"[!-9;-~]+")
_MESSAGE_ID = re.compile(r"<[^<>\s@]+@[^<>\s@]+>")
#: the headers Remige writes itself: they are set with the fields of the Message.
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
    """The MIME type of a file from its name (``invoice.pdf`` → ``application/pdf``).

    Without a known extension it looks at the first bytes of the content (PDF, PNG, JPEG, GIF, WebP);
    if it still doesn't know, ``application/octet-stream`` ("any data").
    """
    suffix = PurePosixPath(filename.lower()).suffix
    if suffix in MIME_TYPES:
        return MIME_TYPES[suffix]
    import mimetypes

    guessed = mimetypes.MimeTypes().guess_type(filename, strict=False)[0]  # only Python's types, not /etc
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
    """A new, unique ``Message-ID``: ``<4f0c...@shop.com>`` (the sender's domain)."""
    host = domain.encode("idna").decode("ascii") if domain else "localhost"
    return f"<{uuid.uuid4().hex}@{host}>"


@dataclass(frozen=True)
class Attachment:
    """An attachment. The content comes from **one** of three sources:

    - ``content``: the bytes in memory, ``Attachment("report.csv", data)``;
    - ``path``: a file on disk, read when sending, with :meth:`from_path`;
    - ``storage_path``: a file in the Storage, read when sending, with :meth:`from_storage`.

    ``mimetype`` is the type (``application/pdf``): if missing, it is guessed from the file name with
    :func:`guess_mimetype`. It can have parameters: ``"text/calendar; method=REQUEST"``.

    With ``content_id`` the attachment is **inline**: an image shown inside the HTML with
    ``<img src="cid:logo">``, not in the list of attachments. See :meth:`inline`.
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
            raise InvalidMessage(f"An attachment must have a file name, not {self.filename!r}.")
        if any(char in filename for char in "\r\n\0/\\"):
            raise InvalidMessage(
                f"The attachment name '{filename}' cannot contain folders (/ or \\) or line breaks."
            )
        object.__setattr__(self, "filename", filename)
        content = self.content
        if isinstance(content, str):
            content = content.encode("utf-8")
        elif isinstance(content, bytearray | memoryview):
            content = bytes(content)
        elif content is not None and not isinstance(content, bytes):
            raise InvalidMessage(f"The content of '{filename}' must be bytes, not {type(content).__name__}.")
        object.__setattr__(self, "content", content)
        sources = [name for name in ("content", "path", "storage_path") if getattr(self, name) is not None]
        if len(sources) != 1:
            raise InvalidMessage(
                f"The attachment '{filename}' must have exactly one source among content, path and "
                f"storage_path (it has {len(sources)}): use Attachment(name, bytes), "
                "Attachment.from_path(...) or Attachment.from_storage(...)."
            )
        mimetype = self.mimetype if self.mimetype is not None else guess_mimetype(filename, content)
        object.__setattr__(self, "mimetype", _check_type(mimetype, filename))
        if self.content_id is not None and not _CONTENT_ID.fullmatch(self.content_id):
            raise InvalidMessage(
                f"Invalid content_id '{self.content_id}': use letters, digits and . _ @ + -, "
                "without < > or spaces."
            )

    # -- constructors -----------------------------------------------------------------------

    @classmethod
    def from_path(
        cls,
        path: str | Path,
        filename: str | None = None,
        mimetype: str | None = None,
        *,
        content_id: str | None = None,
    ) -> Attachment:
        """A file on disk, read **when sending**. The attachment name is the file's name.

        Raises:
            InvalidMessage: if the file doesn't exist (right away, not when sending).
        """
        file = Path(path)
        if not file.is_file():
            raise InvalidMessage(f"Attachment not found: '{file}' is not a file.")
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
        """A file in the Storage (``StorageProvider``), read **when sending**.

        It's the right way for a queued email: only the path goes into the job, not the file, and the
        worker reads it from the same Storage (with several instances: a shared folder, see the
        Storage guide).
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
        """An image inside the HTML: ``Attachment.inline("logo", png)`` and ``<img src="cid:logo">``.

        If the type is missing, it is guessed from the file name or the first bytes (PNG, JPEG, GIF, WebP).
        """
        return cls(filename or content_id, content, mimetype, content_id=content_id)

    # -- reading ----------------------------------------------------------------------------

    @property
    def is_inline(self) -> bool:
        """``True`` for an image shown inside the HTML (it has a ``content_id``)."""
        return self.content_id is not None

    @property
    def size(self) -> int | None:
        """The size of the content in bytes, if it is already in memory."""
        return None if self.content is None else len(self.content)

    def load(self, storage: Callable[[str], bytes] | None = None) -> Attachment:
        """The same attachment with its content in memory, read from disk or from the Storage.

        ``storage`` is the function that reads a file from the Storage (the Mailer passes it).
        """
        if self.content is not None:
            return self
        try:
            if self.path is not None:
                content = Path(self.path).read_bytes()
            else:
                if storage is None:
                    raise InvalidMessage(
                        f"The attachment '{self.filename}' comes from the Storage: it can only be read "
                        "when sending with the application's Mailer, with StorageProvider enabled."
                    )
                content = storage(str(self.storage_path))
        except FileNotFoundError:
            where = self.path if self.path is not None else f"{self.storage_path} (in the Storage)"
            raise InvalidMessage(
                f"The attachment '{self.filename}' can no longer be found: {where}."
            ) from None
        return Attachment(self.filename, content, self.mimetype, content_id=self.content_id)


@dataclass(frozen=True)
class Message:
    """An email: recipients, subject, text and/or HTML, attachments.

    Everything is checked **right away**, when you create it: an invalid address, a subject with a
    line break or a forbidden header raise :class:`InvalidMessage` here, not when sending.

    Args:
        to: the recipients: ``"ada@example.com"``, ``"Ada Lovelace <ada@example.com>"``, a list,
            or a text with several addresses separated by commas.
        subject: the subject, on one line.
        text: the plain text. If missing and there is ``html``, it is derived from the HTML.
        html: the HTML version. With both, the mail program shows the one it prefers.
        sender: the sender. If missing, the Mailer uses ``MAIL_FROM``.
        cc: carbon copy, visible to everyone.
        bcc: blind carbon copy: they receive the email but nobody sees them.
        reply_to: who replies go to, if different from the sender. If missing: ``MAIL_REPLY_TO``.
        attachments: the attachments (:class:`Attachment`), inline images included.
        headers: other headers, e.g. ``{"X-Campaign": "invoices"}``. The ones Remige writes itself
            (From, To, Subject, Date...) are set with the fields above.
        unsubscribe: the address to unsubscribe (``https://...`` and/or ``mailto:...``): it becomes
            ``List-Unsubscribe``, the "Unsubscribe" button of Gmail, Outlook and Apple Mail.
            With an ``https://`` it also adds one-click unsubscribe (RFC 8058).
        tags: your own labels (``["invoices"]``), for listeners, tests and the drivers that use them;
            they don't end up in the email sent with SMTP.
        message_id: the unique identifier (``<...@domain>``). If missing, the Mailer creates it.

    After creation ``to``, ``cc``, ``bcc`` and ``reply_to`` are tuples of :class:`Address`,
    ``sender`` an :class:`Address` (or ``None``), ``attachments``, ``unsubscribe`` and ``tags`` tuples.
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
            raise InvalidMessage("The email has no recipients: give at least one address in to, cc or bcc.")
        set_ = object.__setattr__
        set_(self, "to", to)
        set_(self, "cc", cc)
        set_(self, "bcc", bcc)
        set_(self, "reply_to", parse_addresses(self.reply_to, "reply_to"))
        set_(self, "sender", None if self.sender is None else Address.parse(self.sender))
        if not isinstance(self.subject, str):
            raise InvalidMessage(f"The subject must be a string, not {self.subject!r}.")
        if any(char in self.subject for char in "\r\n\0"):
            raise InvalidMessage(f"The subject cannot contain line breaks: {self.subject!r}.")
        if self.text is None and self.html is None:
            raise InvalidMessage("The email is empty: it needs text, html or both.")
        for name in ("text", "html"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise InvalidMessage(f"{name} must be a string, not {type(value).__name__}.")
        if self.text is None and self.html is not None:
            set_(self, "text", html_to_text(self.html))
        set_(self, "attachments", self._attachments())
        set_(self, "headers", _headers(self.headers))
        set_(self, "unsubscribe", _unsubscribe(self.unsubscribe))
        set_(self, "tags", _tags(self.tags))
        if self.message_id is not None and not (
            isinstance(self.message_id, str) and _MESSAGE_ID.fullmatch(self.message_id)
        ):
            raise InvalidMessage(f"Invalid message_id '{self.message_id}': it must look like <id@domain>.")

    def _attachments(self) -> tuple[Attachment, ...]:
        if isinstance(self.attachments, Attachment):
            raise InvalidMessage("attachments is a list: attachments=[Attachment(...)].")
        attachments = tuple(self.attachments)
        content_ids: set[str] = set()
        for attachment in attachments:
            if not isinstance(attachment, Attachment):
                raise InvalidMessage(f"attachments: {attachment!r} is not an Attachment.")
            if attachment.content_id is not None:
                if self.html is None:
                    raise InvalidMessage(
                        f"The inline image '{attachment.content_id}' is only shown in the HTML, but "
                        "the email has no html."
                    )
                if attachment.content_id in content_ids:
                    raise InvalidMessage(
                        f"Two inline attachments with the same content_id '{attachment.content_id}'."
                    )
                content_ids.add(attachment.content_id)
        return attachments

    # -- reading ----------------------------------------------------------------------------

    @property
    def recipients(self) -> list[str]:
        """The addresses of all recipients: ``to``, ``cc`` and ``bcc`` (without names)."""
        return [address.email for address in self._all()]

    def _all(self) -> tuple[Address, ...]:
        return (*self._to, *self._cc, *self._bcc)

    @property
    def _to(self) -> tuple[Address, ...]:
        return self.to  # type: ignore[return-value]  # normalized in __post_init__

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
        """The email in MIME format, as in the standard library (:class:`email.message.EmailMessage`).

        The structure is the one every mail program expects::

            multipart/mixed               (only if there are attachments)
            ├── multipart/alternative     (only if there is HTML)
            │   ├── text/plain
            │   └── multipart/related     (only if there are inline images)
            │       ├── text/html
            │       └── image/png         (cid:logo)
            └── application/pdf           (the attachments)

        ``Date`` and ``Message-ID`` are always there. ``Bcc`` is not, unless ``include_bcc``: blind
        recipients must not show up (it's only for saving the email to a file).

        Raises:
            InvalidMessage: if an attachment from the Storage hasn't been read yet (the Mailer does it).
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
            f"The attachment '{attachment.filename}' comes from the Storage and hasn't been read yet: "
            "send the email with the application's Mailer."
        )
    maintype, subtype, params = _split_type(str(attachment.mimetype))
    if maintype == "text" and "charset" not in params and _is_utf8(attachment.content):
        params["charset"] = "utf-8"
    if (maintype, subtype) == ("text", "calendar") and "method" not in params:
        found = re.search(rb"^METHOD:([A-Za-z-]+)\s*$", attachment.content, re.MULTILINE)
        if found:  # without method in the Content-Type, Gmail and Outlook don't show the invitation buttons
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
        raise InvalidMessage(f"The type of the attachment '{filename}' is not valid: {mimetype!r}.")
    kind, semicolon, rest = mimetype.partition(";")
    kind = kind.strip().lower()
    if not _TYPE.fullmatch(kind):
        raise InvalidMessage(
            f"The type of the attachment '{filename}' is not valid: '{mimetype}'. It needs type/subtype, "
            "e.g. application/pdf."
        )
    return f"{kind}; {rest.strip()}" if semicolon and rest.strip() else kind


def _headers(headers: Mapping[str, str]) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        raise InvalidMessage(f"headers is a dictionary, not {type(headers).__name__}.")
    checked: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not _HEADER_NAME.fullmatch(name):
            raise InvalidMessage(f"Invalid header: {name!r} (letters, digits and hyphens, without ':').")
        if name.lower() in _RESERVED:
            use = _RESERVED[name.lower()]
            hint = f"use the {use} field of the Message" if use else "Remige writes it"
            raise InvalidMessage(f"The {name} header cannot be set in headers: {hint}.")
        if not isinstance(value, str) or any(char in value for char in "\r\n\0"):
            raise InvalidMessage(f"The value of the {name} header must be a string on one line.")
        checked[name] = value
    return checked


def _unsubscribe(value: str | Sequence[str]) -> tuple[str, ...]:
    links = (value,) if isinstance(value, str) else tuple(value)
    for link in links:
        if not isinstance(link, str) or any(char in link for char in "\r\n\0<> "):
            raise InvalidMessage(f"unsubscribe: {link!r} is not a valid address.")
        if not (link.startswith("https://") or link.startswith("mailto:")):
            raise InvalidMessage(
                f"unsubscribe: '{link}' must start with https:// (one-click unsubscribe) or mailto:."
            )
    return links


def _tags(value: Sequence[str]) -> tuple[str, ...]:
    tags = (value,) if isinstance(value, str) else tuple(value)
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or any(char in tag for char in "\r\n\0"):
            raise InvalidMessage(f"tags: {tag!r} is not a valid tag (a string on one line).")
    return tags
