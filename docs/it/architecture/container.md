# Container dei servizi

Il container sa **come costruire** ogni servizio dell'applicazione e **quanto deve vivere**.
In Remige quasi non si vede: i servizi dichiarano le dipendenze nel costruttore, e il
container le trova da solo.

## Autowiring

Un servizio dichiara quello che gli serve con i **tipi** dei parametri del costruttore:

```python
class Registrazione:
    def __init__(self, utenti: UtenteRepository, mailer: Mailer) -> None:
        self.utenti = utenti
        self.mailer = mailer
```

`app.resolve(Registrazione)` legge la firma, risolve `UtenteRepository` e `Mailer` (e le loro
dipendenze, ricorsivamente) e costruisce il servizio. Il tipo restituito è proprio
`Registrazione`: mypy e l'editor lo sanno, senza chiavi di testo né cast.

<!-- test: esegui -->
```python
from remige import Application


class Orologio:
    def ora(self) -> str:
        return "12:00"


class Saluto:
    def __init__(self, orologio: Orologio) -> None:
        self.orologio = orologio

    def testo(self) -> str:
        return f"Sono le {self.orologio.ora()}, ciao!"


app = Application()
print(app.resolve(Saluto).testo())   # Sono le 12:00, ciao!
```

Nessuna registrazione: `Saluto` e `Orologio` sono **classi concrete**, e il container le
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

!!! warning "Classi a livello di modulo"

    I tipi delle annotazioni vengono cercati nel modulo della classe. Una classe definita dentro
    una funzione non si trova: definisci i servizi a livello di modulo.

## Registrare i servizi

Le classi concrete non vanno registrate. Si registra un servizio quando serve dire **come** si
costruisce o **quanto** deve vivere:

```python
app.transient(Validatore)                                  # nuovo a ogni richiesta del servizio
app.scoped(Connessione, apri_connessione)                  # uno per scope, con una factory
app.singleton(Mailer, SmtpMailer)                          # interfaccia -> implementazione
app.instance(Config, config)                               # un oggetto già pronto

app.register(Validatore, factory=None, scope="transient")  # la forma generale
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

```python
from abc import ABC, abstractmethod


class Pagamenti(ABC):
    @abstractmethod
    def addebita(self, cliente: str, importo: int) -> str: ...


class StripePagamenti(Pagamenti):
    def addebita(self, cliente: str, importo: int) -> str:
        ...


class Checkout:
    def __init__(self, pagamenti: Pagamenti) -> None:   # non sa quale implementazione riceve
        self.pagamenti = pagamenti


app.singleton(Pagamenti, StripePagamenti)
```

Per cambiare fornitore si cambia una riga nel provider, e nei test si sostituisce con un finto
([Testare un'applicazione](../testing/index.md)).

### Le factory

Quando un servizio non si costruisce con il suo costruttore (una connessione, un client con
parametri presi dalla configurazione), si registra una **funzione**. I suoi parametri annotati
vengono risolti dal container, come quelli di un costruttore:

```python
def crea_client(config: Config) -> ClientHttp:
    return ClientHttp(base_url=config.require("API_URL"), timeout=10)


app.singleton(ClientHttp, crea_client)
```

### Oggetti già pronti

`app.instance(Tipo, oggetto)` registra un oggetto creato da te, come `app_singleton`. Remige non
lo chiude allo spegnimento: lo possiede chi l'ha creato.

## Risolvere i servizi

| Dove | Come |
|---|---|
| in un servizio, comando, seeder | nel costruttore (consigliato) |
| nel codice di avvio, negli script, nei test | `app.resolve(Tipo)` |
| in una funzione senza costruttore (un endpoint) | `resolve(Tipo)`, dallo scope attivo |

```python
from remige import resolve

with app.scope():
    app.resolve(Registrazione).registra("ada@example.com")   # dall'applicazione
    resolve(Registrazione).registra("alan@example.com")      # dallo scope attivo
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
