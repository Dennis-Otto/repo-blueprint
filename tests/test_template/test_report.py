"""Tests of the template: report."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import pytest
import workflow_steps
from shared import (
    load_yaml,
)
from workflow_steps import (
    step_in,
)

from blueprint.coach import PREFIX as COACH_PREFIX
from blueprint.coach import STEP_SUFFIX
from blueprint.github import GitHubError
from blueprint.outage import CHECK_UNAVAILABLE, check_unavailable
from test_template.rendering import (
    CANCELLED,
    EXITED,
    FIRST_ATTEMPT,
    HACS,
    HACS_503,
    HACS_RESET,
    HASSFEST,
    OPEN_ISSUES,
    OUT_OF_TIME,
    RACED,
    REGISTRY_TIMEOUT,
    ROOT,
    STOPPED_BY_THE_CHECK,
    SUMS_UP,
    TIMED_OUT,
    WITH_JQ,
    action,
    after_the_checks_job,
    annotations_of_a_job,
    command,
    explained,
    failed,
    job_of_a_run,
    logged_by_the_runner,
    render,
    run_a_bot_after_the_checks,
    run_after_the_checks,
    validated,
    variants_of_a_run,
    written_by,
)

# An empty cell of the table.
NOTHING = "\N{EN DASH}"


FLAKY_ROWS = [
    "| [`test (3.12)`](https://github.com/o/r/actions/runs/5/job/11) | `Run the tests`"
    " | `tests/test_cards.py::test_board[dark], tests/test_cards.py::test_score`"
    " | `AssertionError: assert 1 == 2` |",
    "| [`e2e (Safari)`](https://github.com/o/r/actions/runs/5/job/13)"
    f" | `Run the browser tests` | {NOTHING} | `{TIMED_OUT}` |",
    "| [`build`](https://github.com/o/r/actions/runs/5/job/15) | `Pull, Build`"
    f" | {NOTHING} | `Error: the image could not be pulled` |",
    "| [`docs`](https://github.com/o/r/actions/runs/5/job/16)"
    f" | `Build the website` | {NOTHING} | `{EXITED}` |",
]


# The report of the run, as its comment on the issue of flaky tests has it.
FLAKY_REPORT = "\n".join(
    [
        "**CI (python)** failed at first and passed when it ran again, on `feature`"
        " at abc1234 ([the run](https://github.com/o/r/actions/runs/5)):",
        "",
        "| Job | Step | Test | Error |",
        "| --- | --- | --- | --- |",
        *FLAKY_ROWS,
    ]
)


# The run in the counts of the issue: when it ended, and its link.
LAST_RUN = "[2026-10-12](https://github.com/o/r/actions/runs/5)"


# The counts of the run: each job with each test that pytest names, the first time.
FLAKY_COUNTS = [
    "| `CI (python) / test (3.12)` | `tests/test_cards.py::test_board[dark]`"
    f" | 1 | {LAST_RUN} |",
    f"| `CI (python) / test (3.12)` | `tests/test_cards.py::test_score` | 1 | {LAST_RUN} |",
    f"| `CI (python) / e2e (Safari)` | {NOTHING} | 1 | {LAST_RUN} |",
    f"| `CI (python) / build` | {NOTHING} | 1 | {LAST_RUN} |",
    f"| `CI (python) / docs` | {NOTHING} | 1 | {LAST_RUN} |",
]


FLAKY_INTRO = (
    "The flaky-test bot counts here every job and test that failed at first and then"
    " passed without a change of the code, and a failure outside the code that came"
    " back for the third time in 7 days, and describes each run in a comment, with the"
    " step, the test and the error that failed. Fix the test or the cause, then close"
    " this issue."
)


# The first sentence of an issue that a bot before #1095 opened, which counted every
# failure as a test.
OLDER_INTRO = (
    "The flaky-test bot counts here every job and test that failed at first and then"
    " passed without a change of the code, and describes each run in a comment, with"
    " the step, the test and the error that failed. Fix the test, then close this issue."
)


# The mark of an issue that the bot opened or judged, which tells a failure of the code
# from one outside it.
FLAKY_MARK = (
    "<!-- The flaky-test bot tells a failure of the code from one outside it. -->"
)


COUNTS_FROM = (
    "<!-- The flaky-test bot rewrites the counts from here to the next comment. -->"
)


COUNTS_UNTIL = "<!-- The end of the counts. -->"


def flaky_counts(*rows: str) -> list[str]:
    """The lines of the counts in the body of the issue of flaky tests, with these rows
    of the table, between the comments of the bot."""
    return [
        COUNTS_FROM,
        "",
        "**How often each job and test flaked**, the latest first:",
        "",
        "| Job | Test | Times | Last run |",
        "| --- | --- | --- | --- |",
        *rows,
        "",
        COUNTS_UNTIL,
    ]


def count_of(job: str, test: str, times: int, run: int, day: int) -> str:
    """A row of the counts: a job and test of CI (python), how often it flaked, and the
    run on that day of October 2026 that it last flaked in."""
    return (
        f"| `CI (python) / {job}` | {f'`{test}`' if test else NOTHING} | {times}"
        f" | [2026-10-{day:02}](https://github.com/o/r/actions/runs/{run}) |"
    )


@WITH_JQ
def test_the_flaky_test_bot_names_the_step_the_test_and_the_error(
    tmp_path: Path,
) -> None:
    calls, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    # The body counts the jobs and tests, and the run gets a comment, as every later
    # one does.
    assert written["issue-create"] == "\n".join(
        [FLAKY_INTRO, "", FLAKY_MARK, "", *flaky_counts(*FLAKY_COUNTS), ""]
    )
    assert any(
        call.startswith("issue create --title Flaky tests --label maintenance ")
        for call in calls
    )
    assert written["issue-comment"] == FLAKY_REPORT
    assert any(
        call.startswith("issue comment https://github.com/o/r/issues/9 --body ")
        for call in calls
    )
    assert "\n".join(FLAKY_ROWS) in summary


def coached_first(*messages: str) -> list[dict[str, str]]:
    """The annotations of a failed job whose step *Explain the failure* added the PR
    coach's explanation of the check, which GitHub happened to list first."""
    return [
        {
            "annotation_level": "failure",
            "title": f"{COACH_PREFIX}The tests",
            "message": "One of the tests failed:\nrun them  with pytest.",
        },
        *annotations_of_a_job(*messages),
    ]


@WITH_JQ
def test_the_flaky_test_bot_names_the_jobs_own_error_before_the_coachs(
    tmp_path: Path,
) -> None:
    # #1065: the row of each job showed the coach's explanation of what the check
    # usually finds, which came first in the list, instead of the error that the job
    # reported or the line of pytest in its log.
    _, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            "repos/o/r/check-runs/11/annotations": coached_first(EXITED),
            "repos/o/r/check-runs/15/annotations": coached_first(
                EXITED, "Error: the image   could not\nbe pulled"
            ),
            "repos/o/r/check-runs/16/annotations": coached_first(EXITED),
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    # The job's own error and the line of pytest win; a job that reported nothing of
    # its own, such as Links, gets the coach's explanation before the exit code.
    assert "\n".join(FLAKY_ROWS[:3]) in summary
    assert (
        "| [`docs`](https://github.com/o/r/actions/runs/5/job/16)"
        f" | `Build the website` | {NOTHING} | `One of the tests failed: run them with"
        " pytest.` |"
    ) in summary


@WITH_JQ
@pytest.mark.parametrize(
    ("gh", "allowed"),
    [("", True), ("2.97.0", True), ("2.96.0", False)],
    ids=["runner", "first-guarded", "older"],
)
def test_the_flaky_test_bot_reads_a_log_with_colors_with_every_gh(
    tmp_path: Path, gh: str, allowed: bool
) -> None:
    # #735: since v2.97.0, gh api fails on a raw answer with terminal escape sequences,
    # such as the colors of a log, without --allow-escape-sequences, which an older gh
    # doesn't know; the report named no test of the logs of the runners.
    calls, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
        FAKE_GH_CLI=gh,
    )

    assert written["issue-comment"] == FLAKY_REPORT
    option = "--allow-escape-sequences " if allowed else ""
    assert f"api {option}repos/o/r/actions/jobs/11/logs" in calls
    assert all(
        ("--allow-escape-sequences" in call) == allowed
        for call in calls
        if call.endswith("/logs")
    )


@WITH_JQ
def test_the_flaky_test_bot_warns_of_a_log_that_it_cannot_read(
    tmp_path: Path,
) -> None:
    # The step went on with an empty log and said nothing of why; now a warning of the
    # run names the job, on one line with its percent sign escaped as %25, which the
    # runner shows as a percent sign again, and the reason of gh, and the row has the
    # error of the job without a test.
    done = run_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11, "test (100 %)", "failure", ("Run the tests", "failure")
                    )
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/jobs/11/logs.error": "gh: Not Found (HTTP 404)\n",
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert (
        "::warning::The log of the job test (100 %25) couldn't be read, so the report"
        " names none of its tests: gh: Not Found (HTTP 404)\n"
    ) in done.stdout
    assert (
        "| [`test (100 %)`](https://github.com/o/r/actions/runs/5/job/11)"
        f" | `Run the tests` | {NOTHING} | `{EXITED}` |"
    ) in done.summary


@WITH_JQ
def test_the_flaky_test_bot_waits_for_one_log_that_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # Each log that GitHub kept failing cost a minute of waits, longer than the job
    # may run with three of them: after the first, the report asks for no more, and
    # its rows name no tests.
    done = run_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(11, "test (3.12)", "failure", ("Run", "failure")),
                    job_of_a_run(12, "test (3.13)", "failure", ("Run", "failure")),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/check-runs/12/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/jobs/11/logs.error": "HTTP 502: Bad Gateway\n",
            "repos/o/r/actions/jobs/12/logs.error": "HTTP 502: Bad Gateway\n",
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        stubs={"sleep": workflow_steps.recording("sleep")},
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 40"]
    assert len(done.called(r".*/jobs/11/logs")) == 4
    assert not done.called(r".*/jobs/12/logs")
    for job in (11, 12):
        assert f"/runs/5/job/{job}) | `Run` | {NOTHING} | `{EXITED}` |" in done.summary


@WITH_JQ
@pytest.mark.parametrize("kind", ["python-package", "home-assistant"])
def test_the_flaky_test_bot_of_a_project_reads_a_log_with_colors(
    projects: Mapping[str, Path], tmp_path: Path, kind: str
) -> None:
    # The workflow of a project is the blueprint's, with the workflows and the marker
    # of the project: its report names the tests of a log with colors as well.
    calls, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        root=projects[kind],
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert written["issue-comment"] == FLAKY_REPORT
    assert "api --allow-escape-sequences repos/o/r/actions/jobs/11/logs" in calls


@WITH_JQ
def test_the_flaky_test_bot_keeps_one_issue(tmp_path: Path) -> None:
    # A person edited the issue in the browser, which ends its lines with CRLF.
    before = [
        OLDER_INTRO,
        "",
        "A note of the maintainer.",
        "",
        *flaky_counts(
            count_of("lint", "tests/test_x.py::test_y", 4, 2, 1),
            count_of("docs", "", 2, 3, 2),
            count_of("test (3.12)", "tests/test_cards.py::test_score", 1, 4, 3),
        ),
        "",
        "And one below.",
    ]
    calls, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [
                {"number": 8, "title": "Flaky tests of the website"},
                {"number": 7, "title": "Flaky tests"},
            ],
            "issue view 7": {"body": "\r\n".join(before)},
            "issue edit 7": "",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "issue-create" not in written
    assert any(call.startswith("issue comment 7 --body ") for call in calls)
    assert written["issue-comment"] == FLAKY_REPORT
    assert any(call.startswith("issue view 7 --json body --jq .body") for call in calls)
    # The jobs and tests of this run count once more and come first, the others keep
    # their counts below them, and the rest of the body stays as it was, but for the
    # first sentence and the mark of the bot that tells a failure outside the code.
    assert written["issue-edit"] == "\n".join(
        [
            FLAKY_INTRO,
            *before[1:4],
            FLAKY_MARK,
            "",
            *flaky_counts(
                FLAKY_COUNTS[0],
                FLAKY_COUNTS[1].replace(" | 1 | ", " | 2 | "),
                *FLAKY_COUNTS[2:4],
                FLAKY_COUNTS[4].replace(" | 1 | ", " | 3 | "),
                count_of("lint", "tests/test_x.py::test_y", 4, 2, 1),
            ),
            "",
            "And one below.",
            "",
        ]
    )
    # The comment comes first: a body that GitHub refused would lose no run.
    edits = [index for index, call in enumerate(calls) if call.startswith("issue ")]
    assert [calls[index].split()[1] for index in edits] == ["comment", "view", "edit"]


@WITH_JQ
def test_the_flaky_test_bot_adds_the_counts_to_an_issue_that_has_none(
    tmp_path: Path,
) -> None:
    # An issue that the bot opened before it counted: the counts start with this run.
    before = (
        "The flaky-test bot lists here every job that failed and then passed without a"
        " change of the code.\n\n| Job | Step | Test | Error |\n| --- | --- | --- | --- |"
        "\n| [`lint`](https://github.com/o/r/actions/runs/2/job/3) | `Run`"
        f" | {NOTHING} | {NOTHING} |"
    )
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [{"number": 7, "title": "Flaky tests"}],
            "issue view 7": {"body": before},
            "issue edit 7": "",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert written["issue-edit"] == "\n".join(
        [before, "", FLAKY_MARK, "", *flaky_counts(*FLAKY_COUNTS), ""]
    )


@WITH_JQ
def test_the_flaky_test_bot_keeps_the_text_of_a_body_without_the_end_of_the_counts(
    tmp_path: Path,
) -> None:
    # A person deleted the end comment: their text below the table stays.
    lint = count_of("lint", "tests/test_x.py::test_y", 4, 2, 1)
    before = [
        OLDER_INTRO,
        "",
        *flaky_counts(lint)[:-1],
        "A note of the maintainer, where the end was.",
    ]
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [{"number": 7, "title": "Flaky tests"}],
            "issue view 7": {"body": "\n".join(before)},
            "issue edit 7": "",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert written["issue-edit"] == "\n".join(
        [
            FLAKY_INTRO,
            "",
            FLAKY_MARK,
            "",
            *flaky_counts(*FLAKY_COUNTS, lint),
            "A note of the maintainer, where the end was.",
            "",
        ]
    )


@WITH_JQ
def test_the_flaky_test_bot_keeps_the_hundred_latest_counts(tmp_path: Path) -> None:
    # A body of an issue holds 65,536 characters at most.
    older = [count_of(f"job {number}", "", 1, number, 1) for number in range(100)]
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            **FIRST_ATTEMPT,
            OPEN_ISSUES: [{"number": 7, "title": "Flaky tests"}],
            "issue view 7": {
                "body": "\n".join(
                    [FLAKY_INTRO, "", FLAKY_MARK, "", *flaky_counts(*older)]
                )
            },
            "issue edit 7": "",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert written["issue-edit"] == "\n".join(
        [
            FLAKY_INTRO,
            "",
            FLAKY_MARK,
            "",
            *flaky_counts(*FLAKY_COUNTS, *older[:95]),
            "",
        ]
    )


def only_looked_for_the_issue(calls: list[str]) -> bool:
    """Whether gh did nothing with an issue but look for that of flaky tests, which a
    run without a row of its own does, in case an issue holds only failures outside
    the code."""
    return any(f" {OPEN_ISSUES} " in call for call in calls) and not any(
        call.startswith("issue ") for call in calls
    )


@WITH_JQ
@pytest.mark.parametrize("attempt", [2, 3])
def test_the_flaky_test_bot_counts_the_first_try_of_a_run_of_a_fork(
    tmp_path: Path, attempt: int
) -> None:
    # GitHub held the run at its first attempt, and a person approved it: the second is
    # its first try, which failed only when it needed a third.
    done = run_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "action_required"},
            "repos/o/r/actions/runs/5/attempts/2": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/2/jobs": {
                "jobs": [
                    job_of_a_run(11, "test (3.12)", "failure", ("Test", "failure"))
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/jobs/11/logs": "",
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
        ATTEMPT=str(attempt),
        HEAD_REPO="fork/r",
    )

    assert done.returncode == 0, done.stderr
    assert bool(done.called("issue create")) == (attempt == 3)
    if attempt == 2:
        assert done.summary == (
            "CI (python) passed at its first try, which a person approved; nothing to "
            "report.\n"
        )
        assert len(done.commands) == 1


@WITH_JQ
def test_the_flaky_test_bot_reports_no_run_that_a_newer_one_cancelled(
    tmp_path: Path,
) -> None:
    # The bot for cancelled checks started it again: no test failed.
    calls, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11, "test (3.12)", "cancelled", ("Run the tests", "cancelled")
                    ),
                    job_of_a_run(
                        12, "test (3.13)", "cancelled", ("Run the tests", "cancelled")
                    ),
                ]
            },
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "cancelled"},
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(RACED),
            "repos/o/r/check-runs/12/annotations": annotations_of_a_job(RACED),
            OPEN_ISSUES: [],
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "nothing to report" in summary
    assert not written
    assert only_looked_for_the_issue(calls)


@WITH_JQ
@pytest.mark.parametrize("leg", ["cancelled", "failure"])
@pytest.mark.parametrize(
    "messages", [(RACED, CANCELLED), (CANCELLED,)], ids=["raced", "by a person"]
)
def test_the_flaky_test_bot_reports_no_job_that_failed_because_others_were_cancelled(
    tmp_path: Path, leg: str, messages: tuple[str, ...]
) -> None:
    # The bot for cancelled checks or a person started a cancelled run of Variants
    # again, and it passed: the job that waits for the legs failed in no test.
    calls, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "cancelled"},
            **variants_of_a_run(
                "repos/o/r/actions/runs/5/attempts/1/jobs", leg, messages, 11
            ),
            OPEN_ISSUES: [],
        },
        NAME="Variants",
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "nothing to report" in summary
    assert not written
    assert only_looked_for_the_issue(calls)
    assert not any("/logs" in call for call in calls)


@WITH_JQ
def test_the_flaky_test_bot_reports_the_job_of_a_cancelled_run_that_ran_out_of_time(
    tmp_path: Path,
) -> None:
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "cancelled"},
            **variants_of_a_run(
                "repos/o/r/actions/runs/5/attempts/1/jobs",
                "success",
                (TIMED_OUT, CANCELLED),
                11,
            ),
            OPEN_ISSUES: [],
        },
        NAME="Variants",
        URL="https://github.com/o/r/actions/runs/5",
    )

    # Not the job that waits for the legs.
    assert [
        line for line in written["issue-comment"].splitlines() if line.startswith("| [")
    ] == [
        "| [`update (generic)`](https://github.com/o/r/actions/runs/5/job/12)"
        f" | `Update the project` | {NOTHING} | `{TIMED_OUT}` |"
    ]
    assert (
        f"| `Variants / update (generic)` | {NOTHING} | 1 | {LAST_RUN} |"
        in written["issue-create"].splitlines()
    )


# The steps of a job that ran out of time after each of them had passed, as the job
# 131918438997 of Dennis-Otto/issue-assistant on the preview runner
# ubuntu-24.04-firewall: its runner never reported that the job ended.
EVERY_STEP_PASSED = (
    ("Set up job", "success"),
    ("Make sure that the network block holds", "success"),
    ("Run actions/checkout", "skipped"),
    ("Complete job", "success"),
)


# The section of the summary with the jobs that failed outside the code.
OUTSIDE = "### Outside the code"


def logged(*lines: str) -> str:
    """A log of a job as GitHub gives it, with a timestamp before each line."""
    return "".join(
        f"2026-11-22T08:52:{index % 60:02}.0000000Z {line}\n"
        for index, line in enumerate(lines)
    )


# The runner's last line, after a job that ended in time or hung after its work.
CLEANUP = "Cleaning up orphan processes"


UPLOAD_ACTION = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"


LOST = (
    "Failed to CreateArtifact: Unable to make request: ETIMEDOUT If you are using"
    " self-hosted runners, please make sure your runner has access to all GitHub"
    " endpoints: https://docs.github.com/en/actions/hosting-your-own-runners"
)


# The section of the step Explain the failure, which follows every failure.
COACHED = command(
    "script=.github/blueprint.py",
    '[[ -f "$script" ]] || script=blueprint.py',
    'python3 "$script" coach explain "$CHECK"',
    printed=(
        "PR coach: The checks of scripts/check.sh",
        "##[error]One of the checks of `scripts/check.sh` failed, such as the format,"
        " the lint or the types of the code",
    ),
)


# The log of the job check (python) of run 45004845410 of Dennis-Otto/repo-blueprint,
# cut to the runner's lines: scripts/check.sh passed, and the upload of the coverage
# report timed out (#1090).
UPLOAD_LOST = [
    *action("step-security/harden-runner@1d88384fd173af6ecb012dfd0264a306b711241a"),
    *action("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
    *command(
        "uv pip install --system --require-hashes -r requirements-dev.txt",
        printed=("Installed 120 packages",),
    ),
    *command("bash scripts/check.sh", printed=("All checks passed!",)),
    *command(
        'coverage report --format=markdown >> "$GITHUB_STEP_SUMMARY"',
        'coverage xml -o "$RUNNER_TEMP/coverage.xml"',
        printed=("Wrote XML report to /home/runner/work/_temp/coverage.xml",),
    ),
    *action(
        UPLOAD_ACTION,
        "With the provided path, there will be 1 file uploaded",
        "##[error]Failed to CreateArtifact: Unable to make request: ETIMEDOUT",
        "If you are using self-hosted runners, please make sure your runner has access",
    ),
    *command(
        "# The head of the pull request, onto which the bot commits, not its merge",
        printed=("395 files left unchanged",),
    ),
    *action(UPLOAD_ACTION, "No files were found with the provided path"),
    *COACHED,
    "Post job cleanup.",
    "[command]/usr/bin/git version",
    "Post job cleanup.",
    "[harden-runner] post-step",
]


# Its annotations: the PR coach's explanation of the check, a warning of a page of the
# repository, and the error of the upload.
UPLOAD_LOST_ANNOTATIONS = [
    {
        "annotation_level": "failure",
        "title": f"{COACH_PREFIX}The checks of scripts/check.sh",
        "path": ".github",
        "message": "One of the checks of `scripts/check.sh` failed.",
    },
    {
        "annotation_level": "warning",
        "title": "Pages in one column",
        "path": "docs/decisions/README.md",
        "message": "a cell of a Markdown table with 52 words, more than 30",
    },
    {"annotation_level": "failure", "title": "", "path": ".github", "message": LOST},
]


# The time ran out in a command of the tests, as in Dennis-Otto/issue-assistant#516.
CANCELLED_IN_THE_TESTS = logged(
    *action("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
    *command("bash scripts/check.sh", printed=("tests ......  [ 96%]",)),
    "##[error]The operation was canceled.",
    *COACHED,
    "Post job cleanup.",
    CLEANUP,
)


def report_of_one_job(
    tmp_path: Path,
    job: dict[str, object],
    annotations: list[dict[str, str]],
    log: str | None,
    **answers: object,
) -> workflow_steps.StepResult:
    """Runs the report for a run whose only job that failed at first is this one, job
    11 of CI (python), with these annotations and this log; None is a log that GitHub
    no longer has. No issue is open, unless the answers open one."""
    return report_of_jobs(tmp_path, job, annotations, log, answers)


def report_of_jobs(
    tmp_path: Path,
    job: dict[str, object],
    annotations: list[dict[str, str]],
    log: str | None,
    answers: Mapping[str, object],
    *,
    jobs: Sequence[dict[str, object]] = (),
    stubs: Mapping[str, str] | None = None,
    variables: Mapping[str, str] | None = None,
) -> workflow_steps.StepResult:
    """The report of report_of_one_job, with the other jobs that failed in the
    attempt, these stubs of commands and these variables of the step."""
    logs: dict[str, object] = (
        {"repos/o/r/actions/jobs/11/logs.error": "HTTP 404: Not Found"}
        if log is None
        else {"repos/o/r/actions/jobs/11/logs": log}
    )
    done = run_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {"jobs": [job, *jobs]},
            "repos/o/r/check-runs/11/annotations": annotations,
            **logs,
            "repos/o/r/actions/workflows/3/runs": {"workflow_runs": []},
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
            **answers,
        },
        stubs,
        env={"URL": "https://github.com/o/r/actions/runs/5", **(variables or {})},
    )
    assert done.returncode == 0, done.stderr
    return done


SETUP_UV = "astral-sh/setup-uv@68559e99cc807c1eb7e9238fd43a15bba460eec2"


# The pull of an image that Docker Hub answered with a 502, in the end-to-end tests of
# job 155705718007 of Dennis-Otto/paperless-sync (#683 there).
BAD_GATEWAY = (
    "unknown: failed to copy: httpReadSeeker: failed open: unexpected status from GET"
    " request to https://registry-1.docker.io/v2/library/nextcloud/blobs/sha256:8f20"
    "68e16f5d3870b8256b9747b22d1b3fe982be961fc23d07280608a7c48d03: 502 Bad Gateway."
)


E2E = "bash tests/e2e/run-all.sh"


# What the bot adds to the place of a command whose registry or host failed.
NETWORKED = ", where a registry or a host of the network failed"


CHECKOUT_ACTION = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"


# The frameworks whose tests blueprint/annotate.py names in the title of an annotation.
FRAMEWORKS = ("pytest", "PHPUnit", "Node test")


# What docker and curl print when a registry or a host of the network failed, besides
# the words of the jobs below.
FAILED_NETWORK = {
    "status of a registry": "Error response from daemon: received unexpected HTTP"
    " status: 503 Service Unavailable",
    "handshake": 'Error response from daemon: Get "https://registry-1.docker.io/v2/":'
    " net/http: TLS handshake timeout",
    "unknown host": "curl: (6) Could not resolve host: download.nextcloud.com",
}


@WITH_JQ
@pytest.mark.parametrize(
    ("steps", "annotations", "log", "where"),
    [
        # The upload of the coverage report timed out after scripts/check.sh passed,
        # as in #1090.
        (
            ("Keep the coverage report",),
            UPLOAD_LOST_ANNOTATIONS,
            logged(*UPLOAD_LOST, CLEANUP),
            f"Run {UPLOAD_ACTION}",
        ),
        # A download of an artifact.
        (
            ("Take the website",),
            failed(
                "Unable to download artifact(s): Unable to make request: ECONNRESET"
            ),
            logged(
                *action(CHECKOUT_ACTION),
                *action(
                    "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
                    "##[error]Unable to download artifact(s): Unable to make request:"
                    " ECONNRESET",
                ),
                CLEANUP,
            ),
            "Run actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
        ),
        # A runner that hung after the work of the job, which shows none of its steps.
        (
            (),
            failed(OUT_OF_TIME),
            logged(*command("bash scripts/check.sh"), "All checks passed!", CLEANUP),
            "the runner, after the work of the job",
        ),
        # The same job, whose log GitHub no longer has.
        ((), failed(OUT_OF_TIME), None, "the runner, which left no log"),
        # A checkout that failed, and the PR coach's copy of a project that exits
        # without blueprint.py.
        (
            ("Run actions/checkout@v7",),
            failed(
                "The process '/usr/bin/git' failed with exit code 128",
                "Process completed with exit code 2.",
            ),
            logged(
                *action(
                    CHECKOUT_ACTION,
                    "##[error]The process '/usr/bin/git' failed with exit code 128",
                ),
                *command(
                    'python3 .github/blueprint.py coach explain "$CHECK"',
                    printed=(
                        "python3: can't open file '.github/blueprint.py'",
                        "##[error]Process completed with exit code 2.",
                    ),
                ),
                CLEANUP,
            ),
            f"Run {CHECKOUT_ACTION}",
        ),
        # The set-up of uv, with its log and without.
        (
            (f"Run {SETUP_UV}",),
            failed("Failed to download uv: ETIMEDOUT"),
            logged(
                *action(CHECKOUT_ACTION),
                *action(SETUP_UV, "##[error]Failed to download uv: ETIMEDOUT"),
                *COACHED,
                CLEANUP,
            ),
            f"Run {SETUP_UV}",
        ),
        (
            (f"Run {SETUP_UV}",),
            failed("Failed to download uv: ETIMEDOUT"),
            None,
            f"Run {SETUP_UV}",
        ),
        # A post step, after the last command.
        (
            (f"Post Run {SETUP_UV}",),
            failed("Failed to save the cache: ECONNRESET"),
            logged(
                *command("bash scripts/check.sh", printed=("All checks passed!",)),
                "Post job cleanup.",
                "##[error]Failed to save the cache: ECONNRESET",
                CLEANUP,
            ),
            "Post job cleanup",
        ),
        # #683 of paperless-sync: Docker Hub answered the pull of an image in the
        # end-to-end tests with a 502, and a later step summed up their errors.
        (
            ("Run the end-to-end tests",),
            failed(
                "The end-to-end tests failed against Nextcloud 34.",
                BAD_GATEWAY,
                EXITED,
            ),
            logged(
                *action(CHECKOUT_ACTION),
                *command(
                    E2E,
                    printed=(
                        "== Nextcloud 34",
                        BAD_GATEWAY,
                        "##[error]The end-to-end tests failed against Nextcloud 34.",
                        f"##[error]{EXITED}",
                    ),
                ),
                *command(
                    'python3 tests/e2e/failure.py "$E2E_ARTIFACTS"',
                    printed=(f"##[error]{BAD_GATEWAY}",),
                ),
                *COACHED,
                CLEANUP,
            ),
            f"Run {E2E}{NETWORKED}",
        ),
        # #586 of paperless-unified-search: the canary couldn't reach nextcloud.com.
        (
            ("Run the end-to-end tests against the coming Nextcloud",),
            failed("Process completed with exit code 28."),
            logged(
                *command(
                    "bash tests/e2e/canary.sh",
                    printed=(
                        "curl: (28) Failed to connect to nextcloud.com port 443 after"
                        " 133030 ms: Couldn't connect to server",
                        "##[error]Process completed with exit code 28.",
                    ),
                ),
                *COACHED,
                CLEANUP,
            ),
            f"Run bash tests/e2e/canary.sh{NETWORKED}",
        ),
        # The rate limit of Docker Hub, in a command that ran out of time.
        (
            ("Pull the images",),
            failed("The operation was canceled."),
            logged(
                *command(
                    "docker compose pull",
                    printed=(
                        "Error response from daemon: toomanyrequests: You have"
                        " reached your unauthenticated pull rate limit.",
                        "##[error]The operation was canceled.",
                    ),
                ),
                CLEANUP,
            ),
            f"Run docker compose pull{NETWORKED}",
        ),
        *(
            (
                ("Run the end-to-end tests",),
                failed(EXITED),
                logged(
                    *command(E2E, printed=(words, f"##[error]{EXITED}")),
                    *COACHED,
                    CLEANUP,
                ),
                f"Run {E2E}{NETWORKED}",
            )
            for words in FAILED_NETWORK.values()
        ),
    ],
    ids=[
        "upload",
        "download",
        "hung",
        "hung without a log",
        "checkout",
        "setup-uv",
        "setup-uv without a log",
        "post step",
        "registry",
        "host",
        "rate limit",
        *FAILED_NETWORK,
    ],
)
def test_the_flaky_test_bot_reports_no_job_that_failed_outside_the_code(
    tmp_path: Path,
    steps: tuple[str, ...],
    annotations: list[dict[str, str]],
    log: str | None,
    where: str,
) -> None:
    # #1095: a job that failed outside the code, which nothing in the repository can
    # fix, opened the issue of flaky tests, as #1090 did for a timeout of GitHub's
    # artifact service.
    conclusion = "cancelled" if annotations == failed(OUT_OF_TIME) else "failure"
    job = job_of_a_run(11, "check (python)", conclusion)
    job["steps"] = [{"name": step, "conclusion": "failure"} for step in steps]
    done = report_of_one_job(tmp_path, job, annotations, log)

    assert "nothing to report" in done.summary
    assert not written_by(done)
    assert only_looked_for_the_issue(done.commands)
    assert (
        f"::notice::The job check (python) failed outside the code, in {where}, and"
        " passed when it ran again"
    ) in done.stdout
    lines = done.summary.splitlines()
    at = lines.index(OUTSIDE)
    assert lines[at + 4 : at + 6] == [
        "| Job | Step | Where it broke | Error |",
        "| --- | --- | --- | --- |",
    ]
    assert lines[at + 6].startswith(
        "| [`check (python)`](https://github.com/o/r/actions/runs/5/job/11) | "
    )
    assert f"| `{where}` |" in lines[at + 6]
    # It looked back over the runs of the week before, which had no such job.
    assert any(
        call.startswith(
            "api --method GET repos/o/r/actions/workflows/3/runs"
            " -f created=>=2026-10-05T09:20:00Z -f status=success -f per_page=100"
            " -f page=1 "
        )
        for call in done.commands
    )


@WITH_JQ
@pytest.mark.parametrize(
    ("steps", "annotations", "log"),
    [
        # A command of the job exited, besides the upload that failed.
        (
            ("Run the checks", "Keep the coverage report"),
            [*UPLOAD_LOST_ANNOTATIONS, *failed(EXITED)],
            logged(
                *command("bash scripts/check.sh", printed=(f"##[error]{EXITED}",)),
                *action(UPLOAD_ACTION, f"##[error]{LOST}"),
                *COACHED,
                CLEANUP,
            ),
        ),
        # A test failed next to the upload.
        (
            ("Keep the coverage report",),
            [
                *UPLOAD_LOST_ANNOTATIONS,
                {
                    "annotation_level": "failure",
                    "title": "pytest: tests/test_a.py::test_one",
                    "path": "tests/test_a.py",
                    "message": "AssertionError: no",
                },
            ],
            logged(*UPLOAD_LOST, CLEANUP),
        ),
        # A test whose report names no file of the repository, by the title that
        # blueprint/annotate.py gives the tests of each framework.
        *(
            (
                ("Keep the coverage report",),
                [
                    *UPLOAD_LOST_ANNOTATIONS,
                    {
                        "annotation_level": "failure",
                        "title": f"{framework}: keeps the score",
                        "path": ".github",
                        "message": "2 is not 3",
                    },
                ],
                logged(*UPLOAD_LOST, CLEANUP),
            )
            for framework in FRAMEWORKS
        ),
        # A step of scripts/check.sh stopped, which the PR coach names in a notice.
        (
            ("Keep the coverage report",),
            [
                *UPLOAD_LOST_ANNOTATIONS,
                {
                    "annotation_level": "notice",
                    "title": f"{COACH_PREFIX}Tests, with every line and branch"
                    f" covered{STEP_SUFFIX}",
                    "path": ".github",
                    "message": "A test failed.",
                },
            ],
            logged(*UPLOAD_LOST, CLEANUP),
        ),
        # A finding at a file of the repository.
        (
            ("Lint the Markdown",),
            [
                {
                    "annotation_level": "failure",
                    "title": "MD013",
                    "path": "README.md",
                    "message": "Line length",
                }
            ],
            None,
        ),
        # The time ran out in a command of the tests.
        ((), failed(OUT_OF_TIME), CANCELLED_IN_THE_TESTS),
        # A local action, one of the repository itself, and a container.
        (
            ("Run the end-to-end tests",),
            failed("The demo didn't start"),
            logged(
                *action("./.github/actions/e2e", "##[error]The demo didn't start"),
                CLEANUP,
            ),
        ),
        (
            ("Run the end-to-end tests",),
            failed("The demo didn't start"),
            logged(
                *action(
                    "o/r/.github/actions/e2e@main", "##[error]The demo didn't start"
                ),
                CLEANUP,
            ),
        ),
        (
            ("Run the end-to-end tests",),
            failed("The demo didn't start"),
            logged(
                *action("docker://alpine:3.22", "##[error]The demo didn't start"),
                CLEANUP,
            ),
        ),
        # A named step, without a log.
        (("Keep the coverage report",), failed(LOST), None),
        # A job out of time whose log GitHub no longer has, with an error of its own.
        ((), failed(OUT_OF_TIME, "3 of the tests failed"), None),
        # A log without an error that doesn't end in the runner's cleanup: the runner
        # was lost in the middle of a test.
        (
            (),
            failed(OUT_OF_TIME),
            logged(*command("bash scripts/check.sh"), "tests .."),
        ),
        # An end-to-end test that exited, which names no test.
        (
            ("Run the browser tests",),
            failed(EXITED),
            logged(
                *command(
                    "bash tests/e2e/browser.sh",
                    printed=("Open the board", f"##[error]{EXITED}"),
                ),
                *COACHED,
                CLEANUP,
            ),
        ),
        # A command that couldn't reach a host of its own, without a domain: the
        # container of the job or localhost.
        (
            ("Run the end-to-end tests",),
            failed(EXITED),
            logged(
                *command(
                    E2E,
                    printed=(
                        "curl: (7) Failed to connect to nextcloud port 80 after 0 ms:"
                        " Couldn't connect to server",
                        "curl: (7) Failed to connect to localhost port 8080 after"
                        " 2 ms: Couldn't connect to server",
                        "curl: (7) Failed to connect to 127.0.0.1 port 8080 after"
                        " 2 ms: Couldn't connect to server",
                        f"##[error]{EXITED}",
                    ),
                ),
                *COACHED,
                CLEANUP,
            ),
        ),
        # A registry that failed in a step before, which tried again and passed, and
        # a command after it that exited.
        (
            ("Run the end-to-end tests",),
            failed(EXITED),
            logged(
                *command("docker compose pull", printed=(BAD_GATEWAY, "Pulled")),
                *command(E2E, printed=("== Nextcloud 34", f"##[error]{EXITED}")),
                *COACHED,
                CLEANUP,
            ),
        ),
        # The words of a registry that the command itself echoes in its group.
        (
            ("Run the end-to-end tests",),
            failed(EXITED),
            logged(
                *command(f"echo '{BAD_GATEWAY}'", printed=(f"##[error]{EXITED}",)),
                *COACHED,
                CLEANUP,
            ),
        ),
    ],
    ids=[
        "exited",
        "test",
        *(f"{framework} without a file" for framework in FRAMEWORKS),
        "step of check.sh",
        "finding",
        "cancelled in a command",
        "local action",
        "own action",
        "container",
        "named step without a log",
        "out of time after an error without a log",
        "lost runner",
        "end-to-end test",
        "own host",
        "registry before",
        "registry in the command",
    ],
)
def test_the_flaky_test_bot_reports_a_job_that_failed_in_the_code(
    tmp_path: Path,
    steps: tuple[str, ...],
    annotations: list[dict[str, str]],
    log: str | None,
) -> None:
    # A failure of the code keeps its row, also when an upload failed next to it.
    conclusion = "cancelled" if failed(OUT_OF_TIME)[0] in annotations else "failure"
    job = job_of_a_run(11, "check (python)", conclusion)
    job["steps"] = [{"name": step, "conclusion": "failure"} for step in steps]
    done = report_of_one_job(tmp_path, job, annotations, log)

    rows = [
        line
        for line in written_by(done)["issue-comment"].splitlines()
        if line.startswith("| [")
    ]
    assert len(rows) == 1
    assert rows[0].startswith(
        "| [`check (python)`](https://github.com/o/r/actions/runs/5/job/11) | "
    )
    assert OUTSIDE not in done.summary
    # Only a failure outside the code looks back.
    assert not any("/workflows/3/runs" in call for call in done.commands)


def run_of_the_week(
    number: int, created: str, *jobs: dict[str, object], first: str = "failure"
) -> dict[str, object]:
    """A run of the workflow in the week before that passed at its second attempt, with
    the jobs of its first attempt, which ended with first, as the answers of the API."""
    return {
        f"repos/o/r/actions/runs/{number}/attempts/1": {"conclusion": first},
        f"repos/o/r/actions/runs/{number}/attempts/1/jobs": {"jobs": list(jobs)},
        "run": {"id": number, "run_attempt": 2, "created_at": created},
    }


def week_of(*runs: dict[str, object]) -> dict[str, object]:
    """The answers of the runs of the workflow of the week before: these, the run
    itself, and one that passed at its first attempt."""
    answers: dict[str, object] = {}
    listed: list[object] = [
        {"id": 5, "run_attempt": 2, "created_at": "2026-10-12T09:00:00Z"},
        {"id": 40, "run_attempt": 1, "created_at": "2026-10-11T09:00:00Z"},
    ]
    for run in runs:
        listed.append(run["run"])
        answers.update({key: value for key, value in run.items() if key != "run"})
    return {"repos/o/r/actions/workflows/3/runs": {"workflow_runs": listed}, **answers}


def lost_upload(
    number: int, name: str = "check (node)", **kind: str
) -> dict[str, object]:
    """A job of a first attempt whose upload of the coverage report failed."""
    job = job_of_a_run(number, name, kind.get("conclusion", "failure"))
    job["steps"] = [{"name": "Keep the coverage report", "conclusion": "failure"}]
    return job


@WITH_JQ
@pytest.mark.parametrize(
    ("runs", "row"),
    [
        # Two runs before, one of another value of the matrix: the third time.
        (
            (
                run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),
                run_of_the_week(
                    32, "2026-10-06T08:00:00Z", lost_upload(320, "check (python)")
                ),
            ),
            True,
        ),
        # One run only.
        ((run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),), False),
        # Another job, and a run of 8 days before.
        (
            (
                run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310, "lint")),
                run_of_the_week(32, "2026-10-04T08:00:00Z", lost_upload(320)),
                run_of_the_week(33, "2026-10-10T08:00:00Z", lost_upload(330)),
            ),
            False,
        ),
        # A first attempt that a newer run cancelled as a whole.
        (
            (
                run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),
                run_of_the_week(
                    32, "2026-10-10T08:00:00Z", lost_upload(320), first="cancelled"
                ),
            ),
            False,
        ),
        # A job that was cancelled without its time limit.
        (
            (
                run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),
                run_of_the_week(
                    32,
                    "2026-10-10T08:00:00Z",
                    lost_upload(320, conclusion="cancelled"),
                ),
            ),
            False,
        ),
    ],
    ids=[
        "third time",
        "second time",
        "other job or older",
        "cancelled run",
        "cancelled job",
    ],
)
def test_the_flaky_test_bot_reports_a_failure_outside_the_code_that_keeps_coming_back(
    tmp_path: Path, runs: tuple[dict[str, object], ...], row: bool
) -> None:
    # A cause outside the code that stays, such as a mirror that fails or a pin that
    # expired, is the maintainer's to fix after all.
    job = lost_upload(11, "check (python)")
    done = report_of_one_job(
        tmp_path,
        job,
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        **week_of(*runs),
        **{"repos/o/r/check-runs/320/annotations": failed(CANCELLED)},
    )

    written = written_by(done)
    if not row:
        assert not written
        assert OUTSIDE in done.summary
        return
    assert [
        line for line in written["issue-comment"].splitlines() if line.startswith("| [")
    ] == [
        "| [`check (python)`](https://github.com/o/r/actions/runs/5/job/11)"
        " | `Keep the coverage report` | `outside the code`"
        f" | `{LOST[:149]}\N{HORIZONTAL ELLIPSIS}` |"
    ]
    assert (
        "**Outside the code, for the third time in 7 days at least:**"
        " `check (python)` (3 runs)."
    ) in written["issue-comment"]
    assert (
        f"| `CI (python) / check (python)` | `outside the code` | 1 | {LAST_RUN} |"
        in written["issue-create"].splitlines()
    )
    assert OUTSIDE not in done.summary


@WITH_JQ
def test_the_flaky_test_bot_looks_back_over_a_thousand_runs_at_most(
    tmp_path: Path,
) -> None:
    # The report has five minutes.
    page = [
        {"id": 100 + number, "run_attempt": 1, "created_at": "2026-10-11T08:00:00Z"}
        for number in range(100)
    ]
    done = report_of_one_job(
        tmp_path,
        lost_upload(11, "check (python)"),
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        **{"repos/o/r/actions/workflows/3/runs": {"workflow_runs": page}},
    )

    pages = [call for call in done.commands if "/workflows/3/runs" in call]
    assert [re.findall(r"-f page=(\d+)", call)[0] for call in pages] == [
        str(number) for number in range(1, 11)
    ]
    assert (
        "The runs before reached back only to 2026-10-11T08:00:00Z, 1,000 runs."
        in done.summary
    )


# Waits of the step, such as those of tried between the tries of a call of gh, pass at
# once.
NO_WAIT = {"sleep": ""}


@WITH_JQ
def test_the_flaky_test_bot_stops_looking_back_when_github_keeps_failing(
    tmp_path: Path,
) -> None:
    # Each run of a later attempt would wait 70 seconds for GitHub, and the job has 5
    # minutes: its report would be lost without a word (#1110).
    week = week_of(
        *(
            run_of_the_week(
                30 + number, f"2026-10-11T0{number}:00:00Z", lost_upload(300)
            )
            for number in range(1, 6)
        )
    )
    for number in range(31, 36):
        key = f"repos/o/r/actions/runs/{number}/attempts/1"
        del week[key]
        week[f"{key}.error"] = "HTTP 502: Bad Gateway"
    done = report_of_jobs(
        tmp_path,
        lost_upload(11, "check (python)"),
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        week,
        stubs=NO_WAIT,
    )

    asked = {
        call.split("/attempts/")[0]
        for call in done.commands
        if re.search(r"actions/runs/3\d/attempts/1 ", call)
    }
    assert asked == {"api repos/o/r/actions/runs/31"}
    assert (
        "::warning::The runs of the 7 days before couldn't be read, so a failure outside"
        " the code counts only as far as they were: HTTP 502: Bad Gateway"
    ) in done.stdout.splitlines()
    # It counts as far as it got, and says so.
    assert OUTSIDE in done.summary
    assert (
        "The runs before reached back only to 2026-10-12T09:20:00Z, as GitHub kept"
        " failing." in done.summary
    )
    assert not written_by(done)


@WITH_JQ
def test_the_flaky_test_bot_stops_looking_back_when_github_keeps_failing_a_job(
    tmp_path: Path,
) -> None:
    # The annotations of a job that was cancelled tell its time limit, and GitHub keeps
    # failing them: the bot asks about no more, and still counts a run that failed,
    # which needs no question.
    week = week_of(
        run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),
        run_of_the_week(
            32, "2026-10-10T08:00:00Z", lost_upload(320, conclusion="cancelled")
        ),
        run_of_the_week(
            33, "2026-10-09T08:00:00Z", lost_upload(330, conclusion="cancelled")
        ),
        run_of_the_week(34, "2026-10-08T08:00:00Z", lost_upload(340)),
    )
    done = report_of_jobs(
        tmp_path,
        lost_upload(11, "check (python)"),
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        {
            **week,
            "repos/o/r/check-runs/320/annotations.error": "HTTP 503: Unavailable",
            "repos/o/r/check-runs/330/annotations": failed(TIMED_OUT),
        },
        stubs=NO_WAIT,
    )

    assert done.called(r"api repos/o/r/check-runs/320/annotations")
    assert not done.called(r"api repos/o/r/check-runs/330/annotations")
    assert "::warning::The runs of the 7 days before couldn't be read" in done.stdout
    # This run, 31 and 34: the failure came back for the third time.
    assert "`check (python)` (3 runs)" in written_by(done)["issue-comment"]


@WITH_JQ
def test_the_flaky_test_bot_stops_looking_back_when_its_time_is_up(
    tmp_path: Path,
) -> None:
    done = report_of_jobs(
        tmp_path,
        lost_upload(11, "check (python)"),
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        week_of(
            run_of_the_week(31, "2026-10-11T08:00:00Z", lost_upload(310)),
            run_of_the_week(32, "2026-10-10T08:00:00Z", lost_upload(320)),
        ),
        variables={"LOOK_BACK_TIME": "0"},
    )

    assert not done.called(r"api repos/o/r/actions/runs/3\d/attempts/1")
    assert (
        "The runs before reached back only to 2026-10-12T09:20:00Z, as its time of 0"
        " seconds was up." in done.summary
    )
    # Without the runs before, the failure outside the code counts as its first time.
    assert not written_by(done)


def test_the_flaky_test_bot_has_time_for_the_runs_before() -> None:
    # About 2.4 seconds for each run of a later attempt while GitHub answers: 50 runs,
    # within the 5 minutes of the job.
    report = after_the_checks_job("report")
    step = step_in(
        report, "Add the jobs that failed at first to the issue of flaky tests"
    )
    assert step["env"]["LOOK_BACK_TIME"] == "120"
    assert report["timeout-minutes"] == 5
    assert report["permissions"]["contents"] == "read"


# yq of the runner, which turns the file of a workflow into JSON: here with PyYAML, as
# Windows has no yq; the test of the step below checks the real one where it is.
YQ = (
    'exec "$FAKE_GH_PYTHON" -c \'import json, sys, yaml; print(json.dumps(yaml.load('
    'open(sys.argv[-1], encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader",'
    ' yaml.SafeLoader)).get("jobs") or {}))\' "$@"\n'
)


# A workflow whose gate e2e only sums up its shards, as the Docker E2E of
# homedarts-for-autodarts does.
GATED = """name: E2E
on: pull_request
jobs:
  browser:
    name: browser (${{ matrix.shard }})
    strategy:
      matrix:
        shard: [1, 2]
    runs-on: ubuntu-24.04
    steps:
      - run: npm test
  lint:
    runs-on: ubuntu-24.04
    steps:
      - run: npm run lint
  gate:
    name: e2e
    needs: [browser, lint]
    if: ${{ always() }}
    runs-on: ubuntu-24.04
    steps:
      - run: exit 1
"""


GATE = job_of_a_run(12, "e2e", "failure", ("Run exit 1", "failure"))


GATE_ANSWERS: dict[str, object] = {
    "repos/o/r/check-runs/12/annotations": failed(EXITED),
    "repos/o/r/actions/jobs/12/logs": logged(*command("exit 1"), "##[error]" + EXITED),
    "repos/o/r/contents/.github/workflows/e2e.yml?ref=abc1234def": GATED,
}


A_TEST_FAILED = logged(
    *command("npm test", printed=("not ok 1 - the board shows the score",)),
    "##[error]Process completed with exit code 1.",
    CLEANUP,
)


@WITH_JQ
@pytest.mark.parametrize(
    ("shard", "annotations", "log", "rows", "condition"),
    [
        # A shard failed outside the code: neither it nor the gate gets a row.
        (lost_upload(11, "browser (1)"), UPLOAD_LOST_ANNOTATIONS, None, [], "always()"),
        # Nor does a gate that runs unless its run was cancelled, as that of Mutation.
        (
            lost_upload(11, "browser (1)"),
            UPLOAD_LOST_ANNOTATIONS,
            None,
            [],
            "!cancelled() && github.ref_name == 'main'",
        ),
        # A shard failed in a test: it gets its row, and the gate none, so the failure
        # counts once.
        (
            job_of_a_run(11, "browser (1)", "failure", ("Run npm test", "failure")),
            failed(EXITED),
            A_TEST_FAILED,
            ["browser (1)"],
            "always()",
        ),
    ],
    ids=["outside", "outside, unless cancelled", "test"],
)
def test_the_flaky_test_bot_sees_a_gate_that_only_sums_up_the_jobs_that_it_needs(
    tmp_path: Path,
    shard: dict[str, object],
    annotations: list[dict[str, str]],
    log: str | None,
    rows: list[str],
    condition: str,
) -> None:
    # Without the words of SUMS_UP, the gate's exit counted as a failure of the code,
    # and a test of a shard twice, as in #1095.
    workflow = GATED.replace("always()", condition)
    assert condition in workflow
    done = report_of_jobs(
        tmp_path,
        shard,
        annotations,
        log if log is not None else logged(*UPLOAD_LOST, CLEANUP),
        {
            **GATE_ANSWERS,
            "repos/o/r/contents/.github/workflows/e2e.yml?ref=abc1234def": workflow,
        },
        jobs=[GATE],
        stubs={"yq": YQ},
        variables={"WORKFLOW_PATH": ".github/workflows/e2e.yml"},
    )

    written = written_by(done)
    shown = [
        line.split("`")[1]
        for line in written.get("issue-comment", "").splitlines()
        if line.startswith("| [")
    ]
    assert shown == rows
    assert not done.called(r"api repos/o/r/actions/jobs/12/logs")
    assert len(done.called(r"api .*repos/o/r/contents/")) == 1


@WITH_JQ
def test_the_flaky_test_bot_counts_a_gate_that_failed_in_a_test_of_its_own(
    tmp_path: Path,
) -> None:
    # A job that does its own work under always(), as mutation.yml and renovate.yml
    # do, keeps the row of its own error while a job that it needs failed as well.
    done = report_of_jobs(
        tmp_path,
        lost_upload(11, "browser (1)"),
        UPLOAD_LOST_ANNOTATIONS,
        logged(*UPLOAD_LOST, CLEANUP),
        {
            **GATE_ANSWERS,
            "repos/o/r/check-runs/12/annotations": failed(
                "the gate counts the shards", EXITED
            ),
        },
        jobs=[GATE],
        stubs={"yq": YQ},
        variables={"WORKFLOW_PATH": ".github/workflows/e2e.yml"},
    )

    assert "| [`e2e`]" in written_by(done)["issue-comment"]


@WITH_JQ
@pytest.mark.parametrize(
    "workflow",
    [
        # Its needed jobs passed, and it failed by its own judgement.
        GATED,
        # It runs only when its needed jobs passed.
        GATED.replace("    if: ${{ always() }}\n", ""),
        # A name with an expression is no name of the definition.
        GATED.replace("    name: e2e\n", "    name: e2e ${{ matrix.x }}\n"),
    ],
    ids=["passed", "no always", "expression"],
)
def test_the_flaky_test_bot_counts_a_gate_that_failed_by_itself(
    tmp_path: Path, workflow: str
) -> None:
    gate = job_of_a_run(11, "e2e", "failure", ("Run exit 1", "failure"))
    done = report_of_jobs(
        tmp_path,
        gate,
        failed(EXITED),
        logged(*command("exit 1"), "##[error]" + EXITED, CLEANUP),
        {
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    gate,
                    job_of_a_run(13, "browser (1)", "success"),
                ]
                if workflow == GATED
                else [gate, lost_upload(14, "browser (1)", conclusion="cancelled")]
            },
            "repos/o/r/check-runs/14/annotations": failed(CANCELLED),
            "repos/o/r/contents/.github/workflows/e2e.yml?ref=abc1234def": workflow,
        },
        stubs={"yq": YQ},
        variables={"WORKFLOW_PATH": ".github/workflows/e2e.yml"},
    )

    assert "| [`e2e`]" in written_by(done)["issue-comment"]


@WITH_JQ
def test_the_flaky_test_bot_goes_by_the_words_when_the_workflow_cant_be_read(
    tmp_path: Path,
) -> None:
    done = report_of_jobs(
        tmp_path,
        job_of_a_run(11, "e2e", "failure", ("Run exit 1", "failure")),
        failed(EXITED),
        logged(*command("exit 1"), "##[error]" + EXITED, CLEANUP),
        {
            "repos/o/r/contents/.github/workflows/ci.yml?ref=abc1234def.error": (
                "HTTP 404: Not Found"
            ),
            "repos/o/r/check-runs/12/annotations": UPLOAD_LOST_ANNOTATIONS,
            "repos/o/r/actions/jobs/12/logs": logged(*UPLOAD_LOST, CLEANUP),
        },
        jobs=[lost_upload(12, "browser (1)")],
        stubs={"yq": YQ},
    )

    assert (
        "::notice::The file of the workflow, .github/workflows/ci.yml at abc1234,"
        " couldn't be read, so a job that only sums up the jobs that it needs counts"
        " unless it says so." in done.stdout.splitlines()
    )
    assert "| [`e2e`]" in written_by(done)["issue-comment"]


@pytest.mark.skipif(shutil.which("yq") is None, reason="the yq of the runners")
def test_the_yq_of_the_runner_reads_the_jobs_as_the_tests_do(tmp_path: Path) -> None:
    workflow = tmp_path / "e2e.yml"
    workflow.write_text(GATED, encoding="utf-8")
    real = subprocess.run(
        ["yq", "-o=json", ".jobs // {}", str(workflow)],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    assert json.loads(real.stdout) == load_yaml(GATED)["jobs"]


@WITH_JQ
def test_the_flaky_test_bot_leaves_out_a_release_that_could_not_be_checked(
    tmp_path: Path,
) -> None:
    # Issue assistant sync couldn't reach GitHub's attestations or Sigstore.
    sync = (ROOT / ".github/workflows/sync-issue-assistant.yml").read_text(
        encoding="utf-8"
    )
    errors = [
        line.split("::error::", 1)[1].rstrip('"')
        for line in sync.splitlines()
        if "could not be checked" in line
    ]
    message = (
        errors[0]
        .replace("$TAG", "v1.3.1")
        .replace("$SOURCE", "Dennis-Otto/issue-assistant")
    )
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(
            11,
            "sync",
            "failure",
            ("Verify the release before taking it over", "failure"),
        ),
        failed(message, EXITED),
        logged(
            *command(
                "bash .github/sign-tag.sh verify", printed=(f"##[error]{message}",)
            ),
            "##[error]" + EXITED,
            CLEANUP,
        ),
    )

    assert not written_by(done)


@WITH_JQ
def test_the_flaky_test_bot_leaves_out_a_variant_whose_registry_did_not_answer(
    tmp_path: Path,
) -> None:
    # #1153: attempt 1 of run 45295831403, whose step couldn't pull the image of
    # Renovate from ghcr.io three times, now with the error of the docker of the
    # Variants after the third try.
    variants = (ROOT / ".github/workflows/variants.yml").read_text(encoding="utf-8")
    title = "Registry unavailable"
    errors = [
        line.split(f"::error title={title}::", 1)[1].rstrip('"')
        for line in variants.splitlines()
        if f"::error title={title}::" in line
    ]
    assert len(errors) == 1
    message = errors[0]
    exited = "Process completed with exit code 125."
    validate = (
        'docker run --rm --volume "$PWD/$PROJECT:/usr/src/app" --workdir'
        " /usr/src/app ghcr.io/renovatebot/renovate:44.258.2"
        " renovate-config-validator --strict .github/renovate.json5"
    )
    timeout, _, more = REGISTRY_TIMEOUT.splitlines()
    tries = [timeout, "", more]

    done = report_of_one_job(
        tmp_path,
        job_of_a_run(
            11,
            "variant (github-action)",
            "failure",
            ("Validate the rules of Renovate of the project", "failure"),
        ),
        [
            {
                "annotation_level": "failure",
                "title": f"{COACH_PREFIX}A kind of project",
                "message": "A repository of this kind fails its checks.",
            },
            {"annotation_level": "failure", "title": title, "message": message},
            *failed(exited),
        ],
        logged(
            *command(
                validate,
                printed=(
                    *tries,
                    "##[warning]Docker could not start the container (exit code 125)",
                    *tries,
                    "##[warning]Docker could not start the container (exit code 125)",
                    *tries,
                    f"##[error]{message}",
                ),
            ),
            "##[error]" + exited,
            CLEANUP,
        ),
    )

    assert not written_by(done)


@WITH_JQ
@pytest.mark.parametrize(
    ("step", "code", "output"),
    [(HACS, 1, HACS_503), (HACS, 1, HACS_RESET), (HASSFEST, 125, REGISTRY_TIMEOUT)],
)
def test_the_flaky_test_bot_leaves_out_a_validation_that_could_not_reach_something(
    tmp_path: Path, step: str, code: int, output: str
) -> None:
    # Dennis-Otto/homedarts-for-autodarts#1088: three runs whose HACS validation
    # raw.githubusercontent.com failed got a row each. The step says now that it was
    # no fault of the project, and the errors of HACS itself are no annotations.
    printed = logged_by_the_runner(
        validated(tmp_path / "step", step, *[(code, output)] * 3).stdout
    )
    exited = f"Process completed with exit code {code}."
    reported = [
        line.removeprefix("##[error]")
        for line in printed
        if line.startswith("##[error]")
    ]

    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "home-assistant", "failure", (step, "failure")),
        explained(*reported, exited),
        logged(
            *command('eval "$AGAIN"', printed=printed),
            "##[error]" + exited,
            *COACHED,
            CLEANUP,
        ),
    )

    assert not written_by(done)
    assert "home-assistant" not in done.summary


def test_issue_assistant_sync_says_when_it_could_not_check_a_release() -> None:
    # So that a run that passed when it ran again gets no row of flaky tests.
    sync = (ROOT / ".github/workflows/sync-issue-assistant.yml").read_text(
        encoding="utf-8"
    )
    errors = [line for line in sync.splitlines() if "could not be checked" in line]
    assert len(errors) == 2
    assert all(CHECK_UNAVAILABLE in line for line in errors)


# The comment of the bot before #1095 on the issue of flaky tests, for the run of #1090.
OLDER_BODY = (
    "**CI (python)** failed at first and passed when it ran again, on `main` at"
    " abc1234 ([the run](https://github.com/o/r/actions/runs/4)):\n\n| Job | Step | Test"
    " | Error |\n| --- | --- | --- | --- |\n| [`check (python)`]"
    f"(https://github.com/o/r/actions/runs/4/job/21) | `Keep the coverage report` | {NOTHING}"
    " | `Failed to CreateArtifact` |"
)


OLDER_COMMENT: dict[str, object] = {
    "author": {"login": "github-actions"},
    "body": OLDER_BODY,
}


def older_issue(*comments: dict[str, object], body: str = "") -> dict[str, object]:
    """The open issue 7 of flaky tests, which a bot before #1095 opened, with these
    comments."""
    return {
        OPEN_ISSUES: [{"number": 7, "title": "Flaky tests"}],
        "issue view 7": {
            "body": body
            or "\n".join(
                [
                    OLDER_INTRO,
                    "",
                    *flaky_counts(count_of("check (python)", "", 1, 4, 11)),
                ]
            ),
            "comments": list(comments),
        },
        "issue edit 7": "",
        "issue close 7": "",
    }


def the_job_of_an_older_row(
    number: int, annotations: list[dict[str, str]], log: str | None
) -> dict[str, object]:
    """The answers of the API for a job that a row of an older comment links."""
    logs: dict[str, object] = (
        {f"repos/o/r/actions/jobs/{number}/logs.error": "HTTP 404: Not Found"}
        if log is None
        else {f"repos/o/r/actions/jobs/{number}/logs": log}
    )
    return {
        f"repos/o/r/actions/jobs/{number}": lost_upload(number, "check (python)"),
        f"repos/o/r/check-runs/{number}/annotations": annotations,
        **logs,
    }


HUNG = logged(*command("bash scripts/check.sh"), "All checks passed!", CLEANUP)


@WITH_JQ
def test_the_flaky_test_bot_closes_an_issue_that_holds_only_failures_outside_the_code(
    tmp_path: Path,
) -> None:
    # #1090 holds nothing to fix: its only row is a timeout of the artifact service.
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "check (python)", "cancelled", ("Set up job", "success")),
        failed(OUT_OF_TIME),
        HUNG,
        **older_issue(
            OLDER_COMMENT,
            {
                "author": {"login": "someone"},
                "body": "| Job | Step | /actions/runs/1/job/99",
            },
        ),
        **the_job_of_an_older_row(
            21, UPLOAD_LOST_ANNOTATIONS, logged(*UPLOAD_LOST, CLEANUP)
        ),
    )

    closed = [call for call in done.commands if call.startswith("issue close 7")]
    assert len(closed) == 1
    assert "nothing to fix here" in closed[0]
    assert "issue-edit" not in written_by(done)
    # Only the row of the bot, not a comment of a person.
    assert not any("jobs/99" in call for call in done.commands)
    assert "closed it" in done.summary


@WITH_JQ
def test_the_flaky_test_bot_marks_an_issue_that_holds_a_failure_of_the_code(
    tmp_path: Path,
) -> None:
    test_row: dict[str, object] = {
        "author": {"login": "github-actions"},
        "body": OLDER_BODY.replace("job/21", "job/22"),
    }
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "check (python)", "cancelled", ("Set up job", "success")),
        failed(OUT_OF_TIME),
        HUNG,
        **older_issue(OLDER_COMMENT, test_row),
        **the_job_of_an_older_row(
            21, UPLOAD_LOST_ANNOTATIONS, logged(*UPLOAD_LOST, CLEANUP)
        ),
        **the_job_of_an_older_row(22, failed(EXITED), CANCELLED_IN_THE_TESTS),
    )

    assert not any(call.startswith("issue close") for call in done.commands)
    # The counts stay as they are; the mark and the first sentence are new.
    assert written_by(done)["issue-edit"] == "\n".join(
        [
            FLAKY_INTRO,
            "",
            FLAKY_MARK,
            "",
            *flaky_counts(count_of("check (python)", "", 1, 4, 11)),
            "",
        ]
    )


@WITH_JQ
@pytest.mark.parametrize("rows", [0, 21])
def test_the_flaky_test_bot_closes_no_issue_that_it_cannot_judge_whole(
    tmp_path: Path, rows: int
) -> None:
    # A comment without a row, or more rows than the bot judges in the time of the job.
    body = OLDER_BODY
    comment: dict[str, object] = {
        "author": {"login": "github-actions"},
        "body": "\n".join(
            [body.split("\n| [")[0]]
            + [
                f"| [`job {number}`](https://github.com/o/r/actions/runs/4/job/{number})"
                f" | `Run` | {NOTHING} | {NOTHING} |"
                for number in range(100, 100 + rows)
            ]
        ),
    }
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "check (python)", "cancelled", ("Set up job", "success")),
        failed(OUT_OF_TIME),
        HUNG,
        **older_issue(comment),
    )

    assert not any(call.startswith("issue close") for call in done.commands)
    assert not any("/actions/jobs/1" in call for call in done.commands)
    assert FLAKY_MARK in written_by(done)["issue-edit"]


@WITH_JQ
def test_the_flaky_test_bot_judges_an_issue_once(tmp_path: Path) -> None:
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "check (python)", "cancelled", ("Set up job", "success")),
        failed(OUT_OF_TIME),
        HUNG,
        **older_issue(
            OLDER_COMMENT,
            body="\n".join([FLAKY_INTRO, "", FLAKY_MARK, "", *flaky_counts()]),
        ),
    )

    assert [
        call.split(" --")[0] for call in done.commands if call.startswith("issue ")
    ] == ["issue view 7"]
    assert not any("/actions/jobs/21" in call for call in done.commands)
    assert not written_by(done)


@WITH_JQ
def test_the_flaky_test_bot_closes_no_issue_in_a_run_with_a_row(tmp_path: Path) -> None:
    done = report_of_one_job(
        tmp_path,
        job_of_a_run(11, "check (python)", "failure", ("Run the checks", "failure")),
        failed(EXITED),
        CANCELLED_IN_THE_TESTS,
        **older_issue(OLDER_COMMENT),
    )

    assert not any(call.startswith("issue close") for call in done.commands)
    assert "issue-comment" in written_by(done)
    # The row of the older comment isn't judged: the run has a row of its own.
    assert not any("/actions/jobs/21" in call for call in done.commands)
    assert FLAKY_MARK in written_by(done)["issue-edit"]


@WITH_JQ
def test_the_flaky_test_bot_reports_no_job_that_ran_out_of_time_after_its_steps(
    tmp_path: Path,
) -> None:
    # #895: such a job kept the issue of flaky tests open, although no test of the
    # repository failed and nothing in it could fix the runner.
    done = run_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11, "the network block (100 %)", "cancelled", *EVERY_STEP_PASSED
                    ),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(OUT_OF_TIME),
            OPEN_ISSUES: [],
        },
        NAME="Action test",
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert done.returncode == 0, done.stderr
    assert "nothing to report" in done.summary
    assert not written_by(done)
    assert only_looked_for_the_issue(done.commands)
    # No log to read for a test that didn't fail.
    assert not any("/logs" in call for call in done.commands)
    assert (
        "::notice::The job the network block (100 %25) ran out of time although each of"
        " its steps had passed"
    ) in done.stdout
    lines = done.summary.splitlines()
    at = lines.index(OUTSIDE)
    assert lines[at + 4 : at + 7] == [
        "| Job | Step | Where it broke | Error |",
        "| --- | --- | --- | --- |",
        "| [`the network block (100 %)`](https://github.com/o/r/actions/runs/5/job/11)"
        f" | {NOTHING} | `the runner, after every step had passed` | `{OUT_OF_TIME}` |",
    ]


@WITH_JQ
@pytest.mark.parametrize(
    ("steps", "logs"),
    [
        # The step that ran when the time was up.
        ((("Set up job", "success"), ("Run the tests", "cancelled")), {}),
        # One that GitHub left without an end.
        ((("Set up job", "success"), ("Run the tests", None)), {}),
        # None at all, and a log in which the time ran out in a command of the
        # tests, as in Dennis-Otto/issue-assistant#516.
        ((), {"repos/o/r/actions/jobs/12/logs": CANCELLED_IN_THE_TESTS}),
    ],
    ids=["cancelled", "unfinished", "none"],
)
def test_the_flaky_test_bot_reports_a_job_that_ran_out_of_time_in_a_step(
    tmp_path: Path,
    steps: tuple[tuple[str, str | None], ...],
    logs: dict[str, str],
) -> None:
    job = job_of_a_run(12, "test (3.12)", "cancelled")
    job["steps"] = [{"name": step, "conclusion": result} for step, result in steps]
    _, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job,
                    job_of_a_run(11, "lint", "cancelled", *EVERY_STEP_PASSED),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(OUT_OF_TIME),
            "repos/o/r/check-runs/12/annotations": annotations_of_a_job(OUT_OF_TIME),
            **logs,
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    # The job of the tests is flaky, the other one the runner's fault.
    step = "`Run the tests`" if steps and steps[-1][1] == "cancelled" else NOTHING
    assert [
        line for line in written["issue-comment"].splitlines() if line.startswith("| [")
    ] == [
        "| [`test (3.12)`](https://github.com/o/r/actions/runs/5/job/12)"
        f" | {step} | {NOTHING} | `{OUT_OF_TIME}` |"
    ]
    assert "lint" not in written["issue-create"]
    assert OUTSIDE in summary
    assert "| [`lint`](https://github.com/o/r/actions/runs/5/job/11) |" in summary
    assert summary.index(OUTSIDE) < summary.index("### Flaky")


@WITH_JQ
def test_the_flaky_test_bot_reports_no_job_that_harden_runner_stopped(
    tmp_path: Path,
) -> None:
    # An outage of GitHub is no flaky test (decision 0134).
    calls, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11,
                        "test (3.12)",
                        "failure",
                        ("Make sure that Harden-Runner blocks", "failure"),
                    ),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(
                STOPPED_BY_THE_CHECK, EXITED
            ),
            OPEN_ISSUES: [],
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "nothing to report" in summary
    assert written == {}
    assert only_looked_for_the_issue(calls)


@WITH_JQ
@pytest.mark.parametrize("with_logs", [False, True], ids=["without logs", "with logs"])
def test_the_flaky_test_bot_reports_no_check_that_github_kept_failing(
    tmp_path: Path, with_logs: bool
) -> None:
    # As in Dennis-Otto/repo-blueprint#970: the runner of a variant didn't reach
    # api.github.com for minutes, so its check of the allowed actions said so, and the
    # variants failed with it. Neither is a flaky test; a test that failed in another
    # job of the same run still is. The PR coach's explanation of each check is no
    # error of its own (#1095).
    unavailable = check_unavailable(
        GitHubError(0, 'Post "https://api.github.com/graphql": i/o timeout'),
        "read what the actions of the workflows run in turn",
    )
    sums_up = f"A job that this one needs ended with failure; {SUMS_UP}."
    logs = {
        "repos/o/r/actions/jobs/11/logs": logged(
            *command(
                "python3 blueprint.py settings check --actions",
                printed=(f"##[error]{unavailable}", f"##[error]{EXITED}"),
            ),
            *COACHED,
            CLEANUP,
        ),
        "repos/o/r/actions/jobs/12/logs": logged(
            *command(
                'echo "::error::$TEXT"',
                printed=(f"##[error]{sums_up}", f"##[error]{EXITED}"),
            ),
            *COACHED,
            CLEANUP,
        ),
    }
    calls, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11,
                        "variant (node-package)",
                        "failure",
                        (
                            "Check that the allowed actions of the project let every"
                            " action start",
                            "failure",
                        ),
                    ),
                    job_of_a_run(
                        12,
                        "variants",
                        "failure",
                        ("Require every variant to pass, or none to run", "failure"),
                    ),
                    job_of_a_run(
                        13, "test (3.12)", "failure", ("Run the tests", "failure")
                    ),
                ]
            },
            "repos/o/r/check-runs/11/annotations": explained(unavailable, EXITED),
            "repos/o/r/check-runs/12/annotations": explained(sums_up, EXITED),
            "repos/o/r/check-runs/13/annotations": annotations_of_a_job(EXITED),
            **(logs if with_logs else {}),
            "repos/o/r/actions/jobs/13/logs": (
                "FAILED tests/test_a.py::test_one - AssertionError: no\n"
            ),
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "variant (node-package)" not in summary
    assert "| `variants`" not in summary
    assert "tests/test_a.py::test_one" in summary
    assert "variant" not in "".join(written.values())
    assert any(call.startswith("issue create") for call in calls)


@WITH_JQ
@pytest.mark.parametrize(
    "others",
    [
        # Another step failed with an error of its own,
        ("the Markdown lint found a long line", EXITED),
        # or with no error but its exit.
        (EXITED,),
    ],
)
def test_the_flaky_test_bot_reports_a_job_that_failed_besides_github(
    tmp_path: Path, others: tuple[str, ...]
) -> None:
    # In the job Lint, the steps after the checkout run even after one failed: when
    # GitHub kept failing the check of the allowed actions and another step failed as
    # well, that step may be flaky, and the job keeps its row.
    unavailable = check_unavailable(
        GitHubError(502, "Bad Gateway"), "read the allowed actions"
    )
    calls, summary, _ = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        14,
                        "Lint",
                        "failure",
                        (
                            "Check that the allowed actions of the project let every"
                            " action start",
                            "failure",
                        ),
                        ("Lint the Markdown", "failure"),
                    )
                ]
            },
            "repos/o/r/check-runs/14/annotations": annotations_of_a_job(
                unavailable, EXITED, *others
            ),
            "repos/o/r/actions/jobs/14/logs": "",
            OPEN_ISSUES: [],
            "issue create": "https://github.com/o/r/issues/9\n",
        },
        URL="https://github.com/o/r/actions/runs/5",
    )

    assert "Lint" in summary
    assert any(call.startswith("issue create") for call in calls)


@WITH_JQ
def test_the_flaky_test_bot_writes_names_and_logs_as_plain_code(
    tmp_path: Path,
) -> None:
    # A pull request names its jobs, its steps and its branch and writes its logs: none
    # of them may end the code, the cell or the line, or mention anybody.
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        11,
                        "x` | @team\n[a](https://e.vil)",
                        "failure",
                        ("s`|\tt", "failure"),
                    ),
                    job_of_a_run(12, "long", "failure", ("Run", "failure")),
                ]
            },
            "repos/o/r/check-runs/11/annotations": annotations_of_a_job(
                "<b>`@team`</b>\r\n| y"
            ),
            "repos/o/r/check-runs/12/annotations": annotations_of_a_job("é" * 200),
            "repos/o/r/actions/jobs/11/logs": "FAILED tests/x.py::`@team` - z\n",
            OPEN_ISSUES: [],
        },
        URL="https://github.com/o/r/actions/runs/5",
        BRANCH="`@team`\n# x",
    )

    body = written["issue-comment"]
    assert "on `@team # x` at abc1234" in body
    rows = body.splitlines()
    assert (
        "| [`x \\| @team\\n[a](https://e.vil)`](https://github.com/o/r/actions/runs/5/job/11)"
        " | `s\\|\\tt` | `tests/x.py::@team` | `<b>@team</b> \\| y` |"
    ) in rows
    # An error fills a line at most.
    assert (
        "| [`long`](https://github.com/o/r/actions/runs/5/job/12)"
        f" | `Run` | {NOTHING} | `{'é' * 149}\N{HORIZONTAL ELLIPSIS}` |"
    ) in rows
    # The code of the branch and of the cells.
    assert body.count("`") == 2 * 8
    counts = written["issue-create"]
    assert (
        "| `CI (python) / x \\| @team\\n[a](https://e.vil)` | `tests/x.py::@team`"
        f" | 1 | {LAST_RUN} |"
    ) in counts.splitlines()
    # The code of the cells of the jobs and of the one test.
    assert counts.count("`") == 2 * 3


@WITH_JQ
def test_the_flaky_test_bot_names_no_branch_of_a_fork(tmp_path: Path) -> None:
    # A fork names its branches as it likes, and the issue is the repository's.
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {**FIRST_ATTEMPT, OPEN_ISSUES: []},
        URL="https://github.com/o/r/actions/runs/5",
        BRANCH="`@team` [a](https://e.vil)",
        HEAD_REPO="fork/r",
    )

    assert "@team" not in written["issue-create"]
    body = written["issue-comment"]
    assert (
        "**CI (python)** failed at first and passed when it ran again, on a branch of"
        " a fork at abc1234 ([the run](https://github.com/o/r/actions/runs/5)):"
    ) in body.splitlines()
    assert "@team" not in body
    assert "e.vil" not in body


# The log of the browser tests of a Docker E2E, as ha-autodarts' tests/e2e/browser.sh
# writes it: each step names itself as it starts and once more when it passed, one of
# them through Docker Compose, which puts the name of the container first. The steps
# after the first error ran after the failure.
BROWSER_LOG = "".join(
    f"2026-10-12T09:16:{second:02}.0000000Z {line}\n"
    for second, line in enumerate(
        [
            "##[group]Run bash tests/e2e/browser.sh",
            "Browser step: Open the board",
            "Browser step: Open the board (1.2 s)",
            "browser-1  | Browser step:  Show the score ",
            "browser-1  | Traceback (most recent call last):",
            'browser-1  |   File "/tests/e2e/browser.py", line 3720, in <module>',
            "browser-1  |     step.run()",
            "browser-1  | \x1b[31mplaywright._impl._errors.TimeoutError\x1b[0m: Page.goto:"
            " Timeout 30000ms exceeded.",
            "browser-1  | During handling of the above exception, another exception"
            " occurred:",
            "browser-1  | BrowserFailure: the board took too long",
            "browser-1  | Call log:",
            'browser-1  |   - navigating to "http://homeassistant:8123/", waiting until'
            ' "load"',
            "##[error]Process completed with exit code 1.",
            "Browser step: Stop the board",
            "ValueError: after the failure",
        ]
    )
)


@WITH_JQ
@pytest.mark.parametrize("marker", ["Browser step:", ""], ids=["marker", "none"])
def test_the_flaky_test_bot_names_the_step_that_other_tests_name_last(
    tmp_path: Path, marker: str
) -> None:
    # ha-autodarts#223: Safari timed out in Page.goto, and only the exit code of the
    # browser tests named the failure.
    _, summary, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        21,
                        "e2e (Safari)",
                        "failure",
                        ("Run the browser tests", "failure"),
                    ),
                    job_of_a_run(
                        22,
                        "e2e (Chrome)",
                        "failure",
                        ("Run the browser tests", "failure"),
                    ),
                    job_of_a_run(
                        23,
                        "e2e (Firefox)",
                        "failure",
                        ("Start the demo", "failure"),
                    ),
                    job_of_a_run(24, "test (3.12)", "failure", ("Run", "failure")),
                ]
            },
            "repos/o/r/check-runs/21/annotations": annotations_of_a_job(EXITED),
            # browser.sh explains a failed step in an annotation of its own.
            "repos/o/r/check-runs/22/annotations": annotations_of_a_job(
                "The browser tests failed at the step Show the score", EXITED
            ),
            "repos/o/r/check-runs/23/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/check-runs/24/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/jobs/21/logs": BROWSER_LOG,
            "repos/o/r/actions/jobs/22/logs": BROWSER_LOG,
            # No step started: the demo failed before the tests.
            "repos/o/r/actions/jobs/23/logs": (
                "Error: the demo did not start\n"
                "##[error]Process completed with exit code 1.\n"
            ),
            # pytest names its own tests, also after a line with the marker.
            "repos/o/r/actions/jobs/24/logs": (
                "Browser step: Open the board\n"
                "FAILED tests/test_a.py::test_b - AssertionError: no\n"
            ),
            OPEN_ISSUES: [],
        },
        NAME="Docker E2E",
        URL="https://github.com/o/r/actions/runs/5",
        MARKER=marker,
    )

    step = "`Show the score`" if marker else NOTHING
    rows = [
        "| [`e2e (Safari)`](https://github.com/o/r/actions/runs/5/job/21)"
        f" | `Run the browser tests` | {step} | `"
        + (
            "playwright._impl._errors.TimeoutError: Page.goto: Timeout 30000ms exceeded."
            if marker
            else EXITED
        )
        + "` |",
        "| [`e2e (Chrome)`](https://github.com/o/r/actions/runs/5/job/22)"
        f" | `Run the browser tests` | {step}"
        " | `The browser tests failed at the step Show the score` |",
        "| [`e2e (Firefox)`](https://github.com/o/r/actions/runs/5/job/23)"
        f" | `Start the demo` | {NOTHING} | `{EXITED}` |",
        "| [`test (3.12)`](https://github.com/o/r/actions/runs/5/job/24)"
        " | `Run` | `tests/test_a.py::test_b` | `AssertionError: no` |",
    ]
    assert "\n".join(rows) in written["issue-comment"]
    assert "\n".join(rows) in summary
    assert [
        line for line in written["issue-create"].splitlines() if line.startswith("| `")
    ] == [
        f"| `Docker E2E / e2e (Safari)` | {step} | 1 | {LAST_RUN} |",
        f"| `Docker E2E / e2e (Chrome)` | {step} | 1 | {LAST_RUN} |",
        f"| `Docker E2E / e2e (Firefox)` | {NOTHING} | 1 | {LAST_RUN} |",
        f"| `Docker E2E / test (3.12)` | `tests/test_a.py::test_b` | 1 | {LAST_RUN} |",
    ]


def a_log_of(*lines: str) -> str:
    """The log of a job with these lines, each after its time, as GitHub keeps it."""
    return "".join(
        f"2026-10-12T09:16:{second:02}.0000000Z {line}\n"
        for second, line in enumerate(lines)
    )


@WITH_JQ
def test_the_flaky_test_bot_names_the_step_of_the_worker_that_failed(
    tmp_path: Path,
) -> None:
    # homedarts-for-autodarts runs two workers of browser tests side by side, each line
    # after its shard. The one that failed stops, the other goes on and passes, and the
    # error of the job comes only at the end, after the logs of Home Assistant.
    workers = a_log_of(
        "##[group]Run bash tests/e2e/screenshots.sh",
        "Browser step: Take the screenshots",
        "##[group]Run bash tests/e2e/browser.sh",
        "[1/4] Browser step: Open the board",
        "[2/4] Browser step: Open the board",
        "[1/4] Browser step: Open the board (1.0 s)",
        "[1/4] Browser step: Show the score",
        "[2/4] Browser step: Open the board (1.1 s)",
        "[2/4] Browser step: Pick a game",
        "[1/4] Traceback (most recent call last):",
        '[1/4]   File "/repo/tests/e2e/browser.py", line 3629, in main',
        "[2/4] Browser step: Pick a game (2.2 s)",
        "[1/4] playwright._impl._errors.TimeoutError: Locator.click: Timeout 5000ms"
        " exceeded.",
        "[2/4] Browser check of shard 2/4 passed, 2 steps in 3 s: Open the board, Pick a"
        " game.",
        "homeassistant-1  | homeassistant.exceptions.HomeAssistantError: the board left",
        'The browser check failed in shard 1/4 at the step "Show the score".',
        "##[error]Process completed with exit code 1.",
    )
    # The browser tests passed, and a later step of the job failed.
    later = a_log_of(
        "##[group]Run bash tests/e2e/browser.sh",
        "Browser step: Open the board",
        "Browser step: Open the board (1.2 s)",
        "##[group]Run actions/upload-artifact",
        "Error: no files were found",
        "##[error]Process completed with exit code 1.",
    )
    # The tests failed after their last step had passed.
    after = a_log_of(
        "##[group]Run bash tests/e2e/browser.sh",
        "Browser step: Open the board",
        "Browser step: Open the board (1.2 s)",
        "ValueError: after the steps",
        "##[error]Process completed with exit code 1.",
    )
    _, _, written = run_a_bot_after_the_checks(
        tmp_path,
        "report",
        "Add the jobs that failed at first to the issue of flaky tests",
        {
            "repos/o/r/actions/runs/5/attempts/1": {"conclusion": "failure"},
            "repos/o/r/actions/runs/5/attempts/1/jobs": {
                "jobs": [
                    job_of_a_run(
                        31,
                        "browser (cards)",
                        "failure",
                        ("Run the browser tests", "failure"),
                    ),
                    job_of_a_run(
                        32,
                        "browser (upload)",
                        "failure",
                        ("Upload the artifacts", "failure"),
                    ),
                    job_of_a_run(
                        33,
                        "browser (after)",
                        "failure",
                        ("Run the browser tests", "failure"),
                    ),
                ]
            },
            "repos/o/r/check-runs/31/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/check-runs/32/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/check-runs/33/annotations": annotations_of_a_job(EXITED),
            "repos/o/r/actions/jobs/31/logs": workers,
            "repos/o/r/actions/jobs/32/logs": later,
            "repos/o/r/actions/jobs/33/logs": after,
            OPEN_ISSUES: [],
        },
        NAME="Docker E2E",
        URL="https://github.com/o/r/actions/runs/5",
        MARKER="Browser step:",
    )

    assert (
        "\n".join(
            [
                "| [`browser (cards)`](https://github.com/o/r/actions/runs/5/job/31)"
                " | `Run the browser tests` | `Show the score`"
                " | `playwright._impl._errors.TimeoutError: Locator.click: Timeout 5000ms"
                " exceeded.` |",
                "| [`browser (upload)`](https://github.com/o/r/actions/runs/5/job/32)"
                f" | `Upload the artifacts` | {NOTHING} | `{EXITED}` |",
                "| [`browser (after)`](https://github.com/o/r/actions/runs/5/job/33)"
                " | `Run the browser tests` | `Open the board`"
                " | `ValueError: after the steps` |",
            ]
        )
        in written["issue-comment"]
    )
    # The same step counts the same, whatever its seconds.
    assert [
        line for line in written["issue-create"].splitlines() if line.startswith("| `")
    ] == [
        f"| `Docker E2E / browser (cards)` | `Show the score` | 1 | {LAST_RUN} |",
        f"| `Docker E2E / browser (upload)` | {NOTHING} | 1 | {LAST_RUN} |",
        f"| `Docker E2E / browser (after)` | `Open the board` | 1 | {LAST_RUN} |",
    ]


def test_the_flaky_test_bot_of_a_project_takes_the_marker_of_its_tests(
    tmp_path: Path,
) -> None:
    report = "Add the jobs that failed at first to the issue of flaky tests"
    assert (
        workflow_steps.step("after-checks.yml", "report", report)["env"]["MARKER"] == ""
    )
    project = render(
        tmp_path,
        project_name="Demo",
        description="A demo.",
        project_type="home-assistant",
        test_marker="Browser step: ",
    )

    found = workflow_steps.step("after-checks.yml", "report", report, project)
    assert found["env"]["MARKER"] == "Browser step: "


@pytest.mark.parametrize(
    "marker", ['Say "step"', "Step\\", "`step`", "${{ github.token }}", "   "]
)
def test_the_marker_of_the_tests_of_a_project_stays_text(
    tmp_path: Path, marker: str
) -> None:
    # The marker goes into a string of YAML in the workflow.
    with pytest.raises(ValueError, match="test_marker"):
        render(
            tmp_path,
            project_name="Demo",
            description="A demo.",
            project_type="generic",
            test_marker=marker,
        )
