"""Tests of the bots in the steps of the workflows: each step that deletes, starts,
merges, publishes or comments runs in bash, as GitHub runs it, with the fake gh of
tests/workflow_steps.py, which answers as the API does and writes down every call. A
census makes sure that every such step of every workflow runs in a test."""

from __future__ import annotations

import ast
import base64
import dataclasses
import hashlib
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from shell import BASH
from workflow_steps import (
    NO_ANSWERS,
    REFUSALS,
    ROOT,
    RUN_URL,
    SHA,
    Answer,
    StepResult,
    acting_steps,
    acts_of,
    condition_of,
    exact,
    job,
    job_in,
    parse,
    recording,
    run_step,
    shell_options,
    step,
    step_in,
    workflow,
)

from blueprint.auto_merge import BOTS, BY_GITHUB, STOP_UPDATING
from blueprint.github import NO_ANSWER

pytestmark = pytest.mark.skipif(
    BASH is None, reason="the steps run in bash, Git Bash on Windows"
)
# gh filters the answers of the API with its own jq, which the fake gh and some steps
# take from the machine; the runners of GitHub have it, Git for Windows doesn't.
WITH_JQ = pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq")
# The look of a bot for its open issue, whose number the filter of --jq prints.
OPEN_ISSUES = r"api --paginate repos/o/r/issues\?state=open&per_page=100 --jq .*"


# The harness itself.

DEMO = """\
name: Demo
on: push
env:
  LITERAL: as it is
jobs:
  demo:
    runs-on: ubuntu-24.04
    env:
      FROM_JOB: ${{ github.repository }}
      UNREAD: ${{ inputs.unread }}
    steps:
      - name: Variables
        env:
          GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
          GIVEN: ${{ inputs.given }}
          URL: ${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}
        run: |
          echo "literal=$LITERAL job=$FROM_JOB given=$GIVEN token=$GH_TOKEN url=$URL"
          env | grep '^UNREAD='
      - name: Calls
        env:
          API_VERSION_HEADER: "X-GitHub-Api-Version: 2022-11-28"
        run: |
          gh api --header "$API_VERSION_HEADER" /repos/o/r/thing --jq .name
          gh api --header "$API_VERSION_HEADER" /repos/o/r/thing --jq .name
          printf 'from stdin' | gh api --header "$API_VERSION_HEADER" graphql --input -
          printf 'a body' > body.md
          gh pr comment 1 --body-file body.md
          gh issue view 2 || echo "gh failed with $?"
          gh api repos/o/r/unversioned || echo "gh failed with $?"
          gh api --header "$API_VERSION_HEADER" repos/o/r/raw
          {
            echo "text<<END"
            printf 'two\\nlines\\n'
            echo END
            echo "one=1"
          } >> "$GITHUB_OUTPUT"
          echo "EXPORTED=yes" >> "$GITHUB_ENV"
          echo "### Done" >> "$GITHUB_STEP_SUMMARY"
      - name: Escape sequences
        env:
          API_VERSION_HEADER: "X-GitHub-Api-Version: 2022-11-28"
        run: |
          gh help api | grep -c -e --allow-escape-sequences || true
          gh api --header "$API_VERSION_HEADER" repos/o/r/log || echo "gh failed with $?"
          gh api --header "$API_VERSION_HEADER" --allow-escape-sequences repos/o/r/log || echo "gh failed with $?"
          gh api --header "$API_VERSION_HEADER" repos/o/r/log --jq . || echo "gh failed with $?"
      - name: Output
        run: |
          [[ ! -p /dev/stdout && ! -p /dev/stderr ]] || exit 1
          echo out
          echo err >&2
      - name: Default shell
        run: |
          false | true
          echo after
      - name: Bash shell
        shell: bash
        run: |
          false | true
          echo after
      - name: Workspace
        run: |
          cat brought.txt given.txt
          echo "$GITHUB_WORKSPACE"
      - name: Lines of jq
        run: |
          mapfile -t names < <(jq -r 'keys[]' <<<'{"a": 1, "b": 2}')
          printf '%q\\n' "${names[@]}"
"""


@pytest.fixture
def demo(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    (root / ".github/workflows").mkdir(parents=True)
    (root / ".github/workflows/demo.yml").write_text(DEMO, encoding="utf-8")
    return root


def test_a_step_gets_its_variables_as_the_runner_sets_them(
    tmp_path: Path, demo: Path
) -> None:
    done = run_step(
        tmp_path, "demo.yml", "demo", "Variables", env={"GIVEN": "yes"}, root=demo
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        f"literal=as it is job=o/r given=yes token=the-token url={RUN_URL}\nUNREAD=\n"
    )
    # A variable that the script reads and whose expression the test doesn't know
    # comes from the test.
    with pytest.raises(AssertionError, match="no value for GIVEN"):
        run_step(tmp_path, "demo.yml", "demo", "Variables", root=demo)


def test_the_fake_gh_answers_as_planned_and_writes_down_every_call(
    tmp_path: Path, demo: Path
) -> None:
    done = run_step(
        tmp_path,
        "demo.yml",
        "demo",
        "Calls",
        answers=[
            Answer(r"api /repos/o/r/thing --jq \.name", "first\n", once=True),
            exact("api /repos/o/r/thing --jq .name", "second\n"),
            exact("api graphql --input -"),
            exact("pr comment 1 --body-file body.md"),
            Answer("api repos/o/r/raw", json={"a": 1}),
        ],
        root=demo,
    )

    assert done.returncode == 0, done.stderr
    # Each answer once, then the next; the arguments as bash passed them, also one that
    # starts with /, which Git Bash would make a Windows path of, and without the
    # version of the API that a call of gh api asks for. A call without an answer
    # fails, and so does a call of gh api that asks for no version.
    assert (
        done.stdout == 'first\nsecond\ngh failed with 1\ngh failed with 1\n{"a": 1}\n'
    )
    assert "fake gh: no answer for: gh issue view 2" in done.stderr
    no_version = "fake gh: gh api asks for no version: gh api repos/o/r/unversioned"
    assert no_version in done.stderr
    assert done.commands == [
        "api /repos/o/r/thing --jq .name",
        "api /repos/o/r/thing --jq .name",
        "api graphql --input -",
        "pr comment 1 --body-file body.md",
        "issue view 2",
        "api repos/o/r/raw",
    ]
    assert done.read_by("api graphql", "--input") == ["from stdin"]
    assert done.read_by("pr comment", "--body-file") == ["a body"]
    assert done.called("api /repos") == done.commands[:2]
    assert done.outputs == {"text": "two\nlines", "one": "1"}
    assert done.exported == {"EXPORTED": "yes"}
    assert done.summary == "### Done\n"


@WITH_JQ
def test_the_fake_gh_filters_json_with_jq_as_gh_does(
    tmp_path: Path, demo: Path
) -> None:
    (demo / ".github/workflows/demo.yml").write_text(
        DEMO.replace(" repos/o/r/raw\n", " repos/o/r/raw --jq '.[] | .name, .id'\n"),
        encoding="utf-8",
    )
    done = run_step(
        tmp_path,
        "demo.yml",
        "demo",
        "Calls",
        answers=[
            Answer(
                r"api repos/o/r/raw --jq .*",
                json=[{"name": "a", "id": None}, {"name": "b", "id": {"x": [1, 2]}}],
            ),
            Answer(r".*"),
        ],
        root=demo,
    )

    assert done.returncode == 0, done.stderr
    # As gh prints what the filter makes, one result on each line: a string raw, null
    # as an empty line and anything else as compact JSON. The call that asks for no
    # version of the API fails before any answer.
    assert done.stdout == 'gh failed with 1\na\n\nb\n{"x":[1,2]}\n'


@pytest.mark.parametrize(
    ("gh", "guarded"),
    [("", True), ("2.97.0", True), ("2.96.0", False)],
    ids=["runner", "first-guarded", "older"],
)
def test_the_fake_gh_guards_against_escape_sequences_as_its_version_does(
    tmp_path: Path, demo: Path, gh: str, guarded: bool
) -> None:
    red = "\x1b[31mred\x1b[0m\n"
    done = run_step(
        tmp_path,
        "demo.yml",
        "demo",
        "Escape sequences",
        answers=[Answer(r"api .*repos/o/r/log.*", red)],
        env={"FAKE_GH_CLI": gh},
        root=demo,
    )

    assert done.returncode == 0, done.stderr
    # The gh of the runners, as every gh since v2.97.0, lists the option, refuses a raw
    # answer with escape sequences without it, and prints one with it or through a
    # filter; an older gh knows no such option and prints every answer as it is.
    if guarded:
        assert done.stdout == f"1\ngh failed with 1\n{red}{red}"
        assert (
            "the response contains terminal escape sequences;"
            " pass --allow-escape-sequences to output it anyway\n"
        ) in done.stderr
    else:
        assert done.stdout == f"0\n{red}gh failed with 1\n{red}"
        assert "unknown flag: --allow-escape-sequences\n" in done.stderr
    assert done.commands[0] == "help api"


def test_a_step_writes_its_output_into_files_where_no_pipe_can_break(
    tmp_path: Path, demo: Path
) -> None:
    # A write of bash into a pipe of the test once ended a step on Windows by SIGPIPE,
    # with code 141 and without a word of what came after (#868).
    done = run_step(tmp_path, "demo.yml", "demo", "Output", root=demo)

    assert (done.returncode, done.stdout, done.stderr) == (0, "out\n", "err\n")


def test_a_step_runs_with_the_options_of_its_shell(tmp_path: Path, demo: Path) -> None:
    # bash -e by default, so a pipe fails only by its last command; shell: bash adds
    # pipefail.
    default = run_step(tmp_path / "1", "demo.yml", "demo", "Default shell", root=demo)
    assert (default.returncode, default.stdout) == (0, "after\n")
    strict = run_step(tmp_path / "2", "demo.yml", "demo", "Bash shell", root=demo)
    assert (strict.returncode, strict.stdout) == (1, "")


def test_a_step_runs_in_the_checkout_that_the_test_made(
    tmp_path: Path, demo: Path
) -> None:
    # A repository of the test, such as one with the history of a pull request, as
    # the checkout of the job, with the files that the test gives it.
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "brought.txt").write_text("from the checkout\n", encoding="utf-8")

    done = run_step(
        tmp_path,
        "demo.yml",
        "demo",
        "Workspace",
        files={"given.txt": "from the test\n"},
        root=demo,
        workspace=checkout,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [
        "from the checkout",
        "from the test",
        checkout.as_posix(),
    ]
    assert done.workspace == checkout
    assert not (tmp_path / "workspace").exists()


@WITH_JQ
def test_a_step_reads_the_lines_of_jq_as_on_the_runners_of_github(
    tmp_path: Path, demo: Path
) -> None:
    # Each line without the CR that jq.exe of Windows writes before its LF, which
    # mapfile kept: the update leg of the Variants updated symfony/filesystem with a CR
    # at its end, a package that Composer doesn't know (#676).
    done = run_step(tmp_path, "demo.yml", "demo", "Lines of jq", root=demo)

    assert done.returncode == 0, done.stderr
    assert done.stdout == "a\nb\n"


# Text that a slice of the workflow takes for a job, a permission or a condition: the
# comment above a job and the script of a step.
SLICED = """\
on: push
permissions: {}
jobs:
  first:
    # Not a job of its own, nor its condition or its permissions:
    #   second:
    #     if: always()
    #     permissions:
    #       contents: write
    if: >-
      github.event_name == 'push' &&
      !cancelled()
    permissions:
      contents: read
    steps:
      - name: One
        id: one
        if: failure()
        run: |
          cat <<'EOF'
            if: always()
          second:
          EOF
  second:
    steps:
      - uses: actions/checkout@v6
"""


def test_a_job_its_permissions_and_conditions_come_from_the_parsed_workflow(
    demo: Path,
) -> None:
    parsed = parse(SLICED)

    # The same object for the same text, and the key on as YAML 1.1 reads it.
    assert parse(SLICED) is parsed
    assert parsed["on"] == "push"
    assert parsed["permissions"] == {}
    first = job_in(SLICED, "first")
    assert condition_of(first) == "github.event_name == 'push' && !cancelled()"
    assert first["permissions"] == {"contents": "read"}
    one = step_in(first, "One")
    assert step_in(first, "one") == one
    assert condition_of(one) == "failure()"
    second = job_in(parsed, "second")
    assert condition_of(second) == ""
    assert "permissions" not in second
    with pytest.raises(AssertionError, match="no job third, but"):
        job_in(parsed, "third")
    with pytest.raises(AssertionError, match="no step 'Two', but"):
        step_in(first, "Two")
    with pytest.raises(AssertionError, match=r"demo.yml/demo: the job has no step"):
        step("demo.yml", "demo", "Two", demo)


# A call of gh api as the steps write it, with the version of the API.
VERSIONED = 'gh api --header "$API_VERSION_HEADER"'


@pytest.mark.parametrize(
    ("script", "acts"),
    [
        ('gh pr merge "$number" --auto --squash', ["merges"]),
        ('gh issue close "$n" \\\n  --comment "Fixed."', ["closes", "comments"]),
        ('gh api --method DELETE "repos/$GH_REPO/git/refs/heads/$b"', ["deletes"]),
        ('gh workflow run blueprint-update.yml --repo "$repo"', ["dispatches"]),
        ('gh api "repos/$GH_REPO/issues" -f title="$title"', ["writes"]),
        ("gh api graphql --input - --jq .data", ["writes"]),
        ("git push origin refs/tags/v1", ["pushes"]),
        # The other ways to write the same commands.
        ("gh api --method=DELETE repos/o/r/git/refs/heads/x", ["deletes"]),
        ("gh api -X put repos/o/r/topics -f names[]=a", ["writes"]),
        ("gh api -XPATCH repos/o/r", ["writes"]),
        ("gh api --method=post repos/o/r/labels", ["writes"]),
        ("git -C repo push origin HEAD", ["pushes"]),
        ("git -c user.name=bot push origin :old", ["deletes", "pushes"]),
        ('gh issue reopen "$n"', ["opens"]),
        ('gh pr reopen "$n"', ["opens"]),
        ('gh issue delete "$n" --yes', ["deletes"]),
        ('gh issue lock "$n"', ["edits"]),
        ('gh pr unlock "$n"', ["edits"]),
        ('gh issue transfer "$n" o/other', ["edits"]),
        ("gh secret set TOKEN < token", ["edits"]),
        ("gh variable delete NAME", ["deletes"]),
        ('gh run cancel "$run"', ["cancels"]),
        ("gh workflow disable mutation.yml", ["edits"]),
        ("gh repo edit --enable-wiki=false", ["edits"]),
        # Reading only, or a comment.
        ('# gh api "repos/$GH_REPO/issues" -f title=x', []),
        ("gh api --method=GET search/issues -f q=x", []),
        ("gh api graphql -f query='query { viewer { login } }'", []),
        # With the version of the API, as the steps call it.
        (f"{VERSIONED} graphql -f query='query {{ viewer {{ login }} }}'", []),
        (f"{VERSIONED} graphql -F owner=o -f query='query {{ x }}'", []),
        (f'{VERSIONED} graphql --input "$RUNNER_TEMP/commit.json"', ["writes"]),
        (f'{VERSIONED} "repos/$GH_REPO/issues" -f title="$title"', ["writes"]),
        ('gh api -X GET search/issues -f q="$query"', []),
        ('gh pr list --json number\n# gh pr merge "$number"', []),
    ],
)
def test_the_census_finds_what_a_step_changes(script: str, acts: list[str]) -> None:
    assert acts_of(script) == acts


# The steps that change something on GitHub, each with the file of its tests, which
# runs the step. A new step that deletes, starts, merges, publishes or comments needs a
# test that runs it, here with run_step() or in the tests of its bot.
TESTED = {
    (
        "publish-store.yml",
        "status",
        "Check the set-up of the environment",
    ): "test_template/test_apps.py",
    (
        "publish-store.yml",
        "store",
        "Submit the release for review",
    ): "test_template/test_apps.py",
    (
        "after-checks.yml",
        "rerun",
        "Run the failed jobs once more",
    ): "test_template/test_reruns.py",
    ("after-checks.yml", "branches", "Start the branch bot"): "test_workflow_steps.py",
    (
        "after-checks.yml",
        "renovate-fix",
        "Start the fix of the Renovate update",
    ): "test_renovate_fix.py",
    (
        "after-checks.yml",
        "findings-failed",
        "Say on the pull request that its accepted alerts stay",
    ): "test_workflow_steps.py",
    **{
        (name, "tell", "Start the bot-health bot"): "test_workflow_steps.py"
        for name in ("verify-release.yml", "rollout.yml", "publish-store.yml")
    },
    **{
        (name, "bot-health", "Start the bot-health bot"): "test_workflow_steps.py"
        for name in (
            "area-labels.yml",
            "commands.yml",
            "dependabot-automerge.yml",
            "diagrams.yml",
            "newest-node.yml",
            "newest-php.yml",
            "newest-python.yml",
            "next-runner.yml",
            "welcome.yml",
        )
    },
    (
        "issue-assistant.yml",
        "failure",
        "Start the workflow for failed runs",
    ): "test_workflow_steps.py",
    (
        "after-checks.yml",
        "stopped",
        "Run the jobs again that failed outside the code",
    ): "test_template/test_reruns.py",
    (
        "after-checks.yml",
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
    ): "test_template/test_report.py",
    (
        "after-checks.yml",
        "release",
        "Run the failed jobs of the release once more",
    ): "test_workflow_steps.py",
    (
        "after-checks.yml",
        "cancelled",
        "Run the checks of the head of a pull request or of main again",
    ): "test_template/test_bots.py",
    (
        "after-checks.yml",
        "fixes",
        "Say on the pull request that the fix bot failed",
    ): "test_fixes.py",
    (
        "after-checks.yml",
        "own-branch",
        "Say on the pull request that the fix bot failed",
    ): "test_fixes.py",
    (
        "after-checks.yml",
        "fixes",
        "Keep the issue of the fix bot of main current",
    ): "test_fixes.py",
    (
        "after-checks.yml",
        "diagrams",
        "Commit the diagrams onto the branch of the pull request",
    ): "test_diagrams.py",
    (
        "after-checks.yml",
        "diagrams",
        "Say on the pull request that the bot failed",
    ): "test_diagrams.py",
    (
        "after-checks.yml",
        "diagrams",
        "Say on the pull request that the bot has no private key",
    ): "test_diagrams.py",
    (
        "build-release.yml",
        "assets",
        "Attach the assets and their signed provenance to the draft",
    ): "test_workflow_steps.py",
    (
        "build-release.yml",
        "assets",
        "Write the notes, the section of the changelog with every pull request",
    ): "test_workflow_steps.py",
    (
        "cleanup.yml",
        "cleanup",
        "Delete the branches that main holds",
    ): "test_workflow_steps.py",
    (
        "cleanup.yml",
        "cleanup",
        "Delete the caches of closed pull requests",
    ): "test_workflow_steps.py",
    (
        "commands.yml",
        "fix",
        "Answer the command on the pull request",
    ): "test_fixes.py",
    (
        "dependabot-automerge.yml",
        "auto-merge",
        "Enable automatic squash merge",
    ): "test_workflow_steps.py",
    (
        "diagrams.yml",
        "pull-request",
        "Open, update or close the pull request of the diagrams",
    ): "test_diagrams.py",
    (
        "diagrams.yml",
        "report",
        "Keep the issue of the diagram bot current",
    ): "test_diagrams.py",
    (
        "docs-pictures.yml",
        "pull-request",
        "Open, update or close the pull request of the pictures",
    ): "test_workflow_steps.py",
    (
        "links.yml",
        "issue",
        "Keep the issue of broken links current",
    ): "test_workflow_steps.py",
    (
        "newest-node.yml",
        "report",
        "Keep the issue of the newest Node current",
    ): "test_template/test_runs.py",
    (
        "newest-php.yml",
        "report",
        "Keep the issue of the newest and the oldest PHP current",
    ): "test_template/test_runs.py",
    (
        "newest-python.yml",
        "report",
        "Keep the issue of the newest Python current",
    ): "test_template/test_runs.py",
    (
        "next-runner.yml",
        "report",
        "Keep the issue of the next runner current",
    ): "test_template/test_settings.py",
    (
        "pull-request-title.yml",
        "title",
        "Set the labels of the title",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "release-please",
        "Have the release pull request rebuilt on the current main",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "release-please",
        "Decide whether the release merges itself",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "release-please",
        "Merge a release of dependency updates once its checks pass",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "release-please",
        "Publish a beta of the next release",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "publish",
        "Make the complete release public",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "github-action",
        "Point the major tag at the release, as users of v1 and the like expect",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "publish",
        "Hand the public release over to its verification",
    ): "test_workflow_steps.py",
    (
        "release.yml",
        "hand-over",
        "Start the verification of the release",
    ): "test_workflow_steps.py",
    (
        "verify-release.yml",
        "followers",
        "Start what brings the release on",
    ): "test_workflow_steps.py",
    (
        "verify-release.yml",
        "followers",
        "Start the bots that follow a release",
    ): "test_workflow_steps.py",
    (
        "rollout.yml",
        "rollout",
        "Start the blueprint bot of the repository",
    ): "test_rollout.py",
    (
        "screenshot-bot.yml",
        "plan",
        "Start the run that renders the pictures",
    ): "test_workflow_steps.py",
    (
        "screenshot-bot.yml",
        "pull-request",
        "Open, update or close the pull request of the screenshots",
    ): "test_workflow_steps.py",
    (
        "sync-issue-assistant.yml",
        "pull-request",
        "Open, update or close the pull request of the release",
    ): "test_sync_issue_assistant.py",
    (
        "update-branches.yml",
        "start",
        "Start the branch bot",
    ): "test_workflow_steps.py",
    (
        "upstream.yml",
        "nextcloud",
        "Raise max-version to the newest major version of Nextcloud",
    ): "test_upstream.py",
    (
        "weekly-report.yml",
        "report",
        "Post it in the discussions",
    ): "test_workflow_steps.py",
    (
        "welcome.yml",
        "welcome",
        "Welcome the first pull request",
    ): "test_workflow_steps.py",
}


def names_in(module: Path) -> set[str]:
    """The strings of a file of tests, other than those of TESTED."""
    tree = ast.parse(module.read_text(encoding="utf-8"))
    skipped = {
        id(node)
        for assignment in ast.walk(tree)
        if isinstance(assignment, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "TESTED"
            for target in assignment.targets
        )
        for node in ast.walk(assignment)
    }
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    }


def test_every_step_that_changes_something_on_github_runs_in_a_test() -> None:
    found = acting_steps()
    # Each with a test, and no test listed for a step that is gone or changes nothing.
    assert sorted(set(found) - set(TESTED)) == [], "a step without a test that runs it"
    assert sorted(set(TESTED) - set(found)) == [], "a step that changes nothing"
    for (name, job_id, step_name), module in TESTED.items():
        # The tests run it by its name, or by the start of it.
        strings = names_in(ROOT / "tests" / module)
        assert any(
            text == step_name or (len(text) >= 20 and step_name.startswith(text))
            for text in strings
        ), f"{module} runs no step {step_name!r} of {name}/{job_id}"


# The dismissal of the accepted alerts of a pull request in After the checks, when both
# of its tries failed (decision 1043).

STAYS = "Say on the pull request that its accepted alerts stay"
STAYS_COMMENTS = r"pr view 42 --json comments --jq \.comments\[\]\.body"
STAYS_MARKER = f"<!-- the accepted alerts stay on {SHA} -->"


def say_that_the_alerts_stay(tmp_path: Path, *answers: Answer) -> StepResult:
    return run_step(
        tmp_path,
        "after-checks.yml",
        "findings-failed",
        STAYS,
        answers=answers,
        env={
            "PULL": "42",
            "SHA": SHA,
            "NAME": "CodeQL",
            "URL": "https://run/9",
        },
        stubs={"sleep": recording("sleep")},
    )


def test_the_pull_request_learns_that_its_accepted_alerts_stay(tmp_path: Path) -> None:
    done = say_that_the_alerts_stay(
        tmp_path,
        Answer(STAYS_COMMENTS, "Another comment.\n"),
        Answer(r"pr comment 42 --body .*"),
    )

    assert done.returncode == 0, done.stderr
    [comment] = done.called(r"pr comment 42 --body ")
    # It names the scan and the run, what blocks the merge and what helps, and ends
    # with the mark of the commit.
    assert "after the scan *CodeQL*, not in a second try either (https://run/9)" in (
        comment
    )
    assert "`.github/findings.toml`" in comment
    assert "*Re-run failed jobs*, or a person resolves them." in comment
    assert comment.endswith(STAYS_MARKER)
    assert (
        done.summary
        == f"The accepted alerts of {SHA} stay; the pull request says so.\n"
    )


def test_the_pull_request_learns_it_once_for_each_commit(tmp_path: Path) -> None:
    # Each of the three scans of a commit may end so; the first says it.
    done = say_that_the_alerts_stay(
        tmp_path,
        Answer(STAYS_COMMENTS, f"They stay.{STAYS_MARKER}\n"),
        Answer(r"pr comment .*"),
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("pr comment")
    assert done.summary == (
        f"The pull request says already that the accepted alerts of {SHA} stay.\n"
    )


def test_the_pull_request_learns_it_for_a_new_commit(tmp_path: Path) -> None:
    older = STAYS_MARKER.replace(SHA, "b" * 40)
    done = say_that_the_alerts_stay(
        tmp_path,
        Answer(STAYS_COMMENTS, f"They stay.{older}\n"),
        Answer(r"pr comment .*"),
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called("pr comment 42 ")) == 1


def test_the_comment_on_the_alerts_that_stay_sits_out_an_outage(
    tmp_path: Path,
) -> None:
    # GitHub keeps failing, as on 9 November 2026: a notice, no comment, and the run
    # mails no one for it (decision 0136).
    done = say_that_the_alerts_stay(
        tmp_path,
        Answer(STAYS_COMMENTS, err="HTTP 503: Service Unavailable\n", code=1),
        Answer(r"pr comment .*"),
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(STAYS_COMMENTS)) == 4
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith("::notice title=GitHub is unavailable::")
    assert not done.called("pr comment")


def test_a_refused_comment_on_the_alerts_that_stay_fails_the_job(
    tmp_path: Path,
) -> None:
    done = say_that_the_alerts_stay(
        tmp_path,
        Answer(STAYS_COMMENTS, ""),
        Answer(r"pr comment .*", err="HTTP 403: Forbidden\n", code=1),
    )

    assert done.returncode != 0
    assert len(done.called("pr comment")) == 1


# The clean-up bot.


def branches(*names: str) -> str:
    return "".join(f"{name}\n" for name in names)


def days_ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_clean_up_bot_runs_every_week_with_the_rights_it_needs() -> None:
    cleanup = workflow("cleanup.yml")
    assert set(cleanup["on"]) == {"schedule", "workflow_dispatch"}
    assert cleanup["permissions"] == {}
    settings = job("cleanup.yml", "cleanup")
    assert settings["if"] == "${{ !github.event.repository.fork }}"
    assert settings["permissions"] == {
        "actions": "write",
        "contents": "write",
        "pull-requests": "read",
    }


def listing(*names: str) -> str:
    """The branches as the clean-up bot lists them: each name as it is, a tab and the
    name for the path of a request, encoded as jq's @uri does, but with its slashes."""
    return "".join(f"{name}\t{quote(name, safe='/')}\n" for name in names)


def run_the_branch_clean_up(
    tmp_path: Path, listed: str, used: str, *more: Answer
) -> StepResult:
    done = run_step(
        tmp_path,
        "cleanup.yml",
        "cleanup",
        "Delete the branches that main holds",
        # The answers of the test first, then the lists.
        answers=[
            *more,
            Answer(
                r"pr list --state open --limit 500 --json headRefName,baseRefName"
                r" --jq .*",
                used,
            ),
            Answer(r"api repos/o/r/branches --paginate --jq .*", listed),
            Answer(r"api --method DELETE repos/o/r/git/refs/heads/\S+ --silent"),
        ],
        env={"DEFAULT": "main"},
    )
    assert done.returncode == 0, done.stderr
    return done


COUNTED = "[.ahead_by, .behind_by] | @tsv"
FIRST_OF_MAIN = ".commits[0].commit.committer.date"


def counted(branch: str, ahead: int, behind: int) -> Answer:
    """How many commits a branch has that main doesn't, and main that it doesn't."""
    return exact(
        f"api repos/o/r/compare/main...{branch} --jq {COUNTED}", f"{ahead}\t{behind}\n"
    )


def moved_past(branch: str, date: str) -> Answer:
    """The date of the first commit that main has and the branch doesn't."""
    return exact(f"api repos/o/r/compare/{branch}...main --jq {FIRST_OF_MAIN}", date)


def last_commit(branch: str, date: str) -> Answer:
    """The date of the last commit of a branch, named as in the path of a request."""
    return exact(f"api repos/o/r/commits/{branch} --jq .commit.committer.date", date)


def test_the_clean_up_bot_deletes_only_the_branches_that_main_holds(
    tmp_path: Path,
) -> None:
    done = run_the_branch_clean_up(
        tmp_path,
        listing(
            "main",
            "gh-pages",
            "release-please--branches--main",
            "renovate/ruff-0.x",
            "dependabot/pip/ruff-1",
            "feat/in-review",
            "fix/merged",
            "fix/issue#12",
            "feat/fresh",
            "feat/at-main",
            "feat/old",
            "feat/new",
        ),
        branches("feat/in-review", "other"),
        counted("fix/merged", 0, 3),
        counted("fix/issue%2312", 0, 1),
        counted("feat/fresh", 0, 1),
        counted("feat/at-main", 0, 0),
        counted("feat/old", 2, 5),
        counted("feat/new", 1, 0),
        moved_past("fix/merged", days_ago(2) + "\n"),
        moved_past("fix/issue%2312", days_ago(2) + "\n"),
        moved_past("feat/fresh", days_ago(0) + "\n"),
        last_commit("feat/old", "2026-01-02T03:04:05Z\n"),
        last_commit("feat/new", days_ago(2) + "\n"),
    )

    # Only a branch that main holds completely, and that main moved past a day ago,
    # goes: one made from main stays while it sits on main's last commit, however
    # old that is, and for a day after main moved on. The bot doesn't even look at
    # main, the website, the branches of the bots and those of open pull requests,
    # and it names a branch with a # encoded, so that the # is no fragment of the path.
    assert done.called("api --method DELETE") == [
        "api --method DELETE repos/o/r/git/refs/heads/fix/merged --silent",
        "api --method DELETE repos/o/r/git/refs/heads/fix/issue%2312 --silent",
    ]
    assert done.called("api repos/o/r/(compare|commits)/") == [
        f"api repos/o/r/compare/main...fix/merged --jq {COUNTED}",
        f"api repos/o/r/compare/fix/merged...main --jq {FIRST_OF_MAIN}",
        f"api repos/o/r/compare/main...fix/issue%2312 --jq {COUNTED}",
        f"api repos/o/r/compare/fix/issue%2312...main --jq {FIRST_OF_MAIN}",
        f"api repos/o/r/compare/main...feat/fresh --jq {COUNTED}",
        f"api repos/o/r/compare/feat/fresh...main --jq {FIRST_OF_MAIN}",
        f"api repos/o/r/compare/main...feat/at-main --jq {COUNTED}",
        f"api repos/o/r/compare/main...feat/old --jq {COUNTED}",
        "api repos/o/r/commits/feat/old --jq .commit.committer.date",
        f"api repos/o/r/compare/main...feat/new --jq {COUNTED}",
        "api repos/o/r/commits/feat/new --jq .commit.committer.date",
    ]
    # A branch with commits of its own stays; once it is a month old, the bot lists it
    # for its owner, by its name as it is.
    assert done.summary == (
        "### Branches\n"
        "- deleted `fix/merged`, which main holds\n"
        "- deleted `fix/issue#12`, which main holds\n"
        "- kept `feat/old, 2 commit(s) that main doesn't have, last on 2026-01-02`:"
        " without a pull request for a month\n"
    )
    assert "::warning::" not in done.stdout


def test_the_clean_up_bot_says_when_there_is_nothing_to_clean_up(
    tmp_path: Path,
) -> None:
    done = run_the_branch_clean_up(tmp_path, listing("main", "renovate/x"), "")

    assert done.commands == [
        "pr list --state open --limit 500 --json headRefName,baseRefName"
        " --jq .[] | .headRefName, .baseRefName",
        "api repos/o/r/branches --paginate --jq .[] | select(.protected | not)"
        ' | [.name, (.name | @uri | gsub("%2F"; "/"))] | @tsv',
    ]
    assert done.summary == "### Branches\nNothing to clean up.\n"


def test_the_clean_up_bot_asks_for_no_branch_where_every_one_is_protected(
    tmp_path: Path,
) -> None:
    # The empty list is one empty line for the loop, and no branch without a name.
    done = run_the_branch_clean_up(tmp_path, "", branches("feat/of-a-fork"))

    assert len(done.commands) == 2
    assert done.summary == "### Branches\nNothing to clean up.\n"


@WITH_JQ
def test_the_clean_up_bot_keeps_the_branch_that_a_pull_request_merges_into(
    tmp_path: Path,
) -> None:
    # A branch of an older version, or the base of a stack, has no commit of its own at
    # first; GitHub closes the pull requests whose base is gone.
    done = run_the_branch_clean_up(
        tmp_path,
        listing("1.x", "fix/a-backport"),
        "",
        Answer(
            r"pr list --state open --limit 500 .*",
            json=[{"headRefName": "fix/a-backport", "baseRefName": "1.x"}],
        ),
    )

    assert done.called("api --method DELETE|api repos/o/r/compare/") == []
    assert done.summary == "### Branches\nNothing to clean up.\n"


@pytest.mark.parametrize(
    ("step_name", "listed", "refused"),
    [
        (
            "Delete the branches that main holds",
            r"pr list .*",
            r"api repos/o/r/branches .*",
        ),
        ("Delete the caches of closed pull requests", r"pr list .*", r"cache list .*"),
    ],
    ids=["branches", "caches"],
)
def test_the_clean_up_bot_fails_when_github_refuses_its_list(
    tmp_path: Path, step_name: str, listed: str, refused: str
) -> None:
    # It would otherwise say every week that there is nothing to clean up.
    done = run_step(
        tmp_path,
        "cleanup.yml",
        "cleanup",
        step_name,
        answers=[
            Answer(listed),
            Answer(refused, err="gh: Bad Gateway (HTTP 502)", code=1),
        ],
        env={"DEFAULT": "main"},
    )

    assert done.returncode == 1
    assert done.summary == ""


def test_a_cache_that_is_gone_already_keeps_no_other_one(tmp_path: Path) -> None:
    done = run_step(
        tmp_path,
        "cleanup.yml",
        "cleanup",
        "Delete the caches of closed pull requests",
        answers=[
            Answer(r"pr list .*", "7\n"),
            Answer(r"cache list .*", "1 refs/pull/5/merge\n2 refs/pull/6/merge\n"),
            Answer(r"cache delete 1", err="HTTP 404: Not Found", code=1),
            Answer(r"cache delete 2"),
        ],
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout == (
        "::warning::GitHub didn't delete the cache 1 of #5, which may be gone already;"
        " the clean-up looks again next week.\n"
    )
    assert done.summary == "### Caches\nDeleted 1 cache(s) of closed pull requests.\n"


def test_a_branch_that_github_refuses_is_a_warning_and_the_bot_goes_on(
    tmp_path: Path,
) -> None:
    done = run_the_branch_clean_up(
        tmp_path,
        listing("fix/compare", "fix/moved", "fix/date", "fix/delete", "fix/merged"),
        "",
        Answer(
            r"api repos/o/r/compare/main\.\.\.fix/compare .*",
            err="gh: Bad Gateway (HTTP 502)",
            code=1,
        ),
        counted("fix/date", 1, 0),
        Answer(r"api repos/o/r/compare/main\.\.\..*", "0\t1\n"),
        Answer(
            r"api repos/o/r/compare/fix/moved\.\.\.main .*",
            err="gh: Not Found (HTTP 404)",
            code=1,
        ),
        Answer(r"api repos/o/r/compare/.*\.\.\.main .*", days_ago(2) + "\n"),
        Answer(
            r"api repos/o/r/commits/fix/date .*", err="gh: Not Found (HTTP 404)", code=1
        ),
        Answer(
            r"api --method DELETE repos/o/r/git/refs/heads/fix/delete --silent",
            err="gh: Reference does not exist (HTTP 422)",
            code=1,
        ),
    )

    # No branch whose state the bot doesn't know goes, the one after them does, and
    # the run stays green with a warning for each that it looks at again next week.
    assert done.called("api --method DELETE") == [
        "api --method DELETE repos/o/r/git/refs/heads/fix/delete --silent",
        "api --method DELETE repos/o/r/git/refs/heads/fix/merged --silent",
    ]
    assert done.stdout.splitlines() == [
        f"::warning::GitHub refused a request for the branch {name};"
        " the clean-up looks at it again next week."
        for name in ("fix/compare", "fix/moved", "fix/date", "fix/delete")
    ]
    assert done.summary == (
        "### Branches\n"
        "- deleted `fix/merged`, which main holds\n"
        "- left `fix/compare` for next week: GitHub refused a request for it\n"
        "- left `fix/moved` for next week: GitHub refused a request for it\n"
        "- left `fix/date` for next week: GitHub refused a request for it\n"
        "- left `fix/delete` for next week: GitHub refused a request for it\n"
    )


def test_a_warning_keeps_the_percent_of_a_branch(tmp_path: Path) -> None:
    done = run_the_branch_clean_up(
        tmp_path,
        listing("fix/100%0Adone"),
        "",
        Answer(r"api repos/o/r/compare/.*", code=1),
    )

    # The runner reads %0A of a workflow command as a new line; %25 is the percent.
    assert done.stdout == (
        "::warning::GitHub refused a request for the branch fix/100%250Adone;"
        " the clean-up looks at it again next week.\n"
    )
    assert done.summary == (
        "### Branches\n"
        "- left `fix/100%0Adone` for next week: GitHub refused a request for it\n"
    )


@WITH_JQ
def test_the_clean_up_bot_never_looks_at_a_protected_branch_and_encodes_a_name(
    tmp_path: Path,
) -> None:
    done = run_the_branch_clean_up(
        tmp_path,
        "",
        "",
        Answer(
            r"api repos/o/r/branches --paginate --jq .*",
            json=[
                {"name": "main", "protected": True},
                {"name": "stable", "protected": True},
                {"name": "fix/merged", "protected": False},
                {"name": "fix/issue#12 100%", "protected": False},
            ],
        ),
        Answer(r"api repos/o/r/compare/main\.\.\..*", "0\t1\n"),
        Answer(r"api repos/o/r/compare/.*\.\.\.main .*", days_ago(2) + "\n"),
    )

    # jq of gh encodes the name for the paths, and the summary keeps it as it is.
    assert done.called("api repos/o/r/compare/|api --method DELETE") == [
        f"api repos/o/r/compare/main...fix/merged --jq {COUNTED}",
        f"api repos/o/r/compare/fix/merged...main --jq {FIRST_OF_MAIN}",
        "api --method DELETE repos/o/r/git/refs/heads/fix/merged --silent",
        f"api repos/o/r/compare/main...fix/issue%2312%20100%25 --jq {COUNTED}",
        f"api repos/o/r/compare/fix/issue%2312%20100%25...main --jq {FIRST_OF_MAIN}",
        "api --method DELETE repos/o/r/git/refs/heads/fix/issue%2312%20100%25 --silent",
    ]
    assert "- deleted `fix/issue#12 100%`, which main holds\n" in done.summary


def test_the_clean_up_bot_deletes_the_caches_of_closed_pull_requests_only(
    tmp_path: Path,
) -> None:
    done = run_step(
        tmp_path,
        "cleanup.yml",
        "cleanup",
        "Delete the caches of closed pull requests",
        answers=[
            Answer(
                r"pr list --state open --limit 500 --json number --jq .*", "112\n7\n"
            ),
            Answer(
                r"cache list --limit 1000 --json id,ref --jq .*",
                "1 refs/pull/112/merge\n2 refs/pull/11/merge\n3 refs/heads/main\n"
                "4 refs/pull/12/merge\n5 refs/pull/1/head\n",
            ),
            Answer(r"cache delete \d+"),
        ],
    )

    assert done.returncode == 0, done.stderr
    # Those of the merge commits of closed pull requests; #12 is not #112, and the
    # caches of main and of a head stay.
    assert done.called("cache delete") == ["cache delete 2", "cache delete 4"]
    assert done.summary == "### Caches\nDeleted 2 cache(s) of closed pull requests.\n"


# The start of the branch bot after a check that failed for good.

START_THE_BRANCH_BOT = (
    "workflow run update-branches.yml --field after=77 --field attempt=2"
)


def start_the_branch_bot(
    tmp_path: Path,
    *answers: Answer,
    conclusion: str = "failure",
    reviews: str = "",
) -> StepResult:
    return run_step(
        tmp_path,
        "after-checks.yml",
        "branches",
        "Start the branch bot",
        answers=answers,
        env={
            "RUN": "77",
            "ATTEMPT": "2",
            "NAME": "CI (python)",
            "CONCLUSION": conclusion,
            "REVIEWS": reviews,
            "NUMBER": "12",
            "SHA": SHA,
        },
        stubs={"sleep": recording("sleep")},
    )


# How the job asks GitHub for the pull request of a check that passed.
# The fake gh drops the header of the version of the API.
THE_PULL_REQUEST = r"api repos/o/r/pulls/12 --jq .*"


def test_a_check_that_passed_starts_the_branch_bot_where_main_wants_reviews(
    tmp_path: Path,
) -> None:
    # Where REVIEWS_OF_MAIN is on, the job runs for a passed check of a pull request
    # that a bot pushed to; the bot merges what passed, so it names no run.
    done = start_the_branch_bot(
        tmp_path,
        exact("workflow run update-branches.yml"),
        conclusion="success",
        reviews="on",
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == ["workflow run update-branches.yml"]
    assert done.summary == (
        "CI (python) passed, so the branch bot merges a pull request of the bots past "
        "the review that main wants, once all of its checks passed.\n"
    )


def test_a_branch_bot_that_github_refuses_to_start_after_a_check_that_passed_says_so(
    tmp_path: Path,
) -> None:
    done = start_the_branch_bot(
        tmp_path,
        Answer(re.escape("workflow run update-branches.yml"), err="HTTP 403", code=1),
        conclusion="success",
        reviews="on",
    )

    assert done.returncode == 1
    assert "branches after CI (python) passed; its next run" in done.stdout


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_the_start_of_the_branch_bot_sits_out_an_outage(
    tmp_path: Path, conclusion: str
) -> None:
    # The next run of the branch bot catches up, so nothing is left for a person, and
    # the run mails no one (decision 0136).
    done = start_the_branch_bot(
        tmp_path,
        Answer(r"workflow run update-branches\.yml.*", err="HTTP 502", code=1),
        conclusion=conclusion,
        reviews="on",
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith("::notice title=GitHub is unavailable::")
    assert "so the branch bot didn't start; its next run catches up." in done.stdout
    assert "::error" not in done.stdout
    assert done.summary == ""


def test_a_check_that_passed_for_what_renovate_merges_itself_starts_the_branch_bot(
    tmp_path: Path,
) -> None:
    # A pull request of Renovate whose rule turns GitHub's auto-merge off: the branch
    # bot merges it once every check of its head passed.
    done = start_the_branch_bot(
        tmp_path,
        Answer(THE_PULL_REQUEST, "12\n"),
        exact("workflow run update-branches.yml"),
        conclusion="success",
    )

    assert done.returncode == 0, done.stderr
    assert done.called("workflow run") == ["workflow run update-branches.yml"]
    assert done.summary == (
        "CI (python) passed for #12, which Renovate merges itself, so the branch bot "
        "merges it once every check of its head passed.\n"
    )


def test_a_check_that_passed_for_renovate_with_auto_merge_starts_nothing(
    tmp_path: Path,
) -> None:
    # GitHub's auto-merge merges it once its required checks passed.
    done = start_the_branch_bot(
        tmp_path, Answer(THE_PULL_REQUEST, ""), conclusion="success"
    )

    assert done.returncode == 0, done.stderr
    assert done.called("workflow run") == []
    assert done.summary == (
        "CI (python) passed for #12, which GitHub's auto-merge merges or which has the "
        "label stop-updating, so the branch "
        "bot has nothing to do.\n"
    )


def test_a_check_that_passed_sits_out_an_outage_of_github(tmp_path: Path) -> None:
    done = start_the_branch_bot(
        tmp_path,
        Answer(THE_PULL_REQUEST, err="HTTP 502: Bad Gateway", code=1),
        conclusion="success",
    )

    assert done.returncode == 0, done.stderr
    assert done.called("workflow run") == []
    assert "::notice title=GitHub is unavailable::" in done.stdout
    assert "so the branch bot didn't start; its next run catches up." in done.stdout


# The end of the description of a pull request of Renovate, about its configuration.
RENOVATE_SAYS = (
    "\n\n---\n\n### Configuration\n\n🚦 **Automerge**: {}\n\n♻ **Rebasing**: Never.\n"
)


@WITH_JQ
@pytest.mark.parametrize(
    ("change", "starts"),
    [
        ("nothing", True),
        ("auto-merge", False),
        ("closed", False),
        ("another head", False),
        ("disabled", False),
        ("only the notes", False),
        ("no description", False),
        # Of 27 such starts within two hours of 28 December 2026, each replaced the run
        # before it.
        ("it waits", False),
    ],
)
def test_only_what_renovate_merges_itself_starts_the_branch_bot(
    tmp_path: Path, change: str, starts: bool
) -> None:
    # Its description says, in the last line about it, that its automerge is enabled,
    # GitHub's auto-merge is off, and the head is that of the check.
    data: dict[str, Any] = {
        "number": 12,
        "state": "open",
        "auto_merge": None,
        "head": {"sha": SHA},
        "body": "Release notes." + RENOVATE_SAYS.format("Enabled."),
    }
    if change == "auto-merge":
        data["auto_merge"] = {"merge_method": "squash"}
    elif change == "closed":
        data["state"] = "closed"
    elif change == "another head":
        data["head"] = {"sha": "f" * 40}
    elif change == "disabled":
        data["body"] = RENOVATE_SAYS.format("Disabled by config.")
    elif change == "only the notes":
        data["body"] = "🚦 **Automerge**: Enabled." + RENOVATE_SAYS.format(
            "Disabled by config."
        )
    elif change == "no description":
        data["body"] = None
    elif change == "it waits":
        data["labels"] = [{"name": "dependencies"}, {"name": STOP_UPDATING}]

    done = start_the_branch_bot(
        tmp_path,
        Answer(THE_PULL_REQUEST, json=data),
        exact("workflow run update-branches.yml"),
        conclusion="success",
    )

    assert done.returncode == 0, done.stderr
    assert bool(done.called("workflow run")) is starts


def test_a_check_that_failed_for_good_starts_the_branch_bot_with_its_run(
    tmp_path: Path,
) -> None:
    done = start_the_branch_bot(tmp_path, exact(START_THE_BRANCH_BOT))

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BRANCH_BOT]
    assert done.summary == (
        "CI (python) failed for good, so the branch bot moves its line on.\n"
    )
    assert done.stubbed == []


def test_the_start_of_the_branch_bot_tries_again_when_github_fails(
    tmp_path: Path,
) -> None:
    done = start_the_branch_bot(
        tmp_path,
        Answer(re.escape(START_THE_BRANCH_BOT), err="HTTP 502", code=1, once=True),
        exact(START_THE_BRANCH_BOT),
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BRANCH_BOT] * 2
    assert done.stubbed == ["sleep 10"]


def test_a_branch_bot_that_github_refuses_to_start_fails_with_what_follows(
    tmp_path: Path,
) -> None:
    done = start_the_branch_bot(
        tmp_path, Answer(re.escape(START_THE_BRANCH_BOT), err="HTTP 403", code=1)
    )

    assert done.returncode == 1
    assert done.commands == [START_THE_BRANCH_BOT]
    assert done.stubbed == []
    assert (
        "::error title=The branch bot didn't start::GitHub didn't start Update "
        "branches after CI (python) failed; its next run, after a merge or on its "
        "schedule, moves the line on."
    ) in done.stdout
    assert done.summary == ""


# The branch bot itself, whose code tests/test_branches.py tests.


@pytest.mark.parametrize("script", [".github/blueprint.py", "blueprint.py"])
@pytest.mark.parametrize(
    ("event", "after", "attempt", "options"),
    [
        ("push", "", "", ""),
        ("schedule", "", "", ""),
        # After auto-merge was turned on or off, which the job start hands on.
        ("workflow_dispatch", "", "", ""),
        # After the end of a check, started by hand from a workflow of before the
        # attempt was named.
        ("workflow_dispatch", "77", "2", " --after 77 --attempt 2"),
        ("workflow_dispatch", "77", "", " --after 77 --attempt 1"),
    ],
)
def test_the_branch_bot_moves_its_line_as_its_event_asks(
    tmp_path: Path, script: str, event: str, after: str, attempt: str, options: str
) -> None:
    done = move_the_line(tmp_path, event, after, attempt, script=script)

    assert done.returncode == 0, done.stderr
    assert done.stubbed == [f"python3 {script} --repo o/r next-branch{options}"]
    # What it did is in the log and in the summary.
    assert done.stdout == done.summary == "#12 is brought up to date.\n"


def test_a_branch_bot_that_fails_fails_its_step(tmp_path: Path) -> None:
    # Its output goes through a pipe, whose last program always works.
    done = move_the_line(tmp_path, "push", code=3)

    assert done.returncode == 3
    assert done.summary == "#12 is brought up to date.\n"


def test_auto_merge_turned_on_or_off_starts_the_branch_bot_in_a_run_of_its_own(
    tmp_path: Path,
) -> None:
    call = "workflow run update-branches.yml"
    done = run_step(
        tmp_path,
        "update-branches.yml",
        "start",
        "Start the branch bot",
        answers=[exact(call)],
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [call]


@pytest.mark.parametrize(
    ("answer", "code", "said"),
    [
        (Answer(r"workflow run .*", err="HTTP 403", code=1), 1, "::error title="),
        # An outage of GitHub is no red check of the pull request.
        (
            Answer(r"workflow run .*", err="HTTP 503: Service Unavailable", code=1),
            0,
            "::notice title=",
        ),
    ],
)
def test_a_branch_bot_that_github_doesnt_start_says_what_catches_up(
    tmp_path: Path, answer: Answer, code: int, said: str
) -> None:
    done = run_step(
        tmp_path,
        "update-branches.yml",
        "start",
        "Start the branch bot",
        answers=[answer],
        env={"INSTEAD": "the branch bot didn't start"},
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == code
    assert said in done.stdout


def move_the_line(
    tmp_path: Path,
    event: str,
    after: str = "",
    attempt: str = "",
    *,
    script: str = ".github/blueprint.py",
    code: int = 0,
) -> StepResult:
    return run_step(
        tmp_path,
        "update-branches.yml",
        "update",
        "Bring the next pull request that waits for auto-merge up to date",
        env={
            "GH_TOKEN": "app-token",
            "BOT_ACCOUNT": "the-app[bot]",
            "REVIEWS_OF_MAIN": "",
            "GITHUB_EVENT_NAME": event,
            "AFTER": after,
            "ATTEMPT": attempt,
        },
        stubs={
            "python3": recording(
                "python3", f'echo "#12 is brought up to date."; exit {code}'
            )
        },
        files={script: ""},
    )


# The start of the bot-health bot after a failed job of a bot of events.

START_THE_BOT_HEALTH_BOT = "workflow run bot-health.yml --field run=77"


def start_the_bot_health_bot(tmp_path: Path, *answers: Answer) -> StepResult:
    return run_step(
        tmp_path,
        "welcome.yml",
        "bot-health",
        "Start the bot-health bot",
        answers=answers,
        env={"RUN": "77"},
        stubs={"sleep": recording("sleep")},
    )


@pytest.mark.parametrize(
    "name", ["verify-release.yml", "rollout.yml", "publish-store.yml"]
)
@pytest.mark.parametrize("failures", [0, 1, 3])
def test_a_run_that_a_job_started_names_itself_to_the_bot_health_bot(
    tmp_path: Path, name: str, failures: int
) -> None:
    call = "workflow run bot-health.yml --field ended=77"
    done = run_step(
        tmp_path,
        name,
        "tell",
        "Start the bot-health bot",
        answers=[
            *[Answer(re.escape(call), err="HTTP 502", code=1, once=True)] * failures,
            exact(call),
        ],
        env={"RUN": "77"},
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == (failures == 3), done.stderr
    assert done.commands == [call] * min(failures + 1, 3)
    assert ("keeps an issue" in done.summary) == (failures < 3)
    assert ("its nightly look reports it." in done.stdout) == (failures == 3)


def test_a_bot_whose_job_failed_starts_the_bot_health_bot_with_its_run(
    tmp_path: Path,
) -> None:
    done = start_the_bot_health_bot(tmp_path, exact(START_THE_BOT_HEALTH_BOT))

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BOT_HEALTH_BOT]
    assert done.summary == (
        "A job failed, so the bot-health bot looks whether Harden-Runner stopped it, "
        "and runs the failed jobs once more then.\n"
    )
    assert done.stubbed == []


def test_the_start_of_the_bot_health_bot_tries_again_when_github_fails(
    tmp_path: Path,
) -> None:
    done = start_the_bot_health_bot(
        tmp_path,
        Answer(re.escape(START_THE_BOT_HEALTH_BOT), err="HTTP 502", code=1, once=True),
        exact(START_THE_BOT_HEALTH_BOT),
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BOT_HEALTH_BOT] * 2
    assert done.stubbed == ["sleep 10"]


def test_a_bot_health_bot_that_github_refuses_to_start_fails_with_what_follows(
    tmp_path: Path,
) -> None:
    # As for a run that Dependabot started, whose token may only read: the run says
    # so, and the nightly look runs it again when Harden-Runner stopped a job of it.
    done = start_the_bot_health_bot(
        tmp_path,
        Answer(re.escape(START_THE_BOT_HEALTH_BOT), err="HTTP 403", code=1),
    )

    assert done.returncode == 1
    assert done.commands == [START_THE_BOT_HEALTH_BOT] * 3
    assert done.stubbed == ["sleep 10", "sleep 20"]
    assert (
        "::error title=The bot-health bot didn't start::GitHub didn't start Bot "
        "health for this run; its nightly look runs the failed jobs once more if "
        "Harden-Runner stopped one of them."
    ) in done.stdout
    assert done.summary == ""


# The start of the workflow of [failures] workflow after a failed job of the issue
# assistant, which the variant of its install writes into the caller.


def start_the_workflow_for_failed_runs(tmp_path: Path, *answers: Answer) -> StepResult:
    return run_step(
        tmp_path,
        "issue-assistant.yml",
        "failure",
        "Start the workflow for failed runs",
        answers=answers,
        env={"RUN": "77", "WORKFLOW": "bot-health.yml"},
        stubs={"sleep": recording("sleep")},
    )


def test_a_failed_issue_assistant_starts_the_workflow_for_failed_runs(
    tmp_path: Path,
) -> None:
    done = start_the_workflow_for_failed_runs(tmp_path, exact(START_THE_BOT_HEALTH_BOT))

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BOT_HEALTH_BOT]
    assert done.summary == (
        "A job of this run failed, so bot-health.yml looks at it and may run the "
        "failed jobs once more.\n"
    )
    assert done.stubbed == []


def test_the_start_of_the_workflow_for_failed_runs_tries_again_when_github_fails(
    tmp_path: Path,
) -> None:
    done = start_the_workflow_for_failed_runs(
        tmp_path,
        Answer(re.escape(START_THE_BOT_HEALTH_BOT), err="HTTP 502", code=1, once=True),
        exact(START_THE_BOT_HEALTH_BOT),
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [START_THE_BOT_HEALTH_BOT] * 2
    assert done.stubbed == ["sleep 10"]


def test_a_workflow_for_failed_runs_that_github_refuses_to_start_fails_with_a_reason(
    tmp_path: Path,
) -> None:
    done = start_the_workflow_for_failed_runs(
        tmp_path,
        Answer(re.escape(START_THE_BOT_HEALTH_BOT), err="HTTP 403", code=1),
    )

    assert done.returncode == 1
    assert done.commands == [START_THE_BOT_HEALTH_BOT] * 3
    assert done.stubbed == ["sleep 10", "sleep 20"]
    assert (
        "::error title=The workflow for failed runs didn't start::GitHub didn't start "
        "bot-health.yml of [failures] workflow in .github/issue-assistant/config.toml "
        "for this run."
    ) in done.stdout
    assert done.summary == ""


# The gate of the Downstream workflow, which a release pull request needs.


@pytest.mark.parametrize(
    ("result", "passes"),
    [
        ("success success", True),
        # A pull request that changes nothing for the other repositories.
        ("skipped skipped", True),
        ("success skipped", True),
        ("failure skipped", False),
        ("success failure", False),
        ("success cancelled", False),
    ],
)
def test_the_downstream_gate_passes_only_without_a_failed_repository(
    tmp_path: Path, result: str, passes: bool
) -> None:
    done = run_step(
        tmp_path,
        "downstream.yml",
        "gate",
        "Require the update of every repository to pass",
        env={"RESULT": result},
    )

    assert (done.returncode == 0) is passes
    assert ("::error title=Downstream::" in done.stdout) is not passes
    # It runs after the jobs that it sums up, whatever became of them.
    settings = job("downstream.yml", "gate")
    assert set(settings["needs"]) >= {"downstream", "checks"}
    assert STATUS_FUNCTION.search(condition_of(settings))


# The engine that writes the fix of a Renovate update.


@pytest.mark.parametrize("moved", [False, True])
def test_the_engine_fixes_only_the_head_that_failed(
    tmp_path: Path, moved: bool
) -> None:
    done = run_step(
        tmp_path,
        "renovate-fix.yml",
        "engine",
        "Make sure that the checkout is the head that failed",
        env={"HEAD": SHA},
        stubs={"git": f"echo {'b' * 40 if moved else SHA}"},
    )

    assert done.returncode == 0, done.stderr
    assert done.outputs == ({} if moved else {"same": "true"})
    assert ("Renovate moved its branch on" in done.summary) is moved
    # Every step of the engine after it needs that output.
    steps = job("renovate-fix.yml", "engine")["steps"]
    names = [each.get("name") for each in steps]
    engine = names.index("Keep the files of git apart")
    assert condition_of(steps[engine]) == "steps.head.outputs.same == 'true'"


# The bots that merge.


def test_every_dependabot_update_merges_itself_a_major_one_too() -> None:
    settings = job("dependabot-automerge.yml", "auto-merge")
    # Only Dependabot's own pull requests, from a branch of the repository.
    for part in (
        "!github.event.repository.fork",
        "github.event.pull_request.user.login == 'dependabot[bot]'",
        "github.event.pull_request.head.repo.full_name == github.repository",
    ):
        assert part in settings["if"]
    # The checks are the gate, not the kind of the update: a major one, and one whose
    # metadata names no kind, merges once every required check passes (decision 0150).
    for name in (
        "Check that the release app is set up",
        "Enable automatic squash merge",
    ):
        assert "if" not in step("dependabot-automerge.yml", "auto-merge", name), name
    text = (ROOT / ".github/workflows/dependabot-automerge.yml").read_text("utf-8")
    assert "update-type" not in text
    assert "waits for the maintainer" not in text


def switched(what: str, login: str | None, **more: str) -> dict[str, Any]:
    """An event of the auto-merge of a pull request, as GitHub lists it."""
    kind = "Bot" if login in ("the-app", "dependabot", "a-pager") else "User"
    actor = {"__typename": kind, "login": login} if login else None
    return {"__typename": what, "actor": actor, **more}


SWITCHED_ON = "AutoSquashEnabledEvent"
SWITCHED_OFF = "AutoMergeDisabledEvent"


@WITH_JQ
@pytest.mark.parametrize(
    ("events", "held"),
    [
        ([], ""),
        ([switched(SWITCHED_ON, "the-app")], ""),
        # Each new commit of Dependabot turned it on again.
        ([switched(SWITCHED_OFF, "ada"), switched(SWITCHED_ON, "the-app")], "ada"),
        ([switched(SWITCHED_OFF, None)], "ghost"),
        ([switched(SWITCHED_OFF, "ada"), switched(SWITCHED_ON, "ada")], ""),
        # GitHub did, as for one that a person closed and opened again.
        ([switched(SWITCHED_OFF, "ada", reasonCode="closed")], ""),
        ([switched(SWITCHED_OFF, "dependabot")], ""),
        ([switched(SWITCHED_OFF, "ada", reasonCode="converted_to_draft")], "ada"),
        # Any other app acts for a person, as for the branch bot.
        (
            [switched(SWITCHED_OFF, "a-pager"), switched(SWITCHED_ON, "the-app")],
            "a-pager",
        ),
        ([switched(SWITCHED_OFF, "ada"), switched(SWITCHED_ON, "a-pager")], ""),
    ],
)
def test_a_dependabot_update_merges_only_the_commit_that_was_checked(
    tmp_path: Path, events: list[dict[str, Any]], held: str
) -> None:
    url = "https://github.com/o/r/pull/3"
    merge = f"pr merge --auto --squash --match-head-commit fed987 {url}"
    pull = {"timelineItems": {"nodes": events}}
    done = run_step(
        tmp_path,
        "dependabot-automerge.yml",
        "auto-merge",
        "Enable automatic squash merge",
        answers=[
            Answer(
                r"(?s)api graphql -F owner=\{owner\} -F name=\{repo\} -F number=3 .*",
                json={"data": {"repository": {"pullRequest": pull}}},
            ),
            exact(merge),
        ],
        env={
            "GH_TOKEN": "app-token",
            "BOTS": "dependabot github-actions renovate the-app",
            "BY_GITHUB": " ".join(sorted(BY_GITHUB)),
            "PR_NUMBER": "3",
            "PR_URL": url,
            "PR_HEAD_SHA": "fed987",
        },
    )

    assert done.returncode == 0, done.stderr
    assert done.called(re.escape(merge)) == ([] if held else [merge])
    assert (f"{held} turned auto-merge off" in done.summary) is bool(held)


def test_the_merge_of_dependabot_and_the_branch_bot_know_the_same_bots() -> None:
    env = step(
        "dependabot-automerge.yml", "auto-merge", "Enable automatic squash merge"
    )
    [*bots, app] = env["env"]["BOTS"].split(" ", 3)
    assert {f"{name}[bot]" for name in bots} == BOTS
    assert app == "${{ steps.app.outputs.app-slug }}"
    assert set(env["env"]["BY_GITHUB"].split()) == BY_GITHUB


DECIDES = "Decide whether the release merges itself"
CHECKS = "Decide whether the checks of the release pull request run"
WAITS = "Say on the release pull request why its checks wait"
MERGE_STEP = "Merge a release of dependency updates once its checks pass"
RELEASE_PR = json.dumps({"number": 21, "headBranchName": "release-please--x"})


# The comment of a daily release, as blueprint.py writes it with RELEASE_MERGE daily.
NOTICE = "<!-- The daily release of the release bot -->\nIt goes in the daily run.\n"


def decides(verdict: str, notice: str = "") -> str:
    """A stub of python3 that writes its call down and decides as blueprint.py does:
    merge=true or merge=false into the file after --output, the notice into the one
    after --notice, and its reason."""
    return recording(
        "python3",
        'while (($#)); do case "$1" in --output) output="$2" ;;'
        ' --notice) notice="$2" ;; esac; shift; done\n'
        f'printf "merge=%s\\n" {verdict} > "$output"\n'
        f'printf "%s" {shlex.quote(notice)} > "$notice"\necho "The reason."',
    )


def decide_on_the_merge(
    tmp_path: Path,
    *answers: Answer,
    verdict: str = "true",
    event: str = "schedule",
    pr: str = RELEASE_PR,
    script: str = ".github/blueprint.py",
    merge: str = "maintainer",
    notice: str = "",
    code: int = 0,
) -> StepResult:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        DECIDES,
        answers=answers,
        env={
            "GH_TOKEN": "app-token",
            "COMMENT_TOKEN": "job-token",
            "PR": pr,
            "GITHUB_EVENT_NAME": event,
            "GITHUB_TRIGGERING_ACTOR": "dennis-otto-release-automation[bot]",
            "RELEASE_MERGE": merge,
        },
        stubs={"python3": decides(verdict, notice)},
        files={script: ""},
    )
    assert done.returncode == code, done.stderr
    return done


def test_the_merge_runs_in_every_run_without_a_new_release() -> None:
    decision = step("release.yml", "release-please", DECIDES)

    # Also in the run of the schedule, where release-please changed nothing; only a run
    # that asks for the checks alone merges nothing.
    assert decision["if"] == (
        "steps.app.outputs.token != '' && "
        "steps.release.outputs.release_created != 'true' && !inputs.wanted"
    )
    merge = step("release.yml", "release-please", MERGE_STEP)
    assert merge["if"] == (
        "steps.app.outputs.token != '' && steps.merge.outputs.merge == 'true'"
    )
    assert decision["id"] == "merge"
    assert merge["env"]["NUMBER"] == "${{ steps.merge.outputs.number }}"


def test_the_checks_are_decided_before_the_commit_that_starts_them() -> None:
    # The commit of the changelog starts the checks or not, and the auto-merge comes
    # after it: on the commit before, whose checks wait, it would find none to wait for.
    names = [each.get("name") for each in job("release.yml", "release-please")["steps"]]
    places = [
        names.index(name)
        for name in (
            "Update the release pull request, or create the release",
            DECIDES,
            CHECKS,
            "Write the text of Unreleased and of the fragments into the release pull"
            " request",
            WAITS,
            MERGE_STEP,
        )
    ]
    assert places == sorted(places)
    changelog = step("release.yml", "release-please", str(names[places[3]]))
    assert changelog["env"]["CHECKS"] == "${{ steps.checks.outputs.run }}"
    checks = step("release.yml", "release-please", CHECKS)
    assert checks["id"] == "checks"
    # Also in the run that makes a release, which may open the next pull request.
    assert checks["if"] == "steps.app.outputs.token != ''"
    waits = step("release.yml", "release-please", WAITS)
    assert waits["if"] == "steps.checks.outputs.run == 'false'"
    # A status of the release app would start the workflows that listen to statuses.
    assert waits["env"] == {"GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"}


@pytest.mark.parametrize("script", [".github/blueprint.py", "blueprint.py"])
def test_blueprint_py_decides_whether_the_checks_of_the_release_run(
    tmp_path: Path, script: str
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        CHECKS,
        env={
            "GH_TOKEN": "app-token",
            "MERGES": "true",
            "RELEASE_MERGE": "daily",
            "WANTED": "true",
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_TRIGGERING_ACTOR": "octocat",
        },
        stubs={"python3": recording("python3", 'echo "The reason."')},
        files={script: ""},
    )
    assert done.returncode == 0, done.stderr
    [call] = done.stubbed
    assert call.startswith(
        f"python3 {script} --repo o/r release checks --event schedule --actor octocat "
        "--merge daily --merges true --wanted true --output "
    )
    assert done.summary == "The reason.\n"


@pytest.mark.parametrize("name", [CHECKS, WAITS])
def test_a_failure_of_the_decision_about_the_checks_fails_the_run(
    tmp_path: Path, name: str
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        name,
        env={
            "GH_TOKEN": "a-token",
            "MERGES": "",
            "RELEASE_MERGE": "",
            "WANTED": "",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_TRIGGERING_ACTOR": "octocat",
        },
        stubs={"python3": recording("python3", "exit 1")},
        files={"blueprint.py": ""},
    )
    assert done.returncode == 1
    assert len(done.stubbed) == 1


@WITH_JQ
@pytest.mark.parametrize("script", [".github/blueprint.py", "blueprint.py"])
@pytest.mark.parametrize("event", ["schedule", "push"])
@pytest.mark.parametrize("verdict", ["true", "false"])
def test_blueprint_py_decides_whether_the_release_merges_itself(
    tmp_path: Path, script: str, event: str, verdict: str
) -> None:
    # tests/test_dependency_release.py tests the decision, by the commits since the
    # last release and the event of the run.
    done = decide_on_the_merge(tmp_path, verdict=verdict, event=event, script=script)

    runner = (tmp_path / "runner").as_posix()
    assert done.stubbed == [
        f"python3 {script} --repo o/r release dependency-only --event {event} "
        "--actor dennis-otto-release-automation[bot] "
        f"--merge maintainer --output {runner}/dependency-only "
        f"--notice {runner}/notice.md"
    ]
    # Without RELEASE_MERGE daily, no notice: the pull request gets no comment.
    assert done.called("api") == []
    assert done.called("pr comment") == []
    assert done.outputs == {"merge": verdict, "number": "21"}
    # The reason stays in the log and in the summary of the run.
    assert done.stdout.startswith("The reason.\n")
    assert done.summary == "The reason.\n"


# The fake gh leaves out the header of the version of the API.
COMMENTS = "api --paginate repos/o/r/issues/21/comments --jq .[].body"


@WITH_JQ
@pytest.mark.parametrize("verdict", ["true", "false"])
def test_the_daily_release_says_when_it_goes_once_in_each_pull_request(
    tmp_path: Path, verdict: str
) -> None:
    done = decide_on_the_merge(
        tmp_path,
        Answer(re.escape(COMMENTS), json=[{"body": "Another comment."}]),
        Answer(r"pr comment --repo o/r 21 --body-file .*"),
        verdict=verdict,
        event="push",
        merge="daily",
        notice=NOTICE,
    )

    # The step passes the variable to blueprint.py, which decides by it.
    assert " --merge daily " in done.stubbed[0]
    assert done.read_by("pr comment", "--body-file") == [NOTICE]
    # It says so whether the release merges now, with the fix of a vulnerability,
    # or waits for the daily run.
    assert done.outputs == {"merge": verdict, "number": "21"}

    again = decide_on_the_merge(
        tmp_path / "again",
        Answer(
            re.escape(COMMENTS),
            json=[{"body": "Another comment."}, {"body": NOTICE}],
        ),
        verdict=verdict,
        event="push",
        merge="daily",
        notice=NOTICE,
    )

    assert again.called("api") == [COMMENTS]
    assert again.called("pr comment") == []


@WITH_JQ
def test_comments_that_can_not_be_read_fail_the_step_without_a_second_notice(
    tmp_path: Path,
) -> None:
    # Taken for "no notice yet", a failed read would post the notice once more.
    done = decide_on_the_merge(
        tmp_path,
        Answer(re.escape(COMMENTS), err="HTTP 502", code=1),
        Answer(r"pr comment --repo o/r 21 --body-file .*"),
        event="push",
        merge="daily",
        notice=NOTICE,
        code=1,
    )

    assert done.called("pr comment") == []
    assert done.outputs == {}


@WITH_JQ
def test_a_notice_found_among_many_comments_is_not_posted_again(
    tmp_path: Path,
) -> None:
    # grep finds the marker before the last comment, which grep -q in a pipe could
    # cut off with SIGPIPE and take for none.
    many = [{"body": NOTICE}, *({"body": f"Comment {n}."} for n in range(5000))]
    done = decide_on_the_merge(
        tmp_path,
        Answer(re.escape(COMMENTS), json=many),
        Answer(r"pr comment --repo o/r 21 --body-file .*"),
        event="push",
        merge="daily",
        notice=NOTICE,
    )

    assert done.called("pr comment") == []


@WITH_JQ
@pytest.mark.parametrize("failing", ["the list", "the tool"])
def test_a_look_at_the_release_that_fails_merges_nothing_and_fails_the_step(
    tmp_path: Path, failing: str
) -> None:
    # Without the list, the run was green with "No release pull request is open."; the
    # tool may have decided before it failed, and its output goes through a pipe.
    listed = r"pr list --repo o/r --state open .*"
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        DECIDES,
        answers=[
            Answer(listed, page=502)
            if failing == "the list"
            else Answer(
                listed,
                json=[
                    {
                        "number": 21,
                        "headRefName": "release-please--x",
                        "isCrossRepository": False,
                    }
                ],
            ),
        ],
        env={
            "GH_TOKEN": "app-token",
            "COMMENT_TOKEN": "job-token",
            "PR": "",
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_TRIGGERING_ACTOR": "octocat",
            "RELEASE_MERGE": "",
        },
        stubs={"python3": f"{decides('true')}\nexit 1"},
        files={".github/blueprint.py": ""},
    )

    assert done.returncode == 1
    assert done.outputs == {}
    assert bool(done.stubbed) == (failing == "the tool")


def test_the_release_bot_learns_who_started_its_run() -> None:
    merge = step("release.yml", "release-please", DECIDES)

    # A run that a bot started by hand keeps to the day (decision 0180).
    assert '--actor "$GITHUB_TRIGGERING_ACTOR"' in merge["run"]


def test_the_comment_of_the_daily_release_starts_no_workflow() -> None:
    merge = step("release.yml", "release-please", DECIDES)

    # A comment of the release app would start the workflows of issue_comment; one
    # of the job's token starts none.
    assert merge["env"]["COMMENT_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert merge["env"]["RELEASE_MERGE"] == "${{ vars.RELEASE_MERGE }}"
    assert 'GH_TOKEN="$COMMENT_TOKEN" gh pr comment' in merge["run"]


def pulls_entry(number: int, branch: str, fork: bool = False) -> dict[str, Any]:
    """An open pull request with the label of the release, as gh pr list has it."""
    return {"number": number, "headRefName": branch, "isCrossRepository": fork}


@WITH_JQ
def test_the_daily_run_finds_the_release_pull_request_that_stayed_the_same(
    tmp_path: Path,
) -> None:
    done = decide_on_the_merge(
        tmp_path,
        Answer(
            r"pr list --repo o/r --state open --label autorelease: pending "
            r"--json number,headRefName,isCrossRepository --jq .*",
            json=[
                # The label is on others as well: a branch of another kind, and the
                # branch of a fork, which may have any name.
                pulls_entry(23, "feat/dark-mode"),
                pulls_entry(22, "release-please--branches--main", fork=True),
                pulls_entry(21, "release-please--x"),
            ],
        ),
        pr="",
    )

    assert done.outputs == {"merge": "true", "number": "21"}


@WITH_JQ
def test_without_a_release_pull_request_nothing_merges(tmp_path: Path) -> None:
    done = decide_on_the_merge(
        tmp_path,
        Answer(r"pr list --repo o/r --state open .*", json=[]),
        pr="",
    )

    assert done.outputs == {}
    assert done.stubbed == []
    assert done.stdout == "No release pull request is open.\n"


@pytest.mark.parametrize("passes", [True, False])
def test_a_release_whose_checks_passed_already_merges_at_once(
    tmp_path: Path, passes: bool
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        MERGE_STEP,
        answers=[
            exact(
                "pr merge --repo o/r --auto --squash 21",
                err="Pull request Pull request is in clean status",
                code=1,
            ),
            exact(
                "pr merge --repo o/r --squash 21",
                code=0 if passes else 1,
                err="" if passes else "the base branch policy prohibits the merge",
            ),
        ],
        env={
            "GH_TOKEN": "app-token",
            "NUMBER": "21",
        },
    )

    # Without --auto, the rules of main still decide, and a refusal fails the run.
    assert (done.returncode == 0) == passes
    assert done.called("pr merge") == [
        "pr merge --repo o/r --auto --squash 21",
        "pr merge --repo o/r --squash 21",
    ]


# The release bot.


@pytest.mark.parametrize(
    ("state", "behind", "merging", "event", "rebuilt"),
    [
        # Auto-merge on: every run rebuilds it, so that it can merge.
        ("OPEN", "3", True, "push", True),
        # A merge that changes nothing that it releases leaves it behind main; one that
        # changes its notes has it rebuilt by release-please itself (decision 0175).
        ("OPEN", "3", False, "push", False),
        # The daily run, which merges a release of dependency updates (decision 0087),
        # and a run by hand, such as the one that the branch bot starts once auto-merge
        # is turned on.
        ("OPEN", "3", False, "schedule", True),
        ("OPEN", "3", False, "workflow_dispatch", True),
        ("OPEN", "0", True, "push", False),
        ("OPEN", "0", False, "schedule", False),
        ("MERGED", None, True, "schedule", False),
    ],
)
def test_the_release_pull_request_is_rebuilt_when_it_is_behind_main_and_about_to_merge(
    tmp_path: Path,
    state: str,
    behind: str | None,
    merging: bool,
    event: str,
    rebuilt: bool,
) -> None:
    branch = "release-please--branches--main"
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        "Have the release pull request rebuilt on the current main",
        answers=[
            Answer(
                r"pr list --state open --label autorelease: pending .*",
                f"21 {branch}\n",
            ),
            # Its state and whether auto-merge is on, in one look.
            exact(
                "pr view 21 --json state,autoMergeRequest"
                r' --jq "\(.state) \(.autoMergeRequest != null)"',
                f"{state} {str(merging).lower()}\n",
            ),
            exact(
                f"api repos/o/r/compare/main...{branch} --jq .behind_by", f"{behind}\n"
            ),
            exact("pr view 21 --json body --jq .body", "The notes\n"),
            Answer(r"pr edit 21 --body .*"),
        ],
        env={"GH_TOKEN": "app-token", "GITHUB_EVENT_NAME": event},
    )

    assert done.returncode == 0, done.stderr
    # A pull request that the list shows, but which is merged already, is left alone.
    assert bool(done.called("api repos/o/r/compare")) == (state == "OPEN")
    assert done.called("pr edit") == (
        [
            "pr edit 21 --body The notes\n\n"
            "<!-- The release bot rebuilds this pull request on the current main. -->"
        ]
        if rebuilt
        else []
    )
    # One that waits says why, so that the log of the run explains it.
    waits = behind == "3" and not rebuilt
    assert ("once auto-merge is on for it, or in the daily run" in done.stdout) == waits


def test_a_failed_look_at_the_release_pull_request_fails_the_run(
    tmp_path: Path,
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        "Have the release pull request rebuilt on the current main",
        answers=[
            Answer(
                r"pr list --state open --label autorelease: pending .*",
                "21 release-please--branches--main\n",
            ),
            Answer(r"pr view 21 --json state,autoMergeRequest .*", code=1),
        ],
        env={"GH_TOKEN": "app-token", "GITHUB_EVENT_NAME": "push"},
    )

    assert done.returncode != 0
    assert done.called("api repos/o/r/compare") == []
    assert done.called("pr edit") == []


# The deliveries of a release to npm and PyPI.


@pytest.mark.parametrize(
    ("tag", "channel"), [("v1.4.0", "latest"), ("v1.4.0-beta.2", "next")]
)
def test_npm_gets_the_package_of_the_release_and_a_beta_only_as_next(
    tmp_path: Path, tag: str, channel: str
) -> None:
    package = f"demo-{tag.removeprefix('v')}.tgz"
    done = run_step(
        tmp_path,
        "release.yml",
        "npm",
        "Publish the package of the release",
        answers=[exact(f"release download {tag} --repo o/r --pattern *.tgz")],
        env={"TAG": tag},
        stubs={"npm": recording("npm")},
        files={package: "the package"},
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == [
        f"npm publish ./{package} --provenance --access public --tag {channel}"
    ]


@pytest.mark.skipif(shutil.which("node") is None, reason="Node reads the package")
@pytest.mark.parametrize("same", [True, False])
def test_npm_gets_no_package_a_second_time(tmp_path: Path, same: bool) -> None:
    # npm answered an error for a version that it took all the same, and the job runs
    # again: npm takes no version twice, so the job would never pass.
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as package:
        text = b'{"name": "demo", "version": "1.4.0"}'
        info = tarfile.TarInfo("package/package.json")
        info.size = len(text)
        package.addfile(info, io.BytesIO(text))
    workspace = tmp_path / "checkout"
    workspace.mkdir()
    (workspace / "demo-1.4.0.tgz").write_bytes(held.getvalue())
    digest = base64.b64encode(hashlib.sha512(held.getvalue()).digest()).decode()
    done = run_step(
        tmp_path,
        "release.yml",
        "npm",
        "Publish the package of the release",
        answers=[Answer(r"release download .*")],
        env={"TAG": "v1.4.0", "SHOWN": f"sha512-{digest}" if same else ""},
        stubs={"npm": recording("npm", '[ "$1" != view ] || echo "$SHOWN"')},
        workspace=workspace,
    )

    assert done.returncode == 0, done.stderr
    asked = "npm view demo@1.4.0 dist.integrity"
    published = "npm publish ./demo-1.4.0.tgz --provenance --access public --tag latest"
    assert done.stubbed == ([asked] if same else [asked, published])
    assert ("npm has demo@1.4.0 already" in done.summary) == same


def test_npm_gets_nothing_when_the_release_has_no_package(tmp_path: Path) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "npm",
        "Publish the package of the release",
        answers=[
            Answer(
                r"release download .*",
                err="no assets match the file pattern\n",
                code=1,
            )
        ],
        env={"TAG": "v1.4.0"},
        stubs={"npm": recording("npm")},
    )

    assert done.returncode == 1
    assert done.stubbed == []


def test_pypi_gets_the_wheel_and_the_source_archive_of_the_release(
    tmp_path: Path,
) -> None:
    # The action that publishes takes the folder dist, and nothing but packages.
    done = run_step(
        tmp_path,
        "release.yml",
        "pypi",
        "Download the packages of the release",
        answers=[Answer(r"release download .*")],
        env={"TAG": "v1.4.0"},
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [
        "release download v1.4.0 --repo o/r --dir dist --pattern *.whl"
        " --pattern *.tar.gz"
    ]


OVERRIDES = "Give release-please the title of each merged pull request"


@pytest.mark.parametrize("script", [".github/blueprint.py", "blueprint.py"])
def test_release_please_reads_the_overrides_that_the_step_before_writes(
    tmp_path: Path, script: str
) -> None:
    # blueprint.py writes the overrides, which tests/test_overrides.py tests, with the
    # token of the job, whose edit of a merged pull request starts no workflow.
    names = [each.get("name") for each in job("release.yml", "release-please")["steps"]]
    assert names.index(OVERRIDES) == (
        names.index("Update the release pull request, or create the release") - 1
    )
    assert step("release.yml", "release-please", OVERRIDES)["env"] == {
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}"
    }
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        OVERRIDES,
        stubs={"python3": recording("python3", 'echo "- #383: the title"')},
        files={script: ""},
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == [f"python3 {script} --repo o/r commit-overrides"]
    assert done.summary == "- #383: the title\n"


VERSION = "Check the version of the release pull request"


@pytest.mark.parametrize("status", [0, 1])
def test_the_version_is_checked_before_a_beta_or_a_release_takes_it(
    tmp_path: Path, status: int
) -> None:
    names = [each.get("name") for each in job("release.yml", "release-please")["steps"]]
    place = names.index(VERSION)
    assert names.index("Update the release pull request, or create the release") < place
    for later in (
        "Write the text of Unreleased and of the fragments into the release pull request",
        "Merge a release of dependency updates once its checks pass",
        "Publish a beta of the next release",
    ):
        assert place < names.index(later)
    # The token of the release app turns the auto-merge off.
    checked = step("release.yml", "release-please", VERSION)
    assert checked["env"] == {"GH_TOKEN": "${{ steps.app.outputs.token }}"}
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        VERSION,
        stubs={"python3": recording("python3", f'echo "said"; exit {status}')},
        files={"blueprint.py": ""},
    )

    assert (done.returncode == 0) is (status == 0)
    assert done.stubbed == ["python3 blueprint.py --repo o/r release version"]
    assert done.summary == "said\n"


BETA = "Publish a beta of the next release"
SIGN_TAG = 'printf "%s\\n" "sign-tag $*" >> "$STUB_CALLS"\n'


@pytest.mark.parametrize(
    "message", ["docs: a typo", "fix(deps): update ruff", "chore: tidy up\n\nfeat: x"]
)
def test_no_beta_without_a_change_for_users(tmp_path: Path, message: str) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        BETA,
        env={"GH_TOKEN": "app-token", "MESSAGE": message},
    )

    assert done.returncode == 0, done.stderr
    assert done.calls == []
    assert done.summary == "No change for users, so no beta.\n"


def run_the_beta(tmp_path: Path, *answers: Answer) -> tuple[int, list[str], str]:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        BETA,
        answers=answers,
        env={"GH_TOKEN": "app-token", "MESSAGE": "feat: a dark mode\n\nThe body."},
        stubs={"python3": recording("python3", 'echo "The notes of the beta"')},
        files={".github/sign-tag.sh": SIGN_TAG},
    )
    assert done.returncode == 0, done.stderr
    return len(done.called("release create")), done.stubbed, done.summary


RELEASE_PULL_REQUEST = r"pr list --state open --label autorelease: pending .*"
MANIFEST = (
    r"api -H Accept: application/vnd\.github\.raw\+json "
    r"repos/o/r/contents/\.release-please-manifest\.json\?ref=release-please--x"
)


def test_every_look_for_the_release_pull_request_takes_only_its_branch() -> None:
    text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    looks = re.findall(
        r"gh pr list .*autorelease: pending(?:.*\\\n)*.*--jq (\S+)", text
    )

    assert len(looks) == 4
    assert all(look.startswith('"$RELEASE_PULLS') for look in looks)


@WITH_JQ
def test_no_beta_of_another_pull_request_with_the_label(tmp_path: Path) -> None:
    created, stubbed, summary = run_the_beta(
        tmp_path,
        Answer(
            RELEASE_PULL_REQUEST,
            json=[
                pulls_entry(23, "feat/dark-mode"),
                pulls_entry(22, "release-please--branches--main", fork=True),
            ],
        ),
    )

    assert (created, stubbed) == (0, [])
    assert summary == "No release pull request, so no beta.\n"


PROVENANCE = "Check the provenance of every asset before it is public"
VERIFY = (
    r"attestation verify \S*/{} --repo o/r"
    r" --signer-workflow o/r/\.github/workflows/build-release\.yml"
    r" --source-ref refs/heads/main --deny-self-hosted-runners"
)


@pytest.mark.parametrize(
    ("assets", "bad", "download", "passes"),
    [
        (("app.spdx.json", "app.zip"), "", 0, True),
        # An asset that the build didn't make, a draft that GitHub doesn't give, and one
        # without an asset.
        (("app.spdx.json", "app.zip"), "app.zip", 0, False),
        (("app.spdx.json", "app.zip"), "", 1, False),
        ((), "", 0, False),
    ],
)
def test_a_release_goes_public_only_with_the_provenance_of_every_asset(
    tmp_path: Path, assets: Sequence[str], bad: str, download: int, passes: bool
) -> None:
    names = [each.get("name") for each in job("release.yml", "publish")["steps"]]
    assert (
        names.index(PROVENANCE) == names.index("Make the complete release public") - 1
    )
    statement = ("provenance.sigstore.json", "provenance.intoto.jsonl")
    done = run_step(
        tmp_path,
        "release.yml",
        "publish",
        PROVENANCE,
        answers=[
            Answer(
                r"release download v1\.2\.3 --repo o/r --dir \S*/draft --clobber",
                code=download,
            ),
            *(
                Answer(VERIFY.format(re.escape(name)), code=1 if name == bad else 0)
                for name in assets
            ),
        ],
        env={"TAG": "v1.2.3"},
        stubs={"sleep": ":"},
        # What the download of the draft leaves in its folder.
        files={f"$RUNNER_TEMP/draft/{name}": "" for name in (*assets, *statement)},
    )

    assert (done.returncode == 0) is passes, done.stdout + done.stderr
    verified = done.called("attestation verify")
    if passes:
        # Not the statement itself, which carries none.
        assert len(verified) == len(assets)
        assert done.summary.startswith("Each of the 2 assets of v1.2.3")
    else:
        assert "stays a draft" in done.stdout
        assert done.summary == ""


def test_no_beta_without_a_release_pull_request(tmp_path: Path) -> None:
    created, stubbed, summary = run_the_beta(
        tmp_path, Answer(RELEASE_PULL_REQUEST, "\n")
    )

    assert (created, stubbed) == (0, [])
    assert summary == "No release pull request, so no beta.\n"


@WITH_JQ
def test_no_beta_of_a_prerelease(tmp_path: Path) -> None:
    created, stubbed, summary = run_the_beta(
        tmp_path,
        Answer(RELEASE_PULL_REQUEST, "release-please--x\n"),
        Answer(MANIFEST, json={".": "2.0.0-rc.1"}),
    )

    assert (created, stubbed) == (0, [])
    assert (
        summary == "The next release, 2.0.0-rc.1, is a prerelease itself, so no beta.\n"
    )


RELEASES = r"release list --limit 100 --json tagName --jq .*"


@WITH_JQ
@pytest.mark.parametrize(
    ("manifest", "releases"),
    [
        # gh prints the body of the error, of which jq made null, and the step signed
        # the tag vnull-beta.1 and handed its draft to the build.
        (Answer(MANIFEST, err="gh: Server Error (HTTP 502)\n", code=1), None),
        (Answer(MANIFEST, page=502), None),
        # The number of the beta would start again at 1.
        (Answer(MANIFEST, json={".": "1.3.0"}), Answer(RELEASES, page=502)),
        # A manifest without the version of the repository.
        (Answer(MANIFEST, json={"packages/a": "1.3.0"}), None),
    ],
    ids=["an error", "a gateway", "the releases", "no version"],
)
def test_no_beta_of_a_version_that_github_doesnt_tell(
    tmp_path: Path, manifest: Answer, releases: Answer | None
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        BETA,
        answers=[
            Answer(RELEASE_PULL_REQUEST, "release-please--x\n"),
            manifest,
            releases or Answer(RELEASES, "v1.2.0\n"),
            Answer(r"release create .*"),
        ],
        env={"GH_TOKEN": "app-token", "MESSAGE": "feat: a dark mode"},
        stubs={"python3": recording("python3", 'echo "The notes of the beta"')},
        files={".github/sign-tag.sh": SIGN_TAG},
    )

    assert done.returncode != 0
    if manifest.json == {"packages/a": "1.3.0"}:
        assert "names no version of the next release, but null" in done.stdout
    # Nothing is signed, drafted or handed to the build.
    assert done.stubbed == []
    assert done.called("release create") == []
    assert done.outputs == {}


@WITH_JQ
def test_a_beta_is_signed_and_numbered_after_the_last_one(tmp_path: Path) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        BETA,
        answers=[
            Answer(RELEASE_PULL_REQUEST, "release-please--x\n"),
            Answer(MANIFEST, json={".": "1.3.0"}),
            Answer(
                r"release list --limit 100 --json tagName --jq .*",
                "v1.3.0-beta.9\nv1.3.0-beta.10\nv1.2.0-beta.12\nv1.2.0\n",
            ),
            Answer(
                r"release create v1\.3\.0-beta\.11 --draft --prerelease --verify-tag"
                r" --title v1\.3\.0-beta\.11 --notes-file \S+/beta\.md"
            ),
        ],
        env={"GH_TOKEN": "app-token", "MESSAGE": "feat: a dark mode\n\nThe body."},
        stubs={"python3": recording("python3", 'echo "The notes of the beta"')},
        files={".github/sign-tag.sh": SIGN_TAG},
    )

    assert done.returncode == 0, done.stderr
    # The notes, then the signed tag, then the draft that names it.
    assert done.stubbed == [
        "python3 blueprint.py beta 1.3.0-beta.11",
        "sign-tag v1.3.0-beta.11",
    ]
    assert done.read_by("release create", "--notes-file") == ["The notes of the beta\n"]
    assert done.outputs == {
        "tag": "v1.3.0-beta.11",
        "sha": SHA,
        "version": "1.3.0-beta.11",
    }
    assert done.summary == "The beta v1.3.0-beta.11 of 1.3.0 is on its way.\n"


@pytest.mark.parametrize(
    ("tag", "categories", "edit"),
    [
        # A prerelease is never the latest release and is not announced.
        ("v2.0.0-beta.1", None, "--draft=false --prerelease --latest=false"),
        (
            "v2.0.0",
            "General\nAnnouncements\n",
            "--draft=false --latest --discussion-category Announcements",
        ),
        ("v2.0.0", "General\nIdeas\n", "--draft=false --latest"),
    ],
)
def test_a_release_is_made_public_and_announced_where_it_can_be(
    tmp_path: Path, tag: str, categories: str | None, edit: str
) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "publish",
        "Make the complete release public",
        answers=[
            Answer(
                r"api graphql -F owner=o -F name=r -f query=query.* --jq .*",
                categories or "",
            ),
            Answer(rf"release edit {tag} .*"),
        ],
        env={"TAG": tag},
    )

    assert done.returncode == 0, done.stderr
    assert done.called("api graphql") == (
        [] if categories is None else done.commands[:1]
    )
    assert done.called("release edit") == [f"release edit {tag} {edit} --repo o/r"]
    assert ("announced" in done.summary) == ("Announcements" in edit)


# How gh answers when GitHub fails for a moment, as it answered the call that made
# v1.11.1 public, which it made public all the same (#661).
BAD_GATEWAY = "HTTP 502: Bad Gateway (https://api.github.com/repos/o/r/releases/1)\n"
MADE_PUBLIC_ANYWAY = "made it public all the same"


def release_state(tag: str, state: str = "", code: int = 0) -> Answer:
    """The answer of gh to the look at the release of the tag: whether it is a draft
    and whether it is a prerelease, such as "false false"."""
    pattern = (
        rf"release view {re.escape(tag)} --repo o/r --json isDraft,isPrerelease .*"
    )
    if code:
        return Answer(pattern, err=BAD_GATEWAY, code=code, once=True)
    return Answer(pattern, f"{state}\n", once=True)


def latest_release(tag: str) -> Answer:
    """The answer of gh to the look at the latest release of the repository."""
    return exact("release view --repo o/r --json tagName --jq .tagName", f"{tag}\n")


def failed_edit(tag: str) -> Answer:
    """The call that makes the release public, which GitHub fails once."""
    return Answer(
        rf"release edit {re.escape(tag)} .*", err=BAD_GATEWAY, code=1, once=True
    )


def publishing(tmp_path: Path, tag: str, answers: list[Answer]) -> StepResult:
    """Runs *Make the complete release public* for the tag, with the answers of gh
    before those of a repository without the category Announcements, and a sleep
    that only counts."""
    return run_step(
        tmp_path,
        "release.yml",
        "publish",
        "Make the complete release public",
        answers=[*answers, Answer(r"api graphql .*", "General\n")],
        env={"TAG": tag},
        stubs={"sleep": recording("sleep")},
    )


@pytest.mark.parametrize(
    ("tag", "state"), [("v2.0.0", "false false"), ("v2.0.0-beta.1", "false true")]
)
def test_a_release_that_github_made_public_despite_an_error_is_public(
    tmp_path: Path, tag: str, state: str
) -> None:
    done = publishing(
        tmp_path,
        tag,
        [failed_edit(tag), release_state(tag, state), latest_release("v2.0.0")],
    )

    assert done.returncode == 0, done.stdout + done.stderr
    # One call, which GitHub answered with an error after it had done what was asked.
    assert len(done.called("release edit")) == 1
    assert [call for call in done.stubbed if call.startswith("sleep")] == []
    assert MADE_PUBLIC_ANYWAY in done.summary
    # Only a release for everybody is the latest one.
    assert bool(done.called("release view --repo")) == ("-" not in tag)


@pytest.mark.parametrize(
    "state",
    [
        # Still a draft.
        release_state("v2.0.0", "true false"),
        # Public, but not the latest release.
        release_state("v2.0.0", "false false"),
        # GitHub fails the look at the release as well.
        release_state("v2.0.0", code=1),
    ],
)
def test_a_release_that_github_did_not_make_public_is_made_public_again(
    tmp_path: Path, state: Answer
) -> None:
    done = publishing(
        tmp_path,
        "v2.0.0",
        [
            failed_edit("v2.0.0"),
            state,
            latest_release("v1.9.0"),
            Answer(r"release edit v2\.0\.0 .*"),
        ],
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.called("release edit")
        == ["release edit v2.0.0 --draft=false --latest --repo o/r"] * 2
    )
    assert done.stubbed == ["sleep 15"]
    assert MADE_PUBLIC_ANYWAY not in done.summary


def test_a_release_that_github_never_makes_public_fails_its_job(
    tmp_path: Path,
) -> None:
    tag = "v2.0.0-beta.1"
    done = publishing(
        tmp_path,
        tag,
        [
            Answer(r"release edit .*", err=BAD_GATEWAY, code=1),
            Answer(r"release view .*", "true true\n"),
        ],
    )

    # Three times at most, 15 seconds apart.
    assert done.returncode == 1
    assert len(done.called("release edit")) == 3
    assert done.stubbed == ["sleep 15", "sleep 15"]
    assert (
        f"::error::GitHub failed three times to make {tag} public, which stays a "
        "draft until the job runs again." in done.stdout
    )


@pytest.mark.parametrize(
    ("discussion", "edits"),
    [
        # Public and the latest release, but GitHub linked no discussion yet, as
        # with v1.11.1: the call is made again, and GitHub creates it then.
        ("", 2),
        ("https://github.com/o/r/discussions/659", 1),
        # GitHub fails that look as well, whose error gh prints with its body.
        (None, 2),
    ],
)
def test_a_public_release_without_its_announcement_is_announced_again(
    tmp_path: Path, discussion: str | None, edits: int
) -> None:
    look = "api repos/o/r/releases/tags/v2.0.0 --jq .discussion_url // empty"
    done = publishing(
        tmp_path,
        "v2.0.0",
        [
            Answer(r"api graphql .*", "General\nAnnouncements\n"),
            failed_edit("v2.0.0"),
            release_state("v2.0.0", "false false"),
            latest_release("v2.0.0"),
            exact(look, code=1, err="gh: Server Error (HTTP 502)\n")
            if discussion is None
            else exact(look, f"{discussion}\n" if discussion else ""),
            Answer(r"release edit v2\.0\.0 .*"),
        ],
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        done.called("release edit")
        == [
            "release edit v2.0.0 --draft=false --latest "
            "--discussion-category Announcements --repo o/r"
        ]
        * edits
    )
    assert done.stubbed == ["sleep 15"] * (edits - 1)
    assert (MADE_PUBLIC_ANYWAY in done.summary) == (edits == 1)
    assert "announced in the discussions" in done.summary


@pytest.mark.parametrize("failures", [1, 3])
def test_github_is_asked_again_for_the_categories_of_the_discussions(
    tmp_path: Path, failures: int
) -> None:
    done = publishing(
        tmp_path,
        "v2.0.0",
        [
            *[
                Answer(r"api graphql .*", err=BAD_GATEWAY, code=1, once=True)
                for _ in range(failures)
            ],
            Answer(r"api graphql .*", "Announcements\n"),
            Answer(r"release edit v2\.0\.0 .*"),
        ],
    )

    assert done.stubbed == ["sleep 15"] * min(failures, 2)
    if failures == 3:
        assert done.returncode == 1
        assert done.called("release edit") == []
        assert (
            "::error::GitHub failed three times to name the categories of the "
            "discussions; v2.0.0 stays a draft until the job runs again."
        ) in done.stdout
        return
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.called("release edit") == [
        "release edit v2.0.0 --draft=false --latest "
        "--discussion-category Announcements --repo o/r"
    ]


def test_the_major_tag_of_an_action_follows_each_release() -> None:
    settings = job("release.yml", "github-action")
    assert settings["if"] == (
        "vars.PUBLISH_TO == 'github-action' && "
        "!contains(needs.release-please.outputs.tag, '-')"
    )
    assert settings["permissions"] == {"contents": "write"}


MOVE_THE_MAJOR_TAG = (
    "Point the major tag at the release, as users of v1 and the like expect"
)


def test_the_release_app_moves_the_major_tag_past_a_change_of_a_workflow() -> None:
    # GitHub refuses the token of the job a tag whose workflows are neither those of
    # the tag before nor those of main: a workflow that main changed while the
    # release was built left v1 of issue-assistant at v1.19.7 (run 50893758842).
    settings = job("release.yml", "github-action")
    # The private key of the release app is a secret of the environment release.
    assert settings["environment"] == {"name": "release", "deployment": False}
    names = [found.get("name") for found in settings["steps"]]
    check = names.index("Check that the release app is set up")
    token = names.index("Create a token of the release app")
    move = names.index(MOVE_THE_MAJOR_TAG)
    assert check < token < move
    created = settings["steps"][token]
    assert created["uses"].startswith("actions/create-github-app-token@")
    assert created["if"] == "steps.release-app.outputs.ready == 'true'"
    # Only the tag, and the workflows at its commit, nothing else of the app.
    assert {
        key: value
        for key, value in created["with"].items()
        if key.startswith("permission-")
    } == {"permission-contents": "write", "permission-workflows": "write"}
    # Without the release app, the token of the job, as before.
    assert settings["steps"][move]["env"]["GH_TOKEN"] == (
        "${{ steps.app.outputs.token || secrets.GITHUB_TOKEN }}"
    )


@pytest.mark.parametrize("token", ["the-token-of-the-app", "the-token-of-the-job"])
def test_the_major_tag_points_at_the_release(tmp_path: Path, token: str) -> None:
    done = run_step(
        tmp_path,
        "release.yml",
        "github-action",
        MOVE_THE_MAJOR_TAG,
        env={"GH_TOKEN": token, "TAG": "v2.3.0", "MAJOR": "v2"},
        stubs={"git": recording("git")},
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == [
        "git config user.name github-actions[bot]",
        "git config user.email 41898282+github-actions[bot]@users.noreply.github.com",
        "git tag -fa v2 -m v2.3.0 v2.3.0^{commit}",
        f"git push --force https://x-access-token:{token}@github.com/o/r.git refs/tags/v2",
    ]
    assert "::error::" not in done.stdout


REFUSED_WORKFLOW = (
    " ! [remote rejected] v2 -> v2 (refusing to allow a GitHub App to create or update"
    " workflow `.github/workflows/mutation.yml` without `workflows` permission)"
)


@pytest.mark.parametrize(
    ("refusal", "explained"),
    [
        pytest.param(REFUSED_WORKFLOW, True, id="a workflow"),
        pytest.param(
            "fatal: unable to access 'https://github.com/o/r.git/': Could not resolve host",
            False,
            id="anything else",
        ),
    ],
)
def test_a_refused_move_of_the_major_tag_says_why(
    tmp_path: Path, refusal: str, explained: bool
) -> None:
    git = f"""if [[ "$1" == push ]]; then
  echo {shlex.quote(refusal)} >&2
  exit 1
fi"""
    done = run_step(
        tmp_path,
        "release.yml",
        "github-action",
        MOVE_THE_MAJOR_TAG,
        env={"GH_TOKEN": "the-token-of-the-job", "TAG": "v2.3.0", "MAJOR": "v2"},
        stubs={"git": git},
    )

    assert done.returncode == 1
    # git's own answer stays in the log.
    assert refusal in done.stderr
    explanation = (
        "::error::GitHub refused the token of the job to move v2 to v2.3.0: main has"
        " changed a workflow since the release, which changed it as well, and only a"
        " token with the permission Workflows may move the tag then. The next release"
        " moves v2, as does this job, run again once the release app is set up."
    )
    assert (explanation in done.stdout.splitlines()) == explained


@WITH_JQ
def test_the_failed_jobs_of_a_release_run_once_more(tmp_path: Path) -> None:
    settings = job("after-checks.yml", "release")
    for part in (
        "github.event.workflow_run.name == 'Release'",
        "github.event.workflow_run.conclusion == 'failure'",
        "github.event.workflow_run.run_attempt == 1",
    ):
        assert part in settings["if"]
    assert settings["permissions"] == {"actions": "write"}

    confirmed = "Requested rerun (failed jobs) of run 77\n"
    done = rerun_the_release(
        tmp_path, "completed", 1, exact("run rerun 77 --failed", confirmed)
    )

    assert done.returncode == 0, done.stderr
    # The log shows that GitHub took the rerun.
    assert confirmed in done.stdout
    assert done.commands[0].startswith(
        "api repos/o/r/actions/runs/77/attempts/1/jobs --paginate --jq "
    )
    assert done.commands[1:] == [
        'api repos/o/r/actions/runs/77 --jq "\\(.status) \\(.run_attempt)"',
        "run rerun 77 --failed",
    ]
    assert done.summary == (
        "The failed jobs of the release of abc1234 run once more, where they stopped.\n"
    )


# A job of the release that failed in a step: GitHub started it.
FAILED_IN_A_STEP = {
    "id": 771,
    "name": "release",
    "conclusion": "failure",
    "steps": [{"name": "Push the tag", "conclusion": "failure"}],
}


def rerun_the_release(
    tmp_path: Path,
    status: str,
    attempt: int,
    rerun: Answer,
    jobs: Sequence[Mapping[str, Any]] = (FAILED_IN_A_STEP,),
    first: Sequence[Answer] = (),
) -> StepResult:
    """The bot for failed releases after the first attempt of run 77 failed in jobs,
    with the run as GitHub shows it now and the answer of its rerun, after the answers
    first."""
    return run_step(
        tmp_path,
        "after-checks.yml",
        "release",
        "Run the failed jobs of the release once more",
        answers=[
            *first,
            Answer(
                r"api repos/o/r/actions/runs/77/attempts/1/jobs --paginate --jq .*",
                json={"jobs": list(jobs)},
            ),
            Answer(
                r"api repos/o/r/actions/runs/77 --jq .*",
                json={"id": 77, "status": status, "run_attempt": attempt},
            ),
            rerun,
        ],
        env={"RUN": "77", "SHA": "abc1234def"},
        stubs={"sleep": recording("sleep")},
    )


@WITH_JQ
@pytest.mark.parametrize(
    "jobs",
    [[], [{**FAILED_IN_A_STEP, "steps": []}]],
    ids=["no job", "a job without a step"],
)
def test_the_bot_leaves_a_release_alone_that_github_could_not_start(
    tmp_path: Path, jobs: list[dict[str, Any]]
) -> None:
    # As in GitHub's outage of 9 November 2026: another try while GitHub fails would
    # fail too, and the scheduled run of the release takes it up (decision 0136).
    # The job without a step has no annotation either.
    done = rerun_the_release(
        tmp_path,
        "completed",
        1,
        exact("run rerun 77 --failed", code=1),
        jobs,
        first=[Answer(r"api repos/o/r/check-runs/771/annotations .*", json=[])],
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("run rerun")
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub couldn't start the release of "
        "abc1234"
    )
    assert done.summary == (
        "GitHub couldn't start the release of abc1234, so the bot leaves it alone; "
        "the scheduled run of the release takes it up.\n"
    )


@WITH_JQ
def test_the_bot_runs_a_release_again_whose_job_no_runner_took(
    tmp_path: Path,
) -> None:
    # A job without a step that has an annotation broke: GitHub started the run.
    done = rerun_the_release(
        tmp_path,
        "completed",
        1,
        exact("run rerun 77 --failed"),
        [{**FAILED_IN_A_STEP, "steps": []}],
        first=[
            Answer(
                r"api repos/o/r/check-runs/771/annotations .*",
                json=[{"message": "The job was not acquired by Runner of type hosted"}],
            )
        ],
    )

    assert done.returncode == 0, done.stderr
    assert done.called("run rerun 77 --failed")
    assert "::notice" not in done.stdout


@WITH_JQ
def test_the_bot_for_failed_releases_ends_with_a_notice_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    failing = Answer(
        r"api repos/o/r/actions/runs/77/attempts/1/jobs .*",
        err="HTTP 503: Service Unavailable\n",
        code=1,
    )
    done = rerun_the_release(
        tmp_path, "completed", 1, exact("run rerun 77 --failed"), first=[failing]
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert not done.called("run rerun")
    assert "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 503" in (
        done.stdout
    )


@WITH_JQ
@pytest.mark.parametrize(
    ("status", "attempt", "now"),
    [
        # A person ran it again before the bot started, as in run 39648756239.
        ("in_progress", 2, "running"),
        ("queued", 2, "waiting"),
        # Its second attempt ended already, passed or failed: a third is a person's.
        ("completed", 2, "done"),
    ],
)
def test_the_bot_leaves_a_release_alone_that_ran_again_already(
    tmp_path: Path, status: str, attempt: int, now: str
) -> None:
    done = rerun_the_release(
        tmp_path, status, attempt, exact("run rerun 77 --failed", code=1)
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("run rerun")
    assert done.summary == (
        f"The release of abc1234 ran again already: its attempt {attempt} is"
        f" {now}. The bot leaves it alone.\n"
    )


@WITH_JQ
def test_the_bot_leaves_a_release_alone_that_started_again_in_the_meantime(
    tmp_path: Path,
) -> None:
    # It started again between the look at the run and the rerun.
    refused = "run 77 cannot be rerun; This workflow is already running\n"
    done = rerun_the_release(
        tmp_path, "completed", 1, exact("run rerun 77 --failed", code=1, err=refused)
    )

    assert done.returncode == 0, done.stderr
    assert done.summary == (
        "The release of abc1234 runs again already; the bot leaves it alone.\n"
    )


@WITH_JQ
def test_the_bot_for_failed_releases_fails_when_github_refuses_otherwise(
    tmp_path: Path,
) -> None:
    refused = "HTTP 403: Resource not accessible by integration\n"
    done = rerun_the_release(
        tmp_path, "completed", 1, exact("run rerun 77 --failed", code=1, err=refused)
    )

    assert done.returncode == 1
    assert refused in done.stderr
    assert done.summary == ""


# The builds of a release, which take only the tag that its release workflow signed.

THE_SIGN_TAG = (
    "api -H Accept: application/vnd.github.raw+json"
    f" repos/o/r/contents/.github/sign-tag.sh?ref={SHA}"
)


@pytest.mark.parametrize(
    ("name", "job_id"), [("build-release.yml", "assets"), ("build-image.yml", "image")]
)
@pytest.mark.parametrize(
    ("script", "code", "ran"),
    [
        (exact(THE_SIGN_TAG, 'echo "sign-tag $*" >> "$STUB_CALLS"\n'), 0, True),
        # Another commit, or a tag that someone else signed.
        (
            exact(THE_SIGN_TAG, 'echo "sign-tag $*" >> "$STUB_CALLS"\nexit 1\n'),
            1,
            True,
        ),
        # Without the script, whose error gh prints into its file, nothing builds.
        (exact(THE_SIGN_TAG, code=1, err="gh: Server Error (HTTP 502)\n"), 1, False),
    ],
    ids=["signed", "not signed", "an error of GitHub"],
)
def test_a_build_of_a_release_starts_with_its_signed_tag(
    tmp_path: Path, name: str, job_id: str, script: Answer, code: int, ran: bool
) -> None:
    # The script comes from the commit of the run, never from the tag that it checks.
    done = run_step(
        tmp_path,
        name,
        job_id,
        "Verify the tag before building",
        answers=[script],
        env={"TAG": "v1.2.0", "SHA": "b" * 40},
    )

    assert done.returncode == code, done.stderr
    assert done.stubbed == ([f"sign-tag verify v1.2.0 {'b' * 40}"] if ran else [])
    # Before the checkout, so that nothing of the tag has run yet.
    steps = [each.get("name") or each["uses"] for each in job(name, job_id)["steps"]]
    checkout = next(
        index for index, each in enumerate(steps) if "actions/checkout@" in each
    )
    assert steps.index("Verify the tag before building") < checkout


# The assets of a release.

HAS_THE_DRAFT = "release view v1.2.0 --repo o/r --json assets --jq .assets[].name"


@WITH_JQ
def test_the_assets_go_to_the_draft_with_their_provenance(tmp_path: Path) -> None:
    envelope = {"payload": "e30=", "payloadType": "application/vnd.in-toto+json"}
    runner = (tmp_path / "runner").as_posix()
    done = run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Attach the assets and their signed provenance to the draft",
        answers=[
            exact(HAS_THE_DRAFT),
            Answer(r"release upload v1\.2\.0 .* --clobber --repo o/r"),
        ],
        env={
            "TAG": "v1.2.0",
            "BUNDLE_PATH": f"{runner}/bundle.json",
            "ASSETS": f"{runner}/assets",
        },
        files={
            "$RUNNER_TEMP/bundle.json": json.dumps({"dsseEnvelope": envelope}),
            "$RUNNER_TEMP/assets/app-1.2.0.tar.gz": "the package",
        },
    )

    assert done.returncode == 0, done.stderr
    assets = f"{runner}/assets"
    assert done.commands == [
        HAS_THE_DRAFT,
        f"release upload v1.2.0 {assets}/app-1.2.0.tar.gz"
        f" {assets}/provenance.intoto.jsonl {assets}/provenance.sigstore.json"
        " --clobber --repo o/r",
    ]
    statement = (tmp_path / "runner/assets/provenance.intoto.jsonl").read_text()
    assert json.loads(statement) == envelope


@WITH_JQ
def test_the_draft_loses_the_assets_of_an_earlier_build_that_this_one_didnt_make(
    tmp_path: Path,
) -> None:
    # The first build had the installer of macOS and an OpenVEX document, whose
    # acceptance has ended since; the new provenance names neither, and the check of the
    # public release would fail for each.
    runner = (tmp_path / "runner").as_posix()
    done = run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Attach the assets and their signed provenance to the draft",
        answers=[
            Answer(
                re.escape("release view v1.2.0 --repo o/r --json assets --jq ") + ".*",
                json={
                    "assets": [
                        {"name": name}
                        for name in (
                            "app-1.2.0.AppImage",
                            "app-mac-1.2.0.dmg",
                            "app.openvex.json",
                            "provenance.sigstore.json",
                        )
                    ]
                },
            ),
            Answer(r"release delete-asset v1\.2\.0 \S+ --yes --repo o/r"),
            Answer(r"release upload v1\.2\.0 .* --clobber --repo o/r"),
        ],
        env={
            "TAG": "v1.2.0",
            "BUNDLE_PATH": f"{runner}/bundle.json",
            "ASSETS": f"{runner}/assets",
        },
        files={
            "$RUNNER_TEMP/bundle.json": json.dumps({"dsseEnvelope": {}}),
            "$RUNNER_TEMP/assets/app-1.2.0.AppImage": "the package",
        },
    )

    assert done.returncode == 0, done.stderr
    assert done.called("release delete-asset") == [
        "release delete-asset v1.2.0 app-mac-1.2.0.dmg --yes --repo o/r",
        "release delete-asset v1.2.0 app.openvex.json --yes --repo o/r",
    ]
    assert done.commands[-1].startswith("release upload v1.2.0 ")
    assert done.summary.splitlines() == [
        f"- removed `{name}` of an earlier build from the draft, which this build "
        "didn't make"
        for name in ("app-mac-1.2.0.dmg", "app.openvex.json")
    ]


# The key and the token of a Nextcloud app, each in an environment of its own (#530).

OPENSSL = shutil.which("openssl")
WITH_OPENSSL = pytest.mark.skipif(OPENSSL is None, reason="needs openssl")
APP_ID = "demoapp"
PYTHON3 = {"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'}
SIGN_THE_APP_ID = "Check the certificate and sign the app id"
REGISTER_THE_APP_ID = "Register the app id with its certificate"
NOT_HANDED_OVER = (
    "::error::The job sign the app id handed over no app id, certificate or signature."
)


def test_the_build_signs_no_nextcloud_app_without_the_key_of_its_environment(
    tmp_path: Path,
) -> None:
    # Without the key of the environment signing, which takes the place of the empty
    # value that release.yml passes, the release stops here, before anything signs.
    done = run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Sign the Nextcloud app",
        env={"APP_ID": APP_ID, "APP_PRIVATE_KEY": ""},
        stubs={"php": recording("php"), "openssl": recording("openssl")},
    )

    assert done.returncode == 1
    assert (
        "::error::The build got no APP_PRIVATE_KEY: set it as a secret of the"
        " environment signing, and let the job assets of release.yml pass it"
        " under secrets:"
    ) in done.stdout
    # A release has shown that GitHub takes the key of signing, and release holds no
    # copy of it any more (#530), so the error advises no revert to it.
    assert (
        " The secret of the environment takes the place of the empty value passed"
        " (decision 0114, #530)."
    ) in done.stdout
    assert "revert" not in done.stdout
    assert done.stubbed == []
    assert list(done.runner_temp.iterdir()) == []


@pytest.fixture(scope="module")
def app_keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """The key of the app with the certificate that Nextcloud issued for its id, and
    those of another app, by the names of their files."""
    assert OPENSSL
    folder = tmp_path_factory.mktemp("keys")
    for name, app_id in (("app", APP_ID), ("other", "otherapp")):
        subprocess.run(
            [
                OPENSSL,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(folder / f"{name}.key"),
                "-out",
                str(folder / f"{name}.crt"),
                "-subj",
                f"/CN={app_id}",
                "-days",
                "2",
            ],
            check=True,
            capture_output=True,
        )
    return {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}


def sign_the_app_id(
    tmp_path: Path,
    certificate: str,
    *,
    key: str,
    confirmation: str = APP_ID,
    status: str = "200",
    openssl: str = "",
) -> StepResult:
    """Runs the step of the job sign of register-app.yml, whose curl downloads the
    certificate and prints the status of the answer, or fails without one, and whose
    openssl is that of the machine or the text of a stub."""
    issued = tmp_path / "issued.crt"
    issued.write_text(certificate, encoding="utf-8", newline="\n")
    download = (
        'while (($#)); do [[ "$1" == --output ]] && out="$2"; shift; done\n'
        f'cp "{issued.as_posix()}" "$out"\n'
        + (f"printf {status}" if status else "printf 000; exit 7")
    )
    return run_step(
        tmp_path,
        "register-app.yml",
        "sign",
        SIGN_THE_APP_ID,
        env={"APP_PRIVATE_KEY": key, "CONFIRMATION": confirmation},
        stubs={
            **PYTHON3,
            "curl": recording("curl", download),
            **({"openssl": openssl} if openssl else {}),
        },
        files={"appinfo/info.xml": f"<info>\n  <id>{APP_ID}</id>\n</info>\n"},
    )


@WITH_OPENSSL
def test_the_app_id_is_signed_in_the_environment_of_the_key_alone(
    tmp_path: Path, app_keys: dict[str, str]
) -> None:
    # A job enters one environment: the key signs in signing, and the token posts in
    # appstore, so that neither job holds both, nor the key of the release app.
    sign, register = (
        job("register-app.yml", "sign"),
        job("register-app.yml", "register"),
    )
    assert sign["environment"] == {"name": "signing", "deployment": False}
    assert register["environment"] == {"name": "appstore", "deployment": False}
    assert register["needs"] == "sign"
    handed_over = ("app-id", "certificate", "signature")
    assert sign["outputs"] == {
        name: f"${{{{ steps.sign.outputs.{name} }}}}" for name in handed_over
    }
    assert {
        name: step_in(register, REGISTER_THE_APP_ID)["env"][name]
        for name in ("APP_ID", "CERTIFICATE", "SIGNATURE")
    } == {
        "APP_ID": "${{ needs.sign.outputs.app-id }}",
        "CERTIFICATE": "${{ needs.sign.outputs.certificate }}",
        "SIGNATURE": "${{ needs.sign.outputs.signature }}",
    }

    done = sign_the_app_id(tmp_path, app_keys["app.crt"], key=app_keys["app.key"])

    assert done.returncode == 0, done.stdout + done.stderr
    assert len(done.stubbed) == 1
    assert done.stubbed[0].endswith(
        f"https://raw.githubusercontent.com/nextcloud/app-certificate-requests/master/{APP_ID}/{APP_ID}.crt"
    )
    assert done.outputs["app-id"] == APP_ID
    # The certificate as it came, and the app id signed by the key that it names.
    certificate = base64.b64decode(done.outputs["certificate"]).decode()
    assert certificate == app_keys["app.crt"]
    (tmp_path / "app.crt").write_text(certificate, encoding="utf-8", newline="\n")
    (tmp_path / "app-id").write_bytes(APP_ID.encode())
    (tmp_path / "signature").write_bytes(base64.b64decode(done.outputs["signature"]))
    assert OPENSSL
    public = subprocess.run(
        [OPENSSL, "x509", "-in", str(tmp_path / "app.crt"), "-pubkey", "-noout"],
        check=True,
        capture_output=True,
    ).stdout
    (tmp_path / "app.pub").write_bytes(public)
    verified = subprocess.run(
        [
            OPENSSL,
            "dgst",
            "-sha512",
            "-verify",
            str(tmp_path / "app.pub"),
            "-signature",
            str(tmp_path / "signature"),
            str(tmp_path / "app-id"),
        ],
        capture_output=True,
        check=False,
    )
    assert verified.returncode == 0, verified.stderr
    # Neither the key nor the certificate stays on the runner.
    assert list(done.runner_temp.iterdir()) == []


@WITH_OPENSSL
def test_a_key_that_the_certificate_doesnt_name_signs_nothing(
    tmp_path: Path, app_keys: dict[str, str]
) -> None:
    done = sign_the_app_id(tmp_path, app_keys["app.crt"], key=app_keys["other.key"])

    assert done.returncode == 1
    assert (
        f"::error::APP_PRIVATE_KEY is not the key of the certificate of {APP_ID}."
        in done.stdout
    )
    assert done.outputs == {}
    assert list(done.runner_temp.iterdir()) == []


@WITH_OPENSSL
def test_a_certificate_of_another_app_signs_nothing(
    tmp_path: Path, app_keys: dict[str, str]
) -> None:
    done = sign_the_app_id(tmp_path, app_keys["other.crt"], key=app_keys["other.key"])

    assert done.returncode == 1
    assert "is not one of demoapp: subject=" in done.stdout
    assert done.outputs == {}
    assert list(done.runner_temp.iterdir()) == []


@WITH_OPENSSL
@pytest.mark.parametrize(
    ("status", "error"),
    [
        ("404", f"::error::Nextcloud has issued no certificate for {APP_ID} yet: "),
        ("503", f"::error::GitHub didn't give the certificate of {APP_ID} from "),
        ("", f"::error::GitHub didn't give the certificate of {APP_ID} from "),
    ],
)
def test_a_certificate_that_isnt_there_is_named(
    tmp_path: Path, app_keys: dict[str, str], status: str, error: str
) -> None:
    done = sign_the_app_id(
        tmp_path, "404: Not Found", key=app_keys["app.key"], status=status
    )

    assert done.returncode == 1
    assert error in done.stdout
    assert ("(no answer)" in done.stdout) == (status == "")
    assert done.outputs == {}
    assert list(done.runner_temp.iterdir()) == []


@WITH_OPENSSL
def test_an_expired_certificate_signs_nothing(
    tmp_path: Path, app_keys: dict[str, str]
) -> None:
    openssl = (
        'if [[ "$*" == *-checkend* ]]; then echo "Certificate will expire"; exit 1; fi\n'
        f'exec "{Path(str(OPENSSL)).as_posix()}" "$@"'
    )
    done = sign_the_app_id(
        tmp_path, app_keys["app.crt"], key=app_keys["app.key"], openssl=openssl
    )

    assert done.returncode == 1
    assert f"::error::The certificate of {APP_ID} in " in done.stdout
    assert done.outputs == {}


@pytest.mark.parametrize(
    ("key", "confirmation", "error"),
    [
        (
            "",
            APP_ID,
            "::error::The environment signing needs the secret APP_PRIVATE_KEY.",
        ),
        ("a key", "otherapp", f"::error::Confirm with the id of the app, {APP_ID}."),
    ],
)
def test_no_app_id_is_signed_without_the_key_or_the_confirmation(
    tmp_path: Path, key: str, confirmation: str, error: str
) -> None:
    done = sign_the_app_id(tmp_path, "", key=key, confirmation=confirmation)

    assert done.returncode == 1
    assert error in done.stdout
    assert done.stubbed == []
    assert done.outputs == {}


def register_the_app_id(
    tmp_path: Path, answer: str = "", **env: str
) -> tuple[StepResult, Path]:
    """Runs the step of the job register of register-app.yml, whose curl keeps the
    request that it posts, and then does what answer says."""
    request = tmp_path / "request.json"
    post = (
        'while (($#)); do [[ "$1" == --data-binary ]] && body="${2#@}"; shift; done\n'
        f'cp "$body" "{request.as_posix()}"\n{answer}'
    )
    done = run_step(
        tmp_path,
        "register-app.yml",
        "register",
        REGISTER_THE_APP_ID,
        env=env,
        stubs={"curl": recording("curl", post)},
    )
    return done, request


@WITH_JQ
@WITH_OPENSSL
def test_the_app_store_gets_the_certificate_with_the_signed_app_id(
    tmp_path: Path,
) -> None:
    certificate = "-----BEGIN CERTIFICATE-----\nMIIBdemo\n-----END CERTIFICATE-----\n"
    done, request = register_the_app_id(
        tmp_path,
        APPSTORE_TOKEN="the token",
        APP_ID=APP_ID,
        CERTIFICATE=base64.b64encode(certificate.encode()).decode(),
        SIGNATURE="c2lnbmVk",
    )

    assert done.returncode == 0, done.stdout + done.stderr
    runner = done.runner_temp.as_posix()
    assert done.stubbed == [
        "curl --fail-with-body --silent --show-error --request POST"
        " --header Authorization: Token the token"
        " --header Content-Type: application/json"
        f" --data-binary @{runner}/request.json https://apps.nextcloud.com/api/v1/apps"
    ]
    assert json.loads(request.read_text(encoding="utf-8")) == {
        "certificate": certificate,
        "signature": "c2lnbmVk",
    }
    assert f"Registered {APP_ID} in the Nextcloud App Store." in done.summary
    assert list(done.runner_temp.iterdir()) == []


@WITH_JQ
@WITH_OPENSSL
def test_a_registration_that_the_app_store_refuses_says_what_to_do(
    tmp_path: Path,
) -> None:
    done, _ = register_the_app_id(
        tmp_path,
        'echo \'{"detail":"Invalid token."}\'\n'
        'echo "curl: (22) The requested URL returned error: 401" >&2\nexit 22',
        APPSTORE_TOKEN="the token",
        APP_ID=APP_ID,
        CERTIFICATE="Y2VydGlmaWNhdGU=",
        SIGNATURE="c2lnbmVk",
    )

    assert done.returncode == 1
    assert '{"detail":"Invalid token."}' in done.stdout
    assert f"::error::The App Store didn't register {APP_ID}" in done.stdout
    assert done.summary == ""
    assert list(done.runner_temp.iterdir()) == []


@pytest.mark.parametrize(
    ("missing", "error"),
    [
        (
            "APPSTORE_TOKEN",
            "::error::The environment appstore needs the secret APPSTORE_TOKEN.",
        ),
        ("APP_ID", NOT_HANDED_OVER),
        ("CERTIFICATE", NOT_HANDED_OVER),
        ("SIGNATURE", NOT_HANDED_OVER),
    ],
)
def test_nothing_is_registered_without_the_token_or_all_that_the_key_signed(
    tmp_path: Path, missing: str, error: str
) -> None:
    # GitHub hands on no output of a job that it takes for a secret: it arrives empty.
    env = {
        "APPSTORE_TOKEN": "the token",
        "APP_ID": APP_ID,
        "CERTIFICATE": "Y2VydGlmaWNhdGU=",
        "SIGNATURE": "c2lnbmVk",
    }
    done, request = register_the_app_id(tmp_path, **{**env, missing: ""})

    assert done.returncode == 1
    assert error in done.stdout
    assert done.stubbed == []
    assert not request.exists()


# A beta of a Nextcloud app reaches the App Store with its own version, never in the
# place of the last release (#635): the App Store takes the version of a release from
# the appinfo/info.xml in its package and updates a release of that version.

INFO_XML = """\
<?xml version="1.0" encoding="UTF-8"?>
<info xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
\t<id>demoapp</id>
\t<name>Démo</name>
\t<!-- The version that release-please writes. -->
\t<version>1.4.0</version>
\t<dependencies>
\t\t<php min-version="8.2"/>
\t\t<nextcloud min-version="31" max-version="33"/>
\t</dependencies>
</info>
"""
# The info.xml of the package, which the build unpacks to sign it.
UNPACKED_INFO_XML = f"$RUNNER_TEMP/signing/{APP_ID}/appinfo/info.xml"
WRITE_THE_VERSION = "Write the version of the release into the Nextcloud app"
CHECK_THE_VERSION = "Check the version of the signed Nextcloud app"
SUBMIT_THE_PACKAGE = "Submit the signed package of the public release"
APP_BETA = "1.5.0-beta.1"


def info_xml(version: str) -> str:
    """The info.xml of the app at the version."""
    return INFO_XML.replace("<version>1.4.0</version>", f"<version>{version}</version>")


def app_package(info: str | None) -> bytes:
    """The package of the app, as krankerl and the signing pack it: a tar.gz with the
    folder of its id, and the info.xml unless it is None."""
    data = io.BytesIO()
    files = {f"{APP_ID}/lib/Application.php": "<?php\n"}
    if info is not None:
        files[f"{APP_ID}/appinfo/info.xml"] = info
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        for name, text in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(text.encode())
            archive.addfile(member, io.BytesIO(text.encode()))
    return data.getvalue()


def write_the_version(tmp_path: Path, version: str, info: str = INFO_XML) -> StepResult:
    """Runs the step of the build that writes the version of the release into the
    unpacked package and the checkout, which both have the info.xml of the tag."""
    return run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        WRITE_THE_VERSION,
        env={"APP_ID": APP_ID, "VERSION": version},
        stubs=PYTHON3,
        files={"appinfo/info.xml": info, UNPACKED_INFO_XML: info},
    )


@pytest.mark.parametrize(
    "version",
    [
        # A beta of main, whose info.xml still has the version of the last release.
        APP_BETA,
        # A release, whose version release-please has written into the info.xml.
        "1.4.0",
    ],
)
def test_the_package_of_a_nextcloud_app_has_the_version_of_its_release(
    tmp_path: Path, version: str
) -> None:
    done = write_the_version(tmp_path, version)

    assert done.returncode == 0, done.stdout + done.stderr
    # Only the version changes, before the signature covers it, and in the checkout
    # too, which the project's own check of its signed package may compare with it.
    for written in (
        done.workspace / "appinfo/info.xml",
        done.runner_temp / f"signing/{APP_ID}/appinfo/info.xml",
    ):
        assert written.read_bytes() == info_xml(version).encode()


@pytest.mark.parametrize(
    "info",
    [
        INFO_XML.replace("\t<version>1.4.0</version>\n", ""),
        INFO_XML.replace("</info>", "\t<version>1.4.0</version>\n</info>"),
        INFO_XML.replace("<version>1.4.0</version>", "<version>1.4.0"),
    ],
    ids=["without a version", "with two versions", "not XML"],
)
def test_no_nextcloud_app_is_signed_whose_version_cant_be_written(
    tmp_path: Path, info: str
) -> None:
    done = write_the_version(tmp_path, APP_BETA, info)

    assert done.returncode == 1
    assert (
        f"::error::The appinfo/info.xml of {APP_ID} has no single version that the"
        f" build can set to {APP_BETA}, so the App Store would take its package for"
        " another release (#635)."
    ) in done.stdout
    assert (done.workspace / "appinfo/info.xml").read_text(encoding="utf-8") == info


def check_the_version(tmp_path: Path, info: str | None) -> StepResult:
    """Runs the check of the build after the signing, of the package with the info.xml,
    for the beta."""
    assets = tmp_path / "runner/assets"
    assets.mkdir(parents=True)
    (assets / f"{APP_ID}.tar.gz").write_bytes(app_package(info))
    return run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        CHECK_THE_VERSION,
        env={"APP_ID": APP_ID, "VERSION": APP_BETA, "ASSETS": assets.as_posix()},
        stubs=PYTHON3,
    )


def test_the_signed_package_of_a_nextcloud_app_has_the_version_of_its_release(
    tmp_path: Path,
) -> None:
    done = check_the_version(tmp_path, info_xml(APP_BETA))

    assert done.returncode == 0, done.stdout + done.stderr
    assert "::error::" not in done.stdout


@pytest.mark.parametrize(
    ("info", "found"),
    [(INFO_XML, "1.4.0"), (None, "none"), ("<info>", "none")],
    ids=["of the last release", "without an info.xml", "not XML"],
)
def test_no_signed_package_of_another_version_becomes_a_release(
    tmp_path: Path, info: str | None, found: str
) -> None:
    done = check_the_version(tmp_path, info)

    assert done.returncode == 1
    assert (
        f"::error::The appinfo/info.xml in {APP_ID}.tar.gz has the version {found},"
        f" not {APP_BETA}, so the App Store would take the package for another release"
        " (#635)."
    ) in done.stdout


def submit_the_package(
    tmp_path: Path, tag: str, info: str | None
) -> tuple[StepResult, Path]:
    """Runs the delivery to the App Store of the release of the tag, in the checkout of
    the tag, whose info.xml still says 1.4.0 for a beta, with the package that the
    release attaches, and returns its result and the request that curl posts."""
    checkout = tmp_path / "checkout"
    (checkout / "appinfo").mkdir(parents=True)
    (checkout / "appinfo/info.xml").write_text(INFO_XML, encoding="utf-8", newline="\n")
    # What gh release download brings.
    (checkout / f"{APP_ID}.tar.gz").write_bytes(app_package(info))
    (checkout / f"{APP_ID}.tar.gz.sig").write_bytes(b"signed")
    request = tmp_path / "request.json"
    post = (
        'while (($#)); do [[ "$1" == --data-binary ]] && body="${2#@}"; shift; done\n'
        f'cp "$body" "{request.as_posix()}"'
    )
    done = run_step(
        tmp_path,
        "release.yml",
        "nextcloud-appstore",
        SUBMIT_THE_PACKAGE,
        answers=[
            exact(
                f"release download {tag} --repo o/r --pattern {APP_ID}.tar.gz"
                f" --pattern {APP_ID}.tar.gz.sig"
            )
        ],
        env={"APPSTORE_TOKEN": "the token", "GH_TOKEN": "a token", "TAG": tag},
        stubs={
            **PYTHON3,
            "curl": recording("curl", post),
            "openssl": recording("openssl", "printf c2lnbmVk"),
        },
        workspace=checkout,
    )
    return done, request


@WITH_JQ
@pytest.mark.parametrize(
    ("version", "offered"),
    [
        (
            APP_BETA,
            f"The App Store offers {APP_ID} {APP_BETA} only to servers on the beta"
            " channel of Nextcloud.",
        ),
        ("1.4.0", f"The App Store offers {APP_ID} 1.4.0 to every server it fits."),
    ],
)
def test_the_app_store_gets_a_package_of_the_version_of_its_tag(
    tmp_path: Path, version: str, offered: str
) -> None:
    tag = f"v{version}"
    done, request = submit_the_package(tmp_path, tag, info_xml(version))

    assert done.returncode == 0, done.stdout + done.stderr
    # A beta is no nightly: the pre-release identifier of its version marks it.
    assert json.loads(request.read_text(encoding="utf-8")) == {
        "download": f"https://github.com/o/r/releases/download/{tag}/{APP_ID}.tar.gz",
        "signature": "c2lnbmVk",
        "nightly": False,
    }
    assert offered in done.summary


@pytest.mark.parametrize(
    ("info", "found"),
    [(INFO_XML, "1.4.0"), (None, "none")],
    ids=["of the last release", "without an info.xml"],
)
def test_the_app_store_gets_no_package_of_another_version_than_its_tag(
    tmp_path: Path, info: str | None, found: str
) -> None:
    # A beta whose package still says the last release would replace that release
    # for every user, as the App Store updates the release of the same version.
    done, request = submit_the_package(tmp_path, f"v{APP_BETA}", info)

    assert done.returncode == 1
    assert (
        f"::error::The appinfo/info.xml in {APP_ID}.tar.gz has the version {found},"
        f" not {APP_BETA}, so the App Store would take the package for another release"
        " (#635)."
    ) in done.stdout
    assert not [call for call in done.stubbed if call.startswith("curl ")]
    assert not request.exists()


@pytest.mark.parametrize("tool", ["blueprint.py", ".github/blueprint.py"])
def test_the_notes_of_a_release_are_its_section_of_the_changelog(
    tmp_path: Path, tool: str
) -> None:
    done = run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Write the notes, the section of the changelog with every pull request",
        answers=[
            exact("release view v1.2.0 --repo o/r --json body --jq .body", "* #12\n"),
            Answer(r"release edit v1\.2\.0 --repo o/r --notes-file \S+/notes\.md"),
        ],
        env={"TAG": "v1.2.0", "VERSION": "1.2.0"},
        stubs={"python3": recording("python3", 'echo "The section of 1.2.0"')},
        files={".github/blueprint.py": ""} if tool.startswith(".github") else {},
    )

    assert done.returncode == 0, done.stderr
    runner = done.runner_temp.as_posix()
    assert done.stubbed == [
        f"python3 {tool} changelog notes 1.2.0 CHANGELOG.md {runner}/pull-requests.md"
    ]
    assert (done.runner_temp / "pull-requests.md").read_text() == "* #12\n"
    assert done.read_by("release edit", "--notes-file") == ["The section of 1.2.0\n"]


# The bots of pictures, which keep one pull request of their own.

PICTURE_BOTS = [
    pytest.param(
        "docs-pictures.yml",
        "Open, update or close the pull request of the pictures",
        "bot/pictures",
        "docs: renew the pictures",
        id="docs-pictures",
    ),
    pytest.param(
        "screenshot-bot.yml",
        "Open, update or close the pull request of the screenshots",
        "bot/screenshots",
        "docs: update the screenshots",
        id="screenshots",
    ),
]
# How the bots ask GitHub what main changed since the commit that was rendered, and
# two answers: no change, and one of a picture of the pull request.
COMPARED = "{behind_by, files: [.files[]? | {filename, previous_filename}]}"
NO_CHANGE = '{"behind_by":0,"files":[]}\n'
MERGED = '{"behind_by":0,"files":[{"filename":"docs/images/a.gif"}]}\n'
# The tool of the bots: whether main changed a file of the pull request meanwhile, two
# commits for the pictures, the JSON of each part's commit, and the report.
PICTURE_TOOL = recording(
    "python3",
    """case "$*" in
  *"screenshots overtaken"*) echo "main changed none of them."; exit 3 ;;
  *"screenshots parts"*) echo 2 ;;
  *"screenshots commit"*) echo "{\\"part\\": \\"${!#}\\"}" ;;
  *"screenshots report"*) echo "The report" ;;
  *" auto-merge "*) echo "merges as it says" ;;
esac""",
)
# The start of the branch bot, whose event a new head of an open pull request isn't.
START_BRANCH_BOT = (
    "api --method POST repos/o/r/actions/workflows/update-branches.yml/dispatches"
    " -f ref=main"
)


@pytest.mark.parametrize(("name", "title", "branch", "headline"), PICTURE_BOTS)
@pytest.mark.parametrize("open_number", ["4", ""])
def test_a_picture_bot_closes_its_pull_request_once_main_looks_as_rendered(
    tmp_path: Path,
    name: str,
    title: str,
    branch: str,
    headline: str,
    open_number: str,
) -> None:
    done = run_step(
        tmp_path,
        name,
        "pull-request",
        title,
        answers=[
            Answer(rf"pr list --head {branch} --state open .*", f"{open_number}\n"),
            Answer(r"pr close 4 --delete-branch --comment .*"),
        ],
        env={
            "GH_TOKEN": "app-token",
            "APP_SLUG": "the-app",
            "STALE": "false",
            "SHA": SHA,
        },
    )

    assert done.returncode == 0, done.stderr
    assert done.called("pr close") == (
        [
            "pr close 4 --delete-branch --comment"
            f" `main` looks as rendered without this pull request: {RUN_URL}"
        ]
        if open_number
        else []
    )
    assert ("closed #4" in done.summary) == bool(open_number)
    assert len(done.calls) == 1 + bool(open_number)


@pytest.mark.parametrize(("name", "title", "branch", "headline"), PICTURE_BOTS)
@pytest.mark.parametrize("open_number", ["4", ""])
def test_a_picture_bot_commits_on_a_branch_of_its_own_and_merges_itself(
    tmp_path: Path,
    name: str,
    title: str,
    branch: str,
    headline: str,
    open_number: str,
) -> None:
    scratch = f"{branch}-next"
    done = run_step(
        tmp_path,
        name,
        "pull-request",
        title,
        answers=[
            Answer(rf"pr list --head {branch} --state open .*", f"{open_number}\n"),
            exact(f"api repos/o/r/compare/{SHA}...main --jq {COMPARED}", NO_CHANGE),
            # A scratch branch that a failed run left behind, and the branch of the
            # pull request, which exists while it is open.
            exact(f"api repos/o/r/git/ref/heads/{scratch}", "{}"),
            exact(
                f"api repos/o/r/git/ref/heads/{branch}",
                "{}" if open_number else "",
                code=0 if open_number else 1,
                err="" if open_number else "gh: Not Found (HTTP 404)",
            ),
            Answer(r"api --method (POST|PATCH|DELETE) repos/o/r/git/refs.*"),
            exact("api users/the-app[bot] --jq .id", "123\n"),
            Answer(r"api graphql --input \S+/commit\.json --jq .*", "c1\n", once=True),
            Answer(r"api graphql --input \S+/commit\.json --jq .*", "c2\n"),
            Answer(
                rf"pr create --base main --head {branch} --title {headline}"
                r" --body-file \S+/body\.md",
                "https://github.com/o/r/pull/8\n",
            ),
            Answer(rf"pr edit 4 --title {headline} --body-file \S+/body\.md"),
            exact(START_BRANCH_BOT),
        ],
        env={
            "GH_TOKEN": "app-token",
            "APP_SLUG": "the-app",
            "STALE": "true",
            "SHA": SHA,
        },
        stubs={"python3": PICTURE_TOOL},
    )

    assert done.returncode == 0, done.stderr
    number = open_number or "8"
    refs = [call for call in done.commands if "/git/refs" in call]
    moved = (
        f"api --method PATCH repos/o/r/git/refs/heads/{branch} -f sha=c2 -F force=true"
        if open_number
        else f"api --method POST repos/o/r/git/refs -f ref=refs/heads/{branch} -f sha=c2"
    )
    # The scratch branch starts anew from the commit that was rendered, takes the
    # commits, and the branch of the pull request moves to the last one in one step.
    assert refs == [
        f"api --method DELETE repos/o/r/git/refs/heads/{scratch}",
        f"api --method POST repos/o/r/git/refs -f ref=refs/heads/{scratch} -f sha={SHA}",
        moved,
        f"api --method DELETE repos/o/r/git/refs/heads/{scratch}",
    ]
    # One commit for each part, the second on the first.
    assert done.read_by("api graphql", "--input") == [
        '{"part": "1"}\n',
        '{"part": "2"}\n',
    ]
    commits = "\n".join(done.stubbed)
    assert f"--head {SHA} --headline {headline}" in commits
    assert f"--head c1 --headline {headline}" in commits
    assert (
        "Signed-off-by: the-app[bot] <123+the-app[bot]@users.noreply.github.com>"
        in commits
    )
    assert bool(done.called("pr create")) == (not open_number)
    assert bool(done.called("pr edit")) == bool(open_number)
    assert done.read_by("pr (create|edit)", "--body-file") == ["The report\n"]
    # The tool turns auto-merge on once, which starts the branch bot; a new head of a
    # pull request that has it starts nothing, so the bot does.
    assert f"python3 blueprint.py --repo o/r auto-merge {number} --app the-app" in (
        done.stubbed
    )
    assert not done.called("pr merge")
    assert (done.commands[-1] == START_BRANCH_BOT) is bool(open_number)
    assert (
        f"#{number} from {branch}, has the commit c2, and merges as it says."
        in done.summary
    )
    assert "python3 blueprint.py --repo o/r screenshots parts" in commits
    # It asked first whether main changed a file of the pull request meanwhile.
    assert done.commands[1] == f"api repos/o/r/compare/{SHA}...main --jq {COMPARED}"
    assert "screenshots overtaken" in done.stubbed[0]
    assert "--compared" in done.stubbed[0]
    assert "main changed none of them." in done.summary


@pytest.mark.parametrize(("name", "title", "branch", "headline"), PICTURE_BOTS)
@pytest.mark.parametrize("open_number", ["4", ""])
def test_a_picture_bot_renders_main_anew_when_main_changed_its_files_meanwhile(
    tmp_path: Path,
    name: str,
    title: str,
    branch: str,
    headline: str,
    open_number: str,
) -> None:
    # paperless-unified-search#316: the render of a release ran while the pull request
    # before it merged with the same pictures, and the bot opened one from the commit
    # of the release, which conflicted. Now the bot starts a run that renders main
    # anew, and leaves the branch and the pull request as they are.
    dispatch = f"api --method POST repos/o/r/actions/workflows/{name}/dispatches"
    done = run_step(
        tmp_path,
        name,
        "pull-request",
        title,
        answers=[
            Answer(rf"pr list --head {branch} --state open .*", f"{open_number}\n"),
            exact(f"api repos/o/r/compare/{SHA}...main --jq {COMPARED}", MERGED),
            exact(f"{dispatch} -f ref=main"),
        ],
        env={
            "GH_TOKEN": "app-token",
            "APP_SLUG": "the-app",
            "STALE": "true",
            "SHA": SHA,
        },
        stubs={
            "python3": recording(
                "python3", 'echo "main changed a.gif since the commit."; exit 0'
            )
        },
    )

    assert done.returncode == 0, done.stderr
    assert done.commands[1:] == [
        f"api repos/o/r/compare/{SHA}...main --jq {COMPARED}",
        f"{dispatch} -f ref=main",
    ]
    assert "main changed a.gif since the commit." in done.summary
    assert "renders main anew" in done.summary


@pytest.mark.parametrize("status", [1, 2])
@pytest.mark.parametrize(("name", "title", "branch", "headline"), PICTURE_BOTS)
def test_a_picture_bot_fails_when_its_tool_cant_tell_whether_main_moved(
    tmp_path: Path, name: str, title: str, branch: str, headline: str, status: int
) -> None:
    done = run_step(
        tmp_path,
        name,
        "pull-request",
        title,
        answers=[
            Answer(rf"pr list --head {branch} --state open .*", "\n"),
            exact(f"api repos/o/r/compare/{SHA}...main --jq {COMPARED}", NO_CHANGE),
        ],
        env={
            "GH_TOKEN": "app-token",
            "APP_SLUG": "the-app",
            "STALE": "true",
            "SHA": SHA,
        },
        # An error that the tool does not catch exits 1, which is no answer either.
        stubs={"python3": recording("python3", f"exit {status}")},
    )

    assert done.returncode == 1
    assert len(done.calls) == 2


@pytest.mark.parametrize(
    ("name", "step_name"),
    [
        (
            "docs-pictures.yml",
            "Check that main has the commit that the job render names",
        ),
        (
            "screenshot-bot.yml",
            "Check that main has the commit that the job start names",
        ),
    ],
)
@pytest.mark.parametrize(
    ("sha", "answer", "passes"),
    [
        (SHA, Answer(r"api .*", "0\n"), True),
        # A commit of another branch, and one that GitHub doesn't know or tell.
        (SHA, Answer(r"api .*", "2\n"), False),
        (SHA, Answer(r"api .*", err="gh: Not Found (HTTP 404)\n", code=1), False),
        (SHA, Answer(r"api .*", page=502), False),
        # What a render wrote that ran the code of the project is no address of the API.
        ("main", Answer(r"api .*", "0\n"), False),
        ("", Answer(r"api .*", "0\n"), False),
        (f"{SHA}\nmain", Answer(r"api .*", "0\n"), False),
    ],
    ids=["main", "a branch", "unknown", "an outage", "a name", "none", "two lines"],
)
def test_a_picture_bot_commits_only_on_a_commit_of_main(
    tmp_path: Path, name: str, step_name: str, sha: str, answer: Answer, passes: bool
) -> None:
    done = run_step(
        tmp_path, name, "pull-request", step_name, answers=[answer], env={"SHA": sha}
    )

    assert (done.returncode == 0) is passes, done.stderr
    # It says what it found wrong, without a word of what the render wrote.
    said = "::error::GitHub doesn't say that main has the commit that the job "
    assert done.stdout.startswith(said) is not passes
    assert done.commands == (
        [f"api repos/o/r/compare/{SHA}...main --jq .behind_by"] if sha == SHA else []
    )


# The bots that keep one pull request, each with its workflow, its step and its branch.
OWN_PULL_REQUEST = {
    "bot/pictures": (
        "docs-pictures.yml",
        "Open, update or close the pull request of the pictures",
    ),
    "bot/screenshots": (
        "screenshot-bot.yml",
        "Open, update or close the pull request of the screenshots",
    ),
    "bot/diagrams": (
        "diagrams.yml",
        "Open, update or close the pull request of the diagrams",
    ),
    "bot/issue-assistant": (
        "sync-issue-assistant.yml",
        "Open, update or close the pull request of the release",
    ),
}


@WITH_JQ
@pytest.mark.parametrize("branch", OWN_PULL_REQUEST)
@pytest.mark.parametrize("own", [True, False])
def test_a_bot_takes_only_its_own_pull_request(
    tmp_path: Path, branch: str, own: bool
) -> None:
    name, title = OWN_PULL_REQUEST[branch]
    about = {"title": "The same title", "mergeable": "MERGEABLE"}
    done = run_step(
        tmp_path,
        name,
        "pull-request",
        title,
        answers=[
            Answer(
                rf"pr list --head {branch} --state open .*",
                json=[
                    # From a fork's branch of the same name, and of a person.
                    {
                        "number": 3,
                        "isCrossRepository": True,
                        "author": {"login": "app/the-app"},
                        **about,
                    },
                    {
                        "number": 4,
                        "isCrossRepository": False,
                        "author": {"login": "someone"},
                        **about,
                    },
                    *(
                        [
                            {
                                "number": 5,
                                "isCrossRepository": False,
                                "author": {"login": "app/the-app"},
                                **about,
                            }
                        ]
                        if own
                        else []
                    ),
                ],
            ),
            Answer(r"pr close 5 .*"),
        ],
        env={
            "GH_TOKEN": "app-token",
            "APP_SLUG": "the-app",
            # Nothing changed, so each closes its own pull request.
            "STALE": "false",
            "CHANGED": "false",
            "TAG": "v1.3.1",
            "URL": RUN_URL,
            "SHA": SHA,
        },
    )

    assert done.returncode == 0, done.stderr
    assert [call.split(" --")[0] for call in done.called("pr ")[1:]] == (
        ["pr close 5"] if own else []
    )


# The bots that open, keep and close an issue or comment.


@pytest.mark.parametrize(
    ("exit_code", "open_number", "call"),
    [
        ("0", "", None),
        (
            "0",
            "9",
            "issue close 9 --comment The weekly check finds no broken link any more.",
        ),
        ("2", "9", "issue edit 9 --body-file "),
        (
            "2",
            "",
            "issue create --title Broken links in the documentation --label documentation --body-file ",
        ),
    ],
)
def test_the_link_check_keeps_one_issue_of_broken_links(
    tmp_path: Path, exit_code: str, open_number: str, call: str | None
) -> None:
    # The check, which reaches every host that the documents link to, only reads; a
    # job of its own after the weekly run writes the issue, and blocks every host but
    # GitHub's.
    assert job("links.yml", "links")["permissions"] == {"contents": "read"}
    assert job("links.yml", "links")["outputs"] == {
        "exit-code": "${{ steps.lychee.outputs.exit_code }}"
    }
    kept = step("links.yml", "links", "Keep the report of the broken links")
    assert kept["if"] == (
        "github.event_name == 'schedule' && steps.lychee.outputs.exit_code != '0'"
    )
    assert kept["uses"].startswith("actions/upload-artifact@")
    assert kept["with"]["name"] == "links"
    assert kept["with"]["path"] == "${{ runner.temp }}/links.md"
    issue = job("links.yml", "issue")
    assert issue["needs"] == "links"
    assert issue["if"] == "github.event_name == 'schedule'"
    assert issue["permissions"] == {"issues": "write"}
    taken = step("links.yml", "issue", "Take the report of the broken links")
    assert taken["if"] == "needs.links.outputs.exit-code != '0'"
    assert taken["with"] == {"name": "links", "path": "${{ runner.temp }}"}
    report = step("links.yml", "issue", "Keep the issue of broken links current")
    assert "if" not in report
    assert report["env"]["EXIT_CODE"] == "${{ needs.links.outputs.exit-code }}"
    assert report["env"]["REPORT"] == "${{ runner.temp }}/links.md"

    done = run_step(
        tmp_path,
        "links.yml",
        "issue",
        "Keep the issue of broken links current",
        answers=[
            Answer(OPEN_ISSUES, f"{open_number}\n"),
            Answer(r"issue (close|edit|create) .*"),
        ],
        env={"EXIT_CODE": exit_code, "URL": RUN_URL},
        files={"$RUNNER_TEMP/links.md": "- [404] https://example.com/gone\n"},
    )

    assert done.returncode == 0, done.stderr
    changed = done.called("issue (close|edit|create)")
    assert len(changed) == (call is not None)
    if call:
        assert changed[0].startswith(call)
    if exit_code != "0":
        assert done.read_by("issue", "--body-file") == [
            "The weekly link check found broken links. Fix them, or list them in"
            " .lycheeignore with the reason.\n\n- [404] https://example.com/gone\n"
        ]


def test_a_long_report_of_broken_links_fits_into_its_issue(tmp_path: Path) -> None:
    # GitHub refuses a text of more than 65,536 characters, as of a site that is down
    # with hundreds of links to it, and the run failed without any issue.
    line = f"- [ERROR] https://example.com/{'ü' * 40} | Failed: the site is down\n"
    done = run_step(
        tmp_path,
        "links.yml",
        "issue",
        "Keep the issue of broken links current",
        answers=[Answer(OPEN_ISSUES, "\n"), Answer(r"issue create .*")],
        env={"EXIT_CODE": "2", "URL": RUN_URL},
        files={"$RUNNER_TEMP/links.md": line * 1000},
    )

    assert done.returncode == 0, done.stderr
    [body] = done.read_by("issue create", "--body-file")
    assert len(body) < 65_536
    end = (
        "\nThe report is longer than an issue may be: the summary of"
        f" [the run]({RUN_URL}) has the rest.\n"
    )
    assert body.endswith(line + end)
    assert body.count(line) > 400


# The bots that keep one open issue and find it by its title, each with its step and the
# variables with which it closes that issue.
KEEPS_AN_ISSUE = {
    "diagrams.yml": (
        "report",
        "Keep the issue of the diagram bot current",
        {"FAILED": "false"},
    ),
    "links.yml": (
        "issue",
        "Keep the issue of broken links current",
        {"EXIT_CODE": "0"},
    ),
    "newest-node.yml": (
        "report",
        "Keep the issue of the newest Node current",
        {"RESULT": "success", "VERSION": "v26.1.0"},
    ),
    "newest-php.yml": (
        "report",
        "Keep the issue of the newest and the oldest PHP current",
        {
            "NEWEST": "success",
            "NEWEST_PHP": "8.6.0",
            "OLDEST": "success",
            "OLDEST_PHP": "8.2",
            "PHPUNIT": "11.5.58",
        },
    ),
    "newest-python.yml": (
        "report",
        "Keep the issue of the newest Python current",
        {"RESULT": "success", "VERSION": "3.15.1"},
    ),
    "next-runner.yml": (
        "report",
        "Keep the issue of the next runner current",
        {"RESULT": "success", "RUNNER": "ubuntu-26.04"},
    ),
    "after-checks.yml": (
        "fixes",
        "Keep the issue of the fix bot of main current",
        {"STATUS": "success"},
    ),
}
ISSUE_FILTER = re.compile(r"gh issue list\b|/issues\?")


@WITH_JQ
@pytest.mark.parametrize("name", KEEPS_AN_ISSUE)
@pytest.mark.parametrize(
    ("opener", "own"),
    [
        # A bot, whichever it was, and a person who belongs to the repository.
        ({"user": {"type": "Bot"}, "author_association": "NONE"}, True),
        ({"user": {"type": "User"}, "author_association": "OWNER"}, True),
        ({"user": {"type": "User"}, "author_association": "MEMBER"}, True),
        ({"user": {"type": "User"}, "author_association": "COLLABORATOR"}, True),
        # Anybody else, whose issue stays as it is.
        ({"user": {"type": "User"}, "author_association": "NONE"}, False),
        ({"user": {"type": "User"}, "author_association": "CONTRIBUTOR"}, False),
    ],
)
def test_a_bot_takes_only_an_issue_of_its_own(
    tmp_path: Path, name: str, opener: dict[str, Any], own: bool
) -> None:
    job_id, title, passes = KEEPS_AN_ISSUE[name]
    named = step(name, job_id, title)["env"]["TITLE"]
    done = run_step(
        tmp_path,
        name,
        job_id,
        title,
        answers=[
            Answer(
                OPEN_ISSUES,
                json=[
                    {"number": 9, "title": f"{named}?", "user": {"type": "Bot"}},
                    {
                        "number": 8,
                        "title": named,
                        "user": {"type": "Bot"},
                        "pull_request": {},
                    },
                    {"number": 7, "title": named, **opener},
                ],
            ),
            Answer(r"issue close 7 .*"),
        ],
        env={**passes, "URL": RUN_URL},
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called("issue close 7")) == own
    assert len(done.calls) == 1 + own


def test_every_bot_finds_its_issue_by_the_same_filter() -> None:
    # By the list of the open issues, which has an issue as soon as it is open, where the
    # search of GitHub finds it later, and by its author as well as its title.
    filters = set()
    found: dict[str, list[str]] = {}
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        parsed = parse(path.read_text(encoding="utf-8"))
        for settings in parsed["jobs"].values():
            for each in settings.get("steps", []):
                script = str(each.get("run", ""))
                if not ISSUE_FILTER.search(script):
                    continue
                assert "gh issue list" not in script, (path.name, each["name"])
                assert script.count("/issues?") == script.count('--jq "$OWN_ISSUE"')
                assert each["env"]["TITLE"]
                assert '--title "$TITLE"' in script, (path.name, each["name"])
                filters.add(parsed["env"]["OWN_ISSUE"])
                found.setdefault(path.name, []).append(each["name"])
    assert len(filters) == 1
    assert {name: steps[-1] for name, steps in found.items()} == {
        name: title for name, (_, title, _) in KEEPS_AN_ISSUE.items()
    }


# A job without a status function in its condition, such as !cancelled(), which GitHub
# then skips behind any job that was skipped or failed, however far above it, also when
# the job between them ran all the same.
STATUS_FUNCTION = re.compile(r"\b(?:always|cancelled|failure|success)\(\)")
# The jobs that need no function of their own, with the reason.
SKIPPED_WITH_THE_JOBS_ABOVE = {
    # The job publish takes no release without the job assets.
    "release.yml": {"pypi", "npm", "ghcr", "nextcloud-appstore", "github-action"},
}


def silenced_jobs(parsed: Mapping[str, Any]) -> set[str]:
    """The jobs of a workflow that a job which may be skipped keeps from running, though
    the job between them runs all the same."""
    jobs = parsed["jobs"]

    def needs(name: str) -> list[str]:
        found = jobs[name].get("needs", [])
        return [found] if isinstance(found, str) else found

    def above(name: str) -> set[str]:
        return {far for near in needs(name) for far in {near, *above(near)}}

    return {
        name
        for name in jobs
        if needs(name) and not STATUS_FUNCTION.search(str(jobs[name].get("if", "")))
        for between in above(name)
        if STATUS_FUNCTION.search(str(jobs[between].get("if", "")))
        and any("if" in jobs[far] for far in above(between))
    }


def test_no_job_is_skipped_for_one_far_above_it() -> None:
    # The job of the issue of the mutation score never ran in a Nextcloud app: its report
    # ran without the stats, which an app doesn't have, but GitHub skipped the issue
    # behind them, in each weekly run, whatever the score did.
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        parsed = parse(path.read_text(encoding="utf-8"))
        assert silenced_jobs(parsed) == SKIPPED_WITH_THE_JOBS_ABOVE.get(
            path.name, set()
        ), path.name


def test_the_jobs_that_a_skipped_one_silences_are_found() -> None:
    jobs: dict[str, dict[str, Any]] = {
        "plan": {},
        "stats": {"needs": "plan", "if": "needs.plan.outputs.kind == 'python'"},
        "report": {"needs": ["plan", "stats"], "if": "!cancelled()"},
        "issue": {"needs": "report", "if": "needs.report.result == 'success'"},
    }
    assert silenced_jobs({"jobs": jobs}) == {"issue"}
    jobs["issue"]["if"] = "!cancelled() && needs.report.result == 'success'"
    assert silenced_jobs({"jobs": jobs}) == set()


def test_the_weekly_report_is_posted_in_the_general_discussions(
    tmp_path: Path,
) -> None:
    assert job("weekly-report.yml", "report")["if"] == (
        "github.repository == 'Dennis-Otto/repo-blueprint'"
    )
    done = run_step(
        tmp_path,
        "weekly-report.yml",
        "report",
        "Post it in the discussions",
        answers=[
            Answer(
                r"api graphql -F owner=o -F name=r -f query=query.*discussionCategories.*",
                "R_1 DIC_2\n",
            ),
            Answer(
                r"api graphql -F owner=o -F name=r -F category=DIC_2"
                r" -f query=query.*discussions\(first: 10, categoryId: \$category,.*",
                "The week before\n",
            ),
            Answer(
                r"api graphql -F repository=R_1 -F category=DIC_2 -F title=The week"
                r" -F body=@\S+/report\.md -f query=mutation.* --jq .*",
                "https://github.com/o/r/discussions/9\n",
            ),
        ],
        env={"TITLE": "The week"},
        files={"$RUNNER_TEMP/report.md": "# The week\n"},
    )

    assert done.returncode == 0, done.stderr
    assert '| select(.name == "General") |' in done.commands[0]
    assert done.read_by("api graphql -F repository", "-F body") == ["# The week\n"]
    assert done.stdout == "https://github.com/o/r/discussions/9\n"


def test_a_second_try_of_the_weekly_report_does_not_post_it_again(
    tmp_path: Path,
) -> None:
    # A job that hung after its last step runs once more, or bot health or a person
    # starts it again later in the week.
    done = run_step(
        tmp_path,
        "weekly-report.yml",
        "report",
        "Post it in the discussions",
        answers=[
            Answer(
                r"api graphql -F owner=o -F name=r -f query=query.*discussionCategories.*",
                "R_1 DIC_2\n",
            ),
            # The announcements of more than ten releases came after it, in a category
            # of their own: the lookup asks for General alone.
            Answer(
                r"api graphql -F owner=o -F name=r -F category=DIC_2"
                r" -f query=query.*discussions\(first: 10, categoryId: \$category,.*",
                "The week\nThe week before\n",
            ),
        ],
        env={"TITLE": "The week"},
        files={"$RUNNER_TEMP/report.md": "# The week\n"},
    )

    assert done.returncode == 0, done.stderr
    assert done.called("api graphql -F repository") == []
    assert done.stdout == "The report is posted already.\n"


def test_a_weekly_report_that_finds_no_discussions_stops_there(tmp_path: Path) -> None:
    # The step read the body of the error for the ids and went on with them.
    done = run_step(
        tmp_path,
        "weekly-report.yml",
        "report",
        "Post it in the discussions",
        answers=[Answer(r"api graphql .*discussionCategories.*", page=502)],
        env={"TITLE": "The week"},
        files={"$RUNNER_TEMP/report.md": "# The week\n"},
    )

    assert done.returncode == 1
    assert len(done.calls) == 1


def test_a_first_pull_request_is_welcomed_once(tmp_path: Path) -> None:
    settings = job("welcome.yml", "welcome")
    assert "github.event.pull_request.author_association" in settings["if"]
    assert settings["permissions"] == {"pull-requests": "write"}
    # A name can't run code in the comment.
    author = "octocat$(touch pwned)"

    done = run_step(
        tmp_path,
        "welcome.yml",
        "welcome",
        "Welcome the first pull request",
        answers=[Answer(r"pr comment 7 --body .*")],
        env={"NUMBER": "7", "AUTHOR": author},
    )

    assert done.returncode == 0, done.stderr
    [comment] = done.called("pr comment")
    assert f"Thank you for your first pull request, @{author}!" in comment
    # A whole address, which the mail and the app of GitHub open as well.
    assert "[CONTRIBUTING.md](https://github.com/o/r/blob/main/CONTRIBUTING.md)" in (
        comment
    )
    assert not (done.workspace / "pwned").exists()


# The bot of the titles of pull requests.

MANAGED = [
    "enhancement",
    "bug",
    "documentation",
    "maintenance",
    "dependencies",
    "release",
    "breaking-change",
    "security",
    "translations",
]


@pytest.mark.parametrize(
    ("title", "branch", "current", "wanted"),
    [
        ("feat: add a dark mode", "feat/dark", "", ["enhancement"]),
        ("fix(deps): update ruff", "renovate/ruff", "bug\nquestion", ["dependencies"]),
        (
            "feat(settings)!: drop the old",
            "feat/x",
            "enhancement",
            ["enhancement", "breaking-change"],
        ),
        (
            "chore: release 1.7.0",
            "release-please--branches--main",
            "maintenance",
            ["release"],
        ),
        ("docs(i18n): translate the README", "docs/i18n", "", ["translations"]),
        ("perf(security): compare in constant time", "perf/x", "", ["security"]),
        ("refactor: split the module", "refactor/x", "maintenance", ["maintenance"]),
        # A title is text of the pull request, never code of the step.
        ("fix: $(touch pwned) `touch pwned`", "fix/x", "", ["bug"]),
    ],
)
def test_the_title_sets_the_labels_of_its_kind_of_change(
    tmp_path: Path, title: str, branch: str, current: str, wanted: list[str]
) -> None:
    checked = run_step(
        tmp_path / "check",
        "pull-request-title.yml",
        "title",
        "Check the title",
        env={"TITLE": title, "BRANCH": branch, "BODY": ""},
    )

    # The title alone decides, without a question to GitHub.
    assert checked.returncode == 0, checked.stderr
    assert checked.outputs == {"labels": " ".join(wanted)}
    assert checked.calls == []
    assert not (checked.workspace / "pwned").exists()

    done = set_the_labels(
        tmp_path,
        checked.outputs["labels"],
        exact(CURRENT_LABELS, current),
        Answer(r"pr edit 7 --.+"),
    )

    assert done.returncode == 0, done.stderr
    has = set(current.split())
    add = [label for label in MANAGED if label in wanted and label not in has]
    remove = [label for label in MANAGED if label in has and label not in wanted]
    # One call for every label that changes, and none when they are right already.
    change = [
        *(["--add-label", ",".join(add)] if add else []),
        *(["--remove-label", ",".join(remove)] if remove else []),
    ]
    assert done.called("pr edit") == (
        [" ".join(["pr edit 7", *change])] if change else []
    )
    assert done.summary == f"Labels: {' '.join(wanted)}\n"


CURRENT_LABELS = "pr view 7 --json labels --jq .labels[].name"
# The same call as a pattern, for an answer that fails.
CURRENT_LABELS_FAIL = re.escape(CURRENT_LABELS)
GATEWAY = "HTTP 504: 504 Gateway Timeout (https://api.github.com/graphql)\n"


def set_the_labels(tmp_path: Path, labels: str, *answers: Answer) -> StepResult:
    return run_step(
        tmp_path,
        "pull-request-title.yml",
        "title",
        "Set the labels of the title",
        answers=answers,
        env={"NUMBER": "7", "LABELS": labels},
        stubs={"sleep": recording("sleep")},
    )


def test_the_labels_of_a_title_sit_out_a_moment_in_which_github_fails(
    tmp_path: Path,
) -> None:
    done = set_the_labels(
        tmp_path,
        "bug",
        Answer(CURRENT_LABELS_FAIL, err=GATEWAY, code=1, once=True),
        exact(CURRENT_LABELS, "enhancement\n"),
        Answer(r"pr edit 7 --.+", err=GATEWAY, code=1, once=True),
        Answer(r"pr edit 7 --.+"),
    )

    assert done.returncode == 0, done.stderr
    edit = "pr edit 7 --add-label bug --remove-label enhancement"
    assert done.called("pr ") == [CURRENT_LABELS, CURRENT_LABELS, edit, edit]
    assert done.stubbed == ["sleep 10", "sleep 10"]
    assert done.summary == "Labels: bug\n"
    assert "::notice" not in done.stdout


@pytest.mark.parametrize("said", [*NO_ANSWERS, *REFUSALS])
def test_the_labels_of_a_title_tell_an_outage_from_a_refusal(
    tmp_path: Path, said: str
) -> None:
    done = set_the_labels(
        tmp_path,
        "bug",
        Answer(CURRENT_LABELS_FAIL, err=f"{said}\n", code=1),
    )

    assert done.returncode == (0 if said in NO_ANSWERS else 1)
    assert ("::notice title=GitHub is unavailable" in done.stdout) == (
        said in NO_ANSWERS
    )


@pytest.mark.parametrize("failing", ["view", "edit"])
def test_an_outage_of_github_fails_no_title_that_is_right(
    tmp_path: Path, failing: str
) -> None:
    # As in repo-blueprint on 2026-11-03 and in paperless-sync on 2026-11-29: the check
    # failed, and the PR coach said that the title was no Conventional Commit.
    done = set_the_labels(
        tmp_path,
        "maintenance",
        *(
            [Answer(CURRENT_LABELS_FAIL, err=GATEWAY, code=1)]
            if failing == "view"
            else []
        ),
        exact(CURRENT_LABELS),
        Answer(r"pr edit 7 --.+", err=GATEWAY, code=1),
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(f"pr {failing} 7 ")) == 3
    assert done.stubbed == ["sleep 10", "sleep 20"]
    assert (
        f"::notice title=GitHub is unavailable::GitHub kept failing ({GATEWAY.strip()})"
        in done.stdout
    )
    assert done.summary == ""


def test_a_label_that_the_repository_lacks_fails_by_its_own_name(
    tmp_path: Path,
) -> None:
    done = set_the_labels(
        tmp_path,
        "enhancement",
        exact(CURRENT_LABELS),
        Answer(r"pr edit 7 --.+", err="'enhancement' not found\n", code=1),
    )

    assert done.returncode == 1
    assert len(done.called("pr edit 7 ")) == 1
    assert done.stubbed == []
    # The PR coach explains the labels then, not the title.
    explain = step("pull-request-title.yml", "title", "Explain the failure")
    assert (
        "${{ steps.labels.outcome == 'failure' && 'labels of the title' || '' }}"
        in explain["env"]["FAILED"]
    )


def test_a_title_that_is_no_conventional_commit_fails_without_a_label(
    tmp_path: Path,
) -> None:
    done = run_step(
        tmp_path,
        "pull-request-title.yml",
        "title",
        "Check the title",
        env={"TITLE": "Update stuff", "BRANCH": "patch-1", "BODY": ""},
    )

    assert done.returncode == 1
    assert done.stdout.startswith("::error::Use a Conventional Commit title")
    assert done.outputs == {}
    assert done.calls == []


@pytest.mark.parametrize(
    "words", ["skip ci", "ci skip", "no ci", "skip actions", "actions skip"]
)
@pytest.mark.parametrize(
    ("title", "body", "code", "said"),
    [
        ("fix: keep the token [{}]", "", 1, "::error::The title holds [{}]"),
        # Renovate quotes release notes, whose commits may hold the words: a warning, as
        # nobody can change them before the bot writes them anew.
        ("fix(deps): update x", "chore(release): 1.2.3 [{}]", 0, "The description"),
        ("docs: say what {} does", "GitHub reads {} in brackets.", 0, ""),
    ],
)
def test_a_title_that_would_start_no_workflow_on_main_fails(
    tmp_path: Path, words: str, title: str, body: str, code: int, said: str
) -> None:
    done = run_step(
        tmp_path,
        "pull-request-title.yml",
        "title",
        "Check the title",
        env={
            "TITLE": title.format(words),
            "BRANCH": "fix/x",
            "BODY": body.format(words),
        },
    )

    assert done.returncode == code, done.stderr
    assert said.format(words) in done.stdout
    assert bool(done.stdout) == bool(said)
    assert ("labels" in done.outputs) == (code == 0)


COMMITS = r"api .*repos/o/r/pulls/7/commits\?per_page=100 .*"
WORDS = ["skip ci", "Skip CI", "ci skip", "no ci", "skip actions", "actions skip"]


def check_the_commits(
    tmp_path: Path, *looks: list[str], branch: str = "fix/x"
) -> StepResult:
    """The step that reads the lines which the squash takes from the commits, with the
    messages that GitHub lists at each of its looks."""
    listed = [
        [
            {"sha": f"{number:040x}", "commit": {"message": message}}
            for number, message in enumerate(messages, 1)
        ]
        for messages in looks
    ]
    return run_step(
        tmp_path,
        "pull-request-title.yml",
        "title",
        "Check the lines that the merge takes from the commits",
        answers=[Answer(COMMITS, json=each, once=True) for each in listed],
        env={"GH_TOKEN": "a", "NUMBER": "7", "BRANCH": branch},
        stubs={"sleep": recording("sleep")},
    )


@WITH_JQ
@pytest.mark.parametrize("words", WORDS)
@pytest.mark.parametrize(
    "trailer", ["Signed-off-by", "Co-authored-by", "signed-off-by"]
)
def test_a_line_of_a_commit_that_would_start_no_workflow_on_main_fails(
    tmp_path: Path, words: str, trailer: str
) -> None:
    done = check_the_commits(
        tmp_path, ["fix: one", f"fix: two\n\nWhy.\n\n{trailer}: A bot [{words}] <a@b>"]
    )
    assert done.returncode == 1
    assert done.stdout.startswith("::error title=The merge would start no workflow::")
    # The commit by its name alone: its text is the author's.
    assert " of 0000000 holds words " in done.stdout
    assert words not in done.stdout
    assert done.stubbed == []


@WITH_JQ
@pytest.mark.parametrize(
    "message",
    [
        "fix: one\n\nSigned-off-by: A <a@b>",
        # The squash leaves the body of a commit behind, as that of the release bot.
        *(f"chore: release 1.1.0\n\nLater. [{words}]" for words in WORDS),
        "docs: what Signed-off-by: A [skip ci] does",
    ],
)
def test_the_other_lines_of_a_commit_pass(tmp_path: Path, message: str) -> None:
    done = check_the_commits(tmp_path, [message])
    assert (done.returncode, done.stdout) == (0, "")


@WITH_JQ
def test_the_commit_of_release_please_has_a_minute_to_go(tmp_path: Path) -> None:
    # The release bot puts its own in its place seconds later; when it doesn't, as after
    # a failure of its run, the check says so.
    config = json.loads((ROOT / "release-please-config.json").read_text("utf-8"))
    raw = [f"chore: release 1.1.0\n\nSigned-off-by: {config['signoff']}"]
    ours = ["chore: release 1.1.0\n\nLater. [skip ci]"]
    branch = "release-please--branches--main"
    done = check_the_commits(tmp_path / "a", raw, raw, ours, branch=branch)
    assert (done.returncode, done.stdout) == (0, "")
    assert done.stubbed == ["sleep 15"] * 2
    stays = check_the_commits(tmp_path / "b", *[raw] * 5, branch=branch)
    assert stays.returncode == 1
    assert stays.stubbed == ["sleep 15"] * 4


@WITH_JQ
def test_commits_that_github_does_not_list_fail_the_check(tmp_path: Path) -> None:
    done = run_step(
        tmp_path,
        "pull-request-title.yml",
        "title",
        "Check the lines that the merge takes from the commits",
        answers=[Answer(COMMITS, err="HTTP 502", code=1)],
        env={"GH_TOKEN": "a", "NUMBER": "7", "BRANCH": "fix/x"},
        stubs={"sleep": recording("sleep")},
    )
    assert done.returncode == 1
    assert "GitHub did not list the commits" in done.stdout
    assert done.stubbed == ["sleep 10", "sleep 20"]


def test_the_pr_coach_explains_a_line_of_a_commit_under_the_title() -> None:
    found = step("pull-request-title.yml", "title", "Explain the failure")
    assert (
        "(steps.title.outcome == 'failure' || steps.commits.outcome == 'failure') && "
        "'conventional title'" in found["env"]["FAILED"]
    )


# What brings back a test that reads a workflow as text, or a fake gh of its own (#288):
# a helper that slices out a job, a step or a setting, a slice of the text at a job or
# at a line of a step, and an executable named gh that a test writes.
FORBIDDEN = {
    "a helper that slices workflow text": re.compile(
        r"^def (?:job_of|job_alone|jobs_of|steps_of|step_of|setting_of)\(", re.M
    ),
    "a slice of workflow text": re.compile(
        r"\.r?(?:index|find|split)\(\s*f?\"(?:\n)?  [a-z][\w-]*:\""
        r"|\.r?(?:index|find|split)\(\s*f?\" +(?:run: \||- name: |if: )"
    ),
    "a fake gh of its own": re.compile(r"/ \"gh\"\)|\{\"gh\": "),
}
# The one fake gh and the helpers that parse the workflows.
ALLOWED = {"fake_gh.py", "workflow_steps.py"}


def forbidden_in(text: str) -> list[str]:
    """Each line of the text of a test that reads a workflow as text or fakes gh on its
    own, with what it does."""
    return [
        f"{text.count(chr(10), 0, found.start()) + 1}: {what}"
        for what, pattern in FORBIDDEN.items()
        for found in pattern.finditer(text)
    ]


def test_the_guard_finds_what_slices_workflow_text_or_fakes_gh() -> None:
    # The samples, written so that the guard doesn't find them in this file: % is a
    # dot, ~ a space.
    samples = (
        "def job_of(text: str, job: str) -> str:\n"
        '    return text[text%index("  release:") :]\n'
        'step = job%split("      - name: Sign the tag")[1]\n'
        'run = job[job%rindex("        run: |") :]\n'
        '(bin_dir /~"gh").write_text(FAKE)\n'
        'stubs={"gh":~FAKE}\n'
    )
    assert forbidden_in(samples.replace("%", ".").replace("~", " ")) == [
        "1: a helper that slices workflow text",
        "2: a slice of workflow text",
        "3: a slice of workflow text",
        "4: a slice of workflow text",
        "5: a fake gh of its own",
        "6: a fake gh of its own",
    ]
    # A step that a test runs, and a job of the API, are fine.
    assert (
        forbidden_in(
            'run_step(tmp_path, "release.yml", "publish", "Make it public")\n'
            "def job_of_a_run(number: int) -> dict[str, object]:\n"
        )
        == []
    )


def test_no_test_slices_workflow_text_or_fakes_gh_on_its_own() -> None:
    # Parsed workflows and run_step() with the one fake gh, as CONTRIBUTING.md says.
    found = {
        path.name: forbidden_in(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "tests").rglob("*.py"))
        if path.name not in ALLOWED
    }
    assert {name: lines for name, lines in found.items() if lines} == {}


# gh prints the body of GitHub's answer also when the call fails, so a step takes what gh
# api printed only from a call that worked: JSON of an error is neither nothing nor an
# answer. What a script does otherwise, each with its pattern in a line of the code.
TAKES_AN_ERROR = {
    "goes on with what a failed call printed": re.compile(
        r"\$\((?!ask )gh api\b[^\n]*\|\| true\s*\)"
    ),
    "looks whether a call printed something": re.compile(r"-[nz] \"\$\(gh api\b"),
    "never learns that the call failed": re.compile(r"< <\(\s*gh api\b"),
}
# A text between single quotes, and a filter between double ones: its pipes are jq's.
QUOTED = re.compile(r"""'[^']*'|(?<=--jq )"(?:[^"\\]|\\.)*\"""")
INTO_A_PIPE = re.compile(r"\bgh api\b[^|\n]*(?<!\|)\|(?!\|)")


def takes_an_error(script: str, pipefail: bool) -> list[str]:
    """What the script takes from a call of gh api that may have failed. A pipe hides a
    failure too, unless pipefail is on."""
    lines = [line for line in script.splitlines() if not line.lstrip().startswith("#")]
    code = QUOTED.sub("''", "\n".join(lines).replace("\\\n", " "))
    found = [what for what, pattern in TAKES_AN_ERROR.items() if pattern.search(code)]
    if INTO_A_PIPE.search(code) and not (
        pipefail or re.search(r"^\s*set -\w*o pipefail\b", code, re.MULTILINE)
    ):
        found.append("hides a failure in a pipe")
    return found


@pytest.mark.parametrize(
    ("script", "found"),
    [
        (
            "x=\"$(gh api a --jq '.b || .c' 2>/dev/null || true)\"",
            ["goes on with what a failed call printed"],
        ),
        (
            'if [[ -z "$(gh api a \\\n  --jq .b)" ]]; then',
            ["looks whether a call printed something"],
        ),
        (
            "read -r a b < <(gh api graphql)",
            ["never learns that the call failed"],
        ),
        ("x=\"$(gh api a | jq -r '.b')\"", ["hides a failure in a pipe"]),
        ('set -euo pipefail\nx="$(gh api a | jq .b)"', []),
        # A call that worked, a function that prints only an answer, a comment, and the
        # pipe of a filter.
        ('x="$(gh api a --jq .b)" || x=""', []),
        ('x="$(ask gh api a --jq .b || true)"', []),
        ('# x="$(gh api a || true)"', []),
        ("gh api a --jq '.[] | .b' > file", []),
        ('gh api a --jq ".[] | select(.id > $X and .n == \\"a\\") | .b" > file', []),
        ('[[ "$(gh api a --jq .b)" == true ]]', []),
        ("gh api a || echo failed", []),
    ],
)
def test_what_a_script_takes_from_a_failed_call_is_found(
    script: str, found: list[str]
) -> None:
    assert takes_an_error(script, pipefail=False) == found


def test_no_step_takes_the_error_of_a_call_for_an_answer() -> None:
    found = {}
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job_id, settings in workflow(path.name)["jobs"].items():
            for each in settings.get("steps") or []:
                pipefail = "pipefail" in (
                    shell_options(path.name, job_id, each) if each.get("run") else []
                )
                takes = takes_an_error(each.get("run") or "", pipefail)
                if takes:
                    found[f"{path.name}/{job_id}: {each.get('name')}"] = takes
    assert found == {}


# composer audit --locked --format=json, as Composer 2 prints it, with an advisory or
# without one.
AUDIT_FOUND = json.dumps(
    {
        "advisories": {
            "symfony/filesystem": [
                {
                    "advisoryId": "PKSA-g499-cm4q-v35y",
                    "packageName": "symfony/filesystem",
                    "affectedVersions": "<7.4.23",
                }
            ]
        },
        "abandoned": {},
    }
)
AUDIT_CLEAN = json.dumps({"advisories": [], "abandoned": {}})


@pytest.mark.skipif(
    shutil.which("jq") is None, reason="the step reads the audit with jq"
)
@pytest.mark.parametrize(("report", "code"), [(AUDIT_FOUND, 1), (AUDIT_CLEAN, 0)])
def test_the_update_leg_updates_a_locked_package_that_an_advisory_names(
    tmp_path: Path, report: str, code: int
) -> None:
    composer = recording(
        "composer",
        f"if [[ $1 == audit ]]; then printf '%s\n' '{report}'; exit {code}; fi",
    )
    done = run_step(
        tmp_path,
        "variants.yml",
        "variant",
        "Update the locked packages that an advisory names, as Renovate does",
        env={"PROJECT": "variant"},
        stubs={"composer": composer},
        files={"variant/composer.lock": "{}\n"},
    )

    assert done.returncode == 0, done.stdout + done.stderr
    audit = "composer audit --locked --format=json --no-interaction"
    if code:
        # Only the named package, as Renovate's vulnerability alert updates it.
        assert done.stubbed == [
            audit,
            "composer update symfony/filesystem --with-dependencies --no-install "
            "--no-interaction",
        ]
        assert "symfony/filesystem" in done.summary
    else:
        assert done.stubbed == [audit]
        assert "No advisory names a locked package." in done.stdout


# The bots that follow a release: only a run that published one starts them (#1000).

FOLLOWERS = "Start the bots that follow a release"
LIFECYCLE = (
    "api --method POST repos/o/r/actions/workflows/issue-lifecycle.yml/dispatches"
    " -f ref=main -f inputs[dry_run]=false"
)
SCREENSHOTS = (
    "api --method POST repos/o/r/actions/workflows/screenshot-bot.yml/dispatches"
    " -f ref=main"
)
SCRIPT = "api --silent repos/o/r/contents/scripts/screenshots.sh?ref=main"


def start_the_followers(
    tmp_path: Path, *answers: Answer, version: str = "1.3.0", beta: str = "false"
) -> StepResult:
    done = run_step(
        tmp_path,
        "verify-release.yml",
        "followers",
        FOLLOWERS,
        answers=answers,
        env={
            "GH_TOKEN": "job-token",
            "GH_REPO": "o/r",
            "TAG": f"v{version}",
            "BETA": beta,
        },
        stubs={"sleep": recording("sleep")},
    )
    assert done.returncode == 0, done.stderr
    return done


def test_a_release_starts_the_sweep_of_the_issues_and_the_screenshots(
    tmp_path: Path,
) -> None:
    done = start_the_followers(
        tmp_path, exact(LIFECYCLE), exact(SCRIPT), exact(SCREENSHOTS)
    )

    # The sweep writes, not a dry run, and both run on main.
    assert done.commands == [LIFECYCLE, SCRIPT, SCREENSHOTS]
    assert "Issue lifecycle started after v1.3.0." in done.summary
    assert "Screenshots started after v1.3.0." in done.summary
    assert done.stubbed == []


def test_a_beta_starts_neither_bot(tmp_path: Path) -> None:
    # The issue assistant closes an issue only with a final release, and a picture
    # shows the version of a release, not that of a beta.
    done = start_the_followers(tmp_path, version="1.3.0-beta.2", beta="true")

    assert done.commands == []
    assert "v1.3.0-beta.2 is a prerelease, which closes no issue" in done.summary
    assert "v1.3.0-beta.2 is a beta of the next release" in done.summary


def test_a_prerelease_of_the_release_pull_request_renders_the_pictures_alone(
    tmp_path: Path,
) -> None:
    # Such as one that Release-As: 2.0.0-rc.1 made: no issue closes with it.
    done = start_the_followers(
        tmp_path, exact(SCRIPT), exact(SCREENSHOTS), version="2.0.0-rc.1"
    )

    assert done.commands == [SCRIPT, SCREENSHOTS]
    assert "v2.0.0-rc.1 is a prerelease, which closes no issue" in done.summary


@pytest.mark.parametrize(
    ("error", "renders"),
    [
        # Without the script, the run of the screenshot bot would only end after
        # its first job.
        ("gh: Not Found (HTTP 404)", False),
        # When GitHub can't tell, the bot starts and decides itself.
        ("gh: Server Error (HTTP 502)", True),
    ],
)
def test_the_screenshots_start_only_where_the_script_may_be(
    tmp_path: Path, error: str, renders: bool
) -> None:
    done = start_the_followers(
        tmp_path,
        exact(LIFECYCLE),
        exact(SCRIPT, code=1, err=error),
        exact(SCREENSHOTS),
    )

    assert done.commands == [LIFECYCLE, SCRIPT, *([SCREENSHOTS] if renders else [])]
    assert (
        "The repository has no `scripts/screenshots.sh`" in done.summary
    ) is not renders


def test_a_bot_that_github_does_not_start_is_a_warning(tmp_path: Path) -> None:
    # Three tries each; the release stays green, and the morning sweep and the
    # weekly run of the screenshots catch up.
    done = start_the_followers(
        tmp_path,
        exact(LIFECYCLE, code=1, err="gh: Server Error (HTTP 502)"),
        exact(SCRIPT),
        exact(SCREENSHOTS, code=1, err="gh: Server Error (HTTP 502)"),
    )

    assert done.commands == [LIFECYCLE] * 3 + [SCRIPT] + [SCREENSHOTS] * 3
    assert done.stubbed == ["sleep 10", "sleep 20"] * 2
    assert (
        "::warning title=Issue lifecycle didn't start::GitHub didn't start Issue"
        " lifecycle after v1.3.0; its morning sweep closes the issues that the"
        " release fixes."
    ) in done.stdout
    assert (
        "::warning title=Screenshots didn't start::GitHub didn't start Screenshots"
        " after v1.3.0; its weekly run renders the pictures."
    ) in done.stdout
    assert "started after" not in done.summary


BRINGS_ON = "Start what brings the release on"
ROLLS_OUT = (
    "api --method POST repos/o/r/actions/workflows/rollout.yml/dispatches -f ref=main"
    " -f inputs[tag]=v1.3.0"
)
DELIVERS = (
    "api --method POST repos/o/r/actions/workflows/publish-store.yml/dispatches"
    " -f ref=main"
)


def test_the_verification_starts_what_brings_the_release_on_and_where() -> None:
    # Before the other two bots, so that a second try starts each of them once; in the
    # blueprint and in an extension alone; and never after the verification of the week
    # or of a person, by the condition of its job.
    followers = job("verify-release.yml", "followers")
    names = [each.get("name") for each in followers["steps"]]
    assert names.index(BRINGS_ON) == names.index(FOLLOWERS) - 1
    found = step("verify-release.yml", "followers", BRINGS_ON)
    assert found["if"] == (
        "github.repository == 'Dennis-Otto/repo-blueprint' || "
        "vars.PUBLISH_TO == 'chrome-web-store'"
    )
    assert found["env"]["WORKFLOW"] == (
        "${{ github.repository == 'Dennis-Otto/repo-blueprint' && 'rollout.yml' || "
        "'publish-store.yml' }}"
    )
    assert followers["needs"] == "verify"
    assert followers["if"] == (
        "github.event_name == 'repository_dispatch' || inputs.released != ''"
    )


@pytest.mark.parametrize(
    ("workflow_file", "tag", "call"),
    [
        ("rollout.yml", "v1.3.0", ROLLS_OUT),
        ("publish-store.yml", "v1.3.0", DELIVERS),
        # A prerelease reaches neither.
        ("rollout.yml", "v1.3.0-beta.2", ""),
        ("publish-store.yml", "v2.0.0-rc.1", ""),
    ],
)
def test_a_verified_release_goes_on_its_way(
    tmp_path: Path, workflow_file: str, tag: str, call: str
) -> None:
    done = run_step(
        tmp_path,
        "verify-release.yml",
        "followers",
        BRINGS_ON,
        answers=[exact(call)] if call else [],
        env={"GH_REPO": "o/r", "TAG": tag, "WORKFLOW": workflow_file},
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.commands == ([call] if call else [])
    said = "started after" if call else "is a prerelease"
    assert said in done.summary


def test_a_release_that_goes_no_further_turns_the_run_red(tmp_path: Path) -> None:
    done = run_step(
        tmp_path,
        "verify-release.yml",
        "followers",
        BRINGS_ON,
        answers=[exact(ROLLS_OUT, code=1, err="gh: Server Error (HTTP 502)")],
        env={"GH_REPO": "o/r", "TAG": "v1.3.0", "WORKFLOW": "rollout.yml"},
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == 1
    assert done.commands == [ROLLS_OUT] * 3
    assert done.stubbed == ["sleep 10", "sleep 20"]
    assert "::error title=v1.3.0 goes no further::" in done.stdout


# What hands a public release over to its verification, in a run of its own.
HANDED_OVER = (
    (
        "publish",
        "Hand the public release over to its verification",
        "api --method POST repos/o/r/dispatches -f event_type=release-published"
        " -f client_payload[tag]=v1.3.0-beta.2 -f client_payload[beta]=true",
        {"BETA": "true"},
    ),
    (
        "hand-over",
        "Start the verification of the release",
        "api --method POST repos/o/r/actions/workflows/verify-release.yml/dispatches"
        " -f ref=main -f inputs[tag]=v1.3.0-beta.2 -f inputs[released]=beta",
        {"RELEASED": "beta"},
    ),
)


@pytest.mark.parametrize(("name", "step_name", "call", "env"), HANDED_OVER)
@pytest.mark.parametrize(
    ("failures", "sleeps"),
    [(0, []), (2, ["sleep 10", "sleep 20"]), (3, ["sleep 10", "sleep 20"])],
)
def test_a_public_release_is_handed_over_to_its_verification(
    tmp_path: Path,
    name: str,
    step_name: str,
    call: str,
    env: dict[str, str],
    failures: int,
    sleeps: list[str],
) -> None:
    refused = exact(call, code=1, err="gh: Server Error (HTTP 502)")
    done = run_step(
        tmp_path,
        "release.yml",
        name,
        step_name,
        answers=[
            *[dataclasses.replace(refused, once=True)] * failures,
            exact(call),
        ],
        env={"GH_TOKEN": "job-token", "GH_REPO": "o/r", "TAG": "v1.3.0-beta.2"} | env,
        stubs={"sleep": recording("sleep")},
    )

    assert done.commands == [call] * min(failures + 1, 3)
    assert done.stubbed == sleeps
    # A release that nothing verifies turns the run red, so that the job runs again.
    assert done.returncode == (failures == 3), done.stdout + done.stderr
    assert ("*Release verification* checks v1.3.0-beta.2" in done.summary) == (
        failures < 3
    )
    assert ("::error title=The release isn't verified::" in done.stdout) == (
        failures == 3
    )


# Which jobs of the release workflow have work, which the release bot looks up.
SCRIPT_OF_THE_ASSETS = (
    "api repos/o/r/contents/scripts/release-assets.sh?ref=abc --silent"
)
PUSHED = r"api repos/o/r/compare/before\.\.\.after --jq .*"


def look_for_work(
    tmp_path: Path, *answers: Answer, event: str = "push", sha: str = ""
) -> dict[str, str]:
    done = run_step(
        tmp_path,
        "release.yml",
        "release-please",
        "Look which jobs have work",
        answers=answers,
        env={
            "GITHUB_EVENT_NAME": event,
            "GITHUB_SHA": "after",
            "BEFORE": "before",
            "SHA": sha,
        },
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.outputs


@pytest.mark.parametrize(
    ("answer", "outputs"),
    [
        (exact(SCRIPT_OF_THE_ASSETS), {"project-assets": "true"}),
        (
            exact(SCRIPT_OF_THE_ASSETS, code=1, err="gh: Not Found (HTTP 404)\n"),
            {"project-assets": "false"},
        ),
        # Without an answer, the job runs and finds out itself.
        (exact(SCRIPT_OF_THE_ASSETS, code=1, err="gh: Bad Gateway (HTTP 502)\n"), {}),
    ],
)
def test_the_assets_of_a_project_take_a_runner_only_with_their_script(
    tmp_path: Path, answer: Answer, outputs: dict[str, str]
) -> None:
    assert look_for_work(tmp_path, answer, event="schedule", sha="abc") == outputs


@pytest.mark.parametrize(
    ("answer", "outputs"),
    [
        (Answer(PUSHED, "true\n"), {"acceptances": "true"}),
        (Answer(PUSHED, "false\n"), {"acceptances": "false"}),
        # The first push of a repository, or a moment in which GitHub fails.
        (Answer(PUSHED, code=1, err="gh: Not Found (HTTP 404)\n"), {}),
    ],
)
def test_the_alerts_take_a_runner_only_after_a_change_of_what_is_accepted(
    tmp_path: Path, answer: Answer, outputs: dict[str, str]
) -> None:
    assert look_for_work(tmp_path, answer) == outputs


@pytest.mark.skipif(shutil.which("jq") is None, reason="the filter of gh needs jq")
@pytest.mark.parametrize(
    ("files", "changed"),
    [
        ([{"filename": "README.md"}], "false"),
        ([{"filename": "docs/osv-scanner.toml.md"}], "false"),
        ([{"filename": "README.md"}, {"filename": "osv-scanner.toml"}], "true"),
        ([{"filename": "stacks/node/osv-scanner.toml"}], "true"),
        ([{"filename": "old.toml", "previous_filename": "osv-scanner.toml"}], "true"),
        ([], "false"),
        # GitHub names no more than 300 files.
        ([{"filename": f"{number}.md"} for number in range(300)], "true"),
    ],
)
def test_a_push_changes_what_is_accepted_by_its_files(
    tmp_path: Path, files: list[dict[str, str]], changed: str
) -> None:
    answer = Answer(PUSHED, json={"status": "ahead", "files": files})

    assert look_for_work(tmp_path, answer) == {"acceptances": changed}


# The plans of the two bots of pictures.


@pytest.mark.parametrize(
    ("event", "since"), [("push", "known"), ("push", "gone"), ("schedule", "")]
)
@pytest.mark.parametrize(
    ("answer", "code", "outputs"),
    [(0, 0, {"due": "true"}), (1, 0, {}), (2, 1, {})],
    ids=["due", "not due", "an error"],
)
def test_the_screenshot_bot_renders_what_a_push_changed(
    tmp_path: Path,
    event: str,
    since: str,
    answer: int,
    code: int,
    outputs: dict[str, str],
) -> None:
    # After a push from a commit that the checkout doesn't have, such as a forced one,
    # it renders whatever changed.
    known = "a" * 40
    done = run_step(
        tmp_path,
        "screenshot-bot.yml",
        "plan",
        "Decide whether the bot renders the pictures",
        env={"EVENT": event, "BEFORE": known if since == "known" else "0" * 40},
        stubs={
            "git": f'[[ "$*" == "cat-file -e {known}^{{commit}}" ]]',
            "python3": recording("python3", f'echo "Why."; exit {answer}'),
        },
    )

    assert done.returncode == code, done.stderr
    assert done.outputs == outputs
    assert done.stubbed == [
        f"python3 blueprint.py screenshots due --since {known if since == 'known' else ''}"
    ]
    assert done.summary == "Why.\n"


def test_the_picture_bot_compares_a_release_with_the_one_before_it(
    tmp_path: Path,
) -> None:
    # A beta is no release for it, and a run by hand compares nothing.
    checkout = tmp_path / "checkout"
    checkout.mkdir()

    def git(*arguments: str) -> str:
        identity = ("user.name=T", "user.email=t@example.org", "commit.gpgsign=false")
        options = [word for each in identity for word in ("-c", each)]
        return subprocess.run(
            ["git", *options, "-c", "tag.gpgsign=false", *arguments],
            cwd=checkout,
            capture_output=True,
            encoding="utf-8",
            check=True,
        ).stdout.strip()

    git("init", "--quiet")
    for tag in ("v1.1.0", "v1.2.0", "v1.3.0-beta.1", "v1.3.0"):
        git("commit", "--quiet", "--allow-empty", "--message", f"Release {tag}")
        git("tag", tag)
    released = git("rev-parse", "HEAD")
    git("commit", "--quiet", "--allow-empty", "--message", "After the release")

    def plan(folder: str, event: str) -> StepResult:
        done = run_step(
            tmp_path / folder,
            "docs-pictures.yml",
            "plan",
            "Decide whether the bot renders the pictures",
            env={"EVENT": event, "RELEASED": released},
            stubs={"python3": recording("python3")},
            workspace=checkout,
        )
        assert done.returncode == 0, done.stderr
        assert done.outputs == {"due": "true"}
        return done

    after = plan("after", "workflow_run")
    assert after.stubbed[0].endswith(" --since v1.2.0 --until v1.3.0")
    assert after.summary == "The release v1.3.0, since v1.2.0.\n"
    assert (
        plan("hand", "workflow_dispatch").stubbed[0].endswith(" --since  --until HEAD")
    )


# The screenshot bot: the plan starts a run by hand, which names its commit and shards.


def test_a_due_plan_starts_the_run_that_renders(tmp_path: Path) -> None:
    # The runs by hand wait for each other in one group, so the plan of a push starts
    # one instead of rendering in its own run, which waits for nothing.
    dispatch = (
        "api --method POST repos/o/r/actions/workflows/screenshot-bot.yml/dispatches"
    )
    done = run_step(
        tmp_path,
        "screenshot-bot.yml",
        "plan",
        "Start the run that renders the pictures",
        answers=[exact(f"{dispatch} -f ref=main")],
        env={"GH_TOKEN": "job-token", "GH_REPO": "o/r"},
    )

    assert done.returncode == 0, done.stderr
    assert done.commands == [f"{dispatch} -f ref=main"]
    assert "started a run of this workflow by hand" in done.summary


@pytest.mark.parametrize(
    ("due", "code", "outputs"),
    [
        (
            0,
            0,
            {
                "due": "true",
                "sha": SHA,
                "shards": '[{"shard":"","id":"all"}]',
                "policy": "audit",
                "hosts": "",
            },
        ),
        # Without the script, nothing renders, and the run passes.
        (1, 0, {}),
        # An error of the tool fails the run.
        (2, 1, {}),
    ],
)
def test_the_start_names_the_newest_commit_and_the_shards(
    tmp_path: Path, due: int, code: int, outputs: dict[str, str]
) -> None:
    # The tool says whether the script is there, then prints the plan of the settings.
    tool = (
        f'if [[ "$3" == due ]]; then exit {due}; fi\n'
        """echo 'shards=[{"shard":"","id":"all"}]'\n"""
        "echo policy=audit\n"
        "echo hosts=\n"
    )
    done = run_step(
        tmp_path,
        "screenshot-bot.yml",
        "start",
        "Name the commit and the shards that render",
        stubs={
            "python3": recording("python3", tool),
            "git": recording("git", f"echo {SHA}"),
        },
    )

    assert done.returncode == code, done.stderr
    assert done.outputs == outputs
    assert done.stubbed[0] == "python3 blueprint.py screenshots due"
    assert ("python3 blueprint.py screenshots plan" in done.stubbed) == bool(outputs)


# The bots after the checks and the branch bot in an outage of GitHub, as on 9
# November 2026: each step that calls GitHub tries again, ends with a notice when
# GitHub keeps failing, and sends a write that GitHub failed only once (#786,
# decisions 0136 and 0155).
OUTAGE_JOBS = {
    "after-checks.yml": (
        "rerun",
        "report",
        "release",
        "branches",
        "renovate-fix",
        "cancelled",
        "stopped",
        "findings-failed",
        "fixes",
        "own-branch",
        "diagrams",
    ),
    "renovate-fix.yml": ("decide", "engine", "apply"),
    "update-branches.yml": ("start", "update"),
}
PROBE = "Tell an outage of GitHub from a refused token"
GH_CALL = re.compile(r"(?<![\w-])gh (?!help\b)\w+")


def test_the_bots_share_one_copy_of_the_helpers_for_an_outage() -> None:
    copies = {
        path.name: found["env"]["OUTAGE"]
        for path in sorted((ROOT / ".github/workflows").glob("*.yml"))
        for found in [workflow(path.name)]
        if "OUTAGE" in (found.get("env") or {})
    }
    assert set(copies) == set(OUTAGE_JOBS)
    assert len(set(copies.values())) == 1
    [helpers] = set(copies.values())
    for function in ("unavailable", "calls", "tried", "once", "given_up"):
        assert f"{function}()" in helpers
    assert "trap unavailable EXIT" in helpers


@pytest.mark.parametrize("said", [*NO_ANSWERS, *REFUSALS])
def test_the_bots_in_bash_try_again_only_when_github_gave_no_answer(
    tmp_path: Path, said: str
) -> None:
    done = run_step(
        tmp_path,
        "after-checks.yml",
        "fixes",
        PROBE,
        answers=[
            Answer(THE_REPOSITORY, err=f"{said}\n", code=1, once=True),
            Answer(THE_REPOSITORY, "o/r\n"),
        ],
        stubs={"sleep": recording("sleep")},
    )

    # Whether GitHub refused the token or failed for a moment, the probe fails the job;
    # only after no answer has it asked once more.
    assert done.returncode == 1
    assert done.stubbed == (["sleep 10"] if said in NO_ANSWERS else [])
    # Whatever the bots in Python take for no answer, those in bash do as well.
    if NO_ANSWER.search(said):
        assert said in NO_ANSWERS


@pytest.mark.parametrize(
    ("name", "job_id"),
    [(name, job_id) for name, jobs in OUTAGE_JOBS.items() for job_id in jobs],
)
def test_every_call_of_github_by_a_bot_sits_out_an_outage(
    name: str, job_id: str
) -> None:
    # A call of gh without tried or once failed the run and mailed the maintainer at
    # the first error of GitHub.
    for each in job(name, job_id)["steps"]:
        script = each.get("run") or ""
        lines = [
            line.strip()
            for line in script.splitlines()
            if not line.lstrip().startswith("#")
        ]
        calls = [line for line in lines if GH_CALL.search(line)]
        if not calls:
            continue
        assert lines[0] == 'eval "$OUTAGE"', each["name"]
        for line in calls:
            for found in GH_CALL.finditer(line):
                assert re.search(r"\b(?:tried|once) $", line[: found.start()]), (
                    each["name"],
                    line,
                )


@pytest.mark.parametrize(
    ("name", "job_id"),
    [(name, job_id) for name, jobs in OUTAGE_JOBS.items() for job_id in jobs],
)
def test_every_token_of_a_bot_sits_out_an_outage(name: str, job_id: str) -> None:
    # GitHub fails the token of the release app in an outage too: the step goes on,
    # and the step after it tells an outage, which ends with a notice, from a token
    # that GitHub refused, which fails the job.
    steps = job(name, job_id)["steps"]
    tokens = [
        index
        for index, each in enumerate(steps)
        if "create-github-app-token" in each.get("uses", "")
    ]
    probes = [index for index, each in enumerate(steps) if each.get("name") == PROBE]
    assert len(probes) == (1 if tokens else 0)
    for index in tokens:
        token = steps[index]
        assert token["continue-on-error"] is True
        [probe] = probes
        assert probe > index
        assert f"steps.{token['id']}.outcome == 'failure'" in condition_of(steps[probe])
        # Before every step that says that the bot failed.
        said = [
            later
            for later, each in enumerate(steps)
            if "failure()" in str(each.get("if", ""))
        ]
        assert all(probe < later for later in said), token["id"]


PROBES = [
    ("after-checks.yml", "fixes"),
    ("after-checks.yml", "own-branch"),
    ("after-checks.yml", "diagrams"),
    ("update-branches.yml", "update"),
]
THE_REPOSITORY = r"api repos/o/r --jq \.full_name"


@pytest.mark.parametrize(("name", "job_id"), PROBES)
def test_a_token_that_github_fails_in_an_outage_ends_with_a_notice(
    tmp_path: Path, name: str, job_id: str
) -> None:
    done = run_step(
        tmp_path,
        name,
        job_id,
        PROBE,
        answers=[Answer(THE_REPOSITORY, err="HTTP 503: Service Unavailable\n", code=1)],
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(THE_REPOSITORY)) == 4
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 503"
    )


@pytest.mark.parametrize(("name", "job_id"), PROBES)
def test_a_token_that_github_refuses_as_it_answers_fails_the_job(
    tmp_path: Path, name: str, job_id: str
) -> None:
    done = run_step(
        tmp_path,
        name,
        job_id,
        PROBE,
        answers=[exact("api repos/o/r --jq .full_name", "o/r\n")],
        stubs={"sleep": recording("sleep")},
    )

    assert done.returncode == 1
    assert done.stubbed == []
    assert (
        "::error title=The release app gave no token::GitHub answers, but refused the"
        " token of the release app"
    ) in done.stdout
    assert "::notice" not in done.stdout
