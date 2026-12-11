"""I file creati dai comandi ``make:*`` di eventi, listener e job, da un modello (*stub*).

I modelli inclusi stanno accanto al modulo che li usa; quelli in ``STUBS_PATH`` (default
``stubs/``) hanno la precedenza, come per ``make:migration`` e ``make:seeder``.
"""

from __future__ import annotations

import re
from pathlib import Path

#: un nome di classe Python: ``UtenteRegistrato``, ``InviaReport2``.
CLASS_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")


def snake(name: str) -> str:
    """``UtenteRegistrato`` → ``utente_registrato``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def module_of(folder: Path, name: str) -> str:
    """Il modulo Python del file di ``name`` in ``folder``: ``app/events`` → ``app.events.nome``."""
    parts = [part for part in folder.as_posix().split("/") if part not in ("", ".")]
    return ".".join([*parts, snake(name)])


def make_class_file(
    folder: Path,
    name: str,
    stub: Path,
    values: dict[str, str],
    kind: str,
    stubs_path: Path | None = None,
) -> Path:
    """Crea ``folder/<nome>.py`` dal modello ``stub`` e restituisce il percorso.

    Args:
        folder: la cartella del file (creata se non c'è, con un ``__init__.py``).
        name: il nome della classe, es. ``UtenteRegistrato``.
        stub: il modello incluso; ``stubs_path / stub.name``, se esiste, ha la precedenza.
        values: i segnaposto ``{{ nome }}`` del modello, oltre a ``{{ class }}``.
        kind: cosa si sta creando, per i messaggi (``"evento"``, ``"listener"``, ``"job"``).

    Raises:
        ValueError: se il nome non è un nome di classe o il file esiste già.
    """
    if not CLASS_NAME.match(name):
        raise ValueError(f"Nome '{name}' non valido: usa il nome della classe, es. {_example(kind)}.")
    file = folder / f"{snake(name)}.py"
    if file.exists():
        raise ValueError(f"Il file '{file}' esiste già.")
    custom = stubs_path / stub.name if stubs_path is not None else None
    template = (custom if custom is not None and custom.is_file() else stub).read_text(encoding="utf-8")
    content = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: {"class": name, **values}[m[1]], template)
    folder.mkdir(parents=True, exist_ok=True)
    package = folder / "__init__.py"
    if not package.exists():  # così mypy e gli editor risolvono gli import
        package.write_text("", encoding="utf-8")
    file.write_text(content, encoding="utf-8")
    return file


def _example(kind: str) -> str:
    return {"evento": "UtenteRegistrato", "listener": "InviaMailDiBenvenuto"}.get(kind, "InviaReport")
