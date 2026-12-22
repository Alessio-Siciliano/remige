# Contributing to Remige

Thanks for your interest! Remige is young: ideas, issues and pull requests are welcome.

## Issues, labels and pull requests

All work starts from an **issue**, planned work included: this way the CHANGELOG, the commits
and the pull requests all point to the same place. Issues, labels, templates and pull request
descriptions are **in English**, for anyone who wants to take part, like the code (see
[Language](#language)).

| Template | For | Labels it adds |
| --- | --- | --- |
| Bug report | something that doesn't do what the documentation says | `bug` |
| Feature request | a new module, an improvement, an API change | `feature`, `needs decision` |
| Documentation | a wrong or unclear page, or an example that doesn't work | `documentation` |
| Task | planned work, for example a roadmap item | none: they are chosen by hand |

Vulnerabilities do **not** go in a public issue: report them privately, as explained in
[SECURITY.md](https://github.com/Alessio-Siciliano/remige/blob/main/SECURITY.md).

The labels:

- **type**: `bug`, `feature`, `documentation`, `maintenance` (refactoring, CI, tools: nothing
  changes for people who use Remige), `security`;
- **area**: `area: container`, `area: mail`, `area: database`, ... one per module, plus
  `area: docs site` for the site;
- **status**: `needs decision` (the API or the approach must be decided before writing code, with
  usage examples in the issue), `blocked`, `breaking change` (the code of people who use Remige
  stops working: the CHANGELOG must say how to update it);
- `dependencies` and `github_actions` are added by Dependabot; `duplicate`, `wontfix`,
  `question`, `good first issue` and `help wanted` are the usual ones.

The issues to close in a version go in its **milestone** (e.g. `0.1.0a7`).

**Nobody pushes** to `main`, not even the maintainers: every change comes through a pull
request, and it can be merged only when the CI is green (tests on every Python version,
integration, documentation) and the branch is up to date with `main`. No approvals are
needed. Merge with a merge commit (or with a squash for a small PR), so the history keeps
every commit; rebase is not used because it would lose the commit signatures.

```bash
git switch -c fix/queued-attachments      # one branch for the change
git push -u origin fix/queued-attachments
gh pr create --fill                       # title and body from the commit, with its "Closes #N"
gh pr merge --merge                       # when the CI is green
git switch main && git pull
```

Repository administrators can merge a PR even with a red CI (when an external service doesn't
respond, for example), but they can't push directly to `main`.

A commit or a pull request that resolves an issue says so in its message, with `Closes #12`:
when it reaches `main`, GitHub closes the issue on its own. The pull request template already
has the `Closes #` line and the checklist.

In `CHANGELOG.md` every entry links to its issue with the **full link**: inside a file,
GitHub doesn't turn `#12` into a link.

```markdown
- `Mailer.send_many` reuses the same SMTP connection
  ([#12](https://github.com/Alessio-Siciliano/remige/issues/12)).
```

## Development environment

You need [uv](https://docs.astral.sh/uv/). The `uv.lock` file pins the exact version, with
hashes, of everything needed for development: locally you have the same packages as the CI.

```bash
git clone https://github.com/Alessio-Siciliano/remige.git
cd remige
uv sync --all-extras --all-groups   # creates .venv: Remige, the extras and the dev tools
source .venv/bin/activate    # or, without activating it: uv run pytest, uv run ruff check ...
```

### Dependencies and `uv.lock`

`uv.lock` is committed. Remige's dependencies in `pyproject.toml` stay ranges
(`cryptography>=42`): people who install `remige` from PyPI don't use the lock. The lock is for
the CI and for development, and it is what the CI installs, checking the hashes.

- **Extra or group?** Extras (`postgres`, `crypto`) are for people who use Remige: they end up
  on PyPI and are installed with `pip install "remige[postgres]"`. What only Remige's developers
  need goes in **groups** (`dev`, `release`), which don't reach PyPI: `uv sync`
  installs `dev` on its own, `--all-groups` everything.
- Did you change the dependencies in `pyproject.toml`? Run `uv lock` and commit `uv.lock` too:
  the CI uses `uv sync --locked`, and stops if the lock doesn't match.
- Dependabot proposes updates every week, with a PR. By hand:
  `uv lock --upgrade-package pytest` (one) or `uv lock --upgrade` (all).
- The CI uses uv 0.13.12, set in `.github/actions/setup/action.yml`: Dependabot doesn't
  update it, it must be changed by hand (with a version that `setup-uv` knows, see
  `require-checksums`).

## Supported Python versions

Remige follows Python's own calendar (<https://devguide.python.org/versions/>):

- **a new Python version** is added in the first Remige release after it comes out;
- **a version at its end of life** is dropped in the next minor release, never in a patch,
  with a line in the CHANGELOG.

The supported versions are the `Programming Language :: Python :: 3.X` classifiers in
`pyproject.toml`. Nobody has to watch the calendar:

- `.github/workflows/python-versions.yml` runs on the 1st of every month (or by hand from the
  Actions tab). Its script, `.github/scripts/python_versions.py`, compares the classifiers
  with the dates on [endoflife.date](https://endoflife.date/python) and opens a
  `maintenance` issue, with the checklist of what to change, when a version must be added
  or dropped. An issue with the same title already open is not opened again.
- `tests/test_python_versions.py` fails if the places that name the versions don't agree:
  the CI matrix, `requires-python`, ruff's `target-version`, mypy's `python_version`, the
  `python-version` of the other jobs (always the oldest), the `pyproject.toml` of
  `remige new`, the README and the docs. The error says which place to update.

The change itself is a normal pull request. Adding or dropping a version also changes the
required status checks of the `main` ruleset (`Test (Python 3.X)`): update them together.

## Running the tests

The tests use [pytest](https://docs.pytest.org/) and the `tests/` folder mirrors the packages of
`src/remige/`, so you can run only the part you are working on:

```text
tests/
├── container/                # autowiring, scopes, concurrency, overrides
├── modules/
│   ├── database/
│   │   ├── migrations/       # migrator, --pretend, schema:dump, commands
│   │   ├── seeders/          # seeder runner and commands
│   │   └── test_pool.py ...  # connections, drivers, pool
│   ├── mail/ ...             # one package for the larger modules
│   └── test_log.py ...       # one file for the small ones
├── integration/              # against real services: PostgreSQL and an SMTP server (see below)
└── test_*.py                 # application, config, console, CLI, ASGI, ...
```

```bash
pytest                                        # all unit tests
pytest tests/container                        # one package
pytest tests/modules/database/migrations
pytest -k rollback                            # the tests with "rollback" in their name
pytest --cov                                  # with coverage (the CI requires at least 95%)
```

**Unit tests don't use real services**: the database is SQLite in a temporary file,
PostgreSQL is simulated (fake psycopg and psycopg_pool) and SMTP is a small fake server inside
the tests. On their own they cover 100% of the code.

**Integration tests** (`tests/integration/`) instead check that the SQL, the drivers and
email sending work with real services: PostgreSQL and [Mailpit](https://mailpit.axllent.org/),
an SMTP server for testing. They don't run with `pytest`: you ask for them with
`-m integration`, and in CI they run in a separate job. A test whose service isn't configured
is skipped.

```bash
docker run -d --rm --name remige-pg -e POSTGRES_PASSWORD=remige -p 55432:5432 postgres:17
docker run -d --rm --name remige-mailpit -p 1025:1025 -p 8025:8025 \
    -e MP_SMTP_AUTH_ACCEPT_ANY=1 -e MP_SMTP_AUTH_ALLOW_INSECURE=1 \
    -e MP_SMTP_TLS_CERT=sans:localhost -e MP_SMTP_TLS_KEY=sans:localhost \
    axllent/mailpit:v1.35
REMIGE_TEST_POSTGRES_URL=postgresql://postgres:remige@localhost:55432/postgres \
REMIGE_TEST_MAILPIT_SMTP=localhost:1025 REMIGE_TEST_MAILPIT_API=http://localhost:8025 \
    pytest -m integration tests/integration
```

## Performance

`.github/scripts/benchmark.py` measures the paths every application takes: `import remige`,
`remige --help`, starting an application with every module, resolving services from the
container (autowiring, singletons) and opening a scope. Standard library only:

```bash
python .github/scripts/benchmark.py                          # this checkout: a table of times
python .github/scripts/benchmark.py --compare ../other/src   # this checkout against another one
```

Every pull request that touches `src/` runs it in `.github/workflows/benchmark.yml`, against
`main`. Times on a shared CI machine vary by 10-20% between runs, so the job doesn't compare
with numbers saved earlier: it measures `main` and the branch in turns on the same machine,
three rounds each, and keeps the fastest run of each measure. The table is in the run's
summary (the **Summary** page of the workflow run). A measure more than 10% slower is marked
⚠️, more than 25% slower ❌, and fails the job.

The job isn't a required check: a change that is slower on purpose (a new safety check, for
example) can be merged, saying why in the pull request. A new measure goes in `MEASURES`, with
a docstring that says what it measures.

## Documentation

The documentation is a [Starlight](https://starlight.astro.build/) (Astro) site, in
English and Italian: the pages are in `docs/src/content/docs/` (English) and
`docs/src/content/docs/it/` (Italian), with the same file names.
The text is in the page's language; the code and the terminal output are the same, in
English, in both: only the comments change (see [Language](#language)).

It needs Node.js 22.23 or newer (the CI uses 26, the current LTS):

```bash
npm --prefix docs ci         # installs Astro and Starlight from docs/package-lock.json
npm --prefix docs run dev    # preview on http://localhost:4321/remige/, updates on every change
npm --prefix docs run build  # like the CI: builds the static site into docs/dist/
pytest tests/test_docs.py    # the documentation's code examples
```

- A change to a page must be made **in both languages**.
- The examples are in the pages, not in separate files. Every `python` block must be valid
  code; a block preceded by `<!-- test: run -->` is a complete program, and the test really
  runs it.
- A block with a **complete class or file** has `title="path/in/the/project.py"`, the path of a
  project created with `remige new` (checked by `tests/test_docs.py`, unless marked with
  `<!-- test: fragment -->`). A **fragment** says where it goes in the sentence before ("in
  `Catalog`, add:", "inside `handle()` :"), and examples the reader is expected to try include
  the command to run and its output (`text` block).
- The menu and the translated titles are in `docs/src/navigation.ts`; the layout and theme
  live in `docs/src/components/AuroraPageFrame.astro` and `docs/src/styles/aurora.css`.

### When the site is published

The site describes what `pip install remige` gives, that is the last version on PyPI, never
code that can't be installed yet:

| What happens | The site |
|---|---|
| a push to `main` that changes only docs, tests or CI | published at once: the code is still the one of the last tag |
| a push to `main` after a change to `src/` or `pyproject.toml` | not published: the *Docs* job says so in a notice, and the site waits for the release |
| a version tag (`v0.1.0`) | published by `release.yml`, after PyPI, from the tag |

The check is in the *Docs* job of `ci.yml`: it compares `src/` and `pyproject.toml` with the
last version tag. To see what it would decide now:

```bash
git diff --name-only "$(git describe --tags --abbrev=0 --match 'v*')" HEAD -- src pyproject.toml
```

No output: a push to `main` publishes the site.

## Code style

- `ruff check .` for linting and `ruff format .` for formatting.
- `mypy` and `mypy --strict tests` for types: the project is `strict`, tests included.
- Commit messages in English, in
  [Conventional Commits](https://www.conventionalcommits.org/en/) style (e.g. `feat: ...`,
  `fix: ...`).

## Language

Remige is **in English**: the code, the messages and exceptions, the log lines, the commands'
`--help`, the docstrings, the comments, and the names of files, functions, classes and tests.
Remige accepts no Italian input: settings, arguments and values are written in English.

Everything else in the repository is in English too: the CHANGELOG, CONTRIBUTING, SECURITY, the
README, commit messages, issues, labels, templates and pull request descriptions.

The only Italian is the documentation site, which is in Italian and English (pages in
`docs/src/content/docs/it/` and `docs/src/content/docs/`), with the same code and the same output, in English, in both
languages: the Italian pages translate only the comments.

Two tests check this: `tests/test_english.py` looks for Italian in the code, and
`tests/test_docs.py` checks that the examples in the two languages match.

## Guidelines

- Every new feature comes with its tests.
- Changes to the behavior of scopes **must** be covered by a concurrency test (see
  `tests/container/test_scope.py`): it is the heart of the framework.
- Update `CHANGELOG.md` in the *Unreleased* section, with the link to the issue.
- An API change is proposed in the issue first, with usage examples.
- A new setting goes in `_KNOWN_SETTINGS` (`src/remige/config.py`) and in
  *Configuration → All settings*, in both languages: `tests/test_config.py` checks both, so a
  setting can't ship unknown or undocumented.

## Renaming or removing a public name

The public names are those in the `__all__` of `remige`, `remige.asgi` and
`remige.modules.<module>` (`tests/test_public_api.py` checks them); the rules are in
*Project → Versions and compatibility*.

- **Before the 1.0** a public name can change at once: the CHANGELOG lists it under
  **⚠️ Breaking changes**, with the line to change.
- **From the 1.0** the old name keeps working until the next major release, with a
  `DeprecationWarning`. `src/remige/_deprecation.py` makes it one line, and the warning points
  at the user's line:

  ```python
  # a renamed function or class, in the module that had it (the new name goes in __all__)
  __getattr__ = renamed_names(__name__, {"OldName": "NewName"}, removed_in="2.0")

  # a renamed keyword argument
  @renamed_argument("folder", "path", removed_in="2.0")
  def export(path: str) -> None: ...
  ```

  If the module already has a `__getattr__`, pass it as `then=`. The CHANGELOG lists the old
  name under **Deprecated**, and the next major release removes it.

### The API snapshot

`tests/public_api.txt` lists the public API: every public name with its signature (classes
with their public methods and attributes), and the `remige` commands with their arguments and
options. `tests/test_api_snapshot.py` compares it with the code, so a change to the API makes
the CI fail and shows what changed, even a renamed parameter nobody meant to rename.

When the change is on purpose, regenerate the snapshot and commit it with the change:

```bash
uv run python -m tests.test_api_snapshot
```

Updating it is fine when:

- a name, a parameter or a command option is **added** (the CHANGELOG lists it under
  **Added**);
- before the 1.0, a name changes or goes away, listed under **⚠️ Breaking changes**;
- from the 1.0, a name is deprecated (it stays, with the warning) or, in a major release,
  removed.

It is not fine to update it just to make the CI pass: a diff you didn't expect is a change to
the API, and it needs one of the reasons above. The snapshot sees names and signatures, not
behaviour: that stays with the tests and the CHANGELOG.

## Releasing a new version

1. Update `__version__` in `src/remige/__init__.py`: it is the only source of the version.
2. In `CHANGELOG.md` move the entries into a new `## [version] - date` section: it becomes the
   text of the GitHub release.
3. Commit, then create and push the tag (it must match `__version__`, preceded by `v`):

   ```bash
   git tag v0.1.0
   git push origin v0.1.0
   ```

The `.github/workflows/release.yml` workflow runs the tests again, checks that the tag matches
`__version__` and that the CHANGELOG has the version's section, builds the package, publishes
it to PyPI and creates the GitHub release, with the text of that section and the packages
attached. Then it publishes the documentation site of the tag
([When the site is published](#when-the-site-is-published)). If the tag or the CHANGELOG
don't match, it stops before publishing.

Wheel and sdist get a provenance attestation signed with Sigstore: on PyPI from Trusted
Publishing, on GitHub from `actions/attest-build-provenance`, which stores it in the
repository and attaches it to the release as `remige-<version>.sigstore.json`. How to verify it
is in [SECURITY.md](https://github.com/Alessio-Siciliano/remige/blob/main/SECURITY.md).

You can preview the notes before creating the tag:

```bash
python .github/scripts/release_notes.py v0.1.0
```
