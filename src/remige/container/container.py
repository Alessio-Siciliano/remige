"""Container delle dipendenze, con autowiring per tipo.

I servizi si registrano **per classe** e si risolvono leggendo le annotazioni di
tipo del costruttore (o della factory)::

    class UserRepository:
        def __init__(self, db: Connection) -> None: ...

    container.register(Connection, crea_connessione, scope="scoped")
    container.register(UserRepository, scope="scoped")
    repo = container.resolve(UserRepository)        # tipo: UserRepository

Il Container è **condiviso** per tutta l'``Application`` e contiene solo stato
sicuro da condividere: le registrazioni (sola lettura dopo il bootstrap) e gli
``app_singleton``. Lo stato ``scoped`` NON vive qui: vive nello
:class:`~remige.container.scope.Scope` legato al contesto di esecuzione corrente
(vedi :mod:`remige.container.scope`).
"""

from __future__ import annotations

import builtins
import inspect
import threading
import types
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, TypeVar, Union, cast, get_args, get_origin

from .._lifecycle import close_async, close_sync
from ..exceptions import (
    CircularDependencyError,
    InvalidScopeError,
    ScopeMismatchError,
    ServiceNotRegisteredError,
    UnresolvableDependencyError,
)

if TYPE_CHECKING:
    from .scope import Scope

T = TypeVar("T")
#: il tipo dell'oggetto passato a ``override`` (es. ``FakeMailer`` al posto di ``Mailer``).
S = TypeVar("S")

#: I tre cicli di vita supportati da una dipendenza.
ScopeType = Literal["transient", "scoped", "app_singleton"]

VALID_SCOPES: tuple[str, ...] = ("transient", "scoped", "app_singleton")


@dataclass
class Binding:
    """Una registrazione: come creare il servizio e quanto deve vivere."""

    key: type[Any]
    factory: Callable[..., Any]
    scope: ScopeType
    #: ``False`` per le istanze passate con :meth:`Container.instance`: le possiede chi le ha create,
    #: quindi Remige non le chiude allo ``shutdown``.
    owned: bool = True
    #: firma della factory, letta alla prima risoluzione e poi riusata.
    signature: inspect.Signature | None = field(default=None, repr=False)


@dataclass
class _Resolution:
    """Stato di una singola risoluzione: catena delle dipendenze e singleton in costruzione."""

    chain: list[type[Any]] = field(default_factory=list[type[Any]])
    #: l'``app_singleton`` in costruzione, se c'è: non può dipendere da servizi ``scoped``.
    singleton_owner: type[Any] | None = None


class Container:
    """Container di dipendenze istanziabile, con autowiring e gestione esplicita degli scope."""

    def __init__(self) -> None:
        self._bindings: dict[type[Any], Binding] = {}
        self._app_singletons: dict[type[Any], Any] = {}
        #: spiega un servizio non registrato (es. di un modulo non attivo): ``(tipo, chi lo chiede)
        #: -> messaggio`` o ``None``. Lo imposta l'``Application``; un messaggio blocca l'autowiring.
        self.explain_missing: Callable[[Any, str | None], str | None] | None = None
        # RLock: costruire un singleton può richiedere altri singleton nello stesso thread.
        self._lock = threading.RLock()

    # -- registrazione -------------------------------------------------------

    def register(
        self,
        key: Callable[..., T],
        factory: Callable[..., T] | None = None,
        scope: ScopeType = "transient",
    ) -> Container:
        """Registra un servizio.

        Args:
            key: la classe con cui il servizio viene richiesto (anche astratta o ``Protocol``).
            factory: come crearlo. Può essere una classe concreta (es. l'implementazione di
                un'interfaccia) o una funzione; i suoi parametri annotati vengono risolti dal
                Container. Se omessa, si usa ``key`` stessa.
            scope: ``transient``, ``scoped`` o ``app_singleton``.

        Returns:
            Il Container stesso, per permettere il concatenamento.
        """
        cls = _as_key(key)
        if scope not in VALID_SCOPES:
            raise InvalidScopeError(
                f"Scope '{scope}' non valido per '{_name(cls)}'. Ammessi: {', '.join(VALID_SCOPES)}."
            )
        target: Callable[..., Any] = factory if factory is not None else cls
        if not callable(target):
            raise TypeError(f"La factory di '{_name(cls)}' deve essere callable.")
        if isinstance(target, type) and target is not cls and not _is_protocol(cls):
            if not issubclass(target, cls):
                raise TypeError(f"'{_name(target)}' non è una sottoclasse di '{_name(cls)}'.")
        self._bindings[cls] = Binding(cls, target, scope)
        return self

    def instance(self, key: Callable[..., Any], obj: object) -> Container:
        """Registra un oggetto già creato come ``app_singleton``.

        Remige non lo chiude allo ``shutdown``: lo possiede chi lo ha creato.

        Raises:
            TypeError: se ``obj`` non è un'istanza di ``key`` (salvo i ``Protocol``).
        """
        cls = _as_key(key)
        if not _is_protocol(cls) and not isinstance(obj, cls):
            raise TypeError(f"{obj!r} non è un'istanza di '{_name(cls)}'.")
        with self._lock:
            self._bindings[cls] = Binding(cls, lambda: obj, "app_singleton", owned=False)
            self._app_singletons[cls] = obj
        return self

    @contextmanager
    def override(self, key: Callable[..., Any], obj: S) -> Generator[S, None, None]:
        """Sostituisce un servizio con ``obj`` dentro il blocco ``with``, poi ripristina l'originale.

        Pensato per i test: ``with container.override(Mailer, FakeMailer()) as fake: ...``.
        La sostituzione vale subito, anche nello scope già aperto, e mantiene lo scope della
        registrazione originale (così ``@transactional`` continua a funzionare su una connessione
        finta). ``obj`` non viene chiuso da Remige: lo possiede chi l'ha creato.

        Vale per tutta l'applicazione, non solo per il contesto corrente; i singleton già creati
        che dipendono dal servizio continuano a usare quello che avevano ricevuto.

        Raises:
            TypeError: se ``obj`` non è un'istanza di ``key`` (salvo i ``Protocol``).
        """
        cls = _as_key(key)
        if not _is_protocol(cls) and not isinstance(obj, cls):
            raise TypeError(f"{obj!r} non è un'istanza di '{_name(cls)}'.")
        with self._lock:
            previous = self._bindings.get(cls)
            scope = previous.scope if previous is not None else "app_singleton"
            self._bindings[cls] = Binding(cls, lambda: obj, scope, owned=False)
        try:
            yield obj
        finally:
            with self._lock:
                if previous is None:
                    self._bindings.pop(cls, None)
                else:
                    self._bindings[cls] = previous

    def is_registered(self, key: Callable[..., Any]) -> bool:
        """``True`` se il servizio è registrato."""
        return key in self._bindings

    def scope_of(self, key: Callable[..., Any]) -> ScopeType:
        """Lo scope con cui è registrato il servizio."""
        binding = self._bindings.get(cast(type[Any], key))
        if binding is None:
            raise ServiceNotRegisteredError(f"'{_name(key)}' non è registrato nel Container.")
        return binding.scope

    # -- risoluzione ---------------------------------------------------------

    def resolve(self, key: Callable[..., T], scope: Scope | None = None) -> T:
        """Restituisce il servizio richiesto, creando le sue dipendenze secondo il loro scope.

        Args:
            key: la classe del servizio.
            scope: lo scope attivo (necessario per i servizi ``scoped``). Se ``None``
                viene preso quello del contesto corrente.

        Le classi concrete non registrate vengono costruite comunque (come ``transient``),
        risolvendo il loro costruttore: registrale solo se ti serve un altro scope o
        un'implementazione diversa.
        """
        return cast(T, self._resolve(_as_key(key), scope, _Resolution()))

    def _resolve(self, key: type[Any], scope: Scope | None, resolution: _Resolution) -> Any:
        binding = self._binding_for(key, resolution)

        if key in resolution.chain:
            cycle = " -> ".join(_name(k) for k in [*resolution.chain, key])
            raise CircularDependencyError(f"Dipendenza circolare: {cycle}.")

        if binding.scope == "scoped" and resolution.singleton_owner is not None:
            raise ScopeMismatchError(
                f"'{_name(resolution.singleton_owner)}' è app_singleton ma dipende da "
                f"'{_name(key)}', che è scoped: lo terrebbe vivo oltre la fine della richiesta. "
                f"Registra '{_name(resolution.singleton_owner)}' come scoped."
            )

        if not binding.owned:
            # istanza fornita da fuori (instance/override): nessuna cache, nessuna chiusura
            return binding.factory()

        resolution.chain.append(key)
        try:
            if binding.scope == "app_singleton":
                return self._resolve_singleton(binding, scope, resolution)
            if binding.scope == "scoped":
                if scope is None:
                    from .scope import get_active_scope  # import pigro: evita cicli

                    scope = get_active_scope()
                active = scope
                return active.get_or_create(key, lambda: self._build(binding, active, resolution))
            return self._build(binding, scope, resolution)
        finally:
            resolution.chain.pop()

    def _resolve_singleton(self, binding: Binding, scope: Scope | None, resolution: _Resolution) -> Any:
        with self._lock:
            if binding.key not in self._app_singletons:
                owner = resolution.singleton_owner
                resolution.singleton_owner = owner or binding.key
                try:
                    self._app_singletons[binding.key] = self._build(binding, scope, resolution)
                finally:
                    resolution.singleton_owner = owner
            return self._app_singletons[binding.key]

    def _binding_for(self, key: type[Any], resolution: _Resolution) -> Binding:
        binding = self._bindings.get(key)
        if binding is not None:
            return binding
        self._raise_if_explained(key, _name(resolution.chain[-1]) if resolution.chain else None)
        if _is_autowirable(key):
            return Binding(key, key, "transient")
        requested_by = f" (richiesto da '{_name(resolution.chain[-1])}')" if resolution.chain else ""
        raise ServiceNotRegisteredError(
            f"'{_name(key)}' non è registrato nel Container{requested_by}. "
            f"Le classi astratte, i Protocol e i tipi predefiniti vanno registrati con "
            f"`register({_name(key)}, implementazione)`."
        )

    def _build(self, binding: Binding, scope: Scope | None, resolution: _Resolution) -> Any:
        """Chiama la factory risolvendo i suoi parametri annotati."""
        signature = self._signature_of(binding)
        if signature is None:
            return binding.factory()

        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for param in signature.parameters.values():
            if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
                continue
            value = self._argument_for(binding, param, scope, resolution)
            if value is _USE_DEFAULT:
                continue
            if param.kind is param.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[param.name] = value
        return binding.factory(*args, **kwargs)

    def _argument_for(
        self, binding: Binding, param: inspect.Parameter, scope: Scope | None, resolution: _Resolution
    ) -> Any:
        has_default = param.default is not param.empty
        if param.annotation is param.empty:
            if has_default:
                return _USE_DEFAULT
            raise UnresolvableDependencyError(
                f"Il parametro '{param.name}' di '{_name(binding.factory)}' non ha un'annotazione di "
                "tipo: il Container non sa cosa passargli."
            )

        dependency, optional = _unwrap_optional(param.annotation)
        if dependency is not None and dependency in self._bindings:
            return self._resolve(dependency, scope, resolution)
        # Un parametro con default riceve un servizio solo se è registrato: così un default
        # (es. `logger: Logger | None = None`) resta valido finché nessuno registra quel tipo.
        if has_default:
            return _USE_DEFAULT
        if dependency is not None and not optional:
            self._raise_if_explained(dependency, _name(binding.factory))
        if dependency is not None and _is_autowirable(dependency):
            return self._resolve(dependency, scope, resolution)
        if optional:
            return None
        raise UnresolvableDependencyError(
            f"Impossibile risolvere il parametro '{param.name}: {_name(param.annotation)}' di "
            f"'{_name(binding.factory)}': registra il tipo nel Container o dai al parametro un default."
        )

    def _raise_if_explained(self, key: Any, requested_by: str | None) -> None:
        """Un servizio con una spiegazione (es. il modulo non è attivo) non si costruisce da solo."""
        if self.explain_missing is not None:
            message = self.explain_missing(key, requested_by)
            if message is not None:
                raise ServiceNotRegisteredError(message)

    def _signature_of(self, binding: Binding) -> inspect.Signature | None:
        if binding.signature is None:
            try:
                binding.signature = inspect.signature(binding.factory, eval_str=True)
            except (ValueError, TypeError):
                return None  # factory senza firma leggibile (es. builtin): chiamata senza argomenti
            except NameError as exc:
                raise UnresolvableDependencyError(
                    f"Le annotazioni di '{_name(binding.factory)}' non sono risolvibili ({exc}). "
                    "Definisci le classi usate nelle annotazioni a livello di modulo."
                ) from exc
        return binding.signature

    # -- teardown ------------------------------------------------------------

    def close_singletons(self) -> None:
        """Chiude gli ``app_singleton`` che espongono ``close()`` (fine vita Application)."""
        for key, instance in self._pop_singletons():
            close_sync(_name(key), instance)

    async def aclose_singletons(self) -> None:
        """Versione ``async`` di :meth:`close_singletons`, per i client con chiusura asincrona."""
        for key, instance in self._pop_singletons():
            await close_async(_name(key), instance)

    def _pop_singletons(self) -> list[tuple[type[Any], Any]]:
        """Svuota gli ``app_singleton`` creati da Remige e li restituisce in ordine inverso."""
        with self._lock:
            owned = [
                (key, instance) for key, instance in self._app_singletons.items() if self._bindings[key].owned
            ]
            for key, _ in owned:
                del self._app_singletons[key]
        return list(reversed(owned))


class _UseDefault:
    """Segnaposto: il parametro non va passato, vale il suo default."""


_USE_DEFAULT = _UseDefault()


def _as_key(key: Callable[..., Any]) -> type[Any]:
    if not isinstance(key, type):
        raise TypeError(f"La chiave di un servizio deve essere una classe, non {key!r}.")
    return key


def _is_protocol(cls: type[Any]) -> bool:
    return bool(getattr(cls, "_is_protocol", False))


def _is_autowirable(cls: object) -> bool:
    """Una classe concreta, definita dall'utente: si può costruire senza registrarla."""
    return (
        isinstance(cls, type)
        and cls.__module__ != builtins.__name__
        and not inspect.isabstract(cls)
        and not _is_protocol(cls)
    )


def _unwrap_optional(annotation: Any) -> tuple[type[Any] | None, bool]:
    """``X | None`` -> ``(X, True)``; ``X`` -> ``(X, False)``; altro -> ``(None, ...)``."""
    if isinstance(annotation, type):
        return annotation, False
    if get_origin(annotation) in (Union, types.UnionType):
        members = [arg for arg in get_args(annotation) if arg is not type(None)]
        optional = len(members) < len(get_args(annotation))
        if len(members) == 1 and isinstance(members[0], type):
            return members[0], optional
        return None, optional
    return None, False


def _name(obj: object) -> str:
    return getattr(obj, "__qualname__", None) or repr(obj)
