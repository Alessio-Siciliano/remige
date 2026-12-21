---
title: "Container dei servizi"
---

Il container sa **come costruire** ogni servizio dell'applicazione e **quanto deve vivere**.
In Remige quasi non si vede: i servizi dichiarano le dipendenze nel costruttore, e il
container le trova da solo.

## Il problema: costruire gli oggetti a mano

Immagina che `SignUp` salvi un utente nel database e invii un'email di benvenuto. Ha bisogno di
due collaboratori (`UserRepository` e `Mailer`), e `UserRepository` a sua volta ha bisogno di una
`Connection` al database. Senza un container, ogni punto che chiama `SignUp` deve costruire tutta
la catena a mano:

```python
db = open_connection()
users = UserRepository(db)
mailer = Mailer(SmtpTransport(...))
sign_up = SignUp(users, mailer)
sign_up.register("ada@example.com")
```

Se un domani `UserRepository` chiede anche una `Cache`, devi aggiornare ogni punto in cui lo
costruisci. Con Remige, ogni classe dichiara solo quello che le serve in `__init__`, e tu chiedi
all'applicazione la classe di partenza:

```python
with app.scope():
    app.resolve(SignUp).register("ada@example.com")
```

<!-- test: translated -->
```text
app.resolve(SignUp)
 ├── SignUp.__init__ chiede users: UserRepository, mailer: Mailer
 │    ├── UserRepository.__init__ chiede db: Connection  ──► da DatabaseProvider
 │    └── Mailer                                         ──► da MailProvider
 └── restituisce SignUp(users, mailer)
```

| Termine | Cosa vuol dire |
|---|---|
| **servizio** | qualsiasi classe che fa un pezzo di lavoro nella tua app (`SignUp`, `UserRepository`, `Mailer`, `Connection`) |
| **container** | la parte di `Application` che costruisce i servizi e passa a ognuno quello che ha chiesto in `__init__` |
| **risolvere** (`app.resolve(X)`) | chiedere al container un'istanza di `X`, già collegata a tutte le sue dipendenze |
| **autowiring** | leggere i tipi di `__init__` per costruire le dipendenze da solo, senza registrazioni |
| **registrare** (`app.singleton(...)`, `app.scoped(...)`) | dire al container come costruire qualcosa che non può indovinare da solo (un'interfaccia, una connessione) o quanto deve vivere |

## Autowiring

Un servizio dichiara quello che gli serve con i **tipi** dei parametri del costruttore:

```python title="app/services/sign_up.py"
class SignUp:
    def __init__(self, users: UserRepository, mailer: Mailer) -> None:
        self.users = users
        self.mailer = mailer
```

`app.resolve(SignUp)` legge la firma, risolve `UserRepository` e `Mailer` (e le loro
dipendenze, ricorsivamente) e costruisce il servizio. Il tipo restituito è proprio
`SignUp`: mypy e l'editor lo sanno, senza chiavi di testo né cast.

<!-- test: run -->
```python title="example.py"
from remige import Application


class Clock:
    def now(self) -> str:
        return "12:00"


class Greeting:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def text(self) -> str:
        return f"It's {self.clock.now()}, hello!"


app = Application()
print(app.resolve(Greeting).text())   # It's 12:00, hello!
```

Nessuna registrazione: `Greeting` e `Clock` sono **classi concrete**, e il container le
costruisce da solo.

### Le regole

| Parametro del costruttore | Cosa riceve |
|---|---|
| un tipo registrato | l'istanza, secondo il suo scope |
| un tipo non registrato, con un default | il default |
| una classe concreta non registrata, senza default | una nuova istanza, costruita al volo come `transient` |
| una classe astratta, un `Protocol` o un tipo predefinito (`str`, `int`, ...) non registrati, senza default | errore: `ServiceNotRegisteredError` |
| `X \| None` senza default, con `X` non risolvibile | `None` |
| senza annotazione di tipo | il default; senza default, `UnresolvableDependencyError` |
| `*args` e `**kwargs` | ignorati |

Si possono chiedere nel costruttore anche `Application`, `Container`, `Config` e `ConsoleApp`.

Il container legge il costruttore di una classe solo la prima volta che la costruisce, poi
ricorda quello che ha trovato: da lì in poi l'autowiring è veloce quanto risolvere un servizio
registrato. Quindi registra una classe quando ti serve un altro scope o un'altra
implementazione, mai per la velocità.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Classi a livello di modulo</span>


I tipi delle annotazioni vengono cercati nel modulo della classe. Una classe definita dentro
una funzione non si trova: definisci i servizi a livello di modulo.

</div>
</div>

## Registrare i servizi

Le classi concrete non vanno registrate. Si registra un servizio quando serve dire **come** si
costruisce o **quanto** deve vivere:

```python
app.transient(Validator)                                   # nuovo a ogni richiesta del servizio
app.scoped(DbConnection, open_connection)                  # uno per scope, con una factory
app.singleton(Payments, CardPayments)                      # interfaccia -> implementazione
app.instance(Config, config)                               # un oggetto già pronto

app.register(Validator, factory=None, scope="transient")   # la forma generale
```

- La **chiave** è sempre una classe: concreta, astratta o un `Protocol`.
- La **factory** può essere una classe (che deve estendere la chiave) o una funzione.
- I metodi restituiscono l'`Application`, quindi si possono concatenare:
  `app.scoped(A).singleton(B)`.
- Uno scope sconosciuto in `register()` solleva `InvalidScopeError`.

Quanto vive ogni servizio (`transient`, `scoped`, `app_singleton`) è spiegato in
[Scope e isolamento](scopes.md).

### Interfacce e implementazioni

Il codice chiede l'**interfaccia**, la registrazione sceglie l'**implementazione**:

```python title="app/services.py"
from abc import ABC, abstractmethod


class Payments(ABC):
    @abstractmethod
    def charge(self, customer: str, amount: int) -> str: ...


class StripePayments(Payments):
    def charge(self, customer: str, amount: int) -> str:
        ...


class Checkout:
    def __init__(self, payments: Payments) -> None:   # non sa quale implementazione riceve
        self.payments = payments


app.singleton(Payments, StripePayments)
```

Per cambiare fornitore si cambia una riga nel provider, e nei test si sostituisce con un finto
([Testare un'applicazione](../getting-started/testing.md)).

### Le factory

Quando un servizio non si costruisce con il suo costruttore (una connessione, un client con
parametri presi dalla configurazione), si registra una **funzione**. I suoi parametri annotati
vengono risolti dal container, come quelli di un costruttore:

```python
def make_client(config: Config) -> HttpClient:
    return HttpClient(base_url=config.require("API_URL"), timeout=10)


app.singleton(HttpClient, make_client)
```

### Oggetti già pronti

`app.instance(Type, obj)` registra un oggetto creato da te, come `app_singleton`. Remige non
lo chiude allo spegnimento: lo possiede chi l'ha creato.

## Risolvere i servizi

| Dove | Come |
|---|---|
| in un servizio, comando, seeder | nel costruttore (consigliato) |
| nel codice di avvio, negli script, nei test | `app.resolve(Type)` |
| in una funzione senza costruttore (un endpoint) | `resolve(Type)`, dallo scope attivo |

```python
from remige import resolve

with app.scope():
    app.resolve(SignUp).register("ada@example.com")    # dall'applicazione
    resolve(SignUp).register("alan@example.com")       # dallo scope attivo
```

## Gli errori

Remige preferisce fermarsi con un messaggio chiaro piuttosto che lasciare un bug nascosto:

| Errore | Quando |
|---|---|
| `ServiceNotRegisteredError` | si chiede un'interfaccia, un `Protocol` o un tipo predefinito mai registrato |
| `UnresolvableDependencyError` | un parametro senza tipo e senza default, o con un tipo che non si può costruire |
| `CircularDependencyError` | `A` chiede `B` che chiede `A`; il messaggio mostra la catena |
| `ScopeMismatchError` | un servizio dipende da uno che vive meno di lui ([dettagli](scopes.md#gli-errori-sugli-scope)) |
| `NoActiveScopeError` | si chiede un servizio `scoped` fuori da uno scope |
| `InvalidScopeError` | `register()` con uno scope che non esiste |

Tutte estendono `RemigeError`.
