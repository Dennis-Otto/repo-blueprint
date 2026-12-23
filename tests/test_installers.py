"""Tests of the systems whose installers the release of an Electron app needs: those of
the repository variable INSTALLERS_REQUIRED, or all three without it, in the required
check installers of installers.yml and in the job assets of build-release.yml. A leg
of another system may fail or find no runner, and only warns (decision 1364). The
steps run in bash, as GitHub runs them, with the fake gh of tests/fake_gh.py; the
conditions of the jobs, which GitHub evaluates, are read from the workflows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
from shell import BASH
from workflow_steps import (
    Answer,
    StepResult,
    exact,
    job,
    recording,
    run_step,
    step,
    workflow,
)

pytestmark = pytest.mark.skipif(
    BASH is None, reason="the steps run in bash, Git Bash on Windows"
)

SUMMARY = "Require the installers of the systems that the release needs"
ATTEMPT = "2"
JOBS = rf"api repos/o/r/actions/runs/5/attempts/{ATTEMPT}/jobs --paginate --jq .+"
SUMS_UP = "this job only sums up the jobs that it needs"
NOT_ACQUIRED = (
    "The job was not acquired by Runner of type hosted even after multiple attempts"
)
# Whether GitHub lets a leg fail: the same condition in both workflows.
OPTIONAL = (
    "${{ !contains(vars.INSTALLERS_REQUIRED || 'windows macos linux', matrix.system) }}"
)


def leg(
    system: str, conclusion: str = "success", steps: int = 14, failed: str = ""
) -> str:
    """A leg as the filter of the step prints it: its name, the id of its job, its
    conclusion, the number of its steps and the first that failed."""
    number = {"windows": 11, "macos": 12, "linux": 13}[system]
    return f"installers ({system})\t{number}\t{conclusion}\t{steps}\t{failed}\n"


def require(
    tmp_path: Path,
    required: str,
    legs: Sequence[str],
    *answers: Answer,
    result: str = "success",
) -> StepResult:
    """Runs the required check with INSTALLERS_REQUIRED and the legs of the attempt,
    with the answers of gh before the list of its jobs."""
    return run_step(
        tmp_path,
        "installers.yml",
        "installers",
        SUMMARY,
        answers=[*answers, Answer(JOBS, "".join(legs))],
        env={"REQUIRED": required, "RESULT": result, "GITHUB_RUN_ATTEMPT": ATTEMPT},
        stubs={"sleep": recording("sleep")},
    )


def test_a_leg_that_may_fail_neither_fails_the_run_nor_cancels_the_others() -> None:
    legs = job("installers.yml", "build")
    release = job("build-release.yml", "installers")
    assert legs["continue-on-error"] == release["continue-on-error"] == OPTIONAL
    # The check of the release pull request waits for every leg; the release cancels
    # the others once a leg that it needs failed, and only then.
    assert legs["strategy"]["fail-fast"] is False
    assert release["strategy"]["fail-fast"] is True
    # The check reads the legs from the jobs of its run, and why one ran no step from
    # its annotations.
    summary = job("installers.yml", "installers")
    assert summary["permissions"] == {
        "actions": "read",
        "checks": "read",
        "contents": "read",
    }
    assert summary["needs"] == "build"
    # Also after a leg failed, but not in a run that a newer push cancelled.
    assert summary["if"].startswith("!cancelled() &&")


def test_the_release_publishes_without_the_installers_that_it_may_go_without() -> None:
    # The job assets runs whatever became of the installers, as a leg that no runner
    # took ends as abandoned, and its step decides by what is there.
    assets = job("build-release.yml", "assets")
    assert assets["needs"] == ["project-assets", "installers"]
    assert assets["if"] == (
        '${{ !cancelled() && contains(fromJSON(\'["success", "skipped"]\'), '
        "needs.project-assets.result) }}"
    )
    # The build says whether its job assets passed, which the release takes when such
    # a leg failed the build as a whole.
    build = workflow("build-release.yml")
    outputs = build["on"]["workflow_call"]["outputs"]
    assert outputs["attached"]["value"] == "${{ jobs.assets.outputs.attached }}"
    # The job says so in its last step, which runs only when every step before passed.
    assert assets["outputs"]["attached"] == "${{ steps.attached.outputs.attached }}"
    said = step("build-release.yml", "assets", "Say that every asset is attached")
    assert said["id"] == "attached"
    assert "if" not in said
    assert assets["steps"][-3] == said
    publish = job("release.yml", "publish")
    assert publish["needs"] == ["release-please", "assets"]
    assert publish["if"] == (
        "${{ !cancelled() && (needs.assets.result == 'success'"
        " || needs.assets.outputs.attached == 'true') }}"
    )


@pytest.mark.parametrize(
    ("required", "read"),
    [
        ("", "windows macos linux"),
        ("windows macos linux", "windows macos linux"),
        # In any case, apart by spaces or commas, as contains() of the legs reads it.
        ("Linux,MacOS windows", "linux macos windows"),
    ],
)
def test_the_check_passes_with_the_installers_of_every_system(
    tmp_path: Path, required: str, read: str
) -> None:
    done = require(tmp_path, required, [leg("windows"), leg("macos"), leg("linux")])

    assert done.returncode == 0, done.stdout + done.stderr
    assert f"The installers that the release needs: {read}\n" in done.stdout
    assert done.summary == (
        "### The installers\n\n"
        "- ✔ windows (required): built, and the installed app started\n"
        "- ✔ macos (required): built, and the installed app started\n"
        "- ✔ linux (required): built, and the installed app started\n"
    )
    assert "::warning" not in done.stdout
    assert done.commands == [
        f"api repos/o/r/actions/runs/5/attempts/{ATTEMPT}/jobs --paginate --jq"
        ' .jobs[] | select(.name | startswith("installers (")) | [.name, .id,'
        " (.conclusion // .status), (.steps | length), ([.steps[] |"
        ' select(.conclusion == "failure") | .name] | first // "")] | @tsv'
    ]


def test_a_system_that_found_no_runner_only_warns_where_the_release_may_go_without(
    tmp_path: Path,
) -> None:
    # As the legs of macOS in Dennis-Otto/promptline in December 2026, which GitHub
    # cancelled after 20 minutes without a runner.
    done = require(
        tmp_path,
        "windows",
        [leg("windows"), leg("macos", "cancelled", 0), leg("linux")],
        Answer(r"api repos/o/r/check-runs/12/annotations --jq .+", f"{NOT_ACQUIRED}\n"),
    )

    assert done.returncode == 0, done.stdout + done.stderr
    why = f"ended with cancelled before its first step: {NOT_ACQUIRED}"
    assert (
        "::warning title=Installers::The installers of macos, which"
        f" INSTALLERS_REQUIRED leaves out, {why}; the release goes on without them.\n"
    ) in done.stdout
    assert done.summary == (
        "### The installers\n\n"
        "- ✔ windows (required): built, and the installed app started\n"
        f"- ⚠ macos (optional): {why}\n"
        "- ✔ linux (optional): built, and the installed app started\n"
    )


@pytest.mark.parametrize(
    "annotations",
    [
        Answer(r"api repos/o/r/check-runs/12/annotations --jq .+", ""),
        # GitHub fails the look, and gh prints the body of the error as well.
        Answer(
            r"api repos/o/r/check-runs/12/annotations --jq .+",
            err="gh: Server Error (HTTP 502)\n",
            code=1,
        ),
    ],
    ids=["none", "an error of GitHub"],
)
def test_a_system_that_the_release_needs_fails_the_check_with_its_reason(
    tmp_path: Path, annotations: Answer
) -> None:
    done = require(
        tmp_path,
        "",
        [leg("windows"), leg("macos", "cancelled", 0), leg("linux")],
        annotations,
        result="abandoned",
    )

    assert done.returncode == 1
    assert (
        "::error title=Installers::The installers of macos, which the release needs,"
        f" ended with cancelled before its first step; {SUMS_UP}, and the job"
        " installers (macos) says more.\n"
    ) in done.stdout
    assert "- ✘ macos (required): ended with cancelled before its first step\n" in (
        done.summary
    )


@pytest.mark.parametrize(
    ("legs", "why"),
    [
        (
            [leg("windows", "failure", 14, "Build the installers"), leg("linux")],
            "failed in the step Build the installers",
        ),
        ([leg("macos"), leg("linux")], "has no job in this run"),
    ],
    ids=["a step failed", "no job"],
)
def test_a_leg_that_the_release_needs_names_the_step_that_failed(
    tmp_path: Path, legs: list[str], why: str
) -> None:
    done = require(tmp_path, "windows", legs, result="failure")

    assert done.returncode == 1
    assert (
        "::error title=Installers::The installers of windows, which the release"
        f" needs, {why}; {SUMS_UP}, and the job installers (windows) says more.\n"
    ) in done.stdout
    assert f"- ✘ windows (required): {why}\n" in done.summary
    # The reason is the step or the job: no annotation is asked for.
    assert not done.called("api repos/o/r/check-runs/")


def test_a_leg_that_was_cancelled_in_a_step_says_what_github_said(
    tmp_path: Path,
) -> None:
    done = require(
        tmp_path,
        "windows linux",
        [leg("windows"), leg("macos", "cancelled", 6), leg("linux")],
        Answer(
            r"api repos/o/r/check-runs/12/annotations --jq .+",
            "The job has exceeded the maximum execution time of 30m0s\n",
        ),
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        "- ⚠ macos (optional): ended with cancelled: The job has exceeded the"
        " maximum execution time of 30m0s\n"
    ) in done.summary


@pytest.mark.parametrize(
    ("required", "error"),
    [
        (
            "windows mac",
            "INSTALLERS_REQUIRED names mac, which is no system of the installers:"
            " windows, macos or linux.",
        ),
        (
            " , ",
            "INSTALLERS_REQUIRED names no system; leave it out for all three, or name"
            " some of windows, macos and linux.",
        ),
    ],
    ids=["another name", "no name"],
)
def test_a_variable_that_names_no_system_fails_the_check_before_any_call(
    tmp_path: Path, required: str, error: str
) -> None:
    done = require(tmp_path, required, [leg("windows")])

    assert done.returncode == 1
    assert f"::error title=Installers::{error}\n" in done.stdout
    assert done.commands == []


@pytest.mark.parametrize(
    ("result", "code", "said"),
    [
        (
            "success",
            0,
            "::warning title=Installers::GitHub didn't list the jobs of the run, so"
            " this job can't say which system failed; every system that the release"
            " needs passed.",
        ),
        (
            "abandoned",
            1,
            "::error title=Installers::GitHub didn't list the jobs of the run, and the"
            f" installers of a system ended with abandoned; {SUMS_UP}, and the errors"
            " of the job that failed say why.",
        ),
    ],
    ids=["passed", "abandoned"],
)
def test_without_the_jobs_of_the_run_the_check_takes_the_sum_of_the_legs(
    tmp_path: Path, result: str, code: int, said: str
) -> None:
    done = require(
        tmp_path,
        "windows",
        [],
        Answer(JOBS, err="HTTP 502: Bad Gateway\n", code=1),
        result=result,
    )

    assert done.returncode == code
    assert f"{said}\n" in done.stdout
    # Three tries, 10 and 20 seconds apart.
    assert len(done.called("api repos/o/r/actions/runs/5/attempts/2/jobs")) == 3
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 0"]


# The job assets of the build of a release, which downloads what each leg kept into
# the folder of the assets, all of it, so that the latest*.yml of each system tells
# which systems built their installers: a leg that failed or found no runner keeps
# nothing.

CHECK = "Check the installers of each system"
FILES = {
    "windows": ("app-1.2.0-win-x64.exe", "latest.yml"),
    "macos": ("app-1.2.0-mac-arm64.dmg", "app-1.2.0-mac-arm64.zip", "latest-mac.yml"),
    "linux": ("app-1.2.0-linux-x86_64.AppImage", "latest-linux.yml"),
}


def check(tmp_path: Path, required: str, built: Sequence[str]) -> StepResult:
    """Runs the step with INSTALLERS_REQUIRED and the installers of the systems that
    built them in the folder of the assets."""
    files: Mapping[str, str] = {
        f"$RUNNER_TEMP/assets/{name}": name
        for system in built
        for name in FILES[system]
    }
    return run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        CHECK,
        env={
            "REQUIRED": required,
            "ASSETS": f"{(tmp_path / 'runner').as_posix()}/assets",
        },
        files={"$RUNNER_TEMP/assets/app.spdx.json": "{}", **files},
    )


def test_the_installers_come_into_the_folder_of_the_assets_as_before() -> None:
    download = step("build-release.yml", "assets", "Take the installers")
    assert download["with"] == {
        "pattern": "installers-*",
        "merge-multiple": True,
        "path": "${{ runner.temp }}/assets",
    }
    # Right after them, before anything is attested.
    names = [found.get("name") for found in job("build-release.yml", "assets")["steps"]]
    assert names.index(CHECK) == names.index("Take the installers") + 1


def test_the_release_takes_the_installers_of_every_system(tmp_path: Path) -> None:
    done = check(tmp_path, "", ["windows", "macos", "linux"])

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.exported == {"MISSING_INSTALLERS": ""}
    assert done.summary == (
        "### The installers\n\n"
        "- ✔ windows: its installers and latest.yml\n"
        "- ✔ macos: its installers and latest-mac.yml\n"
        "- ✔ linux: its installers and latest-linux.yml\n"
    )
    assert "::warning" not in done.stdout


def test_the_release_goes_without_the_installers_that_it_may_go_without(
    tmp_path: Path,
) -> None:
    done = check(tmp_path, "windows", ["windows"])

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.exported == {"MISSING_INSTALLERS": "macos linux"}
    assert (
        "::warning::The release goes without the installers of macos, which its job"
        " installers of the release (macos) didn't build and INSTALLERS_REQUIRED"
        " leaves out; its log says why.\n"
    ) in done.stdout
    assert done.summary == (
        "### The installers\n\n"
        "- ✔ windows: its installers and latest.yml\n"
        "- ⚠ macos: missing, and the release goes without them\n"
        "- ⚠ linux: missing, and the release goes without them\n"
    )


@pytest.mark.parametrize("required", ["", "WINDOWS,macos"])
def test_the_release_stops_without_the_installers_that_it_needs(
    tmp_path: Path, required: str
) -> None:
    done = check(tmp_path, required, ["macos", "linux"])

    assert done.returncode == 1
    assert (
        "::error::The release needs the installers of windows, which its job"
        " installers of the release (windows) didn't build; its log says why.\n"
    ) in done.stdout
    assert "- ✘ windows: missing, and the release needs them\n" in done.summary
    assert done.exported == {}


@pytest.mark.parametrize(
    ("required", "error"),
    [
        (
            "windows osx",
            "INSTALLERS_REQUIRED names osx, which is no system of the installers:"
            " windows, macos or linux.",
        ),
        (
            ",",
            "INSTALLERS_REQUIRED names no system; leave it out for all three, or name"
            " some of windows, macos and linux.",
        ),
    ],
    ids=["another name", "no name"],
)
def test_the_release_stops_at_a_variable_that_names_no_system(
    tmp_path: Path, required: str, error: str
) -> None:
    done = check(tmp_path, required, ["windows", "macos", "linux"])

    assert done.returncode == 1
    assert f"::error::{error}\n" in done.stdout
    assert done.summary == ""


MISSING = (
    "This release has no installers for {}; an app installed there stays on its version "
    "until a release brings them again.\n"
)


@pytest.mark.parametrize("missing", ["", "macos"])
def test_the_notes_of_a_second_build_name_the_systems_that_it_lacks_alone(
    tmp_path: Path, missing: str
) -> None:
    # The first build of the draft lacked macOS and Linux, and wrote so into its notes,
    # which the second build reads back.
    done = run_step(
        tmp_path,
        "build-release.yml",
        "assets",
        "Write the notes, the section of the changelog with every pull request",
        answers=[
            exact(
                "release view v1.2.0 --repo o/r --json body --jq .body",
                f"The section of 1.2.0\n\n{MISSING.format('macOS and Linux')}",
            ),
            Answer(r"release edit v1\.2\.0 --repo o/r --notes-file \S+/notes\.md"),
        ],
        env={"TAG": "v1.2.0", "VERSION": "1.2.0", "MISSING_INSTALLERS": missing},
        # Notes that are complete stay as they are, as release_notes() leaves them.
        stubs={"python3": recording("python3", 'cat "${!#}"')},
    )

    assert done.returncode == 0, done.stderr
    [notes] = done.read_by("release edit", "--notes-file")
    assert notes.count("This release has no installers for ") == bool(missing)
    assert (MISSING.format("macOS") in notes) is bool(missing)
    assert notes.startswith("The section of 1.2.0\n")


@pytest.mark.parametrize(
    ("missing", "systems"),
    [("macos", "macOS"), ("macos linux", "macOS and Linux"), ("windows", "Windows")],
)
def test_the_notes_name_the_systems_whose_installers_the_release_goes_without(
    tmp_path: Path, missing: str, systems: str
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
        env={"TAG": "v1.2.0", "VERSION": "1.2.0", "MISSING_INSTALLERS": missing},
        stubs={"python3": recording("python3", 'echo "The section of 1.2.0"')},
    )

    assert done.returncode == 0, done.stderr
    assert done.read_by("release edit", "--notes-file") == [
        f"The section of 1.2.0\n\n{MISSING.format(systems)}"
    ]
