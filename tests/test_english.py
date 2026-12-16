"""Remige's code is in English: no Italian in comments, strings, docstrings or names.

Every ``.py`` file in ``src/``, ``tests/`` and ``.github/scripts/`` is read with
:mod:`tokenize`; comments, strings (docstrings and f-strings included) and identifiers (split
on ``_`` and on camelCase) are checked for:

- common Italian words that are not English words too (``ITALIAN_WORDS``): words such as
  "come", "data", "per" or "non" are left out on purpose, so they never give false alarms;
- Italian elisions such as ``l'errore`` or ``dell'app``;
- words with an accented vowel (``à è é ì ò ù``), which in this code base mean Italian
  ("perché", "più", "è"), except for the test data in ``ALLOWED_WORDS`` and ``ALLOWED_IN``.

A word in the list that turns out to be needed in English can be removed from it; real test
data with accents (an IDN domain, a name) goes in the allowlists, with the reason.
"""

from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("src", "tests", ".github/scripts")

# Still in Italian until issue #16 (storage) is done: remove these lines then.
EXCLUDED = frozenset(
    {
        "src/remige/modules/storage.py",
        "src/remige/modules/archive.py",
        "tests/modules/test_storage.py",
        "tests/modules/test_archive.py",
    }
)

ITALIAN_WORDS = frozenset(
    """
    il della delle degli dello dei nel nella nelle negli sul sulla dalla dalle alla alle allo
    che questo questa questi queste quello quella nessun nessuna nessuno anche sono deve
    devono essere ancora quando mentre quindi oppure senza ogni tutti tutte tutto sempre
    perche cosa esempio dentro fuori sotto sopra molto hanno cartella chiave chiavi errore
    errori fatto fallito fallita riga righe valore valori manca mancante restituisce elenco
    comando comandi modulo coda lavoro uguale vuoto vuota vero falso utente utenti numero
    pagina messaggio messaggi giorno oggi stato cifrato firmato avvio inizio scrive
    """.split()
)

# Accented words that are test data, not Italian text: allowed in every file.
ALLOWED_WORDS = frozenset(
    {
        "café",  # non-ASCII text to encrypt, hash, cache and send
        "caffè",  # the IDN domain caffè.it in the mail tests
        "déjà",  # a non-ASCII attachment name
        "négozio",  # an accented local part of an address
        "àda",  # an accented local part of an address
        "àè",  # latin-1 bytes in an attachment
    }
)
# Accented words allowed only in one file, where they are the point of the test.
ALLOWED_IN = frozenset(
    {
        ("tests/modules/mail/test_html.py", "è"),  # the &egrave; entity, decoded
        ("tests/modules/mail/test_message.py", "dà"),  # a display name with an accent
        ("tests/test_config.py", "sì"),  # "sì" is no longer accepted as true
        ("tests/test_console.py", "sì"),  # "sì" is no longer a yes to the prompt
    }
)

WORD = re.compile(r"[^\W\d_]+")
CAMEL_CASE = re.compile(r"(?<=[a-z])(?=[A-Z])")
ACCENTED = re.compile(r"[àèéìòù]")
ELISION = re.compile(r"\b(?:l|dell|nell|dall|sull|all|quest|un|c)'(?=[aeiouhàèéìòù])", re.IGNORECASE)
CHECKED = {tokenize.COMMENT, tokenize.STRING, tokenize.NAME, tokenize.FSTRING_MIDDLE}


def italian(source: str, path: str) -> list[tuple[int, str]]:
    """The Italian found in ``source`` (the content of ``path``): line and offending text."""
    found: list[tuple[int, str]] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in CHECKED:
            continue
        text = CAMEL_CASE.sub(" ", token.string)
        for word in WORD.findall(text):
            lower = word.lower()
            if lower in ITALIAN_WORDS or (
                ACCENTED.search(lower) and lower not in ALLOWED_WORDS and (path, lower) not in ALLOWED_IN
            ):
                found.append((token.start[0], word))
        if token.type != tokenize.NAME:
            found.extend((token.start[0], match.group() + "...") for match in ELISION.finditer(text))
    return found


def sources() -> list[str]:
    """The files to check: this one is left out, since it holds the Italian words and samples."""
    return [
        path.relative_to(ROOT).as_posix()
        for folder in FOLDERS
        for path in sorted((ROOT / folder).rglob("*.py"))
        if path.relative_to(ROOT).as_posix() not in EXCLUDED and path != Path(__file__).resolve()
    ]


def test_there_is_code_to_check() -> None:
    assert len(sources()) > 100


def test_the_code_is_in_english() -> None:
    problems = [
        f"{path}:{line}: {text!r}"
        for path in sources()
        for line, text in italian((ROOT / path).read_text(encoding="utf-8"), path)
    ]
    assert not problems, "Italian found: translate it, or allowlist real test data:\n" + "\n".join(problems)


@pytest.mark.parametrize(
    "source",
    [
        "x = 1  # il valore della chiave\n",
        'raise ValueError("questa riga non va")\n',
        'def f():\n    """Restituisce il nome."""\n',
        'print(f"{x} è già fatto")\n',
        'message = "l\'errore"\n',
        "numero_righe = 3\n",
        "class ChiaveMancante: ...\n",
        "perché = True\n",
    ],
)
def test_the_check_finds_italian(source: str) -> None:
    assert italian(source, "example.py")


@pytest.mark.parametrize(
    "source",
    [
        "x = 1  # the value of the key, as per the docs: come back later\n",
        'raise ValueError("non-empty data")\n',
        'domain = "caffè.it"\n',
    ],
)
def test_the_check_leaves_english_alone(source: str) -> None:
    assert not italian(source, "example.py")


def test_file_allowlist_is_per_file() -> None:
    assert italian('answer = "sì"\n', "example.py")
    assert not italian('answer = "sì"\n', "tests/test_config.py")
