"""Tests of the diagrams as pictures: blueprint/diagrams.py, which takes the ```mermaid
blocks of the Markdown into sources, and scripts/diagrams.sh, which checks and draws
them, in bash with a stub of Docker."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shell import BASH, in_bash
from workflow_steps import Answer, StepResult, exact, recording

from blueprint.cli import main
from blueprint.diagrams import (
    LONGEST,
    Changes,
    Extracted,
    Followed,
    Names,
    alt_text,
    changes,
    commit_request,
    committable,
    dedent,
    diagrams_of,
    extract,
    follow,
    heading_before,
    keep,
    labels,
    markdown_pages,
    picture,
    report,
    slug,
    without_html,
)

ROOT = Path(__file__).parents[1]
GIT = shutil.which("git")

DIAGRAM = """\
flowchart TB
    accTitle: How a change ships
    accDescr: A pull request merges, and the release bot releases it.

    pr["Pull request"] --> main["main"]
"""
# What the diagram bot says of a page that it changed.
PAGE = "its diagrams are pictures of their sources, alt and all"
GERMAN = """\
flowchart TB
    accTitle: Wie eine Änderung ausgeliefert wird
    accDescr: Ein Pull Request wird gemergt.

    pr["Pull Request"] --> main["main"]
"""


def block(source: str, indent: str = "", fence: str = "```") -> str:
    lines = [f"{fence}mermaid", *source.splitlines(), fence]
    return "".join(f"{indent}{line}\n" if line else "\n" for line in lines)


def repository(root: Path, files: dict[str, str]) -> Path:
    """A git repository with these files."""
    assert GIT
    subprocess.run([GIT, "init", "--quiet", str(root)], check=True)
    # The files as they are, also where Git for Windows changes their line breaks.
    subprocess.run(
        [GIT, "-C", str(root), "config", "core.autocrlf", "false"], check=True
    )
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return root


# The tool


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("How a repository looks after itself", "how-a-repository-looks-after-itself"),
        (
            "Wie sich ein Repository selbst pflegt",
            "wie-sich-ein-repository-selbst-pflegt",
        ),
        ("Änderung, Öl, Übung und Fuß", "aenderung-oel-uebung-und-fuss"),
        ("  The `settings` as code (v1.2)!  ", "the-settings-as-code-v1-2"),
        ("Café — naïve", "cafe-naive"),
        ("", ""),
        ("…", ""),
    ],
)
def test_a_title_names_its_diagram(title: str, name: str) -> None:
    assert slug(title) == name


def test_a_long_title_is_cut_where_a_word_ends() -> None:
    title = "How the blueprint bot brings a new release to its open pull request " * 2
    name = slug(title)

    assert len(name) <= LONGEST
    assert name.startswith(
        "how-the-blueprint-bot-brings-a-new-release-to-its-open-pull-"
    )
    assert title.casefold().replace(" ", "-").startswith(name + "-")
    # A single word longer than that is cut where the name ends.
    assert slug("x" * 100) == "x" * LONGEST


@pytest.mark.parametrize(
    ("source", "alt"),
    [
        (
            DIAGRAM,
            "How a change ships: A pull request merges, and the release bot releases it.",
        ),
        (
            "flowchart TB\n  accTitle: Steps\n  accDescr {\n    One step,\n    then the next.\n  }\n",
            "Steps: One step, then the next.",
        ),
        ("flowchart TB\n  accTitle: Only a title\n", "Only a title"),
        ("flowchart TB\n  accDescr: Only a description\n", "Only a description"),
        ("flowchart TB\n  accTitle:\n  accDescr:\n  a --> b\n", "A diagram"),
        ("flowchart TB\n  accDescr {\n  }\n", "A diagram"),
        ("flowchart TB\n  a --> b\n", "A diagram"),
    ],
)
def test_the_alt_text_is_the_title_and_the_description(source: str, alt: str) -> None:
    assert alt_text(source) == alt


LABELLED = """\
flowchart TB
    subgraph cloud["Nextcloud"]
        a["Browser<br>app"] --> b(Paperless **ngx**)
        c{Decide} -->|yes| d[[`sync`]]
        e>Flag] --> f[(Database)] --> g["Browser<br/>app"]
    end
    classDef note fill:#fff
"""


@pytest.mark.parametrize(
    ("source", "heading", "alt"),
    [
        # Without accTitle and accDescr, the heading above and the labels of the nodes.
        (
            LABELLED,
            "How it works",
            "How it works: Nextcloud, Browser app, Paperless ngx, Decide, sync, Flag,"
            " Database",
        ),
        (
            LABELLED,
            "",
            "Nextcloud, Browser app, Paperless ngx, Decide, sync, Flag, Database",
        ),
        ("flowchart TB\n  a --> b\n", "Steps", "Steps"),
        # Only a flowchart has labels to name, after its front matter and comments.
        ("sequenceDiagram\n  A->>B: hi\n  B-->>A: ok\n", "", "A diagram"),
        ("xychart-beta\n  x-axis [a, b]\n  bar [1, 2]\n", "Costs", "Costs"),
        ("---\ntitle: T\n---\n%% A comment\ngraph LR\n  a[One]\n", "", "One"),
        ("", "", "A diagram"),
        # A node at the end of an arrow has its label too.
        ("flowchart TB\n  a-->b(Two)\n  c==>d>Three]\n", "", "Two, Three"),
        # The title and the description come first.
        (DIAGRAM, "How it works", alt_text(DIAGRAM)),
    ],
)
def test_a_diagram_without_a_title_is_told_by_its_heading_and_labels(
    source: str, heading: str, alt: str
) -> None:
    assert alt_text(source, heading) == alt


def test_a_diagram_names_at_most_ten_labels() -> None:
    source = "flowchart TB\n" + "".join(f"    n{i}[Step {i}]\n" for i in range(12))

    assert labels(source) == [f"Step {i}" for i in range(10)]


@pytest.mark.parametrize(
    ("text", "heading"),
    [
        ("# Demo\n\nText.\n", "Demo"),
        ("# Demo\n\n## How it works ##\n", "How it works"),
        (
            "## The [guide](docs/guide.md) of `blueprint.py` {#guide}\n",
            "The guide of blueprint.py",
        ),
        # Neither a comment in a block of code nor one in the front matter is a heading.
        ("---\n# a comment\n---\n# Page\n\n```bash\n# a comment\n```\n", "Page"),
        ("# Page\n\n~~~~\n# code\n~~~\n# still code\n~~~~\n", "Page"),
        ("    # code, by its indentation\nText.\n", ""),
        ("Text without a heading.\n", ""),
    ],
)
def test_the_heading_above_a_diagram(text: str, heading: str) -> None:
    assert heading_before(text, len(text)) == heading


@pytest.mark.parametrize(
    ("line", "cleaned"),
    [
        # Text of a picture, where only <br> breaks a line.
        ('    a["Branch from <code>main</code>"]', '    a["Branch from main"]'),
        (
            '    a["one<br/>two<BR />three<br>four"]',
            '    a["one<br>two<br>three<br>four"]',
        ),
        ('    a -- "<code>BETA</code>" --> b', '    a -- "BETA" --> b'),
        (
            "    a[\"<span class='x'>small</span> <sub>print</sub>\"]",
            '    a["small print"]',
        ),
        # Bold and italic need a label of Markdown.
        (
            '    a["<b>Files</b><br>an <i>entry</i> and <em>a</em> <strong>b</strong>"]',
            '    a["`**Files**<br>an *entry* and *a* **b**`"]',
        ),
        (
            '    a["`Already **Markdown** with <b>bold</b>`"]',
            '    a["`Already **Markdown** with **bold**`"]',
        ),
        # A label in brackets, without quotes.
        (
            "    a[Branch from <code>main</code><br/>now] --> b",
            "    a[Branch from main<br>now] --> b",
        ),
        # What only looks like HTML stays.
        (
            '    a["List<String>"] --> b{"a < b"}',
            '    a["List<String>"] --> b{"a < b"}',
        ),
        (
            "    class Shape {\n    <<interface>>",
            "    class Shape {\n    <<interface>>",
        ),
        ('    a["<b"]', '    a["<b"]'),
    ],
)
def test_labels_keep_only_what_a_picture_shows(line: str, cleaned: str) -> None:
    assert without_html(line) == cleaned


def test_the_front_matter_stays_as_it_is() -> None:
    source = '---\ntitle: "<b>As it is</b>"\n---\nflowchart TB\n    a["<b>bold</b>"]\n'

    assert without_html(source) == (
        '---\ntitle: "<b>As it is</b>"\n---\nflowchart TB\n    a["`**bold**`"]\n'
    )


def test_the_blocks_and_the_pictures_of_a_page_in_their_order() -> None:
    text = (
        "# Page\n\n"
        + block(DIAGRAM)
        + "\n"
        + picture("shown", Path("README.md"), "Shown")
        + "\n1. A step\n\n"
        + block(DIAGRAM, indent="   ", fence="~~~~")
        + "\n```mermaid\nnever closed\n"
    )

    found = diagrams_of(text)

    assert [(diagram.name, diagram.indent) for diagram in found] == [
        ("", ""),
        ("shown", ""),
        ("", "   "),
    ]
    assert found[0].source == DIAGRAM
    assert found[2].source == DIAGRAM
    assert text[found[0].start : found[0].end] == block(DIAGRAM)
    assert text[found[2].start : found[2].end] == block(DIAGRAM, "   ", "~~~~")


def test_a_block_may_name_more_than_mermaid() -> None:
    found = diagrams_of("```mermaid title\na --> b\n````\n")

    assert [diagram.source for diagram in found] == ["a --> b\n"]
    assert not diagrams_of("```mermaidish\na --> b\n```\n")


def test_the_lines_of_a_block_lose_the_indentation_of_its_fence() -> None:
    assert dedent("   a\n\n      b  \n  c\n", "   ") == "a\n\n   b\n  c\n"
    assert dedent("> a\n>\n>     b\n", "> ") == "a\n\n    b\n"


NOTED = DIAGRAM.replace("ships", "is noted")
# A diagram in a comment, without an arrow --> that would end the comment.
OLD = 'flowchart TB\n    old["An old step"]\n'
# The diagram in a quote, such as a note of GitHub.
QUOTED = "".join(
    f"> {line}\n" if line else ">\n"
    for line in ["```mermaid", *NOTED.splitlines(), "```"]
)
# A page that shows how to write a diagram, in a block of code and in a comment, and a
# diagram in a note.
EXAMPLES = (
    "# Guide\n\n"
    "````markdown\n" + block(DIAGRAM) + "````\n\n"
    "~~~\n" + picture("example", Path("README.md"), "An example") + "~~~\n\n"
    "<!-- An old diagram:\n" + block(OLD) + "-->\n\n"
    "<!-- A note --> and text\n\n"
    "> [!NOTE]\n> A note.\n>\n" + QUOTED + "\n"
    "```text\nnever closed\n" + block(DIAGRAM)
)


def test_a_block_in_an_example_or_a_comment_is_no_diagram() -> None:
    found = diagrams_of(EXAMPLES)

    assert [(diagram.indent, diagram.source) for diagram in found] == [("> ", NOTED)]
    assert EXAMPLES[found[0].start : found[0].end] == QUOTED
    assert not diagrams_of("<!--\n" + block(DIAGRAM))


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_extract_takes_out_only_the_diagrams_that_a_page_shows(tmp_path: Path) -> None:
    root = repository(tmp_path, {"docs/guide.md": EXAMPLES})

    extracted = extract(root)

    name = "how-a-change-is-noted"
    assert extracted == [
        Extracted(Path("docs/guide.md"), Path(f"docs/diagrams/{name}.mmd"), True)
    ]
    assert (root / f"docs/diagrams/{name}.mmd").read_text(encoding="utf-8") == NOTED
    text = (root / "docs/guide.md").read_text(encoding="utf-8")
    assert text == EXAMPLES.replace(
        QUOTED, picture(name, Path("docs/guide.md"), alt_text(NOTED), "> ")
    )
    assert extract(root) == []


def test_a_picture_names_its_files_from_the_folder_of_its_page() -> None:
    root = picture("steps", Path("README.md"), 'A "quoted" <b>&</b> it\'s')
    decision = picture(
        "steps.de", Path("docs/decisions/0001-x.de.md"), "Schritte", "  "
    )

    assert root == (
        "<picture>\n"
        '  <source media="(prefers-color-scheme: dark)" srcset="docs/images/diagrams/steps.dark.svg">\n'
        '  <img src="docs/images/diagrams/steps.svg" alt="A &quot;quoted&quot; &lt;b&gt;&amp;&lt;/b&gt; it\'s">\n'
        "</picture>\n"
    )
    assert decision == (
        "  <picture>\n"
        '    <source media="(prefers-color-scheme: dark)" srcset="../images/diagrams/steps.de.dark.svg">\n'
        '    <img src="../images/diagrams/steps.de.svg" alt="Schritte">\n'
        "  </picture>\n"
    )


def test_a_name_is_taken_once(tmp_path: Path) -> None:
    (tmp_path / "docs/diagrams").mkdir(parents=True)
    (tmp_path / "docs/diagrams/steps.mmd").write_text("a\n", encoding="utf-8")
    names = Names(tmp_path)

    assert names.name("a\n", "other") == ("steps", False)
    assert names.name("b\n", "steps") == ("steps-2", True)
    assert names.name("c\n", "steps") == ("steps-3", True)
    assert names.name("d\n", "steps.de") == ("steps.de", True)
    assert names.name("e\n", "steps.de") == ("steps-2.de", True)
    assert names.name("c\n", "anything") == ("steps-3", False)
    assert (tmp_path / "docs/diagrams/steps-2.de.mmd").read_text(
        encoding="utf-8"
    ) == "e\n"


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_extract_turns_every_block_into_a_picture_of_a_source(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            ".gitignore": "ignored.md\n",
            "ignored.md": block(DIAGRAM),
            "README.md": "# Demo\n\n"
            + block(DIAGRAM)
            + "\nText.\n\n1. A step:\n\n"
            + block("flowchart TB\n    a[<code>x</code>] --> b\n", indent="   ")
            + "\nThe end.\n",
            "README.de.md": "# Demo\n\n"
            + block(GERMAN)
            + "\n1. Ein Schritt:\n\n"
            + block("flowchart TB\n    a[<code>x</code>] --> b\n", indent="   "),
            "docs/guide.md": "# Guide\n\n" + block(DIAGRAM),
            "docs/other.de.md": block(GERMAN.replace("main", "dev"))
            + "\n"
            + block(GERMAN.replace("main", "test")),
            "docs/end.md": block("flowchart TB\n    a --> b\n").removesuffix("\n"),
        },
    )
    extracted = extract(root)

    assert [
        (item.page.as_posix(), item.source.as_posix(), item.new) for item in extracted
    ] == [
        ("README.md", "docs/diagrams/how-a-change-ships.mmd", True),
        # Without accTitle, the heading above names it.
        ("README.md", "docs/diagrams/demo.mmd", True),
        ("docs/end.md", "docs/diagrams/end-1.mmd", True),
        ("docs/guide.md", "docs/diagrams/how-a-change-ships.mmd", False),
        # The German page takes the names of the English one, and its second diagram
        # is the same as there.
        ("README.de.md", "docs/diagrams/how-a-change-ships.de.mmd", True),
        ("README.de.md", "docs/diagrams/demo.mmd", False),
        # Without an English page, the German titles name them.
        (
            "docs/other.de.md",
            "docs/diagrams/wie-eine-aenderung-ausgeliefert-wird.de.mmd",
            True,
        ),
        (
            "docs/other.de.md",
            "docs/diagrams/wie-eine-aenderung-ausgeliefert-wird-2.de.mmd",
            True,
        ),
    ]
    sources = root / "docs/diagrams"
    assert (sources / "how-a-change-ships.mmd").read_text(encoding="utf-8") == DIAGRAM
    assert (sources / "demo.mmd").read_text(encoding="utf-8") == (
        "flowchart TB\n    a[x] --> b\n"
    )
    assert (sources / "how-a-change-ships.de.mmd").read_text(encoding="utf-8") == GERMAN
    assert (root / "README.md").read_text(encoding="utf-8") == (
        "# Demo\n\n"
        + picture("how-a-change-ships", Path("README.md"), alt_text(DIAGRAM))
        + "\nText.\n\n1. A step:\n\n"
        + picture("demo", Path("README.md"), "Demo: x", "   ")
        + "\nThe end.\n"
    )
    assert (root / "docs/guide.md").read_text(encoding="utf-8") == (
        "# Guide\n\n"
        + picture("how-a-change-ships", Path("docs/guide.md"), alt_text(DIAGRAM))
    )
    assert '<img src="images/diagrams/how-a-change-ships.svg"' in (
        root / "docs/guide.md"
    ).read_text(encoding="utf-8")
    # A block at the end of a file without a line break is replaced the same way.
    assert (root / "docs/end.md").read_text(encoding="utf-8") == picture(
        "end-1", Path("docs/end.md"), "A diagram"
    ).removesuffix("\n")
    # What git ignores stays as it is.
    assert (root / "ignored.md").read_text(encoding="utf-8") == block(DIAGRAM)

    # Again, nothing changes.
    pages = {path: path.read_bytes() for path in root.rglob("*.md")}
    assert extract(root) == []
    assert {path: path.read_bytes() for path in root.rglob("*.md")} == pages


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_a_german_page_with_other_diagrams_names_them_itself(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            "README.md": block(DIAGRAM),
            "README.de.md": block(GERMAN) + block(GERMAN.replace("main", "dev")),
        },
    )

    extracted = extract(root)

    assert [item.source.name for item in extracted] == [
        "how-a-change-ships.mmd",
        "wie-eine-aenderung-ausgeliefert-wird.de.mmd",
        "wie-eine-aenderung-ausgeliefert-wird-2.de.mmd",
    ]


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_the_pages_are_the_markdown_of_git_english_first(tmp_path: Path) -> None:
    root = repository(
        tmp_path,
        {
            "README.de.md": "",
            "README.md": "",
            "docs/a.de.md": "",
            "docs/z.md": "",
            "notes.txt": "",
            "gone.md": "",
        },
    )
    assert GIT
    subprocess.run([GIT, "add", "gone.md"], cwd=root, check=True)
    (root / "gone.md").unlink()

    assert markdown_pages(root) == [
        Path("README.md"),
        Path("docs/z.md"),
        Path("README.de.md"),
        Path("docs/a.de.md"),
    ]


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_the_command_lists_what_became_a_picture(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(tmp_path, {"README.md": block(DIAGRAM) + "\n" + block(DIAGRAM)})

    assert main(["diagrams", "extract"], root=root) == 0
    assert capsys.readouterr().out == (
        "README.md: docs/diagrams/how-a-change-ships.mmd\n"
        "README.md: docs/diagrams/how-a-change-ships.mmd, which was there already\n"
        "2 diagram(s) became pictures of their sources in docs/diagrams/.\n"
    )
    assert main(["diagrams", "extract"], root=root) == 0
    assert capsys.readouterr().out == "No ```mermaid block in the Markdown.\n"


def test_the_command_fails_outside_a_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["diagrams", "extract"], root=tmp_path / "missing") == 2
    assert capsys.readouterr().err.startswith("blueprint.py: ")


# A diagram whose description changed after its picture was taken out, and one whose
# labels hold HTML.
RETOLD = DIAGRAM.replace("merges, and", "merges once it is green, and")
BOLD = 'flowchart TB\n    a["<b>A</b>"] --> b\n'
EXAMPLE = picture("steps", Path("README.md"), "An example")
FOLLOWING = {
    "README.md": "# Demo\n\n"
    + picture("steps", Path("README.md"), alt_text(DIAGRAM))
    + '<picture>\n  <img src="docs/images/diagrams/bare.svg">\n</picture>\n'
    + "<picture>\n"
    + '  <img src="docs/images/diagrams/noted.svg" alt=\'Old\' width="600">\n'
    + "</picture>\n"
    + picture("bold", Path("README.md"), "Written by hand")
    + f"```html\n{EXAMPLE}```\n",
    "docs/diagrams/steps.mmd": RETOLD,
    "docs/diagrams/bare.mmd": NOTED,
    "docs/diagrams/noted.mmd": NOTED,
    "docs/diagrams/bold.mmd": BOLD,
    # A source of the project's own, which no page shows.
    "docs/diagrams/own.en.mmd": BOLD,
}


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_the_pictures_follow_what_their_sources_say(tmp_path: Path) -> None:
    root = repository(tmp_path, FOLLOWING)
    readme, bold = Path("README.md"), Path("docs/diagrams/bold.mmd")

    assert follow(root, write=False) == [
        Followed(bold, bold),
        Followed(readme, Path("docs/diagrams/steps.mmd"), 5),
        Followed(readme, Path("docs/diagrams/bare.mmd"), 8),
        Followed(readme, Path("docs/diagrams/noted.mmd"), 11),
    ]
    assert {
        name: (root / name).read_text(encoding="utf-8") for name in FOLLOWING
    } == FOLLOWING

    assert len(follow(root)) == 4
    noted = alt_text(NOTED)
    assert (root / "README.md").read_text(encoding="utf-8") == (
        "# Demo\n\n"
        + picture("steps", readme, alt_text(RETOLD))
        + f'<picture>\n  <img alt="{noted}" src="docs/images/diagrams/bare.svg">\n'
        + "</picture>\n<picture>\n"
        + f'  <img src="docs/images/diagrams/noted.svg" alt="{noted}" width="600">\n'
        + "</picture>\n"
        + picture("bold", readme, "Written by hand")
        + f"```html\n{EXAMPLE}```\n"
    )
    assert (root / bold).read_text(encoding="utf-8") == without_html(BOLD)
    assert (root / "docs/diagrams/own.en.mmd").read_text(encoding="utf-8") == BOLD
    assert follow(root) == []


@pytest.mark.skipif(GIT is None, reason="the Markdown is what git lists")
def test_the_commands_say_what_differs_from_the_sources(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(tmp_path, FOLLOWING)

    assert main(["diagrams", "check"], root=root) == 1
    stale = (
        "the alt of the picture of docs/diagrams/{}.mmd isn't its accTitle and"
        " accDescr; bash scripts/diagrams.sh --extract writes them into it\n"
    )
    assert capsys.readouterr().out == (
        f"README.md:5: {stale.format('steps')}"
        f"README.md:8: {stale.format('bare')}"
        f"README.md:11: {stale.format('noted')}"
    )
    assert main(["diagrams", "extract"], root=root) == 0
    assert capsys.readouterr().out == (
        "docs/diagrams/bold.mmd: its labels lost their HTML, which the pictures show"
        " as text\n"
        "README.md:5: the alt of the picture repeats docs/diagrams/steps.mmd again\n"
        "README.md:8: the alt of the picture repeats docs/diagrams/bare.mmd again\n"
        "README.md:11: the alt of the picture repeats docs/diagrams/noted.mmd again\n"
        "No ```mermaid block in the Markdown.\n"
    )
    assert main(["diagrams", "check"], root=root) == 0
    assert capsys.readouterr().out == ""


# What the diagram bots commit


def kept(folder: Path, files: dict[str, str], deleted: str = "") -> Path:
    """A folder as the check keeps it for the diagram bot."""
    for name, text in files.items():
        path = folder / "files" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    if deleted:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "deleted.txt").write_text(deleted, encoding="utf-8", newline="\n")
    return folder


@pytest.mark.skipif(GIT is None, reason="what changed is what git says")
def test_keep_copies_what_drawing_changed(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "README.md": "# Demo\n\n" + block(DIAGRAM),
            "docs/guide.md": "# Guide\n",
            "docs/diagrams/steps.mmd": DIAGRAM,
            "docs/images/diagrams/steps.svg": "<svg old>\n",
            "docs/images/diagrams/gone.svg": "<svg>\n",
            "src/app.py": "x = 1\n",
        },
    )
    commit(root, "Main")
    (root / "README.md").write_text("# Demo\n\nA picture\n", encoding="utf-8")
    (root / "docs/images/diagrams/steps.svg").write_text(
        "<svg new>\n", encoding="utf-8"
    )
    (root / "docs/images/diagrams/gone.svg").unlink()
    (root / "docs/diagrams/new.mmd").write_text(DIAGRAM, encoding="utf-8")
    # Anything else that changed stays out.
    (root / "src/app.py").write_text("x = 2\n", encoding="utf-8")
    folder = tmp_path / "kept"

    found = keep(root, folder)

    assert found == Changes(
        ("README.md", "docs/diagrams/new.mmd", "docs/images/diagrams/steps.svg"),
        ("docs/images/diagrams/gone.svg",),
    )
    assert sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")
        if path.is_file()
    ) == [
        "deleted.txt",
        "files/README.md",
        "files/docs/diagrams/new.mmd",
        "files/docs/images/diagrams/steps.svg",
    ]
    assert (folder / "files/README.md").read_text(encoding="utf-8") == (
        "# Demo\n\nA picture\n"
    )
    assert (folder / "deleted.txt").read_text(encoding="utf-8") == (
        "docs/images/diagrams/gone.svg\n"
    )
    assert changes(folder) == found

    commit(root, "Drawn")
    assert keep(root, tmp_path / "nothing") == Changes((), ())
    assert not (tmp_path / "nothing").exists()


@pytest.mark.parametrize(
    ("path", "allowed"),
    [
        ("docs/diagrams/steps.mmd", True),
        ("docs/diagrams/steps.de.mmd", True),
        ("docs/images/diagrams/steps.dark.svg", True),
        ("README.md", True),
        ("docs/decisions/0001-a_decision.md", True),
        (".github/ISSUE_TEMPLATE/bug.md", True),
        # Only sources in docs/diagrams/, only pictures in docs/images/diagrams/.
        ("docs/diagrams/steps.svg", False),
        ("docs/images/diagrams/steps.mmd", False),
        ("docs/images/diagrams/old/steps.svg", False),
        # Nothing else, nothing outside of the repository and nothing in .git.
        (".github/workflows/lint.yml", False),
        ("scripts/check.sh", False),
        ("../README.md", False),
        ("docs/../README.md", False),
        ("/README.md", False),
        ("docs//README.md", False),
        ("./README.md", False),
        (".git/info/README.md", False),
        ("docs/..md", False),
        # A person names a page as they like, but a source and a picture are the bot's.
        ("docs/a page.md", True),
        ("docs/Über uns/Häufige Fragen (FAQ).md", True),
        ("docs/diagrams/a source.mmd", False),
        ("docs/images/diagrams/a picture.svg", False),
        # A name that ends in a blank, starts with a dash or holds a line break or a
        # mark of a shell or of Markdown.
        ("docs/a page .md", True),
        ("docs /page.md", False),
        ("docs/-page.md", False),
        ("docs/a\npage.md", False),
        ("docs/a`page.md", False),
        ("docs/$(page).md", False),
        (".git /page.md", False),
    ],
)
def test_the_bot_writes_only_sources_pictures_and_pages(
    path: str, allowed: bool
) -> None:
    assert committable(path) == allowed


@pytest.mark.parametrize(
    ("files", "deleted", "error"),
    [
        (
            {"docs/images/diagrams/steps.svg": "#!/bin/sh\n"},
            "",
            "docs/images/diagrams/steps.svg, which is no SVG picture",
        ),
        (
            {".github/workflows/lint.yml": "<svg >\n"},
            "",
            ".github/workflows/lint.yml, which is no source, picture or page",
        ),
        ({}, "README.md\n", "would delete README.md, which is no picture"),
        (
            {},
            "docs/images/diagrams/../../../x.svg\n",
            "would delete docs/images/diagrams/../../../x.svg",
        ),
        ({}, "", "hold nothing to commit"),
    ],
)
def test_the_bot_refuses_anything_else(
    tmp_path: Path, files: dict[str, str], deleted: str, error: str
) -> None:
    folder = kept(tmp_path / "kept", files, deleted)

    with pytest.raises(ValueError, match=re.escape(error)):
        changes(folder)


def test_the_bot_refuses_a_link(tmp_path: Path) -> None:
    folder = kept(tmp_path / "kept", {"README.md": "# Demo\n"})
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret.md").write_text("A secret\n", encoding="utf-8")
    for name, target in (
        ("docs", tmp_path / "secret"),
        ("CHANGES.md", tmp_path / "secret.md"),
    ):
        try:
            (folder / "files" / name).symlink_to(target, target.is_dir())
        except OSError:
            pytest.skip("this system makes no symbolic links without privileges")
        with pytest.raises(ValueError, match=f"hold {name}, which is no source"):
            changes(folder)
        (folder / "files" / name).unlink()


def test_the_request_commits_what_the_check_kept(tmp_path: Path) -> None:
    folder = kept(
        tmp_path / "kept",
        {
            "README.md": "# Demo\n",
            "docs/diagrams/steps.mmd": DIAGRAM,
            "docs/images/diagrams/steps.svg": "<svg steps>\n",
        },
        "docs/images/diagrams/gone.svg\ndocs/images/diagrams/gone.dark.svg\n",
    )

    request = commit_request(folder, "o/r", "feature", "abc1234", "docs: x", "Body")

    assert "createCommitOnBranch" in request["query"]
    assert request["variables"] == {
        "input": {
            "branch": {"repositoryNameWithOwner": "o/r", "branchName": "feature"},
            "expectedHeadOid": "abc1234",
            "message": {"headline": "docs: x", "body": "Body"},
            "fileChanges": {
                "additions": [
                    {"path": path, "contents": base64.b64encode(text).decode()}
                    for path, text in (
                        ("README.md", b"# Demo\n"),
                        ("docs/diagrams/steps.mmd", DIAGRAM.encode()),
                        ("docs/images/diagrams/steps.svg", b"<svg steps>\n"),
                    )
                ],
                "deletions": [
                    {"path": "docs/images/diagrams/gone.dark.svg"},
                    {"path": "docs/images/diagrams/gone.svg"},
                ],
            },
        }
    }


def test_the_bot_says_which_blocks_became_pictures(tmp_path: Path) -> None:
    pictures = kept(
        tmp_path / "pictures",
        {"docs/images/diagrams/steps.svg": "<svg >\n"},
        "docs/images/diagrams/gone.svg\n",
    )
    pages = kept(
        tmp_path / "pages",
        {
            "README.md": "# Demo\n",
            "docs/diagrams/steps.mmd": DIAGRAM,
            "docs/images/diagrams/steps.svg": "<svg >\n",
        },
    )
    listed = (
        f"- `README.md`: {PAGE}\n"
        "- `docs/diagrams/steps.mmd`: the source of a diagram\n"
        "- `docs/images/diagrams/steps.svg`: drawn anew\n"
    )

    # Pictures drawn anew need no comment: the commit says it.
    assert report(pictures, "comment") == ""
    comment = report(pages, "comment")
    assert comment.startswith("The GitHub app, the stores and other renderers")
    assert f":\n\n{listed}\nChange a diagram in its source" in comment
    description = report(pictures, "pull-request")
    assert description.startswith("`main` has diagrams that not every reader sees")
    assert (
        "\n\n- `docs/images/diagrams/steps.svg`: drawn anew\n"
        "- `docs/images/diagrams/gone.svg`: deleted, its source is gone\n\n"
    ) in description
    assert description.endswith("as a picture of its source without it.\n")


@pytest.mark.skipif(GIT is None, reason="what changed is what git says")
def test_the_commands_of_the_diagram_bots(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repository(tmp_path / "repository", {"README.md": "# Demo\n"})
    commit(root, "Main")
    (root / "docs/images/diagrams").mkdir(parents=True)
    (root / "docs/images/diagrams/steps.svg").write_text("<svg >\n", encoding="utf-8")
    folder = tmp_path / "kept"

    assert main(["diagrams", "keep", str(folder)], root=root) == 0
    assert capsys.readouterr().out == "- `docs/images/diagrams/steps.svg`: drawn anew\n"

    arguments = ["diagrams", "commit", str(folder), "--branch", "b", "--head", "c0ffee"]
    assert main([*arguments, "--headline", "docs: x"], root=root) == 2
    assert capsys.readouterr().err == "blueprint.py: diagrams commit needs --repo\n"
    assert main(["--repo", "o/r", *arguments, "--headline", "docs: x"]) == 0
    request = json.loads(capsys.readouterr().out)
    assert request["variables"]["input"]["expectedHeadOid"] == "c0ffee"
    assert request["variables"]["input"]["message"] == {
        "headline": "docs: x",
        "body": "",
    }

    assert main(["diagrams", "report", str(folder)]) == 0
    assert capsys.readouterr().out == ""
    assert main(["diagrams", "report", str(folder), "--for", "pull-request"]) == 0
    assert "- `docs/images/diagrams/steps.svg`: drawn anew\n" in capsys.readouterr().out

    # What the check kept is checked before anything is committed.
    (folder / "files/docs/images/diagrams/steps.svg").write_text(
        "<x>", encoding="utf-8"
    )
    assert main(["--repo", "o/r", *arguments, "--headline", "docs: x"]) == 2
    assert capsys.readouterr().err.startswith("blueprint.py: The diagrams of the check")


# The script


# Docker, which draws each source of the input as two pictures that name it, and
# records how it was started; with FAIL, it fails like a source that doesn't parse,
# and STYLE stands for a new version of mermaid-cli, which draws them otherwise.
DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$CALLS"
if [[ -n "${FAIL:-}" ]]; then
  echo "Error: Parse error on line 2" >&2
  exit 1
fi
input="$(mktemp -d)"
output="$(mktemp -d)"
tar -xf - -C "$input"
[[ -f "$input/draw.mjs" ]] || exit 3
for file in "$input"/*.mmd; do
  name="$(basename "$file" .mmd)"
  echo "<svg $name${STYLE:-}>" > "$output/$name.svg"
  echo "<svg $name dark${STYLE:-}>" > "$output/$name.dark.svg"
done
tar -cf - -C "$output" .
rm -rf "$input" "$output"
"""


# python3, which runs the Python of the tests.
PYTHON3 = '#!/usr/bin/env bash\nexec "$PYTHON" "$@"\n'
# python3 as the alias of the Microsoft Store on Windows: it runs no Python, prints a
# hint in the code page of Windows, which isn't UTF-8, and exits with 9009.
STORE_ALIAS = "#!/usr/bin/env bash\nprintf '\\xfc\\n' >&2\nexit 9009\n"


# What the script needs besides the commands that a test takes away.
NEEDED = ("git", "tar", "sed", "grep", "awk", "mktemp", "cp", "basename")


def without(*commands: str) -> str:
    """The PATH without the folders that hold these commands; a test skips where they
    share a folder with what the script needs, such as /usr/bin on Linux."""
    path = []
    for entry in os.environ.get("PATH", os.defpath).split(os.pathsep):
        if any(shutil.which(command, path=entry) for command in commands):
            if any(shutil.which(command, path=entry) for command in NEEDED):
                pytest.skip(
                    f"{entry} holds {', '.join(commands)} and what the script needs"
                )
            continue
        path.append(entry)
    return os.pathsep.join(path)


def script(
    root: Path,
    tmp_path: Path,
    *arguments: str,
    docker: bool = True,
    python: bool = True,
    fail: bool = False,
    variables: dict[str, str] | None = None,
    stubs: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """scripts/diagrams.sh of the blueprint in this repository, with the stubs of
    Docker and Python 3, or without them, these stubs besides, and these
    variables."""
    (root / "scripts").mkdir(exist_ok=True)
    shutil.copy(ROOT / "scripts/diagrams.sh", root / "scripts/diagrams.sh")
    folder = tmp_path / "stubs"
    folder.mkdir(exist_ok=True)
    for name, text, wanted in (
        ("docker", DOCKER, docker),
        ("python3", PYTHON3, python),
        *((name, text, True) for name, text in (stubs or {}).items()),
    ):
        stub = folder / name
        stub.unlink(missing_ok=True)
        if wanted:
            stub.write_text(text, encoding="utf-8", newline="\n")
            stub.chmod(0o755)
    environment = {key: value for key, value in os.environ.items() if key != "FAIL"}
    # The py launcher of Windows as well, which the script tries after python.
    hidden = ([] if docker else ["docker"]) + (
        [] if python else ["python3", "python", "py"]
    )
    environment.update(
        PATH=without(*hidden),
        STUBS=folder.as_posix(),
        CALLS=(tmp_path / "calls").as_posix(),
        PYTHON=Path(sys.executable).as_posix(),
        PYTHONIOENCODING="utf-8",
    )
    if fail:
        environment["FAIL"] = "1"
    environment.update(variables or {})
    return subprocess.run(
        in_bash("scripts/diagrams.sh", *arguments),
        cwd=root,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        # What a command prints in another encoding, so that a test shows its assertion.
        errors="replace",
        check=False,
    )


def drawn(root: Path) -> dict[str, str]:
    folder = root / "docs/images/diagrams"
    return {
        path.name: path.read_text(encoding="utf-8") for path in sorted(folder.glob("*"))
    }


needs_bash = pytest.mark.skipif(
    BASH is None or GIT is None, reason="the script runs in bash, Git Bash on Windows"
)
# In the copy of the mutation tests, the tool that a test copies into a repository
# is the code with the mutants, which the variables of mutmut switch in the process
# that the test starts, outside of the copy, where mutmut finds no configuration.
runs_a_copy_of_the_tool = pytest.mark.mutation_unsafe


@needs_bash
def test_the_check_passes_without_diagrams(tmp_path: Path) -> None:
    root = repository(tmp_path / "repository", {"README.md": "# Demo\n"})

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "No diagrams here.\n"


@needs_bash
def test_a_block_is_a_warning_until_the_first_source(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            ".gitignore": "ignored.md\n",
            "ignored.md": block(DIAGRAM),
            "README.md": "# Demo\n\n" + block(DIAGRAM),
            "docs/list.md": "1. A step\n\n" + block(DIAGRAM, indent="   ", fence="~~~"),
        },
    )

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        "README.md:3: a ```mermaid block, which the GitHub app shows as code\n"
        "docs/list.md:3: a ```mermaid block, which the GitHub app shows as code\n"
        "A warning for now: bash scripts/diagrams.sh --extract turns each into a picture"
        " of a source in docs/diagrams/.\n"
    )


@needs_bash
def test_the_check_fails_on_what_doesnt_match(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "README.md": "# Demo\n\n"
            + block(DIAGRAM)
            + picture("shown", Path("README.md"), "Shown")
            + '<img src="docs/images/diagrams/gone.svg" alt="">\n',
            "docs/diagrams/shown.mmd": DIAGRAM,
            "docs/diagrams/half.mmd": 'flowchart TB\n    a["<b>bold</b>"]\n    b[<code>x</code>]\n',
            "docs/images/diagrams/shown.svg": "<svg>\n",
            "docs/images/diagrams/shown.dark.svg": "<svg>\n",
            "docs/images/diagrams/half.svg": "<svg>\n",
            "docs/images/diagrams/orphan.dark.svg": "<svg>\n",
        },
    )

    result = script(root, tmp_path, "--check")

    assert result.returncode == 1
    assert result.stdout == (
        "README.md:3: a ```mermaid block, which the GitHub app shows as code\n"
        "README.md:14: shows docs/images/diagrams/gone.svg, which doesn't exist\n"
        "docs/diagrams/half.mmd: its picture docs/images/diagrams/half.dark.svg is missing\n"
        "docs/diagrams/half.mmd:2: HTML, which the picture shows as text; only <br> breaks"
        ' a line, and **bold** and *italic* need a label in "`…`"\n'
        "docs/diagrams/half.mmd:3: HTML, which the picture shows as text; only <br> breaks"
        ' a line, and **bold** and *italic* need a label in "`…`"\n'
        "docs/images/diagrams/orphan.dark.svg: its source docs/diagrams/orphan.mmd is missing\n"
        "1 diagram(s) in a ```mermaid block; bash scripts/diagrams.sh --extract turns each"
        " into a picture of a source in docs/diagrams/.\n"
        "bash scripts/diagrams.sh --extract fixes what it can, with Docker: it takes the"
        " blocks out, writes the alt of each picture and draws the pictures anew.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_the_check_finds_the_blocks_that_extract_takes_out(tmp_path: Path) -> None:
    # Examples in blocks of code and in comments stay; a block in a note is a diagram.
    page = EXAMPLES.replace(
        "~~~\n" + picture("example", Path("README.md"), "An example") + "~~~\n", ""
    )
    root = repository(tmp_path / "repository", {"docs/guide.md": page})

    result = script(root, tmp_path, "--check")

    line = page.splitlines().index("> ```mermaid") + 1
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        f"docs/guide.md:{line}: a ```mermaid block, which the GitHub app shows as code\n"
        "A warning for now: bash scripts/diagrams.sh --extract turns each into a picture"
        " of a source in docs/diagrams/.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_the_check_compares_the_alt_of_each_picture_with_its_source(
    tmp_path: Path,
) -> None:
    root = with_tools(
        repository(
            tmp_path / "repository",
            {**MAIN, "README.md": picture("steps", Path("README.md"), "Old")},
        )
    )

    result = script(root, tmp_path, "--check")

    assert result.returncode == 1
    assert result.stdout == (
        "README.md:3: the alt of the picture of docs/diagrams/steps.mmd isn't its"
        " accTitle and accDescr; bash scripts/diagrams.sh --extract writes them into"
        " it\n"
        "bash scripts/diagrams.sh --extract fixes what it can, with Docker: it takes the"
        " blocks out, writes the alt of each picture and draws the pictures anew.\n"
    )

    # A tool that fails says so, and the check fails with it.
    (root / ".github/blueprint.py").write_text(
        "raise SystemExit(2)\n", encoding="utf-8"
    )
    result = script(root, tmp_path, "--check")
    assert result.returncode == 1
    assert result.stdout.startswith(
        ".github/blueprint.py diagrams check failed; the error above says why.\n"
    )

    # Without blueprint.py, the CI compares them.
    (root / ".github/blueprint.py").unlink()
    result = script(root, tmp_path, "--check")
    assert result.returncode == 0, result.stdout + result.stderr


@runs_a_copy_of_the_tool
@needs_bash
def test_the_script_takes_out_checks_and_draws_the_diagrams(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "README.md": "# Demo\n\n" + block(DIAGRAM),
            "docs/images/diagrams/old.svg": "<svg>\n",
        },
    )
    # As in a repository made from the blueprint, the tool is in .github/.
    (root / ".github").mkdir()
    shutil.copy(ROOT / "blueprint.py", root / ".github/blueprint.py")
    shutil.copytree(
        ROOT / "blueprint",
        root / ".github/blueprint",
        ignore=shutil.ignore_patterns("__pycache__", "*.meta", "*.spans"),
    )

    result = script(root, tmp_path, "--extract")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        "README.md: docs/diagrams/how-a-change-ships.mmd\n"
        "1 diagram(s) became pictures of their sources in docs/diagrams/.\n"
        "Drew the 1 diagram(s) of docs/diagrams/ into docs/images/diagrams/.\n"
    )
    assert drawn(root) == {
        "how-a-change-ships.dark.svg": "<svg how-a-change-ships dark>\n",
        "how-a-change-ships.svg": "<svg how-a-change-ships>\n",
    }
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    # Without network, with the image that Renovate keeps current.
    assert calls[:4] == ["run", "--rm", "--interactive", "--network"]
    assert calls[4] == "none"
    assert any(
        call.startswith("minlag/mermaid-cli:") and "@sha256:" in call for call in calls
    )

    check = script(root, tmp_path, "--check")
    assert check.returncode == 0, check.stdout
    assert (
        check.stdout == "Each of the 1 diagram(s) in docs/diagrams/ has its pictures.\n"
    )

    # Without sources, the pictures go too.
    shutil.rmtree(root / "docs/diagrams")
    result = script(root, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "No diagrams in docs/diagrams/.\n"
    assert drawn(root) == {}


@needs_bash
def test_the_pictures_stay_when_drawing_fails(tmp_path: Path) -> None:
    root = repository(
        tmp_path / "repository",
        {
            "docs/diagrams/steps.mmd": DIAGRAM,
            "docs/images/diagrams/steps.svg": "<svg old>\n",
        },
    )

    failed = script(root, tmp_path, fail=True)
    missing = script(root, tmp_path, docker=False)

    assert failed.returncode == 1
    assert failed.stderr == (
        "Error: Parse error on line 2\nDrawing the diagrams failed; the log above says why.\n"
    )
    assert missing.returncode == 1
    assert missing.stderr.startswith("Drawing the diagrams needs Docker")
    assert drawn(root) == {"steps.svg": "<svg old>\n"}


CARD = (
    '<rect x="-16" y="-16" width="132" height="82" rx="12"'
    ' style="fill:#ffffff;stroke:none"/>'
)
NAMED = '<title id="t">Steps</title><desc id="d">One and two.</desc>'
STYLED = "<style>#diagram{font-size:16px;}</style>"
ACTOR = '<g><rect class="actor"/></g>'


@pytest.mark.skipif(shutil.which("node") is None, reason="the script draws in Node")
@pytest.mark.parametrize(
    ("before", "after"),
    [
        # A flowchart, as every kind of diagram but one, draws after its styles.
        (NAMED + STYLED, "<g><rect/></g>"),
        (STYLED, "<g><rect/></g>"),
        # A sequence diagram draws its participants before them.
        (NAMED, ACTOR + STYLED + "<g><text>Hello</text></g>"),
        ("", ACTOR + STYLED + "<g><text>Hello</text></g>"),
    ],
    ids=[
        "a flowchart",
        "a flowchart without a title",
        "a sequence diagram",
        "a sequence diagram without a title",
    ],
)
def test_the_card_of_a_picture_covers_nothing_of_it(before: str, after: str) -> None:
    # An SVG paints its elements in their order: the card comes before the first one
    # that Mermaid draws, and after the styles where they come first, so that the
    # pictures of flowcharts stay as they are.
    text = (ROOT / "scripts/diagrams.sh").read_text(encoding="utf-8")
    functions = text[text.index("const PADDING = ") : text.index("const browser = ")]
    drawn = f'<svg width="100%" viewBox="0 0 100 50">{before}{after}</svg>'

    result = subprocess.run(
        ["node", "--input-type=module", "-"],
        input=f'{functions}process.stdout.write(onCard({json.dumps(drawn)}, "#ffffff"));',
        capture_output=True,
        encoding="utf-8",
        check=True,
    )

    assert result.stdout == (
        '<svg width="132" height="82" viewBox="-16 -16 132 82">'
        f"{before}{CARD}{after}</svg>\n"
    )


def minimal_python(tmp_path: Path) -> dict[str, str]:
    """The variables under which every Python is one without its standard library, as
    python3-minimal of Debian is, the only Python of the dev container of PHP until its
    setup.sh has run: it passes the version, and import shutil fails (issue 1109)."""
    folder = tmp_path / "minimal"
    folder.mkdir()
    (folder / "shutil.py").write_text(
        "raise ModuleNotFoundError(\"No module named 'shutil'\", name='shutil')\n",
        encoding="utf-8",
    )
    return {"PYTHONPATH": folder.as_posix()}


@runs_a_copy_of_the_tool
@needs_bash
def test_the_check_takes_no_python_without_its_standard_library(
    tmp_path: Path,
) -> None:
    readme = picture("steps", Path("README.md"), alt_text(DIAGRAM))
    root = with_tools(
        repository(tmp_path / "repository", {**MAIN, "README.md": readme})
    )
    minimal = minimal_python(tmp_path)

    complete = script(root, tmp_path, "--check")
    result = script(root, tmp_path, "--check", variables=minimal)

    assert complete.returncode == 0, complete.stdout + complete.stderr
    assert complete.stdout == FINE
    # Without a Python that blueprint.py runs on, the CI compares the alt of each
    # picture with its source, as it does where no Python is installed at all.
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == FINE
    assert result.stderr == ""
    (root / "README.md").write_text(
        picture("steps", Path("README.md"), "Old"), encoding="utf-8", newline="\n"
    )
    assert script(root, tmp_path, "--check").returncode == 1
    left_out = script(root, tmp_path, "--check", variables=minimal)
    assert left_out.returncode == 0, left_out.stdout + left_out.stderr
    assert left_out.stdout == FINE


@needs_bash
def test_taking_the_diagrams_out_needs_python(tmp_path: Path) -> None:
    root = repository(tmp_path / "repository", {"README.md": block(DIAGRAM)})

    result = script(root, tmp_path, "--extract", python=False)

    assert result.returncode == 1
    assert result.stderr == (
        "Taking the diagrams out of the Markdown needs Python 3.12 or newer.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_taking_the_diagrams_out_skips_a_python3_that_runs_no_python(
    tmp_path: Path,
) -> None:
    # On Windows, python3 may be the alias of the Microsoft Store, which runs no
    # Python: the script takes the next command that does, here python.
    root = with_tools(
        repository(
            tmp_path / "repository", {"README.md": "# Demo\n\n" + block(DIAGRAM)}
        )
    )

    result = script(
        root,
        tmp_path,
        "--extract",
        stubs={"python3": STORE_ALIAS, "python": PYTHON3},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith(
        "README.md: docs/diagrams/how-a-change-ships.mmd\n"
        "1 diagram(s) became pictures of their sources in docs/diagrams/.\n"
    )
    assert (root / "docs/diagrams/how-a-change-ships.mmd").is_file()
    assert drawn(root) == {
        "how-a-change-ships.dark.svg": "<svg how-a-change-ships dark>\n",
        "how-a-change-ships.svg": "<svg how-a-change-ships>\n",
    }


@needs_bash
@pytest.mark.parametrize(("arguments", "code"), [(["--help"], 0), (["--draw"], 2)])
def test_the_script_says_how_to_use_it(
    tmp_path: Path, arguments: list[str], code: int
) -> None:
    root = repository(tmp_path / "repository", {})

    result = script(root, tmp_path, *arguments)

    assert result.returncode == code
    usage = result.stdout + result.stderr
    assert usage.startswith("bash scripts/diagrams.sh            draw the picture")
    assert "bash scripts/diagrams.sh --extract" in usage
    assert "bash scripts/diagrams.sh --check" in usage


# The check diagrams of Lint, the diagram bot of After the checks and that of main


def run_step(
    step: tuple[str, str, str],
    cwd: Path,
    tmp_path: Path,
    stubs: dict[str, str],
    answers: Sequence[Answer] = (),
    /,
    **variables: str,
) -> StepResult:
    """A step of a workflow, by the workflow, the job and the name of the step, as
    tests/workflow_steps.py runs it: in the checkout cwd, with the folders of the
    runner in tmp_path, these stubs first on the PATH, python3 the Python of the
    tests, and the fake gh answering with answers. A stub writes its calls into
    tmp_path/calls."""
    workflow, job, name = step
    return workflow_steps.run_step(
        tmp_path,
        workflow,
        job,
        name,
        answers=answers,
        env={
            "CALLS": (tmp_path / "calls").as_posix(),
            "PYTHON": Path(sys.executable).as_posix(),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            **variables,
        },
        stubs={"python3": PYTHON3, **stubs},
        workspace=cwd,
    )


def git_in(root: Path, *arguments: str) -> str:
    assert GIT
    return subprocess.run(
        [GIT, "-c", "user.name=T", "-c", "user.email=t@example.com", *arguments],
        cwd=root,
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout.strip()


def commit(root: Path, message: str) -> None:
    git_in(root, "add", "--all")
    git_in(root, "commit", "--quiet", "--allow-empty", "-m", message)


def with_tools(root: Path) -> Path:
    """A repository as the blueprint makes one: scripts/diagrams.sh, and blueprint.py
    in .github/."""
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "scripts/diagrams.sh", root / "scripts/diagrams.sh")
    (root / ".github").mkdir(exist_ok=True)
    shutil.copy(ROOT / "blueprint.py", root / ".github/blueprint.py")
    shutil.copytree(
        ROOT / "blueprint",
        root / ".github/blueprint",
        ignore=shutil.ignore_patterns("__pycache__"),
        dirs_exist_ok=True,
    )
    return root


def pull_request(
    root: Path, change: dict[str, str], main: dict[str, str] | None = None
) -> str:
    """The merge of a pull request with these changes into main, as the check checks
    it out: main and the head of the pull request are its parents. main may change
    meanwhile. Returns the head."""
    git_in(root, "branch", "-M", "main")
    git_in(root, "switch", "--quiet", "-c", "feature")
    for name, text in change.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    commit(root, "The change")
    head = git_in(root, "rev-parse", "HEAD")
    git_in(root, "switch", "--quiet", "main")
    for name, text in (main or {}).items():
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    commit(root, "Main moved on")
    git_in(root, "merge", "--quiet", "--no-ff", "--no-edit", "feature")
    return head


# The warning of a source that a branch changed without its pictures


SHOWN = {
    "README.md": "# Demo\n\n" + picture("steps", Path("README.md"), "Steps"),
    "docs/diagrams/steps.mmd": DIAGRAM,
    "docs/images/diagrams/steps.svg": "<svg steps>\n",
    "docs/images/diagrams/steps.dark.svg": "<svg steps dark>\n",
}
FINE = "Each of the 1 diagram(s) in docs/diagrams/ has its pictures.\n"
ALONE = (
    "docs/diagrams/steps.mmd: changed on this branch, but its pictures in"
    " docs/images/diagrams/ are not\n"
)
WITH_DOCKER = (
    "A warning: bash scripts/diagrams.sh draws the pictures of the 1 source(s) anew;"
    " commit those that change before the push, or the check diagrams fails once and"
    " needs another round of checks. A change that keeps the drawing, such as a %%"
    " comment, changes no picture, and the check passes.\n"
)
WITHOUT_DOCKER = (
    "A warning: without Docker, push as it is; the check diagrams draws the pictures and"
    " fails once if they change, and the diagram bot commits them on a branch of this"
    " repository, or a pull request from a fork takes them from the artifact diagrams of"
    " the check.\n"
)


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")


def branch_from(root: Path, files: dict[str, str], default: str = "main") -> Path:
    """A clone whose default branch on origin has these files, on a branch of its own."""
    repository(root, files)
    commit(root, "Main")
    git_in(root, "branch", "-M", "main")
    git_in(root, "update-ref", f"refs/remotes/origin/{default}", "HEAD")
    if default != "main":
        git_in(
            root,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            f"refs/remotes/origin/{default}",
        )
    git_in(root, "switch", "--quiet", "-c", "feature")
    return root


@needs_bash
@pytest.mark.parametrize("committed", [True, False])
def test_the_check_warns_of_a_source_changed_without_its_pictures(
    tmp_path: Path, committed: bool
) -> None:
    root = branch_from(tmp_path / "repository", SHOWN)
    write(root, {"docs/diagrams/steps.mmd": MERGES})
    if committed:
        commit(root, "The change")

    result = script(root, tmp_path, "--check")

    # Only a warning, which names the source and says to draw it before the push.
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ALONE + WITH_DOCKER + FINE


@needs_bash
def test_without_docker_the_warning_leaves_the_pictures_to_the_bots(
    tmp_path: Path,
) -> None:
    root = branch_from(tmp_path / "repository", SHOWN)
    write(root, {"docs/diagrams/steps.mmd": MERGES})
    commit(root, "The change")

    result = script(root, tmp_path, "--check", docker=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ALONE + WITHOUT_DOCKER + FINE


@needs_bash
def test_a_source_with_one_picture_drawn_anew_is_still_named(tmp_path: Path) -> None:
    root = branch_from(tmp_path / "repository", SHOWN)
    write(
        root,
        {
            "docs/diagrams/steps.mmd": MERGES,
            "docs/images/diagrams/steps.svg": "<svg steps merges>\n",
        },
    )

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ALONE + WITH_DOCKER + FINE


@needs_bash
@pytest.mark.parametrize("committed", [True, False])
def test_a_source_changed_with_its_pictures_gets_no_warning(
    tmp_path: Path, committed: bool
) -> None:
    root = branch_from(
        tmp_path / "repository",
        {"README.md": SHOWN["README.md"], "docs/diagrams/steps.mmd": DIAGRAM},
    )
    # New pictures, untracked until the commit, count as changed too.
    write(
        root,
        {
            "docs/diagrams/steps.mmd": MERGES,
            "docs/images/diagrams/steps.svg": "<svg steps>\n",
            "docs/images/diagrams/steps.dark.svg": "<svg steps dark>\n",
        },
    )
    if committed:
        commit(root, "The change")

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == FINE


@needs_bash
def test_a_source_that_no_page_shows_gets_no_warning(tmp_path: Path) -> None:
    # A source of the project's own way to draw it, which the script leaves alone.
    root = branch_from(
        tmp_path / "repository", {**SHOWN, "docs/diagrams/other.mmd": DIAGRAM}
    )
    write(root, {"docs/diagrams/other.mmd": MERGES})
    commit(root, "The change")

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == (
        "Each of the 1 diagram(s) in docs/diagrams/ that a page shows has its pictures;"
        " no page shows the other 1 source(s), which are left as they are.\n"
    )


@needs_bash
def test_the_default_branch_is_the_one_that_origin_names(tmp_path: Path) -> None:
    root = branch_from(tmp_path / "repository", SHOWN, default="trunk")
    write(root, {"docs/diagrams/steps.mmd": MERGES})
    commit(root, "The change")

    result = script(root, tmp_path, "--check")

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ALONE + WITH_DOCKER + FINE


@needs_bash
def test_the_check_says_nothing_without_a_base(tmp_path: Path) -> None:
    # Without the default branch, as in a repository of its own.
    alone = repository(tmp_path / "alone", SHOWN)
    commit(alone, "Main")
    write(alone, {"docs/diagrams/steps.mmd": MERGES})
    # In a shallow clone, whose history may end before the merge base.
    origin = branch_from(tmp_path / "origin", SHOWN)
    git_in(origin, "switch", "--quiet", "main")
    shallow = tmp_path / "shallow"
    git_in(tmp_path, "clone", "--quiet", "--depth", "1", origin.as_uri(), str(shallow))
    write(shallow, {"docs/diagrams/steps.mmd": MERGES})
    commit(shallow, "The change")
    # A branch without a history in common with the default branch.
    unrelated = branch_from(tmp_path / "unrelated", SHOWN)
    git_in(unrelated, "switch", "--quiet", "--orphan", "other")
    write(unrelated, {**SHOWN, "docs/diagrams/steps.mmd": MERGES})
    commit(unrelated, "Other")

    for root in (alone, shallow, unrelated):
        result = script(root, tmp_path, "--check")

        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == FINE, root


DRAW = (
    "lint.yml",
    "diagrams",
    "Draw the diagrams and compare them with the committed pictures",
)
MERGES = DIAGRAM.replace("ships", "merges")
MAIN = {
    "README.md": "# Demo\n",
    "docs/diagrams/steps.mmd": DIAGRAM,
    "docs/images/diagrams/steps.svg": "<svg steps>\n",
    "docs/images/diagrams/steps.dark.svg": "<svg steps dark>\n",
}


def files_of(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


@runs_a_copy_of_the_tool
@needs_bash
def test_the_check_keeps_what_differs_for_the_bot(tmp_path: Path) -> None:
    root = with_tools(
        repository(
            tmp_path / "repository",
            {
                **MAIN,
                "README.md": "# Demo\n\n" + block(MERGES),
                "docs/images/diagrams/steps.svg": "<svg old>\n",
                "docs/images/diagrams/gone.svg": "<svg>\n",
            },
        )
    )
    commit(root, "Files")

    result = run_step(
        DRAW,
        root,
        tmp_path,
        {"docker": DOCKER},
        (),
        EVENT="workflow_dispatch",
        APP="",
        FORK="false",
        HEAD_REPOSITORY="",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"stale": "true", "fix": ARTIFACT}
    name = "how-a-change-merges"
    assert files_of(tmp_path / "runner/diagrams") == {
        "deleted.txt": "docs/images/diagrams/gone.svg\n",
        "files/README.md": "# Demo\n\n"
        + picture(name, Path("README.md"), alt_text(MERGES)),
        f"files/docs/diagrams/{name}.mmd": MERGES,
        f"files/docs/images/diagrams/{name}.svg": f"<svg {name}>\n",
        f"files/docs/images/diagrams/{name}.dark.svg": f"<svg {name} dark>\n",
        "files/docs/images/diagrams/steps.svg": "<svg steps>\n",
    }
    assert result.summary.startswith(
        "### Diagrams\nThe GitHub app shows a `mermaid` block"
    )
    assert f"- `README.md`: {PAGE}\n" in result.summary
    assert (
        "- `docs/images/diagrams/gone.svg`: deleted, its source is gone\n"
        in result.summary
    )
    assert result.summary.endswith(
        f"Run it with Docker and commit what it changes. {ARTIFACT}\n"
    )


ARTIFACT = "The artifact `diagrams` of this run holds the files."
# The bot runs once a runner is free, which can be long after the check when Actions
# has a queue, so the check promises no time (#913).
BOT = (
    "The diagram bot commits it onto this branch once a runner of the workflow After"
    " the checks is free, and says on this pull request when it can't; the artifact"
    " `diagrams` of this run holds the files as well."
)
DIFFER = ("lint.yml", "diagrams", "Report the diagrams that differ")
# A pull request from a branch of this repository, which has the release app.
SAME_REPOSITORY = {
    "EVENT": "pull_request",
    "APP": "Iv23li",
    "FORK": "false",
    "HEAD_REPOSITORY": "o/r",
}
# A pull request from a fork, onto whose branch no bot commits.
FORK = {
    "EVENT": "pull_request",
    "APP": "",
    "FORK": "false",
    "HEAD_REPOSITORY": "fork/r",
}


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize(
    ("head", "app", "fork", "fix"),
    [
        ("o/r", "Iv23li", "false", BOT),
        (
            "o/r",
            "",
            "false",
            "No bot commits it here, because this repository has no release app (the"
            " variable RELEASE_AUTOMATION_CLIENT_ID); the artifact `diagrams` of this"
            " run holds the files.",
        ),
        ("someone/r", "Iv23li", "false", ARTIFACT),
        # A repository that is a fork itself: After the checks leaves out the bot.
        ("o/r", "Iv23li", "true", ARTIFACT),
    ],
)
def test_the_check_promises_the_bot_only_where_it_commits(
    tmp_path: Path, head: str, app: str, fork: str, fix: str
) -> None:
    root = with_tools(repository(tmp_path / "repository", MAIN))
    commit(root, "Main")
    pull_request(root, {"README.md": "# Demo\n\n" + block(MERGES)})

    result = run_step(
        DRAW,
        root,
        tmp_path,
        {"docker": DOCKER},
        (),
        EVENT="pull_request",
        APP=app,
        FORK=fork,
        HEAD_REPOSITORY=head,
    )
    reported = run_step(DIFFER, root, tmp_path, {}, (), FIX=fix)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"stale": "true", "fix": fix}
    assert result.summary.endswith(
        f"Run it with Docker and commit what it changes. {fix}\n"
    )
    assert reported.returncode == 1
    assert f"with Docker. {fix} The summary of this run" in reported.stdout


@runs_a_copy_of_the_tool
@needs_bash
def test_the_alt_of_a_page_follows_its_source(tmp_path: Path) -> None:
    # A pull request that tells a diagram in other words: its picture says them too.
    readme = picture("steps", Path("README.md"), alt_text(DIAGRAM))
    root = with_tools(
        repository(tmp_path / "repository", {**MAIN, "README.md": readme})
    )
    commit(root, "Main")
    pull_request(root, {"docs/diagrams/steps.mmd": RETOLD})

    result = run_step(DRAW, root, tmp_path, {"docker": DOCKER}, (), **FORK)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs["stale"] == "true"
    assert files_of(tmp_path / "runner/diagrams") == {
        "files/README.md": readme.replace(alt_text(DIAGRAM), alt_text(RETOLD))
    }


@runs_a_copy_of_the_tool
@needs_bash
def test_a_changed_picture_is_checked_too(tmp_path: Path) -> None:
    # A pull request that changes only the alt of a picture by hand.
    readme = picture("steps", Path("README.md"), alt_text(DIAGRAM))
    root = with_tools(
        repository(tmp_path / "repository", {**MAIN, "README.md": readme})
    )
    commit(root, "Main")
    pull_request(root, {"README.md": readme.replace(alt_text(DIAGRAM), "Steps")})

    result = run_step(DRAW, root, tmp_path, {"docker": DOCKER}, (), **FORK)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs["stale"] == "true"
    assert files_of(tmp_path / "runner/diagrams") == {"files/README.md": readme}


@needs_bash
@pytest.mark.parametrize(
    ("change", "changed"),
    [
        # Text alone, and a block that only a page in the change mentions.
        ({"README.md": "# Demo\n\nA `mermaid` block is code.\n"}, False),
        ({"src/app.py": "FENCE = '```mermaid'\n"}, False),
        # A block, also in a quote, a picture that a page shows, a source, a picture and
        # the script.
        ({"docs/guide.md": "# Guide\n\n" + block(MERGES)}, True),
        ({"docs/guide.md": "# Guide\n\n" + QUOTED}, True),
        ({"README.md": picture("steps", Path("README.md"), "Steps")}, True),
        ({"docs/diagrams/steps.mmd": DIAGRAM + "\n"}, True),
        ({"docs/images/diagrams/steps.svg": "<svg other>\n"}, True),
        ({"scripts/diagrams.sh": "# Updated\n"}, True),
    ],
)
def test_the_diagrams_take_a_runner_only_for_a_pull_request_that_changes_one(
    tmp_path: Path, change: dict[str, str], changed: bool
) -> None:
    root = repository(tmp_path / "repository", {**MAIN, "scripts/diagrams.sh": "#\n"})
    commit(root, "Main")
    # What main changed meanwhile is none of the pull request.
    pull_request(root, change, main={"docs/images/diagrams/steps.dark.svg": "<svg >\n"})

    result = run_step(
        ("lint.yml", "lint", "Find whether the pull request changes a diagram"),
        root,
        tmp_path,
        {},
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"changed": str(changed).lower()}
    assert result.summary == (
        "" if changed else "The pull request changes no diagram.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_the_check_passes_when_every_diagram_is_a_picture(tmp_path: Path) -> None:
    root = with_tools(repository(tmp_path / "repository", MAIN))
    commit(root, "Main")
    pull_request(root, {"docs/diagrams/steps.mmd": DIAGRAM + "\n"})

    result = run_step(DRAW, root, tmp_path, {"docker": DOCKER}, (), **FORK)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {}
    assert result.summary == "Every diagram is a picture of its source, as drawn.\n"
    assert (tmp_path / "calls").exists()


@runs_a_copy_of_the_tool
@needs_bash
def test_a_block_waits_for_main_until_the_first_source(tmp_path: Path) -> None:
    # Right after the update of the blueprint, before the Diagrams workflow of main
    # moved the blocks, a pull request with a block passes.
    root = with_tools(repository(tmp_path / "repository", {"README.md": "# Demo\n"}))
    commit(root, "Main")
    pull_request(root, {"README.md": "# Demo\n\n" + block(DIAGRAM)})

    result = run_step(DRAW, root, tmp_path, {"docker": DOCKER}, (), **FORK)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {}
    assert result.summary.startswith("No page of this repository shows a picture")
    assert result.summary.endswith("turns the blocks into pictures after the merge.\n")
    assert (root / "README.md").read_text(encoding="utf-8").endswith(block(DIAGRAM))
    assert not (tmp_path / "calls").exists()


@runs_a_copy_of_the_tool
@needs_bash
def test_the_update_leaves_sources_that_a_project_draws_itself(tmp_path: Path) -> None:
    # A repository that kept Mermaid sources in docs/diagrams/ before, drawn by a
    # script of its own into other pictures: the update of the blueprint, which
    # changes scripts/diagrams.sh, passes without pictures that no page shows.
    root = with_tools(
        repository(
            tmp_path / "repository",
            {
                "README.md": "# Demo\n\n![Steps](docs/images/en/steps-light.png)\n",
                "docs/diagrams/steps.en.mmd": 'flowchart TB\n    a["<b>A</b>"] --> b\n',
                "docs/diagrams/light.json": "{}\n",
            },
        )
    )
    commit(root, "Main")
    script_text = (root / "scripts/diagrams.sh").read_text(encoding="utf-8")
    pull_request(root, {"scripts/diagrams.sh": script_text + "# Updated\n"})

    result = run_step(DRAW, root, tmp_path, {"docker": DOCKER}, (), **FORK)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {}
    assert result.summary.startswith("No page of this repository shows a picture")
    assert not (tmp_path / "calls").exists()
    check = script(root, tmp_path, "--check")
    assert check.returncode == 0, check.stdout + check.stderr
    assert check.stdout == (
        "No page shows a picture of docs/images/diagrams/ yet, so the sources in"
        " docs/diagrams/ are left as they are.\n"
    )
    extracted = script(root, tmp_path, "--extract")
    assert extracted.returncode == 0, extracted.stdout + extracted.stderr
    assert extracted.stdout.endswith(
        "No page shows a picture of docs/images/diagrams/ yet, so there is nothing to"
        " draw.\n"
    )
    assert not (root / "docs/images/diagrams").exists()
    assert script(root, tmp_path, "--adopted").returncode == 1

    # Once a page shows a diagram of the blueprint, that diagram needs its pictures,
    # while the sources of the project's own stay as they are.
    (root / "docs/guide.md").write_text(
        "# Guide\n\n" + block(DIAGRAM), encoding="utf-8"
    )
    extracted = script(root, tmp_path, "--extract")
    assert extracted.returncode == 0, extracted.stdout + extracted.stderr
    assert extracted.stdout == (
        "docs/guide.md: docs/diagrams/how-a-change-ships.mmd\n"
        "1 diagram(s) became pictures of their sources in docs/diagrams/.\n"
        "Drew the 1 diagram(s) of docs/diagrams/ into docs/images/diagrams/.\n"
    )
    assert drawn(root) == {
        "how-a-change-ships.dark.svg": "<svg how-a-change-ships dark>\n",
        "how-a-change-ships.svg": "<svg how-a-change-ships>\n",
    }
    assert (root / "docs/diagrams/steps.en.mmd").read_text(encoding="utf-8") == (
        'flowchart TB\n    a["<b>A</b>"] --> b\n'
    )
    assert script(root, tmp_path, "--adopted").returncode == 0
    check = script(root, tmp_path, "--check")
    assert check.returncode == 0, check.stdout + check.stderr
    assert check.stdout == (
        "Each of the 1 diagram(s) in docs/diagrams/ that a page shows has its"
        " pictures; no page shows the other 1 source(s), which are left as they are.\n"
    )
    # The project's own script draws its sources into pictures of its own, which
    # the checks leave alone as well.
    (root / "docs/images/en").mkdir(parents=True)
    (root / "docs/images/en/steps-light.png").write_bytes(b"PNG")
    assert script(root, tmp_path).stdout == (
        "Drew the 1 diagram(s) of docs/diagrams/ into docs/images/diagrams/.\n"
    )
    assert script(root, tmp_path, "--check").returncode == 0


HEADLINE = "docs: draw the diagrams anew"


def bot_answers(
    *,
    artifact: bool = True,
    message: str = "fix: a label",
    head: str = "abc1234def",
    open_number: str = "",
    exists: bool = False,
    left: bool = False,
) -> list[Answer]:
    """How the API answers the diagram bots, after the filters of jq: whether the
    check kept an artifact, which the test lays out in $RUNNER_TEMP/diagrams as its
    download brings it, the headline of the commit of the run, the head of the branch
    of the pull request, the open pull request of bot/diagrams, and whether that
    branch and the one that a failed run left behind exist."""
    downloaded = (
        Answer(r"run download 5 --name diagrams --dir .*")
        if artifact
        else Answer(
            r"run download 5 --name diagrams --dir .*",
            err="no artifact matches any of the names or patterns provided\n",
            code=1,
        )
    )
    return [
        downloaded,
        Answer(r"api repos/o/r/commits/abc1234def --jq .*", f"{message}\n"),
        exact("api repos/o/r/pulls/7 --jq .head.sha", f"{head}\n"),
        exact("api repos/o/r/git/ref/heads/bot/diagrams", code=0 if exists else 1),
        exact("api repos/o/r/git/ref/heads/bot/diagrams-next", code=0 if left else 1),
        Answer(r"api --method .*"),
        exact("api users/app[bot] --jq .id", "42\n"),
        Answer(r"api graphql --input .*", "c0ffee\n"),
        Answer(r"pr create .*", "https://github.com/o/r/pull/9\n"),
        Answer(
            r"pr list --head bot/diagrams --state open"
            r" --json number,isCrossRepository,author --jq .*",
            f"{open_number}\n",
        ),
        Answer(r"pr (?:comment|edit|close) .*"),
    ]


FETCH = ("after-checks.yml", "diagrams", "Fetch the diagrams that the check drew")
COMMIT = (
    "after-checks.yml",
    "diagrams",
    "Commit the diagrams onto the branch of the pull request",
)


@needs_bash
@pytest.mark.parametrize(
    ("artifact", "message", "code", "found", "summary"),
    [
        # Another check of Lint failed.
        (
            False,
            "fix: a label",
            0,
            False,
            "The check diagrams kept nothing; another check failed.\n",
        ),
        (True, "fix: a label", 0, True, ""),
        # The pictures of the bot's own commit differ again.
        (True, HEADLINE, 1, False, ""),
    ],
)
def test_the_diagram_bot_takes_what_the_check_kept(
    tmp_path: Path, artifact: bool, message: str, code: int, found: bool, summary: str
) -> None:
    if artifact:
        kept(
            tmp_path / "runner/diagrams", {"docs/images/diagrams/steps.svg": "<svg >\n"}
        )

    result = run_step(
        FETCH,
        tmp_path,
        tmp_path,
        {},
        bot_answers(artifact=artifact, message=message),
        RUN="5",
        SHA="abc1234def",
        HEADLINE=HEADLINE,
    )

    assert result.returncode == code, result.stdout + result.stderr
    assert result.called("run download") == [
        f"run download 5 --name diagrams --dir {(tmp_path / 'runner').as_posix()}"
        "/diagrams"
    ]
    assert (result.outputs == {"found": "true"}) == found
    assert result.summary == summary
    if code:
        assert "differ again from what their sources draw" in result.stdout
    if found:
        assert (
            tmp_path / "runner/diagrams/files/docs/images/diagrams/steps.svg"
        ).is_file()


def run_the_diagram_bot(
    root: Path, tmp_path: Path, folder: Path, head: str = "abc1234def"
) -> StepResult:
    """The step of the diagram bot that commits what the check kept in folder."""
    shutil.copytree(folder, tmp_path / "runner/diagrams")
    return run_step(
        COMMIT,
        root,
        tmp_path,
        {},
        bot_answers(head=head),
        APP_SLUG="app",
        BRANCH="feature",
        NUMBER="7",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/5",
        HEADLINE=HEADLINE,
    )


def request_of(result: StepResult) -> dict[str, Any]:
    """The request of the commit that the bot sent to the API of GraphQL."""
    [request] = result.read_by("api graphql", "--input")
    found: dict[str, Any] = json.loads(request)
    return found


@runs_a_copy_of_the_tool
@needs_bash
def test_the_diagram_bot_commits_the_pictures_onto_the_branch(tmp_path: Path) -> None:
    root = with_tools(tmp_path / "main")
    folder = kept(
        tmp_path / "kept",
        {
            "docs/images/diagrams/steps.svg": "<svg steps>\n",
            "docs/images/diagrams/steps.dark.svg": "<svg dark>\n",
        },
        "docs/images/diagrams/gone.svg\n",
    )

    result = run_the_diagram_bot(root, tmp_path, folder)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.summary == "Committed the diagrams onto feature: c0ffee\n"
    commit = request_of(result)["variables"]["input"]
    assert commit["branch"] == {
        "repositoryNameWithOwner": "o/r",
        "branchName": "feature",
    }
    # Only onto the commit whose diagrams the check drew.
    assert commit["expectedHeadOid"] == "abc1234def"
    assert commit["message"] == {
        "headline": HEADLINE,
        "body": "Drawn by scripts/diagrams.sh --extract from the sources in "
        "docs/diagrams/, in the check diagrams: https://github.com/o/r/actions/runs/5"
        "\n\nSigned-off-by: app[bot] <42+app[bot]@users.noreply.github.com>",
    }
    assert commit["fileChanges"] == {
        "additions": [
            {
                "path": "docs/images/diagrams/steps.dark.svg",
                "contents": base64.b64encode(b"<svg dark>\n").decode(),
            },
            {
                "path": "docs/images/diagrams/steps.svg",
                "contents": base64.b64encode(b"<svg steps>\n").decode(),
            },
        ],
        "deletions": [{"path": "docs/images/diagrams/gone.svg"}],
    }
    # Pictures drawn anew need no comment.
    assert not result.called("pr ")


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize(
    "files",
    [
        {"docs/images/diagrams/steps.svg": "#!/bin/sh\n"},
        {".github/workflows/lint.yml": "<svg >\n"},
    ],
)
def test_the_diagram_bot_commits_nothing_but_diagrams(
    tmp_path: Path, files: dict[str, str]
) -> None:
    root = with_tools(tmp_path / "main")

    result = run_the_diagram_bot(root, tmp_path, kept(tmp_path / "kept", files))

    assert result.returncode != 0
    assert "blueprint.py: The diagrams of the check hold" in result.stderr
    assert not result.called("api graphql")


@runs_a_copy_of_the_tool
@needs_bash
def test_the_diagram_bot_leaves_a_branch_that_moved_on(tmp_path: Path) -> None:
    folder = kept(tmp_path / "kept", {"docs/images/diagrams/steps.svg": "<svg >\n"})

    result = run_the_diagram_bot(
        with_tools(tmp_path / "main"), tmp_path, folder, head="f00ba4"
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.summary == (
        "feature moved on from abc1234; the checks of its new head draw the diagrams again.\n"
    )
    assert not result.called("api graphql")


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize(
    ("then", "code", "summary"),
    [
        # The fix bot, whose job runs beside this one after the same run of Lint, was
        # first: the checks of its commit draw the diagrams again. That failed the bot,
        # and the pull request read that a person has to draw them.
        (
            "f00ba4",
            0,
            "feature moved on from abc1234; the checks of its new head draw the "
            "diagrams again.\n",
        ),
        # Any other refusal is a failure.
        ("abc1234def", 1, ""),
    ],
)
def test_a_commit_of_diagrams_that_lost_the_race_to_another_is_no_failure(
    tmp_path: Path, then: str, code: int, summary: str
) -> None:
    folder = kept(tmp_path / "kept", {"docs/images/diagrams/steps.svg": "<svg >\n"})
    shutil.copytree(folder, tmp_path / "runner/diagrams")
    asked = "api repos/o/r/pulls/7 --jq .head.sha"

    result = run_step(
        COMMIT,
        with_tools(tmp_path / "main"),
        tmp_path,
        SLEEP,
        [
            Answer(re.escape(asked), "abc1234def\n", once=True),
            exact(asked, f"{then}\n"),
            Answer(
                r"api graphql --input .*",
                err='gh: Expected branch to point to "abc1234def" but it did not.\n',
                code=1,
            ),
            *bot_answers(),
        ],
        APP_SLUG="app",
        BRANCH="feature",
        NUMBER="7",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/5",
        HEADLINE=HEADLINE,
    )

    assert result.returncode == code, result.stdout + result.stderr
    assert result.summary == summary
    assert len(result.called("api graphql")) == 1
    assert not result.called("pr comment")


FAILED = (
    "after-checks.yml",
    "diagrams",
    "Say on the pull request that the bot failed",
)


@needs_bash
def test_a_diagram_bot_that_fails_says_so_on_the_pull_request(tmp_path: Path) -> None:
    # The failed check promised the bot's commit; without it, the pull request learns
    # what to do itself.
    # Not when Harden-Runner couldn't block, which stopped the job (decision 0134).
    assert (
        workflow_steps.condition_of(workflow_steps.step(*FAILED))
        == "failure() && steps.blocks.outcome != 'failure'"
    )

    result = run_step(
        FAILED,
        tmp_path,
        tmp_path,
        {},
        [Answer(r"pr comment .*")],
        NUMBER="7",
        URL="https://github.com/o/r/actions/runs/8",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.commands == [
        "pr comment 7 --body The diagram bot couldn't commit the diagrams"
        " of this pull request; the summary of its run says why"
        " (https://github.com/o/r/actions/runs/8). Run"
        " `bash scripts/diagrams.sh --extract` with Docker and commit what it changes,"
        " or take the files from the artifact `diagrams` of the check *diagrams*."
    ]


KEYLESS = (
    "after-checks.yml",
    "diagrams",
    "Say on the pull request that the bot has no private key",
)


KEYLESS_MARKER = "<!-- the diagram bot has no private key -->"
KEYLESS_COMMENT = (
    "pr comment 7 --body The diagram bot can't commit the diagrams of this pull"
    " request (https://github.com/o/r/actions/runs/8): this repository names its"
    " release app, but has no private key of it in the secret"
    " `RELEASE_AUTOMATION_PRIVATE_KEY` of the environment `release`, which"
    " `python3 .github/blueprint.py app connect --key-file FILE` sets. Until then,"
    " run `bash scripts/diagrams.sh --extract` with Docker and commit what it"
    " changes, or take the files from the artifact `diagrams` of the check"
    f" *diagrams*.{KEYLESS_MARKER}"
)


@needs_bash
@pytest.mark.parametrize(
    ("head", "comments", "says"),
    [
        # The first run of the head of the pull request says so.
        ("abc1234def", "Looks good\n", True),
        # A branch that moved on gets its say from the checks of its new head.
        ("fedcba9876", "Looks good\n", False),
        # The pull request already says so: every further push adds no comment.
        ("abc1234def", f"Earlier.{KEYLESS_MARKER}\n", False),
    ],
)
def test_a_diagram_bot_without_the_key_of_the_app_says_so_on_the_pull_request(
    tmp_path: Path, head: str, comments: str, says: bool
) -> None:
    # The check promises the bot's commit by the name of the release app alone, as it
    # can't see the secret of the environment; a bot without the private key ended
    # with a warning in a run that no one looks at, and the pull request waited (#913).
    assert workflow_steps.condition_of(workflow_steps.step(*KEYLESS)) == (
        "steps.drawn.outputs.found == 'true' &&"
        " steps.release-app.outputs.ready != 'true' &&"
        " vars.RELEASE_AUTOMATION_CLIENT_ID != ''"
    )
    # Before the wait for Harden-Runner, after which only steps of a failure come.
    names = [step.get("name") for step in workflow_steps.job(*KEYLESS[:2])["steps"]]
    assert names.index(KEYLESS[2]) < names.index(
        "Wait until Harden-Runner has removed Docker"
    )

    result = run_step(
        KEYLESS,
        tmp_path,
        tmp_path,
        {},
        [
            exact("api repos/o/r/pulls/7 --jq .head.sha", f"{head}\n"),
            Answer(r"pr view 7 --json comments .*", comments),
            Answer(r"pr comment .*"),
        ],
        GH_REPO="o/r",
        BRANCH="feature",
        NUMBER="7",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/8",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.called("pr comment") == ([KEYLESS_COMMENT] if says else [])
    if head != "abc1234def":
        assert "feature moved on from abc1234" in result.summary
        assert not result.called("pr view")
    elif not says:
        assert "already says" in result.summary


# The diagram bot in an outage of GitHub, as on 9 November 2026: it ends with a
# notice, its run mails no one, and the next run of the check draws the diagrams
# again (#786).
SLEEP = {"sleep": workflow_steps.recording("sleep")}
UNAVAILABLE = "HTTP 503: Service Unavailable\n"
NOTICE = "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 50"


@needs_bash
def test_the_diagram_bot_sits_out_an_outage_in_its_fetch(tmp_path: Path) -> None:
    download = r"run download 5 --name diagrams --dir .*"

    result = run_step(
        FETCH,
        tmp_path,
        tmp_path,
        SLEEP,
        [Answer(download, err=UNAVAILABLE, code=1)],
        RUN="5",
        SHA="abc1234def",
        HEADLINE=HEADLINE,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert len(result.called(download)) == 4
    assert result.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert result.stdout.startswith(NOTICE)
    assert result.outputs == {}
    assert result.summary == ""


@needs_bash
def test_the_diagram_bot_sits_out_an_outage_before_its_commit(tmp_path: Path) -> None:
    head = r"api repos/o/r/pulls/7 .*"
    folder = kept(tmp_path / "kept", {"docs/images/diagrams/steps.svg": "<svg >\n"})
    shutil.copytree(folder, tmp_path / "runner/diagrams")

    result = run_step(
        COMMIT,
        tmp_path,
        tmp_path,
        SLEEP,
        [Answer(head, err=UNAVAILABLE, code=1)],
        APP_SLUG="app",
        BRANCH="feature",
        NUMBER="7",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/5",
        HEADLINE=HEADLINE,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert len(result.called(head)) == 4
    assert result.stdout.startswith(NOTICE)
    assert not result.called("api graphql")
    assert result.summary == ""


@runs_a_copy_of_the_tool
@needs_bash
def test_the_diagram_bot_sends_a_commit_that_github_fails_only_once(
    tmp_path: Path,
) -> None:
    # GitHub may have made the commit before it failed; the next run of the check
    # sees whether it did.
    folder = kept(tmp_path / "kept", {"docs/images/diagrams/steps.svg": "<svg >\n"})
    shutil.copytree(folder, tmp_path / "runner/diagrams")

    result = run_step(
        COMMIT,
        with_tools(tmp_path / "main"),
        tmp_path,
        SLEEP,
        [
            Answer(r"api graphql --input .*", err="HTTP 502: Bad Gateway\n", code=1),
            *bot_answers(),
        ],
        APP_SLUG="app",
        BRANCH="feature",
        NUMBER="7",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/5",
        HEADLINE=HEADLINE,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert len(result.called("api graphql")) == 1
    assert result.stubbed == []
    assert result.stdout.startswith(NOTICE)
    assert not result.called("pr comment")


@needs_bash
def test_the_diagram_bot_says_it_failed_only_once_while_github_fails(
    tmp_path: Path,
) -> None:
    result = run_step(
        FAILED,
        tmp_path,
        tmp_path,
        SLEEP,
        [Answer(r"pr comment .*", err="HTTP 502: Bad Gateway\n", code=1)],
        NUMBER="7",
        URL="https://github.com/o/r/actions/runs/8",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert len(result.called("pr comment")) == 1
    assert result.stubbed == []
    assert result.stdout.startswith(NOTICE)


def applied(root: Path, request: dict[str, Any]) -> None:
    """What GitHub does with the request of the bot: the commit on the branch."""
    changed = request["variables"]["input"]["fileChanges"]
    for addition in changed["additions"]:
        path = root / addition["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(addition["contents"]))
    for deletion in changed["deletions"]:
        (root / deletion["path"]).unlink()
    commit(root, request["variables"]["input"]["message"]["headline"])


@runs_a_copy_of_the_tool
@needs_bash
def test_a_pull_request_with_a_block_fixes_itself(tmp_path: Path) -> None:
    root = with_tools(
        repository(tmp_path / "repository", {**MAIN, "README.md": "# Demo\n\nText.\n"})
    )
    commit(root, "Main")
    # main moved on, which the commit of the bot onto the branch leaves out.
    head = pull_request(
        root,
        {"README.md": "# Demo\n\nText.\n\n" + block(MERGES)},
        main={"README.md": "# Demo of main\n\nText.\n"},
    )
    checked = tmp_path / "check"
    checked.mkdir()

    result = run_step(DRAW, root, checked, {"docker": DOCKER}, (), **SAME_REPOSITORY)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"stale": "true", "fix": BOT}
    # The bot commits what the check kept onto the head of the pull request.
    bot = tmp_path / "bot"
    bot.mkdir()
    shutil.copytree(checked / "runner/diagrams", tmp_path / "kept")
    result = run_the_diagram_bot(
        with_tools(tmp_path / "main"), bot, tmp_path / "kept", head="abc1234def"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    request = request_of(result)
    assert sorted(
        addition["path"]
        for addition in request["variables"]["input"]["fileChanges"]["additions"]
    ) == [
        "README.md",
        "docs/diagrams/how-a-change-merges.mmd",
        "docs/images/diagrams/how-a-change-merges.dark.svg",
        "docs/images/diagrams/how-a-change-merges.svg",
    ]
    # One comment says which blocks became pictures.
    [comment] = result.read_by("pr comment 7 ", "--body-file")
    assert f"- `README.md`: {PAGE}\n" in comment

    git_in(root, "switch", "--quiet", "feature")
    assert git_in(root, "rev-parse", "HEAD") == head
    applied(root, request)
    # The page of the head, without the change of main.
    assert (root / "README.md").read_text(encoding="utf-8") == (
        "# Demo\n\nText.\n\n"
        + picture("how-a-change-merges", Path("README.md"), alt_text(MERGES))
    )
    git_in(root, "switch", "--quiet", "main")
    git_in(root, "reset", "--quiet", "--hard", "HEAD^1")
    git_in(root, "merge", "--quiet", "--no-ff", "--no-edit", "feature")
    again = tmp_path / "again"
    again.mkdir()

    # The checks of the bot's commit pass.
    result = run_step(DRAW, root, again, {"docker": DOCKER}, (), **SAME_REPOSITORY)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {}
    assert result.summary == "Every diagram is a picture of its source, as drawn.\n"
    check = script(root, tmp_path, "--check")
    assert check.returncode == 0, check.stdout + check.stderr


@runs_a_copy_of_the_tool
@needs_bash
def test_a_new_renderer_draws_the_pictures_anew(tmp_path: Path) -> None:
    # Renovate updates the image of mermaid-cli on a branch of the repository, and
    # the new version draws other pictures, which the bot commits.
    root = with_tools(repository(tmp_path / "repository", MAIN))
    commit(root, "Main")
    script_text = (root / "scripts/diagrams.sh").read_text(encoding="utf-8")
    updated = re.sub(r"@sha256:[0-9a-f]{64}", "@sha256:" + "1" * 64, script_text)
    pull_request(root, {"scripts/diagrams.sh": updated})

    result = run_step(
        DRAW,
        root,
        tmp_path,
        {"docker": DOCKER},
        (),
        **SAME_REPOSITORY,
        STYLE=" v2",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"stale": "true", "fix": BOT}
    assert files_of(tmp_path / "runner/diagrams") == {
        "files/docs/images/diagrams/steps.svg": "<svg steps v2>\n",
        "files/docs/images/diagrams/steps.dark.svg": "<svg steps dark v2>\n",
    }
    assert "@sha256:" + "1" * 64 in (tmp_path / "calls").read_text(encoding="utf-8")


DRAW_MAIN = ("diagrams.yml", "draw", "Draw the diagrams of main")
PULL_REQUEST = (
    "diagrams.yml",
    "pull-request",
    "Open, update or close the pull request of the diagrams",
)


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize("app", ["Iv23li", ""])
def test_the_diagrams_of_main_are_drawn_for_their_pull_request(
    tmp_path: Path, app: str
) -> None:
    root = with_tools(
        repository(
            tmp_path / "repository",
            {**MAIN, "docs/guide.md": "# Guide\n\n" + block(DIAGRAM)},
        )
    )
    commit(root, "A block that went around the check")

    result = run_step(
        DRAW_MAIN,
        root,
        tmp_path,
        {"docker": DOCKER},
        (),
        EVENT="schedule",
        APP=app,
        BEFORE="",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"drawn": "true", "stale": "true"}
    summary = result.summary
    if app:
        assert summary.startswith("### Diagrams\nThe pull request of the diagram bot")
        assert "::warning::" not in result.stdout
    else:
        # Without the release app, no pull request comes: the run says what to do.
        assert summary.startswith(
            "### Diagrams\nThe variable `RELEASE_AUTOMATION_CLIENT_ID` of the release"
            " app is empty, so no bot opens the pull request with these files. Run"
            " `bash scripts/diagrams.sh --extract` with Docker"
        )
        assert (
            "::warning::main has diagrams that not every reader sees" in result.stdout
        )
    assert f"- `docs/guide.md`: {PAGE}\n" in summary
    assert "files/docs/guide.md" in files_of(tmp_path / "runner/diagrams")

    commit(root, "Drawn")
    again = tmp_path / "again"
    again.mkdir()
    result = run_step(
        DRAW_MAIN,
        root,
        again,
        {"docker": DOCKER},
        (),
        EVENT="schedule",
        APP=app,
        BEFORE="",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.outputs == {"drawn": "true"}
    assert result.summary == (
        "Every diagram of main is a picture of its source, as drawn.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize(
    ("change", "commits", "drawn"),
    [
        # Text alone needs no Docker: the check of the pull request drew the rest.
        ({"README.md": "# Demo\n\nMore text.\n"}, 1, False),
        # A new block, a changed source, or more than one commit is drawn.
        ({"docs/guide.md": "# Guide\n\n" + block(MERGES)}, 1, True),
        ({"docs/diagrams/steps.mmd": DIAGRAM + "\n"}, 1, True),
        ({"README.md": "# Demo\n\nMore text.\n"}, 2, True),
    ],
)
def test_a_push_to_main_draws_only_what_may_have_changed(
    tmp_path: Path, change: dict[str, str], commits: int, drawn: bool
) -> None:
    root = with_tools(repository(tmp_path / "repository", MAIN))
    commit(root, "Main")
    before = git_in(root, "rev-parse", "HEAD")
    for number in range(commits):
        for name, text in change.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text + "\n" * number, encoding="utf-8")
        commit(root, f"Push {number}")

    result = run_step(
        DRAW_MAIN,
        root,
        tmp_path,
        {"docker": DOCKER},
        (),
        EVENT="push",
        APP="",
        BEFORE=before,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "calls").exists() == drawn
    if drawn:
        assert result.outputs["drawn"] == "true"
    else:
        assert result.outputs == {}
        assert result.summary == (
            "The push changes no diagram and adds no `mermaid` block.\n"
        )


# The tool of the repository, but for the auto-merge, which tests/test_auto_merge.py
# tests: on Windows, the tool would start the real gh rather than the fake one.
SWITCHED = (
    'if [[ " $* " == *" auto-merge "* ]]; then\n'
    + recording("python3", 'echo "merges as it says"')
    + f"exit 0\nfi\n{PYTHON3}"
)


def run_the_bot_of_main(
    tmp_path: Path,
    stale: bool,
    open_number: str = "",
    exists: bool = False,
    left: bool = False,
) -> StepResult:
    root = with_tools(tmp_path / "main")
    if stale:
        shutil.copytree(
            kept(tmp_path / "kept", {"docs/guide.md": "# Guide\n"}),
            tmp_path / "runner/diagrams",
        )
    return run_step(
        PULL_REQUEST,
        root,
        tmp_path,
        {"python3": SWITCHED},
        bot_answers(open_number=open_number, exists=exists, left=left),
        APP_SLUG="app",
        STALE="true" if stale else "",
        SHA="abc1234def",
        URL="https://github.com/o/r/actions/runs/6",
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_the_bot_of_main_opens_one_pull_request_that_merges_itself(
    tmp_path: Path,
) -> None:
    result = run_the_bot_of_main(tmp_path, stale=True)

    assert result.returncode == 0, result.stdout + result.stderr
    pull_request_list = (
        "pr list --head bot/diagrams --state open "
        "--json number,isCrossRepository,author --jq map(select("
        '.isCrossRepository == false and .author.login == "app/app"))[0].number // empty'
    )
    assert result.commands == [
        pull_request_list,
        # The commit is made on a branch of its own, from the commit that was drawn.
        "api repos/o/r/git/ref/heads/bot/diagrams-next",
        "api --method POST repos/o/r/git/refs -f ref=refs/heads/bot/diagrams-next"
        " -f sha=abc1234def",
        "api users/app[bot] --jq .id",
        f"api graphql --input {(tmp_path / 'runner/commit.json').as_posix()}"
        " --jq .data.createCommitOnBranch.commit.oid",
        # The branch of the pull request starts at that commit.
        "api repos/o/r/git/ref/heads/bot/diagrams",
        "api --method POST repos/o/r/git/refs -f ref=refs/heads/bot/diagrams"
        " -f sha=c0ffee",
        "api --method DELETE repos/o/r/git/refs/heads/bot/diagrams-next",
        "pr create --base main --head bot/diagrams --title docs: draw the diagrams"
        f" anew --body-file {(tmp_path / 'runner/body.md').as_posix()}",
    ]
    assert result.stubbed == [
        "python3 .github/blueprint.py --repo o/r auto-merge 9 --app app"
    ]
    request = request_of(result)
    assert request["variables"]["input"]["branch"]["branchName"] == "bot/diagrams-next"
    assert request["variables"]["input"]["expectedHeadOid"] == "abc1234def"
    [body] = result.read_by("pr create", "--body-file")
    assert body.startswith("`main` has diagrams that not every reader sees")
    assert result.summary == (
        "The pull request of the diagrams, #9 from bot/diagrams, has the commit c0ffee,"
        " and merges as it says.\n"
    )


@runs_a_copy_of_the_tool
@needs_bash
def test_the_bot_of_main_updates_its_pull_request(tmp_path: Path) -> None:
    # A branch for the commit that a failed run left behind starts again, too.
    result = run_the_bot_of_main(
        tmp_path, stale=True, open_number="9", exists=True, left=True
    )

    assert result.returncode == 0, result.stdout + result.stderr
    made = result.commands
    # The head of the open pull request moves once, to the new commit, and never to
    # the commit of main, which would close the pull request.
    assert result.called("api --method PATCH ") == [
        "api --method PATCH repos/o/r/git/refs/heads/bot/diagrams -f sha=c0ffee"
        " -F force=true",
    ]
    # The branch that a failed run left behind is never moved, which GitHub could
    # refuse, but made anew at the commit that was drawn, and removed at the end.
    scratch = [call for call in made if "bot/diagrams-next" in call]
    assert scratch == [
        "api repos/o/r/git/ref/heads/bot/diagrams-next",
        "api --method DELETE repos/o/r/git/refs/heads/bot/diagrams-next",
        "api --method POST repos/o/r/git/refs -f ref=refs/heads/bot/diagrams-next"
        " -f sha=abc1234def",
        "api --method DELETE repos/o/r/git/refs/heads/bot/diagrams-next",
    ]
    assert f"pr edit 9 --body-file {(tmp_path / 'runner/body.md').as_posix()}" in made
    assert not result.called("pr create")
    # Turned on once, and never again after a person turned it off: the tool decides.
    assert not result.called("pr merge")
    assert result.stubbed == [
        "python3 .github/blueprint.py --repo o/r auto-merge 9 --app app"
    ]


@runs_a_copy_of_the_tool
@needs_bash
@pytest.mark.parametrize("open_number", ["9", ""])
def test_the_bot_of_main_closes_its_pull_request_once_main_is_fixed(
    tmp_path: Path, open_number: str
) -> None:
    result = run_the_bot_of_main(tmp_path, stale=False, open_number=open_number)

    assert result.returncode == 0, result.stdout + result.stderr
    made = result.commands
    if open_number:
        assert made[1] == (
            "pr close 9 --delete-branch --comment `main` has every diagram as a"
            " picture of its source without this pull request:"
            " https://github.com/o/r/actions/runs/6"
        )
        assert result.summary == "main is fixed; closed #9.\n"
    else:
        assert len(made) == 1
        assert result.summary == ""


REPORT = ("diagrams.yml", "report", "Keep the issue of the diagram bot current")
# The look of a bot for its open issue, whose number the filter prints.
OPEN_ISSUES = r"api --paginate repos/o/r/issues\?state=open&per_page=100 --jq .*"


def test_the_report_counts_a_job_that_ran_out_of_time_as_failed() -> None:
    # Its time limit makes a job cancelled, not failed: the weekly run said that the bot
    # passes again and closed the issue. The second try of a push that failed, which the
    # bot-health bot starts, closes it at once and not a week later.
    broken = (
        "contains(needs.*.result, 'failure') || contains(needs.*.result, 'cancelled')"
    )
    report = workflow_steps.job("diagrams.yml", "report")
    assert workflow_steps.condition_of(report) == (
        "!cancelled() && !github.event.repository.fork && "
        f"({broken} || github.event_name != 'push' || github.run_attempt > 1)"
    )
    failed = workflow_steps.step(*REPORT)["env"]["FAILED"]
    assert failed == f"${{{{ {broken} }}}}"


def test_a_change_of_the_changelog_alone_starts_no_diagram_bot() -> None:
    # Nearly every merge brings a fragment, and each took a runner that found nothing.
    paths = workflow_steps.workflow("diagrams.yml")["on"]["push"]["paths"]
    assert paths[:3] == ["**.md", "!CHANGELOG.md", "!changelog.d/**"]


@needs_bash
@pytest.mark.parametrize(
    ("failed", "issue", "last"),
    [
        (
            "true",
            "",
            "issue create --title The diagram bot fails --label maintenance --body ",
        ),
        ("true", "12", "issue edit 12 --body "),
        (
            "false",
            "12",
            "issue close 12 --comment The diagram bot passes again:"
            " https://github.com/o/r/actions/runs/6",
        ),
        ("false", "", "api --paginate "),
    ],
)
def test_a_failed_run_of_the_bot_keeps_one_issue(
    tmp_path: Path, failed: str, issue: str, last: str
) -> None:
    result = run_step(
        REPORT,
        tmp_path,
        tmp_path,
        {},
        [
            Answer(OPEN_ISSUES, f"{issue}\n"),
            Answer(r"issue (?:create|edit|close) .*"),
        ],
        FAILED=failed,
        URL="https://github.com/o/r/actions/runs/6",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    made = result.commands
    assert re.fullmatch(OPEN_ISSUES, made[0], re.DOTALL)
    assert len(made) == (1 if last.startswith("api ") else 2)
    assert made[-1].startswith(last)
    if failed == "true":
        assert made[-1].endswith(
            "\n\nThe latest failure: https://github.com/o/r/actions/runs/6"
        )
