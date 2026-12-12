"""MAIL_KEEPALIVE: la connessione SMTP resta aperta tra un invio e l'altro, e si riapre quando serve."""

from __future__ import annotations

import os
import time
from typing import Any

import pytest

from remige import Application, Config, ConfigError, MailProvider
from remige.modules.mail import (
    FailoverTransport,
    LogTransport,
    Mailer,
    MailError,
    Message,
    SmtpTransport,
    Transport,
    smtp_from_config,
)

from .smtp_server import FakeSmtpServer


def trasporto(server: FakeSmtpServer, **opzioni: Any) -> SmtpTransport:
    opzioni.setdefault("keepalive", 30)
    return SmtpTransport(server.host, server.port, starttls=False, timeout=5, **opzioni)


def email(numero: int = 0) -> Message:
    return Message(to="ada@example.com", subject=f"Numero {numero}", text="Ciao", sender="noreply@negozio.it")


def quit_ricevuti(server: FakeSmtpServer) -> int:
    return sum(1 for comando in server.commands if comando.upper() == "QUIT")


def aspetta(condizione: Any, secondi: float = 3) -> None:
    fine = time.monotonic() + secondi
    while not condizione():
        assert time.monotonic() < fine, "la condizione non si è verificata in tempo"
        time.sleep(0.01)


def test_senza_keepalive_una_connessione_per_email(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server, keepalive=0)
    for numero in range(3):
        smtp.send(email(numero))
    assert smtp_server.connections == 3
    assert quit_ricevuti(smtp_server) == 3


def test_con_keepalive_riusa_la_connessione(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    for numero in range(3):
        smtp.send(email(numero))
    assert smtp_server.connections == 1
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Numero 0", "Numero 1", "Numero 2"]
    assert quit_ricevuti(smtp_server) == 0  # ancora aperta
    assert [c.upper() for c in smtp_server.commands].count("NOOP") == 2  # controllata prima di riusarla
    smtp.close()
    assert quit_ricevuti(smtp_server) == 1
    smtp.close()  # già chiusa: niente da fare
    assert quit_ricevuti(smtp_server) == 1


def test_anche_le_sessioni_riusano_la_connessione(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    with smtp.session() as invia:
        invia(email(1))
        invia(email(2))
    smtp.send(email(3))
    assert smtp_server.connections == 1
    smtp.close()


def test_si_chiude_dopo_keepalive_secondi_fermi(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server, keepalive=0.05)
    smtp.send(email(1))
    aspetta(lambda: quit_ricevuti(smtp_server) == 1)
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_scaduta_mentre_il_timer_non_e_ancora_partito(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    smtp.send(email(1))
    smtp._last_used -= 60  # ferma da più di keepalive secondi
    smtp.send(email(2))
    assert smtp_server.connections == 2
    assert quit_ricevuti(smtp_server) == 1
    smtp.close()


def test_il_timer_non_chiude_una_connessione_appena_usata(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    smtp.send(email(1))
    smtp._close_if_idle()  # un timer arrivato in ritardo, dopo un nuovo invio
    assert quit_ricevuti(smtp_server) == 0
    smtp.close()
    smtp._close_if_idle()  # e con la connessione già chiusa
    assert quit_ricevuti(smtp_server) == 1


def test_server_che_ha_chiuso_si_riapre_senza_doppioni(smtp_server: FakeSmtpServer) -> None:
    smtp_server.hang_up = True  # il server chiude dopo ogni email
    smtp = trasporto(smtp_server)
    for numero in range(3):
        smtp.send(email(numero))
    assert smtp_server.connections == 3
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Numero 0", "Numero 1", "Numero 2"]
    smtp.close()


def test_noop_rifiutato_si_riapre(smtp_server: FakeSmtpServer) -> None:
    smtp_server.noop = (421, "chiudo")
    smtp = trasporto(smtp_server)
    smtp.send(email(1))
    smtp.send(email(2))
    assert smtp_server.connections == 2
    assert len(smtp_server.messages) == 2
    smtp.close()


def test_massimo_di_email_per_connessione(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server, max_per_connection=2)
    for numero in range(5):
        smtp.send(email(numero))
    assert smtp_server.connections == 3
    smtp.close()


def test_dopo_un_errore_si_riparte_da_una_connessione_nuova(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    smtp_server.reject_data = (451, "riprova")
    with pytest.raises(MailError) as errore:
        smtp.send(email(1))
    assert errore.value.temporary
    smtp_server.reject_data = None
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_un_processo_figlio_non_usa_la_connessione_del_padre(
    smtp_server: FakeSmtpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    smtp = trasporto(smtp_server)
    smtp.send(email(1))
    monkeypatch.setattr(os, "getpid", lambda: -1)
    smtp.send(email(2))
    assert smtp_server.connections == 2
    smtp.close()


def test_server_irraggiungibile_con_keepalive() -> None:
    smtp = SmtpTransport("127.0.0.1", 1, starttls=False, timeout=1, keepalive=30)
    with pytest.raises(MailError, match="connessione rifiutata|impossibile collegarsi"):
        smtp.send(email())


def test_valori_non_validi() -> None:
    with pytest.raises(ConfigError, match="MAIL_KEEPALIVE non può essere negativo"):
        SmtpTransport("localhost", keepalive=-1)
    with pytest.raises(ConfigError, match="max_per_connection"):
        SmtpTransport("localhost", max_per_connection=0)


def test_dalle_impostazioni() -> None:
    assert smtp_from_config(Config({"MAIL_HOST": "smtp.example.com"})).keepalive == 0
    impostato = smtp_from_config(Config({"MAIL_HOST": "smtp.example.com", "MAIL_KEEPALIVE": "30"}))
    assert impostato.keepalive == 30
    riserva = smtp_from_config(
        Config({"MAIL_RISERVA_HOST": "r.example.com", "MAIL_RISERVA_KEEPALIVE": "5"}),
        "MAIL_RISERVA_",
        "riserva",
    )
    assert riserva.keepalive == 5


def test_app_shutdown_chiude_la_connessione(smtp_server: FakeSmtpServer) -> None:
    config = Config(
        {
            "MAIL_DRIVER": "smtp",
            "MAIL_HOST": smtp_server.host,
            "MAIL_PORT": str(smtp_server.port),
            "MAIL_STARTTLS": "false",
            "MAIL_KEEPALIVE": "30",
            "MAIL_FROM": "noreply@negozio.it",
        }
    )
    app = Application(providers=[MailProvider], config=config)
    mailer = app.resolve(Mailer)
    mailer.send(Message(to="ada@example.com", subject="Uno", text="Ciao"))
    mailer.send(Message(to="ada@example.com", subject="Due", text="Ciao"))
    assert smtp_server.connections == 1
    app.shutdown()
    assert quit_ricevuti(smtp_server) == 1


def test_failover_una_connessione_per_server_in_send_many(smtp_server: FakeSmtpServer) -> None:
    riserva = FakeSmtpServer().start()
    try:
        failover = FailoverTransport([trasporto(smtp_server, keepalive=0), trasporto(riserva, keepalive=0)])
        Mailer(failover).send_many([email(numero) for numero in range(3)])
        assert smtp_server.connections == 1
        assert riserva.connections == 0
    finally:
        riserva.stop()


def test_failover_passa_alla_riserva_e_ci_resta_nella_sessione(smtp_server: FakeSmtpServer) -> None:
    giu = SmtpTransport("127.0.0.1", 1, starttls=False, timeout=1)
    failover = FailoverTransport([giu, trasporto(smtp_server, keepalive=0)])
    Mailer(failover).send_many([email(numero) for numero in range(3)])
    assert smtp_server.connections == 1  # la riserva apre una sessione sola
    assert len(smtp_server.messages) == 3


def test_close_arriva_a_tutti_i_trasporti() -> None:
    chiusi: list[str] = []

    class Registra(Transport):
        def __init__(self, nome: str) -> None:
            self.nome = nome

        def send(self, message: Message) -> None:
            pass

        def close(self) -> None:
            chiusi.append(self.nome)

    Mailer(FailoverTransport([Registra("a"), Registra("b")])).close()
    assert chiusi == ["a", "b"]
    LogTransport().close()  # quello di base non fa niente
