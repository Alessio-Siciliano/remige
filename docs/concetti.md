# Concetti

## Container, Application, Scope

- **`Container`** — registra le *factory* dei servizi e le risolve secondo lo scope. Contiene solo
  stato sicuro da condividere: le factory (immutabili dopo il bootstrap) e gli `app_singleton`.
- **`Application`** — possiede un `Container` ed è **istanziabile**: puoi avere più applicazioni
  isolate nello stesso processo. Apre gli scope e li rende attivi nel contesto corrente.
- **`Scope`** — rappresenta un singolo contesto di esecuzione (una richiesta, un task, un comando
  CLI). Contiene le istanze `scoped` e le chiude a fine contesto.

```python
from remige import Application

app = Application()
app.register("nome_servizio", factory, scope="scoped")
```

## I tre scope

| Scope | Durata | Dove vive l'istanza |
|---|---|---|
| `transient` | ricreata a ogni `resolve` | da nessuna parte (usa e getta) |
| `scoped` | per il contesto corrente | nello `Scope` del `contextvar` |
| `app_singleton` | per l'`Application` | nel `Container` (con lock) |

- `transient`: validator, DTO, oggetti *stateless*.
- `scoped`: connessioni DB, transazioni, *unit of work*, sessione utente.
- `app_singleton`: client HTTP, logger, cache, configurazione.

## Perché `contextvars` e non un Singleton globale

Un Singleton globale condivide lo stato tra tutte le richieste: due task asincroni o due thread
finirebbero per usare la stessa connessione, con *race condition* e *leak* tra richieste.

Remige mette lo **scope attivo** in un `ContextVar`. Alla creazione di ogni task asincrono il
contesto viene **copiato**, e i `ContextVar` sono già isolati per thread: così ogni contesto ha il
proprio scope e le proprie istanze `scoped`.

> **Punto chiave:** il `Container` è condiviso, ma lo stato `scoped` **non** vive sul Container —
> vive nello `Scope` puntato dal `contextvar`. È questa separazione a rendere l'isolamento reale.

## Ciclo di vita di uno scope

```python
with app.scope() as scope:        # 1. apre lo scope e setta il contextvar
    conn = app.resolve("db")      # 2. crea l'istanza scoped (una sola per questo scope)
    ...                           # 3. la stessa conn per tutto il contesto
# 4. all'uscita: close() delle risorse scoped + reset del contextvar
```

Scorciatoie:

```python
app.run_in_context(func, *args)              # sync
await app.run_in_context_async(coro, *args)  # async
```

## Teardown

- Le risorse `scoped` che espongono `close()` vengono chiuse a fine scope, in ordine inverso di
  creazione. Gli errori di chiusura vengono loggati (logger `remige`) ma non propagati.
- Gli `app_singleton` sopravvivono agli scope e vengono chiusi con `app.shutdown()`.
- **Chiusure asincrone** (driver async, `redis.asyncio`, ...): `app.scope_async()` e
  `await app.shutdown_async()` attendono `aclose()` (preferito) o `close()` se è una coroutine. Le
  versioni sincrone non possono attenderle: registrano un warning e lasciano la risorsa aperta.
- Con `RemigeMiddleware` entrambe le cose sono automatiche (scope async per richiesta,
  `shutdown_async()` allo spegnimento del server).
