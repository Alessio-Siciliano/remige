---
title: "Password, firme e cifratura"
---

Il modulo `remige.modules.security` protegge i dati delicati: le password degli utenti, i link
che mandi per email, i segreti che salvi nel database. È l'argomento in cui un errore costa di
più, e anche quello con più parole nuove: questa pagina le spiega tutte, una alla volta, prima
di usarle.

Se hai fretta, la sostanza è questa:

| Devi... | Usa | Pagina |
|---|---|---|
| salvare una password e controllarla al login | `Hasher` | [§2](#2-le-password-hasher) |
| mandare un link che nessuno può falsificare (conferma email, reset password, invito) | `Signer` | [§4](#4-link-e-token-firmati-signer) |
| salvare un dato che devi rileggere ma che nessuno deve vedere (token di un servizio esterno, IBAN) | `Encrypter` | [§5](#5-dati-cifrati-encrypter) |

`Signer` ed `Encrypter` hanno bisogno di una chiave segreta, `APP_KEY` ([§3](#3-la-chiave-segreta-app_key)).

## Attivarlo

Il modulo è **spento** finché non aggiungi `SecurityProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, SecurityProvider

ENABLED_PROVIDERS = [
    SecurityProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `SecurityProvider` puoi chiedere `Hasher`, `Signer` ed `Encrypter`, e `remige` ha
`key:generate`. `Signer` ed `Encrypter` vogliono `APP_KEY` (che `remige new` scrive già nel
`.env`). Senza, un servizio che chiede uno dei tre si ferma con un messaggio che dice di
aggiungere `SecurityProvider`.

## 1. I concetti, prima del codice

Ogni termine di questa pagina, spiegato con un esempio della vita di tutti i giorni.

### Hash

Un **hash** è un'impronta digitale di un testo: da `"cavallo"` si calcola sempre la stessa
impronta, ma dall'impronta **non si torna** a `"cavallo"`. È a senso unico, come un tritacarne:
dalla carne viene il macinato, dal macinato non torna la bistecca.

Serve per le password perché una password **non va mai riletta**: al login basta calcolare
l'impronta di quella appena scritta e confrontarla con quella salvata. Se qualcuno ruba il
database, trova impronte, non password.

### Sale

Se due utenti hanno la stessa password, avrebbero la stessa impronta: chi ruba il database se
ne accorgerebbe, e potrebbe confrontare le impronte con un elenco già pronto di "impronte delle
password più comuni". Il **sale** (*salt*) è un pezzo casuale, diverso per ogni password,
mescolato alla password prima di calcolare l'impronta. Così la stessa password dà ogni volta
un'impronta diversa, e gli elenchi pronti non servono più. Il sale non è segreto: si salva
accanto all'impronta.

### Costo (perché un hash per password è lento apposta)

Gli hash comuni (SHA-256) sono velocissimi: un computer ne calcola miliardi al secondo. Per le
password è un difetto, perché chi ha rubato le impronte può provare miliardi di password al
secondo finché non trova quella giusta. Un hash **per password**, come **scrypt** (quello di
Remige), è lento e consuma memoria **di proposito**: circa 190 ms e 16 MB per ogni tentativo. Per
chi fa login non si nota; per chi prova miliardi di password diventa un muro. Quanto è lento lo
decide il **costo**.

### Chiave segreta

Una **chiave** è una password per le macchine: una sequenza casuale che conosce solo la tua
applicazione. Con la chiave si firma e si cifra; senza, non si può fare né l'una né l'altra cosa.
In Remige è l'impostazione `APP_KEY`.

### Firma (HMAC)

Una **firma** è un sigillo di ceralacca: non nasconde la lettera, ma se qualcuno la apre e la
modifica, il sigillo si rompe e te ne accorgi. Tecnicamente è un **HMAC**: un'impronta del
contenuto calcolata **insieme alla chiave segreta**. Chi non ha la chiave non può calcolare la
firma giusta per un contenuto diverso.

Serve per i link: "reset della password dell'utente 7, valido fino alle 15:00". Chiunque può
leggerlo, ma nessuno può trasformarlo in "utente 8" o "fino a domani".

### Cifratura

La **cifratura** è una cassaforte: il contenuto non si vede, e solo chi ha la chiave lo
riapre. A differenza dell'hash si torna indietro (con la chiave); a differenza della firma il
contenuto è nascosto. Remige usa **AES-GCM**, che è anche **autenticata**: se qualcuno modifica
il dato cifrato, la decifratura fallisce invece di restituire spazzatura.

### Nonce

Un **nonce** (*number used once*) è un numero casuale usato una volta sola per ogni cifratura.
Serve a far sì che lo stesso testo, cifrato due volte, dia due risultati diversi: chi guarda il
database non capisce che due righe contengono lo stesso segreto. Come il sale, non è segreto e
si salva insieme al dato cifrato.

### Token

Un **token** è un testo che porta dei dati, pensato per viaggiare: in un link, in un cookie, in
un'intestazione HTTP. I token di `Signer` sono firmati, quelli di `Encrypter` cifrati.

### Base64

I risultati di firme e cifrature sono byte qualsiasi, che non si possono mettere in un link. La
**base64** li riscrive usando solo lettere, numeri, `-` e `_`. **Non è una protezione**: chiunque
la decodifica in un attimo. Remige usa la variante "per URL", senza `=` finali, e rilegge solo
quello che scrive: un testo con `=`, `+`, `/`, spazi o accenti non è valido, così ogni valore ha
un solo testo.

### `purpose`

Lo **scopo** di un token firmato: `"reset-password"`, `"confirm-email"`, `"invite"`. Entra nella
firma, quindi un token firmato per uno scopo non vale per un altro. Senza, un token di conferma
email con dentro `{"id": 7}` potrebbe essere usato come token di reset della password con gli
stessi dati.

### Scadenza

Un token firmato può avere una **scadenza**: dopo, viene rifiutato anche se la firma è giusta.
Un link di reset che vale un'ora è molto meno pericoloso di uno che vale per sempre.

### Rotazione della chiave

**Ruotare** una chiave vuol dire sostituirla con una nuova senza rompere quello che c'è: la
nuova firma e cifra, le vecchie restano valide solo per **rileggere**, finché servono.

### Chiavi derivate (HKDF)

Usare la stessa chiave per firmare e per cifrare è una cattiva pratica. **HKDF** è il modo
standard di ricavare, da una chiave, altre chiavi indipendenti: Remige ne ricava una per `Signer`
e una per `Encrypter`. Tu gestisci una sola `APP_KEY`.

### Tempo costante

Confrontare due firme carattere per carattere e fermarsi al primo diverso è pericoloso: chi
misura con precisione quanto ci mette la risposta capisce quanti caratteri ha indovinato, e
indovina la firma un pezzo alla volta (*timing attack*). Remige confronta sempre **in tempo
costante**: il confronto dura uguale, giusto o sbagliato che sia.

## 2. Le password: `Hasher`

### Il primo esempio

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import Hasher

config = Config({"DATABASE_URL": "sqlite:///:memory:", "HASH_SCRYPT_N": "1024"})
app = Application(providers=[SecurityProvider], config=config)
hasher = app.resolve(Hasher)

stored = hasher.hash("correct-horse-battery-staple")  # questa va nel database
print(stored[:22])
print(hasher.verify("correct-horse-battery-staple", stored))
print(hasher.verify("Correct-horse-battery-staple", stored))
print(hasher.hash("same") == hasher.hash("same"))
```

```text
$scrypt$n=1024,r=8,p=5
True
False
False
```

- `hash` calcola l'impronta da salvare;
- `verify` dice se una password corrisponde a un'impronta salvata: una sola lettera maiuscola
  diversa basta a dare `False`;
- la stessa password dà due impronte diverse: è il sale.

(`HASH_SCRYPT_N=1024` rende l'esempio veloce; in produzione si lascia il default, vedi sotto.)

### Com'è fatto l'hash salvato

<!-- test: run and compare -->
```python
from remige.modules.security import Hasher

stored = Hasher(n=1024).hash("correct-horse-battery-staple")
_, algorithm, parameters, salt, fingerprint = stored.split("$")
print(algorithm)
print(parameters)
print(len(salt), "characters of salt")
print(len(fingerprint), "characters of fingerprint")
print(len(stored), "characters in all")
```

```text
scrypt
n=1024,r=8,p=5
22 characters of salt
43 characters of fingerprint
89 characters in all
```

`$scrypt$n=1024,r=8,p=5$<salt>$<fingerprint>`: l'algoritmo, i parametri del costo, il sale (16 byte
casuali, in base64) e l'impronta (32 byte, in base64). Tutto quello che serve per controllare la
password è nella stringa stessa: anche se un giorno cambi il costo, le password salvate prima si
controllano con i **loro** parametri. Nel database basta una colonna di testo da 100 caratteri
(con il costo di default la stringa è lunga 90).

### `Hasher(n=16384, r=8, p=5)`

Di solito non lo costruisci tu: lo chiedi nel costruttore, e `SecurityProvider` lo crea con
`n` preso da `HASH_SCRYPT_N`. I tre parametri sono quelli di scrypt:

| Parametro | Default | Cosa decide |
|---|---|---|
| `n` | `16384` | il **costo**: quante volte lavora scrypt. Dev'essere una potenza di 2, tra `1024` e `262144`. Raddoppiarlo raddoppia tempo e memoria |
| `r` | `8` | la dimensione dei blocchi su cui lavora, da 1 a 64. La memoria usata è circa `128 × n × r` byte: con i default, 16 MB; mai più di 256 MB |
| `p` | `5` | quanti calcoli indipendenti fa in sequenza, da 1 a 16: moltiplica il tempo, non la memoria |

I default sono una delle impostazioni che [OWASP consiglia](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#scrypt)
per scrypt: robusta quanto `n=131072` con `p=1`, ma con 16 MB per hash invece di 128.

Valori fuori da quei limiti (un `n` che non è potenza di 2, più di 256 MB) sollevano
`ConfigError` già alla costruzione: l'applicazione non parte con un costo sbagliato. Nella
pratica si cambia solo `n`, con `HASH_SCRYPT_N`:

| `HASH_SCRYPT_N` | Tempo e memoria per hash | Quando |
|---|---|---|
| `1024` | ~10 ms, 1 MB | solo nei test |
| `16384` (default) | ~190 ms, 16 MB | produzione |
| `32768`, `65536` | ~400-800 ms, 32-64 MB | se il server ha memoria e i login sono pochi |

Ricorda che ogni login in corso usa quella memoria: con `65536` (64 MB) e 20 login insieme
servono 1,3 GB. Per cambiare anche `r` o `p` registra un tuo `Hasher` in un provider:

```python title="providers/app_provider.py"
class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Hasher, lambda: Hasher(n=32768, r=8, p=3))
```

### I metodi

| Funzione | Async | Cosa fa |
|---|---|---|
| `Hasher(n=16384, r=8, p=5)` | — | l'hasher delle password, con i parametri di costo di scrypt; parametri sbagliati sollevano `ConfigError` |
| `hash(password)` | — | la stringa da salvare nel database: diversa ogni volta, per il sale casuale |
| `verify(password, hashed)` | — | `True` se `password` corrisponde a `hashed`; con `hashed=None` calcola comunque un hash e restituisce `False`. Solleva `ValueError` se `hashed` non è un hash di `hash` |
| `needs_rehash(hashed)` | — | `True` se `hashed` usa parametri diversi da quelli attuali: ricalcolalo al login |

Uno per uno, nel dettaglio:

### `hash(password) → str`

| Parametro | Cosa è |
|---|---|
| `password` | la password in chiaro, come l'ha scritta l'utente (`str`, anche con accenti ed emoji) |

Restituisce la stringa da salvare. Genera un sale nuovo a ogni chiamata, quindi il risultato
cambia sempre. Non solleva eccezioni: anche un testo con mezza coppia surrogata (`"\ud800"`, che
può arrivare da un JSON) è una password come le altre.

### `verify(password, hashed) → bool`

| Parametro | Cosa è |
|---|---|
| `password` | la password scritta ora, al login |
| `hashed` | la stringa restituita da `hash` quando l'utente si è registrato, oppure `None` se l'utente non esiste |

Restituisce `True` se corrispondono. Rifà il calcolo con il sale e i parametri scritti in
`hashed`, poi confronta in tempo costante.

**Con `hashed=None`** calcola comunque un hash, e restituisce `False`. Sembra uno spreco, ma
senza, il login di un'email che non esiste risponderebbe in 1 ms e quello di un'email vera in
190 ms: misurando i tempi, chiunque potrebbe scoprire quali email sono registrate. Così rispondono
entrambi in 190 ms.

**Solleva `ValueError`** se `hashed` non è una stringa prodotta da `hash` (per esempio un hash
bcrypt importato da un altro sistema, o una password salvata in chiaro per errore), o se ha
parametri assurdi (più di 256 MB di memoria, o un costo che bloccherebbe il server: chi può
scrivere nel database potrebbe metterceli). Non è una password sbagliata: è un
dato sbagliato nel database, e va corretto.

### `needs_rehash(hashed) → bool`

| Parametro | Cosa è |
|---|---|
| `hashed` | un hash salvato |

`True` se è stato calcolato con parametri diversi da quelli attuali di questo `Hasher`. Succede
quando alzi `HASH_SCRYPT_N`, o quando Remige alza il suo default (`p` è passato da 1 a 5): le
password salvate prima restano col costo vecchio. Il momento
giusto per aggiornarle è il login riuscito, l'unico in cui hai la password in chiaro. Solleva
`ValueError` negli stessi casi di `verify`.

### Registrazione e login, completi

```python title="app/services/accounts.py"
from remige.modules.database import Connection
from remige.modules.security import Hasher


class Accounts:
    def __init__(self, db: Connection, hasher: Hasher) -> None:
        self.db = db
        self.hasher = hasher

    def register(self, email: str, password: str) -> None:
        self.db.insert("users", {"email": email, "password": self.hasher.hash(password)})

    def login(self, email: str, password: str) -> bool:
        user = self.db.table("users").where("email", email).first()
        stored = user["password"] if user else None  # (1)
        if not self.hasher.verify(password, stored):
            return False
        if self.hasher.needs_rehash(stored):  # (2)
            self.db.table("users").where("id", user["id"]).update({"password": self.hasher.hash(password)})
        return True
```

1.  Se l'utente non esiste si passa `None`, non si esce subito con `False`: la risposta dura come
    quella di un utente vero.
2.  Se il costo è cambiato, si ricalcola l'hash ora che la password è in chiaro.

## 3. La chiave segreta: `APP_KEY`

### Cos'è e chi la usa

`APP_KEY` è la chiave di `Signer` ed `Encrypter`, e firma anche i job di
[`QUEUE_DRIVER=database`](queues.md#i-job-sono-firmati-app_key) e i valori di
[`CACHE_DRIVER=database`](cache.md#i-valori-sono-firmati-app_key). `Hasher` non la usa: le
password non hanno bisogno di una chiave. Chi la conosce può firmare link validi, leggere i dati
cifrati e mettere job in coda, quindi va trattata come la password del database: mai in git, una
diversa per ogni ambiente.

Deve essere lunga almeno 32 caratteri, con almeno 10 caratteri diversi (`"a" * 32` è lunga, ma
non è un segreto): una chiave più corta o più semplice ferma l'avvio con un `ConfigError`.
Senza `APP_KEY` l'applicazione parte lo stesso (non tutti firmano o cifrano), e solo chiedere
`Signer` o `Encrypter` dà l'errore (la coda e la cache `database`, invece, fermano l'avvio):

```text
APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate (or set it in the environment variables).
```

### `remige key:generate`

Crea una chiave casuale (32 byte, scritti in 43 caratteri) e la scrive in `.env`. Un progetto
creato con [`remige new`](../getting-started/installation.md#creare-un-progetto-remige-new) ce
l'ha già.

```text
$ remige key:generate
Key created and saved in .env (APP_KEY).
```

| Opzione | Cosa fa | Quando |
|---|---|---|
| *(nessuna)* | crea la chiave e la scrive in `.env`; se ce n'è già una, **si ferma** e spiega cosa fare | la prima volta |
| `--show` | stampa una chiave nuova, **senza toccare** `.env` | per produzione: la copi tra i segreti della piattaforma (Kubernetes, Cloud Run, GitHub Actions...) |
| `--rotate` | crea una chiave nuova; la vecchia passa in `APP_PREVIOUS_KEYS`, dove resta valida per rileggere | per cambiarla senza rompere niente ([§6](#6-cambiare-la-chiave)) |
| `--force` | sostituisce la chiave e basta: i link firmati e i dati cifrati con la vecchia non valgono più | se la chiave è stata rubata |

Le tre opzioni non si combinano tra loro. Se in `.env` c'è una riga `APP_KEY=` vuota, il comando
la riempie; se il file non c'è, lo crea. Se `APP_KEY` è anche una variabile d'ambiente, il comando
lo segnala: la variabile d'ambiente ha la precedenza su `.env`, quindi la chiave appena scritta
non verrebbe usata.

Come scrive `.env`:

- **leggibile solo da te**: un `.env` nuovo nasce con i permessi `0600` (su Linux e macOS), perché
  contiene la chiave e le password; su un server condiviso gli altri utenti non possono leggerlo.
  Un `.env` che c'è già tiene i suoi permessi. `remige new` lo crea allo stesso modo;
- **tutto o niente**: il testo nuovo va in un file temporaneo nella stessa cartella, che poi
  prende il posto del vecchio in un solo passo. Se la scrittura si ferma a metà (disco pieno, un
  Ctrl+C), il `.env` vecchio è ancora lì, intero, con la sua chiave;
- **come lo legge l'applicazione**: con `--rotate`, una chiave tra virgolette (`APP_KEY="..."`) o
  seguita da un `# commento` finisce in `APP_PREVIOUS_KEYS` senza virgolette e senza commento.

```text
$ remige key:generate
Error: APP_KEY is already in .env: changing it invalidates the signed links and makes the encrypted data unreadable. Use --rotate to keep the old one valid for reading, or --force to replace it.
$ remige key:generate --show
APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Una chiave per ambiente, mai in git</span>


Sviluppo, test e produzione hanno ognuno la sua chiave. In produzione non sta in un file
del repository: la imposti come variabile d'ambiente o come segreto della piattaforma.
`.env.example` contiene solo `APP_KEY=`, vuota. Se perdi la chiave, i link firmati
smettono di valere (poco male: se ne mandano altri) ma **i dati cifrati sono persi per
sempre**: conservala anche in un posto sicuro, come un gestore di password.

</div>
</div>

### In Kubernetes (GKE): la chiave in un Secret

In un container non c'è un `.env` da modificare, e non deve esserci: la chiave arriva come
**variabile d'ambiente**, che per Remige ha la precedenza su `.env`. In Kubernetes il posto
giusto per un valore segreto è un **Secret**.

**1. Crea la chiave e il Secret** (dal tuo computer, una volta sola):

```text
$ remige key:generate --show
APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
$ kubectl create secret generic shop-keys \
    --from-literal=APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
secret/shop-keys created
```

**2. Passala al container** nel Deployment, con `secretKeyRef`: il valore non compare nello
YAML, quindi lo YAML può stare nel repository.

```yaml title="web.yaml (un pezzo)"
containers:
  - name: web
    image: europe-docker.pkg.dev/my-project/app/shop:1.4.0
    env:
      - name: APP_ENV
        value: production
      - name: APP_KEY
        valueFrom:
          secretKeyRef: {name: shop-keys, key: APP_KEY}
      - name: APP_PREVIOUS_KEYS          # facoltativa: c'è solo durante un cambio di chiave
        valueFrom:
          secretKeyRef: {name: shop-keys, key: APP_PREVIOUS_KEYS, optional: true}
```

Metti le stesse righe nel Deployment del worker e dello scheduler: **tutti** i processi devono
avere la stessa chiave, altrimenti un link firmato dall'app web non si verifica nel worker.
(Se il Secret contiene già tutte le impostazioni, `envFrom: [{secretRef: {name: ...}}]` le
passa tutte insieme.)

**3. Per cambiarla** ([§6](#6-cambiare-la-chiave)), aggiorni il Secret e riavvii: le variabili
d'ambiente si leggono solo all'avvio del container, quindi un Secret cambiato non basta da solo.

```text
$ remige key:generate --show
APP_KEY=Zq81nVt...the-new-one
$ kubectl create secret generic shop-keys \
    --from-literal=APP_KEY=Zq81nVt...the-new-one \
    --from-literal=APP_PREVIOUS_KEYS=hJ3kQ9zV...the-old-one \
    --dry-run=client -o yaml | kubectl apply -f -
$ kubectl rollout restart deployment/shop-web deployment/shop-worker
```

Durante il riavvio convivono pod con la chiave vecchia e pod con quella nuova: va bene, perché
i nuovi leggono ancora la vecchia (`APP_PREVIOUS_KEYS`). Quando i link firmati con la vecchia
sono scaduti, togli `APP_PREVIOUS_KEYS` dal Secret allo stesso modo, e riavvia.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Con Secret Manager di Google</span>


Se tieni i segreti in Secret Manager, non serve copiarli a mano: il driver CSI di Secret
Manager per GKE, o External Secrets Operator, li sincronizza in un Secret di Kubernetes, e
il Deployment resta uguale. Per Remige non cambia niente: riceve sempre una variabile
d'ambiente.

</div>
</div>

### `Keys(current, previous=())`

`Signer` ed `Encrypter` ricevono le chiavi in un oggetto `Keys`, che `SecurityProvider` crea da
`APP_KEY` e `APP_PREVIOUS_KEYS`. Lo costruisci a mano solo nei test o negli script:

| Parametro o attributo | Cosa è |
|---|---|
| `current` | la chiave attuale (`APP_KEY`): con questa si firma e si cifra |
| `previous` | le chiavi vecchie (`APP_PREVIOUS_KEYS`), in una tupla: valide solo per rileggere |
| `all` | tutte, la attuale per prima |
| `derive(purpose)` | le chiavi ricavate con HKDF per uno scopo, una per ogni chiave: le usano `Signer` (`"remige:signing"`) ed `Encrypter` (`"remige:encryption"`) |

Ogni chiave più corta di 32 caratteri, o con meno di 10 caratteri diversi, solleva
`ConfigError`. `repr(keys)` non le mostra, dice solo quante sono le vecchie (`Keys(1 previous)`):
un `repr` finisce nei log e nei report degli errori, le chiavi no.

## 4. Link e token firmati: `Signer`

### Il primo esempio

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import BadSignature, Signer

config = Config({"DATABASE_URL": "sqlite:///:memory:", "APP_KEY": "a-test-key-at-least-32-characters-long"})
app = Application(providers=[SecurityProvider], config=config)
signer = app.resolve(Signer)

token = signer.dumps({"user": 7}, purpose="reset-password", expires_in=3600)
print(signer.loads(token, purpose="reset-password"))

for fake, purpose in [
    ("f" + token[1:], "reset-password"),  # modificato: una lettera diversa
    (token, "confirm-email"),  # giusto, ma per un'altra cosa
]:
    try:
        signer.loads(fake, purpose=purpose)
    except BadSignature as error:
        print("rejected:", error)
```

```text
{'user': 7}
rejected: Invalid signature.
rejected: Invalid signature.
```

`dumps` firma i dati, `loads` li rilegge e controlla la firma. Un token modificato anche di una
lettera, o usato per uno scopo diverso, viene rifiutato.

### Com'è fatto un token firmato

<!-- test: run and compare -->
```python
import base64

from remige.modules.security import Keys, Signer

signer = Signer(Keys("a-test-key-at-least-32-characters-long"), clock=lambda: 1_800_000_000)
token = signer.dumps({"user": 7}, purpose="reset-password", expires_in=3600)
content, expiry, signature = token.split(".")
print(base64.urlsafe_b64decode(content + "=="))
print(expiry)
print(len(signature), "characters of signature")
```

```text
b'{"user":7}'
1800003600
43 characters of signature
```

Tre parti separate da punti:

1. **il contenuto**, in base64: chiunque lo decodifica, come vedi. Firmato **non** vuol dire
   segreto;
2. **la scadenza**, in secondi dal 1° gennaio 1970 (*timestamp Unix*): qui `1800000000 + 3600`.
   Vuota se il token non scade;
3. **la firma**: l'HMAC-SHA256 di scopo, contenuto e scadenza, calcolato con la chiave. Cambia
   anche un solo carattere delle prime due parti, o lo scopo, e la firma non corrisponde più.

Il token contiene solo lettere, numeri, `-`, `_` e `.`: si mette in un link così com'è. La sua
lunghezza cresce con i dati: tienili piccoli (un id, non l'utente intero).

### `Signer(keys, clock=time.time)`

Di solito lo chiedi nel costruttore e lo crea `SecurityProvider` (serve `APP_KEY`).

| Parametro | Cosa è |
|---|---|
| `keys` | le chiavi, un oggetto [`Keys`](#keyscurrent-previous) |
| `clock` | la funzione che dà l'ora attuale in secondi (timestamp Unix). Si cambia solo nei test, per provare la scadenza senza aspettare ([§8](#8-nei-test)) |

### I quattro metodi

| Funzione | Async | Cosa fa |
|---|---|---|
| `Signer(keys, clock=time.time)` | — | firma con la chiave attuale e accetta anche le precedenti; `clock` sostituisce l'ora nei test |
| `sign(value, *, purpose, expires_in=None)` | — | il token firmato di un testo (`str`), valido per `expires_in` (secondi o `timedelta`; `None`: per sempre) |
| `unsign(token, *, purpose)` | — | il testo firmato con `sign`; solleva `SignatureExpired` o `BadSignature` |
| `dumps(data, *, purpose, expires_in=None)` | — | come `sign`, per dati JSON: dizionari, liste, numeri, testi, `True`/`False`/`None` |
| `loads(token, *, purpose)` | — | come `unsign`, per i token di `dumps` |

`dumps` e `loads` sono `sign` e `unsign` con in più la conversione in JSON: usa `dumps` quando
hai più di un valore (`{"id": 7, "role": "admin"}`), `sign` per un testo solo (un'email, un id
di sessione). Date, `Decimal` e oggetti tuoi non sono JSON: convertili prima (`date.isoformat()`).

I parametri:

| Parametro | Cosa è |
|---|---|
| `value` / `data` | cosa firmare |
| `token` | la stringa restituita da `sign` o `dumps` |
| `purpose` | **obbligatorio**, solo per nome: lo scopo del token. Un testo qualsiasi non vuoto e senza il carattere NUL (`\x00`), uguale quando firmi e quando rileggi. Un `purpose` vuoto solleva `ValueError` |
| `expires_in` | tra quanto scade: secondi (`3600`) o un `timedelta` (`timedelta(hours=1)`). `None` (il default): non scade mai. Un valore negativo crea un token già scaduto |

### Le eccezioni

| Eccezione | Quando |
|---|---|
| `SignatureExpired` | la firma è giusta, ma la scadenza è passata (`Token expired.`) |
| `BadSignature` | il token è stato modificato, è falso, è malformato (anche con caratteri che `sign` non scrive mai, come un accento o uno spazio arrivati da un URL), è firmato con una chiave che non c'è più, o lo scopo è un altro (`Invalid signature.` o `Invalid token.`) |

`SignatureExpired` è un caso particolare di `BadSignature`: un solo `except BadSignature` le
prende tutte e due. Ne servono due solo se vuoi rispondere in modo diverso:

```python title="app/services/password_reset.py"
from datetime import timedelta

from remige.modules.mail import Mailer, Message
from remige.modules.security import BadSignature, Signer, SignatureExpired


class PasswordReset:
    def __init__(self, signer: Signer, mailer: Mailer) -> None:
        self.signer = signer
        self.mailer = mailer

    def send_link(self, user_id: int, email: str) -> None:
        token = self.signer.dumps({"id": user_id}, purpose="reset-password", expires_in=timedelta(hours=1))
        link = f"https://shop.example.com/reset?token={token}"
        self.mailer.send(Message(to=email, subject="New password", text=f"Choose your new password: {link}"))

    def user_from_link(self, token: str) -> int | str:
        try:
            return self.signer.loads(token, purpose="reset-password")["id"]
        except SignatureExpired:  # prima il caso particolare
            return "The link has expired: ask for a new one."
        except BadSignature:
            return "The link isn't valid."
```

Entrambe derivano anche da `ValueError`: un errore nel token è un valore sbagliato arrivato da
fuori, non un guasto dell'applicazione.

### Un link che vale una volta sola

Un token firmato vale fino alla scadenza, **anche dopo l'uso**: chi trova un vecchio link di
reset nella casella email potrebbe riusarlo. Per renderlo monouso, metti nei dati qualcosa che
**cambia quando il link viene usato**: per un reset, la fine dell'hash della password attuale.
Dopo il reset l'hash è diverso, e il vecchio link non corrisponde più.

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import Hasher, Signer

config = Config(
    {"DATABASE_URL": "sqlite:///:memory:", "APP_KEY": "a-test-key-at-least-32-characters-long", "HASH_SCRYPT_N": "1024"}
)
app = Application(providers=[SecurityProvider], config=config)
hasher, signer = app.resolve(Hasher), app.resolve(Signer)
user = {"id": 7, "password": hasher.hash("old")}


def reset_link() -> str:
    fingerprint = user["password"][-10:]  # cambia quando cambia la password
    return signer.dumps({"id": user["id"], "fingerprint": fingerprint}, purpose="reset-password", expires_in=3600)


def reset(token: str, new: str) -> str:
    data = signer.loads(token, purpose="reset-password")
    if data["fingerprint"] != user["password"][-10:]:
        return "link already used"
    user["password"] = hasher.hash(new)
    return "password changed"


token = reset_link()
print(reset(token, "new"))
print(reset(token, "yet another"))
```

```text
password changed
link already used
```

Per una conferma email lo stesso trucco funziona con lo stato dell'utente: il token contiene
`"confirmed": false`, e dopo la conferma non corrisponde più.

### Un cookie firmato

Anche un cookie si può falsificare, perché lo scrive il browser. Firmato, il server si accorge
di ogni modifica:

```python
def preferences_cookie(self, preferences: dict[str, str]) -> str:
    return self.signer.dumps(preferences, purpose="preferences-cookie")


def read_preferences(self, cookie: str | None) -> dict[str, str]:
    if cookie is None:
        return {}
    try:
        return self.signer.loads(cookie, purpose="preferences-cookie")
    except BadSignature:
        return {}  # modificato a mano: si riparte dai default
```

## 5. Dati cifrati: `Encrypter`

### Quando serve

Quando un dato va salvato e **riletto**, ma nessuno deve poterlo leggere nel database o in un
backup: il token di accesso a un servizio esterno, un IBAN, una nota riservata. Le password
**no**: quelle non si rileggono mai, si usa `Hasher`.

`Encrypter` è l'unico servizio del modulo con una dipendenza, perché la libreria standard di
Python non ha un cifrario (e scriverne uno a mano non è mai una buona idea):

```bash
pip install "remige[crypto]"
```

Senza, chiedere `Encrypter` dà l'errore `Encrypter needs cryptography: pip install "remige[crypto]".`

### Il primo esempio

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import DecryptionError, Encrypter

config = Config({"DATABASE_URL": "sqlite:///:memory:", "APP_KEY": "a-test-key-at-least-32-characters-long"})
app = Application(providers=[SecurityProvider], config=config)
encrypter = app.resolve(Encrypter)

encrypted = encrypter.encrypt("sk_live_51H8xyz")  # questo va nel database
print("sk_live" in encrypted)
print(encrypter.decrypt(encrypted))
print(encrypter.decrypt_json(encrypter.encrypt_json({"iban": "GB33BUKB20201555555555"})))

try:
    encrypter.decrypt(encrypted[:-4] + "AAAA")
except DecryptionError as error:
    print("rejected:", error)
```

```text
False
sk_live_51H8xyz
{'iban': 'GB33BUKB20201555555555'}
rejected: Can't decrypt: the data was changed, or encrypted with another key.
```

### Com'è fatto un dato cifrato

<!-- test: run and compare -->
```python
import base64

from remige.modules.security import Encrypter, Keys

encrypter = Encrypter(Keys("a-test-key-at-least-32-characters-long"))
encrypted = encrypter.encrypt("test")
data = base64.urlsafe_b64decode(encrypted + "=" * (-len(encrypted) % 4))
print(len(data), "bytes: 12 of nonce + 4 of text + 16 of check")
print(encrypter.encrypt("test") == encrypted)
```

```text
32 bytes: 12 of nonce + 4 of text + 16 of check
False
```

Dentro ci sono, in base64:

1. **il nonce**, 12 byte casuali: per questo lo stesso testo cifrato due volte dà due risultati
   diversi;
2. **il testo cifrato**, lungo quanto il testo originale (in byte UTF-8);
3. **il controllo** (*tag*), 16 byte: è ciò che fa rifiutare un dato modificato.

Il risultato è circa un terzo più lungo del testo, più 38 caratteri: per una colonna, prevedi
`(lunghezza massima del testo × 1,4) + 40`, o usa un tipo `TEXT`.

### `Encrypter(keys)`

| Parametro | Cosa è |
|---|---|
| `keys` | le chiavi, un oggetto [`Keys`](#keyscurrent-previous). Cifra con quella attuale, decifra provando tutte |

Se `cryptography` non è installato, la costruzione solleva `ConfigError`.

### I quattro metodi

| Funzione | Async | Cosa fa |
|---|---|---|
| `Encrypter(keys)` | — | cifra con la chiave attuale e decifra provando tutte; senza `cryptography` solleva `ConfigError` |
| `encrypt(value)` | — | cifra un testo (`str`); il risultato cambia a ogni chiamata, per il nonce casuale |
| `decrypt(token)` | — | il testo originale; solleva `DecryptionError` |
| `encrypt_json(data)` | — | come `encrypt`, per dati JSON (dizionari, liste, numeri, testi) |
| `decrypt_json(token)` | — | come `decrypt`, per i dati di `encrypt_json` |

`decrypt` e `decrypt_json` sollevano **`DecryptionError`** (che deriva anche da `ValueError`)
se il dato:

- non è la base64 che scrive `encrypt` (anche con `=`, `+`, `/` o spazi), o è troppo corto per
  essere un dato cifrato (`Invalid encrypted text.`);
- è stato modificato, anche di un solo carattere;
- è stato cifrato con una chiave che non è né `APP_KEY` né in `APP_PREVIOUS_KEYS`
  (`Can't decrypt: the data was changed, or encrypted with another key.`).

### Un esempio completo

```python title="app/services/third_party_tokens.py"
from remige.modules.database import Connection
from remige.modules.security import Encrypter


class ThirdPartyTokens:
    def __init__(self, db: Connection, encrypter: Encrypter) -> None:
        self.db = db
        self.encrypter = encrypter

    def save(self, user_id: int, stripe_token: str) -> None:
        self.db.insert("integrations", {"user_id": user_id, "token": self.encrypter.encrypt(stripe_token)})

    def read(self, user_id: int) -> str:
        row = self.db.table("integrations").where("user_id", user_id).first()
        return self.encrypter.decrypt(row["token"])
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Un dato cifrato non si cerca</span>


Siccome ogni cifratura dà un risultato diverso, `WHERE token = ...` non trova niente. Cifra
solo i dati che leggi per id, mai quelli su cui fai ricerche.

</div>
</div>

## 6. Cambiare la chiave

Si cambia una chiave se è finita dove non doveva (un log, un repository, un ex collaboratore), o
per abitudine, ogni tanto. Ci sono due modi.

### Senza rompere niente: `--rotate`

```text
$ remige key:generate --rotate
New key in APP_KEY; the old one is in APP_PREVIOUS_KEYS.
Remove it from there when the links signed with the old one have expired.
```

```ini title=".env"
APP_KEY=the-new-key...
APP_PREVIOUS_KEYS=the-old-key...
```

Da quel momento:

- ogni firma e ogni cifratura **nuova** usa `APP_KEY`;
- i link firmati e i dati cifrati con una chiave in `APP_PREVIOUS_KEYS` **si leggono ancora**;
- si possono avere più chiavi vecchie, separate da virgole; `--rotate` mette la più recente per
  prima.

Le chiavi vecchie vanno tolte, prima o poi:

- **per i link firmati** basta aspettare la loro scadenza più lunga (un'ora, un giorno), poi si
  toglie la chiave;
- **per i job della coda `database`** aspetta che la coda non contenga più job messi prima del
  cambio (la cache non conta: un valore che non sa più leggere viene ricalcolato);
- **per i dati cifrati** no: restano cifrati con la vecchia finché non li ricifri. Prima di
  togliere la chiave, rileggili e riscrivili:

```python
def reencrypt_all(self) -> None:
    for row in self.db.fetch_all("SELECT id, token FROM integrations"):
        new = self.encrypter.encrypt(self.encrypter.decrypt(row["token"]))  # legge con la vecchia, scrive con la nuova
        self.db.table("integrations").where("id", row["id"]).update({"token": new})
```

### Subito: `--force`

Se la chiave è stata **rubata**, non la si tiene valida nemmeno in lettura: `--force` la
sostituisce, e i link firmati con la vecchia smettono subito di funzionare, come i job messi in
coda con lei (finiscono tra i falliti). I dati cifrati con
la vecchia, però, non si leggono più: ricifrali prima con `--rotate` e lo script sopra, poi
togli la chiave vecchia da `APP_PREVIOUS_KEYS`.

In produzione, dove la chiave sta tra i segreti della piattaforma, il procedimento è lo stesso a
mano: `remige key:generate --show` per la nuova, la vecchia in `APP_PREVIOUS_KEYS`, poi un
riavvio ([i passi in Kubernetes](#in-kubernetes-gke-la-chiave-in-un-secret)).

## 7. Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `APP_KEY` | nessuno | la chiave per firmare e cifrare, almeno 32 caratteri, 10 diversi (`remige key:generate`). Serve a `Signer`, `Encrypter` e alla coda e alla cache `database` |
| `APP_PREVIOUS_KEYS` | nessuna | le chiavi vecchie, separate da virgole: valide solo per rileggere |
| `HASH_SCRYPT_N` | `16384` | il costo di scrypt per le password, una potenza di 2 tra `1024` e `262144` |

Una `APP_KEY` (o una chiave in `APP_PREVIOUS_KEYS`) troppo corta o troppo semplice, o un `HASH_SCRYPT_N`
sbagliato, fermano l'avvio con un `ConfigError`: meglio subito che al primo login.

`SecurityProvider` registra i tre servizi come `app_singleton` (uno per tutta l'applicazione) e
aggiunge il comando `key:generate`. Va attivato: vedi [Attivarlo](#attivarlo).

## 8. Nei test

Due impostazioni rendono i test semplici e veloci: una chiave qualsiasi, purché lunga
abbastanza, e il costo minimo per le password.

```python title="tests/conftest.py"
config = Config(
    {
        "APP_KEY": "a-key-only-for-tests-at-least-32-characters-long",
        "HASH_SCRYPT_N": "1024",  # password veloci da calcolare
        # ... le altre impostazioni dei test
    }
)
```

Un progetto creato con `remige new` le ha già. Per provare la scadenza senza aspettare, costruisci
un `Signer` con un orologio finto: una funzione che restituisce l'ora che decidi tu.

<!-- test: run and compare -->
```python
from remige.modules.security import Keys, SignatureExpired, Signer

now = [1_800_000_000.0]
signer = Signer(Keys("a-test-key-at-least-32-characters-long"), clock=lambda: now[0])

token = signer.sign("ada@example.com", purpose="confirm-email", expires_in=3600)
now[0] += 3599  # 59 minuti e 59 secondi dopo
print(signer.unsign(token, purpose="confirm-email"))
now[0] += 1  # un'ora esatta dopo
try:
    signer.unsign(token, purpose="confirm-email")
except SignatureExpired as error:
    print(error)
```

```text
ada@example.com
Token expired.
```

## 9. Domande frequenti

**Posso usare `Signer` o `Encrypter` per le password?** No. Le password non si rileggono mai, e
un hash lento come scrypt è fatto apposta per resistere a chi prova miliardi di tentativi. Una
password cifrata, con la chiave rubata insieme al database, si legge in un attimo.

**Posso usare `Hasher` per altro?** È pensato per testi brevi scelti da persone. Per l'impronta
di un file o di un dato usa `hashlib.sha256`, che è veloce.

**Un token firmato nasconde i dati?** No: si leggono decodificando la base64. Se i dati sono
riservati, mettine solo un riferimento (un id), oppure cifrali con `Encrypter`.

**Cosa succede se perdo `APP_KEY`?** Le password non cambiano (non la usano). I link firmati
smettono di valere: se ne mandano di nuovi. I dati cifrati invece sono **persi**: non c'è modo di
recuperarli. Conserva la chiave di produzione anche in un posto sicuro.

**Posso avere più applicazioni con la stessa chiave?** Sì, se devono leggere gli stessi token
(un'API e un worker dello stesso progetto). Applicazioni diverse è meglio che abbiano chiavi
diverse: se una viene compromessa, l'altra resta al sicuro.

## 10. JWT: token che capiscono anche gli altri

### Cos'è un JWT

Un token di `Signer` lo legge solo la tua applicazione: il formato è di Remige, e la chiave ce
l'ha solo lei. A volte, però, il token deve passare **tra sistemi diversi**: lo crei tu e lo
controlla GitHub, oppure lo crea Google e lo controlli tu. Serve allora un formato che tutti
conoscono, in ogni linguaggio: il **JWT** (*JSON Web Token*, si pronuncia "jot", standard RFC
7519).

Un JWT è fatto come un token di `Signer`: tre parti in base64, separate da punti.

```text
eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJpYXQiOjE4MDAwMDAwMDAsImV4cCI6MTgwMDAwMDU0MCwiaXNzIjoiMTIzNDU2In0.<signature>
```

| Parte | Decodificata | Cosa dice |
|---|---|---|
| **intestazione** (*header*) | `{"alg": "RS256", "typ": "JWT"}` | con quale algoritmo è firmato |
| **contenuto** (*payload*) | `{"iat": 1800000000, "exp": 1800000540, "iss": "123456"}` | i dati: chi lo emette, quando, fino a quando |
| **firma** | byte | la firma di intestazione e contenuto |

Come per `Signer`, il contenuto **si legge** (è solo base64) ma non si modifica senza rompere la
firma.

### I campi standard (*claim*)

I campi del contenuto si chiamano *claim*. Puoi metterne di tuoi, ma alcuni hanno un nome e un
significato fissati dallo standard, con tre lettere per tenere il token corto:

| Claim | Nome | Cosa dice |
|---|---|---|
| `iss` | *issuer* | chi l'ha emesso (per una GitHub App, l'App ID) |
| `sub` | *subject* | di chi parla, di solito l'id di un utente |
| `aud` | *audience* | per chi è: un token per l'API A non deve valere per l'API B |
| `iat` | *issued at* | quando è stato emesso (timestamp Unix) |
| `nbf` | *not before* | da quando vale |
| `exp` | *expiration* | quando scade |
| `jti` | *JWT id* | un identificativo unico, per riconoscerlo (e rifiutarlo se torna due volte) |

Ogni servizio dice quali vuole. GitHub, per esempio, vuole `iss`, `iat` ed `exp`, con `exp` al
massimo 10 minuti nel futuro.

### Gli algoritmi: chiave condivisa o coppia di chiavi

Il campo `alg` dell'intestazione dice come è stata fatta la firma. Ci sono due famiglie.

**Chiave condivisa (HS256, HS384, HS512).** È un HMAC, come `Signer`: la stessa chiave segreta
firma e verifica. Va bene quando chi crea il token e chi lo controlla sono la stessa
organizzazione, perché entrambi devono avere il segreto.

**Coppia di chiavi (RS256, PS256, ES256, EdDSA, ...).** Si usano due chiavi legate tra loro:

- la **chiave privata** firma, e la tiene solo chi emette il token;
- la **chiave pubblica** verifica soltanto, e si può dare a chiunque.

È come una firma autografa: tutti possono confrontarla con quella sul documento d'identità, ma
solo tu sai farla. Con la tua GitHub App funziona così: GitHub ti fa scaricare la chiave privata
(il file `.pem`), tu firmi i JWT, GitHub li verifica con la pubblica, che tiene lui. Se qualcuno
ruba la chiave pubblica non può fare niente.

| Algoritmo | Chiavi | Note |
|---|---|---|
| `HS256` | un segreto condiviso | il più semplice; tutti quelli che verificano possono anche firmare |
| `RS256` | RSA | il più diffuso: GitHub, Google, molti servizi |
| `PS256` | RSA | come RS256, con un'imbottitura (*padding*) più moderna |
| `ES256` | curve ellittiche | chiavi e firme molto più corte di RSA |
| `EdDSA` | curve Ed25519 | il più moderno e veloce |

Il "256" è la dimensione dell'impronta (SHA-256); esistono anche le varianti 384 e 512.

### Firmati o cifrati: JWS e JWE

Quello descritto finora è un JWT **firmato**: il nome tecnico è **JWS** (*JSON Web Signature*). Si
legge, ma non si modifica. Esiste anche il JWT **cifrato**, **JWE** (*JSON Web Encryption*, RFC
7516), che nasconde il contenuto. Sono due cose diverse, con due specifiche diverse, e quasi
sempre, quando si dice "JWT", si intende quello firmato.

Un JWE non è "un JWS con il contenuto cifrato": ha **cinque** parti invece di tre.

<!-- test: translated -->
```text
<intestazione>.<chiave cifrata>.<nonce>.<testo cifrato>.<controllo>
```

| Parte | Cosa contiene |
|---|---|
| **intestazione** | i due algoritmi usati, per esempio `{"alg": "RSA-OAEP-256", "enc": "A256GCM"}` |
| **chiave cifrata** | la chiave con cui è cifrato il contenuto, a sua volta cifrata per il destinatario |
| **nonce** | il numero casuale della cifratura, come in [`Encrypter`](#comè-fatto-un-dato-cifrato) |
| **testo cifrato** | i claim, cifrati |
| **controllo** (*tag*) | ciò che fa rifiutare un token modificato; protegge anche l'intestazione |

Il motivo delle cinque parti è che un JWE usa **due chiavi**, e quindi **due algoritmi**:

1. il contenuto viene cifrato con una **chiave casuale**, nuova per ogni token, con l'algoritmo
   scritto in `enc` (`A256GCM`, `A128CBC-HS256`, ...);
2. quella chiave casuale viene cifrata con la **chiave del destinatario**, con l'algoritmo scritto
   in `alg` (`RSA-OAEP-256` con la sua chiave pubblica RSA, `ECDH-ES` con le curve ellittiche,
   `A256KW` con un segreto condiviso, `dir` per usare direttamente il segreto condiviso).

Così il contenuto, anche lungo, si cifra con AES, che è veloce, e solo la chiave piccola passa per
RSA o per le curve, che sono lente. Con una coppia di chiavi, nel JWE i ruoli sono **al contrario**
rispetto al JWS: **chi manda cifra con la chiave pubblica** del destinatario, e **solo il
destinatario decifra**, con la sua privata.

Le combinazioni di `alg` ed `enc` sono più di una decina, ognuna con i suoi dettagli: per questo
un JWE è molto più complicato di un JWS, da usare e da implementare.

### Perché PyJWT non li cifra

Con PyJWT e `cryptography` hai già tutti gli algoritmi necessari (AES, RSA, curve ellittiche),
eppure PyJWT non crea né legge i JWE. È una scelta dei suoi autori: PyJWT implementa **solo i
JWS** e fa bene quella cosa sola. Avere gli algoritmi non basta, perché un JWE è un **formato**
preciso: le cinque parti, le due chiavi, l'intestazione dentro il controllo di integrità, ogni
combinazione di algoritmi con le sue regole. Qualcuno deve implementarlo e verificarlo, e PyJWT
ha deciso di non farlo.

Per i JWE serve una libreria che implementa tutta la famiglia **JOSE** (*JSON Object Signing and
Encryption*: JWS, JWE, JWK, JWT), come **joserfc** (vedi [sotto](#i-jwt-cifrati-con-joserfc)).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Non cifrare a mano un JWT firmato</span>


L'idea "firmo con PyJWT e poi cifro il risultato con AES" sembra semplice, ma produce un
formato inventato: nessun altro sistema sa leggerlo, e decidi tu nonce, chiavi e ordine
delle operazioni, cioè proprio le cose in cui è facile sbagliare. Se il token deve uscire
dalla tua applicazione serve lo standard (un JWE, con joserfc); se resta dentro, c'è già
`Encrypter` (vedi sotto).

</div>
</div>

### Ti serve davvero un JWT cifrato?

Quasi mai. Prima di cifrare, controlla questi tre punti:

- **durante il viaggio** il token è già protetto da HTTPS: nessuno in mezzo lo legge;
- **se il problema è che il contenuto si legge** (dal browser, da chi riceve il token, nei log),
  di solito basta non metterci dati riservati: un id invece dell'email o del codice fiscale, e
  il resto si legge dal database;
- **molti servizi accettano solo JWT firmati**: la tua GitHub App, per esempio, vuole un JWS RS256,
  e un JWE lo rifiuterebbe.

| Situazione | Cosa usare |
|---|---|
| un altro sistema ti chiede un JWT (GitHub App, Google Cloud, Apple) | un JWS firmato, con **PyJWT** |
| servizi tuoi diversi, anche in linguaggi diversi, devono fidarsi degli stessi token | un JWS, di solito con una coppia di chiavi, con **PyJWT** |
| ricevi JWT firmati da un altro sistema (login con Google, Auth0, Keycloak) | **PyJWT**, verificando come in [Dove si sbaglia](#dove-si-sbaglia-la-verifica) |
| un altro sistema ti manda, o ti chiede, JWT **cifrati** | un JWE, con **joserfc**: è lo standard, e l'altro sistema lo capisce |
| il token lo crei e lo leggi solo tu, e basta che nessuno lo modifichi | **`Signer`** |
| il token lo crei e lo leggi solo tu, e il contenuto dev'essere anche segreto | **`Encrypter`**, con `encrypt_json` e `decrypt_json` |

### Un token segreto solo per la tua applicazione: `Encrypter`

Se il token non esce dalla tua applicazione, non serve un JWE: `Encrypter` dà già un dato cifrato
e autenticato, che nessuno legge e nessuno modifica. Non ha una scadenza propria come `Signer`:
la metti nei dati e la controlli tu.

<!-- test: run and compare -->
```python
import time

from remige.modules.security import Encrypter, Keys

encrypter = Encrypter(Keys("a-test-key-at-least-32-characters-long"))

token = encrypter.encrypt_json({"user": 7, "tax_code": "RSSMRA80A01H501U", "expires": int(time.time()) + 3600})
print("RSSMRA" in token)  # il codice fiscale non si vede

data = encrypter.decrypt_json(token)
print(data["tax_code"])
print("valid" if data["expires"] > time.time() else "expired")
```

```text
False
RSSMRA80A01H501U
valid
```

Non è un JWT: un altro sistema non saprebbe leggerlo. Per i token che restano tuoi è proprio
quello che vuoi.

### Le chiavi pubbliche che cambiano: JWKS e `kid`

Chi emette tanti token (Google, Microsoft, Auth0) cambia periodicamente le sue chiavi, e ne ha
più di una attiva. Pubblica allora le chiavi pubbliche a un indirizzo fisso, in un formato
chiamato **JWKS** (*JSON Web Key Set*), e scrive nell'intestazione di ogni token **quale** chiave
ha usato, nel campo `kid` (*key id*). Chi verifica scarica l'elenco, sceglie la chiave con quel
`kid` e controlla la firma. È la stessa idea di `APP_PREVIOUS_KEYS`, ma tra sistemi diversi.

### Dove si sbaglia: la verifica

**Creare** un JWT è semplice. **Verificarne** uno ricevuto è dove nascono i problemi di
sicurezza veri, perché il token arriva da fuori, e chi lo manda può scriverci quello che vuole,
**intestazione compresa**:

- **`"alg": "none"`**: lo standard prevede anche un JWT senza firma. Un verificatore che si fida
  del campo `alg` del token accetta un token falso con scritto "nessuna firma".
- **Confusione di algoritmo**: il server si aspetta RS256 e ha la chiave pubblica. L'attaccante
  manda un token HS256 firmato usando come "segreto" proprio la chiave pubblica, che è pubblica
  per definizione. Un verificatore ingenuo usa la chiave pubblica come segreto HMAC, e il token
  passa.
- **Claim non controllati**: una firma giusta non basta. Un token scaduto (`exp`), non ancora
  valido (`nbf`) o destinato a un'altra applicazione (`aud`) va rifiutato.

La regola che li evita tutti: **chi verifica decide gli algoritmi ammessi**, sempre, senza
leggerli dal token; e controlla `exp`, `nbf` e `aud`.

### In pratica, con PyJWT

[PyJWT](https://pyjwt.readthedocs.io/) è la libreria Python più usata per i JWT. Con l'extra
`crypto` supporta tutti gli algoritmi:

```bash
pip install "pyjwt[crypto]"
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">E python-jose, o le altre librerie?</span>


| Libreria | Cosa fa | Quando |
|---|---|---|
| **PyJWT** | JWT firmati, tutti gli algoritmi, JWKS | quasi sempre: la più usata, mantenuta, ed è quella della documentazione di FastAPI |
| **joserfc** | tutta la famiglia JOSE, compresi i JWT cifrati (JWE) | solo se ti servono i JWT cifrati |
| **python-jose** | come joserfc, ma più vecchia | da evitare in un progetto nuovo: aggiornata di rado e con problemi di sicurezza noti; FastAPI l'ha sostituita con PyJWT |

</div>
</div>

**Creare il JWT di una GitHub App** e scambiarlo con il token d'installazione, che si usa poi per
chiamare l'API di GitHub per un'ora:

```python
import json
import time
import urllib.request
from pathlib import Path

import jwt


def app_jwt(app_id: str, private_key: str) -> str:
    now = int(time.time())
    data = {"iss": app_id, "iat": now - 60, "exp": now + 540}  # (1)
    return jwt.encode(data, private_key, algorithm="RS256")


def installation_token(app_id: str, installation_id: int, private_key: str) -> str:
    request = urllib.request.Request(
        f"https://api.github.com/app/installations/{installation_id}/access_tokens",
        method="POST",
        headers={
            "Authorization": f"Bearer {app_jwt(app_id, private_key)}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request) as response:
        return json.load(response)["token"]


key = Path("github-app.private-key.pem").read_text()  # (2)
token = installation_token("123456", 7891011, key)
```

1.  `iat` un minuto nel passato, per tollerare un orologio del server un po' avanti rispetto a
    quello di GitHub; `exp` 9 minuti nel futuro, sotto il limite di 10.
2.  In produzione la chiave privata non sta in un file del repository: la leggi da un segreto,
    come `APP_KEY`.

**Verificare un JWT ricevuto**, fissando sempre gli algoritmi e il destinatario:

```python
import jwt


def user_from_token(token: str, public_key: str) -> str:
    try:
        data = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],  # mai letti dal token: solo quelli che ti aspetti
            audience="https://api.shop.example.com",
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.InvalidTokenError:  # firma, scadenza, destinatario: tutti gli errori
        raise PermissionError("Invalid token") from None
    return data["sub"]
```

Per le chiavi pubblicate in un JWKS, PyJWT ha `jwt.PyJWKClient(url)`, che le scarica e
sceglie quella del `kid` giusto.

### I JWT cifrati, con joserfc

Se un altro sistema ti chiede JWT cifrati, [joserfc](https://jose.authlib.org/) implementa tutta
la famiglia JOSE. Si dichiarano sempre gli algoritmi ammessi, come per la verifica con PyJWT:

```bash
pip install joserfc
```

```python
from joserfc import jwt
from joserfc.jwe import JWERegistry
from joserfc.jwk import RSAKey

# gli unici algoritmi accettati, per cifrare e per decifrare
REGISTRY = JWERegistry(algorithms=["RSA-OAEP-256", "A256GCM"])


def encrypt_for(public_key_pem: str, claims: dict[str, object]) -> str:
    """The sender encrypts with the recipient's PUBLIC key."""
    key = RSAKey.import_key(public_key_pem)
    return jwt.encode({"alg": "RSA-OAEP-256", "enc": "A256GCM"}, claims, key, registry=REGISTRY)


def decrypt(token: str, private_key_pem: str) -> dict[str, object]:
    """Only the recipient decrypts, with their PRIVATE key."""
    key = RSAKey.import_key(private_key_pem)
    return jwt.decode(token, key, registry=REGISTRY).claims
```

Un JWE nasconde i claim ma, come la cifratura di `Encrypter`, non dice chi l'ha creato: chiunque
abbia la tua chiave pubblica può cifrare un token per te. Se ti serve sapere anche **chi** lo
manda, lo standard prevede di firmare il JWT e poi cifrare il risultato (*JWT annidato*): si fa
con joserfc, seguendo le indicazioni dell'altro sistema.

### Perché Remige non ha un suo JWT

Remige avrebbe tutto il necessario: HMAC nella libreria standard e gli altri algoritmi in
`cryptography`, già presente con `remige[crypto]`. Ma un'implementazione dei JWT ha senso solo se
è **completa**: creare **e** verificare, tutti gli algoritmi, i claim, le chiavi JWKS, e per
essere davvero completa anche i JWE. Una metà (solo creare, o solo alcuni algoritmi) lascerebbe
le cose a metà proprio dove servono.

E la parte difficile è la **verifica**, dove nascono i problemi di sicurezza: anche PyJWT, usato
da milioni di progetti, ha avuto un errore di confusione di algoritmo (CVE-2022-29217), trovato e
corretto grazie a anni di uso. Un'implementazione nuova dentro Remige ripartirebbe da zero su
questo, e Remige vuole restare leggero e fare bene l'essenziale. Per questo i JWT restano alle
librerie specializzate: PyJWT per i firmati, joserfc per i cifrati. Per i token che restano dentro
la tua applicazione, `Signer` ed `Encrypter` fanno già tutto.

## Cosa non c'è

- **Login, sessioni e permessi**: li gestisce il framework web (FastAPI ha `Depends` e
  `OAuth2PasswordBearer`); `Hasher` e `Signer` sono i mattoni che usano.
- **Un'implementazione di JWT**: si usa PyJWT, come nel [§10](#10-jwt-token-che-capiscono-anche-gli-altri).
- **bcrypt e Argon2**: scrypt è nella libreria standard e altrettanto robusto.
- **Un `purpose` per `Encrypter`**: un valore cifrato per una colonna si decifra anche se qualcuno
  lo copia in un'altra colonna. Può farlo solo chi può già scrivere nel database; se due colonne
  cifrate non devono mai scambiarsi, metti dentro il valore a cosa serve
  (`encrypt_json({"iban": ...})`) e controllalo dopo aver decifrato.
