"""Tests of the one commit of the release pull request (decision 1482), against a
simulated GitHub, and of what GitHub's squash takes from the commits, against `main`."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from release_branch import BASE, BRANCH, REPO, FakeGit
from shared import ROOT

from blueprint import cli
from blueprint.branches import NO_RUNS, checks_wait
from blueprint.github import Api, GitHubError
from blueprint.release_commit import (
    WAITING,
    starts_nothing,
    taken_along,
    write,
)

FIRST = "f" * 40
APP = (
    "Co-authored-by: dennis-otto-release-automation[bot]"
    " <321826887+dennis-otto-release-automation[bot]@users.noreply.github.com>"
)


def sign_off() -> str:
    """The sign-off of the commit of release-please, by its config."""
    config = json.loads((ROOT / "release-please-config.json").read_text("utf-8"))
    return f"Signed-off-by: {config['signoff']}"


def of_release_please(version: str) -> str:
    return f"chore: release {version}\n\n{sign_off()}"


# The three commits of #1477 when it merged, and the end of the message that GitHub made
# of them on main, 6a91dfa5, for which it started no workflow.
RELEASE_1_36_0 = (
    of_release_please("1.36.0"),
    f"chore: write the changelog of 1.36.0\n\n{WAITING}",
    "chore: run the checks of 1.36.0",
)
ON_MAIN = (
    "Signed-off-by: The release bot, which starts the checks later [skip ci]"
    " <41898282+github-actions[bot]@users.noreply.github.com>",
    APP,
)


def test_the_squash_takes_the_trailers_of_the_commits_as_it_did_for_1_36_0() -> None:
    # GitHub names the author of the commits itself, in the last line; every other line
    # is one of theirs, and the words in the body of the second commit stayed behind.
    assert taken_along(RELEASE_1_36_0) == list(ON_MAIN[:1])
    assert starts_nothing(RELEASE_1_36_0)
    # The releases before had the account of the app alone, such as 1.35.0, 835d011b.
    before = ["chore: release 1.35.0", "chore: write the changelog of 1.35.0"]
    assert taken_along(before) == []
    assert not starts_nothing(before)


@pytest.mark.parametrize(
    ("message", "nothing"),
    [
        (f"fix: x\n\nco-authored-by: A {NO_RUNS} <a@b>", True),
        ("fix: x\n\nSigned-off-by: A [No CI] <a@b>", True),
        (f"fix: x\n\nA sentence about {NO_RUNS}.", False),
        ("fix: x\n\nSigned-off-by: A <a@b>", False),
        (f"fix: x\n\nThe line Signed-off-by: A {NO_RUNS} is no trailer", False),
    ],
)
def test_only_the_lines_that_the_squash_takes_along_count(
    message: str, nothing: bool
) -> None:
    assert starts_nothing(["docs: y", message]) is nothing


def written(
    github: FakeGit,
    checks: bool,
    files: dict[str, bytes] | None = None,
    gone: Sequence[str] = (),
) -> str:
    return write(
        Api(github), REPO, BRANCH, github.head, "1.1.0", files or {}, gone, checks
    )


def test_whatever_merges_a_release_takes_no_words_to_main() -> None:
    # The whole way of a release: release-please rebuilds the branch, the checks wait,
    # somebody wants the release, and it merges, by whoever and however.
    for changelog in ({"CHANGELOG.md": b"# Changelog\n"}, {}):
        github = FakeGit(of_release_please("1.1.0"))
        assert starts_nothing(github.on_the_branch())
        written(github, checks=False, files=changelog)
        [waiting] = github.on_the_branch()
        assert checks_wait(waiting)
        assert not starts_nothing([waiting])
        written(github, checks=True)
        # GitHub starts the checks of this commit, and it is the only one of the branch.
        assert github.on_the_branch() == ["chore: release 1.1.0"]
        assert taken_along(github.on_the_branch()) == []
        assert github.forced == [True, True]


def test_a_branch_of_before_loses_the_commit_of_release_please_as_well() -> None:
    # A release pull request that 1.36.0 left open has three commits, and its checks may
    # have run already: they run once more rather than bring the words to main.
    for checks in (True, False):
        github = FakeGit(*RELEASE_1_36_0)
        assert "takes the place of the commit of release-please" in written(
            github, checks
        )
        assert not starts_nothing(github.on_the_branch())
        assert len(github.on_the_branch()) == 1


@pytest.mark.parametrize(
    ("message", "checks"),
    [
        # The checks of this commit run, or ran.
        ("chore: release 1.1.0", True),
        # They ran, and somebody turned auto-merge off again.
        ("chore: release 1.1.0", False),
        # They wait still.
        (f"chore: release 1.1.0\n\n{WAITING}", False),
    ],
)
def test_a_commit_that_is_as_it_should_be_stays(message: str, checks: bool) -> None:
    github = FakeGit(message)
    assert written(github, checks) == f"The commit of 1.1.0 on {BRANCH} stays."
    assert github.made == []


def test_the_commit_has_the_files_of_the_branch_the_new_ones_and_not_those_gone() -> (
    None
):
    github = FakeGit(of_release_please("1.1.0"))
    said = written(
        github, True, {"CHANGELOG.md": b"\xc3\x84"}, ["changelog.d/dark-mode.md"]
    )
    assert said.endswith("starts its checks: it takes in the changelog.")
    (_, blob), (_, tree), (_, commit), _ = github.made
    assert blob == {"content": "w4Q=", "encoding": "base64"}
    assert base64.b64decode(blob["content"]).decode() == "Ä"
    assert tree["base_tree"] == "t" * 40
    file = {"mode": "100644", "type": "blob"}
    assert tree["tree"] == [
        {"path": "changelog.d/dark-mode.md", "sha": None} | file,
        {"path": "CHANGELOG.md", "sha": f"{1:040x}"} | file,
    ]
    assert commit["parents"] == [BASE]


def test_a_push_of_somebody_in_between_is_never_thrown_away() -> None:
    for moves, gone, now in ((FIRST, False, FIRST[:7]), ("", True, "none")):
        github = FakeGit(of_release_please("1.1.0"))
        github.moves, github.gone = moves, gone
        with pytest.raises(GitHubError, match=f"moved from 1111111 to {now}"):
            written(github, True)
        assert github.forced == []


def test_a_head_that_github_does_not_know_stops_the_bot() -> None:
    github = FakeGit("chore: release 1.1.0")
    with pytest.raises(GitHubError, match="no commit ccccccc of"):
        write(Api(github), REPO, BRANCH, "c" * 40, "1.1.0", {}, [], True)


@pytest.mark.parametrize(
    ("checks", "runs"), [("false", False), ("true", True), ("", True)]
)
def test_the_command_writes_the_commit(
    tmp_path: Path, checks: str, runs: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    # An empty answer is that of a decision that failed to come: the checks run.
    github = FakeGit(of_release_please("1.1.0"))
    (tmp_path / "new.md").write_bytes(b"# Changelog\n")
    command = ["--repo", REPO, "release", "write", "--branch", BRANCH]
    command += ["--head", github.head, "--version", "1.1.0", "--checks", checks]
    command += ["--file", f"CHANGELOG.md={tmp_path / 'new.md'}"]
    command += ["--deletions", '["changelog.d/x.md"]']
    assert cli.main(command, Api(github), tmp_path) == 0
    [message] = github.on_the_branch()
    assert checks_wait(message) is not runs
    paths = [
        each["path"]
        for path, body in github.made
        if path == "/git/trees"
        for each in body["tree"]
    ]
    assert paths == ["changelog.d/x.md", "CHANGELOG.md"]
    assert ("starts its checks" in capsys.readouterr().out) is runs
