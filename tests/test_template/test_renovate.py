"""Tests of the template: renovate."""

from __future__ import annotations

import datetime
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any
from xml.etree import ElementTree

import pytest
import workflow_steps
from shared import (
    blueprint_environment,
    git_environment,
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    condition_of,
    job_in,
    parse,
    step_in,
)

import pins
import reference
from blueprint import (
    branches,
    npm_overrides,
)
from blueprint.bot_health import (
    COLLISION,
    CRON,
    NEEDLESS,
    Cron,
)
from blueprint.dependency_release import DAILY
from blueprint.locks import why_renovate_skips
from blueprint.settings import (
    Settings,
)
from test_template.rendering import (
    ANSWERS,
    ISSUE_ASSISTANT_WORKFLOWS,
    KINDS,
    MAKE_SURE,
    NODE,
    OCTO_APP,
    ROOT,
    WAIT_FOR_DOCKER,
    WARM_UP,
    WORKFLOW_TOOLS,
    accepted_dangerous_triggers,
    files_of_the_blueprint,
    files_on_disk,
    matches_glob,
    moved,
    render,
    renovate_rules,
    scheduled_runs_a_week,
    script_of,
    step_named,
    steps_using,
    triggers,
    workflows,
)


@pytest.mark.parametrize("kind", KINDS)
def test_renovate_keeps_every_project_current(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    entry = (project / ".github/renovate.json5").read_text(encoding="utf-8")
    # The project's file extends the blueprint's, so that its own rules come last.
    assert '"local>Dennis-Otto/demo-project//.github/renovate-blueprint.json5"' in entry
    rules = (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    # Vitest and its coverage provider move to a new major version together.
    assert ('groupName: "Vitest"' in rules) == (kind == "cloudflare-worker")
    for setting in (
        'minimumReleaseAge: "7 days"',
        "platformAutomerge: true",
        "minimumReleaseAge: null",
        "copier: { enabled: false }",
        "devcontainer: { enabled: false }",
        '"pre-commit": { enabled: true }',
    ):
        assert setting in rules, setting
    python = kind in ("home-assistant", "github-action", "python-package")
    # Ruff and its pre-commit hook run the same version.
    assert ('matchDepNames: ["ruff", "astral-sh/ruff-pre-commit"]' in rules) == python
    assert ('matchManagers: ["pip-compile", "pep621", "pre-commit"]' in rules) == python
    # The test plugin of Home Assistant, now and then on a beta, moves on its own.
    test_base = 'groupName: "the Home Assistant test base"'
    assert (test_base in rules) == (kind == "home-assistant")
    # The Nextcloud apps get only the releases that run on their oldest PHP.
    assert ('constraintsFiltering: "strict"' in rules) == (kind == "nextcloud-app")
    review = (project / ".github/dependency-review.yml").read_text(encoding="utf-8")
    assert ("- pkg:pypi/regex\n" in review) == (kind == "home-assistant")
    # A tool of the blueprint bot, in every project.
    assert "- pkg:pypi/wcwidth\n" in review
    # The images of the scripts, also in a variable with quotes.
    pattern = re.search(r'^\s*"(\(\?:\^\|.*sha256.*)",$', rules, re.MULTILINE)
    assert pattern
    images = re.compile(json.loads(f'"{pattern[1]}"').replace("(?<", "(?P<"))
    digest = "sha256:" + "0" * 64
    for line in (
        f"  image: ghcr.io/owner/tool:v1.2.3@{digest}",
        f'IMAGE="mcr.microsoft.com/playwright:v1.63.0-noble@{digest}"',
        f"IMAGE=docker.io/library/python:3.14@{digest}",
    ):
        found = images.search(line)
        assert found, line
        assert found["currentDigest"] == digest
    # Dependabot keeps only the Features of the dev container and their lock file.
    dependabot = (project / ".github/dependabot.yml").read_text(encoding="utf-8")
    assert re.findall(r"package-ecosystem: (\S+)", dependabot) == ["devcontainers"]
    settings = (project / ".github/repository.toml").read_text(encoding="utf-8")
    assert "dependabot_security_updates = false" in settings


@pytest.mark.parametrize("kind", KINDS)
def test_the_schedules_of_a_project_start_a_dozen_runs_a_day_at_most(
    projects: dict[str, Path], kind: str
) -> None:
    # Every bot starts from an event, and a schedule is only a safety net, which
    # GitHub runs hours late and often not at all. In a private repository each run is
    # a minute at least of the 2,000 a month of GitHub Free; the hourly release bot and
    # the half-hourly branch bot alone came to 72 runs a day.
    runs = scheduled_runs_a_week(projects[kind])
    assert sum(runs.values()) <= 12 * 7, runs
    assert runs["release.yml"] == 7
    assert runs["update-branches.yml"] == 4 * 7


def test_the_page_of_the_bots_counts_the_runs_of_the_schedules(
    tmp_path: Path, projects: dict[str, Path]
) -> None:
    # An owner of a private repository plans the minutes with these numbers. They said
    # 438 for the blueprint long after its schedules came to 424.
    weeks = [sum(scheduled_runs_a_week(projects[kind]).values()) for kind in KINDS]
    kinds = (min(weeks), max(weeks))
    blueprint = sum(scheduled_runs_a_week(ROOT).values())
    other = render(
        tmp_path / "other",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="generic",
        owner="octo-org",
        renovate_runner="self",
        **OCTO_APP,
    )
    renovate = scheduled_runs_a_week(other)["renovate.yml"]
    for page, (span, own, more) in {
        "bots.md": ("{} to {}", "come to {} runs a week", "| {} more |"),
        "bots.de.md": ("{} bis {}", "auf {} Läufe pro Woche", "| {} zusätzlich |"),
    }.items():
        text = (ROOT / "docs/features" / page).read_text(encoding="utf-8")
        assert text.count(span.format(*kinds)) == 2, (page, kinds)
        assert own.format(blueprint) in text, (page, blueprint)
        assert more.format(renovate) in text, (page, renovate)


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_no_schedule_starts_on_the_full_hour_or_promises_its_time(
    projects: dict[str, Path], project: str
) -> None:
    # GitHub has the most schedules to start on the full hour, and drops runs then.
    # It runs every schedule as it can, at present usually hours late, so no comment
    # promises one: no rate, no clock time and no part of the day (decisions 0033 and
    # 1055).
    root = ROOT if project == "blueprint" else projects[project]
    promise = re.compile(
        r"\b(?:hourly|half-hourly|every (?:hour|half hour|two hours|morning|\d+ minutes)"
        r"|in the night|\d{1,2}:\d{2})\b",
        re.IGNORECASE,
    )
    for name, text in workflows(root).items():
        for line in CRON.findall(text):
            cron = Cron.parse(line)
            assert cron, (name, line)
            assert 0 not in cron.minutes, (name, line)
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            # Templates of the issue assistant, whose comments only it can reword: the
            # "runs every hour" of issue-lifecycle.yml is a follow-up there.
            continue
        # A promise may wrap onto the next line of a comment, so whole blocks count.
        for block in re.findall(r"(?:^[ \t]*#.*\n?)+", text, re.MULTILINE):
            comment = re.sub(r"\s*\n[ \t]*#\s*", " ", block)
            assert not promise.search(comment), (name, comment)


@pytest.mark.parametrize("kind", KINDS)
def test_the_fixers_of_every_project_run_on_main_every_week(
    projects: dict[str, Path], kind: str
) -> None:
    # What no commit changes, such as a new rule of a tool, repairs itself before it
    # fails the next pull request: both checks that keep fixes run at one time, so that
    # one commit of the fix bot holds what they fix.
    project = projects[kind] / ".github/workflows"
    lint, check = (
        CRON.findall((project / name).read_text(encoding="utf-8"))
        for name in ("lint.yml", "ci.yml")
    )
    assert len(lint) == 1
    assert check == lint


# The heavy weekly jobs, whose runs take runners of the account for an hour or longer.
HEAVY_WEEKLY = {
    "codeql.yml",
    "links.yml",
    "mutation.yml",
    "osv-scanner.yml",
    "sbom.yml",
    "scorecard.yml",
}


def schedules(root: Path) -> dict[str, list[str]]:
    """The crons of each workflow of a repository that has a schedule."""
    return {
        name: found
        for name, text in workflows(root).items()
        if (found := CRON.findall(text))
    }


def test_each_repository_of_the_rollout_runs_its_schedules_at_times_of_its_own(
    repositories: Mapping[str, Path],
) -> None:
    # The repositories of an owner share the 20 runners of GitHub Free: with the times
    # of the blueprint in each, the weekly jobs of all of them started within minutes,
    # and the pull requests of every repository waited for an hour behind the mutation
    # tests (decision 0083).
    registry = reference.fleet((ROOT / reference.FLEET).read_text(encoding="utf-8"))
    place = {item.name: item.rollout for item in registry.members}
    place["repo-blueprint"] = 0
    own = schedules(ROOT)
    crons = {"repo-blueprint": own}
    days = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    for name, answers in ANSWERS.items():
        project = repositories[name]
        crons[name] = schedules(project)
        # The guide of a project in Python names the day of its mutation tests.
        contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
        python = answers["project_type"] in (
            "home-assistant",
            "github-action",
            "python-package",
        )
        for line in crons[name]["mutation.yml"] if python else []:
            day = [*days, "Saturday"][int(line.split(" ")[4])]
            assert f"Every {day} the mutation tests" in contributing, name
        for workflow, lines in crons[name].items():
            if workflow in ISSUE_ASSISTANT_WORKFLOWS:
                # The issue assistant's templates, which its check keeps equal to the
                # action's: they move in the issue assistant.
                assert lines == own[workflow], (name, workflow)
            elif workflow in own:
                expected = [moved(line, place[name]) for line in own[workflow]]
                assert lines == expected, (name, workflow)
    # No two repositories share the cron of a workflow of the blueprint, and none starts
    # on the full hour.
    for workflow in set().union(*crons.values()) - ISSUE_ASSISTANT_WORKFLOWS:
        found = [theirs[workflow] for theirs in crons.values() if workflow in theirs]
        assert len(found) == len({tuple(each) for each in found}), workflow
    for name, theirs in crons.items():
        for workflow, lines in theirs.items():
            for line in lines:
                cron = Cron.parse(line)
                assert cron, (name, workflow, line)
                assert 0 not in cron.minutes, (name, workflow, line)
    # The heavy weekly jobs of two repositories never run in the same hour of a day,
    # as long as their slots differ by less than a week: slots 0 to 6, the blueprint
    # and the first six repositories of the registry. From slot 7 on the days repeat
    # 56 minutes later in the same hour (decision 0083).
    assert set(own) >= HEAVY_WEEKLY, "a workflow has another name now"
    taken: dict[tuple[str, str], str] = {}
    for name, theirs in crons.items():
        hours = {
            (line.split(" ")[4], line.split(" ")[1])
            for workflow in HEAVY_WEEKLY & set(theirs)
            for line in theirs[workflow]
        }
        assert hours, name
        for hour in hours:
            first = taken.setdefault(hour, name)
            assert first == name or place[first] % 7 == place[name] % 7, (
                f"{name} (slot {place[name]}) runs a heavy weekly job in the hour"
                f" {hour} of {first} (slot {place[first]}); see decision 0083"
            )
    # The weekly run of the mutation tests takes two runners, a pull request four.
    mutation = load_yaml(
        (ROOT / ".github/workflows/mutation.yml").read_text(encoding="utf-8")
    )
    strategy = mutation["jobs"]["mutation"]["strategy"]
    assert strategy["max-parallel"] == (
        "${{ github.event_name == 'schedule' && 2 || 4 }}"
    )


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_dependabot_merges_as_the_release_app(
    projects: dict[str, Path], project: str
) -> None:
    # A merge that auto-merge does with the token of a workflow starts no workflow, so
    # the release bot and the branch bot waited for their schedules; the merge of the
    # release app starts them at once, as Renovate's does.
    root = ROOT if project == "blueprint" else projects[project]
    text = (root / ".github/workflows/dependabot-automerge.yml").read_text(
        encoding="utf-8"
    )
    # pull_request_target runs on main, the only branch that may use the environment
    # with the private key of the app, and the job checks out nothing.
    assert set(triggers(text)) == {"pull_request_target"}
    job = job_in(text, "auto-merge")
    assert job["environment"] == {"name": "release", "deployment": False}
    # Besides it, only the last job, which starts the bot-health bot after a failure
    # without the environment (decision 0176).
    jobs = parse(text)["jobs"]
    assert set(jobs) == {"auto-merge", "bot-health"}
    assert "environment" not in jobs["bot-health"]
    assert not steps_using(job, "actions/checkout")
    # The check of the release app, the explanation of a token that failed and the
    # merge, besides the waits for Harden-Runner.
    assert (
        len(
            [
                step
                for step in job["steps"]
                if "run" in step
                and step["name"] not in {MAKE_SURE, WARM_UP, WAIT_FOR_DOCKER}
            ]
        )
        == 3
    )
    app = step_in(job, "Create a token of the release app")
    # A token that fails still lets the job's token turn auto-merge on, and says so.
    assert app["continue-on-error"] is True
    explain = step_in(job, "Explain a token of the release app that failed")
    assert condition_of(explain) == "steps.app.outcome == 'failure'"
    assert "::warning title=Release app token failed::" in explain["run"]
    assert '>> "$GITHUB_STEP_SUMMARY"' in explain["run"]
    assert condition_of(app) == "steps.release-app.outputs.ready == 'true'"
    assert app["with"]["client-id"] == "${{ vars.RELEASE_AUTOMATION_CLIENT_ID }}"
    assert app["with"]["private-key"] == "${{ secrets.RELEASE_AUTOMATION_PRIVATE_KEY }}"
    assert {
        key: value
        for key, value in app["with"].items()
        if key.startswith("permission-")
    } == {"permission-contents": "write", "permission-pull-requests": "write"}
    merge = step_in(job, "Enable automatic squash merge")
    # Without the app, the job's own token still turns auto-merge on.
    assert merge["env"]["GH_TOKEN"] == (
        "${{ steps.app.outputs.token || secrets.GITHUB_TOKEN }}"
    )
    assert (
        'gh pr merge --auto --squash --match-head-commit "$PR_HEAD_SHA" "$PR_URL"'
        in merge["run"]
    )
    dangerous = accepted_dangerous_triggers()
    assert "dependabot-automerge.yml" in dangerous


def test_the_release_bot_rebuilds_its_pull_request_for_every_merge_into_its_notes() -> (
    None
):
    # main takes only a pull request that is up to date with it, so a release pull
    # request that only the schedule rebuilt couldn't merge for hours, and its notes
    # would miss what merged since (decision 0033). release-please runs for every push,
    # and rebuilds its pull request for each merge that changes its notes, such as a
    # beta's version or a fix of a vulnerability; a merge that changes nothing that it
    # releases waits for auto-merge or the daily run (decision 0175).
    text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert triggers(text)["push"] == ["    branches: [main]"]
    assert triggers(text)["schedule"] == ['    - cron: "25 2 * * *"']
    rebuild = step_named(
        text, "Have the release pull request rebuilt on the current main"
    )
    assert condition_of(rebuild) == "steps.app.outputs.token != ''"
    assert "skip-github-pull-request" not in text


@pytest.mark.parametrize("kind", KINDS)
def test_a_project_can_release_once_a_day_as_the_blueprint_does(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # #990: the blueprint releases at most once a day; a new repository keeps the
    # maintainer's merge, as before, until it chooses the daily release (decision 0180).
    own = Settings.load(ROOT / ".github/repository.toml")
    assert own.variables["RELEASE_MERGE"] == DAILY
    toml = (projects[kind] / ".github/repository.toml").read_text(encoding="utf-8")
    settings = Settings.load(projects[kind] / ".github/repository.toml")
    assert settings.variables["RELEASE_MERGE"] == "maintainer"

    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/repository.toml").write_text(toml, encoding="utf-8")
    (tmp_path / ".github/repository.project.toml").write_text(
        f'[variables]\nRELEASE_MERGE = "{DAILY}"\n', encoding="utf-8"
    )
    daily = Settings.load(tmp_path / ".github/repository.toml", projects[kind])
    assert daily.variables["RELEASE_MERGE"] == DAILY

    # The release bot of every project reads the variable, and its daily run comes
    # at the hour of the blueprint's, in the minute of the project's slot.
    text = (projects[kind] / ".github/workflows/release.yml").read_text("utf-8")
    merge = step_named(text, "Decide whether the release merges itself")
    assert merge["env"]["RELEASE_MERGE"] == "${{ vars.RELEASE_MERGE }}"
    assert '--merge "$RELEASE_MERGE"' in merge["run"]
    (cron,) = triggers(text)["schedule"]
    assert re.fullmatch(r'    - cron: "\d+ 2 \* \* \*"', cron)
    assert "  workflow_dispatch:" in text


@pytest.mark.parametrize("kind", KINDS)
def test_the_branch_bot_can_start_the_release_bot_of_every_project(
    projects: dict[str, Path], kind: str
) -> None:
    # Once auto-merge is turned on for a release pull request that is behind main, the
    # branch bot starts the release bot by the name of its workflow, which rebuilds the
    # pull request in a run by hand, as in the daily one (decision 0175).
    workflows = projects[kind] / ".github/workflows"
    text = (workflows / branches.RELEASE_WORKFLOW).read_text(encoding="utf-8")
    assert "workflow_dispatch" in triggers(text)
    rebuild = step_named(
        text, "Have the release pull request rebuilt on the current main"
    )
    assert '"$GITHUB_EVENT_NAME" == push' in rebuild["run"]
    # The token of the branch bot's job may start it.
    bot = job_in(
        (workflows / "update-branches.yml").read_text(encoding="utf-8"), "update"
    )
    assert bot["permissions"]["actions"] == "write"


@pytest.mark.parametrize("kind", KINDS)
def test_renovate_holds_mkdocs_below_2_until_every_website_moves(
    projects: dict[str, Path], kind: str
) -> None:
    # MkDocs 2.0 leaves out the plugins and the theme of every website, so a stable
    # 2.0 must not come as a routine pull request before the move that decision 0146
    # plans; the rule names its reason.
    rules = (projects[kind] / ".github/renovate-blueprint.json5").read_text(
        encoding="utf-8"
    )
    rule = re.search(
        r"\{\n((?:\s+//.*\n)+)"
        r'\s+matchDatasources: \["pypi"\],\n'
        r'\s+matchPackageNames: \["mkdocs"\],\n'
        r'\s+allowedVersions: "<2",\n\s+\},',
        rules,
    )
    assert rule
    assert "decision 0146" in rule[1]
    assert "5 May 2027" in rule[1]


def test_the_lock_of_the_websites_stays_on_mkdocs_1_until_the_move() -> None:
    # The lock of the website's tools, which every repository gets, is on MkDocs 1,
    # and decision 0146 plans the move away from it.
    lock = (ROOT / "stacks/docs/requirements-docs.txt").read_text(encoding="utf-8")
    assert re.search(r"^mkdocs==1\.\d+\.\d+ \\$", lock, re.M)
    assert list((ROOT / "docs/decisions").glob("0146-*zensical*.md"))


@pytest.mark.parametrize("kind", KINDS)
def test_renovate_follows_an_action_pinned_to_a_branch_at_once(
    projects: dict[str, Path], kind: str
) -> None:
    # A workflow of the project may still pin an action to a commit of a branch, with
    # the branch in its comment. Renovate looks such a pin up as a github-digest, for
    # which every commit to the branch is a new release: with the week of waiting, a
    # branch that moves every few days would never be followed, and zizmor reports
    # the pin all the while.
    rules = (projects[kind] / ".github/renovate-blueprint.json5").read_text(
        encoding="utf-8"
    )
    rule = re.search(
        r'\{\n(?:\s+//.*\n)+\s+matchManagers: \["github-actions"\],\n'
        r'\s+matchDatasources: \["github-digest"\],\n'
        r"\s+minimumReleaseAge: null,\n"
        r'\s+schedule: \["at any time"\],\n'
        r"\s+automerge: true,\n"
        r'\s+groupName: "the actions that follow a branch",\n\s+\},',
        rules,
    )
    assert rule
    # After the groups of the actions, so that its own group and schedule apply.
    for group in ("the actions", "the actions to a new major version"):
        assert rules.index(f'groupName: "{group}"') < rule.start(), group


def test_renovate_brings_what_every_project_gets_in_few_pull_requests() -> None:
    # Each update that changes the project of every kind runs every leg of the Variants
    # and the update of every repository, twice with the line of the branch bot: 39 pull
    # requests took 158 hours of runners in two weeks (decision 1466).
    own = renovate_rules((ROOT / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = own["packageRules"]
    groups: dict[str, list[dict[str, Any]]] = {}
    for rule in rules:
        groups.setdefault(rule.get("groupName", ""), []).append(rule)
    actions, images, uv = groups[WORKFLOW_TOOLS]
    assert actions["matchManagers"] == ["github-actions"]
    # An action that follows a branch comes from github-digest, at once, on its own.
    assert "github-digest" not in actions["matchDatasources"]
    assert images["matchDatasources"] == ["docker"]
    assert uv["matchDepNames"] == ["uv"]
    # A major version keeps a pull request of its own.
    for rule in (actions, images):
        assert "major" not in rule["matchUpdateTypes"]
    # Renovate runs the tasks of the first update of a branch alone: a group holds only
    # updates that need the same ones, so what pins.py writes stays apart, and so do the
    # tools of npm.
    assert not any("postUpgradeTasks" in rule for rule in groups[WORKFLOW_TOOLS])
    [downloads] = groups["the downloads of the workflows"]
    assert downloads["postUpgradeTasks"]["commands"] == ["python3 pins.py"]
    assert rules.index(downloads) > rules.index(uv)
    documents = groups["the tools of the documents"]
    assert [rule["matchFileNames"] for rule in documents] == [
        [".github/prose/**"],
        [".github/a11y/**"],
    ]
    # Renovate itself comes once a week.
    [renovate] = [rule for rule in rules if "schedule" in rule]
    assert renovate["matchDepNames"] == ["ghcr.io/renovatebot/renovate"]
    assert renovate["schedule"] == ["* 0-11 * * 1"]


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_brings_every_image_without_a_collision(
    projects: dict[str, Path], kind: str
) -> None:
    # ghcr.io and Docker Hub, for an image of more than 1,000 tags, give Renovate no
    # date of a release, and Renovate held an update without a date for good: the
    # images of the compose files got no new version for weeks (#859, decision 0148).
    # An image with a date still waits the week.
    root = ROOT if kind == "blueprint" else projects[kind]
    text = (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    shared = renovate_rules(text)
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    docker = [
        rule
        for rule in [*shared["packageRules"], *own.get("packageRules", [])]
        if rule.get("matchDatasources") == ["docker"]
    ]
    if kind == "blueprint":
        # Its images come with its actions and its uv, but for markdownlint-cli2, whose
        # group is another one (decisions 1111 and 1466).
        assert docker.pop() == {
            "matchDatasources": ["docker"],
            "matchDepNames": ["!davidanson/markdownlint-cli2"],
            "matchUpdateTypes": ["minor", "patch", "digest", "pin", "pinDigest"],
            "groupName": WORKFLOW_TOOLS,
        }
    assert docker == [
        {
            "matchDatasources": ["docker"],
            "minimumReleaseAgeBehaviour": "timestamp-optional",
        },
        # The images of Playwright have no release age at all (decision 0168).
        {
            "matchDatasources": ["docker"],
            "matchPackageNames": [
                "mcr.microsoft.com/playwright",
                "mcr.microsoft.com/playwright/**",
            ],
            "minimumReleaseAge": None,
        },
        {
            "matchDatasources": ["docker"],
            "matchUpdateTypes": ["minor", "patch", "digest", "pin", "pinDigest"],
            "groupName": "the images",
        },
        {
            "matchDatasources": ["docker"],
            "matchUpdateTypes": ["digest", "pinDigest"],
            "group": {
                "branchTopic": "{{{groupSlug}}}-digests",
                "commitMessageTopic": "the digests of {{{groupName}}}",
            },
        },
    ]
    assert "decision 0148" in text
    # The week of waiting stays for an image with a date, and no rule asks for a date
    # again.
    assert shared["minimumReleaseAge"] == "7 days"
    behaviours = [rule for rule in rules if "minimumReleaseAgeBehaviour" in rule]
    assert behaviours == docker[:1]
    assert "minimumReleaseAgeBehaviour" not in shared
    # The new digest of a tag goes into a branch of its own also in a group of the
    # project, which sets no group of its own: in one branch with the new version of
    # the same image, Renovate keeps only one of them.
    assert [rule for rule in rules if "group" in rule] == docker[3:]
    # Renovate logs a collision at the level info, which the issue of its problems,
    # from the warnings alone, would miss.
    # Its warning of every update without a date, which the rule of the images lets
    # pass, is no problem.
    assert shared["logLevelRemap"] == [
        {"matchMessage": COLLISION, "newLogLevel": "warn"},
        {"matchMessage": "/did not have a releaseTimestamp/", "newLogLevel": "info"},
    ]


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_brings_playwright_at_once_like_its_image(
    projects: dict[str, Path], kind: str
) -> None:
    # The images of Playwright come at once, as mcr.microsoft.com gives no date, and
    # hold the browsers of one release, which only its package of the same release
    # starts. With the week for the package alone, Renovate grouped the image of
    # 1.65.2 with the package of 1.65.0, and the update failed in five repositories
    # (#977, decision 0168).
    root = ROOT if kind == "blueprint" else projects[kind]
    text = (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    rules = renovate_rules(text)["packageRules"]
    playwright = [
        rule
        for rule in rules
        if "playwright" in json.dumps(rule.get("matchPackageNames"))
        and "groupName" not in rule
    ]
    assert playwright == [
        {
            "matchDatasources": ["npm", "pypi"],
            "matchPackageNames": ["playwright", "playwright-core", "@playwright/**"],
            "minimumReleaseAge": None,
        },
        {
            "matchDatasources": ["docker"],
            "matchPackageNames": [
                "mcr.microsoft.com/playwright",
                "mcr.microsoft.com/playwright/**",
            ],
            "minimumReleaseAge": None,
        },
    ]
    assert "decision 0168" in text
    # Right after the rule of the images, and no later rule of the blueprint gives the
    # package a week again.
    images = rules.index(
        {
            "matchDatasources": ["docker"],
            "minimumReleaseAgeBehaviour": "timestamp-optional",
        }
    )
    assert rules[images + 1 : images + 3] == playwright
    assert not [rule for rule in rules[images + 3 :] if "minimumReleaseAge" in rule]
    # The accessibility check of the blueprint runs its playwright-core with the
    # Chrome of the runner, beside no image, so its group keeps the week.
    own = renovate_rules((ROOT / ".github/renovate.json5").read_text(encoding="utf-8"))
    assert {
        "matchFileNames": [".github/a11y/**"],
        "matchPackageNames": ["playwright-core"],
        "minimumReleaseAge": "7 days",
    } in own["packageRules"]


def release_age(rules: list[dict[str, Any]], datasource: str, name: str) -> Any:
    # The minimumReleaseAge of a minor update of the package `name`, from the shared
    # rules of Renovate in their order; a rule with a match of another kind, such as
    # of a manager or of a file, is left out.
    age: Any = "7 days"
    for rule in rules:
        matches = {key for key in rule if key.startswith("match")}
        if matches - {"matchDatasources", "matchPackageNames", "matchUpdateTypes"}:
            continue
        if datasource not in rule.get("matchDatasources", [datasource]):
            continue
        if "minor" not in rule.get("matchUpdateTypes", ["minor"]):
            continue
        patterns = rule.get("matchPackageNames", [name])
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            continue
        age = rule.get("minimumReleaseAge", age)
    return age


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_an_update_of_playwright_gives_npm_no_release_age(
    projects: dict[str, Path], kind: str
) -> None:
    # Renovate gives npm the minimumReleaseAge of the first update of a branch as
    # --before. In the group of paperless-sync, the image of Playwright came first
    # with its week, npm found no playwright-core of the same release that old,
    # installed it again without --before and warned of it in every run of Renovate
    # (#998). Every update of such a group comes without the week, so the branch
    # gives npm none, whichever comes first.
    root = ROOT if kind == "blueprint" else projects[kind]
    text = (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    rules = renovate_rules(text)["packageRules"]
    for datasource, name in [
        ("docker", "mcr.microsoft.com/playwright"),
        ("docker", "mcr.microsoft.com/playwright/python"),
        ("npm", "playwright"),
        ("npm", "playwright-core"),
        ("npm", "@playwright/test"),
        ("pypi", "playwright"),
    ]:
        assert release_age(rules, datasource, name) is None, name
    # Every other package keeps its week, an image with a date as well.
    for datasource, name in [
        ("docker", "ghcr.io/paperless-ngx/paperless-ngx"),
        ("docker", "mcr.microsoft.com/devcontainers/python"),
        ("docker", "playwright"),
        ("npm", "axe-core"),
        ("npm", "playwright-extra"),
        ("pypi", "pytest-playwright"),
    ]:
        assert release_age(rules, datasource, name) == "7 days", name
    # The warning of an npm that couldn't keep to the week stays a warning, which
    # reaches the issue "Renovate logs problems": where a branch still has a week,
    # such as the weekly refresh of the lock files, it means that the refresh brings
    # versions younger than that, which the check dependency-review holds.
    remapped = [rule["matchMessage"] for rule in renovate_rules(text)["logLevelRemap"]]
    assert not [message for message in remapped if "before" in message]


def group_of(
    rules: list[dict[str, Any]],
    name: str,
    dep_type: str,
    datasource: str = "npm",
    manager: str = "npm",
    file: str = "package.json",
) -> Any:
    # The groupName of a minor update of the package `name` of the dependency type
    # `dep_type` in `file`, from the rules of Renovate in their order; a rule with a
    # match of another kind, such as of the name of a dependency, is left out.
    group = None
    for rule in rules:
        matches = {key for key in rule if key.startswith("match")}
        known = {"matchManagers", "matchDepTypes", "matchPackageNames"}
        known |= {"matchUpdateTypes", "matchDatasources", "matchFileNames"}
        if matches - known or "groupName" not in rule:
            continue
        if manager not in rule.get("matchManagers", [manager]):
            continue
        if datasource not in rule.get("matchDatasources", [datasource]):
            continue
        if dep_type not in rule.get("matchDepTypes", [dep_type]):
            continue
        if "minor" not in rule.get("matchUpdateTypes", ["minor"]):
            continue
        # As Renovate reads a list of patterns: one with ! must not match, and one
        # without it has to when there are any.
        files = rule.get("matchFileNames", [file])
        wanted = [pattern for pattern in files if not pattern.startswith("!")]
        if wanted and not any(fnmatch.fnmatchcase(file, item) for item in wanted):
            continue
        if any(fnmatch.fnmatchcase(file, item[1:]) for item in files if item[0] == "!"):
            continue
        patterns = rule.get("matchPackageNames", [name])
        if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
            group = rule["groupName"]
    return group


@pytest.mark.parametrize("kind", NODE)
def test_playwright_leaves_the_group_of_the_npm_tools(
    projects: dict[str, Path], kind: str
) -> None:
    # In the group of the npm tools of promptline, Renovate gave npm the week of
    # another tool as --before, npm found no playwright-core 1.66.0 that old and
    # installed every tool again without --before, with a warning (#1278). The
    # packages of Playwright, which come without the week, get a group of their own,
    # whose branch gives npm no --before; every other tool stays in its group.
    text = (projects[kind] / ".github/renovate-blueprint.json5").read_text("utf-8")
    rules = renovate_rules(text)["packageRules"]
    for name in ("playwright", "playwright-core", "@playwright/test"):
        assert group_of(rules, name, "devDependencies") == "Playwright", name
        assert group_of(rules, name, "dependencies") == "Playwright", name
        assert release_age(rules, "npm", name) is None, name
    for name in ("electron", "@biomejs/biome", "playwright-extra"):
        assert group_of(rules, name, "devDependencies") == "the npm tools", name
        assert release_age(rules, "npm", name) == "7 days", name
    # So does the playwright-core of the blueprint's Electron stack, beside the
    # group of the tools of its Node packages.
    own = renovate_rules((ROOT / ".github/renovate.json5").read_text(encoding="utf-8"))
    tools = own["packageRules"].index(
        {
            "matchFileNames": [
                "stacks/node/**",
                "stacks/extension/**",
                "stacks/electron/**",
            ],
            "matchUpdateTypes": ["minor", "patch"],
            "groupName": "the tools of the Node packages",
        }
    )
    assert own["packageRules"][tools + 1] == {
        "matchFileNames": ["stacks/electron/**"],
        "matchPackageNames": ["playwright-core"],
        "matchUpdateTypes": ["minor", "patch"],
        "groupName": "Playwright of the Electron apps",
    }


@pytest.mark.parametrize("kind", KINDS)
def test_an_image_of_playwright_moves_with_the_package_that_drives_it(
    projects: dict[str, Path], kind: str
) -> None:
    # An image holds the browsers of one release, which only the package of the same
    # release starts: in two pull requests, each fails until the other one has merged,
    # so four repositories wrote these groups by hand. Playwright for Python has
    # releases that Node never had, so one group of both would never agree.
    text = (projects[kind] / ".github/renovate-blueprint.json5").read_text("utf-8")
    rules = renovate_rules(text)["packageRules"]

    def image(name: str, file: str = "tests/e2e/run.sh") -> Any:
        return group_of(rules, name, "", "docker", "custom.regex", file)

    def package(name: str, *found: str) -> Any:
        return group_of(rules, name, "devDependencies", *found)

    for name in ("playwright", "playwright-core", "@playwright/test"):
        assert package(name) == "Playwright", name
    assert image("mcr.microsoft.com/playwright") == "Playwright"
    lock = "tests/e2e/requirements-browser.txt"
    python = package("playwright", "pypi", "pip-compile", lock)
    assert python == "Playwright for Python"
    assert image("mcr.microsoft.com/playwright/python") == python
    # The picture of the blueprint comes with the Playwright of the blueprint, and any
    # other image or tool stays in its group.
    social = ".github/social-preview/Dockerfile"
    assert image("mcr.microsoft.com/playwright/python", social) == "the images"
    assert image("ghcr.io/paperless-ngx/paperless-ngx") == "the images"
    assert package("pytest", "pypi", "pip-compile", lock) in (None, "the Python tools")


# It asks Git for the files of the repository, which the copy of the mutation tests
# has none of.
@pytest.mark.mutation_unsafe
def test_renovate_compiles_every_lock_file_for_its_own_python() -> None:
    # Renovate installs pip-tools once per repository and run, for the Python of the
    # first lock file it compiles: the lock files of pip-compile share one Python, and
    # one for another Python is compiled with uv, for a Python with its patch level.
    # So is the one of mutmut, which leaves out the pytest of the project with an
    # option that Renovate allows for uv alone.
    pip_compile = {}
    uv = {}
    tracked = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        env=git_environment(ROOT),
    ).stdout.split("\0")
    for name in tracked:
        if not re.search(r"(^|/)requirements[^/]*\.txt$", name):
            continue
        header = "".join((ROOT / name).read_text(encoding="utf-8").splitlines(True)[:5])
        if found := re.search(
            r"autogenerated by pip-compile with Python (\S+)", header
        ):
            pip_compile[name] = found[1]
            # pip-tools 7.6.1 recorded it by mistake, and Renovate refuses it.
            assert "--no-index" not in header, name
        else:
            command = re.search(
                r"^#    uv pip compile .*--python-version=(\d+\.\d+(?:\.\d+)?) ",
                header,
                re.M,
            )
            assert command, name
            uv[name] = command[1]
    assert len(set(pip_compile.values())) == 1, pip_compile
    assert sorted(uv) == [
        "stacks/home-assistant/requirements-test.txt",
        "stacks/mutation/requirements.txt",
    ]
    copier = (ROOT / "copier.yml").read_text(encoding="utf-8")
    python = re.search(r"stack == 'home-assistant' %\]([\d.]+)\[% else", copier)
    assert python
    assert uv["stacks/home-assistant/requirements-test.txt"].startswith(python[1] + ".")
    # mutmut runs on the Python of each Python project, from the oldest on, which the
    # lock files of pip-compile are for.
    assert uv["stacks/mutation/requirements.txt"] == next(iter(pip_compile.values()))
    # The pinned test plugin makes a Home Assistant that needs a newer Python fail
    # its update, instead of an older Home Assistant being chosen.
    inputs = (ROOT / "stacks/home-assistant/requirements-test.in").read_text(
        encoding="utf-8"
    )
    assert re.search(r"^pytest-homeassistant\[bluetooth\]==\S+$", inputs, re.M)


def test_the_test_plugin_of_home_assistant_names_the_version_of_habluetooth() -> None:
    # The plugin patches habluetooth in every test, and only its extra pins the version
    # that it needs. Without it, home-assistant-bluetooth brings the newest one, and a
    # refresh of the lock file failed every test with habluetooth 10.
    lock = (ROOT / "stacks/home-assistant/requirements-test.txt").read_text("utf-8")
    block = re.search(r"^habluetooth==.*?(?=^\S)", lock, re.M | re.S)
    assert block
    assert "    #   pytest-homeassistant\n" in block[0]


def test_a_home_assistant_integration_tests_with_home_assistants_own_plugin(
    projects: dict[str, Path],
) -> None:
    # pytest-homeassistant-custom-component is retired, and its last release pins
    # Home Assistant 2026.10 with Pillow 12.3.0, whose advisories no update of it
    # would fix; Home Assistant publishes pytest-homeassistant with each of its
    # releases (#933).
    lock = (ROOT / "stacks/home-assistant/requirements-test.txt").read_text("utf-8")
    pins = dict(re.findall(r"^([\w.-]+)==(\S+)", lock, re.M))
    assert "pytest-homeassistant-custom-component" not in pins
    assert pins["pytest-homeassistant"] == pins["homeassistant"]
    assert int(pins["pillow"].split(".")[0]) >= 13
    # The plugins of pytest that scripts/check.sh and pyproject.toml use, which the
    # old plugin brought and the new one doesn't.
    for plugin in (
        "pytest-cov",
        "pytest-timeout",
        "pytest-github-actions-annotate-failures",
        "pytest-xdist",
    ):
        assert plugin in pins, plugin
    for kind in ("home-assistant", "python-package"):
        project = projects[kind]
        pyproject = tomllib.loads((project / "pyproject.toml").read_text("utf-8"))
        addopts = pyproject["tool"]["pytest"]["ini_options"]["addopts"]
        # Home Assistant puts its httpx in place before the plugin of respx may
        # import httpx, as the README of the test plugin asks.
        assert (addopts[-2:] == ["-p", "no:respx"]) == (kind == "home-assistant")
    tests = projects["home-assistant"] / "tests"
    for name in ("test_config_flow.py", "test_init.py"):
        source = (tests / name).read_text(encoding="utf-8")
        assert "from pytest_homeassistant.common import MockConfigEntry" in source
    # The hass of the plugin enables the integrations of custom_components itself.
    conftest = (tests / "conftest.py").read_text(encoding="utf-8")
    assert "enable_custom_integrations" not in conftest
    rules = renovate_rules(
        (projects["home-assistant"] / ".github/renovate-blueprint.json5").read_text(
            encoding="utf-8"
        )
    )
    base = [
        rule
        for rule in rules["packageRules"]
        if rule.get("groupName") == "the Home Assistant test base"
    ]
    assert [rule["matchDepNames"] for rule in base] == [["pytest-homeassistant"]]


# What keeps Renovate from compiling a lock file again, why_renovate_skips, is in
# blueprint/locks.py, which the step Lock files of every repository runs.
def lock_files_of_pip_compile(names: list[str]) -> list[str]:
    """The files that Renovate's pip-compile finds, by its managerFilePatterns."""
    rules = (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    pattern = re.search(
        r'"pip-compile": \{ managerFilePatterns: \["/(.+)/"\] \}', rules
    )
    assert pattern
    found = re.compile(json.loads(f'"{pattern[1]}"'))
    return sorted(name for name in names if found.search(name))


# It asks Git for the files of the repository, which the copy of the mutation tests
# has none of.
@pytest.mark.mutation_unsafe
def test_renovate_reads_every_lock_file_of_the_blueprint() -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
        env=git_environment(ROOT),
    ).stdout.split("\0")
    names = lock_files_of_pip_compile(tracked)

    assert {name: why_renovate_skips(ROOT, name) for name in names} == {
        name: [] for name in names
    }
    # The tools of the blueprint's tests and of every kind of project.
    assert len(names) == 1 + len(list((ROOT / "stacks").glob("*/requirements*.txt")))


@pytest.mark.parametrize("kind", KINDS)
def test_renovate_reads_every_lock_file_of_a_project(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    names = lock_files_of_pip_compile(
        [path.relative_to(project).as_posix() for path in project.rglob("*.txt")]
    )

    assert {name: why_renovate_skips(project, name) for name in names} == {
        name: [] for name in names
    }
    expected = {
        "home-assistant": ["requirements-test.txt"],
        "python-package": ["requirements-dev.txt", "requirements-fuzz.txt"],
        "github-action": ["requirements-dev.txt", "requirements-fuzz.txt"],
    }
    assert names == expected.get(kind, [])


# The project's own blueprint.py checks the rules, in a process of its own.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_renovate_tries_no_fix_of_what_osv_scanner_accepts(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    project = shutil.copytree(projects[kind], tmp_path / kind)
    # Home Assistant pins packages such as Pillow for the tests of every integration,
    # so a new one accepts what the blueprint accepts in stacks/home-assistant/, in the
    # root, where its requirements-test.txt is; a new Cloudflare Worker accepts what
    # the blueprint accepts in stacks/worker/, and a new Electron app what it accepts
    # in stacks/electron/, beside its package-lock.json.
    accepted = project / "osv-scanner.toml"
    stacks = {
        "home-assistant": ("home-assistant", "requirements-test.txt"),
        "cloudflare-worker": ("worker", "package-lock.json"),
        "electron-app": ("electron", "package-lock.json"),
    }
    assert accepted.is_file() == (kind in stacks)
    blueprint = ""
    if accepted.is_file():
        stack, lock = stacks[kind]
        blueprint = (ROOT / f"stacks/{stack}/osv-scanner.toml").read_text("utf-8")
        assert accepted.read_text(encoding="utf-8") == blueprint
        assert (project / lock).is_file()
    # The rules of the blueprint extend those of the project's osv-scanner.toml.
    rules = renovate_rules(
        (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    assert rules["extends"][-1] == (
        "local>Dennis-Otto/demo-project//.github/renovate-accepted.json5"
    )
    preset = renovate_rules(
        (project / ".github/renovate-accepted.json5").read_text(encoding="utf-8")
    )
    names = [rule["matchPackageNames"] for rule in preset["packageRules"]]
    overrides = tomllib.loads(blueprint).get("PackageOverrides", [])
    expected = [[entry["name"]] for entry in overrides]
    assert names == (expected if kind == "home-assistant" else [])
    for rule in preset["packageRules"]:
        assert rule["matchFileNames"] == ["/^[^/]+$/"]
        assert rule["description"].startswith("osv-scanner.toml accepts every")
    # The step of scripts/check.sh passes in the new repository: its rules are those
    # that blueprint.py writes from its osv-scanner.toml.
    subprocess.run(["git", "init", "--quiet", str(project)], check=True)
    result = subprocess.run(
        [sys.executable, ".github/blueprint.py", "advisories"],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# The advisory of picomatch that these files accepted (repo-blueprint#1018) until
# GitHub withdrew it as no security issue (repo-blueprint#1231): an entry for it
# accepts nothing and only keeps the warning of its end alive.
WITHDRAWN = "GHSA-fc5q-39xc-vjpf"


@pytest.mark.parametrize("kind", KINDS)
def test_the_tools_of_the_prose_take_the_acceptances_of_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    # The acceptances beside the lock file of the spelling hint are the blueprint's
    # own, in every kind of project, where OSV-Scanner reads them.
    project = projects[kind]
    accepted = ".github/prose/osv-scanner.toml"
    blueprint = (ROOT / accepted).read_text(encoding="utf-8")
    assert (project / accepted).read_text(encoding="utf-8") == blueprint
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert accepted in owned.splitlines()


# The stacks whose lock files every repository gets in .github/, each beside an equal
# osv-scanner.toml in the blueprint, where its own scan reads it.
GITHUB_STACKS = {
    "stacks/docs/requirements-docs.txt": ".github/docs-requirements.txt",
    "stacks/screenshots/requirements.txt": ".github/screenshots-requirements.txt",
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_tools_in_github_take_the_acceptances_of_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    # OSV-Scanner reads only the osv-scanner.toml in the folder of a lock file
    # (GHSA-rr9w-vmjp-9cg9 of Pillow 13.0.0): the lock files of the website and the
    # screenshot bot of every repository are in .github/, so .github/osv-scanner.toml
    # of every kind is the one of their stacks, which the blueprint keeps equal in
    # both, and an update brings it as a file of the blueprint.
    project = projects[kind]
    accepted = project / ".github/osv-scanner.toml"
    configs = {
        (ROOT / source).with_name("osv-scanner.toml").read_text(encoding="utf-8")
        for source in GITHUB_STACKS
    }
    assert len(configs) == 1
    assert accepted.read_text(encoding="utf-8") in configs
    for source, rendered in GITHUB_STACKS.items():
        assert (project / rendered).read_text(encoding="utf-8") == (
            ROOT / source
        ).read_text(encoding="utf-8")
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert ".github/osv-scanner.toml" in owned.splitlines()


@pytest.mark.parametrize(
    "config",
    [
        "osv-scanner.toml",
        ".github/prose/osv-scanner.toml",
        "stacks/docs/osv-scanner.toml",
        "stacks/screenshots/osv-scanner.toml",
        "stacks/worker/osv-scanner.toml",
        "stacks/electron/osv-scanner.toml",
    ],
)
def test_an_advisory_without_a_fix_is_accepted_alone_and_ends(config: str) -> None:
    # Each entry accepts one advisory, by its id, with its reason and an end at most a
    # month ahead, after which OSV-Scanner reports it again; no version with every
    # advisory, which would write a rule of Renovate that holds back the update that
    # fixes it. A file with only its comments accepts nothing.
    text = (ROOT / config).read_text(encoding="utf-8")
    data = tomllib.loads(text)
    assert set(data) <= {"IgnoredVulns"}
    preset = (ROOT / ".github/renovate-accepted.json5").read_text(encoding="utf-8")
    latest = datetime.date.today() + datetime.timedelta(days=31)
    for entry in data.get("IgnoredVulns", []):
        [end] = {"ignoreUntil", "effectiveUntil"} & set(entry)
        assert set(entry) == {"id", end, "reason"}, entry["id"]
        # TOML gives a date, or a datetime when the end has a time of day.
        until = entry[end]
        if isinstance(until, datetime.datetime):
            until = until.date()
        assert until <= latest, entry["id"]
        assert entry["reason"].strip(), entry["id"]
        assert entry["id"] not in preset
    # An acceptance of an advisory that GitHub withdrew is deleted, not moved.
    assert WITHDRAWN not in text


# The packages of the build of an Electron app whose advisories no version that its
# tools ask for fixes yet (repo-blueprint#1232): tar 7 under electron-builder and
# node-gyp.
ELECTRON_ACCEPTED = ("tar",)


def test_the_build_of_an_electron_app_accepts_advisories_alone_and_for_a_month() -> (
    None
):
    # One advisory per entry, by its id, with its reason and an end at most a month
    # after the day on which its reason found no fix, after which OSV-Scanner reports
    # it again. The ids come from a scan of that day, so the test holds no list of
    # them; no version with every advisory, which would write a rule of Renovate that
    # holds back its fix.
    config = ROOT / "stacks/electron/osv-scanner.toml"
    data = tomllib.loads(config.read_text(encoding="utf-8"))
    assert set(data) == {"IgnoredVulns"}
    entries = data["IgnoredVulns"]
    assert entries
    ids = [entry["id"] for entry in entries]
    assert len(ids) == len(set(ids))
    for entry in entries:
        assert set(entry) == {"id", "ignoreUntil", "reason"}, entry["id"]
        assert re.fullmatch(r"GHSA(-[23456789cfghjmpqrvwx]{4}){3}", entry["id"])
        [day] = re.findall(r"\bon (\d{4}-\d\d-\d\d)\b", entry["reason"])
        written = datetime.date.fromisoformat(day)
        assert written >= datetime.date(2026, 12, 5)
        assert entry["ignoreUntil"] - written <= datetime.timedelta(days=31)
        reason = " ".join(entry["reason"].split())
        named = [name for name in ELECTRON_ACCEPTED if f" {name} " in reason]
        assert len(named) == 1, entry["id"]
        assert "nothing of it reaches a user" in reason
    # The lock file beside it has the packages, as tools of development only, and
    # Renovate holds back none of them.
    lock = json.loads(config.with_name("package-lock.json").read_text("utf-8"))
    preset = (ROOT / ".github/renovate-accepted.json5").read_text(encoding="utf-8")
    for name in ELECTRON_ACCEPTED:
        # Every copy of it, wherever npm puts them; an update may leave none.
        assert all(
            package.get("dev") is True
            for path, package in lock["packages"].items()
            if path.endswith(f"node_modules/{name}")
        ), name
        assert f'"{name}"' not in preset


def test_the_tests_of_home_assistant_accept_only_what_home_assistant_pins() -> None:
    # A version that the test tools of Home Assistant pin (repo-blueprint#1219, orjson
    # 3.13.0), accepted with every advisory for a month at most after the day on
    # which its reason found no fix, is the version that the lock file beside it
    # holds, so that the entry goes with the update that moves it; Renovate tries no
    # fix of it in that folder, and a new integration takes the same rule.
    config = ROOT / "stacks/home-assistant/osv-scanner.toml"
    entries = tomllib.loads(config.read_text(encoding="utf-8")).get(
        "PackageOverrides", []
    )
    lock = config.with_name("requirements-test.txt").read_text(encoding="utf-8")
    preset = renovate_rules(
        (ROOT / ".github/renovate-accepted.json5").read_text(encoding="utf-8")
    )
    rules = {rule["matchPackageNames"][0]: rule for rule in preset["packageRules"]}
    for entry in entries:
        name, version = entry["name"], entry["version"]
        assert set(entry) == {
            "name",
            "version",
            "ecosystem",
            "vulnerability",
            "effectiveUntil",
            "reason",
        }, name
        assert entry["ecosystem"] == "PyPI"
        assert entry["vulnerability"] == {"ignore": True}
        assert re.search(rf"^{re.escape(name)}=={re.escape(version)} ", lock, re.M)
        [day] = set(re.findall(r"\bon (\d{4}-\d\d-\d\d)\b", entry["reason"]))
        written = datetime.date.fromisoformat(day)
        assert entry["effectiveUntil"] - written <= datetime.timedelta(days=31)
        assert "Home Assistant pins" in " ".join(entry["reason"].split())
        rule = rules[name]
        assert rule["matchFileNames"] == ["/^stacks/home-assistant/[^/]+$/"]
        assert rule["matchCurrentVersion"] == f"/^{re.escape(version)}$/"
        assert rule["enabled"] is False


def comment_above(text: str, line: str) -> str:
    """The words of the comment of a .json5 file of Renovate right above the first
    line that the pattern line matches, on one line."""
    lines = text.splitlines()
    end = next(at for at, each in enumerate(lines) if re.search(line, each))
    start = end
    while start and lines[start - 1].lstrip().startswith("//"):
        start -= 1
    return " ".join(
        word for each in lines[start:end] for word in each.lstrip()[2:].split()
    )


# What decides how the weekly refresh of the lock files of a package manager merges.
REFRESH_KEYS = (
    "minimumReleaseAge",
    "automerge",
    "updateNotScheduled",
    "additionalBranchPrefix",
    "statusCheckWhen",
    "postUpgradeTasks",
)


def refresh_of(
    rules: dict[str, Any], own: dict[str, Any], manager: str
) -> dict[str, Any]:
    """What the rules set for the weekly refresh of the lock files of a package
    manager: each rule that could apply to it, the last one with a say."""
    found = {key: rules[key] for key in REFRESH_KEYS if key in rules}
    for rule in [*rules["packageRules"], *own.get("packageRules", [])]:
        # A refresh has no dependency, datasource or version of its own to match.
        about_a_dependency = any(
            key.startswith("match")
            and key not in ("matchUpdateTypes", "matchManagers", "matchFileNames")
            for key in rule
        )
        types = rule.get("matchUpdateTypes", ["lockFileMaintenance"])
        managers = rule.get("matchManagers", [manager])
        if (
            "lockFileMaintenance" in types
            and manager in managers
            and not about_a_dependency
        ):
            found |= {key: rule[key] for key in REFRESH_KEYS if key in rule}
    return found


# The weekly refresh of the lock files of a package manager that keeps it to versions
# at least a week old merges by itself; so does that of Composer, which nothing dates
# (decision 0174), on a branch of its own; any other waits for the maintainer on a
# branch of its own, which the check of the age leaves alone.
MERGES_BY_ITSELF = {
    "minimumReleaseAge": "7 days",
    "automerge": True,
    "updateNotScheduled": False,
    "additionalBranchPrefix": "",
    "statusCheckWhen": {"minimumReleaseAge": "never"},
}


COMPOSER = {
    "minimumReleaseAge": None,
    "automerge": True,
    "updateNotScheduled": False,
    "additionalBranchPrefix": "composer-",
}


WAITS = {
    "minimumReleaseAge": None,
    "automerge": False,
    "updateNotScheduled": False,
    "additionalBranchPrefix": "review-",
}


# The task after every update of npm, which removes an override that the update made
# needless (decision 1112), without its command, which names where blueprint.py is.
# Renovate commits only package.json and package-lock.json of it, in any folder, and
# installs Node with npm, which its image lacks, and Python for blueprint.py.
# Renovate writes a file with every update of the branch for the command, as a list of
# JSON, and names it in RENOVATE_POST_UPGRADE_COMMAND_DATA_FILE: toObject and toJSON are
# helpers of its templates, which leave out a field that an update lacks.
NPM_UPDATES = (
    "[{{#each upgrades}}{{#unless @first}},{{/unless}}{{{toJSON (toObject "
    "'packageFile' packageFile 'depType' depType 'depName' depName "
    "'packageName' packageName 'currentValue' currentValue 'newValue' newValue "
    "'isLockfileUpdate' isLockfileUpdate)}}}{{/each}}]"
)


NPM_OVERRIDES_TASKS = {
    "fileFilters": ["**/package.json", "**/package-lock.json"],
    "executionMode": "branch",
    "installTools": {"node": {}, "python": {}},
    "dataFileTemplate": NPM_UPDATES,
}


def test_the_data_file_of_an_update_of_npm_names_what_the_command_reads() -> None:
    # Each field of an update that blueprint.py reads is a field of Renovate's
    # templates, under its own name, so that the package.json of an update that only
    # moves the lock file goes back to what Git keeps.
    fields = re.findall(r"'(\w+)' (\w+)", NPM_UPDATES)
    assert all(key == value for key, value in fields)
    assert {"packageFile", "depName", "packageName", "isLockfileUpdate"} <= {
        key for key, _ in fields
    }
    # An update as the template writes it, which the command reads.
    update = {key: f"stacks/worker/{key}" for key, _ in fields}
    (read,) = npm_overrides.updates_of(
        json.dumps([update | {"isLockfileUpdate": True}])
    )
    assert read == npm_overrides.Update(
        "stacks/worker/packageFile", "stacks/worker/depName", lock_only=True
    )


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_the_weekly_refresh_of_the_lock_files_merges_by_itself_from_versions_a_week_old(
    projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    # Every package manager refreshes its lock files once a week, in the same window
    # as the other updates.
    assert shared["lockFileMaintenance"] == {
        "enabled": True,
        "schedule": shared["schedule"],
    }
    # npm takes --before= from minimumReleaseAge, and blueprint.py compiles the lock
    # files of pip-compile again, both from versions a week old: their refresh merges
    # by itself. Composer can't keep to that age, and its refresh merges by itself
    # all the same, with no week that would pretend to hold and on a branch of its
    # own, so that it can't take the --before= of npm away in a shared one; any other
    # package manager waits. Renovate builds a refresh anew only in its window, so
    # that what merges is what the checks saw; the branch bot keeps it up to date
    # with main, as Renovate does in its window.
    blueprint = "blueprint.py" if kind == "blueprint" else ".github/blueprint.py"
    # After the refresh of npm, blueprint.py builds each of its lock files again from
    # that of main, so that it takes back no version of main and moves no package
    # that a package.json names (decision 1399), and then, as after every update of
    # npm, removes an override that npm no longer needs, in that order: the tasks of
    # the last rule replace those of the others, as Renovate merges postUpgradeTasks,
    # and Renovate runs each distinct task of the updates of a branch once.
    for manager in ("npm", "pip-compile"):
        refresh = refresh_of(shared, own, manager)
        tasks = refresh.pop("postUpgradeTasks", None)
        assert refresh == MERGES_BY_ITSELF, manager
        assert tasks == (
            {
                "commands": [f"python3 {blueprint} locks --refresh"],
                "fileFilters": ["**/requirements*.txt"],
                "executionMode": "branch",
                "installTools": {"python": {}, "uv": {}},
            }
            if manager == "pip-compile"
            else NPM_OVERRIDES_TASKS
            | {
                "commands": [
                    f"python3 {blueprint} locks --refresh",
                    f"python3 {blueprint} npm-overrides --fix",
                ]
            }
        )
    # Behind main, an update waits for its turn in the line of the branch bot, rather
    # than have Renovate build it anew, with every check, after each merge (decision
    # 1466).
    assert shared["rebaseWhen"] == "conflicted"
    # After the refresh of Composer, blueprint.py builds each composer.lock again from
    # that of main, so that each package that composer.json names waits for its own
    # update, such as a new Psalm (decision 1399).
    composer = refresh_of(shared, own, "composer")
    assert composer.pop("postUpgradeTasks") == {
        "commands": [f"python3 {blueprint} locks --refresh"],
        "fileFilters": ["**/composer.lock"],
        "executionMode": "branch",
        "installTools": {"php": {}, "composer": {}, "python": {}},
    }
    assert composer == COMPOSER
    for manager in ("poetry", "bundler", "gomod"):
        assert refresh_of(shared, own, manager) == WAITS, manager
    # The age of a refresh, and the command after it, are for the refresh alone: the
    # fix of a vulnerability still comes at once and merges on its own. Renovate
    # forces the settings of this block over every rule, its own rangeStrategy for it
    # too, update-lockfile, with which npm install fails with EOVERRIDE for an entry of
    # overrides (#1537): bump writes the fixed version into the manifest instead.
    assert shared["vulnerabilityAlerts"] == {
        "minimumReleaseAge": None,
        "schedule": ["at any time"],
        "automerge": True,
        "rangeStrategy": "bump",
    }
    # The fix of an indirect package keeps the week of the refresh, as the owner
    # decided on 2026-12-12 (decision 1286), and the comments of the rules say so for
    # every runner of Renovate: the top comment, which every runner shares, names no
    # week for pip-compile, whose refresh waits for the maintainer under the Mend
    # Renovate app. GitHub's auto-merge waits for the required checks alone.
    template = blueprint_environment().get_template(
        "template/.github/renovate-blueprint.json5.jinja"
    )
    for runner in ("hub", "self", "mend"):
        text = template.render(
            renovate_runner=runner, owner="octo-org", project_slug="demo-project"
        )
        top = comment_above(text, r"^\{$")
        assert "one to two weeks after its release" in top, runner
        assert "refresh of Composer on the next Monday at any age" in top, runner
        assert "That is intended" in top, runner
        assert "pip-compile" not in top, runner
        assert "once every required check passes" in top, runner
        assert "once every check passes" not in top, runner
        security = comment_above(text, r"^  vulnerabilityAlerts: \{$")
        assert "at once, on any day, in a pull request of its own" in security
        assert "once every required check passes" in security
        assert "keeps the week of the refresh" in security
        assert "raises the range in the manifest" in security
        rule = comment_above(text, r'^      matchManagers: \["npm"')
        assert "The week holds for such a fix" in rule, runner
        assert "one to two weeks after its release" in rule, runner
        assert ("of pip-compile waits with its refresh" in rule) == (runner == "mend")
    # The command after an update of npm changes no version but what an override
    # held, and keeps the lock file to the versions that it had, so it is the one
    # task of every update, and the last one of the refresh.
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    overrides = {
        "matchManagers": ["npm"],
        "postUpgradeTasks": NPM_OVERRIDES_TASKS
        | {"commands": [f"python3 {blueprint} npm-overrides --fix"]},
    }
    assert rules.count(overrides) == 1
    for rule in rules:
        if {"postUpgradeTasks", "statusCheckWhen", "additionalBranchPrefix"} & set(
            rule
        ) and "pins.py" not in str(rule):
            assert rule == overrides or rule["matchUpdateTypes"] == [
                "lockFileMaintenance"
            ], rule
    # The Renovate of the blueprint, which runs for every repository of its owner,
    # runs the command of the refresh and the one of the overrides of npm, and no
    # other of blueprint.py: every command of a task matches exactly one entry of
    # allowedCommands.
    bot = renovate_rules(
        (ROOT / ".github/renovate-global.json5").read_text(encoding="utf-8")
    )
    command = f"python3 {blueprint} locks --refresh"
    allowed = [rule for rule in bot["allowedCommands"] if re.search(rule, command)]
    assert allowed == [r"^python3 (?:\.github/)?blueprint\.py locks --refresh$"]
    assert not re.search(allowed[0], f"python3 {blueprint} locks --fix")
    for rule in rules:
        for task in rule.get("postUpgradeTasks", {}).get("commands", []):
            matches = [
                entry for entry in bot["allowedCommands"] if re.search(entry, task)
            ]
            assert len(matches) == 1, task
    command = f"python3 {blueprint} npm-overrides --fix"
    assert [entry for entry in bot["allowedCommands"] if re.search(entry, command)] == [
        r"^python3 (?:\.github/)?blueprint\.py npm-overrides --fix$"
    ]
    for other in ("npm-overrides", "npm-overrides --fix --other", "pins.py"):
        assert not re.search(bot["allowedCommands"][1], f"python3 {blueprint} {other}")
    # The check dependency-review holds a refresh that merges by itself when a version
    # younger than a week comes anyway, on the branches that Renovate names it, alone
    # or in a group, and names the versions of Composer that nothing dates; one that
    # waits begins with review- and stays out.
    review = job_in(
        (root / ".github/workflows/quick-checks.yml").read_text(encoding="utf-8"),
        "dependency-review",
    )
    age = step_in(review, "age")
    branches = re.findall(r"startsWith\(github\.head_ref, '([^']+)'\)", age["if"])
    assert branches == [
        "renovate/lock-file-maintenance",
        "renovate/pip-compile-refresh",
        f"renovate/{COMPOSER['additionalBranchPrefix']}lock-file-maintenance",
    ]
    assert not any(
        f"renovate/{WAITS['additionalBranchPrefix']}".startswith(branch)
        for branch in branches
    )
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository"
        in age["if"]
    )
    assert age["run"].endswith('python3 "$script" locks --age HEAD^1\n')
    # The merge of the pull request with its parents, the first of which is its base.
    [checkout] = steps_using(review, "actions/checkout")
    assert checkout["with"]["fetch-depth"] == 2


def test_the_bot_health_bot_knows_each_refresh_whose_empty_commit_needs_nothing() -> (
    None
):
    # The empty commit of a weekly refresh after which locks --refresh took every
    # version back to that of main needs nothing (decision 1130): on the branch of
    # the refresh of pip-compile, npm and Composer, in every repository, and on each
    # group of the blueprint's own rules that refreshes the lock files of its files
    # alone. The rules of every repository are those of the blueprint; the test of the
    # weekly refresh above checks the command after each.
    shared = renovate_rules(
        (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((ROOT / ".github/renovate.json5").read_text(encoding="utf-8"))
    branches = {
        # Renovate's branchTopic of the refresh of pip-compile.
        "pip-compile": "renovate/pip-compile-refresh",
        **{
            manager: f"renovate/{refresh_of(shared, own, manager)['additionalBranchPrefix']}"
            "lock-file-maintenance"
            for manager in ("npm", "composer")
        },
    }
    assert [needless.branch for needless in NEEDLESS if not needless.repository] == [
        branches["pip-compile"],
        branches["npm"],
        branches["composer"],
    ]
    # A group takes the refresh of the files that it matches, as Renovate names its
    # branch from the slug of its name, when the rule asks for no kind of update and
    # names no dependency; in the blueprint, those of pip-compile and npm alone.
    # Two rules can name one group, such as the tools of the documents.
    groups = {
        f"renovate/lock-file-maintenance-{rule['groupName'].replace(' ', '-')}"
        for rule in own["packageRules"]
        if "groupName" in rule
        and {key for key in rule if key.startswith("match")} == {"matchFileNames"}
    }
    assert sorted(
        needless.branch
        for needless in NEEDLESS
        if needless.repository == "Dennis-Otto/repo-blueprint"
    ) == sorted(groups)
    assert {needless.message for needless in NEEDLESS} == {
        "Detected empty commit - aborting git push"
    }


OVERRIDES_REPLACE = {
    "matchManagers": ["npm"],
    "matchDepTypes": ["overrides"],
    "rangeStrategy": "replace",
}


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_an_override_of_npm_moves_only_when_a_version_leaves_its_range(
    projects: dict[str, Path], kind: str
) -> None:
    # Renovate updates the lock file alone with npm install <name>@<version>, which
    # npm refuses with EOVERRIDE for a package that an override names, so that the
    # branch never comes (Dennis-Otto/promptline, renovate/tar-8.x-lockfile, #1335).
    # A version inside the range comes with the weekly refresh instead, a week old;
    # one outside it replaces the range. Every kind has the rule, since a package.json
    # with overrides can sit in any of them, such as that of a tool in a subfolder.
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    assert rules.count(OVERRIDES_REPLACE) == 1
    assert "rangeStrategy" not in shared
    assert "rangeStrategy" not in own
    # No later rule sets another strategy for npm.
    later = rules[rules.index(OVERRIDES_REPLACE) + 1 :]
    assert not [rule for rule in later if "rangeStrategy" in rule]
    # So does the Renovate of every runner.
    template = blueprint_environment().get_template(
        "template/.github/renovate-blueprint.json5.jinja"
    )
    for runner in ("hub", "self", "mend"):
        text = template.render(
            renovate_runner=runner, owner="octo-org", project_slug="demo-project"
        )
        assert renovate_rules(text)["packageRules"].count(OVERRIDES_REPLACE) == 1
        rule = text.split('      matchDepTypes: ["overrides"]')[0].rsplit("{", 1)[1]
        assert "conflicts with direct dependency" in rule, runner


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_commits_no_file_that_composer_installs(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    files = files_of_the_blueprint() if kind == "blueprint" else files_on_disk(root)
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    filters = [
        pattern
        for rule in [shared, *shared["packageRules"], *own.get("packageRules", [])]
        for pattern in rule.get("postUpgradeTasks", {}).get("fileFilters", [])
    ]
    assert "**/package.json" in filters
    # Renovate takes a file when any entry matches it, each with minimatch on its own:
    # a negation such as !**/vendor/** matches every file outside vendor/.
    assert not [pattern for pattern in filters if pattern.startswith("!")]
    # Composer's update in Renovate's checkout installs into the vendor/ beside each
    # composer.json, and a refresh that ends without a commit leaves it for the next
    # branch, whose task commits every file that git shows as new and that no
    # .gitignore names (decision 1112). Its files are never made here: git answers for
    # paths that don't exist, by the .gitignore files alone in a repository of their
    # own, without the exclude file of this checkout or of the machine.
    installed = [
        (PurePosixPath(name).parent / "vendor/acme/tool" / leaf).as_posix()
        for name in files
        if PurePosixPath(name).name == "composer.json"
        for leaf in ("package.json", "package-lock.json", "requirements.txt")
    ]
    assert bool(installed) == (kind in ("blueprint", "nextcloud-app"))
    ignores = tmp_path / "ignores"
    for name in files:
        if PurePosixPath(name).name == ".gitignore":
            (ignores / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, ignores / name)
    subprocess.run(["git", "init", "--quiet", str(ignores)], check=True)
    # Separated by NUL, which no line end of Windows changes.
    answer = subprocess.run(
        [
            "git",
            *("-c", "core.excludesFile="),
            *("check-ignore", "--no-index", "--stdin", "-z"),
        ],
        cwd=ignores,
        input="".join(f"{path}\0" for path in installed).encode(),
        capture_output=True,
    )
    # 0 when it ignores a path, 1 when none.
    assert answer.returncode in (0, 1), answer.stderr
    ignored = set(answer.stdout.decode().split("\0"))
    for path in installed:
        assert path in ignored or not any(
            matches_glob(pattern, path) for pattern in filters
        ), path


def test_the_mend_app_keeps_npm_alone_to_versions_a_week_old(tmp_path: Path) -> None:
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        renovate_runner="mend",
    )

    shared = renovate_rules(
        (project / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules(
        (project / ".github/renovate.json5").read_text(encoding="utf-8")
    )
    # The Mend Renovate app runs no command of the blueprint, so the refresh of
    # pip-compile waits for the maintainer; npm takes --before= from Renovate itself.
    # Composer needs no command, so its refresh merges by itself there too.
    assert refresh_of(shared, own, "npm") == MERGES_BY_ITSELF
    assert refresh_of(shared, own, "pip-compile") == WAITS
    assert refresh_of(shared, own, "composer") == COMPOSER
    assert "postUpgradeTasks" not in str(shared)


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_every_update_of_renovate_merges_by_itself_a_major_one_too(
    projects: dict[str, Path], kind: str
) -> None:
    # The checks are the gate, not the kind of the update: a major update merges once
    # every check passes, and one whose checks fail stays open and shows the failure
    # (decision 0150). It still waits its week, as every other update does.
    root = ROOT if kind == "blueprint" else projects[kind]
    text = (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    shared = renovate_rules(text)
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    assert rules[0] == {
        "matchUpdateTypes": ["major", "minor", "patch", "digest", "pin", "pinDigest"],
        "automerge": True,
    }
    assert shared["minimumReleaseAge"] == "7 days"
    # No later rule holds an update back for a person again, neither one of a package
    # manager nor that of the requirements of a Home Assistant integration, which the
    # check home-assistant installs beside the oldest Home Assistant. Only a refresh
    # of the lock files may wait.
    assert not [
        rule
        for rule in rules
        if rule.get("automerge") is False
        and rule.get("matchUpdateTypes") != ["lockFileMaintenance"]
    ]
    assert "a major update waits" not in text
    # GitHub merges it once every required check passes, as main takes it, squashed; a
    # version younger than its week gets no pull request; and the advisories of OSV
    # bring a fix at once besides those of GitHub.
    how = {
        "platformAutomerge": True,
        "automergeType": "pr",
        "automergeStrategy": "squash",
        "internalChecksFilter": "strict",
        "osvVulnerabilityAlerts": True,
    }
    assert {key: shared.get(key) for key in how} == how
    assert not set(how) & set(own)


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_keeps_no_dependency_dashboard_and_the_whole_monday(
    projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    # No issue stays open for Renovate, so that a repository can have none: what
    # waits for the maintainer is a pull request. Renovate closes the dashboard that
    # an earlier release kept open only by its exact title, which therefore stays.
    # Since Renovate 44.232.0 both are one object, and its check of the configuration
    # fails on the two settings of before (#962).
    assert {
        key: value
        for key, value in shared.items()
        if key.startswith("dependencyDashboard")
    } == {"dependencyDashboard": {"enabled": False, "title": "Dependency dashboard"}}
    assert not any(key.startswith("dependencyDashboard") for key in own)
    # A rule that asks for the approval of the dashboard would open it again.
    assert "DashboardApproval" not in json.dumps([shared, own])
    labels = tomllib.loads((root / ".github/labels.toml").read_text(encoding="utf-8"))
    assert "dependencies" in {label["name"] for label in labels["label"]}
    # GitHub starts the scheduled runs of the bot every two hours only roughly and
    # skips some: in the week of 2026-10-05, one run fell into the window of 00:00 to
    # 06:59 of Monday. The whole Monday has a dozen; fixes of vulnerabilities come at
    # any time.
    assert shared["schedule"] == ["* * * * 1"]
    assert shared["lockFileMaintenance"]["schedule"] == ["* * * * 1"]
    assert shared["vulnerabilityAlerts"]["schedule"] == ["at any time"]
    assert "schedule" not in own


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_raises_no_constraint_of_its_configuration(
    projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    # Renovate's manager renovate-config makes each constraint of a tool in
    # .github/renovate.json5 a dependency of the type tool-constraint and raises it,
    # as it raised the PHP of stacks/php/ to 8.5.* (#329) and 8.6.* (#1188). The
    # constraint names the PHP, Python or Node that the tools run on and that
    # Renovate filters the updates by, so it moves by hand only (#1202).
    off = {
        "matchManagers": ["renovate-config"],
        "matchDepTypes": ["tool-constraint"],
        "enabled": False,
    }
    rules = shared["packageRules"]
    assert rules.count(off) == 1
    # No later rule, and none of the project's own, switches the updates on again: a
    # rule that may match the manager, the type and a file of Renovate's
    # configuration.
    for rule in [*rules[rules.index(off) + 1 :], *own.get("packageRules", [])]:
        if (
            "renovate-config" in rule.get("matchManagers", ["renovate-config"])
            and "tool-constraint" in rule.get("matchDepTypes", ["tool-constraint"])
            and "renovate" in " ".join(rule.get("matchFileNames", ["renovate"]))
        ):
            assert rule.get("enabled") is not True, rule


def comes(rules: list[dict[str, Any]], **update: str) -> bool:
    """Whether the rules of Renovate let an update come: the last rule that matches it
    and says so. The update has its value for each match, such as matchManagers; a rule
    that asks for a match that it lacks says nothing about it."""
    enabled = True
    for rule in rules:
        asked = {key: rule[key] for key in rule if key.startswith("match")}
        if all(
            key in update
            and any(fnmatch.fnmatchcase(update[key], pattern) for pattern in patterns)
            for key, patterns in asked.items()
        ):
            enabled = rule.get("enabled", enabled)
    return enabled


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_moves_no_version_that_follows_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    # The Python, Node and PHP that the workflows set up, their runners and the image of
    # the dev container move with the blueprint: Renovate would move them in each
    # repository apart, in files that the next update of the blueprint writes.
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    workflow = {
        "matchManagers": "github-actions",
        "matchFileNames": ".github/workflows/ci.yml",
        "matchUpdateTypes": "minor",
    }
    for datasource, dep_type, name in (
        ("python-version", "uses-with", "python"),
        ("node-version", "uses-with", "node"),
        ("github-releases", "uses-with", "php"),
        ("github-runners", "github-runner", "ubuntu"),
    ):
        assert not comes(
            rules,
            **workflow,
            matchDatasources=datasource,
            matchDepTypes=dep_type,
            matchDepNames=name,
            matchPackageNames=name,
        ), name
    container = {
        "matchManagers": "dockerfile",
        "matchDatasources": "docker",
        "matchDepTypes": "final",
        "matchDepNames": "mcr.microsoft.com/devcontainers/python",
        "matchPackageNames": "mcr.microsoft.com/devcontainers/python",
        "matchFileNames": ".devcontainer/Dockerfile",
    }
    for update in ("major", "minor", "patch"):
        assert not comes(rules, **container, matchUpdateTypes=update), update
    # The action that sets one of them up moves, and so does the digest of the image.
    assert comes(
        rules,
        **workflow,
        matchDatasources="github-tags",
        matchDepTypes="action",
        matchDepNames="actions/setup-python",
        matchPackageNames="actions/setup-python",
    )
    assert comes(rules, **container, matchUpdateTypes="digest")


# The rules of config:recommended that decide the type of Renovate's commits, from
# :semanticPrefixFixDepsChoreOthers of Renovate 44: fix(deps) for the dependencies of
# npm and the require of Composer only, chore(deps) for everything else.
RECOMMENDED_COMMIT_TYPES = [
    {"matchPackageNames": ["*"], "semanticCommitType": "chore"},
    {"matchDepTypes": ["dependencies", "require"], "semanticCommitType": "fix"},
]


# An update of what the users of each kind of project run: its manager, its type of
# dependency, and its file.
WHAT_THE_USERS_RUN = {
    "home-assistant": [
        ("homeassistant-manifest", "", "custom_components/demo/manifest.json")
    ],
    "nextcloud-app": [("composer", "require", "composer.json")],
    "github-action": [
        ("github-actions", "action", "action.yml"),
        ("pep621", "project.dependencies", "pyproject.toml"),
    ],
    "python-package": [("pep621", "project.dependencies", "pyproject.toml")],
    "node-package": [("npm", "dependencies", "package.json")],
    "chrome-extension": [("npm", "dependencies", "package.json")],
    "electron-app": [("npm", "dependencies", "package.json")],
    "cloudflare-worker": [("npm", "dependencies", "package.json")],
    "container": [("dockerfile", "final", "Dockerfile")],
    "generic": [],
}


# Updates of the tools of every kind, and of each kind's own.
THE_TOOLS = [
    ("github-actions", "action", ".github/workflows/ci.yml"),
    ("custom.regex", "", ".github/workflows/docs.yml"),
    ("custom.regex", "", "scripts/diagrams.sh"),
    ("custom.regex", "", "scripts/markdownlint.sh"),
    ("pip-compile", "", ".github/docs-requirements.txt"),
    ("dockerfile", "final", ".devcontainer/Dockerfile"),
    ("dockerfile", "final", ".github/social-preview/Dockerfile"),
    ("npm", "devDependencies", ".github/prose/package.json"),
    ("npm", "devDependencies", ".github/a11y/package.json"),
    ("custom.regex", "", ".github/mkdocs-blueprint-pins.toml"),
    ("pre-commit", "repository", ".pre-commit-config.yaml"),
]


THE_TOOLS_OF_A_KIND = {
    "home-assistant": [("pip-compile", "", "requirements-test.txt")],
    "nextcloud-app": [("composer", "require-dev", "composer.json")],
    "github-action": [("pip-compile", "", "requirements-dev.txt")],
    "python-package": [
        ("pip-compile", "", "requirements-dev.txt"),
        ("pep621", "dependency-groups", "pyproject.toml"),
    ],
    "node-package": [("npm", "devDependencies", "package.json")],
    "chrome-extension": [("npm", "devDependencies", "package.json")],
    "electron-app": [("npm", "devDependencies", "package.json")],
    "cloudflare-worker": [("npm", "devDependencies", "package.json")],
    "container": [],
    "generic": [],
}


def commit_type(
    rules: list[dict[str, Any]], manager: str, dep_type: str, file: str
) -> str | None:
    """The type of Renovate's commit of an update: the last rule that matches it."""
    found = None
    for rule in rules:
        if "semanticCommitType" not in rule:
            continue
        conditions = {key for key in rule if key.startswith("match")}
        # A rule on anything else needs a case here first.
        assert conditions <= {
            "matchPackageNames",
            "matchManagers",
            "matchDepTypes",
            "matchFileNames",
        }, rule
        if (
            rule.get("matchPackageNames", ["*"]) == ["*"]
            and manager in rule.get("matchManagers", [manager])
            and dep_type in rule.get("matchDepTypes", [dep_type])
            and any(
                fnmatch.fnmatchcase(file, name)
                for name in rule.get("matchFileNames", [file])
            )
        ):
            found = rule["semanticCommitType"]
    return found


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_updates_of_what_the_users_run_lead_to_a_patch_release(
    projects: dict[str, Path], kind: str
) -> None:
    # The title of the squashed commit decides the release: fix(deps) leads to a patch
    # release, chore(deps) to none. config:recommended commits only the dependencies
    # of npm and Composer as fix, so the requirements of a Home Assistant integration,
    # the dependencies of a Python package, the actions of an action and the base
    # images of a container never reached their users.
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    assert shared["extends"][:2] == ["config:recommended", ":semanticCommits"]
    rules = [
        *RECOMMENDED_COMMIT_TYPES,
        *shared["packageRules"],
        *own.get("packageRules", []),
    ]
    if kind == "blueprint":
        # What every repository gets from the blueprint is what its users run, apart
        # from the tools of the blueprint's own tests.
        for update in [
            *THE_TOOLS,
            ("pip-compile", "", "stacks/python/requirements-dev.txt"),
            ("pep621", "dependency-groups", "pyproject.toml"),
        ]:
            assert commit_type(rules, *update) == "fix", update
        assert commit_type(rules, "pip-compile", "", "requirements-dev.txt") == "chore"
        return
    for update in WHAT_THE_USERS_RUN[kind]:
        assert commit_type(rules, *update) == "fix", update
    for update in [*THE_TOOLS, *THE_TOOLS_OF_A_KIND[kind]]:
        assert commit_type(rules, *update) == "chore", update


# A version pinned in a workflow or a script: NAME_VERSION: 1.2.3, or version=1.2.3.
PINNED_VERSION = re.compile(
    r'^[ \t]*(?:[A-Z][A-Z0-9_]*_VERSION: |version=)"?v?\d', re.MULTILINE
)


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_finds_every_version_that_a_workflow_or_script_pins(
    projects: dict[str, Path], kind: str
) -> None:
    # A version without its line "# renovate:" stays where it is for good, as gitsign
    # and Infection did: their pins in YAML had none, and Renovate's pattern knew only
    # YAML, not the shell of .github/sign-tag.sh.
    root = ROOT if kind == "blueprint" else projects[kind]
    rules = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    patterns = [
        re.compile(pattern.replace("(?<", "(?P<"))
        for manager in rules["customManagers"]
        if "datasourceTemplate" not in manager
        for pattern in manager["matchStrings"]
    ]
    files = [
        path
        for folder in (".github/workflows/*.yml", ".github/*.sh", "scripts/*.sh")
        for path in sorted(root.glob(folder))
    ]
    pinned = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        found = {
            match.end("currentValue"): match
            for pattern in patterns
            for match in pattern.finditer(text)
        }
        for line in PINNED_VERSION.finditer(text):
            end = text.index("\n", line.start())
            match = found.get(end) or found.get(end - 1)
            assert match, f"{path.name}: {text[line.start() : end].strip()}"
            assert match["datasource"] == "github-releases", path.name
            # The version as the files use it, without the v of the tag.
            assert re.fullmatch(r"\d+(\.\d+)+", match["currentValue"]), path.name
            tag = match["extractVersion"]
            # lychee tags its releases lychee-v1.2.3.
            tags = ("^lychee-v(?<version>.+)$",) if path.name == "lychee.sh" else ()
            assert tag in (None, "^v(?<version>.+)$", *tags), path.name
            pinned += 1
    # gitsign in sign-tag.sh and verify-release.yml, krankerl and Nextcloud in the
    # release of a Nextcloud app and syft for its SBOMs and the weekly one, which every
    # kind has, krankerl in the checks of a Nextcloud app too, Infection in the mutation
    # tests, and lychee in the check of the links and gitleaks in the secret scan of
    # every kind.
    assert pinned == {
        "blueprint": 10,
        "nextcloud-app": 10,
        "home-assistant": 9,
        "github-action": 9,
        "python-package": 9,
    }.get(kind, 8)


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_the_downloads_of_the_workflows_follow_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    # The workflows and the scripts of .github belong to the blueprint, which moves the
    # tools they download together with their sha256; the next release brings both to
    # every repository. A repository's own Renovate would move only the version, and
    # the download would fail its checksum in the next release.
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    # Mermaid is the download of the hooks of the websites, which its own rule moves.
    downloads = set(pins.load_record(ROOT)) - {"mermaid"}
    enabled, tasks = True, None
    for rule in [*shared["packageRules"], *own.get("packageRules", [])]:
        if downloads & set(rule.get("matchDepNames", [])):
            assert set(rule["matchDepNames"]) == downloads
            assert rule["matchManagers"] == ["custom.regex"]
            assert rule["matchFileNames"] == [
                ".github/workflows/**",
                ".github/sign-tag.sh",
                ".github/lychee.sh",
                ".github/gitleaks.sh",
            ]
            enabled = rule["enabled"]
            tasks = rule.get("postUpgradeTasks", tasks)
    assert enabled is (kind == "blueprint")
    if kind != "blueprint":
        assert tasks is None
        assert not (root / "pins.py").exists()
        assert not (root / pins.RECORD).exists()
        return
    # After Renovate moved a version, pins.py writes its sha256, and Renovate commits
    # the files it changed; the bot allows that one command and no other.
    assert tasks == {
        "commands": ["python3 pins.py"],
        "fileFilters": [
            pins.RECORD,
            ".github/sign-tag.sh",
            ".github/lychee.sh",
            ".github/gitleaks.sh",
            ".github/workflows/*.yml",
        ],
        "executionMode": "branch",
        # The image of Renovate has no Python of its own: the task installs it.
        "installTools": {"python": {}},
    }
    # The same for Mermaid, which the hooks of every website check by its sha256 in
    # the pins of the websites, and which only the blueprint moves.
    (mermaid,) = [
        rule for rule in own["packageRules"] if rule.get("matchDepNames") == ["mermaid"]
    ]
    assert mermaid["postUpgradeTasks"] == {
        "commands": ["python3 pins.py"],
        "fileFilters": [pins.RECORD, ".github/mkdocs-blueprint-pins.toml"],
        "executionMode": "branch",
        "installTools": {"python": {}},
    }
    bot = renovate_rules(
        (ROOT / ".github/renovate-global.json5").read_text(encoding="utf-8")
    )
    # Besides the command of the weekly refresh of the lock files and the one that
    # removes a needless override of npm, which every repository has.
    assert bot["allowedCommands"] == [
        r"^python3 (?:\.github/)?blueprint\.py locks --refresh$",
        r"^python3 (?:\.github/)?blueprint\.py npm-overrides --fix$",
        r"^python3 pins\.py$",
    ]
    assert [
        allowed
        for command in tasks["commands"]
        for allowed in bot["allowedCommands"]
        if re.search(allowed, command)
    ] == [r"^python3 pins\.py$"]
    assert "allowShellExecutorForPostUpgradeCommands" not in bot
    for pin in pins.find_pins(ROOT):
        rule = mermaid if pin.dep == "mermaid" else {"postUpgradeTasks": tasks}
        filters = rule["postUpgradeTasks"]["fileFilters"]
        assert any(fnmatch.fnmatchcase(pin.path, name) for name in filters)


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_moves_the_image_of_markdownlint_in_one_group_and_names_no_action(
    projects: dict[str, Path], kind: str
) -> None:
    # The check lint, scripts/markdownlint.sh and the Variants workflow run one image
    # of markdownlint-cli2, which moves in all of them in one pull request of its own,
    # after the groups of the actions and of the images; no rule names the action that
    # the check lint ran before, whose version moved apart from the image (#1111).
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    image = "davidanson/markdownlint-cli2"
    assert not [
        rule
        for rule in rules
        if any(
            "markdownlint-cli2-action" in name for name in rule.get("matchDepNames", [])
        )
    ]
    grouped = [
        index
        for index, rule in enumerate(rules)
        if image in rule.get("matchDepNames", [])
    ]
    assert rules[grouped[0]] == {
        "matchDepNames": [image],
        "groupName": "markdownlint-cli2",
        "separateMajorMinor": False,
    }
    for group in ("the actions", "the actions to a new major version", "the images"):
        (index,) = [i for i, rule in enumerate(rules) if rule.get("groupName") == group]
        assert index < grouped[0], group
    # No later rule names another group for it, nor a task after its update.
    assert not [
        rule
        for rule in rules[grouped[0] + 1 :]
        if image in rule.get("matchDepNames", [])
        and ({"groupName", "group", "postUpgradeTasks"} & set(rule))
    ]
    # The name is that of the image that the custom manager of the images finds.
    lint = (root / ".github/workflows/lint.yml").read_text(encoding="utf-8")
    assert f"MARKDOWNLINT: {image}:v" in lint
    script = (root / "scripts/markdownlint.sh").read_text(encoding="utf-8")
    assert f'image="{image}:v' in script


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_renovate_leaves_the_issue_assistant_to_the_sync_bot(
    projects: dict[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    rules = [*shared["packageRules"], *own.get("packageRules", [])]
    # A pin that moved alone would fail the check issue-assistant, which compares the
    # workflows with the templates of the pinned release; the sync bot of the blueprint
    # moves both together. No later rule turns the updates on again.
    action = "Dennis-Otto/issue-assistant"
    off = [
        index
        for index, rule in enumerate(rules)
        if action in rule.get("matchDepNames", [])
    ]
    assert len(off) == 1
    assert rules[off[0]] == {
        "matchManagers": ["github-actions"],
        "matchDepNames": [action],
        "enabled": False,
    }

    def about_the_action(rule: dict[str, Any]) -> bool:
        names = rule.get("matchDepNames")
        managers = rule.get("matchManagers")
        files = rule.get("matchFileNames")
        return (
            (names is None or action in names)
            and (managers is None or "github-actions" in managers)
            and (
                files is None
                or any(
                    name == "**" or name.startswith(".github/workflows")
                    for name in files
                )
            )
        )

    assert not any(
        rule.get("enabled") and about_the_action(rule) for rule in rules[off[0] + 1 :]
    )
    # The sync bot is the blueprint's alone: a repository gets the release with the
    # update of the blueprint.
    if kind != "blueprint":
        assert not (root / ".github/workflows/sync-issue-assistant.yml").exists()
        assert not (root / "sync_issue_assistant.py").exists()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("log", "status", "errors"),
    [
        (
            [
                {
                    "level": 30,
                    "msg": "Extracted dependencies",
                    "sources": {
                        "requirements.in": ["requirements.txt"],
                        "stacks/demo/requirements.in": ["stacks/demo/requirements.txt"],
                    },
                }
            ],
            0,
            [],
        ),
        (
            # Two lock files of one source are one package file of Renovate.
            [
                {
                    "level": 30,
                    "msg": "Extracted dependencies",
                    "sources": {
                        "requirements.in": [
                            "requirements.txt",
                            "stacks/demo/requirements.txt",
                        ]
                    },
                }
            ],
            0,
            [],
        ),
        (
            [
                {
                    "level": 40,
                    "msg": "pip-compile error",
                    "repository": "local",
                    "matchedFile": "stacks/demo/requirements.txt",
                    "errorMessage": "Option --unsafe-package=coverage not supported (yet)",
                },
                {
                    "level": 30,
                    "msg": "Extracted dependencies",
                    "sources": {"requirements.in": ["requirements.txt"]},
                },
            ],
            0,
            [
                'pip-compile error: {"matchedFile": "stacks/demo/requirements.txt",'
                ' "errorMessage": "Option --unsafe-package=coverage not supported'
                ' (yet)"}',
                "Renovate doesn't read the lock file stacks/demo/requirements.txt.",
            ],
        ),
        (
            [{"level": 30, "msg": "Extracted dependencies", "sources": {}}],
            0,
            [
                "Renovate doesn't read the lock file requirements.txt.",
                "Renovate doesn't read the lock file stacks/demo/requirements.txt.",
            ],
        ),
        (
            # Renovate ends with exit code 1 after an error, as with broken rules.
            [{"level": 60, "msg": "Repository has invalid config"}],
            1,
            [
                "Repository has invalid config: {}",
                "Renovate didn't finish reading the files.",
                "Renovate ended with exit code 1.",
            ],
        ),
        (
            # docker can't start Renovate at all.
            [],
            125,
            [
                "Renovate didn't finish reading the files.",
                "Renovate ended with exit code 125.",
            ],
        ),
    ],
)
def test_the_renovate_rules_check_that_renovate_reads_every_lock_file(
    tmp_path: Path, log: list[dict[str, object]], status: int, errors: list[str]
) -> None:
    workflow = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    script = script_of(
        job_in(workflow, "validate"),
        "Read every file of the dependencies as Renovate does",
    )
    # A checkout with two lock files of pip-compile, as GitHub leaves it.
    checkout = tmp_path / "checkout"
    for name in ("requirements.txt", "stacks/demo/requirements.txt", "notes.txt"):
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text("# A file.\n", encoding="utf-8")
    author = ["-c", "user.name=Dev", "-c", "user.email=dev@example.com"]
    for command in (
        ["init", "--quiet"],
        ["add", "."],
        [*author, "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "a"],
    ):
        subprocess.run(["git", *command], cwd=checkout, check=True)
    (checkout / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    # Renovate's log as JSON lines, with the package files it found of pip-compile,
    # and a line of its own; docker notes what it gets and ends as Renovate does,
    # python3 is the Python of the tests.
    lines = []
    for entry in log:
        if "sources" in entry:
            sources = entry.pop("sources")
            assert isinstance(sources, dict)
            entry["packageFiles"] = {
                "pip-compile": [
                    {"packageFile": source, "lockFiles": locks, "deps": []}
                    for source, locks in sources.items()
                ],
                "pip_requirements": [{"packageFile": "requirements.txt"}],
            }
        lines.append(json.dumps({"name": "renovate", "pid": 7, "v": 0, **entry}))
    (tmp_path / "log").write_text(
        "Starting Renovate\n" + "".join(f"{line}\n" for line in lines),
        encoding="utf-8",
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool, body in {
        # The archive that it mounts, and its arguments.
        "docker": 'tar -tf - < "${4%:/tmp/repository.tar:ro}" > "$CALLS.tar"\n'
        'printf \'%s\\n\' "$@" > "$CALLS"\ncat "$LOG"\nexit "$STATUS"\n',
        "python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n',
    }.items():
        (bin_dir / tool).write_text(
            f"#!/usr/bin/env bash\n{body}", encoding="utf-8", newline="\n"
        )
        (bin_dir / tool).chmod(0o755)
    (tmp_path / "temp").mkdir()
    summary = tmp_path / "summary"
    summary.touch()
    calls = tmp_path / "calls"
    environment = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": (tmp_path / "temp").as_posix(),
        "GITHUB_STEP_SUMMARY": summary.as_posix(),
        "IMAGE": "renovate",
        "CALLS": calls.as_posix(),
        "LOG": (tmp_path / "log").as_posix(),
        "STATUS": str(status),
    }
    # As GitHub runs a step: bash -e.
    assert BASH
    result = subprocess.run(
        [BASH, "-e", "step.sh"],
        cwd=checkout,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert result.returncode == (1 if errors else 0), result.stderr
    assert re.findall(r"^::error title=Renovate::(.*)$", result.stdout, re.M) == errors
    # Lines that are no JSON stay in the log of the job.
    assert result.stdout.startswith("Starting Renovate\n")
    expected = "" if errors else "the 2 lock files of pip-compile among them"
    assert expected in summary.read_text(encoding="utf-8")
    # The committed files reach Renovate, in its container, as the rules of the
    # blueprint, without a token, and with every warning in its log.
    archive = (tmp_path / "calls.tar").read_text(encoding="utf-8").splitlines()
    assert sorted(name for name in archive if not name.endswith("/")) == [
        "notes.txt",
        "requirements.txt",
        "stacks/demo/requirements.txt",
    ]
    arguments = calls.read_text(encoding="utf-8").splitlines()
    assert arguments[:3] == ["run", "--rm", "--volume"]
    for argument in (
        "LOG_LEVEL=info",
        "LOG_FORMAT=json",
        "RENOVATE_GITHUB_TOKEN_WARN=false",
        "RENOVATE_CONFIG_FILE=/tmp/repository/.github/renovate-blueprint.json5",
        "renovate",
    ):
        assert argument in arguments, argument
    assert not any(
        "TOKEN=" in argument and "WARN" not in argument for argument in arguments
    )
    assert arguments[-1].strip().endswith("renovate --platform=local --dry-run=extract")


WRONG_RULES = {
    "level": 50,
    "file": ".github/renovate.json5",
    "errors": [
        {
            "topic": "Configuration Error",
            "message": "Invalid configuration option: fooBar",
        },
        {
            "topic": "Configuration Error",
            "message": "Invalid configuration option: packageRules[0].barBaz",
        },
    ],
    "msg": "Found errors in configuration",
}


@pytest.mark.parametrize(
    ("rules", "rules_status", "bot", "bot_status", "errors"),
    [
        ([{"level": 30, "msg": "Validating .github/renovate.json5"}], 0, [], 0, []),
        (
            [WRONG_RULES],
            1,
            # The run for the bot reads the rules of the repository as well, and
            # names the file of the bot by its path in the container.
            [
                {
                    "level": 40,
                    "configType": "/usr/src/app/.github/renovate-global.json5",
                    "errors": [
                        {
                            "topic": "Configuration Error",
                            "message": "Invalid configuration option: fooQux",
                        }
                    ],
                    "msg": "Config validation errors found",
                },
                WRONG_RULES,
            ],
            1,
            [
                "file=.github/renovate.json5,title=Renovate::Configuration Error:"
                " Invalid configuration option: fooBar",
                "file=.github/renovate.json5,title=Renovate::Configuration Error:"
                " Invalid configuration option: packageRules[0].barBaz",
                "file=.github/renovate-global.json5,title=Renovate::Configuration"
                " Error: Invalid configuration option: fooQux",
            ],
        ),
        (
            # A file that JSON5 can't parse, and a warning.
            [
                {
                    "level": 40,
                    "file": ".github/renovate-accepted.json5",
                    "err": {
                        "lineNumber": 2,
                        "message": "JSON5: invalid end of input at 2:1",
                    },
                    "msg": "File could not be parsed",
                },
                {
                    "level": 40,
                    "file": ".github/renovate-blueprint.json5",
                    "warnings": [
                        {"topic": "Deprecation", "message": "Use matchFileNames."}
                    ],
                    "msg": "Found warnings in configuration",
                },
            ],
            1,
            [],
            0,
            [
                "file=.github/renovate-accepted.json5,line=2,title=Renovate::File could"
                " not be parsed: JSON5: invalid end of input at 2:1",
                "file=.github/renovate-blueprint.json5,title=Renovate::Deprecation:"
                " Use matchFileNames.",
            ],
        ),
        (
            # docker can't start the validator at all.
            [],
            0,
            [{"level": 60, "msg": "Fatal"}],
            125,
            ["title=Renovate::Fatal"],
        ),
        (
            [],
            125,
            [],
            0,
            ["title=Renovate::The validator of Renovate ended with exit code 125."],
        ),
    ],
)
def test_the_renovate_rules_check_names_each_wrong_rule_in_an_annotation(
    tmp_path: Path,
    rules: list[dict[str, object]],
    rules_status: int,
    bot: list[dict[str, object]],
    bot_status: int,
    errors: list[str],
) -> None:
    # The validator's log as JSON lines, after a line of its own; docker notes its
    # arguments and ends as the validator does, python3 is the Python of the tests.
    logs = {
        name: "Starting\n"
        + "".join(
            json.dumps({"name": "renovate", "pid": 9, "v": 0, **entry}) + "\n"
            for entry in log
        )
        for name, log in (("rules", rules), ("bot", bot))
    }
    calls = tmp_path / "calls"
    result = workflow_steps.run_step(
        tmp_path,
        "renovate.yml",
        "validate",
        "Validate the rules of the repository and of the bot",
        env={
            "IMAGE": "renovate",
            "CALLS": calls.as_posix(),
            "RULES": str(rules_status),
            "BOT": str(bot_status),
        },
        stubs={
            "docker": 'printf \'%s\n\' "$@" >> "$CALLS"\n'
            'case "$*" in *RENOVATE_CONFIG_FILE*) run=bot status=$BOT ;;'
            " *) run=rules status=$RULES ;; esac\n"
            'cat "$run"\nexit "$status"\n',
            "python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n',
        },
        files=logs,
    )

    assert result.returncode == (1 if errors else 0), result.stderr
    assert re.findall(r"^::error (.*)$", result.stdout, re.M) == errors
    # Lines that are no JSON stay in the log of the job.
    assert result.stdout.startswith("Starting\nStarting\n")
    # Both runs of the validator, the second one with the rules of the bot, log JSON.
    arguments = calls.read_text(encoding="utf-8").splitlines()
    assert arguments.count("LOG_FORMAT=json") == 2
    assert arguments.count("--strict") == 2
    assert (
        "RENOVATE_CONFIG_FILE=/usr/src/app/.github/renovate-global.json5" in arguments
    )


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_the_renovate_rules_read_the_committed_rules_without_their_presets(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # The step of the workflow takes the presets of the platform "local" out of the
    # committed rules in Renovate's container; what is left must still be JSON5,
    # without an empty element where a preset was, or Renovate can't read it.
    workflow = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    (sed,) = re.findall(r"^\s*(sed -i .*local>.*)$", workflow, re.M)
    root = ROOT if kind == "blueprint" else projects[kind]
    names = (".github/renovate.json5", ".github/renovate-blueprint.json5")
    for name in names:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, tmp_path / name)
    assert BASH
    subprocess.run([BASH, "-c", sed], cwd=tmp_path, check=True)

    own, shared = (
        renovate_rules((tmp_path / name).read_text(encoding="utf-8")) for name in names
    )
    assert own["extends"] == []
    assert shared["extends"] == ["config:recommended", ":semanticCommits"]
    for name in names:
        assert "local>" not in (tmp_path / name).read_text(encoding="utf-8")


def test_the_renovate_rules_run_for_every_change_of_a_lock_file() -> None:
    workflow = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    assert parse(workflow)["on"]["pull_request"]["paths"] == [
        ".github/renovate*.json5",
        ".github/workflows/renovate.yml",
        "**/requirements*.txt",
        "**/requirements*.in",
    ]
    # The step lists the lock files as Renovate finds them.
    step = script_of(workflow, "Read every file of the dependencies as Renovate does")
    pattern = re.search(r"grep -E '([^']+)'", step)
    assert pattern
    rules = (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    assert f'managerFilePatterns: ["/{json.dumps(pattern[1])[1:-1]}/"]' in rules


def test_a_pull_request_checks_the_renovate_rules_without_waiting_for_the_bot() -> None:
    workflow = (ROOT / ".github/workflows/renovate.yml").read_text(encoding="utf-8")
    # Renovate's run opens several pull requests of lock files at once: a group of
    # the whole workflow would let them wait for the bot and cancel each other.
    assert "concurrency" not in parse(workflow)
    assert job_in(workflow, "validate")["concurrency"] == {
        "group": "renovate-rules-${{ github.event.pull_request.number }}",
        "cancel-in-progress": True,
    }
    # One run of the bot at a time in a repository, and a waiting one isn't cancelled
    # by a check. A group for all of them would keep one run going and only the newest
    # of the others waiting: GitHub cancels every other one that waits in a group.
    assert job_in(workflow, "renovate")["concurrency"] == {
        "group": "renovate-${{ matrix.repo }}",
        "cancel-in-progress": False,
    }
    assert job_in(workflow, "problems")["concurrency"] == {
        "group": "renovate-problems",
        "cancel-in-progress": False,
    }


def test_renovate_filters_composer_by_the_php_of_the_stack() -> None:
    composer = json.loads(
        (ROOT / "stacks/php/composer.json").read_text(encoding="utf-8")
    )
    platform = composer["config"]["platform"]["php"]
    expected = f'constraints: {{ php: "{".".join(platform.split(".")[:2])}.*" }}'
    for name in (
        ".github/renovate.json5",
        "template/.github/renovate-blueprint.json5.jinja",
    ):
        assert expected in (ROOT / name).read_text(encoding="utf-8"), name


# The oldest PHP that each major version of PHPUnit runs on, as its composer.json says.
PHPUNIT_PHP = {10: (8, 1), 11: (8, 2), 12: (8, 3), 13: (8, 4)}


def test_renovate_proposes_no_phpunit_that_the_php_of_the_tools_cannot_run() -> None:
    composer = json.loads(
        (ROOT / "stacks/php/composer.json").read_text(encoding="utf-8")
    )
    major, minor = map(int, composer["config"]["platform"]["php"].split(".")[:2])
    newest = max(
        version for version, php in PHPUNIT_PHP.items() if php <= (major, minor)
    )
    # A new app starts on the newest PHPUnit that runs on the PHP of its tools, while
    # it still runs on PHP 8.2 itself.
    assert composer["require"]["php"] == "^8.2"
    assert composer["require-dev"]["phpunit/phpunit"].startswith(f"^{newest}.")
    lock = json.loads((ROOT / "stacks/php/composer.lock").read_text(encoding="utf-8"))
    phpunit = next(
        package
        for package in lock["packages-dev"]
        if package["name"] == "phpunit/phpunit"
    )
    assert phpunit["version"].startswith(f"{newest}.")
    assert phpunit["require"]["php"] == ">={}.{}".format(*PHPUNIT_PHP[newest])
    # Renovate's filter by PHP let PHPUnit 13 through to the apps, whose checks then
    # failed (Dennis-Otto/paperless-sync#80), so a rule holds back the next major
    # version, and each major version comes on its own.
    rule = (
        '      matchDepNames: ["phpunit/phpunit"],\n'
        f'      allowedVersions: "<{newest + 1}",\n'
    )
    for name in (
        ".github/renovate.json5",
        "template/.github/renovate-blueprint.json5.jinja",
    ):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert rule in text, name
        assert "      separateMultipleMajor: true,\n" in text, name


def test_the_dev_container_of_a_nextcloud_app_runs_the_php_of_its_tools() -> None:
    composer = json.loads(
        (ROOT / "stacks/php/composer.json").read_text(encoding="utf-8")
    )
    php = ".".join(composer["config"]["platform"]["php"].split(".")[:2])
    dockerfile = (ROOT / "stacks/php/devcontainer/Dockerfile").read_text(
        encoding="utf-8"
    )
    assert f"\nFROM mcr.microsoft.com/devcontainers/php:{php}@sha256:" in dockerfile


# The attributes of <phpunit> that the schemas of PHPUnit 10.5, 11.5, 12.5 and 13.4
# all know, so that the phpunit.xml of the blueprint fits an app on each of them;
# failOnPhpunitNotice, for one, came only with PHPUnit 12.
PHPUNIT_ATTRIBUTES = {
    "bootstrap",
    "cacheDirectory",
    "colors",
    "failOnDeprecation",
    "failOnNotice",
    "failOnWarning",
    "failOnRisky",
    "failOnPhpunitDeprecation",
    "beStrictAboutOutputDuringTests",
    "executionOrder",
    "resolveDependencies",
}


SCHEMA = "{http://www.w3.org/2001/XMLSchema-instance}noNamespaceSchemaLocation"


def test_the_tests_of_a_nextcloud_app_run_in_a_new_random_order(
    projects: dict[str, Path],
) -> None:
    project = projects["nextcloud-app"]
    root = ElementTree.parse(project / "phpunit.xml").getroot()
    # The schema of the PHPUnit that the app installs, whichever its major version.
    assert root.get(SCHEMA) == "vendor/phpunit/phpunit/phpunit.xsd"
    assert set(root.attrib) - {SCHEMA} <= PHPUNIT_ATTRIBUTES
    # A new order each time, each test after those that it depends on.
    assert root.get("executionOrder") == "depends,random"
    assert root.get("resolveDependencies") == "true"
    # A test that prints, that PHP warns of, or that uses what PHP or PHPUnit
    # deprecates, fails.
    for strict in (
        "beStrictAboutOutputDuringTests",
        "failOnRisky",
        "failOnWarning",
        "failOnNotice",
        "failOnDeprecation",
        "failOnPhpunitDeprecation",
    ):
        assert root.get(strict) == "true", strict
    # No limit of PHP on their memory, as in the CI: its own of 128 MB stops the tests
    # of a larger app with their coverage on the machine of a contributor.
    [limit] = root.findall("php/ini[@name='memory_limit']")
    assert limit.get("value") == "-1"
    # How to run an order again, which PHPUnit names as it starts.
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`vendor/bin/phpunit --random-order-seed 1734`" in contributing
    assert "The tests run in a new random order each time" in contributing
