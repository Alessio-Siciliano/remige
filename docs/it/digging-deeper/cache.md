# Cache

La cache tiene da parte i risultati costosi (una query pesante, una chiamata a un'API esterna)
per un tempo stabilito: la prima richiesta li calcola, le successive li leggono già pronti.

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

## Attivarla

La cache è **spenta** finché non aggiungi `CacheProvider` ai provider dell'applicazione. Molte
applicazioni non ne hanno bisogno, e una cache attiva senza motivo è solo un posto in più dove i
dati possono essere vecchi. In un progetto creato con `remige new` la lista è
`ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, CacheProvider

ENABLED_PROVIDERS = [
    CacheProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `CacheProvider` puoi chiedere `Cache` nei costruttori e hai i comandi `cache:table`,
`cache:clear` e `cache:prune`. Senza, un servizio che chiede `Cache` si ferma con un messaggio
che dice di aggiungere `CacheProvider` (e in quale file), le impostazioni `CACHE_*` non vengono
lette e il controllo `cache` di [Salute](health.md) non c'è.

Questa pagina spiega, in ordine: dove vive la cache, come si configura, tutti i metodi (anche
quelli per leggere tante chiavi in una volta), cosa si può salvare, le operazioni atomiche e i
lucchetti per quando i processi sono tanti, la versione async, la tabella nel database e i
comandi.

## Un esempio completo

<!-- test: esegui e confronta -->
```python title="esempio.py"
from dataclasses import dataclass
from decimal import Decimal

from remige.modules.cache import MemoryCache


@dataclass
class Prodotto:
    nome: str
    prezzo: Decimal


cache = MemoryCache()  # in un'applicazione: chiedi Cache nel costruttore

# salvare e leggere
cache.set("prodotto:1", Prodotto("penna", Decimal("1.20")), ttl=600)
print(cache.get("prodotto:1"))
print(cache.get("prodotto:99", "nessuno"))

# tante chiavi insieme
cache.set_many({"prodotto:2": Prodotto("quaderno", Decimal("3.50")), "prodotto:3": None})
print(cache.many(["prodotto:2", "prodotto:3", "prodotto:4"]))


# calcolare una volta sola
def totale_ordini() -> int:
    print("  (query pesante...)")
    return 1280


print(cache.remember("ordini:totale", totale_ordini, ttl=60))
print(cache.remember("ordini:totale", totale_ordini, ttl=60))

# solo il primo add riesce
print(cache.add("email:benvenuto:42", "inviata", ttl=86400))
print(cache.add("email:benvenuto:42", "inviata", ttl=86400))

# contatori
cache.increment("visite:home")
cache.increment("visite:home")
print(cache.increment("visite:home", 10))

# un lucchetto
with cache.lock("report:mensile", seconds=60):
    print("genero il report: nessun altro lo sta facendo")
```

```text
Prodotto(nome='penna', prezzo=Decimal('1.20'))
nessuno
{'prodotto:2': Prodotto(nome='quaderno', prezzo=Decimal('3.50')), 'prodotto:3': None, 'prodotto:4': None}
  (query pesante...)
1280
1280
True
False
12
genero il report: nessun altro lo sta facendo
```

Nota la seconda chiamata a `remember`: la "query pesante" non riparte, il valore arriva dalla
cache.

## Dove vive la cache

Remige ha due driver, scelti con `CACHE_DRIVER`. Si usano allo stesso modo: cambia solo **dove**
stanno i valori.

| | `memory` (default) | `database` |
|---|---|---|
| Dove sono i valori | nella RAM del processo | in una tabella del database (`CACHE_TABLE`) |
| Chi li vede | solo quel processo | tutti i processi e tutti i pod |
| Dopo un riavvio | spariti | ancora lì (fino alla scadenza) |
| Velocità di una lettura | nanosecondi | una query: circa 1 ms con il database vicino |
| Da preparare | niente | la tabella: `remige cache:table` e `remige migrate` |
| Ideale per | sviluppo, test, un processo solo | produzione con più processi o più pod |

### Perché serve il database con più pod

Su Kubernetes (GKE, ma vale ovunque) l'applicazione gira in più pod, e ogni pod può avere più
processi (`uvicorn --workers 4`). Con `memory` **ogni processo ha la sua cache**:

```text
richiesta 1 ──► pod A ──► cache di A: "cambio" = 1.08
richiesta 2 ──► pod B ──► cache di B: vuota, ricalcola  → magari 1.09
richiesta 3 ──► pod A ──► cache di A: 1.08
```

Due richieste uguali possono avere risposte diverse, e cancellare una chiave
(`cache.delete("cambio")`) la cancella solo nel processo che esegue quella riga. Con `database`
tutti leggono e scrivono la stessa tabella:

```text
richiesta 1 ──► pod A ──┐
richiesta 2 ──► pod B ──┼──► tabella "cache" nel database: "cambio" = 1.08
richiesta 3 ──► pod A ──┘
```

Lo stesso valore per tutti, un `delete` vale ovunque, e le operazioni atomiche (`add`,
`increment`, i lucchetti) funzionano **tra** i pod, non solo dentro un processo.

Questo esempio avvia due "pod" (due `Application` sullo stesso database SQLite) e mostra che si
vedono:

<!-- test: esegui -->
```python title="due_pod.py"
from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache

impostazioni = {"DATABASE_URL": "sqlite:///app.sqlite3", "CACHE_DRIVER": "database"}


def avvia_pod() -> Application:
    return Application(providers=[DatabaseProvider, CacheProvider], config=Config(impostazioni))


pod_a, pod_b = avvia_pod(), avvia_pod()  # due processi, lo stesso database
pod_a.console.run(["cache:table"])  # come: remige cache:table
pod_a.console.run(["migrate"])  # come: remige migrate

cache_a, cache_b = pod_a.resolve(Cache), pod_b.resolve(Cache)

# quello che scrive un pod, l'altro lo legge
cache_a.set("cambio:eur-usd", 1.08, ttl=600)
assert cache_b.get("cambio:eur-usd") == 1.08

# add: ci riesce un pod solo
assert cache_a.add("job:7", "pod-a", ttl=60) is True
assert cache_b.add("job:7", "pod-b", ttl=60) is False
assert cache_b.get("job:7") == "pod-a"

# increment: i conti di tutti i pod si sommano
cache_a.increment("visite")
cache_b.increment("visite")
assert cache_a.get("visite") == 2

# un lucchetto preso da un pod è chiuso anche per l'altro
with cache_a.lock("report:mensile"):
    assert cache_b.lock("report:mensile").acquire(wait=0) is False
assert cache_b.lock("report:mensile").acquire(wait=0) is True
```

!!! tip "Quale scegliere"

    - In sviluppo e nei test: `memory`, non serve niente.
    - In produzione con **un solo processo**: `memory` va bene.
    - In produzione con **più processi o più pod**: `database`, a meno che valori un po' diversi
      tra processi non ti diano fastidio (es. una pagina che può essere vecchia di qualche
      minuto) e non usi `add`, `increment` o i lucchetti.

## Configurare

| Impostazione | Default | Cosa fa |
|---|---|---|
| `CACHE_DRIVER` | `memory` | `memory` (nel processo) o `database` (in una tabella condivisa) |
| `CACHE_TTL` | nessuna scadenza | la durata predefinita, in secondi, quando `set` non dice `ttl` |
| `CACHE_TABLE` | `cache` | il nome della tabella di `CACHE_DRIVER=database` |

### Con il database, passo per passo

`CACHE_DRIVER=database` usa il database di `DATABASE_URL`, quindi serve anche `DatabaseProvider`
nella lista, oltre a `CacheProvider`: senza, `Application(...)` si ferma subito e te lo dice.

1. Nel `.env`:

    ```dotenv
    CACHE_DRIVER=database
    CACHE_TTL=3600        # facoltativo: un'ora, per i set senza ttl
    CACHE_TABLE=cache     # facoltativo: il nome della tabella
    ```

2. Crea la migrazione della tabella e lanciala:

    ```console
    $ remige cache:table
    Creato: database/migrations/2026_12_12_090000_create_cache_table.py
    Ora: remige migrate
    $ remige migrate
    Eseguita: 2026_12_12_090000_create_cache_table
    ```

3. Pulisci le chiavi scadute ogni ora, con lo [scheduler](scheduling.md):

    ```python
    schedule.command("cache:prune").hourly()
    ```

### Cambiare il nome della tabella: `CACHE_TABLE`

Il nome della tabella si sceglie con `CACHE_TABLE`, e conta in due momenti:

- **quando crei la migrazione**: `remige cache:table` scrive nella migrazione il nome che trova
  in `CACHE_TABLE` in quel momento;
- **mentre l'applicazione gira**: la cache legge e scrive la tabella di `CACHE_TABLE`.

Quindi impostalo **prima** di `remige cache:table`:

```console
$ CACHE_TABLE=app_cache remige cache:table
$ remige migrate
```

e tieni lo stesso valore nel `.env` dell'applicazione (`CACHE_TABLE=app_cache`). Utile se
`cache` è già il nome di una tua tabella, o se più applicazioni condividono lo stesso database
(ognuna con la sua tabella: `shop_cache`, `blog_cache`).

!!! warning "Cambiarlo dopo"

    Se la tabella esiste già e cambi `CACHE_TABLE`, l'applicazione cerca la tabella nuova, che non
    c'è: ogni operazione dà `CacheError` ("la tabella esiste? Si crea con: remige cache:table").
    Lancia di nuovo `remige cache:table` e `remige migrate` per crearla; la vecchia puoi toglierla
    con una tua migrazione. I valori non si spostano, ma è una cache: si ricalcolano.

La migrazione si personalizza come le altre: copia lo stub in `stubs/cache.table.stub` (la
cartella di `STUBS_PATH`) e modificalo, es. per aggiungere un indice.

## Leggere e scrivere

| Metodo | Cosa fa |
|---|---|
| `get(chiave, default=None)` | il valore, o `default` se manca o è scaduto |
| `many(chiavi, default=None)` | i valori di più chiavi insieme: `{chiave: valore}` |
| `has(chiave)` | `True` se c'è un valore non scaduto |
| `set(chiave, valore, ttl=None)` | salva il valore (se c'era già, lo sostituisce) |
| `set_many({chiave: valore}, ttl=None)` | salva più valori insieme, con la stessa durata |
| `delete(chiave)` | cancella il valore; `True` se c'era |
| `clear()` | svuota tutta la cache |
| `remember(chiave, funzione, ttl=None, lock=False)` | il valore; se manca lo calcola con `funzione()` e lo salva |
| `add(chiave, valore, ttl=None)` | salva solo se la chiave non c'è; `True` se ha salvato |
| `increment(chiave, by=1, ttl=None)` | somma `by` al numero e restituisce il risultato |
| `decrement(chiave, by=1, ttl=None)` | come `increment`, all'indietro |
| `lock(nome, seconds=10, wait=10)` | un lucchetto condiviso: un processo alla volta |
| `prune()` | cancella le chiavi scadute e dice quante (`remige cache:prune`) |

```python
cache.set("utenti:attivi", 42, ttl=60)
cache.get("utenti:attivi")              # 42, per 60 secondi
cache.has("utenti:attivi")              # True
cache.delete("utenti:attivi")           # True
cache.get("utenti:attivi", default=0)   # 0
```

`get`, `many` e `has` **non scrivono mai**: una chiave scaduta si comporta come una chiave che non
c'è, ma non viene cancellata durante la lettura (ci pensa `remige cache:prune`). Così una lettura
resta una lettura, anche nel database.

### La durata: `ttl`

`ttl` dice per quanto tempo il valore vale, dal momento in cui lo salvi:

```python
from datetime import timedelta

cache.set("a", 1, ttl=30)                     # 30 secondi
cache.set("b", 1, ttl=1.5)                    # un secondo e mezzo
cache.set("c", 1, ttl=timedelta(hours=2))     # due ore
cache.set("d", 1)                             # ttl=None: la durata di CACHE_TTL
```

Con `ttl=None` vale `CACHE_TTL`; se anche `CACHE_TTL` è vuota, il valore **non scade mai** (resta
finché non lo cancelli, o fino a `cache:clear`). Allo scadere il valore sparisce da `get`.

### Le chiavi

Una chiave è un testo non vuoto di **al massimo 255 caratteri**. Conviene costruirle come un
percorso, dal generale al particolare, separato da `:`:

```python
cache.set(f"utente:{utente_id}:profilo", profilo)
cache.set(f"prodotti:categoria:{categoria}:pagina:{pagina}", prodotti)
```

Così si leggono bene nella tabella e non si scontrano tra parti diverse dell'applicazione. Le
chiavi che iniziano con `remige:lock:` sono dei [lucchetti](#lucchetti).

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

Quando i dati cambiano, cancella la chiave: il prossimo `remember` li ricalcola.

```python
@transactional(Connection)
def metti_in_evidenza(self, prodotto_id: int) -> None:
    self.db.update("prodotti", {"evidenza": True}, {"id": prodotto_id})
    self.cache.delete("prodotti:evidenza")
```

`remember` restituisce sempre il valore **come lo leggerà `get`** (una copia passata per JSON, vedi
[I valori](#i-valori-sempre-json)): la prima chiamata e le successive danno lo stesso risultato.

#### `remember(..., lock=True)`: calcolare una volta anche con tanti processi

Un valore molto richiesto scade; nello stesso istante arrivano 50 richieste su 5 pod. Senza
accorgimenti tutte e 50 trovano la chiave vuota e lanciano la query pesante insieme: il database
riceve 50 query uguali proprio quando è sotto carico. Con `lock=True`:

```python
report = self.cache.remember("report:vendite", self.calcola_report, ttl=600, lock=True)
```

1. chi trova la chiave vuota prova a prendere un lucchetto (`remember:report:vendite`);
2. **uno solo** ci riesce e calcola il valore; gli altri aspettano;
3. quando ha finito salva il valore e libera il lucchetto; gli altri lo trovano già pronto.

Chi aspetta lo fa al massimo 10 secondi: se il calcolo dura di più, smette di aspettare e calcola
anche lui (meglio una query in più che una richiesta bloccata). Usalo per i calcoli lenti e molto
richiesti; per quelli veloci non serve.

## Leggere tante chiavi insieme: `many` e `set_many`

Pensa a una pagina con 30 prodotti, ognuno con il suo prezzo aggiornato in cache. Il modo
ingenuo:

```python
prezzi = {id: cache.get(f"prezzo:{id}") for id in ids}   # 30 get: 30 query al database
```

Con `CACHE_DRIVER=database` ogni `get` è un viaggio al database e ritorno (un *round trip*): circa
1 ms ciascuno, quindi 30 ms solo di attesa. `many` chiede tutte le chiavi **in una volta**:

```python
chiavi = [f"prezzo:{id}" for id in ids]
prezzi = cache.many(chiavi)     # 1 query
```

e restituisce un dizionario con **tutte** le chiavi chieste, nello stesso ordine:

```python
cache.set_many({"prezzo:1": 9.90, "prezzo:2": 4.50})

cache.many(["prezzo:2", "prezzo:7", "prezzo:1"])
# {"prezzo:2": 4.50, "prezzo:7": None, "prezzo:1": 9.90}

cache.many(["prezzo:7"], default=0)
# {"prezzo:7": 0}
```

- le chiavi che mancano (o sono scadute) ci sono lo stesso, con valore `default` (`None` se non lo
  indichi): non serve controllare `in`;
- una chiave ripetuta compare una volta sola;
- `many([])` restituisce `{}` senza toccare il database.

!!! tip "Valori `None` e chiavi mancanti"

    Se salvi anche `None` come valore, con `default=None` non puoi distinguere "c'è, ed è `None`"
    da "non c'è". Passa un default che non salvi mai:

    ```python
    MANCA = object()
    trovati = cache.many(chiavi, default=MANCA)
    da_calcolare = [chiave for chiave, valore in trovati.items() if valore is MANCA]
    ```

### Il pattern completo: leggi tutto, calcola solo quello che manca

```python
def prezzi(self, ids: list[int]) -> dict[int, float]:
    chiavi = {id: f"prezzo:{id}" for id in ids}
    trovati = self.cache.many(chiavi.values())                  # 1 query per leggere

    mancanti = [id for id, chiave in chiavi.items() if trovati[chiave] is None]
    if mancanti:
        nuovi = self.listino.prezzi(mancanti)                    # 1 query al listino
        self.cache.set_many({chiavi[id]: nuovi[id] for id in mancanti}, ttl=300)  # 1 per scrivere
        trovati.update({chiavi[id]: nuovi[id] for id in mancanti})

    return {id: trovati[chiave] for id, chiave in chiavi.items()}
```

Con 30 prodotti: al massimo 3 query, invece di 30 letture più 30 scritture.

### Cosa succede nel database

`many` esegue una sola `SELECT` con tutte le chiavi:

```sql
SELECT "key", "value" FROM "cache"
WHERE "key" IN ('prezzo:2', 'prezzo:7', 'prezzo:1')
  AND ("expires_at" IS NULL OR "expires_at" > 1797066000000)   -- solo quelle non scadute
```

`"key"` è la chiave primaria, quindi il database trova ogni riga con l'indice, senza leggere la
tabella intera. Con più di 500 chiavi `many` divide la richiesta in più query da 500 (il limite
evita query enormi); il risultato è lo stesso. `set_many` fa lo stesso per scrivere: un solo
`INSERT` con tutte le righe, che sostituisce quelle che c'erano già.

Con `CACHE_DRIVER=memory` `many` e `set_many` funzionano uguale (e sono comunque istantanei): il
codice non cambia passando da un driver all'altro.

## I valori: sempre JSON

La cache salva i valori come **testo JSON**, con entrambi i driver: il database può contenere solo
testo, e la cache in memoria si comporta allo stesso modo così non hai sorprese passando in
produzione. Si possono salvare:

| Tipo | Esempio |
|---|---|
| testi, numeri, `True`/`False`, `None` | `"ciao"`, `42`, `9.90` |
| liste e dizionari (con chiavi testo) | `[1, 2]`, `{"nome": "Anna"}` |
| tuple | `(1, "a")` |
| date e ore | `date`, `datetime`, `time`, `timedelta` |
| `Decimal`, `UUID`, `bytes` | `Decimal("9.99")` |
| enum | `Stato.ATTIVO` |
| dataclass (di un modulo, es. `app/`) | `Prodotto("penna", Decimal("1.20"))` |

e tutto quello che contengono, annidato quanto vuoi. È la stessa codifica dei
[job in coda](queues.md#3-cosa-si-puo-mettere-in-un-job): niente `pickle`, quindi leggere la
cache non può mai eseguire codice.

**Non** si possono salvare: oggetti qualsiasi (una connessione, un client HTTP, un file aperto),
`set`, dizionari con chiavi non testo (`{1: "uno"}`). L'errore arriva subito, nel `set`, con il
punto preciso:

```text
CacheValueError: La cache non può salvare cache['client']: un valore di tipo Client. Salva dati
(testi, numeri, date, liste, dizionari, dataclass), non connessioni, client o file.
```

Con `CACHE_DRIVER=database` una dataclass o un enum devono stare in un modulo importabile
(`app/...`), non in `__main__` né dentro una funzione: un altro processo deve poterli
ricostruire. La cache in memoria, che resta nel processo, li accetta.

### Si leggono sempre copie

Ogni `get` ricostruisce il valore dal JSON: ottieni **una copia**. Cambiarla non cambia la cache:

```python
cache.set("carrello", ["penna"])
carrello = cache.get("carrello")
carrello.append("quaderno")             # cambia solo la tua copia
cache.get("carrello")                   # ["penna"]
cache.set("carrello", carrello)         # per salvarla, si salva di nuovo
```

!!! note "Era diverso prima della 0.1.0a6"

    Fino alla 0.1.0a5 `MemoryCache` teneva gli oggetti così com'erano: `get` restituiva lo stesso
    oggetto salvato, e si poteva mettere in cache qualsiasi cosa. Ora valgono le regole qui sopra,
    uguali per tutti i driver.

## Operazioni atomiche: `add` e `increment`

Con più processi, "leggi e poi scrivi" non è sicuro. Due pod che contano le visite così:

```python
visite = cache.get("visite", 0)
cache.set("visite", visite + 1)          # sbagliato con più processi
```

possono leggere entrambi `41` nello stesso istante e scrivere entrambi `42`: una visita persa.
Per questo ci sono le operazioni **atomiche**: lettura e scrittura avvengono in un passo solo, e
se due processi le fanno insieme il risultato è comunque giusto. Nel database ognuna è una sola
istruzione SQL; in memoria è protetta da un lucchetto tra thread.

### `add`: solo se non c'è già

`add` salva il valore **solo se la chiave non esiste** (o è scaduta) e dice se l'ha salvato. Se 10
pod chiamano `add` sulla stessa chiave nello stesso istante, **uno solo** riceve `True`.

```python
def manda_benvenuto(self, utente: Utente) -> None:
    # anche se l'evento arriva due volte, o a due pod, la mail parte una volta
    if not self.cache.add(f"email:benvenuto:{utente.id}", "inviata", ttl=86400):
        return
    self.mailer.send(utente.email, "Benvenuto!")
```

Altri usi: non accettare due volte lo stesso modulo (`add(f"form:{token}", True, ttl=600)`), far
partire un'attività una volta per giorno.

### `increment` e `decrement`: contatori

`increment` somma un intero al numero salvato e restituisce il risultato. Se la chiave non c'è (o è
scaduta), parte da 0:

```python
cache.increment("visite")          # 1
cache.increment("visite")          # 2
cache.increment("visite", 10)      # 12
cache.decrement("visite", 2)       # 10
cache.decrement("posti:liberi")    # -1: anche decrement parte da 0
```

Il `ttl` vale **solo quando la chiave viene creata**: gli incrementi successivi non spostano la
scadenza. È quello che serve per limitare i tentativi in una finestra di tempo:

```python
def controlla_login(self, ip: str) -> None:
    # al massimo 5 tentativi ogni 15 minuti per indirizzo
    tentativi = self.cache.increment(f"login:tentativi:{ip}", ttl=900)
    if tentativi > 5:
        raise TroppiTentativi("Riprova tra qualche minuto.")
```

Il primo tentativo crea la chiave con 15 minuti di vita; dal secondo in poi il contatore sale ma
la scadenza resta quella: dopo 15 minuti dal primo tentativo la chiave sparisce e si riparte da 1.

`increment` si usa su chiavi create da `increment` o salvate con un intero (`set("n", 41)`). Su
tutto il resto (un testo, anche `"41"`, un numero decimale, `True`) ogni driver dà lo stesso
`TypeError`, e il valore resta com'è:

```python
cache.set("nome", "Anna")
cache.increment("nome")  # TypeError: increment(): la chiave 'nome' non contiene un intero.
cache.get("nome")        # "Anna"
```

Con `CACHE_DRIVER=database` il controllo sta nella stessa istruzione SQL della somma:
`increment` resta atomico.

## Lucchetti

Un lucchetto garantisce che una parte di codice la esegua **un solo processo alla volta**, su tutti
i pod:

```python
from remige.modules.cache import Cache, LockTimeout


class Report:
    def __init__(self, cache: Cache) -> None:
        self.cache = cache

    def genera_mensile(self) -> None:
        with self.cache.lock("report:mensile", seconds=120):
            ...  # qui dentro c'è un processo alla volta
```

| Parametro | Default | Cosa vuol dire |
|---|---|---|
| `nome` | | il nome del lucchetto: lo stesso nome è lo stesso lucchetto, ovunque |
| `seconds` | `10` | dopo quanti secondi si apre **da solo**, se chi lo tiene non lo libera |
| `wait` | `10` | quanti secondi aspettare che si liberi; poi `LockTimeout` |

Con `with`: se il lucchetto è libero lo prende; se è occupato aspetta (riprovando ogni decimo di
secondo) fino a `wait` secondi, poi solleva `LockTimeout`. Alla fine del blocco lo libera, anche
se il codice solleva un'eccezione.

```python
try:
    with self.cache.lock("import:clienti", seconds=300, wait=0):
        self.importa()
except LockTimeout:
    print("Un import è già in corso.")   # wait=0: non aspetta, prova una volta
```

### `seconds`: perché il lucchetto scade

Se un pod si spegne mentre tiene il lucchetto (un deploy, un crash) non lo libera mai. Per questo
ogni lucchetto **scade da solo** dopo `seconds` secondi: poi un altro lo può prendere. Scegli
`seconds` **più lungo** del tempo che serve al lavoro dentro il blocco: se il lavoro dura di più,
il lucchetto si apre mentre è ancora in corso e un secondo processo può entrare.

### Senza `with`: `acquire` e `release`

```python
lucchetto = self.cache.lock("sincronizza", seconds=60)
if lucchetto.acquire(wait=0):       # True se l'ha preso
    try:
        self.sincronizza()
    finally:
        lucchetto.release()
else:
    print("Sincronizzazione già in corso.")
```

- `acquire(wait=None)` aspetta fino a `wait` secondi (`None`: quelli del lucchetto) e dice se
  l'ha preso;
- `release()` lo libera **solo se è ancora suo**: se nel frattempo è scaduto ed è stato preso da
  un altro processo, non lo tocca e restituisce `False`.

### Come funziona

Un lucchetto è una chiave della cache, `remige:lock:<nome>`, che contiene un codice casuale di chi
l'ha preso. Prenderlo è un `add` con `ttl=seconds` (quindi ci riesce uno solo); liberarlo cancella
la chiave solo se contiene ancora quel codice. Per questo funziona tra i pod con
`CACHE_DRIVER=database`, mentre con `memory` vale solo dentro il processo.

!!! info "Lucchetti dello scheduler"

    Per le attività pianificate non serve un lucchetto tuo: `without_overlapping()` dello
    [scheduler](scheduling.md#5-mai-due-volte-insieme-without_overlapping) usa già la tabella
    `scheduled_tasks`.

## Async

Negli endpoint `async def` usa le versioni `_async`: con `CACHE_DRIVER=database` usano la
[connessione asincrona](../database/getting-started.md#connessioni-asincrone), così mentre il
database risponde il processo serve altre richieste.

| Normale | Async |
|---|---|
| `get`, `many`, `has` | `get_async`, `many_async`, `has_async` |
| `set`, `set_many`, `delete` | `set_async`, `set_many_async`, `delete_async` |
| `add`, `increment`, `decrement` | `add_async`, `increment_async`, `decrement_async` |
| `remember` | `remember_async` (la funzione è `async`) |
| `with cache.lock(...)` | `async with cache.lock_async(...)` |

```python
from typing import Annotated, Any

from fastapi import Depends, FastAPI

from remige import resolve
from remige.modules.cache import Cache


class Prodotti:
    def __init__(self, cache: Cache, catalogo: Catalogo) -> None:
        self.cache = cache
        self.catalogo = catalogo

    async def trova(self, id: int) -> dict[str, Any]:
        async def carica() -> dict[str, Any]:
            return await self.catalogo.trova(id)  # la query, solo se manca in cache

        return await self.cache.remember_async(f"prodotto:{id}", carica, ttl=300)

    async def rigenera_listino(self) -> None:
        async with self.cache.lock_async("listino", seconds=60):
            ...  # un processo alla volta, senza bloccare gli altri endpoint mentre aspetta


api = FastAPI()
ProdottiDep = Annotated[Prodotti, Depends(lambda: resolve(Prodotti))]


@api.get("/prodotti/{id}")
async def prodotto(id: int, prodotti: ProdottiDep) -> dict[str, Any]:
    return await prodotti.trova(id)
```

Con `memory` le versioni async esistono lo stesso (il codice non cambia tra i driver) e non
aspettano niente. `clear` e `prune` non hanno una versione async: si usano dai comandi.

## La tabella nel database

`remige cache:table` crea questa tabella (con il nome di `CACHE_TABLE`):

| Colonna | Tipo | Cosa contiene |
|---|---|---|
| `key` | testo (255), **chiave primaria** | la chiave |
| `value` | testo | il valore, come JSON |
| `expires_at` | intero grande, può essere `NULL` | quando scade, in millisecondi dal 1970 (`NULL`: mai) |

Dopo qualche `set`:

```text
 key                 | value                                   | expires_at
---------------------+-----------------------------------------+---------------
 cambio:eur-usd      | 1.08                                    | 1797066600000
 utente:42:profilo   | {"nome":"Anna","citta":"Torino"}        | 1797069600000
 visite              | 12                                      | NULL
 remige:lock:report  | "9f1c2e7a4b..."                         | 1797066060000
```

### Cosa esegue ogni metodo

Ogni operazione apre una connessione (dal pool, se `DB_POOL=true`), esegue **una** istruzione e
conferma:

```sql
-- get / many / has: solo le righe non scadute
SELECT "key", "value" FROM "cache"
WHERE "key" IN (?) AND ("expires_at" IS NULL OR "expires_at" > :adesso);

-- set / set_many: inserisce, o sostituisce la riga che c'è
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", "expires_at" = excluded."expires_at";

-- add: come set, ma sostituisce solo una riga scaduta
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = excluded."value", "expires_at" = excluded."expires_at"
WHERE "cache"."expires_at" IS NOT NULL AND "cache"."expires_at" <= :adesso;

-- increment: crea con "by", o somma; restituisce il nuovo valore
INSERT INTO "cache" ("key", "value", "expires_at") VALUES (?, ?, ?)
ON CONFLICT ("key") DO UPDATE SET "value" = CASE WHEN <scaduta> THEN excluded."value"
    ELSE CAST(CAST("cache"."value" AS BIGINT) + ? AS TEXT) END, ...
RETURNING "value";

-- delete, release di un lucchetto, prune, clear
DELETE FROM "cache" WHERE "key" = ?;
DELETE FROM "cache" WHERE "key" = ? AND "value" = ?;
DELETE FROM "cache" WHERE "expires_at" IS NOT NULL AND "expires_at" <= :adesso;
DELETE FROM "cache";
```

`add` e `increment` sono **una sola istruzione**: se due pod la eseguono insieme sulla stessa
chiave, il database fa aspettare il secondo finché il primo non ha finito, e il secondo vede la
riga del primo. Per questo non serve nessun lucchetto in Python. Funziona su PostgreSQL e SQLite.

### Le righe scadute e `cache:prune`

PostgreSQL (come quasi tutti i database SQL) **non cancella le righe da solo** quando scadono: non
sa cosa vuol dire `expires_at`. La cache le ignora in lettura, ma restano nella tabella finché:

- la stessa chiave viene riscritta (`set`, `add`, `increment` la sostituiscono), oppure
- `remige cache:prune` le cancella.

Le chiavi che non si riscrivono mai (es. `utente:42:profilo` di un utente che non torna) si
accumulano: pianifica la pulizia, così la tabella resta piccola.

```python
class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        schedule.command("cache:prune").hourly()
```

Dopo un `DELETE` PostgreSQL non restituisce subito lo spazio: lo segna come libero e lo riusa per
le righe nuove; il suo *autovacuum* fa questo lavoro da solo, in sottofondo. Non devi fare niente.

### Quanto costa una lettura

PostgreSQL non ha una "cache dei risultati": se esegui due volte la stessa `SELECT`, la esegue due
volte. Però tiene in memoria le pagine della tabella usate di recente, quindi una `SELECT` per
chiave primaria su una tabella piccola si risolve in RAM, in una frazione di millisecondo. Il
grosso del tempo è altrove:

| Passo | Tempo tipico |
|---|---|
| prendere una connessione | quasi zero con `DB_POOL=true`; qualche ms aprendone una nuova |
| il viaggio fino al database e ritorno | 0,2–1 ms nella stessa zona (es. GKE e Cloud SQL nella stessa regione) |
| la query vera e propria | microsecondi |

Quindi, per letture veloci:

- attiva il [pool di connessioni](../database/getting-started.md#pool-di-connessioni)
  (`DB_POOL=true`): senza, ogni operazione apre una connessione nuova;
- usa `many` invece di tanti `get`: un viaggio invece di molti;
- metti in cache il risultato finale (la pagina, il report), non i pezzi uno per uno.

La tabella è una tabella normale: i valori sopravvivono a un riavvio del database e finiscono nei
backup come il resto. È una cache: se la svuoti non perdi niente, si ricalcola.

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige cache:table [--path CARTELLA]` | crea la migrazione della tabella (nome da `CACHE_TABLE`) |
| `remige cache:clear [--force]` | svuota la cache: tutte le chiavi, anche non scadute, e i lucchetti |
| `remige cache:prune` | cancella le chiavi scadute |

```console
$ remige cache:prune
Chiavi scadute cancellate: 318.

$ remige cache:clear
Cache svuotata.
```

In produzione (`APP_ENV=production`) `cache:clear` chiede conferma; in un deploy automatico, dove
non c'è nessuno a rispondere, serve `--force`. Con `CACHE_DRIVER=memory` i due comandi non hanno
niente da fare: la cache vive dentro i processi dell'applicazione, non nel comando, e lo dicono.

## Errori

| Eccezione | Quando |
|---|---|
| `CacheValueError` (un `TypeError`) | `set`, `add`, `remember` con un valore che non si può salvare |
| `CacheError` | il database non risponde, o la tabella non c'è: il messaggio dice di lanciare `remige cache:table` |
| `LockTimeout` | `with cache.lock(...)`: il lucchetto è rimasto occupato per tutto `wait` |
| `ValueError` | una chiave vuota o più lunga di 255 caratteri |

Tutte si importano da `remige.modules.cache`. Il controllo `cache` di
[Salute](health.md#cache) usa la stessa cache: con `CACHE_DRIVER=database` verifica anche che la
tabella risponda.

## Un altro driver

`Cache` è un'interfaccia: per usare un altro sistema (es. Redis) estendila e implementa sette
operazioni di base sul testo JSON. Tutto il resto (`many`, `remember`, i lucchetti, le versioni
async) è già scritto in `Cache` e funziona da solo:

| Metodo da scrivere | Cosa deve fare |
|---|---|
| `_read(keys, now)` | `{chiave: testo}` delle chiavi non scadute |
| `_write(items, expires_at)` | salva `{chiave: testo}` con la scadenza (`None`: mai) |
| `_add(key, text, expires_at, now)` | salva solo se manca o è scaduta, **atomico**; `True` se ha salvato |
| `_increment(key, by, expires_at, now)` | somma `by`, **atomico**; se manca parte da 0 con `expires_at` |
| `_delete(key, text=None)` | cancella (con `text`: solo se il valore è quello); `True` se c'era |
| `_clear()` | svuota tutto |
| `_prune(now)` | cancella le scadute, restituisce quante |

`now` ed `expires_at` sono secondi, dall'orologio della cache (`self.clock()`). Per l'async
ridefinisci anche `_read_async`, `_write_async`, `_add_async`, `_increment_async`,
`_delete_async`: di default chiamano quelle normali. Poi registra la classe al posto di quella
inclusa, come in [Moduli inclusi](modules.md#aggiungere-unimplementazione).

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

Per provare il codice che usa la cache del database (es. `add` tra più processi), usa
`DatabaseCache` su un file SQLite temporaneo, con la tabella creata da `cache:table`:

```python
from pathlib import Path

from remige import Application, CacheProvider, Config, DatabaseProvider
from remige.modules.cache import Cache


def test_la_mail_parte_una_volta(tmp_path: Path) -> None:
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

    assert cache.add("email:benvenuto:42", "inviata") is True
    assert cache.add("email:benvenuto:42", "inviata") is False
```

`DatabaseCache` accetta anche lui `clock=` (in secondi Unix) per far scadere le chiavi nei test.
