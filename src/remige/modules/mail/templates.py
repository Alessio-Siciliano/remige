"""Email templates: :class:`MailTemplates`, the HTML (and text) of an email from a file.

Needs the optional Jinja2 package: ``pip install "remige[mail-templates]"``. The templates are
in ``MAIL_TEMPLATES`` (default ``resources/mail``)::

    resources/mail/
    ├── layout.html      # the common frame: {% block content %}{% endblock %}
    ├── invoice.html     # {% extends "layout.html" %} ... {{ invoice.number }} ...
    └── invoice.txt      # optional: without it, the text is derived from the HTML

``render("invoice", invoice=invoice)`` returns ``{"html": ..., "text": ...}``, ready for
``Message(..., **rendered)``. Compared with Jinja2 used directly, two defaults change:

- **escaping is always on** in ``.html`` files: a ``<script>`` in a name is shown, not run
  (``.txt`` files are not escaped: they are plain text);
- **a missing variable is an error**, not an empty string: a typo like ``{{ invoce.total }}``
  stops the email instead of sending it with a hole;
- **a line with only a tag** (``{% for ... %}``, ``{% endif %}``) leaves no empty line, so the
  ``.txt`` reads as it is written.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from ...exceptions import ConfigError
from .errors import InvalidMessage

_EXTENSIONS = (".html", ".txt")


class Rendered(TypedDict):
    """What :meth:`MailTemplates.render` returns: the keyword arguments of a :class:`Message`."""

    html: NotRequired[str]
    text: NotRequired[str]


class MailTemplates:
    """The email templates of a folder, rendered with Jinja2.

    Args:
        folder: the folder of the templates (``MAIL_TEMPLATES``, default ``resources/mail``).

    Raises:
        ConfigError: if Jinja2 is not installed.
    """

    def __init__(self, folder: str | Path) -> None:
        jinja2 = _jinja2()
        self.folder = Path(folder)
        self._environment = jinja2.Environment(
            loader=jinja2.FileSystemLoader(self.folder),
            autoescape=jinja2.select_autoescape(enabled_extensions=("html",), default=False),
            undefined=jinja2.StrictUndefined,
            # a line with only a {% tag %} leaves no empty line: it matters in the .txt
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True,
        )
        self._jinja2 = jinja2

    def render(self, name: str, /, **context: Any) -> Rendered:
        """The HTML of ``name.html`` and the text of ``name.txt``, with the variables of ``context``.

        At least one of the two files must exist. Without ``name.txt`` the :class:`Message`
        derives the text from the HTML; with only ``name.txt`` the email is plain text.

        Args:
            name: the template, without extension: ``"invoice"``, or ``"orders/shipped"`` for
                ``orders/shipped.html`` in a subfolder.
            context: the variables the template uses.

        Raises:
            InvalidMessage: no template with that name, a syntax error in it, or a variable it
                uses that isn't in ``context``.
        """
        if name.endswith(_EXTENSIONS):
            raise InvalidMessage(
                f"Template {name!r}: write the name without extension, e.g. {name.rsplit('.', 1)[0]!r}: "
                "Remige looks for both the .html and the .txt."
            )
        html = self._render(f"{name}.html", context)
        text = self._render(f"{name}.txt", context)
        if html is None and text is None:
            raise InvalidMessage(
                f"No email template {name!r}: neither {name}.html nor {name}.txt in {self.folder} "
                "(MAIL_TEMPLATES)."
            )
        rendered: Rendered = {}
        if html is not None:
            rendered["html"] = html
        if text is not None:
            rendered["text"] = text
        return rendered

    def _render(self, filename: str, context: dict[str, Any]) -> str | None:
        """``filename`` rendered, or ``None`` if it doesn't exist."""
        jinja2 = self._jinja2
        try:
            text: str = self._environment.get_template(filename).render(context)
        except jinja2.TemplateNotFound as exc:
            if exc.name == filename:
                return None
            # the template exists, but extends or includes one that doesn't
            raise InvalidMessage(
                f"Email template {filename}: {exc.name!r} not found in {self.folder}."
            ) from exc
        except jinja2.TemplateSyntaxError as exc:
            raise InvalidMessage(
                f"Email template {exc.name or filename}, line {exc.lineno}: {exc.message}"
            ) from exc
        except jinja2.UndefinedError as exc:
            raise InvalidMessage(f"Email template {filename}: {exc.message}.") from exc
        return text


def _jinja2() -> Any:
    try:
        return importlib.import_module("jinja2")
    except ImportError:
        raise ConfigError(
            'MailTemplates needs the Jinja2 package: install it with `pip install "remige[mail-templates]"`.'
        ) from None
