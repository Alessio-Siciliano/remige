"""Esempio 04 — I moduli inclusi in Remige.

Cosa mostra
-----------
Remige include già i servizi che servono quasi a ogni applicazione. Si attivano
tutti insieme con ``DEFAULT_PROVIDERS`` e si configurano con le impostazioni
(variabili d'ambiente o file ``.env``):

    Modulo                    Classe da chiedere nel costruttore   Impostazioni principali
    remige.modules.database   Connection                           DATABASE_URL
    remige.modules.mail       Mailer                               MAIL_DRIVER, MAIL_HOST, ...
    remige.modules.storage    Storage                              STORAGE_DRIVER, STORAGE_ROOT
    remige.modules.archive    ZipArchiver                          (usa lo Storage)
    remige.modules.cache      Cache                                CACHE_DRIVER, CACHE_TTL
    remige.modules.log        logging.Logger                       LOG_LEVEL, LOG_FILE

Il caso d'uso: un servizio esporta gli utenti in CSV, li comprime in uno zip e
li invia per email come allegato. Il servizio chiede tutto quello che gli serve
nel costruttore, e non sa nulla di come è configurato: il database potrebbe
essere un file o essere in memoria, la mail potrebbe partire davvero (SMTP) o
finire nel log. Lo decidono le impostazioni.

Esegui con (dalla radice del progetto)::

    python examples/04_moduli_inclusi.py

Output atteso (righe di log; l'email non parte davvero perché MAIL_DRIVER=log)::

    ... INFO     esempio: Esportati 3 utenti in export/utenti.csv
    ... INFO     esempio: Email (non inviata, MAIL_DRIVER=log) a capo@example.com — oggetto: Export utenti
    In allegato l'export di 3 utenti.
    ... INFO     esempio: Conteggio utenti (dalla cache): 3
"""

from __future__ import annotations

import logging

from remige import DEFAULT_PROVIDERS, Application, Config, transactional
from remige.modules.archive import ZipArchiver
from remige.modules.cache import Cache
from remige.modules.database import Connection
from remige.modules.mail import Attachment, Mailer, Message
from remige.modules.storage import Storage

# --- 1. Il servizio -----------------------------------------------------------


class ExportUtenti:
    """Esporta gli utenti e li invia per email.

    Ogni parametro del costruttore è un servizio di un modulo incluso: il
    container li crea e li passa già configurati.
    """

    def __init__(
        self,
        db: Connection,  # la connessione al database di questa richiesta
        storage: Storage,  # dove salvare i file
        archiver: ZipArchiver,  # per creare lo zip (lavora sullo stesso Storage)
        mailer: Mailer,  # per inviare l'email
        cache: Cache,  # per non ricalcolare il conteggio a ogni chiamata
        log: logging.Logger,  # il log dell'applicazione
    ) -> None:
        self.db = db
        self.storage = storage
        self.archiver = archiver
        self.mailer = mailer
        self.cache = cache
        self.log = log

    @transactional(Connection)
    def prepara_dati(self) -> None:
        """Crea la tabella e qualche utente di esempio (commit automatico alla fine)."""
        self.db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
        for nome in ("Ada", "Alan", "Grace"):
            self.db.execute(
                "INSERT INTO users (name, email) VALUES (?, ?)", (nome, f"{nome.lower()}@example.com")
            )

    def esporta_e_invia(self, destinatario: str) -> None:
        # 1. Legge gli utenti: ogni riga è un dizionario {colonna: valore}.
        utenti = self.db.fetch_all("SELECT name, email FROM users ORDER BY id")

        # 2. Scrive il CSV nello storage.
        righe = ["nome;email", *(f"{u['name']};{u['email']}" for u in utenti)]
        self.storage.put("export/utenti.csv", "\n".join(righe))
        self.log.info("Esportati %d utenti in export/utenti.csv", len(utenti))

        # 3. Lo comprime in uno zip, sempre nello storage.
        zip_path = self.archiver.create("export/utenti.zip", ["export/utenti.csv"], base="export")

        # 4. Invia lo zip come allegato.
        self.mailer.send(
            Message(
                to=destinatario,
                subject="Export utenti",
                text=f"In allegato l'export di {len(utenti)} utenti.",
                attachments=[Attachment("utenti.zip", self.storage.get(zip_path), "application/zip")],
            )
        )

    def conta_utenti(self) -> int:
        # La prima volta esegue la query, poi per 60 secondi risponde la cache.
        totale: int = self.cache.remember(
            "utenti:conteggio", lambda: self.db.fetch_value("SELECT count(*) FROM users"), ttl=60
        )
        return totale


# --- 2. L'applicazione --------------------------------------------------------

# In un progetto vero queste impostazioni arrivano dal file .env o dalle variabili
# d'ambiente (basta `Application(providers=DEFAULT_PROVIDERS)`). Qui le scriviamo
# per avere un esempio che non crea file sul disco.
impostazioni = Config(
    {
        "APP_NAME": "esempio",
        "DATABASE_URL": "sqlite:///:memory:",  # database in memoria
        "STORAGE_DRIVER": "memory",  # file in memoria
        "MAIL_DRIVER": "log",  # le email finiscono nel log invece di partire
    }
)

app = Application(providers=DEFAULT_PROVIDERS, config=impostazioni)

if __name__ == "__main__":
    # Tutto avviene in un unico scope, cioè con un'unica connessione: il database
    # in memoria esiste solo finché la sua connessione è aperta.
    with app.scope():
        export = app.resolve(ExportUtenti)
        export.prepara_dati()
        export.esporta_e_invia("capo@example.com")
        export.log.info("Conteggio utenti (dalla cache): %d", export.conta_utenti())

    app.shutdown()
