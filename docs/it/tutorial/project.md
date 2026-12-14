---
title: Creare il progetto
---

# Creare il progetto

**Alla fine di questo capitolo** hai il progetto della newsletter, con il suo database
PostgreSQL, un'API che risponde e i primi test che passano.

## `remige new`

Nella cartella dove tieni i tuoi progetti:

<!-- test: crea il progetto -->
```bash
remige new newsletter --postgres --fastapi
cd newsletter
```

- `--postgres` accende il database, con PostgreSQL: la newsletter deve ricordarsi gli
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

Il progetto si aspetta PostgreSQL sul tuo computer, con un database che si chiama
`newsletter`: è scritto in `.env`.

```text
DATABASE_URL=postgresql://postgres:postgres@localhost:5432/newsletter
```

Con Docker basta un comando per avere un server PostgreSQL che corrisponde:

```bash
docker run -d --name newsletter-db -p 5432:5432 \
    -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=newsletter postgres:17
```

Con un server PostgreSQL tuo, crea il database `newsletter` e scrivi il suo indirizzo in
`DATABASE_URL`.

## Installare e provare

```bash
python -m venv .venv
source .venv/bin/activate        # su Windows: .venv\Scripts\activate
pip install -e ".[dev]"
remige migrate                   # crea le tabelle: per ora non ce ne sono
pytest
```

`pytest` lancia i test che ha scritto `remige new`: passano senza PostgreSQL, perché ogni test
ha un database SQLite nuovo e vuoto, in una cartella temporanea (è scritto in
`tests/conftest.py`). Il database vero
serve all'applicazione quando gira.

Ora avvia l'API:

```bash
uvicorn main:api --reload
```

e apri <http://127.0.0.1:8000/>: risponde con il nome dell'applicazione e `"stato": "ok"`.
Su <http://127.0.0.1:8000/docs> FastAPI mostra l'API, che per ora ha solo quella pagina.

## Cosa hai

- Il progetto, creato da `remige new`: non hai ancora scritto una riga.
- PostgreSQL acceso, e l'applicazione collegata.
- `pytest` verde, e l'API che risponde.

Prossimo passo: [la tabella degli iscritti](database.md), con una migrazione.
