"""Esempio 01 — Le basi di Remige.

Cosa mostra
-----------
Una piccola applicazione che registra utenti in un database SQLite. Ogni classe ha
un ruolo preciso, come in un progetto vero:

    Impostazioni       la configurazione dell'applicazione (nome, percorso del DB, ...)
    UtenteRepository   parla con il database: contiene solo le query SQL
    UtenteService      la logica di business: decide cosa fare e apre la transazione
    AppProvider        dice al container COME creare ogni servizio e QUANTO deve vivere

Le classi non si creano mai a mano: le chiede il codice al container
(``app.resolve(...)``), che costruisce anche le loro dipendenze leggendo i tipi
dei costruttori. Per esempio ``UtenteService`` chiede un ``UtenteRepository``,
che a sua volta chiede una ``sqlite3.Connection``: il container le crea in
quest'ordine e le collega.

Esegui con (dalla radice del progetto)::

    python examples/01_base.py

Output atteso::

    [Esempio Remige] utente 'Alice' registrato (utenti nel database: 1)
    [Esempio Remige] utente 'Bob' registrato (utenti nel database: 1)

Il conteggio è 1 entrambe le volte perché ogni "richiesta" ha la propria
connessione a un database in memoria, nuovo e vuoto: è l'isolamento tra scope.
"""

from __future__ import annotations

import sqlite3

from remige import Application, ServiceProvider, transactional

# --- 1. Le classi dell'applicazione ------------------------------------------


class Impostazioni:
    """La configurazione. Non ha dipendenze: il container la crea con ``Impostazioni()``."""

    def __init__(self) -> None:
        self.nome_app = "Esempio Remige"


class UtenteRepository:
    """Accesso ai dati degli utenti: solo SQL, nessuna logica di business.

    Chiede la connessione nel costruttore: il container gli passa quella della
    richiesta corrente.
    """

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def crea_tabella(self) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")

    def inserisci(self, nome: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))

    def conta(self) -> int:
        return int(self.db.execute("SELECT count(*) FROM users").fetchone()[0])


class UtenteService:
    """Logica di business: usa il repository e la configurazione, ricevuti nel costruttore."""

    def __init__(self, utenti: UtenteRepository, impostazioni: Impostazioni) -> None:
        self.utenti = utenti
        self.impostazioni = impostazioni

    # @transactional apre una transazione sulla connessione della richiesta:
    # commit se il metodo termina bene, rollback se solleva un'eccezione.
    @transactional(sqlite3.Connection)
    def registra(self, nome: str) -> None:
        self.utenti.crea_tabella()
        self.utenti.inserisci(nome)
        totale = self.utenti.conta()
        print(f"[{self.impostazioni.nome_app}] utente '{nome}' registrato (utenti nel database: {totale})")


# --- 2. La registrazione dei servizi -----------------------------------------


class AppProvider(ServiceProvider):
    """Registra i servizi nel container, scegliendo per ognuno quanto deve vivere (lo scope)."""

    def register(self) -> None:
        # Connessione: SCOPED, cioè una per richiesta, chiusa alla fine della richiesta.
        # Serve una factory (la lambda) perché la connessione non si crea con `sqlite3.Connection()`.
        self.app.scoped(sqlite3.Connection, lambda: sqlite3.connect(":memory:"))

        # Configurazione: SINGLETON, cioè una sola istanza per tutta l'applicazione.
        self.app.singleton(Impostazioni)

        # Repository e servizio: TRANSIENT, cioè creati nuovi ogni volta che vengono chiesti.
        # Sono classi concrete, quindi registrarli è facoltativo: il container saprebbe
        # costruirli comunque, e "transient" è proprio lo scope che userebbe.
        self.app.transient(UtenteRepository)
        self.app.transient(UtenteService)


# --- 3. L'applicazione -------------------------------------------------------

app = Application(providers=[AppProvider])

if __name__ == "__main__":
    for nome in ("Alice", "Bob"):
        # Ogni `with app.scope()` è una "richiesta": dentro, tutti i servizi ricevono la
        # stessa connessione; all'uscita la connessione viene chiusa.
        with app.scope():
            servizio = app.resolve(UtenteService)  # il container costruisce tutto il grafo
            servizio.registra(nome)

    app.shutdown()  # chiude i singleton (qui nessuno ha close(), ma è buona abitudine)
