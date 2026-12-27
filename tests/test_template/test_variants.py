"""Tests of the template: variants."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from mypy import api as mypy_api
from shared import set_up_of
from shell import BASH
from workflow_steps import (
    condition_of,
    job_in,
    parse,
    step_in,
)

import downstream
import reference
from blueprint.coach import Catalog
from blueprint.outage import CHECK_UNAVAILABLE
from test_template.rendering import (
    ANSWERS,
    HADOLINT,
    KINDS,
    LEFTOVER,
    LOCK,
    ONE_GROUP_PER_PULL_REQUEST,
    REGISTRY_TIMEOUT,
    ROOT,
    UV_PIP,
    WORKFLOW_TOOLS,
    explain_step,
    explained_under_their_comments,
    matches_glob,
    names_of,
    paths_of,
    renovate_rules,
    script_of,
    scripts_of,
    steps_using,
    text_files,
    triggers,
    values_of,
    workflows,
)
from variants import legs_of

# The workflows that install Python tools: the CI of the Python stacks, which a project
# gets as its ci.yml, the website, the fuzzing, the property and the mutation tests, the
# dashboard and the variants.
UV_WORKFLOWS = [
    "ci-python.yml",
    "ci-github-action.yml",
    "ci-home-assistant.yml",
    "docs.yml",
    "dashboard.yml",
    "fuzz.yml",
    "properties.yml",
    "mutation.yml",
    "variants.yml",
]


PIP = re.compile(r'(?<!\buv )\bpip3?"? install\b')


# The lock files that the Variants workflow installs in the project it renders, by the
# lock file of the blueprint that the project gets as each.
RENDERED_FROM = {
    ".github/docs-requirements.txt": "stacks/docs/requirements-docs.txt",
    "requirements-dev.txt": "stacks/python/requirements-dev.txt",
    "requirements-test.txt": "stacks/home-assistant/requirements-test.txt",
}


# The comment above the version of uv, by which Renovate keeps it current.
RENOVATE_UV = re.compile(
    r'\n          # renovate: datasource=pypi depName=uv\n          version: "\d+\.\d+\.\d+"\n'
)


# The condition of the second attempt to set uv up, after the first one, steps.uv.
SECOND_UV = "steps.uv.outcome == 'failure'"


def test_a_glob_of_setup_uv_matches_as_the_action_does() -> None:
    assert matches_glob("requirements-dev.txt", "requirements-dev.txt")
    assert not matches_glob(
        "requirements-dev.txt", "stacks/python/requirements-dev.txt"
    )
    assert matches_glob(
        "stacks/**/requirements*.txt", "stacks/docs/requirements-docs.txt"
    )
    assert matches_glob("stacks/**/requirements*.txt", "stacks/requirements.txt")
    assert not matches_glob(
        "stacks/**/requirements*.txt", "stacks/docs/requirements.in"
    )


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_ci_installs_the_python_tools_with_uv_from_its_cache(
    projects: dict[str, Path], kind: str
) -> None:
    # uv installs the hash-pinned tools in seconds, where pip took a minute for those
    # of Home Assistant even with its cache, and checks the hash of each package.
    # GitHub keeps the cache of uv under a key of the lock files that the job installs,
    # pruned to the wheels that uv built from source: in the Variants, uv downloaded
    # the tools of Home Assistant in 6 seconds, while a cache with them, 232 MB, took
    # 7 to 11 seconds to restore.
    folder = ROOT if kind == "blueprint" else projects[kind]
    found = workflows(folder)
    installs, versions = 0, set()
    for name in ("ci.yml", *UV_WORKFLOWS):
        if name not in found:
            continue
        workflow = found[name]
        assert not PIP.search(workflow), name
        # No cache of pip's downloads either.
        assert "cache: pip" not in workflow, name
        jobs = parse(workflow)["jobs"]
        # Renovate keeps each version of uv current, by the comment above it.
        assert len(RENOVATE_UV.findall(workflow)) == sum(
            len(steps_using(job, "astral-sh/setup-uv")) for job in jobs.values()
        ), name
        for job_name, job in jobs.items():
            steps = job.get("steps") or []
            for index, step in enumerate(steps):
                commands = UV_PIP.findall(step.get("run", ""))
                if not commands:
                    continue
                assert all("--require-hashes " in command for command in commands)
                # One setup of uv, and at most its second attempt, which
                # test_a_hung_download_of_uv_gives_way_to_a_second_attempt checks.
                setups = [
                    setup
                    for setup in steps_using(
                        {"steps": steps[:index]}, "astral-sh/setup-uv"
                    )
                    if condition_of(setup) != SECOND_UV
                ]
                assert len(setups) == 1, f"{name}: {job_name}"
                setup = setups[0]
                assert condition_of(setup) in ("", condition_of(step))
                assert setup["with"]["enable-cache"] is True
                assert setup["with"]["prune-cache"] is True
                assert re.fullmatch(r"\d+\.\d+\.\d+", setup["with"]["version"]), setup
                versions.add(setup["with"]["version"])
                # After the Python that uv installs into.
                python = steps_using(job, "actions/setup-python")
                assert python
                assert steps.index(python[0]) < steps.index(setup)
                patterns = setup["with"]["cache-dependency-glob"].split()
                in_project = step.get("working-directory") == "${{ env.PROJECT }}"
                locks = [
                    RENDERED_FROM[lock] if in_project else lock
                    for lock in LOCK.findall(step["run"])
                ]
                assert locks, step
                for lock in locks:
                    assert any(matches_glob(pattern, lock) for pattern in patterns), (
                        f"{name}: {lock}"
                    )
                # A step that always runs here installs a lock file that is here.
                guarded = "github.repository != 'Dennis-Otto/repo-blueprint'" in (
                    condition_of(job)
                )
                if not guarded and "if" not in step:
                    assert any((folder / lock).is_file() for lock in locks), locks
                installs += len(commands)
    # Every kind has a website, whose tools uv installs.
    assert installs
    # One uv, which Renovate keeps current.
    assert len(versions) == 1


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_every_package_that_a_workflow_installs_is_checked_by_its_hash(
    projects: dict[str, Path], kind: str
) -> None:
    # In every workflow, those of the bots and of the website's pictures too, and with
    # every option: a package that PyPI gives without its hash of the lock file would
    # run beside the token of the job.
    installs = []
    for name, text in workflows(
        ROOT if kind == "blueprint" else projects[kind]
    ).items():
        for job in parse(text)["jobs"].values():
            for line in scripts_of(job).replace("\\\n", " ").splitlines():
                if line.lstrip().startswith("#"):
                    continue
                for options in re.findall(r"\bpip3?\"? install\b(.*)", line):
                    assert " --require-hashes " in options, f"{name}: {line}"
                    installs.append(name)
    # The blueprint bot installs Copier, and the check docs MkDocs, in every kind.
    assert {"blueprint-update.yml", "docs.yml", "screenshot-bot.yml"} <= set(installs)


def test_a_hung_download_of_uv_gives_way_to_a_second_attempt() -> None:
    # The download of uv from releases.astral.sh hung until the step ran out of its
    # five minutes, in two legs of the Variants at once (#179). Its first attempt
    # ends after two minutes without failing the job, and the second one takes uv
    # from its releases on GitHub, with the same settings otherwise.
    retried = []
    for name in UV_WORKFLOWS:
        workflow = workflow_steps.workflow(name)
        for job_name, job in workflow["jobs"].items():
            steps = job.get("steps") or []
            for index, second in enumerate(steps):
                if condition_of(second) != SECOND_UV:
                    continue
                first = steps[index - 1]
                # The same action, of the same commit, right before.
                assert first["uses"].startswith("astral-sh/setup-uv@")
                assert second["uses"] == first["uses"]
                assert first["id"] == "uv"
                assert first["continue-on-error"] is True
                assert "if" not in first
                assert first["timeout-minutes"] == 2
                assert second["timeout-minutes"] == 5
                assert second["with"] == {
                    **first["with"],
                    "download-from-astral-mirror": False,
                }
                retried.append(f"{name}: {job_name}")
    assert retried == ["variants.yml: plan", "variants.yml: variant"]


# The artifacts that only a report or a bot reads, and that the next run writes again:
# when GitHub's artifact service fails twice to keep one, the job warns and passes.
KEPT_FOR_A_REPORT = {"coverage", "psalm-taint", "website", "fixes-docs"}


UPLOADS = ("actions/upload-artifact@", "actions/upload-pages-artifact@")


STATUS = re.compile(r"^(?:\$\{\{ )?(always\(\)|failure\(\)|!cancelled\(\))")


def jobs_of_the_required_checks() -> list[tuple[str, str, dict[str, Any]]]:
    """Each job of a workflow of the blueprint that is a required check of the
    blueprint or of a repository made from it, by its name: its workflow, its id and
    the job."""
    kinds = [
        path.stem.removeprefix("ci-")
        for path in (ROOT / ".github/workflows").glob("ci-*.yml")
    ]
    names: set[str] = set()
    for settings in (
        ".github/repository.toml",
        "template/.github/repository.toml.jinja",
    ):
        text = (ROOT / settings).read_text(encoding="utf-8")
        listed = text.split("required_checks = [", 1)[1].split("\n]", 1)[0]
        for name in re.findall(r'^\s*"([^"]+)",', listed, re.MULTILINE):
            names |= {name.replace("{= ci_workflow =}", kind) for kind in kinds}
    found = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job_id, job in workflow_steps.workflow(path.name)["jobs"].items():
            if job.get("name", job_id) in names:
                found.append((path.name, job_id, job))
    return found


def test_every_upload_of_a_required_check_has_a_second_try() -> None:
    # #1095: the artifact client of actions/upload-artifact tries no network error
    # again, so a timeout of GitHub's artifact service failed the check (python) of
    # #1090 after scripts/check.sh had passed. A second try, half a minute later,
    # keeps the artifact; it overwrites what the first may have left behind, and the
    # one of GitHub Pages, which overwrites nothing, takes another name.
    pairs = []
    for name, job_id, job in jobs_of_the_required_checks():
        steps = job.get("steps") or []
        paired: set[int] = set()
        for index, first in enumerate(steps):
            uses = first.get("uses", "")
            if not uses.startswith(UPLOADS) or index in paired:
                continue
            wait, second = steps[index + 1], steps[index + 2]
            where = f"{name}: {job_id}: {first['name']}"
            assert second["name"] == f"{first['name']} once more", where
            paired.add(index + 2)
            assert first["continue-on-error"] is True, where
            assert first["timeout-minutes"] >= 5, where
            assert second["timeout-minutes"] == first["timeout-minutes"], where
            assert second["uses"] == uses, where
            found = STATUS.match(condition_of(first))
            status = f"{found[1]} && " if found else ""
            failed = f"{status}steps.{first['id']}.outcome == 'failure'"
            assert condition_of(second).removeprefix("${{ ").removesuffix(" }}") == (
                failed
            ), where
            assert condition_of(wait) == condition_of(second), where
            assert wait["run"] == "sleep 30", where
            artifact = first["with"].get("name", "github-pages")
            if uses.startswith("actions/upload-pages-artifact@"):
                assert second["with"] == {**first["with"], "name": "github-pages-again"}
            else:
                assert second["with"] == {**first["with"], "overwrite": True}, where
            kept_for_a_report = artifact in KEPT_FOR_A_REPORT
            assert second.get("continue-on-error", False) is kept_for_a_report, where
            if kept_for_a_report:
                said = steps[index + 3]
                assert condition_of(said).removeprefix("${{ ").removesuffix(" }}") == (
                    f"{status}steps.{second['id']}.outcome == 'failure'"
                ), where
                assert (
                    "::warning title=GitHub's artifact service failed::" in said["run"]
                )
                assert "failed twice" in said["run"]
            pairs.append(f"{name}: {job_id}: {artifact}")
        # No job of a required check waits for an artifact.
        assert not any(
            step.get("uses", "").startswith("actions/download-artifact@")
            for step in steps
        ), f"{name}: {job_id}"
    assert sorted(pairs) == sorted(
        [
            *(
                f"ci-{kind}.yml: check: coverage"
                for kind in ("github-action", "home-assistant", "node", "php", "python")
            ),
            "ci-php.yml: check: psalm-taint",
            *(
                f"ci-{kind}.yml: check: fixes-check"
                for kind in (
                    "container",
                    "generic",
                    "github-action",
                    "home-assistant",
                    "node",
                    "php",
                    "python",
                )
            ),
            "docs.yml: docs: fixes-docs",
            "docs.yml: docs: website",
            "docs.yml: docs: github-pages",
            "lint.yml: lint: fixes-lint",
            "lint.yml: diagrams: diagrams",
        ]
    )


# The actions whose failure the steps after them handle: a second try of an upload or a
# set-up, or the token of an app without which the job says what it can't do.
HANDLED = (
    *UPLOADS,
    "actions/create-github-app-token@",
    "astral-sh/setup-uv@",
    "shivammathur/setup-php@",
)


# Every other step that may fail without failing its job, by its workflow and its name,
# or its action without one.
MAY_FAIL = {
    # The flaky-test bot runs the failed jobs again without its files as well.
    ("after-checks.yml", "actions/checkout"),
    # It reports in the summary, and the website is published all the same.
    ("dashboard.yml", "Check the accessibility of the dashboard"),
    # Its second try fails the job, before anything is published.
    ("dashboard.yml", "Attest the provenance of the website"),
    ("docs.yml", "Attest the provenance of the website"),
    # Hints at the spelling, which fail no pull request, and the fix after the lint.
    ("lint.yml", "Find the changed documents"),
    ("lint.yml", "actions/setup-node"),
    ("lint.yml", "Hint at the spelling and the style of the changed documents"),
    ("lint.yml", "Fix what markdownlint can fix"),
    # The report names a part that kept no results.
    ("mutation.yml", "Fetch the results of every part"),
    # Its second try fails the job.
    ("newest-php.yml", "Install the locked tools"),
    # A fix that the AI didn't finish is none, and the job keeps nothing.
    ("renovate-fix.yml", "Write the fix with Claude"),
}


def test_no_check_and_no_verification_hides_its_failure() -> None:
    # continue-on-error at a step that checks something, such as the signature of the
    # tag before a build, turns the job green whatever the step finds, and nothing else
    # would say so. The installers of a system alone may be missing, as a job, and the
    # look whether main has to repeat a check checks nothing: without its answer, the
    # check runs (decision 1472).
    found = set()
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job_id, job in workflow_steps.workflow(path.name)["jobs"].items():
            if "continue-on-error" in job and path.name != "same-files.yml":
                assert path.name in ("build-release.yml", "installers.yml"), job_id
                assert "matrix.system" in job["continue-on-error"]
            for step in job.get("steps") or []:
                uses = step.get("uses", "")
                if "continue-on-error" in step and not uses.startswith(HANDLED):
                    name = step.get("name") or uses.partition("@")[0]
                    found.add((path.name, name))
    assert found == MAY_FAIL


def test_the_website_is_published_from_the_try_that_kept_it() -> None:
    docs = workflow_steps.job("docs.yml", "docs")
    assert docs["outputs"]["pages"] == (
        "${{ steps.pages-again.outcome == 'success' && 'github-pages-again'"
        " || 'github-pages' }}"
    )
    deploy = workflow_steps.job("docs.yml", "deploy")
    published = workflow_steps.step(
        "docs.yml", "deploy", "Publish the website on GitHub Pages"
    )
    # The action's own limit ends before that of the step, so that it cancels its
    # deployment and says why.
    assert published["with"] == {
        "artifact_name": "${{ needs.docs.outputs.pages }}",
        "timeout": 270000,
    }
    assert published["with"]["timeout"] < published["timeout-minutes"] * 60_000
    signed = workflow_steps.step(
        "docs.yml", "deploy", "Take the website that GitHub Pages publishes"
    )
    assert signed["with"]["name"] == "${{ needs.docs.outputs.pages }}"
    assert deploy["needs"] == "docs"


def test_the_report_of_the_taint_analysis_counts_from_either_try() -> None:
    # Its first try fails with continue-on-error even when the second kept it.
    check = workflow_steps.job("ci-php.yml", "check")
    assert check["outputs"]["taint"] == (
        "${{ steps.taint-again.outcome == 'success' && 'success' || steps.taint.outcome }}"
    )
    # It writes to code scanning, which the token of a pull request of a fork may not.
    assert condition_of(workflow_steps.job("ci-php.yml", "taint-report")) == (
        "!cancelled() && (needs.check.outputs.taint == 'success' || "
        "needs.same-files.outputs.psalm-taint == 'true') && "
        "(github.event_name != 'pull_request' || "
        "github.event.pull_request.head.repo.full_name == github.repository)"
    )


def test_the_diagrams_that_differ_are_reported_when_they_could_not_be_kept() -> None:
    report = workflow_steps.step(
        "lint.yml", "diagrams", "Report the diagrams that differ"
    )
    assert condition_of(report) == (
        "${{ !cancelled() && steps.draw.outputs.stale == 'true' }}"
    )


def test_the_pr_coach_passes_without_blueprint_py(tmp_path: Path) -> None:
    # After a checkout that failed, the step that explains the failure found no
    # blueprint.py, and its exit of 2 looked like a command of the code that failed to
    # the flaky-test bot when GitHub kept the log no longer (#1095).
    explained = []
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        for job_id, job in workflow_steps.workflow(path.name)["jobs"].items():
            for step in job.get("steps") or []:
                script = step.get("run", "")
                if 'coach explain "' not in script:
                    continue
                lines = [line.strip() for line in script.splitlines()]
                guard = lines.index(
                    '[[ -f "$script" ]] || { echo "No blueprint.py: the checkout'
                    ' failed, so the PR coach has nothing to explain."; exit 0; }'
                )
                assert lines[guard - 1] == '[[ -f "$script" ]] || script=blueprint.py'
                assert guard < next(
                    index
                    for index, line in enumerate(lines)
                    if 'coach explain "' in line
                ), f"{path.name}: {job_id}"
                explained.append(path.name)
    assert len(explained) == 39
    done = workflow_steps.run_step(
        tmp_path,
        "ci-python.yml",
        "check",
        "Explain the failure",
        env={"CHECK": "check (python)"},
        stubs={"python3": "echo called >&2; exit 2"},
    )
    assert done.returncode == 0, done.stderr
    assert (
        "No blueprint.py: the checkout failed, so the PR coach has nothing to explain."
        in done.stdout
    )
    assert "called" not in done.stderr


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_container_whose_image_failed_to_download_starts_again(
    tmp_path: Path, retrying_docker: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    # A 502 of Docker Hub failed the lint of the workflows in the Variants (#179):
    # docker exits with 125 when it can't start a container, and the docker of the
    # step starts it again, after 10 and then 20 seconds.
    lint = ("run", "--rm", "rhysd/actionlint:1.7.12")
    calls = tmp_path / "calls"

    done = retrying_docker("125 125 0", *lint)

    assert done.returncode == 0
    assert calls.read_text(encoding="utf-8").splitlines() == [
        "docker run --rm rhysd/actionlint:1.7.12",
        "sleep 10",
        "docker run --rm rhysd/actionlint:1.7.12",
        "sleep 20",
        "docker run --rm rhysd/actionlint:1.7.12",
    ]
    assert done.stdout.splitlines() == [
        "::warning::Docker could not start the container (exit code 125), such as"
        " when the registry failed to give its image; it tries again in"
        f" {seconds} seconds."
        for seconds in (10, 20)
    ]
    # The third failure is the step's.
    assert retrying_docker("125 125 125 0", *lint).returncode == 125
    assert calls.read_text(encoding="utf-8").count("docker run") == 3


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("code", "arguments"),
    [(1, ("run", "--rm", "rhysd/actionlint:1.7.12")), (125, ("build", "."))],
    ids=["a check that failed", "not a run"],
)
def test_docker_passes_on_every_other_failure_at_once(
    tmp_path: Path,
    retrying_docker: Callable[..., subprocess.CompletedProcess[str]],
    code: int,
    arguments: tuple[str, ...],
) -> None:
    # A check in the container that fails fails the step, as a build does, which
    # reports a failed download with an exit code of its own.
    done = retrying_docker(f"{code} 0", *arguments)

    assert done.returncode == code
    assert done.stdout == ""
    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == [
        f"docker {' '.join(arguments)}"
    ]


RENOVATE_CONFIG_VALIDATOR = (
    "run",
    "--rm",
    "ghcr.io/renovatebot/renovate:44.258.2",
    "renovate-config-validator",
    "--strict",
    ".github/renovate.json5",
)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_registry_that_never_gives_the_image_fails_as_an_outage(
    tmp_path: Path, retrying_docker: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    # The flaky-test bot leaves out a job whose error carries these words, as it
    # does with an outage that .github/download.sh reports: no test needs a fix.
    done = retrying_docker(
        "125 125 125 0", *RENOVATE_CONFIG_VALIDATOR, said=REGISTRY_TIMEOUT
    )

    assert done.returncode == 125
    calls = (tmp_path / "calls").read_text(encoding="utf-8").splitlines()
    assert [call.split()[1] for call in calls] == ["run", "10", "run", "20", "run"]
    *warnings, error = done.stdout.splitlines()
    assert len(warnings) == 2
    assert error.startswith(
        "::error title=Registry unavailable::Docker could not start the container"
        " three times (exit code 125) because the registry did not give its image, "
    )
    assert CHECK_UNAVAILABLE in error
    assert error.endswith(" Run the job again.")
    # Docker's own words of each try stay in the log, as they came.
    assert done.stderr == REGISTRY_TIMEOUT * 3


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "said",
    [
        "docker: Error response from daemon: manifest for"
        " ghcr.io/renovatebot/renovate:44.258.2 not found: manifest unknown: manifest"
        " unknown\n",
        "docker: Error response from daemon: pull access denied for renovate/renovat,"
        " repository does not exist or may require 'docker login': denied: requested"
        " access to the resource is denied\n",
        "docker: invalid reference format.\nSee 'docker run --help'.\n",
        "unknown flag: --rmm\nSee 'docker run --help'.\n",
    ],
    ids=[
        "an image that the registry doesn't know",
        "a repository that doesn't exist",
        "a wrong name",
        "a wrong flag",
    ],
)
def test_docker_passes_on_an_error_that_no_second_try_changes_at_once(
    tmp_path: Path,
    retrying_docker: Callable[..., subprocess.CompletedProcess[str]],
    said: str,
) -> None:
    # A wrong pin never passes as an outage, and waits for nothing.
    done = retrying_docker("125 0", *RENOVATE_CONFIG_VALIDATOR, said=said)

    assert done.returncode == 125
    assert done.stdout == ""
    assert done.stderr == said
    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines() == [
        f"docker {' '.join(RENOVATE_CONFIG_VALIDATOR)}"
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_docker_of_the_variants_passes_on_what_the_container_says(
    tmp_path: Path, retrying_docker: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    # With --rm, Docker's stderr is the container's too, which the log of a check
    # that failed must keep, unchanged; its stdout stays its stdout.
    printed = "Validating .github/renovate.json5\n"
    said = "ERROR: Found errors in configuration\n  .github/renovate.json5\n"

    done = retrying_docker(
        "1 0", *RENOVATE_CONFIG_VALIDATOR, printed=printed, said=said
    )

    assert done.returncode == 1
    assert done.stdout == printed
    assert done.stderr == said


def test_every_container_of_the_variants_may_start_again() -> None:
    # Before the first step that runs a container, and scripts/check.sh, whose
    # checks of a container start it too, in every leg.
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    variant = job_in(variants, "variant")
    steps = variant["steps"]
    retrying = [
        index
        for index, name in enumerate(names_of(variant))
        if name == "Let a container whose image failed to download start again"
    ]
    assert len(retrying) == 1
    assert "if" not in steps[retrying[0]]
    running = [
        index
        for index, step in enumerate(steps)
        if "docker run " in values_of(step)
        or "bash scripts/check.sh" in values_of(step)
    ]
    assert running
    assert retrying[0] < min(running)


def test_renovate_keeps_uv_and_hadolint_current() -> None:
    rules = renovate_rules(
        (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = path.read_text(encoding="utf-8")
        found: list[dict[str, str | None]] = []
        for manager in rules["customManagers"]:
            files = [
                re.compile(name.strip("/")) for name in manager["managerFilePatterns"]
            ]
            if not any(name.search(f".github/workflows/{path.name}") for name in files):
                continue
            for pattern in manager["matchStrings"]:
                for match in re.finditer(pattern.replace("(?<", "(?P<"), text):
                    found.append(match.groupdict())
        uv = [dependency for dependency in found if dependency["depName"] == "uv"]
        assert len(uv) == text.count("uses: astral-sh/setup-uv@"), path.name
        for dependency in uv:
            assert dependency["datasource"] == "pypi"
            assert re.fullmatch(r"\d+\.\d+\.\d+", dependency["currentValue"] or "")
        hadolint = [
            dependency
            for dependency in found
            if dependency["depName"] == "ghcr.io/hadolint/hadolint"
            and dependency["currentDigest"]
        ]
        assert len(hadolint) == len(HADOLINT.findall(text)), path.name


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_the_uv_of_the_workflows_follows_the_blueprint(
    projects: dict[str, Path], kind: str
) -> None:
    # The workflows that set uv up belong to the blueprint: the blueprint's Renovate
    # moves their uv, and the next release brings it to every repository. A pull
    # request of a repository's own Renovate for each weekly release of uv would
    # change the blueprint's files and conflict with its next update.
    root = ROOT if kind == "blueprint" else projects[kind]
    shared = renovate_rules(
        (root / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    own = renovate_rules((root / ".github/renovate.json5").read_text(encoding="utf-8"))
    enabled = True
    for rule in [*shared["packageRules"], *own.get("packageRules", [])]:
        if "uv" in rule.get("matchDepNames", []):
            assert rule == {
                "matchManagers": ["custom.regex"],
                "matchDepNames": ["uv"],
                "matchFileNames": [".github/workflows/**"],
                "enabled": rule["enabled"],
                # In the blueprint, with the actions and the images (decision 1466).
                **({"groupName": WORKFLOW_TOOLS} if rule["enabled"] else {}),
            }
            enabled = rule["enabled"]
    assert enabled is (kind == "blueprint")


# Each job ends after a limit measured against its slowest runs, and each step that
# installs, builds or downloads after five minutes: a build of the website that hung on
# 2026-10-12 held a pull request for half an hour, until the Variants ran out of time.
# check (python) against the worst of the last 30 runs on main, 485 seconds on
# 2026-11-23, and check (github-action) against the slowest attempts of
# Dennis-Otto/issue-assistant, 481 to 485 seconds on 2026-11-22 and 23 (decision 1132);
# check (home-assistant) against Dennis-Otto/homedarts-for-autodarts, 871 seconds and one
# run cancelled at 900 on 2026-12-27 (decision 1496).
JOB_LIMITS = {
    ("variants.yml", "variant"): 10,
    ("ci-python.yml", "check"): 12,
    ("ci-github-action.yml", "check"): 15,
    ("ci-home-assistant.yml", "check"): 30,
}


WORK = re.compile(
    r"\b(?:uv venv|pip install|npm ci|composer install|docker run|curl"
    r"|mkdocs build|copier (?:copy|update)|gh api)\b"
)


SETUP = re.compile(
    r"(?:actions/setup-\w+|astral-sh/setup-uv|shivammathur/setup-php"
    r"|actions/cache(?:/restore|/save)?)@"
)


@pytest.mark.parametrize(
    "name",
    [
        *UV_WORKFLOWS,
        "ci-container.yml",
        "ci-node.yml",
        "ci-php.yml",
        "docs-pictures.yml",
        "lint.yml",
        "newest-node.yml",
        "newest-php.yml",
        "newest-python.yml",
        "screenshot-bot.yml",
    ],
)
def test_every_step_that_installs_builds_or_downloads_has_a_time_limit(
    name: str,
) -> None:
    bounded = 0
    for job_name, job in workflow_steps.workflow(name)["jobs"].items():
        if "uses" in job:
            # The jobs of the workflow that it calls have their own.
            continue
        limit = job.get("timeout-minutes")
        assert limit, f"{name}: {job_name}"
        if (name, job_name) in JOB_LIMITS:
            assert limit == JOB_LIMITS[name, job_name]
        for step in job.get("steps") or []:
            if not (
                WORK.search(values_of(step)) or SETUP.match(str(step.get("uses", "")))
            ):
                continue
            minutes = step.get("timeout-minutes")
            if minutes is None and isinstance(limit, int) and limit <= 5:
                # The job itself ends as soon.
                continue
            assert isinstance(minutes, int), f"{name}: {step}"
            assert minutes <= 10
            if isinstance(limit, int):
                assert minutes < limit
            bounded += 1
    assert bounded


def test_the_check_of_a_github_action_ends_after_fifteen_minutes(
    projects: Mapping[str, Path],
) -> None:
    # A slow runner needed 481 to 485 seconds for every step of the check of
    # Dennis-Otto/issue-assistant, and its limit of 8 minutes cancelled a check that
    # had passed (decision 1132). A repository's ci.yml is the blueprint's, rendered.
    jobs = parse(workflows(projects["github-action"])["ci.yml"])["jobs"]
    assert jobs["check"]["name"] == "check (github-action)"
    assert jobs["check"]["timeout-minutes"] == 15


@pytest.mark.parametrize(
    "check", ["check (python)", "variant (home-assistant)", "update (container)"]
)
def test_the_pr_coach_explains_a_step_before_the_checks_that_ran_out_of_time(
    check: str,
) -> None:
    # When the install of the tools or the pull of an image hangs, its step stops
    # after five minutes, before scripts/check.sh ever ran: the coach says that the
    # job runs again, rather than only pointing at the checks.
    entry = Catalog.load(ROOT).check(check)
    assert entry
    assert (
        "When that step comes before the checks, such as the one that installs the"
        " tools or pulls an image, a download failed or hung until the step ran out"
        " of its time: that usually passes when the job runs again, which the"
        " flaky-test bot does once by itself."
    ) in entry.problem
    # As the bot does for the checks of CI and the Variants.
    after = (ROOT / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    rerun = job_in(after, "rerun")
    assert 'gh run rerun "$RUN" --failed' in scripts_of(rerun)
    left_out = re.search(
        r"!contains\(fromJSON\('(\[.+?\])'\), github\.event\.workflow_run\.name\)",
        condition_of(rerun),
    )
    assert left_out
    names = json.loads(left_out[1])
    assert not [name for name in names if name.startswith(("CI", "Variants"))]
    assert "    workflows: [CI (python), Variants, " in after


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_mypy_starts_from_the_cache_of_the_last_run_that_passed(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    name = "ci-python.yml" if kind == "blueprint" else "ci.yml"
    ci = (folder / ".github/workflows" / name).read_text(encoding="utf-8")
    if '\nstep "Mypy"\n' not in (folder / "scripts/check.sh").read_text(
        encoding="utf-8"
    ):
        assert "mypy" not in ci
        return
    job = job_in(ci, "check")
    cache = step_in(job, "Restore the cache of mypy")
    assert cache["uses"].startswith("actions/cache@")
    # Where mypy keeps it, which no project moves.
    assert cache["with"]["path"] == ".mypy_cache"
    config = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    assert "cache_dir" not in config["tool"]["mypy"]
    assert ".mypy_cache/" in (folder / ".gitignore").read_text(encoding="utf-8")
    # Its own cache when no Python file changed, else the latest one of the same tools;
    # GitHub saves it after a run that passed.
    key = cache["with"]["key"]
    restore = cache["with"]["restore-keys"]
    assert restore == "mypy-${{ runner.os }}-${{ hashFiles('requirements*.txt') }}-"
    assert key == restore + "${{ hashFiles('**/*.py') }}"
    assert names_of(job).index(cache["name"]) < names_of(job).index("Run the checks")


def test_mypy_keeps_no_finding_in_its_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # mypy checks a module from its cache again when the module or one that it uses
    # changed, and keeps no module with an error, so the cache of the CI hides none.
    monkeypatch.chdir(tmp_path)
    Path("mypy.ini").write_text("[mypy]\nstrict = True\n", encoding="utf-8")
    Path("wrong.py").write_text('def f() -> int:\n    return "x"\n', encoding="utf-8")
    Path("used.py").write_text("def g() -> int:\n    return 1\n", encoding="utf-8")
    Path("user.py").write_text(
        "from used import g\n\n\ndef h() -> int:\n    return g()\n", encoding="utf-8"
    )

    def errors() -> list[str]:
        output, _, _ = mypy_api.run(
            [
                "--config-file=mypy.ini",
                "--cache-dir=cache",
                "--no-error-summary",
                "used.py",
                "user.py",
                "wrong.py",
            ]
        )
        return sorted(line.split(":", 1)[0] for line in output.splitlines())

    assert errors() == ["wrong.py"]
    assert Path("cache").is_dir()
    assert errors() == ["wrong.py"]
    Path("used.py").write_text('def g() -> str:\n    return "1"\n', encoding="utf-8")
    assert errors() == ["user.py", "wrong.py"]


def test_each_leg_of_the_variants_does_only_what_it_alone_can_show() -> None:
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    job = job_in(variants, "variant")
    # An update must give every file of the blueprint as a new repository has it, and
    # keeps .github/renovate.json5 of the project: the rules of Renovate are checked
    # in the new repository of each kind.
    update = step_in(
        job, "Render the project from the latest release and update it to this commit"
    )
    assert (
        "the update gives it another content than a new repository has"
        in (update["run"])
    )
    renovate = step_in(job, "Validate the rules of Renovate of the project")
    assert condition_of(renovate) == "matrix.start == 'new'"
    # Both legs of a kind fill one cache of uv, with the tools of that kind, at
    # either attempt to set uv up.
    setups = steps_using(job, "astral-sh/setup-uv")
    assert setups
    for setup in setups:
        assert setup["with"]["cache-suffix"] == "${{ matrix.kind }}"
    # No action that builds an image of its own when the job starts.
    assert not any(
        str(step.get("uses", "")).startswith("hadolint/") for step in job["steps"]
    )


def test_the_answers_are_those_of_each_repository_of_the_rollout() -> None:
    registry = reference.fleet((ROOT / reference.FLEET).read_text(encoding="utf-8"))
    rollout = (ROOT / ".github/workflows/rollout.yml").read_text(encoding="utf-8")
    order = re.search(r"^          ORDER: (.+)$", rollout, re.M)
    assert order
    # Every repository of the registry, by its place; and the answers of each canary.
    assert order[1].split() == [
        item.name for item in sorted(registry.members, key=lambda item: item.rollout)
    ]
    assert list(ANSWERS) == sorted(
        item.name for item in registry.members if item.canary
    )
    kinds = {item.name: item.kind for item in registry.members}
    for name, answers in ANSWERS.items():
        assert answers["owner"] == "Dennis-Otto", name
        assert answers["project_slug"] == name
        # The kind whose page of docs/kinds/ names it, as the repository answers it.
        assert answers["project_type"] == kinds[name], name
        # Never Copier's own, which name the version of the repository and the source.
        assert not {"_commit", "_src_path"} & set(answers), name
    # A leg of the Variants for each, with the kind of project of its answers.
    legs = [(leg.kind, leg.answers) for leg in legs_of(ROOT) if leg.start == "adopted"]
    assert legs == [
        (answers["project_type"], name) for name, answers in ANSWERS.items()
    ]


@pytest.mark.parametrize("name", list(ANSWERS))
def test_the_answers_of_each_repository_render_every_file(
    repositories: Mapping[str, Path], name: str
) -> None:
    project = repositories[name]
    for path in text_files(project):
        text = path.read_text(encoding="utf-8")
        assert not LEFTOVER.search(text), path
        assert text == "" or text.endswith("\n"), path
        assert not LEFTOVER.search(str(path.relative_to(project))), path
    # Each answer of the repository is one that the blueprint asks, and the
    # repository answers each question: a new question gets its answer here too.
    stored = downstream.read(project / ".copier-answers.yml")
    assert {k: v for k, v in stored.items() if not k.startswith("_")} == ANSWERS[name]
    # A repository brings its own code and tests, also one that the blueprint made new
    # once: an update that still rendered the sample would change them.
    assert stored["sample_code"] is False
    assert not (project / "docs/index.md").exists()


def test_the_adopted_legs_check_what_the_blueprint_alone_gives() -> None:
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    job = job_in(variants, "variant")
    # The update with the answers of the repository, from the latest release.
    update = step_in(
        job, "Render the project from the latest release and update it to this commit"
    )
    assert condition_of(update) == "matrix.start != 'new'"
    assert (
        '  data=(--data-file "$GITHUB_WORKSPACE/tests/answers/$ANSWERS.yml")\n'
        in update["run"]
    )
    assert job["env"]["ANSWERS"] == "${{ matrix.answers }}"
    # Its website, with the home page that the repository brings.
    website = step_in(job, "Build the website of the project")
    assert "if" not in website
    assert "> docs/index.md\n" in website["run"]
    # Only in the adopted legs: a new repository must bring its own.
    assert (
        '\nif [[ -n "$ANSWERS" && ! -f docs/index.md && ! -f docs/README.md ]]; then\n'
    ) in f"\n{website['run']}"
    # No tool of its own code, which it alone has.
    own = [
        step
        for step in job["steps"]
        if step.get("name")
        in (
            "Install the hash-pinned tools of the project",
            "Find the PHP of the tools and the oldest PHP of the app",
            "Set up the PHP of the tools",
            "Install the locked tools of the app",
            "Install the locked packages",
            "Lint the Dockerfile",
            "Run the checks of the project",
            "Validate the integration with hassfest",
        )
        or ("name" not in step and step["uses"].startswith("actions/setup-node@"))
        or "${{ env.PROJECT }}" in str(step.get("with", {}).get("python-version-file"))
    ]
    assert len(own) == 10
    for step in own:
        assert condition_of(step).startswith("matrix.start != 'adopted'"), step
    # The lint of its workflows and of its Markdown, as in every leg.
    for name in ("Lint the workflows", "Lint the Markdown"):
        assert "if" not in step_in(job, f"{name} of the project")


# A file of the blueprint that a template includes, as it is or with the texts that
# the macro replaced of includes/replace.jinja replaces.
INCLUDE = re.compile(r"""(?:\[%-?\s*include\s+|replaced\()["']([^"']+)["']""")


def test_the_downstream_workflow_updates_each_repository_read_only() -> None:
    workflow = (ROOT / ".github/workflows/downstream.yml").read_text(encoding="utf-8")
    events = triggers(workflow)
    assert set(events) == {"pull_request", "push", "schedule", "workflow_dispatch"}
    # A push of new answers to main, such as the merge of the fix bot's pull request
    # after a failed weekly run, runs it on main again, so that main turns green once
    # they hold (#1061); a push of anything else runs no Downstream.
    assert events["push"] == [
        "    branches: [main]",
        "    paths:",
        "      - tests/answers/**",
    ]
    assert paths_of(workflow, "push") == ["tests/answers/**"]
    # No newer push cancels the run of a push, which tells whether its answers hold.
    assert parse(workflow)["concurrency"] == ONE_GROUP_PER_PULL_REQUEST
    # In every pull request, for the required check downstream gate, which a filter of
    # paths would leave waiting; downstream.py updates the repositories only when the
    # pull request changes what a repository gets from the blueprint.
    assert events["pull_request"] == []
    paths = list(downstream.GETS)
    for pattern in (
        "copier.yml",
        "template/**",
        "includes/**",
        "stacks/**",
        "blueprint/**",
        "blueprint.py",
        ".github/**",
        "downstream.py",
        "tests/answers/**",
    ):
        assert pattern in paths, pattern
    # Every file that the template includes from the blueprint.
    included: set[str] = set()
    for file in (ROOT / "template").rglob("*"):
        if file.is_file():
            text = file.read_text(encoding="utf-8", errors="replace")
            included |= set(INCLUDE.findall(text))
    assert included
    for name in included:
        assert any(fnmatch.fnmatch(name, pattern) for pattern in paths), name
    parsed = parse(workflow)
    assert parsed["permissions"] == {"contents": "read"}
    # No permission to write, although the second try of its upload overwrites.
    assert not re.search(r"\bwrite\b", workflow)
    job = job_in(parsed, "downstream")
    [checkout] = steps_using(job, "actions/checkout")
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
    # The Copier of the blueprint bots, which Renovate updates apart from the tools
    # of the tests.
    assert (
        "uv pip install --system --require-hashes -r stacks/copier/requirements.txt"
        in [step.get("run") for step in job["steps"]]
    )
    assert [
        setup["with"]["cache-dependency-glob"]
        for setup in steps_using(job, "astral-sh/setup-uv")
    ] == ["stacks/copier/requirements.txt"]
    run = script_of(job, "Update every repository that takes the blueprint")
    # The matrix of the jobs downstream (<name>): each repository whose update or
    # answers the pull request changes (#1166).
    assert '--output "$GITHUB_OUTPUT")\n' in run
    assert job["outputs"] == {
        "matrix": "${{ steps.update.outputs.matrix }}",
        "run": "${{ steps.update.outputs.run }}",
    }
    checks = job_in(parsed, "checks")
    assert checks["permissions"] == {"contents": "read"}
    [checkout] = steps_using(checks, "actions/checkout")
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}
    uv = steps_using(checks, "astral-sh/setup-uv")
    assert [setup["with"]["enable-cache"] for setup in uv] == [False]
    assert steps_using(checks, "step-security/harden-runner")
    update = script_of(checks, "Update the repository")
    assert '--only "$NAME" --work "$kept"' in update
    assert 'arguments+=(--base "$(git rev-parse HEAD^1)")\n' in update
    # The checks run without the token, which only the download of krankerl takes.
    checked = script_of(checks, "Run the checks of the repository")
    assert 'downstream.py --checks "$NAME" --work "$KEPT"' in checked
    assert [
        step.get("name") for step in checks["steps"] if "github.token" in str(step)
    ] == ["Install krankerl, which builds the package of the app"]
    assert 'arguments+=(--base "$(git rev-parse HEAD^1)")\n' in run
    assert 'python3 downstream.py "${arguments[@]}"\n' in run
    # Answers of tests/answers/ that differ fail the weekly run, as a warning in a
    # green run reaches nobody, and only warn in a pull request, which isn't at fault
    # (#843). The run of main takes them anew from each repository and keeps them for
    # the fix bot, which brings them in its pull request of the fixes of main.
    assert "else\n  # A pull request only warns" in run
    assert "  arguments+=(--drift-fails)\n" in run
    take = step_in(job, "Take the answers of the repositories anew")
    assert condition_of(take) == (
        "${{ failure() && github.event_name != 'pull_request' && "
        "github.ref_name == github.event.repository.default_branch }}"
    )
    assert take["run"].startswith("python3 downstream.py --answers\n")
    assert 'fix keep "$RUNNER_TEMP/fixes"' in take["run"]
    # With a second try when GitHub's artifact service fails, as in the required
    # checks (#1095).
    keep, again = steps_using(job, "actions/upload-artifact")
    assert condition_of(keep) == "${{ !cancelled() && steps.fix.outcome == 'success' }}"
    assert keep["with"]["name"] == "fixes-downstream"
    assert keep["with"]["if-no-files-found"] == "ignore"
    assert keep["continue-on-error"] is True
    assert condition_of(again) == (
        "${{ !cancelled() && steps.fixes.outcome == 'failure' }}"
    )
    assert again["with"] == {**keep["with"], "overwrite": True}
    assert job["steps"][-1] == explain_step("downstream")
    explained_under_their_comments(workflow)
    # The rules of main require the one check that sums up the update of every
    # repository and the checks of each, so that no release brings a change that
    # stops the update pull request of one (decision 1410); the jobs that it sums up
    # are no required checks of their own, as a matrix that its condition skips
    # reports none of its jobs.
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )
    required = settings["branch"]["required_checks"]
    assert "downstream gate" in required
    assert not {"downstream", "downstream (${{ matrix.name }})"} & set(required)
    gate = job_in(parsed, "gate")
    assert gate["name"] == "downstream gate"
    assert gate["needs"] == ["downstream", "checks"]
    # A run that found nothing to check skips the gate, which GitHub counts as passed;
    # a job that failed, was cancelled or found repositories to check runs it.
    assert gate["if"] == (
        "${{ !cancelled() && (needs.downstream.result != 'success' ||"
        " needs.downstream.outputs.run == 'true') }}"
    )
    assert "permissions" not in gate
    summed = script_of(gate, "Require the update of every repository to pass")
    assert step_in(gate, "Require the update of every repository to pass")["env"] == {
        "RESULT": "${{ needs.downstream.result }} ${{ needs.checks.result }}"
    }
    assert '"$result" != success && "$result" != skipped' in summed
    # The flaky-test bot counts the job that failed, not the one that sums it up.
    assert "this job only sums up the jobs that it needs" in summed
    assert gate["steps"][-1] == explain_step("downstream gate")


def website_step(check: str) -> str:
    start = check.index('step "Website"')
    return check[start : check.index("if [[ -f scripts/check-project.sh ]]", start)]


@pytest.mark.parametrize("kind", KINDS)
def test_the_checks_build_the_website(projects: dict[str, Path], kind: str) -> None:
    check = (projects[kind] / "scripts/check.sh").read_text(encoding="utf-8")
    generic = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")

    # After the checks of the stack and before those of the project alone, the same
    # in every kind of project.
    website = check.index('\nstep "Website"\n')
    assert check.rindex('\nstep "') == website
    assert website < check.index("if [[ -f scripts/check-project.sh ]]")
    assert website_step(check) == website_step(generic)
    own = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    assert website_step(check) == website_step(own)
    contributing = (projects[kind] / "CONTRIBUTING.md").read_text(encoding="utf-8")
    # On Windows with the launcher of python.org, which every install has, and not
    # with python, which can be the stub of the Microsoft Store.
    assert (
        "On Windows, use `py -3` in place of `python3` and `.venv-docs/Scripts/` in"
        " place of `.venv-docs/bin/`"
    ) in contributing
    assert "`bash scripts/check.sh` builds the website strictly as well" in contributing
    # What a project writes into scripts/check-site.sh takes the folder from its
    # argument, as the checks build the website elsewhere than the check docs.
    assert (
        "and, where it exists, runs `scripts/check-site.sh` with the folder of that"
        " build, as the check *docs* does"
    ) in contributing
    agents = (projects[kind] / "AGENTS.md").read_text(encoding="utf-8")
    assert (
        "`scripts/check-site.sh`, which `scripts/check.sh` and the check *docs* run"
        " with the folder of the built website as its argument."
    ) in agents


# A MkDocs that records how the step calls it, and whether the folder it builds into
# is a new one under TMPDIR, and that fails like a strict build with a broken link
# when FAIL is set.
FAKE_MKDOCS = """#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "${NO_MKDOCS_2_WARNING:-}" "$@" > "$CALLS"
if [[ "$4" == "$TMPDIR"/* && -d "$4" ]]; then
  echo "a new folder" >> "$CALLS"
fi
echo "<h1>Demo</h1>" > "$4/index.html"
if [[ -n "${BROKEN:-}" ]]; then
  echo '<html lang="en"><link rel="canonical" href="https://x.org/">' > "$4/index.html"
  echo '<html lang="en"><meta name="generator" content="mkdocs-1.6.1">' > "$4/guide.html"
fi
if [[ -n "${LOST:-}" ]]; then
  echo '<html lang="en"><meta name="generator" content="mkdocs-1.6.1"><p></p>' > "$4/index.html"
fi
echo "INFO    -  Building documentation to directory: $4"
if [[ -n "${FAIL:-}" ]]; then
  echo "WARNING -  Doc file 'index.md' contains a link 'nowhere.md', but the target is not found."
  echo "Aborted with 1 warnings in strict mode!"
  exit 1
fi
"""


# A scripts/check-site.sh that records what it gets and where it runs, and that fails
# with a code of its own when FAIL_SITE is set.
FAKE_CHECK_SITE = """#!/usr/bin/env bash
set -euo pipefail
{
  echo "$# argument"
  if [[ "$1" == "$TMPDIR"/* && -f "$1/index.html" ]]; then
    echo "the website that the step built"
  fi
  if [[ -f scripts/check-site.sh ]]; then
    echo "at the root of the repository"
  fi
} > "$SITE_CALLS"
echo "The checks of this project ran."
if [[ -n "${FAIL_SITE:-}" ]]; then
  echo "robots.txt: keeps the search engines out"
  exit 3
fi
"""


def run_the_website_step(
    projects: dict[str, Path],
    tmp_path: Path,
    mkdocs: str,
    pages: tuple[str, ...] = ("mkdocs.yml", "docs/index.md"),
    fail: bool = False,
    tool: bool = False,
    broken: bool = False,
    lost: bool = False,
    check_site: bool = False,
    fail_site: bool = False,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """The step Website of scripts/check.sh, in a repository with these pages and a
    fake MkDocs at this place: in .venv-docs, in an activated environment (VIRTUAL_ENV
    and its folder), alone on the PATH, or nowhere (""); with lost, its home page
    shows a picture that the built page lacks; with check_site, it has a fake
    scripts/check-site.sh, which records its call in the file site-calls of tmp_path,
    and with fail_site that script fails too."""
    check = (projects["generic"] / "scripts/check.sh").read_text(encoding="utf-8")
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    # Its set-up, such as set -euo pipefail and the folder it runs in, and the step.
    script = set_up_of(check)
    if tool:
        # The Python and blueprint.py that the step Pages in one column found.
        script += (
            f"python={shlex.quote(Path(sys.executable).as_posix())}\n"
            f"tool={shlex.quote((ROOT / 'blueprint.py').as_posix())}\n"
        )
    script += website_step(check)
    (repository / "scripts/website.sh").write_text(
        script, encoding="utf-8", newline="\n"
    )
    if check_site:
        (repository / "scripts/check-site.sh").write_text(
            FAKE_CHECK_SITE, encoding="utf-8", newline="\n"
        )
    for page in pages:
        (repository / page).parent.mkdir(parents=True, exist_ok=True)
        (repository / page).write_text("# Demo\n", encoding="utf-8", newline="\n")
    if lost:
        (repository / "docs/index.md").write_text(
            "# Demo\n\n![The screen](images/screen.png)\n", encoding="utf-8"
        )
    # The PATH without a MkDocs of this computer.
    path = [
        entry
        for entry in os.environ.get("PATH", os.defpath).split(os.pathsep)
        if not shutil.which("mkdocs", path=entry)
    ]
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"NO_MKDOCS_2_WARNING", "FAIL", "FAIL_SITE", "VIRTUAL_ENV"}
    }
    if mkdocs:
        if mkdocs == "PATH":
            fake = tmp_path / "bin/mkdocs"
            path.insert(0, str(fake.parent))
        elif mkdocs.startswith("VIRTUAL_ENV/"):
            # As its activation leaves it, in bash or in PowerShell on Windows.
            fake = tmp_path / "environment" / mkdocs.removeprefix("VIRTUAL_ENV/")
            environment["VIRTUAL_ENV"] = str(tmp_path / "environment")
            path.insert(0, str(fake.parent))
        else:
            fake = repository / mkdocs
        fake.parent.mkdir(parents=True, exist_ok=True)
        fake.write_text(FAKE_MKDOCS, encoding="utf-8", newline="\n")
        fake.chmod(0o755)
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    calls = tmp_path / "calls"
    environment.update(
        PATH=os.pathsep.join(path),
        TMPDIR=str(temporary),
        CALLS=str(calls),
        SITE_CALLS=str(tmp_path / "site-calls"),
    )
    if fail_site:
        environment["FAIL_SITE"] = "1"
    if fail:
        environment["FAIL"] = "1"
    if broken:
        environment["BROKEN"] = "1"
    if lost:
        environment["LOST"] = "1"
    assert BASH
    result = subprocess.run(
        [BASH, "scripts/website.sh"],
        cwd=repository,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    return result, calls, temporary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "mkdocs",
    [
        # The tools of the preview, as CONTRIBUTING.md and the dev container set
        # them up on Linux and macOS, and on Windows.
        ".venv-docs/bin/mkdocs",
        ".venv-docs/Scripts/mkdocs.exe",
        # The tools of an activated environment.
        "VIRTUAL_ENV/bin/mkdocs",
        "VIRTUAL_ENV/Scripts/mkdocs.exe",
    ],
)
def test_the_website_step_builds_the_website_strictly(
    projects: dict[str, Path], tmp_path: Path, mkdocs: str
) -> None:
    result, calls, temporary = run_the_website_step(projects, tmp_path, mkdocs)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "The website builds strictly." in result.stdout
    # Its log only when the build fails.
    assert "INFO" not in result.stdout + result.stderr
    recorded = calls.read_text(encoding="utf-8").splitlines()
    assert recorded[:4] == ["true", "build", "--strict", "--site-dir"]
    assert recorded[5:] == ["a new folder"]
    # The website goes again: nothing is left in the temporary folder.
    assert list(temporary.iterdir()) == []


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("broken", [False, True])
def test_the_website_step_checks_what_the_hooks_promise(
    projects: dict[str, Path], tmp_path: Path, broken: bool
) -> None:
    # As the check docs checks it after the build, with blueprint.py site-check.
    result, _, temporary = run_the_website_step(
        projects, tmp_path, ".venv-docs/bin/mkdocs", tool=True, broken=broken
    )

    assert "The website builds strictly." in result.stdout
    if broken:
        assert result.returncode == 1
        assert "/guide.html: no canonical address\n" in result.stdout
        assert (
            "The website breaks what its hooks promise; the lines above name each"
            " file.\n"
        ) in result.stdout
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        assert "keeps what its hooks promise (one language).\n" in result.stdout
    assert list(temporary.iterdir()) == []


@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_website_step_names_a_picture_that_a_page_lost(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The step reads the Markdown of the pages in docs/ of the repository, although
    # MkDocs built the website into a temporary folder: a lightbox that takes the
    # pictures out of the pages fails it, with the page and the picture.
    result, _, _ = run_the_website_step(
        projects, tmp_path, ".venv-docs/bin/mkdocs", tool=True, lost=True
    )

    assert result.returncode == 1
    assert "/index.html: has an empty paragraph after" in result.stdout
    assert (
        "/index.html: lacks the picture images/screen.png that docs/index.md shows"
        in result.stdout
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_website_step_shows_why_the_build_fails(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    result, _, temporary = run_the_website_step(
        projects, tmp_path, ".venv-docs/bin/mkdocs", fail=True
    )

    assert result.returncode == 1
    assert "contains a link 'nowhere.md', but the target is not found" in result.stdout
    # Which MkDocs failed, and where to find how to install it again.
    assert (
        "The website fails to build strictly with .venv-docs/bin/mkdocs; the log above"
        " says why.\nTools that are out of date or incomplete install again as"
        " CONTRIBUTING.md shows.\n"
    ) in result.stdout
    assert "The website builds strictly." not in result.stdout
    assert list(temporary.iterdir()) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("mkdocs", "pages", "message"),
    [
        # Without the tools, as in the CI, whose check docs builds the website.
        (
            "",
            ("mkdocs.yml", "docs/index.md"),
            "MkDocs is not installed here; the CI builds the website.",
        ),
        # A MkDocs from elsewhere, such as Homebrew or pipx, has neither the theme nor
        # the plugins of the website, and would fail every check.
        (
            "PATH",
            ("mkdocs.yml", "docs/index.md"),
            "MkDocs is not installed here; the CI builds the website.",
        ),
        # Without a home page, as before the first page of a project without sample
        # code, or without mkdocs.yml: no website, as in the Docs workflow.
        (
            ".venv-docs/bin/mkdocs",
            ("mkdocs.yml",),
            "No website here: it needs mkdocs.yml and a home page, docs/index.md.",
        ),
        (
            ".venv-docs/bin/mkdocs",
            ("docs/index.md",),
            "No website here: it needs mkdocs.yml and a home page, docs/index.md.",
        ),
    ],
)
def test_the_website_step_passes_without_tools_or_website(
    projects: dict[str, Path],
    tmp_path: Path,
    mkdocs: str,
    pages: tuple[str, ...],
    message: str,
) -> None:
    result, calls, _ = run_the_website_step(projects, tmp_path, mkdocs, pages)

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == f"\n== Website\n{message}\n"
    assert not calls.exists()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("check_site", [False, True])
def test_the_website_step_runs_the_checks_of_the_project_where_it_has_them(
    projects: dict[str, Path], tmp_path: Path, check_site: bool
) -> None:
    # As the check docs runs scripts/check-site.sh after the build, with the folder of
    # the website: here the new one of the step, and without the Python of site-check,
    # which the script of a project doesn't need.
    result, _, temporary = run_the_website_step(
        projects, tmp_path, ".venv-docs/bin/mkdocs", check_site=check_site
    )

    assert result.returncode == 0, result.stdout + result.stderr
    ran = "The checks of this project ran.\n" if check_site else ""
    assert result.stdout == f"\n== Website\nThe website builds strictly.\n{ran}"
    site_calls = tmp_path / "site-calls"
    assert site_calls.exists() == check_site
    if check_site:
        assert site_calls.read_text(encoding="utf-8").splitlines() == [
            "1 argument",
            "the website that the step built",
            "at the root of the repository",
        ]
    assert list(temporary.iterdir()) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_website_step_fails_with_the_checks_of_the_project(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    result, _, temporary = run_the_website_step(
        projects,
        tmp_path,
        ".venv-docs/bin/mkdocs",
        check_site=True,
        fail_site=True,
    )

    # What the project found, and who found it, as for the other checks of the step.
    assert result.returncode == 1
    assert result.stdout == (
        "\n== Website\nThe website builds strictly.\n"
        "The checks of this project ran.\n"
        "robots.txt: keeps the search engines out\n"
        "The website fails the checks of this project in scripts/check-site.sh; the"
        " lines above say which.\n"
    )
    assert list(temporary.iterdir()) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("mkdocs", "pages", "fail"),
    [
        # A website that doesn't build, which the script of the project can't check.
        (".venv-docs/bin/mkdocs", ("mkdocs.yml", "docs/index.md"), True),
        # No tools to build one, which the CI has.
        ("", ("mkdocs.yml", "docs/index.md"), False),
        # No website.
        (".venv-docs/bin/mkdocs", ("mkdocs.yml",), False),
    ],
)
def test_the_website_step_runs_the_checks_of_the_project_only_on_a_built_website(
    projects: dict[str, Path],
    tmp_path: Path,
    mkdocs: str,
    pages: tuple[str, ...],
    fail: bool,
) -> None:
    result, _, _ = run_the_website_step(
        projects, tmp_path, mkdocs, pages, fail=fail, check_site=True
    )

    assert result.returncode == (1 if fail else 0), result.stdout + result.stderr
    assert "The checks of this project ran." not in result.stdout
    assert not (tmp_path / "site-calls").exists()


# In the copy of the mutation tests, the tool is the code with the mutants, which the
# variables of mutmut switch in the process that this test starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("broken", [False, True])
def test_the_website_step_runs_the_checks_of_the_project_after_the_promises(
    projects: dict[str, Path], tmp_path: Path, broken: bool
) -> None:
    result, _, _ = run_the_website_step(
        projects,
        tmp_path,
        ".venv-docs/bin/mkdocs",
        tool=True,
        broken=broken,
        check_site=True,
    )

    ran = "The checks of this project ran.\n"
    if broken:
        assert result.returncode == 1
        assert ran not in result.stdout
    else:
        assert result.returncode == 0, result.stdout + result.stderr
        promises = "keeps what its hooks promise (one language).\n"
        assert result.stdout.index(promises) < result.stdout.index(ran)


@pytest.mark.parametrize("kind", KINDS)
def test_the_dev_container_sets_up_the_tools_of_the_website(
    projects: dict[str, Path], kind: str
) -> None:
    setup = (projects[kind] / ".devcontainer/setup.sh").read_text(encoding="utf-8")
    start = setup.index("if [[ -f mkdocs.yml ]]; then")
    # The block of the website, up to its end.
    tools = setup[start : setup.index("\nfi\n", start) + len("\nfi\n")]

    assert "\n  python3 -m venv .venv-docs\n" in tools
    assert (
        "\n  .venv-docs/bin/pip install --require-hashes -r .github/docs-requirements.txt\n"
        in tools
    )
    # The images of the Python projects have Python; the others get its venv first,
    # before ShellCheck, which needs it as well.
    python = "python3-venv" not in setup
    assert python == (kind in {"home-assistant", "github-action", "python-package"})
    assert "apt-get" not in tools
    if not python:
        assert setup.index("sudo apt-get update") < setup.index("python3 -m venv")
    # Last, so that the hook of the checks is set up even when they fail to install.
    assert setup.index("git config core.hooksPath") < setup.index(".venv-docs")


def test_the_clean_up_bot_keeps_the_work_of_others() -> None:
    bot = (ROOT / ".github/workflows/cleanup.yml").read_text(encoding="utf-8")
    # Only a branch that main holds completely goes.
    assert bot.index('if [[ "$ahead" == 0 ]]; then') < bot.index("--method DELETE")
    for kept in ("release-please--*", "renovate/*", "dependabot/*"):
        assert kept in bot, kept
