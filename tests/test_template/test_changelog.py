"""Tests of the template: changelog."""

from __future__ import annotations

import base64
import configparser
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest
import workflow_steps
from shell import BASH
from workflow_steps import (
    Answer,
    condition_of,
    exact,
    job_in,
    parse,
    step_in,
)

from blueprint.bot_health import (
    Cron,
)
from blueprint.branches import NO_RUNS, checks_wait
from blueprint.changelog import Fragment, release_changelog
from blueprint.mutation import NOTHING_MATCHES, default_paths
from test_template.rendering import (
    FEATURE_FRAGMENT,
    KINDS,
    ROOT,
    TOOL,
    WITH_JQ,
    a_change,
    app_permissions,
    explain_step,
    gh_answers,
    job_with,
    run_workflow_step,
    scheduled_runs_a_week,
    script_of,
    scripts_of,
    steps_using,
    triggers,
    values_of,
    workflows,
    written_by,
)

FIX_FRAGMENT = "### Bug fixes\n\n- **Token:** stays secret.\n"


MAIN_CHANGELOG = (
    "# Changelog\n\n## Unreleased\n\n### Features\n\n- **Voices:** a game by voice.\n\n"
    "## 1.2.2\n\n### Bug fixes\n\n- An older fix.\n"
)


RELEASE_BRANCH = "release-please--branches--main"


class Step(NamedTuple):
    """What a step did with the fake gh: its result, the calls of gh, its summary, its
    outputs and what gh was given to write."""

    result: workflow_steps.StepResult
    calls: list[str]
    summary: str
    outputs: dict[str, str]
    written: dict[str, str]


def run_a_step_with_the_fake_gh(
    tmp_path: Path,
    step: tuple[str, str, str],
    answers: Mapping[str, object],
    files: Mapping[str, str] | None = None,
    **variables: str,
) -> Step:
    """Runs a step, by its workflow, its job and its name, as GitHub runs it, in the
    checkout tmp_path/checkout, with the fake gh answering as gh_answers() says, the
    Python of the tests as python3, a sleep that only notes its seconds, and these
    files of the checkout or of $RUNNER_TEMP."""
    checkout = tmp_path / "checkout"
    checkout.mkdir(exist_ok=True)
    workflow, job, name = step
    done = workflow_steps.run_step(
        tmp_path,
        workflow,
        job,
        name,
        answers=gh_answers(answers),
        env=variables,
        stubs={
            "python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n',
            "sleep": workflow_steps.recording("sleep"),
        },
        files=files,
        workspace=checkout,
    )
    return Step(done, done.commands, done.summary, done.outputs, written_by(done))


def a_checkout_with_the_tool(tmp_path: Path, **fragments: str) -> Path:
    """The checkout of main: blueprint.py, CHANGELOG.md and the fragments."""
    checkout = tmp_path / "checkout"
    (checkout / "blueprint").mkdir(parents=True)
    for name in TOOL:
        shutil.copy(ROOT / name, checkout / name)
    (checkout / "CHANGELOG.md").write_text(MAIN_CHANGELOG, encoding="utf-8")
    (checkout / "changelog.d").mkdir()
    (checkout / "changelog.d/.gitkeep").touch()
    for name, text in fragments.items():
        (checkout / "changelog.d" / name).write_text(text, encoding="utf-8")
    return checkout


def pull_request_files(*files: tuple[str, str]) -> list[dict[str, str]]:
    """The files of a pull request as the API lists them: each name and its status."""
    return [{"filename": name, "status": status} for name, status in files]


# The steps of the check of the title that check the changelog, and the step of the
# release bot that writes the changelog of the release.
ENTRY = (
    "pull-request-title.yml",
    "title",
    "Require an entry in the changelog for a change for users",
)


FRAGMENTS = (
    "pull-request-title.yml",
    "title",
    "Check the fragments as the release takes them in",
)


RELEASE_CHANGELOG = (
    "release.yml",
    "release-please",
    "Write the text of Unreleased and of the fragments into the release pull request",
)


def changelog_check() -> dict[str, Any]:
    """The job of the check of the title, parsed, whose steps check the changelog."""
    return workflow_steps.job("pull-request-title.yml", "title")


def test_the_changelog_check_reads_the_fragments_with_the_code_of_main() -> None:
    job = changelog_check()
    # Writes only the labels of the pull request, which the title sets.
    assert job["permissions"] == {
        "contents": "read",
        "issues": "write",
        "pull-requests": "write",
    }
    # The default branch, sparse, without credentials, and only for fragments or for
    # the PR coach after a failure.
    [checkout] = steps_using(job, "actions/checkout")
    assert condition_of(checkout) == (
        "${{ !cancelled() && (steps.entry.outputs.fragments == 'true' || failure())"
        " && steps.blocks.outcome != 'failure' }}"
    )
    assert checkout["with"] == {
        "persist-credentials": False,
        "sparse-checkout": ".github\nblueprint\n",
    }
    # The values of the event reach the scripts as variables only.
    for step in (
        "Require an entry in the changelog for a change for users",
        "Check the fragments as the release takes them in",
    ):
        assert "${{" not in script_of(job, step), step
    # The job may write, so the parser of the fragments, which the pull request
    # controls, never sees the token.
    script = script_of(job, "Check the fragments as the release takes them in")
    assert 'env -u GH_TOKEN python3 "$script" fragments' in script
    assert script.count("python3 ") == 1


@WITH_JQ
@pytest.mark.parametrize(
    ("title", "author", "files", "code", "message", "fragments"),
    [
        ("docs: a guide", "User", [], 0, "changes nothing for users", []),
        ("feat: a card", "Bot", [], 0, "Updates and bots write no entry.", []),
        ("fix(deps): bump", "User", [], 0, "Updates and bots write no entry.", []),
        # Whatever the type or the author, the release reads every fragment, so a
        # pull request that needs no entry still has its fragments checked.
        (
            "docs: a guide",
            "User",
            [("changelog.d/guide.md", "added"), ("CHANGELOG.md", "modified")],
            0,
            "changes nothing for users",
            ["changelog.d/guide.md"],
        ),
        (
            "docs: a guide",
            "User",
            [("changelog.d/README.md", "added"), ("changelog.d/notes.txt", "added")],
            1,
            '::error::"changelog.d/notes.txt" is no fragment of the changelog.',
            [],
        ),
        (
            "feat: a card",
            "Bot",
            [("changelog.d/my fix.md", "added")],
            1,
            '::error::"changelog.d/my fix.md" is no fragment of the changelog.',
            [],
        ),
        (
            "chore(deps): bump",
            "User",
            [(f"changelog.d/f{number}.md", "added") for number in range(21)],
            1,
            "::error title=Too many fragments::This pull request adds 21 fragments of "
            "the changelog;",
            [],
        ),
        (
            "feat: a card",
            "User",
            [("CHANGELOG.md", "modified"), ("src/app.py", "added")],
            0,
            "CHANGELOG.md has the entry of this change.",
            [],
        ),
        (
            "fix!: the token",
            "User",
            [
                ("changelog.d/token.md", "added"),
                ("changelog.d/dark_mode.v2.md", "modified"),
                ("src/app.py", "modified"),
            ],
            0,
            "::warning file=changelog.d/dark_mode.v2.md,title=The entry of another "
            "pull request::main has changelog.d/dark_mode.v2.md already",
            ["changelog.d/token.md", "changelog.d/dark_mode.v2.md"],
        ),
        # A fragment that main has already is the entry of another pull request, which
        # this one would take over, or push out of the release: it is checked, but it
        # is no entry of this pull request.
        (
            "feat: a card",
            "User",
            [("changelog.d/ci.md", "modified")],
            1,
            "::warning file=changelog.d/ci.md,title=The entry of another pull "
            "request::main has changelog.d/ci.md already",
            [],
        ),
        (
            "fix: the token",
            "User",
            [("changelog.d/token-2.md", "renamed"), ("src/app.py", "modified")],
            1,
            "::error title=No entry in the changelog::Describe what changes",
            [],
        ),
        (
            "fix: the token",
            "User",
            [("changelog.d/ci.md", "modified"), ("CHANGELOG.md", "modified")],
            0,
            "CHANGELOG.md has the entry of this change.",
            ["changelog.d/ci.md"],
        ),
        (
            "perf: a faster start",
            "User",
            [("changelog.d/ci.md", "modified"), ("changelog.d/faster.md", "copied")],
            0,
            "::warning file=changelog.d/ci.md,",
            ["changelog.d/ci.md", "changelog.d/faster.md"],
        ),
        (
            "docs: a guide",
            "User",
            [("changelog.d/ci.md", "modified")],
            0,
            "::warning file=changelog.d/ci.md,",
            ["changelog.d/ci.md"],
        ),
        # A hidden file, a fragment that goes, and other files are no entry.
        (
            "feat: a card",
            "User",
            [
                ("changelog.d/.gitkeep", "added"),
                ("changelog.d/old.md", "removed"),
                ("docs/changelog.md", "added"),
            ],
            1,
            "::error title=No entry in the changelog::Describe what changes for users "
            "in a new file of changelog.d/",
            [],
        ),
        # A file of changelog.d/ that the release can't read is named, as JSON.
        (
            "perf: faster",
            "User",
            [
                ("changelog.d/notes.txt", "added"),
                ("changelog.d/my fix.md", "added"),
                ("changelog.d/two\nlines.md", "added"),
                ("changelog.d/sub/x.md", "added"),
                ("changelog.d/fine.md", "added"),
            ],
            1,
            '::error::"changelog.d/notes.txt" is no fragment of the changelog.',
            [],
        ),
        (
            "feat: many",
            "User",
            [(f"changelog.d/f{number}.md", "added") for number in range(21)],
            1,
            "::error title=Too many fragments::This pull request adds 21 fragments of "
            "the changelog;",
            [],
        ),
    ],
)
def test_the_changelog_check_takes_an_entry_in_changelog_md_or_a_fragment(
    tmp_path: Path,
    title: str,
    author: str,
    files: list[tuple[str, str]],
    code: int,
    message: str,
    fragments: list[str],
) -> None:
    step = run_a_step_with_the_fake_gh(
        tmp_path,
        ENTRY,
        {"repos/o/r/pulls/7/files": pull_request_files(*files)},
        NUMBER="7",
        TITLE=title,
        AUTHOR=author,
    )

    assert step.result.returncode == code, step.result.stderr
    assert message in step.result.stdout + step.summary
    assert (step.outputs.get("fragments") == "true") == bool(fragments)
    listed = tmp_path / "runner/fragments"
    assert (listed.read_text(encoding="utf-8").splitlines() if fragments else []) == (
        fragments
    )
    # Every pull request has its files listed, to check its fragments.
    assert len(step.calls) == 1
    assert step.calls[0].startswith("api repos/o/r/pulls/7/files --paginate --jq ")
    # Only a change for users of a person needs an entry, and is told it has one.
    required = bool(re.match(r"(feat|fix|perf)!?: ", title)) and author == "User"
    if not required:
        assert "Describe what changes" not in step.result.stdout
        assert "CHANGELOG.md has the entry" not in step.summary
    # Each fragment that main has already, changed or renamed here, is named in a
    # warning, and is no entry of this pull request.
    name = re.compile(r"changelog\.d/[A-Za-z0-9][A-Za-z0-9._-]*\.md")
    theirs = [
        path
        for path, status in files
        if status in ("modified", "renamed") and name.fullmatch(path)
    ]
    warnings = [
        line for line in step.result.stdout.splitlines() if line.startswith("::warning")
    ]
    assert [warning.split(",")[0] for warning in warnings] == [
        f"::warning file={path}" for path in theirs
    ]
    for warning in warnings:
        assert "describe the change of this pull request in a new fragment" in warning
    # Every failure says in the summary what to do about it.
    if code:
        assert step.summary.strip()
    if "::error title=No entry in the changelog::" in step.result.stdout:
        assert (
            "Add a new file to `changelog.d/`, named after the branch without its type, "
            "such as `changelog.d/dark-mode.md` for the branch `feat/dark-mode`"
            in step.summary
        )
        assert "\n```markdown\n### Features\n\n- **Dark mode:**" in step.summary
        assert ("they don't count as its own" in step.summary) == bool(theirs)
    if "::error title=Too many fragments::" in step.result.stdout:
        assert "Put its entries into one fragment, or a few" in step.summary
    if title == "perf: faster":
        errors = [
            line for line in step.result.stdout.splitlines() if "::error::" in line
        ]
        assert [error.split(" is no fragment")[0] for error in errors] == [
            '::error::"changelog.d/notes.txt"',
            '::error::"changelog.d/my fix.md"',
            '::error::"changelog.d/two\\nlines.md"',
            '::error::"changelog.d/sub/x.md"',
        ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("title", "author"), [("chore(deps): bump", "Bot"), ("feat: a card", "User")]
)
def test_the_changelog_check_asks_github_three_times_for_the_files(
    tmp_path: Path, title: str, author: str
) -> None:
    # The check is required of every pull request, those of bots included, so a
    # moment in which GitHub fails doesn't fail it at once.
    step = run_a_step_with_the_fake_gh(
        tmp_path,
        ENTRY,
        {"repos/o/r/pulls/7/files.error": "gh: Bad Gateway (HTTP 502)\n"},
        NUMBER="7",
        TITLE=title,
        AUTHOR=author,
    )

    assert step.result.returncode == 1
    assert len(step.calls) == 3
    assert all(call.startswith("api repos/o/r/pulls/7/files ") for call in step.calls)
    assert step.result.stubbed == ["sleep 10", "sleep 20"]
    assert (
        "::error::GitHub did not list the files of this pull request. Run the check "
        "again." in step.result.stdout
    )
    assert "fragments" not in step.outputs


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("fragments", "code", "summary", "errors"),
    [
        (
            {"dark-mode.md": FEATURE_FRAGMENT, "token.md": FIX_FRAGMENT},
            0,
            "The 2 fragment(s) in changelog.d/ are fine.\n",
            [],
        ),
        (
            {"dark-mode.md": FEATURE_FRAGMENT, "typo.md": "### Fixes\n\n- A fix.\n"},
            1,
            "The release can't take in these fragments of the changelog:\n\n"
            "- changelog.d/typo.md: `### Fixes` is no kind of change of the changelog.",
            [
                "::error file=changelog.d/typo.md,title=The fragment of the changelog::"
                "`### Fixes` is no kind of change of the changelog. Did you mean "
                "`### Fixed`?"
            ],
        ),
    ],
)
def test_the_changelog_check_checks_each_fragment_as_the_release_takes_it_in(
    tmp_path: Path,
    fragments: dict[str, str],
    code: int,
    summary: str,
    errors: list[str],
) -> None:
    # main has the tool and the changelog; the fragments come from the pull request.
    a_checkout_with_the_tool(tmp_path)
    step = run_a_step_with_the_fake_gh(
        tmp_path,
        FRAGMENTS,
        {
            f"repos/o/r/contents/changelog.d/{name}?ref=abc123": text
            for name, text in fragments.items()
        },
        # As the step before writes it, with LF on every system.
        {
            "$RUNNER_TEMP/fragments": "".join(
                f"changelog.d/{name}\n" for name in fragments
            )
        },
        HEAD_SHA="abc123",
    )

    assert step.result.returncode == code, step.result.stderr
    assert step.summary.startswith(summary)
    found = [
        line for line in step.result.stdout.splitlines() if line.startswith("::error")
    ]
    assert len(found) == len(errors)
    for line, error in zip(found, errors, strict=True):
        assert line.startswith(error), line
    assert step.calls == [
        "api -H Accept: application/vnd.github.raw+json "
        f"repos/o/r/contents/changelog.d/{name}?ref=abc123"
        for name in fragments
    ]


def release_please_answers(branch: str, listed: list[str] | None) -> dict[str, object]:
    """What GitHub answers the release bot: the release pull request of 1.3.0, the
    changelog that release-please wrote on its branch, and the fragments there."""
    answers: dict[str, object] = {
        "pr list": [{"headRefName": RELEASE_BRANCH, "isCrossRepository": False}],
        f"repos/o/r/git/ref/heads/{RELEASE_BRANCH}": {"object": {"sha": "abc123"}},
        "repos/o/r/contents/.release-please-manifest.json?ref=abc123": {".": "1.3.0"},
        "repos/o/r/contents/CHANGELOG.md?ref=abc123": branch,
        "repos/o/r/git/commits/abc123": {"message": "chore: write the changelog"},
        "graphql": {"data": {"createCommitOnBranch": {"commit": {"oid": "def456"}}}},
    }
    folder = "repos/o/r/contents/changelog.d?ref=abc123"
    if listed is None:
        answers[f"{folder}.error"] = "gh: Not Found (HTTP 404)\n"
    else:
        answers[folder] = [{"path": f"changelog.d/{name}"} for name in listed]
    return answers


def release_branch_changelog(main: str) -> str:
    """What release-please writes on the branch: its section before the last one."""
    index = main.index("## 1.2.2")
    return f"{main[:index]}## [1.3.0](https://x/compare/v1.2.2...v1.3.0) (2026-10-13)\n\n### Features\n\n* a card\n\n{main[index:]}"


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
@pytest.mark.parametrize(
    ("fragments", "listed", "deleted"),
    [
        # Every fragment that the release takes in leaves with the same commit.
        (
            ["a-dark-mode.md", "b-token.md"],
            [".gitkeep", "a-dark-mode.md", "b-token.md"],
            ["a-dark-mode.md", "b-token.md"],
        ),
        # Only those that the branch still has.
        (
            ["a-dark-mode.md", "b-token.md"],
            [".gitkeep", "a-dark-mode.md"],
            ["a-dark-mode.md"],
        ),
        # A branch without the folder has none, and without fragments nobody asks.
        (["a-dark-mode.md"], None, []),
        ([], [".gitkeep"], []),
    ],
)
def test_the_release_bot_writes_the_fragments_into_the_release_and_deletes_them(
    tmp_path: Path, fragments: list[str], listed: list[str] | None, deleted: list[str]
) -> None:
    texts = {"a-dark-mode.md": FEATURE_FRAGMENT, "b-token.md": FIX_FRAGMENT}
    a_checkout_with_the_tool(tmp_path, **{name: texts[name] for name in fragments})
    branch = release_branch_changelog(MAIN_CHANGELOG)
    step = run_a_step_with_the_fake_gh(
        tmp_path,
        RELEASE_CHANGELOG,
        release_please_answers(branch, listed),
        PR="",
        CHECKS="true",
    )

    assert step.result.returncode == 0, step.result.stderr
    assert (
        f"Writing the changelog of 1.3.0 into {RELEASE_BRANCH}." in step.result.stdout
    )
    mutation = json.loads(step.written["input"])["variables"]["input"]
    assert mutation["branch"] == {
        "repositoryNameWithOwner": "o/r",
        "branchName": RELEASE_BRANCH,
    }
    assert mutation["expectedHeadOid"] == "abc123"
    assert mutation["message"] == {"headline": "chore: write the changelog of 1.3.0"}
    changes = mutation["fileChanges"]
    [addition] = changes["additions"]
    assert addition["path"] == "CHANGELOG.md"
    written = base64.b64decode(addition["contents"]).decode("utf-8")
    assert written == release_changelog(
        "1.3.0",
        MAIN_CHANGELOG,
        branch,
        [Fragment(f"changelog.d/{name}", texts[name]) for name in fragments],
    )
    assert changes.get("deletions", []) == [
        {"path": f"changelog.d/{name}"} for name in deleted
    ]
    asked = [call for call in step.calls if "contents/changelog.d?" in call]
    assert len(asked) == (1 if fragments else 0)


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
def test_the_release_bot_leaves_a_release_that_is_written_already(
    tmp_path: Path,
) -> None:
    a_checkout_with_the_tool(tmp_path, **{"b-token.md": FIX_FRAGMENT})
    branch = release_branch_changelog(MAIN_CHANGELOG)
    fragments = [Fragment("changelog.d/b-token.md", FIX_FRAGMENT)]
    written = release_changelog("1.3.0", MAIN_CHANGELOG, branch, fragments)
    # Written and without the fragment: nothing to do.
    done = run_a_step_with_the_fake_gh(
        tmp_path,
        RELEASE_CHANGELOG,
        release_please_answers(written, [".gitkeep"]),
        PR="",
        CHECKS="true",
    )
    assert done.result.returncode == 0, done.result.stderr
    assert "The changelog of 1.3.0 is up to date." in done.result.stdout
    assert "input" not in done.written


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
@pytest.mark.parametrize("checks", ["false", "true", ""])
def test_the_commit_of_the_changelog_starts_the_checks_or_not(
    tmp_path: Path, checks: str
) -> None:
    # An empty answer is that of a decision that failed to come: the checks run.
    a_checkout_with_the_tool(tmp_path)
    step = run_a_step_with_the_fake_gh(
        tmp_path,
        RELEASE_CHANGELOG,
        release_please_answers(release_branch_changelog(MAIN_CHANGELOG), []),
        PR="",
        CHECKS=checks,
    )
    assert step.result.returncode == 0, step.result.stderr
    message = json.loads(step.written["input"])["variables"]["input"]["message"]
    assert message["headline"] == "chore: write the changelog of 1.3.0"
    assert checks_wait(message.get("body", "")) is (checks == "false")
    assert ("body" in message) is (checks == "false")


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
@pytest.mark.parametrize(
    ("checks", "waits", "starts"),
    [
        # Auto-merge was turned on, and nothing of the release changed since.
        ("true", True, True),
        ("", True, True),
        # The checks of this commit ran already, or still wait.
        ("true", False, False),
        ("false", True, False),
        ("false", False, False),
    ],
)
def test_an_empty_commit_starts_the_checks_of_a_release_that_is_written_already(
    tmp_path: Path, checks: str, waits: bool, starts: bool
) -> None:
    a_checkout_with_the_tool(tmp_path)
    changelog = release_changelog(
        "1.3.0", MAIN_CHANGELOG, release_branch_changelog(MAIN_CHANGELOG), []
    )
    answers = release_please_answers(changelog, [])
    if waits:
        message = f"chore: write the changelog of 1.3.0\n\nLater. {NO_RUNS}"
        answers["repos/o/r/git/commits/abc123"] = {"message": message}
    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS=checks
    )
    assert step.result.returncode == 0, step.result.stderr
    assert "The changelog of 1.3.0 is up to date." in step.result.stdout
    assert ("input" in step.written) is starts
    if starts:
        made = json.loads(step.written["input"])["variables"]["input"]
        assert made["message"] == {"headline": "chore: run the checks of 1.3.0"}
        assert made["expectedHeadOid"] == "abc123"
        assert made["fileChanges"] == {"additions": []}


@WITH_JQ
def test_a_look_at_the_last_commit_that_fails_leaves_no_release_without_its_checks(
    tmp_path: Path,
) -> None:
    a_checkout_with_the_tool(tmp_path)
    changelog = release_changelog(
        "1.3.0", MAIN_CHANGELOG, release_branch_changelog(MAIN_CHANGELOG), []
    )
    answers = release_please_answers(changelog, [])
    del answers["repos/o/r/git/commits/abc123"]
    answers["repos/o/r/git/commits/abc123.error"] = "gh: Server Error (HTTP 502)\n"
    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS="true"
    )
    # Taken for a commit whose checks ran, it would wait for them for ever.
    assert step.result.returncode != 0


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
def test_the_release_bot_stops_when_it_cannot_see_the_fragments_of_the_branch(
    tmp_path: Path,
) -> None:
    a_checkout_with_the_tool(tmp_path, **{"b-token.md": FIX_FRAGMENT})
    answers = release_please_answers(release_branch_changelog(MAIN_CHANGELOG), [])
    answers.pop("repos/o/r/contents/changelog.d?ref=abc123")
    answers["repos/o/r/contents/changelog.d?ref=abc123.error"] = (
        "gh: Server Error (HTTP 502)\n"
    )

    step = run_a_step_with_the_fake_gh(
        tmp_path,
        RELEASE_CHANGELOG,
        answers,
        PR="",
        CHECKS="true",
    )

    # Rather no commit than a release whose fragments stay for the next one as well.
    assert step.result.returncode != 0
    assert "HTTP 502" in step.result.stderr
    assert "input" not in step.written


# The index of the records of decisions on main, which pull requests leave alone: it
# lacks the row of 1040, and 0002 has its old status.
MAIN_INDEX = (
    "# Decisions\n\n| Record | Decision | Status |\n| --- | --- | --- |\n"
    "| [0001](0001-record-decisions.md) | Record the decisions | accepted |\n"
    "| [0002](0002-a-way.md) | A way | accepted |\n"
)


RELEASE_INDEX = (
    "# Decisions\n\n| Record | Decision | Status |\n| --- | --- | --- |\n"
    "| [0001](0001-record-decisions.md) | Record the decisions | accepted |\n"
    "| [0002](0002-a-way.md) | A way | accepted, amended by [1040](1040-a-new-way.md) |\n"
    "| [1040](1040-a-new-way.md) | A new way | accepted |\n"
)


def a_checkout_with_records(tmp_path: Path, index: str) -> Path:
    """The checkout of main, a repository of Git with the records of decisions of
    two pull requests that left the index alone: 1040 and the status of 0002."""
    checkout = a_checkout_with_the_tool(tmp_path)
    records = {
        "README.md": index,
        "0000-template.md": "# The decision\n",
        "0001-record-decisions.md": "# Record the decisions\n\n- Status: accepted\n",
        "0002-a-way.md": (
            "# A way\n\n- Status: accepted, amended by [1040](1040-a-new-way.md)\n"
        ),
        "1040-a-new-way.md": "# A new way\n\n- Status: accepted\n",
    }
    for name, text in records.items():
        path = checkout / "docs/decisions" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(["git", "init", "--quiet", str(checkout)], check=True)
    subprocess.run(["git", "add", "--all"], cwd=checkout, check=True)
    return checkout


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
def test_the_release_writes_the_index_of_the_decisions_with_the_changelog(
    tmp_path: Path,
) -> None:
    checkout = a_checkout_with_records(tmp_path, MAIN_INDEX)
    answers = release_please_answers(release_branch_changelog(MAIN_CHANGELOG), [])
    answers["repos/o/r/contents/docs/decisions/README.md?ref=abc123"] = MAIN_INDEX

    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS="true"
    )

    assert step.result.returncode == 0, step.result.stderr
    assert (
        "The same commit writes the rows of the records of decisions into "
        "docs/decisions/README.md." in step.result.stdout
    )
    mutation = json.loads(step.written["input"])["variables"]["input"]
    assert mutation["message"] == {"headline": "chore: write the changelog of 1.3.0"}
    changelog, index = mutation["fileChanges"]["additions"]
    assert changelog["path"] == "CHANGELOG.md"
    assert index["path"] == "docs/decisions/README.md"
    assert base64.b64decode(index["contents"]).decode("utf-8") == RELEASE_INDEX
    # The steps after it find main as the checkout brought it.
    written = (checkout / "docs/decisions/README.md").read_text(encoding="utf-8")
    assert written == MAIN_INDEX


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
@pytest.mark.parametrize(
    ("key", "answer"),
    [
        # The index that an earlier run wrote: nothing to do.
        ("repos/o/r/contents/docs/decisions/README.md?ref=abc123", RELEASE_INDEX),
        # An index that can't be read is written again, with the changelog.
        (
            "repos/o/r/contents/docs/decisions/README.md?ref=abc123.error",
            "gh: Server Error (HTTP 502)\n",
        ),
    ],
)
def test_the_release_writes_the_index_of_the_decisions_only_where_it_differs(
    tmp_path: Path, key: str, answer: str
) -> None:
    a_checkout_with_records(tmp_path, MAIN_INDEX)
    changelog = release_changelog(
        "1.3.0", MAIN_CHANGELOG, release_branch_changelog(MAIN_CHANGELOG), []
    )
    answers = release_please_answers(changelog, [])
    answers[key] = answer

    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS="true"
    )

    assert step.result.returncode == 0, step.result.stderr
    if not key.endswith(".error"):
        assert "The changelog of 1.3.0 is up to date." in step.result.stdout
        assert "input" not in step.written
        return
    additions = json.loads(step.written["input"])["variables"]["input"]["fileChanges"][
        "additions"
    ]
    assert [addition["path"] for addition in additions] == [
        "CHANGELOG.md",
        "docs/decisions/README.md",
    ]


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
def test_the_release_warns_about_records_that_need_a_person_and_goes_on(
    tmp_path: Path,
) -> None:
    checkout = a_checkout_with_records(tmp_path, MAIN_INDEX)
    clash = checkout / "docs/decisions/1040-another-way.md"
    clash.write_text("# Another way\n", encoding="utf-8")
    subprocess.run(["git", "add", "--all"], cwd=checkout, check=True)
    answers = release_please_answers(release_branch_changelog(MAIN_CHANGELOG), [])
    answers["repos/o/r/contents/docs/decisions/README.md?ref=abc123"] = MAIN_INDEX

    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS="true"
    )

    assert step.result.returncode == 0, step.result.stderr
    assert "1040 is the number of 2 records" in step.result.stdout
    assert "::warning title=Records of decisions::" in step.result.stdout
    mutation = json.loads(step.written["input"])["variables"]["input"]
    [_, index] = mutation["fileChanges"]["additions"]
    written = base64.b64decode(index["contents"]).decode("utf-8")
    assert "| [1040](1040-another-way.md) | Another way |  |\n" in written


# Linux takes no single argument of a command longer than 128 KiB (MAX_ARG_STRLEN),
# Windows no command line longer than 32 KiB.
ARGUMENT_LIMIT = 128 * 1024


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@WITH_JQ
def test_the_release_writes_a_changelog_and_an_index_longer_than_an_argument(
    tmp_path: Path,
) -> None:
    # As long as those of the blueprint: a changelog of many releases and an index
    # of 183 records, which a command can't take as one argument in Base64, whereas
    # the release reads them from files.
    checkout = a_checkout_with_records(tmp_path, MAIN_INDEX)
    older = "".join(
        f"## 1.1.{number}\n\n### Bug fixes\n\n- **Fix {number}:** {'words ' * 20}\n\n"
        for number in range(800, 0, -1)
    )
    main = f"{MAIN_CHANGELOG}\n{older}"
    (checkout / "CHANGELOG.md").write_text(main, encoding="utf-8", newline="\n")
    for number in range(3, 186):
        slug = f"{number:04d}-{'-'.join(['a-long-name-of-a-record'] * 4)}"
        title = f"Record {number}: {'a decision that shapes the blueprint ' * 3}"
        record = checkout / "docs/decisions" / f"{slug}.md"
        record.write_text(f"# {title}\n\n- Status: accepted\n", encoding="utf-8")
    subprocess.run(["git", "add", "--all"], cwd=checkout, check=True)
    answers = release_please_answers(release_branch_changelog(main), [])
    answers["repos/o/r/contents/docs/decisions/README.md?ref=abc123"] = MAIN_INDEX

    step = run_a_step_with_the_fake_gh(
        tmp_path, RELEASE_CHANGELOG, answers, PR="", CHECKS="true"
    )

    assert step.result.returncode == 0, step.result.stderr
    mutation = json.loads(step.written["input"])["variables"]["input"]
    changelog, index = mutation["fileChanges"]["additions"]
    assert len(changelog["contents"]) + len(index["contents"]) > 1.5 * ARGUMENT_LIMIT
    assert len(index["contents"]) > ARGUMENT_LIMIT / 3
    written = base64.b64decode(changelog["contents"]).decode("utf-8")
    assert written.startswith("# Changelog\n\n## Unreleased\n\n## [1.3.0]")
    assert written.endswith(older.rstrip("\n") + "\n")
    rows = base64.b64decode(index["contents"]).decode("utf-8").splitlines()
    assert len([row for row in rows if row.startswith("| [")]) == 186


@pytest.mark.parametrize("kind", KINDS)
def test_every_repository_gets_the_folder_of_the_fragments(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    assert (project / "changelog.d/.gitkeep").read_text(encoding="utf-8") == ""
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    for text in (
        # A branch such as feat/dark-mode has a slash, which no fragment's name has.
        "named after your branch without its type, such as `changelog.d/dark-mode.md` "
        "for the branch `feat/dark-mode`",
        "### The changelog",
        "`bash scripts/check.sh` checks every fragment as the release takes it in, "
        "those that wait on `main` for the next release too, with "
        "`python3 .github/blueprint.py fragments`.",
        "The check of the title, *conventional title*, takes only a new fragment as "
        "the entry of a pull request",
        # The fix bot heals a typo of a heading, and the website shows the fragments.
        "`python3 .github/blueprint.py fragments --fix` renames, as the fix bot does",
        "shows the entries of the fragments under Unreleased until the release takes "
        "them in",
    ):
        assert text in contributing, text
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "with `--fix`, it renames a heading that surely means a kind" in agents
    template = (project / ".github/pull_request_template.md").read_text(
        encoding="utf-8"
    )
    assert "a new file in `changelog.d/`" in template
    # The blueprint follows its template.
    assert (ROOT / "changelog.d/.gitkeep").read_text(encoding="utf-8") == ""


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_shows_the_fragments_under_unreleased(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # The hook and blueprint.py as the project has them, beside a changelog with a
    # fragment that waits for the release.
    project = projects[kind]
    for name in (
        ".github/mkdocs_blueprint.py",
        ".github/mkdocs-blueprint-pins.toml",
        ".github/blueprint/changelog.py",
        ".github/blueprint/website.py",
    ):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(project / name, tmp_path / name)
    shutil.copy(project / "CHANGELOG.md", tmp_path / "CHANGELOG.md")
    (tmp_path / "changelog.d").mkdir()
    entry = "### Features\n\n- **Dark mode:** the pages follow the system.\n"
    (tmp_path / "changelog.d/dark-mode.md").write_text(entry, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(
        f"fragments_of_{kind.replace('-', '_')}",
        tmp_path / ".github/mkdocs_blueprint.py",
    )
    assert spec is not None
    assert spec.loader is not None
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    config = SimpleNamespace(
        config_file_path=str(tmp_path / "mkdocs.yml"), mdx_configs={}
    )

    page = hooks.with_fragments('--8<-- "CHANGELOG.md"\n', config)

    changelog = (project / "CHANGELOG.md").read_text(encoding="utf-8")
    assert page == changelog.replace("## Unreleased\n", f"## Unreleased\n\n{entry}")


def test_release_tags_are_signed_and_verified_with_one_gitsign() -> None:
    sign = (ROOT / ".github/sign-tag.sh").read_text(encoding="utf-8")
    verify = (ROOT / ".github/workflows/verify-release.yml").read_text(encoding="utf-8")
    version = re.search(r"^version=(\S+)$", sign, re.MULTILINE)
    digest = re.search(r"^sha256=([0-9a-f]{64})$", sign, re.MULTILINE)
    assert version
    assert digest
    assert f"GITSIGN_VERSION: {version[1]}" in verify
    assert f"GITSIGN_SHA256: {digest[1]}" in verify
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    job = job_in(release, "release-please")
    assert job["permissions"]["id-token"] == "write"
    # The signed tag is there before release-please creates the release on it.
    steps = job["steps"]
    signing = [
        index
        for index, step in enumerate(steps)
        if 'bash .github/sign-tag.sh "$tag" "$commit"' in step.get("run", "")
    ]
    [please] = steps_using(job, "googleapis/release-please-action")
    assert signing
    assert signing[0] < steps.index(please)


def test_every_release_run_signs_the_tag_of_a_merged_release() -> None:
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    job = job_in(release, "release-please")
    step = step_in(
        job, "Sign the tag of a release that a merged release pull request makes"
    )
    # Not only the push of the merge, which can be lost: the next run, a schedule or a
    # dispatch, signs the tag before release-please creates the release on it.
    assert condition_of(step) == "steps.app.outputs.token != ''"
    assert "event_name" not in values_of(step)
    assert "head_commit" not in values_of(step)
    # The merged release pull requests come from the list of pull requests, which
    # doesn't lag behind a merge as their search does.
    assert (
        'pullRequests(labels: ["autorelease: pending"], states: MERGED' in (step["run"])
    )
    assert "gh pr list" not in step["run"]
    # A tag that exists already must be the signed one at the commit of the merge,
    # which sign-tag.sh checks (tests/test_sign_tag.py).
    assert 'bash .github/sign-tag.sh "$tag" "$commit"' in step["run"]
    # release-please creates a release only on a tag that the step signed: never on a
    # tag of its own, without a signature, for a release pull request merged after the
    # step looked, or in a run without the release app.
    assert step["id"] == "sign"
    assert '\necho "signed=true" >> "$GITHUB_OUTPUT"\n' in step["run"]
    please = step_in(job, "release")
    assert please["uses"].startswith("googleapis/release-please-action@")
    assert please["with"]["skip-github-release"] == (
        "${{ steps.sign.outputs.signed != 'true' }}"
    )


@pytest.mark.parametrize("name", ["build-release.yml", "build-image.yml"])
def test_the_build_checks_the_tag_before_it_builds(name: str) -> None:
    # The build of the assets and that of the container image alike.
    build = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    sha = parse(build)["on"]["workflow_call"]["inputs"]["sha"]
    assert sha["description"] == "The commit that the tag has to point at"
    assert sha["required"] is True
    job = job_with(build, "Verify the tag before building")
    step = step_in(job, "Verify the tag before building")
    # Before the checkout of the tag.
    [checkout] = steps_using(job, "actions/checkout")
    assert job["steps"].index(step) < job["steps"].index(checkout)
    assert checkout["with"] == {
        "ref": "${{ inputs.tag }}",
        "persist-credentials": False,
    }
    assert job["env"]["TAG"] == "${{ inputs.tag }}"
    # The script of the commit that runs the workflow, not the one of the tag.
    assert "contents/.github/sign-tag.sh?ref=$GITHUB_SHA" in step["run"]
    assert 'bash "$RUNNER_TEMP/sign-tag.sh" verify "$TAG" "$SHA"' in step["run"]
    assert step["env"]["SHA"] == "${{ inputs.sha }}"
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    # The release at the merge, a beta at the commit of the run, and a draft taken up
    # at the last commit that changed the version.
    outputs = ("release", "beta", "resume")
    line = " || ".join(f"steps.{step}.outputs.sha" for step in outputs)
    assert job_in(release, "release-please")["outputs"]["sha"] == f"${{{{ {line} }}}}"
    assert 'echo "sha=$GITHUB_SHA"\n' in release
    manifest = "commits?path=.release-please-manifest.json&sha=$GITHUB_SHA&per_page=1"
    assert manifest in release


def test_a_release_of_a_scheduled_run_is_verified_in_full() -> None:
    # Called by the release workflow, verify-release.yml has the event of its run,
    # which may be its daily schedule; only its own weekly run is lenient.
    verify = (ROOT / ".github/workflows/verify-release.yml").read_text(encoding="utf-8")
    weekly = "github.event_name == 'schedule' && inputs.tag == ''"
    assert f"          WEEKLY: ${{{{ {weekly} }}}}\n" in verify
    assert "GITHUB_EVENT_NAME" not in verify
    # The leniencies of the weekly run, the one for an image made before its own
    # isolated build too.
    assert verify.count('[[ "$WEEKLY" == true ]]') == 7
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    job = job_in(release, "verify")
    assert job["uses"] == "./.github/workflows/verify-release.yml"
    assert job["with"]["tag"] == "${{ needs.release-please.outputs.tag }}"


@pytest.mark.parametrize("kind", KINDS)
def test_the_code_of_a_project_meets_mutants_every_week(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    mutation = project / ".github/workflows/mutation.yml"
    tools = project / ".github/mutation-requirements.txt"
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    # The plan, the parts and the report of the run, in the tool of every repository.
    assert (project / ".github/blueprint/mutation.py").is_file()
    python = kind in ("home-assistant", "python-package", "github-action")
    # How a contributor kills a survivor, or keeps mutmut away from a text.
    assert ("`# pragma: no mutate`" in contributing) == python
    assert ("`@pytest.mark.mutation_unsafe`" in contributing) == python
    # A block pragma on a line of its own reaches to the end of its block.
    assert (
        "`# pragma: no mutate start` … `# pragma: no mutate end`" in contributing
    ) == (python)
    assert ("up to the end of the block it stands in" in contributing) == python
    assert "\n\n\n" not in contributing
    if python:
        assert mutation.is_file()
        assert "mutmut==" in tools.read_text(encoding="utf-8")
    elif kind == "nextcloud-app":
        assert mutation.is_file()
        assert not tools.exists()
    else:
        assert not mutation.exists()


def mutation_step(name: str, kind: str) -> str:
    """The script of a step of the Mutation workflow for one kind of code, or with
    no kind of one that runs for every kind, as the plan and the report do."""
    steps = [
        step
        for job in workflow_steps.workflow("mutation.yml")["jobs"].values()
        for step in job.get("steps") or []
        if step.get("name") == name
        and (not kind or condition_of(step).endswith(f"== '{kind}'"))
    ]
    assert steps, name
    script: str = steps[0]["run"]
    return script


def run_mutation_step(
    tmp_path: Path, name: str, kind: str, tools: dict[str, str], **variables: str
) -> tuple[int, str]:
    """Runs a step of the Mutation workflow in tmp_path/project as GitHub does, with
    stand-ins for its tools; the exit code and what it wrote to the summary. Its log
    is in tmp_path/log."""
    step = tmp_path / "step.sh"
    step.write_text(mutation_step(name, kind), encoding="utf-8", newline="\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool, script in tools.items():
        (bin_dir / tool).write_text(
            f"#!/usr/bin/env bash\n{script}", encoding="utf-8", newline="\n"
        )
        (bin_dir / tool).chmod(0o755)
    (tmp_path / "temp").mkdir(exist_ok=True)
    summary = tmp_path / "summary"
    summary.touch()
    environment = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": (tmp_path / "temp").as_posix(),
        "GITHUB_ENV": (tmp_path / "env").as_posix(),
        "GITHUB_STEP_SUMMARY": summary.as_posix(),
        "MUTMUT_LIMIT": "1m",
        "INFECTION_LIMIT": "1m",
        # Not those of the part that runs the mutation tests of the blueprint.
        "PATTERNS": "",
        **variables,
    }
    # As GitHub runs a step: bash -e.
    assert BASH
    result = subprocess.run(
        [BASH, "-e", step.as_posix()],
        cwd=tmp_path / "project",
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    (tmp_path / "log").write_text(result.stdout + result.stderr, encoding="utf-8")
    return result.returncode, summary.read_text(encoding="utf-8")


def mutmut_list(config: configparser.ConfigParser, key: str) -> list[str]:
    """A list of setup.cfg as mutmut 3 reads it: one item on each line, else the whole
    value as one item."""
    value = config.get("mutmut", key)
    return [item for item in value.split("\n") if item] if "\n" in value else [value]


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("files", "paths"),
    [
        # The modules of the root and its packages, as in the blueprint, but not the
        # tests and not the settings tool in .github/.
        (
            [
                "blueprint/__init__.py",
                "blueprint.py",
                "dashboard.py",
                "weekly.py",
                "conftest.py",
                "tests/__init__.py",
                ".github/blueprint/__init__.py",
            ],
            ["blueprint", "blueprint.py", "dashboard.py", "weekly.py"],
        ),
        (["src/demo/__init__.py", "tests/test_demo.py"], ["src"]),
        (
            ["custom_components/demo/__init__.py", "tests/test_init.py"],
            ["custom_components"],
        ),
    ],
)
def test_mutmut_mutates_the_code_of_every_kind_of_project(
    tmp_path: Path, files: list[str], paths: list[str]
) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    others = ["pyproject.toml", "docs/index.md", ".github/workflows/mutation.yml"]
    for name in [*files, *others, ".git/HEAD"]:
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).touch()
    calls = tmp_path / "calls"

    code, _ = run_mutation_step(
        tmp_path, "Write the configuration of mutmut", "python", {"python3": PYTHON}
    )
    assert code == 0
    code, _ = run_mutation_step(
        tmp_path,
        "Run the mutants against the tests",
        "python",
        {"mutmut": 'echo "$*" >> "$CALLS"\n'},
        CALLS=calls.as_posix(),
    )

    assert code == 0
    config = configparser.ConfigParser()
    config.read(project / "setup.cfg", encoding="utf-8")
    # Not "blueprint,blueprint.py,dashboard.py,weekly.py": mutmut 3 takes that for one
    # path, which it doesn't find, and mutates nothing.
    assert mutmut_list(config, "source_paths") == paths
    # The tests may read any file of the repository; Git stays the checkout's own.
    copied = mutmut_list(config, "also_copy")
    assert {".github", "docs", "pyproject.toml", "tests"} <= set(copied)
    assert not {".git", "setup.cfg"} & set(copied)
    assert mutmut_list(config, "pytest_add_cli_args") == ["-m", "not mutation_unsafe"]
    # One part runs every mutant.
    assert re.fullmatch(r"run --max-children \d+\n", calls.read_text(encoding="utf-8"))
    # The plan splits what the step mutates.
    assert default_paths(project) == paths


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("status", [0, 124])
def test_a_part_runs_the_mutants_of_its_code(tmp_path: Path, status: int) -> None:
    # A part whose time ran out keeps what it reached: timeout ends with 124, which the
    # step hands on to the one that keeps the results, and fails nothing itself.
    (tmp_path / "project").mkdir()
    calls = tmp_path / "calls"

    code, _ = run_mutation_step(
        tmp_path,
        "Run the mutants against the tests",
        "python",
        {"mutmut": f'printf "%s\\n" "$@" > "$CALLS"\nexit {status}\n'},
        CALLS=calls.as_posix(),
        PATTERNS="demo.x_*\ndemo.xǁ*",
    )

    assert code == 0
    assert (tmp_path / "env").read_text(encoding="utf-8") == f"status={status}\n"
    # Each name a word of its own, as mutmut run takes them.
    assert calls.read_text(encoding="utf-8").splitlines()[-2:] == [
        "demo.x_*",
        "demo.xǁ*",
    ]


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("setup.cfg", "[mutmut]\nsource_paths=lib\n"),
        ("pyproject.toml", '[tool.mutmut]\nsource_paths = ["lib"]\n'),
    ],
)
def test_mutmut_keeps_the_configuration_of_a_project(
    tmp_path: Path, name: str, text: str
) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    (project / name).write_text(text, encoding="utf-8")

    code, _ = run_mutation_step(
        tmp_path, "Write the configuration of mutmut", "python", {"python3": PYTHON}
    )

    assert code == 0
    assert (project / name).read_text(encoding="utf-8") == text
    assert (project / "setup.cfg").exists() == (name == "setup.cfg")


def mutation_job(job_id: str) -> dict[str, Any]:
    return workflow_steps.job("mutation.yml", job_id)


def named_steps(job: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The steps of a job by their names, or the actions they use."""
    return {
        str(step.get("name") or step["uses"].partition("@")[0]): step
        for step in job["steps"]
    }


def test_the_stats_of_mutmut_run_once_for_every_part() -> None:
    stats, part, report = (mutation_job(i) for i in ("stats", "mutation", "report"))
    assert stats["needs"] == "plan"
    # Also behind the check of the mutants when it failed.
    assert condition_of(stats) == (
        "${{ !cancelled() && needs.plan.outputs.kind == 'python' }}"
    )
    # A part waits for the stats; Infection, which has none, doesn't.
    assert part["needs"] == ["plan", "stats"]
    assert condition_of(part) == (
        "${{ !cancelled() && needs.plan.outputs.kind != '' && "
        "(needs.stats.result == 'success' || needs.stats.result == 'skipped') }}"
    )
    # Stats that failed have said why, in one job: no part runs, and no report.
    assert "stats" in report["needs"]
    assert "needs.stats.result == 'success'" in condition_of(report)
    stats_steps, part_steps = named_steps(stats), named_steps(part)
    # The same tools and the same configuration, or mutmut collects the stats again.
    for name in (
        "actions/setup-python",
        "astral-sh/setup-uv",
        "Install the tools of the tests and mutmut",
        "Write the configuration of mutmut",
    ):
        assert stats_steps[name] == part_steps[name], name
    handed = stats_steps["Hand the stats to every part"]["with"]
    fetched = part_steps["Fetch the stats of mutmut"]["with"]
    assert handed["name"] == fetched["name"] == "mutation-stats"
    assert handed["path"] == f"{fetched['path']}/mutmut-stats.json"
    assert handed["if-no-files-found"] == "error"
    names = list(part_steps)
    assert names.index("Write the configuration of mutmut") < names.index(
        "Fetch the stats of mutmut"
    )
    assert names.index("Fetch the stats of mutmut") < names.index(
        "Run the mutants against the tests"
    )


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("passed", [True, False])
def test_the_stats_run_without_any_mutant(tmp_path: Path, passed: bool) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    calls = tmp_path / "calls"
    # A stand-in for mutmut: stats that pass are saved, then nothing matches.
    stats = json.dumps({"duration_by_test": {"tests/test_a.py::test_one": 0.1}})
    output = (
        f"mkdir -p mutants && echo '{stats}' > mutants/mutmut-stats.json\n"
        f"echo 'AssertionError: {NOTHING_MATCHES}'\n"
        if passed
        else f"printf '%s' '{FAILING}'\n"
    )

    code, summary = run_mutation_step(
        tmp_path,
        "Run the tests once and record which tests reach each function",
        "",
        {"python3": PYTHON, "mutmut": f'echo "$*" > "$CALLS"\n{output}exit 1\n'},
        CALLS=calls.as_posix(),
    )

    assert re.fullmatch(
        r"run --max-children \d+ stats-only\n", calls.read_text(encoding="utf-8")
    )
    assert summary.startswith("### The stats of mutmut\n")
    if passed:
        assert code == 0
        assert "1 tests reach 0 functions" in summary
    else:
        assert code == 1
        assert "No part runs." in summary
        assert "- `tests/test_fixes.py::test_one`\n" in summary


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(("event", "parts"), [("pull_request", 1), ("schedule", 2)])
def test_a_pull_request_tries_a_sample_of_the_mutants(
    tmp_path: Path, event: str, parts: int
) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    for name, text in {
        ".python-version": "3.12\n",
        ".github/mutation-requirements.txt": "mutmut==3.8.0\n",
        "demo.py": "def add(a, b):\n    return a + b\n",
        "other.py": "def sub(a, b):\n    return a - b\n",
    }.items():
        (project / name).write_text(text, encoding="utf-8")
    output = tmp_path / "output"

    code, _ = run_mutation_step(
        tmp_path,
        "Split the code into parts of about the same number of mutants",
        "",
        {"python3": PYTHON},
        GITHUB_OUTPUT=output.as_posix(),
        PARTS="2",
        EVENT=event,
    )

    assert code == 0
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(json.loads(lines[1].removeprefix("parts="))) == parts


MUTANTS = """\
    demo.x_add__mutmut_1: killed
    demo.x_add__mutmut_2: survived
    demo.x_add__mutmut_3: no tests
"""


# Stand-ins for the module of mutmut, which shows a survivor, and for its command,
# which lists the results.
SHOW = """\
import sys

print(f"# {sys.argv[2]}: survived")
print("--- demo.py\\n+++ demo.py\\n@@ -1,2 +1,2 @@\\n def add(a, b):")
print("-    return a + b\\n+    return a - b")
"""


MUTMUT = """\
case "$1" in
  results) printf '%s' "$RESULTS" ;;
esac
"""


PYTHON = f'exec "{Path(sys.executable).as_posix()}" "$@"\n'


# The output of mutmut, whose spinner redraws the line of each phase with \r, when a
# test fails without any mutant.
FAILING = (
    "⠋ Generating mutants\r⠙ Generating mutants\r⠇ Generating mutants\n"
    "    done in 597ms (2 files mutated, 0 ignored, 0 unmodified)\n"
    "⠋ Running stats\r⠹ Running stats\n"
    "FAILED tests/test_fixes.py::test_one - AssertionError: assert 1 == 2\n"
    "failed to collect stats. runner returned 1\n"
)


def with_the_tool(project: Path) -> None:
    """The project with blueprint.py in .github/, as a repository has it."""
    (project / ".github").mkdir(parents=True)
    shutil.copy(ROOT / "blueprint.py", project / ".github/blueprint.py")
    shutil.copytree(
        ROOT / "blueprint",
        project / ".github/blueprint",
        ignore=shutil.ignore_patterns("__pycache__", "*.meta"),
    )


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_plan_splits_the_code_into_parts(tmp_path: Path) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    for name, text in {
        ".python-version": "3.12\n",
        ".github/mutation-requirements.txt": "mutmut==3.8.0\n",
        "demo.py": "def add(a, b):\n    return a + b\n",
        "other.py": "def sub(a, b):\n    return a - b\n",
    }.items():
        (project / name).write_text(text, encoding="utf-8")
    output = tmp_path / "output"

    code, summary = run_mutation_step(
        tmp_path,
        "Split the code into parts of about the same number of mutants",
        "",
        {"python3": PYTHON},
        GITHUB_OUTPUT=output.as_posix(),
        PARTS="2",
    )

    assert code == 0
    lines = output.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "kind=python"
    parts = json.loads(lines[1].removeprefix("parts="))
    assert [part["patterns"] for part in parts] == [
        "demo.x_*\ndemo.xǁ*",
        "other.x_*\nother.xǁ*",
    ]
    assert summary == ""
    (project / ".python-version").unlink()
    code, summary = run_mutation_step(
        tmp_path,
        "Split the code into parts of about the same number of mutants",
        "",
        {"python3": PYTHON},
        GITHUB_OUTPUT=output.as_posix(),
    )
    assert code == 0
    assert summary == "No mutation tool for this kind of project yet.\n"


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("results", "output", "code", "expected"),
    [
        (MUTANTS, "done\n", 0, ""),
        # The tests that fail without any mutant, in the summary of the part.
        (
            "    demo.x_add__mutmut_1: not checked\n",
            FAILING,
            1,
            "**The tests fail without any mutant.** mutmut first runs the tests once",
        ),
        # No output at all, as when the installation failed.
        ("", None, 1, "No mutant ran. The end of the output of mutmut:\n"),
    ],
)
def test_a_part_keeps_its_results_and_the_change_of_each_survivor(
    tmp_path: Path, results: str, output: str | None, code: int, expected: str
) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    (tmp_path / "temp").mkdir()
    # The module of mutmut, which the step runs on the Python that has it.
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules/mutmut.py").write_text(SHOW, encoding="utf-8")
    if output is not None:
        (tmp_path / "temp/run.txt").write_text(output, encoding="utf-8", newline="\n")

    exit_code, summary = run_mutation_step(
        tmp_path,
        "Keep the results of this part and the change of each survivor",
        "python",
        {"python3": PYTHON, "mutmut": MUTMUT},
        RESULTS=results,
        PYTHONPATH=(tmp_path / "modules").as_posix(),
        PART="2",
        PARTS="3",
        PATTERNS="demo.x_*\ndemo.xǁ*",
    )

    assert exit_code == code
    assert expected in summary
    assert "⠋" not in summary
    part = json.loads((tmp_path / "temp/part/part-2.json").read_text(encoding="utf-8"))
    assert (part["part"], part["parts"]) == (2, 3)
    if code == 0:
        assert summary == ""
        assert part["survivors"] == [
            {
                "name": "demo.x_add__mutmut_2",
                "kind": "logic",
                "diff": " def add(a, b):\n-    return a + b\n+    return a - b",
            }
        ]
    elif output:
        assert "- `tests/test_fixes.py::test_one`\n" in summary
        assert "⠇ Generating mutants\n" in summary
        # The artifact of the part keeps the whole output, without the spinner.
        kept = (tmp_path / "temp/part/run-2.txt").read_text(encoding="utf-8")
        assert kept.startswith("⠇ Generating mutants\n")
        assert kept.endswith("failed to collect stats. runner returned 1\n")


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("measured", [True, False])
def test_the_report_puts_the_parts_together(tmp_path: Path, measured: bool) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    parts = tmp_path / "temp/parts"
    parts.mkdir(parents=True)
    results = {"demo.x_add__mutmut_1": "killed", "demo.x_add__mutmut_2": "survived"}
    if measured:
        for number, (name, state) in enumerate(results.items(), 1):
            part = {
                "part": number,
                "parts": 2,
                "status": 0,
                "generated": 2,
                "results": {name: state},
                "survivors": [{"name": name, "kind": "text", "diff": "-'a'\n+'b'"}]
                if state == "survived"
                else [],
            }
            (parts / f"part-{number}.json").write_text(
                json.dumps(part), encoding="utf-8"
            )

    code, summary = run_mutation_step(
        tmp_path,
        "Report the score and the surviving mutants",
        "",
        {"python3": PYTHON},
        GITHUB_REPOSITORY="Someone/demo",
        RUN_URL="https://github.com/Someone/demo/actions/runs/1",
        ISSUE="false",
    )

    assert summary.startswith("### Mutation tests (mutmut)\n")
    data = json.loads(
        (tmp_path / "temp/mutation/mutation.json").read_text(encoding="utf-8")
    )
    if measured:
        assert code == 0
        assert "**50.0 %** of the mutants were noticed by a test" in summary
        assert "in 2 parts" in summary
        assert data["score"] == 50.0
        assert data["run"] == "https://github.com/Someone/demo/actions/runs/1"
        # What the dashboard reads.
        results_text = (tmp_path / "temp/mutation/results.txt").read_text(
            encoding="utf-8"
        )
        assert results_text == (
            "    demo.x_add__mutmut_1: killed\n    demo.x_add__mutmut_2: survived\n"
        )
    else:
        # A run that measures nothing fails.
        assert code == 1
        assert "No mutant ran." in summary
        assert data["complete"] is False


def test_the_parts_and_the_report_hand_on_their_results() -> None:
    workflow = workflow_steps.workflow("mutation.yml")
    plan, mutation, report, issue = (
        job_in(workflow, key) for key in ("plan", "mutation", "report", "issue")
    )

    def inputs(job: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [step.get("with", {}) for step in job["steps"]]

    def variables(job: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [step.get("env", {}) for step in job["steps"]]

    # The plan gives the matrix of the parts, one job each.
    assert plan["outputs"]["parts"] == "${{ steps.plan.outputs.parts }}"
    # A pull request tries a sample, in one part.
    assert {
        "PARTS": "${{ vars.MUTATION_PARTS }}",
        "EVENT": "${{ github.event_name }}",
    } in variables(plan)
    assert mutation["strategy"]["matrix"]["include"] == (
        "${{ fromJSON(needs.plan.outputs.parts) }}"
    )
    assert mutation["strategy"]["fail-fast"] is False
    assert any(
        found.get("PATTERNS") == "${{ matrix.patterns }}"
        for found in variables(mutation)
    )
    # Each part hands its results to the report, which puts them together also when a
    # part failed, and keeps the artifact that the dashboard and the next run read.
    # Infection too, in one part, so that the report of a Nextcloud app compares its
    # score with the run before and the issue of a drop opens as for Python.
    assert [found.get("name") for found in inputs(mutation)].count(
        "mutation-part-${{ matrix.part }}"
    ) == 2
    assert "mutation" not in [found.get("name") for found in inputs(mutation)]
    assert report["needs"] == ["plan", "stats", "mutation"]
    assert condition_of(report) == (
        "${{ !cancelled() && ((needs.plan.outputs.kind == 'python' && "
        "needs.stats.result == 'success') || (needs.plan.outputs.kind == 'php' && "
        "needs.mutation.result != 'skipped')) }}"
    )
    steps = named_steps(report)
    assert condition_of(steps["Report the score and the surviving mutants"]) == (
        "needs.plan.outputs.kind == 'python'"
    )
    assert condition_of(steps["Report the score of Infection"]) == (
        "needs.plan.outputs.kind == 'php'"
    )
    assert any(
        found.get("pattern") == "mutation-part-*"
        and found.get("path") == "${{ runner.temp }}/parts"
        and found.get("merge-multiple") is True
        for found in inputs(report)
    )
    assert '--name mutation --dir "$RUNNER_TEMP/previous"' in scripts_of(report)
    assert '--previous "$RUNNER_TEMP/previous/mutation.json"' in scripts_of(report)
    # The weekly run compares with the one before; an artifact lives 90 days at most.
    assert any(
        found.get("name") == "mutation"
        and found.get("path") == "${{ runner.temp }}/mutation/"
        and found.get("retention-days") == 90
        for found in inputs(report)
    )
    # Only the job of the issue writes, the one issue of the default branch, and never
    # on a pull request, whose code the report runs.
    for job in (plan, job_in(workflow, "stats"), mutation, report):
        assert job["permissions"]["contents"] == "read"
        # As a word: the extension xmlwriter of PHP writes nothing.
        assert not re.search(r"\bwrite\b", values_of(job))
    assert report["permissions"] == {"actions": "read", "contents": "read"}
    assert plan["name"] == "mutation plan"
    assert report["name"] == "mutation report"
    assert issue["name"] == "mutation issue"
    assert issue["needs"] == "report"
    assert condition_of(issue) == (
        # Behind the stats, which a Nextcloud app skips, it never ran without this.
        "${{ !cancelled() && needs.report.result == 'success' && (github.event_name == "
        "'schedule' || (github.event_name == 'workflow_dispatch' && github.ref_name "
        "== github.event.repository.default_branch)) }}"
    )
    assert issue["permissions"] == {"contents": "read", "issues": "write"}
    assert any(
        found.get("name") == "mutation"
        and found.get("path") == "${{ runner.temp }}/mutation"
        for found in inputs(issue)
    )
    assert 'mutation issue "$RUNNER_TEMP/mutation"' in scripts_of(issue)
    assert [
        key
        for key, job in workflow["jobs"].items()
        if "write" in values_of(job.get("permissions", {}))
    ] == ["issue"]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("previous", ["12", ""])
def test_the_report_compares_with_the_last_full_run_that_passed(
    tmp_path: Path, previous: str
) -> None:
    # A run that failed measured nothing, and one of a pull request a sample: the drop
    # of the score that the issue names would be none.
    listed = (
        "run list --workflow mutation.yml --branch main --status success --limit 20"
        " --json databaseId,event --jq"
        ' [.[] | select(.event != "pull_request")][0].databaseId // empty'
    )
    fetch = "run download 12 --name mutation --dir "
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "report",
        "Fetch the score of the run before",
        # An artifact that GitHub no longer has: the report then compares with none.
        answers=[
            exact(listed, f"{previous}\n"),
            Answer(f"{re.escape(fetch)}.+/previous", code=1),
        ],
        env={"BRANCH": "main"},
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(re.escape(fetch))) == (1 if previous else 0)


# The end of the output of Infection.
INFECTION = """\
40 mutations were generated:
      35 mutants were killed by Test Framework
       5 covered mutants were not detected

Metrics:
         Mutation Score Indicator (MSI): 87%
         Mutation Code Coverage: 100%
         Covered Code MSI: 87%
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("bootstrap", [True, False])
def test_infection_runs_with_the_bootstrap_of_the_tests(
    tmp_path: Path, bootstrap: bool
) -> None:
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    if bootstrap:
        (project / "tests/bootstrap.php").touch()
    calls = tmp_path / "calls"

    code, _ = run_mutation_step(
        tmp_path,
        "Run the mutants against the tests",
        "php",
        {"php": 'echo "$*" > "$CALLS"\nprintf "%s" "$OUTPUT"\n'},
        CALLS=calls.as_posix(),
        OUTPUT=INFECTION,
    )

    assert code == 0
    config = json.loads((project / "infection.json5").read_text(encoding="utf-8"))
    # The classes of Nextcloud, which Infection loads with the code of the app.
    assert config.get("bootstrap") == ("tests/bootstrap.php" if bootstrap else None)
    assert config["source"] == {"directories": ["lib"]}
    assert config["logs"]["summary"] == "build/infection-summary.log"
    # The score of the output, which no log of Infection has, for the dashboard.
    output = (project / "build/infection-output.log").read_text(encoding="utf-8")
    assert "Covered Code MSI: 87%" in output
    call = calls.read_text(encoding="utf-8")
    # A low score fails nothing, whatever minimum the project's configuration sets.
    assert " --min-msi=0 --min-covered-msi=0 " in call
    # The plain text that the report and the dashboard read, without colors.
    assert " --no-ansi " in call
    # The weekly run changes every file.
    assert "--filter" not in call


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_infection_changes_only_the_files_of_a_sample(tmp_path: Path) -> None:
    (tmp_path / "project").mkdir()
    calls = tmp_path / "calls"

    code, _ = run_mutation_step(
        tmp_path,
        "Run the mutants against the tests",
        "php",
        {"php": 'printf "%s\\n" "$@" > "$CALLS"\nprintf "%s" "$OUTPUT"\n'},
        CALLS=calls.as_posix(),
        OUTPUT=INFECTION,
        PATTERNS="lib/Service/Sync.php\nlib/Db/Mapper.php",
    )

    assert code == 0
    # One word, the files separated by commas, as Infection takes them.
    assert calls.read_text(encoding="utf-8").splitlines()[-1] == (
        "--filter=lib/Service/Sync.php,lib/Db/Mapper.php"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_infection_out_of_time_fails_with_a_message(tmp_path: Path) -> None:
    # Before the limit of the job, which would show the run as cancelled.
    job = mutation_job("mutation")
    limits = job["env"]["INFECTION_LIMIT"]
    assert "'18m'" in limits
    assert "&& 25 ||" in str(job["timeout-minutes"])
    assert "'330m'" in limits
    assert "|| 350 }}" in str(job["timeout-minutes"])
    (tmp_path / "project").mkdir()

    code, _ = run_mutation_step(
        tmp_path,
        "Run the mutants against the tests",
        "php",
        {"php": "echo 'Running the initial test suite...'\nexec sleep 30\n"},
        INFECTION_LIMIT="1s",
    )

    assert code == 124
    log = (tmp_path / "log").read_text(encoding="utf-8")
    assert (
        "::error title=Infection ran out of time::Infection didn't finish within 1s"
        in log
    )
    output = (tmp_path / "project/build/infection-output.log").read_text(
        encoding="utf-8"
    )
    assert "initial test suite" in output


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_an_error_of_infection_fails_the_run(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "infection.json5").write_text("{}\n", encoding="utf-8")
    failing = "echo 'This application requires a PHP version matching \"^8.3\".' >&2\nexit 1\n"

    code, _ = run_mutation_step(
        tmp_path, "Run the mutants against the tests", "php", {"php": failing}
    )

    # Not hidden by the tail of its output, which succeeds.
    assert code == 1
    output = (project / "build/infection-output.log").read_text(encoding="utf-8")
    assert "requires a PHP version" in output
    assert (project / "infection.json5").read_text(encoding="utf-8") == "{}\n"


# The end of the output of Infection when its configuration finds no code to change;
# it ends well with a minimum score of 0.
NO_MUTANTS = """\
0 mutations were generated:
       0 mutants were killed by Test Framework

Metrics:
         Mutation Score Indicator (MSI): 0%
         Mutation Code Coverage: 0%
         Covered Code MSI: 0%

No mutations were generated for the selected code. Set a minimum MSI score to make this outcome fail.
"""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("output", "code", "expected"),
    [
        (
            INFECTION,
            0,
            "- Mutation Score Indicator (MSI): 87%\n- Mutation Code Coverage: 100%\n"
            "- Covered Code MSI: 87%\n",
        ),
        # A run that measures nothing fails: an error of Infection, no mutant, or
        # no output at all, as when its installation failed.
        (
            'Class "OCP\\AppFramework\\App" not found\n',
            1,
            'Infection reported no score. The end of its output:\n\n```text\nClass "OCP',
        ),
        (
            NO_MUTANTS,
            1,
            "Infection reported no score. The end of its output:\n\n```text\n"
            "0 mutations were generated:\n",
        ),
        (
            None,
            1,
            "Infection reported no score. The end of its output:\n\n```text\n```\n",
        ),
        # A later Infection that names its score in other words.
        (
            INFECTION.replace("Covered Code MSI", "Score"),
            1,
            "Infection reported no score.",
        ),
    ],
)
def test_the_score_of_infection_or_why_it_has_none(
    tmp_path: Path, output: str | None, code: int, expected: str
) -> None:
    build = tmp_path / "project/build"
    build.mkdir(parents=True)
    if output is not None:
        (build / "infection-output.log").write_text(output, encoding="utf-8")
    (build / "infection-summary.log").write_text("Total: 40\n", encoding="utf-8")

    exit_code, summary = run_mutation_step(tmp_path, "Report the score", "php", {})

    assert exit_code == code
    assert summary.startswith("### Mutation tests (Infection)\n")
    assert expected in summary
    assert summary.endswith("```text\nTotal: 40\n```\n")
    assert "sample" not in summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_report_of_infection_names_the_sample_of_a_pull_request(
    tmp_path: Path,
) -> None:
    build = tmp_path / "project/build"
    build.mkdir(parents=True)
    (build / "infection-output.log").write_text(INFECTION, encoding="utf-8")

    exit_code, summary = run_mutation_step(
        tmp_path,
        "Report the score",
        "php",
        {},
        PATTERNS="lib/Service/Sync.php\nlib/Db/Mapper.php",
    )

    assert exit_code == 0
    assert summary == (
        "### Mutation tests (Infection)\n\n"
        "The sample of a pull request: the mutants of 2 files, the same ones each"
        " time. The weekly run changes every file.\n\n"
        "- `lib/Service/Sync.php`\n- `lib/Db/Mapper.php`\n\n"
        "- Mutation Score Indicator (MSI): 87%\n- Mutation Code Coverage: 100%\n"
        "- Covered Code MSI: 87%\n"
    )


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("event", ["schedule", "pull_request"])
def test_the_report_of_a_nextcloud_app_keeps_the_issue_of_a_drop(
    tmp_path: Path, event: str
) -> None:
    project = tmp_path / "project"
    with_the_tool(project)
    workspace = "/home/runner/work/app/app"
    parts = tmp_path / "temp/parts"
    parts.mkdir(parents=True)
    (parts / "infection-output.log").write_text(INFECTION, encoding="utf-8")
    (parts / "infection.log").write_text(
        f"Escaped mutants:\n================\n\n"
        f"1) {workspace}/lib/Service/Sync.php:42    [M] GreaterThan [ID] 1a2b\n",
        encoding="utf-8",
    )
    before = tmp_path / "temp/previous"
    before.mkdir()
    (before / "mutation.json").write_text(
        json.dumps(
            {
                "tool": "infection",
                "complete": True,
                "score": 92.0,
                "logic_score": 92.0,
                "run": "https://github.com/Someone/demo/actions/runs/1",
                "date": "2026-10-17T01:15:00+00:00",
            }
        ),
        encoding="utf-8",
    )

    code, summary = run_mutation_step(
        tmp_path,
        "Report the score of Infection",
        "php",
        {"python3": PYTHON},
        RUN_URL="https://github.com/Someone/demo/actions/runs/2",
        GITHUB_WORKSPACE=workspace,
        EVENT=event,
        # Git Bash on Windows would hand the path of the runner on as one of Windows.
        MSYS_NO_PATHCONV="1",
    )

    assert code == 0, (tmp_path / "log").read_text(encoding="utf-8")
    assert summary.startswith("### The score of Infection\n\n**87.0 %** of the mutants")
    out = tmp_path / "temp/mutation"
    data = json.loads((out / "mutation.json").read_text(encoding="utf-8"))
    assert data["tool"] == "infection"
    assert data["score"] == 87.0
    assert data["logic_by_function"] == {"lib/Service/Sync.php": 1}
    # The dashboard reads the score from the output of Infection, in the artifact.
    assert (out / "infection-output.log").read_text(encoding="utf-8") == INFECTION
    if event == "schedule":
        # The job of the issue compares with the run before, as for Python.
        assert data["complete"] is True
        assert "the score 92.0 % → 87.0 %." in summary
        assert (out / "previous.json").is_file()
    else:
        assert data["complete"] is False
        assert "A pull request tries a sample of the files" in summary


def test_infection_gets_a_php_that_it_runs_on() -> None:
    # Infection 0.35 needs PHP 8.3, newer than the oldest PHP of a Nextcloud app and
    # than the PHP of the tools of an app that hasn't moved them to PHP 8.3 yet.
    workflow = (ROOT / ".github/workflows/mutation.yml").read_text(encoding="utf-8")
    assert "INFECTION_VERSION: 0.35." in workflow
    job = job_with(workflow, "Find the PHP of the tools")
    find = step_in(job, "Find the PHP of the tools")
    setup = step_in(job, "Set up the PHP of the tools")
    steps = job["steps"]
    installs = [
        index
        for index, step in enumerate(steps)
        if "composer install" in step.get("run", "")
    ]
    assert installs
    assert steps.index(find) < steps.index(setup) < installs[0]
    assert find["id"] == "php"
    assert setup["with"]["php-version"] == "${{ steps.php.outputs.version }}"
    # No PHP of its own beside that of the tools.
    assert [
        step
        for each in parse(workflow)["jobs"].values()
        for step in steps_using(each, "shivammathur/setup-php")
    ] == [setup]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        # A new app: its tools on PHP 8.3.
        ({"php": "8.3.16"}, "version=8.3\n"),
        # An app that moved its tools to a newer PHP runs the mutants on it.
        ({"php": "8.4.1"}, "version=8.4\n"),
        ({"php": "9.0"}, "version=9.0\n"),
        # An app whose tools are older still gets the PHP that Infection needs.
        ({"php": "8.2.27"}, "version=8.3\n"),
        ({}, "version=8.3\n"),
    ],
)
def test_the_mutants_run_on_the_php_of_the_tools(
    tmp_path: Path, platform: dict[str, str], expected: str
) -> None:
    workflow = (ROOT / ".github/workflows/mutation.yml").read_text(encoding="utf-8")
    script = script_of(workflow, "Find the PHP of the tools")
    app = tmp_path / "app"
    app.mkdir()
    config: dict[str, object] = {"sort-packages": True}
    if platform:
        config["platform"] = platform
    manifest = {"require": {"php": "^8.2"}, "config": config}
    (app / "composer.json").write_text(json.dumps(manifest), encoding="utf-8")
    output = tmp_path / "output"
    output.touch()

    result, _ = run_workflow_step(
        tmp_path,
        script,
        app,
        # The Python of the tests, not one that the PATH of Windows names.
        {"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'},
        GITHUB_OUTPUT=output.as_posix(),
    )

    assert result.returncode == 0, result.stderr
    assert output.read_text(encoding="utf-8") == expected


def test_a_pull_request_that_changes_how_the_mutants_run_tries_them() -> None:
    workflow = (ROOT / ".github/workflows/mutation.yml").read_text(encoding="utf-8")
    # No path filter: the check of the mutants reports on every pull request, and the
    # plan runs the stats and the sample only for a change of how the mutants run.
    assert triggers(workflow)["pull_request"] == []
    parsed = workflow_steps.workflow("mutation.yml")
    plan_job = job_in(parsed, "plan")
    # The job of the mutants, which looks at every pull request anyway, looks for the
    # plan as well: any other pull request takes one runner, not two.
    mutants = job_in(parsed, "mutants")
    assert mutants["outputs"] == {"how": "${{ steps.how.outputs.plan }}"}
    assert plan_job["needs"] == "mutants"
    assert plan_job["if"] == (
        "${{ !cancelled() && !github.event.repository.fork &&"
        " (github.event_name != 'pull_request' || needs.mutants.outputs.how == 'true') }}"
    )
    look = step_in(mutants, LOOK_FOR_HOW_THE_MUTANTS_RUN)
    assert look["id"] == "how"
    reads = re.search(r"reads=\(([^)]*)\)", look["run"])
    assert reads
    assert reads[1].split() == [
        ".github/workflows/mutation.yml",
        ".github/mutation-requirements.txt",
        "stacks/mutation/requirements.txt",
    ]
    assert "if" not in step_in(plan_job, SPLIT_THE_CODE)
    # The stats of a pull request take up to 25 minutes, its sample 12 more; every
    # week each takes hours. mutmut keeps the mutants it reached; Infection reports at
    # its end only, within the time of the job.
    for key, limit, minutes in (("stats", "25m", 40), ("mutation", "12m", 25)):
        job = job_in(parsed, key)
        assert job["env"]["MUTMUT_LIMIT"] == (
            f"${{{{ github.event_name == 'pull_request' && '{limit}' || '320m' }}}}"
        )
        assert job["timeout-minutes"] == (
            f"${{{{ github.event_name == 'pull_request' && {minutes} || 350 }}}}"
        )
        assert scripts_of(job).count('timeout "$MUTMUT_LIMIT" mutmut run ') == 1


LOOK_FOR_HOW_THE_MUTANTS_RUN = "Look for a change of how the mutants run"


SPLIT_THE_CODE = "Split the code into parts of about the same number of mutants"


LOOK_FOR_MUTATED_CHANGES = "Look for a change that mutmut reads"


# The kinds of projects whose Python mutmut mutates, and those with mutation.yml.
MUTATED = ["home-assistant", "github-action", "python-package"]


WITH_MUTATION = ["blueprint", *MUTATED, "nextcloud-app"]


@pytest.mark.parametrize("project", WITH_MUTATION)
def test_the_check_of_the_mutants_reports_on_its_own(
    projects: dict[str, Path], project: str
) -> None:
    # Without needs and without a path filter, its check reports in every pull
    # request: one that a skipped job before it leaves out never does.
    root = ROOT if project == "blueprint" else projects[project]
    text = (root / ".github/workflows/mutation.yml").read_text(encoding="utf-8")
    assert triggers(text)["pull_request"] == []
    job = job_in(parse(text), "mutants")
    assert job["name"] == "mutation mutants"
    assert "needs" not in job
    assert job["permissions"] == {"contents": "read"}
    assert job["timeout-minutes"] == 15
    steps = job["steps"]
    assert steps[0]["uses"].startswith("step-security/harden-runner@")
    assert steps[0]["with"] == {"egress-policy": "audit"}
    [checkout] = steps_using(job, "actions/checkout")
    # The merge commit of the pull request and main, its first parent.
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 2}
    look = step_in(job, LOOK_FOR_MUTATED_CHANGES)
    assert look["id"] == "changes"
    assert look["env"] == {"EVENT": "${{ github.event_name }}"}
    # After the look for the plan, which fails nothing.
    how = step_in(job, LOOK_FOR_HOW_THE_MUTANTS_RUN)
    assert steps.index(checkout) + 2 == steps.index(how) + 1 == steps.index(look)
    # Each step after it sets up or checks only on a change, and the PR coach still
    # explains a failure.
    after = steps[steps.index(look) + 1 :]
    assert after[-1] == explain_step("mutation mutants")
    assert len(after) == 6
    for step in after[:-1]:
        assert condition_of(step) == "steps.changes.outputs.check == 'true'", step
    # Only the pin of mutmut, without its dependencies such as pytest, for the Python
    # of the project.
    [python] = steps_using(job, "actions/setup-python")
    assert python["with"] == {"python-version-file": ".python-version"}
    [uv] = steps_using(job, "astral-sh/setup-uv")
    assert uv["with"]["cache-dependency-glob"].split() == [
        ".github/mutation-requirements.txt",
        "stacks/mutation/requirements.txt",
    ]
    install = step_in(job, "Install mutmut")["run"]
    assert (
        'uv pip install --system --require-hashes --no-deps -r "$mutation"' in install
    )
    generate = step_in(job, "Generate the mutants and parse each")["run"]
    assert 'python "$script" mutation mutants "${files[@]}"' in generate


def the_change(tmp_path: Path, before: Sequence[str], after: Sequence[str]) -> Path:
    """A pull request as a_change makes it, with the tool in .github/, as a checkout
    of a repository has it."""
    repository = a_change(tmp_path, before, after)
    (repository / ".github").mkdir(exist_ok=True)
    shutil.copy(ROOT / "blueprint.py", repository / ".github/blueprint.py")
    shutil.copytree(
        ROOT / "blueprint",
        repository / ".github/blueprint",
        ignore=shutil.ignore_patterns("__pycache__", "*.meta"),
        dirs_exist_ok=True,
    )
    return repository


CODE = [
    ".python-version",
    ".github/mutation-requirements.txt",
    "src/demo/__init__.py",
    "src/demo/core.py",
]


WITHOUT_THE_PIN = [name for name in CODE if name != ".github/mutation-requirements.txt"]


# The files of main and of the pull request, the event, and which files it checks:
# every file, the changed files of the code, or the reason why none.
UNCHANGED = "The pull request changes nothing that mutmut reads."


NO_MUTMUT = "The project has no mutation tests of mutmut."


MUTANTS_CHANGES: dict[str, tuple[list[str], list[str], str, str | list[str]]] = {
    "code": (CODE, [*CODE, "src/demo/new.py"], "pull_request", ["src/demo/new.py"]),
    "deletion": ([*CODE, "src/demo/old.py"], CODE, "pull_request", UNCHANGED),
    "tests": (CODE, [*CODE, "tests/test_core.py"], "pull_request", UNCHANGED),
    "documents": (
        CODE,
        [*CODE, "README.md", "docs/index.md"],
        "pull_request",
        UNCHANGED,
    ),
    "the pin": (WITHOUT_THE_PIN, CODE, "pull_request", "every"),
    "the pin of the blueprint": (
        CODE,
        [*CODE, "stacks/mutation/requirements.txt"],
        "pull_request",
        "every",
    ),
    "the Python": ([*CODE[1:], "x.txt"], CODE, "pull_request", "every"),
    "pyproject.toml": (CODE, [*CODE, "pyproject.toml"], "pull_request", "every"),
    "setup.cfg": (CODE, [*CODE, "setup.cfg"], "pull_request", "every"),
    "workflow": (
        CODE,
        [*CODE, ".github/workflows/mutation.yml"],
        "pull_request",
        "every",
    ),
    "the check": (
        CODE,
        [*CODE, ".github/blueprint/mutation.py"],
        "pull_request",
        "every",
    ),
    "the check of the blueprint": (
        CODE,
        [*CODE, "blueprint/mutation.py"],
        "pull_request",
        "every",
    ),
    "schedule": (CODE, CODE, "schedule", "every"),
    "by hand": (CODE, CODE, "workflow_dispatch", "every"),
    # A Nextcloud app has Infection, which counts a mutant that isn't PHP.
    "nextcloud-app": (
        ["appinfo/info.xml", "lib/A.php"],
        ["appinfo/info.xml", "lib/A.php", "lib/B.php"],
        "pull_request",
        NO_MUTMUT,
    ),
    "no pin": (
        [".python-version", "src/demo/core.py"],
        [".python-version", "src/demo/core.py", "src/demo/new.py"],
        "pull_request",
        NO_MUTMUT,
    ),
    "no pin every week": (
        [".python-version"],
        [".python-version"],
        "schedule",
        NO_MUTMUT,
    ),
}


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("change", MUTANTS_CHANGES)
def test_the_check_of_the_mutants_takes_what_a_pull_request_changes(
    tmp_path: Path, change: str
) -> None:
    before, after, event, expected = MUTANTS_CHANGES[change]
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "mutants",
        LOOK_FOR_MUTATED_CHANGES,
        env={"EVENT": event},
        stubs={"python3": PYTHON},
        workspace=the_change(tmp_path, before, after),
    )
    assert done.returncode == 0, done.stderr
    checks = not isinstance(expected, str) or expected == "every"
    assert done.outputs == {
        "check": str(checks).lower(),
        "every": str(expected == "every").lower(),
    }
    # The summary of the check says in one line why it checked nothing.
    assert done.summary == ("" if checks else f"{expected}\n")
    listed = (done.runner_temp / "files.txt").read_text(encoding="utf-8")
    assert listed.splitlines() == ([] if isinstance(expected, str) else expected)
    group = "::group::The changed files of the code that mutmut mutates\n"
    assert (group in done.stdout) == (not isinstance(expected, str))


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("project", WITH_MUTATION)
def test_every_kind_checks_the_mutants_of_the_code_that_it_changes(
    tmp_path: Path, projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    php = project == "nextcloud-app"
    before = ["appinfo/info.xml"] if php else CODE
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "mutants",
        LOOK_FOR_MUTATED_CHANGES,
        env={"EVENT": "pull_request"},
        stubs={"python3": PYTHON},
        root=root,
        workspace=the_change(tmp_path, before, [*before, "src/demo/new.py"]),
    )
    assert done.returncode == 0, done.stderr
    assert done.outputs == {"check": str(not php).lower(), "every": "false"}


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_check_of_the_mutants_fails_without_the_commit_below_the_merge(
    tmp_path: Path,
) -> None:
    # A checkout without main below the merge commit can't tell what changed: the step
    # fails rather than pass unchecked.
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "mutants",
        LOOK_FOR_MUTATED_CHANGES,
        env={"EVENT": "pull_request"},
        stubs={"python3": PYTHON},
        workspace=shallow(the_change(tmp_path, CODE, [*CODE, "src/demo/new.py"])),
    )
    assert done.returncode != 0
    assert done.outputs == {}


def shallow(repository: Path) -> Path:
    """The checkout without the commit below its HEAD, as one of depth 1."""
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        capture_output=True,
        check=True,
        encoding="utf-8",
    ).stdout
    (repository / ".git/shallow").write_text(head, encoding="utf-8", newline="\n")
    return repository


# The files of main and of the pull request, the event, and whether the plan runs the
# stats and a sample of the mutants.
PLAN_CHANGES: dict[str, tuple[list[str], list[str], str, bool]] = {
    "workflow": (CODE, [*CODE, ".github/workflows/mutation.yml"], "pull_request", True),
    "the pin": (WITHOUT_THE_PIN, CODE, "pull_request", True),
    "the pin of the blueprint": (
        CODE,
        [*CODE, "stacks/mutation/requirements.txt"],
        "pull_request",
        True,
    ),
    "code": (CODE, [*CODE, "src/demo/new.py"], "pull_request", False),
    "documents": (CODE, [*CODE, "README.md"], "pull_request", False),
    "schedule": (CODE, CODE, "schedule", True),
    "by hand": (CODE, CODE, "workflow_dispatch", True),
}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("change", PLAN_CHANGES)
def test_the_plan_runs_the_stats_for_a_change_of_how_the_mutants_run(
    tmp_path: Path, change: str
) -> None:
    before, after, event, plans = PLAN_CHANGES[change]
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "mutants",
        LOOK_FOR_HOW_THE_MUTANTS_RUN,
        env={"EVENT": event},
        workspace=a_change(tmp_path, before, after),
    )
    assert done.returncode == 0, done.stderr
    assert done.outputs == {"plan": str(plans).lower()}
    # Not "No mutation tool for this kind of project yet.": the plan doesn't run.
    reason = (
        "The pull request changes nothing of how the mutants run, so the stats and "
        "the sample of the mutants wait for the weekly run.\n"
    )
    assert done.summary == ("" if plans else reason)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_plan_runs_the_stats_without_the_commit_below_the_merge(
    tmp_path: Path,
) -> None:
    # It can't tell whether the pull request changes how the mutants run, and runs
    # them rather than skip them.
    done = workflow_steps.run_step(
        tmp_path,
        "mutation.yml",
        "mutants",
        LOOK_FOR_HOW_THE_MUTANTS_RUN,
        env={"EVENT": "pull_request"},
        workspace=shallow(a_change(tmp_path, CODE, [*CODE, "README.md"])),
    )
    assert done.returncode == 0, done.stderr
    assert done.outputs == {"plan": "true"}
    assert "::warning title=No commit below the merge::" in done.stdout


@pytest.mark.parametrize("kind", ["home-assistant", "github-action", "python-package"])
def test_a_test_can_stay_out_of_the_mutation_tests(
    projects: dict[str, Path], kind: str
) -> None:
    def marker(path: Path) -> list[str]:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
        markers: list[str] = config["tool"]["pytest"]["ini_options"]["markers"]
        return [line for line in markers if line.startswith("mutation_unsafe: ")]

    assert marker(ROOT / "pyproject.toml")
    assert marker(projects[kind] / "pyproject.toml") == marker(ROOT / "pyproject.toml")


DEPENDABOT_LACKS = "Say what the app lacks"


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_dependabot_alert_bot_asks_for_the_alerts_alone(
    projects: Mapping[str, Path], project: str
) -> None:
    # The token of a workflow can't read the Dependabot alerts: the settings app, or
    # the release app without it, closes them, with that permission alone.
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("release.yml", "dependabot", root)
    tokens = steps_using(job, "actions/create-github-app-token")

    assert [token["id"] for token in tokens] == ["settings-token", "release-token"]
    for token in tokens:
        assert app_permissions({"steps": [token]}) == {"vulnerability-alerts": "write"}
        # A refused token is the next step's to explain, not a failure of the step.
        assert token["continue-on-error"] is True
    assert job["if"] == "${{ !github.event.repository.fork }}"
    # The blueprint's owner, whose apps have the permission, fails the check.
    lacks = workflow_steps.step_in(job, DEPENDABOT_LACKS)
    assert lacks["env"]["STRICT"] == "true"
    # It names the app whose token GitHub refused, which the owner then opens.
    assert lacks["env"]["APP"] == (
        "${{ steps.settings-token.outcome == 'failure' && 'settings' || 'release' }}"
    )
    run = workflow_steps.step_in(job, "Close the alerts that osv-scanner.toml accepts")
    assert "advisories --dependabot >" in run["run"]
    assert "DRY_RUN" not in run["env"]


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_dependabot_alert_bot_runs_every_day_without_a_schedule_of_its_own(
    projects: Mapping[str, Path], project: str
) -> None:
    # GitHub opens an alert whenever an advisory is published, not when main changes:
    # in the OSV-Scanner workflow, which ran after a push and on Mondays, an alert of
    # an accepted version stayed open for up to a week (repo-blueprint#852). The job
    # runs in the Release workflow, after every push to main and on its daily
    # schedule, which is there anyway, so no workflow gains a scheduled run.
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    release = parse(flows["release.yml"])
    on = release["on"]

    assert "dependabot" in release["jobs"]
    assert on["push"] == {"branches": ["main"]}
    assert "workflow_dispatch" in on
    [daily] = on["schedule"]
    cron = Cron.parse(daily["cron"])
    assert cron
    week = [
        datetime.date(2026, 10, 12) + datetime.timedelta(days=day) for day in range(7)
    ]
    assert all(map(cron.runs_on, week))
    # No other workflow keeps a job of the alerts, and OSV-Scanner keeps its weekly
    # scan without the input of the job's dry run, which nothing reads any more.
    for name, text in flows.items():
        jobs = parse(text).get("jobs") or {}
        names = {job.get("name") for job in jobs.values()}
        assert "dependabot alerts" not in names or name == "release.yml", name
    osv = parse(flows["osv-scanner.yml"])
    assert "dependabot" not in osv["jobs"]
    assert osv["on"]["workflow_dispatch"] is None
    assert scheduled_runs_a_week(root)["osv-scanner.yml"] == 1


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_daily_run_warns_before_an_acceptance_ends(
    projects: Mapping[str, Path], project: str
) -> None:
    # The acceptance of the Pillow of Home Assistant would have ended quietly, and
    # every check with a lock file turned red the next day (repo-blueprint#851): the
    # job of the alerts warns two weeks before, with the token of the job, which may
    # write the issue that names the acceptances and nothing else.
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("release.yml", "dependabot", root)
    warn = workflow_steps.step_in(job, "Warn of the acceptances that end soon")

    assert job["permissions"] == {"contents": "read", "issues": "write"}
    assert "advisories --ending" in warn["run"]
    assert '"$GITHUB_STEP_SUMMARY"' in warn["run"]
    assert warn["env"] == {"GH_TOKEN": "${{ github.token }}"}
    # Also after the app couldn't close the alerts, which needs no app, but never
    # without the block of Harden-Runner.
    assert warn["if"] == (
        "always() && steps.blocks.outcome != 'failure' && "
        "steps.checkout.outcome == 'success'"
    )
    names = [step.get("name") for step in job["steps"]]
    assert names.index(warn["name"]) > names.index(
        "Close the alerts that osv-scanner.toml accepts"
    )
    script = root / ".github" / "blueprint" / "ending.py"
    assert project == "blueprint" or script.is_file()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("strict", "code", "level"), [("true", 1, "error"), ("false", 0, "notice")]
)
def test_the_dependabot_alert_bot_says_what_the_app_lacks(
    tmp_path: Path, strict: str, code: int, level: str
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "release.yml",
        "dependabot",
        DEPENDABOT_LACKS,
        env={"APP": "settings", "STRICT": strict},
    )

    assert done.returncode == code
    [said] = done.stdout.splitlines()
    assert said.startswith(f"::{level}::GitHub refused a token of the settings app")
    assert "Dependabot alerts (read and write)" in said
    assert done.summary.startswith(
        "### The settings app may not close the Dependabot alerts\n\n"
    )
    assert "set *Dependabot alerts* to *Read and write*" in done.summary
