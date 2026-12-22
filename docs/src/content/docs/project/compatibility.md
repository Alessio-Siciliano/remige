---
title: Versions and compatibility
---

Every Remige release has a version number, like `0.1.0a15` or `1.4.2`. This page explains what
the number promises: which updates are safe to install, and which may need changes to your
code. How to do the update is in [Upgrading Remige](upgrading.md).

## Reading a version number

A version has three numbers, **major.minor.patch**. From the 1.0 on, Remige follows
[semantic versioning](https://semver.org/): each number says how much an update can change.

| Update | Example | What can change | Your code |
|---|---|---|---|
| **patch** | 1.4.1 → 1.4.2 | bug fixes only | keeps working |
| **minor** | 1.4 → 1.5 | new features; old names may become *deprecated* (see below) | keeps working |
| **major** | 1.x → 2.0 | names can be removed or changed | may need changes: [Upgrading Remige](upgrading.md) says which |

Before the 1.0 there are *pre-releases*, with a letter after the numbers:

- `a` is an **alpha**: `0.1.0a15` is the fifteenth alpha of the 0.1.0;
- `b` is a **beta**: `0.1.0b1` is the first beta.

## Where Remige is today

| Phase | Versions | What is promised |
|---|---|---|
| **Alpha** | `0.1.0a1`, `0.1.0a2`, ... | nothing: any release can change the API |
| **Beta** (today) | `0.1.0b1`, `0.1.0b2`, ... | the API is the one meant for the 1.0, but a release can still change it |
| **Stable** | `1.0.0` and later | semantic versioning, and deprecations before every removal |

In alpha and beta every change that breaks existing code is listed in the
[release notes](changelog.md), in the **⚠️ Breaking changes** section of its version, with how
to update your code.

## What the promise covers

The promise covers the **public API**: everything your code touches, that would break it if it
changed.

- the names you import, documented on this site (`from remige import Application`), with their
  parameters, return values and exceptions. They are imported from `remige`, `remige.asgi` or
  `remige.modules.<module>` (`from remige.modules.mail import Mailer`), and they are in that
  module's `__all__`;
- the settings in `.env` (`MAIL_FROM`, `DATABASE_URL`, ...);
- the commands and their options (`remige migrate`, `remige migrate --pretend`).

It doesn't cover:

- names that start with `_`, and anything this site doesn't document: they are internal and
  can change in any release;
- deeper import paths (`remige.modules.database.schema`, `remige.modules.health.checks`): the
  files inside a module can be reorganized;
- the classes the *Under the hood* pages name to explain how a module works inside (the
  commands, `MigrationCreator`, ...): they are there for who reads or changes Remige's code;
- the text of messages (logs, errors): read them, don't parse them;
- bugs: when a bug is fixed, the behaviour changes to the documented one.

## Deprecations

From the 1.0 on, a name is never removed at once. When something has to change in a 1.x
release:

1. the new name arrives, and the old one **keeps working** until the next major release (2.0);
2. using the old name emits a `DeprecationWarning` that says what to use instead and in
   which version the old name goes away;
3. the release notes list it, and the old name is removed only in the 2.0.

So with `remige>=1.0,<2` in your project, every 1.x update installs without changes to your code.

Python hides a `DeprecationWarning` coming from a library, so you won't see it when the
application runs. pytest shows it instead, at the end of the run, under **warnings summary**,
with the line of your code that uses the old name:

<!-- test: translated -->
```text
=============================== warnings summary ===============================
tests/test_orders.py::test_checkout
  app/orders.py:12: DeprecationWarning: remige.OldName is deprecated: use remige.NewName instead. It will be removed in Remige 2.0.
```

That's why it's worth running your tests after every update: they show what to change before
the major release removes it. For a renamed argument the message names the function:
`The argument 'old' of function() is deprecated: use 'new' instead. ...`.

To be sure you don't miss one, make Remige's deprecations errors in your tests (those of
other libraries stay warnings):

```toml title="pyproject.toml"
[tool.pytest.ini_options]
filterwarnings = ["error:.*removed in Remige:DeprecationWarning"]
```

A test that uses an old name then fails, with the message and the line to change.

## Python versions

The supported Python versions, and when one is added or dropped, are in
[Installation → Supported Python versions](../getting-started/installation.md#supported-python-versions).
