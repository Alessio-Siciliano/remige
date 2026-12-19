---
title: Spedire da un worker
---

**Alla fine di questo capitolo** l'API risponde subito, e le email di conferma partono da un
processo separato, il **worker**. Non cambia una riga di codice: solo le impostazioni.

## Perché

Con la coda `sync` del capitolo 5 l'email parte dentro la richiesta: chi si iscrive aspetta
il server di posta. Un server vero ci mette da qualche centinaio di millisecondi a qualche
secondo, e quando non risponde la richiesta aspetta il timeout e l'email va persa.

Con una coda vera la richiesta scrive una riga in una tabella e risponde. Il worker legge la
tabella e spedisce, un'email alla volta. Se il server è giù, riprova più tardi.

## Le tabelle della coda

La coda vive nel database, in due tabelle. `remige queue:table` scrive la loro migrazione:

```text
$ remige queue:table
Created: database/migrations/2026_12_14_100000_create_jobs_table.py
Next: remige migrate
```

Il file è pronto, non c'è niente da aggiungere:

<!-- test: file database/migrations/2026_12_14_100000_create_jobs_table.py -->
```python title="database/migrations/2026_12_14_100000_create_jobs_table.py"
"""Migration: the queue tables (remige queue:table)."""

from remige.modules.database import Connection, Migration


class CreateJobsTable(Migration):
    def up(self, db: Connection) -> None:
        # i job in attesa: QUEUE_DRIVER=database, eseguiti da `remige queue:work`
        with self.schema.create("jobs") as table:
            table.big_increments("id")
            table.string("queue").index()
            table.long_text("payload")
            table.integer("attempts").default(0)
            table.big_integer("reserved_at").nullable()
            table.big_integer("available_at")
            table.big_integer("created_at")

        # i job falliti dopo l'ultimo tentativo: `remige queue:failed`, `queue:retry`
        with self.schema.create("failed_jobs") as table:
            table.big_increments("id")
            table.string("queue")
            table.long_text("payload")
            table.long_text("exception")
            table.big_integer("failed_at")

    def down(self, db: Connection) -> None:
        with self.schema.table("failed_jobs") as table:
            table.drop_if_exists()
        with self.schema.table("jobs") as table:
            table.drop_if_exists()
```

- `jobs` tiene i job in attesa: qui, uno per email. `payload` è l'email, salvata in JSON.
- `failed_jobs` tiene quelli falliti a ogni tentativo, per guardarli e riprovarli.

```text
$ remige migrate
Migrated: 2026_12_14_100000_create_jobs_table
```

## L'impostazione

Una riga in `.env`:

```text title=".env"
QUEUE_DRIVER=database
```

Da qui in poi `mailer.queue(...)`, la riga del capitolo 5, scrive una riga in `jobs` e torna.

## Due processi

L'API e il worker sono due comandi separati. In un terminale, come sempre:

```bash
uvicorn main:api --reload
```

In un secondo terminale, il worker:

```bash
remige queue:work
```

Iscriviti con il `curl` del capitolo 4. L'API risponde subito, e l'email compare nel terminale
del **worker**, non più in quello dell'API:

```text
2026-12-14 13:26:40,012 INFO     remige.queue: Worker started on the queues: default. Ctrl+C to stop it.
2026-12-14 13:26:48,293 DEBUG    remige.queue: Job SendMail "Confirm your subscription": running
2026-12-14 13:26:48,301 INFO     Newsletter: Email (not sent, MAIL_DRIVER=log)
  From:       Newsletter <newsletter@example.com>
  To:         ada@example.com
  Subject:    Confirm your subscription
  ...
2026-12-14 13:26:48,301 INFO     remige.queue: Job SendMail "Confirm your subscription": done in 8 ms
```

Le righe `DEBUG`, una quando il job parte e una quando è fatto, compaiono sul tuo computer; in
produzione il log parte da `INFO`, e restano solo l'email e i problemi.

Prova a fermare il worker con `Ctrl+C` e a iscriverti di nuovo: l'API risponde lo stesso, e
l'email aspetta in `jobs`. Quando riavvii il worker, parte.

## Quando qualcosa va storto

Il worker non si ferma mai per colpa di un'email. Se la spedizione fallisce, l'email viene
riprovata fino a tre volte, dopo 1, 5 e 15 minuti. Dopo l'ultimo tentativo finisce in
`failed_jobs`:

| Comando | Cosa fa |
|---|---|
| `remige queue:failed` | elenca le email fallite, con l'errore |
| `remige queue:retry all` | le rimette in coda, quando il problema è risolto |

Un errore che si ripeterebbe ogni volta, come un indirizzo che non esiste, non viene
riprovato: va subito in `failed_jobs`. Vedi [In coda](../digging-deeper/mail.md#in-coda-queue).

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Un worker solo con SQLite</span>


SQLite scrive una cosa alla volta: un worker è il numero giusto. Con PostgreSQL puoi
avviarne quanti ne servono, e ogni email va a uno solo di loro. Vedi
[Il worker](../digging-deeper/queues.md#5-il-worker-queuework).

</div>
</div>

## E i test?

Non cambiano. `tests/conftest.py` tiene `QUEUE_DRIVER=sync`, quindi i test non hanno bisogno di
un worker. Anche con `sync` l'email passa da JSON e ritorno come nella coda vera: un'email che
non si potesse mettere in coda farebbe fallire i test del capitolo 5, non il worker in
produzione.

## Cosa hai

| File | Cosa fa |
|---|---|
| `database/migrations/..._create_jobs_table.py` | le tabelle `jobs` e `failed_jobs` |
| `.env` | `QUEUE_DRIVER=database` |

L'API, il worker, e lo stesso codice di prima. Come tenere acceso il worker in produzione lo
spiega il capitolo sul deploy, e [Il worker in produzione](../digging-deeper/queues.md#8-il-worker-in-produzione).

Prossimo passo: [un evento quando qualcuno conferma](events.md), e chi ci reagisce.
