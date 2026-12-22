"""Tests of the override that the release bot writes into each merged pull request
for release-please, against a simulated GitHub."""

from __future__ import annotations

import base64
import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from blueprint import cli
from blueprint.github import Api
from blueprint.overrides import (
    as_written,
    follows,
    matters,
    override,
    read_of,
    since_last_release,
    unexpected_version,
    with_override,
    write_overrides,
)
from blueprint.pr_report import END, START

REPO = "Dennis-Otto/demo"
TAG = "v1.0.7"
# The squash commit of a security update of Renovate, whose description quotes the
# release notes and an advisory: the line with print( made release-please skip it.
RENOVATE = """\
fix(deps): update dependency pillow to v13 [security] (#383)

This PR contains the following updates:

| Package | Change |
|---|---|
| pillow | `==12.3.0` → `==13.0.0` |

##### `trigger.py`

```python
print("format=%s mode=%s size=%s" % (im.format, im.mode, im.size), flush=True)
```

**[(Full
Changelog)](https://redirect.github.com/python-pillow/Pillow/compare/12.3.0...13.0.0)**

Signed-off-by: dennis-otto-release-automation[bot] <bot@users.noreply.github.com>
"""


def commit(sha: str, message: str, author: str = "Dennis-Otto") -> dict[str, Any]:
    """A commit as the compare and the list of commits of GitHub show it."""
    kind = "Bot" if author.endswith("[bot]") else "User"
    return {
        "sha": sha,
        "commit": {"message": message},
        "author": {"login": author, "type": kind},
    }


def merged(
    number: int,
    sha: str,
    body: str | None = "The description.",
    association: str = "OWNER",
    kind: str = "User",
) -> Any:
    """A pull request whose squash merge made the commit, as GitHub lists it."""
    return {
        "number": number,
        "merge_commit_sha": sha,
        "merged_at": "2026-10-22T10:00:00Z",
        "body": body,
        "author_association": association,
        "user": {"type": kind},
    }


class FakeGitHub:
    """The parts of GitHub's API that the release bot's overrides use."""

    def __init__(self, commits: Sequence[dict[str, Any]], *, released: bool = True):
        self.released = released
        self.commits = list(commits)
        # The commits that the compare of the latest release and main lists, at most;
        # None when GitHub no longer knows the tag.
        self.compared: int | None = len(self.commits)
        self.pulls: dict[str, list[Any]] = {}
        self.edited: list[tuple[int, str]] = []
        self.calls: list[tuple[str, str]] = []
        # The open pull requests, the version in the manifest of each head, and the
        # commands of gh.
        self.open: list[Any] = []
        self.versions: dict[str, str] = {}
        self.commands: list[str] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if arguments[0] == "pr":
            self.commands.append(" ".join(arguments))
            return subprocess.CompletedProcess(arguments, 0, "", "")
        method, path = arguments[3], arguments[4]
        self.calls.append((method, path))
        code, data = self.route(method, path, json.loads(body) if body else None)
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments,
            0 if code < 400 else 1,
            f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{text}",
            "",
        )

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        own = f"repos/{REPO}"
        if (method, path) == ("GET", own):
            return 200, {"default_branch": "main"}
        if (method, path) == ("GET", f"{own}/releases/latest"):
            return (200, {"tag_name": TAG}) if self.released else (404, None)
        found = re.fullmatch(
            rf"{own}/compare/{TAG}\.\.\.main\?per_page=100&page=(\d+)", path
        )
        if method == "GET" and found:
            if self.compared is None:
                return 404, None
            page = int(found[1])
            listed = self.commits[: self.compared]
            return 200, {
                "total_commits": len(self.commits),
                "commits": listed[(page - 1) * 100 : page * 100],
            }
        if (method, path) == ("GET", f"{own}/commits?sha=main&per_page=100"):
            return 200, list(reversed(self.commits))[:100]
        found = re.fullmatch(rf"{own}/commits/(\w+)/pulls", path)
        if method == "GET" and found:
            return 200, self.pulls.get(found[1], [])
        found = re.fullmatch(rf"{own}/pulls/(\d+)", path)
        if (method, path) == ("GET", f"{own}/pulls?state=open&per_page=100&page=1"):
            return 200, self.open
        content = re.fullmatch(
            rf"{own}/contents/\.release-please-manifest\.json\?ref=(\w+)", path
        )
        if method == "GET" and content:
            text = self.versions.get(content[1])
            if text is None:
                return 404, None
            return 200, {"content": base64.b64encode(text.encode()).decode()}
        if method == "PATCH" and found:
            self.edited.append((int(found[1]), body["body"]))
            return 200, {}
        raise AssertionError(f"unexpected request {method} {path}")


@pytest.mark.parametrize(
    ("message", "wanted"),
    [
        ("fix(deps): update pillow (#1)", True),
        ("feat: a dark mode (#2)\n\nThe body.", True),
        ("perf: faster (#3)", True),
        ("revert: the dark mode (#4)", True),
        ("refactor!: drop the old settings (#5)", True),
        ("docs: the guide (#6)\n\nBREAKING CHANGE: the guide moves", True),
        ("chore: tidy (#7)\n\nRelease-As: 2.0.0", True),
        ("chore: tidy (#8)\n\nrelease-as: v2.0.0", True),
        ("docs: a typo (#9)", False),
        ("chore(deps): update ruff (#10)\n\n**[(Full", False),
        ("chore: release 1.0.8 (#11)", False),
        ("Merge branch 'main'", False),
        ("chore: tidy (#12)\n\nWe talk about Release-As: in the text.", False),
    ],
)
def test_only_a_commit_that_can_change_the_release_matters(
    message: str, wanted: bool
) -> None:
    assert matters(message) is wanted


def test_the_override_is_the_title_and_the_lines_that_release_please_reads() -> None:
    message = (
        "feat!: move the settings (#12)\r\n\r\nSome (text\nRelease-As: 2.0.0  \n"
        "BREAKING CHANGE: the settings move (see the guide\n"
        "Signed-off-by: A Person <a@example.com>\n"
    ).replace("\r\n", "\n")

    assert override(message) == (
        "feat!: move the settings (#12)\n\n"
        "Release-As: 2.0.0\n"
        "BREAKING CHANGE: the settings move (see the guide"
    )
    # A note of a breaking change goes on up to a blank line or the next footer.
    assert override(
        "feat!: move the settings (#13)\n\nBREAKING CHANGE: the settings move to\n"
        "repository.toml, see the guide.\n\nMore (text\n"
        "BREAKING-CHANGE: the old names go\nfor good\nSigned-off-by: A <a@b.c>\n"
        "Release-As: 3.0.0\nnot a note\n"
    ) == (
        "feat!: move the settings (#13)\n\n"
        "BREAKING CHANGE: the settings move to\nrepository.toml, see the guide.\n"
        "BREAKING-CHANGE: the old names go\nfor good\n"
        "Release-As: 3.0.0"
    )
    assert override(RENOVATE) == (
        "fix(deps): update dependency pillow to v13 [security] (#383)"
    )


def test_the_override_is_hidden_at_the_end_of_the_description() -> None:
    assert with_override("The description.\n\n", "fix: x (#1)") == (
        f"The description.\n\n<!-- {START}\nfix: x (#1)\n{END} -->"
    )
    assert (
        with_override("  \n", "fix: x (#1)") == f"<!-- {START}\nfix: x (#1)\n{END} -->"
    )


def test_release_please_reads_only_the_override_of_the_description() -> None:
    # As release-please's preprocessCommitMessage takes it: the text between the
    # markers, trimmed, also inside the HTML comment.
    body = with_override("Fixes #1.\n\n| a | b |", "fix: x (#1)\n\nRelease-As: 1.0.0")
    read = body.split(START)[1].split(END)[0].strip()

    assert read == "fix: x (#1)\n\nRelease-As: 1.0.0"


def test_a_fix_whose_description_breaks_the_parser_gets_its_override() -> None:
    github = FakeGitHub(
        [
            commit("a1", RENOVATE),
            commit("b2", "docs: the guide (#384)\n\nA (b"),
            commit("c3", "chore: release 1.0.8 (#385)\n\nThe notes."),
        ]
    )
    github.pulls = {"a1": [merged(383, "a1")], "b2": [merged(384, "b2")]}

    summary = write_overrides(Api(github), REPO)

    assert github.edited == [
        (
            383,
            f"The description.\n\n<!-- {START}\n"
            f"fix(deps): update dependency pillow to v13 [security] (#383)\n{END} -->",
        )
    ]
    # A commit of a kind that changes nothing of the release is left alone.
    assert ("GET", f"repos/{REPO}/commits/b2/pulls") not in github.calls
    assert summary == (
        "release-please reads the title of these pull requests instead of their"
        " description, which its parser might not take:\n\n"
        "- #383: release-please reads"
        " `fix(deps): update dependency pillow to v13 [security] (#383)`\n"
    )


def test_a_pull_request_with_an_override_or_without_more_is_left_alone() -> None:
    github = FakeGitHub(
        [
            commit("a1", "fix: x (#1)\n\nThe body."),
            commit("b2", "fix: y (#2)"),
            commit("c3", "fix: z (#3)\n\nPushed without a pull request."),
            commit("d4", "fix: w (#4)\n\nThe body."),
        ]
    )
    own = f"<!-- {START}\nfix: w, as the author wants it (#4)\n{END} -->"
    github.pulls = {
        "a1": [merged(1, "a1", f"Text.\n\n<!-- {START}\nfix: x (#1)\n{END} -->")],
        # A pull request that only names the commit, not the one whose merge made it.
        "c3": [{**merged(9, "c3"), "merged_at": None}, merged(10, "other")],
        "d4": [merged(4, "d4", own)],
    }

    summary = write_overrides(Api(github), REPO)

    assert github.edited == []
    # A message that is its own override parses as it is.
    assert ("GET", f"repos/{REPO}/commits/b2/pulls") not in github.calls
    assert summary == (
        "No merged pull request since the last release needs an override.\n"
    )


# The description of a release pull request, by pull-request-header of
# release-please-config.json, and the message of its squash commit, in which GitHub
# broke the lines at 72 columns.
RELEASE_BODY = (
    "The next release: its version follows from the titles of the pull requests merged"
    " since the last one (fix: a patch, feat: a minor, ! or BREAKING CHANGE: a major"
    " version, or a minor one while the version is below 1.0.0), and its notes.\r\n"
)
RELEASE = """\
chore: release 1.10.15 (#697)

The next release: its version follows from the titles of the pull
requests merged since the last one (fix: a patch, feat: a minor, ! or
BREAKING CHANGE: a major version, or a minor one while the version is
below 1.0.0), and its notes.
"""


def test_words_that_github_broke_to_the_start_of_a_line_are_no_footer() -> None:
    fix = RELEASE.replace("chore: release 1.10.15", "fix: name the version")
    github = FakeGitHub([commit("a1", RELEASE), commit("b2", fix)])
    github.pulls = {
        "a1": [merged(697, "a1", RELEASE_BODY)],
        "b2": [merged(698, "b2", RELEASE_BODY)],
    }

    summary = write_overrides(Api(github), REPO)

    # The release pull request changes nothing of the next release, and the fix makes
    # no breaking change.
    assert [number for number, _ in github.edited] == [698]
    assert github.edited[0][1].endswith(
        f"<!-- {START}\nfix: name the version (#697)\n{END} -->"
    )
    assert "#697:" not in summary


def test_a_note_that_github_broke_is_read_as_its_author_wrote_it() -> None:
    note = (
        "BREAKING CHANGE: the settings move from their old file to repository.toml, as"
        " the guide: chapter two, says"
    )
    message = (
        "feat!: move the settings (#12)\n\nBREAKING CHANGE: the settings move from their"
        " old file to repository.toml, as the\nguide: chapter two, says\n\nMore.\n"
    )

    read = as_written(message, f"{note}\n\nMore.")

    assert override(read) == f"feat!: move the settings (#12)\n\n{note}"
    # A footer that whoever merged it added to the message, or took out of it, counts
    # as the message has it.
    added = "docs: x (#13)\n\nThe text.\n\nRelease-As: 2.0.0"
    assert as_written(added, "The text.") == added
    without = "docs: x (#13)\n\nThe text."
    assert as_written(without, "The text.\n\nRelease-As: 2.0.0") == without


def test_a_description_that_only_names_the_marker_still_gets_its_override() -> None:
    # As Dennis-Otto/repo-blueprint#1240, whose fix no release listed: release-please
    # took the rest of its description for the override.
    body = f"The bot reads the `{START}` block, else the merge commit.\n\nFixes #1234."
    github = FakeGitHub([commit("a1", f"fix: close issues (#1240)\n\n{body}")])
    github.pulls = {"a1": [merged(1240, "a1", body)]}

    write_overrides(Api(github), REPO)

    [(number, edited)] = github.edited
    assert number == 1240
    # What release-please takes, and the description below it as it was.
    assert edited.split(START)[1].split(END)[0].strip() == "fix: close issues (#1240)"
    assert edited.endswith(f"\n{END} -->\n\n{body}")
    # The next run leaves it as it is.
    github.pulls["a1"][0]["body"] = edited
    github.edited.clear()
    write_overrides(Api(github), REPO)
    assert github.edited == []


def test_an_empty_description_gets_the_override_alone() -> None:
    github = FakeGitHub(
        [commit("a1", "feat: a dark mode (#7)\n\nSigned-off-by: A <a@b.c>")]
    )
    github.pulls = {"a1": [merged(7, "a1", None)]}

    write_overrides(Api(github), REPO)

    assert github.edited == [(7, f"<!-- {START}\nfeat: a dark mode (#7)\n{END} -->")]


def test_an_edit_that_github_refuses_leaves_the_others_and_release_please(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = FakeGitHub(
        [commit("a1", "fix: x (#1)\n\nThe body."), commit("b2", "fix: y (#2)\n\nMore.")]
    )
    github.pulls = {"a1": [merged(1, "a1")], "b2": [merged(2, "b2")]}
    real = github.route

    def route(method: str, path: str, body: Any) -> tuple[int, Any]:
        if (method, path) == ("PATCH", f"repos/{REPO}/pulls/1"):
            return 422, {"message": "body is too long (maximum is 65536 characters)"}
        return real(method, path, body)

    github.route = route  # type: ignore[method-assign]

    assert cli.main(["--repo", REPO, "commit-overrides"], api=Api(github)) == 0
    captured = capsys.readouterr()
    assert [number for number, _ in github.edited] == [2]
    assert captured.err.startswith(
        "::warning::The release bot couldn't write the override of #1: GitHub answered"
        " 422"
    )
    assert "- #1: GitHub refused the edit: `GitHub answered 422" in captured.out
    assert "- #2: release-please reads `fix: y (#2)`" in captured.out


def shas(github: FakeGitHub) -> list[str]:
    return [each["sha"] for each in since_last_release(Api(github), REPO, "main")]


def test_the_commits_since_the_last_release_come_from_every_page() -> None:
    github = FakeGitHub([commit(f"c{index}", "docs: x") for index in range(230)])

    assert shas(github) == [f"c{index}" for index in range(230)]
    assert [path for _, path in github.calls if "/compare/" in path] == [
        f"repos/{REPO}/compare/{TAG}...main?per_page=100&page={page}"
        for page in (1, 2, 3)
    ]


def test_the_compare_stops_at_a_page_without_commits() -> None:
    github = FakeGitHub([commit(f"c{index}", "docs: x") for index in range(150)])
    # GitHub lists 100 of the 150 commits, and its second page is empty.
    github.compared = 100

    assert shas(github) == [f"c{index}" for index in range(100)]


def test_the_compare_reads_every_commit_of_a_long_release() -> None:
    # With paging, GitHub's compare lists every commit, the newest on the last page.
    github = FakeGitHub([commit(f"c{index}", "docs: x") for index in range(450)])

    assert shas(github) == [f"c{index}" for index in range(450)]
    assert len([path for _, path in github.calls if "/compare/" in path]) == 5


def test_before_the_first_release_the_latest_commits_of_the_branch_count() -> None:
    github = FakeGitHub(
        [commit("a1", "fix: x"), commit("b2", "fix: y")], released=False
    )

    assert shas(github) == ["b2", "a1"]


def test_a_tag_that_github_no_longer_knows_falls_back_to_the_latest_commits() -> None:
    github = FakeGitHub([commit("a1", "fix: x")])
    github.compared = None

    assert shas(github) == ["a1"]


def test_a_later_page_that_github_no_longer_has_ends_the_commits() -> None:
    github = FakeGitHub([commit(f"c{index}", "docs: x") for index in range(150)])

    real = github.route

    def route(method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.endswith("page=2"):
            return 404, None
        return real(method, path, body)

    github.route = route  # type: ignore[method-assign]

    assert shas(github) == [f"c{index}" for index in range(100)]


def test_the_command_prints_the_summary(capsys: pytest.CaptureFixture[str]) -> None:
    github = FakeGitHub([commit("a1", RENOVATE)])
    github.pulls = {"a1": [merged(383, "a1")]}

    assert cli.main(["--repo", REPO, "commit-overrides"], api=Api(github)) == 0
    assert "- #383: release-please reads" in capsys.readouterr().out
    assert [number for number, _ in github.edited] == [383]


# ---------------------------------------------------------------- who sets the version


# What the author of a merged pull request may write into its description at any time,
# also after the merge and after everybody who looked at it.
LATER = f"Thanks!\n\n<!-- {START}\nfeat: a word (#5)\n\nRelease-As: 99.0.0\n{END} -->"


def test_a_description_of_anyone_else_changes_nothing_of_the_release() -> None:
    message = "docs: fix a typo (#5)\n\nThanks!"
    github = FakeGitHub([commit("a1", message, "someone")])
    github.pulls = {"a1": [merged(5, "a1", LATER, "CONTRIBUTOR")]}
    # What release-please would read of it, as its preprocessCommitMessage takes it.
    assert "Release-As: 99.0.0" in read_of(message, LATER)

    write_overrides(Api(github), REPO)

    [(number, edited)] = github.edited
    assert number == 5
    assert read_of(message, edited) == "docs: fix a typo (#5)"
    # The next run leaves it, and one after a further change by its author sets it right
    # again, without one more copy of the override.
    github.pulls["a1"][0]["body"] = edited
    github.edited.clear()
    write_overrides(Api(github), REPO)
    assert github.edited == []
    github.pulls["a1"][0]["body"] = f"{LATER}\n\n{edited}"
    write_overrides(Api(github), REPO)
    [(_, again)] = github.edited
    assert read_of(message, again) == "docs: fix a typo (#5)"
    assert again.count("docs: fix a typo (#5)") == 1


@pytest.mark.parametrize(
    ("author", "association", "kind"),
    [
        ("someone", "NONE", "User"),
        ("someone", "FIRST_TIME_CONTRIBUTOR", "User"),
        # Renovate, whose description quotes the release notes of others.
        ("app[bot]", "OWNER", "Bot"),
    ],
)
def test_only_the_title_of_anyone_else_and_of_a_bot_counts(
    author: str, association: str, kind: str
) -> None:
    body = "Notes.\n\nBREAKING CHANGE: Node 18 goes\n\nRelease-As: 99.0.0"
    message = f"fix(deps): update x (#6)\n\n{body}"
    github = FakeGitHub([commit("a1", message, author)])
    github.pulls = {"a1": [merged(6, "a1", body, association, kind)]}

    write_overrides(Api(github), REPO)

    [(_, edited)] = github.edited
    assert read_of(message, edited) == "fix(deps): update x (#6)"


def test_a_person_of_the_repository_still_sets_the_version_and_the_changes() -> None:
    body = "The text.\n\nRelease-As: 2.0.0"
    own = f"<!-- {START}\nfix: x (#8)\nfeat: y (#8)\n{END} -->"
    github = FakeGitHub(
        [
            commit("a1", f"chore: next (#7)\n\n{body}", "member"),
            commit("b2", f"fix: x (#8)\n\n{own}"),
            commit("c3", "docs: names BEGIN_COMMIT_OVERRIDE (#9)\n\nMore."),
        ]
    )
    github.pulls = {
        "a1": [merged(7, "a1", body, "MEMBER")],
        "b2": [merged(8, "b2", own)],
        "c3": [merged(9, "c3")],
    }

    write_overrides(Api(github), REPO)

    [(number, edited)] = github.edited
    assert number == 7
    assert read_of("", edited) == "chore: next (#7)\n\nRelease-As: 2.0.0"


@pytest.mark.parametrize(
    ("version", "last", "wanted"),
    [
        ("1.2.4", "1.2.3", True),
        ("1.3.0", "1.2.3", True),
        ("2.0.0", "1.2.3", True),
        ("99.0.0", "1.2.3", False),
        ("1.2.5", "1.2.3", False),
        ("1.2.2", "1.2.3", False),
        ("1.2.3", "1.2.3", False),
        ("2.0.0-beta.1", "1.2.3", False),
        ("2.0.0", "2.0.0-beta.1", True),
        ("2.0.0-beta.2", "2.0.0-beta.1", True),
        ("", "1.2.3", False),
        ("1.2.4", "", False),
    ],
)
def test_a_version_follows_by_one_step(version: str, last: str, wanted: bool) -> None:
    assert follows(version, last) is wanted


def release_pull(
    number: int, branch: str = "release-please--branches--main", repo: str = REPO
) -> Any:
    return {
        "number": number,
        "auto_merge": {"merge_method": "squash"},
        "head": {"ref": branch, "sha": f"head{number}", "repo": {"full_name": repo}},
    }


def project(tmp_path: Path, config: dict[str, Any] | None = None) -> Path:
    """The checkout of main, at the last release."""
    (tmp_path / ".release-please-manifest.json").write_text('{".": "1.0.7"}')
    (tmp_path / "release-please-config.json").write_text(
        json.dumps({"packages": {".": config or {}}})
    )
    return tmp_path


def test_a_version_that_nobody_set_stops_the_release_bot(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The author changed the description again right before release-please read it.
    github = FakeGitHub([commit("a1", "docs: fix a typo (#5)", "someone")])
    github.pulls = {"a1": [merged(5, "a1", LATER, "CONTRIBUTOR")]}
    github.open = [
        release_pull(3, repo="someone/demo"),
        release_pull(4, "feat/dark-mode"),
        release_pull(20),
    ]
    github.versions = {"head20": '{".": "99.0.0"}'}
    monkeypatch.chdir(project(tmp_path))

    command = ["--repo", REPO, "release", "version"]
    assert cli.main(command, api=Api(github)) == 1
    out = capsys.readouterr().out
    assert out.startswith("::error title=The version of the release::")
    assert "#20 has the version 99.0.0" in out
    disable = f"pr merge 20 --repo {REPO} --disable-auto"
    assert github.commands == [disable]
    # Without auto-merge there is none to turn off.
    github.open[2]["auto_merge"] = None
    assert cli.main(command, api=Api(github)) == 1
    assert github.commands == [disable]
    # A version of one step passes.
    github.versions = {"head20": '{".": "1.1.0"}'}
    capsys.readouterr()
    assert cli.main(command, api=Api(github)) == 0
    assert capsys.readouterr().out == (
        "The version of the release pull request follows from the last one.\n"
    )


def test_a_version_that_someone_of_the_repository_set_passes(tmp_path: Path) -> None:
    github = FakeGitHub(
        [
            commit("a1", "docs: fix a typo (#5)", "someone"),
            commit("b2", "chore: the beta (#6)\n\nRelease-As: 2.0.0-beta.1"),
            commit("c3", "chore: pushed without a pull request\n\nRelease-As: v3.0.0"),
        ]
    )
    github.pulls = {
        "a1": [merged(5, "a1", LATER, "CONTRIBUTOR")],
        "b2": [merged(6, "b2", "Release-As: 2.0.0-beta.1")],
    }
    github.open = [release_pull(20)]
    root = project(tmp_path)

    for version, passes in {
        "2.0.0-beta.1": True,
        "3.0.0": True,
        "99.0.0": False,
        "4.0.0": False,
    }.items():
        github.versions = {"head20": json.dumps({".": version})}
        assert (unexpected_version(Api(github), REPO, root)[1] == "") is passes
    # The config of the project sets one too.
    project(tmp_path, {"release-as": "4.0.0"})
    github.versions = {"head20": '{".": "4.0.0"}'}
    assert unexpected_version(Api(github), REPO, root) == (None, "")


@pytest.mark.parametrize("manifest", ["{}", '{".": "0.0.0"}'])
def test_the_first_release_takes_the_version_of_the_config(
    tmp_path: Path, manifest: str
) -> None:
    github = FakeGitHub([])
    github.open = [release_pull(20)]
    github.versions = {"head20": '{".": "3.2.1"}'}
    root = project(tmp_path, {"initial-version": "3.2.1"})
    # Only the first one: a later release goes by the steps after the last.
    assert "3.2.1" in unexpected_version(Api(github), REPO, root)[1]

    (tmp_path / ".release-please-manifest.json").write_text(manifest)

    assert unexpected_version(Api(github), REPO, root) == (None, "")


@pytest.mark.parametrize("text", [None, "[]", "{}", "no JSON"])
def test_a_release_pull_request_without_a_version_stops_too(
    tmp_path: Path, text: str | None
) -> None:
    github = FakeGitHub([])
    github.open = [release_pull(20)]
    github.versions = {} if text is None else {"head20": text}

    _, problem = unexpected_version(Api(github), REPO, project(tmp_path))

    assert "#20 has the version none" in problem
