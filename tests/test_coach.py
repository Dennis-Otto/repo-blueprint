"""Tests of the PR coach: the explanations of the checks, the summary and the
annotation of a check that fails, and the one comment on a pull request, against a
simulated GitHub with the recorded answers of its API for a pull request from a fork.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shlex
import subprocess
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from shared import set_up_of
from shell import BASH

import blueprint.coach
from blueprint import cli
from blueprint.coach import (
    BOT,
    DRAFT_HEADLINE,
    FIX_HEADLINE,
    MARKER,
    PASSING_TITLE,
    TITLE_PARTS,
    Catalog,
    CatalogError,
    Entry,
    Part,
    ReportEntry,
    Run,
    Unverified,
    annotation,
    check_steps,
    clean,
    code,
    corrected_title,
    escape_data,
    escape_property,
    fence,
    final_steps,
    find_pull,
    html_code,
    link,
    missing,
    plain,
    report,
    required_checks,
    suggest_title,
    summary,
    undeclared,
    unverified_commits,
)
from blueprint.github import Api, GitHubError

ROOT = Path(__file__).parents[1]
REPO = "Dennis-Otto/demo"
RECORDED = json.loads((ROOT / "tests/data/coach.json").read_text(encoding="utf-8"))
SHA = RECORDED["event"]["workflow_run"]["head_sha"]
# The pattern of the check of the title, as the workflow has it.
TITLE = re.search(
    r"pattern='(\^\(feat.+?)'\n",
    (ROOT / ".github/workflows/pull-request-title.yml").read_text(encoding="utf-8"),
)
assert TITLE


def catalog() -> Catalog:
    return Catalog.load(ROOT)


def write(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


ENTRY = """
title = "The thing"
problem = "It broke."
why = "It matters."
fix = "Mend it."
autofix = "Only a person mends it."
"""
# A step of the blueprint's catalog says whether it can pass when it runs again.
STEP = f"{ENTRY}rerun = false\n"


# ---------------------------------------------------------------- the explanations


def test_the_blueprint_explains_every_required_check_and_every_step() -> None:
    explained = catalog()
    checks = required_checks(ROOT)
    steps = check_steps(ROOT)

    assert "lint" in checks
    assert steps[:2] == ["Tools", "Text files"]
    assert "Website" in steps
    # The last one, within its if, as scripts/check.sh runs it only with a
    # scripts/check-project.sh.
    assert steps[-1] == "Checks of this project"
    assert missing(explained, checks, steps) == []
    assert cli.main(["coach", "verify"], root=ROOT) == 0
    # Each link of them leads to a section of the contributing guide.
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#+ (.+)$", contributing, re.M)
    }
    used = [explained.check(name) for name in checks]
    used += [explained.step(name) for name in steps]
    for entry in used:
        assert entry
        if entry.docs.startswith("CONTRIBUTING.md#"):
            assert entry.docs.removeprefix("CONTRIBUTING.md#") in anchors, entry.key


def test_every_explanation_says_what_why_and_how(
    capsys: pytest.CaptureFixture[str],
) -> None:
    explained = catalog()
    contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#+ (.+)$", contributing, re.M)
    }
    for entry in [*explained.checks.values(), *explained.steps.values()]:
        # Whole sentences, which end with a full stop or lead to the commands.
        for text in (entry.problem, entry.why, entry.fix):
            assert text[-1] in ".:", (entry.key, text)
        assert entry.fix.endswith(":") == bool(entry.commands), entry.key
        if entry.docs.startswith("CONTRIBUTING.md#"):
            assert entry.docs.split("#")[1] in anchors, entry.key
        else:
            assert entry.docs.startswith("https://") or not entry.docs, entry.key
    # Each check has a title of its own, which names it in the summary.
    titles = [entry.title for entry in explained.checks.values()]
    assert len(titles) == len(set(titles))
    capsys.readouterr()


def test_a_check_and_a_step_without_an_explanation_fail_the_verification(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, ".github/checks.toml", f'[check.lint]{ENTRY}[step."Ruff"]{STEP}')
    write(tmp_path, ".github/repository.toml", '[branch]\nrequired_checks = ["lint"]\n')
    write(
        tmp_path,
        ".github/repository.project.toml",
        '[branch]\nrequired_checks = ["e2e (Firefox)", "lint"]\n',
    )
    write(tmp_path, "scripts/check.sh", 'step "Ruff"\nstep "Mypy"\nstep "$x"\n')

    assert required_checks(tmp_path) == ["lint", "e2e (Firefox)"]
    assert check_steps(tmp_path) == ["Ruff", "Mypy"]
    assert cli.main(["coach", "verify"], root=tmp_path) == 1
    error = capsys.readouterr().err
    assert "the check e2e (Firefox) has no explanation" in error
    assert "the step Mypy of scripts/check.sh has no explanation" in error
    assert "add it to .github/checks.project.toml" in error

    # The project explains its own check and step.
    write(
        tmp_path,
        ".github/checks.project.toml",
        f'[check."e2e (*)"]{ENTRY}[step.Mypy]{ENTRY}',
    )
    assert cli.main(["coach", "verify"], root=tmp_path) == 0
    assert "is explained" in capsys.readouterr().out


def test_a_step_within_an_if_needs_its_explanation_too(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, ".github/checks.toml", f"[step.Ruff]{STEP}")
    # As scripts/check.sh runs the checks of a project: indented, by blanks or a tab.
    write(
        tmp_path,
        "scripts/check.sh",
        'step "Ruff"\nif [[ -f scripts/check-project.sh ]]; then\n'
        '  step "Checks of this project"\n  bash scripts/check-project.sh\nfi\n'
        'if true; then\n\tstep "Tabbed"\n  step "$name"\n  # step "Comment"\nfi\n'
        "echo 'step \"Echoed\"'\n",
    )

    assert check_steps(tmp_path) == ["Ruff", "Checks of this project", "Tabbed"]
    assert cli.main(["coach", "verify"], root=tmp_path) == 1
    error = capsys.readouterr().err
    assert "the step Checks of this project of scripts/check.sh has no explanation" in (
        error
    )
    assert "the step Tabbed of scripts/check.sh has no explanation" in error

    write(
        tmp_path,
        ".github/checks.project.toml",
        f'[step."Checks of this project"]{ENTRY}[step.Tabbed]{ENTRY}',
    )
    assert cli.main(["coach", "verify"], root=tmp_path) == 0


def test_nothing_to_explain_without_the_files(tmp_path: Path) -> None:
    empty = Catalog.load(tmp_path)

    assert empty.checks == {}
    assert empty.steps == {}
    assert required_checks(tmp_path) == []
    assert check_steps(tmp_path) == []


def test_the_explanations_of_the_project_win(tmp_path: Path) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        f'[check."check (*)"]{ENTRY}[check.docs]{ENTRY}[step.Ruff]{ENTRY}',
    )
    write(
        tmp_path,
        ".github/checks.project.toml",
        '[check.docs]\ntitle = "Our docs"\nproblem = "P."\nwhy = "W."\nfix = """Run\n'
        '  it:"""\ncommands = ["make docs"]\ndocs = "https://example.com/"\n'
        '[step.Ruff]\ntitle = "Lint"\nproblem = "P."\nwhy = "W."\nfix = "F."\n'
        f'[check."check (e2e*)"]{ENTRY}',
    )
    explained = Catalog.load(tmp_path)

    docs = explained.check("docs")
    assert docs == Entry(
        "docs",
        "Our docs",
        "P.",
        "W.",
        "Run it:",
        ("make docs",),
        "https://example.com/",
    )
    assert explained.step("Ruff") == Entry("Ruff", "Lint", "P.", "W.", "F.")
    # The name of a check that a pattern matches, and none that nothing explains.
    pattern = explained.check("check (python)")
    assert pattern is not None
    assert pattern.key == "check (*)"
    # A pattern of the project wins over one of the blueprint that matches too.
    e2e = explained.check("check (e2e Firefox)")
    assert e2e is not None
    assert e2e.key == "check (e2e*)"
    assert explained.check("checks") is None
    assert explained.step("Mypy") is None


def test_a_step_is_its_own_title(tmp_path: Path) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        '[step.Ruff]\nproblem = "P."\nwhy = "W."\nfix = "F."\n',
    )

    assert Catalog.load(tmp_path).steps["Ruff"].title == "Ruff"


def test_an_explanation_names_the_paths_that_its_fixes_write(tmp_path: Path) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        f"[check.lint]{ENTRY}writes = ['**/*.md', 'docs/?.txt']\n[check.docs]{ENTRY}",
    )

    catalog = Catalog.load(tmp_path)

    assert catalog.checks["lint"].writes == ("**/*.md", "docs/?.txt")
    # One that names none leaves it to the default of the fix bot.
    assert catalog.checks["docs"].writes is None


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("[check]\nlint = 1\n", "[check.'lint'] is no table"),
        ("check = 1\n", "check is no table of tables"),
        ("[other]\n", "has unknown tables: other"),
        (f"[check.lint]{ENTRY}color = 1\n", "has unknown keys: color"),
        (
            '[check.lint]\ntitle = "T"\nproblem = " "\nwhy = "W"\nfix = "F"\n',
            "needs the text problem",
        ),
        ('[check.lint]\nproblem = "P"\nwhy = "W"\nfix = "F"\n', "needs the text title"),
        (f"[check.lint]{ENTRY}commands = 'make'\n", "commands that are no list"),
        (f"[check.lint]{ENTRY}commands = [1]\n", "commands that are no list"),
        (f"[check.lint]{ENTRY}docs = 1\n", "docs that are no link"),
        (f"[check.lint]{ENTRY}writes = '**'\n", "a writes that is no list of globs"),
        (f"[check.lint]{ENTRY}writes = []\n", "a writes that is no list of globs"),
        (f"[check.lint]{ENTRY}writes = [1]\n", "a writes that is no list of globs"),
        *(
            (f"[check.lint]{ENTRY}writes = ['{glob}']\n", "a writes that is no list")
            for glob in ("/etc/x", "docs/", "../x", "docs/./x", "a\\b", "a//b", "")
        ),
        # Only a step says whether it can pass when it runs again, true or false.
        (
            f"[check.lint]{ENTRY}rerun = false\n",
            "has a rerun that is not true or false",
        ),
        (f"[step.Ruff]{ENTRY}rerun = 'no'\n", "has a rerun that is not true or false"),
        (f"[step.Ruff]{ENTRY}rerun = 0\n", "of a step of scripts/check.sh"),
        ("[check.lint\n", ".github/checks.toml: "),
    ],
)
def test_an_incomplete_explanation_is_an_error(
    tmp_path: Path, text: str, error: str
) -> None:
    write(tmp_path, ".github/checks.toml", text)

    with pytest.raises(CatalogError, match=re.escape(error)):
        Catalog.load(tmp_path)


def test_the_parts_that_workflows_add_to_the_report(tmp_path: Path) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        '[report.website-pictures]\ntitle = "Pictures of the website"\n'
        '[report.card-size]\ntitle = "Not this one"\n',
    )
    write(
        tmp_path,
        ".github/checks.project.toml",
        '[report.card-size]\ntitle = """The size\n  of the card"""\nabout = """What '
        'the card\n  weighs."""\nreplaces = "<!-- card-size -->"\n'
        '[report.visual]\ntitle = "Visual tests"\n',
    )

    reports = Catalog.load(tmp_path).reports

    # The project's first, in the order of its catalog, and they win.
    assert list(reports) == ["card-size", "visual", "website-pictures"]
    assert reports["card-size"] == ReportEntry(
        "card-size",
        "The size of the card",
        "What the card weighs.",
        "<!-- card-size -->",
    )
    assert reports["visual"] == ReportEntry("visual", "Visual tests")
    assert Catalog.load(ROOT).reports == {}


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("report = 1\n", "report is no table of tables"),
        ("[report]\nsize = 1\n", "[report.'size'] is no table"),
        ('[report.Size]\ntitle = "T"\n', "needs a name of lowercase letters"),
        ('[report.size-]\ntitle = "T"\n', "needs a name of lowercase letters"),
        (f'[report.{"a" * 41}]\ntitle = "T"\n', "needs a name of lowercase letters"),
        ('[report.size]\ntitle = "T"\ncolor = 1\n', "has unknown keys: color"),
        ('[report.size]\ntitle = " "\n', "needs the text title"),
        ("[report.size]\nabout = 'A'\n", "needs the text title"),
        ('[report.size]\ntitle = "T"\nabout = 1\n', "has an about that is no text"),
        ('[report.size]\ntitle = "T"\nreplaces = 1\n', "replaces no marker"),
        ('[report.size]\ntitle = "T"\nreplaces = 0\n', "replaces no marker"),
        ('[report.size]\ntitle = "T"\nreplaces = "size"\n', "replaces no marker"),
        (
            '[report.size]\ntitle = "T"\nreplaces = "<!-- a --> @b <!-- c -->"\n',
            "replaces no marker",
        ),
        ('[report.size]\ntitle = "T"\nreplaces = "<!-- a --> b -->"\n', "no marker"),
        ('[report.size]\ntitle = "T"\nreplaces = "<!-- -->"\n', "replaces no marker"),
        ('[report.size]\ntitle = "T"\nreplaces = "<!--  -->"\n', "replaces no marker"),
        # The coach's own, which would delete its comment once it wrote it.
        (f'[report.size]\ntitle = "T"\nreplaces = "{MARKER}"\n', "replaces no marker"),
    ],
)
def test_an_incomplete_part_of_the_report_is_an_error(
    tmp_path: Path, text: str, error: str
) -> None:
    write(tmp_path, ".github/checks.project.toml", text)

    with pytest.raises(CatalogError, match=re.escape(error)):
        Catalog.load(tmp_path)


def test_more_parts_of_the_report_than_the_coach_shows_are_an_error(
    tmp_path: Path,
) -> None:
    # Those of the blueprint come last; none goes unseen without a word.
    write(tmp_path, ".github/checks.toml", '[report.five]\ntitle = "5"\n')
    tables = "".join(f'[report.p{n}]\ntitle = "{n}"\n' for n in range(4))
    write(tmp_path, ".github/checks.project.toml", tables)

    with pytest.raises(CatalogError, match=r"declare 5 parts of the report"):
        Catalog.load(tmp_path)


def test_every_explanation_says_how_it_fixes_itself_or_why_it_cannot() -> None:
    explained = catalog()

    assert undeclared(explained) == []
    for entry in [*explained.checks.values(), *explained.steps.values()]:
        assert bool(entry.autofix) != bool(entry.manual), entry.key
        # A reason is a whole sentence; a command of the blueprint is run by it.
        assert not entry.manual or entry.manual.endswith("."), entry.key
        for command in entry.autofix:
            assert "python3" not in command, (entry.key, command)
    fixed = [key for key, entry in explained.steps.items() if entry.autofix]
    assert fixed == [
        # Of the blueprint alone, by its .github/checks.project.toml, which comes first.
        "Tests, with every line and branch covered",
        "Text files",
        "Pages in one column",
        "Markdown",
        "Files of the project",
        "Changelog fragments",
        "Records of decisions",
        "Accepted advisories",
        "Answers for bestpractices.dev",
        "Lock files",
        "Lock files match their sources",
        "Translations",
        "Version",
        "Ruff",
        "Composer",
        "Coding standard",
        "Psalm",
        "Package lock",
        "Lint and format",
    ]
    markdown = explained.check("markdown")
    assert markdown
    assert markdown.autofix == ("bash scripts/markdownlint.sh --fix",)


def test_an_explanation_without_its_autofix_fails_the_verification(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    silent = ENTRY.replace('autofix = "Only a person mends it."\n', "")
    write(tmp_path, ".github/checks.toml", f"[check.lint]{silent}[step.Ruff]{STEP}")
    write(tmp_path, "scripts/check.sh", 'step "Ruff"\n')

    assert undeclared(Catalog.load(tmp_path)) == ["the check lint"]
    assert cli.main(["coach", "verify"], root=tmp_path) == 1
    assert capsys.readouterr().err == (
        "blueprint.py: the explanation of the check lint has no autofix: the commands "
        "that fix what it finds, or the reason why no command can\n"
    )
    write(tmp_path, ".github/checks.toml", f"[check.lint]{silent}")
    assert undeclared(Catalog.load(tmp_path)) == ["the check lint"]
    write(tmp_path, ".github/checks.toml", f"[step.Mypy]{silent}")
    assert undeclared(Catalog.load(tmp_path)) == ["the step Mypy of scripts/check.sh"]


def test_each_step_of_the_blueprint_says_whether_it_can_pass_when_it_runs_again() -> (
    None
):
    explained = catalog()

    # A new step of .github/checks.toml can't slip past the flaky-test bot.
    assert explained.unmarked == ()
    final = final_steps(explained)
    # The steps of the runs that ran again in vain from 10 to 17 November 2026, and
    # others that only read the files of the commit.
    for step in (
        "Text files",
        "Files of the project",
        "Psalm",
        "Ruff",
        "Mypy",
        "Lock files",
        "Changelog fragments",
        "Explanations of the checks",
        "Answers for bestpractices.dev",
    ):
        assert step in final, step
    # What downloads, starts a browser or runs tests can pass when it runs again: an
    # outage of Packagist (curl error 28) or of PyPI for uv, or a flaky test.
    for step in (
        "Composer",
        "Lock files match their sources",
        "Package lock",
        "App metadata",
        "Markdown",
        "Image",
        "Accessibility check",
        "Website",
        "Tests, with every line and branch covered",
        "Tests, with every line covered",
        "Tests, with every line, branch and function covered",
        "Checks of this project",
    ):
        assert step not in final, step


def test_a_step_of_the_project_may_leave_out_whether_it_can_pass_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        f"[step.Ruff]{STEP}[step.Tests]{ENTRY}rerun = true\n[step.Psalm]{STEP}",
    )
    # The project's explanation of Psalm wins, and says nothing: Psalm runs again.
    write(
        tmp_path,
        ".github/checks.project.toml",
        f"[step.Psalm]{ENTRY}[step.Demo]{ENTRY}",
    )
    write(tmp_path, "scripts/check.sh", 'step "Ruff"\nstep "Tests"\nstep "Demo"\n')

    explained = Catalog.load(tmp_path)

    assert explained.unmarked == ()
    assert final_steps(explained) == ["Ruff"]
    assert cli.main(["coach", "verify"], root=tmp_path) == 0
    capsys.readouterr()
    assert cli.main(["coach", "final-steps"], root=tmp_path) == 0
    assert capsys.readouterr().out == "Ruff\n"


def test_a_step_of_the_blueprint_that_doesnt_say_fails_the_verification(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, ".github/checks.toml", f"[step.Ruff]{STEP}[step.Mypy]{ENTRY}")
    write(tmp_path, "scripts/check.sh", 'step "Ruff"\nstep "Mypy"\n')

    assert Catalog.load(tmp_path).unmarked == ("Mypy",)
    assert cli.main(["coach", "verify"], root=tmp_path) == 1
    assert capsys.readouterr().err == (
        "blueprint.py: the step Mypy of .github/checks.toml doesn't say in rerun "
        "whether it can pass when it runs again without a change: true for one that "
        "downloads or runs tests, false for one that can't\n"
    )
    # A catalog that can't be read names no step, and fails.
    write(tmp_path, ".github/checks.toml", "[step.Ruff\n")
    assert cli.main(["coach", "final-steps"], root=tmp_path) == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("autofix", "commands", "manual"),
    [
        (
            '["ruff format .", "ruff check --fix ."]',
            ("ruff format .", "ruff check --fix ."),
            "",
        ),
        ('"""Only a person\nknows."""', (), "Only a person knows."),
    ],
)
def test_an_autofix_is_commands_or_a_reason(
    tmp_path: Path, autofix: str, commands: tuple[str, ...], manual: str
) -> None:
    text = ENTRY.replace('"Only a person mends it."', autofix)
    write(tmp_path, ".github/checks.toml", f"[check.lint]{text}")

    entry = Catalog.load(tmp_path).check("lint")

    assert entry
    assert (entry.autofix, entry.manual, entry.declared) == (commands, manual, True)


@pytest.mark.parametrize("autofix", ["[]", '[""]', "[1]", '" "', "3", "{}"])
def test_an_autofix_of_nothing_is_an_error(tmp_path: Path, autofix: str) -> None:
    text = ENTRY.replace('"Only a person mends it."', autofix)
    write(tmp_path, ".github/checks.toml", f"[check.lint]{text}")

    with pytest.raises(CatalogError, match="has an autofix that is neither a list"):
        Catalog.load(tmp_path)


# ---------------------------------------------------------------- the summary of a check


def test_a_check_that_fixes_itself_says_so() -> None:
    ruff = catalog().step("Ruff")
    mypy = catalog().step("Mypy")
    assert ruff
    assert mypy

    assert (
        "\n\n**It fixes itself:** after the checks, the fix bot commits the fix onto a "
        "branch of this repository, and suggests it at its lines on a pull request "
        "from a fork.\n\n**How to fix it:**"
    ) in summary(ruff, step=True, url="")
    assert "It fixes itself" not in summary(mypy, step=True, url="")


def test_the_summary_of_a_failed_check() -> None:
    dco = catalog().check("dco")
    assert dco is not None

    text = summary(dco, step=False, url=link(dco.docs, REPO))

    assert text.startswith("### PR coach: The sign-off of every commit\n\n")
    assert "**What is wrong:** A commit lacks the line" in text
    assert "**Why it matters:** With the sign-off" in text
    assert "```sh\ngit commit --amend --signoff --no-edit\n" in text
    assert text.endswith(
        "More: [CONTRIBUTING.md#requirements-for-changes]"
        f"(https://github.com/{REPO}/blob/HEAD/CONTRIBUTING.md#requirements-for-changes)\n"
    )


def test_the_summary_of_a_step_without_commands_or_a_link() -> None:
    entry = Entry("Version", "Version", "P.", "W.", "F.")

    assert summary(entry, step=True, url="") == (
        "### PR coach: Version (scripts/check.sh)\n\n"
        "**What is wrong:** P.\n\n**Why it matters:** W.\n\n**How to fix it:** F.\n"
    )
    assert plain(entry, step=True) == (
        "PR coach: Version (scripts/check.sh)\n"
        "  What is wrong: P.\n  Why it matters: W.\n  How to fix it: F.\n"
    )


def test_the_terminal_breaks_a_line_only_at_a_space() -> None:
    entry = Entry("Version", "Version", f"{'x ' * 30}`--fix-the-lock-file`", "W.", "F.")

    # An option or the name of a file stays whole, so that it can be copied.
    assert "x\n    `--fix-the-lock-file`\n" in plain(entry, step=True)


def test_a_link_leads_to_github_or_stays_as_it_is() -> None:
    assert link("CONTRIBUTING.md#checks", "o/r") == (
        "https://github.com/o/r/blob/HEAD/CONTRIBUTING.md#checks"
    )
    assert link("CONTRIBUTING.md#checks", "o/r", "https://ghe.example") == (
        "https://ghe.example/o/r/blob/HEAD/CONTRIBUTING.md#checks"
    )
    assert link("CONTRIBUTING.md#checks", None) == "CONTRIBUTING.md#checks"
    assert link("https://reuse.software/", "o/r") == "https://reuse.software/"
    assert link("", "o/r") == ""
    reuse = catalog().check("reuse")
    assert reuse is not None
    assert summary(reuse, False, link(reuse.docs, "o/r")).endswith(
        "More: [https://reuse.software/tutorial/](https://reuse.software/tutorial/)\n"
    )


def test_the_annotation_keeps_its_title_and_lines() -> None:
    entry = Entry("x", "A: b, c", "100% broken.", "W.", "Run:", ("a\r", "b"))

    line = annotation(entry, step=False)

    assert line == (
        "::error title=PR coach%3A A%3A b%2C c::100%25 broken.%0AHow to fix it: Run:%0Aa%0D%0Ab"
    )
    # A step's is a notice, which the errors of its tools can't push out.
    assert annotation(entry, step=True).startswith(
        "::notice title=PR coach%3A x (scripts/check.sh)::100%25 broken."
    )
    assert escape_data("50%\n") == "50%25%0A"
    assert escape_property("a:b,c") == "a%3Ab%2Cc"


def test_an_explanation_keeps_its_paragraphs_and_its_lists() -> None:
    table = {
        "title": "T",
        "problem": "One\nline - not a list.",
        "why": "W.",
        "fix": "First,\nwrapped.\n\n- An item,\n  wrapped.\n- Another\n\n\nLast:\n",
    }

    entry = Entry.parse("check", "x", table, "c.toml")

    assert entry.problem == "One line - not a list."
    assert entry.fix == "First, wrapped.\n\n- An item, wrapped.\n- Another\n\nLast:"
    # A comment shows the list, and so does the terminal, each line below the label.
    assert (
        "**How to fix it:** First, wrapped.\n\n- An item, wrapped.\n- Another\n\nLast:\n"
    ) in summary(entry, step=False, url="")
    assert plain(entry, step=False).endswith(
        "  How to fix it: First, wrapped.\n\n  - An item, wrapped.\n  - Another\n\n"
        "  Last:\n"
    )


def test_a_block_of_commands_that_its_lines_cannot_close() -> None:
    assert fence("sh", ["echo ```"]) == "````sh\necho ```\n````"
    assert fence("sh", ["echo"]) == "```sh\necho\n```"


def test_explain_shows_the_fix_in_the_terminal(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)

    assert cli.main(["coach", "explain", "--step", "Ruff"], root=ROOT) == 0

    out = capsys.readouterr().out
    assert out.startswith("PR coach: Ruff (scripts/check.sh)\n  What is wrong:")
    assert "\n      ruff check --fix .\n      ruff format .\n" in out
    assert "  More: CONTRIBUTING.md#coding-standards\n" in out
    assert "::error" not in out


def test_explain_writes_the_summary_and_the_annotation_in_the_ci(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "summary.md"
    target.write_text("Before.\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")

    assert cli.main(["coach", "explain", "markdown"], root=ROOT) == 0

    out = capsys.readouterr().out
    assert (
        "\n::error title=PR coach%3A The Markdown of the documents::A Markdown" in out
    )
    written = target.read_text(encoding="utf-8")
    assert written.startswith("Before.\n### PR coach: The Markdown of the documents\n")
    assert (
        f"(https://github.com/{REPO}/blob/HEAD/CONTRIBUTING.md#coding-standards)"
        in written
    )
    # The commands name the repository of the run, also for a pull request from a fork.
    assert cli.main(["coach", "explain", "dco"], root=ROOT) == 0
    out = capsys.readouterr().out
    assert f"\n      git fetch https://github.com/{REPO}.git main\n" in out
    assert f"%0Agit fetch https://github.com/{REPO}.git main%0A" in out


def test_explain_explains_each_check_that_failed_in_a_job_of_several(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)

    # As the job lint passes the linters that failed.
    arguments = ["coach", "explain", "lint", "--parts", "markdown", "dco"]
    assert cli.main(arguments, root=ROOT) == 0

    out = capsys.readouterr().out
    # Each annotation names the check whose job ran it, by which the report finds it.
    assert (
        "\n::error title=PR coach%3A The Markdown of the documents (in lint)::" in out
    )
    assert "\n::error title=PR coach%3A The sign-off of every commit (in lint)::" in out
    assert "PR coach: The linters" not in out
    written = target.read_text(encoding="utf-8")
    assert written.startswith("### PR coach: The Markdown of the documents (in lint)\n")
    assert "\n### PR coach: The sign-off of every commit (in lint)\n" in written
    assert written.count("### PR coach: ") == 2

    # When none of them failed, but a step before them, the check explains itself.
    assert cli.main(["coach", "explain", "lint", "--parts"], root=ROOT) == 0
    out = capsys.readouterr().out
    assert "\n::error title=PR coach%3A The linters::" in out
    assert "(in lint)" not in out


def test_explain_names_what_it_cannot_explain(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))

    assert cli.main(["coach", "explain", "e2e"], root=ROOT) == 0
    assert cli.main(["coach", "explain", "--step", "Lint"], root=ROOT) == 0

    out = capsys.readouterr().out
    assert "no explanation of the check e2e yet" in out
    assert "no explanation of the step Lint of scripts/check.sh yet" in out
    assert "::error" not in out
    assert "Explain it in .github/checks.project.toml" in target.read_text(
        encoding="utf-8"
    )


def test_explain_reports_a_broken_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, ".github/checks.toml", "[check.lint]\n")

    assert cli.main(["coach", "explain", "lint"], root=tmp_path) == 2
    assert "needs the text title" in capsys.readouterr().err


# ---------------------------------------------------------------- scripts/check.sh


def run_a_step(
    tmp_path: Path, script: str, *, failing: str
) -> subprocess.CompletedProcess[str]:
    """The set-up of scripts/check.sh, with the trap of the coach, and a step that
    passes, then one that fails as given, in a repository whose blueprint.py only
    says how it was called."""
    check = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    setup = set_up_of(check)
    write(
        tmp_path,
        "scripts/check.sh",
        f'{setup}step "Ruff"\ntrue\nstep "Mypy"\n{failing}\n',
    )
    write(tmp_path, script, "import sys\nprint('explained', *sys.argv[1:])\n")
    assert BASH
    return subprocess.run(
        [BASH, "scripts/check.sh"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.parametrize("script", [".github/blueprint.py", "blueprint.py"])
def test_the_checks_explain_the_step_that_failed(tmp_path: Path, script: str) -> None:
    result = run_a_step(tmp_path, script, failing="exit 3")

    assert result.returncode == 3
    assert result.stdout.endswith("== Mypy\nexplained coach explain --step Mypy\n")
    assert "Ruff\nexplained" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_checks_explain_a_command_that_failed(tmp_path: Path) -> None:
    result = run_a_step(tmp_path, ".github/blueprint.py", failing="false")

    assert result.returncode == 1
    assert "explained coach explain --step Mypy" in result.stdout


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_checks_that_pass_explain_nothing(tmp_path: Path) -> None:
    result = run_a_step(tmp_path, ".github/blueprint.py", failing="true")

    assert result.returncode == 0
    assert "explained" not in result.stdout


def check_the_text_files(
    tmp_path: Path, files: dict[str, bytes], *, ci: bool
) -> subprocess.CompletedProcess[str]:
    """The step Text files of scripts/check.sh, in a repository with these files."""
    check = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    steps = check[check.index('step "Text files"') : check.index('step "Version"')]
    write(tmp_path, "scripts/check.sh", set_up_of(check) + steps)
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("GITHUB_")
    }
    if ci:
        environment["GITHUB_ACTIONS"] = "true"
    assert BASH
    return subprocess.run(
        [BASH, "scripts/check.sh"],
        cwd=tmp_path,
        capture_output=True,
        encoding="utf-8",
        env=environment,
        check=False,
    )


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_ci_shows_each_problem_of_a_text_file_at_its_line(tmp_path: Path) -> None:
    files = {
        "spaces.txt": b"one\ntwo \nthree\n",
        "crlf.md": b"one\r\ntwo\r\n",
        "end, 100%.txt": b"one\ntwo",
        "clean.txt": b"one\n",
    }

    result = check_the_text_files(tmp_path, files, ci=True)

    assert result.returncode == 1
    lines = result.stdout.splitlines()
    # The log says what it said before, and the annotation adds the line.
    assert "spaces.txt: has trailing whitespace" in lines
    assert (
        "::error file=spaces.txt,line=2,title=Text files::has trailing whitespace"
    ) in lines
    assert (
        "::error file=crlf.md,line=1,title=Text files::has CRLF line endings"
    ) in lines
    # A comma or a percent sign of a name can't end the property of the command.
    assert (
        "::error file=end%2C 100%25.txt,line=2,title=Text files"
        "::lacks the line break at its end"
    ) in lines
    assert not [line for line in lines if "clean.txt" in line]
    assert "Fix the 3 problem(s) above;" in result.stdout


@pytest.mark.skipif(BASH is None, reason="needs bash")
@pytest.mark.skipif(os.name == "nt", reason="Windows takes no colon in a file name")
def test_no_name_of_a_file_ends_the_command_of_the_runner(tmp_path: Path) -> None:
    files = {"a:b\n::warning::x": b"x \n", "::notice::y": b"y \n", " ::debug::z": b"z"}

    result = check_the_text_files(tmp_path, files, ci=True)

    assert result.returncode == 1
    assert (
        "::error file=a%3Ab%0A%3A%3Awarning%3A%3Ax,line=1,title=Text files"
        "::has trailing whitespace\n"
    ) in result.stdout
    # The log names each file on one line that starts no command of the runner.
    lines = result.stdout.splitlines()
    assert "a:b\\n::warning::x: has trailing whitespace" in lines
    assert "./::notice::y: has trailing whitespace" in lines
    assert "./ ::debug::z: lacks the line break at its end" in lines
    commands = [line for line in lines if line.lstrip().startswith("::")]
    assert len(commands) == 3
    assert all(line.startswith("::error file=") for line in commands)


@pytest.mark.skipif(BASH is None, reason="needs bash")
def test_the_text_files_have_no_annotations_outside_the_ci(tmp_path: Path) -> None:
    result = check_the_text_files(tmp_path, {"spaces.txt": b"one \n"}, ci=False)

    assert result.returncode == 1
    assert "spaces.txt: has trailing whitespace" in result.stdout
    assert "::error" not in result.stdout


def test_the_lint_of_the_workflows_shows_each_error_at_its_line() -> None:
    lint = (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    found = re.search(r"/actionlint\.json\" <<'EOF'\n(.+)\n +EOF\n", lint)
    assert found
    pattern = json.loads(found[1])["problemMatcher"][0]["pattern"][0]
    regexp = re.compile(pattern["regexp"])
    # Lines of actionlint 1.7.12: its errors, and the source that it shows below each.
    errors = {
        '.github/workflows/x.yml:3:5: unexpected key "branch" for "push" section. '
        'expected one of "branches", "tags" [syntax-check]': (
            ".github/workflows/x.yml",
            "3",
            "5",
            'unexpected key "branch" for "push" section. expected one of "branches", '
            '"tags"',
            "syntax-check",
        ),
        "ci.yml:8:9: shellcheck reported issue in this script: SC2086:info:1:6: "
        "Double quote to prevent globbing and word splitting [shellcheck]": (
            "ci.yml",
            "8",
            "9",
            "shellcheck reported issue in this script: SC2086:info:1:6: "
            "Double quote to prevent globbing and word splitting",
            "shellcheck",
        ),
    }
    for line, expected in errors.items():
        match = regexp.match(line)
        assert match, line
        keys = ("file", "line", "column", "message", "code")
        assert tuple(match[pattern[key]] for key in keys) == expected
    for source in ("  |", "3 |     branch: main", "  |     ^~~~~~~"):
        assert not regexp.match(source)
    # The job registers it before actionlint runs.
    assert lint.index("::add-matcher::$RUNNER_TEMP/actionlint.json") < lint.index(
        '"$ACTIONLINT"'
    )


# ---------------------------------------------------------------- untrusted text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("plain", "`plain`"),
        ("a `b` c", "``a `b` c``"),
        ("`a`", "`` `a` ``"),
        ("line\nbreak\r\tand\x00more\N{LINE SEPARATOR}", "`line break and more`"),
        ("", ""),
        (" \n ", ""),
    ],
)
def test_untrusted_text_shows_as_code(text: str, expected: str) -> None:
    assert code(text) == expected


def test_long_untrusted_text_is_cut() -> None:
    assert code("x" * 400) == f"`{'x' * 299}…`"
    assert code("word " * 100, 10) == "`word word…`"


def test_untrusted_text_in_html_is_escaped() -> None:
    assert html_code('<img src="x"> & @me') == (
        "<code>&lt;img src=&quot;x&quot;&gt; &amp; @me</code>"
    )


@pytest.mark.parametrize(
    ("url", "shown"),
    [
        ("https://github.com/o/r/actions/runs/1/job/2", True),
        ("https://github.com/o/r/runs/2?check_suite_focus=true", False),
        ("https://github.com/o/r) [Win a prize](https://evil.example", False),
        ("https://github.com/o/r/runs/2 'title'", False),
        ("https://github.com.evil.example/o/r", False),
        ("http://github.com/o/r/runs/2", False),
        ("", False),
    ],
)
def test_only_a_plain_link_to_github_leads_to_the_log(url: str, shown: bool) -> None:
    run = Run.parse({"id": 2, "name": "lint", "html_url": url})

    assert run.url == (url if shown else "")


@given(st.text())
def test_no_untrusted_text_leaves_its_code(text: str) -> None:
    shown = code(text)
    if not shown:
        return
    # A code span ends only at a run of backticks as long as the one it starts with,
    # and a line break or a control character never reaches it.
    found = re.fullmatch(r"(`+)( ?)(.*)\2\1", shown, re.S)
    assert found
    runs = {len(run) for run in re.findall(r"`+", found[3])}
    assert len(found[1]) not in runs
    assert not re.search(
        "[\x00-\x1f\x7f-\x9f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}]", shown
    )


@pytest.mark.parametrize(
    ("title", "branch", "expected"),
    [
        (
            "Dark mode for the settings.",
            "feature/dark-mode",
            "feat: dark mode for the settings",
        ),
        ("Feat: Add a dark mode", "patch-1", "feat: add a dark mode"),
        (
            "Fix(Settings UI)!: Crash on save.",
            "main",
            "fix(settings-ui)!: crash on save",
        ),
        ("[Docs] update README", "", "docs: update README"),
        ("bugfix - empty list", "", "fix: empty list"),
        (
            "Crash when the token is empty",
            "patch-1",
            "fix: crash when the token is empty",
        ),
        ("README for the CLI", "contributor:main", "feat: README for the CLI"),
        ("Update: the CI", "ci/faster", "ci: update: the CI"),
        # A type without its colon.
        ("feat add a dark mode", "patch-1", "feat: add a dark mode"),
        ("Fix the crash on save", "feat/save", "fix: the crash on save"),
        ("Docs(README) update the badges.", "", "docs(readme): update the badges"),
        ("Feature! drop Python 3.12", "", "feat!: drop Python 3.12"),
        # A type that may be a noun of the sentence keeps its place without a colon.
        ("Feature flags for the API", "", "feat: feature flags for the API"),
        ("CI is flaky on Windows", "", "ci: CI is flaky on Windows"),
        ("docs for the CLI", "patch-1", "docs: docs for the CLI"),
        # A word that is no type keeps its place.
        ("Add a dark mode", "feat/dark-mode", "feat: add a dark mode"),
        ("Fixes the crash", "", "fix: fixes the crash"),
        ("", "docs_typo", "docs: describe the change"),
        ("...", "", "feat: describe the change"),
    ],
)
def test_a_title_that_passes(title: str, branch: str, expected: str) -> None:
    assert TITLE
    suggestion = suggest_title(title, branch)

    assert suggestion == expected
    assert re.match(TITLE[1], suggestion)


@given(st.text(), st.text())
def test_every_suggested_title_passes(title: str, branch: str) -> None:
    assert TITLE
    suggestion = suggest_title(title, branch)

    assert re.match(TITLE[1], suggestion)
    assert "\n" not in suggestion


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Feat: Add a dark mode", "feat: add a dark mode"),
        ("FIX: crash on save.", "fix: crash on save"),
        ("feat:add a dark mode", "feat: add a dark mode"),
        ("feat : add a dark mode", "feat: add a dark mode"),
        ("feat - add a dark mode", "feat: add a dark mode"),
        ("[Docs] update README", "docs: update README"),
        ("[test]: cover the CLI", "test: cover the CLI"),
        ("[test] cover the CLI", "test: cover the CLI"),
        ("[feat!] drop the old look", "feat!: drop the old look"),
        ("[Fix(UI)] the crash", "fix(ui): the crash"),
        # A name keeps its capital, and the letter of a single word goes.
        ("Feat: GitHub support", "feat: GitHub support"),
        ("Fix: iOS crash", "fix: iOS crash"),
        ("Fix: Home Assistant 2026.1 crash", "fix: Home Assistant 2026.1 crash"),
        ("Docs: X11 forwarding", "docs: X11 forwarding"),
        ("Feat: A card for the dashboard", "feat: a card for the dashboard"),
        ("Feat: Update", "feat: update"),
        ("Fix(Settings UI)!: Crash on save.", "fix(settings-ui)!: crash on save"),
        ("feat(settings) add a dark mode", "feat(settings): add a dark mode"),
        ("test(cli) cover the flags", "test(cli): cover the flags"),
        ("Feat! drop Python 3.12", "feat!: drop Python 3.12"),
        ("Feat!:drop Python 3.12", "feat!: drop Python 3.12"),
        ("feat(): add a dark mode", "feat: add a dark mode"),
        ("  Feat:   add a dark mode  ", "feat: add a dark mode"),
        # A title is no Markdown: words that begin with punctuation or a number stay.
        ("Fix: /fix on forks", "fix: /fix on forks"),
        ("Fix: .gitattributes keeps LF", "fix: .gitattributes keeps LF"),
        ("Fix: --repo works again", "fix: --repo works again"),
        ("Feat: # of the heading", "feat: # of the heading"),
        ("Fix: 2", "fix: 2"),
    ],
)
def test_the_form_of_a_title_that_names_its_type_is_for_the_fix_bot(
    title: str, expected: str
) -> None:
    assert corrected_title(title, "feat/another-type") == expected
    # What the bot sets is what the PR coach suggests, whatever the branch.
    assert suggest_title(title, "docs/another-type") == expected


@pytest.mark.parametrize(
    "title",
    [
        # It passes already.
        "feat: add a dark mode",
        "fix(settings)!: Crash on save.",
        # The title names no type: the words or the branch would choose one.
        "",
        "Add a dark mode",
        "Dark mode for the settings.",
        "Fix the crash on save",
        "feat add a dark mode",
        "docs for the CLI",
        "Feature flags for the API",
        # A word for a type is not its name, and the type decides the version.
        "Feature: add a dark mode",
        "bugfix - empty list",
        "deps: update Ruff",
        "add: a dark mode",
        "Update: the CI",
        # A sentence that starts with the name of a type and a dash.
        "test-driven development of the CLI",
        "ci-friendly logs",
        "fix-up the docs",
        # A bracket that holds more than its type: a tag of the author, not the type.
        "[Test PR] feat: add a dark mode",
        "[CI pipeline] speed up lint",
        "[Fix #123] crash on save",
        "[Fix: crash] on save",
        "[feat add a dark mode",
        # A second type: which of them decides the version is for a person.
        "[fix] feat: add a dark mode",
        "Docs: fix: the guide",
        "Fix: Feat! the crash",
        # Nothing that describes the change.
        "feat:",
        "feat: ...",
        "[feat]",
        "feat(settings)!:",
        # Words that begin with a second colon: the bot made "fix: : double" of
        # "fix:: double".
        "fix:: double",
        "Fix:: double",
        "Fix: : double",
        # The breaking mark in a place that no rule of the form moves it from.
        "feat!(settings): drop the old settings",
        # Longer than the coach shows, so the suggestion cuts its words.
        "Feat: " + "x" * 300,
        # Also where the cut falls just before a space and so stays within the length.
        "Feat: " + "a" * 193 + " " + "b" * 40,
    ],
)
def test_the_fix_bot_leaves_every_other_title_to_a_person(title: str) -> None:
    assert corrected_title(title, "feat/branch") == ""


def test_a_sentence_with_the_name_of_a_type_and_a_dash_keeps_its_words() -> None:
    assert (
        suggest_title("test-driven development of the CLI", "docs/guide")
        == "docs: test-driven development of the CLI"
    )


def test_a_tag_in_brackets_stays_in_the_suggestion() -> None:
    assert suggest_title("[Fix #123] crash on save", "feat/save") == (
        "feat: [Fix #123] crash on save"
    )
    assert suggest_title("[Test PR] add a mode", "") == "feat: [Test PR] add a mode"


def test_the_coach_knows_the_pattern_of_the_check_of_the_title() -> None:
    assert TITLE
    assert PASSING_TITLE.pattern == TITLE[1]


@given(
    st.from_regex(
        r"\[?(feat|Fix|DOCS|test|ci)(\([^)\n]*\))?\]?!?( ?[:\]] ?| - | )?[^\n]*",
        fullmatch=True,
    ),
    st.text(),
)
def test_a_corrected_title_passes_with_its_type_and_its_breaking_mark(
    title: str, branch: str
) -> None:
    corrected = corrected_title(title, branch)
    if not corrected:
        return
    # The check passes, so the bot doesn't start again, and has nothing more to say.
    assert PASSING_TITLE.match(corrected)
    assert corrected_title(corrected, branch) == ""
    # It changes the form alone: the type that the title names and its breaking mark.
    parts = TITLE_PARTS.match(clean(title, 200))
    assert parts
    head = corrected.partition(":")[0]
    assert corrected.startswith(parts[1].lower())
    assert ("!" in head) == bool(parts[3])


# ---------------------------------------------------------------- the report


class FakeGitHub:
    """GitHub with one pull request from a fork, its check runs and their
    annotations, as the API answered them, and its comments."""

    def __init__(self) -> None:
        recorded = copy.deepcopy(RECORDED)
        self.pulls: list[dict[str, Any]] = [recorded["pull"]]
        self.runs: list[dict[str, Any]] = recorded["check_runs"]
        self.annotations: dict[str, list[dict[str, Any]]] = recorded["annotations"]
        self.comments: list[dict[str, Any]] = []
        # The runs of the workflows for the head; those of the checks have jobs.
        self.workflow_runs: list[dict[str, Any]] = []
        # The files of the pull request, and the artifacts of the repository.
        self.files: list[dict[str, Any]] = []
        self.artifacts: list[dict[str, Any]] = []
        # The report.md of each artifact pr-report-* that a workflow kept for the head,
        # by its name, and the runs of gh that downloaded one.
        self.reports: dict[str, str] = {}
        self.downloads: list[str] = []
        # The head of the pull request, a commit of a person.
        self.commit: dict[str, Any] = {
            "commit": {"message": "Add a feature"},
            "author": {"login": "contributor", "type": "User"},
            "files": [{"filename": "src/app.py"}],
        }
        # The rules of the base branch, and the commits of the pull request.
        self.rules: list[dict[str, Any]] = []
        self.pull_commits: list[dict[str, Any]] = []
        # What GitHub answers instead of the rules, when it refuses them.
        self.refused: str = ""
        self.calls: list[tuple[str, str]] = []
        self.waits: list[float] = []
        # What happens while the coach waits for the checks of other apps.
        self.meanwhile: Callable[[FakeGitHub], None] = lambda github: None

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if list(arguments[:2]) == ["run", "download"]:
            return self.download(list(arguments))
        method, path = arguments[3], arguments[4]
        self.calls.append((method, path))
        local = path.removeprefix(f"repos/{REPO}/")
        status, data = self.route(method, local, json.loads(body) if body else None)
        return subprocess.CompletedProcess(
            arguments, 0, f"HTTP/2.0 {status} X\r\nA: b\r\n\r\n{json.dumps(data)}", ""
        )

    def download(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        """gh run download: the report.md of the artifact into the folder of --dir."""
        name = arguments[arguments.index("--name") + 1]
        folder = Path(arguments[arguments.index("--dir") + 1])
        self.downloads.append(" ".join([*arguments[:5], "--name", name]))
        (folder / "report.md").write_text(self.reports[name], encoding="utf-8")
        return subprocess.CompletedProcess(arguments, 0, "", "")

    def page(self, items: list[Any], size: str, number: str) -> list[Any]:
        start = (int(number) - 1) * int(size)
        return items[start : start + int(size)]

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        paged = r"per_page=(\d+)&page=(\d+)"
        if found := re.fullmatch(rf"pulls\?state=open&{paged}", path):
            opened = [pull for pull in self.pulls if pull["state"] == "open"]
            return 200, self.page(opened, *found.groups())
        if path == "pulls?state=closed&sort=updated&direction=desc&per_page=30":
            return 200, [pull for pull in self.pulls if pull["state"] == "closed"]
        if found := re.fullmatch(r"pulls/(\d+)", path):
            pulls = [pull for pull in self.pulls if pull["number"] == int(found[1])]
            return (200, pulls[0]) if pulls else (404, {"message": "Not Found"})
        if found := re.fullmatch(rf"commits/(\w+)/check-runs\?{paged}", path):
            runs = self.runs if found[1] == SHA else []
            return 200, {
                "total_count": len(runs),
                "check_runs": self.page(runs, found[2], found[3]),
            }
        if found := re.fullmatch(r"commits/(\w+)", path):
            return (200, self.commit) if found[1] == SHA else (404, {})
        if found := re.fullmatch(rf"check-runs/(\d+)/annotations\?{paged}", path):
            items = self.annotations.get(found[1], [])
            return 200, self.page(items, found[2], found[3])
        if found := re.fullmatch(rf"issues/42/comments\?{paged}", path):
            return 200, self.page(self.comments, *found.groups())
        if found := re.fullmatch(rf"pulls/42/files\?{paged}", path):
            return 200, self.page(self.files, *found.groups())
        if found := re.fullmatch(rf"pulls/42/commits\?{paged}", path):
            return 200, self.page(self.pull_commits, *found.groups())
        if found := re.fullmatch(rf"rules/branches/[^?]+\?{paged}", path):
            if self.refused:
                return 403, {"message": self.refused}
            return 200, self.page(self.rules, *found.groups())
        if path == f"actions/runs?head_sha={SHA}&per_page=100":
            return 200, {"workflow_runs": self.workflow_runs}
        if path == "actions/artifacts?name=website&per_page=100":
            return 200, {"artifacts": self.artifacts}
        if found := re.fullmatch(
            r"actions/artifacts\?name=(pr-report-[a-z-]+)&.*", path
        ):
            kept = found[1] in self.reports
            run = {"id": 30, "head_sha": SHA}
            artifact = {"id": 31, "size_in_bytes": 400, "workflow_run": run}
            return 200, {"artifacts": [artifact] if kept else []}
        if method == "DELETE" and (
            found := re.fullmatch(r"issues/comments/(\d+)", path)
        ):
            self.comments = [c for c in self.comments if c["id"] != int(found[1])]
            return 204, None
        if method == "POST" and path == "issues/42/comments":
            comment = {"id": 900 + len(self.comments), "user": {"login": BOT}}
            self.comments.append(comment | body)
            return 201, comment
        if found := re.fullmatch(r"issues/comments/(\d+)", path):
            assert method == "PATCH"
            for comment in self.comments:
                if comment["id"] == int(found[1]):
                    comment.update(body)
            return 200, {}
        raise AssertionError(f"unexpected request {method} {path}")

    def writes(self) -> list[tuple[str, str]]:
        return [call for call in self.calls if call[0] != "GET"]

    def finish(self, conclusion: str = "success") -> None:
        """Every check runs again for the same commit and ends with conclusion."""
        for run in self.runs:
            run.update(status="completed", conclusion=conclusion)

    def merge(self) -> None:
        """Auto-merge merges the pull request."""
        self.pulls[0].update(state="closed", merged_at="2026-12-22T03:27:30Z")

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.meanwhile(self)


def run_report(
    github: FakeGitHub,
    number: int | None = None,
    about: Callable[[dict[str, Any]], Sequence[Part]] | None = None,
) -> str:
    return report(
        Api(runner=github), REPO, SHA, number, catalog(), wait=github.wait, about=about
    )


def body_of(github: FakeGitHub) -> str:
    assert len(github.comments) == 1
    return str(github.comments[0]["body"])


# The code points that Unicode calls default ignorable beside its format characters:
# no font draws them, such as the variation selector that follows an emoji.
IGNORABLE = (
    (0x034F, 0x034F),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFFA0, 0xFFA0),
    (0xE0000, 0xE0FFF),
)


def test_the_package_hides_no_character() -> None:
    # Every repository gets the package as .github/blueprint, and a project may fail
    # a file with a character that a review on GitHub can't see, as issue-assistant
    # does; the code writes such characters as escapes.
    def hidden(char: str) -> bool:
        code = ord(char)
        return unicodedata.category(char) == "Cf" or any(
            start <= code <= end for start, end in IGNORABLE
        )

    package = Path(blueprint.coach.__file__).parent
    hiding = sorted(
        f"{path.name}: U+{ord(char):04X}"
        for path in package.glob("*.py")
        for char in path.read_text("utf-8")
        if hidden(char)
    )
    assert hiding == []
    assert hidden(chr(0xFE0F))
    assert hidden(chr(0x200B))
    assert not hidden("e")


def test_a_pull_request_from_a_fork_gets_one_report() -> None:
    github = FakeGitHub()
    # As the step of the workflow passes them: a run from a fork names no pull request.
    run = RECORDED["event"]["workflow_run"]
    assert run["pull_requests"] == []

    said = run_report(github, None)

    assert said.startswith("The report of #42:\n\n<!-- pr-coach -->\n")
    assert github.writes() == [("POST", f"repos/{REPO}/issues/42/comments")]
    body = body_of(github)
    assert body.startswith(f"{MARKER}\n### PR coach\n\n**5 checks failed.**")
    assert "\n\n1 check is still running.\n\n\u26a0\ufe0f **1 check stopped" in body
    assert "- `codeql` · [its log](https://github.com/Dennis-Otto/demo/" in body
    # A check of the workflows still runs, which starts the coach again when it ends.
    assert github.waits == []
    # Five sections, closed, as there are more than three.
    assert body.count("<details>") == 5
    assert "<details open>" not in body
    assert body.endswith(
        f"<sub>For {SHA[:7]}. The PR coach updates this comment after every run of the "
        f"checks. [How it works](https://github.com/{REPO}/blob/HEAD/CONTRIBUTING.md"
        "#when-a-check-fails)</sub>\n"
    )
    # No annotation of a check that passed, and none of one that has none.
    read = {path for method, path in github.calls}
    assert not any("52000000006" in path or "52000000005" in path for path in read)


def sections(body: str) -> dict[str, str]:
    """The section of each check in the report, by the name in its summary: up to the
    end of the HTML of the section, a line of its own."""
    found = re.findall(r"<summary>(.+?)</summary>\n(.*?)\n</details>\n", body, re.S)
    return {
        re.findall(r"<code>(.+?)</code>", summary)[0]: text for summary, text in found
    }


def test_the_report_explains_the_step_of_the_checks_that_failed() -> None:
    github = FakeGitHub()
    run_report(github)

    part = sections(body_of(github))["check (python)"]
    assert "It stopped at the step **Ruff** of `scripts/check.sh`." in part
    assert "```sh\nruff check --fix .\nruff format .\n```" in part
    assert "Then run every check on your machine with `bash scripts/check.sh`" in part
    # The step, not the whole check, and no annotation of the coach or of GitHub.
    assert "One of the checks of `scripts/check.sh` failed" not in part
    assert "What the check found" not in part
    assert "Process completed" not in part
    assert (
        "[The log of the check](https://github.com/Dennis-Otto/demo/actions/runs/"
        in part
    )


def test_the_report_lists_what_a_check_found() -> None:
    github = FakeGitHub()
    run_report(github)

    body = body_of(github)
    assert (
        "<summary>❌ <b>The Markdown of the documents</b> · <code>markdown</code></summary>"
        in body
    )
    part = sections(body)["markdown"]
    assert (
        "**What is wrong:** A Markdown document breaks a rule of markdownlint" in part
    )
    assert (
        "- `docs/guide.md:12` `MD022/blanks-around-headings: Headings should be "
        "surrounded by blank lines [Expected: 1; Actual: 0; Below]`"
    ) in part
    # Only errors, no warning.
    assert "colour" not in part


def test_the_report_shows_untrusted_text_only_as_code() -> None:
    github = FakeGitHub()
    run_report(github)

    body = body_of(github)
    part = sections(body)["dco"]
    finding = next(line for line in part.splitlines() if line.startswith("- "))
    # One code span with a fence longer than the backticks of the message: no HTML, no
    # mention, no link and no end of the section takes effect.
    assert finding.startswith("- ````Commit 1234567 lacks the sign-off")
    assert finding.endswith("Commit with git commit -s.````")
    # The </details> of the message is text inside the code; each section ends with
    # its own, on a line of its own.
    assert body.splitlines().count("</details>") == 5
    for text in ("<img", "@Dennis-Otto", "javascript:"):
        assert all(
            text not in line or line.startswith("- ````") for line in body.splitlines()
        ), text


def test_the_report_suggests_a_title() -> None:
    github = FakeGitHub()
    run_report(github)

    part = sections(body_of(github))["conventional title"]
    assert "**How to fix it:** Edit the title of the pull request" in part
    assert (
        "**A title that passes:**\n\n```text\nfeat: dark mode for the settings\n```"
        in part
    )


def coach_annotation(title: str) -> dict[str, Any]:
    """An annotation of the PR coach, as the API returns it."""
    return {
        "path": ".github",
        "start_line": 1,
        "annotation_level": "failure",
        "title": title,
        "message": "It broke.",
    }


def test_the_report_explains_each_linter_that_failed_in_lint() -> None:
    github = FakeGitHub()
    # The job of markdown is the one of every linter now.
    github.runs[1]["name"] = "lint"
    github.annotations["52000000002"] += [
        coach_annotation("PR coach: The Markdown of the documents (in lint)"),
        coach_annotation("PR coach: The license of every file (in lint)"),
        # One that the job of another check wrote is no part of lint.
        coach_annotation("PR coach: The workflows (in docs)"),
    ]
    github.runs[1]["output"]["annotations_count"] = 5

    run_report(github)

    part = sections(body_of(github))["lint"]
    assert "**The Markdown of the documents** · <code>markdown</code>" in part
    assert "```sh\nbash scripts/markdownlint.sh --fix\n```" in part
    assert "**The license of every file** · <code>reuse</code>" in part
    assert "<code>workflow-lint</code>" not in part
    # Not the explanation of lint itself, which is for a step before the linters.
    assert "before its linters ran" not in part
    # What markdownlint found, but not the annotations of the coach once more.
    assert "MD022/blanks-around-headings" in part
    assert "It broke." not in part


def test_the_report_suggests_a_title_only_when_the_title_failed() -> None:
    github = FakeGitHub()
    # The check of the title found only that the entry in the changelog is missing.
    github.annotations["52000000004"] = [
        coach_annotation("PR coach: The entry in the changelog (in conventional title)")
    ]

    run_report(github)

    part = sections(body_of(github))["conventional title"]
    assert "**The entry in the changelog** · <code>changelog</code>" in part
    assert "Edit the title of the pull request" not in part
    assert "A title that passes" not in part

    # Both failed: the title, with a title that passes, and the entry.
    github = FakeGitHub()
    # The check of the title names only the parts of other checks.
    github.annotations["52000000004"] = [
        coach_annotation("PR coach: The title of the pull request"),
        coach_annotation(
            "PR coach: The entry in the changelog (in conventional title)"
        ),
    ]
    github.runs[3]["output"]["annotations_count"] = 2

    run_report(github)

    part = sections(body_of(github))["conventional title"]
    assert "**How to fix it:** Edit the title of the pull request" in part
    assert "**A title that passes:**" in part
    assert "**The entry in the changelog** · <code>changelog</code>" in part
    assert part.index("A title that passes") < part.index("<code>changelog</code>")


def test_the_report_names_a_check_without_an_explanation() -> None:
    github = FakeGitHub()
    run_report(github)

    body = body_of(github)
    assert "<summary>❌ <code>e2e (Firefox)</code></summary>" in body
    part = sections(body)["e2e (Firefox)"]
    assert "no explanation of this check yet" in part
    assert "`.github/checks.project.toml`" in part
    # A link that doesn't lead to GitHub is left out.
    assert "evil.example" not in body
    assert "The log of the check" not in part


def test_the_report_follows_the_checks_in_its_one_comment() -> None:
    github = FakeGitHub()
    run_report(github)
    first = body_of(github)

    # Another run of the checks that changes nothing changes nothing.
    assert "is up to date" in run_report(github)
    assert len(github.writes()) == 1

    # The contributor fixes everything but the title; one check still runs.
    github.finish()
    github.runs[3]["conclusion"] = "failure"
    github.runs[7]["status"] = "queued"
    said = run_report(github)
    assert said.startswith("The report of #42, updated:")
    assert github.writes()[-1] == ("PATCH", f"repos/{REPO}/issues/comments/900")
    body = body_of(github)
    assert body != first
    assert "**1 check failed.**" in body
    assert body.count("<details open>") == 1

    # Nothing fails, two still run.
    github.runs[3]["conclusion"] = "success"
    github.runs[8]["status"] = "in_progress"
    run_report(github)
    assert (
        "⏳ No check has failed so far.\n\n2 checks are still running.\n\n<sub>"
    ) in body_of(github)

    # Every check passed.
    github.finish()
    run_report(github)
    body = body_of(github)
    assert "✅ **Every check passed.** Thank you!" in body
    assert "<details" not in body
    assert "still running" not in body
    assert len(github.comments) == 1


def test_a_cancelled_check_has_not_passed() -> None:
    github = FakeGitHub()
    run_report(github)
    github.finish()
    # A job that ran out of time, as GitHub reports it.
    github.runs[8]["conclusion"] = "cancelled"

    run_report(github)

    body = body_of(github)
    assert "Every check passed" not in body
    assert "⏳ No check has failed so far." in body
    assert (
        "\u26a0\ufe0f **1 check stopped before the end**, cancelled or held, and hasn't passed "
        "until it runs again."
    ) in body
    assert "- `codeql` · [its log](https://github.com/Dennis-Otto/demo/" in body
    assert "still running" not in body

    # Two, one of them with a link elsewhere, which is left out.
    github.runs[5].update(conclusion="action_required", html_url="https://evil.example")
    run_report(github)
    body = body_of(github)
    assert "**2 checks stopped before the end**" in body
    assert "haven't passed until they run again" in body
    assert "\n- `reuse`\n" in body
    assert "evil.example" not in body


def held_run(number: int, name: str, conclusion: str | None) -> dict[str, Any]:
    """A run of a workflow as GitHub answers it, such as one that it holds."""
    return {
        "id": number,
        "name": name,
        "path": f".github/workflows/{name.lower()}.yml",
        "event": "pull_request",
        "status": "completed" if conclusion else "in_progress",
        "conclusion": conclusion,
    }


def test_workflows_that_wait_for_an_approval_are_no_all_clear() -> None:
    # The first push of an outside contributor: only the checks that start on
    # pull_request_target ran, and GitHub held every other workflow, none of whose
    # checks exists yet. The coach said that every check had passed.
    github = FakeGitHub()
    github.runs = github.runs[:1]
    github.finish()
    github.workflow_runs = [
        held_run(3, "Lint", "action_required"),
        held_run(2, "CI", "action_required"),
        held_run(1, "Title", "success"),
    ]
    part = [Part("It makes the release 1.2.0.\n", news=True)]

    run_report(github, about=lambda pull: part)

    body = body_of(github)
    assert "Every check passed" not in body
    assert body.startswith(
        f"{MARKER}\n### PR coach\n\n⏳ No check has failed so far.\n\n"
        "\u23f8\ufe0f **2 workflows wait for the approval of a maintainer,** and their"
        " checks haven't run yet: `CI`, `Lint`. GitHub holds the workflows of a pull"
        " request from a fork until a maintainer starts them with *Approve and run*,"
        " after each push anew. The contributor has nothing to do for it.\n\n"
    )

    # One of them, next to a check that failed.
    github.workflow_runs[1]["conclusion"] = "success"
    github.finish("failure")
    run_report(github)
    body = body_of(github)
    assert "**1 check failed.**" in body
    assert (
        "**1 workflow waits for the approval of a maintainer,** and its checks" in body
    )

    # Once they are approved and pass, the report says so.
    github.workflow_runs[0]["conclusion"] = "success"
    github.finish()
    run_report(github)
    assert "✅ **Every check passed.** Thank you!" in body_of(github)
    assert "approval" not in body_of(github)


def test_a_run_that_waited_before_counts_no_more_after_a_newer_one() -> None:
    # Closed and opened again: each workflow has a second run, which was approved.
    github = FakeGitHub()
    github.workflow_runs = [
        held_run(8, "CI", None),
        held_run(4, "CI", "action_required"),
        held_run(9, "Lint", "success"),
        held_run(5, "Lint", "action_required"),
    ]

    run_report(github)

    assert "approval" not in body_of(github)


def test_many_workflows_that_wait_are_named_within_bounds() -> None:
    github = FakeGitHub()
    github.workflow_runs = [
        held_run(number, f"W{number:02}", "action_required") for number in range(25)
    ]

    run_report(github)

    body = body_of(github)
    assert "**25 workflows wait for the approval of a maintainer,**" in body
    last = blueprint.coach.FINDINGS - 1
    assert f"`W{last:02}` and {25 - last - 1} more. GitHub holds" in body


def test_a_merged_pull_request_speaks_of_no_workflow_that_waits() -> None:
    github = FakeGitHub()
    run_report(github)
    github.finish()
    github.merge()
    github.workflow_runs = [held_run(1, "CI", "action_required")]

    run_report(github)

    body = body_of(github)
    assert "✅ **Merged.** No check had failed. Thank you!" in body
    assert "approval" not in body


def test_a_check_that_ran_again_counts_with_its_newest_run() -> None:
    github = FakeGitHub()
    run_report(github)
    github.finish()
    # The contributor edits the title, as the report says: the title check runs again
    # in a check suite of its own and passes, and the API still lists the run that
    # failed. An edit just before had cancelled an older run of another check.
    title, reuse = github.runs[3], github.runs[5]
    github.runs.append(title | {"id": title["id"] - 100, "conclusion": "failure"})
    github.runs.insert(0, reuse | {"id": reuse["id"] - 100, "conclusion": "cancelled"})

    run_report(github)

    body = body_of(github)
    assert "✅ **Every check passed.** Thank you!" in body
    assert "stopped before the end" not in body

    # A check of another app with the same name is a check of its own.
    other = reuse | {"id": reuse["id"] + 100, "app": {"slug": "another-app"}}
    github.runs.append(other | {"conclusion": "failure"})
    run_report(github)
    body = body_of(github)
    assert "**1 check failed.**" in body
    assert "<summary>❌ <b>" in body


def test_many_checks_keep_the_report_and_its_requests_within_bounds() -> None:
    github = FakeGitHub()
    # A fork may add a matrix of hundreds of legs that fail or are cancelled.
    markdown = github.runs[1]
    github.runs = [
        markdown
        | {
            "id": 60000000000 + index,
            "name": f"leg ({index:03})",
            "conclusion": "failure" if index % 2 else "cancelled",
        }
        for index in range(600)
    ]

    run_report(github)

    body = body_of(github)
    assert len(body) < 65536
    assert "**300 checks failed.**" in body
    assert "**300 checks stopped before the end**" in body
    assert "- `leg (008)`" in body
    assert "- `leg (020)`" not in body
    assert "\n- … and 290 more\n" in body
    assert body.count("<details>") == 20
    assert "… and 280 more; their logs say what they found." in body
    annotations = [path for method, path in github.calls if "/annotations?" in path]
    assert len(annotations) == 20


def test_the_coach_waits_for_the_checks_of_other_apps() -> None:
    github = FakeGitHub()
    run_report(github)
    github.finish()
    # The alerts of code scanning, after the last workflow ended.
    github.runs[6].update(status="in_progress", conclusion=None)

    def alerts(github: FakeGitHub) -> None:
        if len(github.waits) == 2:
            github.runs[6].update(status="completed", conclusion="failure")

    github.meanwhile = alerts
    run_report(github)

    assert github.waits == [20, 20]
    body = body_of(github)
    assert "**1 check failed.**" in body
    assert "<code>CodeQL</code>" in body
    assert "still running" not in body


def test_the_coach_waits_for_other_apps_only_a_while() -> None:
    github = FakeGitHub()
    run_report(github)
    github.finish()
    github.runs[6].update(status="queued", conclusion=None)

    run_report(github)

    assert github.waits == [20] * 9
    assert "⏳ No check has failed so far.\n\n1 check is still running." in body_of(
        github
    )


def test_a_variant_keeps_its_own_explanation_with_the_step() -> None:
    github = FakeGitHub()
    github.runs[0]["name"] = "variant (python-package)"

    run_report(github)

    part = sections(body_of(github))["variant (python-package)"]
    # The project that the variant made stopped at the step; the fix is in the
    # template, as the explanation of the variant says, not in this repository.
    assert "It stopped at the step **Ruff** of `scripts/check.sh`." in part
    assert "python -m pytest tests/test_template" in part
    assert "ruff format ." not in part
    assert "Then run every check on your machine" not in part


# ---------------------------------------------------------------- signed commits

SIGNATURES = [{"type": "pull_request"}, {"type": "required_signatures"}]
RELEASE_PART = Part(
    "\U0001f4e6 Merging this pull request makes it.", True, after_merge=True
)
COVERAGE_PART = Part("The coverage of the tests.", True)


def pull_commit(sha: str, reason: str = "valid") -> dict[str, Any]:
    """A commit of the pull request, as the API lists it."""
    verification = {"verified": reason == "valid", "reason": reason}
    return {"sha": sha * 40, "commit": {"verification": verification}}


def green(*commits: dict[str, Any], rules: Any = SIGNATURES) -> FakeGitHub:
    """A pull request whose checks have all passed, with these commits."""
    github = FakeGitHub()
    github.annotations = {}
    github.finish()
    github.rules = list(rules)
    github.pull_commits = list(commits)
    return github


def check_run(name: str, **fields: Any) -> dict[str, Any]:
    """A check run of the workflows, by the shape of the recorded ones."""
    run = {
        "id": 61000000000,
        "name": name,
        "status": "completed",
        "conclusion": "success",
        "html_url": f"https://github.com/{REPO}/actions/runs/7/job/8",
        "output": {"annotations_count": 0},
        "app": {"slug": "github-actions"},
    }
    return run | fields


def test_an_unsigned_commit_of_a_fork_is_no_all_clear() -> None:
    # As on homedarts-for-autodarts#541: one commit of the author, unsigned, under the
    # merges of "Update branch", which GitHub signs itself.
    github = green(pull_commit("a", "unsigned"), pull_commit("b"))

    run_report(github, about=lambda pull: [RELEASE_PART, COVERAGE_PART])

    body = body_of(github)
    assert "Every check passed" not in body
    assert body.startswith(
        f"{MARKER}\n### PR coach\n\n"
        "⛔ **GitHub blocks the merge until every commit is signed:** 1 commit of "
        "this pull request has no verified signature.\n\n**1 check failed.**"
    )
    part = sections(body)["signed commits"]
    assert "**What the check found:**\n\n- `aaaaaaa: unsigned`\n" in part
    assert "bbbbbbb" not in body
    # Why, and how, with the name of this repository.
    assert "**Why it matters:** GitHub blocks the merge" in part
    assert (
        "git fetch origin\n"
        f"git fetch https://github.com/{REPO}.git main\n"
        "git switch your-branch\n"
        "git rebase --force-rebase -S FETCH_HEAD\n"
        "git push --force-with-lease\n"
    ) in part
    assert "git config gpg.format ssh\n" in part
    assert "git config user.signingkey ~/.ssh/id_ed25519.pub\n" in part
    assert "*signing key*" in part
    assert "verified on your account" in part
    assert "https://docs.github.com/en/authentication/" in part
    # It says nothing of a merge that GitHub doesn't allow, and the rest stays.
    assert "Merging this pull request" not in body
    assert "The coverage of the tests." in body


def test_the_commits_of_a_repository_without_the_rule_block_nothing() -> None:
    github = green(pull_commit("a", "unsigned"), rules=[{"type": "pull_request"}])

    said = run_report(github, about=lambda pull: [RELEASE_PART])

    # What it says of the release is news, and nothing holds the merge back.
    assert "✅ **Every check passed.** Thank you!" in said
    assert "Merging this pull request" in said
    assert "signed commits" not in said
    # With no rule, it doesn't even ask for the commits.
    assert not any("/commits?" in path for _, path in github.calls)


@pytest.mark.parametrize(
    "answer",
    [
        # As GitHub answers for a private repository on the free plan.
        "Upgrade to GitHub Pro or make this repository public to enable this feature.",
        "Upgrade to GitHub Team to enable this feature.",
    ],
)
def test_a_private_repository_on_a_plan_without_rulesets_has_no_rule(
    answer: str,
) -> None:
    github = green(pull_commit("a", "unsigned"))
    github.refused = answer

    said = run_report(github)

    assert said == "No check of #42 failed; it needs no report.\n"
    assert github.comments == []


def test_any_other_refusal_of_the_rules_gives_no_all_clear() -> None:
    github = green(pull_commit("a"))
    github.refused = "Resource not accessible by integration"

    with pytest.raises(GitHubError, match="Resource not accessible"):
        run_report(github)

    assert github.comments == []


def test_the_commits_of_the_pull_request_of_a_bot_block_as_well() -> None:
    github = green(pull_commit("a", "unsigned"))
    github.pulls[0]["user"]["type"] = "Bot"

    run_report(github)

    assert "- `aaaaaaa: unsigned`" in sections(body_of(github))["signed commits"]


def test_a_pull_request_without_commits_that_block_needs_no_report() -> None:
    # Every commit verified: a person's, a merge of "Update branch" and a bot's through
    # the API.
    bot = pull_commit("c") | {"author": {"login": "fix[bot]", "type": "Bot"}}
    github = green(pull_commit("a"), pull_commit("b"), bot)

    said = run_report(github)

    assert said == "No check of #42 failed; it needs no report.\n"
    assert github.comments == []


@pytest.mark.parametrize("reason", ["unknown_key", "bad_email", "expired_key"])
def test_a_signature_that_github_does_not_verify_blocks_with_its_reason(
    reason: str,
) -> None:
    github = green(pull_commit("a"), pull_commit("c", reason))

    run_report(github)

    part = sections(body_of(github))["signed commits"]
    assert f"- `ccccccc: {reason}`\n" in part
    assert "aaaaaaa" not in part


def test_several_commits_that_block_are_counted_and_listed_within_bounds() -> None:
    github = green(*[pull_commit(f"{index:x}", "unsigned") for index in range(14)])

    run_report(github)

    body = body_of(github)
    assert "14 commits of this pull request have no verified signature" in body
    assert "- `0000000: unsigned`" in body
    assert "- `aaaaaaa" not in body
    assert "… and 4 more in the log of the check" in body


def test_a_verification_without_a_reason_blocks_as_well() -> None:
    github = green({"sha": "d" * 40, "commit": {}})

    run_report(github)

    assert "- `ddddddd: unknown`\n" in sections(body_of(github))["signed commits"]


def test_what_a_fork_writes_of_a_commit_shows_only_as_code() -> None:
    github = green(
        {
            "sha": "`@a[x](y)",
            "commit": {"verification": {"verified": False, "reason": "<b>@you</b>`"}},
        }
    )

    run_report(github)

    body = body_of(github)
    # The whole text within one span of code, whose marks none of its backticks ends.
    assert re.search(r"^- `` `@a\[x\]\(: <b>@you</b>` ``$", body, re.M)


def test_the_coach_says_so_before_the_check_has_ended() -> None:
    # The coach of another workflow ran first: the check still runs, or has no run yet.
    for runs in ([], [check_run("signed commits", status="in_progress")]):
        github = green(pull_commit("a", "unsigned"))
        github.runs += runs

        run_report(github)

        body = body_of(github)
        assert "⛔ **GitHub blocks the merge" in body
        assert "**1 check failed.**" in body
        # The check counts as failed, not as one that is still running.
        assert "still running" not in body
        assert "No check has failed so far" not in body
        assert "Every check passed" not in body


def test_a_check_that_github_started_late_does_not_turn_it_back() -> None:
    github = green(pull_commit("a", "unsigned"))
    run_report(github, about=lambda pull: [RELEASE_PART])
    assert "Every check passed" not in body_of(github)

    # A run that passed comes in after the report, and another workflow starts the
    # coach again.
    github.runs.append(check_run("signed commits"))
    github.runs.append(check_run("late check", id=61000000001))
    run_report(github, about=lambda pull: [RELEASE_PART])

    body = body_of(github)
    assert "Every check passed" not in body
    assert "Merging this pull request" not in body
    assert body.count("<code>signed commits</code>") == 1
    # The section leads to the log of the check that ran.
    assert (
        f"[The log of the check](https://github.com/{REPO}/actions/runs/7/job/8)"
    ) in sections(body)["signed commits"]


def test_the_check_of_another_app_with_the_same_name_stays_as_it_is() -> None:
    github = green(pull_commit("a", "unsigned"))
    github.runs.append(
        check_run("signed commits", app={"slug": "other-app"}, status="queued")
    )
    # It starts no coach when it ends, so the coach waits for it a while.
    github.meanwhile = lambda github: github.runs[-1].update(status="completed")

    run_report(github)

    assert body_of(github).count("<code>signed commits</code>") == 1
    assert github.waits


def test_signing_the_commits_brings_the_all_clear() -> None:
    github = green(pull_commit("a", "unsigned"))
    run_report(github)
    assert "⛔" in body_of(github)

    github.pull_commits = [pull_commit("a")]
    run_report(github, about=lambda pull: [RELEASE_PART])

    body = body_of(github)
    assert "⛔" not in body
    assert "✅ **Every check passed.** Thank you!" in body
    assert "Merging this pull request" in body


def test_the_commits_that_block_come_before_every_other_check() -> None:
    # However many other checks fail, the report keeps a place for this one.
    github = FakeGitHub()
    markdown = github.runs[1]
    github.runs = [
        markdown | {"id": 60000000000 + index, "name": f"leg ({index:03})"}
        for index in range(30)
    ]
    github.rules = SIGNATURES
    github.pull_commits = [pull_commit("a", "unsigned")]

    run_report(github)

    body = body_of(github)
    assert "**31 checks failed.**" in body
    assert body.index("<code>signed commits</code>") < body.index("leg (000)")
    assert "- `aaaaaaa: unsigned`" in body


def test_the_commands_name_the_branch_that_the_pull_request_goes_into() -> None:
    github = green(pull_commit("a", "unsigned"))
    github.pulls[0]["base"]["ref"] = "release/1.x"

    run_report(github)

    asked = f"repos/{REPO}/rules/branches/release/1.x?per_page=100&page=1"
    assert ("GET", asked) in github.calls
    part = sections(body_of(github))["signed commits"]
    assert f"git fetch https://github.com/{REPO}.git release/1.x\n" in part


def test_a_branch_with_a_character_of_the_shell_stays_one_word() -> None:
    entry = catalog().check("signed commits")
    assert entry is not None

    commands = entry.within(REPO, "x;y").commands
    assert f"git fetch https://github.com/{REPO}.git 'x;y'" in commands
    # Without a pull request, as in the terminal of a person.
    commands = entry.within(None).commands
    assert "git fetch https://github.com/OWNER/NAME.git main" in commands


def test_the_explanation_of_a_project_wins_for_the_commits_that_block(
    tmp_path: Path,
) -> None:
    write(tmp_path, ".github/checks.toml", '[check."signed commits"]' + ENTRY)
    project = ENTRY.replace("The thing", "Our own rule")
    write(tmp_path, ".github/checks.project.toml", '[check."signed commits"]' + project)
    github = green(pull_commit("a", "unsigned"))

    report(Api(runner=github), REPO, SHA, None, Catalog.load(tmp_path), github.wait)

    body = body_of(github)
    assert "<b>Our own rule</b>" in body
    assert "- `aaaaaaa: unsigned`" in sections(body)["signed commits"]


def test_the_explanation_keeps_the_signature_and_the_sign_off_apart() -> None:
    entry = catalog().check("signed commits")
    assert entry is not None

    assert "`-S`" in entry.fix
    assert "`-s`" in entry.fix
    assert "sign-off" in entry.fix
    # Only the key of the author can sign, so no bot does it for them.
    assert entry.manual
    assert not entry.autofix


def test_the_check_names_each_commit_that_blocks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    github = green(pull_commit("a", "unknown_key"), pull_commit("b"))
    command = ["--repo", REPO, "coach", "signatures", "42", "--base", "main"]

    assert cli.main(command, api=Api(runner=github), root=tmp_path) == 1

    out = capsys.readouterr().out
    assert out == "::error title=No verified signature::aaaaaaa: unknown_key\n"
    assert target.read_text(encoding="utf-8") == "- `aaaaaaa: unknown_key`\n"
    # It only reads, as the token of its job can't write.
    assert github.writes() == []


def test_the_check_passes_without_a_commit_that_blocks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(target))
    command = ["--repo", REPO, "coach", "signatures", "42", "--base", "main"]
    # A repository without the rule, and one whose commits are all verified.
    for github in (
        green(pull_commit("a", "unsigned"), rules=[]),
        green(pull_commit("a"), pull_commit("b")),
    ):
        assert cli.main(command, api=Api(runner=github), root=tmp_path) == 0
        assert capsys.readouterr().out == "No commit of #42 blocks its merge.\n"
    assert not target.exists()


def test_an_annotation_of_a_commit_cannot_end_the_command_of_the_runner() -> None:
    commit = Unverified("a" * 40, "bad\n::error::%")

    assert commit.annotation() == (
        "::error title=No verified signature::aaaaaaa: bad%0A::error::%25"
    )


def test_the_check_tells_a_commit_by_what_github_says() -> None:
    github = green(pull_commit("a", "unsigned"), pull_commit("b"))

    found = unverified_commits(Api(runner=github), REPO, 42, "main")

    assert found == [Unverified("a" * 40, "unsigned")]


def test_explain_fills_in_the_branch_of_the_pull_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    write(
        tmp_path,
        ".github/checks.toml",
        (ROOT / ".github/checks.toml").read_text(encoding="utf-8"),
    )
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_BASE_REF", "develop")

    assert cli.main(["coach", "explain", "signed commits"], root=tmp_path) == 0

    out = capsys.readouterr().out
    assert f"git fetch https://github.com/{REPO}.git develop" in out


def test_the_fix_rebases_onto_the_main_of_the_repository() -> None:
    github = FakeGitHub()

    run_report(github)

    # Not onto origin/main, which is the fork's own on a pull request from a fork.
    part = sections(body_of(github))["dco"]
    assert (
        f"git fetch https://github.com/{REPO}.git main\n"
        "git rebase --signoff FETCH_HEAD\n"
    ) in part
    assert "origin/main" not in part
    gitleaks = catalog().check("gitleaks")
    assert gitleaks is not None
    assert gitleaks.within(None).commands[0] == (
        "git fetch https://github.com/OWNER/NAME.git main"
    )


@pytest.mark.parametrize("count", [0, 1, 12])
def test_the_report_names_the_commit_of_the_fix_bot(count: int) -> None:
    github = FakeGitHub()
    github.commit = {
        "commit": {"message": f"{FIX_HEADLINE}\n\nMade by the commands"},
        "author": {"login": "app[bot]", "type": "Bot"},
        "files": [{"filename": f"f{number:02}.py"} for number in range(count)],
    }

    body = (run_report(github, 42), body_of(github))[1]

    note = re.search(r"🔧 (.+)\n", body)
    assert note
    if count == 0:
        assert note[1] == (
            f"**The fix bot committed the automatic fixes** in {SHA[:7]}. They are "
            "what the commands of the checks make; pull the branch before you push "
            "again."
        )
    elif count == 1:
        assert f"in {SHA[:7]}: `f00.py`. They are" in note[1]
    else:
        assert "`f09.py` and 2 more. They are" in note[1]
        assert "`f10.py`" not in note[1]


def test_the_report_asks_to_read_the_draft_that_the_bot_committed() -> None:
    github = FakeGitHub()
    github.commit = {
        "commit": {"message": f"{DRAFT_HEADLINE}\n\nMade from the title"},
        "author": {"login": "app[bot]", "type": "Bot"},
        "files": [{"filename": "changelog.d/dark-mode.md"}],
    }

    body = (run_report(github, 42), body_of(github))[1]

    note = re.search(r"📝 (.+)\n", body)
    assert note
    assert note[1] == (
        f"**The fix bot drafted the entry of the changelog** in {SHA[:7]}: "
        "`changelog.d/dark-mode.md`, from the title. Read it, and say in the words of "
        "a user what changes for them; pull the branch before you push again."
    )
    # It is no fix of the checks, of which the report says something else.
    assert "committed the automatic fixes" not in body


def test_a_commit_of_another_bot_or_of_a_person_is_no_fix() -> None:
    github = FakeGitHub()
    github.commit = {"commit": {"message": FIX_HEADLINE}, "author": {"type": "User"}}
    run_report(github, 42)
    assert "🔧" not in body_of(github)
    github = FakeGitHub()
    github.commit = {"commit": {"message": "chore: x"}, "author": {"type": "Bot"}}
    run_report(github, 42)
    assert "🔧" not in body_of(github)


def test_a_pull_request_whose_checks_never_failed_gets_no_comment() -> None:
    github = FakeGitHub()
    github.finish()

    assert run_report(github, 42) == "No check of #42 failed; it needs no report.\n"
    assert github.writes() == []


def test_a_pull_request_that_is_news_gets_a_report_whose_checks_passed() -> None:
    github = FakeGitHub()
    github.finish()
    asked: list[int] = []

    def about(pull: dict[str, Any]) -> list[Part]:
        asked.append(pull["number"])
        return [
            Part("#### Release\n\nThis pull request releases nothing by itself.\n"),
            Part("#### Website\n\n🌐 A page changes.", news=True),
        ]

    said = run_report(github, 42, about)

    assert said.startswith("The report of #42:\n\n")
    assert asked == [42]
    assert body_of(github).startswith(
        f"{MARKER}\n### PR coach\n\n✅ **Every check passed.** Thank you!\n\n"
        "#### Release\n\nThis pull request releases nothing by itself.\n\n"
        "#### Website\n\n🌐 A page changes.\n\n<sub>For "
    )


def test_parts_that_are_no_news_need_no_report() -> None:
    github = FakeGitHub()
    github.finish()

    said = run_report(github, 42, lambda pull: [Part("#### Coverage\n\nThe same.")])

    assert said == "No check of #42 failed; it needs no report.\n"
    assert github.writes() == []


def test_the_parts_follow_the_checks_that_failed() -> None:
    github = FakeGitHub()

    run_report(github, 42, lambda pull: [Part("#### Release\n\n📦 A minor release.")])

    body = body_of(github)
    assert body.index("</details>") < body.index("#### Release") < body.index("<sub>")


def test_a_pull_request_of_a_bot_gets_no_parts() -> None:
    def about(pull: dict[str, Any]) -> list[Part]:
        raise AssertionError("a pull request of a bot gets no parts")

    github = FakeGitHub()
    github.pulls[0]["user"] = {"login": "renovate[bot]", "type": "Bot"}
    run_report(github, 42, about)
    assert "#### " not in body_of(github)

    github = FakeGitHub()
    github.pulls[0]["user"] = {"login": "renovate[bot]", "type": "Bot"}
    github.finish()
    assert "needs no report" in run_report(github, 42, about)


def test_the_report_takes_the_place_of_the_comment_of_the_coverage_bot() -> None:
    github = FakeGitHub()
    old = {"id": 700, "user": {"login": BOT}, "body": "<!-- coverage-bot -->\nold"}
    mine = {"id": 701, "user": {"login": "someone"}, "body": "<!-- coverage-bot -->\n"}
    github.comments = [old, mine]
    parts = [Part("#### Coverage\n\n| table |", True, "<!-- coverage-bot -->")]

    run_report(github, 42, lambda pull: parts)

    assert github.writes() == [
        ("POST", f"repos/{REPO}/issues/42/comments"),
        ("DELETE", f"repos/{REPO}/issues/comments/700"),
    ]
    assert [comment["id"] for comment in github.comments] == [701, 902]
    # The next run finds the report up to date and nothing more to delete.
    assert "is up to date" in run_report(github, 42, lambda pull: parts)
    assert len(github.writes()) == 2


@pytest.mark.parametrize("author", ["someone", "renovate[bot]"])
def test_the_comment_of_the_coverage_bot_goes_without_a_report(author: str) -> None:
    # A green pull request with no news, of a person or of a bot: no report, yet the
    # comment of the retired coverage bot, which no job updates any more, goes.
    github = FakeGitHub()
    github.pulls[0]["user"] = {
        "login": author,
        "type": "Bot" if author.endswith("[bot]") else "User",
    }
    old = {"id": 700, "user": {"login": BOT}, "body": "<!-- coverage-bot -->\nold"}
    mine = {"id": 701, "user": {"login": "someone"}, "body": "<!-- coverage-bot -->\n"}
    github.comments = [old, mine]
    github.finish()

    assert "needs no report" in run_report(github, 42, lambda pull: [])

    assert github.writes() == [("DELETE", f"repos/{REPO}/issues/comments/700")]
    assert [comment["id"] for comment in github.comments] == [701]


def test_a_part_that_finds_no_room_replaces_no_comment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The old comment of a workflow stays until the report shows what it said.
    monkeypatch.setattr(blueprint.coach, "BODY_LENGTH", 3000)
    github = FakeGitHub()
    github.finish()
    old = {"id": 700, "user": {"login": BOT}, "body": "<!-- size -->\nold"}
    github.comments = [old]
    parts = [
        Part("#### Big\n\n" + "x" * 2900, news=True),
        Part("#### Size\n\nGrows.", news=True, replaces="<!-- size -->"),
    ]

    run_report(github, 42, lambda pull: parts)

    body = str(github.comments[-1]["body"])
    assert "#### Big" in body
    assert "#### Size" not in body
    assert "… and 1 more part." in body
    assert github.writes() == [("POST", f"repos/{REPO}/issues/42/comments")]


def test_the_parts_keep_their_place_in_a_long_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(blueprint.coach, "BODY_LENGTH", 3000)
    github = FakeGitHub()

    run_report(github, 42, lambda pull: [Part("#### Release\n\n" + "x" * 2000)])

    body = body_of(github)
    assert len(body) < 3000 + 1000
    assert "x" * 2000 in body
    assert "… and 5 more; their logs say what they found." in body


def test_a_report_only_for_the_head_of_an_open_pull_request() -> None:
    github = FakeGitHub()
    github.pulls[0]["head"]["sha"] = "0" * 40

    assert "no longer the head of an open or merged pull request" in run_report(github)
    assert "no longer the head" in run_report(github, 42)
    # A number that GitHub doesn't know.
    assert "no longer the head" in run_report(github, 7)
    github.pulls[0]["head"]["sha"] = SHA
    github.pulls[0]["state"] = "closed"
    assert "no longer the head" in run_report(github, 42)
    assert github.writes() == []


@pytest.mark.parametrize("number", [42, None], ids=["own branch", "fork"])
def test_a_merged_pull_request_gets_the_last_word_in_its_report(
    number: int | None,
) -> None:
    # As on repo-blueprint#1440: the report said that one check still ran, that check
    # passed, auto-merge merged the pull request in the same second, and the coach that
    # the end of the check started found no open pull request, so the report stayed.
    github = green(pull_commit("a", "unsigned"))
    github.runs[0].update(status="in_progress", conclusion=None)
    github.rules = []
    about = [RELEASE_PART]
    run_report(github, number, lambda pull: about)
    assert "1 check is still running." in body_of(github)
    github.runs[0].update(status="completed", conclusion="success")
    github.merge()
    # Of a merged pull request, neither the signatures nor who made its head matter.
    github.rules = SIGNATURES
    github.calls.clear()

    said = run_report(github, number, lambda pull: about)

    assert said.startswith("The report of #42, updated:")
    body = body_of(github)
    assert body.startswith(
        f"{MARKER}\n### PR coach\n\n✅ **Merged.** Every check passed. Thank you!\n\n"
        "\U0001f4e6 Merging this pull request makes it.\n\n<sub>For "
    )
    asked = [path for _, path in github.calls]
    assert not any("/rules/" in path for path in asked)
    assert f"repos/{REPO}/commits/{SHA}" not in asked
    # Another run of the coach has nothing to add.
    assert "is up to date" in run_report(github, number, lambda pull: about)


def test_the_last_word_names_no_check_that_still_runs() -> None:
    github = FakeGitHub()
    run_report(github, 42)
    github.finish()
    github.merge()
    # The clean-up that the merge started, or the alerts of code scanning: no run of
    # the coach follows that could say how they ended, and it waits for neither.
    github.runs[6].update(status="in_progress", conclusion=None)

    run_report(github, 42)

    body = body_of(github)
    assert "✅ **Merged.** No check had failed. Thank you!\n\n<sub>For " in body
    assert github.waits == []

    # Nor does it ask for another run of one that was cancelled.
    github.runs[6].update(status="completed", conclusion="cancelled")
    run_report(github, 42)
    assert body_of(github) == body


@pytest.mark.parametrize(
    ("failed", "said"), [(1, "1 check failed"), (2, "2 checks failed")]
)
def test_the_last_word_keeps_what_the_checks_found(failed: int, said: str) -> None:
    # Such as checks that the rules of main don't require.
    github = FakeGitHub()
    run_report(github, 42)
    github.finish()
    for run in github.runs[1 : 1 + failed]:
        run["conclusion"] = "failure"
    github.merge()

    run_report(github, 42)

    body = body_of(github)
    assert (
        f"### PR coach\n\n**Merged, although {said}.** Each one below says what it "
        "found, why it matters and how to fix it. The fix goes into a new pull request."
        "\n\n<details open>\n"
    ) in body
    assert "MD022/blanks-around-headings" in sections(body)["markdown"]
    assert "Push the fix to this branch" not in body


def test_a_merged_pull_request_without_a_report_gets_none() -> None:
    github = FakeGitHub()
    github.merge()
    parts = [RELEASE_PART]

    said = run_report(github, 42, lambda pull: parts)

    assert said == "#42 is merged and has no report to end.\n"
    assert github.writes() == []


@pytest.mark.parametrize("number", [42, None], ids=["own branch", "fork"])
def test_only_the_report_takes_a_merged_pull_request(number: int | None) -> None:
    # The fix bot asks the same way for the pull request that it commits to.
    github = FakeGitHub()
    github.merge()
    api = Api(runner=github)

    assert find_pull(api, REPO, SHA, number) is None
    assert not any("state=closed" in path for _, path in github.calls)
    found = find_pull(api, REPO, SHA, number, or_merged=True)
    assert found is not None
    assert found["number"] == 42


class PushedGitHub(FakeGitHub):
    """GitHub, where a push to the pull request comes while the coach reads the
    annotations of its checks."""

    pushed = False

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        if self.pushed and "/annotations" in path:
            self.pulls[0]["head"]["sha"] = "0" * 40
        return super().route(method, path, body)


def test_a_push_while_the_coach_reads_leaves_the_comment_to_the_new_head() -> None:
    github = PushedGitHub()
    github.pushed = True

    # Neither a second comment next to that of the new head, nor an old report
    # over it.
    assert "is no longer the head of #42; no report" in run_report(github, 42)
    assert github.writes() == []
    github.pulls[0]["head"]["sha"] = SHA
    github.pushed = False
    run_report(github, 42)
    first = body_of(github)
    github.pushed = True
    github.runs[0]["conclusion"] = "success"
    assert "is no longer the head of #42; no report" in run_report(github, 42)
    assert body_of(github) == first
    assert [method for method, _ in github.writes()] == ["POST"]


def test_a_comment_of_someone_else_stays_as_it_is() -> None:
    github = FakeGitHub()
    github.comments.append(
        {"id": 1, "user": {"login": "mallory"}, "body": f"{MARKER}\nkeep me"}
    )
    github.comments.append({"id": 2, "user": None, "body": "Hello"})

    run_report(github, 42)

    assert github.writes() == [("POST", f"repos/{REPO}/issues/42/comments")]
    assert github.comments[0]["body"] == f"{MARKER}\nkeep me"


def test_the_report_reads_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(blueprint.coach, "PAGE", 2)
    github = FakeGitHub()
    others = [
        {
            "number": number,
            "state": "open",
            "head": {"sha": f"{number:040x}", "ref": "x"},
        }
        for number in range(1, 4)
    ]
    github.pulls = [*others, *github.pulls]
    findings = [
        {
            "path": f"docs/{index}.md",
            "start_line": index,
            "annotation_level": "failure",
            "title": "",
            "message": f"Problem {index}",
        }
        for index in range(13)
    ]
    github.annotations["52000000002"] = findings
    github.runs[1]["output"]["annotations_count"] = 13

    run_report(github)

    part = sections(body_of(github))["markdown"]
    assert "- `docs/9.md:9` `Problem 9`" in part
    assert "docs/10.md" not in part
    assert "- … and 3 more in the log of the check" in part
    assert (
        "GET",
        f"repos/{REPO}/commits/{SHA}/check-runs?per_page=2&page=5",
    ) in github.calls


def test_a_long_report_stays_within_what_github_takes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(blueprint.coach, "BODY_LENGTH", 3000)
    github = FakeGitHub()

    run_report(github)

    body = body_of(github)
    assert len(body) < 3000 + 1000
    assert re.search(r"… and \d more; their logs say what they found\.", body)


@pytest.mark.parametrize(("count", "more"), [(3, "1 more part"), (4, "2 more parts")])
def test_the_parts_that_one_comment_cannot_hold_are_counted(
    monkeypatch: pytest.MonkeyPatch, count: int, more: str
) -> None:
    # However many parts the workflows of a project add, the comment fits.
    monkeypatch.setattr(blueprint.coach, "BODY_LENGTH", 3000)
    github = FakeGitHub()
    github.finish()
    parts = [Part(f"#### Part {n}\n\n" + "x" * 1200, news=True) for n in range(count)]

    run_report(github, 42, lambda pull: parts)

    body = body_of(github)
    assert len(body) < 3000
    assert "#### Part 1\n" in body
    assert "#### Part 2\n" not in body
    assert f"\n… and {more}.\n\n<sub>For " in body


def test_report_from_the_command_line(capsys: pytest.CaptureFixture[str]) -> None:
    api = Api(runner=FakeGitHub())
    command = ["--repo", REPO, "coach", "report", SHA, "--pull"]

    assert cli.main([*command, ""], api=api, root=ROOT) == 0
    assert capsys.readouterr().out.startswith("The report of #42:")
    assert cli.main([*command, "42"], api=api, root=ROOT) == 0
    assert "is up to date" in capsys.readouterr().out


# A Cobertura report of one file with one line, which the tests run or not.
COVERAGE = (
    '<?xml version="1.0" ?><coverage><packages><package><classes>'
    '<class filename="src/app.py"><lines><line number="1" hits="{hits}"/></lines>'
    "</class></classes></package></packages></coverage>"
)


def test_report_from_the_command_line_with_its_parts(tmp_path: Path) -> None:
    github = FakeGitHub()
    github.finish()
    github.pulls[0]["title"] = "feat: dark mode for the settings"
    github.files = [
        {"filename": "docs/guide.md", "status": "modified", "patch": "@@ -1 +1 @@"}
    ]
    head, base = tmp_path / "head.xml", tmp_path / "base.xml"
    head.write_text(COVERAGE.format(hits=1), encoding="utf-8")
    base.write_text(COVERAGE.format(hits=0), encoding="utf-8")
    command = ["--repo", REPO, "coach", "report", SHA, "--pull", "42"]
    command += ["--coverage", str(head), "--coverage-base", str(base)]

    assert cli.main(command, api=Api(runner=github), root=ROOT) == 0

    body = body_of(github)
    assert (
        "#### Release\n\n📦 Merging this pull request makes the next release **" in body
    )
    assert "| `src/app.py` | 0.00 % | 100.00 % |" in body
    assert "#### Website\n\n🌐 The check *docs* has kept no build" in body
    assert (
        "- [`docs/guide.md`](https://dennis-otto.github.io/repo-blueprint/guide.html)"
        in body
    )


def test_report_from_the_command_line_with_the_parts_of_workflows(
    tmp_path: Path,
) -> None:
    # The catalog of the default branch declares the parts; a workflow kept the
    # artifact of one of them for the head, the other one hasn't run.
    write(
        tmp_path,
        ".github/checks.project.toml",
        '[report.card-size]\ntitle = "The size of the card"\n'
        'replaces = "<!-- card-size -->"\n[report.visual]\ntitle = "Visual tests"\n',
    )
    github = FakeGitHub()
    github.finish()
    github.reports["pr-report-card-size"] = "| File | Size |\n| --- | ---: |\n| a | 9 |"
    old = {"id": 800, "user": {"login": BOT}, "body": "<!-- card-size -->\nOld"}
    github.comments.append(old)
    command = ["--repo", REPO, "coach", "report", SHA, "--pull", "42"]

    assert cli.main(command, api=Api(runner=github), root=tmp_path) == 0

    body = body_of(github)
    assert (
        "#### The size of the card\n\n| `File` | `Size` |\n| --- | ---: |\n"
        "| `a` | `9` |\n\n<sub>From the artifact [`pr-report-card-size`]"
        f"(https://github.com/{REPO}/actions/runs/30/artifacts/31).</sub>"
    ) in body
    assert "Visual tests" not in body
    assert github.downloads == [
        f"run download 30 --repo {REPO} --name pr-report-card-size"
    ]
    # The old comment of the workflow is gone: the part says what it said.
    assert ("DELETE", f"repos/{REPO}/issues/comments/800") in github.writes()


@pytest.mark.parametrize(
    ("report_text", "base", "shown"),
    [
        # A report from a fork that is no XML: the report goes without coverage.
        ("<coverage", "", None),
        # main has no report yet.
        (COVERAGE.format(hits=1), "missing.xml", "main has no coverage report yet"),
    ],
)
def test_the_coverage_of_the_report_from_the_command_line(
    tmp_path: Path, report_text: str, base: str, shown: str | None
) -> None:
    github = FakeGitHub()
    head = tmp_path / "head.xml"
    head.write_text(report_text, encoding="utf-8")
    command = ["--repo", REPO, "coach", "report", SHA, "--pull", "42"]
    command += [
        "--coverage",
        str(head),
        "--coverage-base",
        base and str(tmp_path / base),
    ]

    assert cli.main(command, api=Api(runner=github), root=ROOT) == 0

    body = body_of(github)
    assert ("#### Coverage" in body) == (shown is not None)
    assert shown is None or shown in body


def test_the_report_compares_the_lcov_reports_of_node(tmp_path: Path) -> None:
    # The CI of a Node package keeps lcov.info, which the coach reads as LCOV, by
    # its name; one that isn't UTF-8 leaves the coverage out of the report.
    github = FakeGitHub()
    for folder, hits in (("head", 1), ("base", 0)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "lcov.info").write_text(
            f"SF:src/index.ts\nDA:1,{hits}\nend_of_record\n", encoding="utf-8"
        )
    command = ["--repo", REPO, "coach", "report", SHA, "--pull", "42"]
    command += ["--coverage", str(tmp_path / "head/lcov.info")]
    command += ["--coverage-base", str(tmp_path / "base/lcov.info")]

    assert cli.main(command, api=Api(runner=github), root=ROOT) == 0
    assert "| `src/index.ts` | 0.00 % | 100.00 % |" in body_of(github)

    (tmp_path / "head/lcov.info").write_bytes(b"SF:\xff\n")
    github = FakeGitHub()
    assert cli.main(command, api=Api(runner=github), root=ROOT) == 0
    assert "#### Coverage" not in body_of(github)


@pytest.mark.parametrize(
    "arguments",
    [["coach", "report", "abc"], ["coach", "report", SHA, "--pull", "42; rm"]],
)
def test_report_takes_only_a_commit_and_a_number(
    arguments: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(arguments, api=Api(runner=FakeGitHub())) == 2
    assert "a commit is 40 hex digits" in capsys.readouterr().err


def test_report_with_a_broken_catalog(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, ".github/checks.toml", "[check.lint]\n")

    result = cli.main(
        ["--repo", REPO, "coach", "report", SHA],
        api=Api(runner=FakeGitHub()),
        root=tmp_path,
    )

    assert result == 2
    assert "needs the text title" in capsys.readouterr().err


def test_the_fix_of_signed_commits_signs_a_branch_that_is_on_its_base_already(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Most branches that lack a signature start from the newest commit of their
    # base, and a rebase onto it rewrites nothing unless it is forced to.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")
    # A signer that always fails shows that git tried to sign.
    (tmp_path / "gitconfig").write_text("[gpg]\n\tprogram = false\n", encoding="utf-8")
    repository = tmp_path / "repository"

    def git(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *arguments], cwd=repository, capture_output=True, text=True
        )

    repository.mkdir()
    for arguments in (
        ["init", "--initial-branch=main"],
        ["commit", "--allow-empty", "--message", "base"],
        ["switch", "--create", "your-branch"],
        ["commit", "--allow-empty", "--message", "unsigned"],
    ):
        assert git(*arguments).returncode == 0
    (rebase,) = [
        command
        for command in catalog().checks["signed commits"].commands
        if command.startswith("git rebase")
    ]

    result = git(*shlex.split(rebase.replace("FETCH_HEAD", "main"))[1:])

    assert result.returncode != 0
    assert "gpg failed to sign" in result.stderr
