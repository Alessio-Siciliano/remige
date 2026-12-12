from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from remige import Application, Config
from remige.modules.security import SecurityProvider

Esegui = Callable[..., int]


@pytest.fixture
def esegui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Esegui:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_KEY", raising=False)
    app = Application(providers=[SecurityProvider], config=Config({}))

    def esegui(*argv: str) -> int:
        return app.console.run(["key:generate", *argv])

    return esegui


def chiave(env: Path, nome: str = "APP_KEY") -> str:
    for riga in env.read_text().splitlines():
        if riga.startswith(f"{nome}="):
            return riga.split("=", 1)[1]
    raise AssertionError(f"{nome} non c'è")


def test_crea_env(esegui: Esegui, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert esegui() == 0
    assert capsys.readouterr().out == "Chiave creata e salvata in .env (APP_KEY).\n"
    assert len(chiave(tmp_path / ".env")) == 43


def test_aggiunge_a_un_env_che_c_e(esegui: Esegui, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("APP_NAME=Negozio")
    assert esegui() == 0
    assert (tmp_path / ".env").read_text().startswith("APP_NAME=Negozio\nAPP_KEY=")


def test_riempie_una_riga_vuota(esegui: Esegui, tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("APP_NAME=Negozio\nAPP_KEY=\nMAIL_DRIVER=log\n")
    assert esegui() == 0
    righe = (tmp_path / ".env").read_text().splitlines()
    assert (
        righe[0] == "APP_NAME=Negozio" and righe[1].startswith("APP_KEY=") and righe[2] == "MAIL_DRIVER=log"
    )
    assert len(righe[1]) == len("APP_KEY=") + 43


def test_non_sostituisce_senza_conferma(
    esegui: Esegui, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".env").write_text("APP_KEY=vecchia\n")
    assert esegui() == 1
    assert "APP_KEY c'è già in .env" in capsys.readouterr().out
    assert (tmp_path / ".env").read_text() == "APP_KEY=vecchia\n"


def test_force(esegui: Esegui, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".env").write_text("APP_KEY=vecchia\n")
    assert esegui("--force") == 0
    assert capsys.readouterr().out.startswith("Chiave sostituita in .env (APP_KEY)")
    assert chiave(tmp_path / ".env") != "vecchia"
    assert "APP_PREVIOUS_KEYS" not in (tmp_path / ".env").read_text()


def test_rotate(esegui: Esegui, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".env").write_text("APP_KEY=prima\n")
    assert esegui("--rotate") == 0
    assert capsys.readouterr().out == (
        "Chiave nuova in APP_KEY; la vecchia è in APP_PREVIOUS_KEYS.\n"
        "Toglila da lì quando i link firmati con la vecchia sono scaduti.\n"
    )
    assert chiave(tmp_path / ".env", "APP_PREVIOUS_KEYS") == "prima"
    seconda = chiave(tmp_path / ".env")
    assert esegui("--rotate") == 0
    assert chiave(tmp_path / ".env", "APP_PREVIOUS_KEYS") == f"{seconda},prima"


def test_rotate_senza_chiave(esegui: Esegui, capsys: pytest.CaptureFixture[str]) -> None:
    assert esegui("--rotate") == 1
    assert capsys.readouterr().out == "Non c'è una APP_KEY in .env da ruotare: lancia remige key:generate.\n"


def test_show_non_tocca_env(esegui: Esegui, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert esegui("--show") == 0
    uscita = capsys.readouterr().out
    assert uscita.startswith("APP_KEY=") and len(uscita.strip()) == len("APP_KEY=") + 43
    assert not (tmp_path / ".env").exists()


def test_opzioni_insieme(esegui: Esegui) -> None:
    assert esegui("--rotate", "--force") == 2


def test_variabile_d_ambiente(
    esegui: Esegui, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("APP_KEY", "k" * 40)
    assert esegui() == 0
    assert "la variabile d'ambiente APP_KEY ha la precedenza su .env" in capsys.readouterr().out
