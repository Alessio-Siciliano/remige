"""SmtpTransport: l'invio vero contro il server SMTP finto, e gli errori tradotti in MailError."""

from __future__ import annotations

import re
import smtplib
import socket
import ssl
from typing import Any
from unittest import mock

import pytest

from remige import ConfigError
from remige.modules.mail import Attachment, InvalidMessage, MailError, Message, SmtpTransport
from remige.modules.mail.smtp import smtp_error

from ...helpers import campi_del_log, righe_del_log
from .smtp_server import FakeSmtpServer


def trasporto(server: FakeSmtpServer, **opzioni: Any) -> SmtpTransport:
    return SmtpTransport(server.host, server.port, starttls=False, timeout=5, **opzioni)


def email(**campi: Any) -> Message:
    valori: dict[str, Any] = {
        "to": "ada@example.com",
        "subject": "Prova",
        "text": "Ciao",
        "sender": "noreply@negozio.it",
    }
    valori.update(campi)
    return Message(**valori)


def test_consegna_al_server(smtp_server: FakeSmtpServer) -> None:
    inviata = email(
        to="Ada <ada@example.com>",
        cc="bob@example.com",
        bcc="segreto@example.com",
        subject="Fattura è pronta",
        html="<p>Ciao <b>Ada</b></p>",
        attachments=[Attachment("fattura.pdf", b"%PDF-1.7")],
        message_id="<1@negozio.it>",
    )
    with righe_del_log("remige.mail") as righe, campi_del_log("remige.mail") as campi:
        assert trasporto(smtp_server).send(inviata) == ()
    [campi_inviata] = campi
    assert isinstance(campi_inviata.pop("remige.mail.duration_ms"), int)
    assert campi_inviata == {
        "event.name": "remige.mail.sent",
        "remige.mail.subject": "Fattura è pronta",
        "remige.mail.transport": f"smtp ({smtp_server.host}:{smtp_server.port})",
        "remige.mail.recipients": 3,  # quanti, mai chi
    }
    # quanti destinatari, non chi: gli indirizzi sono dati personali
    assert re.fullmatch(
        rf'INFO Email "Fattura è pronta": inviata con smtp \({smtp_server.host}:{smtp_server.port}\) '
        r"in \d+ ms, 3 destinatari",
        righe[0],
    )
    [arrivata] = smtp_server.messages
    assert arrivata.sender == "noreply@negozio.it"
    assert arrivata.recipients == ["ada@example.com", "bob@example.com", "segreto@example.com"]  # la busta
    mime = arrivata.email
    assert "Bcc" not in mime and "segreto" not in arrivata.data.decode()
    assert mime["Subject"] == "Fattura è pronta"
    assert mime["Message-ID"] == "<1@negozio.it>"
    assert mime.get_body(("plain",)).get_content().strip() == "Ciao"  # type: ignore[union-attr]
    [allegato] = list(mime.iter_attachments())
    assert (allegato.get_content_type(), allegato.get_content()) == ("application/pdf", b"%PDF-1.7")
    assert smtp_server.commands[-1].upper() == "QUIT"


def test_dominio_accentato_in_punycode_nella_busta(smtp_server: FakeSmtpServer) -> None:
    trasporto(smtp_server).send(email(to="mario@caffè.it", sender="noreply@négozio.it"))
    [arrivata] = smtp_server.messages
    assert arrivata.recipients == ["mario@xn--caff-8oa.it"]
    assert arrivata.sender == "noreply@xn--ngozio-bva.it"


def test_una_connessione_sola_per_piu_email(smtp_server: FakeSmtpServer) -> None:
    smtp = trasporto(smtp_server)
    with smtp.session() as invia:
        for numero in range(3):
            invia(email(subject=f"Numero {numero}"))
    assert smtp_server.connections == 1
    assert [m.email["Subject"] for m in smtp_server.messages] == ["Numero 0", "Numero 1", "Numero 2"]


def test_alcuni_destinatari_rifiutati(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["nessuno@example.com"] = (550, "utente sconosciuto")
    with righe_del_log("remige.mail") as righe:
        rifiutati = trasporto(smtp_server).send(email(to=["ada@example.com", "nessuno@example.com"]))
    assert rifiutati == ("nessuno@example.com",)
    assert righe[0].endswith(" ms, 1 destinatario")  # solo quelli accettati
    assert smtp_server.messages[0].recipients == ["ada@example.com"]


def test_tutti_i_destinatari_rifiutati(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["nessuno@example.com"] = (550, "utente sconosciuto")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email(to="nessuno@example.com"))
    assert str(errore.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): il destinatario è stato rifiutato "
        "(550 utente sconosciuto). Gli indirizzi sono in MailError.refused."
    )
    assert errore.value.refused == ("nessuno@example.com",)
    assert errore.value.temporary is False
    smtp_server.reject_rcpt["nessuno@example.com"] = (452, "casella piena, riprova")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email(to="nessuno@example.com"))
    assert errore.value.temporary is True


def test_i_rifiutati_non_finiscono_nel_messaggio(smtp_server: FakeSmtpServer) -> None:
    # il server ripete l'indirizzo nella risposta, come Postfix: il messaggio finisce nel log
    for indirizzo in ("ada@example.com", "bob@example.com"):
        smtp_server.reject_rcpt[indirizzo] = (550, f"5.1.1 <{indirizzo}>: Recipient address rejected")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email(to=["ada@example.com", "bob@example.com"]))
    assert str(errore.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): tutti e 2 i destinatari rifiutati "
        "(550 5.1.1 <destinatario>: Recipient address rejected). Gli indirizzi sono in MailError.refused."
    )
    assert errore.value.refused == ("ada@example.com", "bob@example.com")


def test_risposte_diverse_una_volta_ciascuna(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_rcpt["ada@example.com"] = (550, "utente sconosciuto")
    smtp_server.reject_rcpt["bob@example.com"] = (452, "casella piena")
    smtp_server.reject_rcpt["eva@example.com"] = (550, "utente sconosciuto")
    with pytest.raises(
        MailError, match=r"tutti e 3 i destinatari rifiutati \(550 utente sconosciuto; 452 casella piena\)\."
    ) as errore:
        trasporto(smtp_server).send(email(to=["ada@example.com", "bob@example.com", "eva@example.com"]))
    assert errore.value.temporary is False  # uno è definitivo: riprovare non li salva tutti


def test_l_indirizzo_si_nasconde_anche_riscritto_dal_server() -> None:
    # maiuscole cambiate dal server, e un destinatario che contiene l'indirizzo di un altro
    rifiutati = smtplib.SMTPRecipientsRefused(
        {"ada@example.com": (550, b"ADA@EXAMPLE.COM.IT e Ada@Example.com sconosciuti")}
    )
    errore = smtp_error(
        rifiutati, SmtpTransport("smtp.example.com"), ["ada@example.com", "ada@example.com.it"]
    )
    assert str(errore) == (
        "smtp (smtp.example.com:587): il destinatario è stato rifiutato "
        "(550 <destinatario> e <destinatario> sconosciuti). Gli indirizzi sono in MailError.refused."
    )


def test_dominio_accentato_nascosto_in_entrambe_le_forme() -> None:
    errore = smtp_error(
        smtplib.SMTPDataError(552, b"mario@xn--caff-8oa.it e mario@caff\xc3\xa8.it: casella piena"),
        SmtpTransport("smtp.example.com"),
        ["mario@caffè.it", "mario@xn--caff-8oa.it"],
    )
    assert str(errore) == (
        "smtp (smtp.example.com:587): il server ha risposto "
        "552 <destinatario> e <destinatario>: casella piena."
    )


def test_risposta_dopo_i_destinatari_senza_indirizzi(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (552, "5.2.2 <ada@example.com>: Mailbox full")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email(to="ada@example.com"))
    assert str(errore.value) == (
        f"smtp ({smtp_server.host}:{smtp_server.port}): il server ha risposto "
        "552 5.2.2 <destinatario>: Mailbox full."
    )
    assert errore.value.refused == ()  # non li ha rifiutati tutti: niente da elencare


def test_mittente_rifiutato(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_mail = (553, "mittente non permesso")
    with pytest.raises(
        MailError, match="mittente noreply@negozio.it rifiutato .*controlla MAIL_FROM"
    ) as errore:
        trasporto(smtp_server).send(email())
    assert errore.value.temporary is False


def test_mittente_rifiutato_resta_nel_messaggio(smtp_server: FakeSmtpServer) -> None:
    # è il tuo MAIL_FROM, non il dato di una persona: serve vederlo per correggerlo
    smtp_server.reject_mail = (553, "<noreply@negozio.it>: Sender address rejected")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email())
    assert "mittente noreply@negozio.it rifiutato (553 <noreply@negozio.it>: Sender address rejected)" in str(
        errore.value
    )


def test_altri_errori_smtp_senza_indirizzi() -> None:
    transport = SmtpTransport("smtp.example.com")
    destinatari = ["ada@example.com"]
    casi = {
        smtplib.SMTPServerDisconnected(
            "chiusa dopo ada@example.com"
        ): "la connessione si è chiusa (chiusa dopo <destinatario>)",
        smtplib.SMTPException("ada@example.com?"): "smtp (smtp.example.com:587): <destinatario>?.",
        smtplib.SMTPNotSupportedError(
            "SMTPUTF8 per ada@example.com"
        ): "non supporta quello che chiedi (SMTPUTF8 per <destinatario>)",
        smtplib.SMTPAuthenticationError(
            535, b"no per ada@example.com"
        ): "utente e password rifiutati (535 no per <destinatario>)",
    }
    for eccezione, atteso in casi.items():
        messaggio = str(smtp_error(eccezione, transport, destinatari))
        assert atteso in messaggio
        assert "ada@" not in messaggio


def test_server_occupato_si_riprova(smtp_server: FakeSmtpServer) -> None:
    smtp_server.reject_data = (451, "troppe email, riprova tra poco")
    with pytest.raises(MailError, match=r"ha risposto 451 troppe email") as errore:
        trasporto(smtp_server).send(email())
    assert errore.value.temporary is True
    smtp_server.reject_data = (554, "contenuto rifiutato")
    with pytest.raises(MailError) as errore:
        trasporto(smtp_server).send(email())
    assert errore.value.temporary is False


def test_senza_mittente(smtp_server: FakeSmtpServer) -> None:
    with pytest.raises(InvalidMessage, match="Manca il mittente: imposta MAIL_FROM"):
        trasporto(smtp_server).send(email(sender=None))


def test_ping(smtp_server: FakeSmtpServer) -> None:
    assert trasporto(smtp_server).ping() == (250, "OK")
    smtp_server.noop = (421, "servizio non disponibile")
    assert trasporto(smtp_server).ping() == (421, "servizio non disponibile")
    assert not smtp_server.messages


def test_server_che_non_risponde() -> None:
    with socket.socket() as libero:
        libero.bind(("127.0.0.1", 0))
        porta = libero.getsockname()[1]
    smtp = SmtpTransport("127.0.0.1", porta, starttls=False, timeout=2)
    with pytest.raises(MailError, match="connessione rifiutata. La porta è giusta") as errore:
        smtp.send(email())
    assert errore.value.temporary is True


def test_describe_e_server() -> None:
    assert SmtpTransport("smtp.example.com").describe() == "smtp (smtp.example.com:587)"
    assert (
        SmtpTransport("b.example.com", 465, use_ssl=True, name="riserva").describe()
        == "riserva (b.example.com:465)"
    )


def test_login_in_chiaro_rifiutato() -> None:
    with pytest.raises(ConfigError, match="Login SMTP senza cifratura"):
        SmtpTransport("smtp.example.com", 25, username="io", starttls=False)
    SmtpTransport("localhost", 25, username="io", starttls=False, insecure_login=True)  # se lo sai


# -- TLS e login, con smtplib sostituito ------------------------------------------------------------


@pytest.fixture
def smtp_finto(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    finto = mock.MagicMock()
    finto.return_value.send_message.return_value = {}
    monkeypatch.setattr(smtplib, "SMTP", finto)
    return finto


@pytest.fixture
def smtp_ssl_finto(monkeypatch: pytest.MonkeyPatch) -> mock.MagicMock:
    finto = mock.MagicMock()
    finto.return_value.send_message.return_value = {}
    monkeypatch.setattr(smtplib, "SMTP_SSL", finto)
    return finto


def test_starttls_e_login(smtp_finto: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com", username="io", password="segreta", timeout=7).send(email())
    smtp_finto.assert_called_once_with("smtp.example.com", 587, timeout=7)
    connessione = smtp_finto.return_value
    connessione.starttls.assert_called_once()
    assert isinstance(connessione.starttls.call_args.kwargs["context"], ssl.SSLContext)
    connessione.login.assert_called_once_with("io", "segreta")
    connessione.send_message.assert_called_once()
    assert connessione.send_message.call_args.kwargs == {
        "from_addr": "noreply@negozio.it",
        "to_addrs": ["ada@example.com"],
    }
    connessione.quit.assert_called_once()


def test_ssl_diretto_sulla_465(smtp_ssl_finto: mock.MagicMock, smtp_finto: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com", 465, username="io", use_ssl=True).send(email())
    assert smtp_ssl_finto.call_args.args == ("smtp.example.com", 465)
    assert isinstance(smtp_ssl_finto.call_args.kwargs["context"], ssl.SSLContext)
    smtp_ssl_finto.return_value.starttls.assert_not_called()  # già cifrata
    smtp_ssl_finto.return_value.login.assert_called_once_with("io", "")
    smtp_finto.assert_not_called()


def test_senza_utente_niente_login(smtp_finto: mock.MagicMock) -> None:
    SmtpTransport("smtp.example.com").send(email())
    smtp_finto.return_value.login.assert_not_called()


def test_un_quit_che_fallisce_non_conta(smtp_finto: mock.MagicMock) -> None:
    smtp_finto.return_value.quit.side_effect = smtplib.SMTPServerDisconnected("già chiusa")
    SmtpTransport("smtp.example.com").send(email())  # l'email è partita: nessun errore
    smtp_finto.return_value.close.assert_called_once()


@pytest.mark.parametrize(
    ("dove", "eccezione", "messaggio", "temporaneo"),
    [
        (
            "login",
            smtplib.SMTPAuthenticationError(535, b"5.7.8 credenziali non valide"),
            r"utente e password rifiutati \(535 5.7.8 credenziali non valide\). Controlla MAIL_USERNAME",
            False,
        ),
        ("login", smtplib.SMTPAuthenticationError(454, b"riprova"), "utente e password rifiutati", True),
        (
            "login",
            smtplib.SMTPNotSupportedError("SMTP AUTH extension not supported by server."),
            "il server non supporta quello che chiedi",
            False,
        ),
        (
            "starttls",
            smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server."),
            "Porta 587: MAIL_STARTTLS=true",
            False,
        ),
        (
            "starttls",
            ssl.SSLCertVerificationError(1, "certificate verify failed"),
            "il certificato TLS del server non è valido",
            False,
        ),
        ("starttls", ssl.SSLError(1, "wrong version number"), "errore TLS", False),
        (
            "starttls",
            smtplib.SMTPServerDisconnected("Connection unexpectedly closed"),
            "la connessione si è chiusa",
            True,
        ),
        (
            "starttls",
            smtplib.SMTPHeloError(501, b"helo non valido"),
            "il server ha risposto 501 helo non valido",
            False,
        ),
        ("starttls", smtplib.SMTPException("strano"), "smtp \\(smtp.example.com:587\\): strano", True),
    ],
)
def test_errori_durante_la_connessione(
    smtp_finto: mock.MagicMock, dove: str, eccezione: Exception, messaggio: str, temporaneo: bool
) -> None:
    getattr(smtp_finto.return_value, dove).side_effect = eccezione
    with pytest.raises(MailError, match=messaggio) as errore:
        SmtpTransport("smtp.example.com", username="io").send(email())
    assert errore.value.temporary is temporaneo
    assert errore.value.__cause__ is eccezione
    smtp_finto.return_value.close.assert_called_once()  # la connessione non resta aperta


@pytest.mark.parametrize(
    ("eccezione", "messaggio"),
    [
        (
            socket.gaierror(-2, "Name or service not known"),
            "il server smtp.example.com non si trova .* Controlla MAIL_HOST",
        ),
        (TimeoutError("timed out"), "nessuna risposta entro 3 s"),
        (ConnectionRefusedError(111, "Connection refused"), "connessione rifiutata"),
        (OSError(101, "Network is unreachable"), "impossibile collegarsi"),
    ],
)
def test_errori_di_rete(smtp_finto: mock.MagicMock, eccezione: Exception, messaggio: str) -> None:
    smtp_finto.side_effect = eccezione
    with pytest.raises(MailError, match=messaggio) as errore:
        SmtpTransport("smtp.example.com", timeout=3).send(email())
    assert errore.value.temporary is True


def test_un_errore_che_non_viene_da_smtp_resta_com_e(smtp_finto: mock.MagicMock) -> None:
    smtp_finto.return_value.send_message.side_effect = KeyError("bug")
    with pytest.raises(KeyError):
        SmtpTransport("smtp.example.com").send(email())
    smtp_finto.side_effect = KeyError("bug")
    with pytest.raises(KeyError):
        SmtpTransport("smtp.example.com").send(email())
    assert isinstance(smtp_error(KeyError("x"), SmtpTransport("h")), KeyError)
