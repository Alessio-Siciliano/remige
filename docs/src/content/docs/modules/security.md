---
title: "Passwords, signing and encryption"
---

The `remige.modules.security` module protects sensitive data: your users' passwords, the links
you send by email, the secrets you store in the database. It's the topic where a mistake costs
the most, and also the one with the most new words: this page explains all of them, one at a
time, before using them.

If you're in a hurry, this is the gist:

| You need to... | Use | Section |
|---|---|---|
| store a password and check it at login | `Hasher` | [§2](#2-passwords-hasher) |
| send a link nobody can forge (email confirmation, password reset, invitation) | `Signer` | [§4](#4-signed-links-and-tokens-signer) |
| store data you must read back but nobody must see (an external service's token, an IBAN) | `Encrypter` | [§5](#5-encrypted-data-encrypter) |

`Signer` and `Encrypter` need a secret key, `APP_KEY` ([§3](#3-the-secret-key-app_key)).

## Enabling it

The module is **off** until you add `SecurityProvider` to the application's providers. In a project
created with `remige new` the list is `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, SecurityProvider

ENABLED_PROVIDERS = [
    SecurityProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

With `SecurityProvider` you can ask for `Hasher`, `Signer` and `Encrypter`, and `remige`
gets `key:generate`. `Signer` and `Encrypter` need `APP_KEY` (which `remige new` already writes
to `.env`). Without it, a service asking for one of the three stops with a message saying to
add `SecurityProvider`.

## 1. The concepts, before the code

Every term on this page, explained with an everyday example.

### Hash

A **hash** is a fingerprint of a text: from `"horse"` you always get the same fingerprint, but
from the fingerprint you **can't get back** to `"horse"`. It's one-way, like a meat grinder: the
steak becomes mince, the mince never becomes a steak again.

It's used for passwords because a password **never needs reading back**: at login it's enough to
compute the fingerprint of the one just typed and compare it with the stored one. If someone
steals the database, they find fingerprints, not passwords.

### Salt

If two users had the same password, they would have the same fingerprint: whoever stole the
database would notice, and could compare the fingerprints with a ready-made list of
"fingerprints of the most common passwords". The **salt** is a random piece, different for every
password, mixed with the password before computing the fingerprint. That way the same password
gives a different fingerprint every time, and ready-made lists become useless. The salt isn't
secret: it's stored next to the fingerprint.

### Cost (why a password hash is slow on purpose)

Common hashes (SHA-256) are very fast: a computer computes billions per second. For passwords
that's a flaw, because whoever stole the fingerprints can try billions of passwords per second
until they find the right one. A **password** hash, like **scrypt** (Remige's), is slow and uses
memory **on purpose**: about 190 ms and 16 MB for each attempt. Someone logging in doesn't notice;
for someone trying billions of passwords it becomes a wall. The **cost** decides how slow it is.

### Secret key

A **key** is a password for machines: a random sequence only your application knows. With the
key you sign and encrypt; without it, you can do neither. In Remige it's the `APP_KEY` setting.

### Signature (HMAC)

A **signature** is a wax seal: it doesn't hide the letter, but if someone opens it and changes
it, the seal breaks and you notice. Technically it's an **HMAC**: a fingerprint of the content
computed **together with the secret key**. Without the key, nobody can compute the right
signature for different content.

It's used for links: "password reset for user 7, valid until 3 pm". Anyone can read it, but
nobody can turn it into "user 8" or "until tomorrow".

### Encryption

**Encryption** is a safe: the content can't be seen, and only whoever has the key opens it
again. Unlike a hash you can go back (with the key); unlike a signature the content is hidden.
Remige uses **AES-GCM**, which is also **authenticated**: if someone changes the encrypted data,
decryption fails instead of returning garbage.

### Nonce

A **nonce** (*number used once*) is a random number used only once for each encryption. It makes
the same text, encrypted twice, give two different results: someone looking at the database
can't tell that two rows hold the same secret. Like the salt, it isn't secret and is stored with
the encrypted data.

### Token

A **token** is a piece of text carrying data, meant to travel: in a link, in a cookie, in an HTTP
header. `Signer`'s tokens are signed, `Encrypter`'s are encrypted.

### Base64

The results of signatures and encryption are arbitrary bytes, which can't go into a link.
**Base64** rewrites them using only letters, digits, `-` and `_`. **It isn't protection**: anyone
decodes it in a moment. Remige uses the "URL-safe" variant, without trailing `=`, and reads back
only what it writes: a text with `=`, `+`, `/`, spaces or accents is invalid, so every value has
exactly one text.

### `purpose`

The **purpose** of a signed token: `"reset-password"`, `"confirm-email"`, `"invite"`. It's part of
the signature, so a token signed for one purpose isn't valid for another. Without it, an email
confirmation token containing `{"id": 7}` could be used as a password reset token with the same
data.

### Expiry

A signed token can have an **expiry**: after it, the token is rejected even if the signature is
right. A reset link valid for an hour is far less dangerous than one valid forever.

### Key rotation

**Rotating** a key means replacing it with a new one without breaking what's there: the new one
signs and encrypts, the old ones stay valid only for **reading back**, as long as they're needed.

### Derived keys (HKDF)

Using the same key for signing and for encrypting is bad practice. **HKDF** is the standard way
to derive, from one key, other independent keys: Remige derives one for `Signer` and one for
`Encrypter`. You manage a single `APP_KEY`.

### Constant time

Comparing two signatures character by character and stopping at the first difference is
dangerous: someone measuring precisely how long the answer takes learns how many characters they
guessed, and guesses the signature one piece at a time (a *timing attack*). Remige always compares
**in constant time**: the comparison takes the same time, right or wrong.

## 2. Passwords: `Hasher`

### The first example

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import Hasher

config = Config({"DATABASE_URL": "sqlite:///:memory:", "HASH_SCRYPT_N": "1024"})
app = Application(providers=[SecurityProvider], config=config)
hasher = app.resolve(Hasher)

stored = hasher.hash("correct-horse-battery-staple")  # this goes in the database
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

- `hash` computes the fingerprint to store;
- `verify` says whether a password matches a stored fingerprint: a single different capital
  letter is enough to give `False`;
- the same password gives two different fingerprints: that's the salt.

(`HASH_SCRYPT_N=1024` makes the example fast; in production you keep the default, see below.)

### What the stored hash looks like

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

`$scrypt$n=1024,r=8,p=5$<salt>$<fingerprint>`: the algorithm, the cost parameters, the salt (16
random bytes, in base64) and the fingerprint (32 bytes, in base64). Everything needed to check
the password is in the string itself: even if one day you change the cost, passwords stored
earlier are checked with **their own** parameters. In the database a 100-character text column
is enough (with the default cost the string is 90 long).

### `Hasher(n=16384, r=8, p=5)`

You don't usually build it yourself: you ask for it in the constructor, and `SecurityProvider`
creates it with `n` taken from `HASH_SCRYPT_N`. The three parameters are scrypt's:

| Parameter | Default | What it decides |
|---|---|---|
| `n` | `16384` | the **cost**: how much work scrypt does. It must be a power of 2, between `1024` and `262144`. Doubling it doubles time and memory |
| `r` | `8` | the size of the blocks it works on, from 1 to 64. The memory used is about `128 × n × r` bytes: with the defaults, 16 MB; never more than 256 MB |
| `p` | `5` | how many independent computations it runs in sequence, from 1 to 16: it multiplies the time, not the memory |

The defaults are one of the settings [OWASP recommends](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#scrypt)
for scrypt: as strong as `n=131072` with `p=1`, but with 16 MB per hash instead of 128.

Values outside those limits (an `n` that isn't a power of 2, more than 256 MB) raise
`ConfigError` right at construction: the application doesn't start with a wrong cost. In
practice you only change `n`, with `HASH_SCRYPT_N`:

| `HASH_SCRYPT_N` | Time and memory per hash | When |
|---|---|---|
| `1024` | ~10 ms, 1 MB | only in tests |
| `16384` (default) | ~190 ms, 16 MB | production |
| `32768`, `65536` | ~400-800 ms, 32-64 MB | if the server has memory and logins are few |

Remember that every login in progress uses that memory: with `65536` (64 MB) and 20 logins at
once you need 1.3 GB. To change `r` or `p` as well, register your own `Hasher` in a provider:

```python title="providers/app_provider.py"
class AppProvider(ServiceProvider):
    def register(self) -> None:
        self.app.singleton(Hasher, lambda: Hasher(n=32768, r=8, p=3))
```

### The methods

| Function | Async | What it does |
|---|---|---|
| `Hasher(n=16384, r=8, p=5)` | — | the password hasher, with scrypt's cost parameters; wrong ones raise `ConfigError` |
| `hash(password)` | — | the string to store in the database: different every time, because of the random salt |
| `verify(password, hashed)` | — | `True` if `password` matches `hashed`; with `hashed=None` it computes a hash anyway and returns `False`. Raises `ValueError` if `hashed` isn't a hash of `hash` |
| `needs_rehash(hashed)` | — | `True` if `hashed` uses parameters other than the current ones: recompute it at login |

Each one in detail:

### `hash(password) → str`

| Parameter | What it is |
|---|---|
| `password` | the plain-text password, as the user typed it (`str`, accents and emoji included) |

Returns the string to store. It generates a new salt on every call, so the result always
changes. It raises no exceptions: even a text with half of a surrogate pair (`"\ud800"`, which
JSON can carry) is a password like the others.

### `verify(password, hashed) → bool`

| Parameter | What it is |
|---|---|
| `password` | the password typed now, at login |
| `hashed` | the string `hash` returned when the user signed up, or `None` if the user doesn't exist |

Returns `True` if they match. It redoes the computation with the salt and parameters written in
`hashed`, then compares in constant time.

**With `hashed=None`** it still computes a hash, and returns `False`. It looks wasteful, but
without it, login for an email that doesn't exist would answer in 1 ms and for a real email in
190 ms: by measuring the times, anyone could find out which emails are registered. This way both
answer in 190 ms.

**It raises `ValueError`** if `hashed` isn't a string produced by `hash` (for example a bcrypt
hash imported from another system, or a password stored in plain text by mistake), or if it has
absurd parameters (more than 256 MB of memory, or a cost that would block the server: someone who
can write into the database could put them there). That's not a wrong password: it's
wrong data in the database, and it must be fixed.

### `needs_rehash(hashed) → bool`

| Parameter | What it is |
|---|---|
| `hashed` | a stored hash |

`True` if it was computed with parameters different from this `Hasher`'s current ones. It
happens when you raise `HASH_SCRYPT_N`, or when Remige raises its default (`p` went from 1 to 5):
passwords stored earlier keep the old cost. The right
moment to update them is a successful login, the only time you have the password in plain text.
It raises `ValueError` in the same cases as `verify`.

### Sign-up and login, complete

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

1.  If the user doesn't exist you pass `None` instead of returning `False` straight away: the
    answer takes as long as for a real user.
2.  If the cost has changed, the hash is recomputed now that the password is in plain text.

## 3. The secret key: `APP_KEY`

### What it is and who uses it

`APP_KEY` is the key of `Signer` and `Encrypter`, and it also signs the jobs of
[`QUEUE_DRIVER=database`](queues.md#the-jobs-are-signed-app_key) and the values of
[`CACHE_DRIVER=database`](cache.md#the-values-are-signed-app_key). `Hasher` doesn't use it:
passwords don't need a key. Whoever knows it can sign valid links, read encrypted data and
queue jobs, so treat it like the database password: never in git, a different one for every
environment.

It must be at least 32 characters long, with at least 10 different characters (`"a" * 32` is long,
but it's no secret): a shorter or simpler key stops the startup with a `ConfigError`.
Without `APP_KEY` the application still starts (not everyone signs or encrypts), and only asking
for `Signer` or `Encrypter` gives the error (the `database` queue and cache, instead, stop the
startup):

```text
APP_KEY is missing, the key for signing and encrypting: create it with remige key:generate (or set it in the environment variables).
```

### `remige key:generate`

It creates a random key (32 bytes, written as 43 characters) and writes it to `.env`. A project
created with [`remige new`](../getting-started/installation.md#creating-a-project-remige-new)
already has one.

```text
$ remige key:generate
Key created and saved in .env (APP_KEY).
```

| Option | What it does | When |
|---|---|---|
| *(none)* | creates the key and writes it to `.env`; if there already is one, it **stops** and explains what to do | the first time |
| `--show` | prints a new key, **without touching** `.env` | for production: you copy it into the platform's secrets (Kubernetes, Cloud Run, GitHub Actions...) |
| `--rotate` | creates a new key; the old one moves to `APP_PREVIOUS_KEYS`, where it stays valid for reading back | to change it without breaking anything ([§6](#6-changing-the-key)) |
| `--force` | just replaces the key: links signed and data encrypted with the old one are no longer valid | if the key was stolen |

The three options can't be combined. If `.env` has an empty `APP_KEY=` line, the command fills
it; if the file doesn't exist, it creates it. If `APP_KEY` is also an environment variable, the
command warns you: the environment variable takes precedence over `.env`, so the key just
written wouldn't be used.

How it writes `.env`:

- **readable only by you**: a new `.env` is created with permissions `0600` (on Linux and macOS),
  because it holds the key and the passwords; on a shared server the other users can't read it.
  An existing `.env` keeps its permissions. `remige new` creates it the same way;
- **whole or not at all**: the new text goes into a temporary file in the same folder, which
  then takes the place of the old one in one step. If the write stops halfway (a full disk, a
  Ctrl+C), the old `.env` is still there, whole, with its key;
- **as the application reads it**: with `--rotate`, a key in quotes (`APP_KEY="..."`) or followed
  by a `# comment` goes into `APP_PREVIOUS_KEYS` without the quotes and the comment.

```text
$ remige key:generate
Error: APP_KEY is already in .env: changing it invalidates the signed links and makes the encrypted data unreadable. Use --rotate to keep the old one valid for reading, or --force to replace it.
$ remige key:generate --show
APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">One key per environment, never in git</span>


Development, test and production each have their own key. In production it doesn't live
in a file in the repository: you set it as an environment variable or as a platform
secret. `.env.example` only contains an empty `APP_KEY=`. If you lose the key, signed links
stop working (not a big deal: you send new ones) but **encrypted data is lost forever**:
keep it in a safe place too, such as a password manager.

</div>
</div>

### In Kubernetes (GKE): the key in a Secret

In a container there's no `.env` to edit, and there shouldn't be: the key arrives as an
**environment variable**, which for Remige takes precedence over `.env`. In Kubernetes the
right place for a secret value is a **Secret**.

**1. Create the key and the Secret** (from your computer, once):

```text
$ remige key:generate --show
APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
$ kubectl create secret generic shop-keys \
    --from-literal=APP_KEY=hJ3kQ9zV1m0yT8rX2pL5wN7cB4dF6gA0sE2uI9oK1jM
secret/shop-keys created
```

**2. Pass it to the container** in the Deployment, with `secretKeyRef`: the value doesn't
appear in the YAML, so the YAML can live in the repository.

```yaml title="web.yaml (an excerpt)"
containers:
  - name: web
    image: europe-docker.pkg.dev/my-project/app/shop:1.4.0
    env:
      - name: APP_ENV
        value: production
      - name: APP_KEY
        valueFrom:
          secretKeyRef: {name: shop-keys, key: APP_KEY}
      - name: APP_PREVIOUS_KEYS          # optional: only there during a key change
        valueFrom:
          secretKeyRef: {name: shop-keys, key: APP_PREVIOUS_KEYS, optional: true}
```

Put the same lines in the worker's and the scheduler's Deployment: **every** process must have
the same key, otherwise a link signed by the web app doesn't verify in the worker. (If the
Secret already holds all the settings, `envFrom: [{secretRef: {name: ...}}]` passes them all
at once.)

**3. To change it** ([§6](#6-changing-the-key)), you update the Secret and restart:
environment variables are read only when the container starts, so a changed Secret isn't
enough on its own.

```text
$ remige key:generate --show
APP_KEY=Zq81nVt...the-new-one
$ kubectl create secret generic shop-keys \
    --from-literal=APP_KEY=Zq81nVt...the-new-one \
    --from-literal=APP_PREVIOUS_KEYS=hJ3kQ9zV...the-old-one \
    --dry-run=client -o yaml | kubectl apply -f -
$ kubectl rollout restart deployment/shop-web deployment/shop-worker
```

During the restart, pods with the old key and pods with the new one live side by side: that's
fine, because the new ones still read the old key (`APP_PREVIOUS_KEYS`). When the links signed
with the old key have expired, remove `APP_PREVIOUS_KEYS` from the Secret the same way, and
restart.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">With Google Secret Manager</span>


If you keep your secrets in Secret Manager, there's no need to copy them by hand: the
Secret Manager CSI driver for GKE, or External Secrets Operator, syncs them into a
Kubernetes Secret, and the Deployment stays the same. Nothing changes for Remige: it always
gets an environment variable.

</div>
</div>

### `Keys(current, previous=())`

`Signer` and `Encrypter` receive the keys in a `Keys` object, which `SecurityProvider` creates
from `APP_KEY` and `APP_PREVIOUS_KEYS`. You only build it by hand in tests or scripts:

| Parameter or attribute | What it is |
|---|---|
| `current` | the current key (`APP_KEY`): signing and encrypting use this one |
| `previous` | the old keys (`APP_PREVIOUS_KEYS`), in a tuple: valid only for reading back |
| `all` | all of them, the current one first |
| `derive(purpose)` | the keys derived with HKDF for a purpose, one per key: used by `Signer` (`"remige:signing"`) and `Encrypter` (`"remige:encryption"`) |

Any key shorter than 32 characters, or with fewer than 10 different characters, raises
`ConfigError`. `repr(keys)` doesn't show them, only how many old ones there are
(`Keys(1 previous)`): a `repr` ends up in logs and error reports, the keys must not.

## 4. Signed links and tokens: `Signer`

### The first example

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
    ("f" + token[1:], "reset-password"),  # changed: one different letter
    (token, "confirm-email"),  # genuine, but for something else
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

`dumps` signs the data, `loads` reads it back and checks the signature. A token changed by even
one letter, or used for a different purpose, is rejected.

### What a signed token looks like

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

Three parts separated by dots:

1. **the content**, in base64: anyone can decode it, as you can see. Signed does **not** mean
   secret;
2. **the expiry**, in seconds since 1 January 1970 (a *Unix timestamp*): here
   `1800000000 + 3600`. Empty if the token doesn't expire;
3. **the signature**: the HMAC-SHA256 of purpose, content and expiry, computed with the key.
   Change even one character of the first two parts, or the purpose, and the signature no longer
   matches.

The token only contains letters, digits, `-`, `_` and `.`: it goes into a link as it is. Its
length grows with the data: keep the data small (an id, not the whole user).

### `Signer(keys, clock=time.time)`

You usually ask for it in the constructor and `SecurityProvider` creates it (it needs
`APP_KEY`).

| Parameter | What it is |
|---|---|
| `keys` | the keys, a [`Keys`](#keyscurrent-previous) object |
| `clock` | the function that gives the current time in seconds (Unix timestamp). You only change it in tests, to test expiry without waiting ([§8](#8-in-tests)) |

### The four methods

| Function | Async | What it does |
|---|---|---|
| `Signer(keys, clock=time.time)` | — | signs with the current key and accepts the previous ones; `clock` replaces the time in tests |
| `sign(value, *, purpose, expires_in=None)` | — | the signed token of a string (`str`), valid for `expires_in` (seconds or `timedelta`; `None`: forever) |
| `unsign(token, *, purpose)` | — | the string signed with `sign`; raises `SignatureExpired` or `BadSignature` |
| `dumps(data, *, purpose, expires_in=None)` | — | like `sign`, for JSON data: dictionaries, lists, numbers, strings, `True`/`False`/`None` |
| `loads(token, *, purpose)` | — | like `unsign`, for the tokens of `dumps` |

`dumps` and `loads` are `sign` and `unsign` plus the conversion to JSON: use `dumps` when you
have more than one value (`{"id": 7, "role": "admin"}`), `sign` for a single string (an email, a
session id). Dates, `Decimal` and your own objects aren't JSON: convert them first
(`date.isoformat()`).

The parameters:

| Parameter | What it is |
|---|---|
| `value` / `data` | what to sign |
| `token` | the string returned by `sign` or `dumps` |
| `purpose` | **required**, keyword-only: the token's purpose. Any non-empty string without the NUL character (`\x00`), the same when you sign and when you read back. An empty `purpose` raises `ValueError` |
| `expires_in` | how long until it expires: seconds (`3600`) or a `timedelta` (`timedelta(hours=1)`). `None` (the default): it never expires. A negative value creates an already expired token |

### The exceptions

| Exception | When |
|---|---|
| `SignatureExpired` | the signature is right, but the expiry has passed (`Token expired.`) |
| `BadSignature` | the token was changed, is fake, is malformed (characters `sign` never writes too, like an accent or a space from a URL), was signed with a key that's gone, or the purpose is another one (`Invalid signature.` or `Invalid token.`) |

`SignatureExpired` is a special case of `BadSignature`: a single `except BadSignature` catches
both. You only need two if you want to answer differently:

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
        except SignatureExpired:  # the special case first
            return "The link has expired: ask for a new one."
        except BadSignature:
            return "The link isn't valid."
```

Both also derive from `ValueError`: a bad token is a wrong value coming from outside, not a
failure of the application.

### A link that works only once

A signed token is valid until it expires, **even after it's been used**: someone finding an old
reset link in a mailbox could reuse it. To make it single-use, put in the data something that
**changes when the link is used**: for a reset, the end of the current password hash. After the
reset the hash is different, and the old link no longer matches.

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
    fingerprint = user["password"][-10:]  # changes when the password changes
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

For an email confirmation the same trick works with the user's state: the token contains
`"confirmed": false`, and after the confirmation it no longer matches.

### A signed cookie

A cookie can be forged too, because the browser writes it. Signed, the server notices every
change:

```python
def preferences_cookie(self, preferences: dict[str, str]) -> str:
    return self.signer.dumps(preferences, purpose="preferences-cookie")


def read_preferences(self, cookie: str | None) -> dict[str, str]:
    if cookie is None:
        return {}
    try:
        return self.signer.loads(cookie, purpose="preferences-cookie")
    except BadSignature:
        return {}  # edited by hand: back to the defaults
```

## 5. Encrypted data: `Encrypter`

### When you need it

When a piece of data must be stored and **read back**, but nobody should be able to read it in
the database or in a backup: an access token for an external service, an IBAN, a confidential
note. Passwords **no**: they're never read back, you use `Hasher`.

`Encrypter` is the only service in the module with a dependency, because Python's standard
library has no cipher (and writing one by hand is never a good idea):

```bash
pip install "remige[crypto]"
```

Without it, asking for `Encrypter` gives the error
`Encrypter needs cryptography: pip install "remige[crypto]".`

### The first example

<!-- test: run and compare -->
```python
from remige import Application, Config, SecurityProvider
from remige.modules.security import DecryptionError, Encrypter

config = Config({"DATABASE_URL": "sqlite:///:memory:", "APP_KEY": "a-test-key-at-least-32-characters-long"})
app = Application(providers=[SecurityProvider], config=config)
encrypter = app.resolve(Encrypter)

encrypted = encrypter.encrypt("sk_live_51H8xyz")  # this goes in the database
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

### What encrypted data looks like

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

Inside there are, in base64:

1. **the nonce**, 12 random bytes: that's why the same text encrypted twice gives two different
   results;
2. **the encrypted text**, as long as the original text (in UTF-8 bytes);
3. **the check** (*tag*), 16 bytes: it's what makes changed data get rejected.

The result is about a third longer than the text, plus 38 characters: for a column, plan for
`(maximum text length × 1.4) + 40`, or use a `TEXT` type.

### `Encrypter(keys)`

| Parameter | What it is |
|---|---|
| `keys` | the keys, a [`Keys`](#keyscurrent-previous) object. It encrypts with the current one, and decrypts by trying them all |

If `cryptography` isn't installed, construction raises `ConfigError`.

### The four methods

| Function | Async | What it does |
|---|---|---|
| `Encrypter(keys)` | — | encrypts with the current key and decrypts by trying them all; without `cryptography` it raises `ConfigError` |
| `encrypt(value)` | — | encrypts a string (`str`); the result changes on every call, because of the random nonce |
| `decrypt(token)` | — | the original string; raises `DecryptionError` |
| `encrypt_json(data)` | — | like `encrypt`, for JSON data (dictionaries, lists, numbers, strings) |
| `decrypt_json(token)` | — | like `decrypt`, for data from `encrypt_json` |

`decrypt` and `decrypt_json` raise **`DecryptionError`** (which also derives from `ValueError`)
if the data:

- isn't the base64 `encrypt` writes (with `=`, `+`, `/` or spaces too), or is too short to be
  encrypted data (`Invalid encrypted text.`);
- was changed, even by one character;
- was encrypted with a key that's neither `APP_KEY` nor in `APP_PREVIOUS_KEYS`
  (`Can't decrypt: the data was changed, or encrypted with another key.`).

### A complete example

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
<span class="title">You can't search encrypted data</span>


Since every encryption gives a different result, `WHERE token = ...` finds nothing. Only
encrypt data you read by id, never data you search on.

</div>
</div>

## 6. Changing the key

You change a key if it ended up where it shouldn't (a log, a repository, a former colleague), or
out of habit, from time to time. There are two ways.

### Without breaking anything: `--rotate`

```text
$ remige key:generate --rotate
New key in APP_KEY; the old one is in APP_PREVIOUS_KEYS.
Remove it from there when the links signed with the old one have expired.
```

```ini title=".env"
APP_KEY=the-new-key...
APP_PREVIOUS_KEYS=the-old-key...
```

From then on:

- every **new** signature and encryption uses `APP_KEY`;
- links signed and data encrypted with a key in `APP_PREVIOUS_KEYS` **can still be read**;
- you can have several old keys, separated by commas; `--rotate` puts the most recent first.

The old keys must be removed, sooner or later:

- **for signed links** it's enough to wait for their longest expiry (an hour, a day), then
  remove the key;
- **for the jobs of the `database` queue** wait until the queue no longer holds jobs queued
  before the change (the cache doesn't matter: a value it can no longer read is computed again);
- **for encrypted data** it isn't: it stays encrypted with the old key until you re-encrypt it.
  Before removing the key, read it back and write it again:

```python
def reencrypt_all(self) -> None:
    for row in self.db.fetch_all("SELECT id, token FROM integrations"):
        new = self.encrypter.encrypt(self.encrypter.decrypt(row["token"]))  # reads with the old, writes with the new
        self.db.table("integrations").where("id", row["id"]).update({"token": new})
```

### Straight away: `--force`

If the key was **stolen**, you don't keep it valid even for reading: `--force` replaces it, and
links signed with the old one stop working straight away, and so do the jobs queued with it
(they go among the failed jobs). Data encrypted with the old one,
though, can no longer be read: re-encrypt it first with `--rotate` and the script above, then
remove the old key from `APP_PREVIOUS_KEYS`.

In production, where the key lives in the platform's secrets, the procedure is the same by hand:
`remige key:generate --show` for the new one, the old one in `APP_PREVIOUS_KEYS`, then a restart ([the steps in Kubernetes](#in-kubernetes-gke-the-key-in-a-secret)).

## 7. Settings

| Setting | Default | What it does |
|---|---|---|
| `APP_KEY` | none | the key for signing and encrypting, at least 32 characters, 10 of them different (`remige key:generate`). `Signer`, `Encrypter` and the `database` queue and cache need it |
| `APP_PREVIOUS_KEYS` | none | the old keys, separated by commas: valid only for reading back |
| `HASH_SCRYPT_N` | `16384` | the scrypt cost for passwords, a power of 2 between `1024` and `262144` |

An `APP_KEY` (or a key in `APP_PREVIOUS_KEYS`) that is too short or too simple, or a wrong `HASH_SCRYPT_N`,
stops the startup with a `ConfigError`: better now than at the first login.

`SecurityProvider` registers the three services as `app_singleton` (one for the whole
application) and adds the `key:generate` command. It has to be enabled: see [Enabling it](#enabling-it).

## 8. In tests

Two settings make tests simple and fast: any key, as long as it's long enough, and the minimum
cost for passwords.

```python title="tests/conftest.py"
config = Config(
    {
        "APP_KEY": "a-key-only-for-tests-at-least-32-characters-long",
        "HASH_SCRYPT_N": "1024",  # passwords that are quick to compute
        # ... the other test settings
    }
)
```

A project created with `remige new` already has them. To test expiry without waiting, build a
`Signer` with a fake clock: a function that returns the time you decide.

<!-- test: run and compare -->
```python
from remige.modules.security import Keys, SignatureExpired, Signer

now = [1_800_000_000.0]
signer = Signer(Keys("a-test-key-at-least-32-characters-long"), clock=lambda: now[0])

token = signer.sign("ada@example.com", purpose="confirm-email", expires_in=3600)
now[0] += 3599  # 59 minutes and 59 seconds later
print(signer.unsign(token, purpose="confirm-email"))
now[0] += 1  # exactly one hour later
try:
    signer.unsign(token, purpose="confirm-email")
except SignatureExpired as error:
    print(error)
```

```text
ada@example.com
Token expired.
```

## 9. Frequently asked questions

**Can I use `Signer` or `Encrypter` for passwords?** No. Passwords are never read back, and a
slow hash like scrypt is made precisely to resist someone making billions of attempts. An
encrypted password, with the key stolen along with the database, is read in a moment.

**Can I use `Hasher` for other things?** It's meant for short texts chosen by people. For the
fingerprint of a file or a piece of data use `hashlib.sha256`, which is fast.

**Does a signed token hide the data?** No: it can be read by decoding the base64. If the data is
confidential, put only a reference in it (an id), or encrypt it with `Encrypter`.

**What happens if I lose `APP_KEY`?** Passwords don't change (they don't use it). Signed links
stop working: you send new ones. Encrypted data, on the other hand, is **lost**: there's no way
to recover it. Keep the production key in a safe place too.

**Can several applications share the same key?** Yes, if they must read the same tokens (an API
and a worker of the same project). Different applications had better have different keys: if one
is compromised, the other stays safe.

## 10. JWT: tokens other systems understand

### What a JWT is

A `Signer` token is read only by your application: the format is Remige's, and only your
application has the key. Sometimes, though, the token has to travel **between different
systems**: you create it and GitHub checks it, or Google creates it and you check it. Then you
need a format everyone knows, in every language: the **JWT** (*JSON Web Token*, pronounced "jot",
standard RFC 7519).

A JWT is built like a `Signer` token: three base64 parts, separated by dots.

```text
eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJpYXQiOjE4MDAwMDAwMDAsImV4cCI6MTgwMDAwMDU0MCwiaXNzIjoiMTIzNDU2In0.<signature>
```

| Part | Decoded | What it says |
|---|---|---|
| **header** | `{"alg": "RS256", "typ": "JWT"}` | which algorithm it's signed with |
| **payload** | `{"iat": 1800000000, "exp": 1800000540, "iss": "123456"}` | the data: who issues it, when, until when |
| **signature** | bytes | the signature of header and payload |

As with `Signer`, the payload **can be read** (it's only base64) but can't be changed without
breaking the signature.

### The standard fields (*claims*)

The payload's fields are called *claims*. You can add your own, but some have a name and meaning
fixed by the standard, with three letters to keep the token short:

| Claim | Name | What it says |
|---|---|---|
| `iss` | *issuer* | who issued it (for a GitHub App, the App ID) |
| `sub` | *subject* | who it's about, usually a user id |
| `aud` | *audience* | who it's for: a token for API A must not be valid for API B |
| `iat` | *issued at* | when it was issued (Unix timestamp) |
| `nbf` | *not before* | from when it's valid |
| `exp` | *expiration* | when it expires |
| `jti` | *JWT id* | a unique id, to recognise it (and reject it if it comes back twice) |

Each service says which ones it wants. GitHub, for example, wants `iss`, `iat` and `exp`, with
`exp` at most 10 minutes in the future.

### The algorithms: a shared key or a key pair

The header's `alg` field says how the signature was made. There are two families.

**Shared key (HS256, HS384, HS512).** It's an HMAC, like `Signer`: the same secret key signs and
verifies. It's fine when whoever creates the token and whoever checks it are the same
organisation, because both must have the secret.

**Key pair (RS256, PS256, ES256, EdDSA, ...).** Two linked keys are used:

- the **private key** signs, and only the token's issuer holds it;
- the **public key** only verifies, and can be given to anyone.

It's like a handwritten signature: anyone can compare it with the one on your ID card, but only
you can produce it. Your GitHub App works this way: GitHub lets you download the private key (the
`.pem` file), you sign the JWTs, GitHub verifies them with the public key, which it keeps. Someone
stealing the public key can't do anything.

| Algorithm | Keys | Notes |
|---|---|---|
| `HS256` | a shared secret | the simplest; everyone who verifies can also sign |
| `RS256` | RSA | the most widespread: GitHub, Google, many services |
| `PS256` | RSA | like RS256, with a more modern *padding* |
| `ES256` | elliptic curves | much shorter keys and signatures than RSA |
| `EdDSA` | Ed25519 curves | the most modern and fastest |

The "256" is the size of the fingerprint (SHA-256); there are also 384 and 512 variants.

### Signed or encrypted: JWS and JWE

What's described so far is a **signed** JWT: the technical name is **JWS** (*JSON Web
Signature*). It can be read, but not changed. There's also the **encrypted** JWT, **JWE** (*JSON
Web Encryption*, RFC 7516), which hides the content. They're two different things, with two
different specifications, and almost always, when people say "JWT", they mean the signed one.

A JWE isn't "a JWS with encrypted content": it has **five** parts instead of three.

<!-- test: translated -->
```text
<header>.<encrypted key>.<nonce>.<ciphertext>.<check>
```

| Part | What it contains |
|---|---|
| **header** | the two algorithms used, for example `{"alg": "RSA-OAEP-256", "enc": "A256GCM"}` |
| **encrypted key** | the key the content is encrypted with, itself encrypted for the recipient |
| **nonce** | the encryption's random number, as in [`Encrypter`](#what-encrypted-data-looks-like) |
| **ciphertext** | the claims, encrypted |
| **check** (*tag*) | what makes a changed token get rejected; it also protects the header |

The reason for the five parts is that a JWE uses **two keys**, and therefore **two algorithms**:

1. the content is encrypted with a **random key**, new for every token, with the algorithm
   written in `enc` (`A256GCM`, `A128CBC-HS256`, ...);
2. that random key is encrypted with the **recipient's key**, with the algorithm written in
   `alg` (`RSA-OAEP-256` with their RSA public key, `ECDH-ES` with elliptic curves, `A256KW` with
   a shared secret, `dir` to use the shared secret directly).

That way the content, even if long, is encrypted with AES, which is fast, and only the small key
goes through RSA or the curves, which are slow. With a key pair, in a JWE the roles are
**reversed** compared with a JWS: **the sender encrypts with the recipient's public key**, and
**only the recipient decrypts**, with their private key.

There are more than ten combinations of `alg` and `enc`, each with its own details: that's why a
JWE is much more complicated than a JWS, both to use and to implement.

### Why PyJWT doesn't encrypt them

With PyJWT and `cryptography` you already have every algorithm needed (AES, RSA, elliptic
curves), yet PyJWT neither creates nor reads JWEs. It's its authors' choice: PyJWT implements
**only JWS** and does that one thing well. Having the algorithms isn't enough, because a JWE is a
precise **format**: the five parts, the two keys, the header inside the integrity check, every
combination of algorithms with its own rules. Someone has to implement and verify it, and PyJWT
decided not to.

For JWEs you need a library implementing the whole **JOSE** family (*JSON Object Signing and
Encryption*: JWS, JWE, JWK, JWT), such as **joserfc** (see [below](#encrypted-jwts-with-joserfc)).

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Don't encrypt a signed JWT by hand</span>


The idea "I sign with PyJWT and then encrypt the result with AES" looks simple, but it
produces an invented format: no other system can read it, and you decide nonce, keys and the
order of operations, which are exactly the things that are easy to get wrong. If the token
must leave your application you need the standard (a JWE, with joserfc); if it stays inside,
there's already `Encrypter` (see below).

</div>
</div>

### Do you really need an encrypted JWT?

Hardly ever. Before encrypting, check these three points:

- **in transit** the token is already protected by HTTPS: nobody in between can read it;
- **if the problem is that the content can be read** (by the browser, by whoever receives the
  token, in the logs), it's usually enough not to put confidential data in it: an id instead of
  the email or tax code, and the rest is read from the database;
- **many services only accept signed JWTs**: your GitHub App, for example, wants an RS256 JWS,
  and would reject a JWE.

| Situation | What to use |
|---|---|
| another system asks you for a JWT (GitHub App, Google Cloud, Apple) | a signed JWS, with **PyJWT** |
| several of your services, even in different languages, must trust the same tokens | a JWS, usually with a key pair, with **PyJWT** |
| you receive signed JWTs from another system (login with Google, Auth0, Keycloak) | **PyJWT**, verifying as in [Where things go wrong](#where-things-go-wrong-verification) |
| another system sends you, or asks you for, **encrypted** JWTs | a JWE, with **joserfc**: it's the standard, and the other system understands it |
| only your application creates and reads the token, and it's enough that nobody changes it | **`Signer`** |
| only your application creates and reads the token, and the content must also be secret | **`Encrypter`**, with `encrypt_json` and `decrypt_json` |

### A secret token only for your application: `Encrypter`

If the token doesn't leave your application, you don't need a JWE: `Encrypter` already gives you
encrypted and authenticated data, which nobody can read or change. It has no expiry of its own
like `Signer`: you put it in the data and check it yourself.

<!-- test: run and compare -->
```python
import time

from remige.modules.security import Encrypter, Keys

encrypter = Encrypter(Keys("a-test-key-at-least-32-characters-long"))

token = encrypter.encrypt_json({"user": 7, "tax_code": "RSSMRA80A01H501U", "expires": int(time.time()) + 3600})
print("RSSMRA" in token)  # the tax code can't be seen

data = encrypter.decrypt_json(token)
print(data["tax_code"])
print("valid" if data["expires"] > time.time() else "expired")
```

```text
False
RSSMRA80A01H501U
valid
```

It isn't a JWT: another system couldn't read it. For tokens that stay yours, that's exactly what
you want.

### Public keys that change: JWKS and `kid`

Issuers of many tokens (Google, Microsoft, Auth0) change their keys periodically, and have more
than one active. So they publish the public keys at a fixed address, in a format called **JWKS**
(*JSON Web Key Set*), and write in each token's header **which** key they used, in the `kid`
(*key id*) field. Whoever verifies downloads the list, picks the key with that `kid` and checks
the signature. It's the same idea as `APP_PREVIOUS_KEYS`, but between different systems.

### Where things go wrong: verification

**Creating** a JWT is simple. **Verifying** one you received is where the real security problems
arise, because the token comes from outside, and whoever sends it can write anything in it,
**header included**:

- **`"alg": "none"`**: the standard also allows a JWT without a signature. A verifier that
  trusts the token's `alg` field accepts a fake token saying "no signature".
- **Algorithm confusion**: the server expects RS256 and has the public key. The attacker sends
  an HS256 token signed using the public key itself as the "secret", and the public key is public
  by definition. A naive verifier uses the public key as the HMAC secret, and the token passes.
- **Unchecked claims**: a valid signature isn't enough. A token that has expired (`exp`), isn't
  valid yet (`nbf`) or is meant for another application (`aud`) must be rejected.

The rule that avoids all of them: **the verifier decides the allowed algorithms**, always,
without reading them from the token; and it checks `exp`, `nbf` and `aud`.

### In practice, with PyJWT

[PyJWT](https://pyjwt.readthedocs.io/) is the most used Python library for JWTs. With the
`crypto` extra it supports every algorithm:

```bash
pip install "pyjwt[crypto]"
```

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">What about python-jose, or the other libraries?</span>


| Library | What it does | When |
|---|---|---|
| **PyJWT** | signed JWTs, every algorithm, JWKS | almost always: the most used, maintained, and the one in FastAPI's documentation |
| **joserfc** | the whole JOSE family, encrypted JWTs (JWE) included | only if you need encrypted JWTs |
| **python-jose** | like joserfc, but older | avoid it in a new project: rarely updated and with known security issues; FastAPI replaced it with PyJWT |

</div>
</div>

**Creating a GitHub App's JWT** and exchanging it for the installation token, which you then use
to call GitHub's API for an hour:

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

1.  `iat` one minute in the past, to tolerate a server clock slightly ahead of GitHub's; `exp`
    9 minutes in the future, under the 10-minute limit.
2.  In production the private key isn't in a file in the repository: you read it from a
    secret, like `APP_KEY`.

**Verifying a JWT you received**, always fixing the algorithms and the audience:

```python
import jwt


def user_from_token(token: str, public_key: str) -> str:
    try:
        data = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],  # never read from the token: only the ones you expect
            audience="https://api.shop.example.com",
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.InvalidTokenError:  # signature, expiry, audience: every error
        raise PermissionError("Invalid token") from None
    return data["sub"]
```

For keys published in a JWKS, PyJWT has `jwt.PyJWKClient(url)`, which downloads them and picks
the one with the right `kid`.

### Encrypted JWTs, with joserfc

If another system asks you for encrypted JWTs, [joserfc](https://jose.authlib.org/) implements
the whole JOSE family. You always declare the allowed algorithms, as when verifying with PyJWT:

```bash
pip install joserfc
```

```python
from joserfc import jwt
from joserfc.jwe import JWERegistry
from joserfc.jwk import RSAKey

# the only algorithms accepted, for encrypting and for decrypting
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

A JWE hides the claims but, like `Encrypter`'s encryption, doesn't say who created it: anyone
with your public key can encrypt a token for you. If you also need to know **who** sends it, the
standard says to sign the JWT and then encrypt the result (a *nested JWT*): you do it with
joserfc, following the other system's instructions.

### Why Remige has no JWT of its own

Remige would have everything needed: HMAC in the standard library and the other algorithms in
`cryptography`, already there with `remige[crypto]`. But a JWT implementation only makes sense if
it's **complete**: creating **and** verifying, every algorithm, the claims, JWKS keys, and to be
truly complete, JWEs too. Half of it (only creating, or only some algorithms) would leave things
half done exactly where they matter.

And the hard part is **verification**, where security problems arise: even PyJWT, used by
millions of projects, had an algorithm confusion bug (CVE-2022-29217), found and fixed thanks to
years of use. A new implementation inside Remige would start from scratch on this, and Remige
wants to stay light and do the essentials well. That's why JWTs stay with the specialised
libraries: PyJWT for signed ones, joserfc for encrypted ones. For tokens that stay inside your
application, `Signer` and `Encrypter` already do everything.

## What isn't included

- **Login, sessions and permissions**: the web framework handles them (FastAPI has `Depends`
  and `OAuth2PasswordBearer`); `Hasher` and `Signer` are the building blocks they use.
- **A JWT implementation**: you use PyJWT, as in [§10](#10-jwt-tokens-other-systems-understand).
- **bcrypt and Argon2**: scrypt is in the standard library and just as robust.
- **A `purpose` for `Encrypter`**: a value encrypted for one column can be decrypted if someone
  copies it into another column. Only who can already write into the database can do it; if two
  encrypted columns must never be swapped, put what they are for inside the value
  (`encrypt_json({"iban": ...})`) and check it after decrypting.
