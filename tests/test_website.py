"""Tests of the steps of a website that need no generator, blueprint/website.py, and
of blueprint.py website, which takes them for a build with another generator."""

from __future__ import annotations

import gzip
import html
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import markdown
import pytest

from blueprint import website
from blueprint.cli import main

ROOT = Path(__file__).resolve().parents[1]
ADDRESS = "https://owner.github.io/demo/"
CHECK = """name: CI

# The checks of every change.
# https://github.com/Dennis-Otto/repo-blueprint

on:
  pull_request:
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: echo
"""
NOINDEX = '<meta name="robots" content="noindex, follow">'
# The extensions of .github/mkdocs-blueprint.yml that the page of the automation needs,
# and the one that strikes ~~text~~ through.
EXTENSIONS = ["attr_list", "md_in_html", "tables", "pymdownx.tilde"]


def hooks(at: Path | None = None) -> ModuleType:
    """The hooks of the website, as MkDocs loads them, from beside the blueprint's
    code; with at, as if they were the file at, beside the pictures there."""
    spec = importlib.util.spec_from_file_location(
        "mkdocs_blueprint", ROOT / ".github/mkdocs_blueprint.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if at is not None:
        module.__file__ = str(at)
    return module


def draw(folder: Path, *languages: str) -> None:
    """The pictures of the diagrams of the page in folder, in each of languages."""
    folder.mkdir(parents=True, exist_ok=True)
    for diagram in website.DIAGRAMS:
        for language in languages:
            suffix = "" if language == "en" else f".{language}"
            for scheme in ("", ".dark"):
                (folder / f"{diagram}{suffix}{scheme}.svg").write_text(
                    f"<svg><title>{diagram}</title><desc>About it</desc></svg>",
                    encoding="utf-8",
                )


def repository(root: Path, *languages: str) -> Path:
    """A repository with a workflow, its settings as code, the pages in docs/ and the
    pictures of the diagrams in each of languages beside the hooks."""
    folder = root / ".github/workflows"
    folder.mkdir(parents=True)
    (folder / "ci.yml").write_text(CHECK, encoding="utf-8")
    (root / ".github/repository.toml").write_text(
        '[branch]\nrequired_checks = ["check"]\n', encoding="utf-8"
    )
    (root / "docs").mkdir()
    draw(root / ".github" / website.PICTURES, *languages)
    return folder


def run(root: Path, *argv: str) -> int:
    """blueprint.py website with argv, in the repository at root."""
    return main(["website", *argv], root=root)


def test_the_page_of_the_automation_is_written_without_a_generator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = repository(tmp_path, "en", "de")
    shutil.copytree(tmp_path / "docs", tmp_path / "build")
    argv = ["automation", "build", "--site-name", "Demo", "--language", "en"]

    code = run(
        tmp_path,
        *argv,
        "--language",
        "de",
        "--repository",
        "https://github.com/owner/demo",
    )

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "build/automation.md",
        "build/automation.de.md",
    ]
    page = (tmp_path / "build/automation.md").read_text(encoding="utf-8")
    assert (
        "[`.github/workflows/ci.yml`](https://github.com/owner/demo/blob/HEAD/" in page
    )
    assert "- **Required checks:** <code>check</code>" in page
    served = sorted(
        path.name for path in (tmp_path / "build/assets/images/automation").iterdir()
    )
    assert served == sorted(
        path.name for path in (tmp_path / ".github" / website.PICTURES).iterdir()
    )
    # The same pages as the hooks of MkDocs write for this repository.
    config = SimpleNamespace(
        config_file_path=str(tmp_path / "mkdocs.yml"),
        docs_dir=str(tmp_path / "docs"),
        site_name="Demo",
        repo_url="https://github.com/owner/demo",
        edit_uri=None,
        theme={"language": "en"},
        plugins={
            "i18n": SimpleNamespace(
                config=SimpleNamespace(
                    languages=[
                        SimpleNamespace(locale="en", default=True, build=True),
                        SimpleNamespace(locale="de", default=False, build=True),
                    ]
                ),
                current_language="en",
            )
        },
    )
    built = hooks(tmp_path / ".github/mkdocs_blueprint.py").automation_pages(
        folder, config
    )
    assert built == {
        name: (tmp_path / "build" / name).read_text(encoding="utf-8")
        for name in ("automation.md", "automation.de.md")
    }


def test_a_page_of_the_project_in_a_further_language_takes_its_place(
    tmp_path: Path,
) -> None:
    repository(tmp_path, "en")
    (tmp_path / "docs/automation.de.md").write_text(
        "# Eigene Seite\n", encoding="utf-8"
    )
    argv = ("--site-name", "Demo", "--language", "en", "--language", "de")

    assert run(tmp_path, "automation", "build", *argv) == 0

    assert sorted(path.name for path in (tmp_path / "build").iterdir()) == [
        "assets",
        "automation.md",
    ]


def test_a_missing_picture_fails_the_step_after_the_page(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repository(tmp_path, "en")
    shutil.rmtree(tmp_path / ".github" / website.PICTURES)
    (tmp_path / ".github/repository.toml").unlink()

    assert run(tmp_path, "automation", "build", "--site-name", "Demo") == 1

    assert (tmp_path / "build/automation.md").is_file()
    assert (
        "lacks the pictures from-a-change-to-a-release.svg, "
        "from-a-change-to-a-release.dark.svg"
    ) in capsys.readouterr().err


@pytest.mark.parametrize("own", [True, False])
def test_no_page_of_the_automation_without_workflows_or_with_the_projects_own(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], own: bool
) -> None:
    folder = repository(tmp_path, "en")
    if own:
        (tmp_path / "docs/automation.md").write_text("# Ours\n", encoding="utf-8")
    else:
        (folder / "ci.yml").unlink()

    assert run(tmp_path, "automation", "build", "--site-name", "Demo") == 0

    assert not (tmp_path / "build").exists()
    assert "no page of the automation to write" in capsys.readouterr().out


def test_the_page_of_the_automation_never_goes_into_docs_itself(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repository(tmp_path, "en")

    assert run(tmp_path, "automation", "docs/", "--site-name", "Demo") == 2

    assert not (tmp_path / "docs/automation.md").exists()
    assert "into a copy of docs/" in capsys.readouterr().err


def site(root: Path, *, languages: bool) -> Path:
    """A built website at root/site in English, and with languages in German too: a
    home page, a guide, and a page that no search engine lists."""
    folder = root / "site"
    pages = {
        "index.html": "",
        "guide/index.html": "",
        "hidden.html": NOINDEX,
        **({"de/index.html": "", "de/hidden.html": NOINDEX} if languages else {}),
    }
    entries = []
    for path, head in pages.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        # A page that names the tag in its text, not in its head, is listed.
        (folder / path).write_text(
            f"<html><head>{head}</head><body>{NOINDEX}</body></html>", encoding="utf-8"
        )
        address = ADDRESS + path.removesuffix("index.html")
        other = (
            f'<xhtml:link rel="alternate" hreflang="de" href="{ADDRESS}de/{path}"/>'
            if languages and not path.startswith("de/")
            else ""
        )
        entries.append(f"<url><loc>{address}</loc>{other}</url>")
    text = f'<urlset xmlns="x">{"".join(entries)}\n</urlset>\n'
    (folder / "sitemap.xml").write_text(text, encoding="utf-8")
    with gzip.GzipFile(folder / "sitemap.xml.gz", "wb", mtime=0) as packed:
        packed.write(text.encode("utf-8"))
    return folder


def menu(path: Path) -> Path:
    """A file of the menus of the website in English and German."""
    path.write_text(
        json.dumps(
            {
                "default": "en",
                "languages": {
                    "en": {
                        "name": "Demo",
                        "summary": "A [demo] project",
                        "items": [
                            {
                                "title": "Home",
                                "url": "index.html",
                                "address": ADDRESS,
                                "description": "Where it starts",
                            },
                            {
                                "title": "Hidden",
                                "url": "hidden.html",
                                "address": f"{ADDRESS}hidden.html",
                            },
                            {
                                "title": "Guides",
                                "children": [
                                    {
                                        "title": "Guide (one)",
                                        "url": "guide/",
                                        "address": f"{ADDRESS}guide/",
                                        "description": "How.",
                                    },
                                    {
                                        "title": "Decision",
                                        "url": "decisions/0001.html",
                                        "address": f"{ADDRESS}decisions/0001.html",
                                    },
                                ],
                            },
                        ],
                    },
                    "de": {
                        "name": "Demo",
                        "label": "Deutsch",
                        "items": [
                            {
                                "title": "Start",
                                "url": "de/index.html",
                                "address": f"{ADDRESS}de/",
                            }
                        ],
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def test_the_website_is_finished_without_a_generator(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = site(tmp_path, languages=True)
    menu(tmp_path / "menu.json")

    code = run(
        tmp_path,
        "finish",
        "site",
        "--site-url",
        ADDRESS.rstrip("/"),
        "--menu",
        "menu.json",
    )

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "2 address(es) that no search engine lists left the sitemaps.",
        "the sitemap of a website in several languages is in every folder.",
        "llms.txt maps the menu of en, de.",
    ]
    sitemap = (folder / "sitemap.xml").read_text(encoding="utf-8")
    assert "hidden.html" not in sitemap
    assert f"<loc>{ADDRESS}guide/</loc>" in sitemap
    with gzip.GzipFile(folder / "sitemap.xml.gz") as packed:
        assert packed.read().decode("utf-8") == sitemap
    for copy in ("guide", "de"):
        assert (folder / copy / "sitemap.xml").read_text(encoding="utf-8") == sitemap
    assert (folder / "llms.txt").read_text(encoding="utf-8") == (
        "# Demo\n\n> A (demo) project\n\n"
        "The pages of this website, in the order of its menu, each with its page in "
        "Deutsch where there is one.\n\n"
        "## Pages\n\n"
        f"- [Home]({ADDRESS}): Where it starts. Deutsch: [Start]({ADDRESS}de/)\n\n"
        "## Guides\n\n"
        f"- [Guide (one)]({ADDRESS}guide/): How.\n"
    )


def test_a_website_in_one_language_keeps_its_sitemap_and_its_own_map(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = site(tmp_path, languages=False)
    (folder / "llms.txt").write_text("# Our own\n", encoding="utf-8")
    menu(tmp_path / "menu.json")

    code = run(tmp_path, "finish", "site", "--site-url", ADDRESS, "--menu", "menu.json")

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "1 address(es) that no search engine lists left the sitemaps.",
    ]
    assert not (folder / "guide/sitemap.xml").exists()
    assert (folder / "llms.txt").read_text(encoding="utf-8") == "# Our own\n"


def test_a_website_without_a_sitemap_is_finished_too(tmp_path: Path) -> None:
    (tmp_path / "site/guide").mkdir(parents=True)
    (tmp_path / "site/guide/index.html").write_text(
        f"<head>{NOINDEX}</head>", encoding="utf-8"
    )

    assert run(tmp_path, "finish", "site", "--site-url", ADDRESS) == 0

    assert website.noindexed(tmp_path / "site", ADDRESS) == {
        f"{ADDRESS}guide/index.html",
        f"{ADDRESS}guide/",
    }
    assert sorted(path.name for path in (tmp_path / "site").rglob("*")) == [
        "guide",
        "index.html",
    ]
    website.copy_sitemap(tmp_path / "site")
    assert not (tmp_path / "site/guide/sitemap.xml").exists()


def test_a_menu_that_is_no_menu_fails_the_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site(tmp_path, languages=False)
    (tmp_path / "menu.json").write_text('{"languages": {}}', encoding="utf-8")

    code = run(tmp_path, "finish", "site", "--site-url", ADDRESS, "--menu", "menu.json")

    assert code == 2
    assert capsys.readouterr().err == (
        "blueprint.py: menu.json holds no menus of the website, as read_menus of "
        "blueprint/website.py reads them (KeyError: 'default').\n"
    )


def test_a_menu_that_is_missing_fails_the_step_before_the_site_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = site(tmp_path, languages=False)
    before = (folder / "sitemap.xml").read_text(encoding="utf-8")

    code = run(tmp_path, "finish", "site", "--site-url", ADDRESS, "--menu", "gone.json")

    assert code == 2
    assert capsys.readouterr().err.startswith(
        "blueprint.py: gone.json holds no menus of the website, as read_menus of "
        "blueprint/website.py reads them (FileNotFoundError: "
    )
    assert (folder / "sitemap.xml").read_text(encoding="utf-8") == before


def test_a_page_that_is_not_utf8_is_no_fault_of_the_menu(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = site(tmp_path, languages=False)
    (folder / "latin.html").write_bytes(b"<head>\xe4</head>")
    menu(tmp_path / "menu.json")

    code = run(tmp_path, "finish", "site", "--site-url", ADDRESS, "--menu", "menu.json")

    assert code == 2
    assert capsys.readouterr().err == (
        "blueprint.py: 'utf-8' codec can't decode byte 0xe4 in position 6: "
        "invalid continuation byte\n"
    )


def test_a_page_whose_name_is_percent_encoded_in_the_sitemap_leaves_it(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "site"
    folder.mkdir()
    (folder / "über uns.html").write_text(f"<head>{NOINDEX}</head>", encoding="utf-8")
    (folder / "sitemap.xml").write_text(
        f'<urlset xmlns="x"><url><loc>{ADDRESS}%C3%BCber%20uns.html</loc></url>'
        f"<url><loc>{ADDRESS}</loc></url>\n</urlset>\n",
        encoding="utf-8",
    )

    assert run(tmp_path, "finish", "site", "--site-url", ADDRESS) == 0

    assert (folder / "sitemap.xml").read_text(encoding="utf-8") == (
        f'<urlset xmlns="x"><url><loc>{ADDRESS}</loc></url>\n</urlset>\n'
    )


def test_the_menus_of_a_website_read_from_json(tmp_path: Path) -> None:
    menus, default, further = website.read_menus(menu(tmp_path / "menu.json"))

    assert default == "en"
    assert further == {"de": "Deutsch"}
    assert menus["de"].summary is None
    assert menus["en"].items[2] == website.Section(
        "Guides",
        (
            website.Entry("Guide (one)", "guide/", f"{ADDRESS}guide/", "How."),
            website.Entry(
                "Decision", "decisions/0001.html", f"{ADDRESS}decisions/0001.html"
            ),
        ),
    )


def test_a_further_language_without_a_label_is_named_by_its_code(
    tmp_path: Path,
) -> None:
    path = tmp_path / "menu.json"
    path.write_text(
        json.dumps(
            {
                "default": "en",
                "languages": {
                    "en": {"name": "Demo", "items": []},
                    "fr": {"name": "Démo"},
                },
            }
        ),
        encoding="utf-8",
    )

    menus, _, further = website.read_menus(path)

    assert further == {"fr": "fr"}
    assert menus["fr"].items == ()


def test_the_hooks_need_the_steps_beside_them(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hooks without blueprint/website.py beside them fail at once, with what brings
    it, rather than a website that lacks its steps."""
    is_file = Path.is_file
    monkeypatch.setattr(
        Path, "is_file", lambda path: path.name != "website.py" and is_file(path)
    )
    spec = importlib.util.spec_from_file_location(
        "mkdocs_blueprint", ROOT / ".github/mkdocs_blueprint.py"
    )
    assert spec is not None
    assert spec.loader is not None

    with pytest.raises(ImportError, match=r"need blueprint/website\.py beside"):
        spec.loader.exec_module(importlib.util.module_from_spec(spec))


def test_the_template_brings_the_steps_beside_the_hooks() -> None:
    included = (ROOT / "template/.github/blueprint/website.py.jinja").read_text(
        encoding="utf-8"
    )

    assert included == '[% include "blueprint/website.py" -%]\n'


EVERY_KIND = {
    "ci.yml": """# SPDX-License-Identifier: MIT
name: CI

# The checks of every change, with `ruff` and https://docs.astral.sh/ruff/.
#
# A second paragraph.
# https://github.com/Dennis-Otto/repo-blueprint

on:
  push:
    branches: [main]
  pull_request:
  pull_request_target:
jobs:
  check:
    environment:
      name: tests
    runs-on: ubuntu-latest
    steps:
      - run: echo ${{ secrets.TOKEN }}
""",
    "release.yml": "name: Release\non: push\njobs:\n  release:\n    environment: pypi\n",
    "labels.yml": "on: [issues, pull_request]\njobs:\n  sort:\n    runs-on: x\n",
    "after.yml": (
        "name: After\non:\n  workflow_run:\n    workflows: [CI, Release]\n"
        "jobs:\n  go:\n    runs-on: x\n"
    ),
    "elsewhere.yml": (
        "on: push\njobs:\n  first:\n    if: github.repository != 'owner/demo'\n"
        "  second:\n    needs: first\n"
    ),
    "broken.yml": "on: [\n",
    "comment.yml": "# Only a comment.\n",
}


def test_the_page_of_the_automation_shows_every_kind_of_workflow(
    tmp_path: Path,
) -> None:
    folder = tmp_path / ".github/workflows"
    folder.mkdir(parents=True)
    for name, text in EVERY_KIND.items():
        (folder / name).write_text(text, encoding="utf-8")
    (tmp_path / ".github/repository.toml").write_text(
        '[branch]\nrequired_checks = ["check", "elsewhere"]\n', encoding="utf-8"
    )
    draw(tmp_path / "docs/images/diagrams", "en")

    made = website.automation(
        folder,
        tmp_path / "docs",
        tmp_path / ".github" / website.PICTURES,
        site_name="Demo",
        repository="https://github.com/owner/demo",
        default="en",
    )

    page = made.pages[website.AUTOMATION]
    assert made.pictures == []
    assert made.missing == []
    assert made.sources == [folder, tmp_path / ".github/repository.toml"]
    assert '<img src="images/diagrams/how-a-repository-looks-after-itself.svg"' in page
    assert "its 6 workflows of GitHub Actions" in page
    assert "[Elsewhere]" not in page
    assert (
        "<p>The checks of every change, with <code>ruff</code> and "
        '<a href="https://docs.astral.sh/ruff/">https://docs.astral.sh/ruff/</a>.</p>'
    ) in page
    assert "<p>A second paragraph.</p>" in page
    # A pull request and one of a fork read alike, and the page says it once.
    assert "- **When:** every push to <code>main</code>, every pull request\n" in page
    assert "after 2 workflows" in page
    assert "after a run of [CI](#ci) or [Release](#release)" in page
    assert "- **Environments:** <code>tests</code>" in page
    assert "- **Environments:** <code>pypi</code>" in page
    assert "- **Secrets:** <code>TOKEN</code>" in page
    assert (
        "from the [Repo Blueprint](https://github.com/Dennis-Otto/repo-blueprint)"
        in page
    )
    assert "- <code>elsewhere</code>\n" in page
    assert "| [broken](#broken) |" in page
    assert "| [comment](#comment) |" in page
    assert "<p>Only a comment.</p>" in page


def shown(page: str) -> str:
    """The HTML of a page of Markdown, with the extensions that the page of the
    automation counts on."""
    return markdown.markdown(page.split("---\n", 2)[2], extensions=EXTENSIONS)


def test_no_mark_of_markdown_in_a_name_changes_the_page_of_the_automation() -> None:
    # Two patterns with ** made everything between them bold, with the tags of their
    # code in the wrong order, and a | in a name cut the row of the table.
    flow = website.Workflow(
        file="build.yml",
        name="Build | test",
        about=(),
        events={
            "push": {"branches": ["release/**", "v**"]},
            "schedule": [{"cron": "*/15 3,4 * * *"}],
        },
        jobs=("a [b](c) | d",),
        environments=("~~old~~",),
        secrets=("A_B_C",),
    )
    page = website.automation_page(
        [flow], ["a [b](c) | d"], ["repository.toml"], "Demo", "", "en", ["", ""]
    )

    text = shown(page)

    when = "every push to <code>release/**</code> or <code>v**</code>"
    cron = "on the schedule <code>*/15 3,4 * * *</code>"
    assert html.unescape(text).count(f"{when}, {cron}") == 2
    assert '<td><a href="#build">Build &#124; test</a></td>\n<td>every push' in text
    assert text.count("<td>") == 2
    assert "<li><strong>Required checks:</strong> <code>a [b](c) | d</code></li>" in (
        html.unescape(text)
    )
    assert "<strong>Environments:</strong> <code>~~old~~</code>" in html.unescape(text)
    assert "<strong>Secrets:</strong> <code>A_B_C</code>" in text


@pytest.mark.parametrize(
    ("cron", "language", "words"),
    [
        ("40 4 * * 2", "en", "every Tuesday at 04:40 America/New\\_York"),
        ("40 4 * * *", "de", "jeden Tag um 04:40 America/New\\_York"),
        ("0 6 * * MON", "en", "</code> (America/New\\_York)"),
    ],
)
def test_a_schedule_names_its_time_zone(cron: str, language: str, words: str) -> None:
    # on.schedule takes a timezone; without one, GitHub reads the cron in UTC.
    schedule = [{"cron": cron, "timezone": "America/New_York"}]
    flow = website.Workflow("a.yml", "A", (), {"schedule": schedule}, (), (), ())

    [zoned] = flow.when(language, {})

    assert zoned.endswith(words)
    assert "UTC" not in zoned


def test_the_map_of_the_website_lists_the_pages_of_every_section() -> None:
    page = website.Entry("Deep", "a/b/deep.html", f"{ADDRESS}a/b/deep.html")
    menus = {
        "en": website.Menu(
            "Demo",
            None,
            (
                website.Section("Empty"),
                website.Section("Guides", (website.Section("Inner", (page,)),)),
            ),
        )
    }

    assert website.map_of_website(menus, "en", {}, set()) == (
        "# Demo\n\nThe pages of this website, in the order of its menu.\n\n"
        f"## Guides\n\n- [Deep]({ADDRESS}a/b/deep.html)\n"
    )


@pytest.mark.parametrize(
    ("language", "late"),
    [("en", "at present usually hours late"), ("de", "derzeit meist Stunden später")],
)
def test_the_page_says_that_github_starts_a_schedule_hours_late(
    language: str, late: str
) -> None:
    # The times of the table are those of the crons, from which GitHub may start a
    # run; at present it starts them hours later, never only minutes (decision 1055).
    page = website.automation_page(
        [], [], [], "Demo", "https://github.com/owner/demo", language, ["", ""]
    )

    assert f"{website.WORDS[language]['glance intro']}\n" in page
    assert late in page
    assert "minutes late" not in page
    assert "Minuten später" not in page


# The pages of the website after a build with another generator

REPOSITORY = "https://github.com/owner/demo"


def picture(width: int = 4, height: int = 2) -> bytes:
    """A PNG of these dimensions, as the size of a picture reads them: no more than
    its signature and its header."""
    header = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\0\0\0"
    return b"\x89PNG\r\n\x1a\n\0\0\0\x0dIHDR" + header


def animation(width: int = 6, height: int = 3) -> bytes:
    """A GIF of these dimensions, as the size of a picture reads them."""
    return b"GIF89a" + width.to_bytes(2, "little") + height.to_bytes(2, "little")


def themed_page(head: str, article: str, lang: str = "en") -> str:
    """A page of Material: its head, the link to the repository and its article."""
    return (
        f'<!doctype html><html lang="{lang}" class="no-js"><head>{head}</head><body>'
        f'<a href="{REPOSITORY}" title="Go to repository" class="md-source"'
        ' data-md-component="source"><div class="md-source__icon"></div>'
        '<div class="md-source__repository">owner/demo</div></a>'
        f'<article class="md-content__inner md-typeset">{article}</article>'
        "</body></html>"
    )


def built(root: Path, *, untracked: bool = False) -> Path:
    """The checkout of a repository in root, with a screenshot that git tracks, the
    preview of the repository and a release, and its website built into root/site
    by a generator that ran no hooks: a home page, a guide with every kind of
    picture, a page that no search engine lists and a 404 page of no article."""
    shots = {"shots/a.png": picture(8, 4)}
    if untracked:
        shots["shots/new.png"] = picture()
    for name, data in shots.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    subprocess.run(
        ["git", "init", "--quiet"], cwd=root, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "add", "--", "shots/a.png"], cwd=root, check=True, capture_output=True
    )
    (root / ".github").mkdir()
    (root / website.PREVIEW).write_bytes(picture(1280, 640))
    (root / ".release-please-manifest.json").write_text(
        '{".": "1.2.0"}\n', encoding="utf-8"
    )
    docs = root / "docs"
    docs.mkdir()
    (docs / "secret.md").write_text(
        "---\ndescription: Its own.\nrobots: noindex\n---\n# Secret\n",
        encoding="utf-8",
    )
    site = root / "site"
    (site / "images").mkdir(parents=True)
    for name, data in {
        "images/p.png": picture(),
        "images/p.dark.png": picture(),
        "images/c.gif": animation(),
        "images/c.mp4": b"",
        "images/c.webp": b"",
    }.items():
        (site / name).write_bytes(data)
    description = '<meta name="description" content="The website.">'
    alternates = (
        '<link rel="alternate" href="./" hreflang="en">'
        '<link rel="alternate" href="de/" hreflang="de">'
    )
    (site / "index.html").write_text(
        themed_page(
            f'{description}{alternates}<meta property="og:image" content="card.png">',
            '<p><img src="https://img.shields.io/badge/a-b-blue" alt="A badge"></p>'
            "<p>The home page.</p>",
        ),
        encoding="utf-8",
    )
    new = '<img src="https://github.com/owner/demo/raw/main/shots/new.png" alt="N">'
    (site / "guide.html").write_text(
        themed_page(
            description,
            f'<p>The <a href="x.html">guide</a> to "it".</p>'
            '<p><img src="https://github.com/owner/demo/raw/main/shots/a.png" alt="A">'
            f"{new if untracked else ''}</p>"
            '<picture><source media="(prefers-color-scheme: dark)"'
            ' srcset="images/p.dark.png"><img src="images/p.png" alt="P"></picture>'
            '<img src="images/c.gif" alt="C">'
            '<pre class="mermaid"><code>flowchart TB</code></pre>',
        ),
        encoding="utf-8",
    )
    (site / "secret.html").write_text(
        themed_page(description, "<p>Not this.</p>"), encoding="utf-8"
    )
    (site / "404.html").write_text("<html><body>Gone</body></html>", encoding="utf-8")
    return site


def test_the_pages_of_another_generator_are_fitted_as_the_hooks_fit_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site = built(tmp_path)

    assert (
        run(
            tmp_path, "pages", "site", "--site-url", ADDRESS, "--repository", REPOSITORY
        )
        == 0
    )

    assert capsys.readouterr().out.splitlines() == [
        "3 page(s) of the website fitted.",
        "1 diagram(s) drawn live left out of the search.",
        "1 picture(s) served from the checkout.",
    ]
    home = (site / "index.html").read_text(encoding="utf-8")
    guide = (site / "guide.html").read_text(encoding="utf-8")
    secret = (site / "secret.html").read_text(encoding="utf-8")
    # The home page keeps the description of the website, loses its badges and
    # names its versions and the preview of the repository with full addresses.
    assert '<meta name="description" content="The website.">' in home
    assert "shields.io" not in home
    assert (
        f'<link rel="alternate" href="{ADDRESS}" hreflang="en">'
        f'<link rel="alternate" href="{ADDRESS}de/" hreflang="de">'
        f'<link rel="alternate" href="{ADDRESS}" hreflang="x-default">'
    ) in home
    assert "card.png" not in home
    assert (
        f'<meta property="og:image" content="{ADDRESS}{website.SERVED_PREVIEW}" />'
    ) in home
    assert '<meta property="og:image:width" content="1280" />' in home
    assert (site / website.SERVED_PREVIEW).read_bytes() == (
        tmp_path / website.PREVIEW
    ).read_bytes()
    # Every page shows the version of the latest release, and asks GitHub for
    # nothing.
    for page in (home, guide, secret):
        assert 'data-md-component="source"' not in page
        assert 'md-source__fact--version">v1.2.0</li>' in page
    # The guide describes itself and shows its pictures as the hooks do.
    assert '<meta name="description" content="The guide to \'it\'.">' in guide
    assert (
        '<img src="assets/images/repository/shots/a.png" alt="A" width="8"'
        ' height="4" fetchpriority="high">'
    ) in guide
    assert (site / "assets/images/repository/shots/a.png").read_bytes() == picture(8, 4)
    assert (
        '<img src="images/p.png#only-light" alt="P" width="4" height="2"'
        ' loading="lazy" decoding="async">'
        '<img src="images/p.dark.png#only-dark" alt="P" width="4" height="2"'
        ' loading="lazy" decoding="async">'
    ) in guide
    assert (
        '<video class="blueprint-video" src="images/c.mp4" poster="images/c.webp"'
        ' width="6" height="3" controls muted loop playsinline preload="none" loading="lazy"'
        ' aria-label="C"></video>'
    ) in guide
    assert '<pre class="mermaid" data-search-exclude>' in guide
    # A page takes its description and noindex from its front matter.
    assert '<meta name="description" content="Its own.">' in secret
    assert f"{website.UNLISTED}</head>" in secret
    # A page that is no page of the theme stays as it is.
    assert (site / "404.html").read_text(encoding="utf-8") == (
        "<html><body>Gone</body></html>"
    )

    # A second run changes nothing.
    pages = {path: path.read_bytes() for path in site.rglob("*") if path.is_file()}
    assert (
        run(
            tmp_path, "pages", "site", "--site-url", ADDRESS, "--repository", REPOSITORY
        )
        == 0
    )
    assert {
        path: path.read_bytes() for path in site.rglob("*") if path.is_file()
    } == pages
    assert capsys.readouterr().out.splitlines() == ["3 page(s) of the website fitted."]


def test_a_picture_that_git_does_not_track_fails_the_pages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site = built(tmp_path, untracked=True)

    assert run(tmp_path, "pages", "site", "--repository", REPOSITORY) == 1

    out = capsys.readouterr().out.splitlines()
    assert out[-1] == (
        "WARNING guide.md shows https://github.com/owner/demo/raw/main/shots/new.png,"
        " a file that git doesn't track in the repository, so that the picture would"
        " be missing on main: add it with git add, or correct its address."
    )
    guide = (site / "guide.html").read_text(encoding="utf-8")
    assert '<img src="https://github.com/owner/demo/raw/main/shots/new.png"' in guide
    # Without the address of the website, no page names a full address.
    home = (site / "index.html").read_text(encoding="utf-8")
    assert 'href="de/" hreflang="de"' in home
    assert "card.png" in home
    assert not (site / website.SERVED_PREVIEW).exists()


def test_the_pages_without_a_repository_on_github_keep_their_addresses(
    tmp_path: Path,
) -> None:
    site = built(tmp_path)

    assert website.fit_pages(site, tmp_path, tmp_path / "docs") == [
        "3 page(s) of the website fitted",
        "1 diagram(s) drawn live left out of the search",
    ]
    guide = (site / "guide.html").read_text(encoding="utf-8")
    assert 'src="https://github.com/owner/demo/raw/main/shots/a.png"' in guide


def test_a_picture_from_main_without_a_checkout_stays_where_it_is() -> None:
    where = website.Where("", "", "docs", {}, "owner/demo")
    url = "https://github.com/owner/demo/raw/main/shots/a.png"

    assert website.checked_out(url, where) == url
    assert where.served == {}


def test_the_front_matter_of_a_page_is_read_as_the_hooks_read_it(
    tmp_path: Path,
) -> None:
    pages = {
        "plain.md": "# Plain\n",
        "list.md": "---\n- one\n---\n# List\n",
        "broken.md": "---\ndescription: a: b\n---\n# Broken\n",
        "own.md": "---\ndescription: Own.\n---\n# Own\n",
    }
    for name, text in pages.items():
        (tmp_path / name).write_text(text, encoding="utf-8")

    assert [website.front_matter(tmp_path / name) for name in pages] == [
        {},
        {},
        {},
        {"description": "Own."},
    ]
    assert website.front_matter(tmp_path / "missing.md") == {}


def test_the_source_of_a_page_is_its_markdown_or_the_readme_of_its_folder(
    tmp_path: Path,
) -> None:
    (tmp_path / "decisions").mkdir()
    (tmp_path / "decisions/README.md").write_text("# Decisions\n", encoding="utf-8")
    (tmp_path / "kinds").mkdir()
    (tmp_path / "kinds/README.md").write_text("# Kinds\n", encoding="utf-8")
    (tmp_path / "kinds/index.md").write_text("# Kinds\n", encoding="utf-8")

    assert website.source_of("guide.html", tmp_path) == tmp_path / "guide.md"
    assert website.source_of("index.html", tmp_path) == tmp_path / "index.md"
    assert website.source_of("decisions/index.html", tmp_path) == (
        tmp_path / "decisions/README.md"
    )
    assert website.source_of("kinds/index.html", tmp_path) == (
        tmp_path / "kinds/index.md"
    )


def test_the_language_of_a_website_is_that_of_its_home_page(tmp_path: Path) -> None:
    (tmp_path / "a.html").write_text('<html lang="de">', encoding="utf-8")
    (tmp_path / "b.html").write_text("<html>", encoding="utf-8")
    (tmp_path / "c.html").write_text("<p>", encoding="utf-8")

    assert [
        website.language_of(tmp_path / name)
        for name in ("a.html", "b.html", "c.html", "d.html")
    ] == ["de", "", "", ""]


# The menu of llms.txt from the nav of mkdocs.yml


def page(site: Path, path: str, heading: str, description: str = "") -> None:
    """A page of the website at path, with its first heading and the description in
    its head."""
    meta = f'<meta name="description" content="{description}">' if description else ""
    (site / path).parent.mkdir(parents=True, exist_ok=True)
    (site / path).write_text(
        f"<html><head>{meta}</head><body><h1>{heading}</h1></body></html>",
        encoding="utf-8",
    )


def test_the_menu_of_each_language_comes_from_the_nav(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/base.yml").write_text(
        "theme:\n  name: material\n  language: en\n"
        "plugins:\n  search: {}\n  i18n:\n    enabled: false\n"
        "markdown_extensions:\n  emoji: !!python/name:material.extensions.emoji.twemoji\n",
        encoding="utf-8",
    )
    (tmp_path / "mkdocs.yml").write_text(
        "INHERIT: .github/base.yml\n"
        "site_name: Demo\n"
        "site_description: The demo.\n"
        "site_url: !ENV [SITE, 'x']\n"
        "plugins:\n"
        "  i18n:\n"
        "    enabled: true\n"
        "    languages:\n"
        "      - locale: en\n        name: English\n        default: true\n"
        "      - locale: de\n        name: Deutsch\n"
        "        site_description: Die Demo.\n"
        "        nav_translations:\n          Guides: Anleitungen\n"
        "      - locale: fr\n        name: Français\n        build: false\n"
        "nav:\n"
        "  - Home: index.md\n"
        "  - Guides:\n"
        "      - guide.md\n"
        "      - Missing: missing.md\n"
        "      - GitHub: https://github.com/owner/demo\n"
        "  - Decisions: decisions/README.md\n"
        "  - Security: security.md\n",
        encoding="utf-8",
    )
    site = tmp_path / "site"
    page(site, "index.html", "Demo", "The demo.")
    page(site, "guide.html", "The <em>guide</em> &amp; more", "How to.")
    page(site, "decisions/index.html", "Decisions")
    page(site, "security.html", "Security", "Safe.")
    page(site, "automation.html", "Automation", "The workflows.")
    page(site, "de/index.html", "Demo", "Die Demo.")
    page(site, "de/guide.html", "Die Anleitung", "Wie.")
    (site / "de/decisions").mkdir(parents=True)
    (site / "de/decisions/index.html").write_text("<p>No heading</p>", encoding="utf-8")

    assert (
        run(tmp_path, "finish", "site", "--site-url", ADDRESS, "--nav", "mkdocs.yml")
        == 0
    )

    assert (
        capsys.readouterr().out.splitlines()[-1] == "llms.txt maps the menu of en, de."
    )
    assert (site / "llms.txt").read_text(encoding="utf-8") == (
        "# Demo\n\n> The demo.\n\n"
        "The pages of this website, in the order of its menu, each with its page in"
        " Deutsch where there is one.\n\n"
        "## Pages\n\n"
        f"- [Home]({ADDRESS}index.html): Deutsch: [Home]({ADDRESS}de/index.html)\n"
        f"- [Security]({ADDRESS}security.html): Safe.\n"
        f"- [Automation]({ADDRESS}automation.html): The workflows.\n\n"
        "## Guides\n\n"
        f"- [The guide & more]({ADDRESS}guide.html): How to. Deutsch: [Die Anleitung]"
        f"({ADDRESS}de/guide.html)\n"
    )


def test_a_configuration_without_a_nav_gives_no_menu(tmp_path: Path) -> None:
    (tmp_path / "mkdocs.yml").write_text("site_name: Demo\n", encoding="utf-8")
    (tmp_path / "list.yml").write_text("- a\n", encoding="utf-8")

    assert (
        website.menus_of(
            website.read_config(tmp_path / "mkdocs.yml"), tmp_path, ADDRESS
        )
        is None
    )
    assert website.read_config(tmp_path / "list.yml") == {}


def test_a_menu_in_one_language_takes_the_language_of_the_theme(tmp_path: Path) -> None:
    page(tmp_path, "index.html", "Start")
    config = {
        "site_name": "Demo",
        "theme": {"language": "de"},
        "plugins": ["search", {"i18n": {"enabled": False}}],
        "nav": ["index.md"],
    }

    menus = website.menus_of(config, tmp_path, ADDRESS)

    assert menus == (
        {
            "de": website.Menu(
                "Demo",
                None,
                (website.Entry("Start", "index.html", f"{ADDRESS}index.html"),),
            )
        },
        "de",
        {},
    )


def test_the_plugins_of_a_configuration_are_read_in_both_forms() -> None:
    assert website.plugin_of({"plugins": ["search", {"i18n": {"a": 1}}]}, "i18n") == {
        "a": 1
    }
    assert website.plugin_of({"plugins": ["search", "i18n"]}, "i18n") == {}
    assert website.plugin_of({"plugins": {"i18n": None}}, "i18n") == {}
    assert website.plugin_of({"plugins": {"i18n": {"enabled": False}}}, "i18n") is None
    assert website.plugin_of({"plugins": {"search": {}}}, "i18n") is None
    assert website.plugin_of({}, "i18n") is None


def test_the_page_of_the_automation_joins_a_menu_after_the_security_design() -> None:
    nav: list[Any] = ["index.md", {"Reference": ["a.md", {"Security": "security.md"}]}]
    website.add_to_menu(nav, "automation.md")
    assert nav == [
        "index.md",
        {"Reference": ["a.md", {"Security": "security.md"}, "automation.md"]},
    ]
    assert website.listed_in(nav, "automation.md")
    other = ["index.md", {"More": ["b.md"]}]
    website.add_to_menu(other, "automation.md")
    assert other == ["index.md", {"More": ["b.md"]}, "automation.md"]
    assert not website.listed_in({"More": ["b.md"]}, "automation.md")


@pytest.mark.parametrize(
    ("condition", "here"),
    [
        ("github.repository != 'owner/demo'", False),
        ("${{ github.repository != 'Owner/Demo' }}", False),
        # One condition of several that all have to hold, as for a job that doesn't run
        # after a merge either.
        ("github.event_name != 'push' && github.repository != 'owner/demo'", False),
        # Any of them is enough here, and the repository is another one there.
        ("github.event_name != 'push' || github.repository != 'owner/demo'", True),
        ("github.event_name != 'push' && github.repository != 'owner/other'", True),
        ("github.event_name != 'push'", True),
        (None, True),
    ],
)
def test_a_job_that_asks_for_another_repository_beside_more_runs_not_here(
    condition: str | None, here: bool
) -> None:
    assert website.idle({"job": {"if": condition}}, "owner/demo") is not here
