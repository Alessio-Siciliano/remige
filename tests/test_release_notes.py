"""Le note delle release su GitHub, prese dal CHANGELOG (``.github/scripts/release_notes.py``)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "release_notes.py"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_notes = _script()

CHANGELOG = """\
# Changelog

## [Unreleased]

- in lavorazione

## [0.2.0] - 2027-01-10

### Aggiunto
- una cosa nuova ([#12](https://github.com/Alessio-Siciliano/remige/issues/12))

### Corretto
- un errore

## [0.1.0] - 2026-12-01

- la prima versione

## [0.0.1] - 2026-11-01
"""


def test_prende_solo_la_sezione_della_versione_del_tag() -> None:
    assert release_notes.release_notes(CHANGELOG, "v0.2.0") == (
        "### Aggiunto\n"
        "- una cosa nuova ([#12](https://github.com/Alessio-Siciliano/remige/issues/12))\n"
        "\n"
        "### Corretto\n"
        "- un errore\n"
        "\n"
        "**CHANGELOG completo**: "
        "https://github.com/Alessio-Siciliano/remige/blob/v0.2.0/CHANGELOG.md\n"
    )


def test_il_tag_senza_v_e_l_ultima_sezione() -> None:
    assert release_notes.release_notes(CHANGELOG, "0.1.0").startswith("- la prima versione\n\n")


@pytest.mark.parametrize(
    ("tag", "errore"),
    [
        ("v9.9.9", "manca la sezione ## [9.9.9]"),
        ("v0.0.1", "la sezione ## [0.0.1] è vuota"),
        ("v0.2", "manca la sezione ## [0.2]"),  # nessun confronto per prefisso
    ],
)
def test_senza_note_il_rilascio_si_ferma(tag: str, errore: str) -> None:
    with pytest.raises(release_notes.ReleaseNotesError, match=errore.replace("[", r"\[")):
        release_notes.release_notes(CHANGELOG, tag)


def test_il_changelog_vero_ha_le_note_della_versione_corrente() -> None:
    from remige import __version__

    notes = release_notes.release_notes(
        release_notes.CHANGELOG.read_text(encoding="utf-8"), f"v{__version__}"
    )
    body = notes.split("**CHANGELOG completo**")[0].strip()
    assert body, "la sezione della versione corrente nel CHANGELOG è vuota"


def _esegui(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False)


def test_da_riga_di_comando() -> None:
    from remige import __version__

    ok = _esegui(f"v{__version__}")
    assert (ok.returncode, ok.stderr) == (0, "")
    assert ok.stdout.endswith(f"/blob/v{__version__}/CHANGELOG.md\n")

    manca = _esegui("v9.9.9")
    assert (manca.returncode, manca.stdout) == (1, "")
    assert manca.stderr == "errore: nel CHANGELOG manca la sezione ## [9.9.9]\n"

    senza_tag = _esegui()
    assert (senza_tag.returncode, senza_tag.stderr) == (2, "uso: release_notes.py <tag>\n")
