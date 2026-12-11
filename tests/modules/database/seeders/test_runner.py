"""Il SeederRunner: trova i seeder, li costruisce con le dipendenze e li esegue in una transazione."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import SeederError
from remige.modules.database import Connection, Seeder

from .conftest import Progetto

UTENTI = """
    from remige.modules.database import Connection, Seeder


    class UtentiSeeder(Seeder):
        def __init__(self, db: Connection) -> None:
            self.db = db

        def run(self) -> None:
            self.db.execute("INSERT INTO users (name) VALUES ('Ada')")
"""

PRINCIPALE = """
    from remige.modules.database import Seeder

    from .utenti_seeder import UtentiSeeder


    class DatabaseSeeder(Seeder):
        def run(self) -> None:
            self.call(UtentiSeeder)
"""

ROTTO = """
    from remige.modules.database import Seeder


    class RottoSeeder(Seeder):
        def run(self) -> None:
            raise RuntimeError("boom")
"""


def test_database_seeder_chiama_gli_altri(progetto: Progetto) -> None:
    progetto.scrivi("utenti_seeder.py", UTENTI)
    progetto.scrivi("database_seeder.py", PRINCIPALE)
    with progetto.app.scope():
        assert progetto.runner().seed() == ["DatabaseSeeder", "UtentiSeeder"]
    assert progetto.utenti() == ["Ada"]


def test_un_seeder_solo(progetto: Progetto) -> None:
    progetto.scrivi("utenti_seeder.py", UTENTI)
    with progetto.app.scope():
        assert progetto.runner().seed("UtentiSeeder") == ["UtentiSeeder"]
        assert set(progetto.runner().seeders()) == {"UtentiSeeder"}


def test_se_un_seeder_fallisce_non_resta_nulla(progetto: Progetto) -> None:
    progetto.scrivi("utenti_seeder.py", UTENTI)
    progetto.scrivi("rotto_seeder.py", ROTTO)
    progetto.scrivi(
        "database_seeder.py",
        """
        from remige.modules.database import Seeder

        from .rotto_seeder import RottoSeeder
        from .utenti_seeder import UtentiSeeder


        class DatabaseSeeder(Seeder):
            def run(self) -> None:
                self.call(UtentiSeeder, RottoSeeder)
        """,
    )
    with progetto.app.scope(), pytest.raises(SeederError, match="'RottoSeeder' è fallito: boom"):
        progetto.runner().seed()
    assert progetto.utenti() == []  # anche Ada, inserita prima, è annullata


def test_seeder_senza_run(progetto: Progetto) -> None:
    progetto.scrivi(
        "vuoto.py", "from remige.modules.database import Seeder\n\nclass VuotoSeeder(Seeder): ...\n"
    )
    with progetto.app.scope(), pytest.raises(SeederError, match="deve implementare run"):
        progetto.runner().seed("VuotoSeeder")


def test_seeder_inesistente(progetto: Progetto) -> None:
    with progetto.app.scope(), pytest.raises(SeederError, match="make:seeder DatabaseSeeder"):
        progetto.runner().seed()  # la cartella non c'è nemmeno


def test_file_non_validi(progetto: Progetto) -> None:
    progetto.scrivi("_aiuti.py", "X = 1")  # ignorato
    progetto.scrivi("utenti_seeder.py", UTENTI)
    progetto.scrivi("copia.py", UTENTI)
    with progetto.app.scope(), pytest.raises(SeederError, match="Due seeder si chiamano 'UtentiSeeder'"):
        progetto.runner().seeders()
    (progetto.cartella / "copia.py").unlink()
    progetto.scrivi("con-trattino.py", "")
    with progetto.app.scope(), pytest.raises(SeederError, match="non valido"):
        progetto.runner().seeders()


def test_i_file_modificati_si_rileggono(progetto: Progetto) -> None:
    progetto.scrivi("utenti_seeder.py", UTENTI)
    with progetto.app.scope():
        progetto.runner().seed("UtentiSeeder")
    progetto.scrivi("utenti_seeder.py", UTENTI.replace("Ada", "Grace"))
    with progetto.app.scope():
        progetto.runner().seed("UtentiSeeder")
    assert progetto.utenti() == ["Ada", "Grace"]


def test_call_fuori_da_db_seed(progetto: Progetto) -> None:
    """Un seeder si può usare anche da solo, es. in un test: ``call()`` risolve nello scope."""
    progetto.scrivi("utenti_seeder.py", UTENTI)
    with progetto.app.scope():
        utenti = progetto.runner().seeders()["UtentiSeeder"]
        Seeder().call(utenti)
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == ["Ada"]


# -- make:seeder ---------------------------------------------------------------------------


def test_make_crea_un_file_pronto(progetto: Progetto) -> None:
    with progetto.app.scope():
        file = progetto.runner().make("ProdottiInVetrinaSeeder")
        assert file.name == "prodotti_in_vetrina_seeder.py"
        assert (file.parent / "__init__.py").exists()  # per gli import relativi tra seeder
        assert "class ProdottiInVetrinaSeeder(Seeder):" in file.read_text()
        assert "ProdottiInVetrinaSeeder" in progetto.runner().seeders()
        with pytest.raises(SeederError, match="esiste già"):
            progetto.runner().make("ProdottiInVetrinaSeeder")


def test_make_del_seeder_principale(progetto: Progetto) -> None:
    with progetto.app.scope():
        file = progetto.runner().make("DatabaseSeeder")
        assert file.name == "database_seeder.py"
        assert progetto.runner().seed() == ["DatabaseSeeder"]  # il modello vuoto funziona già
        progetto.runner().make("AltroSeeder")  # la cartella e il suo __init__.py ci sono già


@pytest.mark.parametrize("nome", ["utenti_seeder", "Utenti Seeder", "../Fuori", "1Seeder"])
def test_make_rifiuta_i_nomi_non_validi(progetto: Progetto, nome: str) -> None:
    with progetto.app.scope(), pytest.raises(SeederError, match="non valido"):
        progetto.runner().make(nome)


def test_make_con_le_righe_delle_tabelle(progetto: Progetto) -> None:
    with progetto.app.scope():
        db = progetto.app.resolve(Connection)
        db.execute("INSERT INTO users (id, name) VALUES (2, 'Grace'), (1, 'Ada')")
        db.commit()
        file = progetto.runner().make("UtentiSeeder", ["users"])
        assert file.name == "utenti_seeder.py"
        assert (file.parent / "__init__.py").exists()
        codice = file.read_text()
        assert '{"id": 1, "name": "Ada"},\n                {"id": 2, "name": "Grace"},' in codice
        db.execute("DELETE FROM users")
        db.commit()
        assert progetto.runner().seed("UtentiSeeder") == ["UtentiSeeder"]
    assert progetto.utenti() == ["Ada", "Grace"]


def test_make_con_una_tabella_che_non_c_e(progetto: Progetto) -> None:
    with progetto.app.scope(), pytest.raises(SeederError, match="La tabella 'ordini' non esiste"):
        progetto.runner().make("OrdiniSeeder", ["users", "ordini"])
    assert not (progetto.cartella / "ordini_seeder.py").exists()


# -- file SQL --------------------------------------------------------------------------------

DA_FILE = """
    from remige.modules.database import Seeder


    class DaFileSeeder(Seeder):
        def run(self) -> None:
            assert self.run_sql_file("{file}") == {quante}
            {poi}
"""


def seeder_da_file(progetto: Progetto, file: str, quante: int = 2, poi: str = "") -> None:
    progetto.scrivi("da_file_seeder.py", DA_FILE.format(file=file, quante=quante, poi=poi or "pass"))


def test_run_sql_file_relativo_alla_cartella_dei_seeder(progetto: Progetto) -> None:
    progetto.scrivi(
        "utenti.sql",
        """
        -- remige: dialect=sqlite
        BEGIN;
        INSERT INTO users (name) VALUES ('Ada; Lovelace');
        INSERT INTO users (name) VALUES ('Grace');
        COMMIT;
        """,
    )
    seeder_da_file(progetto, "utenti.sql")
    with progetto.app.scope():
        assert progetto.runner().seed("DaFileSeeder") == ["DaFileSeeder"]
    assert progetto.utenti() == ["Ada; Lovelace", "Grace"]


def test_run_sql_file_con_un_percorso_assoluto(progetto: Progetto, tmp_path: Path) -> None:
    file = tmp_path / "altrove.sql"
    file.write_text("INSERT INTO users (name) VALUES ('Ada');\n")
    with progetto.app.scope():
        assert progetto.runner().run_sql_file(file, "sqlite") == 1
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == ["Ada"]


def test_run_sql_file_annullato_se_un_seeder_fallisce_dopo(progetto: Progetto) -> None:
    progetto.scrivi(
        "utenti.sql", "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO users (name) VALUES ('B');"
    )
    seeder_da_file(progetto, "utenti.sql", poi='raise RuntimeError("dopo")')
    with progetto.app.scope(), pytest.raises(SeederError, match="'DaFileSeeder' è fallito: dopo"):
        progetto.runner().seed("DaFileSeeder")
    assert progetto.utenti() == []


def test_run_sql_file_con_un_istruzione_sbagliata_annulla_tutto(progetto: Progetto) -> None:
    progetto.scrivi("utenti.sql", "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO nessuna VALUES (1);")
    seeder_da_file(progetto, "utenti.sql")
    with progetto.app.scope(), pytest.raises(SeederError, match="no such table: nessuna"):
        progetto.runner().seed("DaFileSeeder")
    assert progetto.utenti() == []


def test_run_sql_file_dalla_cartella_sql(progetto: Progetto) -> None:
    """Se non è tra i seeder, il file si cerca nella cartella degli import (``IMPORTS_PATH``)."""
    cartella = progetto.cartella.parent / "import"
    cartella.mkdir()
    (cartella / "utenti.sql").write_text("INSERT INTO users (name) VALUES ('Ada');\n", encoding="utf-8")
    with progetto.app.scope():
        assert progetto.runner().run_sql_file("utenti.sql") == 1
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == ["Ada"]


def test_run_sql_file_che_non_esiste(progetto: Progetto, tmp_path: Path) -> None:
    with (
        progetto.app.scope(),
        pytest.raises(
            SeederError, match=r"Il file SQL 'manca\.sql' non esiste in .*seeders né in .*import\."
        ),
    ):
        progetto.runner().run_sql_file("manca.sql")
    with (
        progetto.app.scope(),
        pytest.raises(SeederError, match=r"Il file SQL '.*altrove\.sql' non esiste\.$"),
    ):
        progetto.runner().run_sql_file(tmp_path / "altrove.sql")


@pytest.mark.parametrize(
    ("intestazione", "dialetto", "messaggio"),
    [
        ("-- remige: dialect=postgresql\n", None, "utenti.sql è SQL per postgresql, ma il database è sqlite"),
        ("", "postgres", "utenti.sql è SQL per postgresql"),
        ("", "oracle", "database 'oracle' sconosciuto"),
    ],
)
def test_run_sql_file_per_un_altro_database(
    progetto: Progetto, intestazione: str, dialetto: str | None, messaggio: str
) -> None:
    progetto.scrivi("utenti.sql", intestazione + "INSERT INTO users (name) VALUES ('Ada');\n")
    with progetto.app.scope():
        with pytest.raises(SeederError, match=messaggio):
            progetto.runner().run_sql_file("utenti.sql", dialetto)
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == []


def test_seeder_run_sql_file_fuori_da_db_seed(progetto: Progetto) -> None:
    """Fuori da ``db:seed`` il seeder usa il SeederRunner del container."""
    progetto.scrivi("utenti.sql", "INSERT INTO users (name) VALUES ('Ada');\n")
    with progetto.app.scope():
        assert Seeder().run_sql_file("utenti.sql") == 1
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == ["Ada"]


def test_run_sql_file_di_una_cartella(progetto: Progetto) -> None:
    """Tutti i ``.sql`` della cartella, in ordine di nome, nella transazione dei seeder."""
    catalogo = progetto.cartella.parent / "import" / "catalogo"
    catalogo.mkdir(parents=True)
    (catalogo / "002_grace.sql").write_text("INSERT INTO users (name) VALUES ('Grace');\n")
    (catalogo / "001_ada.sql").write_text(
        "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO users (name) VALUES ('Bob');\n"
    )
    (catalogo / "leggimi.txt").write_text("non SQL")
    seeder_da_file(progetto, "catalogo", quante=3)
    with progetto.app.scope():
        assert progetto.runner().seed("DaFileSeeder") == ["DaFileSeeder"]
    assert progetto.utenti() == ["Ada", "Bob", "Grace"]


def test_run_sql_file_di_una_cartella_per_un_altro_database(progetto: Progetto) -> None:
    """Un file per un altro database ferma tutto prima di eseguire anche i file prima di lui."""
    catalogo = progetto.cartella.parent / "import" / "catalogo"
    catalogo.mkdir(parents=True)
    (catalogo / "001_ada.sql").write_text("INSERT INTO users (name) VALUES ('Ada');\n")
    (catalogo / "002_pg.sql").write_text("-- remige: dialect=postgresql\nSELECT 1;\n")
    with progetto.app.scope():
        with pytest.raises(SeederError, match=r"002_pg\.sql è SQL per postgresql"):
            progetto.runner().run_sql_file("catalogo")
        progetto.app.resolve(Connection).commit()
    assert progetto.utenti() == []


def test_run_sql_file_di_una_cartella_vuota(progetto: Progetto, tmp_path: Path) -> None:
    (tmp_path / "vuota").mkdir()
    with progetto.app.scope(), pytest.raises(SeederError, match="Nessun file .sql nella cartella"):
        progetto.runner().run_sql_file(tmp_path / "vuota")
