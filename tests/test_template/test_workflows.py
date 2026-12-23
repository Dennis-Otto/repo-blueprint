"""Tests of the template: workflows."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import CodeType
from typing import Any
from unittest import mock

import pytest
import workflow_steps
from copier._jinja_ext import YieldExtension, get_yield_context
from jinja2.sandbox import SandboxedEnvironment
from shared import (
    BY_HAND,
    in_a_repository,
    load_yaml,
)
from shell import BASH
from workflow_steps import (
    job_in,
    parse,
    step_in,
)

from blueprint.bot_health import (
    STOPPED,
)
from blueprint.coach import Catalog
from blueprint.settings import (
    Settings,
)
from blueprint.website import idle
from test_template.rendering import (
    BY_THE_SETTINGS,
    CODEQL,
    COMPILED,
    CURL,
    ENDPOINT,
    GUARD,
    ISSUE_ASSISTANT_WORKFLOWS,
    KINDS,
    LEFTOVER,
    MAKE_SURE,
    OCTO_APP,
    PER_TARGET,
    PUBLISH_TARGETS,
    ROOT,
    RUNNER,
    WAIT_FOR_DOCKER,
    WARM_UP,
    allowed_hosts,
    answers_of,
    compile_once,
    files_of,
    in_slot,
    moved,
    names_of,
    privileged,
    project_slot,
    reaches,
    render,
    run_workflow_step,
    section_of,
    step_named,
    steps_using,
    text_files,
    values_of,
    workflows,
)

PINNED = re.compile(
    r"uses: (?:\./|docker://[^@\s]+@sha256:[0-9a-f]{64}|[\w.-]+/[\w./-]+@[0-9a-f]{40})"
)


def test_a_project_renders_the_same_from_templates_that_compiled_before(
    tmp_path: Path,
) -> None:
    def demo(folder: str) -> Path:
        return render(
            tmp_path / folder,
            project_name="Demo Project",
            description="A project of the tests.",
            project_type="python-package",
        )

    # The first render compiles every template anew, as Copier alone does.
    with mock.patch.dict(COMPILED, clear=True):
        fresh = demo("fresh")
        compiled = dict(COMPILED)
        again = demo("again")
        unchanged = compiled == COMPILED

    assert compiled
    # The second compiled nothing, and wrote the same files.
    assert unchanged
    assert files_of(again) == files_of(fresh)
    for name in files_of(fresh):
        assert (again / name).read_bytes() == (fresh / name).read_bytes(), name


def test_a_template_compiles_apart_for_each_syntax_of_jinja() -> None:
    source = "{{ word }} {= word =}"
    with (
        mock.patch.object(SandboxedEnvironment, "compile", compile_once),
        mock.patch.dict(COMPILED, clear=True),
    ):
        curly = SandboxedEnvironment()
        own = SandboxedEnvironment(variable_start_string="{=", variable_end_string="=}")

        assert curly.from_string(source).render(word="hi") == "hi {= word =}"
        assert own.from_string(source).render(word="hi") == "{{ word }} hi"
        assert curly.from_string(source).render(word="ho") == "ho {= word =}"
        assert len(COMPILED) == 2
        # The Python source of a template, and a parsed template, compile each time,
        # as in Jinja itself.
        assert "word" in curly.compile(source, raw=True)
        assert isinstance(curly.compile(curly.parse(source)), CodeType)
        assert len(COMPILED) == 2


def test_a_cached_template_runs_the_preprocess_hooks_of_its_extensions() -> None:
    """Copier's yield tag keeps the name of a yield of the last string that it
    rendered, and resets it in its preprocess hook before the next string."""
    with (
        mock.patch.object(SandboxedEnvironment, "compile", compile_once),
        mock.patch.dict(COMPILED, clear=True),
    ):
        environment = SandboxedEnvironment(extensions=[YieldExtension])
        environment.from_string("plain").render()
        loop = "{% yield item from items %}{{ item }}{% endyield %}"
        environment.from_string(loop).render(items=["a"])
        assert get_yield_context(environment).yield_name == "item"
        # From the cache now: the hook still resets the yield of the loop before.
        assert environment.from_string("plain").render() == "plain"
        assert get_yield_context(environment).yield_name is None


@pytest.mark.parametrize("kind", KINDS)
def test_no_template_syntax_is_left(projects: dict[str, Path], kind: str) -> None:
    for path in text_files(projects[kind]):
        text = path.read_text(encoding="utf-8")
        assert not LEFTOVER.search(text), path
        assert text == "" or text.endswith("\n"), path
        assert "\r" not in text, path
        assert not LEFTOVER.search(str(path.relative_to(projects[kind]))), path


@pytest.mark.parametrize("kind", KINDS)
def test_the_workflows_are_the_blueprints_own(
    projects: dict[str, Path], kind: str
) -> None:
    sources = ROOT / ".github/workflows"
    for name, text in workflows(projects[kind]).items():
        source_name = name
        if name == "ci.yml":
            flavor = re.search(r"^name: CI \((.+)\)$", text, re.M)
            assert flavor, "ci.yml names its flavor"
            source_name = f"ci-{flavor.group(1)}.yml"
        source = (sources / source_name).read_text(encoding="utf-8").replace(GUARD, "")
        if BY_HAND in source:
            # With the triggers of a repository, which the blueprint's own copy leaves
            # out, as it starts only by hand (decision 0179).
            source = in_a_repository(source_name)
        if name == "fuzz.yml":
            source = source.replace(
                "stacks/fuzz/requirements.txt", "requirements-fuzz.txt"
            )
        if name == "docs.yml":
            source = source.replace(
                "stacks/docs/requirements-docs.txt", ".github/docs-requirements.txt"
            )
        if name == "codeql.yml":
            # The languages of the kind of project, in place of the blueprint's own and
            # the comment that the template looks for.
            marker = (
                "          # The languages of this repository; the blueprint sets them"
                " for each kind of project.\n          languages: python,"
                " javascript-typescript, actions\n"
            )
            assert source.count(marker) == 1
            source = source.replace(marker, f"          languages: {CODEQL[kind]}\n")
        if name == "after-checks.yml":
            # The workflows it watches; the bots after the checks test them.
            watched = r"    # The (?:workflows of the )?checks of this repository.*\n(?:    # .*\n)*    workflows: \[.*\]\n"
            source = re.sub(watched, "", source)
            text = re.sub(watched, "", text)
            # The report of flaky tests leaves out Downstream, which only the blueprint
            # has.
            assert source.count('["Downstream", "CodeQL"') == 1
            source = source.replace('["Downstream", "CodeQL"', '["CodeQL"')
        if name == "after-checks.yml" and (
            "renovate.yml" not in workflows(projects[kind])
        ):
            # The flaky-test bot and the start of the branch bot know the check of the
            # rules of Renovate, which only a repository with a Renovate workflow of
            # its own runs.
            source = source.replace(
                '"Workflow security", "Renovate"', '"Workflow security"'
            )
        if name not in ISSUE_ASSISTANT_WORKFLOWS:
            # Each schedule in the slot of the project (decision 0083).
            source = in_slot(source, project_slot(projects[kind]))
        if name == "bot-health.yml":
            # The bots it watches, without those of the blueprint alone in a project.
            watched = r"    # The bots and the scheduled workflows of every repository.*\n    workflows: \[.*\]\n"
            source = re.sub(watched, "", source)
            text = re.sub(watched, "", text)
        if kind == "nextcloud-app" and name in ("build-release.yml", "release.yml"):
            # The build of a Nextcloud app enters signing, the environment of the key
            # that signs it, and gets that one secret passed, which no other build does.
            source, entered = re.subn(
                r"    # No environment and no secret but the token of the job.*\n"
                r"    # the build can reach the private key of the release app\.\n"
                r"|    # The build gets none of the secrets of the release.*\n",
                "",
                source,
            )
            text, signs = re.subn(
                r"    # The key that signs a Nextcloud app is the one secret of.*\n"
                r"(?:    # .*\n)*    environment:\n      name: signing\n"
                r"      deployment: false\n"
                r"|(?:    # .*\n)*    secrets:\n"
                r"      APP_PRIVATE_KEY: \$\{\{ secrets\.APP_PRIVATE_KEY \}\}\n",
                "",
                text,
            )
            assert entered == signs == 1, name
        assert text == source, name


# The triggers that a repository gets for each workflow that the blueprint starts only
# by hand, as they were before (decision 0179); those of the checks of each kind are
# those of CI (python), the blueprint's own.
TRIGGERS: dict[str, dict[str, Any]] = {
    "action-test.yml": {"push": {"branches": ["main"]}, "pull_request": None},
    "blueprint-update.yml": {"schedule": [{"cron": "40 4 * * 2"}]},
    # Only the release pull request and a run by hand build the installers, so a push
    # to main starts none (decision 1336).
    "installers.yml": {"pull_request": None},
    "newest-node.yml": {"schedule": [{"cron": "40 3 * * 2,4,6"}]},
    "newest-php.yml": {"schedule": [{"cron": "55 3 * * 2,4,6"}]},
    "properties.yml": {"schedule": [{"cron": "41 2 * * *"}]},
    "upstream.yml": {"schedule": [{"cron": "50 4 * * 3"}]},
}


def triggers_of(text: str) -> dict[str, Any]:
    """The block on: of a workflow, which YAML reads as the key True."""
    workflow = load_yaml(text)
    return dict(workflow.get("on", workflow.get(True)) or {})


def test_a_set_up_that_hangs_ends_before_its_job(projects: Mapping[str, Path]) -> None:
    # A download of Python, Node, PHP or an image that hangs would take the time of the
    # whole job, half an hour of a release, in which it could run again.
    found = [
        (path.name, step)
        for root in (ROOT, *projects.values())
        for path in (root / ".github/workflows").glob("*.yml")
        for job in load_yaml(path.read_text(encoding="utf-8"))["jobs"].values()
        for step in job.get("steps") or []
        if re.match(
            r"(actions/setup-|astral-sh/setup-|shivammathur/setup-|docker/setup-)",
            str(step.get("uses")),
        )
        # A job of five minutes ends as soon itself.
        and job["timeout-minutes"] != 5
    ]
    assert len(found) > 100
    assert [name for name, step in found if not step.get("timeout-minutes")] == []


def test_every_job_ends_after_a_limit_of_its_own(projects: Mapping[str, Path]) -> None:
    # Without timeout-minutes, GitHub gives a job that hangs six hours, in which it
    # keeps one of the 20 runners of the account (decision 1132). On 23 December 2026,
    # each of the 860 jobs of ten repositories had one.
    texts = {
        f"the blueprint: {path.name}": path.read_text(encoding="utf-8")
        for path in (ROOT / ".github/workflows").glob("*.yml")
    }
    for kind, project in projects.items():
        for name, text in workflows(project).items():
            texts[f"{kind}: {name}"] = text
    endless = [
        f"{name}: {job_id}"
        for name, text in texts.items()
        for job_id, job in load_yaml(text)["jobs"].items()
        # A job that calls a workflow can't have one; the jobs of that workflow do.
        if "uses" not in job and not job.get("timeout-minutes")
    ]
    assert endless == []


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_zizmor_accepts_every_workflow_that_calls_one_with_dot_slash(
    projects: Mapping[str, Path], project: str
) -> None:
    # Its audit self-repository asks for $/, which actionlint doesn't know yet. Only the
    # Variants run zizmor on a project, so without this a new call failed there alone.
    root = ROOT if project == "blueprint" else projects[project]
    rules = load_yaml((root / ".github/zizmor.yml").read_text(encoding="utf-8"))
    calling = {
        name
        for name, text in workflows(root).items()
        for job in load_yaml(text)["jobs"].values()
        if str(job.get("uses", "")).startswith("./")
    }
    assert calling
    assert calling <= set(rules["rules"]["self-repository"]["ignore"])


def test_a_workflow_of_which_no_job_runs_here_starts_only_by_hand() -> None:
    # GitHub makes a run for every trigger of a workflow, also when each of its jobs
    # skips: about 3,800 runs a week in the blueprint that did nothing (issue 1003).
    # A workflow of which no job runs here, as idle() of the page Automation tells it,
    # has only workflow_dispatch, and a workflow of which a job runs here never has
    # the lines that make the template give it other triggers.
    by_hand = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        workflow = load_yaml(text)
        if idle(workflow["jobs"], "Dennis-Otto/repo-blueprint"):
            assert list(triggers_of(text)) == ["workflow_dispatch"], path.name
            if BY_HAND in text:
                by_hand.append(path.name)
        else:
            assert BY_HAND not in text, path.name
    # Each with the triggers of a repository in its template, the checks of the kinds
    # of projects other than Python in the one of ci.yml.
    checks = (ROOT / ".github/workflows").glob("ci-*.yml")
    assert by_hand == sorted(
        [path.name for path in checks if path.name != "ci-python.yml"] + [*TRIGGERS]
    )
    # Register app starts only by hand in every repository as well.
    assert "register-app.yml" not in by_hand


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_gets_the_triggers_that_the_blueprint_leaves_out(
    projects: dict[str, Path], kind: str
) -> None:
    sources = ROOT / ".github/workflows"
    slot = project_slot(projects[kind])
    python = triggers_of(in_slot((sources / "ci-python.yml").read_text("utf-8"), slot))
    for name, text in workflows(projects[kind]).items():
        flavor = re.search(r"^name: CI \((.+)\)$", text, re.M)
        source_name = f"ci-{flavor[1]}.yml" if name == "ci.yml" and flavor else name
        source = sources / source_name
        if not source.exists() or BY_HAND not in source.read_text("utf-8"):
            continue
        triggers = triggers_of(text)
        if name == "ci.yml":
            # The same events as the blueprint's own CI, each week in the slot.
            assert triggers == python, kind
            continue
        # The start by hand of the blueprint's copy, with its inputs, and the triggers
        # that the workflow had before, each schedule in the slot of the project.
        expected = {
            event: [{"cron": moved(item["cron"], slot)} for item in value]
            if event == "schedule"
            else value
            for event, value in TRIGGERS[name].items()
        }
        dispatch = triggers_of(source.read_text("utf-8"))["workflow_dispatch"]
        assert triggers == {**expected, "workflow_dispatch": dispatch}, name
        assert BY_HAND not in text, name


def test_the_variants_audit_the_real_triggers_of_every_kind_with_zizmor() -> None:
    # The blueprint's own zizmor sees the workflows that it starts only by hand
    # without the triggers on which some of its audits depend (decision 0179). Each
    # leg of the Variants audits the workflows of its project as the project has them,
    # with the zizmor and the configuration of the project's Workflow security.
    name = "Audit the security of the workflows of the project"
    audit = workflow_steps.step("variants.yml", "variant", name)
    own = workflow_steps.step("zizmor.yml", "zizmor", "Check the workflows")
    assert audit["uses"] == own["uses"]
    assert "if" not in audit
    # Every finding fails the leg; the advisories of the pins are the blueprint's own.
    assert audit["with"] == {
        "inputs": "${{ env.PROJECT }}",
        "online-audits": False,
        "advanced-security": False,
        "annotations": True,
    }
    # Right after actionlint, which lints the same files.
    steps = [
        step.get("name")
        for step in workflow_steps.job("variants.yml", "variant")["steps"]
    ]
    assert steps[steps.index(name) - 1] == "Lint the workflows of the project"


@pytest.mark.parametrize("kind", KINDS)
def test_every_action_is_pinned_to_a_commit(
    projects: dict[str, Path], kind: str
) -> None:
    for name, text in workflows(projects[kind]).items():
        # The key alone, not the end of one such as permission-statuses.
        for line in re.findall(r"(?<![\w-])uses: \S+", text):
            assert PINNED.match(line), f"{name}: {line}"


def test_no_workflow_pins_an_action_to_a_branch() -> None:
    # zizmor reports a commit pin whose comment names no version (ref-version-mismatch)
    # as soon as the branch in the comment moves on, and the Findings workflow fails
    # until the pin catches up. A tool that follows its branch on purpose runs as an
    # image. Every workflow of a new repository is one of these.
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        for action, comment in re.findall(r"uses: (\S+@[0-9a-f]{40})( # \S+)?", text):
            # As Renovate tells a version from a branch: v1, 1.2.3.
            assert re.match(r" # v?\d", comment), f"{path.name}: {action}{comment}"


# The release that fixes an advisory or a bug which a pin of the blueprint once fell
# under.
# Renovate only ever moves a pin forward; this holds it against a move back by hand,
# on the machine and in the workflows of every kind, while zizmor reports it only on
# GitHub, in the analysis of the pull request.
FIXED_RELEASES = {
    # GHSA-5xjx-3w67-w9x9: the action trusts a revoked root certificate in the chain
    # that Sigstore uses for trusted publishing and attestations on PyPI.
    "pypa/gh-action-pypi-publish": "1.14.3",
    # GitHub's DNS experiment on some of its runners (egress-dns-resolver.service,
    # 90-egress-proxy.conf) hides the lookups of a job from Harden-Runner, which then
    # drops the addresses of its hosts and of the runner's, so that the job hangs until
    # its time limit. v2.22.3 takes the experiment away only when its feature flags come
    # within 3 s; when StepSecurity's API answered with 429, it stayed, and jobs hung
    # again, without sudo too (homedarts-for-autodarts#586). v2.22.4 takes it away then
    # as well (decision 0123). Its agent took itself away again when one lookup of a
    # host that it allows failed at dns.google, and looked up each of the
    # productionresultssa* hosts at the start: v2.24.0 asks cloudflare-dns.com then
    # and no longer looks up those hosts one by one (#1006, decision 1279).
    "step-security/harden-runner": "2.24.0",
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_no_workflow_pins_an_action_below_the_release_that_fixes_its_advisory(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    pins = re.findall(
        r"uses: ([\w./-]+)@[0-9a-f]{40} # v?(\S+)", "\n".join(workflows(root).values())
    )
    # A renamed action would otherwise pass without a look at its pin.
    assert {action for action, _ in pins} >= set(FIXED_RELEASES)

    def release(version: str) -> list[int]:
        return [int(part) for part in version.split(".")]

    for action, version in pins:
        if action in FIXED_RELEASES:
            assert release(version) >= release(FIXED_RELEASES[action]), action


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_job_runs_on_a_runner_named_with_its_version(
    projects: dict[str, Path], project: str
) -> None:
    # GitHub moves ubuntu-latest to a new image one job at a time, over weeks: the
    # runs of one workflow would land on either image at random, and what the new one
    # breaks would look like a flaky test in every repository. Only a pull request
    # moves the jobs, once the variants pass on the next runner.
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    assert set(flows) >= ISSUE_ASSISTANT_WORKFLOWS
    # In workflows of the blueprint alone, which no project has.
    exceptions = {
        # The checks of the blueprint on Windows, as a contributor there runs them.
        ("windows.yml", "windows-2025"),
        # The installers of an Electron app, each on the system that runs it, in a
        # pull request and in the build of a release.
        ("installers.yml", "${{ matrix.runner }}"),
        ("build-release.yml", "${{ matrix.runner }}"),
        # The variants, on the runner that a run by hand or the Next runner names.
        ("variants.yml", f"${{{{ inputs.runner || '{RUNNER}' }}}}"),
    }
    for name, text in flows.items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        for job_id, job in parse(text)["jobs"].items():
            # Every job names its runner, but one that calls a workflow, whose jobs
            # do: the Variants, the build and the check of a release here, and
            # OSV-Scanner its own.
            assert ("runs-on" in job) != ("uses" in job), f"{name}: {job_id}"
            if "uses" in job:
                continue
            runner = job["runs-on"]
            assert runner == RUNNER or (name, runner) in exceptions, f"{name}: {runner}"


# The jobs that SECURITY.md names as holding a secret or a token that may write, yet
# only recording their network traffic, each with its reason there; every other such
# job blocks every host that it doesn't need (decisions 0080 and 0130). The Renovate
# of the blueprint is named by the repository of the blueprint, where it runs.
RECORDING = re.compile(
    r"^  - `([\w.-]+\.yml)`(?: of \[[^\]]+\]\(https://github\.com/[^)]+\))?,"
    r" job `([\w-]+)`[,:] \S",
    re.MULTILINE,
)


def recording_jobs(root: Path) -> set[tuple[str, str]]:
    """The jobs that hold a secret or a token that may write and only record, as the
    SECURITY.md of a project names them."""
    return set(RECORDING.findall((root / "SECURITY.md").read_text(encoding="utf-8")))


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_privileged_job_blocks_the_hosts_that_it_doesnt_need(
    projects: dict[str, Path], project: str
) -> None:
    # A compromised action or tool in a job with the private key of the release app,
    # the signing key of a Nextcloud app, an OIDC token or a token that may write
    # could send them anywhere; audit mode only records it.
    root = ROOT if project == "blueprint" else projects[project]
    named = recording_jobs(root)
    target = delivery_of(root)
    audited = set()
    for name, job_id, job, runs_for in privileged_jobs(root):
        where = f"{name}: {job_id}"
        hardening = steps_using(job, "step-security/harden-runner")
        assert hardening == [job["steps"][0]], f"{where}: harden-runner first"
        policy = hardening[0]["with"]
        if policy["egress-policy"] == "audit":
            assert policy == {"egress-policy": "audit"}, where
            # One that runs here only for another delivery, the project doesn't name.
            if not runs_for or target in runs_for:
                audited.add((name, job_id))
            continue
        assert policy["egress-policy"] == "block", where
        assert hardening[0]["name"] == "Block every host that the job doesn't need"
        # No sudo and no Docker, but where the Nextcloud app installs krankerl.
        sudo = policy.get("disable-sudo-and-containers")
        assert sudo is True or (
            name == "build-release.yml"
            and sudo == "${{ vars.PUBLISH_TO != 'nextcloud-appstore' }}"
        ), where
        endpoints = policy["allowed-endpoints"]
        for endpoint in PER_TARGET.sub(lambda found: found[2], endpoints).split():
            assert ENDPOINT.fullmatch(endpoint), f"{where}: {endpoint}"
        # Every host that a step downloads from with curl, for the PUBLISH_TO that
        # the step runs for, or for one of them where it runs for every one.
        for step in job["steps"]:
            condition = re.search(
                r"env\.PUBLISH_TO == '([a-z-]+)'", str(step.get("if", ""))
            )
            targets = [condition[1]] if condition else PUBLISH_TARGETS
            for call in CURL.findall(step.get("run", "")):
                for host in re.findall(r"https://([a-z0-9.-]+)/", call):
                    assert any(
                        reaches(allowed_hosts(endpoints, target), host)
                        for target in targets
                    ), f"{where}: {host}"
    # SECURITY.md names every job that only records, and none that blocks, that is
    # gone or that runs only for another delivery, but the Renovate of the blueprint,
    # which runs in its repository for one that takes it (hub).
    hub = project == "blueprint" or answers_of(root)["renovate_runner"] == "hub"
    assert named == audited | ({("renovate.yml", "renovate")} if hub else set())
    # A package that publishes nowhere names no registry (issue 446).
    deliveries = {
        "pypi": ("release.yml", "pypi"),
        "npm": ("release.yml", "npm"),
        "ghcr": ("build-image.yml", "image"),
    }
    assert {job for key, job in deliveries.items() if key != target}.isdisjoint(named)


# A delivery that a job runs for, by its condition on PUBLISH_TO.
DELIVERY = re.compile(r"vars\.PUBLISH_TO == '([a-z-]+)'")


def privileged_jobs(
    root: Path,
) -> Iterator[tuple[str, str, Mapping[str, Any], set[str]]]:
    """Each job of a project's workflows that holds a secret, an OIDC token or a token
    that may write, with its workflow, its id and the deliveries that it runs for,
    none where it runs for each: by its own condition, or by that of the jobs that
    call its workflow. Not those of the issue assistant's templates, and not those
    that call a workflow, whose jobs block, here or in their repository."""
    flows = {name: parse(text) for name, text in workflows(root).items()}
    called: dict[str, set[str]] = {}
    for parsed in flows.values():
        for job in parsed["jobs"].values():
            uses = str(job.get("uses", ""))
            if uses.startswith("./.github/workflows/"):
                targets = set(DELIVERY.findall(str(job.get("if", "")))) or {""}
                called.setdefault(uses.rsplit("/", 1)[1], set()).update(targets)
    for name, parsed in flows.items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        # A workflow that a job calls for every delivery runs for each.
        by_callers = called.get(name, set())
        for job_id, job in parsed["jobs"].items():
            if "uses" in job or not privileged(job, parsed.get("permissions")):
                continue
            targets = set(DELIVERY.findall(str(job.get("if", ""))))
            if not targets and "" not in by_callers:
                targets = by_callers
            yield name, job_id, job, targets


def delivery_of(project: Path) -> str:
    """Where a project delivers its releases, as PUBLISH_TO of its settings says."""
    settings = Settings.load(project / ".github/repository.toml")
    return str(settings.variables["PUBLISH_TO"])


@pytest.mark.parametrize("runner", ["self", "mend"])
def test_security_md_names_the_renovate_that_only_records_where_it_runs(
    tmp_path: Path, runner: str
) -> None:
    # Renovate of a workflow in the repository itself only records, as the one of the
    # blueprint does; the Mend Renovate app runs outside the workflows.
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        renovate_runner=runner,
        **OCTO_APP,
    )

    audited = {
        (name, job_id)
        for name, job_id, job, targets in privileged_jobs(project)
        if steps_using(job, "step-security/harden-runner")[0]["with"]["egress-policy"]
        == "audit"
        and (not targets or "pypi" in targets)
    }
    assert delivery_of(project) == "pypi"
    assert ("release.yml", "pypi") in audited
    assert recording_jobs(project) == audited
    assert (("renovate.yml", "renovate") in audited) == (runner == "self")
    security = (project / "SECURITY.md").read_text(encoding="utf-8")
    assert "repo-blueprint), job `renovate`" not in security


@pytest.mark.parametrize("language", ["go", "java-kotlin", "rust", None])
def test_codeql_only_records_where_it_may_fetch_the_dependencies_of_the_code(
    tmp_path: Path, language: str | None
) -> None:
    # CodeQL may fetch the dependencies of Go, Java or Kotlin, and Rust from hosts that
    # no run has shown yet: with one of them, its job only records, and SECURITY.md
    # names it; with the others, it blocks every host but GitHub's (decision 0130).
    chosen = ["python", language] if language else ["python"]
    answers: dict[str, Any] = {"languages": chosen}
    project = render(
        tmp_path / "project",
        project_name="Demo Project",
        description="A project of another owner.",
        project_type="python-package",
        owner="octo-org",
        renovate_runner="mend",
        **answers,
        **OCTO_APP,
    )

    codeql = job_in(
        (project / ".github/workflows/codeql.yml").read_text(encoding="utf-8"), "codeql"
    )
    initialized = step_in(codeql, "Initialize the analysis")
    assert initialized["with"]["languages"] == ", ".join([*chosen, "actions"])
    hardening = codeql["steps"][0]
    names = names_of(codeql)
    security = (project / "SECURITY.md").read_text(encoding="utf-8")
    recording = {("release.yml", "pypi"), ("scorecard.yml", "analysis")}
    if language:
        assert hardening["name"] == "Record the network traffic of the job"
        assert hardening["with"] == {"egress-policy": "audit"}
        # Nothing waits for hosts that the job names, or for Docker that it keeps.
        assert names[1].startswith("actions/checkout@")
        assert WAIT_FOR_DOCKER not in names
        assert "website and zizmor: each" in security
        recording.add(("codeql.yml", "codeql"))
    else:
        assert hardening["name"] == "Block every host that the job doesn't need"
        assert hardening["with"]["egress-policy"] == "block"
        assert names[1:3] == [MAKE_SURE, WARM_UP]
        assert WAIT_FOR_DOCKER in names
        assert "website, CodeQL and zizmor: each" in security
    assert recording_jobs(project) == recording


# The actions that the Scorecard API accepts in the job that publishes its results
# (verify_workflow.go of ossf/scorecard-infra): a step without `uses`, such as one that
# waits for the hosts of Harden-Runner, makes the API refuse the results and the job fail.
SCORECARD_ACTIONS = {
    "actions/checkout",
    "actions/create-github-app-token",
    "actions/upload-artifact",
    "github/codeql-action/upload-sarif",
    "ossf/scorecard-action",
    "step-security/harden-runner",
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_job_of_scorecard_has_only_the_steps_that_its_api_accepts(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    found = []
    for name, text in workflows(root).items():
        for job_id, job in parse(text)["jobs"].items():
            steps = job.get("steps", [])
            uses = [str(step.get("uses", "")).split("@")[0] for step in steps]
            if "ossf/scorecard-action" not in uses:
                continue
            found.append((name, job_id))
            for step, action in zip(steps, uses, strict=True):
                assert "run" not in step, f"{name}: {job_id}: {step.get('name')}"
                assert action in SCORECARD_ACTIONS, f"{name}: {job_id}: {action}"
    assert found == [("scorecard.yml", "analysis")]


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_job_without_docker_waits_until_harden_runner_has_removed_it(
    projects: dict[str, Path], project: str
) -> None:
    # Harden-Runner removes Docker with apt-get in the background, and a job that
    # ends before it finishes hangs in "Cleaning up orphan processes" until its
    # timeout, which a short bot or the check of the title would reach.
    root = ROOT if project == "blueprint" else projects[project]
    scripts = set()
    for name, text in workflows(root).items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        for job_id, job in parse(text)["jobs"].items():
            hardening = steps_using(job, "step-security/harden-runner")
            sudo = (
                hardening[0]["with"].get("disable-sudo-and-containers")
                if hardening
                else None
            )
            where = f"{name}: {job_id}"
            names = [step.get("name") for step in job.get("steps") or []]
            if sudo is None:
                assert WAIT_FOR_DOCKER not in names, where
                continue
            assert names.count(WAIT_FOR_DOCKER) == 1, where
            index = names.index(WAIT_FOR_DOCKER)
            wait = job["steps"][index]
            # Where Docker stays, as in the build of a Nextcloud app, nothing waits.
            assert wait["if"] == (
                "always()"
                if sudo is True
                else "always() && vars.PUBLISH_TO != 'nextcloud-appstore'"
            ), where
            # Only the steps that explain a failure come after it, and not one that
            # Harden-Runner stopped, which would run without the block.
            for step in job["steps"][index + 1 :]:
                assert step.get("if") in (
                    "failure()",
                    "failure() && steps.blocks.outcome != 'failure'",
                ), f"{where}: {step.get('name')}"
            scripts.add(wait["run"])
    assert len(scripts) <= 1, scripts


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(("busy", "sleeps"), [(0, 0), (3, 3), (200, 120)])
def test_the_wait_for_docker_ends_once_apt_get_is_done_or_after_two_minutes(
    tmp_path: Path, busy: int, sleeps: int
) -> None:
    script = step_named(
        job_in(workflows(ROOT)["welcome.yml"], "welcome"), WAIT_FOR_DOCKER
    )["run"]
    # pgrep finds apt-get the first times it is asked.
    counter = tmp_path / "count"
    counter.write_text("0", encoding="utf-8")
    result, calls = run_workflow_step(
        tmp_path,
        script,
        tmp_path,
        {
            "pgrep": (
                f'n=$(( $(cat "{counter.as_posix()}") + 1 ))\n'
                f'echo "$n" > "{counter.as_posix()}"\n'
                f"(( n <= {busy} ))\n"
            ),
            "sleep": "",
        },
    )

    assert result.returncode == 0, result.stderr
    assert calls.count("sleep 1") == sleeps
    assert all(call in {"pgrep -x apt-get|dpkg", "sleep 1"} for call in calls), calls
    assert ("::warning::Harden-Runner still removes Docker" in result.stdout) == (
        busy > 120
    )


# An output of a job or a step whose name CodeQL takes for the commit of a pull request.
COMMIT_OF_A_JOB = re.compile(r"\b(needs|steps)\.[\w-]+\.outputs\.\w*(head|sha|commit)")


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_only_a_job_of_the_environment_release_checks_out_a_commit_of_another_job(
    projects: dict[str, Path], project: str
) -> None:
    # CodeQL takes a commit from the output of a job or a step, as the ref of
    # actions/checkout, for the code of a pull request, and its alert blocks the
    # merge or keeps the Findings failing; git checks such a commit out instead,
    # after the checkout of the branch of the run. A job of the environment release
    # runs only for main, which CodeQL knows.
    root = ROOT if project == "blueprint" else projects[project]
    for name, text in workflows(root).items():
        for job_id, job in parse(text)["jobs"].items():
            environment = job.get("environment")
            if isinstance(environment, Mapping):
                environment = environment.get("name")
            if environment == "release":
                continue
            for checkout in steps_using(job, "actions/checkout"):
                ref = str(checkout.get("with", {}).get("ref", ""))
                assert not COMMIT_OF_A_JOB.search(ref), (name, job_id, ref)


# The events that start a workflow with the rights of the repository for what someone
# else did: an issue, a comment or a discussion, a pull request, also a fork's, on the
# base branch, or the run of another workflow.
STARTED_BY_OTHERS = {
    "issues",
    "issue_comment",
    "discussion",
    "discussion_comment",
    "pull_request_target",
    "workflow_run",
}


# The text of an issue or a comment, which anyone may write.
UNTRUSTED_TEXT = re.compile(r"github\.event\.(issue|comment)\.(title|body)")


def checks_that_main_has(step: Mapping[str, Any], commit: str) -> bool:
    """Whether a step fails unless main has the commit: one whole SHA, which main is
    not ahead of."""
    script = str(step.get("run", ""))
    return (
        (step.get("env") or {}).get("SHA") == commit
        and '[[ "$SHA" =~ ^[0-9a-f]{40}$ ]]' in script
        and re.search(r'compare/\$SHA\.\.\.main" --jq \.behind_by\)" == 0 \]\]', script)
        is not None
    )


def checkouts_against_the_rules(workflow: Mapping[str, Any]) -> list[str]:
    """The checkouts of a parsed workflow that keep the token in .git/config, or that
    check out more than the default branch where others start the workflow: neither
    github.ref, which names it for these events, nor a commit that a step before
    checked that main has."""
    events = workflow["on"]
    started_by_others = not STARTED_BY_OTHERS.isdisjoint(
        [events] if isinstance(events, str) else events
    )
    found = []
    for job_id, job in workflow["jobs"].items():
        steps = job.get("steps") or []
        for number, step in enumerate(steps, start=1):
            if not str(step.get("uses", "")).startswith("actions/checkout@"):
                continue
            where = f"{job_id}: step {number}"
            options = step.get("with") or {}
            if options.get("persist-credentials") is not False:
                found.append(f"{where}: keeps the token")
            ref = options.get("ref")
            if not started_by_others or ref in (None, "${{ github.ref }}"):
                continue
            if not any(
                checks_that_main_has(other, ref) for other in steps[: number - 1]
            ):
                found.append(f"{where}: checks out {ref}")
    return found


CHECKOUT = "actions/checkout@" + "a" * 40


# The two lines of a step that checks that main has the commit in SHA.
IS_A_COMMIT = '[[ "$SHA" =~ ^[0-9a-f]{40}$ ]]\n'


MAIN_HAS_IT = (
    '[[ "$(gh api "repos/$GH_REPO/compare/$SHA...main" --jq .behind_by)" == 0 ]]\n'
)


CHECKS_THAT_MAIN_HAS = {
    "env": {"SHA": "${{ needs.start.outputs.sha }}"},
    "run": IS_A_COMMIT + MAIN_HAS_IT,
}


def checkout_of(ref: str | None = None, credentials: bool = False) -> dict[str, Any]:
    options: dict[str, Any] = {"persist-credentials": credentials}
    if ref is not None:
        options["ref"] = ref
    return {"uses": CHECKOUT, "with": options}


@pytest.mark.parametrize(
    ("events", "steps", "found"),
    [
        ("push", [checkout_of()], []),
        ("push", [{"uses": CHECKOUT}], ["a: step 1: keeps the token"]),
        (["push"], [checkout_of(credentials=True)], ["a: step 1: keeps the token"]),
        # A commit of a pull request, where the workflow runs with its own rights.
        ({"pull_request": None}, [checkout_of("${{ github.head_ref }}")], []),
        ({"workflow_run": {}}, [checkout_of()], []),
        ({"issue_comment": {}}, [checkout_of("${{ github.ref }}")], []),
        (
            {"pull_request_target": {}},
            [checkout_of("${{ github.event.pull_request.head.sha }}")],
            ["a: step 1: checks out ${{ github.event.pull_request.head.sha }}"],
        ),
        (
            ["issues", "workflow_dispatch"],
            [checkout_of("refs/pull/1/head")],
            ["a: step 1: checks out refs/pull/1/head"],
        ),
        (
            {"workflow_run": {}},
            [CHECKS_THAT_MAIN_HAS, checkout_of("${{ needs.start.outputs.sha }}")],
            [],
        ),
        # The check comes after the checkout, or checks another commit, or only that
        # the commit is one.
        (
            {"workflow_run": {}},
            [checkout_of("${{ needs.start.outputs.sha }}"), CHECKS_THAT_MAIN_HAS],
            ["a: step 1: checks out ${{ needs.start.outputs.sha }}"],
        ),
        (
            {"workflow_run": {}},
            [CHECKS_THAT_MAIN_HAS, checkout_of("${{ needs.other.outputs.sha }}")],
            ["a: step 2: checks out ${{ needs.other.outputs.sha }}"],
        ),
        (
            {"discussion": {}},
            [
                {**CHECKS_THAT_MAIN_HAS, "run": IS_A_COMMIT},
                checkout_of("${{ needs.start.outputs.sha }}"),
            ],
            ["a: step 2: checks out ${{ needs.start.outputs.sha }}"],
        ),
        (
            {"discussion_comment": {}},
            [
                {**CHECKS_THAT_MAIN_HAS, "run": MAIN_HAS_IT},
                checkout_of("${{ needs.start.outputs.sha }}"),
            ],
            ["a: step 2: checks out ${{ needs.start.outputs.sha }}"],
        ),
    ],
)
def test_a_checkout_against_the_rules_is_found(
    events: object, steps: list[dict[str, Any]], found: list[str]
) -> None:
    workflow = {"on": events, "jobs": {"a": {"steps": steps}, "b": {"uses": "./b.yml"}}}
    assert checkouts_against_the_rules(workflow) == found


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_checkout_keeps_no_token_and_one_that_others_start_runs_main(
    projects: dict[str, Path], project: str
) -> None:
    # The token in .git/config would reach every later step and every artifact of the
    # folder (zizmor: artipacked). A workflow that others start has the rights of the
    # repository, which code of a pull request must never get. A repository whose
    # tests walk its workflows leaves the blueprint's to these.
    root = ROOT if project == "blueprint" else projects[project]
    found = {
        name: checkouts_against_the_rules(parse(text))
        for name, text in workflows(root).items()
    }
    assert {name: flaws for name, flaws in found.items() if flaws} == {}


def values_in_scripts(workflow: Mapping[str, Any]) -> list[str]:
    """The steps of a parsed workflow that write an expression into their script,
    where bash runs what it expands to, and the environments of the workflow, of a
    job and of a step that take the text of an issue or a comment."""
    found = [
        f"{where}: the text of an issue or a comment"
        for where, settings in [
            ("workflow", workflow),
            *((job_id, job) for job_id, job in workflow["jobs"].items()),
        ]
        if UNTRUSTED_TEXT.search(values_of(settings.get("env") or {}))
    ]
    for job_id, job in workflow["jobs"].items():
        for number, step in enumerate(job.get("steps") or [], start=1):
            where = f"{job_id}: step {number}"
            if "${{" in str(step.get("run", "")):
                found.append(f"{where}: an expression in the script")
            if UNTRUSTED_TEXT.search(values_of(step.get("env") or {})):
                found.append(f"{where}: the text of an issue or a comment")
    return found


@pytest.mark.parametrize(
    ("workflow", "found"),
    [
        ({"jobs": {"a": {"steps": [{"run": 'echo "$TITLE"'}]}}}, []),
        (
            {"jobs": {"a": {"steps": [{"run": "echo ${{ github.ref }}"}]}}},
            ["a: step 1: an expression in the script"],
        ),
        ({"jobs": {"a": {"steps": [{"uses": "./a", "with": {"b": "${{ c }}"}}]}}}, []),
        (
            {"jobs": {"a": {"env": {"TITLE": "${{ github.event.issue.title }}"}}}},
            ["a: the text of an issue or a comment"],
        ),
        (
            {
                "env": {"BODY": "${{ github.event.comment.body }}"},
                "jobs": {"a": {"steps": []}},
            },
            ["workflow: the text of an issue or a comment"],
        ),
        (
            {
                "jobs": {
                    "a": {
                        "steps": [
                            {"run": "true"},
                            {
                                "env": {"BODY": "${{ github.event.issue.body }}"},
                                "run": "true",
                            },
                        ]
                    }
                }
            },
            ["a: step 2: the text of an issue or a comment"],
        ),
        # Its number and the title of a pull request are no text of an issue.
        (
            {
                "jobs": {
                    "a": {
                        "steps": [
                            {
                                "env": {
                                    "NUMBER": "${{ github.event.issue.number }}",
                                    "TITLE": "${{ github.event.pull_request.title }}",
                                },
                                "run": "true",
                            }
                        ]
                    }
                }
            },
            [],
        ),
    ],
)
def test_a_value_that_reaches_a_script_past_its_environment_is_found(
    workflow: dict[str, Any], found: list[str]
) -> None:
    assert values_in_scripts(workflow) == found


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_values_reach_a_script_only_through_its_environment(
    projects: dict[str, Path], project: str
) -> None:
    # bash runs what an expression in a script expands to, such as a title that someone
    # wrote (zizmor: template-injection); from the environment, the script reads a value
    # as text. The text of an issue or a comment reaches no environment at all: a script
    # reads it from the event or the API, where it can't pass for a variable of the
    # runner. A repository whose tests walk its workflows leaves the blueprint's to
    # these.
    root = ROOT if project == "blueprint" else projects[project]
    found = {
        name: values_in_scripts(parse(text)) for name, text in workflows(root).items()
    }
    assert {name: flaws for name, flaws in found.items() if flaws} == {}


SKIPPED_BY_THE_SETTINGS = "${{ needs.start.outputs.skip_wait }}"


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_job_that_blocks_waits_until_harden_runner_lets_its_hosts_through(
    projects: dict[str, Path], project: str
) -> None:
    # An address that the runner asked for past Harden-Runner stays in the cache of
    # systemd-resolved for up to a minute, and Harden-Runner blocks it until then, so
    # the first step that needs a host would fail (step-security/harden-runner#708).
    root = ROOT if project == "blueprint" else projects[project]
    scripts = set()
    for name, text in workflows(root).items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        for job_id, job in parse(text)["jobs"].items():
            where = f"{name}: {job_id}"
            steps = job.get("steps") or []
            hardening = steps_using(job, "step-security/harden-runner")
            policy = hardening[0]["with"]["egress-policy"] if hardening else None
            if policy not in ("block", BY_THE_SETTINGS):
                assert WARM_UP not in [step.get("name") for step in steps], where
                continue
            # Before every step that could need a host, but the one that lets
            # Harden-Runner see the lookups of DNS and the one that makes sure that it
            # blocks, and for just the hosts that the job allows, by the same words, so
            # that they can't drift apart; where the settings of the project decide,
            # only when they block.
            after = steps.index(hardening[0]) + 1
            if steps[after].get("name") == SEE_LOOKUPS:
                after += 1
            # The step that makes sure that Harden-Runner blocks comes first.
            if steps[after].get("name") == MAKE_SURE:
                after += 1
            warm_up = steps[after]
            assert warm_up["name"] == WARM_UP, where
            assert warm_up.get("if") == (
                None if policy == "block" else "needs.start.outputs.policy == 'block'"
            ), where
            allowed = hardening[0]["with"]["allowed-endpoints"]
            # The settings of the project may leave hosts of their own out of it.
            assert warm_up["env"] == (
                {"HOSTS": allowed}
                if policy == "block"
                else {"HOSTS": allowed, "SKIP_WAIT": SKIPPED_BY_THE_SETTINGS}
            ), where
            # Two minutes, and a last try of 5 s for each host, of a job of 5 minutes.
            assert warm_up["timeout-minutes"] == 4, where
            scripts.add(warm_up["run"])
    assert len(scripts) <= 1, scripts


def warm_up(
    tmp_path: Path,
    blocked: int,
    blocked_with: int = 7,
    hosts: str = "api.github.com:443 *.actions.githubusercontent.com:443 github.com:443",
    **variables: str,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    script = step_named(job_in(workflows(ROOT)["welcome.yml"], "welcome"), WARM_UP)[
        "run"
    ]
    # curl fails the first times that it is asked, with the code of a host that it
    # can't reach unless the test names another, and each look at the clock takes 3 s.
    tries = tmp_path / "tries"
    tries.write_text("0", encoding="utf-8")
    clock = tmp_path / "clock"
    clock.write_text("1000", encoding="utf-8")
    return run_workflow_step(
        tmp_path,
        script,
        tmp_path,
        {
            "curl": (
                f'n=$(( $(cat "{tries.as_posix()}") + 1 ))\n'
                f'echo "$n" > "{tries.as_posix()}"\n'
                f"(( n > {blocked} )) || exit {blocked_with}\n"
            ),
            "date": (
                f'now=$(cat "{clock.as_posix()}")\n'
                f'echo "$((now + 3))" > "{clock.as_posix()}"\n'
                'echo "$now"\n'
            ),
            "sleep": "",
        },
        (),
        HOSTS=hosts,
        **variables,
    )


PROBE = "curl --silent --head --connect-timeout 3 --max-time 5 --output /dev/null "


def probes(calls: list[str]) -> list[str]:
    """The addresses that the warm-up asked, in their order."""
    return [call.removeprefix(PROBE) for call in calls if call.startswith("curl ")]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_warm_up_asks_each_host_once_when_harden_runner_lets_it_through(
    tmp_path: Path,
) -> None:
    result, calls = warm_up(tmp_path, 0)

    assert result.returncode == 0, result.stderr
    # The wildcard names no host to ask.
    assert probes(calls) == ["https://api.github.com:443/", "https://github.com:443/"]
    assert not any(call.startswith("sleep") for call in calls)
    assert "::warning::" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_warm_up_asks_each_host_on_its_own_port(tmp_path: Path) -> None:
    # A host that the job allows only on port 80, such as a mirror of apt, is blocked
    # on 443: asking there kept the job waiting two minutes and warned on every run.
    result, calls = warm_up(
        tmp_path, 0, hosts="archive.ubuntu.com:80 ghcr.io:443 git.example.org:9418"
    )

    assert result.returncode == 0, result.stderr
    assert probes(calls) == [
        "http://archive.ubuntu.com:80/",
        "https://ghcr.io:443/",
        "https://git.example.org:9418/",
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "code",
    [
        pytest.param(6, id="the name can't be resolved"),
        pytest.param(7, id="the address can't be reached"),
        pytest.param(28, id="no answer in time"),
    ],
)
def test_the_warm_up_asks_again_until_harden_runner_lets_the_host_through(
    tmp_path: Path, code: int
) -> None:
    result, calls = warm_up(tmp_path, 3, code)

    assert result.returncode == 0, result.stderr
    assert probes(calls).count("https://api.github.com:443/") == 4
    assert probes(calls).count("https://github.com:443/") == 1
    assert calls.count("sleep 3") == 3
    assert result.stdout.count("Harden-Runner still blocks api.github.com:443") == 3
    assert "::warning::" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "code",
    [
        pytest.param(35, id="another protocol than TLS"),
        pytest.param(52, id="an empty answer"),
        pytest.param(1, id="a protocol that curl doesn't speak"),
    ],
)
def test_a_host_that_answers_in_another_way_is_through(
    tmp_path: Path, code: int
) -> None:
    # Only the connection counts: a port that speaks no HTTP, such as one of SSH, would
    # otherwise keep the job waiting for nothing.
    result, calls = warm_up(tmp_path, 10_000, code, hosts="git.example.org:22")

    assert result.returncode == 0, result.stderr
    assert probes(calls) == ["https://git.example.org:22/"]
    assert not any(call.startswith("sleep") for call in calls)
    assert "Harden-Runner still blocks" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_warm_up_leaves_out_the_hosts_that_the_job_skips(tmp_path: Path) -> None:
    # Only the very endpoints that SKIP_WAIT names, never one that merely starts the
    # same or another port of the same host.
    result, calls = warm_up(
        tmp_path,
        0,
        hosts="ghcr.io:443 launchpad.net:443 launchpadlibrarian.net:443 "
        "launchpad.net:80",
        SKIP_WAIT="launchpad.net:443 brands.example.org:443",
    )

    assert result.returncode == 0, result.stderr
    assert probes(calls) == [
        "https://ghcr.io:443/",
        "https://launchpadlibrarian.net:443/",
        "http://launchpad.net:80/",
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_warm_up_warns_after_two_minutes_and_leaves_the_failure_to_the_step(
    tmp_path: Path,
) -> None:
    # A host that doesn't answer may be one that this run doesn't need.
    result, calls = warm_up(tmp_path, 10_000)

    assert result.returncode == 0, result.stderr
    # At most 40 tries of 3 s for the first host, and then one for each other host.
    assert probes(calls).count("https://api.github.com:443/") == 40
    assert probes(calls).count("https://github.com:443/") == 1
    assert calls.count("sleep 3") == 39
    for endpoint in ("api.github.com:443", "github.com:443"):
        assert (
            f"::warning::Harden-Runner still blocks {endpoint} after two minutes"
            in result.stdout
        )


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_job_that_blocks_stops_when_harden_runner_doesnt(
    projects: dict[str, Path], project: str
) -> None:
    # Harden-Runner goes on without its agent when the agent can't be downloaded, as in
    # GitHub's outage of 8 November 2026, so a job that blocks would reach every host
    # with its secrets and tokens (decision 0134). Each one makes sure that the agent
    # runs, right after Harden-Runner and the step that lets it see the lookups of DNS,
    # before the warm-up and every other step that could need a host.
    root = ROOT if project == "blueprint" else projects[project]
    scripts = set()
    for name, text in workflows(root).items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        for job_id, job in parse(text)["jobs"].items():
            where = f"{name}: {job_id}"
            steps = job.get("steps") or []
            names = [step.get("name") for step in steps]
            hardening = steps_using(job, "step-security/harden-runner")
            policy = hardening[0]["with"]["egress-policy"] if hardening else None
            if policy not in ("block", BY_THE_SETTINGS):
                assert MAKE_SURE not in names, where
                continue
            assert names.count(MAKE_SURE) == 1, where
            after = steps.index(hardening[0]) + 1
            if names[after] == SEE_LOOKUPS:
                after += 1
            check = steps[after]
            assert check["name"] == MAKE_SURE, where
            assert names[after + 1] == WARM_UP, where
            # Where the settings of the project decide, only when they block.
            assert check.get("if") == (
                None if policy == "block" else "needs.start.outputs.policy == 'block'"
            ), where
            assert "env" not in check, where
            # Half a minute for an agent that is still starting.
            assert check["timeout-minutes"] == 1, where
            scripts.add(check["run"])
            # The steps that run after a failure, such as those that explain it or
            # comment, would run without the block: only the wait for the removal of
            # Docker, which needs no host, runs after this step stopped the job.
            assert check["id"] == "blocks", where
            # A step that only follows a step after this one, which didn't run, needs
            # no guard of its own.
            later_ids = {found.get("id") for found in steps[after + 1 :]} - {None}
            for later in steps[after + 1 :]:
                condition = str(later.get("if", ""))
                follows = set(
                    re.findall(
                        r"steps\.([\w-]+)\.(?:outcome == 'failure'|outputs\.)",
                        condition,
                    )
                )
                if (
                    later.get("name") == WAIT_FOR_DOCKER
                    or not re.search(r"always\(\)|failure\(\)|cancelled\(\)", condition)
                    or (follows and follows <= later_ids and "||" not in condition)
                ):
                    continue
                assert "steps.blocks.outcome != 'failure'" in condition, (
                    where,
                    later.get("name"),
                )
    assert len(scripts) <= 1, scripts
    if project == "blueprint":
        assert scripts


def make_sure(
    tmp_path: Path,
    files: Mapping[str, str],
    active: bool = True,
    starts_after: int = 0,
    installed: bool = True,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Runs the step with the folder of the agent in a folder of its own, which
    Harden-Runner made unless it didn't install the agent, and with a systemctl that
    finds the service of the agent active or not; with starts_after, the agent writes
    its status at that call of sleep. The result, and the calls."""
    script = step_named(job_in(workflows(ROOT)["welcome.yml"], "welcome"), MAKE_SURE)[
        "run"
    ]
    runner = tmp_path / "runner"
    if installed:
        (runner / "home/agent").mkdir(parents=True)
    for path, content in files.items():
        (runner / path).parent.mkdir(parents=True, exist_ok=True)
        (runner / path).write_text(content, encoding="utf-8")
    root = runner.as_posix()
    script = script.replace("/home/agent/", f"{root}/home/agent/")
    sleeps = tmp_path / "sleeps"
    sleeps.write_text("0", encoding="utf-8")
    status = f"{root}/home/agent/agent.status"
    starts = (
        f'(( n < {starts_after} )) || printf Initialized > "{status}"\n'
        if starts_after
        else ""
    )
    return run_workflow_step(
        tmp_path,
        script,
        tmp_path,
        {
            "systemctl": "" if active else "exit 3\n",
            "sleep": (
                f'n=$(( $(cat "{sleeps.as_posix()}") + 1 ))\n'
                f'echo "$n" > "{sleeps.as_posix()}"\n{starts}'
            ),
        },
    )


AGENT = "home/agent/agent"


AGENT_STATUS = "home/agent/agent.status"


DOESNT_BLOCK = "::error title=Harden-Runner doesn't block::Harden-Runner "


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_goes_on_when_the_agent_of_harden_runner_blocks(
    tmp_path: Path,
) -> None:
    result, calls = make_sure(tmp_path, {AGENT: "", AGENT_STATUS: "Initialized"})

    assert result.returncode == 0, result.stderr
    assert calls == ["systemctl is-active --quiet agent"]
    assert "::error" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_stops_at_once_when_the_agent_of_harden_runner_wasnt_downloaded(
    tmp_path: Path,
) -> None:
    # As in paperless-sync on 8 November 2026: three answers 504, and Harden-Runner went
    # on without its agent. No agent will come, so the job doesn't wait for one.
    result, calls = make_sure(tmp_path, {})

    assert result.returncode == 1
    assert calls == []
    assert (
        f"{DOESNT_BLOCK}couldn't download its agent, mostly in an outage of GitHub "
        "(https://www.githubstatus.com), so this job would reach every host"
    ) in result.stdout
    assert "That is no problem of the change: run the job again." in result.stdout
    assert "The status of the agent: none" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_stops_at_once_when_harden_runner_didnt_install_its_agent(
    tmp_path: Path,
) -> None:
    # Harden-Runner returns before it makes the folder of the agent when StepSecurity
    # answers that it is unavailable, or the repository skips it: no outage of GitHub.
    result, calls = make_sure(tmp_path, {}, installed=False)

    assert result.returncode == 1
    assert calls == []
    assert (
        f"{DOESNT_BLOCK}didn't install its agent, as StepSecurity said that it is "
        "unavailable or the repository skips it (the log of its step says which), "
        "so this job would reach every host"
    ) in result.stdout
    assert "githubstatus" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_waits_for_an_agent_of_harden_runner_that_is_still_starting(
    tmp_path: Path,
) -> None:
    result, calls = make_sure(tmp_path, {AGENT: ""}, starts_after=3)

    assert result.returncode == 0, result.stderr
    assert calls == ["sleep 1"] * 3 + ["systemctl is-active --quiet agent"]
    assert "::error" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_stops_when_the_agent_of_harden_runner_doesnt_start(
    tmp_path: Path,
) -> None:
    # Half a minute, then the job stops instead of running without its block.
    result, calls = make_sure(tmp_path, {AGENT: ""})

    assert result.returncode == 1
    assert calls == ["sleep 1"] * 30
    assert f"{DOESNT_BLOCK}has an agent that didn't start, so" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_stops_when_the_agent_of_harden_runner_failed(tmp_path: Path) -> None:
    # The agent says so in its status, and the log of the job shows it.
    failed = "Error reading config file unexpected end of JSON input"
    result, calls = make_sure(tmp_path, {AGENT: "", AGENT_STATUS: failed})

    assert result.returncode == 1
    assert calls == []
    assert f"{DOESNT_BLOCK}has an agent that didn't start, so" in result.stdout
    assert f"The status of the agent: {failed}" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_job_stops_when_the_agent_of_harden_runner_stopped(tmp_path: Path) -> None:
    # An agent that fails after it started takes its firewall away and ends.
    result, calls = make_sure(
        tmp_path, {AGENT: "", AGENT_STATUS: "Initialized"}, active=False
    )

    assert result.returncode == 1
    assert calls == ["systemctl is-active --quiet agent"]
    assert f"{DOESNT_BLOCK}has an agent that stopped, so" in result.stdout


AGENT_LOG = "home/agent/agent.log"


# The lines of the agent's log when one lookup of a host that it allows failed, as in
# the stops of 17 November 2026 (step-security/agent v0.18.1, agent.go 179 to 187).
REVERTED = "[2026-11-17 09:12:01] Reverted changes\n"


FAILED_LOOKUP = (
    "[2026-11-17 09:12:01] Error resolving allowed domain error in response from "
    "dns.google unable to resolve domain productionresultssa121.blob.core.windows.net."
    ", status 2"
)


UNREACHABLE_LOOKUP = (
    "[2026-11-17 09:12:01] Error resolving allowed domain error in response from "
    'dns.google error in response from dns.google Get "https://cloudflare-dns.com/'
    'dns-query?name=fulcio.sigstore.dev.&type=A": dial tcp 1.1.1.1:443: i/o timeout'
)


# The lines of the log of agent v0.18.2, which Harden-Runner v2.24.0 installs: when
# dns.google fails, it asks cloudflare-dns.com, and when that fails too, it names the
# host in a line of its own before it returns (dnsproxy.go, ResolveDomain). Its error
# still begins with dns.google, and one for an answer that isn't JSON names no host,
# as in paperless-sync's Area labels run 45176241603 of v2.23.0.
NOT_JSON = (
    "error in response from dns.google invalid character '<' looking for beginning of "
    "value"
)


BOTH_FAILED = (
    "Thu, 10 Dec 2026 06:14:03 GMT: dns.google failed to resolve "
    f"productionresultssa7.blob.core.windows.net.: {NOT_JSON}, retrying with "
    "cloudflare-dns.com\n"
    "Thu, 10 Dec 2026 06:14:03 GMT: cloudflare-dns.com failed to resolve "
    f"productionresultssa7.blob.core.windows.net.: {NOT_JSON}\n"
    f"Thu, 10 Dec 2026 06:14:03 GMT: Error resolving allowed domain {NOT_JSON}\n"
    "Thu, 10 Dec 2026 06:14:03 GMT: Reverted changes\n"
)


# A host that dns.google failed and cloudflare-dns.com then resolved, before the host
# that failed at both: it took nothing away.
RESOLVED_AT_CLOUDFLARE = (
    "Thu, 10 Dec 2026 06:14:02 GMT: dns.google failed to resolve github.com.: error in "
    "response from dns.google unable to resolve domain github.com., status 2, retrying "
    "with cloudflare-dns.com\n"
    "Thu, 10 Dec 2026 06:14:02 GMT: cloudflare-dns.com resolved github.com.\n"
)


AT_BOTH_RESOLVERS = (
    "the lookup of productionresultssa7.blob.core.windows.net, a host that it allows, "
    "failed at both of its resolvers"
)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("log", "cause"),
    [
        (
            f"{FAILED_LOOKUP}\n{REVERTED}",
            "a single lookup of productionresultssa121.blob.core.windows.net, a host "
            "that it allows, failed",
        ),
        (
            f"{UNREACHABLE_LOOKUP}\n{REVERTED}",
            "a single lookup of fulcio.sigstore.dev, a host that it allows, failed",
        ),
        (BOTH_FAILED, AT_BOTH_RESOLVERS),
        (f"{RESOLVED_AT_CLOUDFLARE}{BOTH_FAILED}", AT_BOTH_RESOLVERS),
    ],
    ids=["failed", "unreachable", "both-resolvers", "after-one-that-resolved"],
)
def test_the_job_stops_at_once_when_one_lookup_took_the_agent_away(
    tmp_path: Path, log: str, cause: str
) -> None:
    # The agent looks up every host that it allows before its firewall stands, and takes
    # itself away when one lookup fails (#1006): it writes no status, so the job needn't
    # wait half a minute for one, and the annotation names the host instead of an
    # agent that didn't start. Since v2.24.0 such a stop means that both resolvers
    # failed, and the host comes from the line of cloudflare-dns.com, never from a host
    # that it resolved after dns.google failed (#1279). The words that the bots look
    # for stay.
    result, calls = make_sure(tmp_path, {AGENT: "", AGENT_LOG: log})

    assert result.returncode == 1
    assert calls == []
    assert (
        f"{DOESNT_BLOCK}has an agent that took itself away again because {cause}, "
        f"which is no outage, so this job {STOPPED}. That is no problem of the change: "
        "run the job again."
    ) in result.stdout
    lookup = next(line for line in log.splitlines() if "Error resolving" in line)
    assert f"The log of the agent: {lookup}\n" in result.stdout
    assert "didn't start" not in result.stdout
    assert "github.com" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_failed_lookup_without_a_host_in_the_log_still_names_the_cause(
    tmp_path: Path,
) -> None:
    lookup = "[2026-11-17 09:12:01] Error resolving allowed domain unexpected EOF\n"
    result, calls = make_sure(tmp_path, {AGENT: "", AGENT_LOG: f"{lookup}{REVERTED}"})

    assert result.returncode == 1
    assert calls == []
    assert (
        f"{DOESNT_BLOCK}has an agent that took itself away again because a single "
        "lookup of a host that it allows failed, which is no outage, so"
    ) in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_an_agent_that_took_its_changes_back_for_another_cause_keeps_its_words(
    tmp_path: Path,
) -> None:
    # It took them back, as for a DNS server that it couldn't set, and writes no status:
    # the job stops at once, in the words of an agent that didn't start.
    log = "[2026-11-17 09:12:01] Error setting DNS server exit status 1\n"
    result, calls = make_sure(tmp_path, {AGENT: "", AGENT_LOG: f"{log}{REVERTED}"})

    assert result.returncode == 1
    assert calls == []
    assert f"{DOESNT_BLOCK}has an agent that didn't start, so" in result.stdout
    assert "The log of the agent" not in result.stdout


def test_a_check_whose_job_blocks_explains_a_harden_runner_that_doesnt() -> None:
    # The PR coach shows the explanation of the check that failed, which would only
    # speak of what the check looks at: one whose job blocks also says what the step
    # that stops it without Harden-Runner means, and that it is no problem of the change.
    catalog = Catalog.load(ROOT)
    explained = set()
    for text in workflows(ROOT).values():
        for job_id, job in parse(text)["jobs"].items():
            if MAKE_SURE not in [step.get("name") for step in job.get("steps") or []]:
                continue
            entry = catalog.check(str(job.get("name", job_id)))
            if entry is None:
                continue
            assert f"*{MAKE_SURE}* stopped the job" in " ".join(
                entry.problem.split()
            ), entry.key
            explained.add(entry.key)
    assert "conventional title" in explained


SEE_LOOKUPS = "Let Harden-Runner see the DNS lookups"


# The condition of the step in a job that blocks and keeps sudo, by the way that it
# keeps it: always, or only for the kind that needs Docker for its build.
KEEPS_SUDO = {
    None: None,
    "${{ vars.PUBLISH_TO != 'nextcloud-appstore' }}": (
        "vars.PUBLISH_TO == 'nextcloud-appstore'"
    ),
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_job_that_blocks_and_keeps_sudo_lets_harden_runner_see_its_dns_lookups(
    projects: dict[str, Path], project: str
) -> None:
    # Harden-Runner takes GitHub's DNS experiment away unless its feature flags say
    # no; a job with sudo makes sure, right after it, as HomeDarts' jobs with
    # containers do (homedarts-for-autodarts#525). A job without sudo can't, and in a
    # job that only records its traffic, the experiment drops nothing.
    root = ROOT if project == "blueprint" else projects[project]
    scripts = set()
    for name, text in workflows(root).items():
        if name in ISSUE_ASSISTANT_WORKFLOWS:
            continue
        for job_id, job in parse(text)["jobs"].items():
            where = f"{name}: {job_id}"
            steps = job.get("steps") or []
            names = [step.get("name") for step in steps]
            hardening = steps_using(job, "step-security/harden-runner")
            settings = hardening[0]["with"] if hardening else {}
            policy = settings.get("egress-policy")
            sudo = settings.get("disable-sudo-and-containers")
            if policy not in ("block", BY_THE_SETTINGS) or sudo is True:
                assert SEE_LOOKUPS not in names, where
                continue
            see = steps[steps.index(hardening[0]) + 1]
            assert see["name"] == SEE_LOOKUPS, where
            assert names.count(SEE_LOOKUPS) == 1, where
            # Where the settings of the project decide, only when they block.
            assert see.get("if") == (
                "needs.start.outputs.policy == 'block'"
                if policy == BY_THE_SETTINGS
                else KEEPS_SUDO[sudo]
            ), where
            scripts.add(see["run"])
    assert len(scripts) <= 1, scripts
    if project == "blueprint":
        assert scripts


def see_lookups(
    tmp_path: Path, files: Mapping[str, str], fails: str = "false"
) -> tuple[subprocess.CompletedProcess[str], list[str], str]:
    """Runs the step with the files of the runner in a folder of their own, and with a
    sudo that fails for the commands that the condition `fails` matches; the result,
    the calls and the folder."""
    script = step_named(
        job_in(workflows(ROOT)["screenshot-bot.yml"], "render"), SEE_LOOKUPS
    )["run"]
    runner = tmp_path / "runner"
    for path, content in files.items():
        (runner / path).parent.mkdir(parents=True, exist_ok=True)
        (runner / path).write_text(content, encoding="utf-8")
    root = runner.as_posix()
    script = re.sub(r"(?<![\w/])/(etc|run)/", lambda found: root + found[0], script)
    result, calls = run_workflow_step(
        tmp_path, script, tmp_path, {"sudo": f"if {fails}; then exit 1; fi\n"}
    )
    return result, calls, root


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_dns_step_does_nothing_on_a_runner_without_githubs_experiment(
    tmp_path: Path,
) -> None:
    result, calls, _ = see_lookups(
        tmp_path, {"etc/resolv.conf": "nameserver 127.0.0.53\n"}
    )

    assert result.returncode == 0, result.stderr
    assert calls == []
    assert "::notice::" not in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "files",
    [
        {"etc/systemd/resolved.conf.d/90-egress-proxy.conf": "[Resolve]\n"},
        {"run/systemd/resolved.conf.d/90-egress-proxy.conf": "[Resolve]\n"},
        {"etc/resolv.conf": "nameserver 127.0.0.100\n"},
    ],
)
def test_the_dns_step_takes_githubs_experiment_away(
    tmp_path: Path, files: Mapping[str, str]
) -> None:
    # The services of the experiment may be gone already, which fails nothing.
    result, calls, root = see_lookups(
        tmp_path, files, '[[ "$1 $2" == "systemctl stop" || $1 == resolvectl ]]'
    )

    assert result.returncode == 0, result.stderr
    dropin = "systemd/resolved.conf.d/90-egress-proxy.conf"
    stub = f"{root}/run/systemd/resolve/stub-resolv.conf"
    assert calls == [
        f"sudo rm -f {root}/etc/{dropin} {root}/run/{dropin}",
        "sudo systemctl restart systemd-resolved",
        f"sudo ln -sfn {stub} {root}/etc/resolv.conf",
        "sudo systemctl stop egress-dns-resolver.service egress-outbound-proxy.service",
        "sudo resolvectl flush-caches",
    ]
    assert "::notice::GitHub's DNS experiment is on this runner" in result.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_dns_step_fails_when_it_cant_take_the_experiment_away(
    tmp_path: Path,
) -> None:
    # Harden-Runner would block the hosts of the job until its time limit; the failure
    # says so at once.
    result, calls, _ = see_lookups(
        tmp_path,
        {"etc/resolv.conf": "nameserver 127.0.0.100\n"},
        "[[ $1 == systemctl ]]",
    )

    assert result.returncode != 0
    assert calls[-1] == "sudo systemctl restart systemd-resolved"


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_tells_coding_agents_to_leave_the_files_of_the_blueprint_to_it(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    agents = (project / "AGENTS.md").read_text(encoding="utf-8")
    # The rule names the list that the check lint reads, which holds this file and the
    # workflows of the blueprint, so that an agent can look a file up before it
    # changes it.
    never = section_of(agents, "## Never")
    rule = "a file of the blueprint here, one that `.github/blueprint/owned.txt` lists"
    assert rule in never
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert {"AGENTS.md", ".github/workflows/lint.yml"} <= set(owned.splitlines())
    # A test of issue-assistant that named the jobs of the blueprint's screenshot bot
    # failed two of its five updates before it left the workflows of owned.txt alone:
    # the tests and checks of a project leave them to the tests of the blueprint, which
    # hold the rules of every workflow, such as these two, in every kind.
    files = section_of(
        agents, "## The files of this project and those of the blueprint"
    )
    assert (
        "- **The tests and the checks of this project leave the files of the blueprint"
        " to the blueprint,** whose own tests hold its rules for them in every kind of project"
    ) in files
    assert "skips those that `.github/blueprint/owned.txt` lists" in files
    for held in (
        test_every_action_is_pinned_to_a_commit,
        test_every_checkout_keeps_no_token_and_one_that_others_start_runs_main,
    ):
        (kinds,) = [
            mark.args[1]
            for mark in held.__dict__["pytestmark"]
            if mark.name == "parametrize"
        ]
        assert set(KINDS) <= set(kinds), held.__name__
