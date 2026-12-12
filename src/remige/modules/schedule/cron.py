"""Le espressioni cron: ``"*/15 9-18 * * mon-fri"``, cinque campi separati da spazi.

::

    ┌──────── minuto (0-59)
    │ ┌────── ora (0-23)
    │ │ ┌──── giorno del mese (1-31)
    │ │ │ ┌── mese (1-12 o jan-dec)
    │ │ │ │ ┌ giorno della settimana (0-7 o sun-sat; 0 e 7 sono domenica)
    * * * * *

In ogni campo: ``*`` (tutti), un numero, un intervallo ``9-18``, una lista ``1,15``, un passo
``*/15`` o ``9-18/2``. Come in cron, se sono limitati sia il giorno del mese sia quello della
settimana, basta che ne valga uno.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

MONTHS = {
    name: number for number, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)
}
WEEKDAYS = {name: number for number, name in enumerate("sun mon tue wed thu fri sat".split())}
ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
#: i campi, nell'ordine: nome (per gli errori), minimo, massimo, nomi ammessi.
FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minuto", 0, 59, {}),
    ("ora", 0, 23, {}),
    ("giorno del mese", 1, 31, {}),
    ("mese", 1, 12, MONTHS),
    ("giorno della settimana", 0, 7, WEEKDAYS),
)
#: oltre questi anni senza una data valida l'espressione non scatta mai (es. ``0 0 31 2 *``).
SEARCH_YEARS = 5


@dataclass(frozen=True)
class Cron:
    """Un'espressione cron già controllata: ``Cron.parse("0 2 * * *").matches(adesso)``."""

    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = domenica ... 6 = sabato
    any_day: bool
    any_weekday: bool

    @classmethod
    def parse(cls, expression: str) -> Cron:
        """Legge l'espressione.

        Raises:
            ValueError: se non è un'espressione cron valida, con il campo sbagliato.
        """
        text = ALIASES.get(expression.strip().lower(), expression.strip())
        parts = text.split()
        if len(parts) != 5:
            raise ValueError(
                f"Espressione cron '{expression}' non valida: servono 5 campi "
                "(minuto ora giorno mese giorno-della-settimana), es. '0 2 * * *'."
            )
        values = [
            _field(part, name, low, high, names, expression)
            for part, (name, low, high, names) in zip(parts, FIELDS, strict=True)
        ]
        return cls(
            expression=text,
            minutes=values[0],
            hours=values[1],
            days=values[2],
            months=values[3],
            weekdays=frozenset(day % 7 for day in values[4]),
            any_day=parts[2].startswith("*"),
            any_weekday=parts[4].startswith("*"),
        )

    def matches(self, when: datetime) -> bool:
        """``True`` se l'espressione scatta nel minuto di ``when`` (secondi ignorati)."""
        return (
            when.minute in self.minutes
            and when.hour in self.hours
            and when.month in self.months
            and self.day_matches(when.date())
        )

    def day_matches(self, day: date) -> bool:
        in_month = day.day in self.days
        in_week = day.isoweekday() % 7 in self.weekdays
        if self.any_day and self.any_weekday:
            return True
        if self.any_day:
            return in_week
        if self.any_weekday:
            return in_month
        return in_month or in_week  # come cron: tutti e due limitati, ne basta uno

    def next_after(self, when: datetime) -> datetime:
        """Il primo minuto **dopo** ``when`` in cui l'espressione scatta (stesso fuso di ``when``).

        Raises:
            ValueError: se non scatta mai (es. il 31 febbraio).
        """
        moment = when.replace(second=0, microsecond=0, tzinfo=None) + timedelta(minutes=1)
        limit = moment.year + SEARCH_YEARS
        while moment.year <= limit:
            if moment.month not in self.months:
                year, month = (moment.year + 1, 1) if moment.month == 12 else (moment.year, moment.month + 1)
                moment = datetime(year, month, 1)
            elif not self.day_matches(moment.date()):
                moment = datetime.combine(moment.date() + timedelta(days=1), datetime.min.time())
            elif moment.hour not in self.hours:
                moment = moment.replace(minute=0) + timedelta(hours=1)
            elif moment.minute not in self.minutes:
                moment += timedelta(minutes=1)
            else:
                return moment.replace(tzinfo=when.tzinfo)
        raise ValueError(f"L'espressione cron '{self.expression}' non scatta mai.")

    def last_before(self, when: datetime) -> datetime:
        """L'ultimo minuto, fino a ``when`` compreso, in cui l'espressione scatta (stesso fuso di ``when``).

        Raises:
            ValueError: se non scatta mai.
        """
        moment = when.replace(second=0, microsecond=0, tzinfo=None)
        limit = moment.year - SEARCH_YEARS
        minute = timedelta(minutes=1)
        while moment.year >= limit:
            if moment.month not in self.months:
                moment = moment.replace(day=1, hour=0, minute=0) - minute  # l'ultimo minuto del mese prima
            elif not self.day_matches(moment.date()):
                moment = datetime.combine(moment.date(), datetime.min.time()) - minute
            elif moment.hour not in self.hours:
                moment = moment.replace(minute=0) - minute
            elif moment.minute not in self.minutes:
                moment -= minute
            else:
                return moment.replace(tzinfo=when.tzinfo)
        raise ValueError(f"L'espressione cron '{self.expression}' non scatta mai.")

    def __str__(self) -> str:
        return self.expression


def _field(
    text: str, name: str, low: int, high: int, names: dict[str, int], expression: str
) -> frozenset[int]:
    """I valori di un campo: ``*/15`` → {0, 15, 30, 45}."""

    def error(detail: str) -> ValueError:
        return ValueError(f"Espressione cron '{expression}': {name} '{text}' non valido ({detail}).")

    def number(value: str) -> int:
        value = value.lower()
        if value in names:
            return names[value]
        if not value.isdigit():
            raise error(f"'{value}' non è un numero")
        result = int(value)
        if not low <= result <= high:
            raise error(f"ammessi da {low} a {high}")
        return result

    found: set[int] = set()
    for part in text.split(","):
        base, slash, step_text = part.partition("/")
        step = 1
        if slash:
            if not step_text.isdigit() or int(step_text) == 0:
                raise error("il passo dopo '/' è un numero maggiore di zero")
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            first, _, last = base.partition("-")
            start, end = number(first), number(last)
            if start > end:
                raise error(f"l'intervallo {base} va dal più piccolo al più grande")
        else:
            start = number(base)
            end = high if slash else start
        found.update(range(start, end + 1, step))
    return frozenset(found)
