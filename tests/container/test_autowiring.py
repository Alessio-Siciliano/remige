"""Test dell'autowiring: il Container costruisce le classi leggendo i tipi del costruttore."""

from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from typing import Any, Protocol, cast

import pytest

from remige import (
    Application,
    CircularDependencyError,
    Container,
    InvalidScopeError,
    ScopeMismatchError,
    ServiceNotRegisteredError,
    UnresolvableDependencyError,
)

from ..helpers import FakeResource

# Le classi stanno a livello di modulo: il Container risolve le annotazioni
# (stringhe, per `from __future__ import annotations`) nel modulo della classe.


class Connessione(FakeResource):
    pass


class Repository:
    def __init__(self, db: Connessione) -> None:
        self.db = db


class Mailer(ABC):
    @abstractmethod
    def invia(self, a: str) -> str: ...


class SmtpMailer(Mailer):
    def invia(self, a: str) -> str:
        return f"smtp:{a}"


class Clock(Protocol):
    def adesso(self) -> int: ...


class ClockFisso:
    def adesso(self) -> int:
        return 42


class Servizio:
    def __init__(self, repo: Repository, mailer: Mailer, db: Connessione) -> None:
        self.repo = repo
        self.mailer = mailer
        self.db = db


class ConDefault:
    def __init__(self, repo: Repository, tentativi: int = 3, nome: str | None = None) -> None:
        self.repo = repo
        self.tentativi = tentativi
        self.nome = nome


class ConOpzionale:
    def __init__(self, mailer: Mailer | None = None) -> None:
        self.mailer = mailer


class SenzaAnnotazione:
    def __init__(self, valore) -> None:  # type: ignore[no-untyped-def]
        self.valore = valore


class ConPrimitivo:
    def __init__(self, url: str) -> None:
        self.url = url


class Uovo:
    def __init__(self, gallina: Gallina) -> None:
        self.gallina = gallina


class Gallina:
    def __init__(self, uovo: Uovo) -> None:
        self.uovo = uovo


class CacheGlobale:
    """app_singleton che (sbagliando) chiede una connessione scoped, anche indirettamente."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo


class Configurazione:
    def __init__(self) -> None:
        self.url = "sqlite://"


class ClientHttp:
    def __init__(self, config: Configurazione) -> None:
        self.config = config


class UsaApplication:
    def __init__(self, app: Application) -> None:
        self.app = app


class Dipendenza:
    pass


class SoloPosizionale:
    def __init__(self, dep: Dipendenza, /) -> None:
        self.dep = dep


class ConVariadici:
    def __init__(self, dep: Dipendenza, *args: object, **kwargs: object) -> None:
        self.dep = dep
        self.extra = (args, kwargs)


class ConMailerObbligatorioOpzionale:
    """``Mailer | None`` senza default: se ``Mailer`` non è registrato riceve ``None``."""

    def __init__(self, mailer: Mailer | None) -> None:
        self.mailer = mailer


class ConUnione:
    def __init__(self, valore: int | str) -> None:
        self.valore = valore


class ConGenerico:
    def __init__(self, valori: list[int]) -> None:
        self.valori = valori


class ConValore:
    def __init__(self, valore: int) -> None:
        self.valore = valore


def fabbrica_valore(valore: int = 3) -> ConValore:
    return ConValore(valore)


# un parametro senza annotazione: il Container deve lasciargli il default
del fabbrica_valore.__annotations__["valore"]


class Riferimento:
    def __init__(self, altro: Dipendenza) -> None:
        self.altro = altro


# un'annotazione che punta a un nome inesistente (es. una classe definita dentro una funzione)
Riferimento.__init__.__annotations__["altro"] = "NonEsiste"


@pytest.fixture
def app_con_connessione(app: Application) -> Application:
    """Un'app con la sola ``Connessione`` scoped."""
    app.scoped(Connessione)
    return app


@pytest.fixture
def app_cablata(app_con_connessione: Application) -> Application:
    """Un'app con ``Connessione`` scoped e ``Mailer`` -> ``SmtpMailer`` app_singleton."""
    app_con_connessione.singleton(Mailer, SmtpMailer)
    return app_con_connessione


# --- autowiring -------------------------------------------------------------------------------------


def test_risolve_tutto_il_grafo_dal_costruttore(app_cablata: Application) -> None:
    with app_cablata.scope():
        servizio = app_cablata.resolve(Servizio)

    assert isinstance(servizio.mailer, SmtpMailer)
    assert servizio.repo.db is servizio.db  # stessa connessione scoped in tutto il grafo


def test_classe_concreta_non_registrata_si_costruisce_come_transient(app_cablata: Application) -> None:
    with app_cablata.scope():
        assert app_cablata.resolve(Repository) is not app_cablata.resolve(Repository)


def test_interfaccia_astratta_risolta_con_l_implementazione(app_cablata: Application) -> None:
    mailer = app_cablata.resolve(Mailer)
    assert mailer.invia("ada") == "smtp:ada"
    assert mailer is app_cablata.resolve(Mailer)  # app_singleton


def test_protocol_risolto_con_l_implementazione(app_cablata: Application) -> None:
    app_cablata.singleton(Clock, ClockFisso)
    assert app_cablata.resolve(Clock).adesso() == 42


def test_factory_con_parametri_risolti(app_cablata: Application) -> None:
    def crea_client(config: Configurazione) -> ClientHttp:
        return ClientHttp(config)

    app_cablata.singleton(Configurazione)
    app_cablata.singleton(ClientHttp, crea_client)

    assert app_cablata.resolve(ClientHttp).config is app_cablata.resolve(Configurazione)


def test_parametri_con_default_e_opzionali(app_cablata: Application) -> None:
    with app_cablata.scope():
        oggetto = app_cablata.resolve(ConDefault)
    assert (oggetto.tentativi, oggetto.nome) == (3, None)

    vuoto = Application()  # Mailer non registrato: l'opzionale riceve il suo default
    assert vuoto.resolve(ConOpzionale).mailer is None
    assert isinstance(app_cablata.resolve(ConOpzionale).mailer, SmtpMailer)


def test_application_e_container_si_possono_iniettare(app_cablata: Application) -> None:
    assert app_cablata.resolve(UsaApplication).app is app_cablata
    assert app_cablata.resolve(Container) is app_cablata.container


def test_singleton_che_dipende_da_singleton_senza_deadlock(app_cablata: Application) -> None:
    app_cablata.singleton(Configurazione)
    app_cablata.singleton(ClientHttp)
    risultati: list[ClientHttp] = []

    threads = [
        threading.Thread(target=lambda: risultati.append(app_cablata.resolve(ClientHttp))) for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert len(risultati) == 4
    assert len({id(r) for r in risultati}) == 1  # una sola istanza tra i thread


# --- errori dell'autowiring -------------------------------------------------------------------------


def test_classe_astratta_non_registrata(app_con_connessione: Application) -> None:
    with pytest.raises(ServiceNotRegisteredError, match="Mailer"):
        app_con_connessione.resolve(Mailer)


def test_parametro_senza_annotazione(app_con_connessione: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="valore"):
        app_con_connessione.resolve(SenzaAnnotazione)


def test_parametro_di_tipo_predefinito_senza_default(app_con_connessione: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="url"):
        app_con_connessione.resolve(ConPrimitivo)


def test_dipendenza_circolare(app_con_connessione: Application) -> None:
    with pytest.raises(CircularDependencyError, match="Uovo -> Gallina -> Uovo"):
        app_con_connessione.resolve(Uovo)


def test_singleton_che_dipende_da_scoped_anche_indirettamente(app_con_connessione: Application) -> None:
    # CacheGlobale -> Repository (transient) -> Connessione (scoped)
    app_con_connessione.singleton(CacheGlobale)
    with app_con_connessione.scope(), pytest.raises(ScopeMismatchError, match="CacheGlobale"):
        app_con_connessione.resolve(CacheGlobale)


def test_implementazione_che_non_estende_l_interfaccia(app_con_connessione: Application) -> None:
    with pytest.raises(TypeError):
        app_con_connessione.singleton(Mailer, ClockFisso)


def test_instance_del_tipo_sbagliato(app_con_connessione: Application) -> None:
    with pytest.raises(TypeError):
        app_con_connessione.instance(Mailer, ClockFisso())


def test_la_chiave_deve_essere_una_classe(app_con_connessione: Application) -> None:
    with pytest.raises(TypeError):
        app_con_connessione.singleton(lambda: "non una classe")


def test_scope_non_valido(app_con_connessione: Application) -> None:
    with pytest.raises(InvalidScopeError):
        app_con_connessione.register(Dipendenza, scope=cast(Any, "globale"))


def test_factory_non_callable(app_con_connessione: Application) -> None:
    with pytest.raises(TypeError):
        app_con_connessione.register(Dipendenza, cast(Any, 42))


def test_scope_of_di_un_servizio_non_registrato(app_con_connessione: Application) -> None:
    with pytest.raises(ServiceNotRegisteredError):
        app_con_connessione.container.scope_of(Dipendenza)


@pytest.mark.parametrize("classe", [ConUnione, ConGenerico], ids=lambda classe: classe.__name__)
def test_unione_e_generici_non_sono_risolvibili(
    app_con_connessione: Application, classe: type[object]
) -> None:
    with pytest.raises(UnresolvableDependencyError):
        app_con_connessione.resolve(classe)


def test_annotazione_con_nome_inesistente(app_con_connessione: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="livello di modulo"):
        app_con_connessione.resolve(Riferimento)


# --- forme meno comuni di costruttori e factory -----------------------------------------------------


def test_parametro_solo_posizionale(app: Application) -> None:
    assert isinstance(app.resolve(SoloPosizionale).dep, Dipendenza)


def test_args_e_kwargs_vengono_ignorati(app: Application) -> None:
    servizio = app.resolve(ConVariadici)
    assert isinstance(servizio.dep, Dipendenza)
    assert servizio.extra == ((), {})


def test_factory_senza_firma_leggibile(app: Application) -> None:
    app.register(dict, dict)
    assert app.resolve(dict) == {}


def test_parametro_senza_annotazione_ma_con_default(app: Application) -> None:
    app.register(ConValore, fabbrica_valore)
    assert app.resolve(ConValore).valore == 3


def test_opzionale_senza_default_non_registrato_riceve_none(app: Application) -> None:
    assert app.resolve(ConMailerObbligatorioOpzionale).mailer is None


def test_un_container_da_solo_costruisce_le_classi_concrete() -> None:
    # Senza un'Application non c'è nessun gancio explain_missing: l'autowiring funziona come sempre.
    container = Container()
    assert container.explain_missing is None
    assert isinstance(container.resolve(Repository), Repository)


def test_un_gancio_che_non_spiega_niente_lascia_costruire() -> None:
    container = Container()
    chieste: list[object] = []

    def nessuna_spiegazione(key: Any, requested_by: str | None) -> str | None:
        chieste.append(key)
        return None

    container.explain_missing = nessuna_spiegazione
    assert isinstance(container.resolve(Repository), Repository)
    assert Repository in chieste
