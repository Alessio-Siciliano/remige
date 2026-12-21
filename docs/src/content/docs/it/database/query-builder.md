---
title: "Query builder"
---

Il query builder scrive l'SQL al posto tuo: le query si compongono in Python, un pezzo alla
volta, e funzionano uguali su SQLite e PostgreSQL.

```python
users = db.table("users").where("active", True).order_by("name").get()
```

Non sostituisce l'SQL: `fetch_all`, `fetch_one` ed `execute` restano lì per tutto quello che
preferisci scrivere a mano (vedi [Connessioni e query](getting-started.md)). Le due cose si
usano insieme, anche nello stesso servizio.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Sicuro per costruzione</span>


I **valori** diventano sempre parametri della query, mai testo dentro l'SQL; i **nomi** di
tabelle e colonne vanno tra virgolette e vengono controllati. Niente SQL injection, anche
con i valori che arrivano dagli utenti.

</div>
</div>

## Un esempio completo

Copia il codice in `app.py` ed eseguilo con `python app.py`: usa un database SQLite in
memoria, non serve altro.

<!-- test: run and compare -->
```python title="app.py"
from dataclasses import dataclass

from remige.modules.database import Database


@dataclass
class Book:
    id: int
    title: str
    year: int


db = Database("sqlite:///:memory:").connect()
db.execute(
    "CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, author TEXT, year INTEGER, copies INTEGER)"
)

db.table("books").insert([  # (1)
    {"title": "The Baron in the Trees", "author": "Calvino", "year": 1957, "copies": 3},
    {"title": "Invisible Cities", "author": "Calvino", "year": 1972, "copies": 0},
    {"title": "The Name of the Rose", "author": "Eco", "year": 1980, "copies": 5},
    {"title": "Zeno's Conscience", "author": "Svevo", "year": 1923, "copies": 2},
])
new_id = db.table("books").insert_get_id(  # (2)
    {"title": "Family Lexicon", "author": "Ginzburg", "year": 1963, "copies": 1}
)
print("new id:", new_id)

available = db.table("books").where("copies", ">", 0).order_by("year").pluck("title")
print("available:", available)

print("by Calvino:", db.table("books").where("author", "Calvino").count())

after_1960 = (
    db.table("books")
    .select("id", "title", "year")
    .where("year", ">=", 1960)
    .latest("year")
    .into(Book)  # (3)
    .get()
)
for book in after_1960:
    print(f"{book.year}  {book.title}")

per_author = (
    db.table("books")
    .select("author", "sum(copies) as copies")
    .group_by("author")
    .having("sum(copies)", ">", 1)
    .order_by("copies", "desc")
    .get()
)
print("copies per author:", per_author)

db.table("books").where("title", "Invisible Cities").increment("copies", 4)
page = db.table("books").order_by("title").paginate(page=2, per_page=2)
print(f"page {page.page} of {page.pages}:", [r["title"] for r in page.items])

print(db.table("books").where("copies", 0).to_sql())  # (4)
```

1.  Una lista di dizionari diventa **una sola** `INSERT` con più righe.
2.  Inserisce e restituisce l'`id` della nuova riga (`INSERT ... RETURNING`).
3.  Le righe diventano oggetti `Book` invece di dizionari: vedi
    [Righe come oggetti](#righe-come-oggetti).
4.  L'SQL e i parametri, senza eseguire la query: comodo nei test e per capire cosa succede.

```text
new id: 5
available: ["Zeno's Conscience", 'The Baron in the Trees', 'Family Lexicon', 'The Name of the Rose']
by Calvino: 2
1980  The Name of the Rose
1972  Invisible Cities
1963  Family Lexicon
copies per author: [{'author': 'Eco', 'copies': 5}, {'author': 'Calvino', 'copies': 3}, {'author': 'Svevo', 'copies': 2}]
page 2 of 3: ['The Baron in the Trees', 'The Name of the Rose']
('SELECT * FROM "books" WHERE "copies" = ?', [0])
```

In un'applicazione la connessione non si apre a mano: la chiedi nel costruttore, come sempre.

```python title="app/repositories/book_repository.py"
from remige.modules.database import Connection


class BookRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def available(self) -> list[dict[str, object]]:
        return self.db.table("books").where("copies", ">", 0).order_by("title").get()
```

## Funzioni

Ogni query parte da `db.table("name")`. I metodi che la costruiscono (condizioni, colonne,
join, ordine) cambiano la query e la restituiscono, così si possono concatenare, e sono gli
stessi con `Connection` e con `AsyncConnection`; i metodi che la eseguono, con
`AsyncConnection`, vogliono un `await` (la colonna Async).

| Funzione | Async | Cosa fa |
|---|---|---|
| `Connection.table(name)` | `AsyncConnection.table(name)` | comincia una query sulla tabella `name` (anche `"users as u"` o `"public.users"`); qui niente `await`, solo sul metodo che la esegue |
| `where(column, operator, value)` | — | aggiunge una condizione unita con `AND`: `where("c", v)` per l'uguaglianza, `where("c", ">=", v)`, o una funzione al posto della colonna per un gruppo tra parentesi; `None` vuol dire `IS NULL` |
| `or_where(column, operator, value)` | — | come `where`, unita con `OR` |
| `where_in(column, values)` | — | `IN (...)`; una lista vuota non trova niente (anche `or_where_in`) |
| `where_not_in(column, values)` | — | `NOT IN (...)`; una lista vuota non esclude niente |
| `where_null(column)` | — | `IS NULL` (anche `or_where_null`) |
| `where_not_null(column)` | — | `IS NOT NULL` (anche `or_where_not_null`) |
| `where_between(column, low, high)` | — | `BETWEEN low AND high`, estremi compresi |
| `where_not_between(column, low, high)` | — | `NOT BETWEEN low AND high` |
| `where_column(first, operator, second=None)` | — | confronta due colonne; con due argomenti l'operatore è `=` (anche `or_where_column`) |
| `where_raw(sql, params=())` | — | una condizione scritta a mano, con `?` come segnaposto (anche `or_where_raw`) |
| `select(*columns)` | — | le colonne da leggere, al posto di `*`; anche alias e aggregazioni (`"sum(total) as spent"`) |
| `add_select(*columns)` | — | aggiunge colonne a quelle di `select` |
| `select_raw(sql, params=())` | — | una colonna scritta a mano, con `?` come segnaposto |
| `distinct()` | — | `SELECT DISTINCT` |
| `join(table, first, operator, second=None)` | — | `INNER JOIN ... ON`; con tre argomenti l'operatore è `=` |
| `left_join(table, first, operator, second=None)` | — | `LEFT JOIN`: come `join`, tenendo anche le righe senza corrispondenza |
| `group_by(*columns)` | — | `GROUP BY` |
| `having(column, operator, value)` | — | una condizione sui gruppi; con due argomenti l'operatore è `=` |
| `having_raw(sql, params=())` | — | una condizione sui gruppi scritta a mano, con `?` come segnaposto |
| `order_by(column, direction="asc")` | — | ordina per una colonna, `"asc"` o `"desc"`; si richiama per più colonne |
| `latest(column="created_at")` | — | i più recenti prima: `order_by(column, "desc")` |
| `oldest(column="created_at")` | — | i più vecchi prima: `order_by(column, "asc")` |
| `limit(count)` | — | al massimo `count` righe |
| `offset(count)` | — | salta le prime `count` righe; va con `limit` |
| `clone()` | — | una copia indipendente della query: cambiarla non tocca l'originale |
| `into(cls)` | — | le righe diventano oggetti, `cls(**row)`, invece di dizionari |
| `to_sql()` | — | l'SQL della `SELECT` e i suoi parametri, senza eseguirla |
| `get()` | `await get()` | tutte le righe, come lista di dizionari (o di oggetti, con `into`) |
| `first()` | `await first()` | la prima riga, o `None` |
| `find(id, key="id")` | `await find(id, key="id")` | la riga con quel valore nella colonna `key`, o `None` |
| `value(column)` | `await value(column)` | un valore della prima riga, o `None` |
| `pluck(column)` | `await pluck(column)` | i valori di una colonna, come lista |
| `exists()` | `await exists()` | `True` se c'è almeno una riga |
| `count(column="*")` | `await count(column="*")` | quante righe (con una colonna: quante con quella colonna non nulla); `0` su una tabella vuota |
| `sum(column)`, `avg(column)`, `min(column)`, `max(column)` | `await sum(column)`, ... | il risultato dell'aggregazione; `None` su una tabella vuota |
| `paginate(page=1, per_page=15)` | `await paginate(page=1, per_page=15)` | una [`Page`](#paginazione): le righe della pagina e il totale |
| `chunk(size)` | `async for rows in chunk(size)` | le righe in liste di `size`, senza caricarle tutte in memoria; vuole un `order_by` (vedi [blocchi](#tabelle-grandi-a-blocchi)) |
| `insert(rows)` | `await insert(rows)` | inserisce una riga (un dizionario) o una lista di righe con le stesse colonne, in una sola `INSERT`; restituisce quante |
| `insert_get_id(row, key="id")` | `await insert_get_id(row, key="id")` | inserisce una riga e restituisce la sua `key` (`INSERT ... RETURNING`) |
| `update(values)` | `await update(values)` | aggiorna le righe del `where` e restituisce quante; senza `where` è un errore |
| `increment(column, amount=1, extra=None)` | `await increment(column, amount=1, extra=None)` | aggiunge `amount` alla colonna, aggiornando insieme le colonne di `extra`; restituisce le righe toccate |
| `decrement(column, amount=1, extra=None)` | `await decrement(column, amount=1, extra=None)` | come `increment`, all'indietro |
| `delete()` | `await delete()` | cancella le righe del `where` e restituisce quante; senza `where` è un errore |
| `truncate()` | `await truncate()` | svuota la tabella (`DELETE FROM`, funziona dentro le transazioni) |
| `Page.to_dict()` | — | la pagina in un dizionario, pronta per una risposta JSON |
| `Expression(sql)` | — | testo SQL che entra nella query così com'è, al posto del nome di una colonna o di un valore (`where`, `update`, `insert`) |
| `escape_like(text)` | — | `text` con i suoi `%` e `_` come caratteri normali, per un pattern `like` fatto con quello che ha scritto un utente ([dettagli](#il-testo-di-un-utente-in-like)) |

## Leggere

I metodi che eseguono la query e restituiscono le righe:

```python
users = db.table("users").get()
ada = db.table("users").where("email", "ada@example.com").first()
user = db.table("users").find(42)
email = db.table("users").where("id", 42).value("email")
names = db.table("users").order_by("name").pluck("name")        # ["Ada", "Alan", ...]
if db.table("users").where("email", email).exists():
    ...
active = db.table("users").where("active", True).count()
revenue = db.table("orders").where("status", "paid").sum("total")
```

## Righe come oggetti

Le righe arrivano come dizionari. Con `into(Class)` diventano oggetti: ogni riga è passata
al costruttore come `Class(**row)`, quindi va bene una **dataclass**, un modello
**Pydantic**, una `NamedTuple` o una tua classe con gli stessi nomi delle colonne.

Un esempio con i tre casi più comuni: campi **obbligatori**, campi **facoltativi** e una
colonna che nella classe ha un **altro nome**.

<!-- test: run and compare -->
```python title="example.py"
from dataclasses import FrozenInstanceError, dataclass, replace

from remige.modules.database import Database


@dataclass(frozen=True, slots=True)  # (1)
class User:
    id: int  # (2)
    name: str
    email: str | None = None  # (3)
    created_at: str | None = None


db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, email TEXT, created_at TEXT)")
db.table("users").insert([
    {"full_name": "Ada Lovelace", "email": "ada@example.com", "created_at": "2026-12-01"},
    {"full_name": "Alan Turing", "email": None, "created_at": "2026-12-05"},
])

summary = (
    db.table("users")
    .select("id", "full_name as name")  # (4)
    .order_by("id")
    .into(User)
    .get()
)
print(summary)

detail = (
    db.table("users")
    .select("id", "full_name as name", "email", "created_at")
    .into(User)
    .find(1)
)
print(detail)

if detail is not None:
    print(f"{detail.name} <{detail.email}>, since {detail.created_at}")

    try:
        detail.name = "Ada King"  # (5)
    except FrozenInstanceError:
        print("immutable: change it in the database, with update()")

    fixed = replace(detail, name="Ada King")  # (6)
    print(fixed.name, "/", detail.name)
```

1.  Due opzioni facoltative, ma consigliate per le righe lette dal database.

    **`frozen=True`: l'oggetto è immutabile.** Dopo la creazione i campi non si cambiano più
    (vedi la nota 5). È voluto: l'oggetto è una *fotografia* della riga, non si salva da solo.
    Se si potesse scrivere `user.name = "..."` sembrerebbe di aver cambiato il database, e
    invece no: con `frozen` l'errore arriva subito, non in produzione. In più un oggetto
    immutabile si può passare a più funzioni, tenere in cache o condividere tra thread senza
    che qualcuno lo modifichi alle spalle, e si può usare in un `set` o come chiave di un
    dizionario.

    **`slots=True`: l'oggetto è più leggero.** Gli attributi stanno in posti fissi invece che
    in un dizionario per ogni oggetto (`__dict__`): ogni oggetto occupa meno memoria e si
    legge un po' più in fretta. Conta quando ne carichi migliaia, con `chunk()` o un export.
    Con `slots` anche un attributo scritto male (`user.nmae = ...`) è un errore, invece di
    crearne uno nuovo in silenzio.

    Se ti serve modificare gli oggetti in memoria, togli `frozen=True`; `slots=True` puoi
    lasciarlo sempre.
2.  **Obbligatori**: senza un valore di default, ogni query che usa `into(User)` deve
    leggerli. Se ne manca uno, `User(**row)` solleva `TypeError`.
3.  **Facoltativi**: con un default (`None`), la stessa classe va bene sia per l'elenco, che
    legge poche colonne, sia per il dettaglio, che le legge tutte.
4.  **Un altro nome**: la colonna si chiama `full_name`, il campo `name`. L'alias nel `select`
    (`"full_name as name"`) li fa corrispondere, senza toccare né la tabella né la classe.
5.  Con `frozen=True` assegnare un campo solleva `FrozenInstanceError`.
6.  `replace()` crea una **copia** con i campi cambiati; l'originale resta com'è. Per salvare
    la modifica si passa dal builder:
    `db.table("users").where("id", fixed.id).update({"full_name": fixed.name})`.

```text
[User(id=1, name='Ada Lovelace', email=None, created_at=None), User(id=2, name='Alan Turing', email=None, created_at=None)]
User(id=1, name='Ada Lovelace', email='ada@example.com', created_at='2026-12-01')
Ada Lovelace <ada@example.com>, since 2026-12-01
immutable: change it in the database, with update()
Ada King / Ada Lovelace
```

I tipi seguono: con mypy o l'editor, `get()` restituisce `list[User]` e `first()`
`User | None`: `summary[0].name` viene completato, `summary[0].nome` è segnalato come errore.

Funziona anche con l'SQL scritto a mano: `fetch_all` e `fetch_one` accettano `into=`.

```python
users = db.fetch_all(
    "SELECT u.id, u.full_name AS name, u.email FROM users u JOIN teams t ON t.id = u.team_id WHERE t.name = ?",
    ("core",),
    into=User,
)
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Seleziona solo le colonne della classe</span>


`User(**row)` riceve **tutte** le colonne lette: con `SELECT *` e una colonna in più
(es. `updated_at`) una dataclass solleva `TypeError`. Elenca le colonne con `select(...)`,
oppure usa un modello Pydantic, che le colonne in più le ignora.

</div>
</div>

Non è un ORM: gli oggetti non sanno salvarsi da soli e non hanno relazioni. Sono i dati della
riga, con i tipi. Per scrivere si torna al query builder (`update`, `insert`, ...).

## Condizioni

`where` ha tre forme:

```python
q.where("country", "IT")                 # "country" = ?    (l'uguale è sottinteso)
q.where("age", ">=", 18)                 # "age" >= ?
q.where(lambda w: w.where(...).or_where(...))   # un gruppo tra parentesi
```

Operatori ammessi: `=`, `!=`, `<>`, `<`, `<=`, `>`, `>=`, `like`, `not like`, `ilike` e
`not ilike` (questi due solo su PostgreSQL). Un operatore diverso è un errore, non finisce mai
nell'SQL.

Le condizioni si uniscono con `AND`; le versioni `or_` con `OR`:

| Metodo | SQL |
|---|---|
| `where("c", v)` / `or_where("c", v)` | `"c" = ?` |
| `where("c", None)` | `"c" IS NULL` (con `!=`: `IS NOT NULL`) |
| `where_in("c", [1, 2])` / `or_where_in(...)` | `"c" IN (?, ?)`; una lista vuota non trova niente |
| `where_not_in("c", [1, 2])` | `"c" NOT IN (?, ?)` |
| `where_null("c")` / `where_not_null("c")` | `"c" IS NULL` / `IS NOT NULL` (anche `or_`) |
| `where_between("c", a, b)` | `"c" BETWEEN ? AND ?` (anche `where_not_between`) |
| `where_column("a", ">", "b")` | confronta due colonne: `"a" > "b"` (anche `or_`) |
| `where_raw("lower(c) = ?", [v])` | una condizione scritta a mano (anche `or_`) |

```python
recent_active = (
    db.table("users")
    .where("active", True)
    .where_in("role", ["admin", "editor"])
    .where_not_null("email_verified_at")
    .where_between("created_at", "2026-01-01", "2026-12-31")
    .get()
)

edited_later = db.table("posts").where_column("updated_at", ">", "created_at").get()
by_email = db.table("users").where_raw("lower(email) = ?", [email.lower()]).first()
```

### Gruppi tra parentesi

Una funzione al posto della colonna raccoglie le sue condizioni tra parentesi: serve quando
`AND` e `OR` si mescolano.

```python
# WHERE "active" = ? AND ("role" = ? OR ("role" = ? AND "verified" = ?))
users = (
    db.table("users")
    .where("active", True)
    .where(lambda w: w.where("role", "admin").or_where(
        lambda w: w.where("role", "editor").where("verified", True)
    ))
    .get()
)
```

### Condizioni facoltative

Una query è un oggetto: si costruisce un pezzo alla volta, anche con degli `if`. È il modo
naturale per i filtri di una ricerca.

```python
from remige.modules.database import Connection, escape_like


def search(db: Connection, text: str | None, role: str | None, active_only: bool) -> list[dict]:
    q = db.table("users").order_by("name")
    if text:
        pattern = f"%{escape_like(text)}%"   # quello che ha scritto l'utente, % e _ compresi, come testo
        q.where(lambda w: w.where("name", "like", pattern).or_where("email", "like", pattern))
    if role:
        q.where("role", role)
    if active_only:
        q.where("active", True)
    return q.get()
```

I metodi modificano la query e la restituiscono. Per partire da una base comune e farne due
varianti c'è `clone()`:

```python
active = db.table("users").where("active", True)
admins = active.clone().where("role", "admin").get()
editors = active.clone().where("role", "editor").get()   # active non è cambiata
```

### Il testo di un utente in `like`

In un pattern `like` due caratteri sono **jolly**: `%` vuol dire "qualunque testo" e `_` "un
carattere qualunque". A scrivere il pattern sono in due:

- **tu**, nel codice: i `%` ai due lati di `f"%{text}%"` vogliono dire "contiene". Sono jolly,
  e devono esserlo;
- **l'utente**, nella casella di ricerca: `text`. Non sa cos'è un `LIKE`: se scrive `50%`, cerca
  il testo "50%".

Senza attenzione anche il `%` dell'utente fa da jolly. Il pattern diventa `%50%%`, "contiene 50
seguito da qualunque cosa", e trova anche `Shoes 500 off`. `escape_like(text)` rende
caratteri normali i `%` e i `_` dell'utente; i tuoi restano jolly:

<!-- test: run and compare -->
```python
from remige.modules.database import Database, escape_like

db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE products (name TEXT)")
db.table("products").insert([{"name": "Shoes 50% off"}, {"name": "Shoes 500 off"}, {"name": "Bag 20% off"}])

text = "50%"  # quello che l'utente ha scritto nella casella di ricerca

print(db.table("products").where("name", "like", f"%{text}%").pluck("name"))
print(db.table("products").where("name", "like", f"%{escape_like(text)}%").pluck("name"))  # solo quello che contiene "50%"
```

```text
['Shoes 50% off', 'Shoes 500 off']
['Shoes 50% off']
```

Se chiamarla lo decidi tu: in una casella di ricerca per tutti, `escape_like`; in una ricerca
avanzata dove gli utenti **devono** poter usare i jolly, il testo così com'è.

`escape_like` mette una `\` davanti ai `%` e ai `_` dell'utente. Ogni `like` e `ilike` del
builder dice `ESCAPE ?` con `\` come parametro, il default di PostgreSQL, così funziona uguale
su SQLite e su PostgreSQL. In un `LIKE` scritto a mano, aggiungilo tu:

```python
db.table("products").where_raw("lower(name) LIKE ? ESCAPE ?", [f"%{escape_like(text.lower())}%", "\\"])
```

## Colonne

Senza `select` si leggono tutte le colonne (`*`).

```python
db.table("users").select("id", "name").get()
db.table("users").select("id", "name as author").get()            # alias
db.table("users").select("id").add_select("email").get()          # aggiunge a select
db.table("users").select("team").distinct().get()                 # SELECT DISTINCT
db.table("orders").select("user_id", "sum(total) as spent", "count(*) as orders").group_by("user_id").get()
```

Un nome può essere `column`, `table.column`, `table.*`, con un alias `... as name`,
oppure una funzione di aggregazione su una colonna: `count(*)`, `count(distinct c)`,
`sum(c)`, `avg(c)`, `min(c)`, `max(c)`. Qualsiasi altra cosa è un errore: per un'espressione
SQL c'è `select_raw` (con `?` come segnaposto) o `Expression`.

```python
from remige.modules.database import Expression

db.table("products").select("name").select_raw("price * ? as gross", [1.22]).get()
db.table("users").select("id", Expression("upper(name) AS display_name")).get()
```

## Join

```python
orders = (
    db.table("orders")
    .select("orders.id", "orders.total", "users.name as customer")
    .join("users", "users.id", "orders.user_id")              # INNER JOIN, "=" sottinteso
    .where("orders.status", "paid")
    .get()
)

without_orders = (
    db.table("users as u")
    .select("u.id", "u.name")
    .left_join("orders as o", "o.user_id", "=", "u.id")       # LEFT JOIN, operatore esplicito
    .where_null("o.id")
    .get()
)
```

## Raggruppare

```python
loyal_customers = (
    db.table("orders")
    .select("user_id", "count(*) as orders", "sum(total) as spent")
    .group_by("user_id")
    .having("count(*)", ">=", 5)                               # anche having_raw("...", [...])
    .order_by("spent", "desc")
    .get()
)
```

## Ordinare e limitare

```python
db.table("posts").order_by("title").get()                     # ASC
db.table("posts").order_by("published_at", "desc").get()
db.table("posts").order_by("pinned", "desc").order_by("title").get()   # più colonne
db.table("posts").latest().first()                            # order_by("created_at", "desc")
db.table("posts").oldest("published_at").first()              # order_by("published_at", "asc")
db.table("posts").order_by("id").limit(10).offset(20).get()   # offset vuole anche limit
```

### Una colonna scelta dall'utente

`order_by` accetta qualunque colonna della tabella, anche una che la query non seleziona. Con il
nome preso così com'è da una richiesta (`?sort=password_hash`), un utente potrebbe ordinare
per una colonna che non vede e, pagina dopo pagina, ricavarne i valori. Fai corrispondere
quello che l'utente può scegliere alle colonne:

```python
SORTS = {"name": "name", "newest": "created_at", "price": "price"}   # quello che l'utente può scegliere

column = SORTS.get(sort, "name")                 # qualunque altra cosa: il default
direction = "desc" if direction == "desc" else "asc"
products = db.table("products").order_by(column, direction).get()
```

## Aggregati

```python
db.table("users").count()                                  # count(*)
db.table("users").count("email")                           # le righe con email non nulla
db.table("orders").where("status", "paid").sum("total")
db.table("products").avg("price")
db.table("events").min("created_at"), db.table("events").max("created_at")
```

Su una query con `group_by` o `distinct` si conta il **risultato**: quanti gruppi, quante
righe distinte.

```python
customers = db.table("orders").group_by("user_id").count()      # quanti clienti hanno ordinato
```

Su una tabella vuota `sum`, `avg`, `min` e `max` restituiscono `None`, `count` restituisce `0`.

## Paginazione

`paginate(page, per_page)` restituisce una `Page`: le righe della pagina e il totale.

| Attributo | |
|---|---|
| `items` | le righe della pagina (o gli oggetti, con `into`) |
| `total` | quante righe in tutto |
| `page`, `per_page` | la pagina chiesta e la sua dimensione |
| `pages` | quante pagine in tutto (almeno 1) |
| `has_next`, `has_previous` | se esistono la pagina dopo e quella prima |
| `to_dict()` | tutto in un dizionario, pronto per una risposta JSON |

È pensata per finire dritta in un endpoint:

```python
from typing import Annotated, Any

from fastapi import Depends, FastAPI

from remige import resolve
from remige.modules.database import Connection

api = FastAPI()  # con RemigeMiddleware: vedi "Integrazione web"
Db = Annotated[Connection, Depends(lambda: resolve(Connection))]


@api.get("/posts")
def posts(db: Db, page: int = 1) -> dict[str, Any]:
    result = db.table("posts").where("published", True).latest("published_at").paginate(page, per_page=20)
    return result.to_dict()
    # {"items": [...], "page": 1, "per_page": 20, "total": 134, "pages": 7}
```

Il collegamento tra FastAPI e Remige (`RemigeMiddleware`, `resolve`) è spiegato in
[Integrazione web](../modules/web.md).

Ricordati un `order_by`: senza un ordine il database può restituire le righe in un ordine
diverso a ogni pagina.

## Tabelle grandi, a blocchi

`get()` carica tutto in memoria. Per elaborare molte righe, `chunk(size)` le legge a blocchi:

```python
for rows in db.table("events").where("processed", False).order_by("id").chunk(1000):
    for event in rows:
        process(event)
```

`chunk` vuole un `order_by` (senza, solleva un errore): solo con un ordine stabile i blocchi
non saltano e non ripetono righe. Se nel ciclo modifichi le righe lette in modo che escano
dalla condizione (es. `processed = True`), conviene ordinarle per `id` e filtrare con
`where("id", ">", last_id)` invece di usare `chunk`.

## Scrivere

```python
db.table("users").insert({"name": "Ada", "email": "ada@example.com"})             # 1
db.table("users").insert([{"name": "Alan"}, {"name": "Grace"}])                   # 2: una sola INSERT
new_id = db.table("users").insert_get_id({"name": "Linus"})                       # l'id della riga

db.table("users").where("id", new_id).update({"name": "Linus T."})                # righe toccate
db.table("posts").where("id", 7).increment("views")                               # views = views + 1
db.table("products").where("id", 3).decrement("stock", 2, extra={"updated_at": now})
db.table("sessions").where("expires_at", "<", now).delete()                        # righe eliminate
db.table("cache").truncate()                                                       # svuota la tabella
```

- `insert` restituisce quante righe ha inserito. Le righe di una lista devono avere le stesse
  colonne, nello stesso ordine.
- `insert_get_id(row, key="id")` usa `INSERT ... RETURNING`, che c'è su PostgreSQL e su
  SQLite 3.35 o successivo (quello di Python 3.12 lo è quasi sempre).
- `update`, `increment`, `decrement` e `delete` restituiscono le righe toccate.
- Un valore `Expression` va nell'SQL così com'è:
  `update({"updated_at": Expression("CURRENT_TIMESTAMP")})`.

**Solo le colonne che scegli tu.** `insert` e `update` scrivono ogni chiave del dizionario. Un
dizionario preso così com'è da fuori (un form, una richiesta JSON, una riga di un CSV) permette
a chi l'ha mandato di scrivere qualunque colonna, anche una che non deve toccare (`is_admin`,
`balance`). Scegli i campi:

```python
data = {"name": "Ada", "email": "ada@example.com", "is_admin": True}   # quello che è arrivato

db.table("users").insert(data)                                            # no: scrive anche is_admin
db.table("users").insert({key: data[key] for key in ("name", "email")})  # solo questi due
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Niente tabelle svuotate per sbaglio</span>


`update`, `increment` e `delete` **senza `where`** sollevano un errore invece di toccare
tutte le righe. Per svuotare davvero una tabella c'è `truncate()`, che si scrive apposta
(è un `DELETE FROM`: funziona dentro le transazioni, su ogni database).

</div>
</div>

Le modifiche diventano definitive con `commit()` o con [`@transactional`](transactions.md),
come per l'SQL scritto a mano:

```python title="app/services/warehouse.py"
from remige import transactional
from remige.modules.database import Connection


class Warehouse:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def sell(self, product_id: int, quantity: int) -> None:
        in_stock = self.db.table("products").where("id", product_id).value("stock")
        if in_stock is None or in_stock < quantity:
            raise ValueError("quantity not available")
        self.db.table("products").where("id", product_id).decrement("stock", quantity)
        self.db.table("sales").insert({"product_id": product_id, "quantity": quantity})
```

## Async

Con `AsyncConnection` la sintassi è la stessa: cambia solo l'`await` sul metodo finale.

```python title="app/repositories/post_repository.py"
from remige.modules.database import AsyncConnection


class PostRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def published(self, page: int) -> dict[str, object]:
        result = await self.db.table("posts").where("published", True).latest().paginate(page)
        return result.to_dict()

    async def archive_old(self) -> int:
        return await self.db.table("posts").where("published_at", "<", "2020-01-01").update(
            {"archived": True}
        )

    async def export(self) -> None:
        async for rows in self.db.table("posts").order_by("id").chunk(500):
            ...
```

## Segnaposto e SQL scritto a mano

Nelle parti scritte a mano del builder (`where_raw`, `or_where_raw`, `select_raw`,
`having_raw`) il segnaposto è **sempre `?`**, su ogni database: il builder lo traduce in
`%s` per PostgreSQL. Così la stessa query gira su SQLite nei test e su PostgreSQL in
produzione. I `?` tra apici (`'...?...'`) restano testo.

```python
db.table("users").where_raw("lower(email) = ? AND age > ?", [email, 18]).get()
```

Con `fetch_all`, `fetch_one` ed `execute` invece l'SQL arriva al driver così com'è, con i
suoi segnaposto (`?` o `%s`): vedi [I segnaposto dei parametri](getting-started.md#i-segnaposto-dei-parametri).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">`Expression` e `*_raw` vanno nell'SQL così come sono</span>


Il loro testo non è controllato: non costruirlo mai con dati che arrivano dagli utenti.
I valori vanno sempre nei parametri (`[email]`), mai nel testo.

</div>
</div>

## Vedere l'SQL

`to_sql()` restituisce l'SQL della `SELECT` e i suoi parametri, senza eseguirla: con il
segnaposto del driver della connessione.

```python
sql, params = db.table("users").where("age", ">=", 18).order_by("name").limit(10).to_sql()
# 'SELECT * FROM "users" WHERE "age" >= ? ORDER BY "name" ASC LIMIT 10', [18]
```

Nei test si può verificare la query costruita senza un database, o stamparla mentre la si
scrive.

## Cosa non c'è (ancora)

Sottoquery, `union`, `upsert` (`INSERT ... ON CONFLICT`) e i lock (`FOR UPDATE`) non sono
nel builder: per ora si scrivono con `fetch_all`/`execute`, oppure in parte con `where_raw`.

## E poi

<div class="cards">
<article class="card">

<p>**[Connessioni e query](getting-started.md)**: l'SQL scritto a mano, il pool, l'async.</p>



</article>
<article class="card">

<p>**[Transazioni](transactions.md)**: commit e rollback con `@transactional`.</p>



</article>
<article class="card">

<p>**[Schema builder](schema.md)**: le tabelle, in Python.</p>



</article>
<article class="card">

<p>**[Test](../getting-started/testing.md)**: come provare il codice che usa il database.</p>



</article>
</div>
