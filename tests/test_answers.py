"""Tests of blueprint.py answer, in a real repository with an origin of its own, against
a simulated gh and Copier: what Copier does to the files is what the test says."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

import reference
from blueprint import answers, cli
from blueprint.answers import AnswerError, change, follow_the_move, parsed
from blueprint.app import run_command
from blueprint.project_files import leave_deleted, moved, names, pages_of

ANSWERS = """\
# The answers of the blueprint
_commit: v1.35.0
_src_path: gh:Dennis-Otto/repo-blueprint
description: 'Two lines: the first
  and the second'
homepage: https://octo-org.github.io/demo/
languages:
- python
owner: octo-org
project_slug: demo
release_app: octo-org-release-automation
sample_code: true
topics: python
"""
OWNED = "# The files of the blueprint\n.copier-answers.yml\n.github/workflows/ci.yml\n"
README = "[CI](https://github.com/octo-org/demo/actions) on octo-org.github.io/demo\n"
PULL = "https://github.com/octo-org/demo/pull/7"


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        [
            "git",
            *("-c", "user.name=a", "-c", "user.email=a@example.com"),
            *("-c", "commit.gpgsign=false"),
            *arguments,
        ],
        cwd=root,
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return result.stdout


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    """A repository that deleted a file of the sample, with main on its origin."""
    root = tmp_path / "demo"
    write(
        root,
        {
            ".copier-answers.yml": ANSWERS,
            ".github/blueprint/owned.txt": OWNED,
            ".github/workflows/ci.yml": "on: push # octo-org/demo\n",
            "README.md": README,
            "CHANGELOG.md": README,
            "docs/decisions/0001-a.md": README,
            "src/demo.py": "X = 1\n",
            "fuzz/fuzz_demo.py": "Y = 1\n",
        },
    )
    (root / "logo.png").write_bytes(b"\x89PNG\xff octo-org/demo")
    git(root, "init", "--quiet", "--initial-branch=main")
    git(root, "config", "user.name", "a")
    git(root, "config", "user.email", "a@example.com")
    git(root, "config", "commit.gpgsign", "false")
    git(root, "config", "core.autocrlf", "false")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--message", "start")
    git(root, "rm", "--quiet", "-r", "fuzz")
    git(root, "commit", "--quiet", "--message", "no fuzzing")
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", "origin.git")
    git(root, "remote", "add", "origin", str(tmp_path / "origin.git"))
    git(root, "push", "--quiet", "origin", "main")
    return root


class Shell:
    """git as it is, but for its signature; a gh that is signed in and opens the pull
    request; and a Copier that changes the files as the test says."""

    def __init__(self, copier: Callable[[Path], object]) -> None:
        self.copier = copier
        self.calls: list[list[str]] = []
        self.fails: dict[str, str] = {}

    def __call__(
        self, arguments: Sequence[str], folder: Path, stdin: str = ""
    ) -> subprocess.CompletedProcess[str]:
        line = " ".join(arguments)
        self.calls.append(list(arguments))
        for start, error in self.fails.items():
            if line.startswith(start):
                return subprocess.CompletedProcess([], 1, "", error)
        if arguments[0] == "git" and "commit.gpgsign" not in arguments:
            return run_command(arguments, folder, stdin)
        if arguments[0] == "uvx" and "--defaults" in arguments:
            self.copier(folder)
        out = {
            "gh api user": json.dumps({"login": "octocat"}),
            "gh pr create": PULL + "\n",
            "git config": "true\n",
        }
        found = next((text for key, text in out.items() if line.startswith(key)), "")
        return subprocess.CompletedProcess([], 0, found, "")

    @property
    def data(self) -> list[str]:
        """The answers that Copier got."""
        (call,) = [call for call in self.calls if "--defaults" in call]
        return [word for word in call if "=" in word and not word.startswith("-")][1:]


def another_topic(root: Path, *also: str) -> None:
    text = (root / ".copier-answers.yml").read_text(encoding="utf-8")
    write(
        root,
        {
            ".copier-answers.yml": text.replace("topics: python", "topics: a, b"),
            # Copier writes a file of the project anew whenever it is missing.
            "fuzz/fuzz_demo.py": "Y = 1\n",
            **dict.fromkeys(also, "new\n"),
        },
    )


def pushed(root: Path, branch: str) -> list[str]:
    """What the commit of the pull request changes, on the branch of GitHub."""
    git(root, "fetch", "--quiet", "origin", branch)
    names = git(
        root, "diff", "--name-status", "--no-renames", "origin/main", "FETCH_HEAD"
    )
    return [line.replace("\t", " ") for line in names.splitlines()]


def test_an_answer_changes_in_a_pull_request_and_a_deleted_sample_stays_deleted(
    copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    git(copy, "switch", "--quiet", "--create", "my-work")
    shell = Shell(lambda root: another_topic(root, "renovate.yml"))

    assert change(copy, ["topics=a, b"], run=shell) == PULL

    assert shell.data == ["topics=a, b"]
    # The file that the answer brings, but not the one that this repository deleted.
    assert pushed(copy, "answer-topics") == ["M .copier-answers.yml", "A renovate.yml"]
    out = capsys.readouterr().out
    assert "Left away, as this repository had deleted them: fuzz/fuzz_demo.py" in out
    assert f"The pull request with the new answers: {PULL}" in out
    # The folder is back where its owner works.
    assert git(copy, "branch", "--show-current") == "my-work\n"
    assert git(copy, "status", "--porcelain") == ""


def test_a_file_of_the_blueprint_that_an_answer_brings_back_stays(copy: Path) -> None:
    git(copy, "rm", "--quiet", ".github/workflows/ci.yml")
    git(copy, "commit", "--quiet", "--message", "another answer took it away")
    write(copy, {".github/workflows/ci.yml": "on: push\n", "fuzz/fuzz_demo.py": "Y\n"})

    assert leave_deleted(run_command, copy) == ["fuzz/fuzz_demo.py"]
    assert (copy / ".github/workflows/ci.yml").is_file()


def test_the_code_of_the_project_stays_when_the_sample_goes(
    copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def without_the_sample(root: Path) -> None:
        another_topic(root)
        (root / "fuzz/fuzz_demo.py").unlink()
        (root / "src/demo.py").unlink()

    change(copy, ["sample_code=false"], run=Shell(without_the_sample))

    assert pushed(copy, "answer-sample-code") == ["M .copier-answers.yml"]
    assert (copy / "src/demo.py").read_text(encoding="utf-8") == "X = 1\n"
    assert "Kept as yours, as Copier deleted them: src/demo.py" in (
        capsys.readouterr().out
    )


def test_whoever_asks_for_the_sample_gets_all_of_it(copy: Path) -> None:
    change(copy, ["sample_code=true"], run=Shell(another_topic))
    assert pushed(copy, "answer-sample-code") == [
        "M .copier-answers.yml",
        "A fuzz/fuzz_demo.py",
    ]


def test_no_deleted_file_needs_no_word(
    copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def nothing_comes_back(root: Path) -> None:
        another_topic(root)
        (root / "fuzz/fuzz_demo.py").unlink()

    change(copy, ["sample_code=no"], run=Shell(nothing_comes_back))
    change(copy, ["topics=a, b"], run=Shell(nothing_comes_back))
    assert "deleted them" not in capsys.readouterr().out


def test_another_owner_moves_the_addresses_of_the_project(
    copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def a_file_less(root: Path) -> None:
        another_topic(root)
        (root / "src/demo.py").unlink()

    shell = Shell(a_file_less)
    change(copy, ["owner=New-Org"], run=shell)

    # The website moves with the owner, and the private release app stays behind.
    assert shell.data == [
        "homepage=https://new-org.github.io/demo/",
        "release_app=",
        "owner=New-Org",
    ]
    # Not the file of the blueprint, which Copier renders, nor the past, nor a picture.
    assert pushed(copy, "answer-owner") == [
        "M .copier-answers.yml",
        "M README.md",
        "D src/demo.py",
    ]
    assert git(copy, "show", "origin/answer-owner:README.md") == (
        "[CI](https://github.com/New-Org/demo/actions) on new-org.github.io/demo\n"
    )
    assert (
        "Moved the addresses of octo-org/demo to New-Org/demo in: README.md"
        in capsys.readouterr().out
    )


def test_a_move_without_an_address_needs_no_word(
    copy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(copy, {"README.md": "# Demo\n"})
    git(copy, "commit", "--quiet", "--all", "--message", "no address")
    git(copy, "push", "--quiet", "origin", "main")
    change(copy, ["project_slug=demo-two"], run=Shell(another_topic))
    assert "Moved" not in capsys.readouterr().out


@pytest.mark.parametrize(
    ("data", "follows"),
    [
        ({"topics": "x"}, {"topics": "x"}),
        # Another name of the same owner keeps the release app.
        (
            {"project_slug": "two"},
            {"homepage": "https://octo-org.github.io/two/", "project_slug": "two"},
        ),
        # What the command line says wins.
        (
            {"owner": "new", "homepage": "", "release_app": "new-app"},
            {"owner": "new", "homepage": "", "release_app": "new-app"},
        ),
    ],
)
def test_what_follows_a_move(data: dict[str, str], follows: dict[str, str]) -> None:
    known = {
        "owner": "octo-org",
        "project_slug": "demo",
        "homepage": "https://octo-org.github.io/demo/",
        "release_app": "octo-app",
    }
    assert follow_the_move(data, known) == follows


def test_a_website_of_its_own_and_no_app_stay_with_a_move() -> None:
    known = {
        "owner": "octo-org",
        "project_slug": "demo",
        "homepage": "https://demo.example",
        "release_app": "",
    }
    assert follow_the_move({"owner": "new"}, known) == {"owner": "new"}


def test_the_addresses_of_a_repository_and_of_no_other() -> None:
    text = (
        "github.com/Octo/Demo/actions github.com/octo/demo.git octo/demo@v1"
        " ghcr.io/octo/demo:latest octo.github.io/demo/ See Octo/Demo."
    )
    assert moved(text, "Octo/Demo", "New/Two") == (
        "github.com/New/Two/actions github.com/new/two.git new/two@v1"
        " ghcr.io/new/two:latest new.github.io/two/ See New/Two."
    )
    others = "Octo/Demo-two Octo/Demo.js my-Octo/Demo octo.github.io/demo-two"
    assert moved(others, "Octo/Demo", "New/Two") == others
    # A name in small letters says nothing of a registry of images.
    assert moved("octo/demo", "octo/demo", "New/Two") == "New/Two"
    # The website of the owner is named as its repository is.
    assert pages_of("Octo/octo.github.io") == "octo.github.io"
    assert moved(
        "github.com/octo/octo.github.io octo.github.io/a",
        "octo/octo.github.io",
        "new/new.github.io",
    ) == ("github.com/new/new.github.io new.github.io/a")


@pytest.mark.parametrize("windows", [False, True])
def test_a_conflict_stops_before_the_commit(
    copy: Path, monkeypatch: pytest.MonkeyPatch, windows: bool
) -> None:
    # Also with the files of a large project aside on Windows, which come back then.
    monkeypatch.setattr(answers, "WINDOWS", windows)
    monkeypatch.setattr(answers, "LONGEST", 10)
    path = ".github/workflows/ci.yml"

    def conflict(root: Path) -> None:
        another_topic(root)
        sha = git(root, "rev-parse", f"HEAD:{path}").strip()
        stages = "".join(f"100644 {sha} {stage}\t{path}\n" for stage in (1, 2, 3))
        git(root, "update-index", "--force-remove", path)
        subprocess.run(
            ["git", "update-index", "--index-info"],
            cwd=root,
            input=stages.encode(),
            check=True,
        )

    shell = Shell(conflict)
    with pytest.raises(AnswerError, match=f"a conflict in {path}") as error:
        change(copy, ["topics=a, b"], run=shell)
    # The rest of the commands, for after the conflict.
    assert "\n  git add --all\n  git commit --signoff" in str(error.value)
    assert "copier update" not in str(error.value)
    assert ["git", "add", "--all"] not in shell.calls


def test_an_answer_that_stands_already_opens_no_pull_request(copy: Path) -> None:
    shell = Shell(lambda root: None)
    with pytest.raises(AnswerError, match="say so already"):
        change(copy, ["topics=python"], run=shell)
    assert git(copy, "branch", "--show-current") == "main\n"
    assert not [call for call in shell.calls if call[:2] == ["gh", "pr"]]


def test_a_command_that_fails_names_what_is_left(copy: Path) -> None:
    git(copy, "switch", "--quiet", "--detach")
    shell = Shell(another_topic)
    shell.fails["gh pr create"] = "no pull request today"
    with pytest.raises(AnswerError, match="no pull request today") as error:
        change(copy, ["topics=a, b"], run=shell)
    assert str(error.value).endswith("go on with:\n  gh pr create --fill")


@pytest.fixture
def large(copy: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The repository, as one whose files Copier couldn't name on Windows."""
    monkeypatch.setattr(answers, "WINDOWS", True)
    monkeypatch.setattr(answers, "LONGEST", 10)
    return copy


def test_the_files_of_a_large_project_stay_aside_while_copier_runs(large: Path) -> None:
    # Copier names each of them on one command line of git, and some 600 are more than
    # Windows takes: [WinError 206].
    seen: list[str] = []

    def copier(root: Path) -> None:
        assert git(root, "status", "--porcelain") == ""
        seen.extend(git(root, "ls-files").splitlines())
        assert not (root / "src").exists()
        # It writes a file of the project anew that is missing.
        another_topic(root, "README.md")

    shell = Shell(copier)

    assert change(large, ["topics=a, b"], run=shell) == PULL

    assert seen == [".copier-answers.yml", ".github/workflows/ci.yml"]
    # The pull request changes the answer alone, on top of main.
    assert pushed(large, "answer-topics") == ["M .copier-answers.yml"]
    assert git(large, "log", "--format=%s", "origin/main..FETCH_HEAD").splitlines() == [
        "chore: change the answers of the blueprint"
    ]
    assert (large / "README.md").read_text(encoding="utf-8") == README
    assert git(large, "status", "--porcelain") == ""


def test_the_files_of_a_large_project_come_back_after_a_failure(large: Path) -> None:
    shell = Shell(another_topic)
    shell.fails["uvx --from"] = "no release today"
    with pytest.raises(AnswerError, match="no release today"):
        change(large, ["topics=a, b"], run=shell)

    assert git(large, "status", "--porcelain") == ""
    assert git(large, "rev-parse", "HEAD") == git(large, "rev-parse", "origin/main")
    assert (large / "src/demo.py").is_file()


def test_files_that_git_cannot_set_aside_stop_the_change(large: Path) -> None:
    shell = Shell(another_topic)
    shell.fails["git --literal-pathspecs rm"] = "the index is locked"
    with pytest.raises(AnswerError, match="the index is locked"):
        change(large, ["topics=a, b"], run=shell)

    assert not [call for call in shell.calls if "--defaults" in call]


def test_a_small_project_and_one_without_the_list_need_nothing_aside(
    copy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(answers, "WINDOWS", True)
    assert answers.too_many(Shell(another_topic), copy) == []
    monkeypatch.setattr(answers, "LONGEST", 10)
    assert "src/demo.py" in answers.too_many(Shell(another_topic), copy)
    (copy / ".github/blueprint/owned.txt").unlink()
    assert answers.too_many(Shell(another_topic), copy) == []


def test_copier_keeps_every_file_that_it_writes() -> None:
    # What the template renders is of the blueprint, by its list, or of the project, which
    # an update never changes, but for these.
    assert {".copier-answers.yml", *reference.OWNED_EXCEPTIONS} == answers.WRITTEN


def test_no_branch_to_go_back_to(copy: Path) -> None:
    git(copy, "switch", "--quiet", "--detach")
    assert change(copy, ["topics=a, b"], run=Shell(another_topic)) == PULL
    assert git(copy, "branch", "--show-current") == "answer-topics\n"


@pytest.mark.parametrize(
    ("dirty", "problems"), [(False, "1 problem,"), (True, "2 problems,")]
)
def test_the_preflight_stops_before_anything_changes(
    copy: Path, dirty: bool, problems: str, capsys: pytest.CaptureFixture[str]
) -> None:
    if dirty:
        write(copy, {"README.md": "changed\n"})
    shell = Shell(another_topic)
    shell.fails = dict.fromkeys(("uvx", "pipx", "copier"), "not found")
    with pytest.raises(AnswerError, match=problems):
        change(copy, ["topics=a, b"], run=shell)
    assert "✘ Neither uv, pipx nor Copier is installed" in capsys.readouterr().out
    assert not [call for call in shell.calls if call[:2] == ["git", "fetch"]]


def test_what_is_no_answer(copy: Path) -> None:
    known = {"owner": "octo-org", "topics": ""}
    assert parsed(["topics=a=b, c"], known) == {"topics": "a=b, c"}
    with pytest.raises(AnswerError, match="topics is no answer: write it as name="):
        parsed(["topics"], known)
    with pytest.raises(AnswerError, match="no answer topcis; it has owner, topics"):
        parsed(["topcis=a"], known)
    (copy / ".copier-answers.yml").unlink()
    with pytest.raises(AnswerError, match="isn't here"):
        change(copy, ["topics=a"])


def test_git_that_fails_says_why(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="git ls-files: "):
        names(run_command, tmp_path / "..", ["ls-files", "--no-such-option"])


def test_the_command_line(
    copy: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(copy)
    assert cli.main(["answer", "--dry-run", "topics=a, b", "sample_code=false"]) == 0
    out = capsys.readouterr().out
    assert "--data 'topics=a, b' --data sample_code=false\n" in out
    assert "git push" not in out
    assert "gh pr create --fill\n" in out
    assert git(copy, "status", "--porcelain") == ""

    shell: Any = Shell(another_topic)
    monkeypatch.setattr(answers, "run_command", shell)
    assert cli.main(["answer", "topics=a, b"]) == 0
    assert cli.main(["answer", "nonsense=1"]) == 2
    assert "has no answer nonsense" in capsys.readouterr().err
