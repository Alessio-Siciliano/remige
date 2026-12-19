---
title: Creare il progetto
---

**Alla fine di questo capitolo** hai il progetto della newsletter, con il suo database,
un'API che risponde e i primi test che passano. Non c'è niente da installare oltre a Python: il
database è un file.

## `remige new`

Nella cartella dove tieni i tuoi progetti:

<!-- test: create the project -->
```bash
remige new newsletter --sqlite --fastapi
cd newsletter
```

- `--sqlite` accende il database, con SQLite: la newsletter deve ricordarsi gli
  iscritti.
- `--fastapi` aggiunge l'API: `main.py`, un'applicazione [FastAPI](https://fastapi.tiangolo.com/)
  collegata a Remige.

A cosa serve ogni file lo spiegano [Creare un progetto](../getting-started/installation.md#creare-un-progetto-remige-new)
e [Struttura del progetto](../getting-started/structure.md). Per ora ne contano tre:

| File | Cos'è |
|---|---|
| `bootstrap/app.py` | dove nasce l'applicazione, con la lista dei moduli che usa |
| `.env` | le impostazioni del tuo computer: l'indirizzo del database, la chiave segreta |
| `main.py` | l'API |

## Il database

Il database è un file nella cartella del progetto: è scritto in `.env`.

```text
DATABASE_URL=sqlite:///database.sqlite3
```

SQLite è incluso in Python: non c'è un server da installare o da avviare. Il file compare la
prima volta che lanci `remige migrate`, e `.gitignore` lo tiene fuori da git.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Preferisci PostgreSQL?</span>


Crea il progetto con `--postgres` invece di `--sqlite`, e avvia un server che corrisponda al
`.env` che scrive. Con Docker:

```bash
docker run -d --name newsletter-db -p 5432:5432 \
    -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=newsletter postgres:17
```

Il resto del tutorial non cambia: le migrazioni e il codice sono gli stessi, e Remige scrive
l'SQL giusto per ogni database.

</div>
</div>

## Installare e provare

```bash
python -m venv .venv
source .venv/bin/activate        # su Windows: .venv\Scripts\activate
pip install -e ".[dev]"
remige migrate                   # crea database.sqlite3: per ora senza tabelle
pytest
```

`pytest` lancia i test che ha scritto `remige new`. Ogni test ha un database nuovo e vuoto, in
una cartella temporanea (è scritto in `tests/conftest.py`): i test non toccano mai il tuo
`database.sqlite3`, che serve all'applicazione quando gira.

Ora avvia l'API:

```bash
uvicorn main:api --reload
```

e apri <http://127.0.0.1:8000/>: risponde con il nome dell'applicazione e `"status": "ok"`.
Su <http://127.0.0.1:8000/docs> FastAPI mostra l'API, che per ora ha solo quella pagina.

## Cosa hai

- Il progetto, creato da `remige new`: non hai ancora scritto una riga.
- Il database, un file nella cartella del progetto, e l'applicazione collegata.
- `pytest` verde, e l'API che risponde.

Prossimo passo: [la tabella degli iscritti](database.md), con una migrazione.
