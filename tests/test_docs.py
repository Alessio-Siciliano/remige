"""The code examples in the documentation (``docs/<language>/``) are real code.

- every ``python`` block must be valid Python syntax;
- a block preceded by ``<!-- test: run -->`` is a complete program: it is run, and must
  finish without errors;
- with ``<!-- test: run and compare -->`` its output must be the ``text`` block that
  follows it;
- the languages have the same pages, with the same code blocks: a half-translated page, or
  an example changed in only one language, makes the test fail;
- the code is the same in every language, only the comments are translated: ``python``
  blocks must give the same syntax tree once docstrings are left out (or, if they don't
  parse, the same lines without ``#`` comments); ``sql`` blocks the same lines without
  ``--`` comments; ``text``, shell and configuration blocks (``bash``, ``console``, ``ini``,
  ``yaml``, ...) the same lines without ``#`` comments (a ``#`` at the start of a line or
  after a space); every other block (``json``, ``jinja``) the same text. A block preceded by
  ``<!-- test: translated -->`` is an illustration whose words are translated (a timeline, a
  legend, a tree with notes): its text is not compared.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

import remige

DOCS = Path(__file__).resolve().parent.parent / "docs" / "src" / "content" / "docs"
VERSION_PLACEHOLDER = re.compile(r"\{\{\s*remige_version\s*\}\}")
HARDCODED_VERSION = re.compile(r"(?:Remige\s+|remige(?:\[[^\]]+\])?>=)0\.\d+\.\d+(?:(?:a|b|rc)\d+)?\b")
LANGUAGES = ("en", "it")
FENCE = re.compile(r"^(?P<indent> *)```(?P<lang>[\w-]*)(?P<meta>[^\n]*)$")
TITLE_META = re.compile(r'\btitle="([^"]+)"')
MARKER = re.compile(r"<!-- test: (run(?: and compare)?|translated|fragment) -->")
# Comments, ignored when comparing languages: only at the start of a line or after a space.
HASH_COMMENT = re.compile(r"(?:^|\s)#(?:\s.*)?$")
SQL_COMMENT = re.compile(r"(?:^|\s)--(?:\s.*)?$")
COMMENT = {
    **dict.fromkeys(
        (
            "",
            "text",
            "bash",
            "sh",
            "shell",
            "console",
            "powershell",
            "ini",
            "dotenv",
            "toml",
            "yaml",
            "dockerfile",
        ),
        HASH_COMMENT,
    ),
    "python": HASH_COMMENT,  # only for the blocks that are not valid Python
    "sql": SQL_COMMENT,
}


@dataclass
class Block:
    page: Path
    line: int
    lang: str
    code: str
    marker: str | None  # "run", "run and compare", "translated", "fragment" or None
    title: str | None = None

    @property
    def name(self) -> str:
        return f"{self.page.relative_to(DOCS)}:{self.line}"


def blocks(page: Path) -> list[Block]:
    """The page's code blocks, with the marker that precedes them, if any."""
    lines = page.read_text(encoding="utf-8").splitlines()
    found: list[Block] = []
    marker: str | None = None
    index = 0
    while index < len(lines):
        opening = FENCE.match(lines[index])
        if opening is None:
            text = lines[index].strip()
            if text:
                found_marker = MARKER.fullmatch(text)
                marker = found_marker.group(1) if found_marker else None
            index += 1
            continue
        indent = opening.group("indent")
        title_match = TITLE_META.search(opening.group("meta"))
        block_title = title_match.group(1) if title_match else None
        start = index + 1
        index = start
        while index < len(lines) and lines[index].rstrip() != f"{indent}```":
            index += 1
        code = VERSION_PLACEHOLDER.sub(remige.__version__, textwrap.dedent("\n".join(lines[start:index])))
        found.append(Block(page, start, opening.group("lang"), code, marker, block_title))
        marker = None
        index += 1
    return found


def language_root(language: str) -> Path:
    return DOCS if language == "en" else DOCS / language


def pages(language: str) -> list[Path]:
    root = language_root(language)
    if language == "en":
        return [p for p in sorted(root.rglob("*.md")) if not p.is_relative_to(DOCS / "it")]
    return sorted(root.rglob("*.md"))


ALL_BLOCKS = [block for language in LANGUAGES for page in pages(language) for block in blocks(page)]
PYTHON = [block for block in ALL_BLOCKS if block.lang == "python"]
RUNNABLE = [block for block in PYTHON if block.marker in ("run", "run and compare")]


def test_there_are_examples() -> None:
    assert len(PYTHON) > 100
    assert len(RUNNABLE) >= 2 * len(LANGUAGES)


@pytest.mark.parametrize("block", PYTHON, ids=lambda block: block.name)
def test_the_code_is_valid_python(block: Block) -> None:
    try:
        ast.parse(block.code)
    except SyntaxError as exc:
        pytest.fail(f"{block.name}: {exc.msg} (line {exc.lineno} of the block)")


@pytest.mark.parametrize("block", RUNNABLE, ids=lambda block: block.name)
def test_complete_examples_work(block: Block, tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", block.code],
        cwd=tmp_path,  # the example's files and database stay in the temporary folder
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"{block.name}\n{result.stderr}"
    if block.marker == "run and compare":
        expected = next(
            (b for b in ALL_BLOCKS if b.page == block.page and b.line > block.line and b.lang == "text"),
            None,
        )
        assert expected is not None, f"{block.name}: the text block with the output is missing"
        output = result.stdout.replace(str(tmp_path), "/srv/shop").replace("\\", "/")
        assert output.strip() == expected.code.strip()


def test_the_languages_have_the_same_pages() -> None:
    names = {lang: {page.relative_to(language_root(lang)) for page in pages(lang)} for lang in LANGUAGES}
    for language in LANGUAGES[1:]:
        assert names[language] == names[LANGUAGES[0]], (
            f"different pages between {LANGUAGES[0]} and {language}"
        )


@pytest.mark.parametrize("page", pages(LANGUAGES[0]), ids=lambda page: str(page.relative_to(DOCS)))
def test_translations_have_the_same_examples(page: Path) -> None:
    def shape(path: Path) -> list[tuple[str, str | None]]:
        return [(block.lang, block.marker) for block in blocks(path)]

    reference = shape(page)
    for language in LANGUAGES[1:]:
        translated = language_root(language) / page.relative_to(language_root(LANGUAGES[0]))
        if translated.exists():  # if it is missing, test_the_languages_have_the_same_pages says so
            assert shape(translated) == reference, f"{translated}: blocks differ from {page}"


def _without_docstrings(tree: ast.Module) -> ast.Module:
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    node.body = node.body[1:] or [ast.Pass()]
    return tree


def _comments_removed(code: str, comment: re.Pattern[str]) -> list[str]:
    lines = (comment.sub("", line).rstrip() for line in code.splitlines())
    return [line for line in lines if line.strip()]


def comparable(block: Block) -> tuple[str, list[str]]:
    """What must be the same in every language, and the lines to show when it is not."""
    if block.marker == "translated":
        return "", []
    if block.lang == "python":
        try:
            tree = _without_docstrings(ast.parse(block.code))
        except SyntaxError:
            pass
        else:
            return ast.dump(tree), ast.unparse(tree).splitlines()
    comment = COMMENT.get(block.lang)
    lines = _comments_removed(block.code, comment) if comment else block.code.strip().splitlines()
    lines = [line.rstrip() for line in lines]
    return "\n".join(lines), lines


def _first_difference(lines: list[str], other: list[str]) -> str:
    for left, right in zip(lines, other, strict=False):
        if left != right:
            return f"  {left.strip()}\n  {right.strip()}"
    return f"  {len(lines)} lines against {len(other)}"


@pytest.mark.parametrize("page", pages(LANGUAGES[0]), ids=lambda page: str(page.relative_to(DOCS)))
def test_translations_have_the_same_code(page: Path) -> None:
    for language in LANGUAGES[1:]:
        translated = language_root(language) / page.relative_to(language_root(LANGUAGES[0]))
        if not translated.exists():
            continue  # test_the_languages_have_the_same_pages says so
        different = []
        for block, other in zip(blocks(page), blocks(translated), strict=False):
            (code, lines), (other_code, other_lines) = comparable(block), comparable(other)
            if code != other_code:
                different.append(f"{block.name} and {other.name}:\n{_first_difference(lines, other_lines)}")
        assert not different, "the code differs between languages (translate only the comments):\n" + (
            "\n".join(different)
        )


# The menu, read from docs/src/navigation.ts.
NAVIGATION = DOCS.parent.parent / "navigation.ts"
NAV_ENTRY = re.compile(
    r"\{\s*kind:\s*'page',\s*slug:\s*'(?P<slug>[^']+)',\s*en:\s*(?:'(?P<en1>[^']*)'|\"(?P<en2>[^\"]*)\"),\s*it:\s*(?:'(?P<it1>[^']*)'|\"(?P<it2>[^\"]*)\")"
)
TITLE_NOT_LABEL = frozenset({"tutorial/index.md"})


def _slug_to_md(slug: str) -> str:
    if slug in ("tutorial", "modules"):
        return f"{slug}/index.md"
    return f"{slug}.md"


def menu() -> list[tuple[str, str, str]]:
    """The (en_label, it_label, page_md) triples of docs/src/navigation.ts, in order."""
    text = NAVIGATION.read_text(encoding="utf-8")
    return [
        (m.group("en1") or m.group("en2"), m.group("it1") or m.group("it2"), _slug_to_md(m.group("slug")))
        for m in NAV_ENTRY.finditer(text)
    ]


def title(page: Path) -> str | None:
    """The ``title`` in the frontmatter of a page, or its ``# Title``."""
    text = page.read_text(encoding="utf-8")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            for line in text[4:end].splitlines():
                if line.startswith("title:"):
                    raw = line.partition(":")[2].strip()
                    if (raw.startswith('"') and raw.endswith('"')) or (
                        raw.startswith("'") and raw.endswith("'")
                    ):
                        raw = raw[1:-1].replace('\\"', '"')
                    return raw
    in_code = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_code = not in_code
        elif not in_code and line.startswith("# "):
            return line[2:].strip()
    return None


def test_the_menu_is_read() -> None:
    assert len(menu()) > 40


@pytest.mark.parametrize("en_label, it_label, page", menu(), ids=[page for _, _, page in menu()])
def test_menu_labels_are_the_page_titles(en_label: str, it_label: str, page: str) -> None:
    """Who clicks "Commands" in the menu lands on a page called "Commands", in every language."""
    if page in TITLE_NOT_LABEL:
        return
    labels = {"en": en_label, "it": it_label}
    different = [
        f"{language}: menu '{labels[language]}', title '{found}'"
        for language in LANGUAGES
        if (found := title(language_root(language) / page)) is not None and found != labels[language]
    ]
    assert not different, f"{page}: the menu label differs from the page title\n" + "\n".join(different)


@pytest.mark.parametrize(
    "page",
    [page for language in LANGUAGES for page in pages(language)],
    ids=lambda page: str(page.relative_to(DOCS)),
)
def test_no_current_version_written_by_hand(page: Path) -> None:
    """The current version comes from ``remige.__version__`` via ``{{ remige_version }}``."""
    found = [
        f"  line {line_no}: {line.strip()}"
        for line_no, line in enumerate(page.read_text(encoding="utf-8").splitlines(), start=1)
        if HARDCODED_VERSION.search(line)
    ]
    assert not found, (
        f"{page.relative_to(DOCS)} writes a Remige version by hand (use {{{{ remige_version }}}}):\n"
        + "\n".join(found)
    )


@pytest.mark.parametrize("block", PYTHON, ids=lambda block: block.name)
def test_classes_have_a_file_title(block: Block) -> None:
    """A Python block that defines a top-level class must say which file it goes in."""
    if block.marker == "fragment":
        return
    try:
        tree = ast.parse(block.code)
    except SyntaxError:
        return
    classes = [node.name for node in tree.body if isinstance(node, ast.ClassDef)]
    if classes:
        assert block.title, (
            f'{block.name}: defines {", ".join(classes)} without title="..." '
            "(add the project file path, or <!-- test: fragment --> before the block)"
        )


REPOSITORY = Path(__file__).resolve().parent.parent
FILE_ON_MAIN = re.compile(
    r"https://(?:raw\.githubusercontent\.com/Alessio-Siciliano/remige/main"
    r"|github\.com/Alessio-Siciliano/remige/(?:blob|tree)/main)/(?P<path>[^\s)\"'#>?]+)"
)


def _pages_with_links() -> list[Path]:
    pages = [*REPOSITORY.glob("*.md"), *(REPOSITORY / ".github").rglob("*.md")]
    pages += [*(REPOSITORY / ".github").rglob("*.yml"), *DOCS.rglob("*.md"), *DOCS.rglob("*.mdx")]
    return sorted(pages)


def test_links_to_files_on_main_point_to_files_that_exist() -> None:
    # the README is shown on GitHub and PyPI: its images are links to the file on main
    missing = [
        f"{page.relative_to(REPOSITORY)}: {link['path']}"
        for page in _pages_with_links()
        for link in FILE_ON_MAIN.finditer(page.read_text(encoding="utf-8"))
        if not (REPOSITORY / link["path"]).exists()
    ]
    assert not missing, "links to files that are not in the repository:\n" + "\n".join(missing)
