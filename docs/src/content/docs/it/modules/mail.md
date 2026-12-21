---
title: "Mail"
---

Il modulo mail invia email con un servizio solo, `Mailer`, che non sa **come** partono: lo
decide `MAIL_DRIVER`. In sviluppo le email finiscono nel log o in file da aprire con un doppio
clic, in produzione partono via SMTP, nei test restano in una lista.

Cosa sa fare:

- testo e HTML insieme, con il testo **ricavato dall'HTML** se non lo scrivi;
- destinatari in `to`, `cc` (copia) e `bcc` (copia nascosta), `reply_to`, nomi con accenti,
  domini internazionali;
- allegati da memoria, da file o dallo [Storage](storage.md), con il **tipo giusto** indovinato
  dal nome (`invoice.pdf` → `application/pdf`), inviti di calendario, immagini dentro l'HTML;
- invio **in coda**, con nuovi tentativi solo quando ha senso, o subito, a gruppi con una
  connessione sola, da codice `async`;
- il pulsante "Annulla iscrizione" di Gmail, Outlook e Apple Mail (`List-Unsubscribe`);
- errori chiari: un indirizzo sbagliato si scopre quando crei l'email, non all'invio;
- un server di riserva (`failover`), il reindirizzamento di tutte le email in staging, gli
  eventi `MailSending` e `MailSent`, il comando `remige mail:test`.

Usa solo la libreria standard di Python.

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

Con `MailProvider` puoi chiedere `Mailer` (e `MailTemplates`, per i [template](#template)) e
hai il comando `remige mail:test`. Metti
`MailProvider` **prima** di `AppProvider` in `ENABLED_PROVIDERS`: i provider dei moduli vanno
all'inizio, così il tuo provider può sostituire uno dei loro servizi se serve. All'avvio
controlla le impostazioni `MAIL_*`: un `MAIL_FROM` che non è un indirizzo, o `MAIL_DRIVER=smtp`
senza `MAIL_HOST`, fermano `Application(...)` subito, non alla prima email. Senza
`MailProvider`, un servizio che chiede `Mailer` si ferma con un messaggio che dice di
aggiungerlo, e in quale file.

Poi, nel `.env`, almeno il mittente:

```dotenv title=".env"
MAIL_FROM="Shop <noreply@shop.com>"
```

## Inviare un'email

Chiedi `Mailer` nel costruttore e passagli un `Message` (entrambi si importano da
`remige.modules.mail`, mentre `MailProvider` sta in `remige`):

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

Il servizio non sa se l'email parte davvero, finisce nel log o in un test: dipende dalle
impostazioni. In produzione, meglio `self.mailer.queue(...)` al posto di `send`: la richiesta
non aspetta il server di posta e, se il server è giù, l'email non si perde (vedi
[In coda](#in-coda-queue)).

| Chiedi | Scope | Provider |
|---|---|---|
| `Mailer` | `app_singleton` | `MailProvider` |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">HTML e dati degli utenti</span>


In `html=f"...{name}..."` il nome finisce dentro l'HTML così com'è: se arriva da un utente,
passalo prima da `html.escape(name)` (libreria standard), come in una pagina web, oppure usa
i [template](#template), che lo proteggono da soli. Il testo semplice e l'oggetto non hanno
questo problema.

</div>
</div>

## Organizzare le email

Quando un progetto invia diverse email, non si scrive una classe per ogni email: si raggruppano
le email dello stesso argomento in **una classe per argomento, con un metodo per ogni email**.

```python title="app/mail.py"
from remige.modules.mail import Mailer, Message


class AccountEmails:
    """Le email sull'account dell'utente."""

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

Con `MAIL_DRIVER=log` (il default in sviluppo) puoi provarlo subito senza un server SMTP:

```text
$ python script.py
2026-12-11 09:00:00,000 INFO     shop: Email (not sent, MAIL_DRIVER=log)
  From:       Shop <noreply@shop.com>
  To:         ada@example.com
  Subject:    Welcome!
  Message-ID: <...@shop.com>

Hi Ada, thanks for signing up.
```

Quando il progetto cresce su più aree, dividi `app/mail.py` in un pacchetto con **un file per
argomento**:

```text
app/
└── mail/
    ├── __init__.py
    ├── account.py      # AccountEmails: welcome, password_reset, account_deleted
    ├── orders.py       # OrderEmails: confirmed, shipped, refunded
    └── newsletter.py   # NewsletterEmails: confirm_subscription, weekly_summary
```

- `Mailer` è uno solo; ogni classe di email lo chiede nel costruttore.
- Nessuna di queste classi (`AccountEmails`, `OrderEmails`, ...) va registrata in un provider:
  il container le costruisce da solo (vedi
  [Container dei servizi](../under-the-hood/container.md)).

## Il messaggio

`Message` è immutabile e **si controlla da solo quando lo crei**: un indirizzo senza `@`, un
oggetto che va a capo o un'intestazione vietata danno subito `InvalidMessage`, con un messaggio
che dice cosa correggere. Così l'errore esce nel punto del codice che lo causa, non in un worker
cinque minuti dopo.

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

Nell'esempio: gli indirizzi diventano `Address`; `recipients` sono tutti i destinatari, anche
quelli nascosti; il testo è stato ricavato dall'HTML; il tipo dell'allegato dal nome del file.

### Tutti i campi

| Campo | Cosa | Default |
|---|---|---|
| `to` | i destinatari | obbligatorio (può essere vuoto se c'è `cc` o `bcc`) |
| `subject` | l'oggetto, su una riga | obbligatorio |
| `text` | il testo semplice | ricavato da `html` |
| `html` | la versione HTML | nessuna |
| `sender` | il mittente | `MAIL_FROM` |
| `cc` | in copia, visibili a tutti | nessuno |
| `bcc` | in copia nascosta (ccn) | nessuno |
| `reply_to` | a chi va la risposta | `MAIL_REPLY_TO` |
| `attachments` | allegati e immagini inline (`Attachment`) | nessuno |
| `headers` | altre intestazioni, es. `{"X-Campaign": "march"}` | nessuna |
| `unsubscribe` | il link per disiscriversi (`https://` e/o `mailto:`) | nessuno |
| `tags` | etichette tue, es. `["invoices"]` | nessuna |
| `message_id` | l'identificativo unico `<...@domain>` | lo crea il `Mailer` |

Serve almeno un destinatario (in `to`, `cc` o `bcc`) e almeno uno tra `text` e `html`.

### Destinatari e mittente

Ogni campo di indirizzi accetta un indirizzo, una lista, un testo con più indirizzi separati da
virgole, o oggetti `Address`:

```python
from remige.modules.mail import Address, Message

Message(to="ada@example.com", subject="...", text="...")
Message(to="Ada Lovelace <ada@example.com>", subject="...", text="...")
Message(to="ada@example.com, alan@example.com", subject="...", text="...")
Message(to=["ada@example.com", Address("alan@example.com", "Alan Turing")], subject="...", text="...")
Message(to=(), bcc=["ada@example.com", "alan@example.com"], subject="...", text="...")  # solo ccn
```

- **Il nome** va prima dell'indirizzo, tra `<` e `>`. Accenti e altri alfabeti vanno bene
  (`Café Più <noreply@shop.com>`): nell'email vengono codificati come vuole lo standard.
- **Un nome con la virgola va tra virgolette**: `"Rossi, Mario" <mario@example.com>`. Senza,
  la virgola separa due indirizzi, e l'errore lo spiega.
- **I domini internazionali** (`mario@caffè.it`) vanno bene: all'invio diventano
  `mario@xn--caff-8oa.it` (punycode), che è la forma che i server capiscono. Lettere accentate
  **prima** della `@` invece no: le accettano pochissimi server, e l'errore lo dice.
- **`bcc`**, la copia nascosta: questi destinatari ricevono l'email, ma il loro indirizzo non
  compare da nessuna parte nell'email. Con solo `bcc`, `To` diventa `undisclosed-recipients:;`,
  come fanno i programmi di posta.
- **`sender`** è il mittente. Se manca si usa `MAIL_FROM`, e conviene impostarlo sempre: i
  server SMTP rifiutano le email senza mittente, e quasi tutti accettano solo i mittenti di un
  dominio verificato.
- **`reply_to`**: quando chi riceve preme "Rispondi", la risposta va lì invece che al mittente.
  Utile con un mittente `noreply@`. Se manca si usa `MAIL_REPLY_TO`.

### Testo e HTML

Un'email può avere il testo semplice, l'HTML o entrambi. Con entrambi, il programma di posta
mostra quello che preferisce (quasi sempre l'HTML).

**Se scrivi solo l'HTML, il testo lo ricava Remige.** Nessuno standard lo impone, ma la parte di
testo conviene ancora: la usano le anteprime delle notifiche e degli smartwatch, i lettori di
schermo, i programmi di posta solo testo, e alcuni filtri antispam penalizzano le email solo
HTML. La conversione:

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

Paragrafi e titoli diventano righe separate da una riga vuota, `<br>` va a capo, gli elenchi
diventano righe con `-` (o `1.`, `2.`), i link si scrivono per intero, le immagini lasciano il
loro `alt`, stili e script spariscono. Se vuoi un testo diverso, scrivilo tu in `text`: vince il
tuo.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">L'HTML delle email non è quello delle pagine web</span>


I programmi di posta capiscono meno HTML dei browser: Outlook per Windows, per esempio, usa
il motore di Word. Per un'email che si vede bene ovunque: layout con le tabelle, stili
scritti nell'attributo `style` di ogni elemento (non in `<style>`), larghezza intorno ai
600 pixel, niente JavaScript (viene sempre tolto) e immagini con `alt`.

</div>
</div>

### Allegati

Un `Attachment` ha un nome di file e un contenuto, da una di tre fonti:

```python
from remige.modules.mail import Attachment

Attachment("report.csv", csv_data)                       # 1. byte in memoria (anche un testo)
Attachment.from_path("export/march.xlsx")                # 2. un file sul disco, letto all'invio
Attachment.from_storage("invoices/2026/march.pdf")       # 3. un file dello Storage, letto all'invio
Attachment.from_path("tmp/a8f3.pdf", "invoice.pdf")      # con un altro nome per chi riceve
```

`from_path` controlla subito che il file esista. `from_storage` vuole lo
[Storage](storage.md) attivo (`StorageProvider`), e legge il file solo quando l'email parte.

**Il tipo del file** (`application/pdf`, `image/png`...) dice al programma di posta cosa è
l'allegato. Se manca, Remige lo ricava dal nome; se il nome non ha un'estensione che conosce,
guarda i primi byte (PDF, PNG, JPEG, GIF, WebP); se ancora non lo sa, usa
`application/octet-stream`, cioè "dati qualunque".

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

Perché conta: con il tipo giusto Gmail, Outlook e la Mail di iPhone mostrano l'anteprima di
PDF e immagini e offrono "apri con...". Con un tipo generico alcuni mostrano solo un file da
scaricare, e i filtri di alcune aziende mettono in quarantena gli allegati generici. Puoi
sempre scegliere tu: `Attachment("data.bin", content, "application/x-mine")`.

#### Perché una tabella di Remige, e non solo `mimetypes` di Python

Python ha il modulo `mimetypes`, che dal nome di un file ricava il tipo. Per gli allegati però
non basta, nemmeno con le versioni più recenti. Remige ha quindi una tabella sua, `MIME_TYPES`,
con i tipi dei file che si allegano davvero (documenti, Office e OpenDocument, archivi, immagini
dei telefoni, audio e video), e la consulta per prima. I motivi:

- **Il risultato cambia con la versione di Python.** Ogni versione conosce più estensioni della
  precedente. Delle 57 estensioni della tabella di Remige, Python dà lo stesso tipo per:

    | Python | Stesso tipo di Remige | Senza tipo (diventerebbero `application/octet-stream`) |
    |---|---|---|
    | 3.12 | 32 su 57 | 20, tra cui `.docx`, `.xlsx`, `.pptx`, `.odt`, `.epub`, `.ics`, `.yaml`, `.7z`, `.gz` |
    | 3.14 | 44 su 57 | 7: `.ics`, `.log`, `.gz`, `.bz2`, `.xz`, `.p7s`, `.p7m` |
    | 3.15 | 45 su 57 | gli stessi 7 |

    Quindi no, nemmeno con Python 3.14 o 3.15 la tabella si può togliere: con Python 3.12 una
    fattura in Word partirebbe come "dati qualunque", e un invito `.ics` non è riconosciuto da
    nessuna versione.

- **Il risultato cambia con il sistema.** `mimetypes.guess_type()` legge anche i file del sistema
  operativo (`/etc/mime.types` su Linux, il registro su Windows), diversi da macchina a macchina.
  L'email preparata sul tuo portatile potrebbe avere un tipo diverso da quella inviata dal
  container in produzione, dove spesso quel file non c'è. Remige non li legge: dopo la sua
  tabella usa solo i tipi scritti dentro Python.

- **Alcune risposte di Python vanno bene per un server web, non per un allegato.** Per
  `backup.tar.gz` Python risponde "un `application/x-tar` compresso con gzip": è pensato per un
  server web che comprime al volo. Allegato a un'email, quel file *è* un gzip:
  `application/gzip`. Altri sono nomi vecchi, come `text/xml`, `text/x-vcard` e `audio/x-wav`,
  al posto di quelli registrati oggi: `application/xml`, `text/vcard` e `audio/wav`.

L'ordine completo: **1.** `MIME_TYPES`; **2.** i tipi scritti dentro Python; **3.** i primi
byte del contenuto (PDF, PNG, JPEG, GIF, WebP: utile per i file senza estensione); **4.**
`application/octet-stream`. Le maiuscole non contano (`PHOTO.JPG`).

Per un'estensione che Remige non conosce, aggiungila alla tabella una volta, per esempio nel
`boot()` di un tuo provider:

<!-- test: run and compare -->
```python
from remige.modules.mail import MIME_TYPES, Attachment, guess_mimetype

print(guess_mimetype("archive.tar.gz"))
print(guess_mimetype("floorplan.dwg"))
MIME_TYPES[".dwg"] = "image/vnd.dwg"  # vale per tutta l'applicazione
print(Attachment("floorplan.dwg", b"...").mimetype)
```

```text
application/gzip
application/octet-stream
image/vnd.dwg
```

`guess_mimetype(name, content)` è la funzione che usa `Attachment`: puoi chiamarla anche tu.

Altri dettagli fatti per te:

- **i file di testo** (`.txt`, `.csv`, `.ics`...) in UTF-8 vengono marcati `charset=utf-8`,
  così gli accenti arrivano giusti. Se il file è in un'altra codifica, dillo:
  `Attachment("old.csv", data, "text/csv; charset=latin-1")`;
- **gli inviti di calendario** (`.ics` con `METHOD:REQUEST`) ricevono `method=REQUEST` nel tipo:
  senza, Gmail e Outlook li mostrano come un file e non come un invito con i pulsanti
  "Sì / No / Forse";
- **i nomi con accenti o spazi** (`receipt for março.pdf`) vengono codificati come vuole lo
  standard. Un nome con `/` o `\` invece è un errore: è il nome di un file, non un percorso.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Con la coda, i file vanno nello Storage</span>


Un'email messa in coda viene inviata dal worker, che può girare su un'altra macchina o in un
altro pod. Un `Attachment.from_path("export/march.xlsx")` lì potrebbe non esserci; i byte in
memoria (`Attachment("a.pdf", data)`) invece finiscono interi nella tabella della coda. Per
le email in coda usa `Attachment.from_storage(...)`, con uno
[Storage condiviso](storage.md): nel job va solo il percorso, e il worker legge
il file quando invia.

</div>
</div>

### Immagini dentro l'HTML

Un logo o un grafico mostrato **dentro** il testo, non nella lista degli allegati, è un
allegato *inline*: ha un nome (`content_id`) e l'HTML lo richiama con `cid:`:

```python
from remige.modules.mail import Attachment, Message

Message(
    to="ada@example.com",
    subject="Your summary",
    html='<p><img src="cid:logo" alt="Shop" width="120"></p><p>Here is your summary...</p>',
    attachments=[Attachment.inline("logo", logo_png)],  # il tipo lo ricava dai byte: image/png
)
```

Rispetto a un'immagine su internet (`<img src="https://...">`) si vede anche quando il programma
di posta blocca le immagini esterne, e non dice a nessuno quando l'email è stata aperta. Pesa
però su ogni email: per immagini grandi, meglio un link.

### Intestazioni, disiscrizione e tag

**`headers`** aggiunge intestazioni tue:

```python
Message(..., headers={"X-Campaign": "invoices-march", "X-Priority": "1"})
```

Quelle che Remige scrive da sé non si impostano qui, e l'errore dice quale campo usare: `From`,
`To`, `Cc`, `Bcc`, `Reply-To`, `Subject`, `Message-ID`, `List-Unsubscribe` hanno il loro campo;
`Date`, `MIME-Version` e `Content-*` li scrive Remige. Ogni email ha sempre `Date` e un
`Message-ID` unico: chi li omette rischia di finire nello spam.

**`unsubscribe`** è il link per disiscriversi. Diventa l'intestazione `List-Unsubscribe`, che
Gmail, Outlook e Apple Mail mostrano come un pulsante "Annulla iscrizione" accanto al mittente:

```python
Message(..., unsubscribe="https://shop.com/unsubscribe?t=4f0c9e")
Message(..., unsubscribe=["https://shop.com/unsubscribe?t=4f0c9e", "mailto:unsubscribe@shop.com"])
```

Con un link `https://` Remige aggiunge anche `List-Unsubscribe-Post: List-Unsubscribe=One-Click`,
la **disiscrizione con un clic** (RFC 8058): il programma di posta chiama il tuo link con una
richiesta `POST` e corpo `List-Unsubscribe=One-Click`, senza aprire il browser. Il tuo endpoint
deve quindi:

- accettare `POST` (e `GET`, per chi apre il link a mano) e disiscrivere davvero, subito;
- funzionare senza login né cookie: chi chiama è il server di Gmail, non l'utente. Per questo
  il link contiene un token che dice chi disiscrivere, firmato con
  [`Signer`](security.md#4-link-e-token-firmati-signer) così nessuno può disiscrivere altri;
- rispondere bene anche se chiamato due volte.

Gmail e Yahoo la richiedono a chi invia molte email (vedi [Arrivare nella posta in
arrivo](#arrivare-nella-posta-in-arrivo)). Per le email di servizio (password, fatture) non serve.

**`tags`** sono etichette tue, per riconoscere un tipo di email nei listener, nei test e nei
trasporti che le usano (le API dei provider le trasformano in statistiche). Con SMTP non
finiscono nell'email: se il tuo provider le legge da un'intestazione, mettila in `headers`
(per esempio `X-PM-Tag` per Postmark, `X-SES-MESSAGE-TAGS` per Amazon SES, `X-Mailgun-Tag` per
Mailgun).

## Template

Finora l'HTML è stato una f-string nel codice. Per una riga o due va bene, ma un'email con
un'impaginazione vera (un'intestazione, una tabella di prodotti, un piè di pagina) diventa in
fretta una stringa lunga da mantenere, e ogni valore che arriva da un utente deve passare da
`html.escape`.

Con i **template** l'HTML sta in file suoi, accanto al codice, e il codice dice solo quale
template usare e con quali valori. Remige usa
[Jinja2](https://jinja.palletsprojects.com/templates/), il linguaggio di template di Flask e
Ansible.

I template sono **opzionali**. Se non li usi non installi niente e non crei nessuna cartella:
`MailTemplates` viene creato solo quando un servizio lo chiede.

### Configurarli

**1. Installa l'extra.** Aggiunge Jinja2:

```bash
pip install "remige[mail-templates]"
```

Nel `pyproject.toml` del progetto scrivi l'extra nella riga di `remige`, così ogni
installazione (il server, la CI, il portatile di un collega) ha anche Jinja2:

```toml title="pyproject.toml"
dependencies = [
    "remige[mail-templates]>={{ remige_version }}",
]
```

**2. Attiva il modulo mail**, con `MailProvider` in `bootstrap/app.py` (vedi
[Attivarlo](#attivarlo)). I template non chiedono altro nei provider.

**3. Crea la cartella `resources/mail`** nella cartella del progetto, accanto ad `app` e
`bootstrap`:

<!-- test: translated -->
```text
shop/
├── app/
├── bootstrap/
├── resources/
│   └── mail/
│       ├── layout.html     # quello che tutte le email hanno in comune
│       ├── invoice.html    # un'email
│       └── invoice.txt     # facoltativo: la sua versione testo
└── .env
```

**4. Solo se vuoi un'altra cartella**, imposta `MAIL_TEMPLATES` nel `.env`:

```dotenv title=".env"
MAIL_TEMPLATES=resources/mail
```

Un percorso relativo parte dalla cartella da cui lanci i comandi (quella del progetto), come per
`MAIL_PATH`. Se l'applicazione può partire da un'altra cartella, usa un percorso assoluto:
`MAIL_TEMPLATES=/app/resources/mail`.

### Il primo template

Un **layout** contiene quello che tutte le email hanno in comune. `{% block content %}{% endblock %}`
segna il punto che ogni email riempie:

```html title="resources/mail/layout.html"
<html>
  <body style="font-family: sans-serif">
    {% block content %}{% endblock %}
    <p style="color: #888">Shop · Via Roma 1, Milano</p>
  </body>
</html>
```

L'email dice quale layout usa (`{% extends %}`) e cosa mettere nel blocco. `{{ ... }}` stampa
un valore, `{% for %}` ripete un pezzo per ogni elemento di una lista:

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

Chiedi `MailTemplates` nel costruttore, come il `Mailer`, e passa i valori con il loro nome:
nel template, `customer` e `invoice` sono gli oggetti che passi.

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

`render("invoice", ...)` legge `invoice.html` (e `invoice.txt`, se esiste), lo riempie con i
valori e restituisce `{"html": "..."}`. Il `**` in `Message(..., **email)` passa quello che
contiene come se avessi scritto `html="..."`. L'oggetto resta nel codice: è una riga, e spesso
contiene un valore.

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

Non c'è un `invoice.txt`, quindi il testo l'ha ricavato Remige dall'HTML, come in
[Testo e HTML](#testo-e-html).

### Scrivere i template

Quello che userai più spesso (tutto il linguaggio è nella
[guida di Jinja2](https://jinja.palletsprojects.com/templates/)):

| Scrivi | Cosa fa |
|---|---|
| `{{ name }}` | stampa un valore |
| `{{ invoice.total }}` | un attributo di un oggetto, o una chiave di un dizionario |
| `{{ name\|title }}` | un *filtro* trasforma il valore: `title`, `upper`, `lower`, `round`, `format`, `join`, `default`... ([tutti](https://jinja.palletsprojects.com/templates/#list-of-builtin-filters)) |
| `{% if order.express %} ... {% else %} ... {% endif %}` | mostra un pezzo o un altro |
| `{% for product in order.products %} ... {% endfor %}` | ripete un pezzo per ogni elemento; `{{ loop.index }}` è il suo numero, da 1 |
| `{% include "signature.txt" %}` | inserisce un altro template |
| `{% extends "layout.html" %}` e `{% block content %} ... {% endblock %}` | usa un layout e ne riempie i blocchi |
| `{# ... #}` | un commento: non finisce nell'email |

Gli stessi tag valgono nei `.html` e nei `.txt`. Una riga con solo un tag (`{% for ... %}`,
`{% endif %}`) non lascia una riga vuota, così un template di testo si legge come lo scrivi:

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

I valori possono essere oggetti (una dataclass, un modello), dizionari, liste, numeri:
`{{ a.b }}` funziona sia con gli attributi sia con le chiavi. Per le chiavi dei dizionari
evita i nomi `items`, `keys` e `values`: `{{ order.items }}` troverebbe prima il metodo
`items()` del dizionario.

### Cosa cambia rispetto a Jinja2 da solo

Funziona tutto il linguaggio standard: ogni tag, filtro e test della
[guida di Jinja2](https://jinja.palletsprojects.com/templates/), compresi `{% set %}`,
`{% with %}` e `{% macro %}` (un pezzo riutilizzabile, come una funzione). Quattro cose sono
diverse, di proposito.

**1. Una variabile che non passi è sempre un errore, anche dentro un `if`.** Con Jinja2 da solo,
`{% if coupon %}` su una variabile mancante è semplicemente falso; qui si ferma, perché è così
che si scopre un errore di battitura. Per un valore davvero facoltativo usa `is defined` o il
filtro `default` (oppure passalo sempre, anche con `None`).

**2. Le tue funzioni si passano come valori.** Non c'è un elenco di filtri personalizzati da
registrare: per formattare un prezzo sempre nello stesso modo, passa la funzione a `render` e
chiamala nel template.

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

`is defined` nasconde la riga del coupon quando non c'è, `default` scrive `none` quando manca la
nota, e `money` è una normale funzione Python. Il `-` in `-%}` e `{%-` toglie gli a capo accanto
al tag, così la macro restituisce una riga sola.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Non disponibile</span>


- **Le estensioni di Jinja2**: niente `{% break %}` e `{% continue %}` nei cicli (filtra prima
  la lista, per esempio `{% for p in products if p.available %}`) e niente `{% trans %}`: un tag
  sconosciuto è un errore, con la sua riga.
- **Template scritti dagli utenti**: i template girano con i poteri del tuo codice (la sandbox di
  Jinja2 non è attiva). Sono file del progetto, scritti da chi lo sviluppa: non farne mai
  scrivere uno agli utenti, per esempio un template salvato nel database e modificato da un
  pannello di amministrazione.

</div>
</div>

### La versione testo

Senza un `.txt`, il testo viene ricavato dall'HTML: per la maggior parte delle email basta.
Scrivi `invoice.txt` accanto a `invoice.html` quando vuoi scegliere tu le parole, per esempio
un link scritto per intero su una riga sua:

```text title="resources/mail/invoice.txt"
Invoice {{ invoice.number }}

Hi {{ customer.name }}, here is your invoice for {{ invoice.total }}.

{% for line in invoice.lines %}
- {{ line }}
{% endfor %}

The Shop team
```

Allora `render` restituisce entrambi, `{"html": "...", "text": "..."}`. Con solo
`invoice.txt` (senza `.html`) l'email è di solo testo. I file `.txt` non vengono mai protetti
con l'escaping: sono testo semplice, e un `<` resta un `<`.

### Template in sottocartelle

Con molte email, raggruppale in sottocartelle e scrivi il percorso nel nome, senza
estensione:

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

`{% extends "layout.html" %}` e `{% include %}` partono sempre da `resources/mail`, da
qualsiasi sottocartella. Un nome non può uscire dalla cartella: `render("../secret")` non
trova niente.

### Due impostazioni predefinite sicure

Rispetto a Jinja2 usato da solo, `MailTemplates` cambia due impostazioni predefinite, entrambe
per evitare errori che altrimenti passerebbero inosservati:

- **i valori vengono protetti** (escaping) nei file `.html`: un `<script>` in un nome si vede
  come testo, non viene mai eseguito;
- **una variabile mancante è un errore**, non uno spazio vuoto: un errore di battitura blocca
  l'email invece di spedirla con un buco.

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
    templates.render("welcome", nmae="Ada")  # un errore di battitura nel nome della variabile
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
<span class="title">Il filtro safe</span>


`{{ value|safe }}` spegne l'escaping per quel valore: l'HTML che contiene resta com'è. Usalo
solo per HTML costruito dal tuo codice, mai per qualcosa scritto da un utente.

</div>
</div>

### Quando qualcosa non va

Ogni problema solleva un'eccezione **dove chiami `render`**, prima che l'email parta: un'email
non viene mai spedita riempita a metà.

| Problema | Il messaggio |
|---|---|
| nessun `.html` né `.txt` con quel nome | `No email template 'welcome': neither welcome.html nor welcome.txt in resources/mail (MAIL_TEMPLATES).` |
| il nome ha l'estensione | `Template 'invoice.html': write the name without extension, e.g. 'invoice': Remige looks for both the .html and the .txt.` |
| non hai passato una variabile che il template usa | `Email template invoice.html: 'invoice' is undefined.` |
| un tag non chiuso, o scritto male | `Email template broken.html, line 1: Unexpected end of template. ...` |
| il layout di `{% extends %}` (o un `{% include %}`) non esiste | `Email template framed.html: 'base.html' not found in resources/mail.` |
| Jinja2 non è installato | `MailTemplates needs the Jinja2 package: install it with pip install "remige[mail-templates]".` |

I primi cinque sono un `InvalidMessage`, come un `Message` scritto male: un errore nel
template o nel codice, che ritentare non risolve. L'ultimo è un `ConfigError`, sollevato
quando un servizio chiede `MailTemplates`.

### Email in coda

Prima generi il template, poi metti in coda il `Message` come sempre:

```python
email = self.templates.render("invoice", customer=customer, invoice=invoice)
self.mailer.queue(Message(to=customer.email, subject=f"Invoice {invoice.number}", **email))
```

In coda c'è l'email finita, con il suo HTML: il worker la spedisce senza leggere i template, e
un errore in un template ferma subito il tuo codice, non il worker più tardi.

### Testare i template

Il test spedisce con un [`FakeMailer`](#nei-test) e legge i template veri di `resources/mail`
(pytest parte dalla cartella del progetto):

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
    assert "Hi Ada &lt;script&gt;" in email.html  # protetto con l'escaping nell'HTML
    assert "- 2 × Coffee beans" in email.text  # il testo ricavato dall'HTML
```

Un test così scopre anche una variabile mancante o un tag rotto: è il modo più economico per
controllare ogni template.

### In produzione

- **I template sono codice**: metti `resources/mail` in git, e pubblicala insieme al resto. Con
  il `COPY . .` di [Deploy](../getting-started/deployment.md) è già nell'immagine.
- **Anche lì serve Jinja2**: per questo l'extra va nel `pyproject.toml` (passo 1).
- **Il percorso**: `resources/mail` viene letto dalla cartella in cui parte l'applicazione (la
  `WORKDIR` dell'immagine). Se parte da un'altra, imposta un `MAIL_TEMPLATES` assoluto.

## Inviare: subito, in coda, a gruppi

| Funzione | Async | Cosa fa |
|---|---|---|
| `Mailer(transport, *, sender=None, reply_to=None, to_override=None, queue=None, app=None)` | — | il servizio: lo crea `MailProvider` dalle impostazioni `MAIL_*`; lo crei tu solo per un trasporto tuo ([dettagli](#un-trasporto-per-il-provider-x-passo-per-passo)). `app` serve per eventi, coda e allegati dallo Storage |
| `send(message)` | `send_async` | invia adesso e aspetta il server; restituisce l'email partita, o `None` se un listener l'ha fermata. `send_async` invia in un thread, senza fermare l'event loop, e attende i listener `async` |
| `queue(message, *, delay=0, queue=None)` | `queue_async` | la mette in coda (serve `QueueProvider`): la invia il worker, con fino a 3 tentativi. Restituisce l'email con il suo `message_id`. `delay` in secondi o `timedelta`; `queue` al posto di `MAIL_QUEUE` |
| `send_many(messages)` | — | invia adesso più email, con una connessione sola; restituisce quelle partite |
| `prepare(message, *, override=True)` | — | l'email come la riceverebbe il trasporto: mittente e `reply_to` predefiniti, `message_id`, e `MAIL_TO_OVERRIDE` (non con `override=False`). Non legge gli allegati da file e Storage |
| `Message(to, subject, text=None, html=None, sender=None, cc=(), bcc=(), reply_to=(), attachments=(), headers={}, unsubscribe=(), tags=(), message_id=None)` | — | un'email, controllata subito: un errore solleva `InvalidMessage` qui, non all'invio ([i campi](#tutti-i-campi)) |
| `Message.to_email(default_sender=None, *, include_bcc=False)` | — | l'email in formato MIME (`email.message.EmailMessage`), per un trasporto che invia l'email grezza; `Bcc` solo con `include_bcc=True` |
| `Address(email, name="")` | — | un indirizzo con un nome facoltativo, controllato subito; `Message` accetta anche stringhe, quindi serve di rado |
| `Address.parse(value)` | — | un solo indirizzo da una stringa (`"Ada <ada@example.com>"`) o da un `Address`; `InvalidMessage` se non è esattamente uno |
| `parse_addresses(value, field)` | — | gli indirizzi di `value` (una stringa, anche con le virgole, un `Address`, una lista, o `None`) come tupla di `Address`; `field` è il nome nei messaggi di errore |
| `Attachment(filename, content=None, mimetype=None, path=None, storage_path=None, content_id=None)` | — | un allegato dalla memoria: `Attachment("report.csv", data)`. Esattamente una fonte tra `content`, `path` e `storage_path`; il tipo, se manca, è ricavato dal nome |
| `Attachment.from_path(path, filename=None, mimetype=None, *, content_id=None)` | — | un file su disco, letto all'invio; `InvalidMessage` subito se non esiste |
| `Attachment.from_storage(path, filename=None, mimetype=None, *, content_id=None)` | — | un file nello [Storage](storage.md), letto all'invio: quello giusto per le email in coda |
| `Attachment.inline(content_id, content, mimetype=None, filename=None)` | — | un'immagine dentro l'HTML, mostrata con `<img src="cid:...">` |
| `guess_mimetype(filename, content=None)` | — | il tipo MIME dal nome (prima `MIME_TYPES`, poi quelli di Python), altrimenti dai primi byte di `content`, altrimenti `application/octet-stream` |
| `html_to_text(html)` | — | il testo leggibile di un HTML: senza tag, con i link scritti per intero (dà il `text` quando scrivi solo `html`) |
| `MailTemplates(folder)` | — | i template delle email di `folder` (Jinja2, `pip install "remige[mail-templates]"`); lo crea `MailProvider` da `MAIL_TEMPLATES`: chiedilo nel costruttore ([template](#template)) |
| `MailTemplates.render(name, /, **context)` | — | `name.html` e/o `name.txt` con le variabili di `context`, come `{"html": ..., "text": ...}` per `Message(..., **rendered)`; `InvalidMessage` per un template o una variabile mancante |
| `MailSending.cancel()` | — | in un listener di `MailSending`: l'email non parte, e `send` restituisce `None` |
| `LogTransport(log=None)` | — | scrive l'email nel log invece di inviarla (`MAIL_DRIVER=log`) |
| `FileTransport(directory)` | — | salva ogni email in un file `.eml` nella cartella `directory` (`MAIL_DRIVER=file`) |
| `SmtpTransport(host, port=587, username=None, password=None, starttls=True, use_ssl=False, timeout=10.0, insecure_login=False, name="smtp", keepalive=0, max_per_connection=100)` | — | invia via SMTP (`MAIL_DRIVER=smtp`); dopo `max_per_connection` email riapre la connessione |
| `smtp_from_config(config, prefix="MAIL_", name="smtp")` | — | un `SmtpTransport` dalle impostazioni `MAIL_HOST`, `MAIL_PORT`..., o da un altro prefisso (es. `MAIL_BACKUP_`) |
| `FailoverTransport(transports)` | — | prova i trasporti in ordine (almeno due) finché uno riesce (`MAIL_DRIVER=failover`) |
| `Transport.send(message)` | — | il metodo da scrivere in un trasporto tuo: consegna l'email pronta; restituisce i destinatari rifiutati, o `None` |
| `Transport.describe()` | — | il trasporto in una riga, per `remige mail:test` e i messaggi di errore (di default: il nome della classe) |
| `Transport.session()` | — | un context manager per più email di fila (`send_many`): di default chiama `send` per ognuna; SMTP usa una connessione sola |
| `Transport.close()` | — | libera le risorse (es. una connessione tenuta aperta); la chiama `Mailer.close()`. Di default non fa niente |
| `FakeMailer(*, sender=None, reply_to=None, to_override=None)` | — | per i test: un `Mailer` che non invia niente e tiene le email, preparate, in `sent` e `queued` (`QueuedMail`: `message`, `delay`, `queue`); anche i metodi async |
| `FakeMailer.sent_to(address)` | — | le email inviate a `address` (in `to`, `cc` o `bcc`) |
| `FakeMailer.assert_sent(*, to=None, subject=None, where=None, times=None)` | — | controlla che sia partita almeno un'email che corrisponde (esattamente `times`, se lo dai) e le restituisce |
| `FakeMailer.assert_queued(*, to=None, subject=None, where=None, times=None)` | — | lo stesso, per le email in coda |
| `FakeMailer.assert_nothing_sent()` | — | controlla che non sia partita nessuna email |
| `FakeMailer.assert_nothing_queued()` | — | controlla che non sia stata messa in coda nessuna email |

Prima di inviare, il `Mailer` **prepara** l'email: mette il mittente e il `reply_to`
predefiniti se mancano, assegna un `message_id` unico (con il dominio del mittente,
`<4f0c...@shop.com>`), applica `MAIL_TO_OVERRIDE` e legge gli allegati da file e Storage.
L'email che restituisce è quella preparata: puoi salvarne il `message_id`, per esempio, per
collegare una risposta o un reclamo all'email che l'ha causata.

### In coda: `queue`

```python
self.mailer.queue(Message(to=customer.email, subject="Invoice", html=html,
                          attachments=[Attachment.from_storage(pdf_path)]))
```

Serve il modulo [Code e job](queues.md) (`QueueProvider`): senza, `queue()` si ferma e dice di
aggiungerlo. L'email diventa un job `SendMail` e la invia `remige queue:work`. In cambio:

- **la richiesta non aspetta**: inviare un'email via SMTP richiede da qualche centinaio di
  millisecondi a qualche secondo, e se il server non risponde l'utente aspetterebbe il timeout;
- **un server giù non fa perdere l'email**: il worker riprova fino a 3 volte, dopo 1, 5 e 15
  minuti;
- **un errore definitivo non viene riprovato**: un indirizzo inesistente, un mittente non
  permesso o un allegato sparito danno lo stesso errore ogni volta. L'email va subito tra i job
  falliti (`remige queue:failed`), senza altri tentativi (vedi [Gli errori](#gli-errori));
- **dentro una transazione parte dopo il commit**: l'email "ordine confermato" non parte se
  l'ordine poi va in rollback;
- **il `message_id` è deciso subito** e resta uguale in tutti i tentativi.

`delay` la fa partire più tardi (`queue(email, delay=timedelta(hours=1))`); `MAIL_QUEUE` sceglie
la coda (es. `mail`, con un worker suo: `remige queue:work --queue mail`). Con
`QUEUE_DRIVER=sync`, in sviluppo, il job parte subito, ma passa comunque dal JSON come in
produzione: un dato che non si può mettere in coda dà errore anche lì.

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

### A gruppi: `send_many`

```python
self.mailer.send_many([Message(to=c.email, subject="What's new in March", html=html) for c in customers])
```

Con SMTP usa **una connessione sola**: per 200 email, un solo collegamento e un solo handshake
TLS invece di 200. Se un'email non parte, quelle prima sono già partite: il `MailError` dice
quante (`... (37 of 200 sent before the error)`). Per centinaia di email in produzione,
meglio un `queue()` per ognuna: ogni email ha i suoi tentativi.

### Da codice async

```python
async def confirm(self, order: Order) -> None:
    await self.mailer.send_async(Message(to=order.email, subject="Order confirmed", html=...))
```

`send_async` invia in un thread, senza fermare l'event loop: le altre richieste continuano mentre
aspetta il server di posta. I listener `async` degli eventi vengono attesi. Con `send` da un
endpoint `async` di FastAPI, invece, tutta l'applicazione resterebbe ferma per l'invio.

## Gli errori

Due eccezioni, per due momenti diversi:

| Eccezione | Quando | Esempi |
|---|---|---|
| `InvalidMessage` | crei un'email sbagliata, o un allegato non si trova più | `'ada' is not an email address: the @ or one of the two parts is missing.`, `The subject cannot contain line breaks: ...` |
| `MailError` | l'invio non riesce | il server non risponde, rifiuta le credenziali, il mittente o tutti i destinatari |

`MailError` ha `temporary`, che dice se riprovare più tardi può funzionare:

| Situazione | `temporary` | Messaggio (esempio) |
|---|---|---|
| server irraggiungibile, timeout, connessione chiusa | `True` | `smtp (smtp.example.com:587): no reply within 10 s.` |
| il server risponde `4xx` (occupato, troppe email) | `True` | `smtp (...): the server replied 451 try again later.` |
| credenziali sbagliate | `False` | `smtp (...): username and password refused (535 ...). Check MAIL_USERNAME and MAIL_PASSWORD.` |
| mittente non permesso | `False` | `smtp (...): sender noreply@shop.com refused (553 ...). ... check MAIL_FROM.` |
| tutti i destinatari rifiutati con `5xx` | `False` | `smtp (...): all 2 recipients were refused (550 5.1.1 <recipient>: Recipient address rejected). The addresses are in MailError.refused.` |
| certificato TLS non valido, porta e cifratura sbagliate | `False` | `smtp (...): TLS error (...). Port 465: MAIL_SSL=true; port 587: ...` |

Il messaggio di `MailError` non contiene mai gli indirizzi dei destinatari, perché finisce nel
log (lo scrive il worker, il comando `remige`, o il tuo codice): sono dati personali. La risposta
del server resta, con il codice e il motivo, ma ogni indirizzo a cui stavi mandando l'email
diventa `<recipient>`. Il tuo mittente e il nome del server restano: servono per capire
l'errore. L'eccezione di `smtplib` non gli resta attaccata (`raise ... from None`): contiene gli
indirizzi (`SMTPRecipientsRefused: {'ada@example.com': ...}`), e un traceback la stamperebbe nel
log e nei job falliti. Se il server rifiuta tutti i destinatari, gli indirizzi sono in `refused`
(vuoto per gli altri errori):

```python
try:
    self.mailer.send(email)
except MailError as error:
    for address in error.refused:
        ...  # ad esempio: segna l'indirizzo come non valido
```

Con `queue()` i `temporary=True` vengono riprovati, gli altri no. Con `send()` decidi tu:

```python
from remige.modules.mail import MailError

try:
    self.mailer.send(email)
except MailError as error:
    if error.temporary:
        ...  # riprova più tardi, o metti in coda
    else:
        ...  # avvisa: c'è da correggere qualcosa
```

Se il server rifiuta **alcuni** destinatari e accetta gli altri, l'email parte e `send()` non
solleva niente: quanti sono finisce in una riga `ERROR` del log, e gli indirizzi nell'evento
[`MailSent`](#eventi-mailsending-e-mailsent) (`refused`).

### Nel log

Il mailer scrive nel [log](logging.md), nel logger `remige.mail`, una riga
`Email "<subject>": <status>`:

```text
INFO     remige.mail: Email "Confirm your subscription": sent with smtp (smtp.example.com:587) in 120 ms, 1 recipient
INFO     remige.mail: Email "Confirm your subscription": saved to storage/mail/20261215-103000-123456-confirm-your-subscription.eml (MAIL_DRIVER=file, not sent)
INFO     remige.mail: Email "Offers": stopped by a MailSending listener, not sent
WARNING  remige.mail: Email "Invoice": sending with smtp (smtp.example.com:587) failed, trying the next one: timeout
ERROR    remige.mail: Email "Invoice": 1 recipient refused by the server (the addresses are in MailSent.refused)
```

| Riga | Livello |
|---|---|
| inviata con SMTP | `INFO` |
| salvata in un file (`MAIL_DRIVER=file`), fermata da un listener | `INFO` |
| un server del [failover](#failover-un-server-di-riserva) non riesce, prova il successivo | `WARNING`: se il successivo riesce, l'email parte; se non riesce nessuno, arriva `MailError` (sotto) |
| alcuni destinatari rifiutati | `ERROR`: per loro l'email non parte |

"Sent" e "refused" dicono quanti destinatari, non chi: gli indirizzi sono dati personali,
e i log si conservano a lungo e finiscono spesso in servizi esterni. Per ritrovare un'email
bastano l'oggetto e l'orario; chi è stato rifiutato lo dice l'evento `MailSent`.

Con [`LOG_FORMAT=json`](logging.md#il-formato-testo-o-json) ogni riga porta anche i suoi campi:
`event.name` (`remige.mail.sent`, `remige.mail.refused`, ...), l'oggetto, il transport, la
durata in millisecondi, quanti destinatari. "Le email più lente di 5 secondi di oggi" diventa
un filtro su `remige.mail.duration_ms`. Tutti i campi sono nella
[tabella del log](logging.md#i-campi-di-remige).

**Un'email che non parte non ha una riga del mailer:** c'è `MailError`, e la scrive nel log
chi la riceve, una volta sola.

- In coda: il worker, `Job SendMail "Invoice": failed ...` (`WARNING` se riprova, `ERROR`
  all'ultimo tentativo, con il traceback).
- Con `send()` in una richiesta web, se non la gestisci: il server web (uvicorn), con la
  risposta 500.
- Se la gestisci con `except MailError`: tu, se ti serve, con `log.exception(...)`.

Se la scrivesse anche il mailer, vedresti ogni errore due volte.

## I trasporti: `MAIL_DRIVER`

Il trasporto è chi consegna l'email. Il codice dell'applicazione non cambia: cambia
`MAIL_DRIVER`.

| `MAIL_DRIVER` | Trasporto | Quando |
|---|---|---|
| `log` (default) | `LogTransport`: scrive l'email nel log, non la invia | sviluppo |
| `file` | `FileTransport`: salva ogni email in un file `.eml` | sviluppo, per vedere l'HTML |
| `smtp` | `SmtpTransport`: invia via SMTP | produzione |
| `failover` | `FailoverTransport`: più trasporti in ordine | produzione, con un server di riserva |

### `log`

Non invia niente: scrive nel log dell'applicazione ([sempre acceso](logging.md#sempre-acceso))
chi, cosa e quali allegati, poi il testo:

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

Salva ogni email in un file `.eml` in `MAIL_PATH` (default `storage/mail`), con un nome che
inizia con data e ora: `20261212-093015-120394-your-march-invoice.eml`. Un `.eml` si apre
con un doppio clic in Thunderbird, Outlook o Apple Mail, e mostra l'email **vera**: l'HTML, le
immagini, gli allegati. Il file contiene anche `Bcc`, che nell'email inviata non c'è, così puoi
controllare anche i destinatari nascosti.

```dotenv title=".env"
MAIL_DRIVER=file
MAIL_PATH=storage/mail
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Un server di posta finto per lo sviluppo</span>


Per vedere le email in una pagina web, come le vedrebbe chi le riceve, usa
[Mailpit](https://mailpit.axllent.org/): un piccolo server SMTP che non consegna niente e
mostra tutto quello che riceve. `docker run -p 1025:1025 -p 8025:8025 axllent/mailpit`,
poi `MAIL_DRIVER=smtp`, `MAIL_HOST=localhost`, `MAIL_PORT=1025`, `MAIL_STARTTLS=false`, e
apri `http://localhost:8025`. Remige lo usa nei suoi test di integrazione.

</div>
</div>

### `smtp`

SMTP è il protocollo standard per inviare email: lo offrono tutti i provider (Amazon SES,
Postmark, Mailgun, Brevo, SendGrid, Gmail e Google Workspace, Microsoft 365, Aruba...) e i
server di posta aziendali.

```dotenv title=".env"
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_PORT=587
MAIL_USERNAME=noreply@shop.com
MAIL_PASSWORD=...
MAIL_FROM="Shop <noreply@shop.com>"
```

| Impostazione | Default | Cosa fa |
|---|---|---|
| `MAIL_HOST` | obbligatoria | il server SMTP |
| `MAIL_PORT` | `587` | la porta: `587` con STARTTLS, `465` con `MAIL_SSL=true` |
| `MAIL_USERNAME` / `MAIL_PASSWORD` | nessuno | le credenziali; senza utente non fa il login |
| `MAIL_STARTTLS` | `true` | apre la connessione e poi la cifra (porta 587) |
| `MAIL_SSL` | `false` | connessione cifrata dall'inizio (porta 465) |
| `MAIL_TIMEOUT` | `10` | i secondi di attesa del server, prima di `MailError` |
| `MAIL_KEEPALIVE` | `0` | i secondi per cui tenere aperta la connessione dopo un invio, per riusarla (vedi sotto) |
| `MAIL_INSECURE_LOGIN` | `false` | vedi sotto |

**587 o 465?** Sono due modi di cifrare la stessa cosa: sulla 587 la connessione parte in chiaro
e diventa cifrata con il comando STARTTLS prima di qualsiasi dato; sulla 465 è cifrata dal
primo byte. Vanno bene entrambe: usa quella che indica il tuo provider. La **25** invece è la
porta tra server di posta: molti cloud la bloccano in uscita (Google Cloud sempre, AWS e Azure
di solito), e non serve a un'applicazione.

Il certificato del server viene sempre verificato: `MAIL_HOST` deve essere il nome scritto nel
certificato (`smtp.example.com`, non il suo indirizzo IP).

#### Quanto costa una connessione

Inviare un'email via SMTP è una piccola conversazione con il server: la connessione TCP, il
saluto (`EHLO`), `STARTTLS` con l'handshake TLS, di nuovo il saluto, il login, poi mittente,
destinatari, contenuto e `QUIT`. Sono una decina di scambi: con un provider a 20-30 ms di
distanza, 200-400 ms prima ancora di trasmettere l'email, più il lavoro della cifratura su
entrambi i lati. Per l'email stessa, una volta connessi, bastano pochi scambi.

Quante connessioni apre Remige:

| Come invii | Connessioni |
|---|---|
| `send(email)` | una, aperta per quell'email e chiusa subito dopo |
| `send_many([...])`, es. 5 email | **una sola** per tutte e 5: resta aperta finché l'ultima è partita, poi si chiude |
| `queue(email)` | una per email: ogni job `SendMail` è un invio a sé |
| `send_many` con `MAIL_DRIVER=failover` | una per server: se il primo cade, le email successive restano sulla riserva |
| qualsiasi invio, con `MAIL_KEEPALIVE=30` | una, riusata finché arrivano email a meno di 30 secondi l'una dall'altra |

Perché la connessione non resta sempre aperta: i server chiudono quelle ferme (dopo pochi
minuti, a volte secondi), limitano quante ognuno può tenerne aperte, e una connessione caduta si
scopre solo al prossimo invio. Per qualche email al minuto il costo di riconnettersi è
trascurabile; per un gruppo di email da inviare insieme c'è `send_many`.

#### Riusare la connessione: `MAIL_KEEPALIVE`

La via di mezzo: tenere la connessione aperta **per poco** dopo un invio, e riusarla se arriva
un'altra email nel frattempo.

```dotenv title=".env del worker"
MAIL_KEEPALIVE=30
```

Dove serve di più: **nel worker della coda**. Ogni `queue(email)` è un job, e il worker li
esegue uno dopo l'altro: 50 email in coda, con `MAIL_KEEPALIVE=30`, partono su una connessione
sola invece che su 50. Nell'applicazione web serve meno (le email partono di rado, e quasi
sempre in coda); di default è `0`, cioè spento: ogni invio ha la sua connessione, come prima.

Come funziona, passo per passo:

1. dopo un invio la connessione resta aperta, e parte un conto alla rovescia di
   `MAIL_KEEPALIVE` secondi;
2. se arriva un'altra email prima della fine, Remige manda `NOOP` ("ci sei ancora?", un solo
   scambio) e, se il server risponde, invia sulla stessa connessione. Il conto riparte;
3. se il server l'ha chiusa nel frattempo, il `NOOP` non riceve risposta: Remige ne apre una
   nuova e invia lì. **Nessuna email parte due volte**, perché il controllo avviene prima di
   inviare qualsiasi cosa;
4. se nessuna email arriva entro `MAIL_KEEPALIVE` secondi, la connessione si chiude (con
   `QUIT`, come si deve);
5. dopo 100 email la connessione si riapre comunque: alcuni server limitano quante email si
   possono inviare su una connessione;
6. dopo un errore (un destinatario rifiutato, un server occupato) la connessione si chiude e la
   prossima email ne apre una nuova: dopo un errore lo stato della conversazione non è sicuro;
7. quando un comando `remige` finisce (anche `queue:work`, quando si ferma per un deploy o un
   Ctrl+C) la connessione si chiude con `QUIT`, insieme agli altri servizi
   ([`app.shutdown()`](console.md#eseguirlo-con-remige)). In un processo tuo
   chiama `app.shutdown()` alla fine. Il conto alla rovescia non tiene mai in vita il processo.

Altri dettagli: due thread che inviano insieme (con `send_async`) si mettono in fila sulla
stessa connessione, perché `smtplib` non regge due invii contemporanei; un processo figlio non
usa mai la connessione aperta dal padre. Quanto tenerla: meno del tempo dopo cui il tuo server
chiude le connessioni ferme. 30 secondi vanno bene quasi ovunque; oltre i 60 il guadagno è poco
e la connessione rischia solo di essere chiusa dal server. Con il failover vale per server:
`MAIL_BACKUP_KEEPALIVE`.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Niente password in chiaro</span>


Con un utente, la connessione deve essere cifrata (STARTTLS o SSL): il login senza
cifratura è **rifiutato** all'avvio, perché la password viaggerebbe in chiaro sulla rete.
Solo per un server di posta locale di sviluppo che lo richiede, imposta
`MAIL_INSECURE_LOGIN=true`.

</div>
</div>

### `failover`: un server di riserva

Con `MAIL_DRIVER=failover` il `Mailer` prova i trasporti di `MAIL_FAILOVER` in ordine: se il
primo non riesce, il secondo, e così via. `smtp` è il server di `MAIL_HOST`; ogni altro nome è
un altro server SMTP, con le sue impostazioni con il nome nel mezzo:

```dotenv title=".env"
MAIL_DRIVER=failover
MAIL_FAILOVER=smtp,backup,log

# il primo: Amazon SES
MAIL_HOST=email-smtp.eu-west-1.amazonaws.com
MAIL_USERNAME=...
MAIL_PASSWORD=...

# la riserva: un altro provider
MAIL_BACKUP_HOST=smtp.postmarkapp.com
MAIL_BACKUP_USERNAME=...
MAIL_BACKUP_PASSWORD=...
```

`MAIL_BACKUP_PORT`, `MAIL_BACKUP_STARTTLS`, `MAIL_BACKUP_SSL`, `MAIL_BACKUP_TIMEOUT`,
`MAIL_BACKUP_KEEPALIVE` e `MAIL_BACKUP_INSECURE_LOGIN` funzionano come quelle senza il nome. `log` o `file` in fondo
alla lista non inviano, ma tengono traccia del contenuto se tutti i server sono giù. Un errore
nel messaggio (`InvalidMessage`) non passa al successivo, perché sarebbe uguale; se nessuno
riesce, `MailError` riporta gli errori di tutti, ognuno con il nome del suo server:

```text
No transport sent the email. smtp (email-smtp.eu-west-1.amazonaws.com:587): no reply within 10 s.; backup (smtp.postmarkapp.com:587): the server replied 421 try again later.
```

Con `send_many`, se il primo server cade, le email successive vanno direttamente alla riserva,
con una connessione sola.

### In staging: `MAIL_TO_OVERRIDE`

In un ambiente di prova con una copia dei dati veri, un'email partita per sbaglio arriverebbe a
un cliente vero. Con `MAIL_TO_OVERRIDE` **tutte** le email vanno solo agli indirizzi indicati:

```dotenv title=".env"
MAIL_TO_OVERRIDE=qa@shop.com, dev@shop.com
```

`to`, `cc` e `bcc` vengono sostituiti; i destinatari originali restano visibili nelle
intestazioni `X-Remige-Original-To` e `X-Remige-Original-Cc`, per controllare a chi sarebbe
andata. Vale anche per le email in coda: l'override si applica quando il worker invia.

## Eventi: `MailSending` e `MailSent`

Con il modulo [Eventi](events.md) attivo (`EventsProvider`) il `Mailer` lancia due eventi:

- **`MailSending`**, prima dell'invio: un listener può **cambiare** l'email
  (`event.message = replace(event.message, ...)`) o **fermarla** (`event.cancel()`, e
  `send()` restituisce `None`);
- **`MailSent`**, dopo: `event.message` è l'email partita, `event.refused` i destinatari
  rifiutati dal server mentre accettava gli altri.

Usi tipici: aggiungere `[STAGING]` all'oggetto fuori dalla produzione, bloccare le email verso
gli indirizzi che hanno chiesto di non riceverne più, registrare ogni invio nel database.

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


# le righe di log senza la data, così l'output qui sotto è sempre lo stesso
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

L'email bloccata lascia una riga nel log, e `send` restituisce `None`.

I listener vanno nel dizionario `listen` di un provider, come ogni evento. Cambiare o fermare
l'email funziona con i listener eseguiti subito: uno `queued` riceve una copia, troppo tardi.
Con `send_async`, i listener `async` vengono attesi.

## Controllare l'invio: `remige mail:test`

Dopo aver configurato SMTP, o dopo un deploy, il primo controllo:

```text
$ remige mail:test you@example.com
Sending to you@example.com with smtp (smtp.example.com:587)...
2026-12-15 10:30:00,412 INFO     remige.mail: Email "Test email from Shop": sent with smtp (smtp.example.com:587) in 230 ms, 1 recipient
Sent. If it does not arrive, check the spam folder too.
Message-ID: <4f0c9e2b8a1d4c7e9f3a6b5d2c1e0f9a@shop.com>
```

Invia **subito**, senza coda, un'email con il nome dell'applicazione, l'ambiente e il trasporto
usato. `--subject` cambia l'oggetto. Con `MAIL_DRIVER=log` o `file` lo dice ("it did not
really leave"), e con `MAIL_TO_OVERRIDE` dice dove è andata. Se l'invio non riesce scrive il
`MailError` nel log (`Command mail:test failed: smtp (...): username and password refused...`)
ed esce con codice `1`.

Per un controllo continuo, il server SMTP può entrare nei controlli di
[Salute](health.md#mail) con `HEALTH_MAIL=true`.

## Nei test

`FakeMailer` tiene le email invece di inviarle. Mettilo al posto del `Mailer` e controlla cosa è
partito:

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
    assert welcome.text == "Hi Ada!"  # ricavato dall'HTML, come nell'invio vero
    assert [a.filename for a in welcome.attachments] == ["guide.pdf"]
    mailer.assert_queued(subject="How's it going?", times=1)
    assert mailer.queued[0].delay == 86400


test_sign_up()
```

Le email sono in `sent` e `queued` (`QueuedMail`: `message`, `delay`, `queue`); le
verifiche sono nella [tabella delle funzioni](#inviare-subito-in-coda-a-gruppi).

Le email del `FakeMailer` sono **preparate** come quelle vere (mittente predefinito,
`message_id`, testo dall'HTML), così il test vede quello che vedrebbe chi le riceve; gli
allegati da file e Storage non vengono letti. Quando un controllo fallisce, il messaggio elenca
le email che ci sono:
`Expected an email sent to bob@example.com with subject 'Hi': found none. There are: 'Welcome!' to ada@example.com.`
Vedi anche [Testare un'applicazione](../getting-started/testing.md).

## Le API HTTP dei provider

Remige invia con **SMTP**, che tutti i provider offrono. Molti servizi di invio (Amazon SES,
Postmark, Mailgun, SendGrid, Resend, Brevo) hanno anche un'**API HTTP**: invece di parlare SMTP
con il loro server, l'applicazione manda una richiesta HTTPS con l'email in JSON:

```text
POST https://api.provider-x.com/v1/email
Authorization: Bearer <key>
Content-Type: application/json

{"from": "noreply@shop.com", "to": ["ada@example.com"], "subject": "Welcome!", "html": "<p>Hi</p>"}
```

**Cosa danno in più rispetto a SMTP:**

- **velocità**: una richiesta HTTPS invece della conversazione SMTP (saluto, cifratura, login,
  mittente, destinatari, dati): conta con molte email;
- **le funzioni del provider**: tag e statistiche, template salvati da loro, invio programmato,
  tracciamento di aperture e clic, webhook che avvisano l'applicazione quando un'email rimbalza
  o viene segnalata come spam;
- **passa ovunque passi HTTPS**: alcune reti aziendali e alcuni hosting chiudono le porte SMTP.

**Cosa costano:**

- **ogni provider ha la sua API**: un trasporto per Postmark non funziona con SES. Cambiare
  provider vuol dire cambiare codice, con SMTP solo il `.env`;
- **serve il loro client**, o le richieste HTTP scritte a mano, e seguirne i cambiamenti;
- le stesse funzioni di base: SMTP consegna le stesse email, con gli stessi allegati, e quasi
  tutti i provider leggono tag e opzioni anche da intestazioni SMTP.

Per questo Remige non include trasporti HTTP: `smtp` funziona con tutti, e chi vuole l'API del
suo provider scrive un trasporto suo. Bastano poche decine di righe.

### Un trasporto per il provider X, passo per passo

**1. Leggi la documentazione dell'API** del provider e trova: l'indirizzo per inviare, come si
autentica (di solito una chiave in un'intestazione), i campi del JSON, come si mandano gli
allegati (di solito in base64), i codici di errore.

**2. Scrivi il trasporto**: una classe con un metodo `send(message)`. Riceve un `Message`
**pronto**: mittente impostato, testo ricavato dall'HTML, `message_id` assegnato, allegati già
letti in `attachment.content`. Qui l'API immaginaria del "provider X":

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
                    "content_id": a.content_id,  # None per gli allegati normali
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
            # 429 (troppe richieste) e 5xx (errore loro): riprovare ha senso; 4xx: dati sbagliati
            retry = error.code == 429 or error.code >= 500
            raise MailError(f"provider X: {error.code} {detail}", temporary=retry) from error
        except OSError as error:  # rete, DNS, timeout
            raise MailError(f"provider X unreachable: {error}", temporary=True) from error

    def describe(self) -> str:
        return "provider X (HTTP API)"
```

**3. Gli errori**: trasforma quelli del provider in `MailError`, con `temporary=True` solo
quando riprovare può funzionare. È quello che decide se un'email in coda viene riprovata (vedi
[Gli errori](#gli-errori)). `describe()` è il nome mostrato da `remige mail:test` e nei
messaggi di errore.

**4. Registralo** con un provider tuo, **dopo** `MailProvider`: il `Mailer` registrato per
ultimo vince. `Mailer(...)` riceve il trasporto e le stesse impostazioni di quello incluso:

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
        app=app,  # per eventi, coda e allegati dallo Storage
    )


class ProviderXMailProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Mailer, provider_x_mailer)
```

```python title="bootstrap/app.py"
ENABLED_PROVIDERS = [
    MailProvider,          # il modulo: comandi, impostazioni, e il Mailer sostituito qui sotto
    QueueProvider,
    ProviderXMailProvider,
    AppProvider,
]
```

Tutto il resto funziona uguale: `queue()`, gli eventi, `FakeMailer` nei test, `remige mail:test`.
Per tenere SMTP come riserva, un failover:
`FailoverTransport([ProviderXTransport(...), smtp_from_config(config)])`.

**5. Provalo senza inviare**: la parte che conta è la traduzione del `Message` nei campi
dell'API, e si controlla senza rete:

<!-- test: run and compare -->
```python title="example.py"
import base64
import json

from remige.modules.mail import Attachment, Mailer, Message, Transport


class ProviderXTransport(Transport):  # come sopra, solo payload() per l'esempio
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

`mailer.prepare(email)` restituisce l'email come la riceverebbe il trasporto (mittente,
`message_id`, testo), tranne gli allegati da file e Storage, che legge solo l'invio vero.

**6. Una prova vera**, con la chiave di prova del provider (quasi tutti ne hanno una che non
consegna davvero): `remige mail:test you@example.com`.

## Arrivare nella posta in arrivo

Un'email partita non è un'email arrivata: Gmail, Outlook e gli altri decidono se metterla in
arrivo, nello spam o rifiutarla. Quasi tutto si decide fuori dal codice, nel DNS del dominio
del mittente e nel pannello del provider:

- **SPF**: un record DNS che elenca i server autorizzati a inviare per il tuo dominio. Il
  provider ti dice cosa scrivere (es. `include:amazonses.com`);
- **DKIM**: una firma su ogni email, con una chiave pubblicata nel DNS. La firma la mette il
  provider; tu pubblichi i record che ti dà;
- **DMARC**: un record DNS che dice cosa fare delle email che non passano SPF e DKIM (si parte
  da `p=none`, solo per ricevere i rapporti);
- **un mittente del tuo dominio** (`noreply@shop.com`), lo stesso verificato dal provider:
  è anche il motivo per cui `MAIL_FROM` va sempre impostato.

Dal 2024 Gmail e Yahoo li chiedono a chi invia molte email (Gmail: più di 5.000 al giorno verso
i suoi indirizzi), insieme alla [disiscrizione con un clic](#intestazioni-disiscrizione-e-tag)
per le email promozionali e a poche segnalazioni come spam (sotto lo 0,3%); dal 2025 anche
Outlook.com. Per chi invia poco sono comunque la differenza tra posta in arrivo e spam.

Remige fa la sua parte: ogni email ha `Date`, un `Message-ID` del dominio del mittente, la
parte di testo accanto all'HTML, gli indirizzi e le intestazioni codificati come vuole lo
standard, e `unsubscribe` per le newsletter.

## Cosa non fa

Alcune cose sono del provider, o di librerie fatte apposta:

- **la firma DKIM**: la mette il provider o il server di posta (sopra);
- **il tracciamento** di aperture e clic, **i rimbalzi** e **le segnalazioni di spam**: li
  danno i provider, con le loro statistiche e i webhook;
- **ricevere** e leggere le email in arrivo;
- **le liste delle newsletter**, gli iscritti e le campagne;
- **l'inlining del CSS** (spostare le regole di `<style>` nello `style` di ogni elemento):
  scrivi tu gli stili in `style`, oppure usa uno strumento che lo fa prima di passare l'HTML.
