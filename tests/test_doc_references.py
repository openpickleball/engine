"""Tests that the docs sections named in the source and linked from the README exist."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
README = ROOT / "README.md"
SOURCE_MODULES = sorted((ROOT / "src" / "open_engine").glob("*.py"))

HEADING = re.compile(r"(#{1,6}) +(.+?) *")
COMMENT_MARKER = re.compile(r"^[ \t]*#+", re.MULTILINE)
QUOTED = re.compile(r'"([^"]+)"')
# docs/behavior.md, "One", "Two", and "Three", with or without a backtick or a parenthesis.
PATH_FIRST = re.compile(r'docs/([\w-]+\.md)`?,? \(?("[^"]+"(?:(?:,|,? and) "[^"]+")*)')
# "One" in docs/behavior.md, with or without a backtick.
NAME_FIRST = re.compile(r'"([^"]+)" in `?docs/([\w-]+\.md)')
README_DOCS_LINK = re.compile(
    r"https://github\.com/openpickleball/engine/blob/main/docs/([\w-]+\.md)#([^)\s]+)"
)
README_IN_PAGE_LINK = re.compile(r"\(#([^)\s]+)\)")


def _headings(path: Path, max_level: int = 6) -> list[str]:
    """The heading texts of a Markdown file, without backticks; none if there is no file."""
    if not path.is_file():
        return []
    found: list[str] = []
    in_code_block = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            in_code_block = not in_code_block
        heading = HEADING.fullmatch(line)
        if heading and not in_code_block and len(heading[1]) <= max_level:
            found.append(heading[2].replace("`", ""))
    return found


def _section_references(text: str) -> list[tuple[str, str]]:
    """Each (docs file name, section name) that source text names, wrapped lines included."""
    text = " ".join(COMMENT_MARKER.sub("", text).split())
    path_first = [
        (match[1], name) for match in PATH_FIRST.finditer(text) for name in QUOTED.findall(match[2])
    ]
    return path_first + [(match[2], match[1]) for match in NAME_FIRST.finditer(text)]


def _anchor(heading: str) -> str:
    """The anchor GitHub gives a heading that no other heading in the file repeats."""
    return re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")


def test_section_names_in_source_exist() -> None:
    references = [
        (module.name, doc, section)
        for module in SOURCE_MODULES
        for doc, section in _section_references(module.read_text(encoding="utf-8"))
    ]
    assert references, "found no docs section named in src/open_engine"
    broken = [
        f'{module} names "{section}", which is not a heading in docs/{doc}'
        for module, doc, section in references
        if section not in _headings(DOCS / doc, max_level=3)
    ]
    assert not broken, "\n".join(broken)


def test_readme_anchor_links_exist() -> None:
    text = README.read_text(encoding="utf-8")
    docs_links = [(DOCS / doc, anchor) for doc, anchor in README_DOCS_LINK.findall(text)]
    in_page_links = [(README, anchor) for anchor in README_IN_PAGE_LINK.findall(text)]
    assert docs_links, "found no link to a docs section in README.md"
    assert in_page_links, "found no in-page link in README.md"
    broken = [
        f"README.md links to #{anchor}, which is not a heading in {target.relative_to(ROOT)}"
        for target, anchor in docs_links + in_page_links
        if anchor not in map(_anchor, _headings(target))
    ]
    assert not broken, "\n".join(broken)


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        (
            "Match ids, rejections, and resubmission",
            "match-ids-rejections-and-resubmission",
        ),
        ("`RatingEngine.from_snapshot`", "ratingenginefrom_snapshot"),
    ],
)
def test_anchor(heading: str, anchor: str) -> None:
    assert _anchor(heading) == anchor


@pytest.mark.parametrize(
    ("text", "sections"),
    [
        ('See docs/a.md, "One", for the rule.', ["One"]),
        ('See docs/a.md ("One").', ["One"]),
        ('See `docs/a.md` ("One").', ["One"]),
        ('See "One" in docs/a.md.', ["One"]),
        ('See "One" in `docs/a.md`.', ["One"]),
        ('See docs/a.md, "One" and "Two".', ["One", "Two"]),
        ('See docs/a.md, "One", "Two", and "Three".', ["One", "Two", "Three"]),
        ('    See docs/a.md,\n    "One", for the rule.', ["One"]),
        ('    See docs/a.md, "One\n    more" and "Two".', ["One more", "Two"]),
        ('    # See "One\n    # more" in\n    # docs/a.md.', ["One more"]),
        ('See docs/a.md. The word "One" is not a section.', []),
    ],
)
def test_section_references_forms(text: str, sections: list[str]) -> None:
    assert _section_references(text) == [("a.md", section) for section in sections]
