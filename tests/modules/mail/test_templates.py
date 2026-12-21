"""MailTemplates: the HTML and text of an email from Jinja2 templates (``remige[mail-templates]``)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from remige import Application, Config, ConfigError, MailProvider
from remige.modules.mail import FakeMailer, InvalidMessage, MailTemplates, Message


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return folder


@pytest.fixture
def templates(tmp_path: Path) -> MailTemplates:
    folder = write(
        tmp_path / "mail",
        {
            "layout.html": "<html><body>{% block content %}{% endblock %}</body></html>",
            "invoice.html": (
                '{% extends "layout.html" %}{% block content %}<p>Hi {{ name }}, '
                "{{ total }} to pay.</p>{% endblock %}"
            ),
            "invoice.txt": "Hi {{ name }}, {{ total }} to pay.",
            "receipt.html": "<p>Thanks {{ name }}</p>",
            "reminder.txt": "Hi {{ name }}, a reminder.",
            "orders/shipped.html": "<p>Order {{ number }} shipped</p>",
            "broken.html": "<p>{% if name %}never closed</p>",
            "framed.html": '{% extends "missing-layout.html" %}',
        },
    )
    return MailTemplates(folder)


def test_html_and_text_from_the_two_files(templates: MailTemplates) -> None:
    assert templates.render("invoice", name="Ada", total="10 €") == {
        "html": "<html><body><p>Hi Ada, 10 € to pay.</p></body></html>",
        "text": "Hi Ada, 10 € to pay.",
    }


def test_the_html_is_escaped_the_text_is_not(templates: MailTemplates) -> None:
    rendered = templates.render("invoice", name="<b>Ada</b> & co", total="1")
    assert "<p>Hi &lt;b&gt;Ada&lt;/b&gt; &amp; co, 1 to pay.</p>" in rendered["html"]
    assert rendered["text"] == "Hi <b>Ada</b> & co, 1 to pay."


def test_only_html_lets_the_message_derive_the_text(templates: MailTemplates) -> None:
    rendered = templates.render("receipt", name="Ada")
    assert rendered == {"html": "<p>Thanks Ada</p>"}
    assert Message(to="ada@example.com", subject="Receipt", **rendered).text == "Thanks Ada"


def test_only_text_makes_a_plain_text_email(templates: MailTemplates) -> None:
    rendered = templates.render("reminder", name="Ada")
    assert rendered == {"text": "Hi Ada, a reminder."}
    assert Message(to="ada@example.com", subject="Reminder", **rendered).html is None


def test_a_template_in_a_subfolder(templates: MailTemplates) -> None:
    assert templates.render("orders/shipped", number=7) == {"html": "<p>Order 7 shipped</p>"}


def test_a_missing_variable_is_an_error(templates: MailTemplates) -> None:
    with pytest.raises(InvalidMessage, match=r"Email template invoice\.html: 'total' is undefined\."):
        templates.render("invoice", name="Ada")


def test_a_missing_template(templates: MailTemplates) -> None:
    with pytest.raises(
        InvalidMessage, match=r"No email template 'welcome': neither welcome\.html nor welcome\.txt"
    ):
        templates.render("welcome")


def test_the_name_goes_without_extension(templates: MailTemplates) -> None:
    with pytest.raises(InvalidMessage, match=r"without extension, e\.g\. 'invoice'"):
        templates.render("invoice.html", name="Ada", total="1")


def test_a_syntax_error_says_the_line(templates: MailTemplates) -> None:
    with pytest.raises(InvalidMessage, match=r"template broken\.html, line 1: Unexpected end of template"):
        templates.render("broken", name="Ada")


def test_a_missing_layout_is_not_a_missing_template(templates: MailTemplates) -> None:
    with pytest.raises(InvalidMessage, match=r"framed\.html: 'missing-layout\.html' not found"):
        templates.render("framed")


def test_no_template_outside_the_folder(templates: MailTemplates, tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("{{ name }}", encoding="utf-8")
    with pytest.raises(InvalidMessage, match="No email template"):
        templates.render("../secret", name="x")


def test_without_jinja2_a_clear_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setitem(sys.modules, "jinja2", None)  # as if it weren't installed: import fails
    with pytest.raises(ConfigError, match=r'pip install "remige\[mail-templates\]"'):
        MailTemplates(tmp_path)


def test_the_provider_reads_mail_templates(tmp_path: Path) -> None:
    write(tmp_path / "emails", {"hello.txt": "Hello {{ name }}"})
    app = Application(providers=[MailProvider], config=Config({"MAIL_TEMPLATES": str(tmp_path / "emails")}))
    assert app.resolve(MailTemplates).render("hello", name="Ada") == {"text": "Hello Ada"}


def test_the_default_folder_is_resources_mail() -> None:
    app = Application(providers=[MailProvider], config=Config({}))
    assert app.resolve(MailTemplates).folder == Path("resources/mail")


def test_the_module_starts_without_jinja2(monkeypatch: pytest.MonkeyPatch) -> None:
    # MailTemplates is created only when asked for: a project that doesn't use it needs no Jinja2
    monkeypatch.setitem(sys.modules, "jinja2", None)  # as if it weren't installed: import fails
    app = Application(providers=[MailProvider], config=Config({}))
    with pytest.raises(ConfigError):
        app.resolve(MailTemplates)


def test_a_rendered_email_can_be_queued(templates: MailTemplates) -> None:
    mailer = FakeMailer()
    mailer.queue(
        Message(to="ada@example.com", subject="Invoice", **templates.render("invoice", name="Ada", total="1"))
    )
    [queued] = mailer.queued
    assert queued.message.html is not None and "Hi Ada" in queued.message.html


def test_a_line_with_only_a_tag_leaves_no_empty_line(tmp_path: Path) -> None:
    write(tmp_path, {"list.txt": "Items:\n{% for item in items %}\n  - {{ item }}\n{% endfor %}\nBye\n"})
    assert MailTemplates(tmp_path).render("list", items=["a", "b"]) == {"text": "Items:\n  - a\n  - b\nBye\n"}
