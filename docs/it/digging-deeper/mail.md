# Mail

Il modulo mail invia email con un servizio solo, `Mailer`, che non sa **come** partono: lo
decide `MAIL_DRIVER`. In sviluppo le email finiscono nel log o in file da aprire con un doppio
clic, in produzione partono via SMTP, nei test restano in una lista.

Cosa sa fare:

- testo e HTML insieme, con il testo **ricavato dall'HTML** se non lo scrivi;
- destinatari in `to`, `cc` (copia) e `bcc` (copia nascosta), `reply_to`, nomi con accenti,
  domini internazionali;
- allegati da memoria, da file o dallo [Storage](storage.md), con il **tipo giusto** indovinato
  dal nome (`fattura.pdf` → `application/pdf`), inviti di calendario, immagini dentro l'HTML;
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

Con `MailProvider` puoi chiedere `Mailer` e hai il comando `remige mail:test`. All'avvio
controlla le impostazioni `MAIL_*`: un `MAIL_FROM` che non è un indirizzo, o `MAIL_DRIVER=smtp`
senza `MAIL_HOST`, fermano `Application(...)` subito, non alla prima email. Senza
`MailProvider`, un servizio che chiede `Mailer` si ferma con un messaggio che dice di
aggiungerlo, e in quale file.

Poi, nel `.env`, almeno il mittente:

```dotenv title=".env"
MAIL_FROM="Negozio <noreply@negozio.it>"
```

## Inviare un'email

Chiedi `Mailer` nel costruttore e passagli un `Message`:

```python
from remige.modules.mail import Mailer, Message


class Benvenuto:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def invia(self, email: str, nome: str) -> None:
        self.mailer.send(
            Message(
                to=f"{nome} <{email}>",
                subject="Benvenuta!",
                html=f"<p>Ciao <b>{nome}</b>, grazie per esserti registrata.</p>",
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

!!! warning "HTML e dati degli utenti"

    In `html=f"...{nome}..."` il nome finisce dentro l'HTML così com'è: se arriva da un utente,
    passalo prima da `html.escape(nome)` (libreria standard), come in una pagina web. Il testo
    semplice e l'oggetto non hanno questo problema.

## Il messaggio

`Message` è immutabile e **si controlla da solo quando lo crei**: un indirizzo senza `@`, un
oggetto che va a capo o un'intestazione vietata danno subito `InvalidMessage`, con un messaggio
che dice cosa correggere. Così l'errore esce nel punto del codice che lo causa, non in un worker
cinque minuti dopo.

<!-- test: esegui e confronta -->
```python
from remige.modules.mail import Attachment, Message

email = Message(
    to=["Ada Lovelace <ada@example.com>", "alan@example.com"],
    cc="contabilita@example.com",
    bcc="archivio@example.com",
    reply_to="supporto@example.com",
    subject="La tua fattura di marzo",
    html="<h1>Fattura</h1><p>Ciao Ada, la trovi in <a href='https://negozio.it/f/7'>area clienti</a>.</p>",
    attachments=[Attachment("fattura-marzo.pdf", b"%PDF-1.7 ...")],
)

print(email.to)
print(email.recipients)
print(email.text)
print(email.attachments[0].mimetype)
```

```text
(Address(email='ada@example.com', name='Ada Lovelace'), Address(email='alan@example.com', name=''))
['ada@example.com', 'alan@example.com', 'contabilita@example.com', 'archivio@example.com']
Fattura

Ciao Ada, la trovi in area clienti (https://negozio.it/f/7).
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
| `headers` | altre intestazioni, es. `{"X-Campagna": "marzo"}` | nessuna |
| `unsubscribe` | il link per disiscriversi (`https://` e/o `mailto:`) | nessuno |
| `tags` | etichette tue, es. `["fatture"]` | nessuna |
| `message_id` | l'identificativo unico `<...@dominio>` | lo crea il `Mailer` |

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
  (`Négozio Più <noreply@negozio.it>`): nell'email vengono codificati come vuole lo standard.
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

<!-- test: esegui e confronta -->
```python
from remige.modules.mail import html_to_text

print(
    html_to_text(
        """
        <style>p { color: #333 }</style>
        <h1>Ordine confermato</h1>
        <p>Ciao Ada, il tuo ordine <b>#1042</b> &egrave; in preparazione.</p>
        <ul><li>2 &times; Caffè in grani</li><li>1 &times; Moka</li></ul>
        <p>Seguilo <a href="https://negozio.it/ordini/1042">qui</a>.<br>
        Domande? <a href="mailto:aiuto@negozio.it">Scrivici</a>.</p>
        <img src="cid:logo" alt="Negozio">
        """
    )
)
```

```text
Ordine confermato

Ciao Ada, il tuo ordine #1042 è in preparazione.

- 2 × Caffè in grani
- 1 × Moka

Seguilo qui (https://negozio.it/ordini/1042).
Domande? Scrivici (aiuto@negozio.it).

Negozio
```

Paragrafi e titoli diventano righe separate da una riga vuota, `<br>` va a capo, gli elenchi
diventano righe con `-` (o `1.`, `2.`), i link si scrivono per intero, le immagini lasciano il
loro `alt`, stili e script spariscono. Se vuoi un testo diverso, scrivilo tu in `text`: vince il
tuo.

!!! tip "L'HTML delle email non è quello delle pagine web"

    I programmi di posta capiscono meno HTML dei browser: Outlook per Windows, per esempio, usa
    il motore di Word. Per un'email che si vede bene ovunque: layout con le tabelle, stili
    scritti nell'attributo `style` di ogni elemento (non in `<style>`), larghezza intorno ai
    600 pixel, niente JavaScript (viene sempre tolto) e immagini con `alt`.

### Allegati

Un `Attachment` ha un nome di file e un contenuto, da una di tre fonti:

```python
from remige.modules.mail import Attachment

Attachment("report.csv", dati_csv)                      # 1. byte in memoria (anche un testo)
Attachment.from_path("export/marzo.xlsx")               # 2. un file sul disco, letto all'invio
Attachment.from_storage("fatture/2026/marzo.pdf")       # 3. un file dello Storage, letto all'invio
Attachment.from_path("tmp/a8f3.pdf", "fattura.pdf")     # con un altro nome per chi riceve
```

`from_path` controlla subito che il file esista. `from_storage` vuole lo
[Storage](storage.md) attivo (`StorageProvider`), e legge il file solo quando l'email parte.

**Il tipo del file** (`application/pdf`, `image/png`...) dice al programma di posta cosa è
l'allegato. Se manca, Remige lo ricava dal nome; se il nome non ha un'estensione che conosce,
guarda i primi byte (PDF, PNG, JPEG, GIF, WebP); se ancora non lo sa, usa
`application/octet-stream`, cioè "dati qualunque".

<!-- test: esegui e confronta -->
```python
from remige.modules.mail import Attachment

for nome in ["fattura.pdf", "note.txt", "clienti.csv", "invito.ics", "contratto.docx",
             "conti.xlsx", "foto.HEIC", "backup.tar.gz", "senza-estensione"]:
    print(f"{nome:<18} {Attachment(nome, b'...').mimetype}")
print(f"{'scansione':<18} {Attachment('scansione', b'%PDF-1.7 ...').mimetype}")
```

```text
fattura.pdf        application/pdf
note.txt           text/plain
clienti.csv        text/csv
invito.ics         text/calendar
contratto.docx     application/vnd.openxmlformats-officedocument.wordprocessingml.document
conti.xlsx         application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
foto.HEIC          image/heic
backup.tar.gz      application/gzip
senza-estensione   application/octet-stream
scansione          application/pdf
```

Perché conta: con il tipo giusto Gmail, Outlook e la Mail di iPhone mostrano l'anteprima di
PDF e immagini e offrono "apri con...". Con un tipo generico alcuni mostrano solo un file da
scaricare, e i filtri di alcune aziende mettono in quarantena gli allegati generici. Puoi
sempre scegliere tu: `Attachment("dati.bin", contenuto, "application/x-mio")`.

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
`application/octet-stream`. Le maiuscole non contano (`FOTO.JPG`).

Per un'estensione che Remige non conosce, aggiungila alla tabella una volta, per esempio nel
`boot()` di un tuo provider:

<!-- test: esegui e confronta -->
```python
from remige.modules.mail import MIME_TYPES, Attachment, guess_mimetype

print(guess_mimetype("archivio.tar.gz"))
print(guess_mimetype("pianta.dwg"))
MIME_TYPES[".dwg"] = "image/vnd.dwg"  # vale per tutta l'applicazione
print(Attachment("pianta.dwg", b"...").mimetype)
```

```text
application/gzip
application/octet-stream
image/vnd.dwg
```

`guess_mimetype(nome, contenuto)` è la funzione che usa `Attachment`: puoi chiamarla anche tu.

Altri dettagli fatti per te:

- **i file di testo** (`.txt`, `.csv`, `.ics`...) in UTF-8 vengono marcati `charset=utf-8`,
  così gli accenti arrivano giusti. Se il file è in un'altra codifica, dillo:
  `Attachment("vecchio.csv", dati, "text/csv; charset=latin-1")`;
- **gli inviti di calendario** (`.ics` con `METHOD:REQUEST`) ricevono `method=REQUEST` nel tipo:
  senza, Gmail e Outlook li mostrano come un file e non come un invito con i pulsanti
  "Sì / No / Forse";
- **i nomi con accenti o spazi** (`ricevuta di marzo è.pdf`) vengono codificati come vuole lo
  standard. Un nome con `/` o `\` invece è un errore: è il nome di un file, non un percorso.

!!! warning "Con la coda, i file vanno nello Storage"

    Un'email messa in coda viene inviata dal worker, che può girare su un'altra macchina o in un
    altro pod. Un `Attachment.from_path("export/marzo.xlsx")` lì potrebbe non esserci; i byte in
    memoria (`Attachment("a.pdf", dati)`) invece finiscono interi nella tabella della coda. Per
    le email in coda usa `Attachment.from_storage(...)`, con uno Storage condiviso: nel job va
    solo il percorso, e il worker legge il file quando invia.

### Immagini dentro l'HTML

Un logo o un grafico mostrato **dentro** il testo, non nella lista degli allegati, è un
allegato *inline*: ha un nome (`content_id`) e l'HTML lo richiama con `cid:`:

```python
from remige.modules.mail import Attachment, Message

Message(
    to="ada@example.com",
    subject="Il tuo riepilogo",
    html='<p><img src="cid:logo" alt="Negozio" width="120"></p><p>Ecco il riepilogo...</p>',
    attachments=[Attachment.inline("logo", logo_png)],  # il tipo lo ricava dai byte: image/png
)
```

Rispetto a un'immagine su internet (`<img src="https://...">`) si vede anche quando il programma
di posta blocca le immagini esterne, e non dice a nessuno quando l'email è stata aperta. Pesa
però su ogni email: per immagini grandi, meglio un link.

### Intestazioni, disiscrizione e tag

**`headers`** aggiunge intestazioni tue:

```python
Message(..., headers={"X-Campagna": "fatture-marzo", "X-Priority": "1"})
```

Quelle che Remige scrive da sé non si impostano qui, e l'errore dice quale campo usare: `From`,
`To`, `Cc`, `Bcc`, `Reply-To`, `Subject`, `Message-ID`, `List-Unsubscribe` hanno il loro campo;
`Date`, `MIME-Version` e `Content-*` li scrive Remige. Ogni email ha sempre `Date` e un
`Message-ID` unico: chi li omette rischia di finire nello spam.

**`unsubscribe`** è il link per disiscriversi. Diventa l'intestazione `List-Unsubscribe`, che
Gmail, Outlook e Apple Mail mostrano come un pulsante "Annulla iscrizione" accanto al mittente:

```python
Message(..., unsubscribe="https://negozio.it/disiscriviti?t=4f0c9e")
Message(..., unsubscribe=["https://negozio.it/disiscriviti?t=4f0c9e", "mailto:disiscrivi@negozio.it"])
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

## Inviare: subito, in coda, a gruppi

| Metodo | Cosa fa | Restituisce |
|---|---|---|
| `send(email)` | invia adesso, e aspetta il server | l'email partita, o `None` se un listener l'ha fermata |
| `queue(email, delay=0)` | la mette in coda: la invia il worker | l'email, con il suo `message_id` |
| `send_many([...])` | invia adesso più email, con una connessione sola | le email partite |
| `await send_async(email)` | come `send`, da codice `async` | come `send` |
| `await queue_async(email)` | come `queue`, da codice `async` | come `queue` |

Prima di inviare, il `Mailer` **prepara** l'email: mette il mittente e il `reply_to`
predefiniti se mancano, assegna un `message_id` unico (con il dominio del mittente,
`<4f0c...@negozio.it>`), applica `MAIL_TO_OVERRIDE` e legge gli allegati da file e Storage.
L'email che restituisce è quella preparata: puoi salvarne il `message_id`, per esempio, per
collegare una risposta o un reclamo all'email che l'ha causata.

### In coda: `queue`

```python
self.mailer.queue(Message(to=cliente.email, subject="Fattura", html=html,
                          attachments=[Attachment.from_storage(percorso_pdf)]))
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

<!-- test: esegui e confronta -->
```python
from remige import Application, Config, MailProvider, QueueProvider
from remige.modules.mail import Mailer, Message, Transport


class Stampa(Transport):
    """Un trasporto per l'esempio: stampa invece di inviare."""

    def send(self, message: Message) -> None:
        print(f"inviata: {message.subject} → {', '.join(message.recipients)}")


config = Config({"MAIL_FROM": "noreply@negozio.it", "QUEUE_DRIVER": "sync"})
app = Application(providers=[MailProvider, QueueProvider], config=config)
app.instance(Mailer, Mailer(Stampa(), sender="noreply@negozio.it", app=app))

in_coda = app.resolve(Mailer).queue(Message(to="ada@example.com", subject="Benvenuta!", text="Ciao"))
print(in_coda.message_id.endswith("@negozio.it>"))
```

```text
inviata: Benvenuta! → ada@example.com
True
```

### A gruppi: `send_many`

```python
self.mailer.send_many([Message(to=c.email, subject="Novità di marzo", html=html) for c in clienti])
```

Con SMTP usa **una connessione sola**: per 200 email, un solo collegamento e un solo handshake
TLS invece di 200. Se un'email non parte, quelle prima sono già partite: il `MailError` dice
quante (`... (inviate 37 di 200 prima dell'errore)`). Per centinaia di email in produzione,
meglio un `queue()` per ognuna: ogni email ha i suoi tentativi.

### Da codice async

```python
async def conferma(self, ordine: Ordine) -> None:
    await self.mailer.send_async(Message(to=ordine.email, subject="Ordine confermato", html=...))
```

`send_async` invia in un thread, senza fermare l'event loop: le altre richieste continuano mentre
aspetta il server di posta. I listener `async` degli eventi vengono attesi. Con `send` da un
endpoint `async` di FastAPI, invece, tutta l'applicazione resterebbe ferma per l'invio.

## Gli errori

Due eccezioni, per due momenti diversi:

| Eccezione | Quando | Esempi |
|---|---|---|
| `InvalidMessage` | crei un'email sbagliata, o un allegato non si trova più | `'ada' non è un indirizzo email: manca la @...`, `L'oggetto non può andare a capo` |
| `MailError` | l'invio non riesce | il server non risponde, rifiuta le credenziali, il mittente o tutti i destinatari |

`MailError` ha `temporary`, che dice se riprovare più tardi può funzionare:

| Situazione | `temporary` | Messaggio (esempio) |
|---|---|---|
| server irraggiungibile, timeout, connessione chiusa | `True` | `smtp (smtp.example.com:587): nessuna risposta entro 10 s.` |
| il server risponde `4xx` (occupato, troppe email) | `True` | `smtp (...): il server ha risposto 451 riprova più tardi.` |
| credenziali sbagliate | `False` | `smtp (...): utente e password rifiutati (535 ...). Controlla MAIL_USERNAME e MAIL_PASSWORD.` |
| mittente non permesso | `False` | `smtp (...): mittente noreply@x.it rifiutato (553 ...). ... controlla MAIL_FROM.` |
| tutti i destinatari rifiutati con `5xx` | `False` | `smtp (...): tutti e 2 i destinatari rifiutati (550 5.1.1 <destinatario>: Recipient address rejected). Gli indirizzi sono in MailError.refused.` |
| certificato TLS non valido, porta e cifratura sbagliate | `False` | `smtp (...): errore TLS (...). Porta 465: MAIL_SSL=true; porta 587: ...` |

Il messaggio di `MailError` non contiene mai gli indirizzi dei destinatari, perché finisce nel
log (lo scrive il worker, il comando `remige`, o il tuo codice): sono dati personali. La risposta
del server resta, con il codice e il motivo, ma ogni indirizzo a cui stavi mandando l'email
diventa `<destinatario>`. Il tuo mittente e il nome del server restano: servono per capire
l'errore. Se il server rifiuta tutti i destinatari, gli indirizzi sono in `refused` (vuoto per
gli altri errori):

```python
try:
    self.mailer.send(email)
except MailError as errore:
    for indirizzo in errore.refused:
        ...  # ad esempio: segna l'indirizzo come non valido
```

Con `queue()` i `temporary=True` vengono riprovati, gli altri no. Con `send()` decidi tu:

```python
from remige.modules.mail import MailError

try:
    self.mailer.send(email)
except MailError as errore:
    if errore.temporary:
        ...  # riprova più tardi, o metti in coda
    else:
        ...  # avvisa: c'è da correggere qualcosa
```

Se il server rifiuta **alcuni** destinatari e accetta gli altri, l'email parte e `send()` non
solleva niente: quanti sono finisce in una riga `ERROR` del log, e gli indirizzi nell'evento
[`MailSent`](#eventi-mailsending-e-mailsent) (`refused`).

### Nel log

Il mailer scrive nel [log](logging.md), nel logger `remige.mail`, una riga
`Email "<oggetto>": <stato>`:

```text
INFO     remige.mail: Email "Conferma l'iscrizione": inviata con smtp (smtp.example.com:587) in 120 ms, 1 destinatario
INFO     remige.mail: Email "Conferma l'iscrizione": salvata in storage/mail/20261215-103000-123456-conferma-l-iscrizione.eml (MAIL_DRIVER=file, non inviata)
INFO     remige.mail: Email "Offerte": fermata da un listener di MailSending, non inviata
WARNING  remige.mail: Email "Fattura": invio con smtp (smtp.example.com:587) non riuscito, provo il successivo: timeout
ERROR    remige.mail: Email "Fattura": 1 destinatario rifiutato dal server (gli indirizzi sono in MailSent.refused)
```

| Riga | Livello |
|---|---|
| inviata con SMTP | `INFO` |
| salvata in un file (`MAIL_DRIVER=file`), fermata da un listener | `INFO` |
| un server del [failover](#failover-un-server-di-riserva) non riesce, prova il successivo | `WARNING`: se il successivo riesce, l'email parte; se non riesce nessuno, arriva `MailError` (sotto) |
| alcuni destinatari rifiutati | `ERROR`: per loro l'email non parte |

"Inviata" e "rifiutati" dicono quanti destinatari, non chi: gli indirizzi sono dati personali,
e i log si conservano a lungo e finiscono spesso in servizi esterni. Per ritrovare un'email
bastano l'oggetto e l'orario; chi è stato rifiutato lo dice l'evento `MailSent`.

Con [`LOG_FORMAT=json`](logging.md#il-formato-testo-o-json) ogni riga porta anche i suoi campi:
`event.name` (`remige.mail.sent`, `remige.mail.refused`, ...), l'oggetto, il transport, la
durata in millisecondi, quanti destinatari. "Le email più lente di 5 secondi di oggi" diventa
un filtro su `remige.mail.duration_ms`. Tutti i campi sono nella
[tabella del log](logging.md#i-campi-di-remige).

**Un'email che non parte non ha una riga del mailer:** c'è `MailError`, e la scrive nel log
chi la riceve, una volta sola.

- In coda: il worker, `Job SendMail "Fattura": fallito ...` (`WARNING` se riprova, `ERROR`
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
INFO     negozio: Email (non inviata, MAIL_DRIVER=log)
  Da:         Negozio <noreply@negozio.it>
  A:          Ada Lovelace <ada@example.com>
  Oggetto:    La tua fattura di marzo
  Allegato:   fattura-marzo.pdf (application/pdf, 48 KB)
  HTML:       sì, 1840 caratteri
  Message-ID: <4f0c9e2b8a1d4c7e9f3a6b5d2c1e0f9a@negozio.it>

Ciao Ada, la trovi in area clienti (https://negozio.it/f/7).
```

### `file`

Salva ogni email in un file `.eml` in `MAIL_PATH` (default `storage/mail`), con un nome che
inizia con data e ora: `20261212-093015-120394-la-tua-fattura-di-marzo.eml`. Un `.eml` si apre
con un doppio clic in Thunderbird, Outlook o Apple Mail, e mostra l'email **vera**: l'HTML, le
immagini, gli allegati. Il file contiene anche `Bcc`, che nell'email inviata non c'è, così puoi
controllare anche i destinatari nascosti.

```dotenv title=".env"
MAIL_DRIVER=file
MAIL_PATH=storage/mail
```

!!! tip "Un server di posta finto per lo sviluppo"

    Per vedere le email in una pagina web, come le vedrebbe chi le riceve, usa
    [Mailpit](https://mailpit.axllent.org/): un piccolo server SMTP che non consegna niente e
    mostra tutto quello che riceve. `docker run -p 1025:1025 -p 8025:8025 axllent/mailpit`,
    poi `MAIL_DRIVER=smtp`, `MAIL_HOST=localhost`, `MAIL_PORT=1025`, `MAIL_STARTTLS=false`, e
    apri `http://localhost:8025`. Remige lo usa nei suoi test di integrazione.

### `smtp`

SMTP è il protocollo standard per inviare email: lo offrono tutti i provider (Amazon SES,
Postmark, Mailgun, Brevo, SendGrid, Gmail e Google Workspace, Microsoft 365, Aruba...) e i
server di posta aziendali.

```dotenv title=".env"
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_PORT=587
MAIL_USERNAME=noreply@negozio.it
MAIL_PASSWORD=...
MAIL_FROM="Negozio <noreply@negozio.it>"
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
   ([`app.shutdown()`](../basics/console.md#eseguirlo-con-remige)). In un processo tuo
   chiama `app.shutdown()` alla fine. Il conto alla rovescia non tiene mai in vita il processo.

Altri dettagli: due thread che inviano insieme (con `send_async`) si mettono in fila sulla
stessa connessione, perché `smtplib` non regge due invii contemporanei; un processo figlio non
usa mai la connessione aperta dal padre. Quanto tenerla: meno del tempo dopo cui il tuo server
chiude le connessioni ferme. 30 secondi vanno bene quasi ovunque; oltre i 60 il guadagno è poco
e la connessione rischia solo di essere chiusa dal server. Con il failover vale per server:
`MAIL_RISERVA_KEEPALIVE`.

!!! danger "Niente password in chiaro"

    Con un utente, la connessione deve essere cifrata (STARTTLS o SSL): il login senza
    cifratura è **rifiutato** all'avvio, perché la password viaggerebbe in chiaro sulla rete.
    Solo per un server di posta locale di sviluppo che lo richiede, imposta
    `MAIL_INSECURE_LOGIN=true`.

### `failover`: un server di riserva

Con `MAIL_DRIVER=failover` il `Mailer` prova i trasporti di `MAIL_FAILOVER` in ordine: se il
primo non riesce, il secondo, e così via. `smtp` è il server di `MAIL_HOST`; ogni altro nome è
un altro server SMTP, con le sue impostazioni con il nome nel mezzo:

```dotenv title=".env"
MAIL_DRIVER=failover
MAIL_FAILOVER=smtp,riserva,log

# il primo: Amazon SES
MAIL_HOST=email-smtp.eu-west-1.amazonaws.com
MAIL_USERNAME=...
MAIL_PASSWORD=...

# la riserva: un altro provider
MAIL_RISERVA_HOST=smtp.postmarkapp.com
MAIL_RISERVA_USERNAME=...
MAIL_RISERVA_PASSWORD=...
```

`MAIL_RISERVA_PORT`, `MAIL_RISERVA_STARTTLS`, `MAIL_RISERVA_SSL`, `MAIL_RISERVA_TIMEOUT`,
`MAIL_RISERVA_KEEPALIVE` e `MAIL_RISERVA_INSECURE_LOGIN` funzionano come quelle senza il nome. `log` o `file` in fondo
alla lista non inviano, ma tengono traccia del contenuto se tutti i server sono giù. Un errore
nel messaggio (`InvalidMessage`) non passa al successivo, perché sarebbe uguale; se nessuno
riesce, `MailError` riporta gli errori di tutti, ognuno con il nome del suo server:

```text
Nessun trasporto ha inviato l'email. smtp (email-smtp.eu-west-1.amazonaws.com:587): nessuna risposta entro 10 s.; riserva (smtp.postmarkapp.com:587): il server ha risposto 421 riprova più tardi.
```

Con `send_many`, se il primo server cade, le email successive vanno direttamente alla riserva,
con una connessione sola.

### In staging: `MAIL_TO_OVERRIDE`

In un ambiente di prova con una copia dei dati veri, un'email partita per sbaglio arriverebbe a
un cliente vero. Con `MAIL_TO_OVERRIDE` **tutte** le email vanno solo agli indirizzi indicati:

```dotenv title=".env"
MAIL_TO_OVERRIDE=qa@negozio.it, sviluppo@negozio.it
```

`to`, `cc` e `bcc` vengono sostituiti; i destinatari originali restano visibili nelle
intestazioni `X-Remige-Original-To` e `X-Remige-Original-Cc`, per controllare a chi sarebbe
andata. Vale anche per le email in coda: l'override si applica quando il worker invia.

## Eventi: `MailSending` e `MailSent`

Con il modulo [Eventi](events.md) attivo (`EventsProvider`) il `Mailer` lancia due eventi:

- **`MailSending`**, prima dell'invio: un listener può **cambiare** l'email
  (`evento.message = replace(evento.message, ...)`) o **fermarla** (`evento.cancel()`, e
  `send()` restituisce `None`);
- **`MailSent`**, dopo: `evento.message` è l'email partita, `evento.refused` i destinatari
  rifiutati dal server mentre accettava gli altri.

Usi tipici: aggiungere `[STAGING]` all'oggetto fuori dalla produzione, bloccare le email verso
gli indirizzi che hanno chiesto di non riceverne più, registrare ogni invio nel database.

<!-- test: esegui e confronta -->
```python
from dataclasses import replace

from remige import Application, Config, EventsProvider, MailProvider, ServiceProvider
from remige.modules.mail import Mailer, MailSending, MailSent, Message, Transport

BLOCCATI = {"non-scrivermi@example.com"}


class Stampa(Transport):
    def send(self, message: Message) -> None:
        print(f"inviata: {message.subject}")


class PrefissoStaging:
    def handle(self, evento: MailSending) -> None:
        evento.message = replace(evento.message, subject=f"[STAGING] {evento.message.subject}")


class Blocca:
    def handle(self, evento: MailSending) -> None:
        if set(evento.message.recipients) & BLOCCATI:
            evento.cancel()


class Registra:
    def handle(self, evento: MailSent) -> None:
        print(f"registrata: {evento.message.message_id is not None}, rifiutati: {list(evento.refused)}")


class MailProviderApp(ServiceProvider):
    listen = {MailSending: [Blocca, PrefissoStaging], MailSent: [Registra]}


# le righe di log senza la data, così l'output qui sotto è sempre lo stesso
config = Config({"LOG_FORMAT": "%(levelname)-8s %(name)s: %(message)s"})
app = Application(providers=[EventsProvider, MailProvider, MailProviderApp], config=config)
app.instance(Mailer, Mailer(Stampa(), sender="noreply@negozio.it", app=app))

mailer = app.resolve(Mailer)
mailer.send(Message(to="ada@example.com", subject="Benvenuta!", text="Ciao"))
print(mailer.send(Message(to="non-scrivermi@example.com", subject="Offerte", text="...")))
```

```text
inviata: [STAGING] Benvenuta!
registrata: True, rifiutati: []
INFO     remige.mail: Email "Offerte": fermata da un listener di MailSending, non inviata
None
```

L'email bloccata lascia una riga nel log, e `send` restituisce `None`.

I listener vanno nel dizionario `listen` di un provider, come ogni evento. Cambiare o fermare
l'email funziona con i listener eseguiti subito: uno `queued` riceve una copia, troppo tardi.
Con `send_async`, i listener `async` vengono attesi.

## Controllare l'invio: `remige mail:test`

Dopo aver configurato SMTP, o dopo un deploy, il primo controllo:

```text
$ remige mail:test tu@example.com
Invio a tu@example.com con smtp (smtp.example.com:587)...
2026-12-15 10:30:00,412 INFO     remige.mail: Email "Email di prova da Negozio": inviata con smtp (smtp.example.com:587) in 230 ms, 1 destinatario
Inviata. Se non arriva, guarda anche nello spam.
Message-ID: <4f0c9e2b8a1d4c7e9f3a6b5d2c1e0f9a@negozio.it>
```

Invia **subito**, senza coda, un'email con il nome dell'applicazione, l'ambiente e il trasporto
usato. `--subject` cambia l'oggetto. Con `MAIL_DRIVER=log` o `file` lo dice ("non è partita
davvero"), e con `MAIL_TO_OVERRIDE` dice dove è andata. Se l'invio non riesce scrive il
`MailError` nel log (`Comando mail:test fallito: smtp (...): utente e password rifiutati...`)
ed esce con codice `1`.

Per un controllo continuo, il server SMTP può entrare nei controlli di
[Salute](health.md#mail) con `HEALTH_MAIL=true`.

## Nei test

`FakeMailer` tiene le email invece di inviarle. Mettilo al posto del `Mailer` e controlla cosa è
partito:

<!-- test: esegui -->
```python
from remige import Application, Config, MailProvider
from remige.modules.mail import Attachment, FakeMailer, Mailer, Message


class Registrazione:
    def __init__(self, mailer: Mailer) -> None:
        self.mailer = mailer

    def registra(self, email: str, nome: str) -> None:
        self.mailer.send(
            Message(
                to=f"{nome} <{email}>",
                subject="Benvenuta!",
                html=f"<p>Ciao {nome}!</p>",
                attachments=[Attachment("guida.pdf", b"%PDF-1.7")],
            )
        )
        self.mailer.queue(Message(to=email, subject="Come va?", text="..."), delay=86400)


def test_registrazione() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    mailer = FakeMailer(sender="noreply@negozio.it")
    app.instance(Mailer, mailer)

    app.resolve(Registrazione).registra("ada@example.com", "Ada")

    [benvenuto] = mailer.assert_sent(to="ada@example.com", subject="Benvenuta!")
    assert benvenuto.text == "Ciao Ada!"  # ricavato dall'HTML, come nell'invio vero
    assert [a.filename for a in benvenuto.attachments] == ["guida.pdf"]
    mailer.assert_queued(subject="Come va?", times=1)
    assert mailer.queued[0].delay == 86400


test_registrazione()
```

| Metodo / attributo | Cosa |
|---|---|
| `sent`, `queued` | le email inviate (`Message`) e messe in coda (`QueuedMail`: `message`, `delay`, `queue`) |
| `sent_to(indirizzo)` | le email inviate a un indirizzo (in `to`, `cc` o `bcc`) |
| `assert_sent(to=, subject=, where=, times=)` | almeno una (o esattamente `times`) che corrisponde; le restituisce |
| `assert_queued(...)` | lo stesso, per le email in coda |
| `assert_nothing_sent()`, `assert_nothing_queued()` | nessuna email |

Le email del `FakeMailer` sono **preparate** come quelle vere (mittente predefinito,
`message_id`, testo dall'HTML), così il test vede quello che vedrebbe chi le riceve; gli
allegati da file e Storage non vengono letti. Quando un controllo fallisce, il messaggio elenca
le email che ci sono:
`Un'email inviata a bob@example.com con oggetto 'Ciao': nessuna. Ci sono: 'Benvenuta!' a ada@example.com.`
Vedi anche [Testare un'applicazione](../testing/index.md).

## Le API HTTP dei provider

Remige invia con **SMTP**, che tutti i provider offrono. Molti servizi di invio (Amazon SES,
Postmark, Mailgun, SendGrid, Resend, Brevo) hanno anche un'**API HTTP**: invece di parlare SMTP
con il loro server, l'applicazione manda una richiesta HTTPS con l'email in JSON:

```text
POST https://api.provider-x.com/v1/email
Authorization: Bearer <chiave>
Content-Type: application/json

{"from": "noreply@negozio.it", "to": ["ada@example.com"], "subject": "Benvenuta!", "html": "<p>Ciao</p>"}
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
    """Invia con l'API HTTP del provider X."""

    def __init__(self, api_key: str, endpoint: str = "https://api.provider-x.com/v1/email") -> None:
        self.api_key = api_key
        self.endpoint = endpoint

    def payload(self, message: Message) -> dict[str, object]:
        """Il Message nei campi dell'API."""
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
        except urllib.error.HTTPError as errore:
            dettaglio = errore.read().decode(errors="replace")[:300]
            # 429 (troppe richieste) e 5xx (errore loro): riprovare ha senso; 4xx: dati sbagliati
            riprova = errore.code == 429 or errore.code >= 500
            raise MailError(f"provider X: {errore.code} {dettaglio}", temporary=riprova) from errore
        except OSError as errore:  # rete, DNS, timeout
            raise MailError(f"provider X non raggiungibile: {errore}", temporary=True) from errore

    def describe(self) -> str:
        return "provider X (API HTTP)"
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


def mailer_provider_x(config: Config, app: Application) -> Mailer:
    return Mailer(
        ProviderXTransport(api_key=config.require("PROVIDER_X_API_KEY")),
        sender=Address.parse(config.require("MAIL_FROM")),
        reply_to=parse_addresses(config.get("MAIL_REPLY_TO"), "MAIL_REPLY_TO"),
        to_override=parse_addresses(config.get("MAIL_TO_OVERRIDE"), "MAIL_TO_OVERRIDE"),
        app=app,  # per eventi, coda e allegati dallo Storage
    )


class MailProviderX(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Mailer, mailer_provider_x)
```

```python title="bootstrap/app.py"
ENABLED_PROVIDERS = [
    MailProvider,   # il modulo: comandi, impostazioni, e il Mailer che MailProviderX sostituisce
    QueueProvider,
    MailProviderX,
    AppProvider,
]
```

Tutto il resto funziona uguale: `queue()`, gli eventi, `FakeMailer` nei test, `remige mail:test`.
Per tenere SMTP come riserva, un failover:
`FailoverTransport([ProviderXTransport(...), smtp_from_config(config)])`.

**5. Provalo senza inviare**: la parte che conta è la traduzione del `Message` nei campi
dell'API, e si controlla senza rete:

<!-- test: esegui e confronta -->
```python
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


pronta = Mailer(ProviderXTransport(), sender="Negozio <noreply@negozio.it>").prepare(
    Message(to="Ada <ada@example.com>", subject="Fattura", html="<p>Eccola</p>",
            attachments=[Attachment("f.pdf", b"%PDF")])
)
print(json.dumps(ProviderXTransport().payload(pronta), indent=2, ensure_ascii=False))
```

```text
{
  "from": "Negozio <noreply@negozio.it>",
  "to": [
    "Ada <ada@example.com>"
  ],
  "subject": "Fattura",
  "text": "Eccola",
  "attachments": [
    {
      "filename": "f.pdf",
      "content_type": "application/pdf",
      "content": "JVBERg=="
    }
  ]
}
```

`mailer.prepare(email)` restituisce l'email come la riceverebbe il trasporto (mittente,
`message_id`, testo), tranne gli allegati da file e Storage, che legge solo l'invio vero.

**6. Una prova vera**, con la chiave di prova del provider (quasi tutti ne hanno una che non
consegna davvero): `remige mail:test tu@example.com`.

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
- **un mittente del tuo dominio** (`noreply@negozio.it`), lo stesso verificato dal provider:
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
- **i template HTML** e l'**inlining del CSS**: l'HTML lo crei come vuoi (f-string, Jinja2,
  il motore che usa la tua app web) e lo passi in `html`.
