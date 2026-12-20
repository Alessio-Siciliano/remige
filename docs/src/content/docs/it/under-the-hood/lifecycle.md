---
title: "Ciclo di vita"
---

Usare uno strumento è più facile quando si sa come funziona. Questa pagina mostra i tre pezzi di
Remige e cosa succede dall'avvio dell'applicazione alla fine di una richiesta.

In breve, la vita di un processo Remige ha **tre momenti**:

1. **Avvio (una volta sola)**: `Application(...)` legge `.env` ed esegue `register()` e `boot()`
   di tutti i provider, preparando il container e controllando le impostazioni prima che inizi
   qualsiasi lavoro.
2. **Ogni unità di lavoro (tante volte)**: ogni richiesta HTTP, comando CLI o job della coda apre
   il suo **scope** isolato (`with app.scope():`), risolve i servizi che gli servono e chiude le
   risorse della richiesta (come la connessione al database) appena il lavoro finisce.
3. **Spegnimento (una volta sola)**: quando il processo termina, `app.shutdown()` chiude i
   singleton dell'applicazione (come i pool di connessioni).

![L'architettura di Remige](../../../assets/images/architecture.it.svg)

## I tre pezzi

**`Application`**
:   Il punto di partenza. Possiede un `Container`, carica i `ServiceProvider`, gestisce la
    console e apre gli scope. È un oggetto normale, non un singleton globale: puoi averne più
    d'uno nello stesso processo, isolati tra loro (comodo nei test).

**`Container`**
:   Registra i servizi **per classe** e li costruisce leggendo i tipi dei costruttori
    ([autowiring](container.md#autowiring)). Contiene solo stato sicuro da condividere: le
    registrazioni, che non cambiano dopo l'avvio, e le istanze `app_singleton`.

**`Scope`**
:   Un contesto di esecuzione: una richiesta HTTP, un task, un comando. Contiene le istanze
    `scoped` (la connessione al database, l'utente corrente, ...) e le chiude quando il contesto
    finisce.

## 1. L'avvio

```python
app = Application(providers=[DatabaseProvider, ShopProvider])
```

1. Legge le impostazioni (`.env` e variabili d'ambiente) in una [`Config`](../getting-started/configuration.md).
2. Chiama `register()` di **tutti** i provider: registrano i servizi nel container, senza
   ancora crearli.
3. Chiama `boot()` di **tutti** i provider: ora ogni servizio è disponibile, e i provider
   possono usarli (aggiungere comandi, controllare le impostazioni).

Un'impostazione sbagliata si ferma qui, con un `ConfigError`. Vedi
[Service provider](providers.md).

## 2. Una richiesta

Ogni unità di lavoro gira in uno scope:

![Il ciclo di vita di uno scope](../../../assets/images/scope-lifecycle.it.svg)

```python
with app.scope():                          # 1. apre lo scope e lo rende attivo
    db = app.resolve(Connection)           # 2. crea la connessione (una per scope)
    service = app.resolve(UserService)     # 3. riceve la stessa connessione
# 4. all'uscita: close() delle risorse scoped, poi lo scope non è più attivo
```

Chi apre lo scope:

| Dove | Chi apre lo scope |
|---|---|
| richiesta HTTP | `RemigeMiddleware`, uno per richiesta ([Integrazione web](../modules/web.md)) |
| comando `remige` | la console, uno per comando ([Comandi](../modules/console.md)) |
| script, worker, test | tu, con `with app.scope():` o `async with app.scope_async():` |

Per una funzione sola ci sono le scorciatoie:

```python
app.run_in_context(function, *args)               # sincrona
await app.run_in_context_async(coroutine, *args)  # asincrona
```

### Dove non c'è un costruttore

Un endpoint a funzione o uno script non hanno un costruttore in cui chiedere i servizi:
`resolve(Type)` li prende dallo **scope attivo**.

```python
from remige import resolve


def count_users() -> int:
    return resolve(UserService).count()
```

## 3. La fine dello scope

- Le risorse `scoped` che hanno un metodo `close()` vengono chiuse, **in ordine inverso** di
  creazione. Un errore di chiusura viene scritto nel log (logger `remige`) ma non interrompe le
  altre chiusure.
- Lo scope viene chiuso anche se il codice dentro il `with` solleva un'eccezione.

### Chiusure asincrone

Le risorse dei driver asincroni (`redis.asyncio`, i driver async dei database, ...) si chiudono
con `await`. `app.scope_async()` attende `aclose()` (preferito) o `close()` se è una
coroutine. Lo scope sincrono non può attenderle: scrive un avviso e lascia la risorsa aperta,
quindi con risorse asincrone usa sempre `scope_async()`.

## 4. Lo spegnimento

Gli `app_singleton` (client HTTP, pool di connessioni, ...) sopravvivono agli scope e si chiudono
con l'applicazione:

```python
app.shutdown()               # sincrono
await app.shutdown_async()   # con risorse asincrone
```

- Con `RemigeMiddleware` lo spegnimento è automatico, quando il server si ferma.
- Gli oggetti registrati con `app.instance(...)` non vengono chiusi: li possiede chi li ha creati.

## In sintesi

| Momento | Cosa succede | Errori tipici |
|---|---|---|
| `Application(...)` | `register()` e `boot()` dei provider, controllo delle impostazioni | `ConfigError` |
| `with app.scope():` | lo scope diventa attivo nel contesto corrente | |
| `app.resolve(X)` | costruzione di `X` e delle sue dipendenze | `ServiceNotRegisteredError`, `CircularDependencyError`, `ScopeMismatchError`, `NoActiveScopeError` |
| fine dello scope | `close()` delle risorse `scoped`, in ordine inverso | scritti nel log |
| `app.shutdown()` | `close()` degli `app_singleton` | |

Gli errori sono spiegati in [Container dei servizi](container.md#gli-errori) e
[Scope e isolamento](scopes.md#gli-errori-sugli-scope).
