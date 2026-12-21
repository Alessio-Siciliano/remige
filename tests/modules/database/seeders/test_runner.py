"""The SeederRunner: finds the seeders, builds them with their dependencies and runs them in a transaction."""

from __future__ import annotations

from pathlib import Path

import pytest

from remige import SeederError
from remige.modules.database import Connection, Seeder

from .conftest import Project

USERS = """
    from remige.modules.database import Connection, Seeder


    class UsersSeeder(Seeder):
        def __init__(self, db: Connection) -> None:
            self.db = db

        def run(self) -> None:
            self.db.execute("INSERT INTO users (name) VALUES ('Ada')")
"""

MAIN = """
    from remige.modules.database import Seeder

    from .users_seeder import UsersSeeder


    class DatabaseSeeder(Seeder):
        def run(self) -> None:
            self.call(UsersSeeder)
"""

BROKEN = """
    from remige.modules.database import Seeder


    class BrokenSeeder(Seeder):
        def run(self) -> None:
            raise RuntimeError("boom")
"""


def test_database_seeder_calls_the_others(project: Project) -> None:
    project.write("users_seeder.py", USERS)
    project.write("database_seeder.py", MAIN)
    with project.app.scope():
        assert project.runner().seed() == ["DatabaseSeeder", "UsersSeeder"]
    assert project.users() == ["Ada"]


def test_a_single_seeder(project: Project) -> None:
    project.write("users_seeder.py", USERS)
    with project.app.scope():
        assert project.runner().seed("UsersSeeder") == ["UsersSeeder"]
        assert set(project.runner().seeders()) == {"UsersSeeder"}


def test_if_a_seeder_fails_nothing_is_left(project: Project) -> None:
    project.write("users_seeder.py", USERS)
    project.write("broken_seeder.py", BROKEN)
    project.write(
        "database_seeder.py",
        """
        from remige.modules.database import Seeder

        from .broken_seeder import BrokenSeeder
        from .users_seeder import UsersSeeder


        class DatabaseSeeder(Seeder):
            def run(self) -> None:
                self.call(UsersSeeder, BrokenSeeder)
        """,
    )
    with project.app.scope(), pytest.raises(SeederError, match="'BrokenSeeder' failed: boom"):
        project.runner().seed()
    assert project.users() == []  # Ada too, inserted before, is rolled back


def test_seeder_without_run(project: Project) -> None:
    project.write(
        "empty.py", "from remige.modules.database import Seeder\n\nclass EmptySeeder(Seeder): ...\n"
    )
    with project.app.scope(), pytest.raises(SeederError, match="must implement run"):
        project.runner().seed("EmptySeeder")


def test_seeder_that_does_not_exist(project: Project) -> None:
    with project.app.scope(), pytest.raises(SeederError, match="make:seeder DatabaseSeeder"):
        project.runner().seed()  # the folder isn't even there


def test_invalid_files(project: Project) -> None:
    project.write("_helpers.py", "X = 1")  # ignored
    project.write("users_seeder.py", USERS)
    project.write("copy.py", USERS)
    with project.app.scope(), pytest.raises(SeederError, match="Two seeders are named 'UsersSeeder'"):
        project.runner().seeders()
    (project.folder / "copy.py").unlink()
    project.write("with-dash.py", "")
    with project.app.scope(), pytest.raises(SeederError, match="Invalid file name"):
        project.runner().seeders()


def test_changed_files_are_read_again(project: Project) -> None:
    project.write("users_seeder.py", USERS)
    with project.app.scope():
        project.runner().seed("UsersSeeder")
    project.write("users_seeder.py", USERS.replace("Ada", "Grace"))
    with project.app.scope():
        project.runner().seed("UsersSeeder")
    assert project.users() == ["Ada", "Grace"]


def test_call_outside_db_seed(project: Project) -> None:
    """A seeder can also be used on its own, e.g. in a test: ``call()`` resolves in the scope."""
    project.write("users_seeder.py", USERS)
    with project.app.scope():
        users = project.runner().seeders()["UsersSeeder"]
        Seeder().call(users)
        project.app.resolve(Connection).commit()
    assert project.users() == ["Ada"]


# -- make:seeder ---------------------------------------------------------------------------


def test_make_creates_a_ready_file(project: Project) -> None:
    with project.app.scope():
        file = project.runner().make("FeaturedProductsSeeder")
        assert file.name == "featured_products_seeder.py"
        assert (file.parent / "__init__.py").exists()  # for relative imports between seeders
        assert "class FeaturedProductsSeeder(Seeder):" in file.read_text()
        assert "FeaturedProductsSeeder" in project.runner().seeders()
        with pytest.raises(SeederError, match="already exists"):
            project.runner().make("FeaturedProductsSeeder")


def test_make_the_main_seeder(project: Project) -> None:
    with project.app.scope():
        file = project.runner().make("DatabaseSeeder")
        assert file.name == "database_seeder.py"
        assert project.runner().seed() == ["DatabaseSeeder"]  # the empty template already works
        project.runner().make("OtherSeeder")  # the folder and its __init__.py are already there


@pytest.mark.parametrize(
    "name", ["users_seeder", "Users Seeder", "../Outside", "1Seeder", "UsersSeeder\n", "None", "A" * 101]
)
def test_make_rejects_invalid_names(project: Project, name: str) -> None:
    with project.app.scope(), pytest.raises(SeederError, match="Invalid name"):
        project.runner().make(name)


def test_clean_errors_for_a_custom_template_and_a_folder_that_is_a_file(
    project: Project, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)  # STUBS_PATH: stubs/
    Path("stubs").mkdir()
    Path("stubs/seeder.stub").write_text("class {{ class }}({{ base }}): ...\n")
    with project.app.scope(), pytest.raises(SeederError, match=r"unknown placeholder \{\{ base \}\}"):
        project.runner().make("UsersSeeder")
    Path("stubs/seeder.stub").unlink()
    Path("a_file").write_text("")
    with project.app.scope(), pytest.raises(SeederError, match="Can't create '.*a_file/seeders/__init__.py'"):
        runner = project.runner()
        runner.path = tmp_path / "a_file" / "seeders"
        runner.make("UsersSeeder")


def test_make_with_the_rows_of_the_tables(project: Project) -> None:
    with project.app.scope():
        db = project.app.resolve(Connection)
        db.execute("INSERT INTO users (id, name) VALUES (2, 'Grace'), (1, 'Ada')")
        db.commit()
        file = project.runner().make("UsersSeeder", ["users"])
        assert file.name == "users_seeder.py"
        assert (file.parent / "__init__.py").exists()
        code = file.read_text()
        assert '{"id": 1, "name": "Ada"},\n                {"id": 2, "name": "Grace"},' in code
        db.execute("DELETE FROM users")
        db.commit()
        assert project.runner().seed("UsersSeeder") == ["UsersSeeder"]
    assert project.users() == ["Ada", "Grace"]


def test_make_with_a_table_that_does_not_exist(project: Project) -> None:
    with project.app.scope(), pytest.raises(SeederError, match="The table 'orders' doesn't exist"):
        project.runner().make("OrdersSeeder", ["users", "orders"])
    assert not (project.folder / "orders_seeder.py").exists()


# -- SQL files ---------------------------------------------------------------------------------

FROM_FILE = """
    from remige.modules.database import Seeder


    class FromFileSeeder(Seeder):
        def run(self) -> None:
            assert self.run_sql_file("{file}") == {count}
            {then}
"""


def seeder_from_file(project: Project, file: str, count: int = 2, then: str = "") -> None:
    project.write("from_file_seeder.py", FROM_FILE.format(file=file, count=count, then=then or "pass"))


def test_run_sql_file_relative_to_the_seeders_folder(project: Project) -> None:
    project.write(
        "users.sql",
        """
        -- remige: dialect=sqlite
        BEGIN;
        INSERT INTO users (name) VALUES ('Ada; Lovelace');
        INSERT INTO users (name) VALUES ('Grace');
        COMMIT;
        """,
    )
    seeder_from_file(project, "users.sql")
    with project.app.scope():
        assert project.runner().seed("FromFileSeeder") == ["FromFileSeeder"]
    assert project.users() == ["Ada; Lovelace", "Grace"]


def test_run_sql_file_with_an_absolute_path(project: Project, tmp_path: Path) -> None:
    file = tmp_path / "elsewhere.sql"
    file.write_text("INSERT INTO users (name) VALUES ('Ada');\n")
    with project.app.scope():
        assert project.runner().run_sql_file(file, "sqlite") == 1
        project.app.resolve(Connection).commit()
    assert project.users() == ["Ada"]


def test_run_sql_file_rolled_back_if_a_seeder_fails_afterwards(project: Project) -> None:
    project.write(
        "users.sql", "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO users (name) VALUES ('B');"
    )
    seeder_from_file(project, "users.sql", then='raise RuntimeError("afterwards")')
    with project.app.scope(), pytest.raises(SeederError, match="'FromFileSeeder' failed: afterwards"):
        project.runner().seed("FromFileSeeder")
    assert project.users() == []


def test_run_sql_file_with_a_wrong_statement_undoes_everything(project: Project) -> None:
    project.write("users.sql", "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO missing VALUES (1);")
    seeder_from_file(project, "users.sql")
    with project.app.scope(), pytest.raises(SeederError, match="no such table: missing"):
        project.runner().seed("FromFileSeeder")
    assert project.users() == []


def test_run_sql_file_with_a_rollback_runs_nothing(project: Project) -> None:
    """A ROLLBACK would close the seeder's transaction: the file is refused before running."""
    project.write(
        "users.sql",
        "INSERT INTO users (name) VALUES ('Ada');\nROLLBACK;\nINSERT INTO users (name) VALUES ('B');",
    )
    seeder_from_file(project, "users.sql")
    refused = r"users\.sql: 'ROLLBACK' can't be in a file to import"
    with project.app.scope(), pytest.raises(SeederError, match=refused):
        project.runner().seed("FromFileSeeder")
    assert project.users() == []


def test_run_sql_file_from_the_imports_folder(project: Project) -> None:
    """If it isn't among the seeders, the file is looked up in the imports folder (``IMPORTS_PATH``)."""
    folder = project.folder.parent / "import"
    folder.mkdir()
    (folder / "users.sql").write_text("INSERT INTO users (name) VALUES ('Ada');\n", encoding="utf-8")
    with project.app.scope():
        assert project.runner().run_sql_file("users.sql") == 1
        project.app.resolve(Connection).commit()
    assert project.users() == ["Ada"]


def test_run_sql_file_that_does_not_exist(project: Project, tmp_path: Path) -> None:
    with (
        project.app.scope(),
        pytest.raises(
            SeederError, match=r"The SQL file 'missing\.sql' doesn't exist in .*seeders or in .*import\."
        ),
    ):
        project.runner().run_sql_file("missing.sql")
    with (
        project.app.scope(),
        pytest.raises(SeederError, match=r"The SQL file '.*elsewhere\.sql' doesn't exist\.$"),
    ):
        project.runner().run_sql_file(tmp_path / "elsewhere.sql")


@pytest.mark.parametrize(
    ("header", "dialect", "message"),
    [
        (
            "-- remige: dialect=postgresql\n",
            None,
            "users.sql is SQL for postgresql, but the database is sqlite",
        ),
        ("", "postgres", "users.sql is SQL for postgresql"),
        ("", "oracle", "unknown database 'oracle'"),
    ],
)
def test_run_sql_file_for_another_database(
    project: Project, header: str, dialect: str | None, message: str
) -> None:
    project.write("users.sql", header + "INSERT INTO users (name) VALUES ('Ada');\n")
    with project.app.scope():
        with pytest.raises(SeederError, match=message):
            project.runner().run_sql_file("users.sql", dialect)
        project.app.resolve(Connection).commit()
    assert project.users() == []


def test_seeder_run_sql_file_outside_db_seed(project: Project) -> None:
    """Outside ``db:seed`` the seeder uses the container's SeederRunner."""
    project.write("users.sql", "INSERT INTO users (name) VALUES ('Ada');\n")
    with project.app.scope():
        assert Seeder().run_sql_file("users.sql") == 1
        project.app.resolve(Connection).commit()
    assert project.users() == ["Ada"]


def test_run_sql_file_of_a_folder(project: Project) -> None:
    """All the ``.sql`` files of the folder, in name order, in the seeders' transaction."""
    catalog = project.folder.parent / "import" / "catalog"
    catalog.mkdir(parents=True)
    (catalog / "002_grace.sql").write_text("INSERT INTO users (name) VALUES ('Grace');\n")
    (catalog / "001_ada.sql").write_text(
        "INSERT INTO users (name) VALUES ('Ada');\nINSERT INTO users (name) VALUES ('Bob');\n"
    )
    (catalog / "readme.txt").write_text("not SQL")
    seeder_from_file(project, "catalog", count=3)
    with project.app.scope():
        assert project.runner().seed("FromFileSeeder") == ["FromFileSeeder"]
    assert project.users() == ["Ada", "Bob", "Grace"]


def test_run_sql_file_of_a_folder_for_another_database(project: Project) -> None:
    """A file for another database stops everything before running even the files before it."""
    catalog = project.folder.parent / "import" / "catalog"
    catalog.mkdir(parents=True)
    (catalog / "001_ada.sql").write_text("INSERT INTO users (name) VALUES ('Ada');\n")
    (catalog / "002_pg.sql").write_text("-- remige: dialect=postgresql\nSELECT 1;\n")
    with project.app.scope():
        with pytest.raises(SeederError, match=r"002_pg\.sql is SQL for postgresql"):
            project.runner().run_sql_file("catalog")
        project.app.resolve(Connection).commit()
    assert project.users() == []


def test_run_sql_file_of_an_empty_folder(project: Project, tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with project.app.scope(), pytest.raises(SeederError, match="No .sql files in the folder"):
        project.runner().run_sql_file(tmp_path / "empty")
