"""Test della connessione: una per richiesta, righe come dizionari, transazioni e rollback."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from remige import Application, Config, ConfigError, DatabaseProvider, transactional
from remige.modules.database import Connection, Database


class UtenteRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def crea(self, nome: str) -> None:
        self.db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, name TEXT)")
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))

    @transactional(Connection)
    def crea_e_fallisci(self, nome: str) -> None:
        self.db.execute("INSERT INTO users (name) VALUES (?)", (nome,))
        raise ValueError("errore dopo l'insert")

    def tutti(self) -> list[dict[str, Any]]:
        return self.db.fetch_all("SELECT id, name FROM users ORDER BY id")


@pytest.fixture
def app_sqlite(tmp_path: Path) -> Application:
    """Un'applicazione con il database su un file SQLite temporaneo."""
    url = f"sqlite:///{tmp_path / 'test.db'}"
    return Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": url}))


def test_query_con_righe_come_dizionari(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        app_sqlite.resolve(UtenteRepository).crea("Ada")
    with app_sqlite.scope():  # nuova richiesta, nuova connessione: i dati sono stati salvati
        repo = app_sqlite.resolve(UtenteRepository)
        assert repo.tutti() == [{"id": 1, "name": "Ada"}]
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (1,)) == {"name": "Ada"}
        assert repo.db.fetch_one("SELECT name FROM users WHERE id = ?", (99,)) is None
        assert repo.db.fetch_value("SELECT count(*) FROM users") == 1


def test_rollback_annulla_le_modifiche(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        repo = app_sqlite.resolve(UtenteRepository)
        repo.crea("Ada")
        with pytest.raises(ValueError, match="errore dopo l'insert"):
            repo.crea_e_fallisci("Bob")
        assert [u["name"] for u in repo.tutti()] == ["Ada"]


def test_una_connessione_per_scope_chiusa_alla_fine(app_sqlite: Application) -> None:
    with app_sqlite.scope():
        prima = app_sqlite.resolve(Connection)
        assert prima is app_sqlite.resolve(Connection)
    with app_sqlite.scope():
        assert app_sqlite.resolve(Connection) is not prima
    with pytest.raises(sqlite3.ProgrammingError):  # la connessione della prima richiesta è chiusa
        prima.execute("SELECT 1")


def test_url_in_memoria() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 1 + 1") == 2
    db.close()


def test_query_senza_parametri_con_simbolo_percentuale() -> None:
    db = Database("sqlite:///:memory:").connect()
    assert db.fetch_value("SELECT 'sconto 10%'") == "sconto 10%"
    db.close()


def test_errori_di_configurazione_fermano_l_avvio() -> None:
    with pytest.raises(ConfigError, match="mysql"):
        Application(providers=[DatabaseProvider], config=Config({"DATABASE_URL": "mysql://db/app"}))


# -- insert, update e delete senza SQL ------------------------------------------


@pytest.fixture
def db() -> Iterator[Connection]:
    """Una connessione SQLite in memoria con la tabella ``settings``."""
    conn = Database("sqlite:///:memory:").connect()
    conn.execute('CREATE TABLE settings (id INTEGER PRIMARY KEY, "key" TEXT, value TEXT)')
    yield conn
    conn.close()


def _righe(db: Connection) -> list[dict[str, Any]]:
    return db.fetch_all('SELECT "key", value FROM settings ORDER BY id')


def test_insert_una_riga_o_una_lista(db: Connection) -> None:
    assert db.insert("settings", {"key": "lingua", "value": "it"}) == 1
    assert db.insert("settings", [{"key": "tema", "value": "scuro"}, {"key": "fuso"}]) == 2
    assert db.insert("settings", []) == 0  # nessuna riga: nessuna query
    assert _righe(db) == [
        {"key": "lingua", "value": "it"},
        {"key": "tema", "value": "scuro"},
        {"key": "fuso", "value": None},  # righe con colonne diverse: ognuna con le sue
    ]


def test_insert_di_una_riga_senza_colonne(db: Connection) -> None:
    with pytest.raises(ValueError, match="riga senza colonne"):
        db.insert("settings", [{"key": "a"}, {}])


def test_update_e_delete_restituiscono_le_righe_toccate(db: Connection) -> None:
    db.insert("settings", [{"key": "lingua", "value": "it"}, {"key": "tema"}, {"key": "fuso", "value": "x"}])
    assert db.update("settings", {"value": "en"}, where={"key": "lingua"}) == 1
    assert db.update("settings", {"value": "chiaro"}, where={"value": None}) == 1  # IS NULL
    assert db.update("settings", {"value": "?"}, where={"key": "nessuna"}) == 0
    assert _righe(db) == [
        {"key": "lingua", "value": "en"},
        {"key": "tema", "value": "chiaro"},
        {"key": "fuso", "value": "x"},
    ]
    assert db.delete("settings", where={"key": ["lingua", "tema"], "value": ("en", "chiaro")}) == 2
    assert db.delete("settings", where={"key": {"fuso"}}) == 1
    assert _righe(db) == []


def test_where_e_values_vuoti_sono_errori(db: Connection) -> None:
    with pytest.raises(ValueError, match="where vuoto"):
        db.delete("settings", where={})
    with pytest.raises(ValueError, match="where vuoto"):
        db.update("settings", {"value": "x"}, where={})
    with pytest.raises(ValueError, match="la lista di 'key' è vuota"):
        db.delete("settings", where={"key": []})
    with pytest.raises(ValueError, match="nessuna colonna da aggiornare"):
        db.update("settings", {}, where={"key": "lingua"})


class CursoreFinto:
    def __init__(self, registro: list[tuple[str, Any]]) -> None:
        self.registro = registro
        self.rowcount = 7

    def execute(self, sql: str, params: Any = None) -> None:
        self.registro.append((sql, params))


class RawFinta:
    """Una connessione DB-API che registra le query invece di eseguirle."""

    def __init__(self) -> None:
        self.query: list[tuple[str, Any]] = []

    def cursor(self) -> CursoreFinto:
        return CursoreFinto(self.query)

    def commit(self) -> None: ...
    def rollback(self) -> None: ...
    def close(self) -> None: ...


def test_sql_con_il_segnaposto_del_driver_e_nomi_tra_virgolette() -> None:
    raw = RawFinta()
    db = Connection(raw, placeholder="%s")
    assert db.insert('ta"b', {"a": 1, 'b"c': 2}) == 1
    assert db.update("t", {"a": 1}, where={"b": 2, "c": None, "d": [3, 4]}) == 7  # il rowcount del driver
    assert db.delete("t", where={"a": (1,)}) == 7
    assert raw.query == [
        ('INSERT INTO "ta""b" ("a", "b""c") VALUES (%s, %s)', [1, 2]),
        ('UPDATE "t" SET "a" = %s WHERE "b" = %s AND "c" IS NULL AND "d" IN (%s, %s)', [1, 2, 3, 4]),
        ('DELETE FROM "t" WHERE "a" IN (%s)', [1]),
    ]


# -- SQLite: leggere e poi scrivere mentre un'altra connessione scrive (#46) ---------------------


class ConnessioneContata(sqlite3.Connection):
    """La connessione di sqlite3, che conta i rollback: per vedere se Remige ha riprovato."""

    rollback_fatti = 0

    def rollback(self) -> None:
        ConnessioneContata.rollback_fatti += 1
        super().rollback()


def file_condiviso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, attesa: float) -> Database:
    """Un file SQLite con la tabella ``t``, da aprire con più connessioni, che aspettano il
    lucchetto di scrittura al massimo ``attesa`` secondi."""
    connect = sqlite3.connect

    def con_attesa(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connessione: sqlite3.Connection = connect(
            *args, **{**kwargs, "timeout": attesa, "factory": ConnessioneContata}
        )
        return connessione

    monkeypatch.setattr(sqlite3, "connect", con_attesa)
    ConnessioneContata.rollback_fatti = 0
    return con_la_tabella(Database(f"sqlite:///{tmp_path / 'app.sqlite3'}"))


@pytest.fixture
def stesso_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Database:
    """L'attesa ridotta a 50 ms: un test che deve fallire non aspetta i 5 secondi predefiniti."""
    return file_condiviso(tmp_path, monkeypatch, attesa=0.05)


@pytest.fixture
def stesso_file_paziente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Database:
    """L'attesa normale di SQLite, 5 secondi: per un test che deve riuscire. Con 50 ms, su una
    macchina carica (la CI) il thread che lascia il lucchetto può arrivare dopo la fine
    dell'attesa, e il test fallirebbe senza un difetto vero."""
    return file_condiviso(tmp_path, monkeypatch, attesa=5.0)


def con_la_tabella(database: Database) -> Database:
    db = database.connect()
    db.execute("CREATE TABLE t (x INTEGER)")
    db.commit()
    db.close()
    return database


def test_leggere_e_poi_scrivere_dopo_il_commit_di_un_altra_connessione(stesso_file: Database) -> None:
    a, b = stesso_file.connect(), stesso_file.connect()
    letti = a.fetch_value("SELECT count(*) FROM t")  # la transazione di a resta aperta
    b.insert("t", {"x": 1})
    b.commit()

    a.insert("t", {"x": 2})  # prima: "database is locked" (SQLITE_BUSY_SNAPSHOT)
    a.commit()

    assert letti == 0  # letto prima del commit di b: come su PostgreSQL in READ COMMITTED
    assert a.fetch_value("SELECT count(*) FROM t") == 2
    a.close()
    b.close()


def test_leggere_e_poi_scrivere_mentre_un_altra_connessione_scrive(stesso_file_paziente: Database) -> None:
    a, b = stesso_file_paziente.connect(), stesso_file_paziente.connect()
    timer = threading.Timer(0.02, b.commit)
    try:
        a.fetch_value("SELECT count(*) FROM t")
        b.insert("t", {"x": 1})  # b tiene il lucchetto di scrittura, e lo lascia fra 20 ms
        timer.start()

        # senza il secondo tentativo: "database is locked" subito (SQLITE_BUSY), qualunque sia
        # l'attesa, perché SQLite non fa aspettare una transazione che ha già letto
        a.insert("t", {"x": 2})
        a.commit()

        timer.join()
        assert a.fetch_value("SELECT count(*) FROM t") == 2
    finally:
        timer.cancel()
        if timer.ident is not None:  # avviato: aspetta che abbia finito prima di chiudere
            timer.join()
        a.close()
        b.close()


def test_se_l_altra_non_lascia_il_lucchetto_l_errore_arriva_dopo_l_attesa(stesso_file: Database) -> None:
    a, b = stesso_file.connect(), stesso_file.connect()
    a.fetch_value("SELECT count(*) FROM t")
    b.insert("t", {"x": 1})  # b non lascia il lucchetto: anche il secondo tentativo aspetta invano

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        a.insert("t", {"x": 2})

    b.rollback()
    a.close()
    b.close()


def test_senza_letture_aperte_l_attesa_finita_resta_un_errore(stesso_file: Database) -> None:
    a, b = stesso_file.connect(), stesso_file.connect()
    a.fetch_value("SELECT count(*) FROM t")
    a.commit()  # la lettura è chiusa: la prossima scrittura aspetta il suo turno
    b.insert("t", {"x": 1})  # e b non lascia il lucchetto
    rollback_prima = ConnessioneContata.rollback_fatti

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        a.insert("t", {"x": 2})

    assert ConnessioneContata.rollback_fatti == rollback_prima  # nessun secondo tentativo
    b.rollback()
    a.close()
    b.close()


def test_tante_connessioni_che_leggono_e_scrivono_insieme(tmp_path: Path) -> None:
    """Come API, worker e scheduler: ognuno controlla qualcosa e poi scrive. Con l'attesa
    normale di SQLite: chi trova il lucchetto occupato fa la coda."""
    stesso_file = con_la_tabella(Database(f"sqlite:///{tmp_path / 'app.sqlite3'}"))
    insieme = threading.Barrier(8)
    errori: list[Exception] = []

    def lavora() -> None:
        db = stesso_file.connect()
        insieme.wait()
        for i in range(25):
            try:
                db.fetch_value("SELECT count(*) FROM t")
                db.insert("t", {"x": i})
                db.commit()
            except Exception as errore:  # noqa: BLE001 - li conta il test
                errori.append(errore)
                db.rollback()
        db.close()

    threads = [threading.Thread(target=lavora) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errori == []
    db = stesso_file.connect()
    assert db.fetch_value("SELECT count(*) FROM t") == 200
    db.close()
