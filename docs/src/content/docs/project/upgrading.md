---
title: Upgrading Remige
---

An update brings fixes and new features, but in alpha and beta it can also change names your
code uses. This page shows how to update in a few steps, without surprises. What each kind of
update promises is in [Versions and compatibility](compatibility.md).

## Which version you have

```bash
remige --version
```

<!-- test: translated -->
```text
Remige {{ remige_version }}
```

The [release notes](changelog.md) list every release, the newest first: compare them with
your version.

## Updating, step by step

1. **Read the release notes** of every version between yours and the new one. Look for the
   **⚠️ Breaking changes** sections: each one says what changed and how to update your code.
   If there is none, the update needs no changes.
2. **Update the package**, in the project's virtual environment:

    ```bash
    pip install --upgrade remige
    ```

    With PostgreSQL, keep the extra: `pip install --upgrade "remige[postgres]"`.
3. **Change your code** where the ⚠️ Breaking changes sections ask you to.
4. **Run the tests**: they must pass, and the **warnings summary** at the end must have no
   `DeprecationWarning` (see [Deprecations](compatibility.md#deprecations)).
5. **Write down the version you tested** in `pyproject.toml`, so the server installs the
   same one (see the next section).

## Choosing which versions to accept

`remige new` writes `remige>=` followed by the version that created the project in
`pyproject.toml`: any newer release is accepted, including one that changes the API. In alpha
and beta it's safer to accept only the version you tested, and to update when you choose:

```toml
dependencies = [
    "remige=={{ remige_version }}",
]
```

From the 1.0 on, accept the whole major version: every 1.x update keeps your code working.

```toml
dependencies = [
    "remige>=1.0,<2",
]
```

## Going back

If something goes wrong, install the version you had before (the one `remige --version`
printed in the first step), then look for the cause in the ⚠️ Breaking changes sections:

```bash
pip install "remige==<previous version>"
```
