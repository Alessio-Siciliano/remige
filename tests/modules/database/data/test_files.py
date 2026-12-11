"""Le cartelle dei file SQL: :class:`SqlFiles`, ``IMPORTS_PATH`` e ``EXPORTS_PATH``."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest

from remige import Config, DataTransferError
from remige.modules.database.data import SqlFiles


def test_le_cartelle_di_default() -> None:
    files = SqlFiles(Config({}))
    assert files.import_path == Path("database/imports")
    assert files.export_path == Path("database/exports")
    assert files.import_path_of("clienti.sql") == Path("database/imports/clienti.sql")
    assert files.export_path_of("backup.sql") == Path("database/exports/backup.sql")


@pytest.mark.parametrize(
    ("nome", "percorso"),
    [
        ("backup.sql", "/progetto/export/backup.sql"),  # relativo: dentro la cartella
        ("dump/oggi.sql", "/progetto/export/dump/oggi.sql"),
        ("./backup.sql", "./backup.sql"),  # dalla cartella corrente: com'è
        ("../altro/backup.sql", "../altro/backup.sql"),
        (".", "."),
        ("/tmp/backup.sql", "/tmp/backup.sql"),  # assoluto: com'è
    ],
)
def test_percorsi(nome: str, percorso: str) -> None:
    files = SqlFiles(Config({"IMPORTS_PATH": "/progetto/import", "EXPORTS_PATH": "/progetto/export"}))
    assert files.export_path_of(nome) == Path(percorso)
    assert files.import_path_of(nome) == Path(percorso.replace("/progetto/export", "/progetto/import"))


def test_export_file() -> None:
    files = SqlFiles(Config({"EXPORTS_PATH": "out"}))
    assert files.export_file(datetime(2026, 12, 11, 15, 30, 5)) == Path("out/export_2026_12_11_153005.sql")
    assert files.export_file().name.startswith("export_")


def test_export_file_cartella() -> None:
    files = SqlFiles(Config({"EXPORTS_PATH": "out"}))
    assert files.export_file(datetime(2026, 12, 11, 15, 30, 5), folder=True) == Path(
        "out/export_2026_12_11_153005"
    )


def _import(tmp_path: Path) -> SqlFiles:
    return SqlFiles(Config({"IMPORTS_PATH": str(tmp_path / "import")}))


def test_to_import_senza_nome_tutta_la_cartella(tmp_path: Path) -> None:
    files = _import(tmp_path)
    with pytest.raises(DataTransferError, match=r"^La cartella '.*import' non esiste\.$"):
        files.to_import(None)
    files.import_path.mkdir()
    with pytest.raises(DataTransferError, match="Nessun file .sql nella cartella"):
        files.to_import(None)
    (files.import_path / "002_b.sql").write_text("")
    (files.import_path / "001_a.sql").write_text("")
    (files.import_path / "leggimi.txt").write_text("")
    (files.import_path / "catalogo").mkdir()  # le sottocartelle si importano per nome
    (files.import_path / "catalogo" / "001_c.sql").write_text("")
    assert [f.name for f in files.to_import(None)] == ["001_a.sql", "002_b.sql"]
    assert [f.name for f in files.to_import("catalogo")] == ["001_c.sql"]
    assert files.to_import("002_b.sql") == [files.import_path / "002_b.sql"]
    assert files.to_import("catalogo/001_c.sql") == [files.import_path / "catalogo" / "001_c.sql"]


def test_to_import_errori(tmp_path: Path) -> None:
    files = _import(tmp_path)
    files.import_path.mkdir()
    (files.import_path / "leggimi.txt").write_text("")
    with pytest.raises(DataTransferError, match=r"^Il file '.*manca\.sql' non esiste\.$"):
        files.to_import("manca.sql")
    with pytest.raises(DataTransferError, match=r"leggimi\.txt' non è un file \.sql"):
        files.to_import("leggimi.txt")


def test_write_crea_le_cartelle(tmp_path: Path) -> None:
    file = tmp_path / "a" / "b" / "dump.sql"
    SqlFiles(Config({})).write(file, ["-- uno", "SELECT 1;"])
    assert file.read_text(encoding="utf-8") == "-- uno\nSELECT 1;\n"
    assert not file.with_name("dump.sql.tmp").exists()


def test_write_fallito_non_lascia_file(tmp_path: Path) -> None:
    file = tmp_path / "dump.sql"
    file.write_text("vecchio\n", encoding="utf-8")

    def righe() -> Iterator[str]:
        yield "-- inizio"
        raise RuntimeError("a metà")

    with pytest.raises(RuntimeError, match="a metà"):
        SqlFiles(Config({})).write(file, righe())
    assert file.read_text(encoding="utf-8") == "vecchio\n"  # il file di prima resta
    assert list(tmp_path.iterdir()) == [file]


def test_write_folder(tmp_path: Path) -> None:
    cartella = tmp_path / "sql" / "export"
    (tmp_path / "sql").mkdir()
    (tmp_path / "sql" / "export.tmp").mkdir()  # i resti di un export interrotto
    scritti = SqlFiles(Config({})).write_folder(cartella, [("002_b.sql", ["B;"]), ("001_a.sql", ["A;"])])
    assert scritti == [cartella / "002_b.sql", cartella / "001_a.sql"]
    assert (cartella / "001_a.sql").read_text(encoding="utf-8") == "A;\n"
    assert SqlFiles.sql_files(cartella) == [cartella / "001_a.sql", cartella / "002_b.sql"]
    assert sorted(p.name for p in (tmp_path / "sql").iterdir()) == ["export"]


def test_write_folder_non_sovrascrive(tmp_path: Path) -> None:
    with pytest.raises(DataTransferError, match="esiste già"):
        SqlFiles(Config({})).write_folder(tmp_path, [])


def test_write_folder_fallito_non_lascia_la_cartella(tmp_path: Path) -> None:
    def righe() -> Iterator[str]:
        yield "A;"
        raise RuntimeError("a metà")

    with pytest.raises(RuntimeError, match="a metà"):
        SqlFiles(Config({})).write_folder(
            tmp_path / "export", [("001_a.sql", ["A;"]), ("002_b.sql", righe())]
        )
    assert list(tmp_path.iterdir()) == []


def test_sql_files_solo_i_file_sql(tmp_path: Path) -> None:
    (tmp_path / "002_b.sql").write_text("")
    (tmp_path / "001_a.sql").write_text("")
    (tmp_path / "leggimi.txt").write_text("")
    (tmp_path / "dentro.sql").mkdir()
    assert [p.name for p in SqlFiles.sql_files(tmp_path)] == ["001_a.sql", "002_b.sql"]
