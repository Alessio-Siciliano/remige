"""The SQL files: splitting them into statements, skipping the transaction, the header and the parameters."""

from __future__ import annotations

import pytest

from remige.exceptions import DataTransferError
from remige.modules.database import Database
from remige.modules.database.data import SqlRecorder, file_dialect, header, inline, split_statements
from remige.modules.database.data.script import executable
from remige.modules.database.schema.dialects import PostgresDialect, SQLiteDialect

# -- split_statements ------------------------------------------------------------


def test_splits_on_semicolons() -> None:
    assert split_statements("SELECT 1; SELECT 2;\nSELECT 3") == ["SELECT 1", "SELECT 2", "SELECT 3"]


def test_empty_statements_and_leading_comment_lines_dropped() -> None:
    sql = "-- remige: dialect=sqlite\n-- comment\n\nSELECT 1;\n ; ;\n-- at the end;\n"
    assert split_statements(sql) == ["SELECT 1"]
    assert split_statements("") == []


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT 'a;b''c;'",  # strings, with '' as a quote
        'SELECT "x;y" FROM t',  # names in double quotes
        "SELECT `x;y` FROM t",  # and in backticks
        "SELECT [x;y] FROM t",  # and in square brackets (SQLite)
        "SELECT 1 -- comment;\n+ 1",
        "SELECT /* comment; */ 1",
        "CREATE FUNCTION f() RETURNS int AS $$ SELECT 1; $$ LANGUAGE sql",
        "CREATE FUNCTION f() RETURNS int AS $body$ SELECT '$$'; $body$ LANGUAGE sql",
    ],
)
def test_semicolons_that_dont_close(statement: str) -> None:
    assert split_statements(f"{statement};\nSELECT 2;") == [statement, "SELECT 2"]


def test_postgresql_square_brackets_arent_names() -> None:
    # ARRAY[...] and int[] don't open a name: the ; inside splits (not valid SQL, but it tests the rule)
    assert split_statements("SELECT ARRAY[1;2]") == ["SELECT ARRAY[1", "2]"]
    assert split_statements("SELECT x::int[]; SELECT y_[1;2]") == ["SELECT x::int[]", "SELECT y_[1", "2]"]
    assert split_statements("[a];b") == ["[a]", "b"]  # at the start of the file it is a name


def test_dollar_parameters_dont_open_blocks() -> None:
    assert split_statements("SELECT $1; SELECT a$b$; SELECT 2") == ["SELECT $1", "SELECT a$b$", "SELECT 2"]


@pytest.mark.parametrize("unclosed", ["'open;", '"open;', "[open;", "/* open;", "$$ open;", "$t$ open;"])
def test_unclosed_strings_and_comments_reach_the_end(unclosed: str) -> None:
    assert split_statements(f"SELECT 1; SELECT {unclosed} SELECT 2") == [
        "SELECT 1",
        f"SELECT {unclosed} SELECT 2",
    ]


def test_line_comment_at_the_end_without_a_newline() -> None:
    assert split_statements("SELECT 1 -- end; no newline") == ["SELECT 1 -- end; no newline"]


def test_triggers_with_begin_end_stay_whole() -> None:
    trigger = (
        "CREATE TRIGGER t_ai AFTER INSERT ON t BEGIN\n"
        "    UPDATE t SET a = CASE WHEN new.a > 0 THEN 1 ELSE 0 END;\n"
        "    INSERT INTO log VALUES ('end;');\n"
        "END"
    )
    temporary = "CREATE TEMP TRIGGER t2 AFTER DELETE ON t BEGIN DELETE FROM log; END"
    sql = f"{trigger};\n{temporary};\nSELECT 1;"
    assert split_statements(sql) == [trigger, temporary, "SELECT 1"]


# -- executable ------------------------------------------------------------------


def test_executable_skips_transaction_and_foreign_keys() -> None:
    statements = [
        "BEGIN",
        "begin transaction",
        "START TRANSACTION",
        "COMMIT",
        "END",
        "END TRANSACTION",
        "PRAGMA foreign_keys = OFF",
        "PRAGMA foreign_keys=ON",
        "/* comment */ COMMIT",
        "INSERT INTO t VALUES ('BEGIN')",
        "PRAGMA journal_mode = WAL",
        "COMMIT TRANSACTION",
        "commit work",
        "END WORK",
        "BEGIN IMMEDIATE",
        "BEGIN EXCLUSIVE TRANSACTION",
    ]
    assert executable(statements) == ["INSERT INTO t VALUES ('BEGIN')", "PRAGMA journal_mode = WAL"]


@pytest.mark.parametrize(
    "statement",
    [
        "ROLLBACK",
        "rollback to savepoint a",
        "ABORT",
        "SAVEPOINT a",
        "RELEASE SAVEPOINT a",
        "START TRANSACTION ISOLATION LEVEL SERIALIZABLE",
        "PREPARE TRANSACTION 'x'",
        "COMMIT PREPARED 'x'",
        "/* hidden */ ROLLBACK",
    ],
)
def test_executable_refuses_the_other_transaction_statements(statement: str) -> None:
    # run, they would end the single transaction of the import; skipped, they would change the file
    with pytest.raises(
        DataTransferError, match="can't be in a file to import: the file runs in a single transaction"
    ):
        executable(["INSERT INTO t VALUES (1)", statement], "backup.sql")


# -- header ----------------------------------------------------------------------


def test_header() -> None:
    assert header("postgresql") == "-- remige: dialect=postgresql"
    assert file_dialect(header("sqlite") + "\nSELECT 1;") == "sqlite"
    assert file_dialect("\n-- comment\n  --  remige:  dialect=postgresql\n") == "postgresql"
    assert file_dialect("SELECT 1;") is None
    assert file_dialect("1\n2\n3\n4\n5\n-- remige: dialect=sqlite") is None  # only in the first lines


# -- inline ----------------------------------------------------------------------

SQLITE = SQLiteDialect(SqlRecorder(), SqlRecorder())
POSTGRES = PostgresDialect(SqlRecorder(), SqlRecorder())


def test_inline_without_parameters_leaves_the_sql() -> None:
    assert inline("SELECT '?' , %s", (), SQLITE) == "SELECT '?' , %s"


def test_inline_positional_parameters() -> None:
    sql = "INSERT INTO t (a, b, c, d) VALUES (?, ?, '?', ?)"
    assert (
        inline(sql, ("o'a", None, True), SQLITE) == "INSERT INTO t (a, b, c, d) VALUES ('o''a', NULL, '?', 1)"
    )
    assert inline("SELECT %s, '%s', %s", [1, False], POSTGRES) == "SELECT 1, '%s', FALSE"


def test_inline_named_parameters() -> None:
    sql = "SELECT %(a)s, :b, ':b', x::text, %(a)s"
    assert inline(sql, {"a": 1, "b": "two"}, POSTGRES) == "SELECT 1, 'two', ':b', x::text, 1"


# -- SqlRecorder -----------------------------------------------------------------


def test_recorder_without_a_database() -> None:
    recorder = SqlRecorder(placeholder="%s")
    assert recorder.placeholder == "%s"
    cursor = recorder.execute("\n        SELECT *\n        FROM t\n    ")
    assert cursor.description is None
    assert cursor.rowcount == 0
    assert cursor.fetchall() == []
    assert cursor.fetchone() is None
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
        'INSERT INTO "t" ("a") VALUES (%s)  -- params: [1]',
    ]


def test_recorder_with_a_database_runs_there_too() -> None:
    db = Database("sqlite:///:memory:").connect()
    recorder = SqlRecorder(db)
    assert recorder.raw is db.raw
    recorder.execute("CREATE TABLE t (a INTEGER)")
    recorder.execute("INSERT INTO t VALUES (?)", (5,))
    recorder.rollback()  # it doesn't roll back: the transactions belong to whoever owns the connection
    recorder.close()
    assert db.fetch_value("SELECT a FROM t") == 5
    assert recorder.queries == ["CREATE TABLE t (a INTEGER)", "INSERT INTO t VALUES (?)  -- params: (5,)"]
    db.close()


def test_a_quoted_name_in_the_trigger_isnt_a_keyword() -> None:
    sql = 'CREATE TRIGGER t AFTER INSERT ON x BEGIN UPDATE x SET "end" = 1; DELETE FROM y; END; SELECT 1'
    assert split_statements(sql) == [
        'CREATE TRIGGER t AFTER INSERT ON x BEGIN UPDATE x SET "end" = 1; DELETE FROM y; END',
        "SELECT 1",
    ]
