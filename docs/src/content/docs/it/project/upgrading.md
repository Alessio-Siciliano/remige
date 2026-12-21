---
title: Aggiornare Remige
---

Un aggiornamento porta correzioni e funzioni nuove, ma in alfa e in beta può anche cambiare
nomi che il tuo codice usa. Questa pagina mostra come aggiornare in pochi passi, senza
sorprese. Cosa promette ogni tipo di aggiornamento è in
[Versioni e compatibilità](compatibility.md).

## Quale versione hai

```bash
remige --version
```

<!-- test: translated -->
```text
Remige {{ remige_version }}
```

Le [novità](changelog.md) elencano tutti i rilasci, dal più recente: confrontale con la tua
versione.

## Aggiornare, passo per passo

1. **Leggi le novità** di tutte le versioni tra la tua e quella nuova. Cerca le sezioni
   **⚠️ Breaking changes**: ognuna dice cosa è cambiato e come aggiornare il tuo codice. Se non
   ce ne sono, l'aggiornamento non chiede modifiche.
2. **Aggiorna il pacchetto**, nel virtualenv del progetto:

    ```bash
    pip install --upgrade remige
    ```

    Con PostgreSQL tieni l'extra: `pip install --upgrade "remige[postgres]"`.
3. **Modifica il tuo codice** dove le sezioni ⚠️ Breaking changes lo chiedono.
4. **Lancia i test**: devono passare, e il **warnings summary** alla fine non deve avere
   `DeprecationWarning` (vedi [Deprecazioni](compatibility.md#deprecazioni)).
5. **Scrivi la versione che hai provato** nel `pyproject.toml`, così il server installa la
   stessa (vedi la sezione successiva).

## Scegliere quali versioni accettare

`remige new` scrive nel `pyproject.toml` `remige>=` seguito dalla versione che ha creato il
progetto: accetta qualsiasi rilascio più recente, anche uno che cambia l'API. In alpha e in
beta è più sicuro accettare solo la versione che hai provato, e aggiornare quando lo decidi tu:

```toml
dependencies = [
    "remige=={{ remige_version }}",
]
```

Dalla 1.0 in poi accetta tutta la major: ogni aggiornamento 1.x lascia funzionare il tuo codice.

```toml
dependencies = [
    "remige>=1.0,<2",
]
```

## Tornare indietro

Se qualcosa va storto, installa la versione che avevi prima (quella stampata da
`remige --version` al primo passo), poi cerca la causa nelle sezioni ⚠️ Breaking changes:

```bash
pip install "remige==<previous version>"
```
