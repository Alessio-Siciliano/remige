"""Cron expressions: ``"*/15 9-18 * * mon-fri"``, five fields separated by spaces.

::

    ┌──────── minute (0-59)
    │ ┌────── hour (0-23)
    │ │ ┌──── day of month (1-31)
    │ │ │ ┌── month (1-12 or jan-dec)
    │ │ │ │ ┌ day of week (0-7 or sun-sat; 0 and 7 are Sunday)
    * * * * *

In each field: ``*`` (all), a number, a range ``9-18``, a list ``1,15``, a step
``*/15`` or ``9-18/2``. As in cron, if both the day of month and the day of week are
restricted, either one is enough.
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
#: the fields, in order: name (for the errors), minimum, maximum, allowed names.
FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, MONTHS),
    ("day of week", 0, 7, WEEKDAYS),
)
#: after these years without a valid date the expression never fires (e.g. ``0 0 31 2 *``).
SEARCH_YEARS = 5


@dataclass(frozen=True)
class Cron:
    """A cron expression already checked: ``Cron.parse("0 2 * * *").matches(now)``."""

    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday ... 6 = Saturday
    any_day: bool
    any_weekday: bool

    @classmethod
    def parse(cls, expression: str) -> Cron:
        """Reads the expression.

        Raises:
            ValueError: if it's not a valid cron expression, with the wrong field.
        """
        text = ALIASES.get(expression.strip().lower(), expression.strip())
        parts = text.split()
        if len(parts) != 5:
            raise ValueError(
                f"Invalid cron expression '{expression}': it needs 5 fields "
                "(minute hour day month day-of-week), e.g. '0 2 * * *'."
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
        """``True`` if the expression fires in the minute of ``when`` (seconds ignored)."""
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
        return in_month or in_week  # as cron: both restricted, either one is enough

    def next_after(self, when: datetime) -> datetime:
        """The first minute **after** ``when`` in which the expression fires (same zone as ``when``).

        Raises:
            ValueError: if it never fires (e.g. February 31).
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
        raise ValueError(f"The cron expression '{self.expression}' never fires.")

    def last_before(self, when: datetime) -> datetime:
        """The last minute, up to ``when`` included, in which the expression fires (same zone as ``when``).

        Raises:
            ValueError: if it never fires.
        """
        moment = when.replace(second=0, microsecond=0, tzinfo=None)
        limit = moment.year - SEARCH_YEARS
        minute = timedelta(minutes=1)
        while moment.year >= limit:
            if moment.month not in self.months:
                moment = (
                    moment.replace(day=1, hour=0, minute=0) - minute
                )  # the last minute of the previous month
            elif not self.day_matches(moment.date()):
                moment = datetime.combine(moment.date(), datetime.min.time()) - minute
            elif moment.hour not in self.hours:
                moment = moment.replace(minute=0) - minute
            elif moment.minute not in self.minutes:
                moment -= minute
            else:
                return moment.replace(tzinfo=when.tzinfo)
        raise ValueError(f"The cron expression '{self.expression}' never fires.")

    def __str__(self) -> str:
        return self.expression


def _field(
    text: str, name: str, low: int, high: int, names: dict[str, int], expression: str
) -> frozenset[int]:
    """The values of a field: ``*/15`` → {0, 15, 30, 45}."""

    def error(detail: str) -> ValueError:
        return ValueError(f"Cron expression '{expression}': invalid {name} '{text}' ({detail}).")

    def number(value: str) -> int:
        value = value.lower()
        if value in names:
            return names[value]
        if not value.isdigit():
            raise error(f"'{value}' is not a number")
        result = int(value)
        if not low <= result <= high:
            raise error(f"allowed from {low} to {high}")
        return result

    found: set[int] = set()
    for part in text.split(","):
        base, slash, step_text = part.partition("/")
        step = 1
        if slash:
            if not step_text.isdigit() or int(step_text) == 0:
                raise error("the step after '/' is a number greater than zero")
            step = int(step_text)
        if base == "*":
            start, end = low, high
        elif "-" in base:
            first, _, last = base.partition("-")
            start, end = number(first), number(last)
            if start > end:
                raise error(f"write the range {base} from the smaller number to the larger")
        else:
            start = number(base)
            end = high if slash else start
        found.update(range(start, end + 1, step))
    return frozenset(found)
