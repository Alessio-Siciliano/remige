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

I test usano [pytest](https://docs.pytest.org/) e la cartella `tests/` ricalca i pacchetti di
`src/remige/`, così puoi lanciare solo la parte su cui lavori:

```text
tests/
├── container/                # autowiring, scope, concorrenza, override
├── modules/
│   ├── database/
│   │   ├── migrations/       # migrator, --pretend, schema:dump, comandi
│   │   ├── seeders/          # runner e comandi dei seeder
│   │   └── test_pool.py ...  # connessioni, driver, pool
│   └── test_mail.py ...      # un file per modulo
├── integration/              # contro un PostgreSQL vero (vedi sotto)
└── test_*.py                 # application, config, console, CLI, ASGI, ...
```

```bash
pytest                                        # tutti i test unitari
pytest tests/container                        # un pacchetto
pytest tests/modules/database/migrations
pytest -k rollback                            # i test che contengono "rollback" nel nome
pytest --cov                                  # con la copertura (la CI richiede almeno il 95%)
```

I **test unitari non usano servizi veri**: il database è SQLite in un file temporaneo e
PostgreSQL è simulato (psycopg e psycopg_pool finti). Coprono da soli il 100% del codice.

I **test di integrazione** (`tests/integration/`) verificano invece che l'SQL e i driver
funzionino su un PostgreSQL vero. Non partono con `pytest`: vanno chiesti con
`-m integration`, e in CI girano in un job a parte.

```bash
docker run -d --rm --name remige-pg -e POSTGRES_PASSWORD=remige -p 55432:5432 postgres:17
pip install -e ".[dev,postgres]"
REMIGE_TEST_POSTGRES_URL=postgresql://postgres:remige@localhost:55432/postgres \
    pytest -m integration tests/integration
```

## Documentazione

La documentazione è un sito ([MkDocs](https://www.mkdocs.org/) con il tema Material), in
italiano e in inglese: le pagine sono in `docs/it/` e `docs/en/`, con gli stessi nomi di file.

```bash
pip install -e ".[docs]"
mkdocs serve                 # bozza su http://127.0.0.1:8000, si aggiorna a ogni modifica
mkdocs build --strict        # come la CI: si ferma su link e ancore rotti
pytest tests/test_docs.py    # gli esempi di codice della documentazione
```

- Una modifica a una pagina va fatta **in entrambe le lingue**.
- Gli esempi sono nelle pagine, non in file a parte. Ogni blocco `python` deve essere codice
  valido; un blocco preceduto da `<!-- test: esegui -->` è un programma completo, e il test lo
  esegue davvero.
- Il menu e i titoli tradotti sono in `mkdocs.yml`; la homepage usa `docs/overrides/home.html`.

## Stile del codice

- `ruff check .` per il linting e `ruff format .` per la formattazione.
- `mypy` per i tipi (il progetto punta a `strict`).
- Commenti in italiano, documentazione in italiano e inglese; messaggi di commit in stile
  [Conventional Commits](https://www.conventionalcommits.org/it/) (es. `feat: ...`, `fix: ...`).

## Linee guida

- Ogni nuova funzionalità arriva con i suoi test.
- Le modifiche al comportamento degli scope **devono** essere coperte da un test di
  concorrenza (vedi `tests/container/test_scope.py`): è il cuore del framework.
- Aggiorna il `CHANGELOG.md` nella sezione *Unreleased*.

## Rilasciare una nuova versione

1. Aggiorna `__version__` in `src/remige/__init__.py`: è l'unica fonte della versione.
2. Nel `CHANGELOG.md` sposta le voci in una nuova sezione con versione e data.
3. Committa, poi crea e invia il tag (deve coincidere con `__version__`, preceduto da `v`):

   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

Il workflow `.github/workflows/release.yml` rilancia i test, costruisce il pacchetto, lo pubblica
su PyPI e crea la release su GitHub con le note generate dai commit.
