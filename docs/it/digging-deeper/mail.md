# Mail

Il modulo mail invia email con un'interfaccia sola, `Mailer`, e implementazioni scelte dalle
impostazioni: in sviluppo le email finiscono nel log, in produzione partono via SMTP, nei test
restano in una lista.

## Attivarlo

Il modulo è **spento** finché non aggiungi `MailProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, MailProvider

ENABLED_PROVIDERS = [
    MailProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `MailProvider` puoi chiedere `Mailer`, scelto da `MAIL_DRIVER` (`log` di default: le
email finiscono nel log). All'avvio controlla le impostazioni `MAIL_*`: con `MAIL_DRIVER=smtp`
e `MAIL_HOST` mancante, `Application(...)` si ferma subito. Senza, un servizio che chiede
`Mailer` si ferma con un messaggio che dice di aggiungere `MailProvider`. Se c'è anche
`LogProvider`, `LogMailer` scrive nel log dell'applicazione.

## Inviare un'email

```python
from remige.modules.mail import Mailer, Message


class Benvenuto:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def invia(self, email: str, nome: str) -> None:
        self.mailer.send(
            Message(
                to=email,
                subject="Benvenuta!",
                text=f"Ciao {nome}, grazie per esserti registrata.",
                html=f"<p>Ciao <b>{nome}</b>, grazie per esserti registrata.</p>",
            )
        )
```

| Chiedi | Scope | Provider |
|---|---|---|
| `Mailer` | `app_singleton` | `MailProvider` |

## Il messaggio

`Message` è un oggetto immutabile con questi campi:

| Campo | Tipo | Default |
|---|---|---|
| `to` | un indirizzo o una lista | obbligatorio |
| `subject` | testo | obbligatorio |
| `text` | il corpo in testo semplice | obbligatorio |
| `html` | il corpo HTML | nessuno |
| `sender` | il mittente | `MAIL_FROM` |
| `cc`, `bcc` | liste di indirizzi | vuote |
| `reply_to` | indirizzo per le risposte | nessuno |
| `attachments` | lista di `Attachment` | vuota |

```python
from remige.modules.mail import Attachment, Message

Message(
    to=["ada@example.com", "alan@example.com"],
    cc=["capo@example.com"],
    reply_to="supporto@example.com",
    subject="Report di gennaio",
    text="In allegato il report.",
    attachments=[Attachment("gennaio.pdf", pdf_bytes, "application/pdf")],
)
```

`Attachment(filename, content, mimetype)`: il contenuto è in `bytes`, il tipo MIME di default è
`application/octet-stream`. Con lo [Storage](storage.md):
`Attachment("report.csv", storage.get("report/gennaio.csv"), "text/csv")`.

## I driver

| `MAIL_DRIVER` | Implementazione | Quando |
|---|---|---|
| `log` (default) | `LogMailer`: scrive l'email nel log, non la invia | sviluppo |
| `smtp` | `SmtpMailer`: invia via SMTP | produzione |

Con `LogProvider` attivo `LogMailer` scrive nel log dell'applicazione:

```text
INFO     negozio: Email (non inviata, MAIL_DRIVER=log) a ada@example.com — oggetto: Benvenuta!
Ciao Ada, grazie per esserti registrata.
```

### SMTP

```ini title=".env"
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_PORT=587
MAIL_USERNAME=noreply@example.com
MAIL_PASSWORD=...
MAIL_FROM="Negozio <noreply@example.com>"
```

| Impostazione | Default | Note |
|---|---|---|
| `MAIL_HOST` | obbligatoria | |
| `MAIL_PORT` | `587` | `465` con `MAIL_SSL=true` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | nessuno | senza utente non fa il login |
| `MAIL_STARTTLS` | `true` | cifra la connessione dopo l'apertura |
| `MAIL_SSL` | `false` | connessione cifrata dall'inizio (porta 465) |
| `MAIL_FROM` | nessuno | il mittente quando `Message.sender` manca |
| `MAIL_INSECURE_LOGIN` | `false` | vedi sotto |

!!! danger "Niente password in chiaro"

    Con un utente, la connessione deve essere cifrata (STARTTLS o SSL): il login senza
    cifratura è **rifiutato**, perché la password viaggerebbe in chiaro sulla rete. Solo per un
    server di posta locale di sviluppo che lo richiede, imposta `MAIL_INSECURE_LOGIN=true`.

## Nei test

`FakeMailer` conserva le email invece di inviarle:

```python
from remige.modules.mail import FakeMailer, Mailer


def test_benvenuto(app: Application) -> None:
    finto = FakeMailer()
    with app.override(Mailer, finto), app.scope():
        app.resolve(Benvenuto).invia("ada@example.com", "Ada")

    assert len(finto.sent) == 1
    (email,) = finto.sent_to("ada@example.com")   # cerca in to, cc e bcc
    assert email.subject == "Benvenuta!"
```

Vedi [Testare un'applicazione](../testing/index.md).

## Un altro servizio di invio

Per un servizio con un'API (SES, Postmark, ...) implementa `Mailer` e registralo al posto di
quello incluso:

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
