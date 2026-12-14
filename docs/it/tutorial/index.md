---
title: Cosa costruiamo
---

# Tutorial: una newsletter, dalla prima riga alla produzione

Le guide di questo sito spiegano un modulo alla volta. Questo tutorial li mette insieme: passo
dopo passo costruisci **un'applicazione vera**, una newsletter, e alla fine la porti in
produzione. Ogni capitolo aggiunge un pezzo e finisce con qualcosa che puoi provare.

## Cosa fa la newsletter

- Chi vuole iscriversi chiama un'**API** con il suo indirizzo email.
- Remige gli manda un'**email con un link di conferma**, firmato perché nessuno possa
  falsificarlo. L'email parte da una **coda**: l'API risponde subito, senza aspettare il server
  di posta.
- Quando il link viene aperto, l'iscrizione è confermata e un **evento** manda un'email di
  benvenuto e aggiorna il numero degli iscritti, tenuto in una **cache**.
- Ogni lunedì un'**attività pianificata** manda al team un riepilogo della settimana.
- Un **comando** importa una lista di iscritti da un file CSV.
- **Log** e **controlli di salute** dicono come sta l'applicazione quando gira su un server.

## Un'applicazione, quattro processi

Un'applicazione Remige non è solo un sito. La newsletter è un unico codice che gira come
quattro tipi di processo, ognuno avviato con il suo comando:

| Processo | Comando | Cosa fa |
|---|---|---|
| Web | `uvicorn main:api` | risponde all'API |
| Worker | `remige queue:work` | manda le email che aspettano in coda |
| Scheduler | `remige schedule:work` | fa partire il riepilogo settimanale all'ora giusta |
| Comandi | `remige subscribers:import ...` | lavori singoli, lanciati a mano o da uno script |

Tutti e quattro usano gli stessi servizi, lo stesso database e le stesse impostazioni: è il
senso del [service container](../architecture/container.md).

## I capitoli

1. **Cosa costruiamo**: questa pagina.
2. [**Creare il progetto**](project.md): `remige new`, il database, il primo test.
3. [**La tabella degli iscritti**](database.md): una migrazione, e un test che ci scrive.
4. [**Iscriversi**](subscribe.md): il servizio, l'endpoint dell'API, e i loro test.
5. [**Confermare l'indirizzo**](confirm.md): un'email con un link firmato, e l'endpoint che
   conferma.
6. [**Spedire da un worker**](worker.md): la coda nel database, e il processo che spedisce le
   email.
7. [**Reagire a una conferma**](events.md): un evento, e due listener che ci reagiscono.
8. [**Un riepilogo ogni settimana**](schedule.md): un'attività che parte da sola ogni lunedì, e
   lo scheduler che la fa partire.
9. [**Contare gli iscritti**](cache.md): un numero tenuto nella cache, e dimenticato quando
   cambia.
10. [**Importare gli iscritti**](import.md): un comando `remige` che legge un file CSV dallo
    storage.
11. [**Log e controlli di salute**](health.md): una traccia nel log, `remige health`, e le
    sonde che chiede Kubernetes.
12. [**In produzione**](deploy.md): un'immagine container, PostgreSQL, Docker Compose,
    Kubernetes, e i test a ogni push.

## Prima di cominciare

- **Python 3.12** o successivo, e **Remige installato come comando**: vedi
  [Installazione](../getting-started/installation.md).
- Nient'altro: il database è SQLite, incluso in Python. Se preferisci PostgreSQL, il
  capitolo 2 spiega come usarlo al suo posto.
- Un po' di Python. Non serve conoscere Remige: ogni capitolo rimanda alla guida del modulo che
  usa, per quando vuoi i dettagli.

## Come leggere il codice

- Ogni blocco di codice ha come titolo il **percorso del suo file**: sai sempre dove va.
- Quando un file cresce, il capitolo mostra **solo le righe nuove**, evidenziate. Il file
  completo è in un riquadro chiuso sotto, da copiare in una volta.
- Il codice è **testato**: i test del sito ricompongono la newsletter da queste pagine, in
  italiano e in inglese, e ne lanciano i test. Se un capitolo smettesse di funzionare, i test
  lo direbbero.
