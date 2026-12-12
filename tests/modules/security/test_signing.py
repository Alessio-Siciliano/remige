from __future__ import annotations

from datetime import timedelta

import pytest

from remige.modules.security import BadSignature, Keys, SignatureExpired, Signer

CHIAVE = "k" * 40
ALTRA = "a" * 40


class Ora:
    def __init__(self) -> None:
        self.adesso = 1_800_000_000.0

    def __call__(self) -> float:
        return self.adesso


@pytest.fixture
def ora() -> Ora:
    return Ora()


@pytest.fixture
def signer(ora: Ora) -> Signer:
    return Signer(Keys(CHIAVE), clock=ora)


def test_firma_e_rilegge(signer: Signer) -> None:
    token = signer.sign("ada@example.com", purpose="conferma-email")
    assert token.count(".") == 2
    assert signer.unsign(token, purpose="conferma-email") == "ada@example.com"


def test_dati_json(signer: Signer) -> None:
    dati = {"id": 7, "ruoli": ["admin"], "nome": "Àda"}
    assert signer.loads(signer.dumps(dati, purpose="invito"), purpose="invito") == dati


def test_firmato_non_vuol_dire_segreto(signer: Signer) -> None:
    import base64

    corpo = signer.dumps({"id": 7}, purpose="invito").split(".")[0]
    assert base64.urlsafe_b64decode(corpo + "==") == b'{"id":7}'


def test_un_altro_purpose_non_vale(signer: Signer) -> None:
    token = signer.dumps({"id": 7}, purpose="conferma-email")
    with pytest.raises(BadSignature, match="Firma non valida"):
        signer.loads(token, purpose="reset-password")


def test_purpose_obbligatorio(signer: Signer) -> None:
    with pytest.raises(ValueError, match="Serve un purpose"):
        signer.sign("x", purpose="")
    with pytest.raises(ValueError, match="Serve un purpose"):
        signer.unsign("a.b.c", purpose="")


def test_modificato_o_falso(signer: Signer) -> None:
    token = signer.dumps({"id": 7}, purpose="invito")
    corpo, scadenza, firma = token.split(".")
    altro_corpo = signer.dumps({"id": 1}, purpose="invito").split(".")[0]
    for falso in (
        f"{altro_corpo}.{scadenza}.{firma}",
        f"{corpo}.9999999999.{firma}",
        f"{corpo}.{scadenza}.{firma[:-2]}AA",
        f"{corpo}.{scadenza}",
        "",
        "a.b.c.d",
    ):
        with pytest.raises(BadSignature):
            signer.loads(falso, purpose="invito")


def test_un_altra_chiave_non_vale(signer: Signer, ora: Ora) -> None:
    token = Signer(Keys(ALTRA), clock=ora).sign("x", purpose="p")
    with pytest.raises(BadSignature):
        signer.unsign(token, purpose="p")


@pytest.mark.parametrize("durata", [3600, 3600.0, timedelta(hours=1)])
def test_scadenza(signer: Signer, ora: Ora, durata: float | timedelta) -> None:
    token = signer.sign("x", purpose="reset-password", expires_in=durata)
    ora.adesso += 3599
    assert signer.unsign(token, purpose="reset-password") == "x"
    ora.adesso += 1
    with pytest.raises(SignatureExpired, match="Token scaduto"):
        signer.unsign(token, purpose="reset-password")


def test_scaduto_e_anche_una_firma_non_valida(signer: Signer, ora: Ora) -> None:
    token = signer.sign("x", purpose="p", expires_in=-1)
    with pytest.raises(BadSignature):  # un solo except basta per entrambi
        signer.unsign(token, purpose="p")


def test_senza_scadenza_vale_sempre(signer: Signer, ora: Ora) -> None:
    token = signer.sign("x", purpose="p")
    ora.adesso += 10 * 365 * 86400
    assert signer.unsign(token, purpose="p") == "x"


def test_rotazione_della_chiave(ora: Ora) -> None:
    vecchio = Signer(Keys(ALTRA), clock=ora)
    token_vecchio = vecchio.sign("x", purpose="p")
    nuovo = Signer(Keys(CHIAVE, previous=(ALTRA,)), clock=ora)
    assert nuovo.unsign(token_vecchio, purpose="p") == "x"  # la vecchia vale in lettura
    token_nuovo = nuovo.sign("x", purpose="p")
    assert Signer(Keys(CHIAVE), clock=ora).unsign(token_nuovo, purpose="p") == "x"  # si firma con la nuova
    with pytest.raises(BadSignature):
        vecchio.unsign(token_nuovo, purpose="p")
