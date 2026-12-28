"""Tests of the template: bots."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import (
    load_yaml,
)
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
    AFTER_THE_STEPS,
    EVENT_BOTS,
    FAILED,
    ISSUE_BOTS,
    ISSUE_EVENTS,
    LABEL,
    LABELS,
    LAST_JOB,
    ONE_TRY,
    OWN_ISSUE,
    RENOVATE_LABEL,
    STEP,
    STOPPED,
    TYPE,
    after_pull_requests,
    around,
)
from blueprint.coach import Catalog, missing, undeclared
from blueprint.fixes import fixers, watched
from blueprint.stale_runs import checks_of
from test_template.rendering import (
    CODEQL,
    KINDS,
    MAKE_SURE,
    NO_BLUEPRINT_PY,
    OTHER_CHECKS,
    OUT_OF_TIME,
    RACED,
    RENOVATE_LIST,
    RENOVATE_LISTING,
    ROOT,
    SCANNER_WORKFLOWS,
    TRANSLATED,
    WAIT_FOR_DOCKER,
    WITH_JQ,
    accepted_dangerous_triggers,
    after_the_checks_job,
    app_permissions,
    check_names,
    explain_step,
    explained_under_their_comments,
    for_the_job,
    job_expression,
    left_alone_by_the_flaky_test_bot,
    names_of,
    pulls_of,
    render,
    script_of,
    step_named,
    steps_using,
    triggers,
    values_of,
    watched_after_the_checks,
    watched_by_bot_health,
    without_bytecode_prefix,
    workflows,
)

# The start of each reusable workflow of the issue assistant.
ASSISTANT_REUSABLE_OF = "Dennis-Otto/issue-assistant/.github/workflows/reusable-"


def test_the_branch_bot_brings_renovate_up_to_date_as_renovate_itself() -> None:
    text = (ROOT / ".github/workflows/update-branches.yml").read_text(encoding="utf-8")
    # Renovate's pull requests take their place in the line, but not the release bot's,
    # and a conflicting one of Renovate gets no label and no comment: blueprint.py
    # next-branch decides, which tests/test_branches.py tests.
    assert "next-branch" in text
    # The bot's merge commits come from the release app, as Renovate's own commits
    # do, so Renovate doesn't take the branch for edited and keeps it current.
    assert "client-id: ${{ vars.RELEASE_AUTOMATION_CLIENT_ID }}" in text
    # Renovate commits as the bot user of the same app, whose name and author the
    # Renovate workflow takes from the token of the app.
    token = workflow_steps.step(
        "renovate.yml", "renovate", "Create a token of the release app"
    )
    assert token["with"]["client-id"] == "${{ vars.RELEASE_AUTOMATION_CLIENT_ID }}"
    named = workflow_steps.step(
        "renovate.yml", "renovate", "Name the bot user of the release app"
    )
    assert named["env"]["SLUG"] == "${{ steps.app.outputs.app-slug }}"


def test_the_branch_bot_moves_its_line_on_at_once() -> None:
    text = (ROOT / ".github/workflows/update-branches.yml").read_text(encoding="utf-8")
    events = triggers(text)
    # No workflow_run: GitHub created a run after the end of every check, and all but a
    # few skipped, each with a run of Bot health behind it (#819, decision 0151). The
    # bots after the checks start the bot when a check failed for good.
    assert set(events) == {
        "push",
        "pull_request_target",
        "schedule",
        "workflow_dispatch",
    }
    # Turning auto-merge on or off moves the line on; a merge into main does too, and
    # the schedule is the safety net.
    assert events["pull_request_target"] == [
        "    types: [auto_merge_enabled, auto_merge_disabled]"
    ]
    assert "often hours late" in text
    inputs = parse(text)["on"]["workflow_dispatch"]["inputs"]
    assert set(inputs) == {"after", "attempt"}
    assert all(field["type"] == "string" for field in inputs.values())
    assert all(field["default"] == "" for field in inputs.values())
    # A run for auto-merge shows as a check of its pull request, and one that the next
    # run cancelled as a failed one, on seven pull requests at once on 28 December 2026.
    # So its only job starts the bot in a run of its own, and nothing cancels it.
    start = job_in(text, "start")
    # A pull request from a fork takes its place in the line: the bot only reads it
    # from the API.
    assert condition_of(start) == (
        "!github.event.repository.fork && "
        "github.event_name == 'pull_request_target' && "
        "github.event.pull_request.base.ref == github.event.repository.default_branch"
    )
    assert "concurrency" not in start
    assert "environment" not in start
    assert start["permissions"] == {"actions": "write"}
    assert not steps_using(start, "actions/checkout")
    # The PR coach explains it on the pull request, and no job that never runs there.
    explained = tomllib.loads((ROOT / ".github/checks.toml").read_text("utf-8"))
    assert start["name"] in explained["check"]
    job = job_in(text, "update")
    assert job["name"] not in explained["check"]
    assert condition_of(job) == (
        "!github.event.repository.fork && github.event_name != 'pull_request_target'"
    )
    # The token of the job handles the runs of forks, with the one right that takes, so
    # that the release app needs none: the merges of the account that it names are the
    # ones whose runs the bot may approve (decision 0099).
    # The pull requests for their heads, whose replaced commits the bot cancels the runs
    # of (decision 0108).
    assert job["permissions"] == {
        "actions": "write",
        "contents": "read",
        "pull-requests": "read",
    }
    bot = next(step for step in job["steps"] if "next-branch" in step.get("run", ""))
    assert bot["env"] == {
        "GH_TOKEN": "${{ steps.app.outputs.token }}",
        "ACTIONS_TOKEN": "${{ github.token }}",
        "BOT_ACCOUNT": "${{ steps.app.outputs.app-slug }}[bot]",
        # Whether the settings made Reviews of main, which the release app passes, so
        # that the bot merges the pull requests of the bots past it (decision 0157).
        "REVIEWS_OF_MAIN": "${{ vars.REVIEWS_OF_MAIN }}",
        # The run of a check whose end started it: when GitHub couldn't start that
        # run, the line stays as it is (decision 0136).
        "AFTER": "${{ inputs.after }}",
        "ATTEMPT": "${{ inputs.attempt }}",
    }
    assert '"${after[@]}"' in bot["run"]
    assert "actions" not in app_permissions(job)
    # The token reads the checks and the statuses of the line.
    permissions = app_permissions(job)
    for permission, access in (
        ("checks", "read"),
        ("statuses", "read"),
        ("contents", "write"),
    ):
        assert permissions[permission] == access, permission
    # A group on the job: a run whose job skips, as for auto-merge that was turned on,
    # would otherwise cancel the run that updates.
    assert "concurrency" not in parse(text)
    assert job["concurrency"] == {
        "group": "update-branches",
        "cancel-in-progress": True,
    }
    # It checks out the default branch, without the token, and runs nothing of a pull
    # request: no value of the event reaches a command.
    [checkout] = steps_using(job, "actions/checkout")
    assert checkout["with"]["persist-credentials"] is False
    assert "ref" not in checkout["with"]
    # The script of the update, after the check of the release app.
    run = [
        step["run"]
        for step in job["steps"]
        if "run" in step and step["name"] != WAIT_FOR_DOCKER
    ][-1]
    assert "${{" not in run
    assert 'next-branch "${after[@]}" | tee -a "$GITHUB_STEP_SUMMARY"' in run
    # After the end of a check, the bot first asks whether GitHub started it.
    assert '[[ -n "$AFTER" ]]' in run
    assert 'after=(--after "$AFTER" --attempt "${ATTEMPT:-1}")' in run
    assert "set -o pipefail" in run
    dangerous = accepted_dangerous_triggers()
    assert "update-branches.yml" in dangerous


def test_a_check_that_failed_for_good_starts_the_branch_bot() -> None:
    job = after_the_checks_job("branches")
    condition = condition_of(job)
    # A pull request from a fork takes its place in the line, and its failed checks move
    # the line on as well: the bot only reads them from the API. Only those that a person
    # approved: GitHub holds no check of a fork on pull_request_target, so an edit of a
    # title every few seconds could keep cancelling the bot.
    assert condition.startswith("!github.event.repository.fork && ")
    assert (
        "(github.event.workflow_run.head_repository.full_name == github.repository || "
        "github.event.workflow_run.event == 'pull_request')" in condition
    )
    # The title's check runs on pull_request_target.
    assert (
        """contains(fromJSON('["pull_request", "pull_request_target"]'), """
        "github.event.workflow_run.event)" in condition
    )
    assert (
        """contains(fromJSON('["failure", "timed_out", "startup_failure"]'), """
        "github.event.workflow_run.conclusion)" in condition
    )
    # A failed test moves the line on only when it stays failed, at the second
    # attempt, since the job rerun runs it once more; the other checks move it on at
    # once: the same list as that of the flaky-test bot, without the release.
    assert "github.event.workflow_run.run_attempt > 1" in condition
    listed = re.search(
        r"contains\(fromJSON\('(\[[^\]]+\])'\), github\.event\.workflow_run\.name\)",
        condition,
    )
    assert listed
    quick = set(json.loads(listed[1]))
    assert quick == OTHER_CHECKS | SCANNER_WORKFLOWS | {"Renovate"}
    rerun = after_the_checks_job("rerun")
    assert quick == left_alone_by_the_flaky_test_bot(rerun) - {"Release"}
    # A check that passed for the head of a pull request of Renovate from a branch of
    # this repository starts the job as well: one that Renovate merges itself, with
    # GitHub's auto-merge off, the bot merges once every check of its head passed.
    assert (
        "(github.event.workflow_run.conclusion == 'success' && "
        "github.event.workflow_run.head_repository.full_name == github.repository && "
        "startsWith(github.event.workflow_run.head_branch, 'renovate/') && "
        "contains(github.event.workflow_run.pull_requests.*.head.sha, "
        "github.event.workflow_run.head_sha))" in condition
    )
    # The token of the job starts the workflow of the bot, which GitHub runs for a
    # dispatch of a job's token, and reads whether Renovate merges the pull request of
    # a check that passed itself.
    assert job["permissions"] == {"actions": "write", "pull-requests": "read"}
    start = job["steps"][-2]
    assert start["name"] == "Start the branch bot"
    assert start["env"] == {
        "GH_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "GH_REPO": "${{ github.repository }}",
        "RUN": "${{ github.event.workflow_run.id }}",
        "ATTEMPT": "${{ github.event.workflow_run.run_attempt }}",
        "NAME": "${{ github.event.workflow_run.name }}",
        "CONCLUSION": "${{ github.event.workflow_run.conclusion }}",
        "REVIEWS": "${{ vars.REVIEWS_OF_MAIN }}",
        "NUMBER": "${{ github.event.workflow_run.pull_requests[0].number }}",
        "SHA": "${{ github.event.workflow_run.head_sha }}",
        "INSTEAD": "the branch bot didn't start",
    }
    assert '"$REVIEWS" != on' in start["run"]
    assert "${{" not in start["run"]
    # A check that failed names its run, so that the bot moves its line on past it; one
    # that passed names none, as the bot then merges what passed.
    assert 'fields=(--field after="$RUN" --field attempt="$ATTEMPT")' in start["run"]
    assert 'tried gh workflow run update-branches.yml "${fields[@]}"' in start["run"]
    assert job["steps"][-1]["name"] == WAIT_FOR_DOCKER


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_failed_check_moves_the_line_of_the_branch_bot_on(
    projects: dict[str, Path], project: str
) -> None:
    # The bots after the checks start the branch bot after the workflows of the checks
    # of every kind of project; GitHub starts no run of the branch bot after the end of
    # a check by itself.
    root = ROOT if project == "blueprint" else projects[project]
    flows = root / ".github/workflows"
    after = (flows / "after-checks.yml").read_text(encoding="utf-8")
    update = (flows / "update-branches.yml").read_text(encoding="utf-8")
    assert "workflow_run" not in triggers(update)
    branches = job_in(after, "branches")
    assert "update-branches.yml" in branches["steps"][-2]["run"]
    renovate = "Renovate" in watched_after_the_checks(after)
    listed = '"Workflow security", "Renovate"]' in condition_of(branches)
    assert listed == renovate


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_branch_bot_brings_a_branch_up_to_date_across_changes_of_workflows(
    projects: dict[str, Path], project: str
) -> None:
    # Bringing a pull request up to date merges main into its branch. When main changed
    # a workflow since, GitHub refuses that merge to a token that may not change
    # workflows, and the line stood still behind such a pull request (#350): the token
    # of the branch bot may, as Renovate's does, and has nothing else beyond the line.
    root = ROOT if project == "blueprint" else projects[project]
    token = workflow_steps.step(
        "update-branches.yml", "update", "Create a token of the release app", root
    )
    assert {
        key: value
        for key, value in token["with"].items()
        if key.startswith("permission-")
    } == {
        "permission-checks": "read",
        "permission-contents": "write",
        "permission-pull-requests": "write",
        "permission-statuses": "read",
        "permission-workflows": "write",
    }


def test_a_beta_of_the_next_release_follows_every_change_for_users() -> None:
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    job = job_in(release, "release-please")
    beta = step_in(job, "beta")
    condition = condition_of(beta)
    assert "vars.BETA_CHANNEL == 'true'" in condition
    assert "github.event_name == 'push'" in condition
    assert "steps.release.outputs.release_created != 'true'" in condition
    # Dependency updates make no beta; the outputs carry a beta like a release.
    assert '"${BASH_REMATCH[3]}" == deps*' in beta["run"]
    assert (
        "steps.release.outputs.tag_name || steps.beta.outputs.tag"
        in (job["outputs"]["tag"])
    )
    assert 'gh release create "v$version" --draft --prerelease' in beta["run"]


def test_the_bots_after_the_checks_watch_what_runs_in_the_blueprint() -> None:
    # The checks of every kind of project are only templates here, whose jobs skip.
    after = (ROOT / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    assert (
        watched_after_the_checks(after)
        == {
            "CI (python)",
            "Variants",
            "Windows",
            "Release",
            "Issue assistant sync",
            "Downstream",
            # The check of the rules of Renovate, which the Renovate workflow runs here.
            "Renovate",
        }
        | OTHER_CHECKS
        | SCANNER_WORKFLOWS
    )
    # The flaky-test bot runs a failed test once more, at its first attempt.
    assert "github.event.workflow_run.run_attempt == 1" in condition_of(
        after_the_checks_job("rerun")
    )


# The workflows of the pull requests of the blueprint that the bots after the checks
# leave alone: the bots of the pull requests themselves, and the tools that check only
# their own set-up, in the pull requests that change it.
UNWATCHED = {
    "Area labels",
    "Update branches",
    "Dependabot maintenance",
    "Issue lifecycle",
    "Welcome",
    "Mutation",
}


def test_the_pr_coach_follows_the_checks_of_a_pull_request_of_the_blueprint() -> None:
    folder = ROOT / ".github/workflows"
    watched = watched_after_the_checks(
        (folder / "after-checks.yml").read_text(encoding="utf-8")
    )
    names = set()
    for path in folder.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        name = re.search(r"^name: (.+)$", text, re.M)
        assert name, path
        names.add(name[1])
        # The checks of the other kinds of project are only templates here.
        template = path.name.startswith("ci-") or path.name == "action-test.yml"
        if template and name[1] != "CI (python)":
            continue
        if re.search(r"^  pull_request(?:_target)?:", text, re.M):
            assert (name[1] in watched) != (name[1] in UNWATCHED), path.name
    assert names >= UNWATCHED


@pytest.mark.parametrize("kind", KINDS)
def test_the_bots_after_the_checks_watch_the_checks_of_the_project(
    projects: dict[str, Path], kind: str
) -> None:
    workflows = projects[kind] / ".github/workflows"
    after = (workflows / "after-checks.yml").read_text(encoding="utf-8")
    watched = watched_after_the_checks(after)
    names = {"Docker E2E"}
    for path in workflows.glob("*.yml"):
        name = re.search(r"^name: (.+)$", path.read_text(encoding="utf-8"), re.M)
        assert name, path
        # The checks of the project, and the installers of an Electron app.
        if path.name in ("ci.yml", "action-test.yml", "installers.yml"):
            names.add(name[1])
    # The Renovate workflow of the blueprint checks the rules of these projects, which
    # have no Renovate workflow of their own.
    assert watched == names | OTHER_CHECKS | SCANNER_WORKFLOWS | {"Release"}
    for job in ("rerun", "report"):
        assert left_alone_by_the_flaky_test_bot(job_in(after, job)) == (
            OTHER_CHECKS | SCANNER_WORKFLOWS | {"Release"}
        ), job
    assert "the blueprint sets them" not in after
    assert not (workflows / "flaky.yml").exists()
    assert not (workflows / "coverage.yml").exists()


def test_the_bots_after_the_checks_watch_the_other_tests_that_a_project_names(
    tmp_path: Path,
) -> None:
    # Visual tests or a bot that renders screenshots flake as the CI does.
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="home-assistant",
        test_workflows=" Visual check,Screenshot bot , ",
    )
    after = (project / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")

    assert (
        "    workflows: [CI (home-assistant), Docker E2E, Visual check, Screenshot bot, CodeQL,"
        in after
    )
    assert (
        watched_after_the_checks(after)
        == {
            "CI (home-assistant)",
            "Docker E2E",
            "Visual check",
            "Screenshot bot",
            "Release",
        }
        | OTHER_CHECKS
        | SCANNER_WORKFLOWS
    )
    # The fix bot reads them as well, and waits for one once its file keeps fixes.
    workflows = project / ".github/workflows"
    assert watched(project).listed == watched_after_the_checks(after)
    assert "Visual check" not in watched(project).keeping
    (workflows / "visual.yml").write_text(
        "name: Visual check\n\njobs:\n  visual:\n    steps:\n"
        "      - uses: actions/upload-artifact@v7\n        with:\n"
        "          name: fixes-visual\n",
        encoding="utf-8",
    )
    assert "Visual check" in watched(project).keeping
    assert "Screenshot bot" not in watched(project).keeping


@pytest.mark.parametrize("kind", KINDS)
def test_the_fix_bot_waits_for_the_checks_that_fix_in_every_kind(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    found = watched(project)
    after = (project / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    ci = re.search(
        r"^name: (.+)$",
        (project / ".github/workflows/ci.yml").read_text(encoding="utf-8"),
        re.M,
    )
    assert ci
    # Every workflow of the list counts, the checks that fix are waited for, and no long
    # run that keeps nothing, such as the tests of a browser and the scanners, is.
    assert found.listed == watched_after_the_checks(after)
    assert found.keeping == {ci[1], "Lint", "Docs"}
    assert found.awaited("pull_request") == {ci[1], "Lint"}
    # The run that ends last starts the bot however it ends, unless it never keeps a fix.
    bot = after[after.index("\n  fixes:\n") :]
    left_out = re.search(r"!contains\(fromJSON\('(\[[^']*\])'\)", bot)
    assert left_out
    assert not found.awaited("pull_request") & set(json.loads(left_out[1]))
    assert found.awaited("push") == {ci[1], "Lint", "Docs"}


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_takes_the_command_of_the_fix_bot(
    projects: dict[str, Path], kind: str
) -> None:
    # /fix on a pull request, also from a fork, in every kind: the blueprint's workflow,
    # which reads the fixes of the list of after-checks.yml of the project, and checks
    # out blueprint.py, which the project has under .github.
    project = projects[kind]
    rendered = (project / ".github/workflows/commands.yml").read_text(encoding="utf-8")
    assert rendered == (ROOT / ".github/workflows/commands.yml").read_text(
        encoding="utf-8"
    )
    assert (project / ".github/blueprint.py").is_file()
    assert watched(project).keeping
    job = workflow_steps.job("commands.yml", "fix", project)
    assert job["environment"] == {"name": "release", "deployment": False}
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert ".github/workflows/commands.yml" in owned.splitlines()
    # zizmor accepts its start on issue_comment, with the reason, in every kind.
    zizmor = (project / ".github/zizmor.yml").read_text(encoding="utf-8")
    assert zizmor == (ROOT / ".github/zizmor.yml").read_text(encoding="utf-8")


def test_zizmor_accepts_only_the_comment_trigger_of_the_command_fix() -> None:
    # The fix bot starts on a new comment, reads it only as text and checks out main.
    text = (ROOT / ".github/workflows/commands.yml").read_text(encoding="utf-8")
    assert triggers(text) == {"issue_comment": ["    types: [created]"]}
    rules = load_yaml((ROOT / ".github/zizmor.yml").read_text(encoding="utf-8"))
    accepted = {
        rule
        for rule, found in rules["rules"].items()
        if "commands.yml" in found["ignore"]
    }
    assert accepted == {"dangerous-triggers"}
    assert "commands.yml" in accepted_dangerous_triggers()


@pytest.mark.parametrize("names", ["Visual: check", "Visual check]", "Bot # 2", "`x`"])
def test_the_other_tests_of_a_project_are_named_as_their_workflows_are(
    tmp_path: Path, names: str
) -> None:
    # The names go into a list of YAML in the workflow.
    with pytest.raises(ValueError, match="test_workflows"):
        render(
            tmp_path,
            project_name="Demo",
            description="A demo.",
            project_type="generic",
            test_workflows=names,
        )


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_for_cancelled_checks_watches_every_required_check(
    projects: dict[str, Path], project: str
) -> None:
    # A late run for an older commit may cancel the run of any of them.
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    required = set(settings["branch"]["required_checks"])
    watched = watched_after_the_checks(
        (root / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    )
    providers = set()
    for path in (root / ".github/workflows").glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        if required & check_names(text):
            name = re.search(r"^name: (.+)$", text, re.M)
            assert name, path
            providers.add(name[1])
            # Runs of a pull request cancel the older runs of the same one.
            assert "cancel-in-progress:" in text, path
    assert providers >= OTHER_CHECKS
    assert providers <= watched


def test_the_flaky_test_bot_leaves_the_other_required_checks_alone() -> None:
    # Their checks fail the same way again, or, as the changelog, pass once the pull
    # request changed: no flaky test either way, and neither are the rules of
    # Renovate. The release has a bot of its own.
    left_alone = OTHER_CHECKS | SCANNER_WORKFLOWS | {"Renovate", "Release"}
    assert left_alone_by_the_flaky_test_bot(after_the_checks_job("rerun")) == left_alone
    # Downstream updates the repositories as they are: one that changed in between, as
    # player-switch-for-autodarts merged what a pull request needed between the two
    # attempts of a run (#868), lets it pass at its second, with no flaky test.
    assert left_alone_by_the_flaky_test_bot(after_the_checks_job("report")) == (
        left_alone | {"Downstream"}
    )


def explain_parts_step(check: str, failed: list[tuple[str, str]]) -> dict[str, Any]:
    """The last step of the job of a check that runs several others, parsed: the PR
    coach explains each of them that failed, by its condition and its name."""
    return {
        "name": "Explain the failure",
        "if": "failure()",
        "env": {
            "CHECK": check,
            "FAILED": "".join(
                f"${{{{ {found} && '{name}' || '' }}}}\n" for found, name in failed
            ),
        },
        "run": "script=.github/blueprint.py\n"
        '[[ -f "$script" ]] || script=blueprint.py\n'
        f"{NO_BLUEPRINT_PY}\n"
        'mapfile -t parts < <(grep . <<<"$FAILED" || true)\n'
        'python3 "$script" coach explain "$CHECK" --parts "${parts[@]}"\n',
    }


# The checks that the job of each of these checks runs, in the order of its steps.
PARTS = {
    "lint": [
        "workflow-lint",
        "allowed-actions",
        "reuse",
        "markdown",
        "blueprint-code",
        "issue-assistant",
        "dco",
        "ownership",
    ],
    "conventional title": ["conventional title", "labels of the title", "changelog"],
    "home-assistant": ["hacs", "hassfest", "oldest-home-assistant"],
    "dependency-review": [
        "dependency-review",
        "exceptions of the review",
        "age of the refresh",
    ],
}


# Only what the PR coach needs, and only after a failure, for a job that checks out
# nothing else.
COACH_CHECKOUT = {
    "if": "failure()",
    "with": {"persist-credentials": False, "sparse-checkout": ".github\nblueprint\n"},
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_required_check_explains_its_failure(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    jobs = {}
    for text in workflows(root).values():
        explained_under_their_comments(text)
        for job in parse(text)["jobs"].values():
            if "name" in job:
                jobs[job["name"]] = job
    explained = Catalog.load(root)
    for check in settings["branch"]["required_checks"]:
        job = jobs[check]
        # The summary and the annotation of the check say how to fix it, those of a
        # check that runs several others for each of them that failed.
        if check in PARTS:
            failed = re.findall(
                r"^\$\{\{ (.+) && '([^']+)' \|\| '' \}\}$",
                job["steps"][-1]["env"]["FAILED"],
                re.M,
            )
            assert [name for _, name in failed] == PARTS[check], check
            assert job["steps"][-1] == for_the_job(
                job, explain_parts_step(check, failed)
            ), check
            for found, name in failed:
                assert explained.check(name), name
                # Each step runs also when one before it failed, so that the check
                # reports all of them.
                for step in re.findall(r"steps\.([\w-]+)\.outcome", found):
                    reported = step_in(job, step)
                    if name != PARTS[check][0]:
                        assert condition_of(reported).startswith("${{ !cancelled()")
        else:
            assert job["steps"][-1] == for_the_job(job, explain_step(check)), check
        before = job["steps"][:-1]
        checkouts = steps_using({"steps": before}, "actions/checkout")
        assert len(checkouts) == 1, check
        [checkout] = checkouts
        assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", checkout["uses"])
        # A job that checks nothing out gets only what the PR coach needs.
        if {key: checkout.get(key) for key in ("if", "with")} == COACH_CHECKOUT:
            assert before[-1] == checkout
            assert any("run" in step for step in before[:-1])


def test_the_checks_of_a_matrix_explain_each_failure() -> None:
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    variant = job_in(variants, "variant")
    name = (
        "${{ matrix.start == 'new' && 'variant' || matrix.start }}"
        " (${{ matrix.answers || matrix.kind }})"
    )
    assert variant["name"] == name
    assert variant["steps"][-1] == for_the_job(variant, explain_step(name))
    explained_under_their_comments(variants)
    # zizmor and the scanners of the pull requests, which aren't required checks, and
    # the fuzzing, explain theirs too, and so does the check of the rules of Renovate.
    for workflow, job, check in (
        ("zizmor", "zizmor", "zizmor"),
        ("links", "links", "links"),
        ("fuzz", "fuzz", "fuzz"),
        ("renovate", "validate", "renovate rules"),
    ):
        text = (ROOT / f".github/workflows/{workflow}.yml").read_text(encoding="utf-8")
        found = job_in(text, job)
        assert found["steps"][-1] == for_the_job(found, explain_step(check)), workflow
        explained_under_their_comments(text)
        assert Catalog.load(ROOT).check(check), check
    # And the checks on Windows, whose runner has python, not python3.
    windows = (ROOT / ".github/workflows/windows.yml").read_text(encoding="utf-8")
    checks = job_in(windows, "check")
    assert checks["steps"][-1] == for_the_job(
        checks, explain_step("check (Windows)", "python")
    )
    explained_under_their_comments(windows)


# The checks that a job of several checks replaced. Their own jobs ran for one more
# release, until the settings bot of every repository required the new job instead;
# the release after it removed them (#447).
REPLACED = {
    "lint": ["workflow-lint", "reuse", "markdown", "issue-assistant", "dco"],
    "conventional title": ["changelog"],
    "home-assistant": ["hacs", "hassfest"],
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_job_of_several_checks_replaces_their_jobs_in_the_required_checks(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    required = settings["branch"]["required_checks"]
    names = set()
    for workflow in workflows(root).values():
        names |= {job.get("name") for job in parse(workflow)["jobs"].values()}
    home_assistant = project == "home-assistant"
    for check, replaced in REPLACED.items():
        # No job of a replaced check is left to wait for a runner, in no kind of
        # project, and the blueprint itself, which has the workflows of every kind.
        assert not set(replaced) & names, check
        if check == "home-assistant" and not home_assistant:
            assert check not in required
            continue
        assert check in required, check
        assert not set(replaced) & set(required), check
    assert "prose" not in names


def test_one_job_runs_every_linter_and_reports_each_one() -> None:
    lint = job_in(
        (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8"), "lint"
    )
    after = "${{ !cancelled() && steps.checkout.outcome == 'success'"
    for name in (
        "Lint the workflows",
        "Check that the allowed actions let every action start",
        "Check that every file names its license",
        "Lint the Markdown of every document",
        "Lint the code of the blueprint",
        "Check the issue assistant's set-up",
        "Check the sign-off of every commit",
    ):
        # Each linter runs also when one before it failed, but not without the files.
        assert condition_of(step_in(lint, name)).startswith(after), name
    # REUSE runs its image, pinned to a digest, without the action, which builds an
    # image of its own in every run.
    assert "fsfe/reuse-action" not in values_of(lint)
    assert re.search(r"^fsfe/reuse:[\d.]+@sha256:[0-9a-f]{64}$", values_of(lint), re.M)
    assert "GIT_CONFIG_KEY_0=safe.directory" in values_of(lint)
    # The hints at the prose never fail the check.
    hints = "Hint at the spelling and the style of the changed documents"
    for name in ("Find the changed documents", hints):
        assert step_in(lint, name)["continue-on-error"] is True, name
    steps = lint["steps"]
    setup = steps[steps.index(step_in(lint, hints)) - 1]
    assert setup["uses"].startswith("actions/setup-node@")
    assert setup["continue-on-error"] is True
    # The Node of the Biome of the blueprint, whose step fails the check.
    [blueprint] = [
        step for step in steps_using(lint, "actions/setup-node") if step != setup
    ]
    assert "continue-on-error" not in blueprint
    assert steps.index(blueprint) + 1 == steps.index(
        step_in(lint, "Lint the code of the blueprint")
    )
    # Markdownlint fixes the head of the pull request after every other linter, as
    # the fixes of lint, and the PR coach explains last.
    names = names_of(lint)
    head = names.index("Take the commit that the fixes start from")
    assert names.index(hints) < head
    assert "steps.markdown.outcome == 'failure'" in values_of(lint["steps"][head:])
    fixes = [
        index
        for index, step in enumerate(lint["steps"])
        if step.get("with", {}).get("name") == "fixes-lint"
    ]
    # The upload and its second try (#1095).
    assert len(fixes) == 2
    assert fixes[1] < names.index("Explain the failure") == len(names) - 1
    # The sign-off and the changed documents need the history.
    assert any(
        step.get("with", {}).get("fetch-depth") == 0
        for step in steps_using(lint, "actions/checkout")
    )


def test_a_pull_request_fails_that_runs_an_action_that_the_list_lacks() -> None:
    # The list of the allowed actions lets every action that a workflow runs start,
    # also those that these run in turn (#275): from the files of the pull request,
    # with the token of the job, which reads the files of the public actions, and the
    # blueprint.py of the repository, or that of the blueprint itself.
    lint = job_in(
        (ROOT / ".github/workflows/lint.yml").read_text(encoding="utf-8"), "lint"
    )
    step = step_in(lint, "Check that the allowed actions let every action start")
    assert step["id"] == "allowed-actions"
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert step["run"] == (
        "script=.github/blueprint.py\n"
        '[[ -f "$script" ]] || script=blueprint.py\n'
        'python3 "$script" settings actions\n'
    )
    # And so does every kind of project, new or updated from the latest release, and
    # each repository that takes the blueprint, before a release brings the change.
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    variant = job_in(variants, "variant")
    name = "Check that the allowed actions of the project let every action start"
    step = step_in(variant, name)
    assert "if" not in step
    assert step["working-directory"] == "${{ env.PROJECT }}"
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert step["run"] == "python3 .github/blueprint.py settings actions"
    names = names_of(variant)
    for rendering in (
        "Render the project from this commit",
        "Render the project from the latest release and update it to this commit",
    ):
        assert names.index(rendering) < names.index(name)


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_check_of_the_signatures_starts_on_every_push_and_runs_nothing_of_the_pull_request(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    workflow = parse(
        (root / ".github/workflows/pull-request-title.yml").read_text(encoding="utf-8")
    )
    # This event needs no approval of a maintainer, also for a fork, and runs the code
    # of the default branch.
    assert workflow["on"]["pull_request_target"]["types"] == [
        "opened",
        "edited",
        "reopened",
        "synchronize",
    ]
    job = workflow["jobs"]["signatures"]
    assert job["name"] == "signed commits"
    # It writes nothing but the cancel of the runs of the commits that a push replaced.
    assert job["permissions"] == {
        "actions": "write",
        "contents": "read",
        "pull-requests": "read",
    }
    [checkout] = steps_using(job, "actions/checkout")
    assert "ref" not in checkout["with"]
    assert checkout["with"]["persist-credentials"] is False
    check = next(
        step
        for step in job["steps"]
        if step.get("name") == "Check the signature of every commit"
    )
    assert check["env"]["BASE"] == "${{ github.event.pull_request.base.ref }}"
    assert 'coach signatures "$NUMBER" --base "$BASE"' in check["run"]
    # GitHub's own rule blocks the merge: no repository changes its settings for it.
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert "signed commits" not in settings["branch"]["required_checks"]
    # The coach starts after it, and explains it.
    assert job["steps"][-1] == for_the_job(job, explain_step("signed commits"))
    assert Catalog.load(root).check("signed commits")
    # A contributor learns it before the first push, apart from the sign-off.
    for name in ("CONTRIBUTING.md", ".github/pull_request_template.md", "AGENTS.md"):
        text = (root / name).read_text(encoding="utf-8")
        assert "`git commit -s`" in text, name
        assert "`git commit -S`" in text, name


def run_of_a_check(**fields: Any) -> dict[str, Any]:
    """A run of a check of a pull request of the repository, of the head of it, that a
    newer run cancelled at its first attempt."""
    return {
        "name": "CI (python)",
        "event": "pull_request",
        "conclusion": "cancelled",
        "run_attempt": 1,
        "head_sha": "new",
        "head_branch": "feat/x",
        "head_repository.full_name": "owner/repo",
        "heads": ["new"],
        "main": "merged",
        "triggering_actor.login": "someone",
    } | fields


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
@pytest.mark.parametrize("name", ["rerun", "cancelled", "coach"])
def test_a_run_of_a_replaced_commit_starts_no_job_after_the_checks(
    projects: dict[str, Path], project: str, name: str
) -> None:
    # The concurrency of the checks and the bot for replaced commits cancel such runs by
    # the hundred on a busy day, so each job that only finds out takes a runner for
    # nothing. The heads of the open pull requests of its branch are in the event.
    root = ROOT if project == "blueprint" else projects[project]
    runs = job_expression(
        condition_of(workflow_steps.job("after-checks.yml", name, root))
    )
    # The head of a pull request.
    assert runs(run_of_a_check())
    assert runs(run_of_a_check(event="pull_request_target"))
    # A commit that a newer push replaced, and a pull request that closed.
    assert not runs(run_of_a_check(heads=["newer"]))
    assert not runs(run_of_a_check(heads=[]))
    assert not runs(run_of_a_check(event="pull_request_target", heads=["newer"]))
    # A second pull request with the same head still has it.
    assert runs(run_of_a_check(heads=["newer", "new"]))
    # GitHub names no pull request for a run of a fork, whose jobs ask GitHub themselves.
    fork = run_of_a_check(heads=[], **{"head_repository.full_name": "someone/repo"})
    assert runs(fork)
    if name == "coach":
        assert not runs(run_of_a_check(event="push", heads=[]))
        return
    # A run of main names no pull request either: the event names the head of main, so
    # that a run which the push after it cancelled starts no job.
    main = {"event": "push", "head_branch": "main", "heads": []}
    assert runs(run_of_a_check(**main, main="new"))
    assert not runs(run_of_a_check(**main, main="newer"))


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
@pytest.mark.parametrize(
    ("name", "check"), [("rerun", "CI (python)"), ("stopped", "CodeQL")]
)
def test_the_first_try_of_a_run_of_a_fork_is_its_second_attempt(
    projects: dict[str, Path], project: str, name: str, check: str
) -> None:
    # GitHub holds each run of a pull request from a fork, and an approval starts it as
    # its second attempt (decision 0099): with the first alone, no run of a fork ever
    # got its one more try.
    root = ROOT if project == "blueprint" else projects[project]
    runs = job_expression(
        condition_of(workflow_steps.job("after-checks.yml", name, root))
    )
    fork = {"heads": [], "head_repository.full_name": "someone/repo"}
    failed = {"name": check, "conclusion": "failure"}
    assert runs(run_of_a_check(**failed))
    assert not runs(run_of_a_check(**failed, run_attempt=2))
    assert runs(run_of_a_check(**failed, **fork))
    assert runs(run_of_a_check(**failed, **fork, run_attempt=2))
    assert not runs(run_of_a_check(**failed, **fork, run_attempt=3))
    # A run of a schedule or by hand has no head to compare.
    weekly = {"event": "schedule", "head_branch": "main", "heads": []}
    assert runs(run_of_a_check(**failed, **weekly, main="newer"))


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_for_replaced_commits_needs_no_runner_of_its_own(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    # On every new commit of a pull request: a step of a job that runs anyway on every
    # push, also from a fork, that is no required check and runs nothing of the pull
    # request, whatever its check of the signatures found.
    title = parse(
        (root / ".github/workflows/pull-request-title.yml").read_text("utf-8")
    )
    job = title["jobs"]["signatures"]
    step = next(s for s in job["steps"] if "stale-runs" in s.get("run", ""))
    assert condition_of(step) == (
        "${{ !cancelled() && github.event.action == 'synchronize'"
        " && steps.blocks.outcome != 'failure' }}"
    )
    assert "${{" not in step["run"]
    assert job["permissions"]["actions"] == "write"
    assert not steps_using(job, "actions/labeler")
    names = [s.get("name", "") for s in job["steps"]]
    assert names.index(step["name"]) > names.index(
        "Check the signature of every commit"
    )
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert job["name"] not in settings["branch"]["required_checks"]
    # On every merge: the branch bot, with the token of its job.
    update = workflow_steps.job("update-branches.yml", "update", root)
    assert update["permissions"]["actions"] == "write"
    assert update["permissions"]["pull-requests"] == "read"
    # Neither has a job of its own, and neither workflow starts for it.
    assert list(title["jobs"]) == ["title", "signatures"]


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_for_replaced_commits_cancels_only_the_checks(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    checks = checks_of(root)
    # Every kind of project has the checks of its pull requests in the list...
    assert {"Lint", "Pull request title", "Quick checks", "CodeQL"} <= checks
    assert any(name.startswith("CI (") for name in checks) or project == "blueprint"
    # ...and no bot that does something when a pull request closes, and no release.
    assert checks.isdisjoint(UNWATCHED - {"Mutation"} | {"Release", "After the checks"})


def test_the_check_of_the_title_checks_the_changelog_as_well() -> None:
    workflow = (ROOT / ".github/workflows/pull-request-title.yml").read_text(
        encoding="utf-8"
    )
    title = job_in(workflow, "title")
    assert "Require an entry in the changelog for a change for users" in names_of(title)
    assert (
        condition_of(step_in(title, "entry"))
        == "${{ !cancelled() && steps.blocks.outcome != 'failure' }}"
    )
    assert condition_of(step_in(title, "fragments")).startswith("${{ !cancelled() &&")
    # It reads the files of the pull request through the API and sets its labels.
    assert title["permissions"]["pull-requests"] == "write"
    # One job for both, which no runner of a job changelog waits beside any more
    # (#447); the signatures of the commits are no part of the required title.
    assert list(parse(workflow)["jobs"]) == ["title", "signatures"]


@pytest.mark.parametrize("kind", KINDS)
def test_one_job_runs_codeql_for_every_language(
    projects: dict[str, Path], kind: str
) -> None:
    codeql = (projects[kind] / ".github/workflows/codeql.yml").read_text(
        encoding="utf-8"
    )
    languages = re.findall(r"^          languages: (.+)$", codeql, re.M)
    assert languages == [CODEQL[kind]]
    assert "matrix" not in codeql
    assert re.findall(r"^  ([\w-]+):\n    name: (.+)$", codeql, re.M) == [
        ("codeql", "codeql")
    ]
    # Each language keeps the category of its analysis, under which code scanning
    # keeps its alerts, and the results go up once, after every analysis.
    assert "          upload: never\n" in codeql
    assert """'.runs[].automationDetails = {id: $id}'""" in codeql
    assert '--arg id "/language:$language/"' in codeql
    pins = set(re.findall(r"uses: github/codeql-action/\w+(@\w+)", codeql))
    assert len(pins) == 1
    assert codeql.index("upload-sarif@") > codeql.index("analyze@")


def test_codeql_reads_every_language_that_the_blueprint_brings() -> None:
    # A new alert in the JavaScript of the blueprint stopped the update to 1.34.0 in the
    # repositories whose CodeQL reads JavaScript, while that of the blueprint read none.
    init = workflow_steps.step("codeql.yml", "codeql", "Initialize the analysis")
    languages = init["with"]["languages"].split(", ")

    assert list((ROOT / ".github").rglob("*.py"))
    assert list((ROOT / ".github").rglob("*.mjs"))
    assert languages == ["python", "javascript-typescript", "actions"]


def test_the_pr_coach_reads_the_checks_and_runs_no_code_of_the_pull_request() -> None:
    job = after_the_checks_job("coach")
    assert job["name"] == "PR coach"
    assert condition_of(job) == (
        "!github.event.repository.fork && "
        """contains(fromJSON('["pull_request", "pull_request_target"]'), github.event.workflow_run.event) && """
        "(github.event.workflow_run.head_repository.full_name != github.repository || "
        "contains(github.event.workflow_run.pull_requests.*.head.sha, github.event.workflow_run.head_sha))"
    )
    # One report at a time for each commit, the newest last, and none cancelled.
    assert job["concurrency"] == {
        "group": "${{ github.workflow }}-coach-${{ github.event.workflow_run.head_sha }}",
        "cancel-in-progress": False,
    }
    assert job["permissions"] == {
        "actions": "read",
        "checks": "read",
        "contents": "read",
        "pull-requests": "write",
        "security-events": "read",
    }
    after = (ROOT / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    assert (
        "      actions: read # the coverage reports, the website and the parts that the "
        "workflows kept\n" in after
    )
    # The default branch, which the run is of, and only blueprint.py with the
    # explanations; nothing of the pull request.
    [checkout] = steps_using(job, "actions/checkout")
    assert checkout["with"] == {
        "persist-credentials": False,
        "sparse-checkout": ".github\nblueprint\n",
    }
    # The values of the event reach the script as variables only.
    fetch = script_of(job, "Fetch the coverage reports of the head and of main")
    script = script_of(job, "Keep the one report of the PR coach up to date")
    assert "${{" not in fetch + script
    assert '--repo "$GH_REPO" coach report "$SHA" --pull "$NUMBER"' in script
    # The coverage is fetched in every run, also one that a bot started: the bots push
    # to pull requests of people too (update branches, the fix bot, the diagram bot).
    step = step_in(job, "Fetch the coverage reports of the head and of main")
    assert "if" not in step
    assert "actor.type" not in values_of(job)
    variables = {
        name: value
        for each in job["steps"]
        for name, value in each.get("env", {}).items()
    }
    assert variables["SHA"] == "${{ github.event.workflow_run.head_sha }}"
    assert variables["NUMBER"] == (
        "${{ github.event.workflow_run.pull_requests[0].number }}"
    )


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_gets_the_pr_coach(projects: dict[str, Path], kind: str) -> None:
    project = projects[kind]
    github = project / ".github"
    assert (github / "checks.toml").read_text(encoding="utf-8") == (
        ROOT / ".github/checks.toml"
    ).read_text(encoding="utf-8")
    # The explanations of the project's own checks: only an example to start from.
    own = (github / "checks.project.toml").read_text(encoding="utf-8")
    assert tomllib.loads(own) == {}
    assert '# [check."e2e (*)"]' in own
    # It says how a step of the project keeps the flaky-test bot from running it again.
    assert "# rerun = true\n" in own
    # Every required check and every step of its checks is explained, and each link
    # leads to a section of its contributing guide.
    explained = Catalog.load(project)
    required = tomllib.loads((github / "repository.toml").read_text(encoding="utf-8"))
    checks = required["branch"]["required_checks"]
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    steps = re.findall(r'^step "(.+)"$', check, re.M)
    assert missing(explained, checks, steps) == []
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    anchors = {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#+ (.+)$", contributing, re.M)
    }
    assert "when-a-check-fails" in anchors
    used = [explained.check(name) for name in checks]
    used += [explained.step(name) for name in steps]
    for entry in used:
        assert entry
        if entry.docs.startswith("CONTRIBUTING.md#"):
            assert entry.docs.removeprefix("CONTRIBUTING.md#") in anchors, entry.key
    # A step that fails is explained; nothing else sets the trap of the script.
    assert check.count("\ntrap coach EXIT\n") == 1
    assert re.findall(r"^trap ", check, re.M) == ["trap "]


# What each kind of project fixes by a command when its checks fail, besides the text
# files, the pages, the lock files of pip-compile and the versions of every kind: the
# format and the lint, and the lock files of Composer and npm.
FIXED_STEPS = {
    "python": ["Ruff"],
    "github-action": ["Ruff"],
    "home-assistant": ["Ruff"],
    "php": ["Composer", "Coding standard", "Psalm"],
    "node": ["Package lock", "Lint and format"],
    "container": [],
    "generic": [],
}


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_fixes_what_a_command_can_fix(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    github = project / ".github"
    # The tool of the fix bot, as the blueprint has it.
    assert (github / "blueprint/fixes.py").read_text(encoding="utf-8") == (
        ROOT / "blueprint/fixes.py"
    ).read_text(encoding="utf-8")
    # Every explanation says how it fixes itself, or why it can't.
    explained = Catalog.load(project)
    assert undeclared(explained) == []
    # The check of the project runs the commands of its steps when it fails, on the
    # head of the pull request, and keeps what they fixed before it explains itself.
    ci = (github / "workflows/ci.yml").read_text(encoding="utf-8")
    check = job_in(ci, "check")
    name = check["name"]
    assert re.fullmatch(r"check \(.+\)", name)
    stack = name.removeprefix("check (").removesuffix(")")
    assert any(
        step.get("with", {}).get("fetch-depth") == 2
        for step in steps_using(check, "actions/checkout")
    )
    names = names_of(check)
    fix = names.index("Fix what a command can fix")
    keep = names.index("Keep the fixes for the fix bot")
    assert fix < keep < names.index("Explain the failure")
    assert step_in(check, "Fix what a command can fix")["env"]["CHECK"] == name
    steps = [step for step, _ in fixers(explained, project, name)]
    expected = [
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
        # The order, the stale texts and the copies of the catalogs.
        *(["Translations"] if kind in TRANSLATED else []),
        "Version",
        *FIXED_STEPS.get(stack, []),
    ]
    assert list(dict.fromkeys(steps)) == expected, stack
    # Lint keeps what markdownlint fixed, and the fix bot after the checks takes the
    # fixes of both, with the CI of this kind among the workflows that it follows.
    lint = (github / "workflows/lint.yml").read_text(encoding="utf-8")
    assert any(
        step.get("with", {}).get("name") == "fixes-lint"
        for step in job_in(lint, "lint")["steps"]
    )
    after = (github / "workflows/after-checks.yml").read_text(encoding="utf-8")
    assert {name.replace("check", "CI"), "Lint"} <= watched_after_the_checks(after)
    bot = job_in(after, "fixes")
    # Of main alone: for a pull request, the coach says whether a check kept a fix.
    [left_out] = re.findall(r"!contains\(fromJSON\('(\[[^']*\])'\)", condition_of(bot))
    assert not {name.replace("check", "CI"), "Lint"} & set(json.loads(left_out))
    assert "Dennis-Otto" not in values_of(bot)
    # The title and the entry of the changelog fix themselves in every kind as well: the
    # check of the title that starts them is among the workflows that it follows.
    assert "Pull request title" in watched_after_the_checks(after)
    own = job_in(after, "own-branch")
    assert "'Pull request title'" in condition_of(own)
    assert "Dennis-Otto" not in values_of(own)


def test_every_explanation_belongs_to_a_check_or_a_step(
    projects: dict[str, Path],
) -> None:
    # Of a job of a workflow, of a step of scripts/check.sh of some kind of project,
    # or of CodeQL, the check of GitHub's code scanning, which no workflow names.
    names = {"CodeQL"}
    steps = set()
    for root in (ROOT, *projects.values()):
        for text in workflows(root).values():
            names.update(
                job["name"] for job in parse(text)["jobs"].values() if "name" in job
            )
        check = (root / "scripts/check.sh").read_text(encoding="utf-8")
        steps.update(re.findall(r'^ *step "(.+)"$', check, re.M))
    # A name of a matrix, with its expressions, stands for every name it can be.
    matrix = [
        re.compile(".+".join(map(re.escape, re.split(r"\$\{\{.+?\}\}", name))))
        for name in names
        if "${{" in name
    ]
    explained = Catalog.load(ROOT)
    for key in explained.checks:
        sample = key.replace("*", "x")
        assert any(fnmatch.fnmatchcase(name, key) for name in names) or any(
            pattern.fullmatch(sample) for pattern in matrix
        ), key
    assert set(explained.steps) <= steps, set(explained.steps) - steps


# In the copy of the mutation tests, the tool is the code with the mutants.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_the_pr_coach_runs_in_every_repository(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # On a copy and without the folder for bytecode of the run, as the settings tool.
    project = shutil.copytree(projects[kind], tmp_path / kind)

    def coach(*arguments: str) -> subprocess.CompletedProcess[str]:
        environment = {
            name: value
            for name, value in without_bytecode_prefix(os.environ).items()
            if not name.startswith("GITHUB_")
        }
        return subprocess.run(
            [sys.executable, ".github/blueprint.py", "coach", *arguments],
            cwd=project,
            capture_output=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )

    verified = coach("verify")
    assert verified.returncode == 0, verified.stderr
    explained = coach("explain", "--step", "Text files")
    assert explained.returncode == 0, explained.stderr
    assert explained.stdout.startswith("PR coach: Text files (scripts/check.sh)\n")
    assert not (project / ".github/blueprint/__pycache__").exists()


def test_the_bot_for_cancelled_checks_only_starts_the_runs_of_the_head_again() -> None:
    cancelled = workflow_steps.job("after-checks.yml", "cancelled")
    assert "github.event.workflow_run.conclusion == 'cancelled'" in cancelled["if"]
    events = """contains(fromJSON('["pull_request", "pull_request_target"]'), github.event.workflow_run.event)"""
    assert events in cancelled["if"]
    # The runs of a push to main cancel each other too, but only those of main, never
    # those of a push to another branch or of a fork.
    main = (
        "(github.event.workflow_run.event == 'push' &&"
        " github.event.workflow_run.head_branch == github.event.repository.default_branch &&"
        " github.event.workflow_run.head_repository.full_name == github.repository &&"
        " github.event.workflow_run.head_sha == github.sha)"
    )
    # A run for the head of a pull request; a run for a commit that a newer one replaced
    # starts no job at all, and a run from a fork asks GitHub in the step.
    head = (
        "(github.event.workflow_run.head_repository.full_name != github.repository ||"
        " contains(github.event.workflow_run.pull_requests.*.head.sha, github.event.workflow_run.head_sha))"
    )
    assert f"(({events} && {head}) || {main})" in condition_of(cancelled)
    # Twice at most, whatever cancels the run again.
    assert "github.event.workflow_run.run_attempt < 3" in cancelled["if"]
    # It reads the runs, their checks, pull requests and the head of main and starts a
    # run again; it checks out nothing.
    assert cancelled["permissions"] == {
        "actions": "write",
        "checks": "read",
        "contents": "read",
        "pull-requests": "read",
    }
    steps = cancelled["steps"]
    assert not any("actions/checkout" in found.get("uses", "") for found in steps)
    # Every job of a run that lost a race starts again, so that each of its checks
    # reports; of a run that ran out of time, only the jobs that it cancelled.
    script = workflow_steps.step("after-checks.yml", "cancelled", CANCELLED_STEP)["run"]
    assert script.count('tried gh run rerun "$RUN" &&') == 1
    assert script.count('tried gh run rerun "$RUN" --failed)') == 1
    # The values of the event reach the scripts as variables only.
    assert not any("${{" in found.get("run", "") for found in steps)


CANCELLED_STEP = "Run the checks of the head of a pull request or of main again"


def run_the_bot_for_cancelled_checks(
    tmp_path: Path,
    pull: str,
    newer: str,
    message: str,
    head: str | None = None,
    *,
    attempt: int = 1,
    tests: str = "false",
    state: str = "completed 1",
    rerun: Answer | None = None,
    held: str = "",
) -> tuple[list[str], str]:
    # A run from a fork has the conclusion held at its first attempt. gh answers as the API does, after the filters of jq. With the head of main, the
    # run is one of a push to main.
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "cancelled",
        CANCELLED_STEP,
        answers=[
            Answer(pulls_of("someone:feature" if held else "o:feature"), f"{pull}\n"),
            exact("api repos/o/r/actions/runs/5/attempts/1 --jq .conclusion", held),
            Answer(r"api repos/o/r/git/ref/heads/main --jq \.object\.sha", f"{head}\n"),
            Answer(
                r"api repos/o/r/actions/workflows/3/runs\?head_sha=abc1234def"
                r" --paginate --jq .+",
                f"{newer}\n",
            ),
            Answer(
                rf"api repos/o/r/actions/runs/5/attempts/{attempt}/jobs --paginate --jq .+",
                "11\n12\n",
            ),
            Answer(
                r"api repos/o/r/check-runs/1[12]/annotations --paginate"
                r" --jq \.\[\]\.message",
                f"{message}\n",
            ),
            Answer(r"api repos/o/r/actions/runs/5 --jq .+", f"{state}\n"),
            exact("run rerun 5"),
            rerun or exact("run rerun 5 --failed"),
        ],
        env={
            "RUN": "5",
            "ATTEMPT": str(attempt),
            "TESTS": tests,
            "WORKFLOW": "3",
            "NAME": "CodeQL",
            "SHA": "abc1234def",
            "EVENT": "pull_request" if head is None else "push",
            "BRANCH": "feature" if head is None else "main",
            "HEAD_REPO": "someone/r" if held else "o/r",
        },
    )
    assert done.returncode == 0, done.stderr
    return done.commands, done.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("pull", "newer", "message", "summary"),
    [
        # A newer push replaced the commit, or the pull request is closed.
        ("", "", RACED, "abc1234 is not the head of an open pull request"),
        # Another run of the same commit, such as one of an edited title, reports.
        ("136", "7", RACED, "A newer run of CodeQL for abc1234 reports"),
        # A person cancelled it.
        ("136", "", "The operation was canceled.", "it stays cancelled"),
        # A late run for an older commit cancelled the run for the head.
        ("136", "", RACED, "the head of #136; it runs again"),
    ],
)
def test_the_bot_for_cancelled_checks_starts_only_a_run_that_lost_a_race(
    tmp_path: Path, pull: str, newer: str, message: str, summary: str
) -> None:
    calls, written = run_the_bot_for_cancelled_checks(tmp_path, pull, newer, message)

    assert summary in written
    assert ("run rerun 5" in calls) == summary.endswith("it runs again")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("head", "newer", "message", "summary"),
    [
        # A newer push cancelled the run of the commit before, as it should.
        ("fed4321cba", "", RACED, "abc1234 is no longer the head of main"),
        # A run by hand of the same commit tells the state of main.
        ("abc1234def", "7", RACED, "A newer run of CodeQL for abc1234 reports"),
        # A person cancelled it.
        ("abc1234def", "", "The operation was canceled.", "it stays cancelled"),
        # A late run for the commit before cancelled the run for the head of main,
        # whose coverage, alerts of code scanning and fixes would be missing.
        ("abc1234def", "", RACED, "the head of main; it runs again"),
    ],
)
def test_the_bot_for_cancelled_checks_starts_the_run_of_the_head_of_main_again(
    tmp_path: Path, head: str, newer: str, message: str, summary: str
) -> None:
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path, "", newer, message, head=head
    )

    assert summary in written
    assert ("run rerun 5" in calls) == summary.endswith("it runs again")
    # The head of main comes from its branch, not from a pull request.
    assert not any("/pulls" in call for call in calls)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("head", [None, "abc1234def"])
def test_the_bot_for_cancelled_checks_tries_a_job_that_ran_out_of_time_once_more(
    tmp_path: Path, head: str | None
) -> None:
    # A job can hang behind Harden-Runner until its time limit, even after its last
    # step, and a required check such as the title of a pull request stays cancelled.
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path, "136", "", OUT_OF_TIME, head=head
    )

    place = "#136" if head is None else "main"
    assert f"A job of CodeQL for the head of {place} ran out of time" in written
    assert "run rerun 5 --failed" in calls
    assert "run rerun 5" not in calls


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("attempt", "tests"),
    [
        # Once, not again and again.
        (2, "false"),
        # The flaky-test bot runs the jobs of the tests again.
        (1, "true"),
    ],
)
def test_the_bot_for_cancelled_checks_leaves_other_jobs_that_ran_out_of_time(
    tmp_path: Path, attempt: int, tests: str
) -> None:
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path, "136", "", OUT_OF_TIME, attempt=attempt, tests=tests
    )

    assert "it stays cancelled" in written
    assert not any(call.startswith("run rerun") for call in calls)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("held", "again"),
    [
        # A person approved the run, so its second attempt is its first try.
        ("action_required", True),
        # GitHub held no run of this fork: the second attempt is its one more try.
        ("cancelled", False),
    ],
)
def test_the_bot_for_cancelled_checks_tries_a_run_of_a_fork_once_more(
    tmp_path: Path, held: str, again: bool
) -> None:
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path, "136", "", OUT_OF_TIME, attempt=2, state="completed 2", held=held
    )

    assert ("run rerun 5 --failed" in calls) == again
    assert ("for the head of #136 ran out of time" in written) == again


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("state", ["in_progress 2", "completed 2"])
def test_the_bot_for_cancelled_checks_leaves_a_run_that_ran_again_already(
    tmp_path: Path, state: str
) -> None:
    # The bot-health bot was first, and its second try still runs or has ended: a third
    # attempt would break the promise of one more try.
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path, "136", "", OUT_OF_TIME, state=state
    )

    assert "ran again already" in written
    assert not any(call.startswith("run rerun") for call in calls)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_bot_for_cancelled_checks_tolerates_losing_the_race_to_another_bot(
    tmp_path: Path,
) -> None:
    calls, written = run_the_bot_for_cancelled_checks(
        tmp_path,
        "136",
        "",
        OUT_OF_TIME,
        rerun=exact(
            "run rerun 5 --failed",
            code=1,
            err="run 5 cannot be rerun; it is already running\n",
        ),
    )

    assert "run rerun 5 --failed" in calls
    assert "runs again already" in written


def test_the_bot_for_cancelled_checks_knows_the_workflows_of_the_flaky_test_bot() -> (
    None
):
    text = workflows(ROOT)["after-checks.yml"]
    left = re.search(
        r"!contains\(fromJSON\('([^']+)'\)", condition_of(job_in(text, "rerun"))
    )
    assert left
    step = step_named(job_in(text, "cancelled"), CANCELLED_STEP)
    assert step["env"]["TESTS"] == (
        f"${{{{ !contains(fromJSON('{left[1]}'), github.event.workflow_run.name) }}}}"
    )


def cancelled_on_main(tmp_path: Path, *answers: Answer) -> workflow_steps.StepResult:
    """The bot for cancelled checks after a run of CodeQL for main was cancelled."""
    return workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "cancelled",
        CANCELLED_STEP,
        answers=answers,
        env={
            "RUN": "5",
            "ATTEMPT": "1",
            "TESTS": "false",
            "WORKFLOW": "3",
            "NAME": "CodeQL",
            "SHA": "abc1234def",
            "EVENT": "push",
            "BRANCH": "main",
            "HEAD_REPO": "o/r",
        },
        stubs={"sleep": workflow_steps.recording("sleep")},
    )


HEAD_OF_MAIN = r"api repos/o/r/git/ref/heads/main --jq \.object\.sha"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_bot_for_cancelled_checks_fails_when_github_refuses_the_head_of_main(
    tmp_path: Path,
) -> None:
    # A head that GitHub didn't tell is no head that a newer push replaced: the step
    # fails with the error of gh instead of saying that the run stays cancelled.
    done = cancelled_on_main(
        tmp_path, Answer(HEAD_OF_MAIN, err="HTTP 403: Resource not accessible", code=1)
    )

    assert done.returncode != 0
    assert "stays cancelled" not in done.summary
    assert not any(call.startswith("run rerun") for call in done.commands)
    assert done.stubbed == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_bot_for_cancelled_checks_ends_with_a_notice_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # As in GitHub's outage of 9 November 2026: the bot runs nothing again while GitHub
    # fails, and its run mails no one (#786).
    done = cancelled_on_main(
        tmp_path, Answer(HEAD_OF_MAIN, err="HTTP 502: Bad Gateway", code=1)
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(HEAD_OF_MAIN)) == 4
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 502: Bad Gateway)"
    )
    assert "stays cancelled" not in done.summary
    assert not any(call.startswith("run rerun") for call in done.commands)


# The bots of the blueprint alone, which a project's bot-health bot leaves out. Next
# runner, which keeps an issue of its own, starts the bot itself (decision 0176).
BLUEPRINT_BOTS = {
    "Dashboard",
    "Docs pictures",
    "Issue assistant sync",
    "Renovate",
    "Rollout",
    "Weekly report",
}


def names_of_workflows(root: Path) -> dict[str, str]:
    """The workflows of a repository by their names."""
    named = {}
    for text in workflows(root).values():
        name = re.search(r"^name: (.+)$", text, re.MULTILINE)
        assert name
        named[name[1]] = text
    return named


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_health_bot_watches_every_bot(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    watched = watched_by_bot_health(root)

    # Each is the name of a workflow of the blueprint: a typo would watch nothing.
    assert watched <= set(names_of_workflows(ROOT))
    if project == "blueprint":
        assert watched >= BLUEPRINT_BOTS
    else:
        assert not watched & BLUEPRINT_BOTS
    # Every workflow on a schedule that pull requests don't run, whose every run is
    # one of the default branch.
    named = names_of_workflows(root)
    for name, text in named.items():
        events = set(triggers(text))
        if "schedule" in events and not events & {
            "pull_request",
            "pull_request_target",
        }:
            assert name in watched | {"Bot health"} | LAST_JOB, name
    # Not the bots of events and the workflows that keep an issue of their own, such
    # as Diagrams, whose last job starts the bot when a job of theirs failed at the
    # first attempt (decisions 0141 and 0176). Nor the issue assistant, which runs
    # hundreds of times a week: a stopped run of it gets its second try from a start
    # by hand with the run, or from the nightly look.
    assert not watched & (LAST_JOB | ISSUE_BOTS)
    # Not the checks of pull requests, each of whose runs would start a run of the
    # bot that skips: the daily look covers their runs on the default branch, and
    # the bot after the checks runs them again when Harden-Runner stopped them.
    assert not watched & OTHER_CHECKS
    assert "Bot health" not in watched


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_health_bot_tells_a_step_of_a_job_from_those_around_it(
    projects: dict[str, Path], project: str
) -> None:
    # The bot runs a job of a workflow of one try again when its time ran out outside
    # its own steps, which it tells by their names: Set up job, Complete job, and the
    # pre and post steps of an action of another repository. No step of such a
    # workflow, in the blueprint or in a project made from it, takes such a name, so a
    # time-out in one of them stays reported (decision 1118); the jobs of Findings come
    # from the issue assistant's reusable workflow.
    root = ROOT if project == "blueprint" else projects[project]
    named = names_of_workflows(root)
    assert AFTER_THE_STEPS <= ONE_TRY
    for name in ONE_TRY & named.keys():
        assert name in watched_by_bot_health(root), name
        for job in (parse(named[name]).get("jobs") or {}).values():
            for step in job.get("steps") or []:
                assert not around(str(step.get("name") or "")), (name, step)
    health = (root / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    assert "in the set-up of the job, before a step of its own ran" in health
    assert "from its third time in 7 days" in health
    if project != "blueprint":
        bot = (root / ".github/blueprint/bot_health.py").read_text(encoding="utf-8")
        assert bot == (ROOT / "blueprint/bot_health.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_health_bot_counts_no_run_after_the_checks_of_a_pull_request(
    projects: dict[str, Path], project: str
) -> None:
    # GitHub gives a run that the end of a check of a pull request starts the default
    # branch and its latest commit. A watched workflow that such an end starts, as
    # CodeQL starts Findings, skips those runs in each of its jobs, so that they end
    # skipped; the daily look counts only the other runs of such a workflow.
    root = ROOT if project == "blueprint" else projects[project]
    named = names_of_workflows(root)
    after_checks = after_pull_requests(named.items())
    assert {"After the checks", "Findings"} <= after_checks
    # The branch bot no longer starts on such an end: the bots after the checks start
    # it when a check of a pull request failed for good, which is a run of the bot on
    # the default branch like any other, and one that fails is a failure of the bot
    # (decision 0151).
    assert "Update branches" not in after_checks
    for name in watched_by_bot_health(root) & after_checks:
        text = named[name]
        for job, body in parse(text)["jobs"].items():
            # A job that calls a reusable workflow of the issue assistant, as that of
            # Findings, runs the job of the release, which has the condition: the
            # check of the issue assistant keeps the workflow equal to the template
            # of the release, and the tests of the assistant its condition.
            if str(body.get("uses", "")).startswith(ASSISTANT_REUSABLE_OF):
                assert "steps" not in body, (name, job)
                continue
            condition = condition_of(body)
            assert (
                "github.event.workflow_run.head_branch == "
                "github.event.repository.default_branch" in condition
            ), (name, job)


def test_the_bot_health_bot_acts_on_runs_of_the_default_branch_only() -> None:
    text = (ROOT / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    assert set(triggers(text)) == {"workflow_run", "schedule", "workflow_dispatch"}
    # GitHub makes no run for the end of a run of a pull request, nor of a fork's
    # branch of another name: the runs of main, and of the tag of a release published
    # by hand, which is vX.Y.Z (decision 0176).
    on = parse(text)["on"]
    assert on["workflow_run"]["branches"] == ["main", "v*"]
    assert on["workflow_run"]["types"] == ["completed"]
    assert on["workflow_dispatch"]["inputs"]["run"]["default"] == ""
    assert on["workflow_dispatch"]["inputs"]["run"]["type"] == "string"
    run = job_in(text, "run")
    condition = condition_of(run)
    for part in (
        "github.event_name == 'workflow_run'",
        "!github.event.repository.fork",
        "github.event.workflow_run.head_branch == github.event.repository.default_branch",
        # The one run of a tag that counts, whose failure GitHub mails to whoever
        # published the release.
        "(github.event.workflow_run.event == 'release' &&"
        " github.event.workflow_run.name == 'Release verification')",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        '!contains(fromJSON(\'["pull_request", "pull_request_target"]\'), '
        "github.event.workflow_run.event)",
    ):
        assert part in condition, part
    ends = re.search(
        r"contains\(fromJSON\('(\[[^\]]+\])'\), github\.event\.workflow_run\.conclusion\)",
        condition,
    )
    assert ends
    assert set(json.loads(ends[1])) == FAILED | {"success", "cancelled"}
    # It leaves the bots of events and the workflows that keep an issue of their own
    # to the job stopped, which takes exactly those, also of a pull request or of a
    # fork, at the end of a first attempt that failed.
    left = re.search(
        r"!contains\(fromJSON\('(\[[^\]]+\])'\), github\.event\.workflow_run\.name\)",
        condition,
    )
    assert left
    assert set(json.loads(left[1])) == EVENT_BOTS | OWN_ISSUE | ISSUE_BOTS
    # None of them runs on pull_request: such a run is a fork's workflow of that name,
    # which `bot-health stopped` leaves alone.
    named = names_of_workflows(ROOT)
    for name in EVENT_BOTS | OWN_ISSUE | ISSUE_BOTS:
        assert "pull_request" not in triggers(named[name]), name
    # The issue assistant runs for the events of an issue, whose runs alone get the
    # second try, and by hand, whose runs are its maintainer's own.
    for name in ISSUE_BOTS:
        assert set(triggers(named[name])) == ISSUE_EVENTS | {"workflow_dispatch"}
    # Their last job starts it by hand with the run, which the job stopped takes.
    stopped = job_in(text, "stopped")
    taken = condition_of(stopped)
    assert taken == (
        "github.event_name == 'workflow_dispatch' && "
        "inputs.run != '' && "
        "!github.event.repository.fork"
    )
    # It runs failed jobs again and reads their annotations, and writes nothing else.
    assert stopped["permissions"] == {
        "actions": "write",
        "checks": "read",
        "contents": "read",
    }
    assert stopped["concurrency"]["group"] == (
        "${{ github.workflow }}-stopped-${{ inputs.run }}"
    )
    # It waits up to four minutes for the end of the run.
    assert stopped["timeout-minutes"] == 10
    [checkout] = steps_using(stopped, "actions/checkout")
    assert checkout["with"]["persist-credentials"] is False
    assert "ref" not in checkout["with"]
    [command] = [step for step in stopped["steps"] if "bot-health" in str(step)]
    assert 'bot-health stopped "$RUN"' in command["run"]
    assert command["env"]["RUN"] == "${{ inputs.run }}"
    # The step that stops a job says so in the words that the bot looks for.
    assert STOPPED in step_in(stopped, MAKE_SURE)["run"]
    # The nightly look, also when someone starts the bot by hand, but not for a start
    # that names a run.
    assert condition_of(job_in(text, "sweep")) == (
        "github.event_name != 'workflow_run' && !inputs.run && !inputs.ended && "
        "!github.event.repository.fork"
    )
    # A run that the token of a job started, of whose end GitHub makes no event, names
    # itself once it failed (decision 1485), and gets what every other run gets.
    assert condition.endswith(
        " || (github.event_name == 'workflow_dispatch' && inputs.ended != '' && "
        "!github.event.repository.fork)"
    )
    assert on["workflow_dispatch"]["inputs"]["ended"]["default"] == ""
    assert run["timeout-minutes"] == 10
    # One run at a time per workflow, set on the job: a run that skips, for a pull
    # request, never replaces the waiting one for the default branch.
    assert "concurrency" not in parse(text)
    assert run["concurrency"]["group"] == (
        "${{ github.workflow }}-"
        "${{ github.event.workflow_run.workflow_id || inputs.ended }}"
    )
    for name in ("run", "sweep"):
        job = job_in(text, name)
        # The default branch, without the token in the checkout.
        [checkout] = steps_using(job, "actions/checkout")
        assert checkout["with"]["persist-credentials"] is False, name
        assert "ref" not in checkout["with"], name
        assert "bot-health" in values_of(job), name
        assert job["permissions"]["issues"] == "write", name
    dangerous = accepted_dangerous_triggers()
    assert "bot-health.yml" in dangerous


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
@pytest.mark.parametrize(
    ("end", "looks"),
    [
        # Hundreds of runs a day, of which hardly one has an issue to close.
        ({"event": "push", "conclusion": "success"}, False),
        ({"event": "workflow_run", "conclusion": "success"}, False),
        (
            {
                "event": "workflow_dispatch",
                "conclusion": "success",
                "triggering_actor.login": "demo-release[bot]",
            },
            False,
        ),
        # A run that a newer one replaced; that of the schedule looks for both, as a job
        # that ran out of its time ends the same way.
        (
            {"name": "Findings", "event": "workflow_run", "conclusion": "cancelled"},
            False,
        ),
        (
            {"name": "Update branches", "event": "push", "conclusion": "cancelled"},
            False,
        ),
        ({"name": "Findings", "event": "schedule", "conclusion": "cancelled"}, True),
        (
            {"name": "Update branches", "event": "schedule", "conclusion": "cancelled"},
            True,
        ),
        ({"name": "Findings", "event": "workflow_run", "conclusion": "failure"}, True),
        # Every failure, and a job that may have run out of its time.
        ({"event": "push", "conclusion": "failure"}, True),
        ({"event": "workflow_run", "conclusion": "timed_out"}, True),
        ({"event": "workflow_run", "conclusion": "cancelled"}, True),
        ({"event": "push", "conclusion": "startup_failure"}, True),
        # A second attempt that healed the run, and what comes a few times a day.
        ({"event": "push", "conclusion": "success", "run_attempt": 2}, True),
        ({"event": "schedule", "conclusion": "success"}, True),
        ({"event": "workflow_dispatch", "conclusion": "success"}, True),
        (
            {
                "name": "Release verification",
                "event": "release",
                "conclusion": "success",
                "head_branch": "v1.2.3",
            },
            True,
        ),
        # As before: neither a run that did nothing nor one of a pull request.
        ({"event": "schedule", "conclusion": "skipped"}, False),
        ({"event": "pull_request", "conclusion": "failure"}, False),
    ],
)
def test_a_pass_after_a_push_or_another_workflow_takes_no_runner_of_bot_health(
    projects: dict[str, Path], project: str, end: dict[str, Any], looks: bool
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    condition = condition_of(workflow_steps.job("bot-health.yml", "run", root))
    event = "github.event_name == 'workflow_run'"
    assert condition.startswith(f"({event} && ")
    by_hand = "github.event_name == 'workflow_dispatch'"
    runs = job_expression(condition.replace(event, "True").replace(by_hand, "False"))

    assert runs(run_of_a_check(name="Release", head_branch="main") | end) is looks


# The watched workflows that the token of a job starts after a release: GitHub makes no
# event for the end of such a run, so a job of their own tells of a failure.
STARTED_BY_A_JOB = ("verify-release.yml", "rollout.yml", "publish-store.yml")


@pytest.mark.parametrize("name", STARTED_BY_A_JOB)
def test_a_run_that_a_job_started_tells_the_bot_health_bot_of_a_failure(
    name: str,
) -> None:
    parsed = workflow_steps.workflow(name)
    tell = job_in(parsed, "tell")
    # After every other job, whatever became of it: a job that ran out of its time ends
    # as cancelled. Not after a run of a person or of the schedule, whose end GitHub tells.
    assert set(tell["needs"]) == set(parsed["jobs"]) - {"tell"}
    assert condition_of(tell) == (
        "always() && github.event.sender.login == 'github-actions[bot]' && "
        "(contains(needs.*.result, 'failure') || "
        "contains(needs.*.result, 'cancelled'))"
    )
    assert tell["permissions"] == {"actions": "write"}
    assert "environment" not in tell
    start = step_in(tell, "Start the bot-health bot")
    assert 'gh workflow run bot-health.yml --field ended="$RUN"' in start["run"]
    assert start["env"]["RUN"] == "${{ github.run_id }}"
    # The bot watches the workflow, by the name that GitHub gives its runs: one with a
    # title of their own would have that title as their name.
    watched = workflow_steps.workflow("bot-health.yml")["on"]["workflow_run"]
    assert parsed["name"] in watched["workflows"]
    assert "run-name" not in parsed


def test_only_the_bot_health_bot_waits_for_the_end_of_what_a_job_started() -> None:
    # Such a workflow would never start: neither the Rollout nor the delivery to the
    # Chrome Web Store did after 1.36.0 and 1.37.0.
    started = {workflow_steps.workflow(name)["name"] for name in STARTED_BY_A_JOB}
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        on = parse(path.read_text(encoding="utf-8"))["on"]
        after = (on.get("workflow_run") or {}) if isinstance(on, dict) else {}
        if path.name != "bot-health.yml":
            assert not started & set(after.get("workflows") or []), path.name


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bot_asks_every_few_hours_whether_what_follows_a_release_ran(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("bot-health.yml", "run", root)
    asks = step_in(job, "Look whether what follows the last release ran")
    assert "bot-health after-release" in asks["run"]
    assert condition_of(asks) == (
        "github.event.workflow_run.event == 'schedule' && "
        'contains(fromJSON(\'["Update branches", "Issue assistant sync"]\'), '
        "github.event.workflow_run.name)"
    )
    # The end of the first one starts this job in every repository, every six hours.
    named = names_of_workflows(root)
    assert (
        "Update branches"
        in parse(named["Bot health"])["on"]["workflow_run"]["workflows"]
    )
    [entry] = parse(named["Update branches"])["on"]["schedule"]
    assert re.fullmatch(r"\d+ \S*\*/6 \* \* \*", entry["cron"]), entry
    assert (
        root / f"{'' if root == ROOT else '.github/'}blueprint/after_release.py"
    ).is_file()


def test_a_workflow_whose_passes_the_nightly_look_leaves_out_has_a_schedule(
    projects: dict[str, Path],
) -> None:
    # The nightly look doesn't count the runs of such a workflow that another one
    # started, and their passes start no job of the bot, so the run of its schedule
    # alone closes its issue.
    # Nor does a cancelled run of these two start one, which a newer one replaced: a
    # job of it that ran out of its time ends so in the run of the schedule too.
    for root in (ROOT, *projects.values()):
        named = names_of_workflows(root)
        watched = parse(named["Bot health"])["on"]["workflow_run"]["workflows"]
        found = after_pull_requests(named.items()) & set(watched)
        assert "Findings" in found, root.name
        assert '["Findings", "Update branches"]' in named["Bot health"], root.name
        for name in found | {"Update branches"}:
            assert "schedule" in triggers(named[name]), (root.name, name)


LAST_JOB_ID = "bot-health"


# The last job of the variant of the issue assistant's caller, as its template names
# it.
FAILURE_JOB_ID = "failure"


# The guard script of the step MAKE_SURE before Harden-Runner v2.24.0, which the
# caller of the issue assistant may still run until the template of the issue
# assistant takes the new one (decision 1279). Whoever changes the guard script
# again moves the reference's old run here.
GUARD_BEFORE = """# The agent writes Initialized into its status once its firewall stands, and
# runs as the service agent until the end of the job; one that is there may
# still be starting. One that took its changes back says so in its log, and
# no status will come.
log=/home/agent/agent.log
for _ in {1..30}; do
  [[ -e /home/agent/agent.status || ! -e /home/agent/agent ]] && break
  grep -qs 'Reverted changes' "$log" && break
  sleep 1
done
status="$(cat /home/agent/agent.status 2>/dev/null || true)"
# Before its firewall stands, the agent looks up each host that it allows, and
# takes itself away again when a single lookup fails; its log names the host.
lookup="$(grep -s -m 1 'Error resolving allowed domain' "$log" || true)"
if [[ ! -d /home/agent/ ]]; then
  # Harden-Runner returns before it makes the folder of the agent when
  # StepSecurity says that it is unavailable, or the repository skips it.
  why="didn't install its agent, as StepSecurity said that it is unavailable or the repository skips it (the log of its step says which),"
elif [[ ! -e /home/agent/agent ]]; then
  why="couldn't download its agent, mostly in an outage of GitHub (https://www.githubstatus.com),"
elif [[ -n "$lookup" ]]; then
  # The host follows "resolve domain" when the resolver answered with an
  # error, and "name=" when no resolver could be reached.
  what="a host that it allows"
  pattern='resolve domain ([^ ,]+)|name=([^&" ]+)'
  if [[ "$lookup" =~ $pattern ]]; then
    host="${BASH_REMATCH[1]:-${BASH_REMATCH[2]}}"
    what="${host%.}, a host that it allows,"
  fi
  why="has an agent that took itself away again because a single lookup of $what failed, which is no outage,"
elif [[ "$status" != Initialized ]]; then
  why="has an agent that didn't start,"
elif ! systemctl is-active --quiet agent; then
  why="has an agent that stopped,"
else
  echo "Harden-Runner blocks every host that the job doesn't name."
  exit 0
fi
echo "The status of the agent: ${status:-none}"
[[ -z "$lookup" ]] || echo "The log of the agent: $lookup"
echo "::error title=Harden-Runner doesn't block::Harden-Runner $why so this job would reach every host, and it stops here instead. That is no problem of the change: run the job again."
exit 1
"""


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_bots_that_bot_health_runs_again_start_it_after_a_failure(
    projects: dict[str, Path], project: str
) -> None:
    # The bots of events and the workflows with an issue of their own start the
    # bot-health bot themselves, and only when a job of their first attempt failed,
    # so that their end starts no run of it (decision 0176).
    root = ROOT if project == "blueprint" else projects[project]
    named = names_of_workflows(root)
    watched = watched_by_bot_health(root)
    bot = parse(named["Bot health"])
    assert "run" in bot["on"]["workflow_dispatch"]["inputs"]
    reference = job_in(names_of_workflows(ROOT)["Welcome"], LAST_JOB_ID)
    with_the_job = set()
    for name, text in named.items():
        jobs = parse(text)["jobs"]
        if name not in LAST_JOB:
            assert LAST_JOB_ID not in jobs, name
            continue
        with_the_job.add(name)
        assert name not in watched, name
        last = jobs[LAST_JOB_ID]
        # After every other job of the run, at its first attempt only: the job rerun
        # of a second attempt runs it again, and it starts nothing then.
        needs = last["needs"]
        assert sorted([needs] if isinstance(needs, str) else needs) == sorted(
            set(jobs) - {LAST_JOB_ID}
        ), name
        assert condition_of(last) == (
            "failure() && github.run_attempt == 1 && !github.event.repository.fork"
        ), name
        # It may start a workflow, nothing else, reaches GitHub's API alone, and
        # checks out nothing.
        assert last["permissions"] == {"actions": "write"}, name
        assert not steps_using(last, "actions/checkout"), name
        [harden] = steps_using(last, "step-security/harden-runner")
        assert harden["with"]["egress-policy"] == "block", name
        assert harden["with"]["allowed-endpoints"].split() == ["api.github.com:443"]
        assert STOPPED in step_in(last, MAKE_SURE)["run"], name
        # The same job in every one of them, in the blueprint and in every kind.
        assert {key: value for key, value in last.items() if key != "needs"} == {
            key: value for key, value in reference.items() if key != "needs"
        }, name
    # Every one of them that the repository has, Welcome and Commands everywhere.
    assert with_the_job == set(named) & LAST_JOB
    assert {"Area labels", "Commands", "Dependabot maintenance", "Welcome"} <= (
        with_the_job
    )
    if project == "blueprint":
        assert with_the_job == LAST_JOB
    start = step_in(reference, "Start the bot-health bot")
    assert 'gh workflow run bot-health.yml --field run="$RUN"' in start["run"]
    assert start["env"]["RUN"] == "${{ github.run_id }}"
    assert start["env"]["GH_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    # The issue assistant's caller comes from its template, whose check keeps it
    # exact: the key [failures] workflow of its config.toml chooses the variant whose
    # last job, failure, starts the bot the same way (decision 0176). Not for a run by
    # hand, which is its maintainer's own, and whose second try would check the role
    # of whoever ran it again.
    config = tomllib.loads(
        (root / ".github/issue-assistant/config.toml").read_text(encoding="utf-8")
    )
    assert config["failures"] == {"workflow": "bot-health.yml"}
    assert parse((root / ".github/workflows/bot-health.yml").read_text("utf-8")) == bot
    for name in ISSUE_BOTS:
        assert name not in watched, name
        jobs = parse(named[name])["jobs"]
        last = jobs[FAILURE_JOB_ID]
        assert sorted(last["needs"]) == sorted(set(jobs) - {FAILURE_JOB_ID}), name
        assert condition_of(last) == (
            "failure() && github.run_attempt == 1 && !github.event.repository.fork"
            " && github.event_name != 'workflow_dispatch'"
        ), name
        for key in ("permissions", "runs-on", "timeout-minutes"):
            assert last[key] == reference[key], (name, key)
        assert not steps_using(last, "actions/checkout"), name
        [harden] = steps_using(last, "step-security/harden-runner")
        assert harden["with"]["egress-policy"] == "block", name
        assert harden["with"]["allowed-endpoints"].split() == ["api.github.com:443"]
        # The caller comes from the template of the issue assistant at the release
        # that it pins, whose check keeps it exact. That template takes a new guard
        # script only after a release of the blueprint has reached the issue
        # assistant and it has released in turn, so the caller may run the script
        # before the last change, and nothing else (decision 1279).
        guard, expected = step_in(last, MAKE_SURE), step_in(reference, MAKE_SURE)
        assert {key: value for key, value in guard.items() if key != "run"} == {
            key: value for key, value in expected.items() if key != "run"
        }, name
        assert guard["run"] in {expected["run"], GUARD_BEFORE}, name
        assert last["env"] == {"WORKFLOW": "bot-health.yml"}, name
        started = step_in(last, "Start the workflow for failed runs")
        assert 'gh workflow run "$WORKFLOW" --field run="$RUN"' in started["run"]
        assert started["env"]["RUN"] == "${{ github.run_id }}", name
        # The token of the job, which may start a workflow and nothing else.
        assert started["env"]["GH_TOKEN"] == "${{ github.token }}", name


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_repository_has_the_labels_of_the_bot_health_bot(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    text = (root / ".github/labels.toml").read_text(encoding="utf-8")
    labels = {label["name"]: label for label in tomllib.loads(text)["label"]}

    assert {TYPE, RENOVATE_LABEL} <= set(labels)
    # The bot creates its labels where a repository's own labels.toml lacks them:
    # bot-failure, and manual-step for the upload of the social preview.
    assert set(LABELS) == {LABEL, STEP}
    for name, (color, description) in LABELS.items():
        assert labels[name]["color"] == color, name
        assert labels[name]["description"] == description, name
        assert labels[name]["group"] == "release", name
        # GitHub takes a description of 100 characters at most.
        assert len(description) <= 100, name


def test_renovate_reports_its_problems_in_one_issue() -> None:
    text = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    job = job_in(text, "renovate")
    variables = step_in(job, "Run Renovate")["env"]
    log = variables["RENOVATE_LOG_FILE"]
    # Renovate reads the path in lower case, and the action shares /tmp with it.
    assert log.startswith("/tmp/")
    assert log == log.lower()
    assert variables["RENOVATE_LOG_FILE_LEVEL"] == "warn"
    # Each run keeps its log, also a run that failed, under a name of its own.
    kept = "Keep the log of Renovate's problems for the issue"
    assert names_of(job)[-1] == kept
    assert condition_of(step_in(job, kept)) == "${{ !cancelled() }}"
    artifact = step_in(job, kept)["with"]
    assert artifact["path"] == log
    assert artifact["name"] == "renovate-problems-${{ matrix.repo }}"
    assert artifact["if-no-files-found"] == "ignore"
    assert artifact["retention-days"] == 1
    # One job takes them all into the one issue, after every run, also one that failed,
    # without the private key of the release app: only the job of the issue may write it.
    report = job_in(text, "problems")
    assert report["needs"] == "renovate"
    assert report["if"] == "${{ !cancelled() && needs.renovate.result != 'skipped' }}"
    assert "environment" not in report
    assert report["permissions"] == {"contents": "read", "issues": "write"}
    assert "issues" not in job["permissions"]
    fetched = step_in(report, "Fetch the log of each repository")["with"]
    assert fnmatch.fnmatch(artifact["name"].split("$")[0] + "app", fetched["pattern"])
    assert fetched["path"] == "${{ runner.temp }}/problems"
    step = "Keep the issue of Renovate's problems current"
    assert names_of(report).index(step) > names_of(report).index(
        "Fetch the log of each repository"
    )
    logs = (
        '"$RUNNER_TEMP"/problems/problems.json "$RUNNER_TEMP"/problems/*/problems.json'
    )
    script = script_of(report, step)
    assert logs in script
    assert '--result "$RESULT" --run "$RUN_URL"' in script
    assert step_in(report, step)["env"]["RESULT"] == "${{ needs.renovate.result }}"
    # Not when Harden-Runner couldn't block, which stopped the job (decision 0134).
    assert (
        condition_of(step_in(report, step))
        == "${{ !cancelled() && steps.blocks.outcome != 'failure' }}"
    )


@WITH_JQ
def test_renovate_leaves_out_what_it_never_looked_at(tmp_path: Path) -> None:
    def repository(name: str, **flags: bool) -> dict[str, Any]:
        return {
            "name": name,
            "private": flags.get("private", False),
            "archived": flags.get("archived", False),
            "disabled": flags.get("disabled", False),
            "fork": flags.get("fork", False),
        }

    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "repositories",
        RENOVATE_LIST,
        answers=[
            workflow_steps.Answer(
                RENOVATE_LISTING,
                json={
                    "repositories": [
                        repository("app"),
                        repository("secret", private=True),
                        repository("old", archived=True),
                        repository("blocked", disabled=True),
                        repository("theirs", fork=True),
                    ]
                },
            ),
            exact("api repos/octo-org/app/contents/.github/renovate.json5 --silent"),
        ],
        env={"GITHUB_REPOSITORY_OWNER": "octo-org"},
    )

    assert done.returncode == 0
    assert done.outputs == {"repositories": '["app","secret"]'}
