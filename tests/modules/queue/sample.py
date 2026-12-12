"""Job, eventi e listener di prova: in un modulo, come in un progetto, così il worker li ritrova."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any, ClassVar

from remige.modules.database import Connection
from remige.modules.queue import Job

#: quello che i job e i listener hanno fatto, per controllarlo nei test.
LOG: list[str] = []


class Livello(Enum):
    BASSO = 1
    ALTO = 2


@dataclass
class Indirizzo:
    citta: str
    cap: str


@dataclass
class Saluta(Job):
    nome: str

    def handle(self) -> None:
        LOG.append(f"ciao {self.nome}")


@dataclass
class ContaUtenti(Job):
    etichetta: str
    queue = "report"

    def handle(self, db: Connection) -> None:
        LOG.append(f"{self.etichetta}: {db.fetch_value('SELECT count(*) FROM users')}")


@dataclass
class SalutaAsync(Job):
    nome: str

    async def handle(self) -> None:
        LOG.append(f"ciao async {self.nome}")


@dataclass
class Fallisce(Job):
    motivo: str
    tries = 3
    backoff: ClassVar[Any] = [5, 30]

    def handle(self) -> None:
        raise RuntimeError(self.motivo)

    def failed(self, error: BaseException) -> None:
        LOG.append(f"fallito: {error}")


@dataclass
class DatoSbagliato(Job):
    """Riprovare non serve: should_retry() lo dice al worker."""

    valore: str
    tries = 3

    def handle(self) -> None:
        raise ValueError(f"valore non valido: {self.valore}")

    def should_retry(self, error: BaseException) -> bool:
        return not isinstance(error, ValueError)

    def failed(self, error: BaseException) -> None:
        LOG.append(f"fallito subito: {error}")


@dataclass
class FallisceAsync(Job):
    async def handle(self) -> None:
        raise RuntimeError("async rotto")

    async def failed(self, error: BaseException) -> None:
        LOG.append(f"fallito async: {error}")


@dataclass
class FailedRotto(Job):
    def handle(self) -> None:
        raise RuntimeError("primo errore")

    def failed(self, error: BaseException) -> None:
        raise RuntimeError("anche failed è rotto")


@dataclass
class TuttiITipi(Job):
    quando: date
    livello: Livello
    indirizzo: Indirizzo
    etichette: list[str] = field(default_factory=list)

    def handle(self) -> None:
        LOG.append(f"{self.quando} {self.livello.name} {self.indirizzo.citta} {self.etichette}")


@dataclass
class SenzaTipo(Job):
    def handle(self, servizio) -> None:  # type: ignore[no-untyped-def]
        LOG.append("mai")


@dataclass
class ConDefault(Job):
    def handle(self, volte: int = 2) -> None:
        LOG.append(f"volte {volte}")


# -- eventi e listener -----------------------------------------------------------------------


class EventoUtente:
    """La base degli eventi degli utenti: un listener su questa li riceve tutti."""


@dataclass(frozen=True)
class UtenteRegistrato(EventoUtente):
    utente_id: int
    email: str


@dataclass(frozen=True)
class UtenteEliminato(EventoUtente):
    utente_id: int


class ScriviStatistica:
    def __init__(self, db: Connection) -> None:
        self.db = db

    def handle(self, evento: UtenteRegistrato) -> None:
        self.db.execute("INSERT INTO stats (nome) VALUES (?)", (f"registrato {evento.utente_id}",))
        LOG.append(f"statistica {evento.utente_id}")


class MandaMail:
    after_commit = True

    def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"mail a {evento.email}")


class MandaMailAsync:
    after_commit = True

    async def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"mail async a {evento.email}")


class Audit:
    def handle(self, evento: EventoUtente) -> None:
        LOG.append(f"audit {type(evento).__name__}")


class InCoda:
    queued = True
    tries = 2
    backoff = 7
    queue = "mail"

    def handle(self, evento: UtenteRegistrato) -> None:
        LOG.append(f"in coda {evento.email}")

    def failed(self, evento: UtenteRegistrato, error: BaseException) -> None:
        LOG.append(f"in coda fallito {evento.email}: {error}")


class InCodaAsync:
    queued = True

    async def handle(self, evento: UtenteRegistrato) -> None:
        raise RuntimeError("listener async rotto")

    async def failed(self, evento: UtenteRegistrato, error: BaseException) -> None:
        LOG.append(f"in coda async fallito: {error}")


class InCodaSemplice:
    queued = True

    def handle(self, evento: UtenteRegistrato) -> None:
        raise RuntimeError("senza failed")


@dataclass
class ParametriVari(Job):
    def handle(self, *args: Any, senza_tipo=4, **kwargs: Any) -> None:  # type: ignore[no-untyped-def]
        LOG.append(f"vari {senza_tipo}")
