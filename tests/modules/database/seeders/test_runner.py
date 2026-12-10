"""Il SeederRunner: trova i seeder, li costruisce con le dipendenze e li esegue in una transazione."""

from __future__ import annotations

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
