---
title: Contribuire
---

<div class="callout info" role="note">
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/></svg>
<div>
<span class="title">Scritta in inglese</span>


La guida per chi contribuisce è in inglese, come il codice. In breve: codice, messaggi,
docstring e commenti sono in inglese; si installa con `uv sync --all-extras --all-groups`
(le versioni esatte di `uv.lock`), si lanciano `pytest`, `ruff check .`, `mypy` e
`mkdocs build --strict`; ogni modifica a una pagina va in `docs/it/` e in `docs/en/`, con lo
stesso codice inglese in tutte e due.

</div>
</div>

--8<-- "CONTRIBUTING.md"
