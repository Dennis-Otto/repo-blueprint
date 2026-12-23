"""Tests of the template: runs."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import (
    BY_HAND,
    in_a_repository,
)
from shell import BASH
from workflow_steps import (
    RUN_URL,
    condition_of,
    job_in,
    parse,
    recording,
    step_in,
)

from blueprint.bot_health import (
    BROKE_BEFORE,
)
from test_template.rendering import (
    CODE_SCANNING_JOBS,
    GUARD,
    KINDS,
    NEXTCLOUD_PHP_EXTENSIONS,
    NODE,
    ONE_GROUP_PER_PULL_REQUEST,
    OTHER_CHECKS,
    PYTHON3,
    RENDERS_ONE_AT_A_TIME,
    ROOT,
    SUMS_UP,
    a_change,
    after_the_checks_job,
    check_names,
    explain_step,
    files_of,
    files_of_the_blueprint,
    keep_the_issue_of_a_bot,
    only_the_report_writes_issues,
    paths_of,
    run_the_steps,
    run_workflow_step,
    runs_for,
    script_of,
    step_named,
    steps_using,
    stub,
    triggers,
    workflows,
)


def test_the_release_of_a_merge_that_failed_runs_once_more() -> None:
    # The failed push of the tag of v0.10.0 held the release and its rollout for 35
    # minutes, until a person ran it again.
    job = after_the_checks_job("release")
    condition = condition_of(job)
    for part in (
        "!github.event.repository.fork",
        "github.event.workflow_run.name == 'Release'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.conclusion == 'failure'",
        "github.event.workflow_run.run_attempt == 1",
    ):
        assert part in condition
    assert job["permissions"] == {"actions": "write"}
    script = script_of(job, "Run the failed jobs of the release once more")
    # It looks at the run first: a release that runs again already is left alone.
    look = script.index(
        'gh api --header "$API_VERSION_HEADER" "repos/$GH_REPO/actions/runs/$RUN"'
    )
    assert look < script.index('gh run rerun "$RUN" --failed')
    assert all("${{" not in step.get("run", "") for step in job["steps"])


# The checks that take seconds, whose runs for different commits never cancel each
# other, and some that take minutes, whose runs for a newer commit cancel the older.
QUICK_CHECKS = [
    "pull-request-title.yml",
    "quick-checks.yml",
    "area-labels.yml",
    "docs.yml",
]


LONG_CHECKS = ["ci-python.yml", "codeql.yml", "variants.yml", "lint.yml"]


def concurrency_of(name: str) -> str:
    workflow = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    found = re.search(
        r"^concurrency:\n  group: (.+)\n  cancel-in-progress: ", workflow, re.M
    )
    assert found, name
    return found[1]


@pytest.mark.parametrize("name", QUICK_CHECKS)
def test_a_quick_check_never_cancels_the_run_for_another_commit(name: str) -> None:
    # The release bot edits its pull request while release-please pushes to it, and a
    # late run for the older commit cancelled the required checks of the head. Runs for
    # the same commit, such as those of an edited title, still replace each other.
    group = concurrency_of(name)
    assert "github.event.pull_request.number" in group
    assert group.endswith("-${{ github.event.pull_request.head.sha }}")


def test_the_weekly_docs_run_never_takes_the_place_of_a_waiting_push() -> None:
    # GitHub keeps one waiting run for each group. The run of the schedule publishes
    # nothing, so in the group of main it could leave the latest commit unpublished.
    group = concurrency_of("docs.yml")
    assert "github.event_name == 'schedule' && 'weekly-' || ''" in group


@pytest.mark.parametrize("name", LONG_CHECKS)
def test_a_long_check_cancels_the_runs_for_older_commits(name: str) -> None:
    # Their runners are worth more than the race, which the bot for cancelled checks
    # repairs.
    assert "head.sha" not in concurrency_of(name)


# What a newer push to main does to the run of the commit before, for each workflow
# that a push to main starts (decision 0076); a new one takes a side here.
ON_PUSH_TO_MAIN = {
    # The checks and the scanners: a run of main only tells the state of main, which
    # the run of the newer commit tells as well, so it cancels the older run, as the
    # runs of a pull request do. The coverage of main and the fix bot take only runs
    # that ended, and the bot for cancelled checks starts the run of the head again
    # when a late run for an older commit cancelled it.
    "cancels": {
        "action-test.yml",
        "ci.yml",
        "installers.yml",
        "codeql.yml",
        "links.yml",
        "osv-scanner.yml",
        "windows.yml",
        "zizmor.yml",
    },
    # The bots whose newest run does all the work of an older one, in one group.
    "replaces": {
        "dashboard.yml",
        "settings.yml",
    },
    # They publish, commit or change GitHub, the website and the release among them:
    # a run that started ends, and only the newest of those that wait for it runs, but
    # for the release, where each run has its turn.
    "waits": {"diagrams.yml", "docs.yml", "labels.yml", "release.yml"},
    # A push of a few files starts them, or their jobs wait for each other on their
    # own; OpenSSF Scorecard publishes its results, in one short job. Downstream runs
    # on a push of new answers only, and each run tells whether they hold (#1061).
    "runs": {
        "downstream.yml",
        "findings.yml",
        "renovate.yml",
        "scorecard.yml",
        "screenshot-bot.yml",
        "update-branches.yml",
    },
}


# The runs of a pull request and those of the pushes to main cancel their older runs;
# a run on a schedule or by hand is in a group of its own, which no push cancels.
SUPERSEDED = {
    "group": "${{ github.workflow }}-${{ github.event.pull_request.number"
    " || (github.event_name == 'push' && github.ref) || github.run_id }}",
    "cancel-in-progress": "${{ github.event_name == 'pull_request'"
    " || github.event_name == 'push' }}",
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_no_job_of_a_run_that_a_newer_push_cancelled_waits_for_a_runner(
    projects: dict[str, Path], project: str
) -> None:
    # Under always(), a job that sums up others starts in a run that a newer push
    # cancelled as well: it waited for a runner, up to half an hour, only to fail, and
    # the run of the new commit shares the group of the workflow, so it couldn't start
    # before (decision 1466). Under !cancelled(), GitHub lists it as cancelled, which is
    # no pass of a required check either.
    root = ROOT if project == "blueprint" else projects[project]
    looked = 0
    for name, text in workflows(root).items():
        workflow = parse(text)
        if "pull_request" not in (workflow["on"] or {}):
            continue
        cancels = (workflow.get("concurrency") or {}).get("cancel-in-progress", False)
        if not cancels:
            continue
        looked += 1
        for job_id, job in workflow["jobs"].items():
            assert "always()" not in condition_of(job), (name, job_id)
    assert looked > 5


def cancels_a_push(value: bool | str) -> bool:
    """Whether a cancel-in-progress cancels the run of a push: its value, or that of
    its expression, which compares only the name of the event."""
    if isinstance(value, bool):
        return value
    found = re.fullmatch(r"\$\{\{ (.+) \}\}", value)
    assert found, value
    events = re.findall(r"github\.event_name == '(\w+)'", found[1])
    assert (
        " || ".join(f"github.event_name == '{event}'" for event in events) == found[1]
    )
    return "push" in events


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_push_to_main_cancels_only_the_checks_of_the_commit_before(
    projects: Mapping[str, Path], project: str
) -> None:
    # A push to main started the checks again while those of the commit before still
    # ran, and both held runners to the end, of the 20 that the free plan has for all
    # repositories of the owner.
    root = ROOT if project == "blueprint" else projects[project]
    sides = {name: side for side, names in ON_PUSH_TO_MAIN.items() for name in names}
    found = set()
    for path, text in sorted(workflows(root).items()):
        parsed = parse(text)
        if "push" not in (parsed["on"] or {}):
            continue
        name = "ci.yml" if path.startswith("ci-") else path
        assert name in sides, f"{path}: what does a newer push do to its run?"
        found.add(sides[name])
        concurrency = parsed.get("concurrency")
        if sides[name] == "cancels":
            assert concurrency == SUPERSEDED, path
            assert cancels_a_push(concurrency["cancel-in-progress"])
        elif sides[name] == "runs":
            # Or, for the screenshot bot, only its runs by hand wait in one group:
            # a push only plans, in a group of its own; or, for Downstream, only the
            # runs of a pull request cancel each other.
            assert concurrency in (
                None,
                RENDERS_ONE_AT_A_TIME,
                ONE_GROUP_PER_PULL_REQUEST,
            ), path
        else:
            # Every push to main is in the same group, whose newest run replaces the
            # older one or waits for it.
            assert concurrency is not None, path
            assert "run_id" not in concurrency["group"], path
            replaces = sides[name] == "replaces"
            assert cancels_a_push(concurrency["cancel-in-progress"]) is replaces, path
    assert found >= {"cancels", "waits", "runs"}


@pytest.mark.parametrize(
    ("value", "cancels"),
    [
        (True, True),
        (False, False),
        ("${{ github.event_name == 'pull_request' }}", False),
        (SUPERSEDED["cancel-in-progress"], True),
    ],
)
def test_a_cancel_in_progress_is_read_for_a_push(
    value: bool | str, cancels: bool
) -> None:
    assert cancels_a_push(value) is cancels


def test_the_tests_start_the_bash_of_the_path() -> None:
    # A bare "bash" ran the steps in WSL on Windows, and scripts/check.sh failed there:
    # the first argument of a call or of a list or tuple, alone or after env; only the
    # search for it may name it. A search of the whole PATH finds the same WSL from
    # PowerShell or an IDE: every test takes BASH of tests/shell.py.
    bare = re.compile(r'(?:\[|(?<!which)\()\s*(?:"/usr/bin/env",\s*)?"bash"\s*[,\])]')
    anywhere = re.compile(r'which\(\s*"bash"\s*\)')
    for path in sorted((ROOT / "tests").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert not bare.search(text), path.name
        assert not anywhere.search(text), path.name


# The variables that a script may read without an env: that sets them: those of the
# runner, of bash and of the system, and the hosts that a job leaves out of the wait for
# Harden-Runner, which a job without any doesn't name.
GIVEN_BY_THE_RUNNER = re.compile(
    r"(?:GITHUB|RUNNER|ACTIONS|BASH)_\w+|CI|HOME|PATH|PWD|PIPESTATUS|RANDOM|SECONDS|TMPDIR|SKIP_WAIT"
)


def variables_without_a_value(found: Mapping[str, Any]) -> list[str]:
    """Each variable in capitals that the script of a step of the parsed workflow reads,
    by $NAME, by env.NAME of a filter of jq or by os.environ of Python, and that neither
    an env: sets nor the script itself, nor a step before it through $GITHUB_ENV."""
    problems = []
    for job_id, job in (found.get("jobs") or {}).items():
        exported = ""
        for number, step in enumerate(job.get("steps") or [], 1):
            script = "\n".join(
                line
                for line in (step.get("run") or "").splitlines()
                if not line.lstrip().startswith("#")
            )
            read = {
                name
                for pattern in (
                    r"\$\{?[#!]?([A-Z][A-Z0-9_]*)",
                    r"\benv\.([A-Z][A-Z0-9_]*)",
                    r"os\.environ(?:\.get\(|\[)[\"']([A-Z][A-Z0-9_]*)",
                )
                for name in re.findall(pattern, script)
            }
            named = " ".join(re.findall(r"\b(?:for|read|mapfile)\b([^\n;]*)", script))
            own = {
                *re.findall(r"(?<![\w$])([A-Z][A-Z0-9_]*)\+?=", script + exported),
                *re.findall(r"(?<![$\w])[A-Z][A-Z0-9_]*\b", named),
                *(
                    name
                    for scope in (found, job, step)
                    for name in scope.get("env") or {}
                ),
            }
            problems += [
                f"{job_id}: {step.get('name') or f'step {number}'}: {name}"
                for name in sorted(read - own)
                if not GIVEN_BY_THE_RUNNER.fullmatch(name)
            ]
            if "GITHUB_ENV" in script:
                exported += f"\n{script}"
    return problems


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_script_of_a_workflow_reads_only_variables_that_it_gets(
    projects: Mapping[str, Path], project: str
) -> None:
    # bash takes a variable without a value for an empty text, and neither ShellCheck nor
    # actionlint names one in capitals. The tests that run a step give it its variables
    # themselves, so a value that its env: lost broke no test.
    root = ROOT if project == "blueprint" else projects[project]
    for name, text in workflows(root).items():
        assert variables_without_a_value(parse(text)) == [], name


@pytest.mark.parametrize(
    ("script", "missing"),
    [
        ('echo "$EVENT ${#PLACES[@]} $GITHUB_REF"', ["EVENT", "PLACES"]),
        ("# $EVENT\nPLACES=(a b)\necho ${PLACES[0]} $JOB $WHOLE", []),
        ('for LEG in 1 2; do echo "$LEG"; done; read -r A B <<<"$JOB"; echo $A$B', []),
        ("gh api x --jq 'select(.title == env.TITLE)'", ["TITLE"]),
        ("python3 -c 'import os; os.environ[\"TITLE\"]'", ["TITLE"]),
        ('echo "$BEFORE"', []),
    ],
)
def test_a_variable_without_a_value_is_named(script: str, missing: list[str]) -> None:
    before = 'echo "BEFORE=1" >> "$GITHUB_ENV"'
    steps = [{"run": before}, {"name": "Step", "env": {"JOB": "x"}, "run": script}]
    found = {"env": {"WHOLE": "x"}, "jobs": {"job": {"steps": steps}}}
    assert variables_without_a_value(found) == [
        f"job: Step: {name}" for name in missing
    ]


def test_the_checks_run_on_windows_as_well(projects: dict[str, Path]) -> None:
    # Contributors on Windows run scripts/check.sh in Git Bash; the other workflows
    # run on Linux only.
    windows = (ROOT / ".github/workflows/windows.yml").read_text(encoding="utf-8")
    check = job_in(windows, "check")
    assert check["runs-on"] == "windows-2025"
    # Half as long again as the slowest run that passed on 2026-12-21 (decision 1132), with
    # the folders of the tests on the faster disk of the runner.
    assert check["timeout-minutes"] == 45
    checks = step_in(check, "Run the checks")
    assert checks["env"] == {"PYTEST_DEBUG_TEMPROOT": "${{ runner.temp }}"}
    assert parse(windows)["defaults"]["run"]["shell"] == "bash"
    assert "run: pip install --require-hashes -r requirements-dev.txt\n" in windows
    assert "run: bash scripts/check.sh\n" in windows
    # Every week, and for each pull request that changes what the checks run, the
    # template that the tests render among it: its paths must be valid on Windows too.
    assert "  schedule:\n    - cron: " in windows
    paths = re.search(r"  pull_request:\n    paths:\n((?:      - .+\n)+)", windows)
    assert paths
    # The same paths on main: a red run there is what opens an issue, and a pull request
    # doesn't wait for this check.
    assert f"  push:\n    branches: [main]\n    paths:\n{paths[1]}" in windows
    assert {line[8:].strip('"') for line in paths[1].splitlines()} >= {
        "**.py",
        "blueprint/**",
        "tests/**",
        "template/**",
        "includes/**",
        "copier.yml",
        "pyproject.toml",
        "requirements-dev.txt",
        "scripts/check.sh",
        ".github/workflows/windows.yml",
    }
    # A check of the blueprint alone, which no pull request has to wait for.
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert [job.get("name") for job in parse(windows)["jobs"].values()] == [
        "same files",
        "check (Windows)",
    ]
    assert "check (Windows)" not in settings["branch"]["required_checks"]
    for project in projects.values():
        assert not (project / ".github/workflows/windows.yml").exists()


# The release pull request: the branch of the release bot in this repository, not a
# branch of a fork that is named like it.
RELEASE_PULL_REQUEST = (
    "!startsWith(github.head_ref, 'release-please--') || "
    "github.event.pull_request.head.repo.full_name != github.repository"
)


# The scanners of pull requests, by workflow and job, each with a path filter for the
# files it reads. zizmor is none of them: the rules of main wait for its analysis of
# every pull request, as they do for the fuzzing, which looks at the files itself.
SCANNERS = {
    "osv-scanner.yml": "pull-request",
    "links.yml": "links",
}


def test_the_release_pull_request_runs_nothing_that_its_change_cannot_fail() -> None:
    # It changes the changelog and the version, which no kind of project renders and
    # no scanner reads, and the pull requests it releases ran every check already.
    flows = workflows(ROOT)
    # The legs of the Variants wait for their plan, which it skips.
    skipped = {"variants.yml": "plan", "fuzz.yml": "fuzz", **SCANNERS}
    for name, job in skipped.items():
        assert RELEASE_PULL_REQUEST in condition_of(job_in(flows[name], job)), name
    # Every tool of the rule of code scanning analyzes it, or its merge would wait.
    for name, job in CODE_SCANNING_JOBS.values():
        assert "if" not in job_in(flows[name], job), name
    # The hints at the prose, steps of lint, which start with the changed documents.
    documents = step_in(job_in(flows["lint.yml"], "lint"), "Find the changed documents")
    assert RELEASE_PULL_REQUEST in condition_of(documents)


def test_one_check_stands_for_every_variant() -> None:
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    gate = job_in(variants, "variants")
    assert gate["name"] == "variants"
    assert gate["needs"] == ["plan", "variant", "pictures"]
    # Also after a variant failed, so that the check reports the failure.
    assert condition_of(gate) == "${{ !cancelled() }}"
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )
    # A matrix that its condition skips reports none of its legs, so none is required.
    required = settings["branch"]["required_checks"]
    assert [check for check in required if check.startswith(("variant", "update"))] == [
        "variants"
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("result", "passes"),
    [("success", True), ("skipped", True), ("failure", False), ("cancelled", False)],
)
def test_the_check_variants_passes_when_every_variant_passed_or_none_ran(
    tmp_path: Path, result: str, passes: bool
) -> None:
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    script = script_of(variants, "Require every variant to pass, or none to run")
    (tmp_path / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    assert BASH
    done = subprocess.run(
        [BASH, "-e", "step.sh"],
        cwd=tmp_path,
        env={**os.environ, "RESULT": result},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert (done.returncode == 0) == passes, done.stderr
    # The flaky-test bot counts the variant that failed, not this job as well.
    assert (SUMS_UP in done.stdout) != passes
    if not passes:
        assert done.stdout.startswith(
            f"The plan, the variants and their pictures: {result}\n"
            f"::error title=Variants::A job that this one needs ended with {result} ("
        )


def test_the_check_variants_fails_with_its_plan() -> None:
    # A plan that fails skips the legs, which alone would look like none had to run.
    step = workflow_steps.step(
        "variants.yml", "variants", "Require every variant to pass, or none to run"
    )
    assert step["env"]["RESULT"] == (
        "${{ needs.plan.result }} ${{ needs.variant.result }}"
        " ${{ needs.pictures.result }}"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("results", "passes"),
    [
        ("success success success", True),
        # Nothing that a project gets changes, and the release pull request.
        ("success skipped success", True),
        ("skipped skipped skipped", True),
        ("failure skipped success", False),
        ("success failure success", False),
        ("success success failure", False),
    ],
)
def test_the_check_variants_needs_the_plan_and_each_leg(
    tmp_path: Path, results: str, passes: bool
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "variants",
        "Require every variant to pass, or none to run",
        env={"RESULT": results},
    )
    assert (done.returncode == 0) == passes, done.stderr


def test_the_legs_of_the_variants_come_from_their_plan() -> None:
    variants = workflow_steps.workflow("variants.yml")
    job = job_in(variants, "variant")
    # Only the legs that the pull request changes, and a matrix that has a leg: GitHub
    # stops at one without.
    assert job["needs"] == "plan"
    assert condition_of(job) == "needs.plan.outputs.run == 'true'"
    assert job["strategy"] == {
        "fail-fast": False,
        "matrix": "${{ fromJSON(needs.plan.outputs.matrix) }}",
    }
    plan = job_in(variants, "plan")
    # Its name is the check that the PR coach explains, with both outputs of the step.
    assert plan["name"] == "variants plan"
    assert plan["steps"][-1] == explain_step("variants plan")
    assert plan["outputs"] == {
        "matrix": "${{ steps.legs.outputs.matrix }}",
        "run": "${{ steps.legs.outputs.run }}",
        "pictures": "${{ steps.pictures.outputs.due }}",
    }
    assert step_in(plan, "Find the legs whose project the pull request changes")[
        "id"
    ] == ("legs")
    # The merge commit of the pull request, the main it merges into, and the release that
    # the plan updates each project from (decision 1472).
    assert steps_using(plan, "actions/checkout")[0]["with"]["fetch-depth"] == 0


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(("base", "arguments"), [("HEAD^1", "--base HEAD^1"), ("", "")])
def test_only_a_pull_request_names_a_base_for_the_plan(
    tmp_path: Path, base: str, arguments: str
) -> None:
    name = "Find the legs whose project the pull request changes"
    # Neither a schedule nor a run by hand, nor the Next runner workflow, which names
    # a runner, whichever event started it.
    assert workflow_steps.step("variants.yml", "plan", name)["env"]["BASE"] == (
        "${{ github.event_name == 'pull_request' && !inputs.runner && 'HEAD^1' || '' }}"
    )
    done = workflow_steps.run_step(
        tmp_path,
        "variants.yml",
        "plan",
        name,
        env={"BASE": base},
        stubs={"python3": workflow_steps.recording("python3")},
    )
    assert done.returncode == 0, done.stderr
    call = f"python3 variants.py {arguments}".strip()
    assert done.stubbed == [call]


@pytest.mark.parametrize("targets", [1, 2, 5])
@pytest.mark.parametrize("weekly", [True, False])
def test_the_fuzzing_ends_within_its_timeout_however_many_targets(
    tmp_path: Path, targets: int, weekly: bool
) -> None:
    # Every week the targets share one budget, so a new target doesn't push the job
    # past its timeout; a pull request fuzzes each one for a minute.
    workflow = (ROOT / ".github/workflows/fuzz.yml").read_text(encoding="utf-8")
    timeout = re.search(r"timeout-minutes: (\d+)\n    steps:", workflow)
    weekly_budget = re.search(r"'schedule' && '(\d+)'", workflow)
    assert timeout, "the fuzzing has a timeout"
    assert weekly_budget, "the weekly fuzzing has a budget"
    weekly_seconds = int(weekly_budget[1])
    # Five minutes are left for the setup and for the end of the last run.
    assert weekly_seconds + 5 * 60 <= int(timeout[1]) * 60
    repository = tmp_path / "repository"
    (repository / "fuzz").mkdir(parents=True)
    for number in range(targets):
        (repository / f"fuzz/fuzz_{number}.py").write_text("", encoding="utf-8")
    result, calls = run_workflow_step(
        tmp_path,
        script_of(workflow, "Fuzz every target"),
        repository,
        {"python": ""},
        RUNNER_TEMP=(tmp_path / "temp").as_posix(),
        WEEKLY_SECONDS=str(weekly_seconds) if weekly else "",
    )
    assert result.returncode == 0, result.stderr
    budgets = [
        int(found) for found in re.findall(r"-max_total_time=(\d+)", "\n".join(calls))
    ]
    assert len(budgets) == targets
    if weekly:
        assert sum(budgets) <= weekly_seconds
        assert budgets == [weekly_seconds // targets] * targets
    else:
        assert budgets == [60] * targets


def test_a_merge_runs_only_what_keeps_a_baseline_of_main() -> None:
    # main takes a pull request only when it is up to date, so a merge gives main the
    # tree that the checks of the pull request passed with. Each workflow as a
    # repository has it, also one that the blueprint starts only by hand (0179).
    flows = {
        name: in_a_repository(name) if BY_HAND in text else text
        for name, text in workflows(ROOT).items()
    }
    for name in (
        "variants.yml",
        "lint.yml",
        "quick-checks.yml",
        "sbom.yml",
        "fuzz.yml",
    ):
        assert "push" not in triggers(flows[name]), name
    # What depends on tools and sites that move on their own runs every week instead.
    for name in ("variants.yml", "quick-checks.yml", "sbom.yml", "fuzz.yml"):
        assert "schedule" in triggers(flows[name]), name
    # Every release carries an SBOM of its own; the weekly one is the repository's.
    assert set(triggers(flows["sbom.yml"])) == {"schedule", "workflow_dispatch"}
    # The newest Python, Node and PHP three times a week, not after every merge, which took a
    # runner for a quarter of an hour after each of them in an Electron app.
    for name in ("newest-python.yml", "newest-node.yml", "newest-php.yml"):
        assert set(triggers(flows[name])) == {"schedule", "workflow_dispatch"}, name
        [line] = [line for line in triggers(flows[name])["schedule"] if "cron:" in line]
        assert re.fullmatch(r'    - cron: "\d+ 3 \* \* 2,4,6"', line), name
    # After every merge: the coverage of main, the analyses that code scanning compares
    # pull requests with, the website, the release and the branch bot.
    for name in (
        "ci-python.yml",
        "codeql.yml",
        "zizmor.yml",
        "osv-scanner.yml",
        "scorecard.yml",
        "docs.yml",
        "release.yml",
        "update-branches.yml",
    ):
        assert triggers(flows[name])["push"] == ["    branches: [main]"], name


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_scanner_runs_in_the_pull_requests_that_change_what_it_reads(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    scanners = [name for name in SCANNERS if name in flows]
    filters = {name: paths_of(flows[name], "pull_request") for name in scanners}
    assert set(filters) == set(SCANNERS)

    def reads(scanner: str, path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        if scanner == "osv-scanner.yml":
            return bool(re.search(r"requirements[^/]*\.txt$", name)) or name in (
                "package-lock.json",
                "composer.lock",
                "osv-scanner.toml",
            )
        return (
            path.endswith(".md")
            and path != "CHANGELOG.md"
            and not path.startswith("changelog.d/")
        )

    for path in files_of(root):
        for scanner, patterns in filters.items():
            if reads(scanner, path):
                assert runs_for(patterns, [path]), f"{scanner}: {path}"
    # A change of the documentation starts only the link check, and the release pull
    # request, with the changelog and the version, starts none.
    for changed in (
        ["README.md", "docs/index.md"],
        [
            "CHANGELOG.md",
            "changelog.d/dark-mode.md",
            "version.txt",
            ".release-please-manifest.json",
        ],
    ):
        for scanner, patterns in filters.items():
            expected = scanner == "links.yml" and "README.md" in changed
            assert runs_for(patterns, changed) == expected, (scanner, changed)


# The projects that are fuzzed: the blueprint, with targets of its own, and the kinds in
# Python.
FUZZED = ["blueprint", "python-package", "github-action"]


LOOK_FOR_FUZZED_CHANGES = "Look for a change that the fuzzing reads"


def fuzzing_reads(path: str) -> bool:
    """Whether the fuzzing reads a file: the code, the targets, the tools of every
    requirements*.txt and its own workflow."""
    return (
        path.endswith(".py")
        or path.startswith("fuzz/")
        or bool(re.fullmatch(r"requirements[^/]*\.txt", path.rsplit("/", 1)[-1]))
        or path == ".github/workflows/fuzz.yml"
    )


def test_a_change_holds_a_path_longer_than_windows_allows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The longest name of the blueprint, deep in folders, as in the temporary folder of
    # a run on Windows: Git for Windows adds no path longer than 260 characters unless
    # core.longpaths is true, which the runner doesn't say and the configuration of a
    # machine can deny over that of the repository.
    configuration = tmp_path / "gitconfig"
    configuration.write_text("[core]\n\tlongpaths = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(configuration))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    name = "deep/" * 30 + max(files_of(ROOT), key=len)
    repository = a_change(tmp_path, [], [name])
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "-z", "HEAD"],
        cwd=repository,
        capture_output=True,
        check=True,
        encoding="utf-8",
    ).stdout
    assert listed == f"{name}\0"


def test_the_files_of_a_copy_of_the_blueprint_are_those_on_disk(
    tmp_path: Path,
) -> None:
    # The copy of the mutation tests, mutants/, lies inside the checkout, whose Git
    # lists none of its files: they are those on disk, without what .gitignore names.
    subprocess.run(
        ["git", "init", "--quiet"], cwd=tmp_path, capture_output=True, check=True
    )
    copy = tmp_path / "mutants"
    for name in (
        ".gitignore",
        "blueprint.py",
        "docs/index.md",
        "blueprint/__pycache__/cli.cpython-314.pyc",
        ".venv/bin/python",
    ):
        (copy / name).parent.mkdir(parents=True, exist_ok=True)
        (copy / name).write_text("/.venv/\n__pycache__/\n", encoding="utf-8")
    files = [".gitignore", "blueprint.py", "docs/index.md"]
    assert sorted(files_of_the_blueprint(copy)) == files
    # And so are they in a copy outside of every checkout.
    shutil.rmtree(tmp_path / ".git")
    assert sorted(files_of_the_blueprint(copy)) == files


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_fuzz_is_required_exactly_where_the_fuzzing_runs(
    projects: dict[str, Path], project: str
) -> None:
    # A pull request that changes what the targets read merges only once they passed
    # for its last commit, and the kinds without fuzz.yml don't wait for its check.
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    fuzzed = (root / ".github/workflows/fuzz.yml").exists()
    assert fuzzed == (project in FUZZED)
    assert ("fuzz" in settings["branch"]["required_checks"]) == fuzzed


def test_the_fuzzing_reports_on_every_pull_request_and_fuzzes_only_on_a_change() -> (
    None
):
    text = (ROOT / ".github/workflows/fuzz.yml").read_text(encoding="utf-8")
    # No path filter, so that its required check reports, and still no run after a
    # merge.
    assert triggers(text)["pull_request"] == []
    assert set(triggers(text)) == {"pull_request", "schedule", "workflow_dispatch"}
    fuzzing = parse(text)
    assert fuzzing["permissions"] == {"contents": "read"}
    job = job_in(fuzzing, "fuzz")
    assert "permissions" not in job
    # The release pull request of this repository skips the job, which passes the
    # required check as well.
    assert condition_of(job) == RELEASE_PULL_REQUEST
    steps = job["steps"]
    [checkout] = steps_using(job, "actions/checkout")
    # The merge commit of the pull request and main, its first parent.
    assert checkout["with"] == {"persist-credentials": False, "fetch-depth": 2}
    look = step_in(job, LOOK_FOR_FUZZED_CHANGES)
    assert look["id"] == "changes"
    assert look["env"] == {"EVENT": "${{ github.event_name }}"}
    assert steps.index(look) == steps.index(checkout) + 1
    # Each step after it sets up or fuzzes only on a change, and the PR coach still
    # explains a failure.
    after = steps[steps.index(look) + 1 :]
    assert after[-1] == explain_step("fuzz")
    assert condition_of(after[-1]) == "failure()"
    assert len(after) == 5
    for step in after[:-1]:
        assert condition_of(step) == "steps.changes.outputs.fuzz == 'true'", step


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("project", FUZZED)
def test_the_fuzzing_looks_at_every_file_that_it_reads(
    tmp_path: Path, projects: dict[str, Path], project: str
) -> None:
    # A pull request that brings every file of the repository lists exactly those that
    # the fuzzing reads, however many there are: the paths of GitHub look at the first
    # 300 only.
    root = ROOT if project == "blueprint" else projects[project]
    files = files_of(root)
    done = workflow_steps.run_step(
        tmp_path,
        "fuzz.yml",
        "fuzz",
        LOOK_FOR_FUZZED_CHANGES,
        env={"EVENT": "pull_request"},
        root=root,
        workspace=a_change(tmp_path, [], files),
    )
    assert done.returncode == 0, done.stderr
    assert done.outputs == {"fuzz": "true"}
    group = "::group::The changed files that the fuzzing reads\n"
    listed = done.stdout.split(group, 1)[1].split("::endgroup::\n", 1)[0]
    assert sorted(listed.splitlines()) == sorted(filter(fuzzing_reads, files))
    assert done.summary == ""


# The files of main and of the pull request, the event, and whether it fuzzes.
TARGET = "fuzz/fuzz_demo.py"


FUZZING_CHANGES: dict[str, tuple[list[str], list[str], str, bool]] = {
    "code": ([TARGET], [TARGET, "src/demo/core.py"], "pull_request", True),
    "target": ([], [TARGET], "pull_request", True),
    # git lists the old name of a file that a rename moved.
    "rename": ([TARGET, "top.py"], [TARGET, "top.txt"], "pull_request", True),
    "deletion": ([TARGET, "top.py"], [TARGET], "pull_request", True),
    "lock file": ([TARGET], [TARGET, "requirements-fuzz.txt"], "pull_request", True),
    "tools": (
        [TARGET],
        [TARGET, "stacks/fuzz/requirements.txt"],
        "pull_request",
        True,
    ),
    "workflow": (
        [TARGET],
        [TARGET, ".github/workflows/fuzz.yml"],
        "pull_request",
        True,
    ),
    "no requirements file": (
        [TARGET],
        [TARGET, "x-requirements.txt"],
        "pull_request",
        False,
    ),
    "documents": (
        [TARGET],
        [TARGET, "README.md", "docs/index.md"],
        "pull_request",
        False,
    ),
    "another workflow": (
        [TARGET],
        [TARGET, ".github/workflows/lint.yml", "package.json"],
        "pull_request",
        False,
    ),
    # The release pull request of a fork, or of a project that releases otherwise.
    "release": (
        [TARGET],
        [
            TARGET,
            "CHANGELOG.md",
            "changelog.d/dark-mode.md",
            "version.txt",
            ".release-please-manifest.json",
        ],
        "pull_request",
        False,
    ),
    "schedule": ([TARGET], [TARGET], "schedule", True),
    "by hand": ([TARGET], [TARGET], "workflow_dispatch", True),
    # A python-package without its example has nothing to fuzz.
    "no target": ([], ["src/demo/core.py"], "pull_request", False),
    "no target every week": ([], ["src/demo/core.py"], "schedule", False),
}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("change", FUZZING_CHANGES)
def test_the_fuzzing_runs_in_the_pull_requests_that_change_what_it_reads(
    tmp_path: Path, change: str
) -> None:
    before, after, event, fuzzes = FUZZING_CHANGES[change]
    done = workflow_steps.run_step(
        tmp_path,
        "fuzz.yml",
        "fuzz",
        LOOK_FOR_FUZZED_CHANGES,
        env={"EVENT": event},
        workspace=a_change(tmp_path, before, after),
    )
    assert done.returncode == 0, done.stderr
    assert done.outputs == {"fuzz": str(fuzzes).lower()}
    # The summary of the check says in one line why it fuzzed nothing.
    reason = (
        "The repository has no target in fuzz/ to fuzz.\n"
        if change.startswith("no target")
        else "The pull request changes nothing that the fuzzing reads.\n"
    )
    assert done.summary == ("" if fuzzes else reason)
    assert (reason in done.stdout) != fuzzes


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_fuzzing_fails_without_the_commit_below_the_merge(tmp_path: Path) -> None:
    # A checkout without main below the merge commit can't tell what changed: the step
    # fails rather than skip the fuzzing.
    repository = a_change(tmp_path, [TARGET], [TARGET, "top.py"])
    (repository / ".git/shallow").write_text(
        subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repository,
            capture_output=True,
            check=True,
            encoding="utf-8",
        ).stdout,
        encoding="utf-8",
        newline="\n",
    )
    done = workflow_steps.run_step(
        tmp_path,
        "fuzz.yml",
        "fuzz",
        LOOK_FOR_FUZZED_CHANGES,
        env={"EVENT": "pull_request"},
        workspace=repository,
    )
    assert done.returncode != 0
    assert done.outputs == {}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_a_required_check_never_waits_for_a_path_filter(
    projects: dict[str, Path], project: str
) -> None:
    # A workflow that its path filter leaves out reports none of its checks, and a
    # required check that never reports blocks the pull request for good. So does one
    # that doesn't start for a new commit, or for a pull request into main.
    root = ROOT if project == "blueprint" else projects[project]
    settings = tomllib.loads(
        (root / ".github/repository.toml").read_text(encoding="utf-8")
    )
    required = set(settings["branch"]["required_checks"])
    providers = 0
    for name, text in workflows(root).items():
        if required & check_names(text):
            providers += 1
            events = triggers(text)
            assert {"pull_request", "pull_request_target"} & set(events), name
            for event in ("pull_request", "pull_request_target"):
                for line in events.get(event, []):
                    assert not line.startswith("    paths"), f"{name}: {line}"
                    assert line == "    branches: [main]" or (
                        not line.startswith("    branches")
                    ), f"{name}: {line}"
                types = (parse(text)["on"].get(event) or {}).get("types")
                assert set(types or ["synchronize"]) >= {"synchronize"}, name
    assert providers >= len(OTHER_CHECKS)


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_newest_python_checks_main_three_times_a_week(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    python = project in ("blueprint", "python-package", "github-action")
    assert ("newest-python.yml" in flows) == python
    for name, text in flows.items():
        if name != "newest-python.yml":
            assert "check (newest Python)" not in text, name
    if python:
        newest = flows["newest-python.yml"]
        # Not in pull requests: a new Python breaks them all alike, and none waits for
        # this check. A workflow of its own, so that it leaves the CI of main green.
        assert set(triggers(newest)) == {"schedule", "workflow_dispatch"}
        assert "\n    name: check (newest Python)\n" in newest
        # The newest release, not the older Python in the cache of the runner, which
        # setup-python takes without check-latest.
        assert 'python-version: "3.x"\n          check-latest: true\n' in newest
        assert "allow-prereleases" not in newest
        assert "run: bash scripts/check.sh\n" in newest
        # The summary of the run names the Python that it checked.
        run = step_named(newest, "Name the Python of the run")["run"]
        assert "$(python --version)" in run
        assert '>> "$GITHUB_STEP_SUMMARY"' in run
    job = workflow_steps.job("newest-python.yml", "newest-python")
    assert job["outputs"] == {"version": "${{ steps.python.outputs.python-version }}"}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_newest_node_checks_main_three_times_a_week(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    # The blueprint keeps the source of the workflow, whose check it skips, as it
    # skips that of the CI of Node.
    node = project in ("blueprint", *NODE)
    assert ("newest-node.yml" in flows) == node
    for name, text in flows.items():
        if name != "newest-node.yml":
            assert "check (newest Node)" not in text, name
    if not node:
        return
    newest = flows["newest-node.yml"]
    # Not in pull requests, as the newest Python: a new Node breaks them all alike. The
    # blueprint starts it only by hand (decision 0179).
    events = {"workflow_dispatch"} if project == "blueprint" else {"schedule"}
    assert set(triggers(newest)) == {"workflow_dispatch", *events}
    assert "\n    name: check (newest Node)\n" in newest
    # The newest release of Node, where the CI takes the Node of .nvmrc.
    assert "node-version: latest\n          check-latest: true\n" in newest
    assert "node-version-file" not in newest
    assert " npm ci --ignore-scripts || npm ci --ignore-scripts\n" in newest
    assert "run: bash scripts/check.sh\n" in newest
    assert "$(node --version)" in step_named(newest, "Name the Node of the run")["run"]
    # A new repository runs the check, which the blueprint itself skips.
    assert (GUARD in newest) == (project == "blueprint")
    job = workflow_steps.job("newest-node.yml", "newest-node")
    assert job["outputs"] == {"version": "${{ steps.node.outputs.node-version }}"}


@pytest.mark.parametrize(
    ("name", "job_id"), [("ci-node.yml", "check"), ("newest-node.yml", "newest-node")]
)
def test_electron_gets_its_screen_and_sandbox_before_the_checks(
    name: str, job_id: str
) -> None:
    # The step App starts an Electron app with its sandbox, also a second start of it
    # without Playwright, which AppArmor of Ubuntu 24.04 ends by a signal unless the
    # job lets the sandbox have its namespaces: with the newest Node as in the CI.
    job = workflow_steps.job(name, job_id)
    names = [step.get("name") for step in job["steps"]]
    given = workflow_steps.step_in(job, "Give Electron a screen and its sandbox")
    assert names.index("Give Electron a screen and its sandbox") < names.index(
        "Run the checks"
    )
    assert given["if"] == "hashFiles('scripts/e2e-app.mjs') != ''"
    assert (
        "sudo sysctl --write kernel.apparmor_restrict_unprivileged_userns=0\n"
        in given["run"]
    )
    assert "xvfb-run" in given["run"]


@pytest.mark.parametrize(
    ("name", "job_id"), [("ci-node.yml", "check"), ("newest-node.yml", "newest-node")]
)
def test_the_checks_of_node_have_time_for_the_end_to_end_test_of_an_app(
    name: str, job_id: str
) -> None:
    # The end-to-end test of an Electron app grows with each feature: green runs of
    # Promptline took up to 15 minutes, and a slow runner ran out of them (decision
    # 1383).
    job = workflow_steps.job(name, job_id)
    assert job["timeout-minutes"] == 30
    # The step of the checks has the time of the job, no shorter limit of its own.
    assert "timeout-minutes" not in workflow_steps.step_in(job, "Run the checks")


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("status", [0, 3])
def test_the_app_gets_a_file_of_its_own_for_the_key_of_its_screen(
    projects: dict[str, Path], tmp_path: Path, status: int
) -> None:
    # #1339: xvfb-run keeps the key of its screen in a folder of its own, which it
    # sometimes failed to remove after the app had passed, so that the step App of
    # Variants / update (electron-app) ended with exit code 5. With a file of its own,
    # xvfb-run makes and removes no folder, the step removes the file, and the step
    # ends as the app did.
    check = (projects["electron-app"] / "scripts/check.sh").read_text(encoding="utf-8")
    start = check.index('step "App"')
    script = (
        check[: check.index('step "Text files"')]
        + check[start : check.index('\nstep "', start)]
        + "\n"
    )
    repository = tmp_path / "repository"
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "calls"
    kept = tmp_path / "key"
    # Only xvfb-run ends with the status of the app.
    stub(stubs, "uname", calls, "echo Linux; exit 0")
    stub(stubs, "npm", calls, "exit 0")
    stub(
        stubs,
        "xvfb-run",
        calls,
        'for word in "$@"; do\n'
        '  [[ "$word" != --auth-file=* ]] || key="${word#--auth-file=}"\n'
        "done\n"
        '[[ -n "${key:-}" && -f "$key" ]] || exit 9\n'
        f"printf '%s\\n' \"$key\" > '{kept.as_posix()}'",
    )

    done = run_the_steps(
        repository,
        script,
        path=f"{stubs}{os.pathsep}{os.environ['PATH']}",
        variables={"STATUS": str(status), "DISPLAY": "", "WAYLAND_DISPLAY": ""},
    )

    assert done.returncode == status, done.stdout + done.stderr
    key = kept.read_text(encoding="utf-8").strip()
    xvfb = calls.read_text(encoding="utf-8").split("xvfb-run\n", 1)[1].splitlines()
    assert xvfb == [
        "--auto-servernum",
        f"--auth-file={key}",
        "node",
        "scripts/e2e-app.mjs",
    ]
    # The step removed the file, which mktemp made in the folder of temporary files.
    assert BASH
    listed = subprocess.run(
        [BASH, "-c", 'test -e "$1" && echo kept || echo removed', "test", key],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert listed.stdout == "removed\n"


def test_the_installed_app_gets_a_file_of_its_own_for_the_key_of_its_screen() -> None:
    # #1339, for the installed app of the release pull request and of the release.
    for name in ("installers.yml", "build-release.yml"):
        text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        calls = [line.strip() for line in text.splitlines() if "xvfb-run " in line]
        assert calls == [
            "command -v xvfb-run >/dev/null || sudo apt-get install --yes"
            " --no-install-recommends xvfb",
            'xvfb-run --auto-servernum --auth-file="$RUNNER_TEMP/screen-key"'
            " node scripts/e2e-app.mjs --installed",
        ], name


def results_for_the_issue(name: str, step: str) -> dict[str, str]:
    """What the step of the job report gets from the jobs before it, by variable. The
    tests of the step hand it these values themselves."""
    env = step_in(workflow_steps.job(name, "report"), step)["env"]
    return {key: value for key, value in env.items() if "needs." in value}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("result", "open_issue", "call"),
    [
        # A failure opens the issue, or brings the open one up to date.
        ("failure", "", "issue create --title The checks fail with the newest Python"),
        ("failure", "7", "issue edit 7 --body"),
        # So does a check that its time limit ended, such as one whose tests hang.
        (
            "cancelled",
            "",
            "issue create --title The checks fail with the newest Python",
        ),
        # The next run closes it once the checks pass again.
        ("success", "7", "issue close 7"),
        ("success", "", ""),
    ],
)
def test_a_failure_with_the_newest_python_keeps_an_issue_open(
    tmp_path: Path, result: str, open_issue: str, call: str
) -> None:
    # No pull request shows the check, so its warning needs a place of its own.
    report = workflow_steps.job("newest-python.yml", "report")
    assert report["if"] == (
        "!cancelled() && github.ref == 'refs/heads/main' && "
        "needs.newest-python.result != 'skipped'"
    )
    # Only the job without the code of the project may write issues.
    only_the_report_writes_issues("newest-python.yml")
    keep = "Keep the issue of the newest Python current"
    assert results_for_the_issue("newest-python.yml", keep) == {
        "RESULT": "${{ needs.newest-python.result }}",
        "VERSION": "${{ needs.newest-python.outputs.version }}",
    }
    calls = keep_the_issue_of_a_bot(
        tmp_path,
        "newest-python.yml",
        keep,
        open_issue,
        RESULT=result,
        VERSION="3.15.1",
    )

    if not call:
        assert calls == ""
        return
    assert calls.startswith(call), calls
    assert (f"The latest failure: {RUN_URL}" in calls) == (result != "success")
    # The issue names the Python that failed, and how.
    ends = {"failure": "fail", "cancelled": "run out of time"}
    if result in ends:
        named = f"check.sh {ends[result]} with Python 3.15.1, the newest release,"
        assert named in calls


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_issue_of_the_newest_python_without_a_version(tmp_path: Path) -> None:
    # Setting up Python failed, so the run knows no version.
    calls = keep_the_issue_of_a_bot(
        tmp_path,
        "newest-python.yml",
        "Keep the issue of the newest Python current",
        "",
        RESULT="failure",
        VERSION="",
    )

    assert "fail with the newest Python, which the runners get next." in calls


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("result", "version", "open_issue", "call"),
    [
        # A failure opens the issue, or brings the open one up to date.
        (
            "failure",
            "v26.1.0",
            "",
            "issue create --title The checks fail with the newest Node",
        ),
        ("failure", "", "7", "issue edit 7 --body"),
        # So does a check that its time limit ended, such as one whose tests hang.
        ("cancelled", "v26.1.0", "7", "issue edit 7 --body"),
        # The next run closes it once the checks pass again.
        ("success", "v26.1.0", "7", "issue close 7"),
        ("success", "v26.1.0", "", ""),
    ],
)
def test_a_failure_with_the_newest_node_keeps_an_issue_open(
    tmp_path: Path, result: str, version: str, open_issue: str, call: str
) -> None:
    # Only a check that ran changes the issue: a run of the blueprint, which skips the
    # check, or one that a newer run cancelled, neither opens nor closes it.
    report = workflow_steps.job("newest-node.yml", "report")
    assert report["if"] == (
        "!cancelled() && github.ref == 'refs/heads/main' && "
        "needs.newest-node.result != 'skipped'"
    )
    # Only the job without the code of the project may write issues.
    only_the_report_writes_issues("newest-node.yml")
    keep = "Keep the issue of the newest Node current"
    assert results_for_the_issue("newest-node.yml", keep) == {
        "RESULT": "${{ needs.newest-node.result }}",
        "VERSION": "${{ needs.newest-node.outputs.version }}",
    }
    calls = keep_the_issue_of_a_bot(
        tmp_path,
        "newest-node.yml",
        keep,
        open_issue,
        RESULT=result,
        VERSION=version,
    )

    if not call:
        assert calls == ""
        return
    assert calls.startswith(call), calls
    if result == "success":
        assert calls.endswith("The checks pass with the newest Node again."), calls
        return
    assert f"The latest failure: {RUN_URL}" in calls
    node = f"Node {version}, the newest release" if version else "the newest Node"
    ends = "run out of time" if result == "cancelled" else "fail"
    assert f"check.sh {ends} with {node}, which the users" in calls, calls
    assert "engines.node in package.json" in calls


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_newest_and_the_oldest_php_test_main_three_times_a_week(
    projects: dict[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    flows = workflows(root)
    # Only a Nextcloud app runs on PHP; the blueprint keeps the source of the workflow,
    # whose jobs it skips, as it skips the CI of PHP.
    php = project in ("blueprint", "nextcloud-app")
    assert ("newest-php.yml" in flows) == php
    for name, text in flows.items():
        if name != "newest-php.yml":
            assert "tests (newest PHP)" not in text, name
            assert "tests (oldest PHP)" not in text, name
    if not php:
        return
    newest = flows["newest-php.yml"]
    # Not in pull requests, as the newest Python and Node: a new PHP breaks them all
    # alike. The blueprint starts it only by hand (decision 0179).
    events = {"workflow_dispatch"} if project == "blueprint" else {"schedule"}
    assert set(triggers(newest)) == {"workflow_dispatch", *events}
    names = [job["name"] for job in parse(newest)["jobs"].values()]
    assert names == [
        "tests (newest PHP)",
        "tests (oldest PHP)",
        "report",
        "start the bot-health bot after a failure",
    ]
    # Only PHPUnit, without coverage: no php-cs-fixer, Psalm, mutants or package, and
    # no development build of PHP.
    assert "scripts/check.sh" not in newest
    for job_id in ("newest", "oldest"):
        job = job_in(newest, job_id)
        tests = step_in(job, "Run the tests")
        assert (
            "vendor/bin/phpunit --no-coverage --log-junit build/phpunit.xml"
            in (tests["run"])
        )
        assert "annotate phpunit build/phpunit.xml" in tests["run"]
        assert "continue-on-error" not in tests
        # The same extensions as the CI, and no coverage. A PHP that the job found,
        # never nightly, master or setup-php's latest of the day.
        for each in steps_using(job, "shivammathur/setup-php"):
            version = each["with"]["php-version"]
            assert re.fullmatch(r"\$\{\{ steps\.\w+\.outputs\.\w+ \}\}", version)
            assert each["with"]["extensions"] == ", ".join(NEXTCLOUD_PHP_EXTENSIONS)
            assert each["with"]["coverage"] == "none"
            assert each["with"]["tools"] == "composer:v2"
        assert step_in(job, "Explain the failure")["env"] == {"CHECK": job["name"]}
    # A new repository runs the jobs, which the blueprint itself skips.
    assert (GUARD in newest) == (project == "blueprint")
    jobs = workflow_steps.workflow("newest-php.yml")["jobs"]
    # The PHP of the run and how its tests ended, for the issue.
    assert jobs["newest"]["outputs"] == {
        "version": "${{ steps.version.outputs.php }}",
        "tests": "${{ steps.phpunit.outcome }}",
    }
    setup = step_in(jobs["newest"], "Set up the newest PHP")
    assert setup["with"]["php-version"] == "${{ steps.newest.outputs.php }}"
    outputs = {
        key: " ".join(value.split()) for key, value in jobs["oldest"]["outputs"].items()
    }
    assert outputs == {
        "version": "${{ steps.php.outputs.oldest }}",
        "phpunit": "${{ steps.resolve.outputs.phpunit }}",
        "tests": "${{ steps.php.outcome == 'success' && steps.php.outputs.oldest =="
        " steps.php.outputs.tools && 'same' || steps.resolve.outputs.found =="
        " 'none' && 'nothing' || steps.phpunit.outcome }}",
    }
    # The leg reads the PHPs as the CI does.
    ci = (ROOT / ".github/workflows/ci-php.yml").read_text(encoding="utf-8")
    reading = "Find the PHP of the tools and the oldest PHP of the app"
    assert step_in(jobs["oldest"], reading)["run"] == script_of(ci, reading)
    run = script_of(newest, "Name the PHP of the run")
    assert "PHP_VERSION" in run
    assert '>> "$GITHUB_STEP_SUMMARY"' in run


@pytest.mark.parametrize("job_id", ["newest", "oldest"])
def test_a_set_up_of_the_php_tests_tries_twice(job_id: str) -> None:
    # setup-php and Composer download from GitHub and Packagist: a second try half a
    # minute later, as for the uploads (decision 1096), and an error that tells a
    # failure before the tests from one of them, for the bot-health bot (1119).
    job = workflow_steps.job("newest-php.yml", job_id)
    names = [str(each.get("name")) for each in job["steps"]]
    php = "newest PHP" if job_id == "newest" else "oldest PHP of the app"
    pairs = [(f"Set up the {php}", "setup", "Give setup-php half a minute")]
    if job_id == "newest":
        pairs.append(
            ("Install the locked tools", "install", "Give Composer half a minute")
        )
    for name, step_id, pause in pairs:
        first = step_in(job, name)
        again = step_in(job, f"{name} once more")
        assert first["id"] == step_id
        assert first["continue-on-error"] is True
        condition = f"steps.{step_id}.outcome == 'failure'"
        assert step_in(job, pause) == {
            "name": pause,
            "if": condition,
            "run": "sleep 30",
        }
        assert again["if"] == condition
        assert again["id"] == f"{step_id}_again"
        assert "continue-on-error" not in again
        keys = ("uses", "with", "run")
        assert {key: first[key] for key in keys if key in first} == {
            key: again[key] for key in keys if key in again
        }
        assert names.index(name) < names.index(pause) < names.index(f"{name} once more")
    # Only a download that failed at both tries is no fault of the app: a list of
    # setup-php that moved, a PHP that the app doesn't name, a lock that doesn't install
    # or no release for the oldest PHP fail every time and stay plain failures.
    said = step_in(job, "Say that nothing in the code is wrong")
    downloads = (
        "steps.install_again.outcome == 'failure'"
        if job_id == "newest"
        else "steps.resolve.outputs.download == 'failed'"
    )
    assert said["if"] == (
        f"failure() && (steps.setup_again.outcome == 'failure' || {downloads})"
    )
    assert BROKE_BEFORE in said["run"]
    assert names.index("Run the tests") < names.index(said["name"])


@pytest.mark.parametrize("job_id", ["newest", "oldest"])
def test_php_tests_that_hang_fail_before_the_time_of_their_job_is_up(
    job_id: str,
) -> None:
    # GitHub cancels a step at the time limit of its job, and the report leaves the
    # issue alone for tests that were cancelled, so nobody heard of the PHP with which
    # they hang. At a limit of its own, a step fails, and the issue names the PHP, as
    # those of the newest Python and Node do for a check that ran out of time.
    job = workflow_steps.job("newest-php.yml", job_id)
    limit = step_in(job, "Run the tests")["timeout-minutes"]
    # The rest is for the set-up before them.
    assert 10 <= limit <= job["timeout-minutes"] - 3


def setup_php_lists(tmp_path: Path, *latest: str) -> Path:
    """The workspace of a runner whose folder of actions holds setup-php with a list of
    versions for each latest; returns RUNNER_WORKSPACE."""
    for number, version in enumerate(latest):
        folder = (
            tmp_path / f"work/_actions/shivammathur/setup-php/{number}a/src/configs"
        )
        folder.mkdir(parents=True)
        listed = {"highest": version, "latest": version, "nightly": "8.6"}
        (folder / "php-versions.json").write_text(json.dumps(listed), encoding="utf-8")
    return tmp_path / "work/demo"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("latest", "php", "error"),
    [
        # The list of the pinned release, not that of setup-php's default branch.
        (("8.5",), "8.5", ""),
        ((), "", "found 0 lists of the versions of PHP of setup-php"),
        (("8.5", "8.6"), "", "found 2 lists of the versions of PHP of setup-php"),
        (("8.x",), "", 'names no PHP as latest: "8.x"'),
    ],
)
def test_the_newest_php_is_the_latest_of_the_pinned_setup_php(
    tmp_path: Path, latest: tuple[str, ...], php: str, error: str
) -> None:
    job = workflow_steps.job("newest-php.yml", "newest")
    # The list is that of the action that the job sets up PHP with.
    action = step_in(job, "Set up the newest PHP")["uses"].split("@")[0]
    script = step_in(job, "Find the newest PHP that the pinned setup-php knows")["run"]
    assert f"/_actions/{action}/*/src/configs/php-versions.json" in script
    workspace = setup_php_lists(tmp_path, *latest)

    done = workflow_steps.run_step(
        tmp_path,
        "newest-php.yml",
        "newest",
        "Find the newest PHP that the pinned setup-php knows",
        env={"RUNNER_WORKSPACE": workspace.as_posix()},
        stubs={"python3": PYTHON3},
    )

    if php:
        assert done.returncode == 0, done.stderr
        assert done.outputs == {"php": php}
    else:
        assert done.returncode == 1
        assert error in done.stdout
        assert done.outputs == {}


# A stand-in of Composer that answers each update with the next code of UPDATES, and
# with the words of its solver for 2.
OLDEST_COMPOSER = recording(
    "composer",
    """if [[ "$1" == update ]]; then
  count=$(($(cat "$RUNNER_TEMP/updates" 2>/dev/null || echo 0) + 1))
  echo "$count" > "$RUNNER_TEMP/updates"
  read -ra codes <<< "$UPDATES"
  code="${codes[count - 1]:-0}"
  if ((code == 2)); then
    echo "Your requirements could not be resolved to an installable set of packages."
    echo "  Problem 1"
    echo "    - Root composer.json requires phpunit/phpunit ^10.5 || ^11.5 -> found."
    echo "    - phpunit/phpunit 13.0.0 requires php >=8.4 -> your php version (8.2.29)."
    echo "  Problem 2"
    echo "    - Root composer.json requires nextcloud/ocp ^35.0 -> found."
  fi
  exit "$code"
fi""",
)


OLDEST_MANIFEST = json.dumps(
    {
        "require": {"php": "^8.2"},
        "require-dev": {
            "nextcloud/coding-standard": "^1.2",
            "nextcloud/ocp": "^33.0",
            "phpunit/phpunit": "^12.0",
            "psalm/plugin-phpunit": "^0.19",
            "symfony/console": "^7.4",
            "vimeo/psalm": "^7.0",
        },
    }
)


OLDEST_PHPUNIT = (
    "#!/usr/bin/env bash\n"
    'echo "PHPUnit 11.5.58 by Sebastian Bergmann and contributors."\n'
)


def phpunit_in(tmp_path: Path, text: str) -> Path:
    """A workspace whose vendor/bin/phpunit runs text, executable on Linux too, as
    Composer installs it; returns the workspace."""
    workspace = tmp_path / "workspace"
    phpunit = workspace / "vendor/bin/phpunit"
    phpunit.parent.mkdir(parents=True)
    phpunit.write_text(text, encoding="utf-8", newline="\n")
    phpunit.chmod(0o755)
    return workspace


def resolve_for_the_oldest_php(
    tmp_path: Path, updates: str
) -> workflow_steps.StepResult:
    return workflow_steps.run_step(
        tmp_path,
        "newest-php.yml",
        "oldest",
        "Resolve the newest PHPUnit for the oldest PHP",
        env={"UPDATES": updates},
        stubs={
            "python3": PYTHON3,
            "php": 'echo -n "8.2.29"\n',
            "composer": OLDEST_COMPOSER,
            "sleep": recording("sleep"),
        },
        files={"composer.json": OLDEST_MANIFEST},
        workspace=phpunit_in(tmp_path, OLDEST_PHPUNIT),
    )


OLDEST_RESOLVE = [
    "composer remove --dev --no-update --no-interaction nextcloud/coding-standard"
    " psalm/plugin-phpunit vimeo/psalm",
    "composer config platform.php 8.2.29",
    "composer require --dev --no-update --no-interaction"
    " phpunit/phpunit:^10.5 || ^11.5 || ^12.0",
]


OLDEST_UPDATE = "composer update --no-interaction --prefer-dist --no-progress"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("updates", ["0", "1 0"])
def test_the_oldest_php_gets_the_newest_phpunit_that_runs_there(
    tmp_path: Path, updates: str
) -> None:
    done = resolve_for_the_oldest_php(tmp_path, updates)

    assert done.returncode == 0, done.stdout + done.stderr
    # Only in the checkout: the tools that the tests don't run go, and PHPUnit may be
    # a release for the oldest PHP, beside the app's own constraint for a newer one.
    expected = [*OLDEST_RESOLVE, OLDEST_UPDATE]
    if updates == "1 0":
        # A failed download gets a second try after half a minute.
        expected += ["sleep 30", OLDEST_UPDATE]
    assert done.stubbed == expected
    assert done.outputs == {"phpunit": "11.5.58"}
    # The summary names the PHP and the PHPUnit, and why a test may fail for it.
    assert done.summary == (
        "The tests run with PHP 8.2.29, the oldest PHP of appinfo/info.xml, and PHPUnit"
        " 11.5.58, which Composer resolved for it in place of the PHPUnit of"
        " composer.lock: a test that needs an API of a newer PHPUnit fails for that"
        " reason.\n"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_oldest_php_without_a_release_names_the_package(tmp_path: Path) -> None:
    done = resolve_for_the_oldest_php(tmp_path, "2")

    # No second try: Composer found no release, which another try wouldn't change.
    assert done.returncode == 1
    assert done.stubbed == [*OLDEST_RESOLVE, OLDEST_UPDATE]
    assert done.outputs == {"found": "none"}
    assert (
        "::error title=No release for PHP 8.2.29::Composer found no release of"
        " nextcloud/ocp phpunit/phpunit that runs on PHP 8.2.29, the oldest PHP of"
        " appinfo/info.xml." in done.stdout
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_oldest_php_fails_after_two_failed_downloads(tmp_path: Path) -> None:
    done = resolve_for_the_oldest_php(tmp_path, "1 1")

    # A failure before the tests: the step that follows says that nothing in the code
    # is wrong, and the issue stays as it is.
    assert done.returncode == 1
    assert done.stubbed == [*OLDEST_RESOLVE, OLDEST_UPDATE, "sleep 30", OLDEST_UPDATE]
    assert done.outputs == {"download": "failed"}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("platform", "runs"),
    [
        # A new app: its tools on PHP 8.3, its code from 8.2 on, which the leg tests.
        ("8.3.16", True),
        # An app whose tools still run on its oldest PHP, which the CI tests.
        ("8.2.27", False),
    ],
)
def test_the_oldest_leg_runs_only_when_the_oldest_php_is_older_than_the_tools(
    tmp_path: Path, platform: str, runs: bool
) -> None:
    files = {
        "composer.json": json.dumps({"config": {"platform": {"php": platform}}}),
        "appinfo/info.xml": '<info><dependencies><php min-version="8.2"/>'
        '<nextcloud min-version="33" max-version="35"/></dependencies></info>\n',
    }
    done = workflow_steps.run_step(
        tmp_path / "read",
        "newest-php.yml",
        "oldest",
        "Find the PHP of the tools and the oldest PHP of the app",
        stubs={"python3": PYTHON3},
        files=files,
    )

    assert done.returncode == 0, done.stderr
    assert (done.outputs["oldest"] != done.outputs["tools"]) == runs
    # Every step of the leg skips for equal PHPs; the second tries follow the first.
    job = workflow_steps.job("newest-php.yml", "oldest")
    skipping = "steps.php.outputs.oldest != steps.php.outputs.tools"
    for name in (
        "Set up the oldest PHP of the app",
        "Find the cache of Composer",
        "Restore the packages of Composer from the cache",
        "Resolve the newest PHPUnit for the oldest PHP",
        "Run the tests",
    ):
        assert step_in(job, name)["if"] == skipping, name
    said = step_in(job, "Say that the CI tests the oldest PHP")
    assert said["if"] == "steps.php.outputs.oldest == steps.php.outputs.tools"
    summary = workflow_steps.run_step(
        tmp_path / "say",
        "newest-php.yml",
        "oldest",
        "Say that the CI tests the oldest PHP",
        env={"OLDEST": "8.2"},
    ).summary
    assert summary == (
        "The oldest PHP of the app, PHP 8.2, is the PHP of its tools, with which the CI"
        " runs the tests, so this job has nothing to do.\n"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize("job_id", ["newest", "oldest"])
def test_a_failed_test_on_another_php_is_an_annotation(
    tmp_path: Path, job_id: str
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "newest-php.yml",
        job_id,
        "Run the tests",
        stubs={"python3": recording("python3")},
        files={".github/blueprint.py": ""},
        workspace=phpunit_in(tmp_path, "#!/usr/bin/env bash\nexit 2\n"),
    )

    assert done.returncode == 1
    assert done.stubbed == [
        "python3 .github/blueprint.py annotate phpunit build/phpunit.xml"
    ]


NEWEST_PHP_ISSUE = (
    "issue create --title The tests fail with the newest or the oldest PHP"
)


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("newest", "oldest", "open_issue", "call", "said"),
    [
        # A failure of the tests opens the issue, or brings the open one up to date,
        # with each PHP that failed.
        ("failure", "success", "", NEWEST_PHP_ISSUE, ["PHP 8.6.0, the newest"]),
        ("success", "failure", "7", "issue edit 7 --body", ["PHP 8.2, the oldest"]),
        (
            "failure",
            "nothing",
            "",
            NEWEST_PHP_ISSUE,
            ["PHP 8.6.0, the newest", "no release of a package of require-dev"],
        ),
        # The next run closes it once both pass, or the oldest has nothing to do.
        ("success", "success", "7", "issue close 7", []),
        ("success", "same", "7", "issue close 7", []),
        ("success", "same", "", "", []),
    ],
)
def test_a_failure_with_the_newest_or_the_oldest_php_keeps_an_issue_open(
    tmp_path: Path,
    newest: str,
    oldest: str,
    open_issue: str,
    call: str,
    said: list[str],
) -> None:
    report = workflow_steps.job("newest-php.yml", "report")
    # Only tests that ran change the issue: a job that broke before its tests, or a
    # run of the blueprint, which skips them, neither opens nor closes it.
    assert report["needs"] == ["newest", "oldest"]
    assert report["if"] == (
        "!cancelled() && github.ref == 'refs/heads/main' && "
        "(needs.newest.outputs.tests == 'failure' || "
        'contains(fromJSON(\'["failure", "nothing"]\'), needs.oldest.outputs.tests)'
        " || (needs.newest.outputs.tests == 'success' && "
        'contains(fromJSON(\'["success", "same"]\'), needs.oldest.outputs.tests)))'
    )
    only_the_report_writes_issues("newest-php.yml")
    keep = "Keep the issue of the newest and the oldest PHP current"
    assert results_for_the_issue("newest-php.yml", keep) == {
        "NEWEST": "${{ needs.newest.outputs.tests }}",
        "NEWEST_PHP": "${{ needs.newest.outputs.version }}",
        "OLDEST": "${{ needs.oldest.outputs.tests }}",
        "OLDEST_PHP": "${{ needs.oldest.outputs.version }}",
        "PHPUNIT": "${{ needs.oldest.outputs.phpunit }}",
    }
    calls = keep_the_issue_of_a_bot(
        tmp_path,
        "newest-php.yml",
        keep,
        open_issue,
        NEWEST=newest,
        NEWEST_PHP="8.6.0",
        OLDEST=oldest,
        OLDEST_PHP="8.2",
        PHPUNIT="11.5.58",
    )

    if not call:
        assert calls == ""
        return
    assert calls.startswith(call), calls
    if not said:
        assert calls.endswith(
            "The tests pass with the newest and the oldest PHP again."
        )
        return
    assert f"The latest failure: {RUN_URL}" in calls
    for text in said:
        assert text in calls, calls
    # Nextcloud may not accept the newest PHP yet; the oldest ran with another PHPUnit.
    assert ("may not accept PHP 8.6.0 yet" in calls) == (newest == "failure")
    assert ("They ran with PHPUnit 11.5.58" in calls) == (oldest == "failure")
