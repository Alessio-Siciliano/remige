"""The Python versions to add or drop, from Python's own release and end-of-life dates.

    python .github/scripts/python_versions.py               # prints what to do
    python .github/scripts/python_versions.py --open-issues  # opens an issue for each (gh)

The supported versions are the classifiers in pyproject.toml; the dates come from
https://endoflife.date. The rule (CONTRIBUTING.md, "Supported Python versions"):

- a new Python version is added in the first Remige release after it comes out;
- a version at its end of life is dropped in the next minor release, never in a patch.

Run every month by .github/workflows/python-versions.yml. It only opens issues, with
a checklist: the change itself is a normal pull request. An issue with the same title
already open is not opened again.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"
RELEASES_URL = "https://endoflife.date/api/v1/products/python"
CLASSIFIER = re.compile(r"^Programming Language :: Python :: (\d+\.\d+)$")
LABEL = "maintenance"
FOOTER = (
    'The rule is in CONTRIBUTING.md, "Supported Python versions"; '
    "`tests/test_python_versions.py` fails if the places below don't agree.\n\n"
    "_Opened by `.github/workflows/python-versions.yml`._"
)


@dataclass(frozen=True)
class Issue:
    """An issue to open: one Python version to add or to drop."""

    title: str
    body: str


def key(version: str) -> tuple[int, ...]:
    """``"3.12"`` -> ``(3, 12)``: versions compare as numbers, so 3.9 comes before 3.12."""
    return tuple(int(part) for part in version.split("."))


def supported(pyproject: str) -> list[str]:
    """The Python versions in the classifiers of ``pyproject.toml``, oldest first."""
    classifiers = tomllib.loads(pyproject)["project"]["classifiers"]
    versions = [match[1] for text in classifiers if (match := CLASSIFIER.match(text))]
    return sorted(versions, key=key)


def changes(versions: Sequence[str], releases: Sequence[dict[str, Any]], today: date) -> list[Issue]:
    """The issues the rule asks for: newer Python versions out, supported ones at their end of life.

    ``releases`` is the ``result.releases`` list of endoflife.date: ``name``, ``releaseDate``
    and ``eolFrom`` (ISO dates) for every Python version.
    """
    newest = key(versions[-1])
    issues: list[Issue] = []
    for release in sorted(releases, key=lambda release: key(release["name"])):
        name = release["name"]
        released = date.fromisoformat(release["releaseDate"]) <= today
        ended = release["eolFrom"] is not None and date.fromisoformat(release["eolFrom"]) <= today
        if key(name) > newest and released and not ended:
            issues.append(_add(name, release["releaseDate"]))
        elif name in versions and ended:
            issues.append(_drop(name, release["eolFrom"], versions))
    return issues


def _add(version: str, released: str) -> Issue:
    return Issue(
        title=f"Python {version} is out: add it to the supported versions",
        body=(
            f"Python {version} was released on {released}. It is added in the next release of Remige.\n\n"
            f"- [ ] `.github/workflows/ci.yml`: `{version}` in the matrix of the test job\n"
            f"- [ ] `pyproject.toml`: the classifier `Programming Language :: Python :: {version}`\n"
            f'- [ ] "tested up to {version}": README.md and the installation page (en, it)\n'
            f"- [ ] the `main` ruleset: the required status check `Test (Python {version})`\n"
            "- [ ] a line in the CHANGELOG\n\n" + FOOTER
        ),
    )


def _drop(version: str, ended: str, versions: Sequence[str]) -> Issue:
    oldest = versions[versions.index(version) + 1] if version != versions[-1] else "?"
    return Issue(
        title=f"Python {version} reached its end of life: drop it in the next minor release",
        body=(
            f"Python {version} stopped receiving security fixes on {ended}. It is dropped in the next "
            f"minor release of Remige (not in a patch), and {oldest} becomes the oldest supported "
            "version.\n\n"
            f"- [ ] `.github/workflows/ci.yml`: `{version}` out of the matrix; the jobs and the "
            f"Codecov upload that run on `{version}` move to `{oldest}`\n"
            f'- [ ] `.github/workflows/release.yml`: `python-version: "{oldest}"`\n'
            f'- [ ] `pyproject.toml`: the `{version}` classifier out, `requires-python = ">={oldest}"`, '
            f"ruff's `target-version` and mypy's `python_version`\n"
            f'- [ ] `src/remige/scaffold/stubs/pyproject.toml.stub`: `requires-python = ">={oldest}"`\n'
            f"- [ ] the minimum `{oldest}` in README.md, the home page, the installation page and "
            "the tutorial (en, it)\n"
            f"- [ ] the `main` ruleset: the required status check `Test (Python {version})` out\n"
            "- [ ] a line in the CHANGELOG, under the minor release\n\n" + FOOTER
        ),
    )


def fetch_releases(url: str = RELEASES_URL) -> list[dict[str, Any]]:
    """The Python versions and their dates, from endoflife.date."""
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        releases: list[dict[str, Any]] = json.load(response)["result"]["releases"]
    return releases


Run = Callable[[list[str]], str]


def gh(arguments: list[str]) -> str:
    """Run ``gh`` and return what it prints; stops at the first error."""
    return subprocess.run(["gh", *arguments], check=True, capture_output=True, text=True).stdout


def open_issues(issues: Sequence[Issue], run: Run = gh) -> list[Issue]:
    """Open every issue that isn't already open with the same title; returns the ones opened."""
    opened: list[Issue] = []
    for issue in issues:
        found = run(["issue", "list", "--state", "open", "--search", f"{issue.title} in:title",
                     "--json", "title"])  # fmt: skip
        if any(item["title"] == issue.title for item in json.loads(found)):
            continue
        run(["issue", "create", "--title", issue.title, "--body", issue.body, "--label", LABEL])
        opened.append(issue)
    return opened


def main(
    argv: Sequence[str] | None = None,
    *,
    fetch: Callable[[], list[dict[str, Any]]] = fetch_releases,
    run: Run = gh,
    today: date | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--open-issues", action="store_true", help="open an issue for each change (gh)")
    arguments = parser.parse_args(argv)
    versions = supported(PYPROJECT.read_text(encoding="utf-8"))
    issues = changes(versions, fetch(), today or date.today())
    print(f"Supported: {', '.join(versions)}")
    if not issues:
        print("Nothing to do: no new Python version, none at its end of life.")
    for issue in issues:
        print(f"- {issue.title}")
    if arguments.open_issues:
        for issue in open_issues(issues, run):
            print(f"Opened: {issue.title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
