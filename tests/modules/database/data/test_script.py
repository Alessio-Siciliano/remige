"""I file SQL: dividerli in istruzioni, saltare la transazione, l'intestazione e i parametri."""

from __future__ import annotations

import pytest

from remige.modules.database import Database
from remige.modules.database.data import SqlRecorder, file_dialect, header, inline, split_statements
from remige.modules.database.data.script import executable
from remige.modules.database.schema.dialects import PostgresDialect, SQLiteDialect

# -- split_statements ------------------------------------------------------------


def test_divide_sui_punti_e_virgola() -> None:
    assert split_statements("SELECT 1; SELECT 2;\nSELECT 3") == ["SELECT 1", "SELECT 2", "SELECT 3"]


def test_istruzioni_vuote_e_righe_di_commento_in_testa_scartate() -> None:
    sql = "-- remige: dialect=sqlite\n-- commento\n\nSELECT 1;\n ; ;\n-- in coda;\n"
    assert split_statements(sql) == ["SELECT 1"]
    assert split_statements("") == []


@pytest.mark.parametrize(
    "istruzione",
    [
        "SELECT 'a;b''c;'",  # stringhe, con '' come apice
        'SELECT "x;y" FROM t',  # nomi tra virgolette doppie
        "SELECT `x;y` FROM t",  # e tra apici inversi
        "SELECT [x;y] FROM t",  # e tra parentesi quadre (SQLite)
        "SELECT 1 -- commento;\n+ 1",
        "SELECT /* commento; */ 1",
        "CREATE FUNCTION f() RETURNS int AS $$ SELECT 1; $$ LANGUAGE sql",
        "CREATE FUNCTION f() RETURNS int AS $corpo$ SELECT '$$'; $corpo$ LANGUAGE sql",
    ],
)
def test_punti_e_virgola_che_non_chiudono(istruzione: str) -> None:
    assert split_statements(f"{istruzione};\nSELECT 2;") == [istruzione, "SELECT 2"]


def test_parentesi_quadre_di_postgresql_non_sono_nomi() -> None:
    # ARRAY[...] e int[] non aprono un nome: il ; dentro divide (non è SQL valido, ma prova la regola)
    assert split_statements("SELECT ARRAY[1;2]") == ["SELECT ARRAY[1", "2]"]
    assert split_statements("SELECT x::int[]; SELECT y_[1;2]") == ["SELECT x::int[]", "SELECT y_[1", "2]"]
    assert split_statements("[a];b") == ["[a]", "b"]  # all'inizio del file è un nome


def test_parametri_con_il_dollaro_non_aprono_blocchi() -> None:
    assert split_statements("SELECT $1; SELECT a$b$; SELECT 2") == ["SELECT $1", "SELECT a$b$", "SELECT 2"]


@pytest.mark.parametrize(
    "aperto", ["'aperta;", '"aperto;', "[aperto;", "/* aperto;", "$$ aperto;", "$t$ aperto;"]
)
def test_stringhe_e_commenti_non_chiusi_arrivano_alla_fine(aperto: str) -> None:
    assert split_statements(f"SELECT 1; SELECT {aperto} SELECT 2") == [
        "SELECT 1",
        f"SELECT {aperto} SELECT 2",
    ]


def test_commento_di_riga_alla_fine_senza_a_capo() -> None:
    assert split_statements("SELECT 1 -- fine; senza a capo") == ["SELECT 1 -- fine; senza a capo"]


def test_trigger_con_begin_end_restano_interi() -> None:
    trigger = (
        "CREATE TRIGGER t_ai AFTER INSERT ON t BEGIN\n"
        "    UPDATE t SET a = CASE WHEN new.a > 0 THEN 1 ELSE 0 END;\n"
        "    INSERT INTO log VALUES ('end;');\n"
        "END"
    )
    temporaneo = "CREATE TEMP TRIGGER t2 AFTER DELETE ON t BEGIN DELETE FROM log; END"
    sql = f"{trigger};\n{temporaneo};\nSELECT 1;"
    assert split_statements(sql) == [trigger, temporaneo, "SELECT 1"]


# -- executable ------------------------------------------------------------------


def test_executable_salta_transazione_e_chiavi_esterne() -> None:
    istruzioni = [
        "BEGIN",
        "begin transaction",
        "START TRANSACTION",
        "COMMIT",
        "END",
        "END TRANSACTION",
        "PRAGMA foreign_keys = OFF",
        "PRAGMA foreign_keys=ON",
        "/* commento */ COMMIT",
        "INSERT INTO t VALUES ('BEGIN')",
        "PRAGMA journal_mode = WAL",
        "BEGIN; SELECT 1",
    ]
    assert executable(istruzioni) == [
        "INSERT INTO t VALUES ('BEGIN')",
        "PRAGMA journal_mode = WAL",
        "BEGIN; SELECT 1",
    ]


# -- intestazione ----------------------------------------------------------------


def test_intestazione() -> None:
    assert header("postgresql") == "-- remige: dialect=postgresql"
    assert file_dialect(header("sqlite") + "\nSELECT 1;") == "sqlite"
    assert file_dialect("\n-- commento\n  --  remige:  dialect=postgresql\n") == "postgresql"
    assert file_dialect("SELECT 1;") is None
    assert file_dialect("1\n2\n3\n4\n5\n-- remige: dialect=sqlite") is None  # solo nelle prime righe


# -- inline ----------------------------------------------------------------------

SQLITE = SQLiteDialect(SqlRecorder(), SqlRecorder())
POSTGRES = PostgresDialect(SqlRecorder(), SqlRecorder())


def test_inline_senza_parametri_lascia_l_sql() -> None:
    assert inline("SELECT '?' , %s", (), SQLITE) == "SELECT '?' , %s"


def test_inline_parametri_posizionali() -> None:
    sql = "INSERT INTO t (a, b, c, d) VALUES (?, ?, '?', ?)"
    assert (
        inline(sql, ("l'a", None, True), SQLITE) == "INSERT INTO t (a, b, c, d) VALUES ('l''a', NULL, '?', 1)"
    )
    assert inline("SELECT %s, '%s', %s", [1, False], POSTGRES) == "SELECT 1, '%s', FALSE"


def test_inline_parametri_per_nome() -> None:
    sql = "SELECT %(a)s, :b, ':b', x::text, %(a)s"
    assert inline(sql, {"a": 1, "b": "due"}, POSTGRES) == "SELECT 1, 'due', ':b', x::text, 1"


# -- SqlRecorder -----------------------------------------------------------------


def test_registratore_senza_database() -> None:
    recorder = SqlRecorder(placeholder="%s")
    assert recorder.placeholder == "%s"
    cursore = recorder.execute("\n        SELECT *\n        FROM t\n    ")
    assert cursore.description is None
    assert cursore.rowcount == 0
    assert cursore.fetchall() == []
    assert cursore.fetchone() is None
    assert recorder.fetch_all("SELECT 1") == []
    assert recorder.fetch_value("SELECT 1") is None
    recorder.insert("t", {"a": 1})
    recorder.commit()
    recorder.rollback()
    recorder.close()
    assert recorder.statements == [
        ("SELECT *\nFROM t", ()),
        ("SELECT 1", ()),
        ("SELECT 1", ()),
        ('INSERT INTO "t" ("a") VALUES (%s)', [1]),
    ]
    assert recorder.queries == [
        "SELECT *\nFROM t",
        "SELECT 1",
        "SELECT 1",
        'INSERT INTO "t" ("a") VALUES (%s)  -- parametri: [1]',
    ]


def test_registratore_con_un_database_esegue_anche_li() -> None:
    db = Database("sqlite:///:memory:").connect()
    recorder = SqlRecorder(db)
    assert recorder.raw is db.raw
    recorder.execute("CREATE TABLE t (a INTEGER)")
    recorder.execute("INSERT INTO t VALUES (?)", (5,))
    recorder.rollback()  # non annulla: le transazioni restano di chi possiede la connessione
    recorder.close()
    assert db.fetch_value("SELECT a FROM t") == 5
    assert recorder.queries == ["CREATE TABLE t (a INTEGER)", "INSERT INTO t VALUES (?)  -- parametri: (5,)"]
    db.close()


def test_un_nome_tra_virgolette_nel_trigger_non_e_una_parola_chiave() -> None:
    sql = 'CREATE TRIGGER t AFTER INSERT ON x BEGIN UPDATE x SET "end" = 1; DELETE FROM y; END; SELECT 1'
    assert split_statements(sql) == [
        'CREATE TRIGGER t AFTER INSERT ON x BEGIN UPDATE x SET "end" = 1; DELETE FROM y; END',
        "SELECT 1",
    ]
