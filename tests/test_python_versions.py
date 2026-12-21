"""Supported Python versions: every place that names them agrees, and the monthly check.

The rule is in CONTRIBUTING.md, "Supported Python versions". The supported versions are the
classifiers in ``pyproject.toml``; this test fails if the CI, the tools' settings, the
project template or the docs say something else, and says which place to update.
``.github/scripts/python_versions.py`` (run every month) opens an issue when one must change.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tomllib
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "python_versions.py"
DOCS = ROOT / "docs" / "src" / "content" / "docs"


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("python_versions", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclass looks itself up there
    spec.loader.exec_module(module)
    return module


python_versions = _script()

PYPROJECT = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
VERSIONS: list[str] = python_versions.supported(PYPROJECT)
OLDEST, NEWEST = VERSIONS[0], VERSIONS[-1]


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# --- every place agrees with the classifiers ----------------------------------------------


def test_the_supported_versions_have_no_gaps() -> None:
    minors = [python_versions.key(version)[1] for version in VERSIONS]
    assert minors == list(range(minors[0], minors[0] + len(minors)))


def test_the_ci_tests_every_supported_version() -> None:
    matrix = re.search(r"python-version: \[(.*)\]", _text(".github/workflows/ci.yml"))
    assert matrix is not None
    assert json.loads(f"[{matrix[1]}]") == VERSIONS, "the matrix of .github/workflows/ci.yml"


def test_the_other_jobs_run_on_the_oldest_version() -> None:
    # the jobs with a single Python (integration, docs, release, Codecov upload) use the oldest:
    # the one most likely to break
    for path in [*ROOT.glob(".github/**/*.yml")]:
        text = path.read_text(encoding="utf-8")
        for version in re.findall(r'python-version: "(\d+\.\d+)"', text):
            assert version == OLDEST, path.relative_to(ROOT)
        for version in re.findall(r"matrix\.python-version == '(\d+\.\d+)'", text):
            assert version == OLDEST, path.relative_to(ROOT)


def test_the_tools_target_the_oldest_version() -> None:
    project = tomllib.loads(PYPROJECT)
    assert project["project"]["requires-python"] == f">={OLDEST}"
    assert project["tool"]["ruff"]["target-version"] == "py" + OLDEST.replace(".", "")
    assert project["tool"]["mypy"]["python_version"] == OLDEST
    stub = _text("src/remige/scaffold/stubs/pyproject.toml.stub")
    assert f'requires-python = ">={OLDEST}"' in stub, "the pyproject.toml of `remige new`"


# the rule's section links Python's calendar; the Italian pages are checked on the
# numbers only, so this file stays in English (tests/test_english.py)
CALENDAR = "(https://devguide.python.org/versions/)"


@pytest.mark.parametrize(
    ("path", "sentences"),
    [
        ("README.md", [f"**Python {OLDEST}+** (tested up to {NEWEST})"]),
        ("docs/src/content/docs/index.md", [f"· {OLDEST}+"]),
        ("docs/src/content/docs/it/index.md", [f"· {OLDEST}+"]),
        (
            "docs/src/content/docs/getting-started/installation.md",
            [f"**Python {OLDEST}** or newer (Remige is tested up to {NEWEST})", CALENDAR],
        ),
        (
            "docs/src/content/docs/it/getting-started/installation.md",
            [f"**Python {OLDEST}** o ", f" {NEWEST}).", CALENDAR],
        ),
        ("docs/src/content/docs/tutorial/index.md", [f"**Python {OLDEST}** or later"]),
        ("docs/src/content/docs/it/tutorial/index.md", [f"**Python {OLDEST}** o "]),
        ("CONTRIBUTING.md", ["## Supported Python versions"]),
    ],
)
def test_the_docs_name_the_supported_versions(path: str, sentences: list[str]) -> None:
    text = _text(path)
    for sentence in sentences:
        assert sentence in text, f"{path}: {sentence!r}"


# --- the monthly check (.github/scripts/python_versions.py) -------------------------------


def _release(name: str, released: str, eol: str | None) -> dict[str, Any]:
    return {"name": name, "releaseDate": released, "eolFrom": eol}


RELEASES = [
    _release("3.17", "2028-10-02", "2033-10-31"),  # not out yet
    _release("3.16", "2027-10-01", "2032-10-31"),
    _release("3.15", "2026-10-09", "2031-10-31"),
    _release("3.12", "2023-10-02", "2028-10-31"),
    _release("3.11", "2022-10-24", "2027-10-31"),  # not supported: ignored
    _release("3.9", "2020-10-05", "2025-10-31"),
]
SUPPORTED = ["3.12", "3.13", "3.14", "3.15"]


def test_supported_reads_the_classifiers_in_order() -> None:
    pyproject = """
[project]
classifiers = [
    "Programming Language :: Python :: 3",
    "Programming Language :: Python :: 3.10",
    "Programming Language :: Python :: 3.9",
    "Typing :: Typed",
]
"""
    assert python_versions.supported(pyproject) == ["3.9", "3.10"]


def test_nothing_to_do_while_the_versions_are_current() -> None:
    assert python_versions.changes(SUPPORTED, RELEASES, date(2027, 9, 30)) == []


def test_a_new_python_version_is_added_once_it_is_out() -> None:
    [issue] = python_versions.changes(SUPPORTED, RELEASES, date(2027, 10, 1))
    assert issue.title == "Python 3.16 is out: add it to the supported versions"
    assert "released on 2027-10-01" in issue.body
    assert "`Test (Python 3.16)`" in issue.body


def test_a_version_at_its_end_of_life_is_dropped_in_the_next_minor() -> None:
    # a year later: 3.16 was added, 3.17 is out and 3.12 ends
    [ended, new] = python_versions.changes([*SUPPORTED, "3.16"], RELEASES, date(2028, 10, 31))
    assert new.title.startswith("Python 3.17 is out")
    assert ended.title == "Python 3.12 reached its end of life: drop it in the next minor release"
    assert "on 2028-10-31" in ended.body
    assert "3.13 becomes the oldest supported version" in ended.body
    assert 'requires-python = ">=3.13"' in ended.body


def test_dropping_the_only_version_left_names_no_successor() -> None:
    [issue] = python_versions.changes(["3.9"], RELEASES[-1:], date(2026, 1, 1))
    assert "? becomes the oldest" in issue.body


def test_a_version_without_an_end_of_life_date_is_kept() -> None:
    assert python_versions.changes(["3.15"], [_release("3.15", "2026-10-09", None)], date(2040, 1, 1)) == []


class FakeGh:
    """``gh`` without GitHub: records the calls, answers ``issue list`` with ``open``."""

    def __init__(self, *open: str) -> None:
        self.open = [{"title": title} for title in open]
        self.calls: list[list[str]] = []

    def __call__(self, arguments: list[str]) -> str:
        self.calls.append(arguments)
        return json.dumps(self.open) if arguments[:2] == ["issue", "list"] else ""


def test_open_issues_skips_the_ones_already_open() -> None:
    issues = python_versions.changes([*SUPPORTED, "3.16"], RELEASES, date(2028, 10, 31))
    gh = FakeGh(issues[0].title, "Python 3.17 is out")  # a similar title doesn't count
    opened = python_versions.open_issues(issues, gh)
    assert opened == issues[1:]
    create = gh.calls[-1]
    assert create[:2] == ["issue", "create"]
    assert create[create.index("--title") + 1] == issues[1].title
    assert create[create.index("--label") + 1] == "maintenance"


def test_main_prints_and_opens_the_issues(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    classifiers = ", ".join(f'"Programming Language :: Python :: {version}"' for version in SUPPORTED)
    pyproject.write_text(f"[project]\nclassifiers = [{classifiers}]\n", encoding="utf-8")
    monkeypatch.setattr(python_versions, "PYPROJECT", pyproject)
    gh = FakeGh()
    code = python_versions.main(["--open-issues"], fetch=lambda: RELEASES, run=gh, today=date(2027, 10, 1))
    output = capsys.readouterr().out
    assert code == 0
    assert "Supported: 3.12, 3.13, 3.14, 3.15" in output
    assert "- Python 3.16 is out: add it to the supported versions" in output
    assert "Opened: Python 3.16 is out: add it to the supported versions" in output


def test_main_without_changes_opens_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    gh = FakeGh()
    python_versions.main([], fetch=lambda: [], run=gh, today=date(2027, 1, 1))
    assert "Nothing to do" in capsys.readouterr().out
    assert gh.calls == []


def test_fetch_releases_reads_the_endoflife_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps({"result": {"releases": RELEASES}}).encode()

    requests: list[Any] = []

    def urlopen(request: Any, timeout: float) -> Response:
        requests.append(request)
        return Response()

    monkeypatch.setattr(python_versions.urllib.request, "urlopen", urlopen)
    assert python_versions.fetch_releases() == RELEASES
    assert requests[0].full_url == "https://endoflife.date/api/v1/products/python"


def test_gh_runs_the_gh_command(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []

    class Done:
        stdout = "[]"

    def run(command: list[str], **_: object) -> Done:
        calls.append(command)
        return Done()

    monkeypatch.setattr(python_versions.subprocess, "run", run)
    assert python_versions.gh(["issue", "list"]) == "[]"
    assert calls == [["gh", "issue", "list"]]
