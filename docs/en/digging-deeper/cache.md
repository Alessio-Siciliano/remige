# Cache

The cache keeps expensive results (a heavy query, a call to an external API) close at hand for a
set amount of time.

```python
from remige.modules.cache import Cache


class ExchangeRates:
    def __init__(self, cache: Cache, client: RatesClient) -> None:
        self.cache = cache
        self.client = client

    def euro_dollar(self) -> float:
        # calls the API only if the value is missing or expired, then keeps it for 10 minutes
        return self.cache.remember("rate:eur-usd", self.client.fetch_eur_usd, ttl=600)
```

| Ask for | Scope | Provider |
|---|---|---|
| `Cache` | `app_singleton` | `CacheProvider` |

## Methods

| Method | What it does |
|---|---|
| `get(key, default=None)` | the value, or `default` if it is missing or expired |
| `set(key, value, ttl=None)` | saves the value for `ttl` seconds (`None`: the default duration) |
| `has(key)` | whether there is a valid value |
| `remember(key, function, ttl=None)` | the value; if missing, calls `function()`, saves the result and returns it |
| `delete(key)` | deletes the value; `True` if it existed |
| `clear()` | empties everything |

```python
cache.set("users:active", 42, ttl=60)
cache.get("users:active")               # 42, for 60 seconds
cache.has("users:active")               # True
cache.delete("users:active")
cache.get("users:active", default=0)    # 0
```

### `remember`, the most useful method

The value is computed only once, and subsequent calls read it from the cache:

```python
def featured_products(self) -> list[dict[str, Any]]:
    return self.cache.remember(
        "products:featured",
        lambda: self.db.fetch_all("SELECT * FROM products WHERE featured ORDER BY name"),
        ttl=300,
    )
```

When the data changes, delete the key: the next `remember` recomputes it.

```python
@transactional(Connection)
def feature(self, product_id: int) -> None:
    self.db.update("products", {"featured": True}, {"id": product_id})
    self.cache.delete("products:featured")
```

## Settings

| Setting | Default | What it does |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `MemoryCache`, the process's in-memory cache |
| `CACHE_TTL` | no expiry | the default duration, in seconds |

!!! info "One cache per process"

    `MemoryCache` lives in a single process and is thread-safe. With several workers each
    process has its own cache: that is fine for values that may differ slightly between
    processes. For a shared cache (Redis) implement `Cache`, as in
    [Included modules](modules.md#adding-an-implementation).

## In tests

`MemoryCache` accepts a clock, so a test can make "time pass" without waiting:

```python
from remige.modules.cache import MemoryCache

now = [0.0]
cache = MemoryCache(clock=lambda: now[0])

cache.set("key", "value", ttl=60)
now[0] = 61.0
assert cache.get("key") is None   # expired
```
