---
title: "Mail"
---

The mail module sends email through a single service, `Mailer`, which doesn't know **how** the
emails leave: `MAIL_DRIVER` decides. In development emails end up in the log or in files you open
with a double click, in production they go out via SMTP, in tests they stay in a list.

What it does:

- text and HTML together, with the text **derived from the HTML** if you don't write it;
- recipients in `to`, `cc` (copy) and `bcc` (blind copy), `reply_to`, names with accents,
  international domains;
- attachments from memory, from files or from [Storage](storage.md), with the **right type**
  guessed from the name (`invoice.pdf` → `application/pdf`), calendar invites, images inside
  the HTML;
- sending **through the queue**, retrying only when it makes sense, or right away, in batches
  over one connection, from `async` code;
- the "Unsubscribe" button of Gmail, Outlook and Apple Mail (`List-Unsubscribe`);
- clear errors: a wrong address shows up when you create the email, not when it's sent;
- a backup server (`failover`), redirecting every email in staging, the `MailSending` and
  `MailSent` events, the `remige mail:test` command.

It uses only the Python standard library.

## Enabling it

The module is **off** until you add `MailProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, MailProvider

ENABLED_PROVIDERS = [
    MailProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `MailProvider` you can ask for `Mailer` (and `MailTemplates`, for [templates](#templates)) and
you get the `remige mail:test` command. Put
`MailProvider` **before** `AppProvider` in `ENABLED_PROVIDERS`: module providers go first, so
your provider can replace one of their services if needed. At startup it checks the `MAIL_*`
settings: a `MAIL_FROM` that isn't an address, or `MAIL_DRIVER=smtp` without `MAIL_HOST`, stop
`Application(...)` right away, not at the first email. Without `MailProvider`, a service asking
for `Mailer` stops with a message saying to add it, and in which file.

Then, in `.env`, at least the sender:

```dotenv title=".env"
MAIL_FROM="Shop <noreply@shop.com>"
```

## Sending an email

Ask for `Mailer` in the constructor and pass it a `Message` (both are imported from
`remige.modules.mail`, whereas `MailProvider` comes from `remige`):

```python title="app/mail.py"
from remige.modules.mail import Mailer, Message


class Welcome:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def send(self, email: str, name: str) -> None:
        self.mailer.send(
            Message(
                to=f"{name} <{email}>",
                subject="Welcome!",
                html=f"<p>Hi <b>{name}</b>, thanks for signing up.</p>",
            )
        )
```

The service doesn't know whether the email really leaves, ends up in the log or in a test: that
depends on the settings. In production, prefer `self.mailer.queue(...)` over `send`: the request
doesn't wait for the mail server and, if the server is down, the email isn't lost (see
[Through the queue](#through-the-queue-queue)).

| Ask for | Scope | Provider |
|---|---|---|
| `Mailer` | `app_singleton` | `MailProvider` |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">HTML and user data</span>


In `html=f"...{name}..."` the name ends up in the HTML as it is: if it comes from a user,
pass it through `html.escape(name)` (standard library) first, as in a web page, or use
[templates](#templates), which escape it on their own. Plain text and the subject don't have
this problem.

</div>
</div>

## Organizing your emails

When a project sends several emails, you don't write one class per email: group related emails
into **one class per topic, with one method per email**.

```python title="app/mail.py"
from remige.modules.mail import Mailer, Message


class AccountEmails:
    """The emails about the user's account."""

    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def welcome(self, email: str, name: str) -> None:
        self.mailer.send(Message(to=email, subject="Welcome!", text=f"Hi {name}, thanks for signing up."))

    def password_reset(self, email: str, link: str) -> None:
        self.mailer.send(Message(to=email, subject="Reset your password", text=f"Open {link} within an hour."))

    def account_deleted(self, email: str) -> None:
        self.mailer.send(Message(to=email, subject="Your account was deleted", text="Goodbye!"))
```

```python title="script.py"
from app.mail import AccountEmails
from bootstrap.app import app

emails = app.resolve(AccountEmails)
emails.welcome("ada@example.com", "Ada")
emails.password_reset("ada@example.com", "https://shop.com/reset/abc")
```

With `MAIL_DRIVER=log` (the default in development) you can run it right away without an SMTP
server:

```text
$ python script.py
2026-12-11 09:00:00,000 INFO     shop: Email (not sent, MAIL_DRIVER=log)
  From:       Shop <noreply@shop.com>
  To:         ada@example.com
  Subject:    Welcome!
  Message-ID: <...@shop.com>

Hi Ada, thanks for signing up.
```

When the project grows across several areas, split `app/mail.py` into a package with **one file
per topic**:

```text
app/
└── mail/
    ├── __init__.py
    ├── account.py      # AccountEmails: welcome, password_reset, account_deleted
    ├── orders.py       # OrderEmails: confirmed, shipped, refunded
    └── newsletter.py   # NewsletterEmails: confirm_subscription, weekly_summary
```

- `Mailer` is a single service; every email class asks for it in its constructor.
- None of these classes (`AccountEmails`, `OrderEmails`, ...) needs to be registered in a
  provider: the container builds them automatically (see
  [Service container](../under-the-hood/container.md)).

## The message

`Message` is immutable and **checks itself when you create it**: an address without `@`, a
subject with a line break or a forbidden header give `InvalidMessage` right away, with a message
saying what to fix. So the error comes out at the line of code that causes it, not in a worker
five minutes later.

<!-- test: run and compare -->
```python
from remige.modules.mail import Attachment, Message

email = Message(
    to=["Ada Lovelace <ada@example.com>", "alan@example.com"],
    cc="accounting@example.com",
    bcc="archive@example.com",
    reply_to="support@example.com",
    subject="Your March invoice",
    html="<h1>Invoice</h1><p>Hi Ada, it's in your <a href='https://shop.com/i/7'>account</a>.</p>",
    attachments=[Attachment("invoice-march.pdf", b"%PDF-1.7 ...")],
)

print(email.to)
print(email.recipients)
print(email.text)
print(email.attachments[0].mimetype)
```

```text
(Address(email='ada@example.com', name='Ada Lovelace'), Address(email='alan@example.com', name=''))
['ada@example.com', 'alan@example.com', 'accounting@example.com', 'archive@example.com']
Invoice

Hi Ada, it's in your account (https://shop.com/i/7).
application/pdf
```

In the example: the addresses become `Address` objects; `recipients` are all the recipients,
hidden ones included; the text was derived from the HTML; the attachment type from the file name.

### All the fields

| Field | What | Default |
|---|---|---|
| `to` | the recipients | required (may be empty if there's `cc` or `bcc`) |
| `subject` | the subject, on one line | required |
| `text` | the plain text | derived from `html` |
| `html` | the HTML version | none |
| `sender` | the sender | `MAIL_FROM` |
| `cc` | in copy, visible to everyone | none |
| `bcc` | in blind copy | none |
| `reply_to` | where replies go | `MAIL_REPLY_TO` |
| `attachments` | attachments and inline images (`Attachment`) | none |
| `headers` | other headers, e.g. `{"X-Campaign": "march"}` | none |
| `unsubscribe` | the unsubscribe link (`https://` and/or `mailto:`) | none |
| `tags` | your own labels, e.g. `["invoices"]` | none |
| `message_id` | the unique identifier `<...@domain>` | set by the `Mailer` |

At least one recipient is needed (in `to`, `cc` or `bcc`) and at least one of `text` and `html`.

### Recipients and sender

Every address field accepts one address, a list, a text with several comma-separated addresses,
or `Address` objects:

```python
from remige.modules.mail import Address, Message

Message(to="ada@example.com", subject="...", text="...")
Message(to="Ada Lovelace <ada@example.com>", subject="...", text="...")
Message(to="ada@example.com, alan@example.com", subject="...", text="...")
Message(to=["ada@example.com", Address("alan@example.com", "Alan Turing")], subject="...", text="...")
Message(to=(), bcc=["ada@example.com", "alan@example.com"], subject="...", text="...")  # bcc only
```

- **The name** goes before the address, with the address between `<` and `>`. Accents and other
  alphabets are fine (`Café Più <noreply@shop.com>`): in the email they're encoded as the
  standard requires.
- **A name with a comma goes in quotes**: `"Rossi, Mario" <mario@example.com>`. Without them
  the comma separates two addresses, and the error explains it.
- **International domains** (`mario@caffè.it`) are fine: when sending they become
  `mario@xn--caff-8oa.it` (punycode), the form servers understand. Accented letters **before**
  the `@` are not: very few servers accept them, and the error says so.
- **`bcc`**, the blind copy: these recipients get the email, but their address appears nowhere
  in it. With `bcc` only, `To` becomes `undisclosed-recipients:;`, as mail programs do.
- **`sender`** is the sender. If missing, `MAIL_FROM` is used, and it's worth always setting it:
  SMTP servers refuse emails without a sender, and almost all of them accept only senders from a
  verified domain.
- **`reply_to`**: when the recipient presses "Reply", the reply goes there instead of to the
  sender. Useful with a `noreply@` sender. If missing, `MAIL_REPLY_TO` is used.

### Text and HTML

An email can have plain text, HTML or both. With both, the mail program shows the one it prefers
(almost always the HTML).

**If you write only the HTML, Remige derives the text.** No standard requires it, but the text
part still pays off: it's used by notification and smartwatch previews, screen readers, text-only
mail programs, and some spam filters penalize HTML-only emails. The conversion:

<!-- test: run and compare -->
```python
from remige.modules.mail import html_to_text

print(
    html_to_text(
        """
        <style>p { color: #333 }</style>
        <h1>Order confirmed</h1>
        <p>Hi Ada, your order <b>#1042</b> is being prepared &ndash; thanks!</p>
        <ul><li>2 &times; Coffee beans</li><li>1 &times; Moka pot</li></ul>
        <p>Track it <a href="https://shop.com/orders/1042">here</a>.<br>
        Questions? <a href="mailto:help@shop.com">Write to us</a>.</p>
        <img src="cid:logo" alt="Shop">
        """
    )
)
```

```text
Order confirmed

Hi Ada, your order #1042 is being prepared – thanks!

- 2 × Coffee beans
- 1 × Moka pot

Track it here (https://shop.com/orders/1042).
Questions? Write to us (help@shop.com).

Shop
```

Paragraphs and headings become lines separated by a blank line, `<br>` breaks the line, lists
become lines with `-` (or `1.`, `2.`), links are written out in full, images leave their `alt`,
styles and scripts disappear. If you want a different text, write it yourself in `text`: yours
wins.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Email HTML isn't web page HTML</span>


Mail programs understand less HTML than browsers: Outlook for Windows, for example, uses the
Word engine. For an email that looks right everywhere: table layouts, styles written in the
`style` attribute of each element (not in `<style>`), a width around 600 pixels, no
JavaScript (it's always removed) and images with `alt`.

</div>
</div>

### Attachments

An `Attachment` has a file name and a content, from one of three sources:

```python
from remige.modules.mail import Attachment

Attachment("report.csv", csv_data)                       # 1. bytes in memory (or a text)
Attachment.from_path("export/march.xlsx")                # 2. a file on disk, read when sending
Attachment.from_storage("invoices/2026/march.pdf")       # 3. a Storage file, read when sending
Attachment.from_path("tmp/a8f3.pdf", "invoice.pdf")      # with another name for the recipient
```

`from_path` checks right away that the file exists. `from_storage` needs
[Storage](storage.md) enabled (`StorageProvider`), and reads the file only when the email is
sent.

**The file type** (`application/pdf`, `image/png`...) tells the mail program what the attachment
is. If missing, Remige derives it from the name; if the name has no extension it knows, it looks
at the first bytes (PDF, PNG, JPEG, GIF, WebP); if it still doesn't know, it uses
`application/octet-stream`, meaning "any data".

<!-- test: run and compare -->
```python
from remige.modules.mail import Attachment

for name in ["invoice.pdf", "notes.txt", "customers.csv", "invite.ics", "contract.docx",
             "budget.xlsx", "photo.HEIC", "backup.tar.gz", "no-extension"]:
    print(f"{name:<18} {Attachment(name, b'...').mimetype}")
print(f"{'scan':<18} {Attachment('scan', b'%PDF-1.7 ...').mimetype}")
```

```text
invoice.pdf        application/pdf
notes.txt          text/plain
customers.csv      text/csv
invite.ics         text/calendar
contract.docx      application/vnd.openxmlformats-officedocument.wordprocessingml.document
budget.xlsx        application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
photo.HEIC         image/heic
backup.tar.gz      application/gzip
no-extension       application/octet-stream
scan               application/pdf
```

Why it matters: with the right type Gmail, Outlook and iPhone Mail show a preview of PDFs and
images and offer "open with...". With a generic type some show just a file to download, and the
filters of some companies quarantine generic attachments. You can always choose:
`Attachment("data.bin", content, "application/x-mine")`.

#### Why a Remige table, and not just Python's `mimetypes`

Python has the `mimetypes` module, which derives the type from a file name. For attachments it
isn't enough, though, not even in the latest versions. So Remige has its own table,
`MIME_TYPES`, with the types of files people actually attach (documents, Office and
OpenDocument, archives, phone pictures, audio and video), and checks it first. The reasons:

- **The result changes with the Python version.** Each version knows more extensions than the
  previous one. Of the 57 extensions in Remige's table, Python gives the same type for:

    | Python | Same type as Remige | No type (they'd become `application/octet-stream`) |
    |---|---|---|
    | 3.12 | 32 of 57 | 20, including `.docx`, `.xlsx`, `.pptx`, `.odt`, `.epub`, `.ics`, `.yaml`, `.7z`, `.gz` |
    | 3.14 | 44 of 57 | 7: `.ics`, `.log`, `.gz`, `.bz2`, `.xz`, `.p7s`, `.p7m` |
    | 3.15 | 45 of 57 | the same 7 |

    So no, not even with Python 3.14 or 3.15 can the table go: with Python 3.12 a Word invoice
    would leave as "any data", and no version recognizes an `.ics` invite.

- **The result changes with the system.** `mimetypes.guess_type()` also reads the operating
  system's files (`/etc/mime.types` on Linux, the registry on Windows), which differ from
  machine to machine. The email prepared on your laptop could get a different type from the one
  sent by the production container, where that file is often missing. Remige doesn't read them:
  after its own table it uses only the types built into Python.

- **Some of Python's answers suit a web server, not an attachment.** For `backup.tar.gz` Python
  answers "an `application/x-tar` compressed with gzip": meant for a web server compressing on
  the fly. Attached to an email, that file *is* a gzip: `application/gzip`. Others are old
  names, like `text/xml`, `text/x-vcard` and `audio/x-wav`, instead of the ones registered
  today: `application/xml`, `text/vcard` and `audio/wav`.

The full order: **1.** `MIME_TYPES`; **2.** the types built into Python; **3.** the first bytes
of the content (PDF, PNG, JPEG, GIF, WebP: useful for files without an extension); **4.**
`application/octet-stream`. Case doesn't matter (`PHOTO.JPG`).

For an extension Remige doesn't know, add it to the table once, for example in your own
provider's `boot()`:

<!-- test: run and compare -->
```python
from remige.modules.mail import MIME_TYPES, Attachment, guess_mimetype

print(guess_mimetype("archive.tar.gz"))
print(guess_mimetype("floorplan.dwg"))
MIME_TYPES[".dwg"] = "image/vnd.dwg"  # applies to the whole application
print(Attachment("floorplan.dwg", b"...").mimetype)
```

```text
application/gzip
application/octet-stream
image/vnd.dwg
```

`guess_mimetype(name, content)` is the function `Attachment` uses: you can call it too.

Other details handled for you:

- **text files** (`.txt`, `.csv`, `.ics`...) in UTF-8 are marked `charset=utf-8`, so accents
  arrive intact. If the file uses another encoding, say so:
  `Attachment("old.csv", data, "text/csv; charset=latin-1")`;
- **calendar invites** (`.ics` with `METHOD:REQUEST`) get `method=REQUEST` in the type: without
  it, Gmail and Outlook show them as a file instead of an invite with "Yes / No / Maybe"
  buttons;
- **names with accents or spaces** (`receipt for março.pdf`) are encoded as the standard
  requires. A name with `/` or `\` is an error instead: it's a file name, not a path.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">With the queue, files go in Storage</span>


A queued email is sent by the worker, which may run on another machine or in another pod.
An `Attachment.from_path("export/march.xlsx")` may not exist there; bytes in memory
(`Attachment("a.pdf", data)`) instead go whole into the queue table. For queued emails use
`Attachment.from_storage(...)`, with a [shared Storage](storage.md#more-than-one-instance):
only the path goes in the job, and the worker reads the file when sending.

</div>
</div>

### Images inside the HTML

A logo or chart shown **inside** the text, not in the attachment list, is an *inline*
attachment: it has a name (`content_id`) and the HTML refers to it with `cid:`:

```python
from remige.modules.mail import Attachment, Message

Message(
    to="ada@example.com",
    subject="Your summary",
    html='<p><img src="cid:logo" alt="Shop" width="120"></p><p>Here is your summary...</p>',
    attachments=[Attachment.inline("logo", logo_png)],  # type derived from the bytes: image/png
)
```

Compared to an image on the internet (`<img src="https://...">`) it shows even when the mail
program blocks external images, and it doesn't tell anyone when the email was opened. It weighs
on every email, though: for large images, a link is better.

### Headers, unsubscribe and tags

**`headers`** adds your own headers:

```python
Message(..., headers={"X-Campaign": "invoices-march", "X-Priority": "1"})
```

Those Remige writes itself can't be set here, and the error says which field to use: `From`,
`To`, `Cc`, `Bcc`, `Reply-To`, `Subject`, `Message-ID`, `List-Unsubscribe` have their own field;
`Date`, `MIME-Version` and `Content-*` are written by Remige. Every email always has `Date` and a
unique `Message-ID`: emails missing them risk ending up in spam.

**`unsubscribe`** is the unsubscribe link. It becomes the `List-Unsubscribe` header, which Gmail,
Outlook and Apple Mail show as an "Unsubscribe" button next to the sender:

```python
Message(..., unsubscribe="https://shop.com/unsubscribe?t=4f0c9e")
Message(..., unsubscribe=["https://shop.com/unsubscribe?t=4f0c9e", "mailto:unsubscribe@shop.com"])
```

With an `https://` link Remige also adds `List-Unsubscribe-Post: List-Unsubscribe=One-Click`,
**one-click unsubscribe** (RFC 8058): the mail program calls your link with a `POST` request
and body `List-Unsubscribe=One-Click`, without opening the browser. So your endpoint must:

- accept `POST` (and `GET`, for people opening the link by hand) and really unsubscribe, right
  away;
- work without login or cookies: the caller is Gmail's server, not the user. That's why the
  link carries a token saying who to unsubscribe, signed with
  [`Signer`](security.md#4-signed-links-and-tokens-signer) so nobody can unsubscribe others;
- respond correctly even when called twice.

Gmail and Yahoo require it from bulk senders (see [Reaching the inbox](#reaching-the-inbox)).
Service emails (passwords, invoices) don't need it.

**`tags`** are your own labels, to recognize a kind of email in listeners, in tests and in
transports that use them (provider APIs turn them into statistics). With SMTP they don't end up
in the email: if your provider reads them from a header, put it in `headers` (for example
`X-PM-Tag` for Postmark, `X-SES-MESSAGE-TAGS` for Amazon SES, `X-Mailgun-Tag` for Mailgun).

## Templates

So far the HTML has been an f-string in the code. That's fine for a line or two, but an email
with a real layout (a header, a table of products, a footer) quickly becomes a long string to
maintain, and every value that comes from a user has to go through `html.escape`.

With **templates** the HTML lives in its own files, next to your code, and the code only says
which template to use and with which values. Remige uses
[Jinja2](https://jinja.palletsprojects.com/templates/), the template language of Flask and
Ansible.

Templates are **optional**. If you don't use them you install nothing and create no folder:
`MailTemplates` is created only when a service asks for it.

### Setting it up

**1. Install the extra.** It adds Jinja2:

```bash
pip install "remige[mail-templates]"
```

In your project's `pyproject.toml`, write the extra in the `remige` line, so every
installation (the server, the CI, a colleague's laptop) gets Jinja2 too:

```toml title="pyproject.toml"
dependencies = [
    "remige[mail-templates]>={{ remige_version }}",
]
```

**2. Turn on the mail module**, with `MailProvider` in `bootstrap/app.py` (see
[Enabling it](#enabling-it)). Templates need nothing else in the providers.

**3. Create the folder `resources/mail`** in the project folder, next to `app` and
`bootstrap`:

<!-- test: translated -->
```text
shop/
├── app/
├── bootstrap/
├── resources/
│   └── mail/
│       ├── layout.html     # what every email shares
│       ├── invoice.html    # one email
│       └── invoice.txt     # optional: its text version
└── .env
```

**4. Only if you want another folder**, set `MAIL_TEMPLATES` in `.env`:

```dotenv title=".env"
MAIL_TEMPLATES=resources/mail
```

A relative path starts from the folder you run the commands from (the project folder), as for
`MAIL_PATH`. If the application may start from elsewhere, use an absolute path:
`MAIL_TEMPLATES=/app/resources/mail`.

### Your first template

A **layout** holds what every email shares. `{% block content %}{% endblock %}` marks the
place each email fills in:

```html title="resources/mail/layout.html"
<html>
  <body style="font-family: sans-serif">
    {% block content %}{% endblock %}
    <p style="color: #888">Shop · Via Roma 1, Milano</p>
  </body>
</html>
```

The email says which layout it uses (`{% extends %}`) and what goes in the block. `{{ ... }}`
prints a value, `{% for %}` repeats a piece for each element of a list:

```html title="resources/mail/invoice.html"
{% extends "layout.html" %}
{% block content %}
<h1>Invoice {{ invoice.number }}</h1>
<p>Hi {{ customer.name }}, here is your invoice for <b>{{ invoice.total }}</b>.</p>
<ul>
  {% for line in invoice.lines %}
  <li>{{ line }}</li>
  {% endfor %}
</ul>
{% endblock %}
```

Ask for `MailTemplates` in the constructor, like the `Mailer`, and pass the values with their
names: in the template, `customer` and `invoice` are the objects you pass.

```python title="app/mail.py"
from dataclasses import dataclass

from remige.modules.mail import Mailer, MailTemplates, Message


@dataclass
class Customer:
    name: str
    email: str


@dataclass
class Invoice:
    number: str
    total: str
    lines: list[str]


class InvoiceEmails:
    def __init__(self, mailer: Mailer, templates: MailTemplates) -> None:
        self.mailer = mailer
        self.templates = templates

    def send(self, customer: Customer, invoice: Invoice) -> None:
        email = self.templates.render("invoice", customer=customer, invoice=invoice)
        self.mailer.send(Message(to=customer.email, subject=f"Invoice {invoice.number}", **email))
```

`render("invoice", ...)` reads `invoice.html` (and `invoice.txt`, if it exists), fills it with
the values and returns `{"html": "..."}`. The `**` in `Message(..., **email)` passes what it
contains as if you had written `html="..."`. The subject stays in the code: it's one line, and
often has a value in it.

```python title="script.py"
from app.mail import Customer, Invoice, InvoiceEmails
from bootstrap.app import app

emails = app.resolve(InvoiceEmails)
emails.send(
    Customer("Ada", "ada@example.com"),
    Invoice("2026-042", "€ 42.00", ["2 × Coffee beans", "1 × Moka pot"]),
)
```

```text
$ python script.py
2026-12-11 09:00:00,000 INFO     Shop: Email (not sent, MAIL_DRIVER=log)
  From:       Shop <noreply@shop.com>
  To:         ada@example.com
  Subject:    Invoice 2026-042
  HTML:       yes, 268 characters
  Message-ID: <...@shop.com>

Invoice 2026-042

Hi Ada, here is your invoice for € 42.00.

- 2 × Coffee beans
- 1 × Moka pot

Shop · Via Roma 1, Milano
```

There is no `invoice.txt`, so Remige derived the text from the HTML, as in
[Text and HTML](#text-and-html).

### Writing templates

What you'll use most often (the whole language is in
[Jinja2's guide](https://jinja.palletsprojects.com/templates/)):

| You write | What it does |
|---|---|
| `{{ name }}` | prints a value |
| `{{ invoice.total }}` | an attribute of an object, or a key of a dictionary |
| `{{ name\|title }}` | a *filter* transforms the value: `title`, `upper`, `lower`, `round`, `format`, `join`, `default`... ([all of them](https://jinja.palletsprojects.com/templates/#list-of-builtin-filters)) |
| `{% if order.express %} ... {% else %} ... {% endif %}` | shows a piece or another |
| `{% for product in order.products %} ... {% endfor %}` | repeats a piece for each element; `{{ loop.index }}` is its number, from 1 |
| `{% include "signature.txt" %}` | inserts another template |
| `{% extends "layout.html" %}` and `{% block content %} ... {% endblock %}` | uses a layout and fills its blocks |
| `{# ... #}` | a comment: it doesn't end up in the email |

The same tags work in `.html` and `.txt`. A line with only a tag (`{% for ... %}`,
`{% endif %}`) leaves no empty line, so a text template reads as you write it:

<!-- test: run and compare -->
```python
from pathlib import Path

from remige.modules.mail import MailTemplates

folder = Path("resources/mail")
folder.mkdir(parents=True)
(folder / "order.txt").write_text(
    """\
{# a comment: it doesn't end up in the email #}
Hi {{ customer.name|title }},
{% if order.express %}
your order arrives tomorrow.
{% else %}
your order arrives within 3 days.
{% endif %}

{% for product in order.products %}
{{ loop.index }}. {{ product.name }}: € {{ "%.2f"|format(product.price) }}
{% endfor %}
Total: € {{ "%.2f"|format(order.products|sum(attribute="price")) }}

{% include "signature.txt" %}
"""
)
(folder / "signature.txt").write_text("The Shop team\n")

order = {
    "express": True,
    "products": [{"name": "Coffee beans", "price": 12.5}, {"name": "Moka pot", "price": 29.9}],
}
print(MailTemplates(folder).render("order", customer={"name": "ada lovelace"}, order=order)["text"])
```

```text
Hi Ada Lovelace,
your order arrives tomorrow.

1. Coffee beans: € 12.50
2. Moka pot: € 29.90
Total: € 42.40

The Shop team
```

The values can be objects (a dataclass, a model), dictionaries, lists, numbers: `{{ a.b }}`
works with both attributes and keys. Prefer names other than `items`, `keys` and `values` for
dictionary keys: `{{ order.items }}` would find the dictionary's `items()` method first.

### What's different from plain Jinja2

The whole standard language works: every tag, filter and test of
[Jinja2's guide](https://jinja.palletsprojects.com/templates/), `{% set %}`, `{% with %}` and
`{% macro %}` (a reusable piece, like a function) included. Four things are different, on
purpose.

**1. A variable you don't pass is always an error, even inside an `if`.** With plain Jinja2,
`{% if coupon %}` on a missing variable is simply false; here it stops, because it's how a typo
is caught. For a value that is really optional, use `is defined` or the `default` filter (or
always pass it, with `None`).

**2. Your own functions are passed as values.** There is no list of custom filters to register:
to format a price the same way everywhere, pass the function to `render` and call it in the
template.

<!-- test: run and compare -->
```python
from pathlib import Path

from remige.modules.mail import MailTemplates


def money(amount: float) -> str:
    return f"€ {amount:.2f}"


folder = Path("resources/mail")
folder.mkdir(parents=True)
(folder / "receipt.txt").write_text(
    """\
{% macro row(label, amount) -%}
{{ label }}: {{ money(amount) }}
{%- endmacro %}
{{ row("Subtotal", subtotal) }}
{% if coupon is defined %}
{{ row("Coupon " ~ coupon.code, -coupon.amount) }}
{% endif %}
Note: {{ note|default("none") }}
"""
)

templates = MailTemplates(folder)
print(templates.render("receipt", money=money, subtotal=42.4)["text"])
coupon = {"code": "WELCOME", "amount": 5}
print(templates.render("receipt", money=money, subtotal=42.4, coupon=coupon, note="gift wrap")["text"])
```

```text
Subtotal: € 42.40
Note: none

Subtotal: € 42.40
Coupon WELCOME: € -5.00
Note: gift wrap
```

`is defined` hides the coupon line when there's no coupon, `default` writes `none` when there's
no note, and `money` is an ordinary Python function. The `-` in `-%}` and `{%-` removes the line
breaks next to the tag, so the macro returns one line.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Not available</span>


- **Jinja2's extensions**: no `{% break %}` and `{% continue %}` in loops (filter the list
  first, e.g. `{% for p in products if p.available %}`) and no `{% trans %}`: an unknown tag
  is an error, with its line.
- **Templates written by users**: the templates run with the power of your code (Jinja2's
  sandbox isn't on). They are files of the project, written by its developers: never let users
  write one, for example a template saved in the database and edited from an admin panel.

</div>
</div>

### The text version

Without a `.txt`, the text is derived from the HTML: for most emails it's enough. Write
`invoice.txt` next to `invoice.html` when you want to choose the words yourself, for example a
link written out on its own line:

```text title="resources/mail/invoice.txt"
Invoice {{ invoice.number }}

Hi {{ customer.name }}, here is your invoice for {{ invoice.total }}.

{% for line in invoice.lines %}
- {{ line }}
{% endfor %}

The Shop team
```

`render` then returns both, `{"html": "...", "text": "..."}`. With only `invoice.txt` (no
`.html`) the email is plain text. The `.txt` files are never escaped: they are plain text, and
a `<` stays a `<`.

### Templates in subfolders

With many emails, group them in subfolders and write the path in the name, without the
extension:

<!-- test: translated -->
```text
resources/mail/
├── layout.html
├── account/
│   ├── welcome.html          # render("account/welcome", ...)
│   └── password_reset.html   # render("account/password_reset", ...)
└── orders/
    ├── confirmed.html        # render("orders/confirmed", ...)
    └── shipped.html          # render("orders/shipped", ...)
```

`{% extends "layout.html" %}` and `{% include %}` always start from `resources/mail`, from any
subfolder. A name can't leave the folder: `render("../secret")` doesn't find anything.

### Two safe defaults

Compared with Jinja2 used on its own, `MailTemplates` changes two defaults, both to avoid
mistakes that would otherwise go unnoticed:

- **values are escaped** in `.html` files: a `<script>` in a name is shown as text, never run;
- **a missing variable is an error**, not an empty space: a typo stops the email instead of
  sending it with a hole.

<!-- test: run and compare -->
```python
from pathlib import Path

from remige.modules.mail import InvalidMessage, MailTemplates

folder = Path("resources/mail")
folder.mkdir(parents=True)
(folder / "welcome.html").write_text("<p>Hi {{ name }}, welcome!</p>")

templates = MailTemplates(folder)
print(templates.render("welcome", name="Ada <script>"))

try:
    templates.render("welcome", nmae="Ada")  # a typo in the variable's name
except InvalidMessage as error:
    print(error)
```

```text
{'html': '<p>Hi Ada &lt;script&gt;, welcome!</p>'}
Email template welcome.html: 'name' is undefined.
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">The safe filter</span>


`{{ value|safe }}` turns escaping off for that value: the HTML in it is kept as it is. Use it
only for HTML your own code built, never for something a user wrote.

</div>
</div>

### When something is wrong

Every problem raises an exception **where you call `render`**, before the email leaves: an
email is never sent half-filled.

| Problem | The message |
|---|---|
| no `.html` nor `.txt` with that name | `No email template 'welcome': neither welcome.html nor welcome.txt in resources/mail (MAIL_TEMPLATES).` |
| the name has the extension | `Template 'invoice.html': write the name without extension, e.g. 'invoice': Remige looks for both the .html and the .txt.` |
| a variable the template uses wasn't passed | `Email template invoice.html: 'invoice' is undefined.` |
| a tag not closed, or written wrong | `Email template broken.html, line 1: Unexpected end of template. ...` |
| the layout of `{% extends %}` (or an `{% include %}`) doesn't exist | `Email template framed.html: 'base.html' not found in resources/mail.` |
| Jinja2 isn't installed | `MailTemplates needs the Jinja2 package: install it with pip install "remige[mail-templates]".` |

The first five are an `InvalidMessage`, like a badly written `Message`: a bug in the template
or in the code, which retrying doesn't fix. The last one is a `ConfigError`, raised when a
service asks for `MailTemplates`.

### Queued emails

Render the template, then queue the `Message` as usual:

```python
email = self.templates.render("invoice", customer=customer, invoice=invoice)
self.mailer.queue(Message(to=customer.email, subject=f"Invoice {invoice.number}", **email))
```

The queue holds the finished email, with its HTML: the worker sends it without reading the
templates, and an error in a template stops your code right away, not the worker later.

### Testing templates

The test sends with a [`FakeMailer`](#in-tests) and reads the real templates of
`resources/mail` (pytest runs from the project folder):

```python title="tests/test_invoice_emails.py"
from app.mail import Customer, Invoice, InvoiceEmails
from remige import Application
from remige.modules.mail import FakeMailer, Mailer


def test_the_invoice_email(app: Application) -> None:
    mailer = FakeMailer()
    app.instance(Mailer, mailer)

    app.resolve(InvoiceEmails).send(
        Customer("Ada <script>", "ada@example.com"),
        Invoice("2026-042", "€ 42.00", ["2 × Coffee beans"]),
    )

    [email] = mailer.assert_sent(to="ada@example.com", subject="Invoice 2026-042")
    assert "Hi Ada &lt;script&gt;" in email.html  # escaped in the HTML
    assert "- 2 × Coffee beans" in email.text  # the text derived from the HTML
```

A test like this one also catches a missing variable or a broken tag: it's the cheapest way to
check every template.

### In production

- **The templates are code**: commit `resources/mail` to git, and deploy it with the rest. With
  the `COPY . .` of [Deployment](../getting-started/deployment.md) it's already in the image.
- **Jinja2 must be installed there too**: that's why the extra goes in `pyproject.toml`
  (step 1).
- **The path**: `resources/mail` is read from the folder the application starts in (the
  `WORKDIR` of the image). If it starts elsewhere, set an absolute `MAIL_TEMPLATES`.

## Sending: now, queued, in batches

| Function | Async | What it does |
|---|---|---|
| `Mailer(transport, *, sender=None, reply_to=None, to_override=None, queue=None, app=None)` | — | the service: `MailProvider` creates it from the `MAIL_*` settings; you create one only for a transport of yours ([details](#a-transport-for-provider-x-step-by-step)). `app` is for events, the queue and Storage attachments |
| `send(message)` | `send_async` | sends now and waits for the server; returns the email sent, or `None` if a listener stopped it. `send_async` sends in a thread, without blocking the event loop, and awaits `async` listeners |
| `queue(message, *, delay=0, queue=None)` | `queue_async` | puts it in the queue (needs `QueueProvider`): the worker sends it, with up to 3 tries. Returns the email with its `message_id`. `delay` in seconds or `timedelta`; `queue` instead of `MAIL_QUEUE` |
| `send_many(messages)` | — | sends several emails now, over one connection; returns those sent |
| `prepare(message, *, override=True)` | — | the email as the transport would receive it: default sender and `reply_to`, `message_id`, and `MAIL_TO_OVERRIDE` (not with `override=False`). It doesn't read attachments from files and Storage |
| `Message(to, subject, text=None, html=None, sender=None, cc=(), bcc=(), reply_to=(), attachments=(), headers={}, unsubscribe=(), tags=(), message_id=None)` | — | an email, checked right away: a mistake raises `InvalidMessage` here, not when sending ([the fields](#all-the-fields)) |
| `Message.to_email(default_sender=None, *, include_bcc=False)` | — | the email in MIME format (`email.message.EmailMessage`), for a transport that sends the raw email; `Bcc` only with `include_bcc=True` |
| `Address(email, name="")` | — | an address with an optional name, checked right away; `Message` also accepts strings, so you rarely need it |
| `Address.parse(value)` | — | a single address from a string (`"Ada <ada@example.com>"`) or an `Address`; `InvalidMessage` if it isn't exactly one |
| `parse_addresses(value, field)` | — | the addresses in `value` (a string, also with commas, an `Address`, a list, or `None`) as a tuple of `Address`; `field` is the name in error messages |
| `Attachment(filename, content=None, mimetype=None, path=None, storage_path=None, content_id=None)` | — | an attachment from memory: `Attachment("report.csv", data)`. Exactly one source among `content`, `path` and `storage_path`; the type, if missing, is guessed from the name |
| `Attachment.from_path(path, filename=None, mimetype=None, *, content_id=None)` | — | a file on disk, read when sending; `InvalidMessage` right away if it doesn't exist |
| `Attachment.from_storage(path, filename=None, mimetype=None, *, content_id=None)` | — | a file in the [Storage](storage.md), read when sending: the right one for queued emails |
| `Attachment.inline(content_id, content, mimetype=None, filename=None)` | — | an image inside the HTML, shown with `<img src="cid:...">` |
| `guess_mimetype(filename, content=None)` | — | the MIME type from the name (first `MIME_TYPES`, then Python's), otherwise from the first bytes of `content`, otherwise `application/octet-stream` |
| `html_to_text(html)` | — | the readable text of an HTML: without tags, with links written out in full (it gives `text` when you write only `html`) |
| `MailTemplates(folder)` | — | the email templates of `folder` (Jinja2, `pip install "remige[mail-templates]"`); `MailProvider` creates it from `MAIL_TEMPLATES`: ask for it in the constructor ([templates](#templates)) |
| `MailTemplates.render(name, /, **context)` | — | `name.html` and/or `name.txt` with the variables of `context`, as `{"html": ..., "text": ...}` for `Message(..., **rendered)`; `InvalidMessage` for a missing template or variable |
| `MailSending.cancel()` | — | in a `MailSending` listener: the email doesn't leave, and `send` returns `None` |
| `LogTransport(log=None)` | — | writes the email to the log instead of sending it (`MAIL_DRIVER=log`) |
| `FileTransport(directory)` | — | saves each email to a `.eml` file in `directory` (`MAIL_DRIVER=file`) |
| `SmtpTransport(host, port=587, username=None, password=None, starttls=True, use_ssl=False, timeout=10.0, insecure_login=False, name="smtp", keepalive=0, max_per_connection=100)` | — | sends via SMTP (`MAIL_DRIVER=smtp`); after `max_per_connection` emails it reopens the connection |
| `smtp_from_config(config, prefix="MAIL_", name="smtp")` | — | an `SmtpTransport` from the `MAIL_HOST`, `MAIL_PORT`... settings, or from another prefix (e.g. `MAIL_BACKUP_`) |
| `FailoverTransport(transports)` | — | tries the transports in order (at least two) until one succeeds (`MAIL_DRIVER=failover`) |
| `Transport.send(message)` | — | the method to write in a transport of yours: delivers the ready email; returns the refused recipients, or `None` |
| `Transport.describe()` | — | the transport in one line, for `remige mail:test` and error messages (default: the class name) |
| `Transport.session()` | — | a context manager for several emails in a row (`send_many`): by default it calls `send` for each one; SMTP uses one connection |
| `Transport.close()` | — | frees the resources (e.g. a connection kept open); `Mailer.close()` calls it. By default it does nothing |
| `FakeMailer(*, sender=None, reply_to=None, to_override=None)` | — | for tests: a `Mailer` that sends nothing and keeps the emails, prepared, in `sent` and `queued` (`QueuedMail`: `message`, `delay`, `queue`); the async methods too |
| `FakeMailer.sent_to(address)` | — | the emails sent to `address` (in `to`, `cc` or `bcc`) |
| `FakeMailer.assert_sent(*, to=None, subject=None, where=None, times=None)` | — | checks that at least one matching email was sent (exactly `times`, if given) and returns them |
| `FakeMailer.assert_queued(*, to=None, subject=None, where=None, times=None)` | — | the same, for queued emails |
| `FakeMailer.assert_nothing_sent()` | — | checks that no email was sent |
| `FakeMailer.assert_nothing_queued()` | — | checks that no email was queued |

Before sending, the `Mailer` **prepares** the email: it sets the default sender and `reply_to`
if missing, assigns a unique `message_id` (with the sender's domain, `<4f0c...@shop.com>`),
applies `MAIL_TO_OVERRIDE` and reads attachments from files and Storage. The email it returns is
the prepared one: you can store its `message_id`, for example, to link a reply or a complaint
to the email that caused it.

### Through the queue: `queue`

```python
self.mailer.queue(Message(to=customer.email, subject="Invoice", html=html,
                          attachments=[Attachment.from_storage(pdf_path)]))
```

It needs the [Queues and jobs](queues.md) module (`QueueProvider`): without it, `queue()` stops
and says to add it. The email becomes a `SendMail` job and `remige queue:work` sends it. In
return:

- **the request doesn't wait**: sending an email via SMTP takes from a few hundred milliseconds
  to a few seconds, and if the server doesn't answer the user would wait for the timeout;
- **a server down doesn't lose the email**: the worker retries up to 3 times, after 1, 5 and
  15 minutes;
- **a permanent error isn't retried**: a non-existent address, a sender not allowed or a missing
  attachment give the same error every time. The email goes straight to the failed jobs
  (`remige queue:failed`), with no more attempts (see [Errors](#errors));
- **inside a transaction it leaves after the commit**: the "order confirmed" email doesn't leave
  if the order is then rolled back;
- **the `message_id` is decided right away** and stays the same across attempts.

`delay` sends it later (`queue(email, delay=timedelta(hours=1))`); `MAIL_QUEUE` chooses the queue
(e.g. `mail`, with its own worker: `remige queue:work --queue mail`). With `QUEUE_DRIVER=sync`,
in development, the job runs right away, but still goes through JSON as in production: data that
can't be queued fails there too.

<!-- test: run and compare -->
```python title="example.py"
from remige import Application, Config, MailProvider, QueueProvider
from remige.modules.mail import Mailer, Message, Transport


class Print(Transport):
    """A transport for the example: prints instead of sending."""

    def send(self, message: Message) -> None:
        print(f"sent: {message.subject} → {', '.join(message.recipients)}")


config = Config({"MAIL_FROM": "noreply@shop.com", "QUEUE_DRIVER": "sync"})
app = Application(providers=[MailProvider, QueueProvider], config=config)
app.instance(Mailer, Mailer(Print(), sender="noreply@shop.com", app=app))

queued = app.resolve(Mailer).queue(Message(to="ada@example.com", subject="Welcome!", text="Hi"))
print(queued.message_id.endswith("@shop.com>"))
```

```text
sent: Welcome! → ada@example.com
True
```

### In batches: `send_many`

```python
self.mailer.send_many([Message(to=c.email, subject="What's new in March", html=html) for c in customers])
```

With SMTP it uses **one connection**: for 200 emails, one connection and one TLS handshake
instead of 200. If an email fails, the earlier ones have already left: the `MailError` says how
many (`... (37 of 200 sent before the error)`). For
hundreds of emails in production, one `queue()` each is better: every email gets its own
attempts.

### From async code

```python
async def confirm(self, order: Order) -> None:
    await self.mailer.send_async(Message(to=order.email, subject="Order confirmed", html=...))
```

`send_async` sends in a thread, without blocking the event loop: other requests go on while it
waits for the mail server. `async` event listeners are awaited. With `send` from an `async`
FastAPI endpoint, instead, the whole application would stand still for the send.

## Errors

Two exceptions, for two different moments:

| Exception | When | Examples |
|---|---|---|
| `InvalidMessage` | you create a wrong email, or an attachment can no longer be found | `'ada' is not an email address: the @ or one of the two parts is missing.`, `The subject cannot contain line breaks: ...` |
| `MailError` | sending fails | the server doesn't answer, refuses the credentials, the sender or all recipients |

`MailError` has `temporary`, which says whether retrying later may work:

| Situation | `temporary` | Message (example) |
|---|---|---|
| server unreachable, timeout, connection closed | `True` | `smtp (smtp.example.com:587): no reply within 10 s.` |
| the server answers `4xx` (busy, too many emails) | `True` | `smtp (...): the server replied 451 try again later.` |
| wrong credentials | `False` | `smtp (...): username and password refused (535 ...). Check MAIL_USERNAME and MAIL_PASSWORD.` |
| sender not allowed | `False` | `smtp (...): sender noreply@shop.com refused (553 ...). ... check MAIL_FROM.` |
| all recipients refused with `5xx` | `False` | `smtp (...): all 2 recipients were refused (550 5.1.1 <recipient>: Recipient address rejected). The addresses are in MailError.refused.` |
| invalid TLS certificate, wrong port and encryption | `False` | `smtp (...): TLS error (...). Port 465: MAIL_SSL=true; port 587: ...` |

The messages name the setting to check.

The `MailError` message never contains the recipients' addresses, because it ends up in the log
(written by the worker, the `remige` command, or your code): they are personal data. The
server's reply stays, with its code and reason, but every address you were sending to becomes
`<recipient>`. Your sender and the server's name stay: you need them to
understand the error. `smtplib`'s exception isn't chained to it (`raise ... from None`): it has
the addresses (`SMTPRecipientsRefused: {'ada@example.com': ...}`), and a traceback would print it
in the log and in the failed jobs. If the server refuses all recipients, the addresses are in
`refused` (empty for the other errors):

```python
try:
    self.mailer.send(email)
except MailError as error:
    for address in error.refused:
        ...  # for example: mark the address as invalid
```

With `queue()` the `temporary=True` ones are retried, the others aren't. With `send()` you
decide:

```python
from remige.modules.mail import MailError

try:
    self.mailer.send(email)
except MailError as error:
    if error.temporary:
        ...  # retry later, or queue it
    else:
        ...  # alert: something needs fixing
```

If the server refuses **some** recipients and accepts the others, the email leaves and `send()`
raises nothing: how many end up in an `ERROR` line of the log, and the addresses in the
[`MailSent`](#events-mailsending-and-mailsent) event (`refused`).

### In the log

The mailer writes to the [log](logging.md), in the `remige.mail` logger, one line
`Email "<subject>": <status>`:

```text
INFO     remige.mail: Email "Confirm your subscription": sent with smtp (smtp.example.com:587) in 120 ms, 1 recipient
INFO     remige.mail: Email "Confirm your subscription": saved to storage/mail/20261215-103000-123456-confirm-your-subscription.eml (MAIL_DRIVER=file, not sent)
INFO     remige.mail: Email "Offers": stopped by a MailSending listener, not sent
WARNING  remige.mail: Email "Invoice": sending with smtp (smtp.example.com:587) failed, trying the next one: timeout
ERROR    remige.mail: Email "Invoice": 1 recipient refused by the server (the addresses are in MailSent.refused)
```

| Line | Level |
|---|---|
| sent with SMTP | `INFO` |
| saved to a file (`MAIL_DRIVER=file`), stopped by a listener | `INFO` |
| a [failover](#failover-a-backup-server) server fails, the next one is tried | `WARNING`: if the next one succeeds, the email leaves; if none does, `MailError` comes (below) |
| some recipients refused | `ERROR`: for them the email doesn't leave |

"Sent" and "refused" say how many recipients, not who: addresses are personal data, and logs
are kept for a long time and often end up in external services. To find an email, the subject
and the time are enough; who was refused is told by the `MailSent` event.

With [`LOG_FORMAT=json`](logging.md#the-format-text-or-json) every line also carries its
fields: `event.name` (`remige.mail.sent`, `remige.mail.refused`, ...), the subject, the
transport, the duration in milliseconds, how many recipients. "Today's emails slower than 5
seconds" becomes a filter on `remige.mail.duration_ms`. All the fields are in the
[log's table](logging.md#remiges-fields).

**An email that doesn't leave has no line from the mailer:** there is `MailError`, and whoever
receives it writes it to the log, once.

- In the queue: the worker, `Job SendMail "Invoice": failed ...` (`WARNING` if it retries,
  `ERROR` at the last attempt, with the traceback).
- With `send()` in a web request, if you don't handle it: the web server (uvicorn), with the
  500 response.
- If you handle it with `except MailError`: you, if you need to, with `log.exception(...)`.

If the mailer wrote it too, you would see every error twice.

## Transports: `MAIL_DRIVER`

The transport is what delivers the email. The application code doesn't change: `MAIL_DRIVER`
does.

| `MAIL_DRIVER` | Transport | When |
|---|---|---|
| `log` (default) | `LogTransport`: writes the email to the log, doesn't send it | development |
| `file` | `FileTransport`: saves each email in an `.eml` file | development, to see the HTML |
| `smtp` | `SmtpTransport`: sends via SMTP | production |
| `failover` | `FailoverTransport`: several transports in order | production, with a backup server |

### `log`

Sends nothing: it logs who, what and which attachments, then the text, in the application log
([always on](logging.md#always-on)):

```text
INFO     shop: Email (not sent, MAIL_DRIVER=log)
  From:       Shop <noreply@shop.com>
  To:         Ada Lovelace <ada@example.com>
  Subject:    Your March invoice
  Attachment: invoice-march.pdf (application/pdf, 48 KB)
  HTML:       yes, 1840 characters
  Message-ID: <4f0c9e2b8a1d4c7e9f3a6b5d2c1e0f9a@shop.com>

Hi Ada, it's in your account (https://shop.com/i/7).
```

### `file`

Saves each email in an `.eml` file in `MAIL_PATH` (default `storage/mail`), with a name starting
with date and time: `20261212-093015-120394-your-march-invoice.eml`. An `.eml` opens with a
double click in Thunderbird, Outlook or Apple Mail, and shows the **real** email: HTML, images,
attachments. The file also contains `Bcc`, which isn't in the sent email, so you can check the
hidden recipients too.

```dotenv title=".env"
MAIL_DRIVER=file
MAIL_PATH=storage/mail
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">A fake mail server for development</span>


To see emails in a web page, as the recipient would, use
[Mailpit](https://mailpit.axllent.org/): a small SMTP server that delivers nothing and shows
everything it receives. `docker run -p 1025:1025 -p 8025:8025 axllent/mailpit`, then
`MAIL_DRIVER=smtp`, `MAIL_HOST=localhost`, `MAIL_PORT=1025`, `MAIL_STARTTLS=false`, and open
`http://localhost:8025`. Remige uses it in its integration tests.

</div>
</div>

### `smtp`

SMTP is the standard protocol for sending email: every provider offers it (Amazon SES, Postmark,
Mailgun, Brevo, SendGrid, Gmail and Google Workspace, Microsoft 365...) as do company mail
servers.

```dotenv title=".env"
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_PORT=587
MAIL_USERNAME=noreply@shop.com
MAIL_PASSWORD=...
MAIL_FROM="Shop <noreply@shop.com>"
```

| Setting | Default | What it does |
|---|---|---|
| `MAIL_HOST` | required | the SMTP server |
| `MAIL_PORT` | `587` | the port: `587` with STARTTLS, `465` with `MAIL_SSL=true` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | none | the credentials; without a user there's no login |
| `MAIL_STARTTLS` | `true` | opens the connection and then encrypts it (port 587) |
| `MAIL_SSL` | `false` | connection encrypted from the start (port 465) |
| `MAIL_TIMEOUT` | `10` | seconds to wait for the server, before `MailError` |
| `MAIL_KEEPALIVE` | `0` | seconds to keep the connection open after a send, to reuse it (see below) |
| `MAIL_INSECURE_LOGIN` | `false` | see below |

**587 or 465?** They're two ways of encrypting the same thing: on 587 the connection starts in
clear text and becomes encrypted with the STARTTLS command before any data; on 465 it's
encrypted from the first byte. Both are fine: use the one your provider gives. Port **25**
instead is the port between mail servers: many clouds block it outbound (Google Cloud always,
AWS and Azure usually), and an application doesn't need it.

The server certificate is always verified: `MAIL_HOST` must be the name written in the
certificate (`smtp.example.com`, not its IP address).

#### What a connection costs

Sending an email via SMTP is a small conversation with the server: the TCP connection, the
greeting (`EHLO`), `STARTTLS` with the TLS handshake, the greeting again, the login, then
sender, recipients, content and `QUIT`. That's about ten exchanges: with a provider 20-30 ms
away, 200-400 ms before the email is even transmitted, plus the encryption work on both sides.
Once connected, the email itself takes only a few exchanges.

How many connections Remige opens:

| How you send | Connections |
|---|---|
| `send(email)` | one, opened for that email and closed right after |
| `send_many([...])`, e.g. 5 emails | **a single one** for all 5: it stays open until the last one has left, then closes |
| `queue(email)` | one per email: each `SendMail` job is a send of its own |
| `send_many` with `MAIL_DRIVER=failover` | one per server: if the first one fails, the following emails stay on the backup |
| any send, with `MAIL_KEEPALIVE=30` | one, reused as long as emails arrive less than 30 seconds apart |

Why the connection doesn't stay open all the time: servers close idle ones (after a few
minutes, sometimes seconds), limit how many each client may keep open, and a dropped connection
is only discovered at the next send. For a few emails a minute the cost of reconnecting is
negligible; for a group of emails to send together there's `send_many`.

#### Reusing the connection: `MAIL_KEEPALIVE`

The middle ground: keep the connection open **briefly** after a send, and reuse it if another
email arrives in the meantime.

```dotenv title="the worker's .env"
MAIL_KEEPALIVE=30
```

Where it helps most: **in the queue worker**. Each `queue(email)` is a job, and the worker runs
them one after the other: 50 queued emails, with `MAIL_KEEPALIVE=30`, go out over one
connection instead of 50. In the web application it matters less (emails leave rarely, and
almost always through the queue); the default is `0`, meaning off: every send gets its own
connection, as before.

How it works, step by step:

1. after a send the connection stays open, and a countdown of `MAIL_KEEPALIVE` seconds starts;
2. if another email arrives before the end, Remige sends `NOOP` ("are you still there?", a
   single exchange) and, if the server answers, sends over the same connection. The countdown
   restarts;
3. if the server closed it in the meantime, the `NOOP` gets no answer: Remige opens a new one
   and sends there. **No email is sent twice**, because the check happens before anything is
   sent;
4. if no email arrives within `MAIL_KEEPALIVE` seconds, the connection closes (with `QUIT`, as
   it should);
5. after 100 emails the connection is reopened anyway: some servers limit how many emails can
   be sent over one connection;
6. after an error (a refused recipient, a busy server) the connection closes and the next email
   opens a new one: after an error the state of the conversation isn't safe;
7. when a `remige` command ends (`queue:work` too, when it stops for a deploy or a Ctrl+C) the
   connection closes with `QUIT`, together with the other services
   ([`app.shutdown()`](console.md#running-it-with-remige)). In a process of your own,
   call `app.shutdown()` at the end. The countdown never keeps the process alive.

Other details: two threads sending together (with `send_async`) queue up on the same
connection, because `smtplib` can't handle two sends at once; a child process never uses the
connection opened by its parent. How long to keep it: less than the time after which your
server closes idle connections. 30 seconds is fine almost everywhere; beyond 60 the gain is
small and the connection mostly risks being closed by the server. With failover it's per
server: `MAIL_BACKUP_KEEPALIVE`.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">No clear-text passwords</span>


With a user, the connection must be encrypted (STARTTLS or SSL): login without encryption is
**refused** at startup, because the password would travel in clear text over the network.
Only for a local development mail server that requires it, set `MAIL_INSECURE_LOGIN=true`.

</div>
</div>

### `failover`: a backup server

With `MAIL_DRIVER=failover` the `Mailer` tries the transports of `MAIL_FAILOVER` in order: if the
first fails, the second, and so on. `smtp` is the `MAIL_HOST` server; any other name is another
SMTP server, with its own settings carrying the name in the middle:

```dotenv title=".env"
MAIL_DRIVER=failover
MAIL_FAILOVER=smtp,backup,log

# the first: Amazon SES
MAIL_HOST=email-smtp.eu-west-1.amazonaws.com
MAIL_USERNAME=...
MAIL_PASSWORD=...

# the backup: another provider
MAIL_BACKUP_HOST=smtp.postmarkapp.com
MAIL_BACKUP_USERNAME=...
MAIL_BACKUP_PASSWORD=...
```

`MAIL_BACKUP_PORT`, `MAIL_BACKUP_STARTTLS`, `MAIL_BACKUP_SSL`, `MAIL_BACKUP_TIMEOUT`,
`MAIL_BACKUP_KEEPALIVE` and `MAIL_BACKUP_INSECURE_LOGIN` work like the ones without the name. `log` or `file` at the end of
the list don't send, but keep a record of the content if every server is down. An error in the
message (`InvalidMessage`) doesn't move on to the next one, since it would be the same; if none
succeeds, `MailError` reports the errors of all of them, each with the name of its server:

```text
No transport sent the email. smtp (email-smtp.eu-west-1.amazonaws.com:587): no reply within 10 s.; backup (smtp.postmarkapp.com:587): the server replied 421 try again later.
```

With `send_many`, if the first server fails, the following emails go straight to the backup,
over a single connection.

### In staging: `MAIL_TO_OVERRIDE`

In a test environment with a copy of real data, an email sent by mistake would reach a real
customer. With `MAIL_TO_OVERRIDE` **every** email goes only to the given addresses:

```dotenv title=".env"
MAIL_TO_OVERRIDE=qa@shop.com, dev@shop.com
```

`to`, `cc` and `bcc` are replaced; the original recipients stay visible in the
`X-Remige-Original-To` and `X-Remige-Original-Cc` headers, to check who it would have gone to.
It also applies to queued emails: the override happens when the worker sends.

## Events: `MailSending` and `MailSent`

With the [Events](events.md) module enabled (`EventsProvider`) the `Mailer` fires two events:

- **`MailSending`**, before sending: a listener can **change** the email
  (`event.message = replace(event.message, ...)`) or **stop** it (`event.cancel()`, and
  `send()` returns `None`);
- **`MailSent`**, after: `event.message` is the email sent, `event.refused` the recipients the
  server refused while accepting the others.

Typical uses: adding `[STAGING]` to the subject outside production, blocking emails to addresses
that asked not to receive any more, recording every send in the database.

<!-- test: run and compare -->
```python title="example.py"
from dataclasses import replace

from remige import Application, Config, EventsProvider, MailProvider, ServiceProvider
from remige.modules.mail import Mailer, MailSending, MailSent, Message, Transport

BLOCKED = {"dont-write-me@example.com"}


class Print(Transport):
    def send(self, message: Message) -> None:
        print(f"sent: {message.subject}")


class StagingPrefix:
    def handle(self, event: MailSending) -> None:
        event.message = replace(event.message, subject=f"[STAGING] {event.message.subject}")


class Block:
    def handle(self, event: MailSending) -> None:
        if set(event.message.recipients) & BLOCKED:
            event.cancel()


class Record:
    def handle(self, event: MailSent) -> None:
        print(f"recorded: {event.message.message_id is not None}, refused: {list(event.refused)}")


class AppMailProvider(ServiceProvider):
    listen = {MailSending: [Block, StagingPrefix], MailSent: [Record]}


# log lines without the date, so the output below is always the same
config = Config({"LOG_FORMAT": "%(levelname)-8s %(name)s: %(message)s"})
app = Application(providers=[EventsProvider, MailProvider, AppMailProvider], config=config)
app.instance(Mailer, Mailer(Print(), sender="noreply@shop.com", app=app))

mailer = app.resolve(Mailer)
mailer.send(Message(to="ada@example.com", subject="Welcome!", text="Hi"))
print(mailer.send(Message(to="dont-write-me@example.com", subject="Offers", text="...")))
```

```text
sent: [STAGING] Welcome!
recorded: True, refused: []
INFO     remige.mail: Email "Offers": stopped by a MailSending listener, not sent
None
```

The blocked email leaves a line in the log, and `send` returns `None`.

Listeners go in a provider's `listen` dictionary, like any event. Changing or stopping the email
works with listeners run right away: a `queued` one gets a copy, too late. With `send_async`,
`async` listeners are awaited.

## Checking delivery: `remige mail:test`

After configuring SMTP, or after a deploy, the first check:

```text
$ remige mail:test you@example.com
Sending to you@example.com with smtp (smtp.example.com:587)...
2026-12-15 10:30:00,412 INFO     remige.mail: Email "Test email from Shop": sent with smtp (smtp.example.com:587) in 230 ms, 1 recipient
Sent. If it does not arrive, check the spam folder too.
Message-ID: <4f0c9e2b8a1d4c7e9f3a6b5d2c1e0f9a@shop.com>
```

It sends **right away**, without the queue, an email with the application name, the environment
and the transport used. `--subject` changes the subject. With `MAIL_DRIVER=log` or `file` it
says so ("it did not really leave"), and with `MAIL_TO_OVERRIDE` it says
where it went. If sending fails it writes the `MailError` to the
log (`Command mail:test failed: smtp (...): username and password refused...`) and exits with
code `1`.

For continuous checking, the SMTP server can join the [Health](health.md#mail) checks with
`HEALTH_MAIL=true`.

## In tests

`FakeMailer` keeps emails instead of sending them. Put it in place of `Mailer` and check what
was sent:

<!-- test: run -->
```python title="example.py"
from remige import Application, Config, MailProvider
from remige.modules.mail import Attachment, FakeMailer, Mailer, Message


class SignUp:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def register(self, email: str, name: str) -> None:
        self.mailer.send(
            Message(
                to=f"{name} <{email}>",
                subject="Welcome!",
                html=f"<p>Hi {name}!</p>",
                attachments=[Attachment("guide.pdf", b"%PDF-1.7")],
            )
        )
        self.mailer.queue(Message(to=email, subject="How's it going?", text="..."), delay=86400)


def test_sign_up() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = FakeMailer(sender="noreply@shop.com")
    app.instance(Mailer, mailer)

    app.resolve(SignUp).register("ada@example.com", "Ada")

    [welcome] = mailer.assert_sent(to="ada@example.com", subject="Welcome!")
    assert welcome.text == "Hi Ada!"  # derived from the HTML, as in a real send
    assert [a.filename for a in welcome.attachments] == ["guide.pdf"]
    mailer.assert_queued(subject="How's it going?", times=1)
    assert mailer.queued[0].delay == 86400


test_sign_up()
```

The emails are in `sent` and `queued` (`QueuedMail`: `message`, `delay`, `queue`); the
assertions are in [the table of functions](#sending-now-queued-in-batches).

`FakeMailer` emails are **prepared** like real ones (default sender, `message_id`, text from the
HTML), so the test sees what the recipient would see; attachments from files and Storage aren't
read. When a check fails, the message lists the emails there are:
`Expected an email sent to bob@example.com with subject 'Hi': found none. There are: 'Welcome!' to ada@example.com.`
See also [Testing an application](../getting-started/testing.md).

## Provider HTTP APIs

Remige sends via **SMTP**, which every provider offers. Many sending services (Amazon SES,
Postmark, Mailgun, SendGrid, Resend, Brevo) also have an **HTTP API**: instead of speaking SMTP
with their server, the application sends an HTTPS request with the email as JSON:

```text
POST https://api.provider-x.com/v1/email
Authorization: Bearer <key>
Content-Type: application/json

{"from": "noreply@shop.com", "to": ["ada@example.com"], "subject": "Welcome!", "html": "<p>Hi</p>"}
```

**What they add over SMTP:**

- **speed**: one HTTPS request instead of the SMTP conversation (greeting, encryption, login,
  sender, recipients, data): it matters with many emails;
- **the provider's features**: tags and statistics, templates stored on their side, scheduled
  sending, open and click tracking, webhooks telling the application when an email bounces or
  is reported as spam;
- **goes wherever HTTPS goes**: some company networks and some hosting close SMTP ports.

**What they cost:**

- **every provider has its own API**: a Postmark transport doesn't work with SES. Changing
  provider means changing code, with SMTP just the `.env`;
- **you need their client**, or hand-written HTTP requests, and to follow their changes;
- the same basic features: SMTP delivers the same emails, with the same attachments, and
  almost every provider reads tags and options from SMTP headers too.

That's why Remige ships no HTTP transports: `smtp` works with all of them, and whoever wants
their provider's API writes their own transport. A few dozen lines are enough.

### A transport for provider X, step by step

**1. Read the provider's API documentation** and find: the address for sending, how it
authenticates (usually a key in a header), the JSON fields, how attachments are sent (usually in
base64), the error codes.

**2. Write the transport**: a class with a `send(message)` method. It receives a **ready**
`Message`: sender set, text derived from the HTML, `message_id` assigned, attachments already
read into `attachment.content`. Here's the imaginary API of "provider X":

```python title="app/mail/provider_x.py"
import base64
import json
import urllib.error
import urllib.request

from remige.modules.mail import MailError, Message, Transport


class ProviderXTransport(Transport):
    """Sends with provider X's HTTP API."""

    def __init__(self, api_key: str, endpoint: str = "https://api.provider-x.com/v1/email") -> None:
        self.api_key = api_key
        self.endpoint = endpoint

    def payload(self, message: Message) -> dict[str, object]:
        """The Message in the API's fields."""
        return {
            "from": str(message.sender),
            "to": [str(a) for a in message.to],
            "cc": [str(a) for a in message.cc],
            "bcc": [str(a) for a in message.bcc],
            "reply_to": [str(a) for a in message.reply_to],
            "subject": message.subject,
            "text": message.text,
            "html": message.html,
            "headers": {"Message-ID": message.message_id, **message.headers},
            "tags": list(message.tags),
            "attachments": [
                {
                    "filename": a.filename,
                    "content_type": a.mimetype,
                    "content": base64.b64encode(a.content or b"").decode("ascii"),
                    "content_id": a.content_id,  # None for regular attachments
                }
                for a in message.attachments
            ],
        }

    def send(self, message: Message) -> None:
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(self.payload(message)).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10):
                pass
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:300]
            # 429 (too many requests) and 5xx (their error): retrying makes sense; 4xx: wrong data
            retry = error.code == 429 or error.code >= 500
            raise MailError(f"provider X: {error.code} {detail}", temporary=retry) from error
        except OSError as error:  # network, DNS, timeout
            raise MailError(f"provider X unreachable: {error}", temporary=True) from error

    def describe(self) -> str:
        return "provider X (HTTP API)"
```

**3. Errors**: turn the provider's errors into `MailError`, with `temporary=True` only when
retrying may work. That's what decides whether a queued email is retried (see
[Errors](#errors)). `describe()` is the name shown by `remige mail:test` and in error messages.

**4. Register it** with your own provider, **after** `MailProvider`: the `Mailer` registered
last wins. `Mailer(...)` takes the transport and the same settings as the built-in one:

```python title="providers/mail_provider.py"
from app.mail.provider_x import ProviderXTransport
from remige import Application, Config, ServiceProvider
from remige.modules.mail import Address, Mailer, parse_addresses


def provider_x_mailer(config: Config, app: Application) -> Mailer:
    return Mailer(
        ProviderXTransport(api_key=config.require("PROVIDER_X_API_KEY")),
        sender=Address.parse(config.require("MAIL_FROM")),
        reply_to=parse_addresses(config.get("MAIL_REPLY_TO"), "MAIL_REPLY_TO"),
        to_override=parse_addresses(config.get("MAIL_TO_OVERRIDE"), "MAIL_TO_OVERRIDE"),
        app=app,  # for events, the queue and Storage attachments
    )


class ProviderXMailProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Mailer, provider_x_mailer)
```

```python title="bootstrap/app.py"
ENABLED_PROVIDERS = [
    MailProvider,          # the module: commands, settings, and the Mailer replaced below
    QueueProvider,
    ProviderXMailProvider,
    AppProvider,
]
```

Everything else works the same: `queue()`, events, `FakeMailer` in tests, `remige mail:test`.
To keep SMTP as a backup, a failover:
`FailoverTransport([ProviderXTransport(...), smtp_from_config(config)])`.

**5. Test it without sending**: the part that matters is translating the `Message` into the
API's fields, and it can be checked without a network:

<!-- test: run and compare -->
```python title="example.py"
import base64
import json

from remige.modules.mail import Attachment, Mailer, Message, Transport


class ProviderXTransport(Transport):  # as above, only payload() for the example
    def payload(self, message: Message) -> dict[str, object]:
        return {
            "from": str(message.sender),
            "to": [str(a) for a in message.to],
            "subject": message.subject,
            "text": message.text,
            "attachments": [
                {"filename": a.filename, "content_type": a.mimetype,
                 "content": base64.b64encode(a.content or b"").decode("ascii")}
                for a in message.attachments
            ],
        }

    def send(self, message: Message) -> None:
        raise NotImplementedError


ready = Mailer(ProviderXTransport(), sender="Shop <noreply@shop.com>").prepare(
    Message(to="Ada <ada@example.com>", subject="Invoice", html="<p>Here it is</p>",
            attachments=[Attachment("i.pdf", b"%PDF")])
)
print(json.dumps(ProviderXTransport().payload(ready), indent=2, ensure_ascii=False))
```

```text
{
  "from": "Shop <noreply@shop.com>",
  "to": [
    "Ada <ada@example.com>"
  ],
  "subject": "Invoice",
  "text": "Here it is",
  "attachments": [
    {
      "filename": "i.pdf",
      "content_type": "application/pdf",
      "content": "JVBERg=="
    }
  ]
}
```

`mailer.prepare(email)` returns the email as the transport would receive it (sender,
`message_id`, text), except attachments from files and Storage, which only a real send reads.

**6. A real try**, with the provider's test key (almost all have one that doesn't really
deliver): `remige mail:test you@example.com`.

## Reaching the inbox

An email sent isn't an email received: Gmail, Outlook and the others decide whether to put it in
the inbox, in spam or to refuse it. Almost all of it is decided outside the code, in the DNS of
the sender's domain and in the provider's dashboard:

- **SPF**: a DNS record listing the servers allowed to send for your domain. The provider tells
  you what to write (e.g. `include:amazonses.com`);
- **DKIM**: a signature on every email, with a key published in DNS. The provider signs; you
  publish the records it gives you;
- **DMARC**: a DNS record saying what to do with emails that fail SPF and DKIM (start with
  `p=none`, just to receive the reports);
- **a sender from your domain** (`noreply@shop.com`), the same one verified by the provider:
  that's also why `MAIL_FROM` should always be set.

Since 2024 Gmail and Yahoo require them from bulk senders (Gmail: more than 5,000 a day to its
addresses), together with [one-click unsubscribe](#headers-unsubscribe-and-tags) for promotional
emails and few spam reports (under 0.3%); since 2025 Outlook.com too. For small senders they're
still the difference between inbox and spam.

Remige does its part: every email has `Date`, a `Message-ID` of the sender's domain, the text
part next to the HTML, addresses and headers encoded as the standard requires, and
`unsubscribe` for newsletters.

## What it doesn't do

Some things belong to the provider, or to libraries built for them:

- **DKIM signing**: done by the provider or the mail server (above);
- **open and click tracking**, **bounces** and **spam reports**: providers give them, with
  their statistics and webhooks;
- **receiving** and reading incoming email;
- **newsletter lists**, subscribers and campaigns;
- **CSS inlining** (moving the `<style>` rules into each element's `style`): write the styles
  in `style` yourself, or use a tool that does it before passing the HTML.
