"""Cron expressions: parsing, errors, when they fire and the next run."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from remige.modules.schedule import Cron


@pytest.mark.parametrize(
    ("expression", "minutes", "hours"),
    [
        ("* * * * *", set(range(60)), set(range(24))),
        ("*/15 * * * *", {0, 15, 30, 45}, set(range(24))),
        ("5 9-11 * * *", {5}, {9, 10, 11}),
        ("0,30 8-18/5 * * *", {0, 30}, {8, 13, 18}),
        ("10/20 * * * *", {10, 30, 50}, set(range(24))),
    ],
)
def test_minutes_and_hours(expression: str, minutes: set[int], hours: set[int]) -> None:
    cron = Cron.parse(expression)
    assert cron.minutes == minutes and cron.hours == hours
    assert str(cron) == expression


def test_month_and_day_names_and_sunday_7() -> None:
    cron = Cron.parse("0 0 * JAN-mar SUN,wed,7")
    assert cron.months == {1, 2, 3}
    assert cron.weekdays == {0, 3}


@pytest.mark.parametrize(("alias", "expression"), [("@daily", "0 0 * * *"), ("@HOURLY", "0 * * * *")])
def test_alias(alias: str, expression: str) -> None:
    assert Cron.parse(alias).expression == expression


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("* * * *", "it needs 5 fields"),
        ("60 * * * *", "allowed from 0 to 59"),
        ("* 24 * * *", "allowed from 0 to 23"),
        ("* * 0 * *", "allowed from 1 to 31"),
        ("* * * xyz *", "'xyz' is not a number"),
        ("*/0 * * * *", "the step"),
        ("*/a * * * *", "the step"),
        ("30-10 * * * *", "from the smaller number to the larger"),
        ("* * * * 8", "allowed from 0 to 7"),
    ],
)
def test_errors(expression: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Cron.parse(expression)


def test_matches() -> None:
    cron = Cron.parse("30 8 * * *")
    assert cron.matches(datetime(2026, 12, 14, 8, 30, 59))
    assert not cron.matches(datetime(2026, 12, 14, 8, 31))
    assert not cron.matches(datetime(2026, 12, 14, 9, 30))
    assert not Cron.parse("* * * 1 *").matches(datetime(2026, 12, 14, 8, 30))


def test_day_of_month_and_day_of_week() -> None:
    monday_14 = datetime(2026, 12, 14, 0, 0)  # Monday, December 14, 2026
    tuesday_1 = datetime(2026, 12, 1, 0, 0)
    wednesday_2 = datetime(2026, 12, 2, 0, 0)
    only_monday = Cron.parse("0 0 * * mon")
    only_the_first = Cron.parse("0 0 1 * *")
    both = Cron.parse("0 0 1 * mon")  # as cron: the first of the month OR Monday
    assert only_monday.matches(monday_14) and not only_monday.matches(tuesday_1)
    assert only_the_first.matches(tuesday_1) and not only_the_first.matches(monday_14)
    assert both.matches(monday_14) and both.matches(tuesday_1)
    assert not both.matches(wednesday_2)


@pytest.mark.parametrize(
    ("expression", "start", "expected"),
    [
        ("* * * * *", datetime(2026, 12, 11, 10, 0, 30), datetime(2026, 12, 11, 10, 1)),
        ("0 2 * * *", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 12, 2, 0)),
        ("0 2 * * *", datetime(2026, 12, 11, 1, 59), datetime(2026, 12, 11, 2, 0)),
        ("0 8 * * mon", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 14, 8, 0)),
        ("0 0 1 * *", datetime(2026, 12, 11, 10, 0), datetime(2027, 1, 1, 0, 0)),
        ("0 0 1 3 *", datetime(2026, 12, 11, 10, 0), datetime(2027, 3, 1, 0, 0)),
        ("0 0 29 2 *", datetime(2026, 12, 11, 10, 0), datetime(2028, 2, 29, 0, 0)),
        ("15 */6 * * *", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 11, 12, 15)),
    ],
)
def test_next_after(expression: str, start: datetime, expected: datetime) -> None:
    assert Cron.parse(expression).next_after(start) == expected


def test_next_after_keeps_the_time_zone() -> None:
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    assert Cron.parse("0 12 * * *").next_after(now) == datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def test_an_expression_that_never_fires() -> None:
    with pytest.raises(ValueError, match="never fires"):
        Cron.parse("0 0 31 2 *").next_after(datetime(2026, 12, 11))


@pytest.mark.parametrize(
    ("expression", "start", "expected"),
    [
        ("* * * * *", datetime(2026, 12, 11, 10, 0, 30), datetime(2026, 12, 11, 10, 0)),
        ("0 2 * * *", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 11, 2, 0)),
        ("0 2 * * *", datetime(2026, 12, 11, 1, 59), datetime(2026, 12, 10, 2, 0)),
        ("0 8 * * mon", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 7, 8, 0)),
        ("0 0 1 * *", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 1, 0, 0)),
        ("0 0 1 3 *", datetime(2026, 12, 11, 10, 0), datetime(2026, 3, 1, 0, 0)),
        ("0 0 29 2 *", datetime(2026, 12, 11, 10, 0), datetime(2024, 2, 29, 0, 0)),
        ("15 */6 * * *", datetime(2026, 12, 11, 10, 0), datetime(2026, 12, 11, 6, 15)),
    ],
)
def test_last_before(expression: str, start: datetime, expected: datetime) -> None:
    assert Cron.parse(expression).last_before(start) == expected


def test_last_before_keeps_the_time_zone_and_never_fires() -> None:
    now = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    assert Cron.parse("0 2 * * *").last_before(now) == datetime(2026, 12, 11, 2, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="never fires"):
        Cron.parse("0 0 31 2 *").last_before(now)
