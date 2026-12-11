"""La creazione dei file delle migrazioni: ``make:migration`` (il nome del file e il modello
precompilato dal nome) e il MigrationGenerator di ``schema:import`` (dalle tabelle al codice)."""

from __future__ import annotations

import sqlite3
import textwrap
from collections.abc import Callable, Iterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from remige import MigrationError
from remige.modules.database import Connection, MigrationCreator, MigrationGenerator
from remige.modules.database.schema import Expression, Operation, Schema, Table, reflect
from remige.modules.database.schema.inspection import dependency_order

from .helpers import Progetto

NOME = "2026_01_01_000000_import_schema"


def sorgente(*tabelle: Table, commento: str = "") -> str:
    return MigrationGenerator(list(tabelle), commento).source("ImportSchema")


def up(codice: str) -> str:
    """Il corpo di ``up()``, senza rientro."""
    inizio = codice.index("    def up(self, db: Connection) -> None:\n") + len(
        "    def up(self, db: Connection) -> None:\n"
    )
    fine = codice.index("\n    def down(")
    return textwrap.dedent(codice[inizio:fine]).strip("\n")


def down(codice: str) -> str:
    inizio = codice.index("    def down(self, db: Connection) -> None:\n") + len(
        "    def down(self, db: Connection) -> None:\n"
    )
    return textwrap.dedent(codice[inizio:]).strip("\n")


def tabella(nome: str, definisci: Callable[[Table], object]) -> Table:
    definizione = Table(nome, creating=True)
    definisci(definizione)
    return definizione


@pytest.fixture
def sorgente_db() -> Iterator[Schema]:
    """Un database SQLite in memoria da cui leggere le tabelle."""
    db = Connection(sqlite3.connect(":memory:", autocommit=False))
    yield Schema(db, "sqlite")
    db.close()


def generata(schema: Schema, nomi: list[str] | None = None) -> str:
    """La migrazione delle tabelle di ``schema``, lette e in ordine di dipendenza."""
    infos = {nome: schema.inspect(nome) for nome in (nomi or schema.tables())}
    return sorgente(*[reflect(infos[nome], schema.dialect) for nome in dependency_order(infos)])


def ricrea(progetto: Progetto, codice: str, prima: Schema) -> None:
    """Esegue la migrazione generata sul database (vuoto) del progetto: le tabelle sono uguali."""
    progetto.scrivi(NOME, codice)
    with progetto.app.scope():
        assert progetto.migrator().migrate() == [NOME]
        dopo = Schema(progetto.app.resolve(Connection), "sqlite")
        nomi = prima.tables()
        assert [nome for nome in dopo.tables() if nome != "migrations"] == nomi
        for nome in nomi:
            assert dopo.inspect(nome) == prima.inspect(nome), nome


# -- il file ------------------------------------------------------------------


def test_senza_tabelle_up_e_down_sono_pass() -> None:
    codice = sorgente()
    assert codice == (
        '"""Migrazione generata da remige schema:import."""\n'
        "\n"
        "from remige.modules.database import Connection, Migration\n"
        "\n"
        "\n"
        "class ImportSchema(Migration):\n"
        "    def up(self, db: Connection) -> None:\n"
        "        pass\n"
        "\n"
        "    def down(self, db: Connection) -> None:\n"
        "        pass\n"
    )
    compile(codice, "migrazione.py", "exec")


def test_il_commento_diventa_la_docstring() -> None:
    codice = sorgente(tabella("t", lambda t: t.id()), commento="Le tabelle t.")
    assert codice.startswith('"""Le tabelle t."""\n')
    assert up(codice) == 'with self.schema.create("t") as table:\n    table.id()'
    assert down(codice) == 'with self.schema.table("t") as table:\n    table.drop_if_exists()'


# -- colonne ------------------------------------------------------------------


def test_chiavi_che_si_incrementano() -> None:
    assert up(sorgente(tabella("a", lambda t: t.id()))).splitlines()[1] == "    table.id()"
    assert up(sorgente(tabella("a", lambda t: t.big_increments("codice")))).splitlines()[1] == (
        '    table.big_increments("codice")'
    )
    assert up(sorgente(tabella("a", lambda t: t.increments("id")))).splitlines()[1] == (
        '    table.increments("id")'
    )


def test_i_parametri_si_fermano_all_ultimo_diverso_dal_default() -> None:
    def colonne(t: Table) -> None:
        t.string("nome")
        t.string("sigla", 80)
        t.char("codice", 2)
        t.char("lettera")
        t.decimal("prezzo")
        t.decimal("totale", 10)
        t.decimal("sconto", 8, 3)
        t.datetime("visto")
        t.datetime("preciso", 3)
        t.time("ora", 0)
        t.datetime_tz("quando", 6)
        t.integer("numero")

    assert up(sorgente(tabella("t", colonne))).splitlines()[1:] == [
        '    table.string("nome")',
        '    table.string("sigla", 80)',
        '    table.char("codice", 2)',
        '    table.char("lettera")',
        '    table.decimal("prezzo")',
        '    table.decimal("totale", 10)',
        '    table.decimal("sconto", 8, 3)',
        '    table.datetime("visto")',
        '    table.datetime("preciso", 3)',
        '    table.time("ora", 0)',
        '    table.datetime_tz("quando", 6)',
        '    table.integer("numero")',
    ]


def test_enum_custom_e_tipi_senza_metodo() -> None:
    def colonne(t: Table) -> None:
        t.enum("stato", ["bozza", 'con "virgolette"'])
        t.custom("ricerca", "TSVECTOR")
        t.column("posizione", "geography", srid=4326, tipo="POINT")
        t.column("vuota", "tipo_strano")

    codice = sorgente(tabella("t", colonne))
    assert up(codice).splitlines()[1:] == [
        '    table.enum("stato", ["bozza", "con \\"virgolette\\""])',
        '    table.custom("ricerca", "TSVECTOR")',
        '    table.column("posizione", "geography", srid=4326, tipo="POINT")',
        '    table.column("vuota", "tipo_strano")',
    ]
    compile(codice, "migrazione.py", "exec")


def test_opzioni_delle_colonne() -> None:
    def colonne(t: Table) -> None:
        t.string("nome").nullable()
        t.string("stato").default("bozza")
        t.integer("voti").default(0)
        t.boolean("attivo").default(True)
        t.string("nota").nullable().default(None)
        t.datetime("creato").use_current()
        t.integer("doppio").stored_as("voti * 2")
        t.integer("triplo").virtual_as("voti * 3")
        t.string("email").collation("NOCASE")
        t.text("bio").comment('La "biografia"')

    codice = sorgente(tabella("t", colonne))
    assert up(codice).splitlines()[1:] == [
        '    table.string("nome").nullable()',
        '    table.string("stato").default("bozza")',
        '    table.integer("voti").default(0)',
        '    table.boolean("attivo").default(True)',
        '    table.string("nota").nullable().default(None)',
        '    table.datetime("creato").use_current()',
        '    table.integer("doppio").stored_as("voti * 2")',
        '    table.integer("triplo").virtual_as("voti * 3")',
        '    table.string("email").collation("NOCASE")',
        '    table.text("bio").comment("La \\"biografia\\"")',
    ]
    assert "from decimal" not in codice
    assert "from remige.modules.database import Connection, Migration\n" in codice


def test_default_decimal_aggiunge_l_import() -> None:
    codice = sorgente(tabella("t", lambda t: t.decimal("prezzo").default(Decimal("1.50"))))
    assert '    table.decimal("prezzo").default(Decimal("1.50"))' in up(codice)
    assert (
        '"""\n\nfrom decimal import Decimal\n\nfrom remige.modules.database import Connection, Migration\n'
        in (codice)
    )
    compile(codice, "migrazione.py", "exec")


def test_default_espressione_aggiunge_l_import() -> None:
    codice = sorgente(
        tabella("t", lambda t: t.string("codice").default(Expression("lower(hex(randomblob(4)))")))
    )
    assert '    table.string("codice").default(Expression("lower(hex(randomblob(4)))"))' in up(codice)
    assert "from remige.modules.database import Connection, Expression, Migration\n" in codice


def test_commento_della_tabella() -> None:
    def colonne(t: Table) -> None:
        t.id()
        t.comment("Gli utenti")

    assert up(sorgente(tabella("users", colonne))).splitlines()[-1] == '    table.comment("Gli utenti")'


# -- timestamps() ---------------------------------------------------------------


def test_timestamps_riconosciuti() -> None:
    def colonne(t: Table) -> None:
        t.id()
        t.timestamps()
        t.string("dopo")

    assert up(sorgente(tabella("t", colonne))).splitlines()[1:] == [
        "    table.id()",
        "    table.timestamps()",
        '    table.string("dopo")',
    ]


@pytest.mark.parametrize(
    "diversa",
    [
        lambda t: t.datetime("updated_at").nullable().use_current(),
        lambda t: t.datetime("updated_at", 3).nullable(),
        lambda t: t.datetime("updated_at"),
        lambda t: t.datetime("updated_at").nullable().comment("modifica"),
        lambda t: t.datetime_tz("updated_at").nullable(),
        lambda t: t.datetime("modificato").nullable(),
    ],
)
def test_timestamps_non_riconosciuti(diversa: Callable[[Table], object]) -> None:
    def colonne(t: Table) -> None:
        t.datetime("created_at").nullable()
        diversa(t)

    righe = up(sorgente(tabella("t", colonne))).splitlines()
    assert "    table.timestamps()" not in righe
    assert righe[1] == '    table.datetime("created_at").nullable()'


def test_timestamps_non_riconosciuti_con_un_indice_sulla_colonna() -> None:
    def colonne(t: Table) -> None:
        t.timestamps()
        t.index("created_at")

    assert up(sorgente(tabella("t", colonne))).splitlines()[1:] == [
        '    table.datetime("created_at").nullable().index()',
        '    table.datetime("updated_at").nullable()',
    ]


def test_created_at_da_sola_non_e_timestamps() -> None:
    righe = up(sorgente(tabella("t", lambda t: t.datetime("created_at").nullable()))).splitlines()
    assert righe[1:] == ['    table.datetime("created_at").nullable()']


# -- indici -------------------------------------------------------------------


def test_indici_su_una_colonna_vanno_sulla_colonna() -> None:
    def colonne(t: Table) -> None:
        t.string("email")
        t.string("nome")
        t.unique("email")
        t.index("email")
        t.index("nome", name="t_nome_index")  # il nome automatico, scritto per esteso

    assert up(sorgente(tabella("t", colonne))).splitlines()[1:] == [
        '    table.string("email").unique().index()',
        '    table.string("nome").index()',
    ]


def test_indici_che_restano_sulla_tabella() -> None:
    def colonne(t: Table) -> None:
        t.string("a")
        t.string("b")
        t.unique("a", name="a_unico")
        t.unique("a")
        t.unique("a")  # il secondo uguale non si attacca alla colonna
        t.index("b", where="b IS NOT NULL")
        t.index("b", name="b_gin", algorithm="gin")
        t.index(["a", "b"])
        t.unique(["a", "b"], name="coppia")
        t.index(Expression("lower(a)"), name="a_minuscolo")
        t.index([Expression("lower(a)"), "b"], name="misto")

    codice = sorgente(tabella("t", colonne))
    assert up(codice).splitlines()[1:] == [
        '    table.string("a").unique()',
        '    table.string("b")',
        '    table.unique("a", name="a_unico")',
        '    table.unique("a")',
        '    table.index("b", where="b IS NOT NULL")',
        '    table.index("b", name="b_gin", algorithm="gin")',
        '    table.index(["a", "b"])',
        '    table.unique(["a", "b"], name="coppia")',
        '    table.index(Expression("lower(a)"), name="a_minuscolo")',
        '    table.index([Expression("lower(a)"), "b"], name="misto")',
    ]
    assert "import Connection, Expression, Migration" in codice


def test_chiave_primaria_composta_e_check() -> None:
    def colonne(t: Table) -> None:
        t.integer("ordine_id")
        t.integer("riga")
        t.primary(["ordine_id", "riga"])
        t.check("riga > 0", "riga_positiva")

    def con_nome(t: Table) -> None:
        t.string("codice")
        t.primary("codice", "codici_pk")

    assert up(sorgente(tabella("righe", colonne))).splitlines()[3:] == [
        '    table.primary(["ordine_id", "riga"])',
        '    table.check("riga > 0", "riga_positiva")',
    ]
    assert up(sorgente(tabella("codici", con_nome))).splitlines()[2:] == [
        '    table.primary(["codice"], "codici_pk")'
    ]


def test_check_senza_nome() -> None:
    definizione = tabella("t", lambda t: t.integer("n"))
    definizione.operations.append(Operation("check", expression="n > 0"))
    assert up(sorgente(definizione)).splitlines()[-1] == '    table.check("n > 0")'


# -- chiavi esterne ---------------------------------------------------------------


def test_chiavi_esterne_sulla_colonna() -> None:
    utenti = tabella("users", lambda t: t.id())

    def colonne(t: Table) -> None:
        t.id()
        t.big_integer("user_id").references("users").cascade_on_delete()
        t.big_integer("autore_id").nullable().references("users").null_on_delete()
        t.big_integer("revisore_id").references("users").restrict_on_delete()
        t.big_integer("editore_id").references("users").on_delete("set default").on_update("cascade")
        t.string("email").references("users", "email")
        t.big_integer("padre_id").nullable().references("posts")  # verso sé stessa: niente rinvio
        t.unique("email")

    posts = tabella("posts", colonne)
    # nelle Table scritte a mano la chiave è sulla colonna: come la crea reflect(), è un'operazione
    for colonna in posts.columns:
        if colonna.foreign_key is not None:
            chiave, colonna.foreign_key = colonna.foreign_key, None
            posts.operations.append(Operation("foreign", chiave.columns, foreign=chiave))
    assert up(sorgente(utenti, posts)).splitlines()[4:] == [
        "    table.id()",
        '    table.big_integer("user_id").references("users").cascade_on_delete()',
        '    table.big_integer("autore_id").nullable().references("users").null_on_delete()',
        '    table.big_integer("revisore_id").references("users").restrict_on_delete()',
        '    table.big_integer("editore_id").references("users")'
        '.on_delete("set default").on_update("cascade")',
        '    table.string("email").unique().references("users", "email")',
        '    table.big_integer("padre_id").nullable().references("posts")',
    ]


def test_chiavi_esterne_sulla_tabella() -> None:
    utenti = tabella("users", lambda t: t.id())

    def colonne(t: Table) -> None:
        t.integer("a")
        t.integer("b")
        t.foreign("a", "fk_a").references("users")
        t.foreign(["a", "b"]).references("coppie", ["x", "y"]).on_update("set null")
        t.foreign("b").references("users")
        t.foreign("b").references("users", "codice")  # la seconda sulla stessa colonna

    coppie = tabella("coppie", lambda t: t.integer("x"))
    righe = up(sorgente(utenti, coppie, tabella("t", colonne))).splitlines()
    assert righe[-5:] == [
        '    table.integer("a")',
        '    table.integer("b").references("users")',
        '    table.foreign("a", "fk_a").references("users")',
        '    table.foreign(["a", "b"]).references("coppie", ["x", "y"]).on_update("set null")',
        '    table.foreign("b").references("users", "codice")',
    ]


def test_riferimenti_circolari_si_aggiungono_alla_fine() -> None:
    def a(t: Table) -> None:
        t.id()
        t.big_integer("b_id").nullable()
        t.foreign("b_id").references("b")
        t.foreign("b_id", "a_verso_b").references("b").cascade_on_delete()

    def b(t: Table) -> None:
        t.id()
        t.big_integer("a_id").references("a")

    tabella_b = tabella("b", b)
    chiave = tabella_b.columns[1].foreign_key
    assert chiave is not None
    tabella_b.columns[1].foreign_key = None
    tabella_b.operations.append(Operation("foreign", chiave.columns, foreign=chiave))
    codice = sorgente(tabella("a", a), tabella_b)
    assert up(codice) == textwrap.dedent("""\
        with self.schema.create("a") as table:
            table.id()
            table.big_integer("b_id").nullable()

        with self.schema.create("b") as table:
            table.id()
            table.big_integer("a_id").references("a")

        with self.schema.table("a") as table:
            table.foreign("b_id").references("b")
            table.foreign("b_id", "a_verso_b").references("b").cascade_on_delete()""")
    assert down(codice) == textwrap.dedent("""\
        with self.schema.table("a") as table:
            table.drop_foreign("a_b_id_foreign")
            table.drop_foreign("a_verso_b")

        with self.schema.table("b") as table:
            table.drop_if_exists()

        with self.schema.table("a") as table:
            table.drop_if_exists()""")


# -- da un database vero, e ritorno ------------------------------------------------


def test_da_sqlite_e_ritorno(sorgente_db: Schema, progetto: Progetto) -> None:
    with sorgente_db.create("users") as t:
        t.id()
        t.string("email").unique()
        t.string("sigla", 80).nullable().index()
        t.decimal("saldo", 10, 3).default(Decimal("1.5"))
        t.enum("stato", ["bozza", "pubblicato"]).default("bozza")
        t.custom("posizione", "GEOGRAPHY").nullable()
        t.integer("voti").default(Expression("1 + 1"))
        t.datetime("visto").use_current()
        t.integer("doppio").stored_as("voti * 2")
        t.integer("triplo").virtual_as("voti * 3")
        t.string("nome").collation("NOCASE")
        t.boolean("attivo").default(True)
        t.timestamps()
        t.check("voti >= 0", "voti_positivi")
    with sorgente_db.create("posts") as t:
        t.increments("pid")
        t.foreign_id("user_id").references("users").cascade_on_delete()
        t.string("email_autore").nullable().references("users", "email").on_update("cascade")
        t.integer("a")
        t.integer("b")
        t.index(["a", "b"])
        t.unique("a", name="nome_mio")
        t.index("b", where="b > 0")
        t.index(Expression("lower(email_autore)"), name="espr")
        t.foreign("b", "fk_nome").references("users").null_on_delete()
    with sorgente_db.create("righe") as t:
        t.big_integer("post_id")
        t.integer("numero")
        t.primary(["post_id", "numero"])

    codice = generata(sorgente_db)
    assert "from decimal import Decimal" in codice
    assert 'table.decimal("saldo", 10, 3).default(Decimal("1.5"))' in codice
    assert 'table.custom("posizione", "GEOGRAPHY").nullable()' in codice
    assert 'table.big_integer("user_id").references("users").cascade_on_delete()' in codice
    assert 'table.foreign("b", "fk_nome").references("users").null_on_delete()' in codice
    assert "table.timestamps()" in codice
    ricrea(progetto, codice, sorgente_db)

    with progetto.app.scope():
        assert progetto.migrator().rollback() == [NOME]
    assert progetto.tabelle() == []


def test_riferimenti_circolari_da_sqlite_e_ritorno(sorgente_db: Schema, progetto: Progetto) -> None:
    with sorgente_db.create("a") as t:
        t.id()
        t.big_integer("b_id").nullable().references("b").null_on_delete()
    with sorgente_db.create("b") as t:
        t.id()
        t.big_integer("a_id").nullable().references("a")

    codice = generata(sorgente_db)
    assert "table.drop_foreign(" in down(codice)
    ricrea(progetto, codice, sorgente_db)
    with progetto.app.scope():
        assert progetto.migrator().rollback() == [NOME]
    assert progetto.tabelle() == []


def test_indici_full_text() -> None:
    tabella = Table("articoli", creating=True)
    tabella.text("titolo")
    tabella.text("testo")
    tabella.fulltext(["titolo", "testo"])
    tabella.fulltext("titolo", "articoli_titolo_it", language="italian")
    codice = up(sorgente(tabella))
    assert 'table.fulltext(["titolo", "testo"], "articoli_titolo_testo_fulltext")' in codice
    assert 'table.fulltext("titolo", "articoli_titolo_it", language="italian")' in codice


def test_make_crea_un_file_pronto(progetto: Progetto) -> None:
    adesso = datetime(2026, 12, 10, 15, 30, 0)
    with progetto.app.scope():
        file = progetto.migrator().make("crea_utenti", now=adesso)
        assert file.name == "2026_12_10_153000_crea_utenti.py"
        assert "class CreaUtenti(Migration):" in file.read_text()
        with pytest.raises(MigrationError, match="esiste già"):
            progetto.migrator().make("crea_utenti", now=adesso)


@pytest.mark.parametrize("nome", ["CreaUtenti", "crea utenti", "1_crea", "../fuori"])
def test_make_rifiuta_i_nomi_non_validi(progetto: Progetto, nome: str) -> None:
    with progetto.app.scope(), pytest.raises(MigrationError, match="non valido"):
        progetto.migrator().make(nome)


@pytest.mark.parametrize(
    ("nome", "atteso"),
    [
        ("create_flights_table", 'self.schema.create("flights")'),
        ("crea_tabella_voli", 'self.schema.create("voli")'),
        ("add_votes_to_users_table", 'self.schema.table("users")'),
        ("remove_votes_from_users_table", 'self.schema.table("users")'),
        ("pulisci_dati", "    def up(self, db: Connection) -> None:\n        ...\n"),
    ],
)
def test_make_capisce_la_tabella_dal_nome(progetto: Progetto, nome: str, atteso: str) -> None:
    with progetto.app.scope():
        assert atteso in progetto.migrator().make(nome).read_text()


def test_il_file_generato_funziona(progetto: Progetto) -> None:
    with progetto.app.scope():
        progetto.migrator().make("create_prodotti_table")
        assert progetto.migrator().migrate() != []
    assert progetto.tabelle() == ["prodotti"]
    with progetto.app.scope():
        progetto.migrator().rollback()
    assert progetto.tabelle() == []


def test_i_file_generati_per_modificare_e_vuoti_si_eseguono(progetto: Progetto) -> None:
    with progetto.app.scope():
        progetto.migrator().make("create_users_table", now=datetime(2026, 1, 1))
        progetto.migrator().make("add_votes_to_users_table", now=datetime(2026, 1, 2))
        progetto.migrator().make("pulisci_dati", now=datetime(2026, 1, 3))
        assert len(progetto.migrator().migrate()) == 3
        assert len(progetto.migrator().rollback()) == 3
    assert progetto.tabelle() == []


def test_i_modelli_del_progetto_hanno_la_precedenza(tmp_path: Path) -> None:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "migration.create.stub").write_text("# {{ name }}: {{ class }} su {{table}}\n")
    creatore = MigrationCreator(tmp_path / "migrations", stubs)
    creata = creatore.create("create_voli_table", now=datetime(2026, 1, 1))
    assert creata.read_text() == "# create_voli_table: CreateVoliTable su voli\n"
    # per gli altri modelli, che il progetto non ha, si usano quelli inclusi
    vuota = creatore.create("pulisci_dati", now=datetime(2026, 1, 1))
    assert "class PulisciDati(Migration):" in vuota.read_text()


def test_write_scrive_un_contenuto_qualsiasi(tmp_path: Path) -> None:
    creatore = MigrationCreator(tmp_path / "nuova" / "cartella")
    file = creatore.write("import_schema", "# generata\n", now=datetime(2026, 3, 4, 5, 6, 7))
    assert file == tmp_path / "nuova" / "cartella" / "2026_03_04_050607_import_schema.py"
    assert file.read_text() == "# generata\n"
    with pytest.raises(MigrationError, match="esiste già"):
        creatore.write("import_schema", "# di nuovo\n", now=datetime(2026, 3, 4, 5, 6, 7))
    with pytest.raises(MigrationError, match="non valido"):
        creatore.write("Import", "# no\n")
    assert file.read_text() == "# generata\n"


@pytest.mark.parametrize(
    ("nome", "classe"),
    [("create_users_table", "CreateUsersTable"), ("import_schema", "ImportSchema"), ("a__b_", "AB")],
)
def test_class_name(nome: str, classe: str) -> None:
    assert MigrationCreator.class_name(nome) == classe
