# Changelog

Tutte le modifiche rilevanti a questo progetto sono documentate qui.
Il formato segue [Keep a Changelog](https://keepachangelog.com/it-IT/1.1.0/)
e il progetto adotta il [Semantic Versioning](https://semver.org/lang/it/).

## [Unreleased]

### ⚠️ Cambiamenti incompatibili
- **I token firmati e i dati cifrati con le versioni precedenti non si leggono più.** `Signer` ed
  `Encrypter` ricavano le loro chiavi da `APP_KEY` con le etichette `remige:signing` e
  `remige:encryption` invece di `remige:firma` e `remige:cifratura`: con le stesse chiavi
  escono chiavi derivate diverse. `APP_PREVIOUS_KEYS` non aiuta, perché l'etichetta vale per
  tutte le chiavi. Chi aveva link firmati o valori cifrati salvati deve rigenerarli.
- I messaggi di Remige passano all'inglese, un pezzo alla volta
  ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)). Primo pezzo, il nucleo
  ([#85](https://github.com/Alessio-Siciliano/remige/issues/85)): il comando `remige` e il suo
  `--help`, gli errori di configurazione, del container e degli scope, i moduli non attivi.
  Esempi: `Error: 'MAIL_PORT' must be an integer, not '25x'.` invece di
  `Errore: 'MAIL_PORT' deve essere un numero intero, non '25x'.`; `Unknown command 'x'.` invece
  di `Comando 'x' sconosciuto.`; `..., but the queue module is not active.` invece di
  `..., ma il modulo coda non è attivo.`. Gli errori degli argomenti dei comandi sono quelli
  standard di Python (`usage:`, `error: the following arguments are required: ...`). Va
  aggiornato chi confronta il testo di questi messaggi. I link nei messaggi portano alla guida
  in inglese.
- `si` e `sì` non valgono più come vero: `Config.get_bool` accetta `1`, `true`, `yes`, `on`
  (e `0`, `false`, `no`, `off` o vuoto per falso), quindi `HEALTH_MAIL=sì` nel `.env` ora ferma
  l'avvio con `'HEALTH_MAIL' must be true or false (true/false, 1/0), not 'sì'.`. Allo stesso
  modo la conferma dei comandi in produzione chiede `[y/N]` e accetta solo `y` o `yes`.
- Il modulo database parla inglese
  ([#87](https://github.com/Alessio-Siciliano/remige/issues/87)): errori di integrità, query
  builder, schema, migrazioni, seeder, import/export e i comandi `db:*`, `migrate*`, `schema:*`,
  `make:migration`, `make:seeder`, con il loro `--help`. Esempi: `Duplicate value in
  users.email.` invece di `Valore già presente in users.email.`; `Migrated: ...`, `Created: ...`,
  `Seeded: ...` e `Nothing to migrate.` invece di `Eseguita: ...`, `Creata: ...`,
  `Seeder eseguito: ...` e `Nessuna migrazione da eseguire.`; `migrate:status` scrive `pending`
  invece di `in sospeso`. L'argomento di `make:migration` e `make:seeder` si chiama `name`.
  `make:migration` non riconosce più i nomi italiani `crea_tabella_<tabella>`: usa
  `create_<tabella>_table`.
- Il modulo mail parla inglese
  ([#88](https://github.com/Alessio-Siciliano/remige/issues/88)): errori di `Message`, degli
  indirizzi e dei trasporti, `MailError`, le asserzioni del `FakeMailer`, le righe del log e
  `mail:test`. Esempi: `Email "Welcome": sent with smtp (smtp.example.com:587) in 120 ms, 1 recipient` invece di
  `Email "Welcome": inviata con smtp (smtp.example.com:587) in 120 ms, 1 destinatario`; con `MAIL_DRIVER=log`
  `Email (not sent, MAIL_DRIVER=log)` con `From:`, `To:`, `Subject:` invece di
  `Email (non inviata, MAIL_DRIVER=log)` con `Da:`, `A:`, `Oggetto:`. Nelle risposte del server
  gli indirizzi dei destinatari diventano `<recipient>` invece di `<destinatario>`.
  L'argomento di `mail:test` si chiama `address` invece di `indirizzo`.
- La coda e lo scheduler parlano inglese
  ([#89](https://github.com/Alessio-Siciliano/remige/issues/89)): righe del log del worker e
  dello scheduler, comandi `queue:*`, `schedule:*` e `make:job` (l'argomento si chiama `name`),
  errori delle espressioni cron. Esempi: `Job SendInvoice: done in 120 ms` invece di
  `Job SendInvoice: fatto in 120 ms`; `Task backup: failed (12 ms): ...` invece di
  `Attività backup: fallita (12 ms): ...`; le colonne di `schedule:list` sono
  `Schedule  Next  Task`. Va aggiornato chi cerca queste righe nel log, ad esempio un allarme.
- `TaskResult.status` vale `"done"`, `"failed"` o `"skipped"` invece di `"fatto"`, `"fallito"`
  o `"saltato"`. Nella tabella `scheduled_tasks` la colonna `last_status` salva `running`,
  `done` e `failed` invece di `in corso`, `fatta` e `fallita`. Le righe scritte dalle versioni
  prima prendono il valore nuovo alla prossima esecuzione dell'attività; fino ad allora il
  controllo di salute non segnala un'attività fallita prima dell'aggiornamento. Per
  aggiornarle subito:

  ```sql
  UPDATE scheduled_tasks SET last_status = CASE last_status
      WHEN 'in corso' THEN 'running'
      WHEN 'fatta' THEN 'done'
      WHEN 'fallita' THEN 'failed'
      ELSE last_status END;
  ```
- Cache, log, eventi, health e security parlano inglese
  ([#90](https://github.com/Alessio-Siciliano/remige/issues/90)): errori delle impostazioni
  `CACHE_*` e `LOG_*`, comandi `cache:*`, `event:list`, `make:event`, `make:listener`, `health`,
  `key:generate`, gli errori di `Signer` ed `Encrypter`, le asserzioni di `FakeEvents`. Esempi:
  `Invalid LOG_LEVEL 'X'. Allowed: ...` invece di `LOG_LEVEL 'X' non valido. Ammessi: ...`;
  `Token expired.` invece di `Token scaduto.`; `remige health` scrive `Status: all ok` invece di
  `Stato: tutto ok`. Nelle risposte JSON di `/healthz`, `/readyz` e `remige health --json` i
  nomi dei controlli e gli stati (`ok`, `warn`, `fail`) non cambiano, ma il testo di `detail`
  è in inglese (`/readyz` durante l'arresto dice `shutting down` invece di `in chiusura`). Gli
  errori dei comandi `cache:*`, `schedule:*`, `key:generate` e `health --only` iniziano con
  `Error:`. `cache:prune` scrive `Deleted 318 expired keys.` invece di
  `Chiavi scadute cancellate: 318.`.
- Tolto il modulo `remige.modules.archive` con `ZipArchiver`
  ([#16](https://github.com/Alessio-Siciliano/remige/issues/16)): niente in Remige lo usava.
  Chi crea o estrae zip usa `zipfile` della libreria standard, leggendo e scrivendo i file con
  lo `Storage`. Archivi in più formati, anche con password, sono in
  [#101](https://github.com/Alessio-Siciliano/remige/issues/101).
- Lo storage parla inglese: `Path not allowed: '../x' is outside the storage folder.` invece
  di `Percorso non consentito: '../x'. Usa percorsi relativi, senza '..'.`. Con questo tutto il
  codice di Remige è in inglese ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)).
- Lo storage è una classe sola che lavora sulla cartella `STORAGE_ROOT`
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), passo 1): tolti
  `STORAGE_DRIVER`, `LocalStorage` e `MemoryStorage`. `Storage` non è più astratta: si crea
  con `Storage(cartella)`. Nei test, al posto di `STORAGE_DRIVER=memory`, si imposta
  `STORAGE_ROOT` su una cartella temporanea (`str(tmp_path / "storage")`), come fa ora il
  `tests/conftest.py` di `remige new`. Un `STORAGE_DRIVER` rimasto nel `.env` viene ignorato:
  i progetti già creati devono cambiare il loro `conftest.py`, altrimenti i test scrivono nella
  cartella `storage/` del progetto.
- Tolti `normalize_path` e `storage_from_config`, che servivano solo dentro il modulo: il
  modulo espone `Storage` e `StorageProvider`. Un percorso con `..` che resta dentro la
  cartella (`reports/../summary.csv`) ora è accettato; quelli che ne escono sono rifiutati come
  prima.
- Lo `Storage` tiene solo le funzioni che fanno più di una riga di Python: `put`, `files` e
  `path` ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), passo 2). Tolti `get`,
  `get_text`, `exists` e `delete`: per leggere, aprire, spostare, copiare o cancellare un file
  si chiede il percorso e si usa Python, per esempio `storage.path("imports/old.csv").read_text()`
  invece di `storage.get_text("imports/old.csv")`, `storage.path(...).unlink(missing_ok=True)`
  invece di `storage.delete(...)`. La guida ha una tabella con il codice per ogni operazione.

### Aggiunto
- `Storage.read_csv` e `Storage.write_csv`
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), passo 3): leggere e
  scrivere un CSV in una riga, con le righe come dizionari. `read_csv` legge l'UTF-8 con o senza
  il BOM di Excel, accetta `delimiter` ed `encoding`, e per un file non UTF-8 dice di provare
  `encoding="cp1252"`. `write_csv` prende l'intestazione dalla prima riga (o da `fieldnames`),
  crea le cartelle e non scrive niente se una riga ha una colonna in più. Il tutorial (capitoli
  import e health) usa `read_csv`
  ([#105](https://github.com/Alessio-Siciliano/remige/issues/105)).

### Cambiato
- `remige new` e i comandi `make:*` scrivono file in inglese: commenti, docstring, nomi dei test
  e link alla guida inglese ([#86](https://github.com/Alessio-Siciliano/remige/issues/86)).
  `remige new` stampa `Created the project in shop/: 13 files.` invece di
  `Creato il progetto in shop/: 13 file.`, e l'argomento si chiama `name` invece di `nome`
  (`remige new [--sqlite | --postgres] [--fastapi] name`). Nel progetto nuovo la home
  dell'API risponde con la chiave `status` invece di `stato`. I progetti già creati non
  cambiano.
- La guida mostra lo stesso codice e lo stesso output, in inglese, nelle pagine italiane e in
  quelle inglesi; nelle pagine italiane si traducono solo i commenti. I diagrammi
  dell'architettura e del ciclo di vita di uno scope hanno una versione per lingua
  ([#91](https://github.com/Alessio-Siciliano/remige/issues/91)).
- La guida dello storage ha una sezione nuova, "Più istanze": quando web e worker girano
  separati, o l'applicazione gira in più copie, `STORAGE_ROOT` deve puntare a una cartella
  condivisa da tutte (un volume Docker, un `PersistentVolumeClaim` `ReadWriteMany`, un volume
  NFS). Tolte dalla guida e dal docstring di `Attachment.from_storage` le frasi su un bucket nel
  cloud: Remige non ha un driver per i bucket.
- La guida dello storage spiega come leggere e scrivere un JSON con `put`, `path` e il modulo
  `json` di Python, in una riga, senza funzioni apposta
  ([#103](https://github.com/Alessio-Siciliano/remige/issues/103), passo 4).

## [0.1.0a11] - 2026-12-16

Un rilascio piccolo, di pulizia dopo il log. Le impostazioni `HEALTH_*` e `APP_PREVIOUS_KEYS`
si controllano all'avvio, così un `.env` sbagliato si scopre prima del deploy; con il failover
il nome del server non compare più due volte negli errori. La guida spiega come controllare la
configurazione prima del deploy e come leggere i file di log con `tail`, `grep`, `jq` e
PowerShell. Due test instabili sono stati corretti.

### Cambiato
- Le impostazioni `HEALTH_*` (`HEALTH_TIMEOUT`, `HEALTH_QUEUE_MAX_WAIT`,
  `HEALTH_SCHEDULE_MAX_DELAY`, `HEALTH_MAIL`) si controllano all'avvio, come quelle degli altri
  moduli: un valore sbagliato ferma l'applicazione subito, invece di saltare fuori al primo
  controllo di salute. Vale anche se il controllo che le usa non c'è: chi aveva un valore
  sbagliato ma inutilizzato deve correggerlo.
- `APP_PREVIOUS_KEYS` senza `APP_KEY` ferma l'avvio con un messaggio che lo spiega, invece di
  dire "Manca APP_KEY" alla prima firma o cifratura.

### Corretto
- Con `MAIL_DRIVER=failover` il nome del server compare una volta sola, sia nel `MailError`
  quando nessun server riesce (`Nessun trasporto ha inviato l'email. smtp (...): connessione
  rifiutata...; riserva (...): ...`) sia nella riga `WARNING` del log per ogni server che non
  riesce. Prima compariva due volte (`smtp (...): smtp (...): ...`).

## [0.1.0a10] - 2026-12-15

Il log rifatto, a piccoli passi: sempre acceso, con i canali (`LOG_CHANNELS`, anche un file al
giorno che si pulisce da solo), il formato JSON con i nomi dei campi di OpenTelemetry
(`LOG_FORMAT=json`), i campi di Remige su ogni riga (`event.name`, `remige.*`) e `trace_id` e
`span_id` per seguire un lavoro dall'inizio alla fine. Worker, scheduler, mail e comandi
`remige` scrivono nel log invece che con `print`, e gli indirizzi email non ci finiscono più.
Ci sono diversi cambiamenti incompatibili: leggili prima di aggiornare.

### ⚠️ Cambiamenti incompatibili
- Senza `LOG_LEVEL` il livello del log segue `APP_ENV`: `DEBUG` in sviluppo (`APP_ENV=local`, il
  default, o qualunque valore diverso da `production`), `INFO` con `APP_ENV=production`. Prima
  era sempre `INFO`: in sviluppo ora si vedono anche le righe `debug`. Per tornare a prima,
  `LOG_LEVEL=INFO` nel `.env`, che vince sempre.
- Il log scrive sullo standard output invece che sullo standard error, quando `LOG_FILE` non
  c'è. Chi leggeva il log da standard error, o separava i due flussi, va aggiornato.
- Il logger dell'applicazione passa le righe al logger radice (prima `propagate=False`): se
  configuri tu il `logging` di Python, le righe arrivano alla tua configurazione invece che
  all'uscita di Remige. Nei test `caplog` le vede senza sostituire il logger.
- Un `LOG_LEVEL` sbagliato ferma l'avvio anche senza `LogProvider`.
- `remige queue:work` scrive le sue righe nel log (logger `remige.queue`) invece che con
  `print`: hanno data e livello, e seguono `LOG_LEVEL`. Un job in corso è `DEBUG`, quindi in
  produzione (`INFO`) non compare più; un job fatto è `INFO`: restano l'avvio, i job fatti,
  l'arresto e i problemi (`LOG_LEVEL=DEBUG` per vedere tutto). `Worker(output=...)` non esiste più: le righe si leggono
  dal log, nei test con `caplog`.
- Allo stesso modo `remige schedule:run` e `remige schedule:work` scrivono nel log (logger
  `remige.schedule`), una riga `Attività <nome>: <stato>`: in corso e saltata a `DEBUG`, fatta a
  `INFO`, fallita a `ERROR` con il traceback. "Nessuna attività da eseguire alle 08:01" è `DEBUG`:
  con cron in produzione non riempie più il log a ogni minuto. `Scheduler(output=...)` non esiste
  più.
- Le righe del log delle email hanno il formato `Email "<oggetto>": <stato>`, come job e
  attività: cambia il testo delle righe del file salvato (`MAIL_DRIVER=file`), dell'email
  fermata da un listener e del server del failover che non risponde. I destinatari rifiutati dal
  server passano da `WARNING` a `ERROR`: per loro l'email non parte, e nessuna eccezione lo dice.
  Va aggiornato chi cerca quelle frasi o quel livello nel log (ad esempio un allarme).
- Un comando `remige` che fallisce scrive nel log `ERROR remige: Comando X fallito: ...` invece
  di stampare `Errore: ...` sullo standard error: con data e livello, e in `LOG_FILE` se c'è. Un
  errore di Remige resta senza traceback; ogni altro errore, che prima usciva come traceback
  nudo di Python, ora è nel log con il traceback, e `remige` esce con codice 1 chiudendo i
  servizi. Con `LOG_FILE` (o il tuo `logging`) il terminale dice dove guardare:
  `Comando fallito: i dettagli sono nel log (storage/logs/app.log).`. Va aggiornato chi cercava
  `Errore:` nell'output di un comando. Gli errori prima che l'applicazione esista (`remige` fuori
  da un progetto, un `.env` sbagliato) restano `Errore: ...`.
- La riga del log dei destinatari rifiutati dice quanti, non chi: `Email "Fattura": 1 destinatario
  rifiutato dal server (gli indirizzi sono in MailSent.refused)`. Prima elencava gli indirizzi,
  che sono dati personali. Gli indirizzi restano nell'evento `MailSent` (`refused`). Va aggiornato
  chi cercava `destinatari rifiutati dal server:` nel log.
- Il messaggio di `MailError` non contiene più gli indirizzi dei destinatari: finisce nel log, e
  sono dati personali. Quando il server li rifiuta tutti, il messaggio dice quanti
  (`il destinatario è stato rifiutato`, `tutti e 2 i destinatari rifiutati`) con la risposta del
  server una volta per tipo, e gli indirizzi sono nel nuovo `MailError.refused`. In ogni
  risposta del server riportata nel messaggio, gli indirizzi a cui stavi mandando l'email
  diventano `<destinatario>`. Va aggiornato chi leggeva gli indirizzi dal testo dell'errore.

### Aggiunto
- Ogni riga del log di Remige ha i suoi campi, che con `LOG_FORMAT=json` finiscono in
  `attributes`: `event.name`, un nome fisso per ogni evento (`remige.job.done`,
  `remige.task.failed`, `remige.mail.sent`, `remige.command.failed`, ...), e i campi `remige.*`
  del job (nome, numero, coda, tentativo, durata in ms), dell'attività (nome, quando parte,
  durata), dell'email (oggetto, transport, durata, quanti destinatari) e del comando. Allarmi e
  grafici si costruiscono su questi campi invece che sul testo, che può cambiare. Nel formato
  testo non cambia niente.
- I canali del log, con `LOG_CHANNELS`: dove va il log, anche in più posti insieme. `console` (il
  terminale), `file` (sempre `LOG_FILE`), `daily` (un file al giorno, `app-2026-12-15.log`, che
  cancella da solo quelli più vecchi di `LOG_RETENTION_DAYS` giorni, default 14) e `null` (da
  nessuna parte). Ogni canale può avere il suo livello minimo dopo i due punti:
  `LOG_CHANNELS=console,daily:WARNING` mette tutto sul terminale e solo i problemi nel file.
  `daily` non rinomina mai i file, quindi più processi (server web, worker, scheduler) possono
  scriverci insieme. Senza `LOG_CHANNELS` non cambia niente: il terminale, oppure `LOG_FILE` se
  c'è. Un canale sbagliato ferma l'avvio con un `ConfigError`.
- `LOG_FORMAT=json`: ogni riga del log diventa una riga JSON con i campi di OpenTelemetry
  (`timestamp` con il fuso, `severity_text`, `severity_number`, `body`, `attributes`, `resource`),
  per gli strumenti che raccolgono i log (Grafana Loki, Datadog, Elastic, il log del cloud). Il
  traceback sta nella stessa riga (`exception.stacktrace`); `resource` dice `service.name`
  (`APP_NAME`) e `deployment.environment.name` (`APP_ENV`). I campi passati con `extra`
  (`log.info("Ordine confermato", extra={"order_id": 42})`) vanno in `attributes`. Il default
  resta `text`, la riga di sempre.
- `trace_id` e `span_id` (W3C Trace Context) in ogni riga del log in JSON: legano le righe dello
  stesso lavoro. Ogni richiesta web, tentativo di un job, attività pianificata e comando `remige`
  ha il suo `span_id`; un job eredita il `trace_id` di chi l'ha messo in coda (salvato nel
  payload, senza migrazioni), così richiesta e job sono una storia sola anche in processi
  diversi. Una richiesta con l'intestazione `traceparent` continua quella storia. In un formato
  tuo si mostrano con `%(trace_id)s` e `%(span_id)s`; il formato `text` non cambia.
- `current_trace_id()` (da `remige`): il `trace_id` del lavoro in corso, per mostrarlo all'utente
  (es. "codice dell'errore") e ritrovare le righe del log; `None` fuori da un'unità di lavoro.

### Cambiato
- `LOG_FORMAT` accetta `text` (il default), `json` o un formato di `logging` con almeno un campo
  `%(...)s`. Qualunque altro valore (es. `jsn`) ferma l'avvio con un `ConfigError`: prima ogni
  riga del log diventava quel testo.
- La cartella di `LOG_FILE` si crea da sola se manca (prima l'avvio falliva con un
  `FileNotFoundError`); se non si può creare, l'avvio si ferma con un `ConfigError` che dice
  quale cartella.
- Un comando `remige` che fallisce dice dove guardare secondo i canali: il file di oggi con
  `daily`, niente se la riga è già sul terminale. Se nessun canale la scrive (`LOG_CHANNELS=null`),
  il messaggio va sullo standard error: `Comando fallito: ...`.
- Il worker scrive una riga sola per ogni evento, con il livello giusto: `WARNING` per un job
  fallito che verrà riprovato (`Job SendMail "Fattura": fallito (tentativo 1 di 3, 12 ms),
  riprovo tra 60 s: ...`), `ERROR` con il traceback per uno fallito all'ultimo tentativo o illeggibile.
  Prima un job fallito dava due righe, una stampata e una nel log. Anche l'avviso dei controlli
  di salute (`--health-port`) e quello dell'arresto con `Ctrl+C` sono righe di log.
- Anche lo scheduler scrive una riga sola per un'attività fallita, invece di una stampata
  (`FALLITA`) e una nel log.
- Un'email inviata con SMTP lascia una riga `INFO` nel log: `Email "Fattura": inviata con smtp
  (smtp.example.com:587) in 120 ms, 1 destinatario`. Prima l'invio riuscito non lasciava
  traccia. La riga dice quanti destinatari, non chi: gli indirizzi sono dati personali.
- Il log è sempre acceso: `logging.Logger` si può chiedere nel costruttore senza attivare
  niente, e `LogProvider` non serve più. I progetti che lo elencano continuano a funzionare.
- Un errore che nessuno gestisce finisce nel log: `CRITICAL` se ferma il programma (uno
  script, un tuo programma), `ERROR` se ferma un thread. Prima era il traceback nudo di Python
  sullo standard error, fuori dal log. Remige imposta `sys.excepthook` e `threading.excepthook`
  quando nasce l'`Application`, solo se sono ancora quelli di Python: un gancio tuo (o di Sentry)
  resta com'è, e Ctrl+C resta come prima.

### Corretto
- Un'impostazione `LOG_` vuota nel `.env` vale come non scritta: `LOG_LEVEL=` usa il livello di
  default invece di fermare l'avvio, `LOG_FORMAT=` il formato di sempre invece di righe senza data
  né livello. `LOG_FILE=` e `LOG_CHANNELS=` lasciano il log sul terminale.
- Le righe di Remige si vedono sempre, anche senza `LogProvider`: con `MAIL_DRIVER=log` (il
  default) l'email non sparisce più in un progetto appena creato o con `uvicorn main:api`, e gli
  avvisi di worker e scheduler escono con data, livello e nome invece che nudi. Quando nasce,
  l'`Application` collega allo standard output (o a `LOG_FILE`) il logger dell'applicazione e
  quello di Remige (`remige`, `remige.mail`, `remige.queue`, `remige.schedule`). Se il `logging`
  di Python è già configurato (`logging.basicConfig()`, un `dictConfig`, pytest), prima o dopo
  aver creato l'`Application`, le righe vanno lì, una volta sola
  ([#40](https://github.com/Alessio-Siciliano/remige/issues/40)).

## [0.1.0a9] - 2026-12-14

I bug trovati scrivendo il tutorial: SQLite che legge e poi scrive mentre un'altra connessione
scrive, gli errori delle ricostruzioni sulla tabella vera, `increment` uguale con ogni driver
della cache. Attenzione al cambiamento incompatibile su `increment` con `CACHE_DRIVER=database`.

### ⚠️ Cambiamenti incompatibili
- Con `CACHE_DRIVER=database`, `increment` e `decrement` su una chiave che non contiene un
  intero danno `TypeError`, come la cache in memoria, invece di `CacheError` su PostgreSQL
  (vedi sotto). Il codice che intercettava `CacheError` per questo caso va aggiornato.

### Corretto
- Su SQLite, una connessione che legge e poi scrive mentre un'altra ha scritto (o sta
  scrivendo) non fallisce più subito con `database is locked`: la transazione, che ha solo
  letto, riparte e la scrittura aspetta il suo turno, come su PostgreSQL. Succedeva a una
  richiesta che controlla qualcosa e poi scrive mentre il worker o lo scheduler scrivono:
  con otto connessioni che leggono e scrivono insieme, prima andavano a buon fine 38
  scritture su 400, ora tutte. Vale anche per `AsyncConnection`
  ([#46](https://github.com/Alessio-Siciliano/remige/issues/46)).
- `increment` e `decrement` su una chiave che non contiene un intero (un testo, anche `"41"`,
  un decimale, `True`) si comportano allo stesso modo con ogni driver: `TypeError`
  ("increment(): la chiave 'nome' non contiene un intero."), e il valore resta com'è. Prima
  su SQLite non c'era nessun errore e il valore veniva sovrascritto con un numero, perdendolo;
  su PostgreSQL l'errore era un `CacheError` che chiedeva se la tabella esiste. Il controllo
  sta nella stessa istruzione SQL della somma: `increment` resta atomico
  ([#51](https://github.com/Alessio-Siciliano/remige/issues/51)).
- Gli errori della cache nel database (tabella mancante, database che non risponde) non
  aggiungono più "(increment funziona solo su chiavi che contengono un intero.)", che non
  c'entrava.
- Su SQLite, una modifica che ricostruisce la tabella e trova righe che non rispettano un
  vincolo (una colonna nuova `NOT NULL` senza default, una chiave primaria su valori ripetuti,
  un `CHECK`) dà l'errore sulla tabella vera, `users`, invece che su quella provvisoria
  `__remige_tmp_users`; anche per i `CHECK`, che prima non avevano la tabella. È lo stesso
  errore di PostgreSQL, e l'eccezione del driver resta in `__cause__`
  ([#32](https://github.com/Alessio-Siciliano/remige/issues/32)).
- Una migrazione fermata da un vincolo dice anche la causa tipica e cosa fare, su ogni
  database: per una colonna obbligatoria un `default(...)` o `nullable()`, per un vincolo
  unico o un `CHECK` le righe da sistemare prima.

## [0.1.0a8] - 2026-12-14

Il tutorial completo nel sito, errori di integrità uguali con ogni database,
`remige new --sqlite`, e SQLite in modo WAL. Attenzione al cambiamento incompatibile sulle
eccezioni di integrità.

### ⚠️ Cambiamenti incompatibili
- Una riga che viola un vincolo non solleva più l'eccezione del driver
  (`sqlite3.IntegrityError`, `psycopg.errors.UniqueViolation`, ...) ma quella di Remige
  (vedi sotto). Il codice che intercettava l'eccezione del driver va aggiornato: quella
  originale resta in `__cause__`. Gli altri errori del driver non cambiano.

### Aggiunto
- `remige new --sqlite`: il database attivo con un file SQLite, senza un server da installare.
  `.env` punta a `database.sqlite3`, nella cartella del progetto e fuori da git; niente
  dipendenza `remige[postgres]`. Esclude `--postgres`
  ([#36](https://github.com/Alessio-Siciliano/remige/issues/36)).
- Errori di integrità uguali con ogni database: `UniqueViolation`, `ForeignKeyViolation`,
  `NotNullViolation` e il loro padre `IntegrityError`, con la tabella, le colonne e il vincolo
  quando il database li dice, e un messaggio che non contiene mai i valori. Valgono per
  `execute`, `insert`, `update`, il query builder e il `commit()` (vincoli rimandati), anche
  con la connessione asincrona ([#30](https://github.com/Alessio-Siciliano/remige/issues/30)).
- Un tutorial nel sito: una newsletter costruita passo dopo passo, dalla prima riga alla
  produzione. Dodici capitoli: cosa costruiamo, creare il progetto, la tabella degli
  iscritti, iscriversi (servizio, endpoint e test), confermare l'indirizzo (email con un link
  firmato), spedire da un worker (la coda nel database), reagire a una conferma (un evento e
  due listener), un riepilogo ogni settimana (un'attività pianificata), contare gli iscritti
  (la cache), importare gli iscritti (un comando e lo storage), log e controlli di salute, in
  produzione (un'immagine container, PostgreSQL, Docker Compose, Kubernetes e i test in
  GitHub Actions). Usa SQLite, quindi non serve un server; chi preferisce PostgreSQL trova
  come fare nel capitolo 2. Il codice sta solo nelle pagine: un test ricompone il progetto in
  ogni lingua e ne lancia i test
  ([#11](https://github.com/Alessio-Siciliano/remige/issues/11)).

### Modificato
- Gli strumenti per sviluppare Remige non sono più extra pubblicati su PyPI: `remige[dev]` e
  `remige[docs]` non esistono più, ora sono i gruppi `dev` e `docs` del repository
  (`uv sync`, `uv sync --group docs`). Gli extra per chi usa Remige restano `postgres` e
  `crypto`.
- I progetti creati da `remige new` possono testare gli endpoint che usano il database
  ([#33](https://github.com/Alessio-Siciliano/remige/issues/33)):
  - con `--fastapi`, `main.py` costruisce l'API in `create_api(application)` (gli endpoint
    stanno su un `APIRouter`), e `tests/conftest.py` ha la fixture `client`: il `TestClient`
    dell'API costruita con l'applicazione del test, con le migrazioni già eseguite;
  - il database dei test è un file SQLite nella cartella temporanea del test invece di
    `sqlite:///:memory:`, così le richieste all'API e i comandi, che aprono ognuno la sua
    connessione, vedono le stesse tabelle del test.

  I progetti già creati non cambiano.

### Corretto
- Scrivere una data (`date` o `datetime`) su SQLite non dà più `DeprecationWarning` su Python
  3.12 e successivi: il driver SQLite di Remige ha i suoi adattatori, che scrivono lo stesso
  testo di quelli di `sqlite3` ormai deprecati. I database già scritti si leggono come prima
  ([#35](https://github.com/Alessio-Siciliano/remige/issues/35)).
- Con SQLite, leggere dal database e poi mettere un job in coda (`QUEUE_DRIVER=database`) fuori
  da una transazione non si blocca più per 5 secondi con `database is locked`: succedeva in
  un'attività pianificata, in un job, in un comando. Un file SQLite ora usa il modo WAL, in cui
  chi legge non blocca chi scrive; accanto al file compaiono `-wal` e `-shm`, e il
  `.gitignore` di `remige new` li esclude. WAL non funziona su un file system di rete
  ([#44](https://github.com/Alessio-Siciliano/remige/issues/44)).
  Più connessioni aperte insieme su un file nuovo (API, worker e scheduler che partono
  insieme, i controlli di salute in parallelo) aspettano che una lo passi a WAL invece di
  ricevere `database is locked`; e una connessione che non riesce a prepararsi viene chiusa,
  invece di essere lasciata al garbage collector (su Python 3.14 dava un `ResourceWarning`).

## [0.1.0a7] - 2026-12-13

Nessuna modifica al codice di Remige: questa versione cambia solo come il pacchetto viene
costruito, firmato e descritto.

### Aggiunto
- Wheel e sdist hanno un'attestazione di provenienza firmata con Sigstore anche sulla release
  di GitHub, allegata come `remige-<versione>.sigstore.json`; come verificarla è in
  `SECURITY.md` ([#9](https://github.com/Alessio-Siciliano/remige/issues/9)).
- Su PyPI: il link alla documentazione e parole chiave che descrivono tutti i moduli, non solo
  il container.

### Modificato
- Il pacchetto si costruisce con versioni esatte e verificate con hash di `hatchling` e `twine`,
  fissate in `uv.lock`, come tutto quello che installa la CI
  ([#8](https://github.com/Alessio-Siciliano/remige/issues/8)).
- Le note della release su GitHub sono la sezione del CHANGELOG di quella versione.

## [0.1.0a6] - 2026-12-12

### Aggiunto
- **Cache nel database** (`CACHE_DRIVER=database`): `DatabaseCache` salva i valori in una
  tabella (`CACHE_TABLE`, default `cache`) condivisa da tutti i processi e i pod. La tabella si
  crea con `remige cache:table` e `remige migrate`.
- Nuovi metodi della cache, uguali per tutti i driver:
  - `many(chiavi, default=None)` e `set_many(valori, ttl=None)`: tante chiavi con una query sola;
  - `add` (salva solo se la chiave non c'è), `increment` e `decrement`: atomici anche tra pod;
  - `lock(nome, seconds=10, wait=10)`: un lucchetto condiviso, con `with`, `acquire()` e
    `release()`; scade da solo e lo libera solo chi l'ha preso; `LockTimeout`;
  - `remember(..., lock=True)`: con tanti processi, il valore lo calcola uno solo;
  - `prune()`; `ttl` accetta anche un `timedelta`;
  - le versioni async: `get_async`, `many_async`, `set_async`, `set_many_async`, `add_async`,
    `has_async`, `delete_async`, `increment_async`, `decrement_async`, `remember_async`,
    `lock_async` (con `async with`).
- Comandi `remige cache:table`, `remige cache:clear` (con conferma in produzione, `--force`) e
  `remige cache:prune`, da pianificare con `schedule.command("cache:prune").hourly()`.
- Errori `CacheError` (database o tabella che non rispondono) e `CacheValueError` (un valore che
  non si può salvare, segnalato subito nel `set`).
- **Modulo mail rifatto** (`remige.modules.mail`, ora un pacchetto), solo con la libreria
  standard:
  - `Message` si controlla quando lo crei (`InvalidMessage`, con il messaggio che dice cosa
    correggere): indirizzi in `to`, `cc`, `bcc`, `reply_to` come testo, lista o `Address`, nomi
    con accenti, domini internazionali (punycode), un nome con la virgola tra virgolette;
    oggetto su una riga; intestazioni tue in `headers` (quelle di Remige sono riservate);
    `unsubscribe` (`List-Unsubscribe` e disiscrizione con un clic, RFC 8058); `tags`;
    `message_id`. Ogni email ha `Date` e `Message-ID`.
  - Solo HTML: il testo semplice viene ricavato dall'HTML (`html_to_text`).
  - Allegati da memoria, da file (`Attachment.from_path`) o dallo Storage
    (`Attachment.from_storage`, letto all'invio); il tipo si ricava dal nome con una tabella
    di Remige (`MIME_TYPES`: `fattura.pdf` → `application/pdf`, `note.txt` → `text/plain`,
    Office, OpenDocument, immagini moderne...) o dai primi byte; `charset=utf-8` per i file di
    testo, `method=` per gli inviti `.ics`; immagini dentro l'HTML con `Attachment.inline`
    (`cid:`).
  - `Mailer` è il servizio, i **trasporti** consegnano: `LogTransport`, `FileTransport`
    (`MAIL_DRIVER=file`, file `.eml` in `MAIL_PATH`), `SmtpTransport`, `FailoverTransport`
    (`MAIL_DRIVER=failover`, `MAIL_FAILOVER=smtp,riserva,log`, con `MAIL_<NOME>_HOST`... per
    gli altri server).
  - `mailer.queue(email, delay=...)` e `queue_async`: l'email diventa un job `SendMail`, con 3
    tentativi (dopo 1, 5 e 15 minuti) solo per gli errori temporanei; coda in `MAIL_QUEUE`.
    `send_many` invia più email con una connessione sola; `send_async` non ferma l'event loop.
  - `MailError` con `temporary`: gli errori SMTP diventano messaggi chiari (credenziali,
    mittente, destinatari rifiutati, TLS, porta sbagliata, timeout) con l'impostazione da
    controllare. I destinatari rifiutati mentre altri sono accettati finiscono nel log.
  - Eventi `MailSending` (cambiare o fermare l'email) e `MailSent` (con i destinatari
    rifiutati), con `EventsProvider`.
  - `MAIL_REPLY_TO`, `MAIL_TO_OVERRIDE` (in staging tutte le email a questi indirizzi, gli
    originali in `X-Remige-Original-To`/`-Cc`), `MAIL_TIMEOUT`.
  - `MAIL_KEEPALIVE`: la connessione SMTP resta aperta per quei secondi dopo un invio e la
    riusa l'email successiva (utile nel worker della coda); prima di riusarla manda `NOOP`,
    così una connessione chiusa dal server si riapre senza inviare due volte. Si riapre
    dopo 100 email e dopo un errore; `app.shutdown()` la chiude (`Mailer.close()`).
    Con il failover `send_many` usa una connessione per server.
  - Comando `remige mail:test INDIRIZZO [--subject]`.
  - `FakeMailer` prepara le email come il `Mailer` vero e ha `queued`, `assert_sent`,
    `assert_queued`, `assert_nothing_sent`, `assert_nothing_queued`.
  - `HEALTH_MAIL=true` controlla anche i server SMTP del failover (`warn` se ne risponde solo
    una parte).
  - La guida spiega anche le API HTTP dei provider (vantaggi, limiti e come scrivere un
    trasporto proprio), SPF, DKIM, DMARC e i requisiti di Gmail e Yahoo.
- **`Job.should_retry(errore)`**: un job può dire che un errore non merita altri tentativi;
  il worker lo manda subito tra i falliti.
- I test di integrazione inviano email vere a [Mailpit](https://mailpit.axllent.org/), anche
  nella CI.

### Modificato
- **Rompe la compatibilità: nessun modulo è più attivo di default.** `DEFAULT_PROVIDERS` non
  esiste più: ogni modulo (database, mail, storage, cache, log, eventi, coda, scheduler,
  sicurezza, salute) si accende mettendo il suo provider nella lista dei provider. Nei progetti
  creati con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`, e
  `tests/conftest.py` la importa. Per aggiornare un progetto, sostituisci
  `[*DEFAULT_PROVIDERS, AppProvider]` con i provider che usi davvero, es.
  `[DatabaseProvider, MailProvider, AppProvider]`.
- **Errori espliciti per un modulo non attivo.** Un servizio che chiede `Database`, `Mailer`,
  `Cache`, `Events`, `Hasher`... senza il suo provider si ferma con un messaggio che dice quale
  provider aggiungere, in quale file (`Application.defined_in`) e con quale import, più il link
  alla guida. Le classi dei moduli spenti non vengono più costruite in silenzio dal container
  (nuovo gancio `Container.explain_missing`).
- **I provider con `schedule()`, `listen` o `health()` vengono controllati all'avvio**: senza
  `ScheduleProvider`, `EventsProvider` o `HealthProvider`, `Application(...)` si ferma invece di
  ignorarli. Lo stesso messaggio per `CACHE_DRIVER=database` o `QUEUE_DRIVER=database` senza
  `DatabaseProvider`, un listener `queued` senza `QueueProvider`, `without_overlapping()` senza
  database e `health_app()` senza `HealthProvider`.
- **`remige` fuori da un progetto si ferma** con `ApplicationNotFound` ("Nessuna applicazione
  trovata in questa cartella..."), invece di usare un'applicazione di ripiego: funzionano solo
  `remige new`, `--help` e `--version`. Così `remige migrate` nella cartella sbagliata non tocca
  mai un database.
- **`remige new`**: il progetto parte senza moduli attivi; `--postgres` aggiunge
  `DatabaseProvider` (e un test con le migrazioni), `--fastapi` non monta più `/health` (i
  controlli di salute sono facoltativi: la guida spiega come aggiungerli). Senza `--postgres`
  i passi stampati non contengono più `remige migrate`.
- **La cache salva i valori come JSON anche in memoria**, con la stessa codifica dei job in coda
  (dataclass, date, `Decimal`, enum, `UUID`, `bytes`, tuple...). `MemoryCache.get` restituisce
  una copia, non più l'oggetto salvato, e un valore che non si può scrivere (una connessione,
  un client, un `set`) dà `CacheValueError` invece di essere tenuto così com'è.
- `cache_from_config(config, app)` riceve anche l'applicazione; il modulo `remige.modules.cache`
  è ora un pacchetto (gli import pubblici non cambiano).
- **Il comando `remige` chiude i servizi alla fine** (`app.shutdown()`), anche dopo un errore
  o un Ctrl+C: il pool del database, la connessione SMTP, i tuoi `app_singleton` con
  `close()`. Per i comandi `async` con `await app.shutdown_async()` nel loop del comando.
  `app.console.run()` non chiude niente.
- **Rompe la compatibilità, mail:** `SmtpMailer` e `LogMailer` diventano i trasporti
  `SmtpTransport` e `LogTransport`; `Mailer` non è più un'interfaccia astratta ma il servizio
  (`Mailer(transport, sender=..., app=...)`): un servizio di invio tuo implementa `Transport`.
  `mailer_from_config(config, app)` riceve l'applicazione. `Message.text` non è più
  obbligatorio (basta `html`), gli indirizzi diventano `Address` (`message.to` è una tupla) e
  il tipo di un allegato senza `mimetype` si ricava dal nome invece di essere
  `application/octet-stream`. `send()` restituisce l'email inviata. Il codice che chiede
  `Mailer` e chiama `send(Message(...))` non cambia.
- L'interfaccia `Cache` per un driver tuo: si implementano le operazioni di base (`_read`,
  `_write`, `_add`, `_increment`, `_delete`, `_clear`, `_prune`) invece di `get`/`set`/
  `delete`/`clear`.

## [0.1.0a5] - 2026-12-12

### Aggiunto
- **Salute dell'applicazione** (`remige.modules.health`, `HealthProvider` in
  `DEFAULT_PROVIDERS`):
  - `remige health` (`--ready`, `--only`, `--json`): esegue i controlli tutti insieme, ognuno
    con un tempo massimo (`HEALTH_TIMEOUT`); esce con 1 solo se un controllo critico fallisce.
  - I controlli dei moduli presenti: `database` (`SELECT 1`, avvisa se ci sono migrazioni da
    eseguire) e `storage`, critici; `cache`; `queue` (job in ritardo, bloccati a metà, falliti)
    e `scheduler` (attività non partite o fallite), che avvisano soltanto; `mail` con
    `HEALTH_MAIL=true`.
  - I tuoi controlli nel metodo `health()` dei provider: `health.check(nome, ClasseOFunzione,
    critical=..., timeout=...)`, con `Result.ok`, `Result.warn`, `Result.fail`.
  - `health_app(app)` in `remige.asgi`: `/livez`, `/readyz` e `/healthz` da montare nell'app
    web; in produzione i dettagli solo con `HEALTH_TOKEN`.
  - `--health-port` per `queue:work` e `schedule:work`: gli stessi indirizzi, con un battito
    che dice se il ciclo gira ancora.
  - `remige new --fastapi` monta già `health_app` su `/health`.
- **`remige schedule:prune`**: cancella le righe delle attività tolte dal codice (con conferma
  in produzione); `schedule:list` avvisa quando ce ne sono.
- **Password, firme e cifratura** (`remige.modules.security`, `SecurityProvider` in
  `DEFAULT_PROVIDERS`):
  - `Hasher`: password con `hashlib.scrypt` (`hash`, `verify`, `needs_rehash`); `verify(password,
    None)` dura quanto un controllo vero, per non rivelare quali utenti esistono; costo in
    `HASH_SCRYPT_N`.
  - `Signer`: testi e dati JSON firmati con HMAC-SHA256 (`sign`/`unsign`, `dumps`/`loads`), con
    scadenza (`expires_in`) e `purpose` obbligatorio; `BadSignature` e `SignatureExpired`.
  - `Encrypter`: cifratura AES-256-GCM (`encrypt`/`decrypt`, `encrypt_json`/`decrypt_json`) con
    il nuovo extra `remige[crypto]`; `DecryptionError`.
  - `APP_KEY`, da cui `Signer` ed `Encrypter` ricavano chiavi distinte (HKDF); `APP_PREVIOUS_KEYS`
    per cambiarla senza rompere niente. Comando `remige key:generate` (`--show`, `--rotate`,
    `--force`). `remige new` crea già la chiave nel `.env` del progetto.
- **`remige new`**: crea un progetto nuovo, pronto da installare, migrare e testare: `app/`,
  `bootstrap/app.py`, un provider con esempi commentati (servizi, comandi, eventi, attività
  pianificate), `tests/` con una fixture `app` e un primo test, `.env`, `.env.example`,
  `.gitignore`, `pyproject.toml` e `README.md`. `--postgres` imposta PostgreSQL e la dipendenza
  `remige[postgres]`; `--fastapi` aggiunge `main.py` con `RemigeMiddleware` e il suo test.
  `remige new .` usa la cartella corrente. Non sovrascrive mai niente e non carica
  l'applicazione, quindi funziona anche fuori da un progetto.
- Documentazione: le pagine "Salute dell'applicazione" (con gli YAML per GKE) e "Password, firme e cifratura" (con `APP_KEY` in un Secret di Kubernetes e il cambio con `rollout restart`); la sezione "Creare un progetto" in Installazione; "Un progetto vero" del primo
  progetto parte da `remige new`.

### Cambiato
- **Lo scheduler ha una tabella sola, `scheduled_tasks`**, al posto di `schedule_locks`: una
  riga per attività, con com'è andato l'ultimo giro (`last_due_at`, `last_run_at`,
  `last_status`, `last_duration_ms`, `last_error`) e il lucchetto di `without_overlapping()`.
  Lo stato si scrive a ogni giro e lo usa `remige health`; senza la tabella le attività senza
  `without_overlapping()` partono lo stesso. `SCHEDULE_TABLE` ora vale `scheduled_tasks`.
  **Da 0.1.0a4:** `remige schedule:table` e `remige migrate`; poi, quando vuoi, una migrazione
  che toglie `schedule_locks`. `ScheduleLocks` e `LockTableError` diventano `ScheduleStore` e
  `ScheduleTableError`.

## [0.1.0a4] - 2026-12-11

### Aggiunto
- **Query builder** (`remige.modules.database.query`): `db.table("users")` su `Connection` e
  `AsyncConnection` costruisce la query in Python, con i nomi tra virgolette e i valori sempre
  come parametri. Comprende:
  - `where` (anche con operatore, `None` come `IS NULL` e gruppi tra parentesi con una
    funzione), `or_where`, `where_in`/`where_not_in`, `where_null`/`where_not_null`,
    `where_between`, `where_column` e `where_raw`;
  - `select` (con alias e funzioni di aggregazione), `select_raw`, `distinct`, `join`,
    `left_join`, `group_by`, `having`, `order_by`, `latest`/`oldest`, `limit`, `offset`;
  - `get`, `first`, `find`, `value`, `pluck`, `exists`, `count`/`sum`/`avg`/`min`/`max`,
    `paginate` (una `Page` con `to_dict()` per le risposte JSON) e `chunk` per le tabelle grandi;
  - `insert` (più righe in una sola `INSERT`), `insert_get_id` (`RETURNING`), `update`,
    `increment`/`decrement`, `delete` e `truncate`; `update` e `delete` senza `where` sono un
    errore;
  - `to_sql()` per vedere l'SQL senza eseguirlo; nelle parti scritte a mano il segnaposto è
    sempre `?`, tradotto in `%s` per PostgreSQL.
- **Righe come oggetti**: `into(Classe)` nel query builder e `into=` in `fetch_all`/`fetch_one`
  creano `Classe(**riga)` (dataclass, modelli Pydantic, ...), con i tipi per mypy.
- **Eventi e listener** (`remige.modules.events`): `events.dispatch(UtenteRegistrato(...))`
  consegna l'evento ai listener (classi con `handle(evento)`, create dal container nello scope
  corrente, o funzioni), collegati nel dizionario `listen` di un provider o con
  `events.listen()`. Un listener collegato a una classe riceve anche le sue sottoclassi.
  - `after_commit = True` sul listener: dentro `@transactional` parte dopo il commit, e con il
    rollback non parte;
  - `queued = True`: il listener gira in coda, con `tries`, `backoff`, `queue` e
    `failed(evento, errore)`;
  - `dispatch_async` per i listener `async`; `FakeEvents` per i test;
  - comandi `event:list`, `make:event`, `make:listener` (`EVENTS_PATH`, `LISTENERS_PATH`).
- **Code e job** (`remige.modules.queue`): un job è una dataclass sottoclasse di `Job`, con i
  dati nei campi e le dipendenze nei parametri di `handle()`. `queue.push(job, delay=, queue=)`
  dentro una transazione mette in coda dopo il commit.
  - driver `sync` (default: esegue subito, in uno scope suo) e `database` (tabelle `jobs` e
    `failed_jobs`; su PostgreSQL più worker con `FOR UPDATE SKIP LOCKED`);
  - i job salvati come JSON, niente `pickle`: tipi semplici, date, `Decimal`, `UUID`, `Enum`,
    dataclass annidate; un dato non salvabile è un errore già al `push`;
  - `tries`, `backoff` (anche una lista per tentativo), `failed(errore)` e `QUEUE_RETRY_AFTER`
    per i job di un worker caduto;
  - comandi `queue:work` (`--queue` con priorità, `--once`, `--stop-when-empty`, `--max-jobs`,
    `--max-time`; con `SIGTERM` finisce il job in corso), `queue:table`, `queue:failed`,
    `queue:retry`, `queue:forget`, `queue:flush`, `make:job`; `FakeQueue` per i test;
  - impostazioni `QUEUE_DRIVER`, `QUEUE_NAME`, `QUEUE_TABLE`, `QUEUE_FAILED_TABLE`,
    `QUEUE_RETRY_AFTER`, `JOBS_PATH`.
- **Scheduler** (`remige.modules.schedule`): le attività a orari fissi si scrivono nel metodo
  `schedule(self, schedule)` di un provider, con `schedule.command("db:export backup.sql")`,
  `schedule.call(Classe o funzione)` (dipendenze dal container) e `schedule.job(Job(...))`
  (messo in coda).
  - frequenze (`every_minute` ... `every_thirty_minutes`, `hourly`, `hourly_at`, `daily_at`,
    `twice_daily`, `weekly_on`, `monthly_on`, `yearly`), giorni (`weekdays`, `weekends`,
    `days`, `mondays` ...) e `cron("...")` con un parser cron proprio, senza dipendenze;
  - condizioni `between`, `when`, `environments`; `timezone` per attività e
    `SCHEDULE_TIMEZONE` (default: l'ora del server);
  - `without_overlapping()`: mai due esecuzioni insieme, ovunque: sullo stesso server, tra
    server diversi e tra un minuto e l'altro; finita, l'attività tiene il lucchetto fino alla
    fine del suo minuto, così parte su un server solo. I lucchetti stanno in una tabella del database
    (`schedule:table`, `SCHEDULE_TABLE`); senza database l'avvio si ferma e spiega cosa fare;
  - comandi `schedule:run` (codice 1 se un'attività fallisce), `schedule:work` (resta acceso e
    fa da cron; con `SIGTERM` aspetta le attività in corso), `schedule:list`, `schedule:table`;
  - `Schedule.due(datetime)` per sapere, anche nei test, cosa parte a un certo orario.
- `EventsProvider`, `QueueProvider` e `ScheduleProvider` in `DEFAULT_PROVIDERS`.
- **Azioni dopo il commit**: `Scope.after_commit(funzione)` esegue la funzione al commit della
  transazione `@transactional` più esterna (subito, se non c'è una transazione), e la scarta con
  il rollback. Su questo si basano `after_commit` dei listener e il `push` dei job.
- Le pagine del sito Eventi, Code e job e Attività pianificate, per chi non ha mai usato eventi,
  code e cron, con esempi eseguibili.
- **Il sito della documentazione**, in inglese (lingua predefinita) e in italiano (sotto `/it/`):
  <https://alessio-siciliano.github.io/remige/> (MkDocs Material). Una homepage, e le guide
  divise in sezioni: Per iniziare (installazione, il primo progetto, configurazione, struttura,
  deploy), Architettura (ciclo di vita, container, provider, scope), Le basi (web, console),
  Database, Approfondimenti (moduli, mail, storage, cache, log) e Test.
- `pip install -e ".[docs]"` installa MkDocs; `mkdocs serve` mostra il sito in locale.
- Il workflow CI, dopo test e integrazione, costruisce anche il sito con `--strict` (link e
  ancore rotti fermano la build) e controlla i link esterni; a ogni push su `main` lo pubblica su
  GitHub Pages.
- `tests/test_docs.py`: ogni blocco `python` delle pagine deve essere codice valido, gli esempi
  completi vengono eseguiti, e le due lingue devono avere le stesse pagine e gli stessi esempi.

### Rimosso
- La cartella `examples/`: gli esempi sono nelle pagine del sito, controllati dai test.
- Le guide `docs/*.md`: il loro contenuto è nel sito (`docs/it/`, `docs/en/`).

## [0.1.0a3] - 2026-12-11

### Aggiunto
- **Schema builder** in `remige.modules.database.schema`: tabelle, colonne, indici e vincoli
  scritti in Python, con l'SQL generato per SQLite (3.35+) e PostgreSQL (17+). Nelle migrazioni è
  `self.schema`; altrove si chiede `Schema` al container. Guida: `docs/schema.md`. Comprende:
  - ogni modifica in un blocco `with`: `schema.create(...)` crea una tabella,
    `schema.table(...)` la modifica, la rinomina (`rename()`) o la elimina (`drop()`,
    `drop_if_exists()`); l'SQL parte alla chiusura del blocco;
  - 30 tipi di colonna (`id`, `string`, `decimal`, `enum`, `json`, `uuid`, `ip_address`,
    `datetime` con precisione, ...) e `custom()` per qualsiasi tipo del database;
  - le opzioni `nullable`, `default`, `use_current`, `unique`, `index`, `primary`,
    `references`, `collation`, `comment`, `starting_value`, le colonne calcolate
    `stored_as`/`virtual_as` e `change()` (con `using()` per convertire i valori);
  - indici su più colonne, parziali (`where`), su espressioni, con il metodo (`algorithm`,
    PostgreSQL), full-text e spaziali (PostgreSQL); vincoli `CHECK` (`check`, `drop_check`);
  - le opzioni di tabella `if_not_exists`, `temporary`, `strict`, `without_rowid`, `unlogged`;
  - `has_table`, `has_column`, `columns`, `tables`, `drop_all_tables`;
  - su SQLite, `DROP COLUMN` nativo quando basta; le modifiche che SQLite non sa fare con
    `ALTER TABLE` ricostruiscono la tabella partendo dalla sua `CREATE TABLE` originale: dati,
    indici, trigger, viste, vincoli `CHECK`, collation, colonne calcolate e contatore
    `AUTOINCREMENT` restano;
  - `Schema.register_dialect()` per aggiungere il dialetto di un altro database.
- Su SQLite, con le chiavi esterne attive, le migrazioni le sospendono e le controllano alla
  fine, prima del commit: una migrazione che lascia riferimenti rotti fallisce.
- `STUBS_PATH` (default `stubs`): i modelli del progetto per `make:migration` e `make:seeder`
  hanno la precedenza su quelli inclusi.
- `Connection.insert`, `update` e `delete` (e le versioni `await` di `AsyncConnection`): righe
  scritte senza SQL, con il segnaposto del driver (`?`, `%s`); `None` diventa `IS NULL`, una
  lista `IN (...)`, un `where` vuoto è un errore. `Database.register_driver(..., placeholder=...)`.
- **Migrazioni di dati** documentate come il modo di caricare la configurazione al primo
  avvio, una volta sola per database; `Schema.sync_auto_increment(...)` riallinea i contatori
  dopo righe scritte con il loro id (PostgreSQL).
- **Import ed export in SQL**, per il database della connessione o per un altro (`--dialect
  sqlite|postgresql`). Guida: `docs/dati.md`.
  - `remige db:export [FILE]` (`--table`, `--schema-only`, `--data-only`): schema e dati, con la
    `CREATE TABLE` scritta dal dialetto di destinazione, i valori come li vuole quel database,
    le chiavi esterne dopo i dati su PostgreSQL e i contatori riallineati;
  - `remige db:import FILE`: esegue un file SQL in un'unica transazione, si ferma se il file è
    per un altro database (intestazione `-- remige: dialect=...`);
  - `remige migrate --pretend --output FILE [--dialect ...]` e `migrate:rollback --pretend
    --output FILE`: l'SQL delle migrazioni pronto da eseguire, con la tabella `migrations`;
  - `remige schema:import [--table] [--file] [--dialect] [--name]`: una migrazione dalle tabelle
    che esistono già (o da un file SQL), registrata come eseguita se le tabelle ci sono;
  - `remige make:seeder Nome --from-table tabella`: un seeder con le righe della tabella;
  - `Seeder.run_sql_file("file.sql")`: un file SQL nella transazione dei seeder; con una
    cartella (`run_sql_file("catalogo")`) tutti i suoi `.sql`, in ordine di nome;
  - `remige db:export --per-table`: una cartella con un file per tabella (`001_teams.sql`, ...),
    numerati nell'ordine delle chiavi esterne; su PostgreSQL le chiavi in un ultimo file.
    `remige db:import CARTELLA` esegue tutti i suoi file in un'unica transazione;
  - due cartelle per i file SQL, per non mischiarli: `database/imports`
    (`IMPORTS_PATH`), da cui leggono `db:import`, `schema:import --file` e `run_sql_file()`,
    e `database/exports` (`EXPORTS_PATH`), dove scrivono `db:export` e
    `migrate --pretend --output`. Un percorso relativo vale dentro la cartella (`./` e i
    percorsi assoluti valgono così come sono);
  - `remige db:import` senza argomenti esegue tutti i `.sql` della cartella degli import, in
    ordine di nome; con una sottocartella i suoi `.sql`; con un file, solo se è un `.sql`;
    `db:export` senza nome scrive `export_<data>_<ora>.sql`, `db:export -` sullo schermo.
- La lettura delle tabelle esistenti: `Schema.inspect()` → `TableInfo` (colonne, chiavi, indici,
  `CHECK`), `reflect()` → la `Table` che le ricrea; nei dialetti `inspect`, `abstract_type`,
  `portable_expression`, `sync_auto_increment_sql`.
- `DataTransferError` per gli import e gli export falliti.
- `docs/nuovo-database.md`: come aggiungere un database SQL, con un esempio completo.
- `examples/database/imports/`: un file SQL di esempio da caricare con `remige db:import`.
- **`remige --help`** completo e in italiano: uso, opzioni (`-h`, `-V/--version`, `--app`), i
  comandi raggruppati per prefisso (`db:`, `make:`, `migrate`, ...) e come avere l'aiuto di un
  comando; `remige --version`; un comando scritto male riceve un suggerimento ("Forse
  cercavi: migrate"); gli errori sugli argomenti sono in italiano.

### Modificato
- **SQLite controlla le chiavi esterne**: il driver esegue `PRAGMA foreign_keys = ON` a ogni
  connessione (prima SQLite le ignorava). Una riga che riferisce una riga inesistente ora
  fallisce con `IntegrityError`, come su PostgreSQL; migrazioni e `db:import` le sospendono e le
  controllano alla fine.
- Il modulo database è diviso in `schema/` (lo schema builder, con un dialetto per ogni
  database in `schema/dialects/<database>/`), `migrations/`, `seeders/` e `commands/` (i
  comandi). Il nome della cartella dice il ruolo e quello del file il contenuto, senza
  suffissi: `dialects/postgres/dialect.py`, `migrations/generator.py`, `seeders/runner.py`.
  `drivers.py` diventa `database.py`. I modelli dei file generati sono
  file `.stub` in `migrations/stubs/` e `seeders/stubs/`. Struttura e convenzioni:
  `docs/database.md`.
- `make:migration` genera file che usano lo schema builder (`schema.create`, `schema.table`).
- `migrate:fresh` elimina le tabelle con lo schema builder; su SQLite elimina anche le viste.
- `--pretend` su SQLite esegue le migrazioni su una copia in memoria dello schema, senza dati:
  l'SQL mostrato è quello vero, anche per le ricostruzioni, e le migrazioni in sospeso si vedono
  a vicenda. Le letture di dati danno ancora risultati vuoti.
- `make:seeder` genera un seeder che non fa nulla finché non lo scrivi (prima eseguiva
  `execute("...")` e falliva con un errore SQL).
- `docs/cli.md` ha il riferimento completo dei 13 comandi inclusi: ogni argomento e opzione,
  le combinazioni ammesse e rifiutate, con esempi e output.

### Da fare (roadmap)
- Altri driver opzionali come extra: Redis per la cache, MySQL, ...
- Schema builder: dialetti per MySQL/MariaDB, poi SQL Server.
- Scope come *Unit of Work*: commit/rollback automatico sul confine del contesto.

## [0.1.0a2] - 2026-12-10

### ⚠️ Cambiamenti incompatibili
Remige passa dall'iniezione a decoratori alla **dependency injection a classi**.

- I servizi si registrano **per classe** invece che per nome: `app.register(Connessione, ...)` al
  posto di `app.register("db", ...)`, e `app.resolve(UserService)` restituisce un `UserService`.
- Rimossi `@inject` e `@with_db`: le dipendenze si dichiarano nel **costruttore** e le transazioni
  si gestiscono con `@transactional(Connessione)`.
- CLI: rimosso il decoratore `@app.console.command(...)`; i comandi sono sottoclassi di `Command`
  registrate con `app.console.add(...)`. Un comando inesistente ora restituisce exit code `2`
  (convenzione di `argparse`) invece di `1`.

### Aggiunto
- **Moduli inclusi**, solo con la libreria standard, ognuno con interfaccia, implementazioni
  scelte dalle impostazioni e provider; attivabili tutti con `DEFAULT_PROVIDERS`
  (documentati in `docs/moduli.md`, esempio in `examples/04_moduli_inclusi.py`):
  - `remige.modules.database`: database SQL; `Connection` per richiesta (righe come dizionari,
    pronta per `@transactional`) e `Database`; driver SQLite e PostgreSQL (extra
    `pip install "remige[postgres]"`, con psycopg 3), altri con `Database.register_driver()`;
  - `remige.modules.mail`: `Mailer` con `SmtpMailer`, `LogMailer` e `FakeMailer`; `Message` con HTML,
    cc/bcc e allegati;
  - `remige.modules.storage`: `Storage` con `LocalStorage` e `MemoryStorage`, protetto dai percorsi che
    escono dalla cartella;
  - `remige.modules.archive`: `ZipArchiver`, protetto da *zip slip* e *zip bomb*;
  - `remige.modules.cache`: `Cache` con `MemoryCache` (scadenza, `remember()`);
  - `remige.modules.log`: `logging.Logger` configurato dalle impostazioni.
- **Migrazioni del database**: file versionati in `database/migrations/`
  con una sottoclasse di `Migration` (`up()`/`down()`), eseguiti a *batch* e ognuno in una
  transazione. Comandi `make:migration`, `migrate`, `migrate:status`, `migrate:rollback`,
  `migrate:reset`, `migrate:refresh`, `migrate:fresh` con le opzioni `--step`,
  `--path`, `--force` e conferma con `APP_ENV=production`), aggiunti da `DatabaseProvider`;
  `make:migration` precompila il file dal nome (`create_users_table`, `add_x_to_users_table`).
  `Migrator` per usarle dal codice; `MigrationError`. Guida in `docs/migrazioni.md`, esempio in
  `examples/database/migrations/`.
- **Comando `remige`** (anche `python -m remige`): trova l'applicazione con
  `--app modulo:variabile`, `REMIGE_APP`, `bootstrap/app.py`/`app.py`/`main.py`, o usa i moduli
  inclusi; `remige migrate` funziona in un progetto con solo `.env` e `database/migrations/`.
- **`AsyncConnection`** per gli endpoint `async def`: stessi metodi di `Connection` con `await`,
  connessione aperta al primo uso e chiusa a fine scope; psycopg async per PostgreSQL, SQLite in un
  thread. `Database.register_driver(..., async_driver=...)`.
- **Seeder**: classi in `database/seeders/` con le dipendenze nel costruttore, eseguite in
  un'unica transazione; `Seeder.call()` per chiamarne altri. Comandi `remige db:seed [--class]`,
  `remige make:seeder` e opzione `--seed` di `migrate`, `migrate:fresh`, `migrate:refresh`.
  `SeederRunner` per usarli dal codice; `SeederError`. Guida in `docs/seeder.md`, esempio in
  `examples/database/seeders/`.
- **`migrate --pretend`** e **`migrate:rollback --pretend`**: mostrano l'SQL senza eseguirlo.
- **`remige schema:dump [--prune]`**: salva lo schema in `database/schema/<database>-schema.sql`
  (`SCHEMA_PATH`); su un database vuoto `migrate` lo carica prima delle migrazioni successive.
  PostgreSQL usa `pg_dump`/`psql`, con la password in `PGPASSWORD`.
- **`app.override(Tipo, oggetto)`**: sostituisce un servizio dentro un `with`, per i test.
- **Pool di connessioni** per PostgreSQL (`DB_POOL=true`, `DB_POOL_MIN`, `DB_POOL_MAX`,
  `DB_POOL_TIMEOUT`), con `psycopg_pool` (ora nell'extra `postgres`), sincrono e asincrono:
  le richieste prendono in prestito una connessione aperta e la restituiscono, dopo un rollback
  delle modifiche non confermate. `Database.register_driver(..., pool=..., async_pool=...)`
  per altri database.
- **`Config`**: impostazioni lette da `.env` e variabili d'ambiente, con letture tipizzate;
  ogni `Application` ne ha una, iniettabile ovunque. `ConfigError` e `UnsafePathError`.
- **Autowiring per tipo**: il `Container` costruisce i servizi leggendo le annotazioni del
  costruttore (o della factory), ricorsivamente. Le classi concrete non registrate si costruiscono
  da sole; classi astratte e `Protocol` si collegano a un'implementazione
  (`app.singleton(Mailer, SmtpMailer)`).
- Scorciatoie di registrazione `app.transient()`, `app.scoped()`, `app.singleton()` e
  `app.instance()` (oggetto già pronto, non chiuso da Remige allo `shutdown`).
- **`ServiceProvider`** con le fasi `register()` e `boot()`:
  `Application(providers=[...])` e `app.register_provider(...)`.
- **`Command`**: comandi CLI a classi con argomenti e opzioni `argparse`, dipendenze nel
  costruttore e `handle()` anche `async def`.
- **`@transactional(Connessione)`**: commit/rollback attorno ai metodi dei servizi, anche con
  driver async; le transazioni annidate si uniscono a quella esterna (un solo commit).
- `resolve(Tipo)`: prende un servizio dallo scope attivo dove non c'è un costruttore (endpoint a
  funzione, script).
- Controlli sul grafo delle dipendenze: `CircularDependencyError`, `ScopeMismatchError` (un
  `app_singleton` che dipende da un servizio `scoped`, anche indirettamente) e
  `UnresolvableDependencyError`.
- `RemigeMiddleware` (`remige.asgi`): middleware ASGI che apre uno scope per ogni richiesta HTTP o
  connessione WebSocket e chiude gli `app_singleton` allo spegnimento del server (lifespan).
  Nessuna dipendenza esterna; documentato in `docs/web.md`, esempio in `examples/03_fastapi.py`.
- Supporto ai **driver asincroni**: `app.scope_async()` e il nuovo `app.shutdown_async()`
  attendono `aclose()`/`close()` asincroni.
- `AsyncResourceError`: sollevata quando una connessione async è usata da `@transactional` su un
  metodo sincrono, invece di perdere il commit in silenzio.
- Marcatore `py.typed` (PEP 561): i type checker ora usano le annotazioni di Remige.
- Pubblicazione automatica su PyPI e release su GitHub quando si crea un tag `v*`
  (`.github/workflows/release.yml`, con Trusted Publishing: nessun token salvato).
- `.env.example` con tutte le impostazioni dei moduli inclusi.
- `SECURITY.md` per segnalare vulnerabilità in privato; template per bug e proposte.
- Copertura dei test misurata in CI (soglia minima 95%, oggi al 100%) e pubblicata su Codecov
  (token nel secret `CODECOV_TOKEN`);
  controllo dei tipi con mypy e della formattazione in CI; Dependabot aggiorna le GitHub Actions
  ogni settimana.
- CI: un job di integrazione prova il modulo database su un PostgreSQL vero (container di
  servizio, `pytest -m integration tests/integration`).

### Modificato
- `migrate:status` e le altre letture non creano più la tabella `migrations`: la crea il primo
  `migrate`.
- **Test riscritti con pytest**, in una cartella `tests/` che ricalca i pacchetti
  (`tests/container`, `tests/modules/database/migrations`, ...): `pytest tests/container` prova
  solo il container. I test unitari non usano servizi veri (PostgreSQL è simulato) e coprono il
  100%; quelli su un PostgreSQL vero sono in `tests/integration`, con `pytest -m integration`.
- Le migrazioni sono il sottopacchetto `remige.modules.database.migrations` (`migration`,
  `migrator`, `stubs`, `commands`); gli import da `remige.modules.database` non cambiano.
- README in inglese (anche la descrizione su PyPI); le guide in `docs/` restano in italiano.
- **Le impostazioni si controllano all'avvio**: ogni provider dei moduli inclusi crea il suo
  servizio in `boot()`, quindi un `DATABASE_URL` senza driver (o senza psycopg), `MAIL_HOST`
  mancante o un `LOG_LEVEL` sbagliato fermano `Application(...)` invece della prima richiesta.
  `Database.register_driver()` accetta `requires=(pacchetto, comando)` per questo controllo.
- **Login SMTP in chiaro rifiutato**: con un utente, `SmtpMailer` richiede STARTTLS o SSL;
  `MAIL_INSECURE_LOGIN=true` per i server locali che non li supportano.
- `remige.modules.database` è ora un pacchetto (`connection`, `drivers`, `pool`, `migrations/`,
  `provider`); gli import da `remige.modules.database` non cambiano.
- SQLite apre le connessioni con `autocommit=False`: anche `CREATE`/`ALTER TABLE` stanno in una
  transazione e il rollback le annulla.
- **Avvio più veloce**: i moduli inclusi si caricano al primo uso, `asyncio` solo per i comandi
  async e `smtplib`/`ssl` solo all'invio di un'email. `import remige` passa da ~105 a ~48 ms,
  di cui ~43 sono la libreria standard di base (`typing`, `inspect`, `pathlib`, `logging`).
- La versione si scrive solo in `__version__` (`src/remige/__init__.py`); `pyproject.toml` la legge
  da lì. I link del README sono assoluti, così funzionano anche sulla pagina PyPI.
- Pacchetto riorganizzato: il sottopacchetto `container/` raccoglie container, scope e contesto;
  il sottopacchetto `modules/` raccoglie i moduli inclusi; nella radice stanno i moduli singoli
  `application`, `config`, `console`, `provider`, `transactional` e `asgi`.
- `run_in_context()` e `run_in_context_async()` sono tipizzati: restituiscono il tipo della
  funzione eseguita.
- Attivazione dello scope centralizzata in `activate_scope()` (`container/context.py`), usata sia da
  `Application.scope()` sia da `Application.scope_async()`.
- Documentazione: `docs/decoratori.md` sostituito da `docs/transazioni.md`; `docs/concetti.md` e
  `docs/cli.md` riscritti per l'API a classi.

### Corretto
- Con driver async `commit`, `rollback` e `close` venivano chiamati senza `await`: il commit non
  avveniva e le connessioni restavano aperte (solo un `RuntimeWarning: coroutine was never awaited`).
- La chiusura degli `app_singleton` ora registra gli errori nel logger `remige`, come quella delle
  risorse `scoped`, invece di ignorarli.
- Annotazioni dei context manager: `Generator`/`AsyncGenerator` al posto di `Iterator`
  (deprecato con `@contextmanager`); aggiunto il tipo di ritorno mancante a `scope_async()`.
- Esempi in `examples/` tipizzati: passano `mypy --strict` e `pyright` in modalità strict.

## [0.1.0.dev1] - 2026-12-09

### Aggiunto
- `Application` istanziabile con `Container` dedicato (nessun Singleton globale).
- Tre cicli di vita: `transient`, `scoped`, `app_singleton`.
- Isolamento dello scope per contesto tramite `contextvars` (sicuro con asyncio e thread).
- Decoratori `@inject` e `@with_db`, entrambi *async-aware*.
- Creazione thread-safe degli `app_singleton`.
- Chiusura ordinata delle risorse `scoped` a fine contesto e degli `app_singleton` allo `shutdown`.
- CLI a decoratori (`app.console.command`), con esecuzione dei comandi dentro uno scope.
- Suite di test completa, incluso il test di isolamento tra contesti concorrenti.
