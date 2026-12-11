# Cache

La cache tiene a portata di mano i risultati costosi (una query pesante, una chiamata a un'API
esterna) per un tempo stabilito.

```python
from remige.modules.cache import Cache


class Cambi:
    def __init__(self, cache: Cache, client: ClientCambi) -> None:
        self.cache = cache
        self.client = client

    def euro_dollaro(self) -> float:
        # chiama l'API solo se il valore manca o è scaduto, poi lo tiene 10 minuti
        return self.cache.remember("cambio:eur-usd", self.client.scarica_eur_usd, ttl=600)
```

| Chiedi | Scope | Provider |
|---|---|---|
| `Cache` | `app_singleton` | `CacheProvider` |

## I metodi

| Metodo | Cosa fa |
|---|---|
| `get(chiave, default=None)` | il valore, o `default` se manca o è scaduto |
| `set(chiave, valore, ttl=None)` | salva il valore per `ttl` secondi (`None`: la durata predefinita) |
| `has(chiave)` | se c'è un valore valido |
| `remember(chiave, funzione, ttl=None)` | il valore; se manca, chiama `funzione()`, lo salva e lo restituisce |
| `delete(chiave)` | elimina il valore; `True` se c'era |
| `clear()` | svuota tutto |

```python
cache.set("utenti:attivi", 42, ttl=60)
cache.get("utenti:attivi")              # 42, per 60 secondi
cache.has("utenti:attivi")              # True
cache.delete("utenti:attivi")
cache.get("utenti:attivi", default=0)   # 0
```

### `remember`, il metodo più utile

Il valore si calcola una volta sola, e le chiamate successive lo leggono dalla cache:

```python
def prodotti_in_evidenza(self) -> list[dict[str, Any]]:
    return self.cache.remember(
        "prodotti:evidenza",
        lambda: self.db.fetch_all("SELECT * FROM prodotti WHERE evidenza ORDER BY nome"),
        ttl=300,
    )
```

Quando i dati cambiano, elimina la chiave: il prossimo `remember` li ricalcola.

```python
@transactional(Connection)
def metti_in_evidenza(self, prodotto_id: int) -> None:
    self.db.update("prodotti", {"evidenza": True}, {"id": prodotto_id})
    self.cache.delete("prodotti:evidenza")
```

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `MemoryCache`, la cache in memoria del processo |
| `CACHE_TTL` | nessuna scadenza | la durata predefinita, in secondi |

!!! info "Una cache per processo"

    `MemoryCache` vive nel singolo processo ed è sicura tra thread. Con più worker ogni processo
    ha la sua cache: va bene per valori che possono essere un po' diversi tra processi. Per una
    cache condivisa (Redis) implementa `Cache`, come in
    [Moduli inclusi](modules.md#aggiungere-unimplementazione).

## Nei test

`MemoryCache` accetta un orologio, così un test può far "passare il tempo" senza aspettare:

```python
from remige.modules.cache import MemoryCache

adesso = [0.0]
cache = MemoryCache(clock=lambda: adesso[0])

cache.set("chiave", "valore", ttl=60)
adesso[0] = 61.0
assert cache.get("chiave") is None   # scaduta
```
