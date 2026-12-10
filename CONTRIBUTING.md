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

## Stile del codice

- `ruff check .` per il linting e `ruff format .` per la formattazione.
- `mypy` per i tipi (il progetto punta a `strict`).
- Commenti e documentazione in italiano; messaggi di commit in stile
  [Conventional Commits](https://www.conventionalcommits.org/it/) (es. `feat: ...`, `fix: ...`).

## Linee guida

- Ogni nuova funzionalità arriva con i suoi test.
- Le modifiche al comportamento degli scope **devono** essere coperte da un test di
  concorrenza (vedi `tests/container/test_concorrenza.py`): è il cuore del framework.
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
