---
title: "Attività pianificate"
---

Certi lavori vanno fatti **a orari fissi**: un backup ogni notte alle 2, un report ogni lunedì
alle 8, la pulizia delle sessioni scadute ogni 15 minuti. Il modo classico è il *crontab* del
server, con una riga per ogni lavoro. Funziona, ma l'elenco sta sul server: non è nel
repository, nessuno lo rivede, e si perde quando si cambia server.

Con lo scheduler l'elenco sta **nel tuo codice**, in un provider:

```python
def schedule(self, schedule: Schedule) -> None:
    schedule.command("db:export backup.sql").daily_at("02:00")
    schedule.call(CleanExpiredSessions).every_fifteen_minutes()
    schedule.job(SendWeeklyReport()).weekly_on("monday", "08:00")
```

e sul server c'è **una sola** riga, che non cambia mai: "ogni minuto, lancia
`remige schedule:run`". Remige guarda l'elenco e fa partire quello che tocca in quel minuto.

## Attivarlo

Il modulo è **spento** finché non aggiungi `ScheduleProvider` ai provider dell'applicazione. In un
progetto creato con `remige new` la lista è `ENABLED_PROVIDERS`, in `bootstrap/app.py`:

```python title="bootstrap/app.py"
from providers.app_provider import AppProvider
from remige import Application, DatabaseProvider, ScheduleProvider

ENABLED_PROVIDERS = [
    DatabaseProvider,
    ScheduleProvider,
    AppProvider,
]

app = Application(providers=ENABLED_PROVIDERS)
```

Con `ScheduleProvider` il metodo `schedule()` dei provider viene letto, e `remige` ha
`schedule:run`, `schedule:work`, `schedule:list`, `schedule:table` e `schedule:prune`. Senza, un
provider con il metodo `schedule()` ferma `Application(...)` all'avvio con un messaggio che dice
di aggiungere `ScheduleProvider` (altrimenti le attività non partirebbero mai, in silenzio).

`DatabaseProvider` non è obbligatorio, ma serve per `without_overlapping()` e perché lo
scheduler ricordi le esecuzioni (la tabella di `schedule:table`); `schedule.job(...)` vuole
anche `QueueProvider`.

## Funzioni

| Funzione | Async | Cosa fa |
|---|---|---|
| `Schedule(environment="local", timezone=None)` | — | l'elenco delle attività. Lo crea Remige e lo passa al `schedule()` dei provider; nei test lo chiedi con `app.resolve(Schedule)` |
| `command(line)` | — | aggiunge un comando `remige` con i suoi argomenti, come lo scriveresti: `command("db:export backup.sql")` |
| `call(target)` | — | aggiunge una classe con `handle()` (creata dal container) o una funzione; può essere `async` |
| `job(job, *, queue=None)` | — | aggiunge un [job](queues.md): all'ora prevista va in coda (`queue`: quale) e lo esegue un worker |
| `due(now)` | — | le attività che partono nel minuto di `now`, nell'ordine in cui sono scritte |
| `Task.cron(expression)` | — | quando, come espressione cron: `cron("*/10 8-18 * * 1-5")` |
| `Task.every_minute()` | — | ogni minuto (anche senza nessuna frequenza) |
| `Task.every_two_minutes()`, `every_five_minutes()`, `every_ten_minutes()`, `every_fifteen_minutes()`, `every_thirty_minutes()` | — | ogni 2, 5, 10, 15, 30 minuti |
| `Task.hourly()` | — | all'inizio di ogni ora |
| `Task.hourly_at(minute)` | — | ogni ora, a quel minuto |
| `Task.every_two_hours()`, `every_six_hours()` | — | ogni 2 o 6 ore, allo scoccare dell'ora |
| `Task.daily()` | — | ogni giorno a mezzanotte |
| `Task.daily_at(at)` | — | ogni giorno a quell'ora: `daily_at("02:30")` |
| `Task.at(at)` | — | l'ora, per i giorni scelti con gli altri metodi: `mondays().at("08:00")` |
| `Task.twice_daily(first=1, second=13)` | — | due volte al giorno, all'inizio di quelle ore |
| `Task.weekly()` | — | ogni domenica a mezzanotte |
| `Task.weekly_on(day, at="00:00")` | — | ogni settimana, in quel giorno e a quell'ora |
| `Task.monthly()` | — | il primo del mese a mezzanotte |
| `Task.monthly_on(day=1, at="00:00")` | — | ogni mese, in quel giorno e a quell'ora |
| `Task.yearly()` | — | il primo gennaio a mezzanotte |
| `Task.days(*days)` | — | solo quei giorni della settimana, per nome (`"monday"`, `"mon"`) o numero (0 e 7: domenica) |
| `Task.weekdays()`, `weekends()` | — | dal lunedì al venerdì; sabato e domenica |
| `Task.mondays()`, `tuesdays()`, ... `sundays()` | — | solo quel giorno della settimana |
| `Task.between(start, end)` | — | solo tra questi orari, estremi compresi; con `start` dopo `end` la finestra passa la mezzanotte |
| `Task.when(condition)` | — | solo se `condition()` restituisce `True` (chiamata solo quando è l'ora) |
| `Task.environments(*names)` | — | solo in questi ambienti (`APP_ENV`) |
| `Task.timezone(zone)` | — | il fuso orario degli orari di questa attività: `timezone("Europe/Rome")` |
| `Task.name(title)` | — | il nome mostrato nel log e in `schedule:list` |
| `Task.without_overlapping(expires_after=5)` | — | mai due esecuzioni insieme, nemmeno su server diversi; il blocco si rinnova ogni minuto mentre l'attività gira, e scade dopo `expires_after` minuti senza rinnovo (un server caduto). Vuole il database |
| `Task.title` | — | il nome mostrato: quello dato con `name()`, o la descrizione dell'attività |
| `Task.run(app)` | — | esegue l'attività subito (una `call` in uno scope suo); un errore è un'eccezione |

I metodi di frequenza e di condizione restituiscono l'attività, quindi si scrivono uno dopo
l'altro: `schedule.call(SyncOrders).weekdays().at("09:00").environments("production")`.

## Le parole, spiegate semplici

| Parola | Cos'è |
|---|---|
| **attività** (*task*) | una cosa da fare a un certo orario: un comando `remige`, una classe, una funzione o un [job](queues.md) |
| **schedule** ("programma") | l'elenco delle attività, ognuna con il suo orario. Lo scrivi nel metodo `schedule()` di un provider |
| **frequenza** | quando parte un'attività: `daily_at("02:00")`, `every_fifteen_minutes()`, `weekly_on("monday", "08:00")`... |
| **espressione cron** | la stessa cosa scritta nel formato classico di cron, cinque campi: `0 2 * * *` = "alle 02:00 ogni giorno" |
| **`schedule:run`** | il comando che guarda l'orologio **una volta**, fa partire le attività di questo minuto ed esce |
| **`schedule:work`** | il comando che **resta acceso** e fa quel controllo all'inizio di ogni minuto, da solo |

## Un esempio completo

Tre attività e qualche momento di un lunedì e di un martedì: per ogni momento, quali attività
partono. Di solito questa domanda la fa `schedule:run` a ogni minuto; qui la facciamo noi, per
vedere subito la risposta. Copia il codice in `app.py` e lancialo con `python app.py`.

<!-- test: run and compare -->
```python title="app.py"
from datetime import datetime

from remige import Application, ScheduleProvider, ServiceProvider
from remige.modules.schedule import Schedule


class CleanExpiredSessions:  # (1)
    def handle(self) -> None:
        print("    expired sessions deleted")


def send_weekly_report() -> None:  # (2)
    print("    weekly report sent")


def back_up() -> None:
    print("    backup done")


class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:  # (3)
        schedule.call(CleanExpiredSessions).every_fifteen_minutes()
        schedule.call(send_weekly_report).weekly_on("monday", "08:00")
        schedule.call(back_up).daily_at("02:00").name("nightly backup")  # (4)


app = Application(providers=[ScheduleProvider, AppProvider])
schedule = app.resolve(Schedule)

moments = {
    "Monday 02:00": datetime(2026, 12, 14, 2, 0),
    "Monday 08:00": datetime(2026, 12, 14, 8, 0),
    "Monday 08:15": datetime(2026, 12, 14, 8, 15),
    "Monday 08:16": datetime(2026, 12, 14, 8, 16),
    "Tuesday 08:00": datetime(2026, 12, 15, 8, 0),
}
for label, moment in moments.items():
    due = schedule.due(moment)  # (5)
    print(f"{label}: {[task.title for task in due] or 'nothing to do'}")
    for task in due:
        task.run(app)  # (6)
```

1.  Un'attività può essere una classe con un metodo `handle()`: la crea il container, quindi
    può chiedere le sue dipendenze nel costruttore, come ogni servizio.
2.  ... o una semplice funzione.
3.  L'elenco delle attività: un metodo `schedule()` su uno qualsiasi dei tuoi provider. Remige
    lo chiama all'avvio e gli passa lo `Schedule` da riempire.
4.  `name()` è il nome mostrato nell'output e in `schedule:list`; senza, il nome della classe
    o della funzione.
5.  Le attività di quel minuto. In produzione è la domanda che `remige schedule:run` fa ogni
    minuto, con l'ora vera.
6.  Esegue l'attività, in uno scope suo.

```text
Monday 02:00: ['CleanExpiredSessions', 'nightly backup']
    expired sessions deleted
    backup done
Monday 08:00: ['CleanExpiredSessions', 'send_weekly_report']
    expired sessions deleted
    weekly report sent
Monday 08:15: ['CleanExpiredSessions']
    expired sessions deleted
Monday 08:16: nothing to do
Tuesday 08:00: ['CleanExpiredSessions']
    expired sessions deleted
```

## 1. Scrivere le attività

Le attività si scrivono in un metodo `schedule(self, schedule)`, su uno qualsiasi dei tuoi
provider. Più provider possono avere ognuno il suo: le attività si sommano. `ScheduleProvider`
deve essere tra i provider ([Attivarlo](#attivarlo)): se un provider ha `schedule()` e manca,
`Application(...)` si ferma subito invece di ignorare le attività in silenzio.

```python title="providers/app_provider.py"
from app.jobs.send_weekly_report import SendWeeklyReport
from app.tasks import CleanExpiredSessions, ping_monitoring
from remige import ServiceProvider
from remige.modules.schedule import Schedule


class AppProvider(ServiceProvider):
    def schedule(self, schedule: Schedule) -> None:
        # 1. un comando remige, con i suoi argomenti, come lo scriveresti tu
        schedule.command("db:export backup.sql").daily_at("02:00")

        # 2. una classe con handle(), o una funzione
        schedule.call(CleanExpiredSessions).every_fifteen_minutes()
        schedule.call(ping_monitoring).every_five_minutes()

        # 3. un job: non gira qui, va in coda e lo esegue un worker
        schedule.job(SendWeeklyReport(recipients="team")).weekly_on("monday", "08:00")
```

| Metodo | Cosa esegue | Adatto a |
|---|---|---|
| `command("name args")` | un comando `remige`, tuo o incluso | cose che lanci anche a mano: backup, export, pulizie |
| `call(Class)` | `Class(...).handle()`, creata dal container | lavori brevi scritti in Python |
| `call(function)` | `function()` | cose piccolissime |
| `job(Job(...), queue=None)` | mette il [job](queues.md) in coda | lavori **lunghi**: li esegue il worker, con i suoi tentativi |

Una classe o una funzione può chiedere dipendenze come parametri, con il loro tipo, come un
job:

```python title="app/tasks/clean_expired_sessions.py"
class CleanExpiredSessions:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self) -> None:
        self.db.table("sessions").where("expires_at", "<", int(time.time())).delete()
        self.db.commit()


def ping_monitoring(client: MonitoringClient) -> None:
    client.ping("my-project")
```

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Lavori lunghi: usa un job</span>


Le attività di un minuto girano **una dopo l'altra**. Un'attività che dura 20 minuti fa
aspettare quelle dopo. Se il lavoro è lungo, pianifica un **job**: lo scheduler lo mette
solo in coda (un millisecondo) e il resto lo fa un worker, che riprova se fallisce.

</div>
</div>

## 2. Quando: le frequenze

Senza una frequenza, un'attività parte **ogni minuto**.

| Metodo | Quando |
|---|---|
| `every_minute()` | ogni minuto |
| `every_two_minutes()`, `every_five_minutes()`, `every_ten_minutes()`, `every_fifteen_minutes()`, `every_thirty_minutes()` | ogni 2, 5, 10, 15, 30 minuti (alle :00, :15, :30, :45 per 15) |
| `hourly()` | all'inizio di ogni ora |
| `hourly_at(15)` | ogni ora alle :15 |
| `every_two_hours()`, `every_six_hours()` | alle 00:00, 02:00, 04:00... / alle 00:00, 06:00, 12:00, 18:00 |
| `daily()` | ogni giorno a mezzanotte |
| `daily_at("02:30")` | ogni giorno alle 02:30 |
| `twice_daily(1, 13)` | ogni giorno alle 01:00 e alle 13:00 |
| `weekly()` | ogni domenica a mezzanotte |
| `weekly_on("monday", "08:00")` | ogni lunedì alle 08:00 |
| `monthly()` | il primo di ogni mese a mezzanotte |
| `monthly_on(15, "03:00")` | il 15 di ogni mese alle 03:00 |
| `yearly()` | il primo gennaio a mezzanotte |
| `cron("*/10 8-18 * * 1-5")` | qualsiasi espressione cron (vedi sotto) |

Per scegliere i **giorni della settimana**, combinali con un orario. I giorni si scrivono in
inglese (`"monday"` o `"mon"`), come nelle espressioni cron:

```python
schedule.call(SendReminders).weekdays().at("09:00")              # dal lunedì al venerdì alle 9
schedule.call(Housekeeping).weekends().hourly()                  # ogni ora il sabato e la domenica
schedule.call(Meeting).days("monday", "thursday").at("10:30")
schedule.call(Invoices).mondays().at("07:00")                    # anche tuesdays() ... sundays()
```

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Un giorno senza orario vuol dire ogni minuto di quel giorno</span>


`mondays()` da solo vuol dire "il lunedì", **ogni minuto**. Aggiungi sempre un orario
(`at("08:00")`) o una frequenza (`hourly()`), oppure usa `weekly_on("monday", "08:00")`.

</div>
</div>

### Le espressioni cron

Quando i metodi non bastano, `cron()` accetta i cinque campi classici:

<!-- test: translated -->
```text
┌──────── minuto               (0-59)
│ ┌────── ora                  (0-23)
│ │ ┌──── giorno del mese      (1-31)
│ │ │ ┌── mese                 (1-12, o jan-dec)
│ │ │ │ ┌ giorno della settimana (0-7, o sun-sat; 0 e 7 sono tutti e due domenica)
* * * * *
```

| In un campo | Vuol dire | Esempio | Quando |
|---|---|---|---|
| `*` | tutti i valori | `* * * * *` | ogni minuto |
| un numero | quel valore | `30 2 * * *` | alle 02:30 ogni giorno |
| `a-b` | da a fino a b | `0 9-18 * * *` | ogni ora dalle 9 alle 18 |
| `a,b` | a e b | `0 8,20 * * *` | alle 08:00 e alle 20:00 |
| `*/n` | ogni n | `*/10 * * * *` | ogni 10 minuti |
| `a-b/n` | ogni n, da a fino a b | `0 8-18/2 * * mon-fri` | ogni 2 ore dalle 8 alle 18, nei giorni feriali |

Sono accettati anche `@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`. Un'espressione
sbagliata ferma l'applicazione all'avvio, con un messaggio che indica il campo sbagliato: mai
alle 2 di notte.

## 3. Solo a volte: le condizioni

```python
schedule.call(SyncOrders).every_five_minutes().between("08:00", "20:00")  # solo in quella fascia
schedule.call(NightlyCleanup).hourly().between("22:00", "06:00")          # anche a cavallo della mezzanotte
schedule.command("db:export backup.sql").daily_at("02:00").environments("production")
schedule.call(SendNewsletter).daily_at("10:00").when(lambda: newsletter_enabled())
```

| Metodo | L'attività parte solo se |
|---|---|
| `between("08:00", "20:00")` | l'ora è in quella fascia (estremi compresi) |
| `environments("production", ...)` | `APP_ENV` è uno di questi: in sviluppo il backup non parte |
| `when(function)` | `function()` restituisce `True`; viene chiamata solo quando è l'ora |

## 4. Il fuso orario

Gli orari sono quelli **del server** su cui gira lo scheduler: `daily_at("02:00")` vuol dire
le 02:00 dell'orologio del server.

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">I server nel cloud sono spesso in UTC</span>


I container (Docker, Kubernetes, Cloud Run) di solito hanno l'orologio in **UTC**, una o
due ore indietro rispetto all'Italia. Lì `daily_at("02:00")` parte alle 03:00 o alle 04:00
italiane. Tre modi per scegliere il fuso, dal più ampio al più ristretto:

1. **`TZ`, la variabile del sistema.** `TZ` non è un'impostazione di Remige: è la
   **variabile standard dei sistemi Linux e Unix** che ogni programma legge (Python, i
   log, `date`...) per sapere in che fuso si trova. `TZ=Europe/Rome` nell'ambiente del
   container (`ENV TZ=Europe/Rome` nel Dockerfile, o nel deployment di Kubernetes) mette
   tutto il processo sull'ora italiana, scheduler compreso
   ([di più su `TZ`](../getting-started/configuration.md#il-fuso-orario-la-variabile-tz)).
2. **`SCHEDULE_TIMEZONE=Europe/Rome`**, un'impostazione di Remige: solo gli orari dello
   scheduler usano quel fuso, il resto del processo non cambia.
3. **`.timezone("Europe/Rome")`** su una singola attività.

</div>
</div>

```python
schedule.call(SendReport).daily_at("08:00").timezone("Europe/Rome")    # le 8 in Italia
schedule.call(SyncWithTokyo).daily_at("09:00").timezone("Asia/Tokyo")  # le 9 a Tokyo
```

I fusi si scrivono come `Europe/Rome`, `UTC`, `America/New_York`. Se il sistema non ha
l'elenco dei fusi (certe immagini molto piccole), `pip install tzdata` lo aggiunge.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">L'ora legale</span>


Nei fusi con l'ora legale, l'ora tra le 02:00 e le 03:00 in primavera salta e in autunno
capita due volte: un'attività alle `02:30` il primo giorno non parte e il secondo parte due
volte. Per le attività giornaliere scegli un orario fuori da quell'ora (`01:30`, `03:30`),
o usa UTC.

</div>
</div>

## 5. Mai due volte insieme: `without_overlapping`

`without_overlapping()` vuol dire: **mai due esecuzioni di questa attività insieme, da nessuna
parte**. Né sullo stesso server, né su server diversi, né tra un minuto e l'altro. Copre due
situazioni:

1. **L'attività dura più del suo intervallo.** Un'attività ogni 5 minuti che una volta ne
   impiega 7: al giro dopo la precedente è ancora in corso, e ne girerebbero due copie insieme
   (due sincronizzazioni contemporanee possono duplicare gli ordini).
2. **Più copie dell'applicazione.** Con 3 server (o 3 pod di Kubernetes), ognuno con il suo
   scheduler, ogni attività partirebbe 3 volte.

Un esempio con tutte e due. "Sincronizza ordini" parte ogni 5 minuti, su 3 server, e a volte
dura 7 minuti:

<!-- test: translated -->
```text
10:00  il server 1, 2 e 3 vogliono farla partire
       → la prende per primo il server 1; il 2 e il 3 la trovano presa e la saltano
10:05  il server 1 è ancora al lavoro (finirà alle 10:07)
       → nessuno la fa partire: il giro di prima non ha finito
10:10  la sincronizzazione delle 10:00 è finita → riparte, su un server solo
```

```python
schedule.call(SyncOrders).every_five_minutes().without_overlapping()
```

Come funziona: prima di partire, l'attività prende un **lucchetto**: scrive nella sua riga
della [tabella delle attività](#8-cosa-ricorda-la-tabella-delle-attività) "questa è mia, fino
alle 10:07". Chi trova il lucchetto preso salta l'attività. Quando
l'attività finisce, il lucchetto resta preso **fino alla fine di quel minuto**: così un server
che arriva in ritardo non rifà un'attività che un altro server ha appena finito, anche a minuto
già finito. Ogni giro ha un codice di lucchetto suo: un giro durato troppo non libera mai il
lucchetto del giro dopo.

Mentre l'attività gira, Remige **rinnova** il lucchetto ogni minuto ("ancora mia, fino alle
10:12"): un'attività che dura tre ore lo tiene per tre ore. Se il server cade, nessuno lo
rinnova più, e il lucchetto scade da solo dopo `expires_after` minuti (default 5).

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Perché il lucchetto resta chiuso fino al minuto successivo</span>


La soluzione più semplice sarebbe liberare il lucchetto appena l'attività finisce. Ma con
un'attività **molto veloce** resterebbe un buco. I server non partono mai esattamente
nello stesso istante: uno è indietro di qualche centinaio di millisecondi, perché è più
carico o perché il suo orologio è un po' sfasato.

<!-- test: translated -->
```text
senza la regola (lucchetto liberato a fine attività):
10:00:00.000  il server 1 prende il lucchetto ed esegue l'attività
10:00:00.050  il server 1 finisce e libera il lucchetto
10:00:00.200  il server 2 arriva in ritardo, trova il lucchetto libero → la esegue DI NUOVO  ✗

con la regola (lucchetto tenuto fino alla fine del minuto):
10:00:00.000  il server 1 prende il lucchetto ed esegue l'attività
10:00:00.050  il server 1 finisce: il lucchetto resta chiuso fino alle 10:01:00
10:00:00.200  il server 2 arriva in ritardo, trova il lucchetto preso → la salta  ✓
10:01:00.000  il lucchetto è libero: il giro delle 10:01 può partire, su un server solo
10:01:11.000  il server 3, rallentato da un'attività lunga prima di lei, arriva solo ora
              al giro delle 10:00 → la salta: quel minuto è già stato fatto  ✓
```

Quindi, quando l'attività finisce, Remige non cancella il lucchetto: lo fa scadere alla
fine del minuto a cui l'attività appartiene (`10:01:00`). Un server lo confronta con il minuto
del giro che vuole far partire, non con il suo orologio: il giro delle 10:01 lo trova libero,
un giro delle 10:00 che arriva alle 10:01:11 lo trova preso. Se l'attività finisce **dopo** il
suo minuto (un'attività lunga), non c'è niente da aspettare: il minuto dopo può partire subito.

</div>
</div>

| Il server 1 ha avviato l'attività, poi... | Risultato |
|---|---|
| il server 2 prova nello stesso minuto, mentre è in corso | saltata |
| il server 3 prova al minuto dopo (l'attività è ancora in corso) | saltata |
| lo stesso server 1 ci riprova mentre è in corso (es. cron **e** `schedule:work`) | saltata |
| l'attività è finita, qualcuno riprova nello **stesso** minuto | saltata: in questo minuto è già stata fatta |
| l'attività è finita, arriva il minuto dopo | parte, su un server solo |

Il lucchetto si riconosce da **cosa** fa l'attività e **quando** (`db:export backup.sql` alle
`0 2 * * *`): con lo stesso codice, è lo stesso su ogni server. Tre conseguenze:

- durante un deploy che **cambia** l'orario di un'attività, la versione vecchia e quella nuova
  sono per qualche minuto due attività diverse. Fai il deploy fuori dall'orario
  dell'attività, o ferma prima lo scheduler vecchio;
- dopo un crash, l'attività resta bloccata per `expires_after` minuti (default 5): il tempo
  senza rinnovo dopo il quale Remige considera il giro morto. Non dipende da quanto dura
  l'attività, quindi non serve alzarlo per le attività lunghe. Alzalo solo se il database può
  restare irraggiungibile più a lungo: un giro che non riesce a rinnovare il lucchetto per
  `expires_after` minuti lo perde, e un altro server può far partire l'attività (lo scrive
  nel log con un `WARNING`, vedi la [sezione 9](#9-log-ed-errori)).
- gli orari sono quelli dell'orologio di ogni server: i server devono avere l'ora
  sincronizzata (NTP, già attivo su quasi tutte le macchine e i cluster Kubernetes). Un
  orologio indietro di minuti farebbe vedere al suo server i minuti all'ora sbagliata.

**Vuole un database.** Il lucchetto deve stare in un posto comune a tutti i server: il database.
Remige ha già tutto pronto; collegato il database, basta creare la tabella, una volta sola:

```text
$ remige schedule:table
Created: database/migrations/2026_12_11_175352_create_scheduled_tasks_table.py
Next: remige migrate
$ remige migrate
Migrated: 2026_12_11_175352_create_scheduled_tasks_table
```

- Le attività **senza** `without_overlapping()` non hanno bisogno del database.
- Se la usi senza il modulo database, l'applicazione si ferma all'avvio e dice cosa fare:
  aggiungere `DatabaseProvider`, poi `schedule:table` e `migrate`.
- Se manca la tabella, l'attività fallisce con le stesse istruzioni, e le altre vanno avanti.

La stessa tabella ricorda anche com'è andato l'ultimo giro di ogni attività: lo racconta la
[sezione 8](#8-cosa-ricorda-la-tabella-delle-attività).

## 6. Far girare lo scheduler: `schedule:run` o `schedule:work`

Questa è la parte che confonde di più, quindi andiamo passo passo.

**Remige non si sveglia da solo.** L'elenco delle attività è solo un elenco: qualcuno deve
guardare l'orologio **ogni minuto** e chiedere "cosa tocca adesso?". `remige schedule:run` è
quella domanda: parte, guarda l'ora, esegue le attività di questo minuto ed **esce**.

```text
$ remige schedule:run          # lanciato alle 08:00
2026-12-14 08:00:00,004 DEBUG    remige.schedule: Task CleanExpiredSessions: running
2026-12-14 08:00:00,016 INFO     remige.schedule: Task CleanExpiredSessions: done in 12 ms
2026-12-14 08:00:00,016 DEBUG    remige.schedule: Task send_weekly_report: running
2026-12-14 08:00:00,356 INFO     remige.schedule: Task send_weekly_report: done in 340 ms
$ remige schedule:run          # rilanciato alle 08:01
2026-12-14 08:01:00,003 DEBUG    remige.schedule: No tasks to run at 08:01.
```

Quindi qualcuno deve **lanciare `schedule:run` ogni minuto**. Chi lo fa dipende da dove sta
l'applicazione:

<div class="tabset">
<div class="tablist" role="tablist">
<button role="tab" id="tg1-t0" aria-selected="true" aria-controls="tg1-p0">Un server con cron (VM, VPS)</button>
<button role="tab" id="tg1-t1" aria-selected="false" aria-controls="tg1-p1" tabindex="-1">Kubernetes (GKE)</button>
<button role="tab" id="tg1-t2" aria-selected="false" aria-controls="tg1-p2" tabindex="-1">Docker Compose, o dove non c'è cron</button>
<button role="tab" id="tg1-t3" aria-selected="false" aria-controls="tg1-p3" tabindex="-1">In sviluppo</button>
</div>
<div role="tabpanel" id="tg1-p0" aria-labelledby="tg1-t0">


I server Linux hanno **cron**, il programma di sistema che lancia comandi a orari fissi.
Basta una riga nel crontab (`crontab -e` per modificarlo):

```text
* * * * *  cd /srv/my-project && .venv/bin/remige schedule:run >> storage/logs/schedule.log 2>&1
```

I cinque `*` vogliono dire "ogni minuto": cron lancia `schedule:run`, che esegue quello che
tocca ed esce. Questa riga non cambia mai: le attività nuove vanno nel codice.

</div>
<div role="tabpanel" id="tg1-p1" aria-labelledby="tg1-t1" hidden>


Un **CronJob** è il cron di Kubernetes: ogni minuto avvia un container che lancia
`schedule:run` e si ferma.

```yaml title="scheduler.yaml"
apiVersion: batch/v1
kind: CronJob
metadata:
  name: scheduler
spec:
  schedule: "* * * * *"
  concurrencyPolicy: Allow
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: scheduler
              image: registry.example.com/my-project:1.4.0
              command: ["remige", "schedule:run"]
              envFrom:
                - secretRef: {name: my-project-env}
```

`schedule:run` esce con codice 1 se un'attività fallisce, così Kubernetes segna quel giro
come fallito.

</div>
<div role="tabpanel" id="tg1-p2" aria-labelledby="tg1-t2" hidden>


Un container di solito fa girare un solo programma (il server web, per esempio) e **non ha
cron**. Qui serve `schedule:work`: un processo che **resta acceso e fa da cron**. Dorme
fino all'inizio del minuto dopo, fa esattamente quello che farebbe `schedule:run`, torna a
dormire, e così via.

```yaml title="compose.yaml"
services:
  web:
    build: .
    command: uvicorn main:api --host 0.0.0.0 --port 8000
  worker:
    build: .
    command: remige queue:work
  scheduler:
    build: .                          # la stessa immagine
    command: remige schedule:work     # al posto di cron
    restart: unless-stopped
```

</div>
<div role="tabpanel" id="tg1-p3" aria-labelledby="tg1-t3" hidden>


Apri un terminale e lascia acceso `schedule:work`: vedi partire le attività, minuto per
minuto, senza toccare il crontab.

```text
$ remige schedule:work
2026-12-14 10:14:12,530 INFO     remige.schedule: Scheduler started: checking the tasks at the start of every minute. Ctrl+C to stop it.
2026-12-14 10:15:00,002 DEBUG    remige.schedule: Task CleanExpiredSessions: running
2026-12-14 10:15:00,011 INFO     remige.schedule: Task CleanExpiredSessions: done in 9 ms
^C
2026-12-14 10:15:21,804 INFO     remige.schedule: Stop requested: waiting for the running tasks.
2026-12-14 10:15:21,805 INFO     remige.schedule: Scheduler stopped.
```

</div>
</div>

Cosa fa `schedule:work`, minuto per minuto:

<!-- test: translated -->
```text
10:14:37  parte, aspetta il minuto successivo
10:15:00  esegue le attività delle 10:15 (in background)  → torna ad aspettare
10:16:00  esegue le attività delle 10:16                  → torna ad aspettare
   ...
Ctrl+C    smette di lanciare minuti nuovi, aspetta che finiscano le attività in corso, esce
```

- Ogni minuto gira in background (in un thread suo): un'attività che dura 3 minuti non gli
  fa saltare i minuti dopo. Per non far ripartire quella stessa attività mentre è ancora in
  corso, usa `without_overlapping()`.
- `Ctrl+C` o `SIGTERM` (quello che mandano Docker e Kubernetes per fermare un container) non
  interrompono le attività a metà: aspetta che finiscano.
- Come il worker della coda, riavvialo a ogni deploy: carica il tuo codice all'avvio.

| Dove | Chi fa girare lo scheduler | Comando |
|---|---|---|
| un server con cron | una riga nel crontab, ogni minuto | `schedule:run` |
| Kubernetes / GKE | un CronJob, ogni minuto | `schedule:run` |
| Docker Compose, un PaaS senza cron | un servizio che resta acceso | `schedule:work` |
| il tuo computer, mentre sviluppi | un terminale | `schedule:work` |

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">O l'uno o l'altro, mai tutti e due</span>


Se cron lancia `schedule:run` **e** è acceso anche `schedule:work`, ogni attività parte due
volte. Lo stesso succede con 3 repliche di un container che fanno girare ognuna
`schedule:work`: ogni attività parte 3 volte. Fai girare lo scheduler in **un solo** posto,
oppure usa `without_overlapping()` sulle attività.

</div>
</div>

<div class="callout tip" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>
<div>
<span class="title">Cloud Run</span>


Cloud Run non ha cron e ferma i container inattivi. Se usi già **Cloud Scheduler** con un
job per ogni attività, puoi continuare così (ogni job può lanciare il suo comando, es.
`remige db:export backup.sql`). Altrimenti un job di Cloud Scheduler può avviare ogni
minuto un Cloud Run job con `remige schedule:run`, così l'elenco resta nel codice.

</div>
</div>

## 7. Vedere l'elenco: `schedule:list`

```text
$ remige schedule:list
Schedule      Next              Task
0 2 * * *     2026-12-15 02:00  nightly backup   (only production)
*/15 * * * *  2026-12-14 10:30  CleanExpiredSessions
0 8 * * 1     2026-12-21 08:00  SendWeeklyReport   (Europe/Rome)
*/5 * * * *   2026-12-14 10:20  SyncOrders   (between 08:00 and 20:00, without_overlapping)
```

Per ogni attività: quando (come espressione cron), la prossima esecuzione e le opzioni. Comodo
per controllare che `weekdays().at("09:00")` voglia dire quello che pensi.

Con il database, in fondo all'elenco `schedule:list` avvisa anche di due cose: se la
[tabella delle attività](#8-cosa-ricorda-la-tabella-delle-attività) manca, e se ci sono righe
di attività che hai tolto dal codice:

```text
2 rows of tasks that no longer exist: remige schedule:prune
```

## 8. Cosa ricorda: la tabella delle attività

Con il database, lo scheduler tiene una tabella, `scheduled_tasks`, con **una riga per ogni
attività**. Non è uno storico: ogni riga dice solo com'è andato l'**ultimo** giro, e viene
riscritta a ogni giro. Serve a due cose:

1. i **lucchetti** di `without_overlapping()` ([sezione 5](#5-mai-due-volte-insieme-without_overlapping));
2. sapere se lo scheduler **sta girando davvero**: è quello che guarda
   [`remige health`](health.md#scheduler).

| Colonna | Cosa contiene | Esempio |
|---|---|---|
| `task_key` | chi è l'attività: un codice ricavato da cosa fa e quando | `9f2c41d0a7b3e5f81c6d2a40` |
| `title` | il nome, come in `schedule:list` | `nightly backup` |
| `expression` | quando, come espressione cron | `0 2 * * *` |
| `created_at` | quando lo scheduler l'ha vista per la prima volta | 14/12 alle 10:15 |
| `last_due_at` | l'ultima volta che toccava a lei, e lo scheduler è passato | 15/12 alle 02:00 |
| `last_run_at` | l'ultima volta che è partita davvero | 15/12 alle 02:00 |
| `last_status` | com'è andata: `running` (in corso), `done` (fatta) o `failed` (fallita) | `done` |
| `last_duration_ms` | quanto è durata, in millisecondi | `48210` |
| `last_error` | il messaggio dell'errore, se è fallita | `disk full` |
| `locked_by`, `locked_until` | il lucchetto: chi la sta eseguendo (macchina, processo, un codice per ogni giro), e fino a quando | `web-7f9c:12:a1b2c3d4:5e6f7a8b` |

I tempi sono salvati come secondi Unix (numeri interi), come nella coda: funzionano uguali su
ogni database.

**`last_due_at` e `last_run_at` non sono la stessa cosa.** `last_due_at` dice che lo scheduler
è passato all'orario giusto; `last_run_at` dice che l'attività è partita. Di solito coincidono,
ma un'attività con `between()` o `when()` può essere "passata" senza partire, perché la
condizione diceva di no. Per capire se lo scheduler gira conta `last_due_at`.

**Ogni server scrive la stessa riga.** Con 3 copie dell'applicazione, la riga dell'attività è
una sola: tutti segnano che sono passati, e solo chi prende il lucchetto la esegue.

### Senza database, o senza la tabella

| Situazione | Le attività | Lo stato |
|---|---|---|
| nessun database | partono normalmente; `without_overlapping()` ferma l'avvio | non viene ricordato niente, e `remige health` non controlla lo scheduler |
| il database c'è, la tabella no | partono quelle senza `without_overlapping()`; quelle con falliscono e dicono come creare la tabella | non viene salvato; lo segnalano `remige health` e `schedule:list` (non il log a ogni giro) |
| database e tabella | partono | salvato a ogni giro |

### Attività tolte dal codice: `schedule:prune`

Quando togli un'attività dal codice (o ne cambi l'orario, che per lo scheduler la rende
un'altra attività), la sua riga resta nella tabella. Non dà fastidio, ma `schedule:list` lo fa
notare. Per cancellarle:

```text
$ remige schedule:prune
Rows of tasks that no longer exist:
  0 2 * * *      old backup
  0 9 * * 1      send_newsletter
Deleted: 2.
```

- Cancella solo le righe di attività che **non** sono nel codice attuale, e mai una con il
  lucchetto chiuso (un'attività ancora in corso, magari sulla versione vecchia durante un
  deploy).
- Con `APP_ENV=production` chiede conferma; in un deploy automatico, senza terminale, serve
  `--force`.
- Remige non le cancella da solo: durante un deploy la versione vecchia e quella nuova girano
  insieme per qualche minuto, e cancellare da soli le righe "dell'altra versione" vorrebbe dire
  togliere i lucchetti a chi sta lavorando.

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Se vieni dalla 0.1.0a11 o da prima</span>


Fino alla 0.1.0a11 la colonna `last_status` conteneva valori in italiano: `in corso`,
`fatta`, `fallita`. Ora sono `running`, `done` e `failed`. Non c'è niente da migrare: ogni
giro riscrive la riga della sua attività, quindi ogni riga prende il valore nuovo la prossima
volta che la sua attività parte. Fino ad allora le righe scritte dalla versione vecchia
tengono il valore vecchio, e [`remige health`](health.md#scheduler) non vede un vecchio
`fallita` come un fallimento. Per aggiornarle tutte subito, lancia questo SQL sul database
(funziona con SQLite e PostgreSQL):

```sql
UPDATE scheduled_tasks SET last_status = CASE last_status
    WHEN 'in corso' THEN 'running'
    WHEN 'fatta' THEN 'done'
    WHEN 'fallita' THEN 'failed'
    ELSE last_status END;
```

Con un altro `SCHEDULE_TABLE`, usa quel nome al posto di `scheduled_tasks`.

</div>
</div>

<div class="callout warning" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17v.01"/></svg>
<div>
<span class="title">Se vieni dalla 0.1.0a4</span>


Fino alla 0.1.0a4 i lucchetti stavano in un'altra tabella, `schedule_locks`. Ora è tutto in
`scheduled_tasks`. Crea la tabella nuova e, quando vuoi, togli la vecchia:

```text
$ remige schedule:table
$ remige make:migration drop_schedule_locks_table
$ remige migrate
```

Nella migrazione `drop_schedule_locks_table`, `up()` toglie la tabella vecchia:

```python
def up(self, db: Connection) -> None:
    with self.schema.table("schedule_locks") as table:
        table.drop_if_exists()
```

Se avevi `SCHEDULE_TABLE=schedule_locks` nel `.env`, toglilo (o mettilo a
`scheduled_tasks`): con il nome della tabella vecchia lo scheduler non trova le colonne
nuove e lo dice, con le istruzioni.

</div>
</div>

## 9. Log ed errori

`schedule:run` e `schedule:work` scrivono nel [log](logging.md), nel logger `remige.schedule`,
una riga `Task <nome>: <stato>` per ogni passaggio:

| Riga | Livello | Vuol dire |
|---|---|---|
| `Task X: running` | `DEBUG` | è partita |
| `Task X: done in 12 ms` | `INFO` | è finita, in quel tempo |
| `Task X: failed (40 ms): message` | `ERROR` | ha sollevato un'eccezione; sotto c'è il traceback |
| `Task X: skipped: already running, or already done this minute` | `DEBUG` | `without_overlapping`: l'attività è in corso qui o su un altro server, o un altro server l'ha appena fatta |
| `Task X: lock not renewed, trying again in 60 s: message` | `WARNING` | `without_overlapping`: il database non ha risposto mentre rinnovava il lucchetto; l'attività continua |
| `Task X: lost its lock (not renewed for 5 minutes): another server may start it` | `WARNING` | il lucchetto è rimasto senza rinnovo per `expires_after` minuti e un altro server l'ha preso: qui l'attività continua, ma potrebbe girare due volte |
| `No tasks to run at 08:01.` | `DEBUG` | `schedule:run` non aveva niente da fare in questo minuto |
| `Scheduler started…`, `Stop requested…`, `Scheduler stopped.` | `INFO` | `schedule:work` parte, riceve Ctrl+C o `SIGTERM`, esce |

In produzione il livello è `INFO` ([Log](logging.md#impostazioni)): vedi l'avvio, le attività
fatte, i problemi e l'arresto. Le righe `DEBUG` (una "No tasks" al minuto con cron)
compaiono in sviluppo, o con `LOG_LEVEL=DEBUG`.

Una tabella mancante si spiega da sola: in quel caso la riga `ERROR` non ha il traceback.

Con [`LOG_FORMAT=json`](logging.md#il-formato-testo-o-json) ogni riga porta anche i suoi
campi: `event.name` (`remige.task.done`, `remige.task.failed`, `remige.task.skipped`, ...), il
nome dell'attività, quando parte (`remige.task.schedule`, es. `0 8 * * 1`) e la durata in
millisecondi. Un allarme su `event.name = "remige.task.failed"` ti avvisa quando un'attività
fallisce. Tutti i campi sono nella [tabella del log](logging.md#i-campi-di-remige).

Ogni esecuzione di un'attività ha un suo [`trace_id`](logging.md#seguire-un-lavoro-trace_id-e-span_id),
e i job che mette in coda lo ereditano: "il report di lunedì e le 100 email che ha mandato"
sono una storia sola nel log.

Un'attività fallita non ferma le altre. `schedule:run` esce con codice 1 se almeno un'attività è
fallita, altrimenti 0. Un'attività saltata perché il server era spento (nessuno ha lanciato
`schedule:run` alle 02:00) **non** viene recuperata dopo: come cron, lo scheduler guarda solo
il minuto attuale.

## 10. Nei test

Lo `Schedule` si può chiedere anche nei test: "lunedì alle 8 cosa parte?" si controlla senza
aspettare lunedì.

```python
from datetime import datetime

from remige.modules.schedule import Schedule


def test_the_report_goes_out_on_monday_morning(app: Application) -> None:
    schedule = app.resolve(Schedule)
    monday_8 = datetime(2026, 12, 14, 8, 0)

    titles = [task.title for task in schedule.due(monday_8)]
    assert "SendWeeklyReport" in titles
    assert "SendWeeklyReport" not in [task.title for task in schedule.due(monday_8.replace(hour=9))]


def test_the_backup_only_runs_in_production() -> None:
    app = Application(providers=[ScheduleProvider, AppProvider], config=Config({"APP_ENV": "local"}))
    assert app.resolve(Schedule).due(datetime(2026, 12, 14, 2, 0)) == []
```

Per testare **cosa** fa un'attività, chiama direttamente la sua classe o funzione, con
dipendenze finte, come per ogni altra classe.

## Impostazioni

| Impostazione | Default | Cosa fa |
|---|---|---|
| `SCHEDULE_TIMEZONE` | quello del server | il fuso degli orari delle attività, es. `Europe/Rome` |
| `SCHEDULE_TABLE` | `scheduled_tasks` | la tabella delle attività: stato dell'ultimo giro e lucchetti di `without_overlapping` |

## Comandi

| Comando | Cosa fa |
|---|---|
| `remige schedule:run` | esegue le attività di questo minuto ed esce (da lanciare ogni minuto) |
| `remige schedule:work [--health-port PORT]` | resta acceso e lancia le attività all'inizio di ogni minuto (al posto di cron); con `--health-port` risponde alle [sonde di Kubernetes](health.md#6-il-worker-e-lo-scheduler---health-port) |
| `remige schedule:list` | elenca le attività, con il loro orario e la prossima esecuzione |
| `remige schedule:table [--path FOLDER]` | crea la migrazione della tabella delle attività |
| `remige schedule:prune [--force]` | cancella le righe delle attività che non sono più nel codice |
