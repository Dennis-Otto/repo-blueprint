"""Tests of the template: settings."""

from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from xml.etree import ElementTree

import markdown
import pytest
import workflow_steps
from shared import (
    blueprint_environment,
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    RUN_URL,
    api_calls,
    calls_without_the_version,
    job_in,
    parse,
    step_in,
)

import reference
from blueprint.adopt import LABELS as ADOPTED_LABELS
from blueprint.github import Api
from blueprint.settings import (
    REVIEWS_RULESET,
    Drift,
    Reviews,
    Settings,
    allows,
    check_environments,
    event_policy,
    release_app_id,
    reviews_ruleset,
    target_workflows,
    unlisted_targets,
    workflow_triggers,
)
from blueprint.versions import CONFIG, MANIFEST
from blueprint.versions import files as versioned_files
from blueprint.versions import fix as fix_versions
from test_template.rendering import (
    CODE_SCANNING_JOBS,
    IDENTITY,
    ISSUE_ASSISTANT_WORKFLOWS,
    KINDS,
    NEXT_RUNNER,
    NEXTCLOUD_PHP_EXTENSIONS,
    NODE,
    PLAIN_DESCRIPTION,
    PLAIN_NAME,
    PUBLISH_TARGETS,
    ROOT,
    RUNNER,
    allowed_hosts,
    answers_of,
    check_names,
    fields_of,
    job_with,
    keep_the_issue_of_a_bot,
    only_the_report_writes_issues,
    reaches,
    render,
    run_the_steps,
    script_of,
    triggers,
    workflows,
)


def test_the_release_jobs_allow_the_hosts_of_their_delivery() -> None:
    flows = workflows(ROOT)
    build = job_in(flows["build-release.yml"], "assets")
    endpoints = build["steps"][0]["with"]["allowed-endpoints"]
    signing = {
        "api.github.com",
        "github.com",
        "uploads.github.com",
        "fulcio.sigstore.dev",
        "rekor.sigstore.dev",
    }
    for target in PUBLISH_TARGETS:
        assert signing <= allowed_hosts(endpoints, target), target
    assert allowed_hosts(endpoints, "hacs").isdisjoint({"pypi.org"})
    assert {"pypi.org", "files.pythonhosted.org"} <= allowed_hosts(endpoints, "pypi")
    assert {"registry.npmjs.org"} <= allowed_hosts(endpoints, "npm")
    assert {"download.nextcloud.com"} <= allowed_hosts(endpoints, "nextcloud-appstore")
    verify = job_in(flows["verify-release.yml"], "verify")
    endpoints = verify["steps"][0]["with"]["allowed-endpoints"]
    assert {"apps.nextcloud.com"} <= allowed_hosts(endpoints, "nextcloud-appstore")
    assert allowed_hosts(endpoints, "pypi").isdisjoint({"apps.nextcloud.com"})
    assert {"ghcr.io"} <= allowed_hosts(endpoints, "ghcr")
    # The OIDC token of the keyless signatures comes from a host of the region of the
    # runner, such as run-actions-3-azure-eastus.actions.githubusercontent.com.
    release = job_in(flows["release.yml"], "release-please")
    hosts = allowed_hosts(release["steps"][0]["with"]["allowed-endpoints"], "none")
    assert reaches(hosts, "run-actions-3-azure-eastus.actions.githubusercontent.com")


def test_the_signing_key_of_a_nextcloud_app_is_only_in_the_step_that_signs() -> None:
    build = (ROOT / ".github/workflows/build-release.yml").read_text(encoding="utf-8")
    job = job_with(build, "Sign the Nextcloud app")
    holding = [
        step["name"]
        for step in job["steps"]
        if "secrets.APP_PRIVATE_KEY" in json.dumps(step)
    ]
    assert holding == ["Sign the Nextcloud app"]
    sign = script_of(build, "Sign the Nextcloud app")
    # The key goes, also when a command of the signature fails.
    trap = """trap 'rm -f "$RUNNER_TEMP/app.key"' EXIT"""
    assert sign.index(trap) < sign.index('> "$RUNNER_TEMP/app.key"')
    # Nothing of the project runs and nothing is downloaded while the key is on disk.
    for command in ("scripts/check-package.sh", "krankerl", "curl"):
        assert command not in sign, command


@pytest.mark.parametrize("kind", KINDS)
def test_a_nextcloud_app_declares_an_environment_for_signing_and_for_the_app_store(
    projects: dict[str, Path], kind: str
) -> None:
    # #530, which moves the signing key out of reach of the key of the release app.
    # No other kind holds these secrets.
    settings = Settings.load(projects[kind] / ".github/repository.toml")
    if kind != "nextcloud-app":
        assert not {"signing", "appstore"} & settings.environments.keys()
        return
    # Each secret lives in its own environment and in no other, the release too
    # (step 4 of #530): no job that enters release, such as release-please, reaches
    # the key that signs the app or the token of the App Store.
    holders = {
        secret: sorted(
            name
            for name, config in settings.environments.items()
            if secret in config.get("secrets", [])
        )
        for secret in ("APP_PRIVATE_KEY", "APPSTORE_TOKEN")
    }
    assert holders == {"APP_PRIVATE_KEY": ["signing"], "APPSTORE_TOKEN": ["appstore"]}
    assert settings.environments["release"]["secrets"] == [
        "RELEASE_AUTOMATION_PRIVATE_KEY"
    ]
    assert settings.environments["signing"]["secrets"] == ["APP_PRIVATE_KEY"]
    assert settings.environments["appstore"]["secrets"] == ["APPSTORE_TOKEN"]
    # On GitHub neither exists yet: the settings bot creates each for main alone, and
    # the check names the command for each secret, as the steps of #530 give them. The
    # key comes from its file, because the prompt of gh would store only its first line.
    repo = "octo-org/demo"
    nothing_yet = SimpleNamespace(get=lambda _path: None, get_all=lambda _path: [])
    split = {name: settings.environments[name] for name in ("signing", "appstore")}
    assert check_environments(cast(Api, nothing_yet), repo, split) == [
        Drift("environment signing", "main only", "missing"),
        Drift(
            "secret APP_PRIVATE_KEY of signing",
            "set",
            "missing",
            manual=f"gh secret set APP_PRIVATE_KEY --env signing --repo {repo} < KEY_FILE",
        ),
        Drift("environment appstore", "main only", "missing"),
        Drift(
            "secret APPSTORE_TOKEN of appstore",
            "set",
            "missing",
            manual=f"gh secret set APPSTORE_TOKEN --env appstore --repo {repo}",
        ),
    ]
    # Each job that takes one of these secrets enters the environment that holds it
    # alone (step 3 of #530): the build and the job that signs the app id reach only
    # the key, and the jobs that talk to the App Store only its token, never the key
    # of the release app. A job that calls a workflow of the repository only passes
    # the key on, as the called job takes it from its own environment.
    reading, passing = set(), set()
    for name, flow in workflows(projects[kind]).items():
        for job_id, job in load_yaml(flow)["jobs"].items():
            for secret in ("APP_PRIVATE_KEY", "APPSTORE_TOKEN"):
                if f"secrets.{secret}" not in json.dumps(job):
                    continue
                if "uses" in job:
                    assert "environment" not in job, (name, job_id)
                    passing.add((name, job_id, job["uses"], secret))
                    continue
                reading.add((name, job_id, secret))
                environment = reference.environment_of(job)
                assert environment, (name, job_id, secret)
                assert settings.environments[environment]["secrets"] == [secret]
    assert reading == {
        ("build-release.yml", "assets", "APP_PRIVATE_KEY"),
        ("register-app.yml", "sign", "APP_PRIVATE_KEY"),
        ("register-app.yml", "register", "APPSTORE_TOKEN"),
        ("release.yml", "nextcloud-appstore", "APPSTORE_TOKEN"),
    }
    build = "./.github/workflows/build-release.yml"
    assert passing == {("release.yml", "assets", build, "APP_PRIVATE_KEY")}


@pytest.mark.parametrize("kind", KINDS)
def test_a_team_requires_reviews_of_main_and_the_bots_still_merge(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # #835: none by default, as for one maintainer; a project sets them for itself.
    toml = (projects[kind] / ".github/repository.toml").read_text(encoding="utf-8")
    assert "\nrequired_approvals = 0\ncode_owner_review = false\n" in toml
    settings = Settings.load(projects[kind] / ".github/repository.toml")
    assert REVIEWS_RULESET not in [ruleset["name"] for ruleset in settings.rulesets]
    assert settings.variables["REVIEWS_OF_MAIN"] == "off"

    (tmp_path / ".github").mkdir()
    (tmp_path / ".github/repository.toml").write_text(toml, encoding="utf-8")
    (tmp_path / ".github/repository.project.toml").write_text(
        "[branch]\nrequired_approvals = 1\n", encoding="utf-8"
    )
    team = Settings.load(tmp_path / ".github/repository.toml", projects[kind])

    reviews = next(r for r in team.rulesets if r["name"] == REVIEWS_RULESET)
    # Only the release app of the project merges past them, the bots' pull requests.
    assert reviews == reviews_ruleset(Reviews(1, False), release_app_id(team.variables))
    assert team.variables["REVIEWS_OF_MAIN"] == "on"
    # The checks of Protect main still bind everyone, the release app too.
    assert team.rulesets[0] == settings.rulesets[0]
    assert team.rulesets[0]["bypass_actors"] == []


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_github_cli_sends_no_telemetry(
    projects: dict[str, Path], project: str
) -> None:
    # gh sends its telemetry to cafe.github.com, a host that no job needs.
    root = ROOT if project == "blueprint" else projects[project]
    for name, text in workflows(root).items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        if re.search(r"GH_TOKEN|blueprint\.py", text):
            assert parse(text).get("env", {}).get("GH_TELEMETRY") == "false", name


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_call_of_the_api_asks_for_its_version(
    projects: dict[str, Path], project: str
) -> None:
    # A call without a version gets GitHub's default version, which changes when
    # GitHub makes a newer one its default (decision 0125). The workflows of the issue
    # assistant are copies of its own, which it keeps.
    root = ROOT if project == "blueprint" else projects[project]
    found = {
        name: parse(text)
        for name, text in workflows(root).items()
        if name not in ISSUE_ASSISTANT_WORKFLOWS
    }
    assert any(api_calls(each) for each in found.values())
    problems = {name: calls_without_the_version(each) for name, each in found.items()}
    assert problems == {name: [] for name in found}


def test_the_next_runner_runs_the_variants_every_week(
    projects: dict[str, Path],
) -> None:
    flows = workflows(ROOT)
    next_runner, variants = flows["next-runner.yml"], flows["variants.yml"]
    # Every week and by hand, not in pull requests: the next image breaks main and every
    # pull request alike, and none waits for it.
    assert set(triggers(next_runner)) == {"schedule", "workflow_dispatch"}
    job = job_in(next_runner, "next-runner")
    assert job["uses"] == "./.github/workflows/variants.yml"
    assert job["with"] == {"runner": NEXT_RUNNER}
    # The issue of a failure names the runner that failed.
    assert any(
        found.get("env", {}).get("RUNNER") == NEXT_RUNNER
        for found in job_in(next_runner, "report")["steps"]
    )
    # The Variants take the runner from their caller or from a run by hand, and run on
    # the runner of the jobs otherwise: in pull requests and in their own weekly run.
    assert set(triggers(variants)) == {
        "pull_request",
        "schedule",
        "workflow_dispatch",
        "workflow_call",
    }
    assert (
        "        type: choice\n"
        f"        options: [{RUNNER}, {NEXT_RUNNER}]\n"
        f"        default: {RUNNER}\n"
    ) in variants
    assert job_in(variants, "variant")["runs-on"] == (
        f"${{{{ inputs.runner || '{RUNNER}' }}}}"
    )
    # Neither the required check variants nor any other waits for the next runner.
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )
    names = [job["name"] for job in parse(next_runner)["jobs"].values()]
    assert names == [
        "next runner",
        "report",
        "start the bot-health bot after a failure",
    ]
    assert not set(names) & set(settings["branch"]["required_checks"])
    # The workflow of the blueprint alone, whose variants are those of every project.
    for project in projects.values():
        assert not (project / ".github/workflows/next-runner.yml").exists()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("result", "open_issue", "call"),
    [
        # A failure opens the issue, or brings the open one up to date.
        ("failure", "", "issue create --title The variants fail on the next runner"),
        ("failure", "7", "issue edit 7 --body"),
        # The next run closes it once the variants pass again.
        ("success", "7", f"issue close 7 --comment The variants pass on {NEXT_RUNNER}"),
        ("success", "", ""),
    ],
)
def test_a_failure_on_the_next_runner_keeps_an_issue_open(
    tmp_path: Path, result: str, open_issue: str, call: str
) -> None:
    # No pull request shows the run, so its warning needs a place of its own.
    report = workflow_steps.job("next-runner.yml", "report")
    assert report["needs"] == "next-runner"
    assert report["if"] == (
        "!cancelled() && github.ref == 'refs/heads/main' && "
        """contains(fromJSON('["success", "failure"]'), needs.next-runner.result)"""
    )
    # Only the job that runs no code of the variants may write issues.
    only_the_report_writes_issues("next-runner.yml")
    calls = keep_the_issue_of_a_bot(
        tmp_path,
        "next-runner.yml",
        "Keep the issue of the next runner current",
        open_issue,
        RESULT=result,
    )

    assert calls.startswith(call), calls
    assert (call == "") == (calls == "")
    assert ("--label maintenance" in calls) == (call.startswith("issue create"))
    assert (f"The Variants workflow fails on {NEXT_RUNNER}," in calls) == (
        result == "failure"
    )
    assert (f"The latest failure: {RUN_URL}" in calls) == (result == "failure")


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_required_checks_exist(projects: dict[str, Path], project: str) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    names = set()
    for text in workflows(root).values():
        names.update(check_names(text))
    for check in settings["branch"]["required_checks"]:
        assert check in names, check


# The actions that listed actions run in turn, which no workflow names: `blueprint.py
# settings check` finds them on GitHub, at the commit of each pin, and names those that
# the list lacks. Each with the action that runs it.
# The reusable workflow of the issue assistant that runs its engines.
ASSISTANT_REUSABLE = (
    "Dennis-Otto/issue-assistant/.github/workflows/reusable-issue-assistant.yml"
)


RUN_IN_TURN = {
    "google/osv-scanner-action/osv-reporter-action@*": (
        "google/osv-scanner-action/.github/workflows/osv-scanner-reusable.yml"
    ),
    "google/osv-scanner-action/osv-scanner-action@*": (
        "google/osv-scanner-action/.github/workflows/osv-scanner-reusable.yml"
    ),
    "oven-sh/setup-bun@*": "anthropics/claude-code-action",
    "anthropics/claude-code-action@*": ASSISTANT_REUSABLE,
    "openai/codex-action@*": ASSISTANT_REUSABLE,
}


def run_in_turn(pattern: str, named: set[str]) -> bool:
    """Whether a workflow names what runs the action of the pattern, also through
    another action that runs it in turn."""
    runner = RUN_IN_TURN.get(pattern)
    if runner is None:
        return False
    return runner.casefold() in named or run_in_turn(f"{runner}@*", named)


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_only_the_listed_actions_run(projects: dict[str, Path], project: str) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    settings = Settings.load(root / ".github/repository.toml")
    assert settings.actions["allowed_actions"] == "selected"
    selected = settings.actions["selected"]
    assert selected["github_owned_allowed"] is True
    assert selected["verified_allowed"] is False
    # Every action and reusable workflow that a workflow names may run, or the
    # workflow would fail to start once the settings bot applies the list. No step
    # runs an image of Docker with docker://, which no pattern lets run (#281).
    assert [ref for ref in settings.workflows if not allows(selected, ref)] == []
    # The list names nothing else, other than what these run in turn, in order.
    named = {ref.partition("@")[0].casefold() for ref in settings.workflows}
    patterns = selected["patterns_allowed"]
    for pattern in patterns:
        name = pattern.removesuffix("@*").casefold()
        assert name in named or run_in_turn(pattern, named), pattern
    assert patterns == sorted(patterns, key=str.casefold)


# The workflows that start on pull_request_target, each for a reason that the list of
# the settings names: a token that writes, or the release app, also for a pull request
# of a fork or before a maintainer approved its runs (decision 0138).
TARGETS = [
    ".github/workflows/area-labels.yml",
    ".github/workflows/dependabot-automerge.yml",
    ".github/workflows/issue-lifecycle.yml",
    ".github/workflows/pull-request-title.yml",
    ".github/workflows/update-branches.yml",
    ".github/workflows/welcome.yml",
]


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_event_policy_lets_exactly_the_workflows_on_pull_request_target_start(
    projects: dict[str, Path], project: str
) -> None:
    # GitHub blocks pull_request_target in a public repository from 2 December 2026,
    # unless an Actions event policy allows it.
    root = ROOT if project == "blueprint" else projects[project]
    settings = Settings.load(root / ".github/repository.toml")
    listed = settings.actions["pull_request_target"]
    assert target_workflows(settings.triggers) == TARGETS
    # The settings bot keeps the policy for each of them, with every event that starts
    # one, as an event rule allows only the events that it names; no other workflow
    # may start on it.
    assert unlisted_targets(listed, settings.triggers) == []
    policy = event_policy(listed, settings.triggers)
    assert policy is not None
    assert policy["enforcement"] == "active"
    assert policy["conditions"] == {
        "workflow_path": {"include": TARGETS, "exclude": []}
    }
    [rule] = policy["rules"]
    assert rule["type"] == "restrict_action_events"
    assert rule["parameters"]["allowed_events"] == sorted(
        {event for path in TARGETS for event in settings.triggers[path]}
    )


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_settings_read_the_events_of_every_workflow_as_yaml_does(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    triggers = workflow_triggers(root)
    assert triggers
    for path, events in triggers.items():
        data = load_yaml((root / path).read_text(encoding="utf-8"))
        # The parser of libyaml reads a bare key on as true, as YAML 1.1 does.
        on = data["on"] if "on" in data else data[True]
        assert events == ([on] if isinstance(on, str) else list(on)), path


# What the settings bot sets in every repository, by the tables of
# .github/repository.toml: how pull requests merge, what GitHub watches and what the
# workflows may do. A change here reaches every repository with the next release.
REPOSITORY_SETTINGS = {
    "has_issues": True,
    "has_projects": False,
    "has_wiki": False,
    "allow_squash_merge": True,
    "allow_merge_commit": False,
    "allow_rebase_merge": False,
    "allow_auto_merge": True,
    "allow_update_branch": True,
    "delete_branch_on_merge": True,
    "squash_merge_commit_title": "PR_TITLE",
    "squash_merge_commit_message": "PR_BODY",
    "web_commit_signoff_required": True,
}


SECURITY_SETTINGS = {
    "immutable_releases": True,
    "private_vulnerability_reporting": True,
    "dependabot_alerts": True,
    "dependabot_security_updates": False,
    "secret_scanning": True,
    "secret_scanning_push_protection": True,
    "secret_scanning_non_provider_patterns": True,
}


ACTIONS_SETTINGS = {
    "default_workflow_permissions": "read",
    "can_approve_pull_request_reviews": False,
    "sha_pinning_required": True,
    "fork_pr_approval": "all_external_contributors",
    "allowed_actions": "selected",
}


# The checks that main requires in every repository, and those of one kind besides its
# own check of the code.
REQUIRED_CHECKS = {
    "lint",
    "diagrams",
    "docs",
    "conventional title",
    "codeql",
    "dependency-review",
    "gitleaks",
}


CHECKS_OF_THE_KIND = {
    "home-assistant": {"check (home-assistant)", "home-assistant"},
    "nextcloud-app": {"check (php)"},
    "github-action": {"check (github-action)", "action", "fuzz"},
    "python-package": {"check (python)", "fuzz"},
    "node-package": {"check (node)"},
    "chrome-extension": {"check (node)"},
    "electron-app": {"check (node)", "installers"},
    "cloudflare-worker": {"check (node)"},
    "container": {"check (container)"},
    "generic": {"check (generic)"},
}


@pytest.mark.parametrize("kind", KINDS)
def test_a_new_repository_gets_the_settings_that_the_documents_promise(
    projects: dict[str, Path], kind: str
) -> None:
    settings = tomllib.loads(
        (projects[kind] / ".github/repository.toml").read_text(encoding="utf-8")
    )
    # The texts and topics are the answers, and the discussions one of them.
    answered = {"description", "homepage", "topics", "has_discussions"}
    assert {
        key: value
        for key, value in settings["repository"].items()
        if key not in answered
    } == REPOSITORY_SETTINGS
    assert answered <= settings["repository"].keys()
    assert settings["security"] == SECURITY_SETTINGS
    assert {
        key: value
        for key, value in settings["actions"].items()
        # The lists, which tests of their own compare with the workflows.
        if key not in {"selected", "pull_request_target"}
    } == ACTIONS_SETTINGS
    required = settings["branch"]["required_checks"]
    assert set(required) == REQUIRED_CHECKS | CHECKS_OF_THE_KIND[kind]
    assert len(required) == len(set(required))


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_new_alert_of_codeql_or_zizmor_stops_the_merge(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    settings = Settings.load(root / ".github/repository.toml")
    main = next(item for item in settings.rulesets if item["name"] == "Protect main")
    tools = [
        {
            "tool": "CodeQL",
            "alerts_threshold": "errors",
            "security_alerts_threshold": "high_or_higher",
        },
        # zizmor writes its findings as errors, warnings and notes, without a security
        # severity yet, and the Findings workflow fails main on each one: every new one
        # stops the merge, with a security severity as well.
        {
            "tool": "zizmor",
            "alerts_threshold": "all",
            "security_alerts_threshold": "all",
        },
    ]
    assert main["rules"][-1] == {
        "type": "code_scanning",
        "parameters": {"code_scanning_tools": tools},
    }
    # A missing analysis stops a merge too, so each tool analyzes every pull request
    # into main, whatever it changes, also the release pull request.
    for tool in tools:
        name, job = CODE_SCANNING_JOBS[tool["tool"]]
        analysis = parse(
            (root / ".github/workflows" / name).read_text(encoding="utf-8")
        )
        assert analysis["on"]["pull_request"] == {"branches": ["main"]}, name
        assert "if" not in job_in(analysis, job), name
        # main after every merge, for the analysis that code scanning compares with.
        assert analysis["on"]["push"] == {"branches": ["main"]}, name
    assert settings.security["secret_scanning_non_provider_patterns"] is True


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_zizmor_audits_a_pull_request_as_it_audits_main(
    projects: dict[str, Path], project: str
) -> None:
    # Code scanning compares the analysis of a pull request with that of main, so both
    # come from the same zizmor: the version that its action pins to a commit. Newer
    # audits come only with an update of the action, whose pull request shows what they
    # find, and never as alerts of a pull request that changes no workflow.
    root = ROOT if project == "blueprint" else projects[project]
    zizmor = (root / ".github/workflows/zizmor.yml").read_text(encoding="utf-8")
    step = step_in(job_in(zizmor, "zizmor"), "Check the workflows")
    assert re.fullmatch(r"zizmorcore/zizmor-action@[0-9a-f]{40}", step["uses"])
    options = step.get("with", {})
    assert "version" not in options
    # With the advisories of the actions, as on main, or the alerts of main that come
    # from an advisory would look fixed in every pull request.
    assert options.get("online-audits", True) is True
    # To code scanning wherever GitHub offers it; a private repository without GitHub
    # Code Security fails the check on the findings instead (decision 0082).
    assert options["advanced-security"] == "${{ vars.CODE_SCANNING != 'off' }}"


@pytest.mark.parametrize("kind", KINDS)
def test_the_versions_agree(projects: dict[str, Path], kind: str) -> None:
    project = projects[kind]
    assert json.loads(
        (project / ".release-please-manifest.json").read_text(encoding="utf-8")
    ) == {".": "0.0.0"}
    config = json.loads(
        (project / "release-please-config.json").read_text(encoding="utf-8")
    )["packages"]["."]
    for extra in config.get("extra-files", []):
        assert "0.0.0" in (project / extra["path"]).read_text(encoding="utf-8"), extra[
            "path"
        ]
    if config["release-type"] == "simple":
        assert (project / "version.txt").read_text(encoding="utf-8") == "0.0.0\n"


def version_step(check: str) -> str:
    """The set-up of scripts/check.sh and its step Version."""
    start = check.index('step "Version"')
    return (
        check[: check.index('step "Text files"')]
        + check[start : check.index('step "Git hooks"', start)]
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("kind", KINDS)
def test_the_fix_bot_writes_the_version_of_the_release_bot_back(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    project = projects[kind]
    script = version_step((project / "scripts/check.sh").read_text(encoding="utf-8"))
    # The fix writes the version into the files whose version the step reads, all of
    # them, in the order of the step.
    checked = re.findall(r"^version_in (\S+) ", script, re.M)
    assert checked
    assert versioned_files(project) == checked
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    for name in [MANIFEST, CONFIG, *checked]:
        (repository / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project / name, repository / name)
    assert run_the_steps(repository, script).returncode == 0
    # A version changed by hand in each file, the last first, so that each fails the
    # step, which stops at the first file with another version.
    for name in reversed(checked):
        data = (project / name).read_bytes()
        (repository / name).write_bytes(data.replace(b"0.0.0", b"0.4.2", 1))
        failed = run_the_steps(repository, script)
        assert failed.returncode == 1, name
        assert (
            f"{name} has version 0.4.2; the manifest of the release bot has 0.0.0."
            in failed.stdout
        )

    fixed = fix_versions(repository)

    assert [file.path for file in fixed.fixed] == checked
    assert fixed.left == []
    for name in checked:
        assert (repository / name).read_bytes() == (project / name).read_bytes(), name
    passed = run_the_steps(repository, script)
    assert passed.returncode == 0, passed.stdout

    # A pull request that changes only the manifest, by hand: with main as its base,
    # as the fix step of the CI names it, the fix writes no version, and the step
    # keeps failing for a person to set the manifest back.
    for arguments in (
        ("add", "--all"),
        ("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "main"),
    ):
        subprocess.run(["git", *IDENTITY, *arguments], cwd=repository, check=True)
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()
    manifest = (project / MANIFEST).read_bytes()
    (repository / MANIFEST).write_bytes(manifest.replace(b"0.0.0", b"0.4.2", 1))

    refused = fix_versions(repository, base)

    assert (refused.changed, refused.released, refused.fixed) == (True, "0.0.0", [])
    assert [file.path for file in refused.left] == checked
    for name in checked:
        assert (repository / name).read_bytes() == (project / name).read_bytes(), name
    assert run_the_steps(repository, script).returncode == 1


@pytest.mark.parametrize("kind", KINDS)
def test_a_breaking_change_below_1_0_0_is_said_to_raise_the_minor_version(
    projects: dict[str, Path], kind: str
) -> None:
    # Below 1.0.0 the release bot raises the minor version for a breaking change, and
    # the release pull request and the contributing guide say so, here and downstream.
    for root in (ROOT, projects[kind]):
        config = json.loads(
            (root / "release-please-config.json").read_text(encoding="utf-8")
        )["packages"]["."]
        assert config["bump-minor-pre-major"] is True
        said = "a major version, or a minor one while the version is below 1.0.0"
        assert f"BREAKING CHANGE: {said})" in config["pull-request-header"]
        contributing = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
        assert f"`!` {said}." in contributing


def release_pull_request_body(header: str) -> str:
    """The description of the release pull request as release-please builds it, in
    PullRequestBody.toString of src/util/pull-request-body.ts (release-please 17)."""
    notes = "## [1.3.0](https://example.com) (2026-10-23)\n\n### Bug fixes\n\n* x (#1)"
    return (
        f"{header}\n---\n\n\n{notes}\n\n---\nThis PR was generated with Release Please."
    )


def parsed_header(body: str) -> str:
    """The header of a description as release-please reads it back, in splitBody of
    the same file: the lines above the first ---, trimmed."""
    lines = body.strip().replace("\r\n", "\n").split("\n")
    return "\n".join(lines[: lines.index("---")]).strip()


@pytest.mark.parametrize("kind", KINDS)
def test_the_release_pull_request_stays_as_it_is_while_main_stays(
    projects: dict[str, Path], kind: str
) -> None:
    # release-please leaves its pull request alone only when the description that it
    # builds equals that of the open pull request as it reads it back, with a trimmed
    # header (maybeUpdateExistingPullRequest of src/manifest.ts). A header that the
    # trim changed, one that ended with a line end, made every run on the same commit
    # force-push the pull request and start its checks again.
    for root in (ROOT, projects[kind]):
        config = json.loads(
            (root / "release-please-config.json").read_text(encoding="utf-8")
        )["packages"]["."]
        header = config["pull-request-header"]
        first = release_pull_request_body(header)
        second = release_pull_request_body(parsed_header(first))

        assert second == first
        # A paragraph right above the --- of the notes would be a heading in Markdown;
        # the comment ends the paragraph and shows nothing.
        assert header.split("\n")[-1] == "<!-- The notes of the release follow. -->"
        assert "\n\n<!--" in header


@pytest.mark.parametrize("kind", KINDS)
def test_dependabot_watches_existing_folders(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    text = (project / ".github/dependabot.yml").read_text(encoding="utf-8")
    updates = load_yaml(text)["updates"]
    # Renovate keeps the rest; two bots would open each update twice.
    assert [update["package-ecosystem"] for update in updates] == ["devcontainers"]
    for update in updates:
        folder = project / update["directory"].lstrip("/")
        assert (folder / ".devcontainer/devcontainer.json").is_file()
        # As old as every update of Renovate, which waits a week.
        assert update["cooldown"] == {"default-days": 7}


@pytest.mark.parametrize("kind", KINDS)
def test_every_area_of_the_forms_has_a_label(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    labels = tomllib.loads(
        (project / ".github/labels.toml").read_text(encoding="utf-8")
    )["label"]
    mapped = {option for label in labels for option in label.get("form_options", [])}
    form = (project / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text(
        encoding="utf-8"
    )
    area = form.split("label: Area", 1)[1].split("validations:", 1)[0]
    for option in re.findall(r"^        - (.+)$", area, re.M):
        assert option in mapped or option == "Other", option


@pytest.mark.parametrize("kind", KINDS)
def test_the_issue_assistant_hears_where_the_project_has_its_things(
    projects: dict[str, Path], kind: str
) -> None:
    # The AI reads this text with each issue: every file and folder that it names is
    # there, and a kind of the stack node has more than a package in src/.
    project = projects[kind]
    text = (project / ".github/issue-assistant/project.md").read_text(encoding="utf-8")
    named = re.findall(r"`([\w./-]+(?:/|\.\w+))`", text)
    assert {"README.md", "CHANGELOG.md"} <= set(named)
    for path in named:
        assert (project / path).exists(), path
    versions = {
        "chrome-extension": "extension/manifest.json",
        "electron-app": "src/main/",
        "cloudflare-worker": "wrangler.jsonc",
    }
    assert versions.get(kind, "README.md") in named


def test_the_forms_promise_no_analysis_without_the_ai(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    without = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A demo.",
        project_type="generic",
        issue_assistant_ai=False,
    )
    for name in ("bug_report.yml", "feature_request.yml"):
        path = f".github/ISSUE_TEMPLATE/{name}"
        promise = "Within a few minutes, the issue assistant posts a first analysis"
        assert promise in (projects["generic"] / path).read_text(encoding="utf-8")
        text = load_yaml((without / path).read_text(encoding="utf-8"))["body"][0]
        assert "analysis" not in text["attributes"]["value"]
        assert "The maintainer reads every issue ([" in text["attributes"]["value"]


# What the form of a bug asks for besides the release, by the kind of project, with
# whether the reporter has to say it: what SUPPORT.md asks for, or the first question
# that the maintainer would write back.
ENVIRONMENT = {
    "home-assistant": {"Home Assistant version": True},
    "nextcloud-app": {"Nextcloud version": True, "PHP version": False},
    "github-action": {"Runner": False},
    "python-package": {"Python version and system": False},
    "node-package": {"Node version and system": False},
    "chrome-extension": {"Browser": True},
    "electron-app": {"System": True},
    "cloudflare-worker": {},
    "container": {"Container engine": False},
    "generic": {},
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_form_of_a_bug_asks_for_what_the_project_runs_on(
    projects: dict[str, Path], kind: str
) -> None:
    fields = fields_of(projects[kind] / ".github/ISSUE_TEMPLATE/bug_report.yml")
    labels = list(fields)
    # Right after the release that the reporter uses.
    asked = labels[labels.index("Version") + 1 : labels.index("Steps to reproduce")]
    assert {
        label: fields[label].get("validations", {}).get("required", False)
        for label in asked
    } == ENVIRONMENT[kind]
    for label in asked:
        settings = fields[label]["attributes"]
        assert settings.get("placeholder") or settings.get("options"), label


@pytest.mark.parametrize("form", ["bug_report.yml", "feature_request.yml"])
def test_the_area_of_a_new_form_offers_more_than_other(
    projects: dict[str, Path], form: str
) -> None:
    # A bug needs an area: with Other alone, everybody had to choose the one option.
    for project in projects.values():
        area = fields_of(project / ".github/ISSUE_TEMPLATE" / form)["Area"]
        assert area["attributes"]["options"] == ["Documentation", "Other"]


def test_a_repository_without_discussions_has_a_form_for_questions(
    projects: dict[str, Path], plain: Path
) -> None:
    # The issues take no blank one, so without this form nobody could ask a question.
    form = plain / ".github/ISSUE_TEMPLATE/question.yml"
    question = load_yaml(form.read_text(encoding="utf-8"))
    assert question["labels"] == ["question", "needs-triage"]
    assert fields_of(form)["Your question"]["validations"] == {"required": True}
    labels = tomllib.loads((plain / ".github/labels.toml").read_text(encoding="utf-8"))
    assert set(question["labels"]) <= {label["name"] for label in labels["label"]}
    address = "https://github.com/Dennis-Otto/ahoy/issues/new?template=question.yml"
    assert f"| Ask a question | the form for [questions]({address}) |\n" in (
        plain / "SUPPORT.md"
    ).read_text(encoding="utf-8")
    # With the discussions, a question goes there.
    generic = projects["generic"]
    assert not (generic / ".github/ISSUE_TEMPLATE/question.yml").exists()
    support = (generic / "SUPPORT.md").read_text(encoding="utf-8")
    assert "| Ask a question or share an idea | the [discussions](" in support
    assert "question.yml" not in support


def test_a_repository_without_the_address_of_a_website_publishes_none(
    projects: dict[str, Path], plain: Path
) -> None:
    # The answer homepage is empty for none, and GitHub Pages published the first page
    # of the website, which nothing linked, all the same.
    generic = projects["generic"]
    path = Path(".github/repository.toml")
    assert Settings.load(generic / path).pages == {"build_type": "workflow"}
    assert Settings.load(plain / path).pages == {}
    # And no document says that it does.
    published = "Every change of `main` publishes it on GitHub Pages"
    for name, words in {
        "CONTRIBUTING.md": published,
        "SECURITY.md": "## Verify the website",
        ".bestpractices.json": "GitHub Pages",
    }.items():
        assert words in (generic / name).read_text(encoding="utf-8"), name
        assert words not in (plain / name).read_text(encoding="utf-8"), name
    assert "the answer `homepage` of `.copier-answers.yml` is empty" in (
        plain / "CONTRIBUTING.md"
    ).read_text(encoding="utf-8")
    json.loads((plain / ".bestpractices.json").read_text(encoding="utf-8"))


def text_of_markdown(source: str) -> list[str]:
    """The text of each heading and paragraph of a Markdown document, as a reader sees
    it: without the tags, which a browser leaves out."""
    page = markdown.markdown(source, extensions=["fenced_code", "tables"])
    return [
        html.unescape(re.sub(r"<[^>]+>", "", block))
        for block in re.findall(r"<(?:h1|p)>(.*?)</(?:h1|p)>", page, re.DOTALL)
    ]


def test_a_name_and_a_description_show_in_markdown_as_they_were_typed(
    plain: Path,
) -> None:
    shown_code = PLAIN_DESCRIPTION.replace("`", "")
    for name in ("README.md", "docs/index.md"):
        shown_text = text_of_markdown((plain / name).read_text(encoding="utf-8"))
        assert shown_text[0] == PLAIN_NAME, name
        assert shown_code in shown_text, name
    agents = text_of_markdown((plain / "AGENTS.md").read_text(encoding="utf-8"))
    assert agents[1] == f"{PLAIN_NAME}: {shown_code}"
    # Whoever types nothing that Markdown reads gets it back without a backslash.
    readme = blueprint_environment().from_string(
        '[%- from "includes/markdown.jinja" import in_markdown -%]{= in_markdown(text) =}'
    )
    ordinary = 'Müllers MY_VAR (R&D): 3 < 4, 100 % of `a_b *c*`, and it\'s "done"'
    assert readme.render(text=ordinary) == ordinary


@pytest.mark.parametrize(
    "text",
    [
        "one ` tick and *stars*",
        "&copy; and &#169; stay",
        "a <!-- comment --> and </b>",
        "_one_ two_ _three",
    ],
)
def test_markdown_shows_every_text_of_an_answer_as_it_is(text: str) -> None:
    source = blueprint_environment().from_string(
        '[%- from "includes/markdown.jinja" import in_markdown -%]{= in_markdown(text) =}'
    )
    assert text_of_markdown(source.render(text=text)) == [text]


@pytest.mark.parametrize(
    ("name", "off"), [("Demo", False), ("Demo & Co.", True), ("Ahoy!", True)]
)
def test_the_markdown_lint_takes_a_name_that_ends_with_a_punctuation_mark(
    tmp_path: Path, name: str, off: bool
) -> None:
    # The heading of the README is the name, and MD026 of markdownlint, which wants no
    # punctuation mark at the end of a heading, failed the first run of the check lint.
    project = render(
        tmp_path,
        only=[".markdownlint.jsonc"],
        project_name=name,
        description="A demo.",
        project_type="generic",
    )
    text = (project / ".markdownlint.jsonc").read_text(encoding="utf-8")
    rules = json.loads(re.sub(r"^\s*//.*\n", "", text, flags=re.MULTILINE))
    assert rules == {
        "extends": ".github/markdownlint.jsonc",
        **({"MD026": False} if off else {}),
    }


def test_someone_sets_every_label(projects: dict[str, Path]) -> None:
    for project in (ROOT, *projects.values()):
        text = (project / ".github/labels.toml").read_text(encoding="utf-8")
        setters = set(re.findall(r"^#   (\w+) ", text, re.MULTILINE))
        labels = tomllib.loads(text)["label"]
        assert {label["group"] for label in labels} <= setters, project
        # Dependabot updates one ecosystem and so sets no label of an ecosystem, only
        # dependencies; Renovate sets none.
        assert "dependencies" in {label["name"] for label in labels}, project
        assert "dependabot" not in setters, project


@pytest.mark.parametrize("page", ["docs/guide.md", "docs/guide.de.md"])
def test_adopt_adds_the_labels_that_the_bots_set(
    projects: dict[str, Path], page: str
) -> None:
    # An existing repository gets the labels of the bots from blueprint.py adopt, as
    # step 3 of the guide says: those of the group release of a new repository,
    # maintenance and no-bot-fixes, and no label that the template no longer has,
    # such as docker.
    text = (projects["generic"] / ".github/labels.toml").read_text(encoding="utf-8")
    labels = tomllib.loads(text)["label"]
    bots = [
        label
        for label in labels
        if label["group"] == "release"
        or label["name"] in ("maintenance", "no-bot-fixes")
    ]
    guide = (ROOT / page).read_text(encoding="utf-8")
    # The step with the items below it, which name what the command writes.
    step = next(
        found
        for found in re.findall(r"^3\. .*(?:\n   .*)*", guide, re.MULTILINE)
        if "labels.toml.jinja" in found
    )

    assert bots == list(ADOPTED_LABELS)
    assert {label["name"] for label in bots} >= {"maintenance", "no-bot-fixes"}
    assert "`python3 .github/blueprint.py adopt`" in step.splitlines()[0]
    for name in ("release", "maintenance", "no-bot-fixes"):
        assert f"`{name}`" in step, name


def without_comments(path: Path) -> Any:
    """A file of JSON whose comments are whole lines, such as tsconfig.json."""
    text = path.read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*\n", "", text, flags=re.MULTILINE))


@pytest.mark.parametrize("kind", ["home-assistant", "github-action", "python-package"])
def test_a_python_project_starts_with_the_strict_settings(
    projects: dict[str, Path], kind: str
) -> None:
    # What CONTRIBUTING.md and AGENTS.md promise of the types and the coverage, and a
    # warning, such as one of a function that the next Python takes away, fails.
    tool = tomllib.loads(
        (projects[kind] / "pyproject.toml").read_text(encoding="utf-8")
    )["tool"]
    assert tool["mypy"]["strict"] is True
    assert tool["coverage"]["run"]["branch"] is True
    assert tool["coverage"]["report"]["fail_under"] == 100
    pytest_settings = tool["pytest"]["ini_options"]
    # Home Assistant itself warns, so an integration fails on its own warnings alone.
    domain = answers_of(projects[kind]).get("ha_domain")
    own = rf"error:::custom_components\.{domain}" if domain else "error"
    assert pytest_settings["filterwarnings"] == [own]
    assert pytest_settings["xfail_strict"] is True


@pytest.mark.parametrize("kind", NODE)
def test_a_node_project_starts_with_the_strict_compiler(
    projects: dict[str, Path], kind: str
) -> None:
    options = without_comments(projects[kind] / "tsconfig.json")["compilerOptions"]
    for strict in (
        "strict",
        "exactOptionalPropertyTypes",
        "noUncheckedIndexedAccess",
        "noImplicitOverride",
        "noUnusedLocals",
        "noUnusedParameters",
    ):
        assert options[strict] is True, strict


def test_hacs_installs_the_zip_of_the_release(projects: dict[str, Path]) -> None:
    # Without zip_release, HACS copies the files of the tag, which nothing attests; the
    # release attaches the zip under the name that hacs.json gives.
    project = projects["home-assistant"]
    hacs = json.loads((project / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["zip_release"] is True
    assert hacs["filename"] == f"{answers_of(project)['ha_domain']}.zip"


def test_a_nextcloud_app_names_the_nextcloud_whose_api_checks_it(
    projects: dict[str, Path],
) -> None:
    # Psalm and the tests read the API of the oldest Nextcloud that the app promises.
    project = projects["nextcloud-app"]
    composer = json.loads((project / "composer.json").read_text(encoding="utf-8"))
    nextcloud = ElementTree.parse(project / "appinfo/info.xml").find(
        "dependencies/nextcloud"
    )
    assert nextcloud is not None
    oldest, newest = nextcloud.get("min-version"), nextcloud.get("max-version")
    assert composer["require-dev"]["nextcloud/ocp"] == f"^{oldest}.0"
    assert int(str(oldest)) <= int(str(newest))


def test_the_image_of_a_container_runs_without_root(projects: dict[str, Path]) -> None:
    text = (projects["container"] / "Dockerfile").read_text(encoding="utf-8")
    users = re.findall(r"^USER (\S+)$", text, re.MULTILINE)
    assert users[-1:] == ["65534:65534"]
    # Nothing after it that would need root again.
    assert text.index("USER 65534:65534") < text.index("ENTRYPOINT ")


def test_the_composer_lock_belongs_to_the_composer_json(
    projects: dict[str, Path],
) -> None:
    project = projects["nextcloud-app"]
    manifest = json.loads((project / "composer.json").read_text(encoding="utf-8"))
    lock = json.loads((project / "composer.lock").read_text(encoding="utf-8"))
    keys = [
        "name",
        "version",
        "require",
        "require-dev",
        "conflict",
        "replace",
        "provide",
        "minimum-stability",
        "prefer-stable",
        "repositories",
        "extra",
    ]
    relevant = {key: manifest[key] for key in keys if key in manifest}
    relevant["config"] = {"platform": manifest["config"]["platform"]}
    encoded = json.dumps(dict(sorted(relevant.items())), separators=(",", ":")).replace(
        "/", "\\/"
    )

    assert manifest["name"] == "dennis-otto/demo-project"
    assert manifest["autoload"]["psr-4"] == {"OCA\\DemoProject\\": "lib/"}
    assert (
        lock["content-hash"]
        == hashlib.md5(encoded.encode(), usedforsecurity=False).hexdigest()
    )


def test_a_nextcloud_app_requires_the_php_extensions_of_nextcloud(
    projects: dict[str, Path],
) -> None:
    project = projects["nextcloud-app"]
    manifest = json.loads((project / "composer.json").read_text(encoding="utf-8"))
    lock = json.loads((project / "composer.lock").read_text(encoding="utf-8"))
    extensions = {f"ext-{name}": "*" for name in NEXTCLOUD_PHP_EXTENSIONS}

    assert manifest["require"] == {"php": "^8.2", **extensions}
    # In the order of Composer's sort-packages, so that composer require keeps it.
    assert list(manifest["require"]) == ["php", *sorted(extensions)]
    assert lock["platform"] == manifest["require"]
    assert lock["platform-dev"] == {}
    assert not {"ext-gd", "ext-zip", "ext-posix", "ext-json"} & set(extensions)
    # A PHP for Windows loads these only once php.ini turns them on, so composer
    # install would stop there: the guide says so, for each one that the lock needs.
    guide = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert (
        "A PHP for Windows loads curl, fileinfo, mbstring and openssl only once its"
        " `php.ini` turns them on, with a line `extension=<name>` for each of them that"
        " the list names" in guide
    )


def test_setup_php_installs_each_extension_that_a_nextcloud_app_requires() -> None:
    required = [
        name.removeprefix("ext-")
        for name in json.loads(
            (ROOT / "stacks/php/composer.json").read_text(encoding="utf-8")
        )["require"]
        if name.startswith("ext-")
    ]
    assert required == list(NEXTCLOUD_PHP_EXTENSIONS)
    found = {}
    for name in ("ci-php.yml", "variants.yml", "newest-php.yml", "mutation.yml"):
        setups = []
        for job in workflow_steps.workflow(name)["jobs"].values():
            steps = job.get("steps") or []
            for index, step in enumerate(steps):
                # Composer checks the extensions that composer.json requires, in
                # composer install and update and in check-platform-reqs.
                if str(step.get("uses", "")).startswith(
                    "shivammathur/setup-php@"
                ) and any(
                    "composer " in str(later.get("run", ""))
                    for later in steps[index + 1 :]
                ):
                    setups.append(step["with"]["extensions"].split(", "))
        found[name] = setups
    # The jobs of newest-php.yml and mutation.yml don't run in the blueprint, so this
    # is what makes them certain.
    assert {name: len(setups) for name, setups in found.items()} == {
        "ci-php.yml": 2,
        "variants.yml": 2,
        "newest-php.yml": 4,
        "mutation.yml": 1,
    }
    for setups in found.values():
        for extensions in setups:
            assert extensions == required


def test_the_package_lock_belongs_to_the_package_json(
    projects: dict[str, Path],
) -> None:
    project = projects["node-package"]
    manifest = json.loads((project / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((project / "package-lock.json").read_text(encoding="utf-8"))
    root = lock["packages"][""]

    assert lock["name"] == root["name"] == manifest["name"] == "demo-project"
    assert root["devDependencies"] == manifest["devDependencies"]
    assert root["engines"] == manifest["engines"]
    assert root["license"] == manifest["license"]


@pytest.mark.parametrize(
    ("license_id", "first_line", "holder"),
    [
        ("MIT", "MIT License", True),
        ("MIT-0", "MIT No Attribution", True),
        ("BSD-3-Clause", "Copyright (c) ", True),
        ("Apache-2.0", "Apache License", False),
        ("GPL-3.0-or-later", "GNU GENERAL PUBLIC LICENSE", False),
        ("AGPL-3.0-or-later", "GNU AFFERO GENERAL PUBLIC LICENSE", False),
    ],
)
def test_the_license(
    tmp_path: Path, license_id: str, first_line: str, holder: bool
) -> None:
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="generic",
        license=license_id,
    )
    text = (project / "LICENSE").read_text(encoding="utf-8")
    source = (ROOT / "LICENSES" / f"{license_id}.txt").read_text(encoding="utf-8")

    assert first_line in text.split("\n", 1)[0]
    # One line break at the end, also where the SPDX text has a blank line there.
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
    assert (project / "LICENSES" / f"{license_id}.txt").read_text(
        encoding="utf-8"
    ) == source
    assert f'SPDX-License-Identifier = "{license_id}"' in (
        project / "REUSE.toml"
    ).read_text(encoding="utf-8")
    if holder:
        assert "Copyright" in text
        assert "Dennis Otto" in text
        assert not re.search(
            r"<(year|owner|YEAR|COPYRIGHT HOLDER)>|\[(year|fullname)\]", text
        )
    else:
        # Long licenses stay verbatim, appendix included.
        assert text == source.rstrip("\n") + "\n"


def test_a_project_without_a_sponsor(tmp_path: Path) -> None:
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="generic",
        sponsor="",
    )

    assert not (project / ".github/FUNDING.yml").exists()
    assert "sponsor" not in (project / "README.md").read_text(encoding="utf-8").lower()


def test_the_blueprint_checks_itself_on_the_newest_python_and_its_oldest() -> None:
    # Its own .python-version is the one file that differs from what its template gives
    # a GitHub Action: coverage measures branches with sys.monitoring from Python 3.14
    # on, which takes a third off the tests, as decision 0102 describes.
    own = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert tuple(int(part) for part in own.split(".")) >= (3, 14)
    # The tool of every repository still runs on the Python of the runner, so mypy and
    # Ruff check against it, and the check on Windows runs the tests on it.
    settings = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    oldest = settings["tool"]["mypy"]["python_version"]
    assert settings["tool"]["ruff"]["target-version"] == f"py{oldest.replace('.', '')}"
    windows = (ROOT / ".github/workflows/windows.yml").read_text(encoding="utf-8")
    python = next(
        found
        for found in job_in(windows, "check")["steps"]
        if "setup-python" in found.get("uses", "")
    )
    assert python["with"]["python-version"] == oldest
    assert oldest == "3.12"


# How the description of the blueprint names each kind of project, in English and in
# German; a repository without a build is no kind that anyone looks for.
DESCRIBED_KINDS = {
    "home-assistant": ("Home Assistant/HACS", "Home Assistant/HACS"),
    "nextcloud-app": ("Nextcloud apps", "Nextcloud-Apps"),
    "github-action": ("GitHub Actions", "GitHub Actions"),
    "python-package": ("Python", "Python"),
    "node-package": ("Node/TypeScript", "Node/TypeScript"),
    "chrome-extension": ("Chrome extensions", "Chrome-Erweiterungen"),
    "electron-app": ("Electron apps", "Electron-Apps"),
    "cloudflare-worker": ("Cloudflare Workers", "Cloudflare Workers"),
    "container": ("containers", "Container"),
    "generic": None,
}


def test_the_description_of_the_blueprint_names_every_kind_of_project() -> None:
    """The About box of GitHub, the website, its preview cards and AGENTS.md name the
    kinds of projects as the README does: a new kind of copier.yml fails here until
    the description names it."""
    copier = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    kinds = list(copier["project_type"]["choices"].values())
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )["repository"]
    description = settings["description"]
    site = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    english, german = (
        json.loads(line.partition(":")[2])
        for line in site.splitlines()
        if line.strip().startswith("site_description:")
    )
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()[2]

    assert sorted(DESCRIBED_KINDS) == sorted(kinds)
    assert english == description
    assert agents == f"Repo Blueprint: {description}"
    assert len(description) <= 350, "GitHub's limit of a description"
    for words, text in ((0, description), (1, german)):
        listed = re.search(r"\(([^)]*)\)", text)
        assert listed is not None
        assert listed[1].split(", ") == [
            names[words] for names in DESCRIBED_KINDS.values() if names
        ]
    topics = settings["topics"]
    assert {"chrome-extension", "cloudflare-workers"} <= set(topics)
    assert len(topics) <= 20, "GitHub's limit of topics"


def test_the_website_of_the_blueprint_shows_the_logo_of_its_social_preview() -> None:
    """The header and the tab of the website show the logo of the social preview, not
    Material's book: one logo, which the test keeps equal in both files."""
    theme = load_yaml((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))["theme"]
    preview = (ROOT / ".github/social-preview.html").read_text(encoding="utf-8")
    drawn = re.search(r'<div class="logo">(<svg .*?</svg>)', preview, re.DOTALL)
    logo = ROOT / "docs" / theme["logo"]

    assert theme == {"logo": "images/logo.svg", "favicon": "images/logo.svg"}
    assert drawn is not None
    assert " ".join(logo.read_text(encoding="utf-8").split()) == " ".join(
        drawn[1].split()
    )
