"""Tests of the changelog of releases: the text of Unreleased and release-please's list."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from blueprint import cli
from blueprint.changelog import (
    KINDS,
    Changelog,
    Fragment,
    FragmentError,
    beta_notes,
    checked,
    fragment_problems,
    heal,
    healed,
    known_headings,
    meant_kind,
    merge_headings,
    read_fragments,
    release_changelog,
    release_notes,
    released_fragments,
    version_heading,
    with_fragments,
)

REPO = "Dennis-Otto/demo"
COMPARE = "https://github.com/Dennis-Otto/demo/compare/v1.2.2...v1.3.0"
PREAMBLE = "# Changelog\n\nAll notable changes, by release.\n\n"
OLDER = "## 1.2.2\n\n### Fixed\n\n- An older fix.\n"
CURATED = "### New\n\n- **Voices:** start a game by voice (#12).\n"
GENERATED = (
    f"## [1.3.0]({COMPARE}) (2026-10-08)\n\n\n### Features\n\n"
    "* start a game by voice ([#12](https://github.com/Dennis-Otto/demo/issues/12))\n"
)


def main_changelog(unreleased: str = CURATED) -> str:
    return f"{PREAMBLE}## Unreleased\n\n{unreleased}\n{OLDER}"


def branch_changelog(main: str, version: str = "1.3.0") -> str:
    """What release-please writes: its section before the first version heading."""
    entry = GENERATED.replace("1.3.0", version)
    index = main.index("\n## 1.2.2")
    return f"{main[:index]}\n\n{entry}\n{main[index + 1 :]}"


def test_the_text_of_unreleased_becomes_the_section_of_the_release() -> None:
    main = main_changelog()
    result = release_changelog("1.3.0", main, branch_changelog(main))
    assert result == (
        f"{PREAMBLE}## Unreleased\n\n"
        f"## [1.3.0]({COMPARE}) (2026-10-08)\n\n{CURATED}\n{OLDER}"
    )


def test_without_text_the_section_lists_the_pull_requests() -> None:
    main = main_changelog(unreleased="")
    result = release_changelog("1.3.0", main, branch_changelog(main))
    assert "## Unreleased\n\n## [1.3.0]" in result
    assert "### Features\n\n* start a game by voice" in result
    assert result.endswith(OLDER)


def test_the_first_release_keeps_the_preamble_that_release_please_replaces() -> None:
    main = f"{PREAMBLE}## Unreleased\n\n{CURATED}"
    # Without a version heading, release-please writes a new file.
    branch = "# Changelog\n\n## 0.1.0 (2026-10-08)\n\n\n### Features\n\n* the start\n"
    result = release_changelog("0.1.0", main, branch)
    assert result == f"{PREAMBLE}## Unreleased\n\n## 0.1.0 (2026-10-08)\n\n{CURATED}"


def test_a_changelog_without_unreleased_gets_the_heading() -> None:
    main = f"{PREAMBLE}{OLDER}"
    result = release_changelog("1.3.0", main, branch_changelog(main))
    assert result.startswith(f"{PREAMBLE}## Unreleased\n\n## [1.3.0]")
    assert "* start a game by voice" in result


def test_a_changelog_of_headings_alone_is_written_in_full() -> None:
    branch = "## 0.1.0 (2026-10-08)\n\n* the start\n"
    result = release_changelog("0.1.0", "", branch)
    assert result == "## Unreleased\n\n## 0.1.0 (2026-10-08)\n\n* the start\n"


def test_a_prerelease_keeps_the_text_for_the_release() -> None:
    main = main_changelog()
    branch = branch_changelog(main, version="1.3.0-beta.1")
    result = release_changelog("1.3.0-beta.1", main, branch)
    assert result.startswith(f"{PREAMBLE}## Unreleased\n\n{CURATED}\n## [1.3.0-beta.1]")
    assert "* start a game by voice" in result


def test_a_branch_without_the_section_stays_as_it_is() -> None:
    main = main_changelog()
    assert release_changelog("2.0.0", main, main) == main


def test_writing_the_changelog_again_changes_nothing() -> None:
    main = main_changelog()
    once = release_changelog("1.3.0", main, branch_changelog(main))
    assert release_changelog("1.3.0", main, once) == once


def test_a_section_of_the_version_on_main_is_replaced() -> None:
    main = f"{PREAMBLE}## Unreleased\n\n{CURATED}\n## v1.3.0\n\n- stale\n\n{OLDER}"
    branch = f"{PREAMBLE}{GENERATED}\n{OLDER}"
    result = release_changelog("1.3.0", main, branch)
    assert "stale" not in result
    assert result.count("1.3.0") == 2  # the heading and the comparison


@given(
    st.lists(
        st.text(alphabet="abc xyz-*.#()", min_size=1, max_size=20).filter(
            lambda line: not line.startswith(("## ", "### "))
        ),
        max_size=6,
    )
)
def test_the_text_of_unreleased_reaches_the_release_once(lines: list[str]) -> None:
    text = "\n".join(lines)
    main = main_changelog(unreleased=f"{text}\n" if text.strip() else "")
    once = release_changelog("1.3.0", main, branch_changelog(main))
    assert release_changelog("1.3.0", main, once) == once
    release = Changelog.parse(once)
    assert release.sections[0] == ("## Unreleased", "\n\n")
    if text.strip():
        assert release.sections[1][1].strip("\n") == text.strip("\n")
    assert once.endswith(OLDER)


def test_a_kind_of_change_that_two_pull_requests_start_is_one_heading() -> None:
    unreleased = (
        "### Features\n\n- **Voices:** start a game by voice (#12).\n\n"
        "### Bug fixes\n\n- A fix (#13).\n\n"
        "### Features\n\n- **Cards:** a new card (#14).\n"
    )
    main = main_changelog(unreleased=unreleased)
    result = release_changelog("1.3.0", main, branch_changelog(main))

    assert result.count("### Features") == 1
    assert (
        "### Features\n\n- **Voices:** start a game by voice (#12).\n"
        "- **Cards:** a new card (#14).\n\n### Bug fixes\n\n- A fix (#13).\n\n## 1.2.2"
    ) in result
    assert release_changelog("1.3.0", main, result) == result


@pytest.mark.parametrize(
    ("older", "kept"),
    [
        # The name that the released sections took last, or that of the blueprint.
        ("### Fixed\n\n- An older fix.\n", "Fixed"),
        (
            "### Bug fixes\n\n- Older.\n\n## 1.2.1\n\n### Fixed\n\n- Oldest.\n",
            "Bug fixes",
        ),
        ("### Added\n\n- Something.\n", "Bug fixes"),
    ],
)
def test_two_names_of_one_kind_of_change_are_one_heading(older: str, kept: str) -> None:
    # Two fragments of Dennis-Otto/homedarts-for-autodarts gave the release 2.20.0 a
    # section Bug fixes and another one Fixed.
    main = f"{PREAMBLE}## Unreleased\n\n### Fixed\n\n- By hand.\n\n## 1.2.2\n\n{older}"
    fragments = [
        Fragment("changelog.d/a.md", "### Bug fixes\n\n- One.\n"),
        Fragment("changelog.d/b.md", "### Fixed\n\n- Two.\n\n### Added\n\n- New.\n"),
    ]

    result = release_changelog("1.3.0", main, branch_changelog(main), fragments)

    section = result.partition("## 1.2.2")[0]
    assert f"### {kept}\n\n- By hand.\n- One.\n- Two.\n" in section
    # A kind with one name in the release keeps it.
    assert re.findall("^### (.+)$", section, re.M) == [kept, "Added"]


def test_merged_headings_keep_an_introduction_and_paragraphs() -> None:
    text = (
        "A word first.\n\n### Notes\n\nA paragraph.\n\n"
        "### Empty\n\n### Notes\n\nAnother one.\n\n### Empty\n"
    )

    assert merge_headings(text) == (
        "A word first.\n\n### Notes\n\nA paragraph.\n\nAnother one.\n\n### Empty\n"
    )


def test_a_beta_shows_each_kind_of_change_once() -> None:
    unreleased = "### Features\n\n- One (#1).\n\n### Features\n\n- Two (#2).\n"
    notes = beta_notes("1.3.0-beta.1", main_changelog(unreleased=unreleased))

    assert "### Features\n\n- One (#1).\n- Two (#2).\n" in notes


def test_the_notes_show_the_text_and_then_every_pull_request() -> None:
    main = main_changelog()
    changelog = release_changelog("1.3.0", main, branch_changelog(main))
    notes = release_notes("1.3.0", changelog, GENERATED)
    assert notes.startswith(CURATED)
    assert "\n## Every pull request of this release\n\n### Features\n" in notes
    assert "### Features\n\n* start a game by voice" in notes
    assert notes.endswith(f"[Compare with the previous release]({COMPARE})\n")
    # A second run of the release job leaves the notes as they are.
    assert release_notes("1.3.0", changelog, notes) == notes


def test_notes_without_text_are_those_of_release_please() -> None:
    main = main_changelog(unreleased="")
    changelog = release_changelog("1.3.0", main, branch_changelog(main))
    assert release_notes("1.3.0", changelog, GENERATED) == GENERATED
    assert release_notes("9.9.9", changelog, GENERATED) == GENERATED


def test_notes_of_release_please_without_a_heading() -> None:
    changelog = f"{PREAMBLE}## 1.3.0\n\n{CURATED}"
    notes = release_notes("1.3.0", changelog, "* a pull request\n")
    assert notes.startswith(CURATED)
    assert "* a pull request" in notes
    assert "Compare" not in notes


def test_the_command_line_writes_the_changelog_and_the_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without changelog.d/ in the folder, the release has no fragments.
    monkeypatch.chdir(tmp_path)
    main = main_changelog()
    files = {
        "main.md": main,
        "branch.md": branch_changelog(main),
        "notes.md": GENERATED,
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    paths = {name: str(tmp_path / name) for name in files}

    assert (
        cli.main(
            ["changelog", "release", "1.3.0", paths["main.md"], paths["branch.md"]]
        )
        == 0
    )
    changelog = capsys.readouterr().out
    assert changelog == release_changelog("1.3.0", main, branch_changelog(main))
    (tmp_path / "release.md").write_text(changelog, encoding="utf-8")
    assert (
        cli.main(
            [
                "changelog",
                "notes",
                "1.3.0",
                str(tmp_path / "release.md"),
                paths["notes.md"],
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.startswith(CURATED)


def test_the_command_line_names_a_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = str(tmp_path / "missing.md")
    assert cli.main(["changelog", "notes", "1.3.0", missing, missing]) == 2
    assert "missing.md" in capsys.readouterr().err


def test_the_command_line_names_a_file_that_is_no_utf8(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # As > of PowerShell 5 writes a file.
    utf16 = tmp_path / "CHANGELOG.md"
    utf16.write_bytes(main_changelog().encode("utf-16"))
    sbom = tmp_path / "sbom.json"
    sbom.write_text("<html>", encoding="utf-8")

    for arguments in (
        ["changelog", "notes", "1.3.0", str(utf16), str(utf16)],
        ["beta", "1.3.0-beta.1", "--file", str(utf16)],
        ["fragments", "--file", str(utf16)],
        ["vex", REPO, "v1.3.0", "2026-10-08T00:00:00Z", "--file", str(utf16)],
        ["notices", "v1.3.0", str(utf16)],
    ):
        assert cli.main(arguments) == 2, arguments
        out, err = capsys.readouterr()
        assert out == ""
        assert err == f"blueprint.py: {utf16} is no text in UTF-8\n"
    assert cli.main(["notices", "v1.3.0", str(sbom)]) == 2
    assert capsys.readouterr().err.startswith("blueprint.py: Expecting value")


def test_a_beta_shows_what_main_holds() -> None:
    notes = beta_notes("1.3.0-beta.2", main_changelog())

    assert notes.startswith("A beta of the next release, 1.3.0, ")
    assert CURATED.strip() in notes
    assert notes.endswith("\n")


def test_a_beta_without_text_says_so() -> None:
    notes = beta_notes("1.3.0-beta.1", main_changelog(unreleased=""))

    assert "not described yet" in notes
    assert beta_notes("1.3.0-beta.1", PREAMBLE) == notes


def test_the_command_line_writes_the_notes_of_a_beta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(main_changelog(), encoding="utf-8")

    assert cli.main(["beta", "1.3.0-beta.1", "--file", str(changelog)]) == 0

    assert capsys.readouterr().out == beta_notes("1.3.0-beta.1", main_changelog())


# Fragments: a file of its own in changelog.d/ for each pull request, which conflicts
# with nothing; the release takes them in with the text of Unreleased.

FEATURE = "### Features\n\n- **Cards:** a new card (#14).\n"
FIX = "### Bug fixes\n\n- **Token:** stays secret (#15).\n"


def fragment(name: str, text: str) -> Fragment:
    return Fragment(f"changelog.d/{name}", text)


def section_of(changelog: str, version: str = "1.3.0") -> str:
    """The text of the section of the version, without the blank lines around it."""
    log = Changelog.parse(changelog)
    found = log.find(version_heading(version))
    assert found is not None
    return log.sections[found][1].strip("\n")


def test_the_fragments_join_the_text_of_unreleased_in_the_section() -> None:
    main = main_changelog()
    fragments = [
        fragment("a-cards.md", f"{FEATURE}\n### Bug fixes\n\n- A fix of a (#16).\n"),
        fragment("b-token.md", FIX),
        fragment("c-voices.md", "### New\n\n- **Voices:** in German too (#17).\n"),
    ]

    result = release_changelog("1.3.0", main, branch_changelog(main), fragments)

    # The headings of Unreleased first, then the kinds that only the fragments bring,
    # each kind with the entries of the fragments by their names.
    assert section_of(result) == (
        "### New\n\n- **Voices:** start a game by voice (#12).\n"
        "- **Voices:** in German too (#17).\n\n"
        "### Features\n\n- **Cards:** a new card (#14).\n\n"
        "### Bug fixes\n\n- A fix of a (#16).\n- **Token:** stays secret (#15)."
    )
    assert result.startswith(f"{PREAMBLE}## Unreleased\n\n## [1.3.0]")
    assert result.endswith(OLDER)
    # A second run of the release bot changes nothing.
    assert release_changelog("1.3.0", main, result, fragments) == result
    assert released_fragments("1.3.0", result, fragments) == [
        "changelog.d/a-cards.md",
        "changelog.d/b-token.md",
        "changelog.d/c-voices.md",
    ]


def test_fragments_alone_list_the_kinds_of_change_in_their_order() -> None:
    main = main_changelog(unreleased="")
    fragments = [
        fragment("a-fix.md", "### Fixed\n\n- First fix.\n"),
        fragment("b-security.md", "### Security\n\n- A secret.\n"),
        fragment("c-added.md", "### Added\n\n- An addition.\n"),
        fragment("d-fix.md", "### Fixed\n\n- Second fix.\n"),
    ]

    result = release_changelog("1.3.0", main, branch_changelog(main), fragments)

    assert section_of(result) == (
        "### Added\n\n- An addition.\n\n"
        "### Fixed\n\n- First fix.\n- Second fix.\n\n"
        "### Security\n\n- A secret."
    )
    # Not the list of release-please, which only a release without text shows.
    assert "start a game by voice" not in result


def test_a_heading_with_more_spaces_is_the_same_kind_of_change() -> None:
    main = main_changelog(unreleased="")
    fragments = [
        fragment("a-fix.md", "###  Fixed \n\n- First fix.\n"),
        fragment("b-added.md", "###   Added\n\n- An addition, for #14.\n"),
        fragment("c-fix.md", "### Fixed\n\n- Second fix.\n"),
    ]

    # The check takes such a heading, and the release puts it with its kind, in the
    # order of the kinds, instead of under a heading of its own at the end.
    assert fragment_problems(fragments, main) == []
    result = release_changelog("1.3.0", main, branch_changelog(main), fragments)
    assert section_of(result) == (
        "### Added\n\n- An addition, for #14.\n\n"
        "### Fixed\n\n- First fix.\n- Second fix."
    )
    # The same for a heading of Unreleased that a fragment joins.
    spaced = main_changelog(unreleased="###  Features\n\n- One (#1).\n")
    result = release_changelog(
        "1.3.0", spaced, branch_changelog(spaced), [fragment("cards.md", FEATURE)]
    )
    assert section_of(result) == (
        "### Features\n\n- One (#1).\n- **Cards:** a new card (#14)."
    )


def test_a_prerelease_leaves_the_fragments_for_the_release() -> None:
    main = main_changelog()
    branch = branch_changelog(main, version="1.3.0-beta.1")
    fragments = [fragment("b-token.md", FIX)]

    result = release_changelog("1.3.0-beta.1", main, branch, fragments)

    assert result.startswith(f"{PREAMBLE}## Unreleased\n\n{CURATED}\n## [1.3.0-beta.1]")
    assert "stays secret" not in result
    assert released_fragments("1.3.0-beta.1", branch, fragments) == []


def test_no_fragment_leaves_before_release_please_writes_the_section() -> None:
    main = main_changelog()
    fragments = [fragment("b-token.md", FIX)]

    assert release_changelog("2.0.0", main, main, fragments) == main
    assert released_fragments("2.0.0", main, fragments) == []


@given(
    st.lists(
        st.tuples(
            st.sampled_from(KINDS),
            st.lists(st.text(alphabet="abcxyz ", min_size=1, max_size=8), min_size=1),
        ),
        max_size=6,
    )
)
def test_every_entry_of_the_fragments_reaches_the_release_once(
    contents: list[tuple[str, list[str]]],
) -> None:
    main = main_changelog()
    fragments = [
        fragment(
            f"f{number}.md",
            f"### {kind}\n\n"
            + "".join(
                f"- {number}.{index} {entry}\n" for index, entry in enumerate(entries)
            ),
        )
        for number, (kind, entries) in enumerate(contents)
    ]

    once = release_changelog("1.3.0", main, branch_changelog(main), fragments)

    section = section_of(once)
    for number, (_, entries) in enumerate(contents):
        for index in range(len(entries)):
            assert section.count(f"- {number}.{index} ") == 1
    assert CURATED.strip() in section
    assert Changelog.parse(once).sections[0] == ("## Unreleased", "\n\n")
    assert release_changelog("1.3.0", main, once, fragments) == once
    assert len(released_fragments("1.3.0", once, fragments)) == len(fragments)


def test_a_beta_shows_the_fragments_too() -> None:
    notes = beta_notes("1.3.0-beta.1", main_changelog(), [fragment("b-token.md", FIX)])

    assert f"{CURATED}\n{FIX}" in notes


@pytest.mark.parametrize(
    ("name", "text", "problem"),
    [
        # A name that a release or the check might read differently.
        (
            "fix token.md",
            FIX,
            "changelog.d/fix token.md: is no fragment. Name a fragment with letters, "
            "digits, dots, dashes and underscores, ending in .md, such as "
            "changelog.d/dark-mode.md.",
        ),
        ("notes.txt", FIX, "changelog.d/notes.txt: is no fragment."),
        ("empty.md", " \n\n", "changelog.d/empty.md: says nothing."),
        (
            "early.md",
            f"The token stays secret.\n\n{FIX}",
            "changelog.d/early.md: starts with `The token stays secret.` outside a "
            "heading.",
        ),
        (
            "section.md",
            f"{FIX}\n## 1.4.0\n\n- More.\n",
            "changelog.d/section.md: has the heading `## 1.4.0`, which would start a "
            "section of the changelog of its own.",
        ),
        # A title, as Markdown takes it, would land in the changelog and the notes.
        (
            "title.md",
            f"{FIX}\n# Release notes\n",
            "changelog.d/title.md: has the heading `# Release notes`, which would "
            "start a section of the changelog of its own.",
        ),
        ("indented.md", f"{FIX}\n   ## 1.4.0\n", "has the heading `## 1.4.0`"),
        ("hash.md", f"{FIX}\n#\n", "has the heading `#`"),
        (
            "typo.md",
            "### Fixes\n\n- A fix.\n",
            "changelog.d/typo.md: `### Fixes` is no kind of change of the changelog. "
            "Did you mean `### Fixed`? The kinds: Breaking changes, Features, Added, "
            "Changes, Changed, Deprecated, Removed, Bug fixes, Fixed, Performance, "
            "Security, New.",
        ),
        ("case.md", "### bug fixes\n\n- A fix.\n", "Did you mean `### Bug fixes`?"),
        (
            "unknown.md",
            "### Zebras\n\n- A zebra.\n",
            "changelog.d/unknown.md: `### Zebras` is no kind of change of the "
            "changelog. The kinds: Breaking changes,",
        ),
        (
            "bare.md",
            f"### Features\n\n{FIX}",
            "changelog.d/bare.md: `### Features` has no entry. Write one below it, or "
            "remove the heading.",
        ),
        # Text of the fragment stays code on one line, cut to length.
        (
            "long.md",
            "### " + "`x` " * 30 + "\n\n- A fix.\n",
            "changelog.d/long.md: `### 'x' 'x' 'x' 'x' 'x' 'x' 'x' 'x' 'x' 'x' 'x' "
            "'x' 'x' 'x'…` is no kind",
        ),
    ],
)
def test_a_fragment_that_a_release_cannot_take_in_is_named_with_its_fix(
    name: str, text: str, problem: str
) -> None:
    main = main_changelog()
    problems = fragment_problems([fragment("good.md", FIX), fragment(name, text)], main)

    assert len(problems) == 1
    assert problem in problems[0]
    with pytest.raises(FragmentError) as raised:
        release_changelog("1.3.0", main, branch_changelog(main), [fragment(name, text)])
    assert raised.value.problems == problems
    assert str(raised.value) == problems[0]
    with pytest.raises(FragmentError):
        beta_notes("1.3.0-beta.1", main, [fragment(name, text)])


def test_a_fragment_takes_the_headings_that_the_changelog_has() -> None:
    project = fragment("voices.md", "### New\n\n- Voices.\n")

    # The changelog of the tests has "### New" and "### Fixed"; a new one has none.
    assert known_headings(main_changelog()) == [*KINDS, "New"]
    assert fragment_problems([project], main_changelog()) == []
    assert "is no kind of change" in fragment_problems([project], PREAMBLE)[0]


@pytest.mark.parametrize(
    ("heading", "kind"),
    [
        # The closest kind, also when another is close too: Bug fixes, for Fixes.
        ("Fixes", "Fixed"),
        ("bug fixes", "Bug fixes"),
        ("Bugfix", "Bug fixes"),
        ("FEATURES", "Features"),
        ("Feature", "Features"),
        # A heading of the changelog, which a fragment may use too.
        ("news", "New"),
        # As close to Changes as to Changed: a person decides.
        ("Change", None),
        # Only somewhat close to a kind: the fix would turn their meaning around.
        ("Improved", None),
        ("Renamed", None),
        ("Reverted", None),
        ("Removed features", None),
        ("Features removed", None),
        ("Added and changed", None),
        ("Chores", None),
        ("Zebras", None),
        ("1.4.0", None),
        ("", None),
    ],
)
def test_a_heading_means_a_kind_of_change_only_when_no_other_is_as_close(
    heading: str, kind: str | None
) -> None:
    assert meant_kind(heading, known_headings(main_changelog())) == kind


def test_a_fragment_heals_each_heading_that_surely_means_a_kind_of_change() -> None:
    known = known_headings(main_changelog())
    text = (
        "### Fixes\r\n\r\n- **Token:** stays secret.\r\n"
        "## Features\n\n- **Cards:** a new card.\n"
        "   ## bug fixes  \n\n- A fix.\n"
        "###  Fixed \n\n- Kept as it is.\n"
        "### Change\n\n- Changes or Changed?\n"
        "## 1.4.0\n# Release notes\n#\n#### Fixes\n- **Fixes** in a line.\n"
    )

    result, renamed = healed(text, known)

    # Each line ending stays, and so does every heading that surely means no kind.
    assert result == (
        "### Fixed\r\n\r\n- **Token:** stays secret.\r\n"
        "### Features\n\n- **Cards:** a new card.\n"
        "### Bug fixes\n\n- A fix.\n"
        "###  Fixed \n\n- Kept as it is.\n"
        "### Change\n\n- Changes or Changed?\n"
        "## 1.4.0\n# Release notes\n#\n#### Fixes\n- **Fixes** in a line.\n"
    )
    assert renamed == [
        ("### Fixes", "### Fixed"),
        ("## Features", "### Features"),
        ("## bug fixes", "### Bug fixes"),
    ]
    # What the release reads of the fragment, and its problems, which are left for a
    # person: the heading that means no kind for sure and the headings of sections.
    problems = fragment_problems([fragment("typo.md", result)], main_changelog())
    assert [re.findall("`([^`]*)`", problem)[0] for problem in problems] == [
        "## 1.4.0",
        "# Release notes",
        "#",
        "### Change",
    ]
    # Healed once, a fragment stays as it is.
    assert healed(result, known) == (result, [])


# An entry with an example, whose lines look like headings of the changelog.
EXAMPLE = (
    "### Features\n\n- **Install:** one command does it (#18):\n\n"
    "  ```sh\n  # download it\n  ## features\n### Fixes\n## 1.4.0\n  ```\n\n"
    "  ~~~~yaml\n# ```\n~~~\n## [Unreleased]\n  ~~~~\n"
)


def test_a_comment_in_a_block_of_code_is_no_heading() -> None:
    main = main_changelog(unreleased="")
    fragments = [
        fragment("a-install.md", EXAMPLE),
        fragment("b-quote.md", "### Security\n\n- ```sh\n# a comment\n```\n"),
        fragment("c-token.md", FIX),
    ]

    # The check takes it, the fix leaves the code alone, and the release takes it whole.
    assert fragment_problems(fragments, main) == []
    known = known_headings(main)
    assert healed(EXAMPLE, known) == (EXAMPLE, [])
    crlf = EXAMPLE.replace("\n", "\r\n")
    assert healed(crlf, known) == (crlf, [])
    result = release_changelog("1.3.0", main, branch_changelog(main), fragments)
    assert section_of(result) == (
        f"{EXAMPLE}\n{FIX}\n### Security\n\n- ```sh\n# a comment\n```"
    )
    assert release_changelog("1.3.0", main, result, fragments) == result
    # The text of Unreleased and the notes of a release keep their code as well.
    text = main_changelog(unreleased=EXAMPLE)
    assert [heading for heading, _ in Changelog.parse(text).sections] == [
        "## Unreleased",
        "## 1.2.2",
    ]
    assert known_headings(text) == [*KINDS]
    assert merge_headings(f"{EXAMPLE}\n{FEATURE}") == (
        f"{EXAMPLE}\n- **Cards:** a new card (#14).\n"
    )


def test_a_fence_without_its_end_hides_no_release() -> None:
    text = f"{PREAMBLE}## 1.3.0\n\n```sh\n# a comment\n\n{OLDER}"

    assert [heading for heading, _ in Changelog.parse(text).sections] == [
        "## 1.3.0",
        "## 1.2.2",
    ]
    # Code in a line opens no block.
    line = "### Fixed\n\n- Of ```` ```sh ```` the row.\n\n```a``` b\n# A title\n```\n"
    assert (
        "has the heading `# A title`"
        in fragment_problems([fragment("line.md", line)], PREAMBLE)[0]
    )


def test_the_website_shows_the_fragments_under_unreleased() -> None:
    fragments = [
        fragment("a-cards.md", f"{FEATURE}\n{FIX}"),
        fragment("b-voices.md", "### New\n\n- **Voices:** in German too (#17).\n"),
    ]

    shown = with_fragments(main_changelog(), fragments)

    # As the release groups them: the headings of Unreleased first, then the kinds of
    # the fragments in their order, each kind under one heading.
    assert shown == (
        f"{PREAMBLE}## Unreleased\n\n"
        "### New\n\n- **Voices:** start a game by voice (#12).\n"
        "- **Voices:** in German too (#17).\n\n"
        f"{FEATURE}\n{FIX}\n{OLDER}"
    )
    # A changelog without Unreleased gets it first; one without entries in fragments
    # stays as it is, byte for byte.
    assert with_fragments(f"{PREAMBLE}{OLDER}", fragments[:1]) == (
        f"{PREAMBLE}## Unreleased\n\n{FEATURE}\n{FIX}\n{OLDER}"
    )
    odd = "# Changelog\n\n\n\n## Unreleased\n## 1.0.0\n"
    assert with_fragments(odd, []) == odd
    assert (
        with_fragments(odd, [fragment("empty.md", ""), fragment("x.md", "Text")]) == odd
    )


def test_the_command_line_heals_the_headings_of_the_fragments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("CHANGELOG.md").write_text(main_changelog(), encoding="utf-8")
    folder = tmp_path / "changelog.d"
    write_fragments(folder, **{"a-typo": "### Fixes\n\n- A fix.\n", "b-fine": FIX})
    # Written on Windows: a byte order mark and the line endings of Windows stay.
    (folder / "c-windows.md").write_bytes(
        b"\xef\xbb\xbf## Features\r\n\r\n- A card.\r\n"
    )
    (folder / "d-latin.md").write_bytes("### Fixes\n\n- Caf\xe9.\n".encode("latin-1"))
    (folder / "e-empty.md").write_text("", encoding="utf-8")
    (folder / "f-folder").mkdir()

    code = cli.main(["fragments", "--fix"])

    out = capsys.readouterr().out.splitlines()
    assert code == 1
    assert out[:2] == [
        "changelog.d/a-typo.md: renamed `### Fixes` to `### Fixed`.",
        "changelog.d/c-windows.md: renamed `## Features` to `### Features`.",
    ]
    # What a person fixes: the fragment that is no UTF-8, the empty one, the folder.
    assert [line.split(":")[0] for line in out[2:]] == [
        "changelog.d/d-latin.md",
        "changelog.d/e-empty.md",
        "changelog.d/f-folder",
    ]
    assert read(folder / "a-typo.md") == "### Fixed\n\n- A fix.\n"
    assert read(folder / "b-fine.md") == FIX
    assert (folder / "c-windows.md").read_bytes() == (
        b"\xef\xbb\xbf### Features\r\n\r\n- A card.\r\n"
    )
    # Without the fragments that need a person, the check passes; without --fix, the
    # command changes nothing.
    (folder / "d-latin.md").unlink()
    (folder / "e-empty.md").unlink()
    (folder / "f-folder").rmdir()
    (folder / "g-typo.md").write_text("### Feature\n\n- A card.\n", encoding="utf-8")
    assert cli.main(["fragments"]) == 1
    assert read(folder / "g-typo.md") == "### Feature\n\n- A card.\n"
    capsys.readouterr()
    assert cli.main(["fragments", "--fix"]) == 0
    assert capsys.readouterr().out == (
        "changelog.d/g-typo.md: renamed `### Feature` to `### Features`.\n"
        "The 4 fragment(s) in changelog.d/ are fine.\n"
    )
    assert heal(folder, main_changelog()) == []


def test_the_fragments_are_read_by_their_names(tmp_path: Path) -> None:
    folder = tmp_path / "changelog.d"
    folder.mkdir()
    (folder / ".gitkeep").touch()
    (folder / "b-token.md").write_text(FIX, encoding="utf-8")
    (folder / "a-cards.md").write_text(FEATURE, encoding="utf-8")
    (folder / "sub").mkdir()

    # A folder in it counts, so that the check names it.
    assert read_fragments(folder) == [
        fragment("a-cards.md", FEATURE),
        fragment("b-token.md", FIX),
        fragment("sub", ""),
    ]
    assert read_fragments(tmp_path / "missing") == []


def test_a_fragment_with_a_byte_order_mark_or_not_in_utf8_is_read(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "changelog.d"
    folder.mkdir()
    # As PowerShell 5 writes UTF-8, and as an editor writes Latin-1.
    (folder / "a-bom.md").write_bytes(b"\xef\xbb\xbf" + FEATURE.encode())
    (folder / "b-latin.md").write_bytes(
        "### Fixed\n\n- Gr\xfc\xdfe.\n".encode("latin-1")
    )

    fragments = read_fragments(folder)

    assert fragments == [
        fragment("a-bom.md", FEATURE),
        Fragment("changelog.d/b-latin.md", "", readable=False),
    ]
    # The check names the one, and the release stops at it instead of a traceback.
    assert fragment_problems(fragments, main_changelog()) == [
        "changelog.d/b-latin.md: is no text in UTF-8. Save it as UTF-8, the encoding "
        "of the changelog."
    ]
    with pytest.raises(FragmentError):
        checked(fragments, main_changelog())


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_fragments(folder: Path, **fragments: str) -> None:
    folder.mkdir(parents=True)
    (folder / ".gitkeep").touch()
    for name, text in fragments.items():
        (folder / f"{name}.md").write_text(text, encoding="utf-8")


def test_the_command_line_writes_the_release_and_the_fragments_it_takes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # In the root of the repository, with changelog.d/ next to CHANGELOG.md.
    monkeypatch.chdir(tmp_path)
    main = main_changelog()
    write_fragments(tmp_path / "changelog.d", **{"b-token": FIX, "a-cards": FEATURE})
    Path("main.md").write_text(main, encoding="utf-8")
    for version in ("1.3.0", "1.3.0-beta.1"):
        Path(f"{version}.md").write_text(
            branch_changelog(main, version=version), encoding="utf-8"
        )

    arguments = ["changelog", "release", "1.3.0", "main.md", "1.3.0.md"]
    assert cli.main([*arguments, "--taken", "taken.txt"]) == 0
    expected = release_changelog(
        "1.3.0",
        main,
        branch_changelog(main),
        [fragment("a-cards.md", FEATURE), fragment("b-token.md", FIX)],
    )
    assert capsys.readouterr().out == expected
    assert Path("taken.txt").read_bytes() == (
        b"changelog.d/a-cards.md\nchangelog.d/b-token.md\n"
    )
    # A prerelease takes none, and without --taken nothing is written.
    beta = ["changelog", "release", "1.3.0-beta.1", "main.md", "1.3.0-beta.1.md"]
    assert cli.main([*beta, "--taken", "taken.txt"]) == 0
    assert "stays secret" not in capsys.readouterr().out
    assert Path("taken.txt").read_text(encoding="utf-8") == ""
    assert cli.main([*arguments, "--fragments", "elsewhere"]) == 0
    assert capsys.readouterr().out == release_changelog(
        "1.3.0", main, branch_changelog(main)
    )


def test_the_command_line_stops_a_release_at_a_fragment_with_a_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "changelog.d"
    write_fragments(folder, typo="### Fixes\n\n- A fix.\n", empty="")
    main = tmp_path / "main.md"
    main.write_text(main_changelog(), encoding="utf-8")
    branch = tmp_path / "branch.md"
    branch.write_text(branch_changelog(main_changelog()), encoding="utf-8")
    taken = tmp_path / "taken.txt"

    code = cli.main(
        [
            "changelog",
            "release",
            "1.3.0",
            str(main),
            str(branch),
            "--fragments",
            str(folder),
            "--taken",
            str(taken),
        ]
    )

    out, err = capsys.readouterr()
    assert code == 1
    assert out == ""
    assert err.splitlines() == [
        "blueprint.py: changelog.d/empty.md: says nothing. Write what changes for "
        "users below a heading such as `### Features` or `### Bug fixes`.",
        "blueprint.py: changelog.d/typo.md: `### Fixes` is no kind of change of the "
        "changelog. Did you mean `### Fixed`? The kinds: Breaking changes, Features, "
        "Added, Changes, Changed, Deprecated, Removed, Bug fixes, Fixed, "
        "Performance, Security, New.",
    ]
    assert not taken.exists()


def test_the_command_line_writes_the_notes_of_a_beta_with_the_fragments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(main_changelog(), encoding="utf-8")
    write_fragments(tmp_path / "changelog.d", **{"b-token": FIX})
    arguments = ["beta", "1.3.0-beta.1", "--file", str(changelog)]

    assert cli.main([*arguments, "--fragments", str(tmp_path / "changelog.d")]) == 0

    assert capsys.readouterr().out == beta_notes(
        "1.3.0-beta.1", main_changelog(), [fragment("b-token.md", FIX)]
    )


def test_the_command_line_checks_the_fragments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("CHANGELOG.md").write_text(main_changelog(), encoding="utf-8")
    write_fragments(
        tmp_path / "changelog.d", **{"a-voices": "### New\n\n- Voices.\n", "b-fix": FIX}
    )

    assert cli.main(["fragments"]) == 0
    assert capsys.readouterr().out == "The 2 fragment(s) in changelog.d/ are fine.\n"
    # Without the changelog, only the kinds of change are headings of a fragment.
    assert cli.main(["fragments", "--file", "missing.md"]) == 1
    assert capsys.readouterr().out.startswith(
        "changelog.d/a-voices.md: `### New` is no kind of change of the changelog."
    )
    assert cli.main(["fragments", "--folder", "elsewhere"]) == 0
    assert capsys.readouterr().out == "The 0 fragment(s) in elsewhere/ are fine.\n"


def git(repository: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "user.name=Dev", "-c", "user.email=dev@example.com", *arguments],
        cwd=repository,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_pull_requests_with_fragments_merge_one_after_another_without_a_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repository = tmp_path / "repository"
    repository.mkdir()

    def commit(message: str, **files: str | None) -> None:
        for name, text in files.items():
            path = repository / name
            if text is None:
                assert git(repository, "rm", "--quiet", name).returncode == 0
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            assert git(repository, "add", name).returncode == 0
        assert git(repository, "commit", "--quiet", "-m", message).returncode == 0

    def merge(branch: str) -> subprocess.CompletedProcess[str]:
        assert git(repository, "switch", "--quiet", "main").returncode == 0
        return git(repository, "merge", "--no-edit", "--quiet", branch)

    assert git(repository, "init", "--quiet", "--initial-branch=main").returncode == 0
    commit(
        "chore: start",
        **{"CHANGELOG.md": main_changelog(""), "changelog.d/.gitkeep": ""},
    )
    # Three pull requests from the same main; two with fragments, one the old way.
    branches = {
        "cards": {"changelog.d/cards.md": FEATURE},
        "token": {"changelog.d/token.md": FIX},
        "voices": {"CHANGELOG.md": main_changelog()},
        "later": {"changelog.d/later.md": "### Fixed\n\n- Later.\n"},
    }
    for branch, files in branches.items():
        assert (
            git(repository, "switch", "--quiet", "-c", branch, "main").returncode == 0
        )
        commit(f"feat: {branch}", **files)
    for branch in ("cards", "token", "voices"):
        assert merge(branch).returncode == 0, branch

    # The release pull request: the section of the release, without the fragments.
    assert git(repository, "switch", "--quiet", "-c", "release", "main").returncode == 0
    changelog = (repository / "CHANGELOG.md").read_text(encoding="utf-8")
    fragments = read_fragments(repository / "changelog.d")
    branch = branch_changelog(changelog)
    released = release_changelog("1.3.0", changelog, branch, fragments)
    commit(
        "chore: release 1.3.0",
        **{"CHANGELOG.md": released},
        **dict.fromkeys(released_fragments("1.3.0", branch, fragments)),
    )
    assert merge("release").returncode == 0
    # A pull request with a fragment from before the release merges after it, too.
    assert merge("later").returncode == 0

    changelog = (repository / "CHANGELOG.md").read_text(encoding="utf-8")
    section = section_of(changelog)
    for entry in ("start a game by voice", "a new card", "stays secret"):
        assert changelog.count(entry) == 1
        assert entry in section
    assert sorted(path.name for path in (repository / "changelog.d").iterdir()) == [
        ".gitkeep",
        "later.md",
    ]
    # Two pull requests that both write under Unreleased conflict, as before.
    for name, entry in (("one", "- One.\n"), ("two", "- Two.\n")):
        assert git(repository, "switch", "--quiet", "-c", name, "main").returncode == 0
        commit(
            f"fix: {name}", **{"CHANGELOG.md": main_changelog(f"### Fixed\n\n{entry}")}
        )
    assert merge("one").returncode == 0
    assert merge("two").returncode != 0
