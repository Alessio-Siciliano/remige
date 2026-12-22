"""The deprecation helpers: the old name works, and the warning points at the caller's line."""

from __future__ import annotations

import asyncio
import inspect
import sys
import types
import warnings
from collections.abc import Iterator

import pytest

from remige import Application, Config
from remige._deprecation import renamed_argument, renamed_names


class Report:
    pass


@pytest.fixture
def shop() -> Iterator[types.ModuleType]:
    """A package ``shop_api`` where ``OldReport`` is the old name of ``Report``."""
    module = types.ModuleType("shop_api")
    module.__path__ = []  # a package: ``from shop_api import ...`` goes through importlib too
    module.Report = Report  # type: ignore[attr-defined]
    module.__getattr__ = renamed_names("shop_api", {"OldReport": "Report"}, removed_in="2.0")  # type: ignore[method-assign]
    sys.modules["shop_api"] = module
    yield module
    del sys.modules["shop_api"]


def only_warning(caught: list[warnings.WarningMessage]) -> warnings.WarningMessage:
    assert {(w.category, str(w.message), w.filename, w.lineno) for w in caught} == {
        (caught[0].category, str(caught[0].message), caught[0].filename, caught[0].lineno)
    }
    assert caught[0].category is DeprecationWarning
    return caught[0]


def test_an_old_name_gives_the_new_object_and_says_what_to_use(shop: types.ModuleType) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        line = inspect.currentframe().f_lineno + 1  # type: ignore[union-attr]
        found = shop.OldReport

    assert found is Report
    warning = only_warning(caught)
    assert str(warning.message) == (
        "shop_api.OldReport is deprecated: use shop_api.Report instead. It will be removed in Remige 2.0."
    )
    assert (warning.filename, warning.lineno) == (__file__, line)  # the user's line, not Remige's


def test_an_import_of_the_old_name_points_at_the_import_line(shop: types.ModuleType) -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        line = inspect.currentframe().f_lineno + 1  # type: ignore[union-attr]
        from shop_api import OldReport  # type: ignore[import-not-found]

    assert OldReport is Report
    warning = only_warning(caught)  # not in importlib, even when it asks for the name too
    assert (warning.filename, warning.lineno) == (__file__, line)


def test_the_new_name_and_other_names(shop: types.ModuleType) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert shop.Report is Report
    with pytest.raises(AttributeError, match="module 'shop_api' has no attribute 'Missing'"):
        _ = shop.Missing


def test_a_module_with_its_own_getattr() -> None:
    def lazy(name: str) -> object:
        if name == "Lazy":
            return "loaded"
        raise AttributeError(name)

    getattr_ = renamed_names("remige", {"OldConfig": "Config"}, removed_in="2.0", then=lazy)
    assert getattr_("Lazy") == "loaded"
    with pytest.warns(DeprecationWarning, match=r"remige\.OldConfig is deprecated: use remige\.Config"):
        assert getattr_("OldConfig") is Config
    with pytest.raises(AttributeError):
        getattr_("Missing")


@renamed_argument("folder", "path", removed_in="2.0")
def export(path: str, *, overwrite: bool = False) -> str:
    return f"{path} {overwrite}"


def test_the_old_argument_works_with_a_warning() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        line = inspect.currentframe().f_lineno + 1  # type: ignore[union-attr]
        result = export(folder="exports", overwrite=True)  # type: ignore[call-arg]

    assert result == "exports True"
    warning = only_warning(caught)
    assert str(warning.message) == (
        "The argument 'folder' of export() is deprecated: use 'path' instead. "
        "It will be removed in Remige 2.0."
    )
    assert (warning.filename, warning.lineno) == (__file__, line)


def test_the_new_argument_has_no_warning() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert export("exports") == "exports False"
        assert export(path="exports") == "exports False"
    assert list(inspect.signature(export).parameters) == ["path", "overwrite"]


def test_both_arguments_are_an_error() -> None:
    with pytest.raises(TypeError, match="export\\(\\) got both 'folder' and 'path'"):
        export(folder="a", path="b")  # type: ignore[call-arg]


def test_an_async_function_stays_async() -> None:
    @renamed_argument("seconds", "timeout", removed_in="2.0")
    async def wait(timeout: float) -> float:
        return timeout

    assert inspect.iscoroutinefunction(wait)  # who checks it (a job, a command) still sees it
    with pytest.warns(DeprecationWarning, match="'seconds' of .*wait\\(\\)"):
        assert asyncio.run(wait(seconds=1.5)) == 1.5  # type: ignore[call-arg]


class Greeter:
    @renamed_argument("settings", "config", removed_in="2.0")
    def __init__(self, config: Config) -> None:
        self.config = config


def test_the_container_still_builds_a_class_with_a_renamed_argument() -> None:
    app = Application(config=Config({"APP_NAME": "shop"}))
    assert app.resolve(Greeter).config is app.config
    with pytest.warns(DeprecationWarning, match="'settings' of Greeter.__init__\\(\\)"):
        assert Greeter(settings=app.config).config is app.config  # type: ignore[call-arg]
