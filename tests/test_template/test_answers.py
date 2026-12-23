"""Tests of the template: answers."""

from __future__ import annotations

import ast
import difflib
import hashlib
import json
import keyword
import re
import shutil
import tomllib
import warnings
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from xml.etree import ElementTree

import pytest
import workflow_steps
import yaml
from copier import run_copy
from jinja2 import ChoiceLoader, FileSystemLoader
from jinja2.exceptions import FilterArgumentError
from jinja2.sandbox import SandboxedEnvironment
from shared import (
    blueprint_environment,
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    condition_of,
    exact,
    job_in,
    step_in,
)

import reference
from blueprint.app import App, answered_app
from blueprint.checklist import (
    CHROME_WEB_STORE_ITEM,
    CHROME_WEB_STORE_SIGN_IN,
)
from blueprint.coach import Catalog
from blueprint.fixes import signed_off
from blueprint.github import Api
from blueprint.migrate import (
    ISSUE_ASSISTANT,
    ISSUE_ASSISTANT_PROJECT,
    ISSUE_ASSISTANT_PROJECT_TEXT,
    LINK_HOSTS,
    MIGRATIONS,
    NEXT,
    migrate,
)
from blueprint.settings import (
    Settings,
    allows,
)
from test_template.rendering import (
    ANSWERS,
    HOSTILE_NAME,
    KINDS,
    NODE,
    OCTO_APP,
    OTHER_CHECKS,
    OWNER,
    RENOVATE_LIST,
    RENOVATE_LISTING,
    ROOT,
    SCANNER_WORKFLOWS,
    TOOL,
    Template,
    answered,
    explain_step,
    for_the_job,
    in_slot,
    left_alone_by_the_flaky_test_bot,
    moved,
    names_of,
    project_slot,
    render,
    renovate_rules,
    section_of,
    slot_of,
    text_files,
    watched_after_the_checks,
)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_commits_as_the_bot_user_of_its_release_app(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "renovate",
        "Name the bot user of the release app",
        answers=[
            exact(
                "api users/dennis-otto-release-automation%5Bbot%5D --jq .id",
                "321826887\n",
            )
        ],
        env={"SLUG": "dennis-otto-release-automation"},
    )

    assert done.returncode == 0
    # The bot user and the author that the bot of the blueprint has always had.
    assert done.outputs == {
        "username": "dennis-otto-release-automation[bot]",
        "git-author": "dennis-otto-release-automation[bot] <321826887+"
        "dennis-otto-release-automation[bot]@users.noreply.github.com>",
    }
    found = workflow_steps.step(
        "renovate.yml", "renovate", "Name the bot user of the release app"
    )
    assert found["env"]["SLUG"] == "${{ steps.app.outputs.app-slug }}"
    run = workflow_steps.step("renovate.yml", "renovate", "Run Renovate")
    assert run["env"]["RENOVATE_USERNAME"] == "${{ steps.bot.outputs.username }}"
    assert run["env"]["RENOVATE_GIT_AUTHOR"] == "${{ steps.bot.outputs.git-author }}"
    # The author that GitHub gives a commit of the fix bot: Renovate that runs as the
    # release app takes it for its own and goes on rebasing, with no rule for it.
    fix_bot = signed_off(
        cast(Api, SimpleNamespace(get=lambda _path: {"id": 321826887})),
        "dennis-otto-release-automation",
        "",
    ).rpartition("<")[2]
    assert done.outputs["git-author"].endswith(f"<{fix_bot}")
    # The settings of the bot name no owner, no app and no repository: the workflow
    # does, from the token, so that they serve every owner.
    bot = (ROOT / ".github/renovate-global.json5").read_text(encoding="utf-8")
    for key in ("autodiscover", "username", "gitAuthor", "repositories"):
        assert f"{key}:" not in bot, key
    assert not BLUEPRINT_OWNER.search(bot)


# Anything that names the blueprint owner as a person or an account, or the release app
# of the blueprint owner, but a reference to one of its repositories or to the website of
# the blueprint itself or of its issue assistant; any other page of the owner's own
# website is caught.
BLUEPRINT_OWNER = re.compile(
    r"(?i)dennis[ -]otto(?!/[\w.-]|\.github\.io/(?:issue-assistant|repo-blueprint)/)"
    r"|Iv23liP9PIEHOV74AiIA|\b4739928\b"
)


@pytest.mark.parametrize("kind", KINDS)
def test_a_foreign_owner_gets_no_wiring_of_the_blueprint_owner(
    tmp_path: Path, kind: str
) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type=kind,
        owner="octo-org",
    )

    found = [
        f"{path.relative_to(project).as_posix()}: {match[0]}"
        for path in text_files(project)
        for match in BLUEPRINT_OWNER.finditer(path.read_text(encoding="utf-8"))
    ]
    assert found == []
    # Their own name, in the license and the governance.
    answers = load_yaml((project / ".copier-answers.yml").read_text("utf-8"))
    assert answers["author"] == "octo-org"
    # No sponsor button: most owners have no page on GitHub Sponsors.
    assert answers["sponsor"] == ""
    assert not (project / ".github/FUNDING.yml").exists()
    assert "maintained by octo-org" in (project / "GOVERNANCE.md").read_text("utf-8")
    # Their apps may lack the permission of the Dependabot alerts: a refused token is a
    # notice there, and fails the check only in the repositories of the blueprint's
    # owner.
    lacks = workflow_steps.step(
        "release.yml", "dependabot", "Say what the app lacks", project
    )
    assert lacks["env"]["STRICT"] == "false"
    # No release app yet: no variable names one, no ruleset lets one create the release
    # tags, and the environment release waits for no private key of one.
    assert answers["release_app"] == ""
    assert "release_app_client_id" not in answers
    assert "release_app_id" not in answers
    settings = Settings.load(project / ".github/repository.toml")
    assert not {
        "RELEASE_APP",
        "RELEASE_AUTOMATION_CLIENT_ID",
        "RELEASE_AUTOMATION_APP_ID",
    } & set(settings.variables)
    assert "Release tag creation" not in {
        ruleset["name"] for ruleset in settings.rulesets
    }
    assert (
        "RELEASE_AUTOMATION_PRIVATE_KEY"
        not in (settings.environments["release"]["secrets"])
    )
    toml = (project / ".github/repository.toml").read_text(encoding="utf-8")
    assert "`python3 .github/blueprint.py app register` registers one" in toml
    assert answered_app(project) == App()
    # Renovate runs in the repository itself, and the issue assistant with its AI.
    assert answers["renovate_runner"] == "self"
    assert answers["issue_assistant_ai"] is True
    assert (project / ".github/workflows/renovate.yml").is_file()


def cut_out(text: str, *parts: tuple[str, str | None]) -> str:
    """The text without each part, from its start up to its end, which stays, or up to
    the end of the text without one."""
    for start, end in parts:
        head, tail = text.split(start, 1)
        text = head + (end + tail.split(end, 1)[1] if end else "")
    return text


RENOVATE_REACH = "Check that the token reaches this repository alone"


def test_each_run_of_renovate_has_a_token_for_its_repository_alone() -> None:
    # A package manager that runs code of a dependency while it writes a lock file
    # can't push to another repository of the owner (#445).
    text = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    job = job_in(text, "renovate")
    # One run for each repository of the list, two at a time, as the owner has about 20
    # jobs at once for all of its repositories, and every one of them.
    assert job["needs"] == "repositories"
    assert job["strategy"] == {
        "max-parallel": 2,
        "fail-fast": False,
        "matrix": {"repo": "${{ fromJSON(needs.repositories.outputs.repositories) }}"},
    }
    # Each writes with a token for its repository alone, and nothing else in the job.
    token = step_in(job, "Create a token of the release app")["with"]
    assert token["owner"] == "${{ github.repository_owner }}"
    assert token["repositories"] == "${{ matrix.repo }}"
    assert job["permissions"] == {"contents": "read"}
    variables = step_in(job, "Run Renovate")["env"]
    assert (
        variables["RENOVATE_REPOSITORIES"]
        == "${{ github.repository_owner }}/${{ matrix.repo }}"
    )
    assert not {"RENOVATE_AUTODISCOVER", "RENOVATE_AUTODISCOVER_FILTER"} & set(
        variables
    )
    # Renovate gets the token only after the look at what it reaches.
    names = names_of(job)
    token_step = "Create a token of the release app"
    assert (
        names.index(token_step)
        < names.index(RENOVATE_REACH)
        < names.index("Run Renovate")
    )
    reach = step_in(job, RENOVATE_REACH)
    assert reach["env"]["GH_TOKEN"] == "${{ steps.app.outputs.token }}"
    assert (
        reach["env"]["REPOSITORY"]
        == "${{ github.repository_owner }}/${{ matrix.repo }}"
    )
    # The token of the whole installation is gone from the job, and with it the
    # exception of zizmor: the one token that remains lists the repositories and reads.
    leg = text[text.index("\n  renovate:\n") : text.index("\n  problems:\n")]
    assert "zizmor: ignore" not in leg
    lister = job_in(text, "repositories")
    assert lister["permissions"] == {}
    token = step_in(
        lister, "Create a token of the release app that lists its repositories"
    )
    assert {
        key: value
        for key, value in token["with"].items()
        if key.startswith("permission-")
    } == {"permission-metadata": "read"}
    assert lister["outputs"]["repositories"] == (
        "${{ steps.repositories.outputs.repositories }}"
    )
    # Without a repository there is no run, and GitHub would refuse an empty matrix.
    assert job["if"] == "needs.repositories.outputs.repositories != ''"
    assert "github.repository ==" in lister["if"]
    assert "github.repository ==" not in job["if"]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_doesnt_start_with_a_token_that_reaches_more(tmp_path: Path) -> None:
    reaches = "api --paginate installation/repositories --jq .repositories[].full_name"
    env = {"REPOSITORY": "octo-org/app"}

    alone = workflow_steps.run_step(
        tmp_path / "alone",
        "renovate.yml",
        "renovate",
        RENOVATE_REACH,
        answers=[exact(reaches, "octo-org/app\n")],
        env=env,
    )
    assert alone.returncode == 0
    # The log shows what the token reaches.
    assert alone.stdout.splitlines()[-1] == "octo-org/app"

    more = workflow_steps.run_step(
        tmp_path / "more",
        "renovate.yml",
        "renovate",
        RENOVATE_REACH,
        answers=[exact(reaches, "octo-org/app\nocto-org/other\n")],
        env=env,
    )
    assert more.returncode == 1
    assert "octo-org/other" in more.stdout
    assert (
        "::error::The token of this run reaches more than octo-org/app" in more.stdout
    )

    another = workflow_steps.run_step(
        tmp_path / "another",
        "renovate.yml",
        "renovate",
        RENOVATE_REACH,
        answers=[exact(reaches, "octo-org/other\n")],
        env=env,
    )
    assert another.returncode == 1


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_runs_for_the_repositories_that_may_have_rules(tmp_path: Path) -> None:
    def rules(name: str, **answer: Any) -> workflow_steps.Answer:
        return exact(
            f"api repos/octo-org/{name}/contents/.github/renovate.json5 --silent",
            **answer,
        )

    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "repositories",
        RENOVATE_LIST,
        answers=[
            workflow_steps.Answer(
                RENOVATE_LISTING,
                "app false\nno-rules false\nsecret true\nflaky false\nempty false\n",
            ),
            rules("app"),
            rules("no-rules", code=1, err="gh: Not Found (HTTP 404)\n"),
            rules("flaky", code=1, err="gh: Server Error (HTTP 502)\n"),
            # GitHub answers so for a repository without a commit, which Renovate skips.
            rules("empty", code=1, err="gh: Git Repository is empty. (HTTP 409)\n"),
        ],
        env={"GITHUB_REPOSITORY_OWNER": "octo-org"},
    )

    assert done.returncode == 0
    # Only a clear 404 takes a repository off the list: Renovate itself skips one
    # without rules, as .github/renovate-global.json5 asks for them.
    assert done.outputs == {"repositories": '["app","secret","flaky","empty"]'}
    assert "- flaky\n" in done.summary
    # A token that reads metadata can't read the files of a private repository, so the
    # step doesn't ask, and a 404 would not tell anything.
    assert not done.called(r"api repos/octo-org/secret/")
    bot = (ROOT / ".github/renovate-global.json5").read_text(encoding="utf-8")
    assert 'requireConfig: "required"' in bot


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_has_no_run_without_a_repository(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "repositories",
        RENOVATE_LIST,
        answers=[
            workflow_steps.Answer(RENOVATE_LISTING, "no-rules false\n"),
            exact(
                "api repos/octo-org/no-rules/contents/.github/renovate.json5 --silent",
                code=1,
                err="gh: Not Found (HTTP 404)\n",
            ),
        ],
        env={"GITHUB_REPOSITORY_OWNER": "octo-org"},
    )

    assert done.returncode == 0
    # Without the output, the job renovate is skipped rather than refused for an empty
    # matrix.
    assert done.outputs == {}
    assert "no repository with rules for Renovate" in done.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_says_when_it_cant_list_its_repositories(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "repositories",
        RENOVATE_LIST,
        answers=[workflow_steps.Answer(RENOVATE_LISTING, code=1, err="gh: HTTP 502\n")],
        stubs={"sleep": workflow_steps.recording("sleep")},
        env={"GITHUB_REPOSITORY_OWNER": "octo-org"},
    )

    assert done.returncode == 1
    # GitHub fails for a moment now and then: it asks three times before it gives up.
    assert len(done.called(RENOVATE_LISTING)) == 3
    assert "::error::The repositories of the release app could not be listed." in (
        done.stdout
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_brings_the_log_of_every_repository_into_its_issue(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "problems",
        "Keep the issue of Renovate's problems current",
        stubs={"python3": workflow_steps.recording("python3")},
        files={
            "$RUNNER_TEMP/problems/renovate-problems-app/problems.json": "{}\n",
            "$RUNNER_TEMP/problems/renovate-problems-other/problems.json": "{}\n",
        },
        env={
            "GITHUB_REPOSITORY": "octo-org/hub",
            "RUN_URL": "https://run",
            "RESULT": "failure",
        },
    )

    assert done.returncode == 0
    call = done.stubbed[0]
    assert call.startswith(
        "python3 blueprint.py --repo octo-org/hub bot-health renovate "
    )
    assert "/problems/renovate-problems-app/problems.json " in call
    assert "/problems/renovate-problems-other/problems.json " in call
    assert call.endswith(" --result failure --run https://run")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_renovate_finds_the_log_of_a_single_repository(tmp_path: Path) -> None:
    # download-artifact puts the files of a single artifact straight into its path.
    done = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "problems",
        "Keep the issue of Renovate's problems current",
        stubs={"python3": workflow_steps.recording("python3")},
        files={"$RUNNER_TEMP/problems/problems.json": "{}\n"},
        env={
            "GITHUB_REPOSITORY": "octo-org/hub",
            "RUN_URL": "https://run",
            "RESULT": "success",
        },
    )

    assert done.returncode == 0
    assert "/problems/problems.json " in done.stubbed[0]


def test_a_foreign_owner_runs_renovate_in_their_own_repository(
    tmp_path: Path,
) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="generic",
        owner="octo-org",
    )

    workflow = (project / ".github/workflows/renovate.yml").read_text("utf-8")
    hub = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    # The workflow of the blueprint, for this repository alone: one job, without the
    # list of the repositories, the logs for a report of its own and that report, whose
    # last steps stay as its own, and with a token of the release app for this
    # repository. The rest is the same, the Renovate that it pins by digest too, and its
    # schedule in the slot of the project.
    slot = project_slot(project)
    kept = cut_out(
        in_slot(hub, slot),
        ("  repositories:\n", "  renovate:\n"),
        (
            "      # The job problems brings the log of each repository",
            "      # A warning, such as a lock file that Renovate can't read",
        ),
        ("      - name: Wait until Harden-Runner has removed Docker\n", None),
    )
    changed = [
        line
        for line in difflib.unified_diff(
            kept.splitlines(), workflow.splitlines(), lineterm="", n=0
        )
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    assert changed == [
        "-    needs: repositories",
        "-    if: needs.repositories.outputs.repositories != ''",
        "+    if: github.event_name != 'pull_request'",
        "-      group: renovate-${{ matrix.repo }}",
        "+      group: renovate",
        "-    strategy:",
        "-      # Two at a time, as the owner has about 20 jobs at once for all of its",
        "-      # repositories, and every repository, also after one that failed.",
        "-      max-parallel: 2",
        "-      fail-fast: false",
        "-      matrix:",
        "-        repo: ${{ fromJSON(needs.repositories.outputs.repositories) }}",
        "+      # The one issue with the warnings and errors of Renovate.",
        "+      issues: write",
        "-          # For this repository alone: a package manager that runs code of a"
        " dependency",
        "-          # while it writes a lock file can't push to another repository of"
        " the owner.",
        "-          owner: ${{ github.repository_owner }}",
        "-          repositories: ${{ matrix.repo }}",
        "-          REPOSITORY: ${{ github.repository_owner }}/${{ matrix.repo }}",
        "+          REPOSITORY: ${{ github.repository }}",
        "-          RENOVATE_REPOSITORIES: ${{ github.repository_owner }}/"
        "${{ matrix.repo }}",
        "+          RENOVATE_REPOSITORIES: ${{ github.repository }}",
        "-        if: ${{ !cancelled() && steps.blocks.outcome != 'failure' }}",
        "+        if: ${{ !cancelled() }}",
        "-          # A repository that didn't finish wrote no log, so the run isn't a"
        " quiet one.",
        "-          RESULT: ${{ needs.renovate.result }}",
        "-          # download-artifact puts the files of a single artifact straight into"
        " its path,",
        "-          # so with one leg's log there is no folder of the artifact.",
        '-          python3 "$script" --repo "$GITHUB_REPOSITORY" bot-health renovate \\',
        '-            "$RUNNER_TEMP"/problems/problems.json'
        ' "$RUNNER_TEMP"/problems/*/problems.json \\',
        '-            --result "$RESULT" --run "$RUN_URL" |',
        '+          python3 "$script" --repo "$GITHUB_REPOSITORY" bot-health renovate'
        ' /tmp/renovate/problems.json --run "$RUN_URL" |',
    ]
    assert "matrix" not in workflow
    parsed = load_yaml(workflow)
    assert parsed[True]["schedule"] == [{"cron": moved("17 */2 * * *", slot)}]
    # One job for the checks of the rules and one for the bot, which needs no other.
    assert set(parsed["jobs"]) == {"validate", "renovate"}
    assert "needs" not in parsed["jobs"]["renovate"]
    steps = {step.get("name"): step for step in parsed["jobs"]["renovate"]["steps"]}
    # A token without an owner and without repositories is for this repository alone,
    # and the job looks at it as the jobs of the blueprint do.
    token = steps["Create a token of the release app"]["with"]
    assert not {"owner", "repositories"} & set(token)
    reach = steps["Check that the token reaches this repository alone"]
    assert reach["env"]["REPOSITORY"] == "${{ github.repository }}"
    # The job keeps the issue itself, from the log of its own Renovate.
    assert list(steps)[-1] == "Keep the issue of Renovate's problems current"
    assert parsed["jobs"]["renovate"]["permissions"] == {
        "contents": "read",
        "issues": "write",
    }
    run = steps["Run Renovate"]
    assert re.fullmatch(
        r"\d+\.\d+\.\d+@sha256:[0-9a-f]{64}", run["with"]["renovate-version"]
    )
    assert run["env"]["RENOVATE_REPOSITORIES"] == "${{ github.repository }}"
    assert run["env"]["RENOVATE_USERNAME"] == "${{ steps.bot.outputs.username }}"
    assert not {"RENOVATE_AUTODISCOVER", "RENOVATE_AUTODISCOVER_FILTER"} & set(
        run["env"]
    )
    # The settings of the bot of the blueprint, without the command of its pins.py,
    # which no repository has; the commands of the weekly refresh and of the
    # overrides of npm stay.
    own = (ROOT / ".github/renovate-global.json5").read_text(encoding="utf-8")
    start = own.index("    // The blueprint's own pins.py")
    end = own.index("\n", own.index('"^python3 pins')) + 1
    bot = (project / ".github/renovate-global.json5").read_text(encoding="utf-8")
    assert bot == own[:start] + own[end:]
    assert renovate_rules(bot)["allowedCommands"] == [
        r"^python3 (?:\.github/)?blueprint\.py locks --refresh$",
        r"^python3 (?:\.github/)?blueprint\.py npm-overrides --fix$",
    ]
    # Renovate updates the Renovate of the workflow on its line "# renovate:" alone,
    # by the same rule as in the blueprint.
    rules = (project / ".github/renovate-blueprint.json5").read_text("utf-8")
    assert (
        "// workflows current; the Renovate workflow of this repository runs it"
        in rules
    )
    rule = rules[rules.index("    {\n      // The Renovate of the Renovate workflow") :]
    rule = rule[: rule.index("    },\n") + len("    },\n")]
    assert rule in (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    # The action may run, and the bot-health bot watches the workflow.
    settings = Settings.load(project / ".github/repository.toml")
    selected = settings.actions["selected"]
    assert [ref for ref in settings.workflows if not allows(selected, ref)] == []
    assert any(
        ref.startswith("renovatebot/github-action@") for ref in settings.workflows
    )
    health = load_yaml(
        (project / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    )
    assert "Renovate" in health[True]["workflow_run"]["workflows"]
    # A pull request that changes the rules or a lock file gets the check of the
    # rules, which explains its failure; the PR coach follows it, also on a pull
    # request from a fork, and the flaky-test bot leaves it alone.
    validate = job_in(workflow, "validate")
    assert validate["steps"][-1] == for_the_job(
        validate, explain_step("renovate rules")
    )
    assert Catalog.load(project).check("renovate rules")
    after = (project / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    assert (
        watched_after_the_checks(after)
        == {
            "CI (generic)",
            "Docker E2E",
            "Renovate",
            "Release",
        }
        | OTHER_CHECKS
        | SCANNER_WORKFLOWS
    )
    for job in ("rerun", "report"):
        assert left_alone_by_the_flaky_test_bot(job_in(after, job)) == (
            OTHER_CHECKS | SCANNER_WORKFLOWS | {"Renovate", "Release"}
        ), job
    # Its failure moves the line of the branch bot on at once, as a scanner's does.
    assert '"Workflow security", "Renovate"]' in condition_of(job_in(after, "branches"))


@pytest.mark.parametrize("kind", KINDS)
def test_the_hub_of_the_blueprint_runs_renovate_for_its_owner(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    answers = load_yaml((project / ".copier-answers.yml").read_text("utf-8"))
    assert answers["renovate_runner"] == "hub"
    assert not (project / ".github/workflows/renovate.yml").exists()
    assert not (project / ".github/renovate-global.json5").exists()
    toml = (project / ".github/repository.toml").read_text(encoding="utf-8")
    assert "renovatebot/github-action" not in toml
    rules = (project / ".github/renovate-blueprint.json5").read_text("utf-8")
    assert "ghcr.io/renovatebot/renovate" not in rules
    assert "the Renovate workflow of the blueprint runs it for every" in rules
    health = load_yaml(
        (project / ".github/workflows/bot-health.yml").read_text(encoding="utf-8")
    )
    assert "Renovate" not in health[True]["workflow_run"]["workflows"]


def test_the_mend_app_takes_the_commits_of_the_release_app_for_its_own(
    tmp_path: Path,
) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        renovate_runner="mend",
        **OCTO_APP,
    )

    rules = renovate_rules(
        (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    # One pattern, as Renovate writes one, from the name of the app alone: the number
    # of its bot user is known to GitHub only, and differs for every owner.
    [rule] = rules["gitIgnoredAuthors"]
    assert rule.startswith("/^")
    assert rule.endswith("$/")
    pattern = re.compile(rule[1:-1])
    # The address of the fix bot and the branch bot, whatever its number.
    bot = "octo-org-release-automation[bot]@users.noreply.github.com"
    assert pattern.search(f"321826887+{bot}")
    assert pattern.search(f"7+{bot}")
    # No one else, whose commits stay an edit that Renovate leaves alone.
    for author in (
        "29139614+renovate[bot]@users.noreply.github.com",
        "61191244+Octo-Org@users.noreply.github.com",
        "321826887+another-release-automation[bot]@users.noreply.github.com",
        f"321826887+not-{bot}",
        f"number+{bot}",
        bot,
        f"321826887+{bot}.example.com",
        f"someone-321826887+{bot}",
        "321826887+octo-org-release-automationXbot]@users.noreply.github.com",
        "321826887+octo-org-release-automation[bot]@usersXnoreply.github.com",
    ):
        assert not pattern.search(author), author


@pytest.mark.parametrize(
    "answers",
    [{"renovate_runner": "mend"}, {"renovate_runner": "self", **OCTO_APP}],
    ids=["mend without an app", "self, which runs as the app"],
)
def test_renovate_ignores_no_author_where_it_needs_no_such_rule(
    tmp_path: Path, answers: dict[str, Any]
) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        **answers,
    )

    rules = renovate_rules(
        (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    assert "gitIgnoredAuthors" not in rules


def test_a_foreign_owner_may_take_the_mend_app_and_leave_out_the_ai(
    tmp_path: Path,
) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        renovate_runner="mend",
        issue_assistant_ai=False,
    )

    # The Mend Renovate app reads .github/renovate.json5 alone: no workflow, no
    # settings of a bot and no action of Renovate.
    assert not (project / ".github/workflows/renovate.yml").exists()
    assert not (project / ".github/renovate-global.json5").exists()
    assert (project / ".github/renovate.json5").is_file()
    rules = (project / ".github/renovate-blueprint.json5").read_text("utf-8")
    assert "// workflows current; the Mend Renovate app runs it. An update" in rules
    toml = (project / ".github/repository.toml").read_text(encoding="utf-8")
    assert "renovatebot/github-action" not in toml
    # The issue assistant without AI: the variable switches the AI off, and the
    # environment, still for main alone, asks for no secret of an engine, so that the
    # checklist can pass without one.
    settings = Settings.load(project / ".github/repository.toml")
    assert settings.variables["ISSUE_ASSISTANT_AI"] == "off"
    assert settings.environments["issue-assistant"]["secrets"] == []
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in toml
    # No reporter reads that an AI reads their issue, and the check of the issue
    # assistant asks no file to say so.
    support = (project / "SUPPORT.md").read_text(encoding="utf-8")
    assert "Claude" not in support
    assert "No AI reads the issues of this project" in support
    assert "**A duplicate** of an open issue, as the maintainer names it" in support
    config = tomllib.loads(
        (project / ".github/issue-assistant/config.toml").read_text("utf-8")
    )
    assert config["transparency"]["files"] == []
    assert config["engine"]["name"] == "claude"
    # Nor does the README promise a triage by the issue assistant.
    assert "issue-assistant" not in (project / "README.md").read_text("utf-8")


@pytest.mark.parametrize("kind", KINDS)
def test_the_issue_assistant_names_its_ai_by_default(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    settings = Settings.load(project / ".github/repository.toml")
    # The variable is always set, so that a later answer turns the AI on again.
    assert settings.variables["ISSUE_ASSISTANT_AI"] == "on"
    assert settings.environments["issue-assistant"]["secrets"] == [
        "CLAUDE_CODE_OAUTH_TOKEN"
    ]
    assert "Claude, an AI by Anthropic" in (project / "SUPPORT.md").read_text("utf-8")
    config = tomllib.loads(
        (project / ".github/issue-assistant/config.toml").read_text("utf-8")
    )
    assert config["transparency"]["files"] == ["SUPPORT.md"]
    # The README shows the badge of the issue assistant among its others, above the
    # description, before the one of the sponsor that comes last.
    badges = readme_badges(project)
    assert badges[-2:] == [ISSUE_ASSISTANT_BADGE, badges[-1]]
    assert badges[-1].startswith("[![Sponsor]")


# The hosts that the comments of the issue assistant may link to besides the
# repository, by kind, are LINK_HOSTS of blueprint/migrate.py, whose move of what a
# project added keeps those of the template: the documentation that a helpful answer
# points to. A Chrome extension and a Cloudflare Worker have the stack node, but their
# reporters need the pages of Chrome and of Cloudflare, not those of npm (#848).


@pytest.mark.parametrize("kind", KINDS)
def test_the_issue_assistant_may_link_to_the_documentation_of_its_kind(
    projects: Mapping[str, Path], kind: str
) -> None:
    config = tomllib.loads(
        (projects[kind] / ".github/issue-assistant/config.toml").read_text("utf-8")
    )
    assert config["links"]["hosts"] == list(LINK_HOSTS[kind])


@pytest.mark.parametrize("kind", KINDS)
def test_the_hosts_and_files_of_the_issue_assistant_have_a_file_of_the_project(
    projects: Mapping[str, Path], kind: str
) -> None:
    project = projects[kind]
    text = (project / ISSUE_ASSISTANT_PROJECT).read_text(encoding="utf-8")
    assert text == ISSUE_ASSISTANT_PROJECT_TEXT
    assert tomllib.loads(text) == {
        "links": {"hosts": []},
        "transparency": {"files": []},
    }
    # It belongs to the project: no update overwrites it, and the check of ownership
    # names no change of it.
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert ISSUE_ASSISTANT in owned.splitlines()
    assert ISSUE_ASSISTANT_PROJECT not in owned
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    assert ISSUE_ASSISTANT_PROJECT in questions["_skip_if_exists"]
    assert "config.project.toml" in (project / ISSUE_ASSISTANT).read_text("utf-8")
    # A new repository has nothing to move.
    assert not migrate(project, False, (*MIGRATIONS, *NEXT))


def test_the_issue_assistant_reads_the_file_of_the_project() -> None:
    # Its release 1.12.0 adds the lists of config.project.toml to those of
    # config.toml; an older one would leave out what a project moved there.
    text = "".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / ".github/workflows").glob("*.yml"))
    )
    versions = re.findall(
        r"Dennis-Otto/issue-assistant[\w/.-]*@[0-9a-f]{40} # v(\d+)\.(\d+)\.(\d+)", text
    )
    assert versions
    assert min(tuple(map(int, version)) for version in versions) >= (1, 12, 0)


# The lines at the top of config.toml of the issue assistant that point to the file of
# the project.
ISSUE_ASSISTANT_TOP = (
    "# This file belongs to the blueprint, whose updates change it: the hosts and the "
    "files\n# of this project go into config.project.toml, which adds to them.\n"
)


# The sentences of [releases] on the issues whose every fix makes no release, which
# came after 1.18.3 as well (decision 1234).
ISSUE_ASSISTANT_UNRELEASED = (
    " An issue whose\n# every fix makes no release, such as a docs or chore change,"
    " closes at once by the\n# workflow Unreleased fixes, except in a template"
    " (decision 1234 of the blueprint)."
)


# The keys at the end of config.toml with which install writes Issue lifecycle without
# its start after every run of Release, as the release starts the sweep itself
# (decision 0182), without comments on the issues of the maintainers alone, Findings for the scans of main alone, as After the checks
# dismisses the accepted alerts of a pull request (decision 1043), and Issue assistant
# with the last job that starts Bot health after a failure (decision 0176); they came
# after 1.18.3 as well.
ISSUE_ASSISTANT_SWEEP = (
    "# The last job of Release starts the sweep that closes them once a run published a\n"
    "# release, so Issue lifecycle doesn't follow the end of every run of Release, most\n"
    "# of which publish nothing (decision 0182 of the blueprint).\n"
    "sweep_after_release_workflow = false\n"
    "# An issue that only maintainers and bots take part in gets no comment of the fix and of\n"
    "# the release: its label, its milestone and the closing say it already. As soon as\n"
    "# somebody else writes, reacts or is mentioned, the comments come. With true, they\n"
    "# always do.\n"
    "comment_on_own_issues = false\n"
    "\n"
    "[findings]\n"
    "# After the scan of a pull request, a job of After the checks dismisses its accepted\n"
    "# alerts, with a second try and a comment on the pull request when both fail, so\n"
    "# Findings runs after the scans of main alone and no run of it, nor of Bot health\n"
    "# behind it, follows each scan of a pull request (decision 1043 of the blueprint).\n"
    "pull_requests = false\n"
    "\n"
    "[failures]\n"
    "# A run of Issue assistant whose job failed at its first attempt starts Bot health\n"
    "# from its last job, which runs the failed jobs once more when Harden-Runner stopped\n"
    "# one: the analysis that the first attempt kept is posted within minutes, without\n"
    "# the AI engine (decision 0176 of the blueprint).\n"
    'workflow = "bot-health.yml"\n'
)


# The repositories that follow the blueprint and added hosts or files of the issue
# assistant to its config.toml, as each had it at release 1.18.3, by their kind.
ADDED_TO_THE_ISSUE_ASSISTANT = {
    "homedarts-for-autodarts": "home-assistant",
    "paperless-sync": "nextcloud-app",
    "paperless-unified-search": "nextcloud-app",
    "issue-assistant": "github-action",
}


@pytest.mark.parametrize("name", sorted(ADDED_TO_THE_ISSUE_ASSISTANT))
def test_the_move_gives_a_real_repository_the_config_of_the_template_again(
    projects: Mapping[str, Path], tmp_path: Path, name: str
) -> None:
    kind = ADDED_TO_THE_ISSUE_ASSISTANT[name]
    (tmp_path / ISSUE_ASSISTANT).parent.mkdir(parents=True)
    shutil.copy(
        ROOT / f"tests/data/issue-assistant/{name}.toml", tmp_path / ISSUE_ASSISTANT
    )
    shutil.copy(projects[kind] / ".copier-answers.yml", tmp_path)
    assert migrate(tmp_path, True)
    # What the template renders, but for the lines at the top and the key at the end
    # that came after 1.18.3, and the sentences of [releases] that came later: the update
    # brings them without a conflict, and the next one changes the lists.
    rendered = (projects[kind] / ISSUE_ASSISTANT).read_text(encoding="utf-8")
    assert rendered.endswith(ISSUE_ASSISTANT_SWEEP)
    assert ISSUE_ASSISTANT_UNRELEASED in rendered
    assert (tmp_path / ISSUE_ASSISTANT).read_text(encoding="utf-8") == rendered.replace(
        ISSUE_ASSISTANT_TOP, ""
    ).replace(ISSUE_ASSISTANT_UNRELEASED, "").removesuffix(ISSUE_ASSISTANT_SWEEP)


# The badge that the README of the issue assistant offers to a repository that uses
# it, which the blueprint's own README shows as well.
ISSUE_ASSISTANT_BADGE = (
    "[![issues: triaged by issue assistant]"
    "(https://img.shields.io/badge/issues-triaged%20by%20issue%20assistant-blue)]"
    "(https://dennis-otto.github.io/issue-assistant/)"
)


def readme_badges(project: Path) -> list[str]:
    """The lines of badges below the title of the README of a project."""
    readme = (project / "README.md").read_text(encoding="utf-8")
    return readme.split("\n\n")[1].splitlines()


def test_the_badge_of_the_issue_assistant_names_it_and_not_its_owner() -> None:
    # The blueprint's own README shows the badge as well.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"\n{ISSUE_ASSISTANT_BADGE}\n" in readme
    # It links the website of the issue assistant, a repository of the blueprint's
    # owner, which the README of a foreign owner may name; the owner's own it may not.
    assert not BLUEPRINT_OWNER.search(ISSUE_ASSISTANT_BADGE)
    assert BLUEPRINT_OWNER.search("https://dennis-otto.github.io/")
    assert BLUEPRINT_OWNER.search("https://dennis-otto.github.io")
    assert BLUEPRINT_OWNER.search("https://dennis-otto.github.io/privacy.html")
    assert BLUEPRINT_OWNER.search("https://dennis-otto.github.io/de/")


@pytest.mark.parametrize("kind", KINDS)
def test_the_readme_shows_no_badge_of_the_issue_assistant_without_the_ai(
    tmp_path: Path, kind: str
) -> None:
    project = render(
        tmp_path / "project",
        only=["README.md"],
        project_name="Demo Project",
        description="A project without the AI.",
        project_type=kind,
        issue_assistant_ai=False,
    )

    # Without the AI the issue assistant triages nothing, so no badge says it does.
    badges = readme_badges(project)
    assert ISSUE_ASSISTANT_BADGE not in badges
    assert badges[-1].startswith("[![Sponsor]")


def test_a_foreign_owner_names_a_release_app_of_their_own(tmp_path: Path) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="nextcloud-app",
        owner="octo-org",
        author="Octo Org",
        release_app="octo-org-release-automation",
        release_app_client_id="Iv23liOcto",
        release_app_id="12345",
    )

    settings = Settings.load(project / ".github/repository.toml")
    assert settings.variables == {
        "PUBLISH_TO": "nextcloud-appstore",
        "RELEASE_APP": "octo-org-release-automation",
        "RELEASE_AUTOMATION_CLIENT_ID": "Iv23liOcto",
        "RELEASE_AUTOMATION_APP_ID": "12345",
        "ISSUE_ASSISTANT_AI": "on",
        "RELEASE_MERGE": "maintainer",
        "REVIEWS_OF_MAIN": "off",
    }
    creation = next(
        ruleset
        for ruleset in settings.rulesets
        if ruleset["name"] == "Release tag creation"
    )
    assert creation["bypass_actors"] == [
        {"actor_id": 12345, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    # The release app's key alone: the key that signs the app and the token of the
    # App Store live in signing and appstore, out of reach of release-please (#530).
    assert settings.environments["release"]["secrets"] == [
        "RELEASE_AUTOMATION_PRIVATE_KEY"
    ]
    toml = (project / ".github/repository.toml").read_text(encoding="utf-8")
    assert "https://github.com/apps/octo-org-release-automation" in toml
    assert "maintained by Octo Org" in (project / "GOVERNANCE.md").read_text("utf-8")
    # app connect reads the answers as Copier writes them, with the App ID as text.
    assert answered_app(project) == App(
        "octo-org-release-automation", "Iv23liOcto", "12345"
    )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({}, 'Question "owner" is required'),
        ({"owner": "octo org"}, "Name the GitHub account or organization"),
        (
            {"owner": "octo-org", "release_app": "Octo App"},
            "Name the app as its address does",
        ),
        (
            {
                "owner": "octo-org",
                "release_app": "octo-app",
                "release_app_client_id": "12345",
                "release_app_id": "12345",
            },
            "Copy the Client ID from the settings page of the app",
        ),
        (
            {
                "owner": "octo-org",
                "release_app": "octo-app",
                "release_app_client_id": "Iv23liOcto",
                "release_app_id": "Iv23liOcto",
            },
            "Copy the App ID, a number",
        ),
        (
            {"owner": "octo-org", "renovate_runner": "hub"},
            "Invalid choice for 'renovate_runner': it runs only for the repositories of"
            " Dennis-Otto",
        ),
        (
            {"owner": "Dennis-Otto", "renovate_runner": "mend"},
            "Invalid choice for 'renovate_runner': the workflow of the blueprint (hub)"
            " runs for every repository of Dennis-Otto already",
        ),
    ],
    ids=["no owner", "owner", "app", "client id", "app id", "hub", "not hub"],
)
def test_the_questions_of_the_owner_refuse_what_github_would_not_take(
    tmp_path: Path, data: dict[str, str], message: str
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=re.escape(message)):
            run_copy(
                str(Template.folder),
                tmp_path / "project",
                data={
                    "project_name": "Demo Project",
                    "description": "A demo.",
                    "project_type": "generic",
                    **data,
                },
                defaults=True,
                vcs_ref="HEAD",
                quiet=True,
            )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"description": 'Ends """ the docstring.'}, "Write the description without"),
        ({"description": "Ends */ the comment."}, "Write the description without"),
        ({"description": "Ends ]]> the CDATA."}, "Write the description without"),
        ({"description": "Starts \\N an escape."}, "Write the description without"),
        ({"project_name": "Demo */ Project"}, "Write the name without"),
        ({"project_name": "Demo \\ Project"}, "Write the name without"),
        (
            {"project_type": "nextcloud-app", "nextcloud_app_id": "a" * 33},
            "Use 2 to 32 lowercase letters",
        ),
        (
            {"project_type": "nextcloud-app", "nextcloud_app_id": "_demo"},
            "Use 2 to 32 lowercase letters",
        ),
        (
            {"project_type": "nextcloud-app", "nextcloud_app_id": "demo_"},
            "Use 2 to 32 lowercase letters",
        ),
        (
            {"project_type": "nextcloud-app", "nextcloud_namespace": "2Demo"},
            "Use a name of PHP in CamelCase",
        ),
        ({"topics": "demo, Home-Assistant"}, "Separate up to 20 topics"),
        (
            {"topics": ", ".join(f"topic-{n}" for n in range(21))},
            "Separate up to 20 topics",
        ),
        ({"topics": "a" * 51}, "Separate up to 20 topics"),
        (
            {"project_type": "home-assistant", "topics": " , "},
            "HACS lists an integration only with topics",
        ),
        ({"homepage": "javascript:alert(1)"}, "Name the address of the website"),
        ({"homepage": "https://octo-org.github.io/a b/"}, "Name the address"),
    ],
    ids=[
        "docstring",
        "comment",
        "cdata",
        "backslash",
        "name comment",
        "name backslash",
        "app id too long",
        "app id start",
        "app id end",
        "namespace",
        "topic case",
        "21 topics",
        "long topic",
        "integration without topics",
        "homepage scheme",
        "homepage space",
    ],
)
def test_answers_that_would_break_a_file_are_refused(
    tmp_path: Path, data: dict[str, str], message: str
) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match=re.escape(message)):
            run_copy(
                str(Template.folder),
                tmp_path / "project",
                data={
                    "owner": "octo-org",
                    "project_name": "Demo Project",
                    "description": "A demo.",
                    "project_type": "generic",
                    **data,
                },
                defaults=True,
                vcs_ref="HEAD",
                quiet=True,
            )


@pytest.mark.parametrize(
    ("name", "kind", "expected"),
    [
        # The filter title lowered the inner capitals: Paperlesssync and IcalSync.
        (
            "PaperlessSync",
            "nextcloud-app",
            {
                "nextcloud_namespace": "PaperlessSync",
                "nextcloud_app_id": "paperlesssync",
            },
        ),
        (
            "iCal Sync",
            "nextcloud-app",
            {"nextcloud_namespace": "ICalSync", "nextcloud_app_id": "ical_sync"},
        ),
        # A digit at the start, which no name of Python, the App Store or PHP takes.
        (
            "2FA Helper",
            "nextcloud-app",
            {
                "project_slug": "2fa-helper",
                "nextcloud_app_id": "app_2fa_helper",
                "nextcloud_namespace": "App2FAHelper",
            },
        ),
        (
            "2FA Helper",
            "home-assistant",
            {"python_package": "py_2fa_helper", "ha_domain": "py_2fa_helper"},
        ),
        ("2FA Helper", "python-package", {"python_package": "py_2fa_helper"}),
        # A word of Python, which no code can import.
        ("Import", "github-action", {"python_package": "py_import"}),
        (
            "Yield",
            "home-assistant",
            {"python_package": "py_yield", "ha_domain": "py_yield"},
        ),
        # Letters of other languages in those that a name in code may have; they were
        # left out: bersetzer, m-ller-caf and MLlerCaf.
        (
            "\u00dcbersetzer",
            "python-package",
            {"project_slug": "uebersetzer", "python_package": "uebersetzer"},
        ),
        (
            "M\u00fcller Caf\u00e9",
            "nextcloud-app",
            {
                "project_slug": "mueller-cafe",
                "nextcloud_app_id": "mueller_cafe",
                "nextcloud_namespace": "MuellerCafe",
            },
        ),
        # The same letter as a u with a mark after it, as macOS writes names.
        ("Cafe\u0301 M\u0142yn", "generic", {"project_slug": "cafe-mlyn"}),
        # One character, which the App Store doesn't take as an id.
        ("X", "generic", {"project_slug": "x"}),
        ("X", "python-package", {"project_slug": "x", "python_package": "x"}),
        (
            "X",
            "nextcloud-app",
            {"nextcloud_app_id": "app_x", "nextcloud_namespace": "X"},
        ),
    ],
)
def test_the_defaults_of_a_name_pass_their_own_questions(
    tmp_path: Path, name: str, kind: str, expected: dict[str, str]
) -> None:
    # copier copy --defaults asks nothing, so a default that its validator refuses
    # stopped the copy on a question that nobody answered.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        worker = run_copy(
            str(Template.folder),
            tmp_path / "project",
            data={
                "owner": "octo-org",
                "project_name": name,
                "description": "A demo.",
                "project_type": kind,
            },
            defaults=True,
            vcs_ref="HEAD",
            pretend=True,
            quiet=True,
        )

    answers = worker.answers.combined
    assert {question: answers[question] for question in expected} == expected


def test_the_questions_know_every_word_of_python() -> None:
    # A package named import renders tests that no Python can parse.
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    words = load_yaml(copier["python_keywords"]["default"])
    assert words == [word for word in keyword.kwlist if word.islower()]
    for question in ("python_package", "ha_domain"):
        validator = blueprint_environment().from_string(copier[question]["validator"])
        said = {
            name: validator.render(python_keywords=words, **{question: name})
            for name in ("demo", "importer", "import", "Demo")
        }
        assert said["demo"] == said["importer"] == ""
        assert "such as py_import: import is a word of Python" in said["import"]
        assert said["Demo"] == "Use lowercase letters, digits and underscores."


DOWN = "\x1b[B"


def test_a_new_owner_names_their_release_app_at_the_console(tmp_path: Path) -> None:
    # Copier checks the default of a question before it asks it: the empty default of
    # the Client ID, which its own validator refuses, ended the copy in the middle of
    # the questions, with every answer lost.
    typed = {
        "release_app": "octo-release",
        "release_app_client_id": "Iv23liOcto",
        "release_app_id": "12345",
    }

    answers = answered(
        tmp_path / "project",
        typed,
        project_name="Demo",
        project_type="generic",
        owner="octo-org",
    )

    assert {name: answers[name] for name in typed} == typed
    # Every other question with its default, by Enter alone.
    assert answers["renovate_runner"] == "self"
    assert answers["sponsor"] == ""


def test_a_name_without_a_latin_letter_asks_for_the_name_of_the_repository(
    tmp_path: Path,
) -> None:
    answers = answered(
        tmp_path / "project",
        {"project_name": "\u66f8\u985e\u540c\u671f", "project_slug": "shorui-sync"},
        project_type="nextcloud-app",
        owner="octo-org",
    )

    assert answers["project_name"] == "\u66f8\u985e\u540c\u671f"
    assert answers["project_slug"] == "shorui-sync"
    # The names in code come from the repository then.
    assert answers["nextcloud_app_id"] == "shorui_sync"
    assert answers["nextcloud_namespace"] == "ShoruiSync"


@pytest.mark.parametrize(
    ("owner", "keys", "runner"),
    [
        ("octo-org", "", "self"),
        ("octo-org", DOWN, "mend"),
        # Past the workflow of the blueprint, which runs for its owner alone: Copier
        # takes a selected choice without asking the validator of the question, so
        # Renovate never ran in the repository of anyone else who selected it.
        ("octo-org", DOWN * 2, "self"),
        (OWNER, "", "hub"),
        (OWNER, DOWN, "hub"),
    ],
)
def test_nobody_selects_a_renovate_that_isnt_for_them(
    tmp_path: Path, owner: str, keys: str, runner: str
) -> None:
    answers = answered(
        tmp_path / "project",
        {"renovate_runner": keys},
        project_name="Demo",
        project_type="generic",
        owner=owner,
    )

    assert answers["renovate_runner"] == runner


def test_a_namespace_may_hold_underscores_as_those_of_nextcloud_do(
    tmp_path: Path,
) -> None:
    # Such as OCA\Files_Sharing of Nextcloud itself: PHP takes them, and so does the
    # App Store; an update must keep such an answer instead of falling back to the default.
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="A demo.",
        project_type="nextcloud-app",
        nextcloud_namespace="Files_Demo",
    )
    info = (project / "appinfo/info.xml").read_text(encoding="utf-8")
    assert "<namespace>Files_Demo</namespace>" in info


HOSTILE_DESCRIPTION = (
    "Reads $HOME & <tags> with 'single quotes', `backticks`, {braces} and an"
    ' ending "quote"'
)


# A maintainer with the same, a comment of YAML and an escape, and a website with the
# & of a query, which XML escapes.
HOSTILE_AUTHOR = 'Ann "Quoted" O\'Brien & <Sons>: Ltd # 1 \\ Co'


HOSTILE_HOMEPAGE = "https://demo.example/a/?x=1&y=2;z=$HOME#top"


@pytest.mark.parametrize("kind", KINDS)
def test_names_with_quotes_and_markup_render_files_that_parse(
    tmp_path: Path, kind: str
) -> None:
    project = render(
        tmp_path,
        project_name=HOSTILE_NAME,
        description=HOSTILE_DESCRIPTION,
        project_type=kind,
        author=HOSTILE_AUTHOR,
        homepage=HOSTILE_HOMEPAGE,
    )

    def parsed(name: str) -> Any:
        """A file of JSON of the project, without the lines of its comments."""
        text = (project / name).read_text(encoding="utf-8")
        return json.loads(re.sub(r"^\s*//.*\n", "", text, flags=re.MULTILINE))

    for path in text_files(project):
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(project).as_posix()
        if path.suffix == ".py":
            ast.parse(text, name)
        elif path.suffix == ".xml":
            ElementTree.fromstring(text.encode())
        elif path.suffix == ".toml":
            tomllib.loads(text)
        elif path.suffix in (".yml", ".yaml"):
            # Its syntax, with the tags of MkDocs, such as !!python/name, as they are.
            list(yaml.compose_all(text, yaml.SafeLoader))
        elif path.suffix in (".json", ".jsonc"):
            parsed(name)
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["repository"]["description"] == HOSTILE_DESCRIPTION
    assert settings["repository"]["homepage"] == HOSTILE_HOMEPAGE
    website = load_yaml((project / "mkdocs.yml").read_text(encoding="utf-8"))
    assert website["site_name"] == HOSTILE_NAME
    assert website["copyright"].endswith(f" {HOSTILE_AUTHOR}")
    if kind in NODE:
        package = parsed("package.json")
        assert package["description"] == HOSTILE_DESCRIPTION
        assert package["author"] == HOSTILE_AUTHOR
        assert package["homepage"] == HOSTILE_HOMEPAGE
    if kind == "electron-app":
        builder = load_yaml(
            (project / "electron-builder.yml").read_text(encoding="utf-8")
        )
        assert builder["productName"] == HOSTILE_NAME
        page = (project / "src/renderer/index.html").read_text(encoding="utf-8")
        shown_name = (
            "Demo &#34;Quoted&#34; &amp; &lt;Tagged&gt; $USER Project of Paperless"
            " Documents"
        )
        assert f"<title>{shown_name}</title>" in page
        assert f"<h1>{shown_name}</h1>" in page
    if kind == "github-action":
        action = load_yaml((project / "action.yml").read_text(encoding="utf-8"))
        assert action["name"] == HOSTILE_NAME
        assert action["description"] == HOSTILE_DESCRIPTION
        assert action["author"] == HOSTILE_AUTHOR
    if kind == "python-package":
        pyproject = tomllib.loads(
            (project / "pyproject.toml").read_text(encoding="utf-8")
        )
        assert pyproject["project"]["authors"] == [{"name": HOSTILE_AUTHOR}]
        assert pyproject["project"]["urls"]["Homepage"] == HOSTILE_HOMEPAGE
        module = project / "src/demo_quoted_tagged_user_project_of_paperless_documents"
        docstring = ast.get_docstring(
            ast.parse((module / "__init__.py").read_text(encoding="utf-8"))
        )
        assert docstring == f"{HOSTILE_NAME}: {HOSTILE_DESCRIPTION}"
    if kind == "node-package":
        source = (project / "src/index.ts").read_text(encoding="utf-8")
        # The comment ends where the template ends it.
        assert source.index("*/") > source.index("The starting point of the package")
    if kind == "chrome-extension":
        source = (project / "src/background.ts").read_text(encoding="utf-8")
        assert source.index("*/") > source.index("The service worker of the extension")
        # The store shows the name and the description, which JSON quotes, within
        # its limits.
        messages = json.loads(
            (project / "extension/_locales/en/messages.json").read_text(
                encoding="utf-8"
            )
        )
        assert messages["extName"]["message"] == HOSTILE_NAME
        description = messages["extDescription"]["message"]
        assert len(description) <= 132
        assert HOSTILE_DESCRIPTION.startswith(description.removesuffix("…"))
    if kind == "container":
        dockerfile = (project / "Dockerfile").read_text(encoding="utf-8")
        labels = dockerfile[dockerfile.index("LABEL org.opencontainers.image.title") :]
        labels = labels[: labels.index("\n\n")]
        # Docker takes each $ as it is, and no quote ends a value early.
        assert (
            "image.title=\"Demo 'Quoted' & <Tagged> \\$USER Project of Paperless"
            ' Documents" \\\n'
        ) in labels
        assert (
            "image.description=\"Reads \\$HOME & <tags> with 'single quotes',"
            " `backticks`, {braces} and an ending 'quote'\" \\\n"
        ) in labels
        assert not re.search(r"(?<!\\)\$", labels)
    if kind == "nextcloud-app":
        info = ElementTree.parse(project / "appinfo/info.xml").getroot()
        assert info.findtext("name") == HOSTILE_NAME
        assert info.findtext("summary") == HOSTILE_DESCRIPTION
        assert info.findtext("author") == HOSTILE_AUTHOR
        assert info.findtext("website") == HOSTILE_HOMEPAGE
        assert (info.findtext("description") or "").strip() == HOSTILE_DESCRIPTION
        # The id of a long name, cut to the 32 characters that the App Store takes.
        assert info.findtext("id") == "demo_quoted_tagged_user_project"
        # Each word keeps its capitals, such as USER of $USER.
        assert (
            info.findtext("namespace")
            == "DemoQuotedTaggedUSERProjectOfPaperlessDocuments"
        )
        composer = json.loads((project / "composer.json").read_text(encoding="utf-8"))
        assert composer["description"] == HOSTILE_DESCRIPTION
    if kind == "home-assistant":
        manifest = json.loads(
            (
                project
                / "custom_components/demo_quoted_tagged_user_project_of_paperless_documents"
                / "manifest.json"
            ).read_text(encoding="utf-8")
        )
        assert manifest["name"] == HOSTILE_NAME


# The topics of each kind of project, unless the answers name others; HACS lists an
# integration only with topics.
TOPICS = {
    "home-assistant": [
        "home-assistant",
        "hacs",
        "hacs-integration",
        "home-assistant-integration",
        "home-assistant-custom-component",
        "homeassistant",
    ],
    "nextcloud-app": ["nextcloud", "nextcloud-app"],
    "github-action": ["github-actions", "github-action"],
    "python-package": ["python", "pypi"],
    "node-package": ["typescript", "nodejs", "npm"],
    "chrome-extension": ["chrome-extension", "browser-extension", "manifest-v3"],
    "electron-app": ["electron", "desktop-app", "typescript"],
    "cloudflare-worker": ["cloudflare-workers", "cloudflare", "typescript"],
    "container": ["docker", "container", "ghcr"],
    "generic": [],
}


@pytest.mark.parametrize("kind", KINDS)
def test_a_new_repository_links_its_website_and_has_the_topics_of_its_kind(
    projects: Mapping[str, Path], kind: str
) -> None:
    project = projects[kind]
    website = "https://dennis-otto.github.io/demo-project/"

    # The website that the Docs workflow publishes, which mkdocs.yml names.
    config = (project / "mkdocs.yml").read_text(encoding="utf-8")
    assert f"\nsite_url: {website}\n" in config
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["repository"]["homepage"] == website
    assert settings["repository"]["topics"] == TOPICS[kind]
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert (
        "[![Documentation](https://img.shields.io/badge/docs-website-526cfe"
        f"?logo=materialformkdocs&logoColor=white)]({website})\n"
    ) in readme
    assert f"\nThe documentation is on the [website]({website}).\n" in readme
    issues = (project / ".github/ISSUE_TEMPLATE/config.yml").read_text(encoding="utf-8")
    assert f"    url: {website}\n" in issues
    if kind == "home-assistant":
        # HACS checks the description and the topics of the repository.
        assert settings["repository"]["description"]
        assert "hacs" in settings["repository"]["topics"]
        manifest = json.loads(
            (project / "custom_components/demo_project/manifest.json").read_text(
                encoding="utf-8"
            )
        )
        assert manifest["documentation"] == website
    if kind == "nextcloud-app":
        info = ElementTree.parse(project / "appinfo/info.xml").getroot()
        # In the order of the schema of the App Store.
        assert [child.tag for child in info] == [
            "id",
            "name",
            "summary",
            "description",
            "version",
            "licence",
            "author",
            "namespace",
            "documentation",
            "category",
            "website",
            "discussion",
            "bugs",
            "repository",
            "donation",
            "dependencies",
        ]
        assert info.findtext("documentation/user") == website
        assert info.findtext("website") == website
        assert info.findtext("discussion") == (
            "https://github.com/Dennis-Otto/demo-project/discussions"
        )
        donation = info.find("donation")
        assert donation is not None
        assert donation.attrib == {"type": "other", "title": "GitHub Sponsors"}
        assert donation.text == "https://github.com/sponsors/Dennis-Otto"


@pytest.mark.parametrize("homepage", ["", "http://demo.example/"])
def test_an_app_without_a_website_discussions_and_a_sponsor_links_its_repository(
    tmp_path: Path, homepage: str
) -> None:
    project = render(
        tmp_path,
        project_name="Demo Project",
        description="An app on its own.",
        project_type="nextcloud-app",
        homepage=homepage,
        discussions=False,
        sponsor="",
    )

    # The App Store takes addresses of https only.
    info = ElementTree.parse(project / "appinfo/info.xml").getroot()
    repository = "https://github.com/Dennis-Otto/demo-project"
    assert info.findtext("documentation/user") == f"{repository}#readme"
    assert info.findtext("website") == repository
    assert info.find("discussion") is None
    assert info.find("donation") is None
    readme = (project / "README.md").read_text(encoding="utf-8")
    assert ("Documentation" in readme) == bool(homepage)
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["repository"]["homepage"] == homepage


def test_a_template_stops_when_the_text_that_it_replaces_is_gone(
    tmp_path: Path,
) -> None:
    # The template of codeql.yml as Copier renders it, in the sandbox of Jinja with the
    # delimiters and the filters of the blueprint, with the blueprint's files, but its
    # workflow from tmp_path.
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    workflow = (ROOT / ".github/workflows/codeql.yml").read_text(encoding="utf-8")
    (tmp_path / ".github/workflows").mkdir(parents=True)

    def rendered(workflow: str) -> str:
        (tmp_path / ".github/workflows/codeql.yml").write_text(
            workflow, encoding="utf-8", newline="\n"
        )
        environment = SandboxedEnvironment(
            loader=ChoiceLoader([FileSystemLoader(tmp_path), FileSystemLoader(ROOT)]),
            extensions=["jinja2_ansible_filters.AnsibleCoreFiltersExtension"],
            **questions["_envops"],
        )
        template = environment.get_template(
            "template/.github/workflows/codeql.yml.jinja"
        )
        return template.render(codeql_languages="[go, actions]", schedule_slot=0)

    assert rendered(workflow) == workflow.replace(
        "          # The languages of this repository; the blueprint sets them for each"
        " kind of project.\n          languages: python, javascript-typescript, actions\n",
        "          languages: go, actions\n",
    )
    # A reworded comment of the blueprint's workflow: the template would have left the
    # blueprint's languages in every repository.
    reworded = workflow.replace(
        "# The languages of this repository;", "# The languages of the repository;"
    )
    assert reworded != workflow
    message = (
        ".github/workflows/codeql.yml no longer holds the text that its template"
        " replaces"
    )
    with pytest.raises(FilterArgumentError, match=re.escape(message)):
        rendered(reworded)


def test_a_template_cuts_parts_of_a_file_and_stops_when_they_are_gone(
    tmp_path: Path,
) -> None:
    file = "start\n# one\nout\n# two\nkept\n# three\nout too\n"

    def rendered(text: str, cuts: str) -> str:
        (tmp_path / "file.yml").write_text(text, encoding="utf-8", newline="\n")
        template = blueprint_environment(tmp_path).from_string(
            '[%- from "includes/replace.jinja" import replaced with context -%]\n'
            f"{{= replaced('file.yml', [['kept', 'changed']], {cuts}) -=}}"
        )
        return template.render(schedule_slot=0)

    # Up to a text that stays, or to the end of the file, and before the replacements,
    # so that a text that the replacements know needs to be there once only after them.
    cuts = '[["# one\\n", "# two\\n"], ["# three\\n", none]]'
    assert rendered(file, cuts) == "start\n# two\nchanged\n"
    # Each text that a cut looks for stops the render when it is gone, as one that the
    # template replaces does.
    message = "file.yml no longer holds the text that its template replaces"
    for reworded in ("# three", "# two", "# one"):
        with pytest.raises(FilterArgumentError, match=re.escape(message)):
            rendered(file.replace(reworded, "# other"), cuts)


def test_a_template_moves_each_schedule_of_a_workflow_into_the_slot_of_the_project(
    tmp_path: Path,
) -> None:
    (tmp_path / ".github/workflows").mkdir(parents=True)
    workflow = (ROOT / ".github/workflows/sbom.yml").read_text(encoding="utf-8")
    assert '    - cron: "47 4 * * 3"\n' in workflow

    def rendered(workflow: str, slot: int) -> str:
        (tmp_path / ".github/workflows/sbom.yml").write_text(
            workflow, encoding="utf-8", newline="\n"
        )
        template = blueprint_environment(tmp_path).get_template(
            "template/.github/workflows/sbom.yml.jinja"
        )
        return template.render(schedule_slot=slot)

    assert rendered(workflow, 0) == workflow
    # Three days and 24 minutes later; at slot 2 the minutes go round within the
    # hour, from 4:47 to 4:04, and never onto the full hour, where GitHub drops runs.
    assert rendered(workflow, 3) == workflow.replace('"47 4 * * 3"', '"12 4 * * 6"')
    assert rendered(workflow, 2) == workflow.replace('"47 4 * * 3"', '"4 4 * * 5"')
    assert moved("44 4 * * 3", 2) == "1 4 * * 5"
    # A schedule of each day, and one of a step of hours, keep their days and hours.
    daily = workflow.replace('"47 4 * * 3"', '"25 5 * * *"\n    - cron: "10 */6 * * *"')
    assert rendered(daily, 5) == daily.replace('"25 5', '"6 5').replace(
        '"10 */6', '"50 */6'
    )
    # A schedule of several days of the week moves each of them.
    thrice = workflow.replace('"47 4 * * 3"', '"25 3 * * 2,4,6"')
    assert rendered(thrice, 0) == thrice
    assert rendered(thrice, 3) == workflow.replace('"47 4 * * 3"', '"49 3 * * 0,2,5"')
    # A cron that the template can't move stops the render, rather than leaving the
    # times of the blueprint in a repository.
    message = (
        ".github/workflows/sbom.yml has a schedule that includes/replace.jinja can't"
        ' move, "47 4 1 * *"'
    )
    with pytest.raises(FilterArgumentError, match=re.escape(message)):
        rendered(workflow.replace('"47 4 * * 3"', '"47 4 1 * *"'), 1)


def test_the_slot_of_the_schedules_is_the_place_of_a_repository_in_the_rollout() -> (
    None
):
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    question = questions["schedule_slot"]
    assert question["type"] == "int"
    assert question["when"] is False
    registry = reference.fleet((ROOT / reference.FLEET).read_text(encoding="utf-8"))
    slot = slot_of

    def hashed(owner: str, name: str) -> int:
        return int(hashlib.md5(f"{owner}/{name}".encode()).hexdigest()[:8], 16) % 28

    # The blueprint keeps its own times, and each repository of the registry has a
    # place of its own, from 1: a day of its own for each weekly job, for 6 of them.
    assert slot(OWNER, "repo-blueprint") == 0
    places = {item.name: slot(OWNER, item.name) for item in registry.members}
    assert places == {item.name: item.rollout for item in registry.members}
    assert sorted(places.values()) == list(range(1, len(places) + 1))
    # Any other repository, also one of another owner with a name of the registry, or
    # the blueprint's fork, takes the slot of the hash of its name.
    for owner, name in [
        (OWNER, "demo-project"),
        ("someone-else", "issue-assistant"),
        ("someone-else", "repo-blueprint"),
    ]:
        assert slot(owner, name) == hashed(owner, name), (owner, name)
    assert len({hashed("someone-else", f"project-{n}") for n in range(200)}) == 28


def test_every_template_checks_the_texts_that_it_replaces_in_a_file_of_the_blueprint() -> (
    None
):
    for path in (ROOT / "template").rglob("*.jinja"):
        text = path.read_text(encoding="utf-8")
        # A filter of an include replaced nothing when the text was gone.
        assert not re.search(r"\[%-?\s*filter\s+replace\(", text), path
        if "replaced(" in text:
            # replaced(), with the start of the triggers that it replaces where needed.
            assert re.search(
                r'^\[%- from "includes/replace\.jinja" import (?:by_hand, )?replaced'
                r" with context -%\]\n",
                text,
                re.M,
            ), path


def test_the_owner_of_the_blueprint_keeps_the_answers_of_its_repositories(
    projects: Mapping[str, Path],
) -> None:
    # copier update --defaults gives each repository of the Rollout the release app
    # that it has, from the defaults of the blueprint owner, so the update changes none
    # of its settings.
    answers = load_yaml(
        (projects["generic"] / ".copier-answers.yml").read_text(encoding="utf-8")
    )
    keys = (
        "author",
        "release_app",
        "release_app_client_id",
        "release_app_id",
        "renovate_runner",
        "issue_assistant_ai",
    )
    for name, theirs in ANSWERS.items():
        assert {key: theirs[key] for key in keys} == {
            key: answers[key] for key in keys
        }, name
    # The defaults are those of the blueprint's own repository.
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    own = copier["blueprint_owner"]["default"]
    settings = Settings.load(ROOT / ".github/repository.toml")
    assert own == {
        "account": OWNER,
        "author": "Dennis Otto",
        "release_app": settings.variables["RELEASE_APP"],
        "release_app_client_id": settings.variables["RELEASE_AUTOMATION_CLIENT_ID"],
        "release_app_id": settings.variables["RELEASE_AUTOMATION_APP_ID"],
    }


@pytest.mark.parametrize(
    ("folder", "owner", "cd"),
    [
        ("my-project", "octo-org", "  cd my-project\n"),
        ("my project", "octo-org", '  cd "my project"\n'),
        (".", OWNER, ""),
    ],
    ids=["folder", "folder with a space", "here"],
)
def test_copier_names_what_the_copy_needs_and_the_one_command_after_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    folder: str,
    owner: str,
    cd: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # What a person sees, without the files: Copier writes none.
        run_copy(
            str(Template.folder),
            folder,
            data={
                "project_name": "Demo Project",
                "description": "A demo.",
                "project_type": "generic",
                "owner": owner,
            },
            defaults=True,
            vcs_ref="HEAD",
            pretend=True,
        )
    said = capsys.readouterr().err

    before, _, after = said.partition("Copying from template version")
    # Before the questions: what the command after the copy needs, and no --trust.
    assert "Copying runs no code of the blueprint, so Copier needs no --trust" in before
    assert "Python 3.12 or\nlater and GitHub CLI 2.48 or later" in before
    # After the files: the one command, which every copy brings, and no checkout of
    # the blueprint, whose path Copier can't know.
    assert (
        f"Demo Project is ready. Make it the repository {owner}/demo-project on GitHub:\n"
        f"\n{cd}  python3 .github/blueprint.py create\n\ncreate commits" in after
    )
    assert "blueprint.py" in TOOL
    assert "<blueprint>" not in after
    assert "gh repo create --" not in after
    # Only an owner without a release app is told that the checklist registers one.
    assert ("The checklist starts with the release app of" in after) is (owner != OWNER)
    assert ("blueprint.py app register" in after) is (owner != OWNER)
    assert "a link" not in after


def test_renovate_keeps_the_copier_of_the_quick_start_current() -> None:
    renovate = (ROOT / ".github/renovate.json5").read_text(encoding="utf-8")
    assert '"/^README(\\\\.de)?\\\\.md$/"' in renovate
    # The pattern of the manager, as JSON reads its string, in the syntax of Python.
    written = re.search(r'\n {8}("\(\?<depName>copier\)[^\n]+"),\n', renovate)
    assert written is not None
    pattern = json.loads(written[1]).replace("(?<", "(?P<")
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    least = tuple(int(part) for part in copier["_min_copier_version"].split("."))
    for readme in ("README.md", "README.de.md"):
        text = (ROOT / readme).read_text(encoding="utf-8")
        found = [match.groupdict() for match in re.finditer(pattern, text)]
        # The command of uv and that of pipx, with one release that the template takes.
        assert len(found) == 2, readme
        assert {item["depName"] for item in found} == {"copier"}
        (version,) = {item["currentValue"] for item in found}
        assert tuple(int(part) for part in version.split(".")) >= least
        assert f"uvx --from copier=={version} copier copy gh:" in text
        assert f"pipx run --spec copier=={version} copier copy gh:" in text
    # The one-liner on the page of each kind takes the same release, which the same
    # manager keeps current.
    assert '"/^docs/kinds/[a-z-]+(\\\\.de)?\\\\.md$/"' in renovate
    for page in sorted((ROOT / "docs/kinds").glob("*.md")):
        text = page.read_text(encoding="utf-8")
        found = [match.groupdict() for match in re.finditer(pattern, text)]
        # A page may also change an answer with it, such as a package that publishes nowhere.
        assert {item["currentValue"] for item in found} == {version}, page.name
        assert f"uvx --from copier=={version} copier copy --data project_type=" in text
    # The walkthrough for an owner's own account copies with the same release: GitHub
    # shows the page too, where a snippet of the website stays a line.
    assert '"/^docs/own-account(\\\\.de)?\\\\.md$/"' in renovate
    for name in ("docs/own-account.md", "docs/own-account.de.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        found = [match.groupdict() for match in re.finditer(pattern, text)]
        assert [item["currentValue"] for item in found] == [version], name
    # So do app register, which names the release app with it, and the checklist, which
    # tells how to change an answer: one line, for uv and for pipx.
    assert '"/^blueprint/checklist\\\\.py$/"' in renovate
    text = (ROOT / "blueprint/checklist.py").read_text(encoding="utf-8")
    found = [match.groupdict() for match in re.finditer(pattern, text)]
    assert [item["currentValue"] for item in found] == [version]


# The pages of the kinds, in English and in German: the heading of the section of
# the required checks, and the lines that say whether the kind adds a step of its
# own to the checklist.
KIND_PAGES = {
    "md": (
        "## The checks that a pull request needs",
        "This kind adds these steps:",
        "This kind adds no step of its own.",
    ),
    "de.md": (
        "## Die Prüfungen, die ein Pull Request braucht",
        "Diese Art bringt diese Schritte dazu:",
        "Diese Art bringt keinen eigenen Schritt dazu.",
    ),
}


@pytest.mark.parametrize("language", KIND_PAGES)
@pytest.mark.parametrize("kind", KINDS)
def test_the_page_of_a_kind_names_its_required_checks_and_its_steps(
    projects: dict[str, Path], kind: str, language: str
) -> None:
    settings = Settings.load(projects[kind] / ".github/repository.toml")
    text = (ROOT / f"docs/kinds/{kind}.{language}").read_text(encoding="utf-8")
    checks, some, none = KIND_PAGES[language]
    # The names in code before the colon of each item: the checks themselves, not
    # the files that the item names after them.
    named = set()
    for line in section_of(text, checks).splitlines():
        if line.startswith("- "):
            named.update(re.findall(r"`([^`]+)`", line.split(":", 1)[0]))
    branch = tomllib.loads(
        (projects[kind] / ".github/repository.toml").read_text(encoding="utf-8")
    )["branch"]
    assert named == set(branch["required_checks"])
    # The steps that the checklist adds for the delivery of this kind, each with
    # the link that the checklist shows.
    target = settings.variables.get("PUBLISH_TO", "none")
    source = (ROOT / "blueprint/checklist.py").read_text(encoding="utf-8")
    delivery = re.search(
        rf'\n        "{re.escape(target)}": \((.*?)\n        \),', source, re.S
    )
    # The Chrome Web Store adds two steps of its own: the item and the sign-in.
    store = 2 if target == "chrome-web-store" else 0
    added = (delivery is not None) + (target == "hacs") + store
    if added:
        steps = text.split(f"\n{some}", 1)[1].split("\n## ", 1)[0]
        # A step of two parts, such as the certificate and then the registration of a
        # Nextcloud app, may take an item for each part.
        assert steps.count("\n- ") >= added
        assert (delivery is not None) != bool(store)
        for link in re.findall(r"https://[^\s\"\\]+", delivery[1] if delivery else ""):
            if "{" not in link:
                assert link in steps, link
        for variable in CHROME_WEB_STORE_ITEM + CHROME_WEB_STORE_SIGN_IN:
            assert (f"`{variable}`" in steps) == bool(store), variable
    else:
        assert none in text
        assert some not in text


@pytest.mark.parametrize("kind", KINDS)
def test_only_the_release_app_creates_the_release_tags_of_a_project(
    projects: dict[str, Path], kind: str
) -> None:
    settings = Settings.load(projects[kind] / ".github/repository.toml")
    # The App ID next to the Client ID of the same app, and the name in its address.
    assert settings.variables["RELEASE_APP"] == "dennis-otto-release-automation"
    assert settings.variables["RELEASE_AUTOMATION_CLIENT_ID"] == "Iv23liP9PIEHOV74AiIA"
    assert settings.variables["RELEASE_AUTOMATION_APP_ID"] == "4739928"
    creation = next(
        ruleset
        for ruleset in settings.rulesets
        if ruleset["name"] == "Release tag creation"
    )
    assert creation["rules"] == [{"type": "creation"}]
    assert creation["bypass_actors"] == [
        {"actor_id": 4739928, "actor_type": "Integration", "bypass_mode": "always"}
    ]
    # The blueprint has the same app.
    blueprint = Settings.load(ROOT / ".github/repository.toml")
    assert creation in blueprint.rulesets


def test_every_release_tag_is_created_with_the_token_of_the_release_app() -> None:
    # The only rule with an exception: a tag that the job token of a workflow created
    # would fail the ruleset Release tag creation and stop the release.
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    steps = release.split("\n      - ")
    creating = [
        step
        for step in steps
        if "bash .github/sign-tag.sh" in step or "gh release create" in step
    ]
    # The tag of a release, and that of a beta, which gh release create only finds.
    assert len(creating) == 2
    for step in creating:
        assert "GH_TOKEN: ${{ steps.app.outputs.token }}" in step
        assert "steps.app.outputs.token != ''" in step
    beta = next(step for step in creating if "gh release create" in step)
    assert beta.index('bash .github/sign-tag.sh "v$version"') < beta.index(
        "gh release create"
    )
    assert "--verify-tag" in beta
    # release-please creates no tag: only a release on the tag that a run signed.
    please = next(step for step in steps if "googleapis/release-please-action@" in step)
    assert "skip-github-release: ${{ steps.sign.outputs.signed != 'true' }}" in please
    # The major tag of an action, such as v1, may move and is no release tag.
    assert 'git tag -fa "$MAJOR"' in release
