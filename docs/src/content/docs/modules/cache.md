---
title: "Cache"
---

The cache keeps expensive results (a heavy query, a call to an external API) aside for a set
amount of time: the first request computes them, the following ones read them ready-made.

```python title="app/services/exchange_rates.py"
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

## Enabling it

The cache is **off** until you add `CacheProvider` to the application's providers. Many
applications don't need one, and a cache turned on for no reason is just one more place where
data can be stale. In a project created with `remige new` the list is `ENABLED_PROVIDERS`, in
`bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, CacheProvider

ENABLED_PROVIDERS = [
    CacheProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `CacheProvider` you can ask for `Cache` in constructors and you get the `cache:table`,
`cache:clear` and `cache:prune` commands. Without it, a service asking for `Cache` stops with a
message saying to add `CacheProvider` (and in which file), the `CACHE_*` settings aren't read and
the `cache` check of [Health](health.md) isn't there.

### `Cache`, `MemoryCache` and `DatabaseCache`

| Name | What it is | Who uses it |
|---|---|---|
| `Cache` | what your code asks for: the methods (`get`, `set`, `remember`, ...) | your services, in the constructor (or `app.resolve(Cache)`) |
| `MemoryCache` | values in the process's RAM | `CACHE_DRIVER=memory` (default), unit tests |
| `DatabaseCache` | values in the `CACHE_TABLE` table | `CACHE_DRIVER=database` |

Your code asks for `Cache`; `.env` decides where the values live (`CACHE_DRIVER`). Switching
from memory to the database (or back) changes one line of `.env`, not the code — the same idea
as `Mailer` and `MAIL_DRIVER` (see [Service container](../under-the-hood/container.md)).

This page explains, in order: where the cache lives, how to configure it, every method (including
the ones that read many keys at once), what can be stored, the atomic operations and the locks
for when there are many processes, the async version, the database table and the commands.

## A complete example

In a project created with `remige new`, put the dataclass you want to cache in an importable
module under `app/` (see [why below](#values-always-json)) and resolve `Cache` from your
application:

```python title="app/models.py"
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class Product:
    name: str
    price: Decimal
```

<!-- test: run and compare -->
```python title="script.py"
from dataclasses import dataclass
from decimal import Decimal

from remige import Application, CacheProvider
from remige.modules.cache import Cache


# in a project: from app.models import Product (and from bootstrap.app import app)
@dataclass
class Product:
    name: str
    price: Decimal


app = Application(providers=[CacheProvider])
cache = app.resolve(Cache)  # the cache configured in .env (in a service: ask for Cache in __init__)

# save and read
cache.set("product:1", Product("pen", Decimal("1.20")), ttl=600)
print(cache.get("product:1"))
print(cache.get("product:99", "none"))

# many keys at once
cache.set_many({"product:2": Product("notebook", Decimal("3.50")), "product:3": None})
print(cache.many(["product:2", "product:3", "product:4"]))


# compute only once
def order_total() -> int:
    print("  (heavy query...)")
    return 1280


print(cache.remember("orders:total", order_total, ttl=60))
print(cache.remember("orders:total", order_total, ttl=60))

# only the first add succeeds
print(cache.add("email:welcome:42", "sent", ttl=86400))
print(cache.add("email:welcome:42", "sent", ttl=86400))

# counters
cache.increment("visits:home")
cache.increment("visits:home")
print(cache.increment("visits:home", 10))

# a lock
with cache.lock("report:monthly", seconds=60):
    print("building the report: nobody else is doing it")
```

```text
Product(name='pen', price=Decimal('1.20'))
none
{'product:2': Product(name='notebook', price=Decimal('3.50')), 'product:3': None, 'product:4': None}
  (heavy query...)
1280
1280
True
False
12
building the report: nobody else is doing it
```

Note the second call to `remember`: the "heavy query" does not run again, the value comes from
the cache. With `CACHE_DRIVER=database`, the rows are in the `cache` table (see
[The database table](#the-database-table)):

```bash
psql "$DATABASE_URL" -c 'SELECT key, expires_at FROM cache;'
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">`MemoryCache()` by hand</span>


Only construct `MemoryCache()` directly in a unit test (see [In tests](#in-tests)) or in a
standalone script without an `Application`. In a project, `MemoryCache()` creates a separate
in-RAM cache that ignores `.env` and disappears when the script ends: always ask the container
for `Cache`.

</div>
</div>

## Where the cache lives

Remige has two drivers, chosen with `CACHE_DRIVER`. You use them the same way: only **where** the
values are stored changes.

| | `memory` (default) | `database` |
|---|---|---|
| Where the values are | in the process's RAM | in a database table (`CACHE_TABLE`) |
| Who sees them | only that process | every process and every pod |
| After a restart | gone | still there (until they expire) |
| Speed of a read | nanoseconds | one query: about 1 ms with a nearby database |
| What to prepare | nothing | the table: `remige cache:table` and `remige migrate` |
| Best for | development, tests, a single process | production with several processes or pods |

### Why several pods need the database

On Kubernetes (GKE, but it holds everywhere) the application runs in several pods, and each pod
can have several processes (`uvicorn --workers 4`). With `memory` **each process has its own
cache**:

<!-- test: translated -->
```text
request 1 ──► pod A ──► A's cache: "rate" = 1.08
request 2 ──► pod B ──► B's cache: empty, recomputes  → maybe 1.09
request 3 ──► pod A ──► A's cache: 1.08
```

Two identical requests can get different answers, and deleting a key (`cache.delete("rate")`)
deletes it only in the process that runs that line. With `database` everyone reads and writes the
same table:

<!-- test: translated -->
```text
request 1 ──► pod A ──┐
request 2 ──► pod B ──┼──► "cache" table in the database: "rate" = 1.08
request 3 ──► pod A ──┘
```

The same value for everyone, a `delete` applies everywhere, and the atomic operations (`add`,
`increment`, locks) work **across** pods, not only inside one process.

This example starts two "pods" (two `Application`s on the same SQLite database) and shows that
they see each other:

<!-- test: run -->
```python title="two_pods.py"
from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache

# the pods share APP_KEY: each one reads what the others signed
settings = {
    "DATABASE_URL": "sqlite:///app.sqlite3",
    "CACHE_DRIVER": "database",
    "APP_KEY": "a-key-only-for-tests-at-least-32-characters-long",
}


def start_pod() -> Application:
    return Application(providers=[DatabaseProvider, CacheProvider], config=Config(settings))


pod_a, pod_b = start_pod(), start_pod()  # two processes, the same database
pod_a.console.run(["cache:table"])  # like: remige cache:table
pod_a.console.run(["migrate"])  # like: remige migrate

cache_a, cache_b = pod_a.resolve(Cache), pod_b.resolve(Cache)

# what one pod writes, the other reads
cache_a.set("rate:eur-usd", 1.08, ttl=600)
assert cache_b.get("rate:eur-usd") == 1.08

# add: only one pod succeeds
assert cache_a.add("job:7", "pod-a", ttl=60) is True
assert cache_b.add("job:7", "pod-b", ttl=60) is False
assert cache_b.get("job:7") == "pod-a"

# increment: the counts of every pod add up
cache_a.increment("visits")
cache_b.increment("visits")
assert cache_a.get("visits") == 2

# a lock taken by one pod is closed for the other too
with cache_a.lock("report:monthly"):
    assert cache_b.lock("report:monthly").acquire(wait=0) is False
assert cache_b.lock("report:monthly").acquire(wait=0) is True
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Which one to choose</span>


- In development and tests: `memory`, nothing to set up.
- In production with **a single process**: `memory` is fine.
- In production with **several processes or pods**: `database`, unless slightly different
  values between processes don't bother you (e.g. a page that can be a few minutes old) and
  you don't use `add`, `increment` or locks.

</div>
</div>

## Configuration

| Setting | Default | What it does |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `memory` (in the process) or `database` (in a shared table) |
| `CACHE_TTL` | no expiry | the default duration, in seconds, when `set` gives no `ttl` |
| `CACHE_TABLE` | `cache` | the table name for `CACHE_DRIVER=database` |
| `APP_KEY` | none | required with `database`: it [signs the values](#the-values-are-signed-app_key); every process needs the same one |

### With the database, step by step

`CACHE_DRIVER=database` uses the `DATABASE_URL` database, so it also needs `DatabaseProvider`
in the list, besides `CacheProvider`: without it, `Application(...)` stops right away and tells you.

1. In `.env`:

    ```dotenv
    CACHE_DRIVER=database
    CACHE_TTL=3600        # optional: one hour, for set calls without a ttl
    CACHE_TABLE=cache     # optional: the table name
    ```

2. Create the table's migration and run it:

    ```console
    $ remige cache:table
    Created: database/migrations/2026_12_12_090000_create_cache_table.py
    Next: remige migrate
    $ remige migrate
    Migrated: 2026_12_12_090000_create_cache_table
    ```

3. Clean up expired keys every hour, with the [scheduler](scheduling.md):

    ```python
    schedule.command("cache:prune").hourly()
    ```

### Changing the table name: `CACHE_TABLE`

The table name is chosen with `CACHE_TABLE`, and it matters at two moments:

- **when you create the migration**: `remige cache:table` writes into the migration the name it
  finds in `CACHE_TABLE` at that moment;
- **while the application runs**: the cache reads and writes the `CACHE_TABLE` table.

So set it **before** `remige cache:table`:

```console
$ CACHE_TABLE=app_cache remige cache:table
$ remige migrate
```

and keep the same value in the application's `.env` (`CACHE_TABLE=app_cache`). Useful when
`cache` is already the name of one of your tables, or when several applications share the same
database (each with its own table: `shop_cache`, `blog_cache`).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Changing it later</span>


If the table already exists and you change `CACHE_TABLE`, the application looks for the new
table, which isn't there: every operation raises `CacheError` ("Does the table exist? Create
it with: remige cache:table"). Run `remige cache:table` and `remige migrate` again to create
it; you can drop the old one with a migration of your own. The values don't move over, but
it's a cache: they get recomputed.

</div>
</div>

The migration is customised like the others: copy the stub to `stubs/cache.table.stub` (the
`STUBS_PATH` folder) and edit it, e.g. to add an index.

## Reading and writing

| Function | Async | What it does |
|---|---|---|
| `MemoryCache(default_ttl=None, clock=time.monotonic)` | — | the cache in this process's memory (`CACHE_DRIVER=memory`); `clock` replaces the time in tests |
| `DatabaseCache(database, table="cache", default_ttl=None, clock=time.time)` | — | the cache in a database table, shared by every process and pod (`CACHE_DRIVER=database`) |
| `get(key, default=None)` | `get_async` | the value, or `default` if it is missing or expired |
| `many(keys, default=None)` | `many_async` | the values of several keys at once: `{key: value}` |
| `has(key)` | `has_async` | `True` if there is a value that hasn't expired |
| `set(key, value, ttl=None)` | `set_async` | saves the value (replacing the old one, if any) |
| `set_many({key: value}, ttl=None)` | `set_many_async` | saves several values at once, with the same duration |
| `delete(key)` | `delete_async` | deletes the value; `True` if it was there |
| `clear()` | — | empties the whole cache |
| `remember(key, factory, ttl=None, *, lock=False)` | `remember_async` | the value; if missing, computes it with `factory()` and saves it. `remember_async` wants an `async` `factory` |
| `add(key, value, ttl=None)` | `add_async` | saves only if the key isn't there; `True` if it saved |
| `increment(key, by=1, ttl=None)` | `increment_async` | adds `by` to the number and returns the result |
| `decrement(key, by=1, ttl=None)` | `decrement_async` | like `increment`, backwards |
| `lock(name, seconds=10, wait=10)` | `lock_async` | a shared lock: one process at a time. `with cache.lock(...)`, or `async with cache.lock_async(...)` |
| `Lock.acquire(wait=None)` | `Lock.acquire_async` | takes the lock without `with`, waiting at most `wait` seconds; `True` if it took it. The async one doesn't block the event loop while it waits |
| `Lock.release()` | `Lock.release_async` | releases the lock; `False` if it had already expired |
| `prune()` | — | deletes the expired keys and says how many (`remige cache:prune`) |

```python
cache.set("users:active", 42, ttl=60)
cache.get("users:active")              # 42, for 60 seconds
cache.has("users:active")              # True
cache.delete("users:active")           # True
cache.get("users:active", default=0)   # 0
```

`get`, `many` and `has` **never write**: an expired key behaves like a key that isn't there, but
it isn't deleted during the read (`remige cache:prune` takes care of that). So a read stays a
read, in the database too.

### The duration: `ttl`

`ttl` says how long the value is valid, from the moment you save it:

```python
from datetime import timedelta

cache.set("a", 1, ttl=30)                     # 30 seconds
cache.set("b", 1, ttl=1.5)                    # a second and a half
cache.set("c", 1, ttl=timedelta(hours=2))     # two hours
cache.set("d", 1)                             # ttl=None: the CACHE_TTL duration
```

With `ttl=None` `CACHE_TTL` applies; if `CACHE_TTL` is empty too, the value **never expires**
(it stays until you delete it, or until `cache:clear`). Once expired the value disappears from
`get`.

### Keys

A key is a non-empty string of **at most 255 characters**. Build them like a path, from the
general to the specific, separated by `:`:

```python
cache.set(f"user:{user_id}:profile", profile)
cache.set(f"products:category:{category}:page:{page}", products)
```

That way they read well in the table and different parts of the application don't clash. Keys
starting with `remige:lock:` are [locks](#locks): you can read them (`has`), but `set`, `add`,
`increment` and `delete` refuse them, because a `delete` would release someone else's lock. Use
`cache.lock(...)`.

### `remember`, the most useful method

The value is computed only once, and the following calls read it from the cache:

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

`remember` always returns the value **as `get` will read it** (a copy that went through JSON, see
[Values](#values-always-json)): the first call and the following ones give the same result.

#### `remember(..., lock=True)`: computing once even with many processes

A popular value expires; at the same instant 50 requests arrive on 5 pods. Without precautions all
50 find the key empty and launch the heavy query together: the database receives 50 identical
queries right when it is under load. With `lock=True`:

```python
report = self.cache.remember("report:sales", self.build_report, ttl=600, lock=True)
```

1. whoever finds the key empty tries to take a lock (`remember:report:sales`);
2. **only one** succeeds and computes the value; the others wait;
3. when it's done it saves the value and releases the lock; the others find it ready.

Waiting lasts at most 10 seconds: if the computation takes longer, the waiters stop waiting and
compute it themselves (one extra query is better than a stuck request). Use it for slow, popular
computations; fast ones don't need it.

## Reading many keys at once: `many` and `set_many`

Picture a page with 30 products, each with its current price in the cache. The naive way:

```python
prices = {id: cache.get(f"price:{id}") for id in ids}   # 30 gets: 30 database queries
```

With `CACHE_DRIVER=database` every `get` is a trip to the database and back (a *round trip*):
about 1 ms each, so 30 ms of waiting alone. `many` asks for all the keys **at once**:

```python
keys = [f"price:{id}" for id in ids]
prices = cache.many(keys)     # 1 query
```

and returns a dictionary with **every** key asked for, in the same order:

```python
cache.set_many({"price:1": 9.90, "price:2": 4.50})

cache.many(["price:2", "price:7", "price:1"])
# {"price:2": 4.50, "price:7": None, "price:1": 9.90}

cache.many(["price:7"], default=0)
# {"price:7": 0}
```

- missing (or expired) keys are there anyway, with the `default` value (`None` if you don't give
  one): no need to check with `in`;
- a repeated key appears only once;
- `many([])` returns `{}` without touching the database.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">`None` values and missing keys</span>


If you also store `None` as a value, with `default=None` you can't tell "it's there, and it's
`None`" from "it isn't there". Pass a default you never store:

```python
MISSING = object()
found = cache.many(keys, default=MISSING)
to_compute = [key for key, value in found.items() if value is MISSING]
```

</div>
</div>

### The full pattern: read everything, compute only what's missing

```python
def prices(self, ids: list[int]) -> dict[int, float]:
    keys = {id: f"price:{id}" for id in ids}
    found = self.cache.many(keys.values())                       # 1 query to read

    missing = [id for id, key in keys.items() if found[key] is None]
    if missing:
        fresh = self.price_list.prices(missing)                  # 1 query to the price list
        self.cache.set_many({keys[id]: fresh[id] for id in missing}, ttl=300)  # 1 to write
        found.update({keys[id]: fresh[id] for id in missing})

    return {id: found[key] for id, key in keys.items()}
```

With 30 products: 3 queries at most, instead of 30 reads plus 30 writes.

### What happens in the database

`many` runs a single `SELECT` with every key:

```sql
SELECT "key", "value" FROM "cache"
WHERE "key" IN ('price:2', 'price:7', 'price:1')
  AND ("expires_at" IS NULL OR "expires_at" > 1797066000000)   -- only the ones not expired
```

`"key"` is the primary key, so the database finds every row through the index, without reading
the whole table. With more than 500 keys `many` splits the request into queries of 500 (the limit
avoids huge queries); the result is the same. `set_many` does the same for writing: a single
`INSERT` with every row, replacing the ones already there.

With `CACHE_DRIVER=memory` `many` and `set_many` work the same way (and are instant anyway): the
code doesn't change when you switch driver.

## Values: always JSON

The cache stores values as **JSON text**, with both drivers: the database can only hold text, and
the in-memory cache behaves the same way so there are no surprises when you go to production.
You can store:

| Type | Example |
|---|---|
| strings, numbers, `True`/`False`, `None` | `"hello"`, `42`, `9.90` |
| lists and dicts (with string keys) | `[1, 2]`, `{"name": "Anna"}` |
| tuples | `(1, "a")` |
| dates and times | `date`, `datetime`, `time`, `timedelta` |
| `Decimal`, `UUID`, `bytes` | `Decimal("9.99")` |
| enums | `Status.ACTIVE` |
| dataclasses (from a module, e.g. `app/`) | `Product("pen", Decimal("1.20"))` |

and anything they contain, nested as deep as you like. It's the same encoding as
[queued jobs](queues.md#3-what-can-go-in-a-job): no `pickle`, so reading the cache can never run
code.

You **cannot** store: arbitrary objects (a connection, an HTTP client, an open file), `set`s,
dicts with non-string keys (`{1: "one"}`). The error comes right away, in `set`, with the exact
spot:

```text
CacheValueError: The cache can't store cache['client']: a value of type Client. Store data
(texts, numbers, dates, lists, dicts, dataclasses), not connections, clients or files.
```

With `CACHE_DRIVER=database` a dataclass or an enum must live in an importable module
(`app/...`), not in `__main__` nor inside a function: another process must be able to rebuild
it. The in-memory cache, which stays in the process, accepts them.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`CacheValueError`: defined in the running script (`__main__`)</span>


If a dataclass (such as `Product`) is defined directly inside the script you run (`python
script.py`) and `CACHE_DRIVER=database` is active, `cache.set` stops with:

```text
CacheValueError: The cache can't store the value of 'product:1': cache['product:1']: Product is
defined in the running script (__main__): another process (the worker, another pod) couldn't
import it. Move it to a module, e.g. app/.
```

Move the class into a module of the project (for example `app/models.py`) and import it with
`from app.models import Product`. `MemoryCache` accepts classes from `__main__` because they
never leave the process, so this error only appears when you switch to `CACHE_DRIVER=database`.

</div>
</div>

### You always read copies

Every `get` rebuilds the value from JSON: you get **a copy**. Changing it doesn't change the
cache:

```python
cache.set("cart", ["pen"])
cart = cache.get("cart")
cart.append("notebook")             # changes only your copy
cache.get("cart")                   # ["pen"]
cache.set("cart", cart)             # to save it, save it again
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">It was different before 0.1.0a6</span>


Up to 0.1.0a5 `MemoryCache` kept objects as they were: `get` returned the very object that was
saved, and anything could go in the cache. Now the rules above apply, the same for every
driver.

</div>
</div>

## Atomic operations: `add` and `increment`

With several processes, "read then write" isn't safe. Two pods counting visits like this:

```python
visits = cache.get("visits", 0)
cache.set("visits", visits + 1)          # wrong with several processes
```

can both read `41` at the same instant and both write `42`: a visit lost. That's what the
**atomic** operations are for: reading and writing happen in a single step, and if two processes
do it together the result is still right. In the database each one is a single SQL statement; in
memory it is protected by a lock between threads.

### `add`: only if it isn't there yet

`add` saves the value **only if the key doesn't exist** (or has expired) and tells you whether it
saved it. If 10 pods call `add` on the same key at the same instant, **only one** gets `True`.

```python
def send_welcome(self, user: User) -> None:
    # even if the event arrives twice, or on two pods, the email goes out once
    if not self.cache.add(f"email:welcome:{user.id}", "sent", ttl=86400):
        return
    self.mailer.send(user.email, "Welcome!")
```

Other uses: not accepting the same form twice (`add(f"form:{token}", True, ttl=600)`), starting a
task once a day.

### `increment` and `decrement`: counters

`increment` adds an integer to the stored number and returns the result. If the key isn't there
(or has expired), it starts from 0:

```python
cache.increment("visits")          # 1
cache.increment("visits")          # 2
cache.increment("visits", 10)      # 12
cache.decrement("visits", 2)       # 10
cache.decrement("seats:free")      # -1: decrement starts from 0 too
```

The `ttl` applies **only when the key is created**: later increments don't move the expiry. That's
what you need to limit attempts within a time window:

```python
def check_login(self, ip: str) -> None:
    # at most 5 attempts every 15 minutes per address
    attempts = self.cache.increment(f"login:attempts:{ip}", ttl=900)
    if attempts > 5:
        raise TooManyAttempts("Try again in a few minutes.")
```

The first attempt creates the key with 15 minutes to live; from the second on the counter goes up
but the expiry stays the same: 15 minutes after the first attempt the key disappears and it starts
again from 1.

Use `increment` on keys created by `increment` or saved with an integer (`set("n", 41)`). On
anything else (a string, even `"41"`, a decimal number, `True`) every driver raises the same
`TypeError`, and the value stays as it is:

```python
cache.set("name", "Anna")
cache.increment("name")  # TypeError: increment(): the key 'name' doesn't hold an integer.
cache.get("name")        # "Anna"
```

With `CACHE_DRIVER=database` the check is in the same SQL statement as the sum: `increment`
stays atomic.

A counter is a **64-bit integer**, the `BIGINT` of the databases: from −9223372036854775808 to
9223372036854775807. Going past it raises `OverflowError` with every driver (SQLite would
otherwise turn the number into a decimal, PostgreSQL would stop with its own error), and the
value stays as it is:

```python
cache.set("big", 2**63 - 1)
cache.increment("big")  # OverflowError: increment(): the key 'big' would go past the range of a 64-bit integer (...).
```

## Locks

A lock makes sure that a piece of code runs in **only one process at a time**, across every pod:

```python title="app/services/report.py"
from remige.modules.cache import Cache, LockTimeout


class Report:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    def build_monthly(self) -> None:
        with self.cache.lock("report:monthly", seconds=120):
            ...  # one process at a time in here
```

| Parameter | Default | What it means |
|---|---|---|
| `name` | | the lock's name: the same name is the same lock, everywhere |
| `seconds` | `10` | after how many seconds it opens **by itself**, if its holder doesn't release it |
| `wait` | `10` | how many seconds to wait for it to be free; then `LockTimeout` |

With `with`: if the lock is free it takes it; if it's taken it waits (retrying every tenth of a
second) for up to `wait` seconds, then raises `LockTimeout`. At the end of the block it releases
it, even if the code raises an exception.

```python
try:
    with self.cache.lock("import:customers", seconds=300, wait=0):
        self.run_import()
except LockTimeout:
    print("An import is already running.")   # wait=0: doesn't wait, tries once
```

### `seconds`: why the lock expires

If a pod shuts down while holding the lock (a deploy, a crash) it never releases it. That's why
every lock **expires by itself** after `seconds` seconds: then someone else can take it. Choose
`seconds` **longer** than the work inside the block takes: if the work lasts longer, the lock
opens while it's still running and a second process can get in. `seconds` is a number above 0:
`0`, a negative number or `nan` (two holders at once, or a lock that never expires) raise
`ValueError`.

The expiry is computed with the **clock of the server** that takes the lock, and checked with the
clock of the one that wants it. So the servers need the time in sync: NTP, already on in almost
every machine, virtual machine and Kubernetes cluster, keeps them within a few milliseconds.
Without it, two clocks a few seconds apart open the lock that much earlier for one of them:
leave a few seconds of margin in `seconds`.

### Without `with`: `acquire` and `release`

```python
lock = self.cache.lock("sync", seconds=60)
if lock.acquire(wait=0):       # True if it took it
    try:
        self.sync()
    finally:
        lock.release()
else:
    print("Sync already running.")
```

- `acquire(wait=None)` waits up to `wait` seconds (`None`: the lock's own) and tells you whether
  it took it;
- `release()` releases it **only if it's still yours**: if in the meantime it expired and another
  process took it, it leaves it alone and returns `False`;
- every `acquire` has a new code, so a `Lock` kept in a variable and taken again never releases
  the lock someone else took in between. A `Lock` that already holds it refuses another
  `acquire` (`RuntimeError`): release it first.

### How it works

A lock is a cache key, `remige:lock:<name>`, holding a random code of whoever took it. Taking it
is an `add` with `ttl=seconds` (so only one succeeds); releasing it deletes the key only if it
still holds that code. That's why it works across pods with `CACHE_DRIVER=database`, while with
`memory` it only holds inside the process.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Scheduler locks</span>


Scheduled tasks don't need a lock of your own: the
[scheduler](scheduling.md#5-never-twice-at-once-without_overlapping)'s
`without_overlapping()` already uses the `scheduled_tasks` table.

</div>
</div>

## Async

In `async def` endpoints use the `_async` versions: with `CACHE_DRIVER=database` they use the
[async connection](../database/getting-started.md#async-connections), so while the database
answers the process serves other requests.

| Regular | Async |
|---|---|
| `get`, `many`, `has` | `get_async`, `many_async`, `has_async` |
| `set`, `set_many`, `delete` | `set_async`, `set_many_async`, `delete_async` |
| `add`, `increment`, `decrement` | `add_async`, `increment_async`, `decrement_async` |
| `remember` | `remember_async` (the function is `async`) |
| `with cache.lock(...)` | `async with cache.lock_async(...)` |

```python title="app/services/products.py"
from typing import Annotated, Any

from fastapi import Depends, FastAPI

from remige import resolve
from remige.modules.cache import Cache


class Products:
    def __init__(self, cache: Cache, catalog: Catalog) -> None:
        self.cache = cache
        self.catalog = catalog

    async def find(self, id: int) -> dict[str, Any]:
        async def load() -> dict[str, Any]:
            return await self.catalog.find(id)  # the query, only if missing from the cache

        return await self.cache.remember_async(f"product:{id}", load, ttl=300)

    async def rebuild_price_list(self) -> None:
        async with self.cache.lock_async("price-list", seconds=60):
            ...  # one process at a time, without blocking other endpoints while waiting


api = FastAPI()
ProductsDep = Annotated[Products, Depends(lambda: resolve(Products))]


@api.get("/products/{id}")
async def product(id: int, products: ProductsDep) -> dict[str, Any]:
    return await products.find(id)
```

With `memory` the async versions exist too (the code doesn't change between drivers) and don't
wait for anything. `clear` and `prune` have no async version: they're used from the commands.

## The database table

`remige cache:table` creates this table (named after `CACHE_TABLE`):

| Column | Type | What it holds |
|---|---|---|
| `key` | string (255), **primary key** | the key |
| `value` | text | the value, as JSON: [signed](#the-values-are-signed-app_key), integers as they are |
| `expires_at` | big integer, nullable | when it expires, in milliseconds since 1970 (`NULL`: never) |

After a few `set` calls:

```text
 key                 | value                                                                         | expires_at
---------------------+-------------------------------------------------------------------------------+---------------
 rate:eur-usd        | v1.ObtpBe4OSPf9a80RtcwTvk3g_PE6gQpbSwfvIDRL65c.1.08                           | 1797066600000
 user:42:profile     | v1.C0QKmwNgoBYHbKsC7ZCsQPbulL_eZiSKdTBfFyPbMVU.{"name":"Anna","city":"Turin"} | 1797069600000
 visits              | 12                                                                            | NULL
 remige:lock:report  | v1.wILU6Wwltho8r_0yWcHM20iNScQo2lb__n-nZTCJ0Ps."9f1c2e7a4b8d"                 | 1797066060000
```

`expires_at` is in **milliseconds** since 1970 (not seconds: `to_timestamp(expires_at)` would
give the year 58933). To read it as a date and time in SQL, divide by `1000`:
`to_timestamp(expires_at / 1000.0)` on PostgreSQL, or
`datetime(expires_at / 1000, 'unixepoch')` on SQLite.

### The values are signed: `APP_KEY`

Your code trusts what it reads from the cache: a price, a profile, the result of a check.
Whoever can write into the table (a database account shared with another program, an SQL
injection somewhere else) could put a value of their choice there. So the cache **signs** every
value with `APP_KEY`, like the [queue signs its jobs](queues.md#the-jobs-are-signed-app_key):
`v1.`, the signature, then the JSON. The signature is computed from the value and from the key:
without the key nobody can compute it, and changing the value makes it wrong.

- A value **not signed** by your application, or changed afterwards, **counts as missing**:
  `get` returns the default, `remember` computes it again, `set` replaces it. Only `add` still
  sees the row until it expires (the database decides it, in a single statement): `set` or
  `delete` it.
- **Integers** are saved as they are (`visits` above): `increment` adds in the database, in a
  single statement, and couldn't do it on a signed text. So a counter isn't protected: whoever
  can write into the table can change it.
- **`APP_KEY` is required** with `CACHE_DRIVER=database` (`remige new` already wrote it in
  `.env`): without it the application stops at startup. Every process and pod needs the
  **same** one, or each would count the values of the others as missing.
- **Changing the key** with [`remige key:generate --rotate`](security.md#6-changing-the-key)
  keeps the values: the old key, in `APP_PREVIOUS_KEYS`, still reads them. With `--force` the
  values signed with the old key count as missing, and are computed again.

<div class="callout info" role="note">

**Upgrading from a version before 0.1.0b1.** The values saved by an older version aren't signed:
after the upgrade they count as missing (the integers excepted) and are computed again. Nothing
breaks; to remove them from the table right away, run `remige cache:clear` after the upgrade.

</div>

### What each method runs

Each operation opens a connection (from the pool, with `DB_POOL=true`), runs **one** statement and
commits:

```sql
-- get / many / has: only rows that haven't expired
SELECT "key", "value" FROM "cache"
WHERE "key" IN (?) AND ("expires_at" IS NULL OR "expires_at" > :now);

-- set / set_many: inserts, or replaces the existing row
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", "expires_at" = excluded."expires_at";

-- add: like set, but only replaces an expired row
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", "expires_at" = excluded."expires_at"
WHERE "cache"."expires_at" IS NOT NULL AND "cache"."expires_at" <= :now;

-- increment: creates with "by", or adds; returns the new value
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = CASE WHEN <expired> THEN excluded."value"
    ELSE CAST(CAST("cache"."value" AS BIGINT) + ? AS TEXT) END, ...
RETURNING "value";

-- delete, releasing a lock, prune, clear
DELETE FROM "cache" WHERE "key" = ?;
DELETE FROM "cache" WHERE "key" = ? AND "value" = ?;
DELETE FROM "cache" WHERE "expires_at" IS NOT NULL AND "expires_at" <= :now;
DELETE FROM "cache";
```

`add` and `increment` are **a single statement**: if two pods run it together on the same key,
the database makes the second wait until the first is done, and the second sees the first one's
row. That's why no Python lock is needed. It works on PostgreSQL and SQLite.

### Expired rows and `cache:prune`

PostgreSQL (like almost every SQL database) **doesn't delete rows by itself** when they expire: it
doesn't know what `expires_at` means. The cache ignores them when reading, but they stay in the
table until:

- the same key is written again (`set`, `add`, `increment` replace it), or
- `remige cache:prune` deletes them.

Keys that are never written again (e.g. `user:42:profile` for a user who doesn't come back) pile
up: schedule the cleanup, so the table stays small.

```python title="providers/app_provider.py"
class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.command("cache:prune").hourly()
```

After a `DELETE` PostgreSQL doesn't give the space back right away: it marks it as free and reuses
it for new rows; its *autovacuum* does this on its own, in the background. You don't have to do
anything.

### What a read costs

PostgreSQL has no "result cache": if you run the same `SELECT` twice, it runs it twice. It does
keep recently used table pages in memory, though, so a primary-key `SELECT` on a small table is
served from RAM, in a fraction of a millisecond. Most of the time goes elsewhere:

| Step | Typical time |
|---|---|
| getting a connection | almost zero with `DB_POOL=true`; a few ms when opening a new one |
| the trip to the database and back | 0.2–1 ms within the same zone (e.g. GKE and Cloud SQL in the same region) |
| the query itself | microseconds |

So, for fast reads:

- turn on [connection pooling](../database/getting-started.md#connection-pooling)
  (`DB_POOL=true`): without it, every operation opens a new connection;
- use `many` instead of many `get`s: one trip instead of many;
- cache the final result (the page, the report), not the pieces one by one.

The table is a regular table: values survive a database restart and end up in backups like
everything else. It's a cache: if you empty it you lose nothing, it gets recomputed.

## Commands

| Command | What it does |
|---|---|
| `remige cache:table [--path FOLDER]` | creates the table's migration (name from `CACHE_TABLE`) |
| `remige cache:clear [--force]` | empties the cache: every key, even unexpired ones, and the locks |
| `remige cache:prune` | deletes the expired keys |

```console
$ remige cache:prune
Deleted 318 expired keys.

$ remige cache:clear
Cache emptied.
```

In production (`APP_ENV=production`) `cache:clear` asks for confirmation; in an automated deploy,
where nobody is there to answer, it needs `--force`. With `CACHE_DRIVER=memory` the two commands
have nothing to do: the cache lives inside the application's processes, not in the command, and
they say so.

## Errors

| Exception | When |
|---|---|
| `CacheValueError` (a `TypeError`) | `set`, `add`, `remember` with a value that can't be stored |
| `CacheError` | the database doesn't answer, or the table isn't there: the message says to run `remige cache:table` |
| `LockTimeout` | `with cache.lock(...)`: the lock stayed taken for the whole `wait` |
| `ValueError` | an empty key, or one longer than 255 characters |

All of them are imported from `remige.modules.cache`. The `cache` check of
[Health](health.md#cache) uses the same cache: with `CACHE_DRIVER=database` it also checks that
the table answers.

## Another driver

`Cache` is an interface: to use another system (e.g. Redis) extend it and implement seven basic
operations on JSON text. Everything else (`many`, `remember`, locks, the async versions) is
already written in `Cache` and works on its own:

| Method to write | What it must do |
|---|---|
| `_read(keys, now)` | `{key: text}` for the keys that haven't expired |
| `_write(items, expires_at)` | saves `{key: text}` with the expiry (`None`: never) |
| `_add(key, text, expires_at, now)` | saves only if missing or expired, **atomically**; `True` if it saved |
| `_increment(key, by, expires_at, now)` | adds `by`, **atomically**; if missing starts from 0 with `expires_at` |
| `_delete(key, text=None)` | deletes (with `text`: only if the value is that one); `True` if it was there |
| `_clear()` | empties everything |
| `_prune(now)` | deletes the expired ones, returns how many |

`now` and `expires_at` are seconds, from the cache's clock (`self.clock()`). For async also
override `_read_async`, `_write_async`, `_add_async`, `_increment_async`, `_delete_async`: by
default they call the regular ones. Then register the class in place of the included one, as in
[Included modules](index.md#adding-an-implementation).

## In tests

`MemoryCache` accepts a clock, so a test can "make time pass" without waiting:

```python
from remige.modules.cache import MemoryCache

now = [0.0]
cache = MemoryCache(clock=lambda: now[0])

cache.set("key", "value", ttl=60)
now[0] = 61.0
assert cache.get("key") is None   # expired
```

To test code that uses the database cache (e.g. `add` across several processes), use
`DatabaseCache` on a temporary SQLite file, with the table created by `cache:table`:

```python
from pathlib import Path

from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache


def test_the_email_goes_out_once(tmp_path: Path) -> None:
    config = Config(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'test.sqlite3'}",
            "MIGRATIONS_PATH": str(tmp_path / "migrations"),
            "CACHE_DRIVER": "database",
        }
    )
    app = Application(providers=[DatabaseProvider, CacheProvider], config=config)
    app.console.run(["cache:table"])
    app.console.run(["migrate"])
    cache = app.resolve(Cache)

    assert cache.add("email:welcome:42", "sent") is True
    assert cache.add("email:welcome:42", "sent") is False
```

`DatabaseCache` accepts `clock=` too (in Unix seconds) to make keys expire in tests.
