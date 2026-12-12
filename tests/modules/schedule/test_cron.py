"""Le espressioni cron: lettura, errori, quando scattano e la prossima esecuzione."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from remige.modules.schedule import Cron


@pytest.mark.parametrize(
    ("espressione", "minuti", "ore"),
    [
        ("* * * * *", set(range(60)), set(range(24))),
        ("*/15 * * * *", {0, 15, 30, 45}, set(range(24))),
        ("5 9-11 * * *", {5}, {9, 10, 11}),
        ("0,30 8-18/5 * * *", {0, 30}, {8, 13, 18}),
        ("10/20 * * * *", {10, 30, 50}, set(range(24))),
    ],
)
def test_minuti_e_ore(espressione: str, minuti: set[int], ore: set[int]) -> None:
    cron = Cron.parse(espressione)
    assert cron.minutes == minuti and cron.hours == ore
    assert str(cron) == espressione


def test_nomi_di_mesi_e_giorni_e_la_domenica_7() -> None:
    cron = Cron.parse("0 0 * JAN-mar SUN,wed,7")
    assert cron.months == {1, 2, 3}
    assert cron.weekdays == {0, 3}


@pytest.mark.parametrize(("alias", "espressione"), [("@daily", "0 0 * * *"), ("@HOURLY", "0 * * * *")])
def test_alias(alias: str, espressione: str) -> None:
    assert Cron.parse(alias).expression == espressione


@pytest.mark.parametrize(
    ("espressione", "messaggio"),
    [
        ("* * * *", "servono 5 campi"),
        ("60 * * * *", "ammessi da 0 a 59"),
        ("* 24 * * *", "ammessi da 0 a 23"),
        ("* * 0 * *", "ammessi da 1 a 31"),
        ("* * * xyz *", "'xyz' non è un numero"),
        ("*/0 * * * *", "il passo"),
        ("*/a * * * *", "il passo"),
        ("30-10 * * * *", "dal più piccolo al più grande"),
        ("* * * * 8", "ammessi da 0 a 7"),
    ],
)
def test_errori(espressione: str, messaggio: str) -> None:
    with pytest.raises(ValueError, match=messaggio):
        Cron.parse(espressione)


def test_matches() -> None:
    cron = Cron.parse("30 8 * * *")
    assert cron.matches(datetime(2026, 12, 14, 8, 30, 59))
    assert not cron.matches(datetime(2026, 12, 14, 8, 31))
    assert not cron.matches(datetime(2026, 12, 14, 9, 30))
    assert not Cron.parse("* * * 1 *").matches(datetime(2026, 12, 14, 8, 30))


def test_giorno_del_mese_e_della_settimana() -> None:
    lunedi_14 = datetime(2026, 12, 14, 0, 0)  # lunedì 14 dicembre 2026
    martedi_1 = datetime(2026, 12, 1, 0, 0)
    mercoledi_2 = datetime(2026, 12, 2, 0, 0)
    solo_lunedi = Cron.parse("0 0 * * mon")
    solo_il_primo = Cron.parse("0 0 1 * *")
    tutti_e_due = Cron.parse("0 0 1 * mon")  # come cron: il primo del mese OPPURE lunedì
    assert solo_lunedi.matches(lunedi_14) and not solo_lunedi.matches(martedi_1)
    assert solo_il_primo.matches(martedi_1) and not solo_il_primo.matches(lunedi_14)
    assert tutti_e_due.matches(lunedi_14) and tutti_e_due.matches(martedi_1)
    assert not tutti_e_due.matches(mercoledi_2)


@pytest.mark.parametrize(
    ("espressione", "da", "prossima"),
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
def test_next_after(espressione: str, da: datetime, prossima: datetime) -> None:
    assert Cron.parse(espressione).next_after(da) == prossima


def test_next_after_tiene_il_fuso() -> None:
    adesso = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    assert Cron.parse("0 12 * * *").next_after(adesso) == datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def test_un_espressione_che_non_scatta_mai() -> None:
    with pytest.raises(ValueError, match="non scatta mai"):
        Cron.parse("0 0 31 2 *").next_after(datetime(2026, 12, 11))


@pytest.mark.parametrize(
    ("espressione", "da", "ultima"),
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
def test_last_before(espressione: str, da: datetime, ultima: datetime) -> None:
    assert Cron.parse(espressione).last_before(da) == ultima


def test_last_before_tiene_il_fuso_e_non_scatta_mai() -> None:
    adesso = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
    assert Cron.parse("0 2 * * *").last_before(adesso) == datetime(2026, 12, 11, 2, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="non scatta mai"):
        Cron.parse("0 0 31 2 *").last_before(adesso)
