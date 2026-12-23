"""Tests of the template: reruns."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
import workflow_steps
from shell import BASH
from workflow_steps import (
    Answer,
    condition_of,
    exact,
)

from test_template.rendering import (
    CANCELLED,
    EXITED,
    FIRST_ATTEMPT,
    OPEN_ISSUES,
    RACED,
    ROOT,
    STOPPED_BY_THE_CHECK,
    TIMED_OUT,
    WITH_JQ,
    after_the_checks_job,
    annotations_of_a_job,
    gh_answers,
    job_of_a_run,
    names_of,
    pulls_of,
    run_a_bot_after_the_checks,
    run_after_the_checks,
    script_of,
    steps_using,
    variants_of_a_run,
)


@WITH_JQ
def test_codeql_files_the_results_of_each_language_under_its_category(
    tmp_path: Path,
) -> None:
    workflow = (ROOT / ".github/workflows/codeql.yml").read_text(encoding="utf-8")
    (tmp_path / "step.sh").write_text(
        script_of(workflow, "File the results of each language under its own category"),
        encoding="utf-8",
        newline="\n",
    )
    results = tmp_path / "codeql"
    results.mkdir()
    for language in ("python", "actions", "javascript", "java", "cpp"):
        (results / f"{language}.sarif").write_text(
            json.dumps({"runs": [{"tool": {"driver": {"name": "CodeQL"}}}]}),
            encoding="utf-8",
        )
    summary = tmp_path / "summary.md"
    environment = {
        **os.environ,
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    assert BASH
    done = subprocess.run(
        [BASH, "-e", str(tmp_path / "step.sh")],
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert done.returncode == 0, done.stderr
    # The extractor names map back to the configured names, the old categories.
    for extractor, language in (
        ("python", "python"),
        ("actions", "actions"),
        ("javascript", "javascript-typescript"),
        ("java", "java-kotlin"),
        ("cpp", "c-cpp"),
    ):
        sarif = json.loads((results / f"{extractor}.sarif").read_text(encoding="utf-8"))
        assert sarif["runs"][0]["automationDetails"] == {"id": f"/language:{language}/"}
    assert "- python: `/language:python`" in summary.read_text(encoding="utf-8")
    assert (
        "- javascript-typescript: `/language:javascript-typescript`"
        in summary.read_text(encoding="utf-8")
    )

    # Without results, the step fails rather than uploading nothing.
    for found in results.iterdir():
        found.unlink()
    done = subprocess.run(
        [BASH, "-e", str(tmp_path / "step.sh")],
        env=environment,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert done.returncode == 1
    assert "::error::CodeQL wrote no results." in done.stdout


def runs_of_the_branch(*before: int, conclusion: str = "failure") -> dict[str, object]:
    """The completed runs of the workflow for the branch, the newest first: a later one,
    the run itself, another run of its commit, one of a fork's branch of the same name,
    and those for the commits before, which ended with the conclusion."""

    def run(
        number: int, sha: str, repository: str = "o/r", end: str = "success"
    ) -> dict[str, object]:
        return {
            "id": number,
            "head_sha": sha,
            "head_repository": {"full_name": repository},
            "conclusion": end,
        }

    return {
        "workflow_runs": [
            run(6, "fedcba9"),
            run(5, "abc1234def"),
            run(4, "abc1234def"),
            run(3, "1111111", "fork/r"),
            *(run(number, f"{number:07}", end=conclusion) for number in before),
        ]
    }


# The heads that GitHub names for the branch of the run of abc1234def: it is the head of
# pull request 7 and of main, so the bots run its failed jobs again.
STILL_THE_HEAD: dict[str, object] = {
    "repos/o/r/pulls": [{"number": 7, "state": "open", "head": {"sha": "abc1234def"}}],
    "repos/o/r/git/ref/heads/main": {"object": {"sha": "abc1234def"}},
}


def test_the_flaky_test_bot_takes_runs_that_failed_or_ran_out_of_time() -> None:
    job = after_the_checks_job("rerun")
    condition = condition_of(job)
    assert "github.event.workflow_run.run_attempt == 1" in condition
    assert (
        """contains(fromJSON('["failure", "cancelled"]'), github.event.workflow_run.conclusion)"""
        in condition
    )
    # It reads the jobs of the runs and their annotations and the head of the pull
    # request or of the branch, and starts the failed jobs again, or the branch bot.
    assert job["permissions"] == {
        "actions": "write",
        "checks": "read",
        "contents": "read",
        "pull-requests": "read",
    }
    # It checks out the default branch alone, for the explanations of the checks, and
    # goes on without them when that fails: every failed job runs again then.
    (checkout,) = steps_using(job, "actions/checkout")
    assert checkout["with"] == {
        "persist-credentials": False,
        "sparse-checkout": ".github\nblueprint\n",
    }
    assert "ref" not in checkout["with"]
    assert checkout["continue-on-error"] is True
    read = next(
        step
        for step in job["steps"]
        if step.get("name") == "Read the steps that can't pass when they run again"
    )
    assert read["if"] == f"steps.{checkout['id']}.outcome == 'success'"
    # The values of the event reach the script as variables only.
    assert all("${{" not in step.get("run", "") for step in job["steps"])


@WITH_JQ
@pytest.mark.parametrize(
    ("first", "messages", "before", "again"),
    [
        # A test failed at first.
        ("failure", [EXITED], None, True),
        # A job ran out of time: GitHub cancelled it at its time limit.
        ("cancelled", [TIMED_OUT, CANCELLED], None, True),
        # A newer run cancelled it: the bot for cancelled checks sees to it.
        ("cancelled", [RACED], None, False),
        # A person cancelled it.
        ("cancelled", [CANCELLED], None, False),
        # The run for the commit before ended with the same failure: a real one.
        ("failure", [EXITED], ("failure", [EXITED]), False),
        ("cancelled", [TIMED_OUT], ("cancelled", [TIMED_OUT]), False),
        # A newer push cancelled the run for the commit before, or it passed.
        ("failure", [EXITED], ("cancelled", [RACED]), True),
        ("failure", [EXITED], ("success", []), True),
    ],
)
def test_the_flaky_test_bot_runs_the_failed_jobs_once_more(
    tmp_path: Path,
    first: str,
    messages: list[str],
    before: tuple[str, list[str]] | None,
    again: bool,
) -> None:
    answers: dict[str, object] = {
        **STILL_THE_HEAD,
        "repos/o/r/actions/runs/5/attempts/1/jobs": {
            "jobs": [
                job_of_a_run(11, "test (3.12)", first),
                job_of_a_run(12, "test (3.13)", "success"),
            ]
        },
        "repos/o/r/check-runs/11/annotations": annotations_of_a_job(*messages),
        "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(
            *([2] if before else []), conclusion=before[0] if before else "failure"
        ),
        "workflow run": "",
    }
    if before:
        conclusion, earlier = before
        answers["repos/o/r/actions/runs/2/jobs"] = {
            "jobs": [
                job_of_a_run(21, "test (3.12)", conclusion),
                job_of_a_run(22, "test (3.13)", "success"),
            ]
        }
        answers["repos/o/r/check-runs/21/annotations"] = annotations_of_a_job(*earlier)

    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        answers,
        CONCLUSION=first,
        WORKFLOW="3",
        EVENT="pull_request",
        HEAD_REPO="o/r",
    )

    assert ("run rerun 5 --failed" in calls) == again
    if before:
        # The run for the commit before, on the same branch of the same repository.
        assert any(
            call.startswith("api repos/o/r/actions/runs/2/jobs ") for call in calls
        )
        assert not any(
            "actions/runs/3/" in call or "actions/runs/4/" in call for call in calls
        )
        assert ("broke for the commit before" in summary) != again
    # A failure that stays a failure moves the line of the branch bot on at once, as
    # no second attempt will (decision 0151); a cancelled run moves nothing.
    started = "workflow run update-branches.yml --field after=5 --field attempt=1"
    assert (started in calls) == (before is not None and not again)


@WITH_JQ
def test_the_flaky_test_bot_runs_a_job_once_more_that_broke_for_the_first_time(
    tmp_path: Path,
) -> None:
    # The commit before broke one of the two jobs: the other may be flaky.
    answers: dict[str, object] = {
        **STILL_THE_HEAD,
        "repos/o/r/actions/runs/5/attempts/1/jobs": {
            "jobs": [
                job_of_a_run(11, "test (3.12)", "failure"),
                job_of_a_run(12, "test (3.13)", "failure"),
            ]
        },
        "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(2, 1),
        "repos/o/r/actions/runs/2/jobs": {
            "jobs": [
                job_of_a_run(21, "test (3.12)", "failure"),
                job_of_a_run(22, "test (3.13)", "success"),
            ]
        },
    }

    calls, _, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        answers,
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="push",
        BRANCH="main",
        HEAD_REPO="o/r",
    )

    assert "run rerun 5 --failed" in calls
    runs = next(call for call in calls if "/workflows/3/runs" in call)
    assert runs.startswith(
        "api --method GET repos/o/r/actions/workflows/3/runs -f branch=main -f event=push -f status=completed "
    )
    # Only the latest run before counts.
    assert not any("actions/runs/1/" in call for call in calls)


@WITH_JQ
def test_the_flaky_test_bot_compares_with_the_run_before_a_superseded_one(
    tmp_path: Path,
) -> None:
    # A newer push cancelled the run for the commit before, so the run before that
    # tells whether the failure is a real one: it broke the same job.
    runs = runs_of_the_branch(2, 1)
    runs["workflow_runs"][-2]["conclusion"] = "cancelled"  # type: ignore[index]
    answers: dict[str, object] = {
        "repos/o/r/actions/runs/5/attempts/1/jobs": {
            "jobs": [
                job_of_a_run(11, "test (3.12)", "failure"),
                job_of_a_run(12, "test (3.13)", "success"),
            ]
        },
        "repos/o/r/actions/workflows/3/runs": runs,
        "repos/o/r/actions/runs/2/jobs": {
            "jobs": [
                job_of_a_run(21, "test (3.12)", "cancelled"),
                job_of_a_run(22, "test (3.13)", "cancelled"),
            ]
        },
        "repos/o/r/check-runs/21/annotations": annotations_of_a_job(RACED),
        "repos/o/r/actions/runs/1/jobs": {
            "jobs": [
                job_of_a_run(31, "test (3.12)", "failure"),
                job_of_a_run(32, "test (3.13)", "success"),
            ]
        },
    }

    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        answers,
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="push",
        BRANCH="main",
        HEAD_REPO="o/r",
    )

    assert "run rerun 5 --failed" not in calls
    assert "broke for the commit before" in summary
    assert any(call.startswith("api repos/o/r/actions/runs/1/jobs ") for call in calls)


@WITH_JQ
def test_the_flaky_test_bot_runs_a_job_again_that_harden_runner_stopped_twice(
    tmp_path: Path,
) -> None:
    # An outage of GitHub that lasts over two commits stops the same job for both:
    # that is no real failure of the tests (decision 0134).
    answers: dict[str, object] = {
        **STILL_THE_HEAD,
        "repos/o/r/actions/runs/5/attempts/1/jobs": {
            "jobs": [
                job_of_a_run(11, "test (3.12)", "failure"),
                job_of_a_run(12, "test (3.13)", "success"),
            ]
        },
        "repos/o/r/check-runs/11/annotations": annotations_of_a_job(
            STOPPED_BY_THE_CHECK, EXITED
        ),
        "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(2),
        "repos/o/r/actions/runs/2/jobs": {
            "jobs": [
                job_of_a_run(21, "test (3.12)", "failure"),
                job_of_a_run(22, "test (3.13)", "success"),
            ]
        },
    }

    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        answers,
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="pull_request",
        HEAD_REPO="o/r",
    )

    assert "run rerun 5 --failed" in calls
    assert "broke for the commit before" not in summary


def annotations_of_a_step(step: str) -> list[dict[str, str]]:
    """The annotations of a job whose scripts/check.sh stopped in the step, as the PR
    coach writes them: the error of the check, the notice of the step and the exit,
    as in the runs that ran again in vain from 10 to 17 November 2026, such as
    Dennis-Otto/paperless-sync 43930294054, which stopped in Psalm."""
    return [
        {
            "annotation_level": "failure",
            "title": "PR coach: The checks of scripts/check.sh",
            "message": "One of the checks of `scripts/check.sh` failed.",
        },
        {
            "annotation_level": "notice",
            "title": f"PR coach: {step} (scripts/check.sh)",
            "message": "What the step found.",
        },
        {"annotation_level": "failure", "title": "", "message": EXITED},
    ]


# The steps that can't pass when they run again, as the step before reads them from
# the catalogs of the default branch.
FINAL_STEPS = "Text files\nFiles of the project\nLock files\nRuff\nPsalm\n"


# A job of the tests that failed in each of these, by its annotations.
FAILED_IN: dict[str, list[dict[str, str]]] = {
    "Psalm": annotations_of_a_step("Psalm"),
    "Files of the project": annotations_of_a_step("Files of the project"),
    "Text files": annotations_of_a_step("Text files"),
    "a test": annotations_of_a_step("Tests, with every line covered"),
    # A download: Packagist out of reach (curl error 28), or PyPI for uv.
    "Composer": annotations_of_a_step("Composer"),
    "Lock files match their sources": annotations_of_a_step(
        "Lock files match their sources"
    ),
    # A step of the project's own, whose explanation says nothing.
    "a step of the project": annotations_of_a_step("Checks of this project"),
    # Outside scripts/check.sh, such as the end-to-end tests, or before it.
    "another step": annotations_of_a_job(EXITED),
    "Harden-Runner": annotations_of_a_job(STOPPED_BY_THE_CHECK, EXITED),
    "ran out of time": annotations_of_a_job(TIMED_OUT, CANCELLED),
}


SETTLED = "that can't pass when it runs again without a change"


@WITH_JQ
@pytest.mark.parametrize(
    ("failed", "again"),
    [
        # Steps that only read the files of the commit fail the same way again.
        (["Psalm"], False),
        (["Files of the project"], False),
        (["Text files"], False),
        # Every leg of a matrix in such a step.
        (["Psalm", "Files of the project"], False),
        # A test, a download, a step of the project, a failure outside the checks,
        # Harden-Runner and a time limit can pass when they run again.
        (["a test"], True),
        (["Composer"], True),
        (["Lock files match their sources"], True),
        (["a step of the project"], True),
        (["another step"], True),
        (["Harden-Runner"], True),
        (["ran out of time"], True),
        # One such job is enough for every failed job to run again.
        (["Psalm", "a test"], True),
        (["Psalm", "Harden-Runner"], True),
        (["Files of the project", "ran out of time"], True),
        (["Composer", "Psalm"], True),
    ],
)
def test_the_flaky_test_bot_runs_no_job_again_that_failed_in_a_step_that_cant_pass(
    tmp_path: Path, failed: list[str], again: bool
) -> None:
    conclusions = [
        "cancelled" if where == "ran out of time" else "failure" for where in failed
    ]
    answers: dict[str, object] = {
        **STILL_THE_HEAD,
        "repos/o/r/actions/runs/5/attempts/1/jobs": {
            "jobs": [
                *(
                    job_of_a_run(11 + leg, f"check (php {leg})", conclusion)
                    for leg, conclusion in enumerate(conclusions)
                ),
                job_of_a_run(19, "check (php 9)", "success"),
            ]
        },
        **{
            f"repos/o/r/check-runs/{11 + leg}/annotations": FAILED_IN[where]
            for leg, where in enumerate(failed)
        },
        # No run for a commit before: no failure that repeats.
        "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        "workflow run": "",
    }

    done = run_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        answers,
        files={"$RUNNER_TEMP/final-steps": FINAL_STEPS},
        CONCLUSION="failure" if "failure" in conclusions else "cancelled",
        NAME="CI (php)",
        WORKFLOW="3",
        EVENT="pull_request",
    )

    assert done.returncode == 0, done.stderr
    assert bool(done.called("run rerun 5 --failed")) == again
    assert (SETTLED in done.summary) != again
    # A failure that stays moves the line of the branch bot on at once.
    assert bool(done.called("workflow run update-branches.yml")) != again
    if not again:
        assert done.summary == (
            f"Each job of CI (php) that broke failed in a step of scripts/check.sh {SETTLED}"
            ", so they don't run again:\n"
            + "".join(
                f"- `check (php {leg})`, in {where}\n"
                for leg, where in enumerate(failed)
            )
            + "CI (php) failed for good, so the branch bot moves its line on.\n"
        )
        # Neither the run for the commit before nor the head: nothing runs again.
        assert not any("actions/workflows/3/runs" in call for call in done.commands)


@WITH_JQ
@pytest.mark.parametrize(
    ("event", "head", "started"),
    [
        ("pull_request", "o/r", True),
        # A fork's check on pull_request starts the branch bot, as the job branches does;
        # one on pull_request_target never, so that a title can't cancel the bot.
        ("pull_request", "fork/r", True),
        ("pull_request_target", "o/r", True),
        ("pull_request_target", "fork/r", False),
        # A run of a branch is no pull request in the line.
        ("push", "o/r", False),
        ("schedule", "o/r", False),
    ],
)
def test_a_failure_that_doesnt_run_again_moves_the_line_of_the_branch_bot_on(
    tmp_path: Path, event: str, head: str, started: bool
) -> None:
    done = run_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "check (php)", "failure")]
            },
            "repos/o/r/check-runs/11/annotations": FAILED_IN["Psalm"],
            "workflow run": "",
        },
        files={"$RUNNER_TEMP/final-steps": FINAL_STEPS},
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT=event,
        HEAD_REPO=head,
        BRANCH="main",
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("run rerun")
    assert (
        bool(
            done.called(
                "workflow run update-branches.yml --field after=5 --field attempt=1"
            )
        )
        == started
    )
    assert ("failed for good" in done.summary) == started


@pytest.mark.skipif(BASH is None, reason="the step runs in bash")
def test_the_flaky_test_bot_reads_the_steps_from_the_catalogs_of_the_default_branch(
    tmp_path: Path,
) -> None:
    # The Python of the tests stands for that of the runner.
    python = {"python3": f'exec "{Path(sys.executable).as_posix()}" "$@"\n'}
    read = "Read the steps that can't pass when they run again"

    # The checkout of the default branch: the blueprint's own, here.
    done = workflow_steps.run_step(
        tmp_path / "main",
        "after-checks.yml",
        "rerun",
        read,
        stubs=python,
        workspace=ROOT,
    )

    assert done.returncode == 0, done.stderr
    final = (tmp_path / "main/runner/final-steps").read_text(encoding="utf-8")
    assert {"Text files", "Files of the project", "Psalm", "Ruff"} <= set(
        final.splitlines()
    )
    assert "Composer" not in final.splitlines()
    assert "Lock files match their sources" not in final.splitlines()

    # A default branch whose blueprint.py can't read the catalogs leaves no list
    # behind, and every failed job runs once more.
    done = workflow_steps.run_step(
        tmp_path / "broken",
        "after-checks.yml",
        "rerun",
        read,
        stubs=python,
        files={".github/checks.toml": "[step.Ruff\n"},
    )

    assert done.returncode == 0, done.stderr
    assert "can't be read, so every failed job runs once more" in done.stdout
    assert not (tmp_path / "broken/runner/final-steps").exists()


@WITH_JQ
@pytest.mark.parametrize("final_steps", [None, ""])
def test_the_flaky_test_bot_runs_every_failed_job_again_without_the_steps(
    tmp_path: Path, final_steps: str | None
) -> None:
    # The checkout of the default branch failed, or its catalogs couldn't be read.
    done = run_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            **STILL_THE_HEAD,
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "check (php)", "failure")]
            },
            "repos/o/r/check-runs/11/annotations": FAILED_IN["Psalm"],
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        files=(
            {} if final_steps is None else {"$RUNNER_TEMP/final-steps": final_steps}
        ),
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="pull_request",
    )

    assert done.returncode == 0, done.stderr
    assert done.called("run rerun 5 --failed")
    assert not any("check-runs/11/annotations" in call for call in done.commands)


@WITH_JQ
def test_the_branch_bot_that_doesnt_start_fails_the_flaky_test_bot(
    tmp_path: Path,
) -> None:
    done = run_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "check (php)", "failure")]
            },
            "repos/o/r/check-runs/11/annotations": FAILED_IN["Psalm"],
            "workflow run.error": "HTTP 403: Resource not accessible by integration\n",
        },
        files={"$RUNNER_TEMP/final-steps": FINAL_STEPS},
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="pull_request",
    )

    assert done.returncode == 1
    assert "::error title=The branch bot didn't start::" in done.stdout
    assert not done.called("run rerun")


# The pull requests that GitHub names for the branch of the run of abc1234def, when a
# newer push replaced it, as in paperless-sync#486, or when its pull request closed.
NOT_THE_HEAD = {
    "replaced": [{"number": 7, "state": "open", "head": {"sha": "fedcba9"}}],
    "closed": [{"number": 7, "state": "closed", "head": {"sha": "abc1234def"}}],
    "none": [],
}


NOT_AGAIN = "is not the head of an open pull request any more"


@WITH_JQ
@pytest.mark.parametrize(
    ("event", "head", "again"),
    [
        # The run of the head of a pull request, of a fork too, runs again.
        ("pull_request", STILL_THE_HEAD["repos/o/r/pulls"], True),
        (
            "pull_request_target",
            STILL_THE_HEAD["repos/o/r/pulls"],
            True,
        ),
        # The run of a commit that a newer push replaced would cancel the run for the
        # head: it stays as it is, and so does the run of a closed pull request.
        ("pull_request", NOT_THE_HEAD["replaced"], False),
        ("pull_request", NOT_THE_HEAD["closed"], False),
        ("pull_request", NOT_THE_HEAD["none"], False),
    ],
)
def test_the_flaky_test_bot_runs_only_the_run_of_the_head_of_a_pull_request_again(
    tmp_path: Path, event: str, head: object, again: bool
) -> None:
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            "repos/o/r/pulls": head,
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "test (3.12)", "failure")]
            },
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT=event,
        HEAD_REPO="fork/r",
    )

    assert ("run rerun 5 --failed" in calls) == again
    # It asks for the head last, just before the rerun, by the branch of the fork, as
    # GitHub names no pull request of a fork for its commit.
    assert re.fullmatch(pulls_of("fork:feature"), calls[-1 - again])
    if not again:
        assert summary == (
            f"abc1234 {NOT_AGAIN}, so the failed jobs of its run of CI (python) don't "
            "run again.\n"
        )


@WITH_JQ
@pytest.mark.parametrize(
    ("held", "again"),
    [
        # A person approved the run, so its second attempt is its first try.
        ("action_required", True),
        # GitHub held no run of this fork: the second attempt was its one more try.
        ("failure", False),
    ],
)
def test_the_flaky_test_bot_runs_the_failed_jobs_of_a_fork_once_more(
    tmp_path: Path, held: str, again: bool
) -> None:
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            **STILL_THE_HEAD,
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": held},
            "repos/o/r/actions/runs/5/attempts/2/jobs": {
                "jobs": [job_of_a_run(11, "test (3.12)", "failure")]
            },
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        CONCLUSION="failure",
        ATTEMPT="2",
        EVENT="pull_request",
        HEAD_REPO="fork/r",
    )

    assert ("run rerun 5 --failed" in calls) == again
    if not again:
        assert summary == (
            "CI (python) ran again already, and its failed jobs get one more try only.\n"
        )
        # It read nothing of the run after that.
        assert len(calls) == 1


@WITH_JQ
@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("test (3.12)", "- `test (3.12)`\n"),
        # A pull request names its jobs as it likes, and a maintainer reads the summary.
        (
            "`</li>` ![](https://example.org/x.png)",
            "- `</li> ![](https://example.org/x.png)`\n",
        ),
    ],
)
def test_the_flaky_test_bot_shows_the_names_of_the_jobs_as_code(
    tmp_path: Path, name: str, shown: str
) -> None:
    _, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, name, "failure")]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(2),
            "repos/o/r/actions/runs/2/jobs": {
                "jobs": [job_of_a_run(21, name, "failure")]
            },
            "workflow run": "",
        },
        CONCLUSION="failure",
        EVENT="pull_request",
    )

    assert summary.startswith(
        "The same jobs of CI (python) broke for the commit before, so they don't run "
        f"again:\n{shown}"
    )


@WITH_JQ
@pytest.mark.parametrize(
    ("event", "tip", "said"),
    [
        ("push", {"main": {"object": {"sha": "abc1234def"}}}, ""),
        # A newer push to the branch replaced the commit, and its run would cancel the
        # run for the newer commit.
        (
            "push",
            {"main": {"object": {"sha": "fedcba9"}}},
            "abc1234 is no longer the head of main, so the failed jobs of its run of "
            "CI (python) don't run again: they would cancel the run for the newer "
            "commit.\n",
        ),
        # The branch is gone, and with it any newer commit.
        (
            "push",
            {"main.error": "gh: Not Found (HTTP 404)\n"},
            "The branch main of abc1234 is gone, so the failed jobs of its run of "
            "CI (python) don't run again.\n",
        ),
        # A run of a schedule or by hand shares its concurrency group with no other run.
        ("schedule", {}, ""),
        ("workflow_dispatch", {}, ""),
    ],
)
def test_the_flaky_test_bot_runs_only_the_run_of_the_head_of_a_branch_again(
    tmp_path: Path, event: str, tip: dict[str, object], said: str
) -> None:
    again = not said
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            **{f"repos/o/r/git/ref/heads/{key}": value for key, value in tip.items()},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "test (3.12)", "failure")]
            },
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT=event,
        BRANCH="main",
    )

    assert ("run rerun 5 --failed" in calls) == again
    assert any("git/ref/heads/main" in call for call in calls) == (event == "push")
    if not again:
        assert summary == said


@WITH_JQ
def test_the_flaky_test_bot_fails_when_github_refuses_the_head(
    tmp_path: Path,
) -> None:
    # Only a branch that is gone has no head; any other refusal is a fault of the bot.
    done = run_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            "repos/o/r/git/ref/heads/main.error": "HTTP 403: Resource not accessible\n",
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [job_of_a_run(11, "test (3.12)", "failure")]
            },
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="push",
        BRANCH="main",
    )

    assert done.returncode == 1
    assert "HTTP 403" in done.stderr
    assert not done.called("run rerun")


def test_the_bot_for_stopped_checks_takes_the_other_checks_once() -> None:
    job = after_the_checks_job("stopped")
    condition = condition_of(job)
    assert "github.event.workflow_run.run_attempt == 1" in condition
    assert "github.event.workflow_run.conclusion == 'failure'" in condition
    # Not the tests, which the flaky-test bot runs again, nor the release.
    assert '"Pull request title"' in condition
    assert "github.event.workflow_run.name != 'Release'" in condition
    assert "!github.event.repository.fork" in condition
    assert job["permissions"] == {
        "actions": "write",
        "checks": "read",
        "contents": "read",
        "pull-requests": "read",
    }
    assert not steps_using(job, "actions/checkout")
    assert all("${{" not in step.get("run", "") for step in job["steps"])


# The run of a pull request, for its commit abc1234def.
OF_THE_PULL_REQUEST = {
    "ATTEMPT": "1",
    "HEAD_REPO": "o/r",
    "EVENT": "pull_request",
    "BRANCH": "feature",
    "SHA": "abc1234def",
    "DEFAULT_BRANCH": "main",
}


def run_the_bot_for_stopped_checks(
    tmp_path: Path, message: str, state: str = "completed 1"
) -> tuple[list[str], str]:
    """Runs the bot for stopped checks for run 5, which GitHub says is in the state, by
    its status and its attempt. Two of its jobs failed, the second with the message;
    the fake gh has no answer about one that passed, whose annotations the bot leaves
    alone."""
    status, attempt = state.split()
    done = run_after_the_checks(
        tmp_path,
        "stopped",
        "Run the jobs again that failed outside the code",
        {
            **STILL_THE_HEAD,
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(10, "size", "success"),
                    job_of_a_run(11, "title", "failure"),
                    job_of_a_run(12, "signatures", "failure"),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/check-runs/12/annotations": annotations_of_a_job(
                message, EXITED
            ),
            "repos/o/r/actions/runs/5": {
                "status": status,
                "run_attempt": int(attempt),
            },
        },
        env={"NAME": "Pull request title", **OF_THE_PULL_REQUEST},
    )
    assert done.returncode == 0, done.stderr
    return done.commands, done.summary


@WITH_JQ
@pytest.mark.parametrize(
    ("message", "state", "again", "summary"),
    [
        # In an outage of GitHub, the required checks of a pull request don't stay red.
        (STOPPED_BY_THE_CHECK, "completed 1", True, "the failed jobs run once more"),
        # A failure of the change stays.
        (EXITED, "completed 1", False, "it stays failed"),
        # The bot-health bot was first.
        (STOPPED_BY_THE_CHECK, "in_progress 2", False, "ran again already"),
    ],
)
def test_the_bot_for_stopped_checks_runs_only_a_job_again_that_harden_runner_stopped(
    tmp_path: Path, message: str, state: str, again: bool, summary: str
) -> None:
    calls, written = run_the_bot_for_stopped_checks(tmp_path, message, state)

    assert ("run rerun 5 --failed" in calls) == again
    assert summary in written


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("held", "again"), [("action_required", True), ("failure", False)]
)
def test_the_bot_for_stopped_checks_runs_a_job_of_a_fork_again(
    tmp_path: Path, held: str, again: bool
) -> None:
    # The second attempt is the first try of a run that a person approved.
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "stopped",
        "Run the jobs again that failed outside the code",
        answers=[
            exact("api repos/o/r/actions/runs/5/attempts/1 --jq .conclusion", held),
            Answer(r"api repos/o/r/actions/runs/5/attempts/2/jobs .+", "11\n"),
            Answer(r"api repos/o/r/check-runs/11/annotations .+", STOPPED_BY_THE_CHECK),
            Answer(r"api repos/o/r/actions/runs/5 --jq .+", "completed 2\n"),
            Answer(pulls_of("fork:feature"), "7\n"),
            exact("run rerun 5 --failed"),
        ],
        env={
            "RUN": "5",
            "NAME": "CodeQL",
            **OF_THE_PULL_REQUEST,
            "ATTEMPT": "2",
            "HEAD_REPO": "fork/r",
        },
    )

    assert done.returncode == 0, done.stderr
    assert bool(done.called("run rerun")) == again
    assert ("ran again already" in done.summary) != again


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_bot_for_stopped_checks_tolerates_a_run_that_started_again(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "stopped",
        "Run the jobs again that failed outside the code",
        answers=[
            Answer(r"api repos/o/r/actions/runs/5/attempts/1/jobs .+", "11\n"),
            Answer(r"api repos/o/r/check-runs/11/annotations .+", STOPPED_BY_THE_CHECK),
            Answer(r"api repos/o/r/actions/runs/5 --jq .+", "completed 1\n"),
            Answer(pulls_of("o:feature"), "7\n"),
            Answer(
                r"run rerun 5 --failed",
                err="run 5 is already running",
                code=1,
            ),
        ],
        env={"RUN": "5", "NAME": "CodeQL", **OF_THE_PULL_REQUEST},
    )

    assert done.returncode == 0, done.stderr
    assert "CodeQL runs again already" in done.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_bot_for_stopped_checks_fails_when_github_refuses_the_rerun(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "stopped",
        "Run the jobs again that failed outside the code",
        answers=[
            Answer(r"api repos/o/r/actions/runs/5/attempts/1/jobs .+", "11\n"),
            Answer(r"api repos/o/r/check-runs/11/annotations .+", STOPPED_BY_THE_CHECK),
            Answer(r"api repos/o/r/actions/runs/5 --jq .+", "completed 1\n"),
            Answer(pulls_of("o:feature"), "7\n"),
            Answer(r"run rerun 5 --failed", err="HTTP 403: forbidden", code=1),
        ],
        env={"RUN": "5", "NAME": "CodeQL", **OF_THE_PULL_REQUEST},
    )

    assert done.returncode == 1
    assert "HTTP 403: forbidden" in done.stderr


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("event", "head", "said"),
    [
        # A newer push to the pull request replaced the commit, or it closed.
        (
            "pull_request",
            pulls_of("o:main"),
            (
                "",
                f"{NOT_AGAIN}, so the failed jobs of its run of CodeQL don't run again.",
            ),
        ),
        # A newer push to main replaced the commit.
        (
            "push",
            r"api repos/o/r/git/ref/heads/main --jq .+",
            (
                "fedcba9\n",
                "is no longer the head of main, so the failed jobs of its run of "
                "CodeQL don't run again: they would cancel the run for the newer "
                "commit.",
            ),
        ),
    ],
)
def test_the_bot_for_stopped_checks_leaves_the_run_of_a_replaced_commit_alone(
    tmp_path: Path, event: str, head: str, said: tuple[str, str]
) -> None:
    # Run again, it would cancel the run for the head, as the flaky-test bot did in
    # paperless-sync#486.
    answer, words = said
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "stopped",
        "Run the jobs again that failed outside the code",
        answers=[
            Answer(r"api repos/o/r/actions/runs/5/attempts/1/jobs .+", "11\n"),
            Answer(r"api repos/o/r/check-runs/11/annotations .+", STOPPED_BY_THE_CHECK),
            Answer(r"api repos/o/r/actions/runs/5 --jq .+", "completed 1\n"),
            Answer(head, answer),
        ],
        env={
            "RUN": "5",
            "NAME": "CodeQL",
            **OF_THE_PULL_REQUEST,
            "EVENT": event,
            "BRANCH": "main",
        },
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("run rerun")
    assert done.summary == (f"abc1234 {words}\n")


# The jobs of a run of Docs that failed, each with its steps that failed: GitHub Pages
# or Sigstore kept the website from being published.
NOT_PUBLISHED = {
    "publish the website": [
        "Attest the provenance of the website",
        "Attest the provenance of the website once more",
    ]
}


# The website was published, and the job that asks for it failed.
NOT_ASKED = {"ask the published website": ["Ask the published website for its pages"]}


HAND_ON = "Hand the website to GitHub Pages"


NOT_HANDED_ON = {"docs": [HAND_ON, f"{HAND_ON} once more"]}


def run_the_bot_for_stopped_checks_on_docs(
    tmp_path: Path,
    failed: Mapping[str, Sequence[str]],
    tip: str = "abc1234def",
    **env: str,
) -> workflow_steps.StepResult:
    """Runs the bot for stopped checks for run 5 of Docs, of a push to main at
    abc1234def, whose failed jobs are failed, each with the steps that failed in it
    after one that passed; no job of it says that Harden-Runner stopped it, and main is
    at tip."""
    done = run_after_the_checks(
        tmp_path,
        "stopped",
        "Run the jobs again that failed outside the code",
        {
            **STILL_THE_HEAD,
            "repos/o/r/git/ref/heads/main": {"object": {"sha": tip}},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(9, "a job that passed", "success"),
                    job_of_a_run(10, "a job that waits for the failed one", "skipped"),
                    *(
                        job_of_a_run(
                            number,
                            name,
                            "failure",
                            ("Set up job", "success"),
                            *((step, "failure") for step in steps),
                        )
                        for number, (name, steps) in enumerate(failed.items(), 11)
                    ),
                ]
            },
            **{
                f"repos/o/r/check-runs/{number}/annotations": annotations_of_a_job(
                    EXITED
                )
                for number in range(11, 11 + len(failed))
            },
            "repos/o/r/actions/runs/5": {"status": "completed", "run_attempt": 1},
        },
        env={
            "NAME": "Docs",
            "EVENT": "push",
            "BRANCH": "main",
            "DEFAULT_BRANCH": "main",
            **env,
        },
    )
    assert done.returncode == 0, done.stderr
    return done


@WITH_JQ
@pytest.mark.parametrize(
    "failed",
    [
        NOT_PUBLISHED,
        NOT_ASKED,
        NOT_HANDED_ON,
        # The jobs API may leave out the first try, which may fail.
        {"docs": [f"{HAND_ON} once more"]},
    ],
    ids=["sigstore", "asked", "handed on", "second hand-off"],
)
def test_the_bot_for_stopped_checks_runs_a_publication_again_that_failed(
    tmp_path: Path, failed: dict[str, list[str]]
) -> None:
    # GitHub Pages or Sigstore failed, so the website of main stays behind until the
    # next push, as player-switch-for-autodarts' did for about 31 hours.
    done = run_the_bot_for_stopped_checks_on_docs(tmp_path, failed)

    assert done.called("run rerun 5 --failed")
    assert not done.called(r"api repos/o/r/check-runs/")
    assert done.summary == (
        "GitHub Pages or Sigstore kept Docs from publishing the website of abc1234,"
        " the head of main; the failed jobs run once more.\n"
    )


def test_the_bot_for_stopped_checks_names_the_jobs_and_steps_of_docs() -> None:
    # The bot finds them by their names: one that Docs names otherwise would leave the
    # website of main behind again.
    docs = workflow_steps.workflow("docs.yml")
    script = script_of(
        after_the_checks_job("stopped"),
        "Run the jobs again that failed outside the code",
    )
    for name, steps in {**NOT_PUBLISHED, **NOT_ASKED, **NOT_HANDED_ON}.items():
        assert name in script, name
        [job] = [job for job in docs["jobs"].values() if job["name"] == name]
        for step in steps:
            assert step in names_of(job), f"{name}: {step}"


@WITH_JQ
@pytest.mark.parametrize(
    ("failed", "env"),
    [
        # A broken link, or a step of the job docs beside the hand-off, is one of the
        # change.
        ({"docs": ["Check the links"]}, {}),
        ({"docs": ["Check the links", f"{HAND_ON} once more"]}, {}),
        ({**NOT_PUBLISHED, "docs": ["Build the website"]}, {}),
        # Only a push to the default branch publishes the website.
        (NOT_PUBLISHED, {"EVENT": "pull_request", "BRANCH": "feature"}),
        (NOT_PUBLISHED, {"BRANCH": "next"}),
        # Another workflow.
        (NOT_PUBLISHED, {"NAME": "Links"}),
        # A run without a job that failed.
        ({}, {}),
    ],
    ids=[
        "broken link",
        "another step",
        "another job",
        "pull request",
        "branch",
        "workflow",
        "no job",
    ],
)
def test_the_bot_for_stopped_checks_leaves_any_other_failure_of_docs(
    tmp_path: Path, failed: dict[str, list[str]], env: dict[str, str]
) -> None:
    done = run_the_bot_for_stopped_checks_on_docs(tmp_path, failed, **env)

    assert not done.called("run rerun")
    # It looks for the words of Harden-Runner in each job that failed.
    assert len(done.called(r"api repos/o/r/check-runs/")) == len(failed)
    assert "it stays failed" in done.summary


@WITH_JQ
def test_the_bot_for_stopped_checks_publishes_no_website_of_a_replaced_commit(
    tmp_path: Path,
) -> None:
    # Its website would replace that of the newer commit.
    done = run_the_bot_for_stopped_checks_on_docs(tmp_path, NOT_PUBLISHED, "fedcba9")

    assert not done.called("run rerun")
    assert done.summary == (
        "abc1234 is no longer the head of main, so the failed jobs of its run of Docs"
        " don't run again: they would cancel the run for the newer commit.\n"
    )


@WITH_JQ
@pytest.mark.parametrize(
    ("leg", "messages", "again"),
    [
        # A newer run cancelled it, after a leg had failed or before.
        ("cancelled", (RACED, CANCELLED), False),
        ("failure", (RACED, CANCELLED), False),
        # A person cancelled it.
        ("cancelled", (CANCELLED,), False),
        ("failure", (CANCELLED,), False),
        # A leg ran out of time.
        ("success", (TIMED_OUT, CANCELLED), True),
    ],
)
def test_the_flaky_test_bot_runs_a_cancelled_run_again_only_when_it_ran_out_of_time(
    tmp_path: Path, leg: str, messages: tuple[str, ...], again: bool
) -> None:
    # The job that waits for the legs failed only because they were cancelled; run
    # again, the run for an older commit would cancel the one for the head.
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            **STILL_THE_HEAD,
            **variants_of_a_run(
                "repos/o/r/actions/runs/5/attempts/1/jobs", leg, messages, 11
            ),
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
        },
        NAME="Variants",
        CONCLUSION="cancelled",
        WORKFLOW="3",
        EVENT="pull_request",
        HEAD_REPO="o/r",
    )

    assert ("run rerun 5 --failed" in calls) == again
    assert ("a newer run or a person cancelled it" in summary) != again


@WITH_JQ
@pytest.mark.parametrize(
    ("conclusion", "messages", "again"),
    [
        # A newer push cancelled the run for the commit before, after a leg had failed.
        ("cancelled", (RACED, CANCELLED), True),
        # A person cancelled it.
        ("cancelled", (CANCELLED,), True),
        # It failed: the same jobs broke.
        ("failure", (CANCELLED,), False),
    ],
)
def test_the_flaky_test_bot_counts_no_failure_of_a_cancelled_run_before(
    tmp_path: Path, conclusion: str, messages: tuple[str, ...], again: bool
) -> None:
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "rerun",
        "Run the failed jobs once more",
        {
            **STILL_THE_HEAD,
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(11, "variant (generic)", "failure"),
                    job_of_a_run(12, "update (generic)", "success"),
                    job_of_a_run(13, "variants", "failure"),
                ]
            },
            "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(
                2, conclusion=conclusion
            ),
            **variants_of_a_run(
                "repos/o/r/actions/runs/2/jobs", "failure", messages, 21
            ),
            "workflow run": "",
        },
        NAME="Variants",
        CONCLUSION="failure",
        WORKFLOW="3",
        EVENT="pull_request",
        HEAD_REPO="o/r",
    )

    assert ("run rerun 5 --failed" in calls) == again
    assert ("broke for the commit before" in summary) != again
    # A failure that repeats stays, and moves the line of the branch bot on at once.
    assert any(
        call.startswith("workflow run update-branches.yml") for call in calls
    ) != (again)


# What gh says when GitHub fails for a moment, as for hours on 8 November 2026.
GATEWAY_TIMEOUT = (
    "HTTP 504: Gateway Timeout"
    " (https://api.github.com/repos/o/r/actions/runs/5/attempts/1/jobs)\n"
)


JOBS_OF_THE_RUN = r"api repos/o/r/actions/runs/5/attempts/1/jobs .*"


def rerun_a_flaky_test(tmp_path: Path, *first: Answer) -> workflow_steps.StepResult:
    """The bot for flaky tests after a test of run 5 failed for the first time, with
    the answers first before those of the run."""
    return workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "rerun",
        "Run the failed jobs once more",
        answers=[
            *first,
            *gh_answers(
                {
                    **STILL_THE_HEAD,
                    "repos/o/r/actions/runs/5/attempts/1/jobs": {
                        "jobs": [job_of_a_run(11, "test (3.12)", "failure")]
                    },
                    "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
                }
            ),
        ],
        env={
            "RUN": "5",
            "NAME": "CI (python)",
            "CONCLUSION": "failure",
            "WORKFLOW": "3",
            "EVENT": "pull_request",
            "BRANCH": "feature",
            "HEAD_REPO": "o/r",
            "SHA": "abc1234def",
        },
        stubs={"sleep": workflow_steps.recording("sleep")},
    )


@WITH_JQ
def test_the_flaky_test_bot_asks_again_when_github_fails_for_a_moment(
    tmp_path: Path,
) -> None:
    done = rerun_a_flaky_test(
        tmp_path,
        Answer(JOBS_OF_THE_RUN, err=GATEWAY_TIMEOUT, code=1, once=True),
        Answer(
            "run rerun 5 --failed", err="HTTP 502: Bad Gateway\n", code=1, once=True
        ),
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(JOBS_OF_THE_RUN)) == 2
    assert done.called("run rerun") == ["run rerun 5 --failed"] * 2
    assert done.stubbed == ["sleep 10", "sleep 10"]
    assert "GitHub failed, so gh tries again in 10 seconds: HTTP 504" in done.stderr
    assert done.summary == (
        "The failed jobs of CI (python) run once more: a flaky test passes now.\n"
    )


@WITH_JQ
def test_the_flaky_test_bot_ends_with_a_notice_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # As in GitHub's outage of 9 November 2026: the bot runs nothing again while GitHub
    # fails, and its run mails no one (decision 0136).
    done = rerun_a_flaky_test(
        tmp_path, Answer(JOBS_OF_THE_RUN, err=GATEWAY_TIMEOUT, code=1)
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(JOBS_OF_THE_RUN)) == 4
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert GATEWAY_TIMEOUT in done.stderr
    assert not done.called("run rerun")
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 504: Gateway "
        "Timeout"
    )
    assert "Nothing to do for a person." in done.stdout


@WITH_JQ
def test_the_flaky_test_bot_ends_with_a_notice_when_the_rerun_keeps_failing(
    tmp_path: Path,
) -> None:
    done = rerun_a_flaky_test(
        tmp_path,
        Answer("run rerun 5 --failed", err="HTTP 500: Internal server error\n", code=1),
    )

    assert done.returncode == 0, done.stderr
    assert done.called("run rerun") == ["run rerun 5 --failed"] * 4
    assert "::notice title=GitHub is unavailable::" in done.stdout
    assert done.summary == ""


@WITH_JQ
def test_a_refusal_after_github_failed_for_a_moment_still_fails_the_bot(
    tmp_path: Path,
) -> None:
    # Only the error of GitHub that stayed ends the step with a notice.
    done = rerun_a_flaky_test(
        tmp_path,
        Answer(JOBS_OF_THE_RUN, err=GATEWAY_TIMEOUT, code=1, once=True),
        Answer(
            "run rerun 5 --failed",
            err="HTTP 403: Resource not accessible by integration\n",
            code=1,
        ),
    )

    assert done.returncode == 1
    assert "::notice" not in done.stdout


FLAKY_REPORT_STEP = "Add the jobs that failed at first to the issue of flaky tests"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_report_of_flaky_tests_ends_with_a_notice_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # As in GitHub's outage of 9 November 2026: the next flaky test reports again, and
    # the run of the bot mails no one (#786).
    first = r"api repos/o/r/actions/runs/5/attempts/1 .*"
    done = run_after_the_checks(
        tmp_path,
        "report",
        FLAKY_REPORT_STEP,
        {"repos/o/r/actions/runs/5/attempts/1.error": GATEWAY_TIMEOUT},
        {"sleep": workflow_steps.recording("sleep")},
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(first)) == 4
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 504: Gateway "
        "Timeout"
    )
    assert not done.called("issue")
    assert done.summary == ""


@WITH_JQ
def test_the_report_of_flaky_tests_comments_only_once_when_github_fails(
    tmp_path: Path,
) -> None:
    # GitHub may have added the comment before it failed: a second one would repeat
    # it, so the step ends with a notice and the counts wait for the next report.
    done = run_after_the_checks(
        tmp_path,
        "report",
        FLAKY_REPORT_STEP,
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [{"number": 7, "title": "Flaky tests"}],
            "issue comment.error": "HTTP 502: Bad Gateway\n",
        },
        {"sleep": workflow_steps.recording("sleep")},
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called("issue comment")) == 1
    assert done.stubbed == []
    assert "::notice title=GitHub is unavailable::" in done.stdout
    assert not done.called("issue edit")


@WITH_JQ
def test_the_report_of_flaky_tests_waits_when_github_keeps_failing_the_annotations(
    tmp_path: Path,
) -> None:
    # GitHub kept failing the annotations of the first job: the report waits for the
    # next flaky test rather than name no error.
    done = run_after_the_checks(
        tmp_path,
        "report",
        FLAKY_REPORT_STEP,
        {
            "repos/o/r/check-runs/11/annotations.error": GATEWAY_TIMEOUT,
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        {"sleep": workflow_steps.recording("sleep")},
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert len(done.called(r"api repos/o/r/check-runs/11/annotations")) == 4
    assert "::notice title=GitHub is unavailable::" in done.stdout
    assert not done.called("issue create")


# The jobs of the runs that GitHub ended before they began in its outage of 9 November
# 2026, from 18:09 to 18:14 UTC: none at all, as in run 42671951813 of After the
# checks, or one without a step, a runner and an annotation, as in run 42671932875.
NEVER_STARTED = {
    "no job": [],
    "a job without a step": [
        {**job_of_a_run(11, "test (3.12)", "failure"), "steps": []}
    ],
}


@WITH_JQ
@pytest.mark.parametrize("jobs", NEVER_STARTED.values(), ids=NEVER_STARTED)
def test_the_flaky_test_bot_leaves_a_run_alone_that_github_could_not_start(
    tmp_path: Path, jobs: list[dict[str, object]]
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "rerun",
        "Run the failed jobs once more",
        answers=gh_answers(
            {
                "repos/o/r/actions/runs/5/attempts/1/jobs": {"jobs": jobs},
                "repos/o/r/check-runs/11/annotations": [],
            }
        ),
        env={
            "RUN": "5",
            "NAME": "CI (python)",
            "CONCLUSION": "failure",
            "WORKFLOW": "3",
            "EVENT": "pull_request",
            "BRANCH": "feature",
            "HEAD_REPO": "o/r",
            "SHA": "abc1234def",
        },
    )

    assert done.returncode == 0, done.stderr
    assert not done.called("run rerun")
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub couldn't start the failed jobs "
        "of CI (python)"
    )
    assert done.summary == (
        "No job of CI (python) failed in a step: GitHub couldn't start them, so the "
        "bot leaves the run alone.\n"
    )


@WITH_JQ
def test_the_flaky_test_bot_runs_a_job_again_that_no_runner_took(
    tmp_path: Path,
) -> None:
    # A job without a step that has an annotation broke: GitHub started the run, and
    # the runner that never took the job may take it the second time.
    done = workflow_steps.run_step(
        tmp_path,
        "after-checks.yml",
        "rerun",
        "Run the failed jobs once more",
        answers=gh_answers(
            {
                **STILL_THE_HEAD,
                "repos/o/r/actions/runs/5/attempts/1/jobs": {
                    "jobs": [
                        {**job_of_a_run(11, "test (3.12)", "failure"), "steps": []}
                    ]
                },
                "repos/o/r/check-runs/11/annotations": annotations_of_a_job(
                    "The job was not acquired by Runner of type hosted"
                ),
                "repos/o/r/actions/workflows/3/runs": runs_of_the_branch(),
            }
        ),
        env={
            "RUN": "5",
            "NAME": "CI (python)",
            "CONCLUSION": "failure",
            "WORKFLOW": "3",
            "EVENT": "pull_request",
            "BRANCH": "feature",
            "HEAD_REPO": "o/r",
            "SHA": "abc1234def",
        },
    )

    assert done.returncode == 0, done.stderr
    assert done.called("run rerun 5 --failed")
    assert "::notice" not in done.stdout


@WITH_JQ
def test_the_pr_coach_reports_without_coverage_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # The coach runs after every check: an outage of GitHub fails none of its runs.
    done = run_after_the_checks(
        tmp_path,
        "coach",
        "Fetch the coverage reports of the head and of main",
        {"run list.error": "HTTP 503: Service Unavailable"},
        stubs={"sleep": workflow_steps.recording("sleep")},
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert done.stdout.startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (HTTP 503"
    )
    assert "the coach reports without the coverage this time" in done.stdout
    assert done.outputs == {}


def test_after_the_checks_follows_no_bot() -> None:
    # A bot that runs on the end of a run never runs a bot's run again, so a run that
    # GitHub couldn't start doesn't start a chain of bots (decision 0136).
    watched = workflow_steps.workflow("after-checks.yml")["on"]["workflow_run"]
    bots = {
        str(parsed["name"])
        for path in sorted((workflow_steps.ROOT / ".github/workflows").glob("*.yml"))
        for parsed in [workflow_steps.workflow(path.name)]
        if "workflow_run" in parsed["on"]
    }
    assert "After the checks" in bots
    assert "Bot health" in bots
    assert not bots & set(watched["workflows"])


# What the event says of the run that ended, by the variable that the steps of the bots
# read it from.
OF_THE_RUN = {
    "ATTEMPT": "run_attempt",
    "BRANCH": "head_branch",
    "CONCLUSION": "conclusion",
    "EVENT": "event",
    "HEAD_REPO": "head_repository.full_name",
    "NAME": "name",
    "RUN": "id",
    "SHA": "head_sha",
    "WHEN": "updated_at",
    "WORKFLOW": "workflow_id",
    "WORKFLOW_PATH": "path",
}


# The one variable that reads another event than that of the run.
COLLECTS_THE_FIXES = ("fixes", "Collect the fixes of the checks of the commit", "EVENT")


def test_every_bot_after_the_checks_reads_the_run_that_ended() -> None:
    # The tests hand these variables to the steps themselves: one with the value of
    # another field, such as the repository of the run for the one of its head, would
    # take a fork for the repository itself, and no test of a step would notice.
    found = set()
    for job_id, job in workflow_steps.workflow("after-checks.yml")["jobs"].items():
        for step in job.get("steps") or []:
            for name, value in (step.get("env") or {}).items():
                if name in OF_THE_RUN:
                    found.add(name)
                    field = f"github.event.workflow_run.{OF_THE_RUN[name]}"
                    if (job_id, step["name"], name) == COLLECTS_THE_FIXES:
                        # The end of the check of the title starts the job too, on
                        # pull_request_target; the checks that keep fixes run on
                        # pull_request.
                        field = f"{field} == 'pull_request_target' && 'pull_request' || {field}"
                    assert value == f"${{{{ {field} }}}}", (job_id, step["name"], name)
    assert found == set(OF_THE_RUN)


@WITH_JQ
def test_the_flaky_test_bot_fails_at_once_when_github_refuses(tmp_path: Path) -> None:
    refused = "HTTP 403: Resource not accessible by integration\n"
    done = rerun_a_flaky_test(
        tmp_path, Answer("run rerun 5 --failed", err=refused, code=1)
    )

    assert done.returncode == 1
    assert refused in done.stderr
    assert done.called("run rerun") == ["run rerun 5 --failed"]
    assert done.stubbed == []
    assert done.summary == ""


@WITH_JQ
def test_the_flaky_test_bot_leaves_a_run_alone_that_runs_again_already(
    tmp_path: Path,
) -> None:
    # A person or a try before started it again, as in paperless-sync's run
    # 42469117135.
    running = "run 5 cannot be rerun; This workflow is already running\n"
    done = rerun_a_flaky_test(
        tmp_path, Answer("run rerun 5 --failed", err=running, code=1)
    )

    assert done.returncode == 0, done.stderr
    assert done.called("run rerun") == ["run rerun 5 --failed"]
    assert done.summary == "The failed jobs of CI (python) run once more already.\n"
