"""Autowiring tests: the Container builds classes by reading the constructor's types."""

from __future__ import annotations

import inspect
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

# The classes live at module level: the Container resolves the annotations
# (strings, because of `from __future__ import annotations`) in the class's module.


class Connection(FakeResource):
    pass


class Repository:
    def __init__(self, db: Connection) -> None:
        self.db = db


class Mailer(ABC):
    @abstractmethod
    def send(self, to: str) -> str: ...


class SmtpMailer(Mailer):
    def send(self, to: str) -> str:
        return f"smtp:{to}"


class Clock(Protocol):
    def now(self) -> int: ...


class FixedClock:
    def now(self) -> int:
        return 42


class Service:
    def __init__(self, repo: Repository, mailer: Mailer, db: Connection) -> None:
        self.repo = repo
        self.mailer = mailer
        self.db = db


class WithDefaults:
    def __init__(self, repo: Repository, attempts: int = 3, name: str | None = None) -> None:
        self.repo = repo
        self.attempts = attempts
        self.name = name


class WithOptional:
    def __init__(self, mailer: Mailer | None = None) -> None:
        self.mailer = mailer


class WithoutAnnotation:
    def __init__(self, value) -> None:  # type: ignore[no-untyped-def]
        self.value = value


class WithBuiltin:
    def __init__(self, url: str) -> None:
        self.url = url


class Egg:
    def __init__(self, chicken: Chicken) -> None:
        self.chicken = chicken


class Chicken:
    def __init__(self, egg: Egg) -> None:
        self.egg = egg


class GlobalCache:
    """app_singleton that (wrongly) asks for a scoped connection, even indirectly."""

    def __init__(self, repo: Repository) -> None:
        self.repo = repo


class Settings:
    def __init__(self) -> None:
        self.url = "sqlite://"


class HttpClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings


class UsesApplication:
    def __init__(self, app: Application) -> None:
        self.app = app


class Dependency:
    pass


class PositionalOnly:
    def __init__(self, dep: Dependency, /) -> None:
        self.dep = dep


class WithVariadics:
    def __init__(self, dep: Dependency, *args: object, **kwargs: object) -> None:
        self.dep = dep
        self.extra = (args, kwargs)


class WithRequiredOptionalMailer:
    """``Mailer | None`` with no default: if ``Mailer`` is not registered it gets ``None``."""

    def __init__(self, mailer: Mailer | None) -> None:
        self.mailer = mailer


class WithUnion:
    def __init__(self, value: int | str) -> None:
        self.value = value


class WithGeneric:
    def __init__(self, values: list[int]) -> None:
        self.values = values


class WithValue:
    def __init__(self, value: int) -> None:
        self.value = value


def make_with_value(value: int = 3) -> WithValue:
    return WithValue(value)


# a parameter with no annotation: the Container must leave it its default
del make_with_value.__annotations__["value"]


class Reference:
    def __init__(self, other: Dependency) -> None:
        self.other = other


# an annotation pointing to a name that does not exist (e.g. a class defined inside a function)
Reference.__init__.__annotations__["other"] = "DoesNotExist"


@pytest.fixture
def app_with_connection(app: Application) -> Application:
    """An app with just a scoped ``Connection``."""
    app.scoped(Connection)
    return app


@pytest.fixture
def wired_app(app_with_connection: Application) -> Application:
    """An app with a scoped ``Connection`` and ``Mailer`` -> ``SmtpMailer`` as app_singleton."""
    app_with_connection.singleton(Mailer, SmtpMailer)
    return app_with_connection


# --- autowiring -------------------------------------------------------------------------------------


def test_resolves_the_whole_graph_from_the_constructor(wired_app: Application) -> None:
    with wired_app.scope():
        service = wired_app.resolve(Service)

    assert isinstance(service.mailer, SmtpMailer)
    assert service.repo.db is service.db  # same scoped connection across the whole graph


def test_unregistered_concrete_class_is_built_as_transient(wired_app: Application) -> None:
    with wired_app.scope():
        assert wired_app.resolve(Repository) is not wired_app.resolve(Repository)


def test_abstract_interface_resolved_with_its_implementation(wired_app: Application) -> None:
    mailer = wired_app.resolve(Mailer)
    assert mailer.send("ada") == "smtp:ada"
    assert mailer is wired_app.resolve(Mailer)  # app_singleton


def test_protocol_resolved_with_its_implementation(wired_app: Application) -> None:
    wired_app.singleton(Clock, FixedClock)
    assert wired_app.resolve(Clock).now() == 42


def test_factory_with_resolved_parameters(wired_app: Application) -> None:
    def make_client(settings: Settings) -> HttpClient:
        return HttpClient(settings)

    wired_app.singleton(Settings)
    wired_app.singleton(HttpClient, make_client)

    assert wired_app.resolve(HttpClient).settings is wired_app.resolve(Settings)


def test_parameters_with_defaults_and_optional(wired_app: Application) -> None:
    with wired_app.scope():
        obj = wired_app.resolve(WithDefaults)
    assert (obj.attempts, obj.name) == (3, None)

    empty = Application()  # Mailer not registered: the optional parameter gets its default
    assert empty.resolve(WithOptional).mailer is None
    assert isinstance(wired_app.resolve(WithOptional).mailer, SmtpMailer)


def test_application_and_container_can_be_injected(wired_app: Application) -> None:
    assert wired_app.resolve(UsesApplication).app is wired_app
    assert wired_app.resolve(Container) is wired_app.container


def test_singleton_depending_on_singleton_without_deadlock(wired_app: Application) -> None:
    wired_app.singleton(Settings)
    wired_app.singleton(HttpClient)
    results: list[HttpClient] = []

    threads = [
        threading.Thread(target=lambda: results.append(wired_app.resolve(HttpClient))) for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert len(results) == 4
    assert len({id(r) for r in results}) == 1  # one instance across threads


# --- autowiring errors ------------------------------------------------------------------------------


def test_unregistered_abstract_class(app_with_connection: Application) -> None:
    with pytest.raises(ServiceNotRegisteredError, match="Mailer"):
        app_with_connection.resolve(Mailer)


def test_parameter_without_annotation(app_with_connection: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="value"):
        app_with_connection.resolve(WithoutAnnotation)


def test_builtin_type_parameter_without_default(app_with_connection: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="url"):
        app_with_connection.resolve(WithBuiltin)


def test_circular_dependency(app_with_connection: Application) -> None:
    with pytest.raises(CircularDependencyError, match="Egg -> Chicken -> Egg"):
        app_with_connection.resolve(Egg)


def test_singleton_depending_on_scoped_even_indirectly(app_with_connection: Application) -> None:
    # GlobalCache -> Repository (transient) -> Connection (scoped)
    app_with_connection.singleton(GlobalCache)
    with app_with_connection.scope(), pytest.raises(ScopeMismatchError, match="GlobalCache"):
        app_with_connection.resolve(GlobalCache)


def test_implementation_that_does_not_extend_the_interface(app_with_connection: Application) -> None:
    with pytest.raises(TypeError):
        app_with_connection.singleton(Mailer, FixedClock)


def test_instance_of_the_wrong_type(app_with_connection: Application) -> None:
    with pytest.raises(TypeError):
        app_with_connection.instance(Mailer, FixedClock())


def test_key_must_be_a_class(app_with_connection: Application) -> None:
    with pytest.raises(TypeError):
        app_with_connection.singleton(lambda: "not a class")


def test_invalid_scope(app_with_connection: Application) -> None:
    with pytest.raises(InvalidScopeError):
        app_with_connection.register(Dependency, scope=cast(Any, "global"))


def test_factory_not_callable(app_with_connection: Application) -> None:
    with pytest.raises(TypeError):
        app_with_connection.register(Dependency, cast(Any, 42))


def test_scope_of_an_unregistered_service(app_with_connection: Application) -> None:
    with pytest.raises(ServiceNotRegisteredError):
        app_with_connection.container.scope_of(Dependency)


@pytest.mark.parametrize("cls", [WithUnion, WithGeneric], ids=lambda cls: cls.__name__)
def test_unions_and_generics_cannot_be_resolved(app_with_connection: Application, cls: type[object]) -> None:
    with pytest.raises(UnresolvableDependencyError):
        app_with_connection.resolve(cls)


def test_annotation_with_unknown_name(app_with_connection: Application) -> None:
    with pytest.raises(UnresolvableDependencyError, match="at module level"):
        app_with_connection.resolve(Reference)


# --- less common forms of constructors and factories ------------------------------------------------


def test_positional_only_parameter(app: Application) -> None:
    assert isinstance(app.resolve(PositionalOnly).dep, Dependency)


def test_args_and_kwargs_are_ignored(app: Application) -> None:
    service = app.resolve(WithVariadics)
    assert isinstance(service.dep, Dependency)
    assert service.extra == ((), {})


def test_factory_without_readable_signature(app: Application) -> None:
    app.register(dict, dict)
    assert app.resolve(dict) == {}


def test_parameter_without_annotation_but_with_default(app: Application) -> None:
    app.register(WithValue, make_with_value)
    assert app.resolve(WithValue).value == 3


def test_unregistered_optional_without_default_gets_none(app: Application) -> None:
    assert app.resolve(WithRequiredOptionalMailer).mailer is None


def test_a_bare_container_builds_concrete_classes() -> None:
    # Without an Application there is no explain_missing hook: autowiring works as usual.
    container = Container()
    assert container.explain_missing is None
    assert isinstance(container.resolve(Repository), Repository)


def test_a_hook_that_explains_nothing_lets_the_class_be_built() -> None:
    container = Container()
    asked: list[object] = []

    def no_explanation(key: Any, requested_by: str | None) -> str | None:
        asked.append(key)
        return None

    container.explain_missing = no_explanation
    assert isinstance(container.resolve(Repository), Repository)
    assert Repository in asked


# -- an autowired class is examined once (#161) ------------------------------


def test_the_constructor_signature_is_read_once(monkeypatch: pytest.MonkeyPatch) -> None:
    read: list[object] = []
    signature = inspect.signature

    def counting(obj: Any, **options: Any) -> Any:
        read.append(obj)
        return signature(obj, **options)

    monkeypatch.setattr(inspect, "signature", counting)
    container = Container()
    first, second = container.resolve(Repository), container.resolve(Repository)
    assert first is not second  # still transient: a new object every time
    assert read == [Repository, Connection]  # each class once, not at every resolve


def test_an_autowired_class_is_not_registered() -> None:
    container = Container()
    container.resolve(Repository)
    assert not container.is_registered(Repository)


def test_registering_after_autowiring_wins() -> None:
    container = Container()
    container.resolve(Connection)
    container.register(Connection, scope="app_singleton")
    assert container.resolve(Connection) is container.resolve(Connection)


def test_an_override_after_autowiring_wins_and_ends() -> None:
    container = Container()
    container.resolve(Connection)
    fake = Connection()
    with container.override(Connection, fake):
        assert container.resolve(Repository).db is fake
    assert container.resolve(Repository).db is not fake


def test_the_hook_is_still_asked_after_autowiring() -> None:
    # explain_missing is asked at every resolve, as before: an explanation that appears later
    # (e.g. a hook set after the first resolve) still stops autowiring
    container = Container()
    container.resolve(Repository)
    container.explain_missing = lambda key, requested_by: "turn on its module"
    with pytest.raises(ServiceNotRegisteredError, match="turn on its module"):
        container.resolve(Repository)


def test_threads_autowiring_the_same_class_at_once() -> None:
    container = Container()
    start = threading.Barrier(8)
    built: list[Repository] = []

    def resolve() -> None:
        start.wait()
        built.append(container.resolve(Repository))

    threads = [threading.Thread(target=resolve) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(built) == 8 and all(isinstance(repository, Repository) for repository in built)
