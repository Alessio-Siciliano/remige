# Query builder

Il query builder scrive l'SQL al posto tuo: le query si compongono in Python, un pezzo alla
volta, e funzionano uguali su SQLite e PostgreSQL.

```python
utenti = db.table("users").where("active", True).order_by("name").get()
```

Non sostituisce l'SQL: `fetch_all`, `fetch_one` ed `execute` restano lì per tutto quello che
preferisci scrivere a mano (vedi [Connessioni e query](getting-started.md)). Le due cose si
usano insieme, anche nello stesso servizio.

!!! success "Sicuro per costruzione"

    I **valori** diventano sempre parametri della query, mai testo dentro l'SQL; i **nomi** di
    tabelle e colonne vanno tra virgolette e vengono controllati. Niente SQL injection, anche
    con i valori che arrivano dagli utenti.

## Un esempio completo

Copia il codice in `app.py` ed eseguilo con `python app.py`: usa un database SQLite in
memoria, non serve altro.

<!-- test: esegui e confronta -->
```python title="app.py"
from dataclasses import dataclass

from remige.modules.database import Database


@dataclass
class Libro:
    id: int
    titolo: str
    anno: int


db = Database("sqlite:///:memory:").connect()
db.execute(
    "CREATE TABLE libri (id INTEGER PRIMARY KEY, titolo TEXT, autore TEXT, anno INTEGER, copie INTEGER)"
)

db.table("libri").insert([  # (1)!
    {"titolo": "Il barone rampante", "autore": "Calvino", "anno": 1957, "copie": 3},
    {"titolo": "Le città invisibili", "autore": "Calvino", "anno": 1972, "copie": 0},
    {"titolo": "Il nome della rosa", "autore": "Eco", "anno": 1980, "copie": 5},
    {"titolo": "La coscienza di Zeno", "autore": "Svevo", "anno": 1923, "copie": 2},
])
nuovo = db.table("libri").insert_get_id(  # (2)!
    {"titolo": "Lessico famigliare", "autore": "Ginzburg", "anno": 1963, "copie": 1}
)
print("nuovo id:", nuovo)

disponibili = db.table("libri").where("copie", ">", 0).order_by("anno").pluck("titolo")
print("disponibili:", disponibili)

print("di Calvino:", db.table("libri").where("autore", "Calvino").count())

dopo_il_60 = (
    db.table("libri")
    .select("id", "titolo", "anno")
    .where("anno", ">=", 1960)
    .latest("anno")
    .into(Libro)  # (3)!
    .get()
)
for libro in dopo_il_60:
    print(f"{libro.anno}  {libro.titolo}")

per_autore = (
    db.table("libri")
    .select("autore", "sum(copie) as copie")
    .group_by("autore")
    .having("sum(copie)", ">", 1)
    .order_by("copie", "desc")
    .get()
)
print("copie per autore:", per_autore)

db.table("libri").where("titolo", "Le città invisibili").increment("copie", 4)
pagina = db.table("libri").order_by("titolo").paginate(page=2, per_page=2)
print(f"pagina {pagina.page} di {pagina.pages}:", [r["titolo"] for r in pagina.items])

print(db.table("libri").where("copie", 0).to_sql())  # (4)!
```

1.  Una lista di dizionari diventa **una sola** `INSERT` con più righe.
2.  Inserisce e restituisce l'`id` della nuova riga (`INSERT ... RETURNING`).
3.  Le righe diventano oggetti `Libro` invece di dizionari: vedi
    [Righe come oggetti](#righe-come-oggetti).
4.  L'SQL e i parametri, senza eseguire la query: comodo nei test e per capire cosa succede.

```text
nuovo id: 5
disponibili: ['La coscienza di Zeno', 'Il barone rampante', 'Lessico famigliare', 'Il nome della rosa']
di Calvino: 2
1980  Il nome della rosa
1972  Le città invisibili
1963  Lessico famigliare
copie per autore: [{'autore': 'Eco', 'copie': 5}, {'autore': 'Calvino', 'copie': 3}, {'autore': 'Svevo', 'copie': 2}]
pagina 2 di 3: ['La coscienza di Zeno', 'Le città invisibili']
('SELECT * FROM "libri" WHERE "copie" = ?', [0])
```

In un'applicazione la connessione non si apre a mano: la chiedi nel costruttore, come sempre.

```python
from remige.modules.database import Connection


class LibroRepository:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def disponibili(self) -> list[dict[str, object]]:
        return self.db.table("libri").where("copie", ">", 0).order_by("titolo").get()
```

## Leggere

Ogni query parte da `db.table("nome")` e finisce con un metodo che la esegue:

| Metodo | Restituisce |
|---|---|
| `get()` | tutte le righe, come lista di dizionari |
| `first()` | la prima riga, o `None` |
| `find(id)` | la riga con quell'`id`, o `None`; `find("ada", key="username")` per un'altra colonna |
| `value("colonna")` | un valore della prima riga, o `None` |
| `pluck("colonna")` | i valori di una colonna, come lista |
| `exists()` | `True` se c'è almeno una riga |
| `count()`, `sum(c)`, `avg(c)`, `min(c)`, `max(c)` | il risultato dell'aggregazione |
| `paginate(page, per_page)` | una [pagina di risultati](#paginazione) |
| `chunk(size)` | le righe [a blocchi](#tabelle-grandi-a-blocchi) |

```python
utenti = db.table("users").get()
ada = db.table("users").where("email", "ada@example.com").first()
utente = db.table("users").find(42)
email = db.table("users").where("id", 42).value("email")
nomi = db.table("users").order_by("name").pluck("name")         # ["Ada", "Alan", ...]
if db.table("users").where("email", email).exists():
    ...
attivi = db.table("users").where("active", True).count()
incasso = db.table("orders").where("status", "paid").sum("total")
```

## Righe come oggetti

Le righe arrivano come dizionari. Con `into(Classe)` diventano oggetti: ogni riga è passata
al costruttore come `Classe(**riga)`, quindi va bene una **dataclass**, un modello
**Pydantic**, una `NamedTuple` o una tua classe con gli stessi nomi delle colonne.

Un esempio con i tre casi più comuni: campi **obbligatori**, campi **facoltativi** e una
colonna che nella classe ha un **altro nome**.

<!-- test: esegui e confronta -->
```python
from dataclasses import FrozenInstanceError, dataclass, replace

from remige.modules.database import Database


@dataclass(frozen=True, slots=True)  # (1)!
class Utente:
    id: int  # (2)!
    nome: str
    email: str | None = None  # (3)!
    creato_il: str | None = None


db = Database("sqlite:///:memory:").connect()
db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, full_name TEXT, email TEXT, created_at TEXT)")
db.table("users").insert([
    {"full_name": "Ada Lovelace", "email": "ada@example.com", "created_at": "2026-12-01"},
    {"full_name": "Alan Turing", "email": None, "created_at": "2026-12-05"},
])

elenco = (
    db.table("users")
    .select("id", "full_name as nome")  # (4)!
    .order_by("id")
    .into(Utente)
    .get()
)
print(elenco)

dettaglio = (
    db.table("users")
    .select("id", "full_name as nome", "email", "created_at as creato_il")
    .into(Utente)
    .find(1)
)
print(dettaglio)

if dettaglio is not None:
    print(f"{dettaglio.nome} <{dettaglio.email}>, dal {dettaglio.creato_il}")

    try:
        dettaglio.nome = "Ada King"  # (5)!
    except FrozenInstanceError:
        print("immutabile: si cambia nel database, con update()")

    corretto = replace(dettaglio, nome="Ada King")  # (6)!
    print(corretto.nome, "/", dettaglio.nome)
```

1.  Due opzioni facoltative, ma consigliate per le righe lette dal database.

    **`frozen=True`: l'oggetto è immutabile.** Dopo la creazione i campi non si cambiano più
    (vedi la nota 5). È voluto: l'oggetto è una *fotografia* della riga, non si salva da solo.
    Se si potesse scrivere `utente.nome = "..."` sembrerebbe di aver cambiato il database, e
    invece no: con `frozen` l'errore arriva subito, non in produzione. In più un oggetto
    immutabile si può passare a più funzioni, tenere in cache o condividere tra thread senza
    che qualcuno lo modifichi alle spalle, e si può usare in un `set` o come chiave di un
    dizionario.

    **`slots=True`: l'oggetto è più leggero.** Gli attributi stanno in posti fissi invece che
    in un dizionario per ogni oggetto (`__dict__`): ogni oggetto occupa meno memoria e si
    legge un po' più in fretta. Conta quando ne carichi migliaia, con `chunk()` o un export.
    Con `slots` anche un attributo scritto male (`utente.nmoe = ...`) è un errore, invece di
    crearne uno nuovo in silenzio.

    Se ti serve modificare gli oggetti in memoria, togli `frozen=True`; `slots=True` puoi
    lasciarlo sempre.
2.  **Obbligatori**: senza un valore di default, ogni query che usa `into(Utente)` deve
    leggerli. Se ne manca uno, `Utente(**riga)` solleva `TypeError`.
3.  **Facoltativi**: con un default (`None`), la stessa classe va bene sia per l'elenco, che
    legge poche colonne, sia per il dettaglio, che le legge tutte.
4.  **Un altro nome**: la colonna si chiama `full_name`, il campo `nome`. L'alias nel `select`
    (`"full_name as nome"`) li fa corrispondere, senza toccare né la tabella né la classe.
5.  Con `frozen=True` assegnare un campo solleva `FrozenInstanceError`.
6.  `replace()` crea una **copia** con i campi cambiati; l'originale resta com'è. Per salvare
    la modifica si passa dal builder:
    `db.table("users").where("id", corretto.id).update({"full_name": corretto.nome})`.

```text
[Utente(id=1, nome='Ada Lovelace', email=None, creato_il=None), Utente(id=2, nome='Alan Turing', email=None, creato_il=None)]
Utente(id=1, nome='Ada Lovelace', email='ada@example.com', creato_il='2026-12-01')
Ada Lovelace <ada@example.com>, dal 2026-12-01
immutabile: si cambia nel database, con update()
Ada King / Ada Lovelace
```

I tipi seguono: con mypy o l'editor, `get()` restituisce `list[Utente]` e `first()`
`Utente | None`: `elenco[0].nome` viene completato, `elenco[0].name` è segnalato come errore.

Funziona anche con l'SQL scritto a mano: `fetch_all` e `fetch_one` accettano `into=`.

```python
utenti = db.fetch_all(
    "SELECT u.id, u.full_name AS nome, u.email FROM users u JOIN teams t ON t.id = u.team_id WHERE t.name = ?",
    ("core",),
    into=Utente,
)
```

!!! tip "Seleziona solo le colonne della classe"

    `Utente(**riga)` riceve **tutte** le colonne lette: con `SELECT *` e una colonna in più
    (es. `created_at`) una dataclass solleva `TypeError`. Elenca le colonne con `select(...)`,
    oppure usa un modello Pydantic, che le colonne in più le ignora.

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
recenti_attivi = (
    db.table("users")
    .where("active", True)
    .where_in("role", ["admin", "editor"])
    .where_not_null("email_verified_at")
    .where_between("created_at", "2026-01-01", "2026-12-31")
    .get()
)

modificati_dopo = db.table("posts").where_column("updated_at", ">", "created_at").get()
per_email = db.table("users").where_raw("lower(email) = ?", [email.lower()]).first()
```

### Gruppi tra parentesi

Una funzione al posto della colonna raccoglie le sue condizioni tra parentesi: serve quando
`AND` e `OR` si mescolano.

```python
# WHERE "active" = ? AND ("role" = ? OR ("role" = ? AND "verified" = ?))
utenti = (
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
def cerca(db: Connection, testo: str | None, ruolo: str | None, solo_attivi: bool) -> list[dict]:
    q = db.table("users").order_by("name")
    if testo:
        q.where(lambda w: w.where("name", "like", f"%{testo}%").or_where("email", "like", f"%{testo}%"))
    if ruolo:
        q.where("role", ruolo)
    if solo_attivi:
        q.where("active", True)
    return q.get()
```

I metodi modificano la query e la restituiscono. Per partire da una base comune e farne due
varianti c'è `clone()`:

```python
attivi = db.table("users").where("active", True)
admin = attivi.clone().where("role", "admin").get()
editor = attivi.clone().where("role", "editor").get()   # attivi non è cambiata
```

## Colonne

Senza `select` si leggono tutte le colonne (`*`).

```python
db.table("users").select("id", "name").get()
db.table("users").select("id", "name as autore").get()            # alias
db.table("users").select("id").add_select("email").get()          # aggiunge a select
db.table("users").select("team").distinct().get()                 # SELECT DISTINCT
db.table("orders").select("user_id", "sum(total) as speso", "count(*) as ordini").group_by("user_id").get()
```

Un nome può essere `colonna`, `tabella.colonna`, `tabella.*`, con un alias `... as nome`,
oppure una funzione di aggregazione su una colonna: `count(*)`, `count(distinct c)`,
`sum(c)`, `avg(c)`, `min(c)`, `max(c)`. Qualsiasi altra cosa è un errore: per un'espressione
SQL c'è `select_raw` (con `?` come segnaposto) o `Expression`.

```python
from remige.modules.database import Expression

db.table("products").select("name").select_raw("price * ? as lordo", [1.22]).get()
db.table("users").select("id", Expression("upper(name) AS nome")).get()
```

## Join

```python
ordini = (
    db.table("orders")
    .select("orders.id", "orders.total", "users.name as cliente")
    .join("users", "users.id", "orders.user_id")              # INNER JOIN, "=" sottinteso
    .where("orders.status", "paid")
    .get()
)

senza_ordini = (
    db.table("users as u")
    .select("u.id", "u.name")
    .left_join("orders as o", "o.user_id", "=", "u.id")       # LEFT JOIN, operatore esplicito
    .where_null("o.id")
    .get()
)
```

## Raggruppare

```python
clienti_fedeli = (
    db.table("orders")
    .select("user_id", "count(*) as ordini", "sum(total) as speso")
    .group_by("user_id")
    .having("count(*)", ">=", 5)                               # anche having_raw("...", [...])
    .order_by("speso", "desc")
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
clienti = db.table("orders").group_by("user_id").count()        # quanti clienti hanno ordinato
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
    pagina = db.table("posts").where("published", True).latest("published_at").paginate(page, per_page=20)
    return pagina.to_dict()
    # {"items": [...], "page": 1, "per_page": 20, "total": 134, "pages": 7}
```

Il collegamento tra FastAPI e Remige (`RemigeMiddleware`, `resolve`) è spiegato in
[Integrazione web](../basics/web.md).

Ricordati un `order_by`: senza un ordine il database può restituire le righe in un ordine
diverso a ogni pagina.

## Tabelle grandi, a blocchi

`get()` carica tutto in memoria. Per elaborare molte righe, `chunk(size)` le legge a blocchi:

```python
for righe in db.table("events").where("processed", False).order_by("id").chunk(1000):
    for evento in righe:
        elabora(evento)
```

`chunk` vuole un `order_by` (senza, solleva un errore): solo con un ordine stabile i blocchi
non saltano e non ripetono righe. Se nel ciclo modifichi le righe lette in modo che escano
dalla condizione (es. `processed = True`), conviene ordinarle per `id` e filtrare con
`where("id", ">", ultimo_id)` invece di usare `chunk`.

## Scrivere

```python
db.table("users").insert({"name": "Ada", "email": "ada@example.com"})             # 1
db.table("users").insert([{"name": "Alan"}, {"name": "Grace"}])                   # 2: una sola INSERT
nuovo_id = db.table("users").insert_get_id({"name": "Linus"})                     # l'id della riga

db.table("users").where("id", nuovo_id).update({"name": "Linus T."})              # righe toccate
db.table("posts").where("id", 7).increment("views")                               # views = views + 1
db.table("products").where("id", 3).decrement("stock", 2, extra={"updated_at": adesso})
db.table("sessions").where("expires_at", "<", adesso).delete()                     # righe eliminate
db.table("cache").truncate()                                                       # svuota la tabella
```

- `insert` restituisce quante righe ha inserito. Le righe di una lista devono avere le stesse
  colonne, nello stesso ordine.
- `insert_get_id(riga, key="id")` usa `INSERT ... RETURNING`, che c'è su PostgreSQL e su
  SQLite 3.35 o successivo (quello di Python 3.12 lo è quasi sempre).
- `update`, `increment`, `decrement` e `delete` restituiscono le righe toccate.
- Un valore `Expression` va nell'SQL così com'è:
  `update({"updated_at": Expression("CURRENT_TIMESTAMP")})`.

!!! warning "Niente tabelle svuotate per sbaglio"

    `update`, `increment` e `delete` **senza `where`** sollevano un errore invece di toccare
    tutte le righe. Per svuotare davvero una tabella c'è `truncate()`, che si scrive apposta
    (è un `DELETE FROM`: funziona dentro le transazioni, su ogni database).

Le modifiche diventano definitive con `commit()` o con [`@transactional`](transactions.md),
come per l'SQL scritto a mano:

```python
from remige import transactional
from remige.modules.database import Connection


class Magazzino:
    def __init__(self, db: Connection) -> None:
        self.db = db

    @transactional(Connection)
    def vendi(self, prodotto_id: int, quantita: int) -> None:
        disponibili = self.db.table("products").where("id", prodotto_id).value("stock")
        if disponibili is None or disponibili < quantita:
            raise ValueError("quantità non disponibile")
        self.db.table("products").where("id", prodotto_id).decrement("stock", quantita)
        self.db.table("sales").insert({"product_id": prodotto_id, "quantity": quantita})
```

## Async

Con `AsyncConnection` la sintassi è la stessa: cambia solo l'`await` sul metodo finale.

```python
from remige.modules.database import AsyncConnection


class PostRepository:
    def __init__(self, db: AsyncConnection) -> None:
        self.db = db

    async def pubblicati(self, page: int) -> dict[str, object]:
        pagina = await self.db.table("posts").where("published", True).latest().paginate(page)
        return pagina.to_dict()

    async def archivia_vecchi(self) -> int:
        return await self.db.table("posts").where("published_at", "<", "2020-01-01").update(
            {"archived": True}
        )

    async def esporta(self) -> None:
        async for righe in self.db.table("posts").order_by("id").chunk(500):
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

!!! danger "`Expression` e `*_raw` vanno nell'SQL così come sono"

    Il loro testo non è controllato: non costruirlo mai con dati che arrivano dagli utenti.
    I valori vanno sempre nei parametri (`[email]`), mai nel testo.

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

<div class="grid cards" markdown>

-   **[Connessioni e query](getting-started.md)**: l'SQL scritto a mano, il pool, l'async.
-   **[Transazioni](transactions.md)**: commit e rollback con `@transactional`.
-   **[Schema builder](schema.md)**: le tabelle, in Python.
-   **[Test](../testing/index.md)**: come provare il codice che usa il database.

</div>
