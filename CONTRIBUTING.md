# Contribuire a Remige

Grazie per l'interesse! Remige è giovane: idee, issue e pull request sono benvenute.

## Ambiente di sviluppo

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Eseguire i test

La suite usa solo la libreria standard, quindi gira anche senza installare nulla:

```bash
PYTHONPATH=src python -m unittest discover -t . -s tests -v
```

oppure, con pytest installato:

```bash
pytest
```

## Stile del codice

- `ruff check .` per il linting e `ruff format .` per la formattazione.
- `mypy` per i tipi (il progetto punta a `strict`).
- Commenti e documentazione in italiano; messaggi di commit in stile
  [Conventional Commits](https://www.conventionalcommits.org/it/) (es. `feat: ...`, `fix: ...`).

## Linee guida

- Ogni nuova funzionalità arriva con i suoi test.
- Le modifiche al comportamento degli scope **devono** essere coperte da un test di
  concorrenza (vedi `tests/test_concorrenza.py`): è il cuore del framework.
- Aggiorna il `CHANGELOG.md` nella sezione *Non rilasciato*.
