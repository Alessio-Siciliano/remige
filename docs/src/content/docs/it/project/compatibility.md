---
title: Versioni e compatibilità
---

Ogni rilascio di Remige ha un numero di versione, come `0.1.0a15` o `1.4.2`. Questa pagina
spiega cosa promette quel numero: quali aggiornamenti si installano tranquilli e quali possono
chiedere modifiche al tuo codice. Come si aggiorna è in [Aggiornare Remige](upgrading.md).

## Leggere un numero di versione

Una versione ha tre numeri, **major.minor.patch**. Dalla 1.0 in poi Remige segue il
[versionamento semantico](https://semver.org/lang/it/): ogni numero dice quanto può cambiare
un aggiornamento.

| Aggiornamento | Esempio | Cosa può cambiare | Il tuo codice |
|---|---|---|---|
| **patch** | 1.4.1 → 1.4.2 | solo correzioni di bug | continua a funzionare |
| **minor** | 1.4 → 1.5 | funzioni nuove; nomi vecchi possono diventare *deprecati* (vedi sotto) | continua a funzionare |
| **major** | 1.x → 2.0 | nomi tolti o cambiati | può servire modificarlo: lo dice [Aggiornare Remige](upgrading.md) |

Prima della 1.0 ci sono le *pre-release*, con una lettera dopo i numeri:

- `a` è una **alfa**: `0.1.0a15` è la quindicesima alfa della 0.1.0;
- `b` è una **beta**: `0.1.0b1` è la prima beta.

## A che punto è Remige

| Fase | Versioni | Cosa promette |
|---|---|---|
| **Alfa** (oggi) | `0.1.0a1`, `0.1.0a2`, ... | niente: ogni rilascio può cambiare l'API |
| **Beta** | `0.1.0b1`, `0.1.0b2`, ... | l'API è quella pensata per la 1.0, ma un rilascio può ancora cambiarla |
| **Stabile** | `1.0.0` e successive | versionamento semantico, e una deprecazione prima di ogni rimozione |

In alfa e in beta ogni cambiamento che rompe il codice esistente è nelle
[novità](changelog.md), nella sezione **⚠️ Breaking changes** della sua versione, con il modo
di aggiornare il tuo codice.

## Cosa copre la promessa

La promessa copre l'**API pubblica**: tutto quello che il tuo codice tocca e che, se cambiasse,
lo romperebbe.

- i nomi che importi, documentati in questo sito (`from remige import Application`), con i
  loro parametri, valori restituiti ed eccezioni. Si importano da `remige`, `remige.asgi` o
  `remige.modules.<modulo>` (`from remige.modules.mail import Mailer`), e sono nel `__all__` di
  quel modulo;
- le impostazioni del `.env` (`MAIL_FROM`, `DATABASE_URL`, ...);
- i comandi e le loro opzioni (`remige migrate`, `remige migrate --pretend`).

Non copre:

- i nomi che iniziano con `_`, e tutto ciò che questo sito non documenta: sono interni e
  possono cambiare in qualsiasi rilascio;
- i percorsi di import più profondi (`remige.modules.database.schema`,
  `remige.modules.health.checks`): i file dentro un modulo possono essere riorganizzati;
- le classi che le pagine *Under the hood* nominano per spiegare come funziona un modulo dentro
  (i comandi, `MigrationCreator`, ...): ci sono per chi legge o modifica il codice di Remige;
- il testo dei messaggi (log, errori): leggili, non analizzarli con il codice;
- i bug: quando un bug viene corretto, il comportamento diventa quello documentato.

## Deprecazioni

Dalla 1.0 in poi un nome non sparisce mai di colpo. Quando qualcosa deve cambiare in un
rilascio 1.x:

1. arriva il nome nuovo, e quello vecchio **continua a funzionare** fino alla major successiva
   (2.0);
2. usare il nome vecchio emette un `DeprecationWarning` che dice cosa usare al suo posto e in
   quale versione il nome vecchio sparisce;
3. le novità lo elencano, e il nome vecchio viene tolto solo nella 2.0.

Quindi con `remige>=1.0,<2` nel tuo progetto ogni aggiornamento 1.x si installa senza toccare
il codice.

Python nasconde i `DeprecationWarning` che arrivano da una libreria, quindi non li vedi mentre
l'applicazione gira. pytest invece li mostra, alla fine dell'esecuzione, sotto **warnings
summary**, con la riga del tuo codice che usa il nome vecchio:

<!-- test: translated -->
```text
=============================== warnings summary ===============================
tests/test_orders.py::test_checkout
  app/orders.py:12: DeprecationWarning: remige.OldName is deprecated: use remige.NewName instead. It will be removed in Remige 2.0.
```

Per questo conviene lanciare i test dopo ogni aggiornamento: mostrano cosa cambiare prima che
la major lo tolga. Per un argomento rinominato il messaggio nomina la funzione:
`The argument 'old' of function() is deprecated: use 'new' instead. ...`.

Per essere sicuro di non perderne nessuno, rendi errori nei test le deprecazioni di Remige
(quelle delle altre librerie restano avvisi):

```toml title="pyproject.toml"
[tool.pytest.ini_options]
filterwarnings = ["error:.*removed in Remige:DeprecationWarning"]
```

Un test che usa un nome vecchio allora fallisce, con il messaggio e la riga da cambiare.

## Versioni di Python

Le versioni di Python supportate, e quando se ne aggiunge o se ne toglie una, sono in
[Installazione → Versioni di Python supportate](../getting-started/installation.md#versioni-di-python-supportate).
