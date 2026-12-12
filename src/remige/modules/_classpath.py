"""Il percorso di una classe (``app.jobs.invia_report:InviaReport``) e il ritorno alla classe.

Serve a salvare come testo un job o un listener in coda, o un valore nella cache, e a ritrovare
la classe in un altro processo.
"""

from __future__ import annotations

import importlib
from typing import Any


def class_path(cls: type[Any], same_process: bool = False) -> str:
    """``modulo:NomeClasse``: il modo per ritrovare la classe in un altro processo.

    Con ``same_process`` (la coda ``sync``, quella finta dei test) va bene anche una classe
    dello script avviato: la ritrova lo stesso processo.

    Raises:
        TypeError: se la classe non si può importare da un altro processo: definita dentro
            una funzione o nello script lanciato con ``python file.py`` (``__main__``).
    """
    if "<locals>" in cls.__qualname__:
        raise TypeError(
            f"{cls.__qualname__} è definita dentro una funzione: un altro processo (il worker, un "
            "altro pod) non potrebbe importarla. Spostala al livello del modulo."
        )
    if cls.__module__ == "__main__" and not same_process:
        raise TypeError(
            f"{cls.__qualname__} è definita nello script avviato (__main__): un altro processo (il "
            "worker, un altro pod) non potrebbe importarla. Spostala in un modulo, es. app/."
        )
    return f"{cls.__module__}:{cls.__qualname__}"


def load_class(path: str) -> type[Any]:
    """La classe di ``modulo:NomeClasse``.

    Raises:
        ImportError: se il modulo o la classe non esistono (più).
    """
    module_name, _, qualname = path.partition(":")
    if not module_name or not qualname:
        raise ImportError(f"'{path}' non è un percorso di classe (modulo:NomeClasse).")
    target: Any = importlib.import_module(module_name)
    for part in qualname.split("."):
        try:
            target = getattr(target, part)
        except AttributeError:
            raise ImportError(f"La classe '{qualname}' non esiste nel modulo '{module_name}'.") from None
    if not isinstance(target, type):
        raise ImportError(f"'{path}' non è una classe.")
    return target
