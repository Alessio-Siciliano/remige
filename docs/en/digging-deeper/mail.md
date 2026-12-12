# Mail

The mail module sends email through a single interface, `Mailer`, with implementations chosen by
the settings: in development emails end up in the log, in production they go out via SMTP, in
tests they stay in a list.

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

With `MailProvider` you can ask for `Mailer`, chosen by `MAIL_DRIVER` (`log` by default:
emails end up in the log). At startup it checks the `MAIL_*` settings: with `MAIL_DRIVER=smtp`
and no `MAIL_HOST`, `Application(...)` stops right away. Without it, a service asking for
`Mailer` stops with a message saying to add `MailProvider`. If `LogProvider` is there too,
`LogMailer` writes to the application log.

## Sending an email

```python
from remige.modules.mail import Mailer, Message


class Welcome:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def send(self, email: str, name: str) -> None:
        self.mailer.send(
            Message(
                to=email,
                subject="Welcome!",
                text=f"Hi {name}, thanks for signing up.",
                html=f"<p>Hi <b>{name}</b>, thanks for signing up.</p>",
            )
        )
```

| Ask for | Scope | Provider |
|---|---|---|
| `Mailer` | `app_singleton` | `MailProvider` |

## The message

`Message` is an immutable object with these fields:

| Field | Type | Default |
|---|---|---|
| `to` | an address or a list | required |
| `subject` | text | required |
| `text` | the plain-text body | required |
| `html` | the HTML body | none |
| `sender` | the sender | `MAIL_FROM` |
| `cc`, `bcc` | lists of addresses | empty |
| `reply_to` | address for replies | none |
| `attachments` | list of `Attachment` | empty |

```python
from remige.modules.mail import Attachment, Message

Message(
    to=["ada@example.com", "alan@example.com"],
    cc=["boss@example.com"],
    reply_to="support@example.com",
    subject="January report",
    text="The report is attached.",
    attachments=[Attachment("january.pdf", pdf_bytes, "application/pdf")],
)
```

`Attachment(filename, content, mimetype)`: the content is `bytes`, the default MIME type is
`application/octet-stream`. With [Storage](storage.md):
`Attachment("report.csv", storage.get("reports/january.csv"), "text/csv")`.

## Drivers

| `MAIL_DRIVER` | Implementation | When |
|---|---|---|
| `log` (default) | `LogMailer`: writes the email to the log, does not send it | development |
| `smtp` | `SmtpMailer`: sends via SMTP | production |

With `LogProvider` active, `LogMailer` writes to the application log:

```text
INFO     shop: Email (non inviata, MAIL_DRIVER=log) a ada@example.com — oggetto: Welcome!
Hi Ada, thanks for signing up.
```

### SMTP

```ini title=".env"
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_PORT=587
MAIL_USERNAME=noreply@example.com
MAIL_PASSWORD=...
MAIL_FROM="Shop <noreply@example.com>"
```

| Setting | Default | Notes |
|---|---|---|
| `MAIL_HOST` | required | |
| `MAIL_PORT` | `587` | `465` with `MAIL_SSL=true` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | none | without a user it does not log in |
| `MAIL_STARTTLS` | `true` | encrypts the connection after opening it |
| `MAIL_SSL` | `false` | connection encrypted from the start (port 465) |
| `MAIL_FROM` | none | the sender when `Message.sender` is missing |
| `MAIL_INSECURE_LOGIN` | `false` | see below |

!!! danger "No plain-text passwords"

    With a user, the connection must be encrypted (STARTTLS or SSL): logging in without
    encryption is **refused**, because the password would travel over the network in plain text.
    Only for a local development mail server that requires it, set `MAIL_INSECURE_LOGIN=true`.

## In tests

`FakeMailer` keeps emails instead of sending them:

```python
from remige.modules.mail import FakeMailer, Mailer


def test_welcome(app: Application) -> None:
    fake = FakeMailer()
    with app.override(Mailer, fake), app.scope():
        app.resolve(Welcome).send("ada@example.com", "Ada")

    assert len(fake.sent) == 1
    (email,) = fake.sent_to("ada@example.com")   # searches to, cc and bcc
    assert email.subject == "Welcome!"
```

See [Testing an application](../testing/index.md).

## Another sending service

For a service with an API (SES, Postmark, ...) implement `Mailer` and register it in place of the
included one:

```python
from remige import ServiceProvider
from remige.modules.mail import Mailer, Message


class PostmarkMailer(Mailer):
    def __init__(self, client: PostmarkClient) -> None:
        self.client = client

    def send(self, message: Message) -> None:
        self.client.emails.send(To=", ".join(message.recipients), Subject=message.subject,
                                TextBody=message.text, HtmlBody=message.html)


class PostmarkProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Mailer, PostmarkMailer)
```
