---
title: "Deploy"
---

Cosa cambia quando l'applicazione va in produzione: impostazioni, migrazioni, server web e
risorse.

## Le impostazioni di produzione

In produzione le impostazioni arrivano dalle **variabili d'ambiente** del server (o del
container, o del servizio di hosting), non da un file `.env` nel repository.

```ini
APP_ENV=production
DATABASE_URL=postgresql://app:secret-password@db.internal:5432/shop
DB_POOL=true
MAIL_DRIVER=smtp
MAIL_HOST=smtp.example.com
MAIL_USERNAME=noreply@example.com
MAIL_PASSWORD=...
MAIL_FROM=Shop <noreply@example.com>
LOG_CHANNELS=console,daily:WARNING
LOG_FILE=/var/log/shop/app.log
STORAGE_ROOT=/srv/shop/storage
```

Controlla che:

- `APP_ENV=production`, così i comandi pericolosi chiedono conferma (sotto);
- `MAIL_DRIVER=smtp`: con `log` le email finiscono nel log e non partono. Dopo il deploy,
  `remige mail:test you@example.com` prova un invio vero;
- `STORAGE_ROOT` sia una cartella che sopravvive ai deploy (un volume, non la cartella del
  codice);
- il log vada dove qualcuno lo legge. Qui, su un server senza container: sul terminale, e
  nel file del giorno (`app-2026-12-15.log`) solo da `WARNING` in su, con i file più vecchi di
  14 giorni cancellati da soli. In un container togli `LOG_CHANNELS` e `LOG_FILE`: il log
  resta sul terminale, e `docker logs` o `kubectl logs` lo leggono da lì (vedi
  [Quale canale scegliere](../digging-deeper/logging.md#quale-scegliere)). Se un programma
  raccoglie i log (Loki, Datadog, il log del tuo cloud), aggiungi `LOG_FORMAT=json`
  ([Il formato](../digging-deeper/logging.md#il-formato-testo-o-json));
- PostgreSQL sia installato con l'extra: `pip install "remige[postgres]"`.

Un'impostazione mancante o sbagliata ferma l'avvio con un `ConfigError`: il deploy fallisce
subito, non alla prima richiesta.

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Password e chiavi in Kubernetes</span>


I valori segreti (`DATABASE_URL` con la password, `MAIL_PASSWORD`, `APP_KEY`,
`HEALTH_TOKEN`) vanno in un **Secret** di Kubernetes, non nello YAML del Deployment: il
container li riceve come variabili d'ambiente con `secretKeyRef` o `envFrom`. I passi
completi, con l'esempio di `APP_KEY` e come cambiarla con un `rollout restart`, sono in
[Password, firme e cifratura](../digging-deeper/security.md#in-kubernetes-gke-la-chiave-in-un-secret).

</div>
</div>

## Le migrazioni nel deploy

Le migrazioni si eseguono a ogni deploy, **prima** di avviare la nuova versione del codice:

```bash
pip install -r requirements.txt
remige migrate --force          # le migrazioni in sospeso, senza domande
# poi riavvia il server web e i worker
```

Le migrazioni già eseguite vengono saltate: lanciare `migrate` quando non c'è niente da fare
non cambia nulla.

### Le conferme in produzione

Con `APP_ENV=production` i comandi che modificano il database (`migrate`, `migrate:rollback`,
`migrate:reset`, `migrate:refresh`, `migrate:fresh`, `db:seed`, `db:import`) chiedono
conferma:

```text
$ remige migrate
This is production (APP_ENV=production). Go ahead? [y/N]
```

In uno script di deploy non c'è nessuno che risponde: senza terminale il comando rifiuta e
chiede `--force`. Così un `migrate:fresh` lanciato per sbaglio sul server non cancella le
tabelle.

### Controllare l'SQL prima

Se l'SQL deve essere approvato (da un DBA, o in un ambiente senza accesso diretto),
`--pretend --output` lo scrive in un file, pronto da eseguire:

```bash
remige migrate --pretend --output deploy-2026-12-11.sql
```

Vedi [Import ed export](../database/import-export.md#4-migrate---pretend---output-le-migrazioni-in-sql).

## Il server web

Remige non è un server: si usa con un server ASGI (uvicorn, hypercorn, granian) e il framework
che preferisci, tramite `RemigeMiddleware` ([Integrazione web](../basics/web.md)).

```bash
uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4
```

Ogni worker è un processo con la sua `Application`, i suoi singleton e, con `DB_POOL=true`, il
suo pool. Allo spegnimento del server `RemigeMiddleware` chiude tutto
(`app.shutdown_async()`).

### Quante connessioni al database?

Con il pool ogni processo tiene al massimo `DB_POOL_MAX` connessioni:

| Worker | `DB_POOL_MAX` | Connessioni al massimo |
|---|---|---|
| 4 | 10 | 40 |
| 8 | 10 | 80 |
| 8 | 20 | 160 ⚠️ |

Confronta il totale con `max_connections` di PostgreSQL (100 di default), lasciando spazio ai
comandi `remige`, ai worker in coda e agli strumenti di amministrazione.

## Un esempio con Docker

```dockerfile title="Dockerfile"
FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt   # contiene remige[postgres]
COPY . .

ENV APP_ENV=production
CMD ["sh", "-c", "remige migrate --force && uvicorn main:api --host 0.0.0.0 --port 8000 --workers 4"]
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Più repliche</span>


Con più repliche del container, esegui le migrazioni **una volta** (un job di deploy, o un
container dedicato) invece che all'avvio di ogni replica.

</div>
</div>

## Il worker della coda

Con `QUEUE_DRIVER=database` la [coda](../digging-deeper/queues.md) vuole un worker acceso
accanto al server web: la stessa immagine, un altro comando.

```text
remige queue:work --queue emails,default --max-time 3600
```

- riavvialo a ogni deploy, dopo le migrazioni: carica il codice solo all'avvio;
- dagli un periodo di grazia allo stop più lungo del tuo job più lento: con `SIGTERM` finisce
  il job in corso prima di uscire;
- con PostgreSQL puoi avviarne più repliche; con SQLite, una.

Configurazioni pronte per Docker Compose, Kubernetes e systemd sono in
[Code e job](../digging-deeper/queues.md#8-il-worker-in-produzione).

## Lo scheduler

Se l'applicazione ha delle [attività pianificate](../digging-deeper/scheduling.md), qualcuno deve
lanciare `remige schedule:run` ogni minuto: una riga nel crontab, un CronJob di Kubernetes, o un
container con `remige schedule:work`. Uno **solo** di questi, altrimenti ogni attività parte più
volte (oppure usa `without_overlapping()`).

```text
* * * * *  cd /srv/my-project && .venv/bin/remige schedule:run
```

L'orologio dei container di solito è in UTC: imposta `TZ` o `SCHEDULE_TIMEZONE` se gli orari
sono pensati in un altro fuso ([dettagli](../digging-deeper/scheduling.md#4-il-fuso-orario)).

## I controlli di salute

Kubernetes, il bilanciatore di carico e il monitoraggio vogliono chiedere all'app "stai bene?".
Remige risponde su tre indirizzi, da montare nella tua app web:

```python
api.mount("/health", health_app(app))  # /health/livez, /health/readyz, /health/healthz
```

- `/livez` per la `livenessProbe`: non controlla niente, così un database fermo non fa
  riavviare i container;
- `/readyz` per la `readinessProbe`: solo i controlli critici (database, storage);
- `/healthz` per te e per il monitoraggio: tutto, coda e scheduler compresi.

Il worker e `schedule:work` hanno gli stessi indirizzi con `--health-port 8081`. Gli YAML
completi per GKE, con `preStop` per non perdere richieste durante i deploy, sono in
[Salute dell'applicazione](../digging-deeper/health.md#7-in-kubernetes-gke-passo-passo).

## Lista di controllo

- [ ] `APP_ENV=production`
- [ ] il fuso orario che vuoi: i container sono in UTC se non imposti [`TZ`](configuration.md#il-fuso-orario-la-variabile-tz)
- [ ] le impostazioni dalle variabili d'ambiente, nessun `.env` nel repository
- [ ] se usi firme o cifratura: una `APP_KEY` di produzione, diversa da quella di sviluppo, come segreto (`remige key:generate --show`)
- [ ] `remige migrate --force` a ogni deploy, prima del riavvio
- [ ] `MAIL_DRIVER=smtp`, con STARTTLS o SSL, `MAIL_FROM` di un dominio con SPF, DKIM e DMARC, e `remige mail:test` riuscito
- [ ] `STORAGE_ROOT` su un disco che sopravvive ai deploy
- [ ] il log: sul terminale in un container; su un server, `LOG_CHANNELS=console,daily` con `LOG_FILE` su un disco che sopravvive ai deploy
- [ ] `DB_POOL=true` con PostgreSQL, e `worker × DB_POOL_MAX` sotto `max_connections`
- [ ] `database/exports/` e `storage/` fuori da git
- [ ] con `QUEUE_DRIVER=database`: `remige queue:work` acceso, e riavviato a ogni deploy
- [ ] se usi la cache (`CacheProvider`) con più processi o più pod: `CACHE_DRIVER=database` (`remige cache:table`, `remige migrate`) e `cache:prune` nello scheduler, ogni ora
- [ ] con attività pianificate: `schedule:run` ogni minuto **oppure** `schedule:work`, in un posto solo
- [ ] in Kubernetes: `livenessProbe` su `/livez`, `readinessProbe` su `/readyz`, un `preStop` di qualche secondo; `HEALTH_TOKEN` tra i segreti se vuoi i dettagli di `/healthz`
