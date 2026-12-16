# Contribuire a Remige

Grazie per l'interesse! Remige è giovane: idee, issue e pull request sono benvenute.

## Issue, etichette e pull request

Ogni lavoro parte da una **issue**, anche quello pianificato: così il CHANGELOG, i commit e le
pull request rimandano tutti allo stesso posto. Issue, etichette, template e descrizioni delle
pull request sono **in inglese**, per chiunque voglia partecipare, come il codice (vedi
[Lingua](#lingua)).

| Template | Per | Etichette che mette |
| --- | --- | --- |
| Bug report | qualcosa che non fa quello che dice la documentazione | `bug` |
| Feature request | un modulo nuovo, un miglioramento, un cambio di API | `feature`, `needs decision` |
| Documentation | una pagina sbagliata, poco chiara, o un esempio che non va | `documentation` |
| Task | il lavoro pianificato, ad esempio un punto della roadmap | nessuna: si scelgono a mano |

Le vulnerabilità **non** vanno in una issue pubblica: si segnalano in privato, come spiega
[SECURITY.md](https://github.com/Alessio-Siciliano/remige/blob/main/SECURITY.md).

Le etichette:

- **tipo**: `bug`, `feature`, `documentation`, `maintenance` (refactoring, CI, strumenti: nulla
  cambia per chi usa Remige), `security`;
- **area**: `area: container`, `area: mail`, `area: database`, ... una per modulo, più
  `area: docs site` per il sito;
- **stato**: `needs decision` (l'API o l'approccio vanno decisi prima di scrivere codice, con
  esempi d'uso nella issue), `blocked`, `breaking change` (il codice di chi usa Remige smette
  di funzionare: il CHANGELOG deve dire come aggiornarlo);
- `dependencies` e `github_actions` le mette Dependabot; `duplicate`, `wontfix`, `question`,
  `good first issue` e `help wanted` sono quelle di sempre.

Le issue da chiudere in una versione vanno nella sua **milestone** (es. `0.1.0a7`).

Su `main` **non si fa push**, nemmeno chi mantiene il progetto: ogni modifica arriva con una
pull request, e si può unire solo quando la CI è verde (test su ogni versione di Python,
integrazione, documentazione) e il ramo è aggiornato rispetto a `main`. Non servono
approvazioni. Si unisce con un merge commit (o con lo squash per una PR piccola), così la
storia tiene ogni commit; il rebase non si usa perché perderebbe le firme dei commit.

```bash
git switch -c fix/queued-attachments      # un ramo per la modifica
git push -u origin fix/queued-attachments
gh pr create --fill                       # titolo e testo dal commit, con il suo "Closes #N"
gh pr merge --merge                       # quando la CI è verde
git switch main && git pull
```

Chi amministra il repository può unire una PR anche con la CI rossa (per un servizio esterno
che non risponde, ad esempio), ma non può fare push diretti su `main`.

Un commit o una pull request che risolve una issue lo dice nel messaggio, con `Closes #12`: quando
arriva su `main` GitHub chiude la issue da solo. Il template delle pull request ha già la riga
`Closes #` e la lista dei controlli.

Nel `CHANGELOG.md` ogni voce rimanda alla sua issue con il **link completo**: dentro un file
GitHub non trasforma `#12` in un link.

```markdown
- `Mailer.send_many` riusa la stessa connessione SMTP
  ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)).
```

## Ambiente di sviluppo

Serve [uv](https://docs.astral.sh/uv/). Il file `uv.lock` fissa la versione esatta, con
hash, di tutto quello che serve per sviluppare: in locale hai gli stessi pacchetti della CI.

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
uv sync --all-extras --all-groups   # crea .venv: Remige, gli extra, gli strumenti di sviluppo e MkDocs
source .venv/bin/activate    # oppure, senza attivarlo: uv run pytest, uv run ruff check ...
```

### Le dipendenze e `uv.lock`

`uv.lock` si committa. Le dipendenze di Remige in `pyproject.toml` restano intervalli
(`cryptography>=42`): chi installa `remige` da PyPI non usa il lock. Il lock serve alla CI e a
chi sviluppa, ed è quello che la CI installa, verificando gli hash.

- **Extra o gruppo?** Gli extra (`postgres`, `crypto`) sono per chi usa Remige: finiscono su
  PyPI e si installano con `pip install "remige[postgres]"`. Quello che serve solo a chi
  sviluppa Remige va nei **gruppi** (`dev`, `docs`, `release`), che su PyPI non arrivano:
  `uv sync` installa `dev` da solo, `--group docs` aggiunge MkDocs, `--all-groups` tutto.
- Hai cambiato le dipendenze in `pyproject.toml`? Lancia `uv lock` e committa anche `uv.lock`:
  la CI usa `uv sync --locked`, e si ferma se il lock non corrisponde.
- Gli aggiornamenti li propone Dependabot ogni settimana, con una PR. A mano:
  `uv lock --upgrade-package pytest` (uno) o `uv lock --upgrade` (tutti).
- La CI usa uv 0.13.12, scritto in `.github/actions/setup/action.yml`: Dependabot non lo
  aggiorna, va cambiato a mano (con una versione che `setup-uv` conosce, vedi
  `require-checksums`).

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
│   ├── mail/ ...             # un pacchetto per i moduli più grandi
│   └── test_log.py ...       # un file per quelli piccoli
├── integration/              # contro servizi veri: PostgreSQL e un server SMTP (vedi sotto)
└── test_*.py                 # application, config, console, CLI, ASGI, ...
```

```bash
pytest                                        # tutti i test unitari
pytest tests/container                        # un pacchetto
pytest tests/modules/database/migrations
pytest -k rollback                            # i test che contengono "rollback" nel nome
pytest --cov                                  # con la copertura (la CI richiede almeno il 95%)
```

I **test unitari non usano servizi veri**: il database è SQLite in un file temporaneo,
PostgreSQL è simulato (psycopg e psycopg_pool finti) e l'SMTP è un piccolo server finto dentro
i test. Coprono da soli il 100% del codice.

I **test di integrazione** (`tests/integration/`) verificano invece che l'SQL, i driver e
l'invio delle email funzionino con servizi veri: PostgreSQL e [Mailpit](https://mailpit.axllent.org/),
un server SMTP per i test. Non partono con `pytest`: vanno chiesti con `-m integration`, e in CI
girano in un job a parte. Un test il cui servizio non è configurato viene saltato.

```bash
docker run -d --rm --name remige-pg -e POSTGRES_PASSWORD=remige -p 55432:5432 postgres:17
docker run -d --rm --name remige-mailpit -p 1025:1025 -p 8025:8025 \
    -e MP_SMTP_AUTH_ACCEPT_ANY=1 -e MP_SMTP_AUTH_ALLOW_INSECURE=1 \
    -e MP_SMTP_TLS_CERT=sans:localhost -e MP_SMTP_TLS_KEY=sans:localhost \
    axllent/mailpit:v1.35
REMIGE_TEST_POSTGRES_URL=postgresql://postgres:remige@localhost:55432/postgres \
REMIGE_TEST_MAILPIT_SMTP=localhost:1025 REMIGE_TEST_MAILPIT_API=http://localhost:8025 \
    pytest -m integration tests/integration
```

## Documentazione

La documentazione è un sito ([MkDocs](https://www.mkdocs.org/) con il tema Material), in
italiano e in inglese: le pagine sono in `docs/it/` e `docs/en/`, con gli stessi nomi di file.
Il testo è nella lingua della pagina, il codice e l'output del terminale sono gli stessi, in
inglese, in tutte e due: cambiano solo i commenti (vedi [Lingua](#lingua)).

```bash
mkdocs serve                 # bozza su http://127.0.0.1:8000, si aggiorna a ogni modifica
mkdocs build --strict        # come la CI: si ferma su link e ancore rotti
pytest tests/test_docs.py    # gli esempi di codice della documentazione
```

- Una modifica a una pagina va fatta **in entrambe le lingue**.
- Gli esempi sono nelle pagine, non in file a parte. Ogni blocco `python` deve essere codice
  valido; un blocco preceduto da `<!-- test: run -->` è un programma completo, e il test lo
  esegue davvero.
- Il menu e i titoli tradotti sono in `mkdocs.yml`; la homepage usa `docs/overrides/home.html`.

## Stile del codice

- `ruff check .` per il linting e `ruff format .` per la formattazione.
- `mypy` e `mypy --strict tests` per i tipi: il progetto è `strict`, test compresi.
- Messaggi di commit in stile
  [Conventional Commits](https://www.conventionalcommits.org/it/) (es. `feat: ...`, `fix: ...`).

## Lingua

Remige è **in inglese**: il codice, i messaggi e le eccezioni, le righe di log, l'`--help` dei
comandi, le docstring, i commenti e i nomi di file, funzioni, classi e test. Remige non accetta
input in italiano: impostazioni, argomenti e valori si scrivono in inglese.

Il sito della documentazione è in italiano e in inglese, con lo stesso codice e lo stesso
output, in inglese, nelle due lingue: nelle pagine italiane si traducono solo i commenti.

Due test lo controllano: `tests/test_english.py` cerca l'italiano nel codice, e
`tests/test_docs.py` verifica che gli esempi delle due lingue coincidano.

Anche issue, etichette, template e descrizioni delle pull request sono in inglese.

## Linee guida

- Ogni nuova funzionalità arriva con i suoi test.
- Le modifiche al comportamento degli scope **devono** essere coperte da un test di
  concorrenza (vedi `tests/container/test_scope.py`): è il cuore del framework.
- Aggiorna il `CHANGELOG.md` nella sezione *Unreleased*, con il link alla issue.
- Un cambio di API si propone prima nella issue, con esempi d'uso.

## Rilasciare una nuova versione

1. Aggiorna `__version__` in `src/remige/__init__.py`: è l'unica fonte della versione.
2. Nel `CHANGELOG.md` sposta le voci in una nuova sezione `## [versione] - data`: diventa il
   testo della release su GitHub.
3. Committa, poi crea e invia il tag (deve coincidere con `__version__`, preceduto da `v`):

   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

Il workflow `.github/workflows/release.yml` rilancia i test, controlla che il tag coincida con
`__version__` e che il CHANGELOG abbia la sezione della versione, costruisce il pacchetto, lo
pubblica su PyPI e crea la release su GitHub, con il testo di quella sezione e i pacchetti
allegati. Se il tag o il CHANGELOG non tornano, si ferma prima di pubblicare.

Wheel e sdist ricevono un'attestazione di provenienza firmata con Sigstore: su PyPI dal
Trusted Publishing, su GitHub da `actions/attest-build-provenance`, che la salva nel
repository e la allega alla release come `remige-<versione>.sigstore.json`. Come verificarla è
in [SECURITY.md](https://github.com/Alessio-Siciliano/remige/blob/main/SECURITY.md).

Le note si possono vedere prima di creare il tag:

```bash
python .github/scripts/release_notes.py v0.1.0
```
