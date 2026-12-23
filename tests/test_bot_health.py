"""Tests of the bot-health bot against a simulated GitHub."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import subprocess
import urllib.parse
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from hypothesis import given
from hypothesis import strategies as st
from shared import BY_HAND, in_a_repository

import blueprint.github
from blueprint import bot_health, branches, cli, lock_age, renovate_fix
from blueprint.bot_health import (
    AGE_CHECK,
    AGE_STEP,
    BEFORE_THE_TESTS,
    BLUEPRINT_BOT,
    BROKE_BEFORE,
    EVENT_BOTS,
    FIX_BRANCH,
    ISSUE_BOTS,
    ISSUE_EVENTS,
    LABEL,
    LABEL_COLOR,
    LABEL_DESCRIPTION,
    LAST_JOB,
    LATE,
    LOOK_BACK_TIME,
    LOOKS,
    MARKER,
    MONTHS,
    MOST_JOBS,
    MOST_PAGES,
    MOST_PROBLEMS,
    MOST_STARTS,
    ONE_TRY,
    OWN_ISSUE,
    OWN_WORKFLOW,
    PAUSE,
    PREVIEW_TITLE,
    QUIET_RUNS,
    REFRESH_BRANCHES,
    RENOVATE,
    RENOVATE_TITLE,
    STEP,
    STEP_COLOR,
    STEP_DESCRIPTION,
    STOPPED,
    STOPPED_SINCE,
    TICKED,
    UNTICKED,
    WEEKDAYS,
    Cron,
    Problem,
    Run,
    after_pull_requests,
    code,
    default_branch,
    dispatch_inputs,
    events_of,
    failures,
    field_values,
    marker,
    missed_time,
    newer_release,
    open_issue,
    open_issues,
    own_issue,
    renovate_problems,
    renovate_report,
    started_after,
    sweep,
    watch_run,
    watch_stop,
)
from blueprint.coach import PREFIX as COACH_PREFIX
from blueprint.github import Api, GitHubError

ROOT = Path(__file__).parents[1]
REPO = "Dennis-Otto/demo"
NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
FINDINGS = ".github/workflows/findings.yml"
RELEASE = ".github/workflows/release.yml"
RUN = "https://github.com/Dennis-Otto/repo-blueprint/actions/runs/7"


# The newest commit of main, and one that it has left.
HEAD = "a" * 40
LEFT = "b" * 40


def stamp(when: datetime) -> str:
    return when.isoformat().replace("+00:00", "Z")


def run_of(
    number: int,
    *,
    name: str = "Release",
    path: str = RELEASE,
    event: str = "schedule",
    branch: str = "main",
    head: str = REPO,
    status: str = "completed",
    conclusion: str | None = "failure",
    attempt: int = 1,
    created: datetime = NOW - timedelta(hours=3),
    sha: str = HEAD,
    workflow: int = 1,
) -> dict[str, Any]:
    return {
        "id": number,
        "workflow_id": workflow,
        "head_sha": sha,
        "name": name,
        "path": path,
        "event": event,
        "head_branch": branch,
        "head_repository": {"full_name": head},
        "status": status,
        "conclusion": conclusion,
        "run_attempt": attempt,
        "html_url": f"https://github.com/{REPO}/actions/runs/{number}",
        "created_at": stamp(created),
        "updated_at": stamp(created + timedelta(minutes=5)),
    }


def job_of_a_run(
    number: int,
    name: str,
    conclusion: str,
    steps: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """A job that a runner took: it has a step at least, that of its set-up. One that
    GitHub never started has none, as never_started() below makes it."""
    steps = [("Set up job", "success")] if steps is None else steps
    return {
        "id": number,
        "name": name,
        "conclusion": conclusion,
        "html_url": f"https://github.com/{REPO}/actions/runs/1/job/{number}",
        "steps": [{"name": step, "conclusion": result} for step, result in steps],
    }


def never_started(number: int, name: str) -> dict[str, Any]:
    """A job that GitHub failed before a runner took it, as in its outage of 9
    November 2026: without a step, a runner and an annotation."""
    return {**job_of_a_run(number, name, "failure", []), "runner_name": None}


def failure(level: str, message: str, title: str = "") -> dict[str, str]:
    return {"annotation_level": level, "message": message, "title": title}


class FakeGitHub:
    """The parts of GitHub's API that the bot-health bot uses, kept in memory."""

    def __init__(self) -> None:
        self.known = True
        self.runs: dict[int, dict[str, Any]] = {}
        self.jobs: dict[tuple[int, int], list[dict[str, Any]]] = {}
        self.annotations: dict[int, list[dict[str, str]]] = {}
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: dict[int, list[str]] = {}
        self.labels: dict[str, dict[str, str]] = {}
        self.workflows: list[dict[str, Any]] = []
        self.workflow_runs: dict[int, list[dict[str, Any]]] = {}
        self.reruns: list[int] = []
        # The runs that ran again as a whole.
        self.reran: list[int] = []
        self.enabled: list[int] = []
        self.dispatched: list[tuple[int, Any]] = []
        self.others: dict[str, dict[str, Any] | list[Any] | int] = {}
        # A status that answers a request instead of the simulation.
        self.fail: dict[tuple[str, str], int] = {}
        self.refusal = "simulated failure"
        # What a refused second try finds: the run as another bot left it.
        self.rerun_by_another: dict[str, Any] | None = None
        # The social preview, as GraphQL names it, and the commits of its picture.
        self.preview: dict[str, Any] = {
            "isPrivate": False,
            "usesCustomOpenGraphImage": False,
            "openGraphImageUrl": "https://opengraph.githubassets.com/1/" + REPO,
        }
        self.graphql_refused = False
        self.graphql_error = "refused"
        self.picture_commits: list[dict[str, str]] = [{"sha": HEAD}]
        # The open pull requests, and the commits and comments of each.
        self.pulls: list[dict[str, Any]] = []
        self.pull_commits: dict[int, list[dict[str, Any]]] = {}
        self.pull_comments: dict[int, list[dict[str, Any]]] = {}
        # The check runs of each commit, a job of the Actions by its id, and how many
        # commits each branch has that a commit lacks.
        self.check_runs: dict[str, list[dict[str, Any]]] = {}
        self.actions_jobs: dict[int, dict[str, Any]] = {}
        self.ahead: dict[tuple[str, str], int] = {}
        self.calls: list[tuple[str, str]] = []
        # The .copier-answers.yml of each branch that has one.
        self.answers: dict[str, str] = {}

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if arguments[1] == "graphql":
            self.calls.append(("POST", "graphql"))
            answer = json.dumps({"data": {"repository": self.preview}})
            return subprocess.CompletedProcess(
                arguments, int(self.graphql_refused), answer, self.graphql_error
            )
        paged = "--paginate" in arguments
        method, path = ("GET", arguments[-1]) if paged else (arguments[3], arguments[4])
        self.calls.append((method, path))
        payload = json.loads(body) if body else None
        status: int = self.fail.get((method, path), 0)
        data: Any = {"message": self.refusal} if status else None
        if not status:
            status, data = self.route(method, path, payload)
        if paged:
            # gh api --paginate --slurp: every page in one list; here one page.
            if status >= 400:
                error = f"gh: {data['message']} (HTTP {status})"
                return subprocess.CompletedProcess(arguments, 1, "", error)
            return subprocess.CompletedProcess(arguments, 0, json.dumps([data]), "")
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments,
            0 if status < 400 else 1,
            f"HTTP/2.0 {status} X\r\nA: b\r\n\r\n{text}",
            "",
        )

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        own = f"repos/{REPO}"
        if path != own and not path.startswith(f"{own}/"):
            other = self.others.get(path.removeprefix("repos/"), 404)
            return (other, None) if isinstance(other, int) else (200, other)
        for pattern, handler in (
            (r"", self.repository),
            (r"/actions/runs/(\d+)", self.run),
            (r"/actions/runs/(\d+)/rerun-failed-jobs", self.rerun),
            (r"/actions/runs/(\d+)/rerun", self.rerun_all),
            (r"/actions/runs/(\d+)/attempts/(\d+)", self.attempt),
            (r"/actions/runs/(\d+)/attempts/(\d+)/jobs\?per_page=100", self.run_jobs),
            (
                r"/actions/runs/(\d+)/jobs\?filter=latest&per_page=100",
                self.latest_jobs,
            ),
            (r"/check-runs/(\d+)/annotations\?per_page=50", self.job_annotations),
            (r"/issues\?labels=([\w-]+)&state=open&per_page=100", self.open_list),
            (r"/issues", self.new_issue),
            (r"/issues/(\d+)", self.issue),
            (r"/issues/(\d+)/comments", self.comment),
            (r"/issues/(\d+)/comments\?per_page=100", self.comments_of_pull),
            (r"/pulls\?state=open&per_page=100", self.open_pulls),
            (r"/pulls/(\d+)", self.pull),
            (r"/pulls/(\d+)/commits\?per_page=100", self.commits_of_pull),
            (r"/commits/(\w+)/check-runs\?per_page=100", self.check_runs_of),
            (r"/actions/jobs/(\d+)", self.actions_job),
            (r"/compare/(\w+)\.\.\.([\w/.-]+)\?per_page=1", self.compare),
            (r"/labels(?:/([\w-]+))?", self.label),
            (r"/actions/workflows\?per_page=100", self.workflow_list),
            (
                r"/actions/workflows/(\d+)/runs\?branch=main&exclude_pull_requests=true&per_page=50",
                self.runs_of_workflow,
            ),
            (
                r"/actions/workflows/(\d+)/runs\?branch=main&event=(\w+)"
                r"&exclude_pull_requests=true&per_page=1",
                self.runs_of_event,
            ),
            (
                r"/actions/workflows/(\d+)/runs\?branch=main&event=workflow_run"
                r"&status=failure&created=%3E%3D([\dT:-]+Z)"
                r"&exclude_pull_requests=true&per_page=100",
                self.failed_runs,
            ),
            (
                r"/actions/workflows/(\d+)/runs\?status=failure"
                r"&created=%3E%3D([\dT:-]+Z)&exclude_pull_requests=true&per_page=100",
                self.failed_runs_of_every_branch,
            ),
            (
                r"/actions/workflows/(\d+)/runs\?branch=main"
                r"&created=%3E%3D([\dT:-]+Z)&exclude_pull_requests=true&per_page=100"
                r"&page=(\d+)",
                self.page_of_runs,
            ),
            (
                r"/actions/workflows/(\d+)/runs\?event=release"
                r"&exclude_pull_requests=true&per_page=1",
                self.runs_of_releases,
            ),
            # What follows a release has tests of its own, tests/test_after_release.py.
            (r"/releases/latest", lambda method, body: (404, None)),
            (r"/git/ref/heads/main", self.head_of_main),
            (
                r"/commits\?sha=main&path=\.github/social-preview\.png&per_page=1",
                self.commits_of_the_picture,
            ),
            (r"/actions/workflows/(\d+)/enable", self.enable),
            (r"/actions/workflows/(\d+)/dispatches", self.dispatch),
            (r"/contents/\.copier-answers\.yml\?ref=([\w/.-]+)", self.answers_of),
        ):
            match = re.fullmatch(pattern, path.removeprefix(own))
            if match:
                result: tuple[int, Any] = handler(method, body, *match.groups())
                return result
        raise AssertionError(f"unexpected request {method} {path}")

    def head_of_main(self, method: str, body: Any) -> tuple[int, Any]:
        return 200, {"object": {"sha": HEAD}}

    def commits_of_the_picture(self, method: str, body: Any) -> tuple[int, Any]:
        return 200, self.picture_commits

    def repository(self, method: str, body: Any) -> tuple[int, Any]:
        if not self.known:
            return 404, {"message": "Not Found"}
        return 200, {"default_branch": "main", "private": False}

    def run(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        run = self.runs.get(int(number))
        return (200, run) if run else (404, {"message": "Not Found"})

    def rerun(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        if self.rerun_by_another is not None:
            self.runs[int(number)] = self.rerun_by_another
            return 403, {"message": "This workflow run cannot be rerun."}
        self.reruns.append(int(number))
        return 201, {}

    def rerun_all(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        assert method == "POST"
        self.reran.append(int(number))
        return 201, {}

    def attempt(
        self, method: str, body: Any, number: str, attempt: str
    ) -> tuple[int, Any]:
        run = self.runs.get(int(number))
        if run is None or run["run_attempt"] != int(attempt):
            return 404, {"message": "Not Found"}
        return 200, run

    def run_jobs(
        self, method: str, body: Any, number: str, attempt: str
    ) -> tuple[int, Any]:
        key = (int(number), int(attempt))
        if key in self.jobs:
            return 200, {"jobs": self.jobs[key]}
        # A run that failed in a job that the test doesn't name, which GitHub started.
        runs = [self.runs.get(key[0])] + [
            run for listed in self.workflow_runs.values() for run in listed
        ]
        failed = any(
            run and run["id"] == key[0] and run["conclusion"] == "failure"
            for run in runs
        )
        job = job_of_a_run(0, "a job", "failure", [("a step", "failure")])
        return 200, {"jobs": [job] if failed else []}

    def latest_jobs(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        # The latest attempt of each job: a second try of the failed jobs runs only
        # them, and GitHub lists the others as they ended before.
        latest: dict[str, dict[str, Any]] = {}
        for (run, _attempt), jobs in sorted(self.jobs.items()):
            if run == int(number):
                latest.update({job["name"]: job for job in jobs})
        return 200, {"total_count": len(latest), "jobs": list(latest.values())}

    def job_annotations(self, method: str, body: Any, job: str) -> tuple[int, Any]:
        return 200, self.annotations.get(int(job), [])

    def open_list(self, method: str, body: Any, label: str) -> tuple[int, Any]:
        listed = [
            issue
            for issue in self.issues.values()
            if issue["state"] == "open" and label in issue["labels"]
        ]
        return 200, sorted(listed, key=lambda issue: -issue["number"])

    def new_issue(self, method: str, body: Any) -> tuple[int, Any]:
        assert method == "POST"
        number = len(self.issues) + 1
        self.issues[number] = {**body, "number": number, "state": "open"}
        return 201, self.issues[number]

    def issue(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        assert method == "PATCH"
        self.issues[int(number)].update(body)
        return 200, self.issues[int(number)]

    def comment(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        self.comments.setdefault(int(number), []).append(body["body"])
        return 201, {}

    def comments_of_pull(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        return 200, self.pull_comments.get(int(number), [])

    def open_pulls(self, method: str, body: Any) -> tuple[int, Any]:
        return 200, self.pulls

    def pull(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        assert method == "PATCH"
        found = next(pull for pull in self.pulls if pull["number"] == int(number))
        found.update(body)
        return 200, found

    def commits_of_pull(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        return 200, self.pull_commits.get(int(number), [])

    def check_runs_of(self, method: str, body: Any, sha: str) -> tuple[int, Any]:
        runs = self.check_runs.get(sha, [])
        return 200, {"total_count": len(runs), "check_runs": runs}

    def actions_job(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        job = self.actions_jobs.get(int(number))
        return (200, job) if job else (404, {"message": "Not Found"})

    def compare(self, method: str, body: Any, sha: str, branch: str) -> tuple[int, Any]:
        # The base of the comparison is the commit, its head the branch.
        ahead = self.ahead.get((sha, branch), 0)
        return 200, {"status": "ahead" if ahead else "identical", "ahead_by": ahead}

    def label(self, method: str, body: Any, name: str | None) -> tuple[int, Any]:
        if method == "GET":
            assert name is not None
            known = self.labels.get(name)
            return (200, known) if known else (404, {"message": "Not Found"})
        self.labels[body["name"]] = body
        return 201, body

    def workflow_list(self, method: str, body: Any) -> tuple[int, Any]:
        return 200, {"total_count": len(self.workflows), "workflows": self.workflows}

    def runs_of_workflow(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        # The newest runs first, a page of them, as GitHub lists them.
        return 200, {"workflow_runs": self.workflow_runs.get(int(number), [])[:50]}

    def runs_of_event(
        self, method: str, body: Any, number: str, event: str
    ) -> tuple[int, Any]:
        runs = self.workflow_runs.get(int(number), [])
        return 200, {
            "workflow_runs": [run for run in runs if run["event"] == event][:1]
        }

    def failed_runs(
        self, method: str, body: Any, number: str, since: str
    ) -> tuple[int, Any]:
        # The runs that another workflow's end started and that failed in their latest
        # attempt, since the time that the request names.
        start = datetime.fromisoformat(since)
        runs = self.workflow_runs.get(int(number), [])
        return 200, {
            "workflow_runs": [
                run
                for run in runs
                if run["event"] == "workflow_run"
                and run["conclusion"] == "failure"
                and datetime.fromisoformat(run["created_at"]) >= start
            ][:100]
        }

    def failed_runs_of_every_branch(
        self, method: str, body: Any, number: str, since: str
    ) -> tuple[int, Any]:
        # The runs of every branch and event that failed in their latest attempt,
        # since the time that the request names.
        start = datetime.fromisoformat(since)
        runs = self.workflow_runs.get(int(number), [])
        return 200, {
            "workflow_runs": [
                run
                for run in runs
                if run["conclusion"] == "failure"
                and datetime.fromisoformat(run["created_at"]) >= start
            ][:100]
        }

    def page_of_runs(
        self, method: str, body: Any, number: str, since: str, page: str
    ) -> tuple[int, Any]:
        # A page of the runs of every attempt since the time that the request names,
        # the newest first, as the look back at the earlier time-outs reads them.
        start = datetime.fromisoformat(since)
        runs = [
            run
            for run in self.workflow_runs.get(int(number), [])
            if datetime.fromisoformat(run["created_at"]) >= start
        ]
        first = (int(page) - 1) * 100
        return 200, {"workflow_runs": runs[first : first + 100]}

    def runs_of_releases(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        # The latest run that a published release started, of whatever tag.
        runs = self.workflow_runs.get(int(number), [])
        return 200, {"workflow_runs": [r for r in runs if r["event"] == "release"][:1]}

    def enable(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        assert method == "PUT"
        self.enabled.append(int(number))
        return 204, None

    def dispatch(self, method: str, body: Any, number: str) -> tuple[int, Any]:
        self.dispatched.append((int(number), body))
        return 204, None

    def answers_of(self, method: str, body: Any, ref: str) -> tuple[int, Any]:
        if ref not in self.answers:
            return 404, {"message": "Not Found"}
        # The contents API in base64, in lines, as GitHub sends them.
        encoded = base64.encodebytes(self.answers[ref].encode()).decode()
        return 200, {"encoding": "base64", "content": encoded}

    # ------------------------------------------------------------------ helpers

    def add_issue(self, key: str, **state: Any) -> int:
        number = len(self.issues) + 1
        body = f"{marker({'key': key, **state})}\nThe text of the issue.\n"
        self.issues[number] = {
            "number": number,
            "title": "Release fails on main",
            "body": body,
            "labels": [LABEL],
            "state": "open",
        }
        return number

    def state_of(self, number: int) -> dict[str, Any]:
        match = MARKER.search(self.issues[number]["body"])
        assert match, self.issues[number]["body"]
        state: dict[str, Any] = json.loads(match[1])
        return state


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


def api_of(github: FakeGitHub) -> Api:
    return Api(github)


def writes(github: FakeGitHub) -> list[tuple[str, str]]:
    return [call for call in github.calls if call[0] != "GET"]


# ---------------------------------------------------------------- the end of a run


def test_a_first_failure_runs_its_failed_jobs_once_more(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: failed: runs the failed jobs once more."
    assert github.reruns == [1]
    assert github.issues == {}


def test_a_failure_that_stays_opens_one_issue(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, attempt=2, event="push")
    github.jobs[(1, 2)] = [
        job_of_a_run(
            11,
            "release",
            "failure",
            [("Set up job", "success"), ("Run release-please", "failure")],
        ),
        job_of_a_run(12, "notes", "success"),
    ]
    github.annotations[11] = [
        failure("warning", "Node 20 is deprecated"),
        failure("failure", "Process completed with exit code 1."),
        failure("failure", "release-please failed: <!DOCTYPE html>"),
    ]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: fails: opened #1."
    issue = github.issues[1]
    assert issue["title"] == "Release fails on main"
    assert issue["labels"] == [LABEL, "maintenance"]
    body = issue["body"]
    assert (
        "The workflow **Release** fails on `main` since 2026-10-13, 1 failed run"
        in (body)
    )
    assert "attempt 2, started by a push." in body
    assert (
        f"| [`release`](https://github.com/{REPO}/actions/runs/1/job/11) "
        "| `Run release-please` | `release-please failed: <!DOCTYPE html>` |"
    ) in body
    assert "`notes`" not in body
    assert "*Actions → Release*" in body
    # Who waits for the end of the issue learns when it comes, and how to have it now.
    assert "or at once when you start *Bot health* by hand" in body
    state = github.state_of(1)
    assert re.fullmatch(r"[0-9a-f]{12}", state.pop("where"))
    assert state == {
        "key": RELEASE,
        "run": 1,
        "attempt": 2,
        "failed": 1,
        "since": "2026-10-13",
    }
    # The label of the bot, for a repository whose labels.toml lacks it.
    assert github.labels[LABEL] == {
        "name": LABEL,
        "color": LABEL_COLOR,
        "description": LABEL_DESCRIPTION,
    }
    assert len(LABEL_DESCRIPTION) <= 100
    assert github.comments == {}


def test_a_failure_in_the_same_place_updates_the_issue_quietly(
    github: FakeGitHub,
) -> None:
    api = api_of(github)
    github.labels[LABEL] = {"name": LABEL}
    for number in (1, 2):
        github.runs[number] = run_of(number, attempt=2)
        github.jobs[(number, 2)] = [
            job_of_a_run(10 + number, "release", "failure", [("Tag", "failure")])
        ]
    watch_run(api, REPO, 1, NOW)

    result = watch_run(api, REPO, 2, NOW)

    assert result == "Release: fails again: updated #1."
    assert len(github.issues) == 1
    assert github.state_of(1)["run"] == 2
    assert github.state_of(1)["failed"] == 2
    assert github.state_of(1)["since"] == "2026-10-13"
    assert "2 failed runs so far" in github.issues[1]["body"]
    assert github.comments == {}
    assert ("POST", f"repos/{REPO}/labels") not in github.calls


def test_a_failure_in_another_place_adds_a_comment(github: FakeGitHub) -> None:
    number = github.add_issue(RELEASE, run=1, attempt=2, failed=3, where="old")
    github.runs[2] = run_of(2, attempt=2)
    github.jobs[(2, 2)] = [
        job_of_a_run(21, "sign", "timed_out", [("Sign", "cancelled")])
    ]

    result = watch_run(api_of(github), REPO, 2, NOW)

    assert result == f"Release: fails in another place: updated #{number}."
    assert github.state_of(number)["failed"] == 4
    # An issue without the day of its first failure gets the day of this one.
    assert github.state_of(number)["since"] == "2026-10-13"
    (comment,) = github.comments[number]
    assert comment.startswith("It now fails in another place, in [the run of ")
    assert "| `Sign` |" in comment


def test_a_run_is_reported_once(github: FakeGitHub) -> None:
    number = github.add_issue(RELEASE, run=1, attempt=2, failed=1, where="x")
    github.runs[1] = run_of(1, attempt=2)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"Release: fails: #{number} has this run."
    assert writes(github) == []


def test_a_run_that_passes_closes_the_issue(github: FakeGitHub) -> None:
    number = github.add_issue(RELEASE, run=1, attempt=2, failed=2, where="x")
    github.runs[3] = run_of(3, conclusion="success")

    result = watch_run(api_of(github), REPO, 3, NOW)

    assert result == f"Release: passes again: closed #{number}."
    assert github.issues[number]["state"] == "closed"
    assert github.issues[number]["state_reason"] == "completed"
    assert github.comments[number] == [
        "Passes again in [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/3), after 2 failed runs."
    ]


def test_an_older_run_that_passed_leaves_the_issue_open(github: FakeGitHub) -> None:
    number = github.add_issue(RELEASE, run=5, attempt=1, failed=1, where="x")
    github.runs[4] = run_of(4, conclusion="success")

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result == f"Release: passes, in a run older than the failure of #{number}."
    assert writes(github) == []
    # The run of the failure itself, passing in a later attempt, closes it.
    github.runs[5] = run_of(5, conclusion="success", attempt=2)

    assert watch_run(api_of(github), REPO, 5, NOW).endswith(f"closed #{number}.")


def test_one_failed_run_is_one(github: FakeGitHub) -> None:
    number = github.add_issue(RELEASE, run=1, attempt=2, failed=1, where="x")
    github.runs[3] = run_of(3, conclusion="success")

    watch_run(api_of(github), REPO, 3, NOW)

    assert github.comments[number][0].endswith("after 1 failed run.")


SCREENSHOTS = ".github/workflows/screenshot-bot.yml"
PLAN = "plan the screenshots"
RENDER = "render the screenshots"
KEEP = "keep the pull request"


def screenshots_failed(github: FakeGitHub, *jobs: tuple[str, str]) -> int:
    """The issue of the Screenshots workflow after its run 1 failed in a second try,
    with the jobs of that try, by their names and conclusions."""
    github.jobs[(1, 2)] = [
        job_of_a_run(10 + index, name, conclusion)
        for index, (name, conclusion) in enumerate(jobs)
    ]
    return github.add_issue(SCREENSHOTS, run=1, attempt=2, failed=1, where="x")


def screenshots_passed(github: FakeGitHub, *jobs: tuple[str, str]) -> str:
    """What the bot makes of run 3 of the Screenshots workflow, a push that passed
    with the jobs, by their names and conclusions."""
    github.runs[3] = run_of(
        3, name="Screenshots", path=SCREENSHOTS, event="push", conclusion="success"
    )
    github.jobs[(3, 1)] = [
        job_of_a_run(30 + index, name, conclusion)
        for index, (name, conclusion) in enumerate(jobs)
    ]
    return watch_run(api_of(github), REPO, 3, NOW)


@pytest.mark.parametrize(
    ("failed", "passed"),
    [
        # A push that only plans: the render that failed was skipped.
        (
            [(PLAN, "success"), (RENDER, "failure"), (KEEP, "skipped")],
            [(PLAN, "success"), (RENDER, "skipped"), (KEEP, "skipped")],
        ),
        # A render that ran out of time, and a run without it.
        (
            [(PLAN, "success"), (RENDER, "timed_out")],
            [(PLAN, "success")],
        ),
        # A job that GitHub cancelled at its time limit counted as failed, and a job
        # of another name doesn't stand in for it.
        (
            [(PLAN, "success"), (RENDER, "cancelled")],
            [(PLAN, "success"), ("draw the screenshots", "success")],
        ),
    ],
)
def test_a_run_that_passes_without_the_job_that_failed_leaves_the_issue_open(
    github: FakeGitHub,
    failed: list[tuple[str, str]],
    passed: list[tuple[str, str]],
) -> None:
    number = screenshots_failed(github, *failed)

    result = screenshots_passed(github, *passed)

    assert result == (
        f"Screenshots: passes, but without the job `{RENDER}` that failed in #{number}."
    )
    assert github.issues[number]["state"] == "open"
    assert writes(github) == []


def test_a_run_in_which_the_jobs_that_failed_pass_closes_the_issue(
    github: FakeGitHub,
) -> None:
    # The job that the failure cancelled says nothing, and a job that passed in the
    # failure needn't run again.
    number = screenshots_failed(
        github, (PLAN, "success"), (RENDER, "failure"), (KEEP, "cancelled")
    )

    result = screenshots_passed(
        github, (PLAN, "skipped"), (RENDER, "success"), (KEEP, "skipped")
    )

    assert result == f"Screenshots: passes again: closed #{number}."
    assert github.issues[number]["state"] == "closed"


def test_every_job_that_failed_has_to_pass_again(github: FakeGitHub) -> None:
    number = screenshots_failed(
        github, ("check", "failure"), (RENDER, "failure"), (KEEP, "failure")
    )

    result = screenshots_passed(github, (RENDER, "success"))

    assert result == (
        f"Screenshots: passes, but without the jobs `check`, `{KEEP}` that failed "
        f"in #{number}."
    )


def test_a_second_try_of_the_failed_jobs_that_passes_closes_the_issue(
    github: FakeGitHub,
) -> None:
    # The run of the failure passes in a later try, which runs only the job that
    # failed; the others passed before.
    number = screenshots_failed(github, (RENDER, "failure"))
    github.runs[1] = run_of(
        1, name="Screenshots", path=SCREENSHOTS, conclusion="success", attempt=3
    )
    github.jobs[(1, 1)] = [job_of_a_run(1, PLAN, "success")]
    github.jobs[(1, 3)] = [job_of_a_run(13, RENDER, "success")]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"Screenshots: passes again: closed #{number}."


@pytest.mark.parametrize(
    ("legs", "closes"),
    [
        # Every leg passes, by its full name.
        ([("render (en, 1/2)", "success"), ("render (en, 2/2)", "success")], True),
        # A matrix of other values, such as more shards: by the name before them.
        (
            [
                ("render (en, 1/3)", "success"),
                ("render (en, 2/3)", "success"),
                ("render (en, 3/3)", "success"),
            ],
            True,
        ),
        # The leg that failed passes, but another one is skipped.
        ([("render (en, 1/2)", "success"), ("render (en, 2/2)", "skipped")], False),
        # A matrix that was skipped as a whole, as GitHub names it then.
        ([("render (${{ matrix.locale }}, ${{ matrix.shard }})", "skipped")], False),
        # Another job, whose name only starts the same.
        ([("render the screenshots (en)", "success")], False),
    ],
)
def test_a_leg_of_a_matrix_that_failed_needs_every_leg_to_pass(
    github: FakeGitHub, legs: list[tuple[str, str]], closes: bool
) -> None:
    number = screenshots_failed(
        github, ("render (en, 1/2)", "failure"), ("render (en, 2/2)", "success")
    )

    result = screenshots_passed(github, (PLAN, "success"), *legs)

    if closes:
        assert result == f"Screenshots: passes again: closed #{number}."
    else:
        assert result == (
            f"Screenshots: passes, but without the job `render` that failed in "
            f"#{number}."
        )


@pytest.mark.parametrize(
    ("jobs", "closes"),
    [
        # A matrix whose name starts like the job is another job, and its skipped
        # legs don't keep the issue open.
        ([("e2e", "success"), ("e2e (Home Assistant beta)", "skipped")], True),
        ([("e2e", "skipped"), ("e2e (Home Assistant beta)", "success")], False),
        ([("e2e (Home Assistant beta)", "success")], False),
    ],
)
def test_a_job_outside_a_matrix_counts_only_by_its_own_name(
    github: FakeGitHub, jobs: list[tuple[str, str]], closes: bool
) -> None:
    number = screenshots_failed(github, ("e2e", "failure"))

    result = screenshots_passed(github, *jobs)

    if closes:
        assert result == f"Screenshots: passes again: closed #{number}."
    else:
        assert result == (
            f"Screenshots: passes, but without the job `e2e` that failed in #{number}."
        )


def test_a_run_that_passes_without_an_issue_changes_nothing(
    github: FakeGitHub,
) -> None:
    github.runs[1] = run_of(1, conclusion="success")

    assert watch_run(api_of(github), REPO, 1, NOW) == "Release: passes."
    assert writes(github) == []
    # Without an issue, no job of any run matters.
    assert [path for _, path in github.calls if "/jobs" in path] == []


@pytest.mark.parametrize(
    "changes",
    [
        {"event": "pull_request"},
        {"event": "pull_request_target"},
        {"branch": "feature"},
        # A fork's branch may be called main too.
        {"head": "someone/demo"},
    ],
)
def test_runs_of_pull_requests_and_other_branches_change_nothing(
    github: FakeGitHub, changes: dict[str, str]
) -> None:
    github.runs[1] = run_of(1, attempt=2, **changes)  # type: ignore[arg-type]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: not a run of `main`, nothing to do."
    assert writes(github) == []


def test_the_verification_of_a_published_release_opens_the_issue(
    github: FakeGitHub,
) -> None:
    # It runs for the tag of the release, and GitHub mails its failure only to whoever
    # published it, who may be the one that the verification is about.
    github.runs[1] = run_of(
        1, name="Release verification", event="release", branch="v1.2.3", attempt=2
    )
    github.jobs[(1, 2)] = [job_of_a_run(11, "verify the release", "failure")]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result.startswith("Release verification: ")
    assert github.issues[1]["title"] == "Release verification fails on v1.2.3"
    assert "fails on `v1.2.3` since" in github.issues[1]["body"]
    assert "started by a published release." in github.issues[1]["body"]
    assert "Only a run for `v1.2.3` closes this issue" in github.issues[1]["body"]


def test_the_verification_of_a_release_of_the_release_workflow_opens_the_issue(
    github: FakeGitHub,
) -> None:
    # A run of its own for main, which the release workflow starts by an event once the
    # release is public (decision 1480), so its issue is that of the workflow.
    github.runs[1] = run_of(
        1, name="Release verification", event="repository_dispatch", attempt=2
    )
    github.jobs[(1, 2)] = [job_of_a_run(11, "verify the release", "failure")]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result.startswith("Release verification: ")
    assert github.issues[1]["title"] == "Release verification fails on main"
    assert "started by the event of another workflow." in github.issues[1]["body"]


@pytest.mark.parametrize("attempt", [1, 2])
def test_a_run_that_the_token_of_a_job_started_tells_of_its_failure_itself(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, attempt: int
) -> None:
    # GitHub makes no event for the end of such a run, so its last job starts the bot,
    # which waits until that job has ended too: then the first attempt gets its second
    # try, and the second one an issue.
    begun = run_of(
        1, name="Rollout", event="workflow_dispatch", attempt=attempt, status="queued"
    ) | {"conclusion": None, "actor": {"login": "github-actions[bot]"}}
    github.runs[1] = begun
    github.jobs[(1, attempt)] = [job_of_a_run(11, "plan the rollout", "failure")]
    waits: list[float] = []

    def ends(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            github.runs[1] = begun | {"status": "completed", "conclusion": "failure"}

    monkeypatch.setattr("blueprint.github.sleep", ends)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert len(waits) == 2
    assert result.startswith("Rollout: "), result
    assert github.reruns == ([1] if attempt == 1 else [])
    assert [issue["title"] for issue in github.issues.values()] == (
        [] if attempt == 1 else ["Rollout fails on main"]
    )


@pytest.mark.parametrize(
    ("event", "actor", "waited"),
    [
        # One that never ends, and one of which GitHub tells the end itself.
        ("repository_dispatch", "github-actions[bot]", LOOKS - 1),
        ("workflow_dispatch", "demo-release[bot]", 0),
        ("push", "github-actions[bot]", 0),
    ],
)
def test_the_bot_waits_only_for_a_run_that_nobody_else_tells_of(
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    event: str,
    actor: str,
    waited: int,
) -> None:
    github.runs[1] = run_of(1, event=event, status="in_progress") | {
        "conclusion": None,
        "actor": {"login": actor},
    }
    waits: list[float] = []
    monkeypatch.setattr("blueprint.github.sleep", waits.append)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert len(waits) == waited
    assert result.endswith("runs again, its next end counts.")
    assert writes(github) == []


def test_a_verification_of_a_published_release_that_never_started_runs_again(
    github: FakeGitHub,
) -> None:
    # The daily look watches the runs of the branch alone, so the end of the run
    # gives the verification of a tag its second try.
    github.runs[1] = run_of(
        1, name="Release verification", event="release", branch="v1.2.3"
    )
    github.jobs[(1, 1)] = []

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result.startswith("Release verification: ")
    assert "couldn't start" not in result
    assert writes(github) != []


def test_only_a_run_for_its_tag_closes_the_issue_of_a_published_release(
    github: FakeGitHub,
) -> None:
    # The weekly run checks the latest release, which a prerelease is not.
    name = "Release verification"
    github.runs[1] = run_of(
        1, name=name, event="release", branch="v1.2.3-rc.1", attempt=2
    )
    github.jobs[(1, 2)] = [job_of_a_run(11, "verify the release", "failure")]
    watch_run(api_of(github), REPO, 1, NOW)

    github.runs[2] = run_of(2, name=name, conclusion="success")
    assert watch_run(api_of(github), REPO, 2, NOW) == f"{name}: passes."
    assert github.issues[1]["state"] == "open"

    github.runs[3] = run_of(
        3, name=name, event="release", branch="v1.2.4", conclusion="success"
    )
    assert watch_run(api_of(github), REPO, 3, NOW) == f"{name}: passes."
    assert github.issues[1]["state"] == "open"

    # The same run again, once what was wrong is fixed; its id is that of the failure.
    github.runs[1] = run_of(
        1,
        name=name,
        event="release",
        branch="v1.2.3-rc.1",
        conclusion="success",
        attempt=3,
    )
    github.jobs[(1, 3)] = [job_of_a_run(12, "verify the release", "success")]
    result = watch_run(api_of(github), REPO, 1, NOW)
    assert result == f"{name}: passes again: closed #1."
    assert github.issues[1]["state"] == "closed"


def test_a_failing_release_opens_an_issue_beside_that_of_the_weekly_run(
    github: FakeGitHub,
) -> None:
    # An update of an open issue notifies nobody, and the release is news.
    name = "Release verification"
    github.runs[1] = run_of(1, name=name, attempt=2)
    github.jobs[(1, 2)] = [job_of_a_run(11, "verify the release", "failure")]
    watch_run(api_of(github), REPO, 1, NOW)

    github.runs[2] = run_of(2, name=name, event="release", branch="v1.2.3", attempt=2)
    github.jobs[(2, 2)] = [job_of_a_run(21, "verify the release", "failure")]
    watch_run(api_of(github), REPO, 2, NOW)

    assert github.issues[1]["title"] == f"{name} fails on main"
    assert github.issues[1]["state"] == "open"
    assert github.issues[2]["title"] == f"{name} fails on v1.2.3"
    assert github.issues[2]["state"] == "open"


@pytest.mark.parametrize(
    "changes",
    [
        # Any other workflow that a release starts is no check of the release.
        {"name": "Release", "event": "release"},
        # The name of the workflow on another branch counts as little as any other.
        {"name": "Release verification", "event": "push"},
        # A fork's release doesn't reach this repository's issues.
        {"name": "Release verification", "event": "release", "head": "someone/demo"},
    ],
)
def test_no_other_run_of_a_tag_counts(
    github: FakeGitHub, changes: dict[str, str]
) -> None:
    github.runs[1] = run_of(1, branch="v1.2.3", attempt=2, **changes)  # type: ignore[arg-type]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result.endswith("not a run of `main`, nothing to do.")
    assert writes(github) == []


def test_a_run_that_runs_again_counts_at_its_next_end(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, status="in_progress", conclusion=None, attempt=2)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: runs again, its next end counts."
    assert writes(github) == []


def test_a_run_that_github_does_not_know(github: FakeGitHub) -> None:
    assert watch_run(api_of(github), REPO, 9, NOW) == "GitHub doesn't know the run 9."


@pytest.mark.parametrize(
    ("conclusion", "said"), [("cancelled", "cancelled"), (None, "completed")]
)
def test_a_cancelled_run_is_no_failure(
    github: FakeGitHub, conclusion: str | None, said: str
) -> None:
    github.runs[1] = run_of(1, conclusion=conclusion)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"Release: ended as {said}: no failure."
    assert writes(github) == []


OUT_OF_TIME = "The job has exceeded the maximum execution time of 5m0s"


def test_a_job_that_ran_out_of_time_gets_a_second_try(github: FakeGitHub) -> None:
    # A job that hangs until its time limit ends as cancelled, even after its last step.
    github.runs[1] = run_of(1, conclusion="cancelled")
    github.jobs[(1, 1)] = [
        job_of_a_run(11, "release", "cancelled", [("Run it", "success")]),
        job_of_a_run(12, "notes", "success"),
    ]
    github.annotations[11] = [failure("failure", OUT_OF_TIME)]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: failed: runs the failed jobs once more."
    assert [write[:2] for write in writes(github)] == [
        ("POST", f"repos/{REPO}/actions/runs/1/rerun-failed-jobs")
    ]


def test_a_job_that_runs_out_of_time_twice_is_reported(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, conclusion="cancelled", attempt=2)
    github.jobs[(1, 2)] = [job_of_a_run(11, "release", "cancelled")]
    github.annotations[11] = [failure("failure", OUT_OF_TIME)]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: fails: opened #1."
    assert OUT_OF_TIME in github.issues[1]["body"]


@pytest.mark.parametrize("name", ["Release", "Findings"])
@pytest.mark.parametrize(
    ("job", "annotations"),
    [
        # A person or a newer run cancelled it, or a job that didn't run out of time;
        # in Findings also the newer run whose waiting job a second try replaced in
        # the group findings.
        ("cancelled", [failure("failure", "The operation was canceled.")]),
        ("cancelled", []),
        ("success", [failure("failure", OUT_OF_TIME)]),
    ],
)
def test_a_run_that_only_something_else_cancelled_is_no_failure(
    github: FakeGitHub, job: str, annotations: list[dict[str, str]], name: str
) -> None:
    github.runs[1] = run_of(1, name=name, conclusion="cancelled")
    github.jobs[(1, 1)] = [job_of_a_run(11, "release", job)]
    github.annotations[11] = annotations

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"{name}: ended as cancelled: no failure."
    assert writes(github) == []


@pytest.mark.parametrize("name", sorted(ONE_TRY))
def test_a_finding_is_reported_without_a_second_try(
    github: FakeGitHub, name: str
) -> None:
    github.runs[1] = run_of(1, name=name, path=FINDINGS)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"{name}: fails: opened #1."
    assert github.reruns == []
    assert "a job" in github.issues[1]["body"]


# The annotation of the step "Make sure that Harden-Runner blocks" of a job whose agent
# GitHub's outage of 8 November 2026 kept from downloading (decision 0134).
STOPPED_JOB = failure(
    "failure",
    "Harden-Runner couldn't download its agent, mostly in an outage of GitHub "
    "(https://www.githubstatus.com), so this job would reach every host, and it "
    "stops here instead. That is no problem of the change: run the job again.",
)


def stopped_job(number: int, name: str) -> dict[str, Any]:
    return job_of_a_run(
        number,
        name,
        "failure",
        [("Set up job", "success"), ("Make sure that Harden-Runner blocks", "failure")],
    )


def test_the_bot_reads_the_annotation_of_the_step_that_stops_a_job() -> None:
    # The step of every job that blocks, of which the job of Welcome is the one that a
    # workflow of a project copies, and the bot after the checks reads the same words.
    check = workflow_steps.step(
        "welcome.yml", "welcome", "Make sure that Harden-Runner blocks"
    )
    assert STOPPED in check["run"]
    assert STOPPED in STOPPED_JOB["message"]
    again = workflow_steps.step(
        "after-checks.yml", "stopped", "Run the jobs again that failed outside the code"
    )
    assert f'grep -qF "{STOPPED}"' in again["run"]


@pytest.mark.parametrize("name", sorted(ONE_TRY))
def test_a_workflow_of_one_try_that_harden_runner_stopped_gets_its_second_try(
    github: FakeGitHub, name: str
) -> None:
    # The failure was none of the workflow's, so the second try repeats nothing of it,
    # as for the job of Mutation that keeps its issue, after the hours of its mutants.
    github.runs[1] = run_of(1, name=name, path=FINDINGS)
    github.jobs[(1, 1)] = [
        job_of_a_run(11, "mutation", "success"),
        stopped_job(12, "mutation issue"),
    ]
    github.annotations[12] = [STOPPED_JOB]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == f"{name}: failed: runs the failed jobs once more."
    assert github.reruns == [1]
    assert github.issues == {}


def test_a_workflow_of_one_try_with_another_failure_gets_no_second_try(
    github: FakeGitHub,
) -> None:
    # A second try would measure the mutants again, for hours.
    github.runs[1] = run_of(1, name="Mutation", path=FINDINGS)
    github.jobs[(1, 1)] = [
        job_of_a_run(11, "mutation", "failure", [("Run the mutants", "failure")]),
        stopped_job(12, "mutation issue"),
    ]
    github.annotations[12] = [STOPPED_JOB]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Mutation: fails: opened #1."
    assert github.reruns == []


@pytest.mark.parametrize(
    ("conclusion", "annotations"),
    [("timed_out", []), ("cancelled", [failure("failure", OUT_OF_TIME)])],
)
def test_a_workflow_of_one_try_whose_job_ran_out_of_time_gets_no_second_try(
    github: FakeGitHub, conclusion: str, annotations: list[dict[str, str]]
) -> None:
    # A part of the mutants that hit its time limit in its step would run for hours
    # again, also beside a job that Harden-Runner stopped; so would one that GitHub
    # calls timed out without saying where.
    github.runs[1] = run_of(1, name="Mutation", path=FINDINGS)
    github.jobs[(1, 1)] = [
        job_of_a_run(
            11,
            "mutation (1/4)",
            conclusion,
            [("Set up job", "success"), ("Run the mutants", "cancelled")],
        ),
        job_of_a_run(12, "mutation report", "success"),
        stopped_job(13, "mutation issue"),
    ]
    github.annotations[11] = annotations
    github.annotations[13] = [STOPPED_JOB]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Mutation: fails: opened #1."
    assert github.reruns == []


def test_a_workflow_of_one_try_with_a_leg_that_its_matrix_cancelled_gets_its_second_try(
    github: FakeGitHub,
) -> None:
    # A leg that the stop of another cancelled failed through the stop alone.
    github.runs[1] = run_of(1, name="Mutation", path=FINDINGS)
    github.jobs[(1, 1)] = [
        stopped_job(11, "mutation (1/4)"),
        job_of_a_run(12, "mutation (2/4)", "cancelled"),
    ]
    github.annotations[11] = [STOPPED_JOB]
    github.annotations[12] = [failure("failure", "The operation was canceled.")]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Mutation: failed: runs the failed jobs once more."
    assert github.reruns == [1]


# The jobs of Findings that GitHub cancelled at their limit of 5 minutes outside their
# steps, as the jobs API lists their steps. #1116, run 45111195875: Set up job passed
# after 299 seconds, then every step of the job's own was skipped.
READ_THE_RECORD = "Findings / Read the record of the reported alerts"
SET_UP_LATE = [
    ("Set up job", "success"),
    ("Pre Block every host but GitHub's results service", "success"),
    ("Block every host but GitHub's results service", "skipped"),
    ("Make sure that Harden-Runner blocks", "skipped"),
    ("Wait until Harden-Runner lets the hosts through", "skipped"),
    ("Restore the record of the reported alerts", "skipped"),
    ("Check the record of the reported alerts", "skipped"),
    ("Wait until Harden-Runner has removed Docker", "success"),
    ("Post Block every host but GitHub's results service", "success"),
    ("Complete job", "success"),
]
# #969, run 43861587625: the limit came in Set up job.
ACCEPT = "Findings / Accept or report findings"
SET_UP_CANCELLED = [("Set up job", "cancelled")]
# #1098, run 45039209006: every step passed, and the limit came after the last one.
AFTER_THE_LAST_STEP = [
    ("Set up job", "success"),
    ("Pre Block every host but GitHub's", "success"),
    ("Block every host but GitHub's", "success"),
    ("Make sure that Harden-Runner blocks", "success"),
    ("Wait until Harden-Runner lets the hosts through", "success"),
    ("Make sure that GitHub names the commit of this workflow", "success"),
    ("Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "success"),
    ("Check out the issue assistant of this workflow", "success"),
    ("Look up the newest record of the reported alerts", "success"),
    ("Put the record of the reported alerts in place", "success"),
    ("Dismiss accepted findings and report the others", "success"),
    ("Keep the record of the reported alerts", "skipped"),
    ("Wait until Harden-Runner has removed Docker", "success"),
    ("Post Check out the issue assistant of this workflow", "success"),
    ("Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "success"),
    ("Post Block every host but GitHub's", "success"),
    ("Complete job", "success"),
]
# The hang of 1 and 2 November, run 41356208504: GitHub lists no step of the job any
# more, but the job carries the annotation, so it started.
DOWNLOAD = (
    "Failed to download action 'https://api.github.com/repos/step-security/"
    "harden-runner/tarball/9c5af2b'. Error: The request was canceled due to the "
    "configured HttpClient.Timeout of 100 seconds elapsing."
)
SET_UP_TIME = "in the set-up of the job"
AFTER_TIME = "in the runner after the last step of the job"
OUTSIDE = [
    pytest.param(READ_THE_RECORD, SET_UP_LATE, SET_UP_TIME, id="1116"),
    pytest.param(ACCEPT, SET_UP_CANCELLED, SET_UP_TIME, id="969"),
    pytest.param(ACCEPT, AFTER_THE_LAST_STEP, AFTER_TIME, id="1098"),
    pytest.param(ACCEPT, [], AFTER_TIME, id="without-steps"),
]


def timed_out_run(
    github: FakeGitHub,
    number: int,
    job: str,
    steps: list[tuple[str, str]],
    *,
    name: str = "Findings",
    attempt: int = 1,
    created: datetime = NOW - timedelta(hours=3),
) -> None:
    """A run of a workflow of one try whose job GitHub cancelled at its time limit, in
    its first attempt, beside a job that passed."""
    github.runs[number] = run_of(
        number,
        name=name,
        path=FINDINGS,
        event="workflow_run",
        conclusion="cancelled",
        attempt=attempt,
        created=created,
    )
    github.jobs[(number, 1)] = [
        job_of_a_run(number * 10, job, "cancelled", steps),
        job_of_a_run(number * 10 + 1, "Findings / the other job", "success"),
    ]
    github.annotations[number * 10] = [
        failure("failure", f"{OUT_OF_TIME}."),
        failure("warning", DOWNLOAD),
    ]


@pytest.mark.parametrize(("job", "steps", "place"), OUTSIDE)
def test_a_job_of_findings_that_ran_out_of_time_outside_its_steps_runs_once_more(
    github: FakeGitHub, job: str, steps: list[tuple[str, str]], place: str
) -> None:
    timed_out_run(github, 1, job, steps)

    result = watch_run(api_of(github), REPO, 1, NOW)

    own = job.removeprefix("Findings / ")
    assert result == (
        f"Findings: the job {own} ran out of its time {place}, outside the code: "
        "runs the failed jobs once more."
    )
    assert github.reruns == [1]
    assert github.issues == {}


@pytest.mark.parametrize("name", sorted(ONE_TRY - {"Findings"}))
@pytest.mark.parametrize(("job", "steps", "place"), OUTSIDE)
def test_a_workflow_that_searches_runs_again_only_after_a_time_out_in_its_set_up(
    github: FakeGitHub, job: str, steps: list[tuple[str, str]], place: str, name: str
) -> None:
    # A job that hung after its last step would run again from its start: a part of
    # Mutation for up to 350 minutes, and the property tests and the fuzzing would
    # search again.
    timed_out_run(github, 1, job, steps, name=name)

    result = watch_run(api_of(github), REPO, 1, NOW)

    if place == SET_UP_TIME:
        assert result.endswith(", outside the code: runs the failed jobs once more.")
        assert github.reruns == [1]
    else:
        assert result == f"{name}: fails: opened #1."
        assert github.reruns == []


@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
def test_a_job_that_harden_runner_stopped_beside_a_time_out_in_the_set_up_runs_again(
    github: FakeGitHub, conclusion: str
) -> None:
    timed_out_run(github, 1, READ_THE_RECORD, SET_UP_LATE)
    github.runs[1]["conclusion"] = conclusion
    github.jobs[(1, 1)].append(stopped_job(12, ACCEPT))
    github.annotations[12] = [STOPPED_JOB]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == (
        "Findings: the job Read the record of the reported alerts ran out of its time "
        "in the set-up of the job, outside the code: runs the failed jobs once more."
    )
    assert github.reruns == [1]


@pytest.mark.parametrize(
    ("steps", "again"),
    [
        # The time ran out in a step of the job's own, or the runner was lost in one.
        (
            [("Set up job", "success"), ("Dismiss accepted findings", "cancelled")],
            False,
        ),
        ([("Set up job", "success"), ("Dismiss accepted findings", None)], False),
        ([("Set up job", "success"), ("Dismiss accepted findings", "failure")], False),
        # A pre step is of an action of another repository, as is its download.
        (
            [
                ("Set up job", "success"),
                ("Pre Block every host", "cancelled"),
                ("Block every host", "skipped"),
                ("Complete job", "success"),
            ],
            True,
        ),
        # A job with no step of its own, which ran out of its time after its set-up.
        ([("Set up job", "success"), ("Complete job", "success")], True),
    ],
)
def test_a_job_that_ran_out_of_time_in_its_own_step_is_reported_at_once(
    github: FakeGitHub, steps: list[tuple[str, str | None]], again: bool
) -> None:
    timed_out_run(github, 1, ACCEPT, steps)  # type: ignore[arg-type]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert github.reruns == ([1] if again else [])
    assert (result == "Findings: fails: opened #1.") is not again


def test_a_job_of_findings_that_github_calls_timed_out_is_reported_at_once(
    github: FakeGitHub,
) -> None:
    # Without the annotation, nothing says where its time ran out.
    timed_out_run(github, 1, ACCEPT, AFTER_THE_LAST_STEP)
    github.runs[1]["conclusion"] = "failure"
    github.jobs[(1, 1)][0]["conclusion"] = "timed_out"
    github.annotations[10] = []

    assert watch_run(api_of(github), REPO, 1, NOW) == "Findings: fails: opened #1."
    assert github.reruns == []


def test_a_job_of_findings_that_runs_out_of_time_again_is_reported(
    github: FakeGitHub,
) -> None:
    timed_out_run(github, 1, ACCEPT, SET_UP_CANCELLED, attempt=2)
    github.jobs[(1, 2)] = github.jobs.pop((1, 1))

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Findings: fails: opened #1."
    assert github.reruns == []
    assert OUT_OF_TIME in github.issues[1]["body"]


def test_a_second_try_that_passes_says_which_attempt_it_healed(
    github: FakeGitHub,
) -> None:
    github.runs[1] = run_of(1, name="Findings", conclusion="success", attempt=2)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == (
        "Findings: passes at attempt 2, which healed the failure of attempt 1."
    )
    assert writes(github) == []


def earlier_time_out(
    github: FakeGitHub, number: int, job: str, days: float, *, attempt: int = 2
) -> None:
    """An earlier run of Findings whose job ran out of its time outside its steps at
    its first attempt, and which ran again."""
    created = NOW - timedelta(hours=3, days=days)
    timed_out_run(github, number, job, SET_UP_CANCELLED, created=created)
    github.workflow_runs.setdefault(1, []).append(
        run_of(
            number,
            name="Findings",
            path=FINDINGS,
            event="workflow_run",
            conclusion="success",
            attempt=attempt,
            created=created,
        )
    )
    del github.runs[number]


def test_a_time_out_outside_the_code_reaches_the_issue_from_its_third_time(
    github: FakeGitHub,
) -> None:
    earlier_time_out(github, 2, f"{ACCEPT} (1/2)", 2)
    earlier_time_out(github, 3, ACCEPT, 5)
    timed_out_run(github, 4, ACCEPT, AFTER_THE_LAST_STEP)

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result == (
        "Findings: the job Accept or report findings ran out of its time in the runner "
        "after the last step of the job, outside the code: runs the failed jobs once "
        "more, and fails: opened #1."
    )
    assert github.reruns == [4]
    body = github.issues[1]["body"]
    first = body.split("-->\n", 1)[1]
    assert first.startswith(
        "The job `Accept or report findings` ran out of its time outside the code for "
        "the third time in 7 days: in [the run of 2026-10-13 09:00 UTC]("
        f"https://github.com/{REPO}/actions/runs/4) in the runner after the last step "
        "of the job, in [the run of 2026-10-11 09:00 UTC]("
        f"https://github.com/{REPO}/actions/runs/2) in the set-up of the job and in "
        "[the run of 2026-10-08 09:00 UTC]"
    )
    assert "The code of the workflow failed in none of them" in first
    assert github.state_of(1)["third"] is True

    # Its second try passes, and the closing says again that it was the third time.
    github.runs[4] = run_of(4, name="Findings", path=FINDINGS, conclusion="success")
    github.runs[4]["run_attempt"] = 2
    github.jobs[(4, 2)] = [job_of_a_run(40, ACCEPT, "success")]

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result == "Findings: passes again: closed #1."
    assert "It was the third time in 7 days" in github.comments[1][-1]


def test_a_fourth_time_says_how_often(github: FakeGitHub) -> None:
    for number, days in ((2, 1), (3, 2), (5, 3)):
        earlier_time_out(github, number, ACCEPT, days)
    timed_out_run(github, 6, ACCEPT, SET_UP_CANCELLED)

    watch_run(api_of(github), REPO, 6, NOW)

    assert "outside the code 4 times in 7 days" in github.issues[1]["body"]


def test_a_third_time_updates_the_open_issue(github: FakeGitHub) -> None:
    number = github.add_issue(FINDINGS, run=1, attempt=1, failed=1, where="x")
    earlier_time_out(github, 2, ACCEPT, 1)
    earlier_time_out(github, 3, ACCEPT, 2)
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result.endswith(
        "runs the failed jobs once more, and fails in another "
        f"place: updated #{number}."
    )
    assert github.state_of(number)["third"] is True

    # A failure of the code that follows is no third time any more.
    github.runs[5] = run_of(5, name="Findings", path=FINDINGS, attempt=2)
    watch_run(api_of(github), REPO, 5, NOW)

    assert "third" not in github.state_of(number)
    assert "third time" not in github.issues[number]["body"]


@pytest.mark.parametrize(
    ("job", "days", "attempt", "step", "conclusion"),
    [
        # Another job, one from 8 days before, and one that never ran again.
        (READ_THE_RECORD, 2, 2, None, "cancelled"),
        (ACCEPT, 8, 2, None, "cancelled"),
        (ACCEPT, 2, 1, None, "cancelled"),
        # One whose time ran out in its own step, and one that passed.
        (ACCEPT, 2, 2, "cancelled", "cancelled"),
        (ACCEPT, 2, 2, None, "success"),
    ],
)
def test_other_time_outs_do_not_count(
    github: FakeGitHub,
    job: str,
    days: int,
    attempt: int,
    step: str | None,
    conclusion: str,
) -> None:
    earlier_time_out(github, 2, ACCEPT, 5)
    earlier_time_out(github, 3, job, days, attempt=attempt)
    other = github.jobs[(3, 1)][0]
    other["conclusion"] = conclusion
    if step:
        other["steps"].append({"name": "Dismiss accepted findings", "conclusion": step})
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result.endswith(": runs the failed jobs once more.")
    assert github.issues == {}


def test_the_look_back_stops_after_a_call_that_github_kept_failing(
    github: FakeGitHub,
) -> None:
    earlier_time_out(github, 2, ACCEPT, 1)
    earlier_time_out(github, 3, ACCEPT, 2)
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)
    github.fail[
        ("GET", f"repos/{REPO}/actions/runs/3/attempts/1/jobs?per_page=100")
    ] = 502

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result.endswith(
        ": runs the failed jobs once more; the runs before reached back only to "
        "2026-10-12 09:00 UTC, as GitHub kept failing."
    )
    assert github.reruns == [4]
    assert github.issues == {}


def test_the_look_back_stops_when_github_fails_its_list_of_runs(
    github: FakeGitHub,
) -> None:
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)
    since = stamp(NOW - timedelta(days=7, hours=3))
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs?branch=main&created=%3E%3D{since}"
            "&exclude_pull_requests=true&per_page=100&page=1",
        )
    ] = 502

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result.endswith(
        "; the runs before reached back only to 2026-10-13 09:00 UTC, as GitHub kept "
        "failing."
    )
    assert github.reruns == [4]


def test_the_look_back_stops_when_its_time_is_up(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier_time_out(github, 2, ACCEPT, 1)
    earlier_time_out(github, 3, ACCEPT, 2)
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)
    clock = iter([0.0, 1.0, float(LOOK_BACK_TIME)])
    monkeypatch.setattr(bot_health, "seconds", lambda: next(clock))

    result = watch_run(api_of(github), REPO, 4, NOW)

    assert result.endswith(
        ": runs the failed jobs once more; the runs before reached back only to "
        f"2026-10-12 09:00 UTC, as its time of {LOOK_BACK_TIME} seconds was up."
    )
    assert github.issues == {}


def test_the_look_back_reads_a_limited_number_of_pages(github: FakeGitHub) -> None:
    github.workflow_runs[1] = fillers(MOST_PAGES * 100 + 1)
    earlier_time_out(github, 2, ACCEPT, 1)
    timed_out_run(github, 3000, ACCEPT, SET_UP_CANCELLED)

    result = watch_run(api_of(github), REPO, 3000, NOW)

    last = NOW - timedelta(hours=3, minutes=MOST_PAGES * 100)
    assert result.endswith(
        "; the runs before reached back only to "
        f"{last:%Y-%m-%d %H:%M} UTC, as it reads 1,000 runs at most."
    )
    assert sum("&page=" in path for _, path in github.calls) == MOST_PAGES


def fillers(count: int) -> list[dict[str, Any]]:
    """Runs of Findings at their first attempt, which say nothing, every minute."""
    return [
        run_of(
            1000 + number,
            name="Findings",
            path=FINDINGS,
            conclusion="success",
            created=NOW - timedelta(hours=3, minutes=number + 1),
        )
        for number in range(count)
    ]


def test_the_look_back_counts_the_runs_it_listed_before_github_kept_failing(
    github: FakeGitHub,
) -> None:
    # A full first page that ends with two earlier time-outs, and a second page that
    # GitHub keeps failing.
    github.workflow_runs[1] = fillers(98)
    earlier_time_out(github, 2, ACCEPT, 1)
    earlier_time_out(github, 3, ACCEPT, 2)
    timed_out_run(github, 3000, ACCEPT, SET_UP_CANCELLED)
    since = stamp(NOW - timedelta(days=7, hours=3))
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs?branch=main&created=%3E%3D{since}"
            "&exclude_pull_requests=true&per_page=100&page=2",
        )
    ] = 502

    result = watch_run(api_of(github), REPO, 3000, NOW)

    assert result.endswith(
        ": runs the failed jobs once more, and fails: opened #1; the runs before "
        "reached back only to 2026-10-11 09:00 UTC, as GitHub kept failing."
    )
    assert github.reruns == [3000]
    assert github.state_of(1)["third"] is True


def test_the_look_back_stops_when_its_list_of_runs_took_its_time(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.workflow_runs[1] = fillers(98)
    earlier_time_out(github, 2, ACCEPT, 1)
    earlier_time_out(github, 3, ACCEPT, 2)
    timed_out_run(github, 3000, ACCEPT, SET_UP_CANCELLED)
    clock = iter([0.0, float(LOOK_BACK_TIME), float(LOOK_BACK_TIME)])
    monkeypatch.setattr(bot_health, "seconds", lambda: next(clock))

    result = watch_run(api_of(github), REPO, 3000, NOW)

    assert result.endswith(
        ": runs the failed jobs once more; the runs before reached back only to "
        f"2026-10-13 09:00 UTC, as its time of {LOOK_BACK_TIME} seconds was up."
    )
    assert sum("&page=" in path for _, path in github.calls) == 1
    assert github.reruns == [3000]
    assert github.issues == {}


def test_the_second_try_comes_before_the_look_back(github: FakeGitHub) -> None:
    earlier_time_out(github, 2, ACCEPT, 1)
    timed_out_run(github, 4, ACCEPT, SET_UP_CANCELLED)

    watch_run(api_of(github), REPO, 4, NOW)

    rerun = github.calls.index(
        ("POST", f"repos/{REPO}/actions/runs/4/rerun-failed-jobs")
    )
    listing = next(i for i, (_, path) in enumerate(github.calls) if "&page=" in path)
    assert rerun < listing


@pytest.mark.parametrize("name", sorted(EVENT_BOTS | OWN_ISSUE))
@pytest.mark.parametrize(
    ("event", "head"),
    [
        ("pull_request_target", "a-fork/demo"),
        ("pull_request_target", REPO),
        ("issue_comment", REPO),
        ("push", REPO),
        ("schedule", REPO),
    ],
)
def test_a_bot_that_harden_runner_stopped_runs_again(
    github: FakeGitHub, name: str, event: str, head: str
) -> None:
    github.runs[1] = run_of(1, name=name, event=event, head=head, branch="a-branch")
    github.jobs[(1, 1)] = [
        job_of_a_run(11, "check", "failure", [("Run the checks", "failure")]),
        stopped_job(12, "report"),
    ]
    github.annotations[12] = [failure("warning", "Node 26 is out"), STOPPED_JOB]

    result, done = watch_stop(api_of(github), REPO, 1)

    stopper = "Harden-Runner"
    if name in BEFORE_THE_TESTS:
        stopper += " or a set-up that failed before the tests"
    assert result == (
        f"{name}: {stopper} stopped a job of [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/1), so its failed jobs run once more."
    )
    assert done
    # No issue of the bot: the pull request shows the failure, or the workflow's own
    # issue does.
    assert writes(github) == [
        ("POST", f"repos/{REPO}/actions/runs/1/rerun-failed-jobs")
    ]


def test_a_bot_that_failed_for_another_reason_stays_failed(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, name="Welcome", event="pull_request_target")
    github.jobs[(1, 1)] = [
        job_of_a_run(11, "welcome", "failure", [("Welcome", "failure")]),
        # A job that the failure cancelled says nothing, whatever its annotations.
        job_of_a_run(12, "other", "cancelled", [("Wait", "cancelled")]),
    ]
    github.annotations[11] = [failure("failure", "GitHub answered 403: Forbidden")]
    github.annotations[12] = [STOPPED_JOB]

    result, done = watch_stop(api_of(github), REPO, 1)

    assert result == (
        "Welcome: Harden-Runner stopped no job of [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/1), which stays failed."
    )
    assert done
    assert writes(github) == []


# The error of a job of Newest PHP whose set-up failed at both tries (decision 1119).
BROKE = failure(
    "failure",
    "The job failed before its tests ran, so nothing in the code is wrong; setup-php "
    "or Composer failed at both tries, mostly in an outage. The bot-health bot runs "
    "the job once more, and no issue opens.",
    "Nothing in the code is wrong",
)


def broken_before_the_tests(number: int, name: str) -> dict[str, Any]:
    return job_of_a_run(
        number,
        name,
        "failure",
        [
            ("Set up job", "success"),
            ("Set up the newest PHP", "failure"),
            ("Set up the newest PHP once more", "failure"),
            ("Run the tests", "skipped"),
            ("Say that nothing in the code is wrong", "success"),
        ],
    )


def test_newest_php_runs_again_when_a_job_broke_before_its_tests(
    github: FakeGitHub,
) -> None:
    # setup-php failed at both tries in one job, while the other job's tests passed.
    github.runs[1] = run_of(1, name="Newest PHP", event="push")
    github.jobs[(1, 1)] = [
        broken_before_the_tests(11, "tests (newest PHP)"),
        job_of_a_run(12, "tests (oldest PHP)", "success"),
        job_of_a_run(13, "start the bot-health bot after a failure", "success"),
    ]
    github.annotations[11] = [BROKE]

    result, done = watch_stop(api_of(github), REPO, 1)

    assert BROKE_BEFORE in BROKE["message"]
    assert result == (
        "Newest PHP: Harden-Runner or a set-up that failed before the tests stopped a "
        "job of [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/1), so its failed jobs run once more."
    )
    assert done
    # No issue: the failure is none of the app's.
    assert writes(github) == [
        ("POST", f"repos/{REPO}/actions/runs/1/rerun-failed-jobs")
    ]


@pytest.mark.parametrize(
    ("name", "steps", "annotations"),
    [
        # The tests of the app failed: the workflow's own issue says so.
        (
            "Newest PHP",
            [("Set up job", "success"), ("Run the tests", "failure")],
            [failure("failure", "Failed asserting that false is true.")],
        ),
        # Another workflow can't claim the rule by its words.
        ("Newest Node", [("Run the checks", "failure")], [BROKE]),
    ],
)
def test_a_failure_of_the_tests_or_of_another_workflow_stays_failed(
    github: FakeGitHub,
    name: str,
    steps: list[tuple[str, str]],
    annotations: list[dict[str, str]],
) -> None:
    github.runs[1] = run_of(1, name=name, event="push")
    github.jobs[(1, 1)] = [job_of_a_run(11, "tests", "failure", steps)]
    github.annotations[11] = annotations

    result, done = watch_stop(api_of(github), REPO, 1)

    assert result.endswith(", which stays failed."), result
    assert done
    assert writes(github) == []


def test_the_daily_look_runs_newest_php_again_when_a_job_broke_before_its_tests(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Bot health didn't follow the run, as GitHub refused to start it.
    github.workflows = [workflow(5, "Newest PHP")]
    github.jobs[(50, 1)] = [broken_before_the_tests(500, "tests (oldest PHP)")]
    github.annotations[500] = [BROKE]
    github.workflow_runs[5] = [bot_run(50, "Newest PHP", event="push", workflow=5)]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [50]
    assert github.issues == {}
    assert summary.splitlines()[-1] == (
        "- `Newest PHP`: Harden-Runner or a set-up that failed before the tests "
        "stopped a job of [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/50), so its failed jobs run once "
        "more."
    )


@pytest.mark.parametrize(
    ("run", "result"),
    [
        (
            run_of(1, name="Welcome", status="in_progress", conclusion=None, attempt=2),
            "Welcome: runs again already, nothing to do.",
        ),
        (
            run_of(1, name="Welcome", attempt=2),
            "Welcome: runs again already, nothing to do.",
        ),
        (
            run_of(1, name="Welcome", conclusion="cancelled"),
            "Welcome: ended as cancelled, nothing to do.",
        ),
    ],
)
def test_a_bot_that_ran_again_or_did_not_fail_is_left_alone(
    github: FakeGitHub, run: dict[str, Any], result: str
) -> None:
    github.runs[1] = run
    github.jobs[(1, 1)] = [stopped_job(12, "welcome")]
    github.annotations[12] = [STOPPED_JOB]

    assert watch_stop(api_of(github), REPO, 1) == (result, True)
    assert writes(github) == []


def test_a_bot_that_another_bot_runs_again_first_is_theirs(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, name="Area labels", event="pull_request_target")
    github.jobs[(1, 1)] = [stopped_job(12, "labels")]
    github.annotations[12] = [STOPPED_JOB]
    github.rerun_by_another = run_of(1, name="Area labels", attempt=2)

    result, done = watch_stop(api_of(github), REPO, 1)

    assert result.endswith(", so another bot runs it again.")
    assert done


def test_a_bot_that_github_refuses_to_run_again_fails(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1, name="Area labels", event="pull_request_target")
    github.jobs[(1, 1)] = [stopped_job(12, "labels")]
    github.annotations[12] = [STOPPED_JOB]
    github.rerun_by_another = run_of(1, name="Area labels")

    result, done = watch_stop(api_of(github), REPO, 1)

    assert result.endswith(", and GitHub refused to run it again.")
    assert not done


def test_a_stopped_run_that_github_does_not_know(github: FakeGitHub) -> None:
    assert watch_stop(api_of(github), REPO, 7) == (
        "GitHub doesn't know the run 7.",
        True,
    )


def test_the_bot_waits_for_the_end_of_the_run_whose_last_job_started_it(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The last job of the bot starts the bot-health bot while its run still ends: the
    # bot asks again until the run has ended, then runs the stopped job once more.
    github.runs[1] = run_of(
        1, name="Welcome", event="pull_request_target", status="in_progress"
    )
    github.jobs[(1, 1)] = [stopped_job(12, "welcome")]
    github.annotations[12] = [STOPPED_JOB]
    waited: list[float] = []

    def wait(seconds: float) -> None:
        waited.append(seconds)
        if len(waited) == 2:
            github.runs[1] = run_of(1, name="Welcome", event="pull_request_target")

    monkeypatch.setattr(blueprint.github, "sleep", wait)

    result, done = watch_stop(api_of(github), REPO, 1)

    assert waited == [PAUSE, PAUSE]
    assert result.endswith(", so its failed jobs run once more.")
    assert done
    assert github.reruns == [1]


def test_the_bot_leaves_a_run_that_does_not_end_to_the_daily_look(
    github: FakeGitHub, waits: list[float]
) -> None:
    github.runs[1] = run_of(
        1, name="Area labels", event="pull_request_target", status="in_progress"
    )

    result, done = watch_stop(api_of(github), REPO, 1)

    # Four minutes in all, within the time limit of the job.
    assert waits == [PAUSE] * (LOOKS - 1)
    assert PAUSE * LOOKS <= 4 * 60
    assert result == (
        "Area labels: [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/1) still runs, so the daily look "
        "runs its failed jobs once more if Harden-Runner stopped one of them."
    )
    assert done
    assert writes(github) == []


def test_the_bot_stops_waiting_when_the_run_is_gone(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A run that GitHub no longer knows while the bot waits is not waited for with
    # its first, stale state.
    github.runs[1] = run_of(1, name="Commands", event="issue_comment", status="queued")
    waited: list[float] = []

    def wait(seconds: float) -> None:
        waited.append(seconds)
        del github.runs[1]

    monkeypatch.setattr(blueprint.github, "sleep", wait)

    assert watch_stop(api_of(github), REPO, 1) == (
        "GitHub doesn't know the run 1 any more.",
        True,
    )
    assert waited == [PAUSE]
    assert writes(github) == []


def test_the_bot_stops_waiting_when_someone_runs_the_run_again(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.runs[1] = run_of(1, name="Commands", event="issue_comment", status="queued")

    def wait(seconds: float) -> None:
        github.runs[1] = run_of(
            1, name="Commands", event="issue_comment", status="queued", attempt=2
        )

    monkeypatch.setattr(blueprint.github, "sleep", wait)

    assert watch_stop(api_of(github), REPO, 1) == (
        "Commands: runs again already, nothing to do.",
        True,
    )
    assert writes(github) == []


@pytest.mark.parametrize(
    ("name", "event"),
    [
        # A run of another workflow has its own second try: Bot health follows its
        # end, or the bots after the checks do.
        ("Release", "push"),
        ("Lint", "pull_request"),
        # None of the bots runs on pull_request: a fork's workflow of that name.
        ("Welcome", "pull_request"),
    ],
)
def test_a_start_by_hand_for_another_run_does_nothing(
    github: FakeGitHub, name: str, event: str
) -> None:
    github.runs[1] = run_of(1, name=name, event=event, head="a-fork/demo")
    github.jobs[(1, 1)] = [stopped_job(12, "a job")]
    github.annotations[12] = [STOPPED_JOB]

    assert watch_stop(api_of(github), REPO, 1) == (
        f"{name}: neither a bot of events nor a workflow with an issue of its own, "
        "nothing to do.",
        True,
    )
    assert writes(github) == []


def test_the_workflows_with_a_last_job_are_the_bots_that_bot_health_runs_again() -> (
    None
):
    assert LAST_JOB == EVENT_BOTS | OWN_ISSUE
    # The issue assistant's caller carries the last job of its template's variant,
    # not the blueprint's, so it is no workflow of LAST_JOB, each of which carries
    # that one.
    assert not ISSUE_BOTS & LAST_JOB
    assert {"issues", "issue_comment"} == ISSUE_EVENTS


def assistant_jobs(github: FakeGitHub, number: int) -> None:
    """The jobs of a run of the issue assistant whose job that checks and posts the
    analysis Harden-Runner stopped, after the analysis passed."""
    github.jobs[(number, 1)] = [
        job_of_a_run(number * 10 + 1, "assistant / Handle the event", "success"),
        job_of_a_run(number * 10 + 2, "assistant / Analyze", "success"),
        stopped_job(number * 10 + 3, "assistant / Check and post the analysis"),
    ]
    github.annotations[number * 10 + 3] = [STOPPED_JOB]


@pytest.mark.parametrize("event", sorted(ISSUE_EVENTS))
def test_a_first_answer_that_harden_runner_stopped_runs_again(
    github: FakeGitHub, event: str
) -> None:
    # A start by hand with the run gives it the second try of a bot of events: only
    # the failed job runs again, which posts the analysis that the job that passed
    # kept, without the AI engine (#1052).
    github.runs[1] = run_of(1, name="Issue assistant", event=event)
    assistant_jobs(github, 1)

    result, done = watch_stop(api_of(github), REPO, 1)

    assert result == (
        "Issue assistant: Harden-Runner stopped a job of [the run of 2026-10-13 "
        f"09:00 UTC](https://github.com/{REPO}/actions/runs/1), so its failed jobs "
        "run once more."
    )
    assert done
    # No issue of the bot: the second try posts the first answer.
    assert writes(github) == [
        ("POST", f"repos/{REPO}/actions/runs/1/rerun-failed-jobs")
    ]


@pytest.mark.parametrize("event", ["workflow_dispatch", "pull_request", "schedule"])
def test_a_run_of_the_issue_assistant_for_no_event_of_an_issue_stays_as_it_is(
    github: FakeGitHub, event: str
) -> None:
    # A run by hand is its maintainer's own, whose first job would check the role of
    # whoever ran it again; the issue assistant runs neither for a pull request nor
    # on a schedule, so such a run is a fork's workflow that only took the name.
    github.runs[1] = run_of(1, name="Issue assistant", event=event)
    assistant_jobs(github, 1)

    assert watch_stop(api_of(github), REPO, 1) == (
        "Issue assistant: runs once more for an event of an issue only, not for "
        f"{event}, nothing to do.",
        True,
    )
    assert writes(github) == []


def bot_run(
    number: int,
    name: str,
    *,
    event: str = "pull_request_target",
    attempt: int = 1,
    created: datetime = NOW - timedelta(hours=3),
    workflow: int = 2,
) -> dict[str, Any]:
    """A failed run of a bot of events, of the branch of a pull request."""
    return run_of(
        number,
        name=name,
        path=f".github/workflows/w{workflow}.yml",
        event=event,
        branch="feat/a-change",
        attempt=attempt,
        created=created,
        workflow=workflow,
    )


def test_the_daily_look_runs_a_bot_again_whose_last_job_did_not_start_bot_health(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Harden-Runner stopped the job of the bot, and GitHub refused the start of Bot
    # health to the token of a run that Dependabot started, or Harden-Runner stopped
    # the last job too: nothing else runs the bot again.
    github.workflows = [
        workflow(2, "Dependabot maintenance"),
        workflow(3, "Welcome", state="disabled_manually"),
        workflow(4, "Release"),
    ]
    refused = job_of_a_run(
        21,
        "start the bot-health bot after a failure",
        "failure",
        [("Start the bot-health bot", "failure")],
    )
    github.jobs[(20, 1)] = [stopped_job(200, "auto-merge"), refused]
    github.annotations[200] = [STOPPED_JOB]
    github.annotations[21] = [failure("failure", "The bot-health bot didn't start")]
    github.jobs[(16, 1)] = [stopped_job(160, "auto-merge"), stopped_job(161, "bot")]
    github.annotations[160] = [STOPPED_JOB]
    github.annotations[161] = [STOPPED_JOB]
    for number in (17, 18, 19, 30):
        github.jobs[(number, 1)] = [stopped_job(number * 10, "auto-merge")]
        github.annotations[number * 10] = [STOPPED_JOB]
    github.jobs[(15, 1)] = [
        job_of_a_run(150, "auto-merge", "failure", [("Merge", "failure")])
    ]
    github.annotations[150] = [failure("failure", "GitHub answered 403: Forbidden")]
    github.workflow_runs[2] = [
        bot_run(20, "Dependabot maintenance"),
        bot_run(16, "Dependabot maintenance", event="push"),
        # Bot health ran it again already, ...
        bot_run(17, "Dependabot maintenance", attempt=2),
        # ... a fork's workflow that only took the name, ...
        bot_run(18, "Dependabot maintenance", event="pull_request"),
        # ... a failure that is no stop of Harden-Runner, ...
        bot_run(15, "Dependabot maintenance"),
        # ... and one before the days that the look goes back are left alone.
        bot_run(19, "Dependabot maintenance", created=NOW - STOPPED_SINCE * 2),
    ]
    # A workflow that is switched off, and one that isn't a bot of events.
    github.workflow_runs[3] = [bot_run(30, "Welcome", workflow=3)]
    github.workflow_runs[4] = [run_of(40, name="Release", conclusion="success")]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [20, 16]
    assert github.issues == {}
    assert summary.splitlines()[-4:] == [
        "#### Runs that Harden-Runner stopped",
        "",
        "- `Dependabot maintenance`: Harden-Runner stopped a job of [the run of "
        f"2026-10-13 09:00 UTC](https://github.com/{REPO}/actions/runs/20), so its "
        "failed jobs run once more.",
        "- `Dependabot maintenance`: Harden-Runner stopped a job of [the run of "
        f"2026-10-13 09:00 UTC](https://github.com/{REPO}/actions/runs/16), so its "
        "failed jobs run once more.",
    ]


def assistant_run(
    number: int, *, event: str = "issues", conclusion: str = "failure"
) -> dict[str, Any]:
    """A run of the issue assistant on the default branch, as every run of it is."""
    return run_of(
        number,
        name="Issue assistant",
        path=".github/workflows/w6.yml",
        event=event,
        conclusion=conclusion,
        workflow=6,
    )


def test_the_daily_look_gives_a_first_answer_that_harden_runner_stopped_its_second_try(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Nothing starts Bot health for a run of the issue assistant yet, so the daily look
    # gives it its second try, a day late at the latest (#1052).
    github.workflows = [workflow(6, "Issue assistant")]
    for number in (63, 62, 61):
        assistant_jobs(github, number)
    github.workflow_runs[6] = [
        assistant_run(63, event="issue_comment"),
        # A run by hand is its maintainer's own.
        assistant_run(62, event="workflow_dispatch"),
        assistant_run(61),
        assistant_run(60, conclusion="success"),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [63, 61]
    # The look at the workflow passes over the runs that run once more, so it opens
    # no issue that their second try would close again; the run by hand that failed
    # gets its issue as before.
    [issue] = github.issues.values()
    assert "actions/runs/62" in issue["body"]
    assert "actions/runs/63" not in issue["body"]
    assert summary.splitlines()[-2:] == [
        "- `Issue assistant`: Harden-Runner stopped a job of [the run of 2026-10-13 "
        f"09:00 UTC](https://github.com/{REPO}/actions/runs/63), so its failed jobs "
        "run once more.",
        "- `Issue assistant`: Harden-Runner stopped a job of [the run of 2026-10-13 "
        f"09:00 UTC](https://github.com/{REPO}/actions/runs/61), so its failed jobs "
        "run once more.",
    ]


def release_run(
    number: int,
    *,
    conclusion: str | None = "failure",
    status: str = "completed",
    attempt: int = 1,
    head: str = REPO,
    created: datetime = NOW - timedelta(hours=3),
) -> dict[str, Any]:
    """A run of Release verification that a release published by hand started."""
    return run_of(
        number,
        name="Release verification",
        path=".github/workflows/w5.yml",
        event="release",
        branch="v1.2.3",
        head=head,
        status=status,
        conclusion=conclusion,
        attempt=attempt,
        created=created,
        workflow=5,
    )


def test_the_daily_look_gives_a_release_published_by_hand_its_second_try(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The end of the run reaches Bot health by the filter v* of its branches; should
    # GitHub not match the tag, the daily look runs the failed jobs once more instead.
    github.workflows = [workflow(5, "Release verification")]
    github.workflow_runs[5] = [
        release_run(51),
        run_of(50, name="Release verification", conclusion="success", workflow=5),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [51]
    assert (
        "| `Release verification` | passes; the release `v1.2.3` that someone "
        "published: failed: runs the failed jobs once more |"
    ) in summary


def test_the_daily_look_reports_a_release_published_by_hand_that_failed_again(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.workflows = [workflow(5, "Release verification")]
    github.workflow_runs[5] = [
        release_run(51, attempt=2),
        run_of(50, name="Release verification", conclusion="success", workflow=5),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)
    # The second look finds the issue that the first one opened, as one finds the
    # issue that the end of the run opened.
    again, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == []
    [issue] = github.issues.values()
    assert issue["title"] == "Release verification fails on v1.2.3"
    assert "published: fails: opened #1 |" in summary
    assert "published: fails: #1 has this run |" in again


@pytest.mark.parametrize(
    ("run", "state"),
    [
        (
            release_run(51, conclusion="success"),
            "passes; the release `v1.2.3` that someone published: passes",
        ),
        (release_run(51, status="in_progress", conclusion=None), "passes"),
        (release_run(51, head="a-fork/demo"), "passes"),
        (release_run(51, created=NOW - STOPPED_SINCE), "passes"),
    ],
)
def test_the_daily_look_leaves_a_release_alone_that_passed_or_is_not_its_own(
    github: FakeGitHub, tmp_path: Path, run: dict[str, Any], state: str
) -> None:
    github.workflows = [workflow(5, "Release verification")]
    github.workflow_runs[5] = [
        run,
        run_of(50, name="Release verification", conclusion="success", workflow=5),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == []
    assert github.issues == {}
    assert f"| `Release verification` | {state} |" in summary


@pytest.mark.parametrize(("status", "healthy"), [(503, True), (422, False)])
def test_the_daily_look_at_the_stopped_bots_waits_out_an_outage(
    github: FakeGitHub, tmp_path: Path, status: int, healthy: bool
) -> None:
    github.workflows = [workflow(2, "Welcome")]
    since = stamp(NOW - STOPPED_SINCE)
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/2/runs?status=failure"
            f"&created=%3E%3D{since}&exclude_pull_requests=true&per_page=100",
        )
    ] = status
    notices: list[str] = []

    summary, looked = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    assert looked is healthy
    assert summary.splitlines()[-3:] == [
        "#### Runs that Harden-Runner stopped",
        "",
        f"Couldn't look: `GitHub answered {status}: simulated failure`",
    ]
    assert len(notices) == int(healthy)


def own_run(
    number: int,
    *,
    conclusion: str = "failure",
    attempt: int = 1,
    created: datetime = NOW - timedelta(hours=3),
) -> dict[str, Any]:
    """A run of Bot health that the end of another workflow started."""
    return run_of(
        number,
        name="Bot health",
        path=OWN_WORKFLOW,
        event="workflow_run",
        conclusion=conclusion,
        attempt=attempt,
        created=created,
    )


def stopped_own_run(
    github: FakeGitHub, number: int, *, attempt: int = 1, created: datetime = NOW
) -> dict[str, Any]:
    """A run of Bot health whose job Harden-Runner stopped."""
    github.jobs[(number, attempt)] = [stopped_job(number * 10, "run")]
    github.annotations[number * 10] = [STOPPED_JOB]
    return own_run(number, attempt=attempt, created=created - timedelta(hours=3))


def test_the_daily_look_runs_a_run_of_bot_health_again_that_harden_runner_stopped(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Bot health can't follow its own end, so nothing else runs these again.
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW)]
    github.jobs[(31, 1)] = [
        job_of_a_run(310, "run", "failure", [("Run the failed jobs", "failure")])
    ]
    github.annotations[310] = [failure("failure", "GitHub answered 403: Forbidden")]
    github.workflow_runs[1] = [
        # The latest run passed, so the look at the workflow opens no issue.
        own_run(40, conclusion="success"),
        # Stopped at its first attempt, and still failed.
        stopped_own_run(github, 35),
        # A run that ran again is left to that attempt, ...
        stopped_own_run(github, 34, attempt=2),
        # ... one whose other job ran out of its time failed in that one too, ...
        stopped_own_run(github, 33),
        # ... one that failed for another reason stays failed, ...
        own_run(31),
        # ... and one before the days that the look goes back is no longer looked at.
        stopped_own_run(github, 30, created=NOW - STOPPED_SINCE - timedelta(hours=1)),
    ]
    github.jobs[(33, 1)].append(job_of_a_run(331, "look", "cancelled"))
    github.annotations[331] = [failure("failure", OUT_OF_TIME)]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [35]
    assert github.issues == {}
    assert summary.splitlines()[6:] == [
        "| `Bot health` | passes |",
        "",
        "#### Runs that Harden-Runner stopped",
        "",
        "- `Bot health`: Harden-Runner stopped a job of [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/35), so its failed jobs run once "
        "more.",
    ]


@pytest.mark.parametrize("state", ["active", "disabled_manually"])
def test_the_daily_look_says_nothing_of_bot_health_when_harden_runner_stopped_none(
    github: FakeGitHub, tmp_path: Path, state: str
) -> None:
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW, state=state)]
    github.workflow_runs[1] = [own_run(40, conclusion="success")]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == []
    assert "Harden-Runner stopped" not in summary


def test_the_daily_look_fails_when_github_refuses_to_run_bot_health_again(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW)]
    github.workflow_runs[1] = [own_run(40, conclusion="success")]
    github.workflow_runs[1].append(stopped_own_run(github, 35))
    github.rerun_by_another = own_run(35)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert not healthy
    assert summary.splitlines()[-1].endswith(
        "/actions/runs/35), and GitHub refused to run it again."
    )


@pytest.mark.parametrize(("status", "healthy"), [(503, True), (422, False)])
def test_the_daily_look_at_the_stopped_runs_of_bot_health_waits_out_an_outage(
    github: FakeGitHub, tmp_path: Path, status: int, healthy: bool
) -> None:
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW)]
    github.workflow_runs[1] = [own_run(40, conclusion="success")]
    since = stamp(NOW - STOPPED_SINCE)
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs?branch=main&event=workflow_run"
            f"&status=failure&created=%3E%3D{since}&exclude_pull_requests=true"
            "&per_page=100",
        )
    ] = status
    notices: list[str] = []

    summary, looked = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    # An outage is no failure of the bot: the next day's look catches up.
    assert looked is healthy
    assert summary.splitlines()[-1] == (
        f"Couldn't look: `GitHub answered {status}: simulated failure`"
    )
    assert len(notices) == int(healthy)


def test_the_daily_look_opens_no_issue_for_a_stopped_run_of_bot_health_it_runs_again(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The latest finished run of Bot health is the stopped one: its second try comes
    # after the look, so the look goes by the run before it and opens no issue.
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW)]
    github.workflow_runs[1] = [
        stopped_own_run(github, 35),
        own_run(31, conclusion="success"),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reruns == [35]
    assert github.issues == {}
    assert "| `Bot health` | passes |" in summary


@pytest.mark.parametrize(("status", "outage"), [(503, True), (403, False)])
def test_the_daily_look_waits_out_an_outage_while_it_runs_bot_health_again(
    github: FakeGitHub, tmp_path: Path, status: int, outage: bool
) -> None:
    github.workflows = [workflow(1, "Bot health", path=OWN_WORKFLOW)]
    github.workflow_runs[1] = [
        own_run(40, conclusion="success"),
        stopped_own_run(github, 35),
    ]
    github.fail[("POST", f"repos/{REPO}/actions/runs/35/rerun-failed-jobs")] = 422
    github.fail[("GET", f"repos/{REPO}/actions/runs/35")] = status
    notices: list[str] = []

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    # An outage is no failure of the bot, any other error is.
    assert healthy is outage
    assert summary.splitlines()[-1] == (
        f"Couldn't look: `GitHub answered {status}: simulated failure`"
    )
    assert len(notices) == int(outage)


@pytest.mark.parametrize(("conclusion", "counts"), [("success", True), (None, False)])
def test_a_late_second_try_of_bot_health_leaves_a_run_that_a_newer_one_follows(
    github: FakeGitHub, conclusion: str | None, counts: bool
) -> None:
    # A stopped run of Bot health that the nightly look runs again a day late looks
    # at an end that a newer run of the bot may have followed: then that one counts.
    github.runs[1] = run_of(1, created=NOW - timedelta(days=1))
    github.workflow_runs[1] = [
        run_of(
            2,
            conclusion=conclusion,
            status="completed" if conclusion else "in_progress",
        ),
        run_of(1, created=NOW - timedelta(days=1)),
    ]

    result = watch_run(api_of(github), REPO, 1, NOW)

    if counts:
        assert result == (
            "Release: a newer run ended after [the run of 2026-10-12 12:00 UTC]"
            f"(https://github.com/{REPO}/actions/runs/1), so that one counts, nothing "
            "to do."
        )
        assert github.reruns == []
    else:
        assert result == "Release: failed: runs the failed jobs once more."
        assert github.reruns == [1]
    assert github.issues == {}


# The runs that GitHub ended before their jobs in its outage of 9 November 2026, from
# 18:09 to 18:14 UTC, as the bots of the blueprint's repositories saw them: Bot health,
# After the checks, Update branches, Findings and Issue lifecycle, by the dozen.
OUTAGE = {
    # Run 42672089408 of Bot health, "No jobs were run".
    "no job": [],
    # Run 42672085130 of Bot health: a job without a step, a runner or an annotation.
    "a job that never started": [never_started(11, "look at the end of a bot's run")],
    # Run 42671375200 of Findings, "All jobs were successful": GitHub never created
    # the second job, and run 42671974188 of Bot health, whose one job skipped.
    "only jobs that passed or skipped": [
        job_of_a_run(
            11, "Findings / Read the record of the reported alerts", "success"
        ),
        job_of_a_run(12, "look after every workflow", "skipped", []),
    ],
}


@pytest.mark.parametrize("jobs", OUTAGE.values(), ids=OUTAGE)
@pytest.mark.parametrize(
    ("name", "path"),
    [
        ("Findings", FINDINGS),
        ("Update branches", ".github/workflows/update-branches.yml"),
        ("Release", RELEASE),
    ],
)
@pytest.mark.parametrize("attempt", [1, 2])
def test_the_end_of_a_run_that_github_could_not_start_starts_nothing(
    github: FakeGitHub,
    jobs: list[dict[str, Any]],
    name: str,
    path: str,
    attempt: int,
) -> None:
    # Another try while GitHub fails would fail too, and an issue would mail about
    # nothing that a person can fix (decision 0136).
    github.runs[1] = run_of(1, name=name, path=path, attempt=attempt)
    github.jobs[(1, attempt)] = jobs
    github.add_issue(path, run=0, failed=1)
    notices: list[str] = []

    result = watch_run(api_of(github), REPO, 1, NOW, notices)

    later = (
        "the daily look runs it again"
        if attempt == 1
        else "the daily look reports it if its last attempt never started either"
    )
    assert result == (
        f"{name}: GitHub couldn't start [the run of 2026-10-13 09:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/1), so there is nothing to report; "
        f"{later}."
    )
    assert writes(github) == []
    assert notices == [
        f"::notice title=GitHub is unavailable::GitHub couldn't start the run 1 of "
        f"{name}, as in an outage of GitHub (https://www.githubstatus.com), so the "
        "bot leaves it alone instead of trying again while GitHub fails. Nothing of "
        "the code or the bots failed."
    ]


def test_the_end_of_a_run_that_github_could_not_start_needs_no_list_of_notices(
    github: FakeGitHub,
) -> None:
    github.runs[1] = run_of(1)
    github.jobs[(1, 1)] = []

    assert "GitHub couldn't start" in watch_run(api_of(github), REPO, 1, NOW)
    assert writes(github) == []


def test_a_job_without_a_step_that_says_why_it_failed_is_a_failure(
    github: FakeGitHub,
) -> None:
    # GitHub couldn't evaluate the condition or the matrix of the job: the workflow
    # is wrong, and a person must fix it.
    github.runs[1] = run_of(1)
    github.jobs[(1, 1)] = [never_started(11, "release")]
    github.annotations[11] = [
        failure("failure", "Error when evaluating 'strategy' for job 'release'.")
    ]

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: failed: runs the failed jobs once more."
    assert github.reruns == [1]


def test_a_failure_in_a_step_is_one_beside_a_job_that_never_started(
    github: FakeGitHub,
) -> None:
    github.runs[1] = run_of(1)
    github.jobs[(1, 1)] = [
        never_started(11, "e2e"),
        job_of_a_run(12, "test", "failure", [("Run the tests", "failure")]),
    ]

    assert watch_run(api_of(github), REPO, 1, NOW) == (
        "Release: failed: runs the failed jobs once more."
    )


def lost_run(github: FakeGitHub, tmp_path: Path, number: int, attempt: int) -> None:
    """A workflow whose latest run GitHub couldn't start."""
    write(tmp_path, number, SCHEDULED)
    github.workflows.append(workflow(number, f"Clean-up {number}"))
    github.workflow_runs[number] = [
        run_of(
            number * 10,
            name=f"Clean-up {number}",
            path=f".github/workflows/w{number}.yml",
            created=NOW - timedelta(hours=7),
            attempt=attempt,
        )
    ]
    github.jobs[(number * 10, attempt)] = []


def test_the_daily_look_runs_a_run_again_that_github_could_not_start(
    github: FakeGitHub, tmp_path: Path
) -> None:
    lost_run(github, tmp_path, 1, attempt=1)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reran == [10]
    assert github.issues == {}
    assert github.dispatched == []
    assert summary.splitlines()[6:] == [
        "| `Clean-up 1` | GitHub couldn't start [the run of 2026-10-13 05:00 UTC]"
        f"(https://github.com/{REPO}/actions/runs/10): runs it again |"
    ]


def test_the_daily_look_runs_only_a_few_runs_again_at_once(
    github: FakeGitHub, tmp_path: Path
) -> None:
    for number in range(1, MOST_STARTS + 2):
        lost_run(github, tmp_path, number, attempt=1)

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.reran) == MOST_STARTS
    assert summary.splitlines()[-1].endswith(
        f": runs it again in a later look, {MOST_STARTS} a day |"
    )


def test_the_daily_look_reports_a_run_that_github_could_not_start_again(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Its second try failed the same way: no outage lasts that long, so a person looks.
    lost_run(github, tmp_path, 1, attempt=2)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.reran == []
    assert len(github.issues) == 1
    assert "The run names no failed job" in github.issues[1]["body"]
    assert "fails: opened #1" in summary


def test_the_daily_look_waits_out_an_outage_of_github(
    github: FakeGitHub, tmp_path: Path, waits: list[float]
) -> None:
    github.workflows = [workflow(1, "First"), workflow(2, "Second")]
    for number in (1, 2):
        github.fail[
            (
                "GET",
                f"repos/{REPO}/actions/workflows/{number}/runs"
                "?branch=main&exclude_pull_requests=true&per_page=50",
            )
        ] = 503
    notices: list[str] = []

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    # The next day's look catches up; no failed run mails anyone.
    assert healthy
    assert summary.splitlines()[6] == (
        "| `First` | couldn't look: `GitHub answered 503: simulated failure` |"
    )
    assert len(notices) == 1
    assert notices[0].startswith(
        "::notice title=GitHub is unavailable::GitHub kept failing (GitHub answered "
        "503: simulated failure)"
    )
    # Every request is asked again, until the budget of the waits is spent.
    assert waits == [10, 20, 40, 10, 20]


def test_a_run_that_github_could_not_start_is_reported_at_once(
    github: FakeGitHub,
) -> None:
    github.runs[1] = run_of(1, conclusion="startup_failure")

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: fails: opened #1."
    assert github.reruns == []
    assert "GitHub couldn't start the run" in github.issues[1]["body"]
    assert not any("/jobs" in path for _, path in github.calls)


@pytest.mark.parametrize(
    "latest",
    [
        {"run_attempt": 2, "status": "queued"},
        {"run_attempt": 2, "status": "completed"},
        {"run_attempt": 1, "status": "in_progress"},
    ],
)
def test_another_bot_may_run_it_again_first(
    github: FakeGitHub, latest: dict[str, Any]
) -> None:
    github.runs[1] = run_of(1)
    github.rerun_by_another = {**run_of(1), **latest}

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: failed: another bot runs it again."
    assert github.issues == {}


def test_a_second_try_that_github_refuses_is_reported(github: FakeGitHub) -> None:
    github.runs[1] = run_of(1)
    github.rerun_by_another = run_of(1)

    result = watch_run(api_of(github), REPO, 1, NOW)

    assert result == "Release: fails: opened #1 (GitHub refused to run it again)."


def test_the_failed_jobs_name_their_place_and_their_first_error(
    github: FakeGitHub,
) -> None:
    run = Run.of(run_of(1, attempt=2))
    github.jobs[(1, 2)] = [
        job_of_a_run(1, "only cancelled", "cancelled", [("Wait", "cancelled")]),
        job_of_a_run(2, "passed", "success"),
    ]
    github.fail[("GET", f"repos/{REPO}/check-runs/1/annotations?per_page=50")] = 403

    (found,) = failures(api_of(github), REPO, run)

    assert (found.job, found.step, found.error) == ("only cancelled", "Wait", "")

    github.jobs[(1, 2)] = [
        {**job_of_a_run(number, f"job {number}", "failure"), "steps": None}
        for number in range(MOST_JOBS + 2)
    ]
    github.annotations[0] = [failure("failure", "Process completed with exit code 2.")]
    found_all = failures(api_of(github), REPO, run)

    assert len(found_all) == MOST_JOBS
    assert found_all[0].step == ""
    # Only the annotation that every failed step gets: better than none.
    assert found_all[0].error == "Process completed with exit code 2."
    assert found_all[1].error == ""


def test_the_first_error_is_the_jobs_own_before_the_coachs_and_the_exit_code(
    github: FakeGitHub,
) -> None:
    run = Run.of(run_of(1, attempt=2))
    github.jobs[(1, 2)] = [
        job_of_a_run(1, "downstream", "failure", [("Run", "failure")])
    ]
    exit_code = failure("failure", "Process completed with exit code 1.")
    coach = failure(
        "failure",
        "The update of a repository … failed, or leaves a conflict …",
        f"{COACH_PREFIX}The update of the repositories that take the blueprint",
    )
    own = failure(
        "failure",
        "description differs from the answers of Dennis-Otto/homedarts-for-autodarts",
    )
    # The step *Explain the failure* runs last, but GitHub happened to list it first.
    github.annotations[1] = [
        coach,
        exit_code,
        failure("warning", "A warning is no error"),
        {"annotation_level": "failure", "message": "No title at all"},
        own,
    ]

    (found,) = failures(api_of(github), REPO, run)

    assert found.error == "No title at all"

    github.annotations[1] = [coach, exit_code, own]

    assert failures(api_of(github), REPO, run)[0].error == own["message"]

    # A job that reported nothing of its own, such as Links: the coach's explanation
    # says more than the exit code.
    github.annotations[1] = [exit_code, coach]

    assert failures(api_of(github), REPO, run)[0].error == coach["message"]

    github.annotations[1] = [exit_code]

    assert failures(api_of(github), REPO, run)[0].error == exit_code["message"]

    # Another error of the coach, such as the one about signatures, has no PR coach in
    # its title: it is an error of the job.
    github.annotations[1] = [
        coach,
        failure("failure", "Unsigned", "No verified signature"),
    ]

    assert failures(api_of(github), REPO, run)[0].error == "Unsigned"


def test_text_of_a_run_stays_plain_code_in_a_table() -> None:
    assert code("") == ""
    assert code("\n  \n") == ""
    assert code("\n first `line` | @someone\x1b[31m\nsecond") == (
        "`first 'line' \\| @someone [31m`"
    )
    long = code("x" * 300)
    assert long == f"`{'x' * 199}…`"


def test_the_state_of_an_issue_never_ends_its_comment() -> None:
    state = {"key": ".github/workflows/a--b.yml", "since": "2026-10-13"}

    text = marker(state)

    assert text.count("--") == 2
    match = MARKER.search(text)
    assert match
    assert json.loads(match[1]) == state


def test_the_issues_of_the_bot_are_found_by_their_state(github: FakeGitHub) -> None:
    older = github.add_issue(RELEASE, run=1)
    newer = github.add_issue(RELEASE, run=2)
    github.add_issue(FINDINGS)
    for number, body in (
        (10, "No state"),
        (11, "<!-- bot-health {not json} -->"),
        (12, '<!-- bot-health {"run": 1} -->'),
        (13, None),
    ):
        github.issues[number] = {
            "number": number,
            "body": body,
            "labels": [LABEL],
            "state": "open",
        }
    github.issues[14] = {
        **github.issues[newer],
        "number": 14,
        "body": github.issues[newer]["body"].replace(RELEASE, "pr"),
        "pull_request": {},
    }

    found = open_issues(api_of(github), REPO)

    assert set(found) == {RELEASE, FINDINGS}
    assert found[RELEASE].number == newer != older
    # Two runs of the bot that opened an issue each at the same moment: the older one
    # points to the newer one and closes.
    assert github.issues[older]["state"] == "closed"
    assert github.issues[older]["state_reason"] == "not_planned"
    assert github.comments[older] == [f"Continued in #{newer}."]
    assert github.issues[newer]["state"] == "open"
    assert writes(github) == [
        ("POST", f"repos/{REPO}/issues/{older}/comments"),
        ("PATCH", f"repos/{REPO}/issues/{older}"),
    ]


def test_the_label_that_another_run_just_created_is_fine(github: FakeGitHub) -> None:
    github.fail[("POST", f"repos/{REPO}/labels")] = 422

    assert open_issue(api_of(github), REPO, "A title", "A body", []) == 1
    assert github.issues[1]["labels"] == [LABEL]


def test_a_label_that_cannot_be_created_stops_the_bot(github: FakeGitHub) -> None:
    github.fail[("POST", f"repos/{REPO}/labels")] = 403

    with pytest.raises(GitHubError):
        open_issue(api_of(github), REPO, "A title", "A body", [])
    assert github.issues == {}


def test_a_repository_that_github_does_not_know(github: FakeGitHub) -> None:
    github.known = False

    with pytest.raises(GitHubError, match="doesn't know the repository"):
        default_branch(api_of(github), REPO)


def test_the_names_of_the_workflows_exist() -> None:
    names = {
        match[1]
        for path in (ROOT / ".github/workflows").glob("*.yml")
        if (match := re.search(r"^name: (.+)$", path.read_text("utf-8"), re.M))
    }
    assert names >= ONE_TRY | OWN_ISSUE | EVENT_BOTS | ISSUE_BOTS
    # Each keeps an issue of its own, and a second one would repeat it.
    assert {
        "Diagrams",
        "Newest Node",
        "Newest PHP",
        "Newest Python",
        "Next runner",
    } <= OWN_ISSUE
    # A workflow whose jobs say that they broke before their tests keeps an issue of
    # its own about the tests, and its last job starts this bot.
    assert BEFORE_THE_TESTS <= OWN_ISSUE
    # A workflow is one or the other, and the bot gives a second try to either only
    # when Harden-Runner stopped it.
    assert not OWN_ISSUE & EVENT_BOTS


# ---------------------------------------------------------------- the daily look

SCHEDULED = """name: Clean-up
on:
  schedule:
    - cron: "40 5 * * 0"
  workflow_dispatch:
jobs: {}
"""


def workflow(
    number: int,
    name: str,
    *,
    path: str | None = None,
    state: str = "active",
) -> dict[str, Any]:
    return {
        "id": number,
        "name": name,
        "path": path or f".github/workflows/w{number}.yml",
        "state": state,
    }


def write(root: Path, number: int, text: str) -> None:
    path = root / f".github/workflows/w{number}.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_issue_of_a_workflow_with_a_run_name_has_the_name_of_the_workflow(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # GitHub gives a run the run-name of its workflow as its name: the issue of Renovate
    # fix would be about one branch at one commit, and name no workflow under Actions.
    title = "Renovate fix of renovate/x at 1234567"
    github.workflows = [workflow(1, "Renovate fix")]
    github.workflow_runs[1] = [
        run_of(
            9, name=title, path=".github/workflows/w1.yml", event="workflow_dispatch"
        )
    ]
    github.jobs[9, 1] = [job_of_a_run(90, "decide", "failure")]

    sweep(Api(github), REPO, tmp_path, NOW)

    [issue] = github.issues.values()
    assert issue["title"] == "Renovate fix fails on main"
    assert "The workflow **Renovate fix** fails on `main`" in issue["body"]
    assert "*Actions → Renovate fix*" in issue["body"]
    assert title not in issue["body"]


def test_the_daily_look_reports_what_the_events_missed(
    github: FakeGitHub, tmp_path: Path
) -> None:
    path = ".github/workflows/w{}.yml"
    github.workflows = [
        workflow(1, "Findings"),
        workflow(2, "Release"),
        workflow(3, "Clean-up"),
        workflow(4, "Links"),
        workflow(5, "Docs"),
        workflow(6, "Labels"),
        workflow(7, "Newest Python"),
        workflow(10, "Next runner"),
        workflow(8, "Dependabot", path="dynamic/dependabot/dependabot-updates"),
        workflow(9, "Old", state="disabled_manually"),
    ]
    github.workflow_runs = {
        # A finding fails at once, and an older run that passed doesn't count.
        1: [
            run_of(10, name="Findings", path=path.format(1)),
            run_of(11, name="Findings", path=path.format(1), conclusion="success"),
        ],
        # Still on its way to its second try.
        2: [
            run_of(
                20,
                path=path.format(2),
                created=NOW - timedelta(minutes=20),
            )
        ],
        # A first failure whose event GitHub lost; before it, a run of a pull request
        # and one that is still running.
        3: [
            run_of(30, name="Clean-up", path=path.format(3), status="queued"),
            run_of(31, name="Clean-up", path=path.format(3), event="pull_request"),
            run_of(32, name="Clean-up", path=path.format(3), conclusion="skipped"),
            run_of(33, name="Clean-up", path=path.format(3)),
        ],
        4: [run_of(40, name="Links", path=path.format(4), conclusion="success")],
        6: [run_of(60, name="Labels", path=path.format(6), conclusion="success")],
    }
    links = github.add_issue(path.format(4), run=39, failed=1)
    reported = github.add_issue(path.format(6), run=59, failed=1)
    github.issues[reported]["state"] = "closed"

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[:6] == [
        "### Bot health",
        "",
        "The latest finished run of every workflow on `main`, and the schedules that "
        "GitHub missed.",
        "",
        "| Workflow | State |",
        "| --- | --- |",
    ]
    rows = summary.splitlines()[6:]
    assert rows == [
        "| `Clean-up` | fails: opened #3 |",
        "| `Docs` | no finished run on `main` |",
        "| `Findings` | fails: opened #4 |",
        "| `Labels` | passes |",
        f"| `Links` | passes again: closed #{links} |",
        "| `Newest Python` | keeps an issue of its own |",
        "| `Next runner` | keeps an issue of its own |",
        "| `Release` | failed: its second try may still come |",
    ]
    assert github.reruns == []
    assert github.dispatched == []


def test_the_daily_look_closes_an_issue_only_when_the_jobs_that_failed_pass(
    github: FakeGitHub, tmp_path: Path
) -> None:
    path = ".github/workflows/w{}.yml"
    github.workflows = [
        workflow(1, "Docs pictures"),
        workflow(2, "Screenshots"),
        workflow(3, "Visual"),
    ]
    github.workflow_runs = {
        1: [
            run_of(12, name="Docs pictures", path=path.format(1), conclusion="success")
        ],
        # A push that only planned, after a run that rendered and passed, whose end
        # GitHub lost: the earlier run closes the issue.
        2: [
            run_of(23, name="Screenshots", path=path.format(2), conclusion="success"),
            run_of(22, name="Screenshots", path=path.format(2), conclusion="success"),
        ],
        # Only runs that planned, and one that rendered before the failure.
        3: [
            run_of(33, name="Visual", path=path.format(3), conclusion="success"),
            run_of(32, name="Visual", path=path.format(3), conclusion="success"),
            run_of(30, name="Visual", path=path.format(3), conclusion="success"),
        ],
    }
    pictures = github.add_issue(path.format(1), run=11, attempt=1, failed=1)
    screenshots = github.add_issue(path.format(2), run=21, attempt=1, failed=2)
    visual = github.add_issue(path.format(3), run=31, attempt=1, failed=1)
    github.jobs[(11, 1)] = [job_of_a_run(1, "render", "failure")]
    github.jobs[(12, 1)] = [job_of_a_run(2, "render", "success")]
    for run in (21, 31):
        github.jobs[(run, 1)] = [
            job_of_a_run(run * 10, PLAN, "success"),
            job_of_a_run(run * 10 + 1, RENDER, "failure"),
        ]
    for run, rendered in ((22, "success"), (23, "skipped"), (30, "success")):
        github.jobs[(run, 1)] = [
            job_of_a_run(run * 10, PLAN, "success"),
            job_of_a_run(run * 10 + 1, RENDER, rendered),
        ]
    for run in (32, 33):
        github.jobs[(run, 1)] = [
            job_of_a_run(run * 10, PLAN, "success"),
            job_of_a_run(run * 10 + 1, RENDER, "skipped"),
        ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        f"| `Docs pictures` | passes again: closed #{pictures} |",
        f"| `Screenshots` | passes again: closed #{screenshots} |",
        f"| `Visual` | passes, but without the job `{RENDER}` that failed in "
        f"#{visual} |",
    ]
    assert github.issues[pictures]["state"] == "closed"
    assert github.issues[screenshots]["state"] == "closed"
    assert github.issues[visual]["state"] == "open"
    # The run before the failure isn't read.
    assert not [path for _, path in github.calls if "/runs/30/" in path]


def test_the_daily_look_finds_the_run_that_rendered_behind_the_pushes_of_a_day(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The end of a push that passed starts no job of the bot, so the daily look alone
    # closes the issue; the pushes after the one that rendered only planned.
    path = ".github/workflows/w1.yml"
    github.workflows = [workflow(1, "Screenshots")]
    github.workflow_runs[1] = [
        run_of(
            number, name="Screenshots", path=path, event="push", conclusion="success"
        )
        for number in range(52, 11, -1)
    ]
    number = github.add_issue(path, run=11, attempt=1, failed=1)
    github.jobs[(11, 1)] = [job_of_a_run(110, RENDER, "failure")]
    for run in range(12, 53):
        github.jobs[(run, 1)] = [
            job_of_a_run(run * 10, PLAN, "success"),
            job_of_a_run(run * 10 + 1, RENDER, "success" if run == 13 else "skipped"),
        ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert f"| `Screenshots` | passes again: closed #{number} |" in summary
    assert github.issues[number]["state"] == "closed"
    assert "/actions/runs/13)" in github.comments[number][0]
    # The jobs of the failure are read for the latest run, for the ones before it
    # together, and for the one that closes the issue, not for each of the 39.
    failure_read = [path for _, path in github.calls if "/runs/11/" in path]
    assert len(failure_read) == 3


LINT = SCHEDULED.replace("  schedule:", "  pull_request:\n  schedule:")


def failed_lint(github: FakeGitHub, tmp_path: Path, sha: str, attempt: int = 1) -> None:
    """A weekly run of Lint that failed at a commit, in time for its schedule, so that
    only a stale failure can start it."""
    write(tmp_path, 1, LINT)
    github.workflows = [workflow(1, "Lint")]
    github.workflow_runs[1] = [
        run_of(
            10,
            name="Lint",
            path=".github/workflows/w1.yml",
            created=NOW - timedelta(hours=7),
            sha=sha,
            attempt=attempt,
        )
    ]


def test_the_daily_look_ignores_a_failure_of_lint_at_a_commit_that_main_left(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Lint doesn't run after a push: a pull request reaches main only when it passes.
    # Its weekly run failed, and the pull request of the fix bot took the fix to main.
    failed_lint(github, tmp_path, LEFT)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        "| `Lint` | failed at bbbbbbb, which `main` has left |"
    ]
    assert github.issues == {}
    assert github.dispatched == []


def test_the_daily_look_starts_lint_again_for_its_issue_once_main_left_the_failure(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Only a run on main can close the issue, and without this Lint has none for a week.
    failed_lint(github, tmp_path, HEAD, attempt=2)
    sweep(api_of(github), REPO, tmp_path, NOW)
    assert len(github.issues) == 1
    failed_lint(github, tmp_path, LEFT, attempt=2)

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert summary.splitlines()[6:] == [
        "| `Lint` | failed at bbbbbbb, which `main` has left; its issue waits for a "
        "run of the head of `main`: started |"
    ]
    assert github.dispatched == [(1, {"ref": "main", "inputs": {}})]


def test_the_daily_look_gives_a_failure_of_lint_at_the_head_of_main_a_second_try(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Nothing else runs it again, and a failed pull of an image would stay for a week.
    failed_lint(github, tmp_path, HEAD)

    sweep(api_of(github), REPO, tmp_path, NOW)

    assert github.issues == {}
    assert github.reruns == [10]
    assert github.dispatched == []


def test_the_daily_look_reports_a_second_failure_of_lint_at_the_head_of_main(
    github: FakeGitHub, tmp_path: Path
) -> None:
    failed_lint(github, tmp_path, HEAD, attempt=2)

    sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.issues) == 1
    assert github.reruns == []
    assert github.dispatched == []


def test_the_daily_look_reports_a_failure_of_any_other_check_as_ever(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # A run after a push tells the state of main, which its failure may still be.
    failed_lint(github, tmp_path, LEFT)
    github.workflows = [workflow(1, "CI (python)")]
    github.workflow_runs[1][0]["name"] = "CI (python)"

    sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.issues) == 1
    assert ("GET", f"repos/{REPO}/git/ref/heads/main") not in github.calls


DOCS = """name: Docs
on:
  push:
  pull_request:
  workflow_dispatch:
jobs: {}
"""
# The jobs of a run of Docs whose website GitHub Pages or Sigstore kept from being
# published, and of one that a broken link failed.
NOT_PUBLISHED = [
    job_of_a_run(1, "docs", "success"),
    job_of_a_run(
        2,
        "publish the website",
        "failure",
        [
            ("Take the website that GitHub Pages publishes", "success"),
            ("Attest the provenance of the website", "failure"),
            ("Attest the provenance of the website once more", "failure"),
        ],
    ),
    job_of_a_run(3, "ask the published website", "skipped", []),
]
NOT_HANDED_ON = [
    job_of_a_run(
        1,
        "docs",
        "failure",
        [
            ("Build the website", "success"),
            ("Hand the website to GitHub Pages", "failure"),
            ("Hand the website to GitHub Pages once more", "failure"),
        ],
    ),
]
BROKEN_LINK = [
    job_of_a_run(
        1,
        "docs",
        "failure",
        [("Check the links", "failure"), ("Explain the failure", "success")],
    ),
]


def failed_docs(
    github: FakeGitHub,
    tmp_path: Path,
    jobs: list[dict[str, Any]],
    *,
    event: str = "push",
    sha: str = HEAD,
    ended: timedelta = timedelta(hours=3),
    attempt: int = 2,
    later: bool = False,
    scheduled: bool = False,
) -> None:
    """A run of Docs on main that failed in these jobs, at its last attempt, which
    ended this long ago; with later, a run that came after it still runs, and with
    scheduled, a run of the schedule passed after it."""
    write(tmp_path, 1, DOCS)
    github.workflows = [workflow(1, "Docs")]
    runs = [
        run_of(
            10,
            name="Docs",
            path=".github/workflows/w1.yml",
            event=event,
            created=NOW - ended - timedelta(minutes=5),
            sha=sha,
            attempt=attempt,
        )
    ]
    if later:
        runs.insert(
            0,
            run_of(
                11,
                name="Docs",
                path=".github/workflows/w1.yml",
                event="push",
                status="in_progress",
                conclusion=None,
                created=NOW - timedelta(minutes=10),
            ),
        )
    if scheduled:
        runs.insert(
            0,
            run_of(
                12,
                name="Docs",
                path=".github/workflows/w1.yml",
                event="schedule",
                conclusion="success",
                created=NOW - timedelta(hours=1),
            ),
        )
    github.workflow_runs[1] = runs
    github.jobs[(10, attempt)] = jobs


@pytest.mark.parametrize(
    ("jobs", "scheduled"),
    [(NOT_PUBLISHED, False), (NOT_HANDED_ON, False), (NOT_PUBLISHED, True)],
    ids=["publish", "hand on", "a run of the schedule after it"],
)
def test_the_daily_look_starts_docs_once_more_for_a_website_that_it_didnt_publish(
    github: FakeGitHub, tmp_path: Path, jobs: list[dict[str, Any]], scheduled: bool
) -> None:
    # Sigstore failed for at least ten minutes on 22 November 2026, longer than the
    # second try in the job and the rerun of the bot for stopped checks. A new run
    # builds the website again, as the artifact of the old one may have expired. A
    # run of the schedule that passed after it published nothing.
    failed_docs(github, tmp_path, jobs, scheduled=scheduled)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        "| `Docs` | didn't publish the website of aaaaaaa in [the run of "
        f"{stamp(NOW - timedelta(hours=3, minutes=5))[:16].replace('T', ' ')} UTC]"
        f"(https://github.com/{REPO}/actions/runs/10), as GitHub Pages or Sigstore "
        "failed; a new run publishes it: started |"
    ]
    assert github.dispatched == [(1, {"ref": "main", "inputs": {}})]
    assert github.issues == {}
    assert github.reruns == []


@pytest.mark.parametrize(
    ("jobs", "changes"),
    [
        # The run that this bot or a person started publishes once more no longer.
        (NOT_PUBLISHED, {"event": "workflow_dispatch"}),
        # A broken link is one of the change.
        (BROKEN_LINK, {}),
        # The job docs failed in another step beside the hand-off.
        (
            [
                job_of_a_run(
                    1,
                    "docs",
                    "failure",
                    [
                        ("Check the links", "failure"),
                        ("Hand the website to GitHub Pages once more", "failure"),
                    ],
                )
            ],
            {},
        ),
        # A newer push replaced the commit, whose website would replace a newer one.
        (NOT_PUBLISHED, {"sha": LEFT}),
        # A later run publishes the website itself.
        (NOT_PUBLISHED, {"later": True}),
    ],
    ids=["dispatched", "broken link", "another step", "left", "later run"],
)
def test_the_daily_look_reports_any_other_failure_of_docs(
    github: FakeGitHub,
    tmp_path: Path,
    jobs: list[dict[str, Any]],
    changes: dict[str, Any],
) -> None:
    failed_docs(github, tmp_path, jobs, **changes)

    sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.issues) == 1
    assert github.dispatched == []


def test_the_daily_look_leaves_docs_to_the_bot_for_stopped_checks_at_first(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The end of the run starts the bot for stopped checks, which runs it once more.
    failed_docs(github, tmp_path, NOT_PUBLISHED, ended=timedelta(minutes=20), attempt=1)

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert summary.splitlines()[6:] == [
        "| `Docs` | failed: its second try may still come |"
    ]
    assert github.dispatched == []
    assert github.issues == {}


def test_the_daily_look_starts_a_workflow_whose_schedule_github_missed(
    github: FakeGitHub, tmp_path: Path
) -> None:
    findings = SCHEDULED.replace(
        "  workflow_dispatch:\n",
        "  workflow_dispatch:\n    inputs:\n      dry_run:\n        type: boolean\n",
    )
    texts = {
        1: SCHEDULED,
        2: findings,
        3: SCHEDULED.replace("  workflow_dispatch:\n", ""),
        4: SCHEDULED.replace('"40 5 * * 0"', '"61 5 * * 0"'),
        5: SCHEDULED,
        6: SCHEDULED,
    }
    for number, text in texts.items():
        write(tmp_path, number, text)
    github.workflows = [
        workflow(1, "A missed"),
        workflow(2, "B dry run", state="disabled_inactivity"),
        workflow(3, "C not by hand"),
        workflow(4, "D unreadable"),
        workflow(5, "E on time"),
        workflow(6, "F never ran"),
        workflow(7, "G no file"),
    ]
    # The schedule's last time before NOW minus LATE: Sunday, 2026-10-11 05:40.
    missed = datetime(2026, 10, 11, 5, 40, tzinfo=UTC)
    assert missed <= NOW - LATE
    for number in (1, 2, 3, 4):
        github.workflow_runs[number] = [
            run_of(
                number * 10,
                name="x",
                conclusion="success",
                created=missed - timedelta(days=6),
            )
        ]
    github.workflow_runs[5] = [
        run_of(50, name="x", conclusion="success", created=missed + timedelta(hours=3))
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    rows = summary.splitlines()[6:]
    assert rows == [
        "| `A missed` | passes; missed its run of 2026-10-11 05:40 UTC: started |",
        "| `B dry run` | passes; GitHub had switched it off for inactivity: on again; "
        "missed its run of 2026-10-11 05:40 UTC: started |",
        "| `C not by hand` | passes; missed its run of 2026-10-11 05:40 UTC, and "
        "can't be started by hand |",
        "| `D unreadable` | passes; a schedule that can't be read |",
        "| `E on time` | passes |",
        "| `F never ran` | no finished run on `main`; missed its run of "
        "2026-10-11 05:40 UTC: started |",
        "| `G no file` | no finished run on `main` |",
    ]
    assert github.enabled == [2]
    assert github.dispatched == [
        (1, {"ref": "main", "inputs": {}}),
        (2, {"ref": "main", "inputs": {"dry_run": "false"}}),
        (6, {"ref": "main", "inputs": {}}),
    ]


def test_the_daily_look_starts_a_few_workflows_a_day(
    github: FakeGitHub, tmp_path: Path
) -> None:
    for number in range(MOST_STARTS + 1):
        write(tmp_path, number, SCHEDULED)
        github.workflows.append(workflow(number, f"W{number}"))

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.dispatched) == MOST_STARTS
    assert summary.splitlines()[-1] == (
        f"| `W{MOST_STARTS}` | no finished run on `main`; missed its run of "
        f"2026-10-11 05:40 UTC: starts in a later look, {MOST_STARTS} a day |"
    )


# The schedule's last time before NOW minus LATE, Sunday, 2026-10-11 05:40, as the
# daily look writes it.
MISSED = datetime(2026, 10, 11, 5, 40, tzinfo=UTC)
MISSED_TEXT = "missed its run of 2026-10-11 05:40 UTC"
OWN = SCHEDULED.replace(
    "name: Clean-up\n", "name: Demo\n# bot-health: own-issue, The demo breaks\n"
)


def test_a_workflow_that_keeps_an_issue_of_its_own_gets_none_of_the_bot(
    github: FakeGitHub, tmp_path: Path
) -> None:
    path = ".github/workflows/w{}.yml"
    write(tmp_path, 1, OWN)
    write(tmp_path, 2, OWN.replace("name: Demo", "name: Docker E2E"))
    # Without the line, as the workflows of the blueprint that keep their own.
    write(tmp_path, 3, SCHEDULED.replace("name: Clean-up", "name: Newest Python"))
    github.workflows = [
        workflow(1, "Demo"),
        workflow(2, "Docker E2E"),
        workflow(3, "Newest Python"),
    ]
    github.workflow_runs = {
        # Its weekly canary failed: the workflow says so in an issue of its own.
        1: [
            run_of(
                10,
                name="Demo",
                path=path.format(1),
                created=MISSED + timedelta(hours=1),
            )
        ],
        # A push passes after the schedule failed: the issue that the bot opened
        # before the workflow said that it keeps its own closes as continued there.
        2: [
            run_of(
                21,
                name="Docker E2E",
                path=path.format(2),
                event="push",
                conclusion="success",
                created=MISSED + timedelta(hours=2),
            ),
            run_of(
                20,
                name="Docker E2E",
                path=path.format(2),
                created=MISSED + timedelta(hours=1),
            ),
        ],
        # Its schedule is missed all the same, and a missed one starts.
        3: [
            run_of(
                30,
                name="Newest Python",
                path=path.format(3),
                created=MISSED - timedelta(days=6),
            )
        ],
    }
    before = github.add_issue(path.format(2), run=19, failed=1)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        "| `Demo` | keeps an issue of its own |",
        f"| `Docker E2E` | keeps an issue of its own: closed #{before} |",
        f"| `Newest Python` | keeps an issue of its own; {MISSED_TEXT}: started |",
    ]
    assert github.issues[before]["state"] == "closed"
    assert github.issues[before]["state_reason"] == "not_planned"
    assert github.comments[before] == [
        "`Docker E2E` keeps an issue of its own about its failures now, so this one "
        "closes."
    ]
    assert [number for number, issue in github.issues.items()] == [before]
    assert github.reruns == []
    assert github.dispatched == [(3, {"ref": "main", "inputs": {}})]


@pytest.mark.parametrize(
    ("text", "own"),
    [
        ("# bot-health: own-issue\n", True),
        ("name: Demo\n  #bot-health:own-issue (The demo breaks)\n", True),
        ("#  bot-health:  own-issue\r\n", True),
        ("# bot-health: own-issues\n", False),
        ("# bot-health: own issue\n", False),
        ("name: Demo # bot-health: own-issue\n", False),
        ("        run: echo '# bot-health: own-issue'\n", False),
        ("", False),
    ],
)
def test_the_line_of_a_workflow_that_keeps_an_issue_of_its_own(
    text: str, own: bool
) -> None:
    assert own_issue(text) is own


def test_only_a_run_of_its_schedule_or_by_hand_does_what_a_schedule_does(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # A push starts the workflow too, but only its schedule tests the coming release.
    text = SCHEDULED.replace("on:\n", "on:\n  push:\n    branches: [main]\n")
    names = (
        "A pushed since",
        "B by hand since",
        "C on time",
        "D many pushes, on time",
        "E many pushes, missed",
    )
    for number, name in enumerate(names, 1):
        write(tmp_path, number, text)
        github.workflows.append(workflow(number, name))

    def run(number: int, event: str, created: datetime) -> dict[str, Any]:
        return run_of(
            number, name="x", event=event, conclusion="success", created=created
        )

    pushes = [
        run(100 - minutes, "push", MISSED + timedelta(hours=2, minutes=minutes))
        for minutes in range(55)
    ][::-1]
    late, before = MISSED + timedelta(minutes=20), MISSED - timedelta(days=6)
    github.workflow_runs = {
        1: [run(11, "push", MISSED + timedelta(hours=1)), run(10, "schedule", before)],
        2: [run(21, "workflow_dispatch", late), run(20, "schedule", before)],
        3: [run(31, "push", MISSED + timedelta(hours=1)), run(30, "schedule", late)],
        # More pushes since than a page of runs holds: GitHub names the latest run of
        # its schedule, and of a start by hand.
        4: [*pushes, run(40, "schedule", late)],
        5: [*pushes, run(50, "schedule", before)],
    }

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        f"| `A pushed since` | passes; {MISSED_TEXT}: started |",
        "| `B by hand since` | passes |",
        "| `C on time` | passes |",
        "| `D many pushes, on time` | passes |",
        f"| `E many pushes, missed` | passes; {MISSED_TEXT}: started |",
    ]
    assert github.dispatched == [
        (1, {"ref": "main", "inputs": {}}),
        (5, {"ref": "main", "inputs": {}}),
    ]
    asked = [path.split("/actions/")[1] for _, path in github.calls if "event=" in path]
    assert asked == [
        f"workflows/{number}/runs?branch=main&event={event}"
        "&exclude_pull_requests=true&per_page=1"
        for number, event in (
            (4, "schedule"),
            (5, "schedule"),
            (5, "workflow_dispatch"),
        )
    ]


AFTER_CHECKS = """name: After the checks
on:
  workflow_run:
    # The checks.
    workflows: [CI (python), "Docs"]
    types: [completed]
jobs: {}
"""


def test_the_daily_look_leaves_the_runs_after_the_checks_of_pull_requests_alone(
    github: FakeGitHub, tmp_path: Path
) -> None:
    write(tmp_path, 1, "name: CI (python)\non:\n  push:\n  pull_request:\njobs: {}\n")
    write(tmp_path, 2, AFTER_CHECKS)
    # After the end of a run that follows the checks, in turn.
    write(
        tmp_path,
        3,
        "name: Comment\non:\n  workflow_run:\n    workflows:\n"
        "      - After the checks\n    types: [completed]\njobs: {}\n",
    )
    # After the end of a release, which no pull request runs.
    write(
        tmp_path,
        4,
        "name: Rollout\non:\n  workflow_run:\n    workflows: [Release]\n"
        "  workflow_dispatch:\njobs: {}\n",
    )
    findings = ".github/workflows/w5.yml"
    write(
        tmp_path,
        5,
        "name: Findings\non:\n  workflow_run:\n    workflows: [CI (python)]\n"
        "  schedule:\n    - cron: '0 0 * * *'\n  workflow_dispatch:\njobs: {}\n",
    )
    github.workflows = [
        workflow(1, "CI (python)"),
        workflow(2, "After the checks"),
        workflow(3, "Comment"),
        workflow(4, "Rollout"),
        workflow(5, "Findings", path=findings),
    ]
    # GitHub gives the runs after the checks of a pull request the default branch,
    # its latest commit and the repository itself.
    github.workflow_runs = {
        2: [run_of(20, name="After the checks", event="workflow_run")],
        3: [run_of(30, name="Comment", event="workflow_run", conclusion="success")],
        4: [run_of(40, name="Rollout", event="workflow_run")],
        5: [
            run_of(50, name="Findings", path=findings, event="workflow_run"),
            run_of(
                51,
                name="Findings",
                path=findings,
                conclusion="success",
                created=NOW - timedelta(hours=7),
            ),
        ],
    }
    comment = github.add_issue(".github/workflows/w3.yml", run=29, failed=1)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert summary.splitlines()[6:] == [
        "| `After the checks` | no finished run on `main` |",
        "| `CI (python)` | no finished run on `main` |",
        "| `Comment` | no finished run on `main` |",
        # Its runs after the checks don't count, those of its schedule do.
        "| `Findings` | passes |",
        "| `Rollout` | fails: opened #2 |",
    ]
    assert github.issues[comment]["state"] == "open"
    assert set(github.issues) == {comment, 2}
    assert github.dispatched == []


@pytest.mark.parametrize(
    ("text", "events"),
    [
        (
            "on:\n  push:\n    branches: [main]\n\n  pull_request:\njobs:\n",
            {"push", "pull_request"},
        ),
        ("on: [push, pull_request_target]\n", {"push", "pull_request_target"}),
        ("on: push\n", {"push"}),
        ("on: []\n", set()),
        ("name: No events\n", set()),
    ],
)
def test_the_events_of_a_workflow(text: str, events: set[str]) -> None:
    assert events_of(text) == events


@pytest.mark.parametrize(
    ("text", "names"),
    [
        (AFTER_CHECKS, {"CI (python)", "Docs"}),
        (
            "on:\n  workflow_run:\n    workflows:\n      - 'A'\n      - B C\n"
            "    types: [completed]\n",
            {"A", "B C"},
        ),
        ("on:\n  workflow_run:\n    workflows: []\n", set()),
        ("on:\n  push:\n", set()),
        # A list that can't be read: it may name the checks.
        ("on:\n  workflow_run:\n    types: [completed]\n", None),
        ("on:\n  workflow_run:\n    workflows: ${{ x }}\n", None),
    ],
)
def test_the_workflows_whose_end_starts_a_workflow(
    text: str, names: set[str] | None
) -> None:
    assert started_after(text) == names


def test_a_workflow_after_an_unreadable_one_follows_the_checks() -> None:
    unreadable = "on:\n  workflow_run:\n    types: [completed]\n"
    found = after_pull_requests(
        [
            ("Unreadable", unreadable),
            ("After it", "on:\n  workflow_run:\n    workflows: [Unreadable]\n"),
            ("Release", "on:\n  push:\n"),
            ("Rollout", "on:\n  workflow_run:\n    workflows: [Release]\n"),
        ]
    )
    assert found == {"Unreadable", "After it"}


def test_the_daily_look_goes_on_after_an_error(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.workflows = [workflow(1, "Broken"), workflow(2, "Fine")]
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs"
            "?branch=main&exclude_pull_requests=true&per_page=50",
        )
    ] = 403

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert not healthy
    assert summary.splitlines()[6:] == [
        "| `Broken` | couldn't look: `GitHub answered 403: simulated failure` |",
        "| `Fine` | no finished run on `main` |",
    ]


@pytest.mark.parametrize(
    ("schedule", "before", "last"),
    [
        ("17 7 * * *", "2026-10-13 07:17", "2026-10-13 07:17"),
        ("17 7 * * *", "2026-10-13 07:16", "2026-10-12 07:17"),
        ("10,40 * * * *", "2026-10-13 12:39", "2026-10-13 12:10"),
        ("*/30 * * * *", "2026-10-13 00:29", "2026-10-13 00:00"),
        ("25 * * * *", "2026-10-13 00:10", "2026-10-12 23:25"),
        ("17 */2 * * *", "2026-10-13 03:00", "2026-10-13 02:17"),
        # Mondays; 2026-10-13 is a Tuesday.
        ("0 6 * * 1", "2026-10-13 12:00", "2026-10-12 06:00"),
        # Sundays, as 0 and as 7.
        ("40 5 * * 0", "2026-10-13 12:00", "2026-10-11 05:40"),
        ("40 5 * * 7", "2026-10-13 12:00", "2026-10-11 05:40"),
        ("0 9-17/2 * * 1-5", "2026-10-13 12:00", "2026-10-13 11:00"),
        ("5/15 * * * *", "2026-10-13 12:00", "2026-10-13 11:50"),
        ("0 0 1 * *", "2026-10-13 12:00", "2026-10-01 00:00"),
        ("0 0 1 1 *", "2026-10-13 12:00", "2026-01-01 00:00"),
        # The 13th or a Friday, as in cron.
        ("0 0 13 * 5", "2026-10-12 12:00", "2026-10-09 00:00"),
        ("0 0 13 * 5", "2026-10-13 12:00", "2026-10-13 00:00"),
        # Only a 13th that is a Friday would need both.
        ("0 0 13 * *", "2026-10-12 12:00", "2026-09-13 00:00"),
    ],
)
def test_the_times_of_a_schedule(schedule: str, before: str, last: str) -> None:
    cron = Cron.parse(schedule)
    assert cron is not None

    moment = datetime.fromisoformat(before).replace(tzinfo=UTC)

    assert cron.last(moment) == datetime.fromisoformat(last).replace(tzinfo=UTC)


@pytest.mark.parametrize(
    "schedule",
    ["* * * *", "60 * * * *", "a * * * *", "*/0 * * * *", "5-3 * * * *", "0 0 0 * *"],
)
def test_a_schedule_that_cannot_be_read(schedule: str) -> None:
    assert Cron.parse(schedule) is None


def test_a_schedule_that_never_comes() -> None:
    cron = Cron.parse("0 0 30 2 *")
    assert cron is not None

    assert cron.last(NOW) is None
    assert missed_time('    - cron: "0 0 30 2 *"\n', NOW) == (None, True)


def test_the_missed_time_of_several_schedules() -> None:
    text = "  schedule:\n    - cron: \"0 1 * * *\"\n    - cron: '0 3 * * *'\n"

    assert missed_time(text, NOW) == (datetime(2026, 10, 13, 3, 0, tzinfo=UTC), True)
    assert missed_time("", NOW) == (None, True)
    assert Cron.parse("0 0 * * *") == Cron.parse("0 0 * * 0-7")
    assert Cron.parse("0 0 * * 0") != Cron.parse("0 0 * * *")


def test_a_schedule_with_a_time_zone_is_due_in_that_zone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # GitHub reads timezone beside cron since 2026. Read as UTC, a cron of 4 o'clock in
    # Berlin is due after its run began, so each daily look would start it once more.
    zones = {
        "Europe/Berlin": timezone(timedelta(hours=2)),
        "America/New_York": timezone(timedelta(hours=-4)),
    }
    monkeypatch.setattr(bot_health, "ZoneInfo", zones.__getitem__)
    now = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)

    def due(*lines: str) -> tuple[datetime | None, bool]:
        return missed_time("on:\n  schedule:\n" + "\n".join(lines) + "\n", now)

    berlin = datetime(2026, 10, 13, 2, 0, tzinfo=UTC)
    assert due('    - cron: "0 4 * * *"', '      timezone: "Europe/Berlin"') == (
        berlin,
        True,
    )
    # The other way around, without quotes, and with a comment between the two.
    assert due(
        "    - timezone: Europe/Berlin # with summer time",
        "      # every night",
        "",
        "      cron: 0 4 * * *",
    ) == (berlin, True)
    # In New York, 4 o'clock of today was only 4 hours ago: yesterday's counts.
    west = ("    - cron: '0 4 * * *'", "      timezone: America/New_York")
    assert due(*west) == (datetime(2026, 10, 12, 8, 0, tzinfo=UTC), True)
    # Each item has its own zone, and none that of a step of the workflow.
    assert due(
        *west,
        '    - cron: "0 3 * * *"',
        "  workflow_dispatch:",
        "jobs:",
        "  a:",
        "    steps:",
        "      - uses: a/zone@v1",
        "        with:",
        "          timezone: Europe/Berlin",
    ) == (datetime(2026, 10, 13, 3, 0, tzinfo=UTC), True)
    # A zone that nobody knows: the look says that it can't read the schedule.
    assert due('    - cron: "0 4 * * *"', "      timezone: Mars/Olympus") == (
        None,
        False,
    )


def cron_of(text: str) -> Cron:
    cron = Cron.parse(text)
    assert cron is not None, text
    return cron


@pytest.mark.parametrize(
    ("text", "low", "high", "names", "values"),
    [
        ("*", 0, 59, (), set(range(60))),
        ("5", 0, 59, (), {5}),
        # Lists, ranges and steps, also of a range and from a value to the end.
        ("1,3,5", 0, 59, (), {1, 3, 5}),
        ("1-5", 0, 23, (), {1, 2, 3, 4, 5}),
        ("*/15", 0, 59, (), {0, 15, 30, 45}),
        ("10-50/20", 0, 59, (), {10, 30, 50}),
        ("5/20", 0, 59, (), {5, 25, 45}),
        ("1-3,20-23/2", 0, 23, (), {1, 2, 3, 20, 22}),
        # Names, in any case, among numbers.
        ("JAN,mar-May,12", 1, 12, MONTHS, {1, 3, 4, 5, 12}),
        ("MON-FRI", 0, 7, WEEKDAYS, {1, 2, 3, 4, 5}),
    ],
)
def test_the_values_of_a_field_of_a_cron(
    text: str, low: int, high: int, names: tuple[str, ...], values: set[int]
) -> None:
    assert field_values(text, low, high, names) == values


@pytest.mark.parametrize(
    "text",
    [
        "60 * * * *",
        "* 24 * * *",
        "* * 0 * *",
        "* * * 13 *",
        "* * * * 8",
        "*/0 * * * *",
        "5-1 * * * *",
        "1- * * * *",
        "-1 * * * *",
        "1,,2 * * * *",
        "MON * * * *",
        "1_0 * * * *",
        "+5 * * * *",
        "? * * * *",
        "* * * *",
        "* * * * * *",
    ],
)
def test_a_cron_that_cron_cant_read(text: str) -> None:
    assert Cron.parse(text) is None


def test_sunday_is_0_and_7() -> None:
    assert cron_of("0 0 * * 7").weekdays == {0}
    assert cron_of("0 0 * * SUN,6-7").weekdays == {0, 6}


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def test_the_days_of_a_cron() -> None:
    # Both kinds of day limited: either matches, as in cron; Friday the 9th and
    # Tuesday the 13th.
    either = cron_of("0 0 13 * FRI")
    assert either.either
    assert either.runs_on(utc("2026-10-09").date())
    assert either.runs_on(utc("2026-10-13").date())
    assert not either.runs_on(utc("2026-10-12").date())
    # A field that starts with * limits nothing: both must match, an odd day that is
    # a Monday, the 5th and the 19th of October 2026, but not Monday the 12th.
    both = cron_of("0 0 */2 * 1")
    assert not both.either
    assert both.runs_on(utc("2026-10-05").date())
    assert both.runs_on(utc("2026-10-19").date())
    assert not both.runs_on(utc("2026-10-12").date())
    assert not both.runs_on(utc("2026-10-07").date())
    # A month that the cron doesn't name has no day of it.
    assert not cron_of("0 0 * NOV *").runs_on(utc("2026-10-08").date())


@pytest.mark.parametrize(
    ("cron", "moment", "due"),
    [
        # The same minute, whatever its seconds.
        ("17 4 * * *", "2026-10-08T04:17:59", "2026-10-08T04:17"),
        # A minute before: the day before.
        ("17 4 * * *", "2026-10-08T04:16:00", "2026-10-07T04:17"),
        # An hour whose minute is still ahead, then an earlier hour of the day.
        ("30 */6 * * *", "2026-10-08T06:10:00", "2026-10-08T00:30"),
        ("5,35 * * * *", "2026-10-08T06:20:00", "2026-10-08T06:05"),
        # Wednesday before Thursday, and the new year before October.
        ("17 4 * * 3", "2026-10-08T06:05:00", "2026-10-07T04:17"),
        ("0 0 1 1 *", "2026-10-08T06:05:00", "2026-01-01T00:00"),
    ],
)
def test_the_last_time_a_cron_was_due(cron: str, moment: str, due: str) -> None:
    assert cron_of(cron).last(utc(moment)) == utc(due)


def listing_of(values: set[int]) -> str:
    return ",".join(str(value) for value in sorted(values))


@given(
    st.sets(st.integers(0, 59), min_size=1),
    st.sets(st.integers(0, 23), min_size=1),
    st.sets(st.integers(0, 7), min_size=1),
    st.datetimes(datetime(2026, 1, 1), datetime(2027, 12, 31)),
)
def test_a_cron_was_due_last_where_a_search_of_every_minute_finds_it(
    minutes: set[int], hours: set[int], weekdays: set[int], moment: datetime
) -> None:
    cron = cron_of(
        f"{listing_of(minutes)} {listing_of(hours)} * * {listing_of(weekdays)}"
    )
    moment = moment.replace(tzinfo=UTC)
    due = moment.replace(second=0, microsecond=0)
    while not (
        due.minute in minutes
        and due.hour in hours
        and due.isoweekday() % 7 in {weekday % 7 for weekday in weekdays}
    ):
        due -= timedelta(minutes=1)

    assert cron.last(moment) == due


def test_the_inputs_that_start_a_workflow_as_its_schedule_does() -> None:
    assert dispatch_inputs("on:\n  schedule:\n    - cron: x\n") is None
    assert dispatch_inputs("on:\n  workflow_dispatch:\njobs:\n") == {}
    assert (
        dispatch_inputs(
            "on:\n  workflow_dispatch:\n    inputs:\n\n      seed:\n        type: string\n"
        )
        == {}
    )
    assert dispatch_inputs(
        "on:\n  workflow_dispatch:\n    inputs:\n      dry_run:\n        default: true\n"
    ) == {"dry_run": "false"}
    # A dry_run of another event isn't one of the start by hand.
    assert (
        dispatch_inputs(
            "on:\n  workflow_dispatch:\n  workflow_call:\n    inputs:\n      dry_run:\n"
        )
        == {}
    )


@pytest.mark.parametrize(
    "name",
    [
        "findings.yml",
        "issue-lifecycle.yml",
        "properties.yml",
        "quick-checks.yml",
        "release.yml",
        "sync-issue-assistant.yml",
    ],
)
def test_the_workflows_of_the_blueprint_start_as_their_schedules_do(
    name: str,
) -> None:
    text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    if BY_HAND in text:
        # As a repository has it: the blueprint starts it only by hand (decision 0179).
        text = in_a_repository(name)

    inputs = dispatch_inputs(text)

    dry = name in ("findings.yml", "issue-lifecycle.yml", "sync-issue-assistant.yml")
    assert inputs == ({"dry_run": "false"} if dry else {})
    assert missed_time(text, NOW)[0] is not None


def test_no_workflow_with_a_schedule_needs_an_input_that_the_look_leaves_out() -> None:
    # The daily look starts a workflow whose schedule GitHub missed with the inputs of
    # dispatch_inputs only, and GitHub refuses a start without a required input. So
    # Quick checks, which compares two commits when a person names them, has none.
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        workflow = workflow_steps.parse(path.read_text(encoding="utf-8"))
        events = workflow["on"]
        if not isinstance(events, dict) or "schedule" not in events:
            continue
        inputs = (events.get("workflow_dispatch") or {}).get("inputs") or {}
        filled = dispatch_inputs(path.read_text(encoding="utf-8")) or {}
        needed = {name for name, value in inputs.items() if value.get("required")}
        assert needed <= set(filled), path.name


# ---------------------------------------------------------------- social preview

UPLOAD = "https://repository-images.githubusercontent.com/1/2"
PICTURE_SHA = hashlib.sha256(b"the picture").hexdigest()
PREVIEW_HEADING = ["", "#### Social preview", ""]


def with_a_picture(
    root: Path, picture: bytes = b"the picture", page: str = '<img src="card.png">\n'
) -> Path:
    (root / ".github").mkdir(parents=True, exist_ok=True)
    (root / ".github/social-preview.html").write_text(page, encoding="utf-8")
    (root / ".github/social-preview.png").write_bytes(picture)
    return root


def uploaded(github: FakeGitHub) -> None:
    github.preview.update(usesCustomOpenGraphImage=True, openGraphImageUrl=UPLOAD)


def serving(data: bytes | OSError) -> Callable[..., Any]:
    """GitHub's host of uploads, which serves the uploaded social preview."""

    def opener(url: str, timeout: float) -> Any:
        assert url == UPLOAD
        if isinstance(data, OSError):
            raise data
        return io.BytesIO(data)

    return opener


def preview_lines(summary: str) -> list[str]:
    lines = summary.splitlines()
    return lines[lines.index("#### Social preview") - 1 :]


def test_the_daily_look_keeps_one_issue_until_github_shows_the_new_social_preview(
    github: FakeGitHub, tmp_path: Path
) -> None:
    root = with_a_picture(tmp_path)
    uploaded(github)

    summary, healthy = sweep(api_of(github), REPO, root, NOW, serving(b"older"))

    assert healthy
    assert preview_lines(summary) == [
        *PREVIEW_HEADING,
        "GitHub shows another picture than `.github/social-preview.png`: opened #1.",
    ]
    issue = github.issues[1]
    assert issue["title"] == PREVIEW_TITLE == "Upload the new social preview"
    # Nothing fails: a step waits for a person, and the label says so.
    assert issue["labels"] == [STEP, "maintenance"]
    # The label, for a repository whose labels.toml lacks it.
    assert github.labels[STEP] == {
        "name": STEP,
        "color": STEP_COLOR,
        "description": STEP_DESCRIPTION,
    }
    assert len(STEP_DESCRIPTION) <= 100
    assert LABEL not in github.labels
    assert github.state_of(1) == {
        "key": "social-preview",
        "sha256": hashlib.sha256(b"the picture").hexdigest(),
    }
    picture = f"https://github.com/{REPO}/blob/{HEAD}/.github/social-preview.png"
    assert issue["body"].split("\n", 1)[1] == (
        "GitHub shows an older social preview for links to this repository, not "
        "`.github/social-preview.png` of `main`. GitHub takes the social preview "
        "only from an upload, which no API offers:\n\n"
        f"1. Save [the picture]({picture}?raw=true).\n"
        "2. Upload it under [Settings → General → Social preview]"
        f"(https://github.com/{REPO}/settings): **Edit** → **Upload an image…**\n\n"
        "The nightly look of the bot-health bot closes this issue once GitHub shows "
        "this picture, byte for byte.\n\n"
        "![The new social preview, .github/social-preview.png of main]"
        f"({picture}?raw=true)\n"
    )

    # The next night, nothing changed: the issue stays as it is, without a
    # notification.
    github.calls.clear()
    summary, healthy = sweep(api_of(github), REPO, root, NOW, serving(b"older"))
    assert healthy
    assert writes(github) == [("POST", "graphql")]
    assert preview_lines(summary)[-1] == (
        "GitHub shows another picture than `.github/social-preview.png`: #1."
    )

    # The picture changes again before anyone uploads it: the issue shows the new one.
    with_a_picture(root, b"the next picture")
    github.picture_commits = [{"sha": LEFT}]
    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"older"))
    assert preview_lines(summary)[-1] == (
        "`.github/social-preview.png` changed again: updated #1."
    )
    assert github.state_of(1)["sha256"] == (
        hashlib.sha256(b"the next picture").hexdigest()
    )
    assert f"/blob/{LEFT}/.github/social-preview.png" in github.issues[1]["body"]
    assert 1 not in github.comments

    # Someone uploads it: the next night closes the issue.
    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"the next picture"))
    assert preview_lines(summary)[-1] == (
        "GitHub shows `.github/social-preview.png` now: closed #1."
    )
    assert github.issues[1]["state"] == "closed"
    assert github.issues[1]["state_reason"] == "completed"
    assert github.comments[1] == [
        "GitHub shows `.github/social-preview.png` of `main` now."
    ]

    # And then there is nothing to do.
    github.calls.clear()
    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"the next picture"))
    assert preview_lines(summary)[-1] == "GitHub shows `.github/social-preview.png`."
    assert writes(github) == [("POST", "graphql")]


def test_an_issue_of_the_social_preview_from_before_its_label_closes_as_well(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # An issue that an earlier release opened with the label bot-failure keeps its
    # labels, so that the pager, which pages it as a bot-failure issue, also hears
    # of its end.
    root = with_a_picture(tmp_path)
    number = github.add_issue("social-preview", sha256=PICTURE_SHA)
    uploaded(github)

    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"older"))
    assert preview_lines(summary)[-1] == (
        f"GitHub shows another picture than `.github/social-preview.png`: #{number}."
    )
    assert len(github.issues) == 1

    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"the picture"))
    assert preview_lines(summary)[-1] == (
        f"GitHub shows `.github/social-preview.png` now: closed #{number}."
    )
    assert github.issues[number]["state"] == "closed"
    assert github.issues[number]["labels"] == [LABEL]


def test_the_issue_of_the_social_preview_counts_once_with_both_labels(
    github: FakeGitHub, tmp_path: Path
) -> None:
    root = with_a_picture(tmp_path)
    older = github.add_issue("social-preview", sha256=PICTURE_SHA)
    newer = github.add_issue("social-preview", sha256=PICTURE_SHA)
    # Someone gave the newer issue the label of the step as well: it is listed twice,
    # and still the one that stays.
    github.issues[newer]["labels"] = [STEP, LABEL]
    uploaded(github)

    summary, _ = sweep(api_of(github), REPO, root, NOW, serving(b"older"))

    assert preview_lines(summary)[-1] == (
        f"GitHub shows another picture than `.github/social-preview.png`: #{newer}."
    )
    assert github.issues[newer]["state"] == "open"
    assert github.issues[older]["state"] == "closed"
    assert github.comments[older] == [f"Continued in #{newer}."]


def test_a_social_preview_that_nobody_uploaded_gets_the_issue_too(
    github: FakeGitHub, tmp_path: Path
) -> None:
    root = with_a_picture(tmp_path)
    # A list of commits that names none links the picture of the branch.
    github.picture_commits = []

    _, healthy = sweep(api_of(github), REPO, root, NOW, serving(b"unread"))

    assert healthy
    body = github.issues[1]["body"]
    assert "GitHub shows a card of its own for links to this repository" in body
    assert "/blob/main/.github/social-preview.png?raw=true" in body


def test_a_social_preview_larger_than_github_takes_asks_for_a_smaller_one(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # GitHub takes an upload of at most 1 MB: the issue asks for a smaller picture.
    root = with_a_picture(tmp_path, b"x" * (1024 * 1024 + 1))
    uploaded(github)

    _, healthy = sweep(api_of(github), REPO, root, NOW, serving(b"older"))

    assert healthy
    assert (
        "only from an upload, which no API offers:\n\n"
        "`.github/social-preview.png` is larger than the 1 MB that GitHub takes for "
        "an upload: first render a smaller one, with fewer colors or a simpler "
        "screenshot, with `bash scripts/social-preview.sh`, and commit it.\n\n"
        "1. Save [the picture]"
    ) in github.issues[1]["body"]


@pytest.mark.parametrize(
    "page",
    [
        '<div class="panel" data-default-panel>\n',
        '<div class="panel">\n  <div class="card checks">\n',
    ],
)
def test_the_default_panel_of_a_kind_is_no_picture_to_upload(
    github: FakeGitHub, tmp_path: Path, page: str
) -> None:
    # The checklist asks first to replace the panel with the project itself.
    root = with_a_picture(tmp_path, page=page)

    summary, healthy = sweep(api_of(github), REPO, root, NOW, serving(b"older"))

    assert healthy
    assert "Social preview" not in summary
    assert github.issues == {}
    assert ("POST", "graphql") not in github.calls


def test_an_issue_without_a_picture_to_upload_closes(
    github: FakeGitHub, tmp_path: Path
) -> None:
    number = github.add_issue("social-preview", sha256="0" * 64)
    root = with_a_picture(tmp_path, page='<div class="panel" data-default-panel>\n')

    summary, _ = sweep(api_of(github), REPO, root, NOW)
    assert preview_lines(summary)[-1] == f"No picture to upload: closed #{number}."
    assert github.issues[number]["state_reason"] == "not_planned"
    assert github.comments[number] == [
        "`.github/social-preview.png` is gone, or `.github/social-preview.html` "
        "shows the default panel again: there is no picture to upload."
    ]

    # Without the picture, the look says nothing of it.
    summary, _ = sweep(api_of(github), REPO, tmp_path / "elsewhere", NOW)
    assert "Social preview" not in summary


@pytest.mark.parametrize("upload", [True, False])
def test_a_private_repository_waits_for_no_social_preview(
    github: FakeGitHub, tmp_path: Path, upload: bool
) -> None:
    # GitHub shows the social preview only for a public repository and may serve the
    # upload of a private one to nobody without a token: the look downloads nothing,
    # passes, and opens no issue that asks for an upload which nobody would see.
    root = with_a_picture(tmp_path)
    if upload:
        uploaded(github)
    github.preview["isPrivate"] = True

    summary, healthy = sweep(
        api_of(github), REPO, root, NOW, serving(TimeoutError("timed out"))
    )

    assert healthy
    assert preview_lines(summary) == [
        *PREVIEW_HEADING,
        "The repository is private, and GitHub shows the social preview only for a "
        "public repository: the look compares nothing until it is public.",
    ]
    assert github.issues == {}


def test_the_issue_of_a_repository_that_turned_private_closes(
    github: FakeGitHub, tmp_path: Path
) -> None:
    root = with_a_picture(tmp_path)
    sweep(api_of(github), REPO, root, NOW)
    assert github.issues[1]["state"] == "open"
    github.preview["isPrivate"] = True

    summary, healthy = sweep(api_of(github), REPO, root, NOW)

    assert healthy
    assert preview_lines(summary)[-1] == "The repository is private: closed #1."
    assert github.issues[1]["state"] == "closed"
    assert github.issues[1]["state_reason"] == "not_planned"
    assert github.comments[1] == [
        "The repository is private, and GitHub shows the social preview only for a "
        "public repository: the nightly look asks for the upload again once it is "
        "public."
    ]

    # Public again, the look asks for the upload once more.
    github.preview["isPrivate"] = False
    summary, _ = sweep(api_of(github), REPO, root, NOW)
    assert preview_lines(summary)[-1].endswith(": opened #2.")


@pytest.mark.parametrize(
    ("refused", "upload", "error"),
    [
        (False, TimeoutError("timed out"), f"`{UPLOAD}: timed out`"),
        (True, None, "`GitHub answered 0: refused`"),
    ],
)
def test_a_social_preview_that_cannot_be_compared_fails_the_look(
    github: FakeGitHub,
    tmp_path: Path,
    refused: bool,
    upload: OSError | None,
    error: str,
) -> None:
    root = with_a_picture(tmp_path)
    uploaded(github)
    github.graphql_refused = refused

    summary, healthy = sweep(api_of(github), REPO, root, NOW, serving(upload or b"x"))

    assert not healthy
    assert preview_lines(summary)[-1] == f"Couldn't compare it: {error}"
    assert github.issues == {}


@pytest.mark.parametrize("watched", [True, False], ids=["notices", "no notices"])
def test_a_social_preview_that_github_fails_to_show_fails_no_look(
    github: FakeGitHub, tmp_path: Path, waits: list[float], watched: bool
) -> None:
    # In an outage of GitHub, as for the workflows: the next look compares it.
    root = with_a_picture(tmp_path)
    uploaded(github)
    github.graphql_refused = True
    github.graphql_error = "gh: Bad Gateway (HTTP 502)"
    notices: list[str] | None = [] if watched else None

    summary, healthy = sweep(
        api_of(github), REPO, root, NOW, serving(b"x"), notices=notices
    )

    assert healthy
    assert preview_lines(summary)[-1].startswith(
        "Couldn't compare it: `GitHub answered 502"
    )
    if notices is not None:
        assert len(notices) == 1
        assert notices[0].startswith(
            "::notice title=GitHub is unavailable::GitHub kept failing"
        )


# ---------------------------------------------------------------- Renovate


def log_line(level: int, message: str, **details: Any) -> str:
    return json.dumps({"name": "renovate", "level": level, "msg": message, **details})


LOG = [
    "not JSON",
    "[1, 2]",
    json.dumps({"level": "warn", "msg": "a level that isn't a number"}),
    log_line(30, "Repository started", repository="Dennis-Otto/app"),
    log_line(
        40,
        "Error executing pip-compile",
        repository="Dennis-Otto/app",
        packageFile="requirements-test.in",
        err={"message": "unknown option --unsafe-package\nmore"},
    ),
    log_line(
        40,
        "Error executing pip-compile",
        repository="Dennis-Otto/app",
        packageFile="requirements-test.in",
        err={"message": "unknown option --unsafe-package\nmore"},
    ),
    log_line(40, "Base branch is missing", repository="Dennis-Otto/app"),
    log_line(50, "Repository has unknown error", repository="Dennis-Otto/secret"),
    log_line(60, "A | fatal", err="no dict", branch="renovate/x"),
    log_line(40, "In another", repository="Dennis-Otto/gone"),
    log_line(40, "Strange name", repository="no name"),
    log_line(40, "Error", repository="Dennis-Otto/flaky"),
]


def test_the_problems_in_the_log_of_renovate() -> None:
    problems = renovate_problems(LOG)

    assert problems == {
        Problem(
            "Dennis-Otto/app",
            "WARN",
            "Error executing pip-compile",
            "requirements-test.in",
            "unknown option --unsafe-package\nmore",
        ): 2,
        Problem("Dennis-Otto/app", "WARN", "Base branch is missing", "", ""): 1,
        Problem(
            "Dennis-Otto/secret", "ERROR", "Repository has unknown error", "", ""
        ): 1,
        Problem("", "ERROR", "A | fatal", "renovate/x", ""): 1,
        Problem("Dennis-Otto/gone", "WARN", "In another", "", ""): 1,
        Problem("no name", "WARN", "Strange name", "", ""): 1,
        Problem("Dennis-Otto/flaky", "WARN", "Error", "", ""): 1,
    }


def test_renovate_keeps_one_issue_of_its_problems(
    github: FakeGitHub, tmp_path: Path
) -> None:
    api = api_of(github)
    log = tmp_path / "problems.json"
    log.write_text("\n".join(LOG) + "\n", encoding="utf-8")
    github.others = {
        "Dennis-Otto/app": {"private": False},
        "Dennis-Otto/secret": {"private": True},
        "Dennis-Otto/flaky": 502,
    }

    summary = renovate_report(api, REPO, [log], RUN)

    issue = github.issues[1]
    assert issue["title"] == RENOVATE_TITLE
    assert issue["labels"] == [LABEL, "maintenance", "dependencies"]
    assert github.state_of(1) == {"key": RENOVATE, "quiet": 0}
    body = issue["body"]
    assert body.split("\n", 1)[1] + "\nOpened #1.\n" == summary
    assert f"Renovate logged warnings or errors in [its run]({RUN})." in body
    assert (
        "### Dennis-Otto/app\n\n"
        "| Level | Message | Where | Detail | Times |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| WARN | `Base branch is missing` |  |  | 1 |\n"
        "| WARN | `Error executing pip-compile` | `requirements-test.in` "
        "| `unknown option --unsafe-package` | 2 |\n"
    ) in body
    assert "### Renovate itself\n" in body
    assert "| ERROR | `A \\| fatal` | `renovate/x` |  | 1 |" in body
    # Private, gone, an odd name and an error of GitHub: no name in a public issue.
    for hidden in ("secret", "gone", "no name", "flaky"):
        assert hidden not in body, hidden
    assert body.endswith(
        "\n4 more in private repositories, which a public issue doesn't name.\n"
    )
    asked = [path for method, path in github.calls if path.startswith("repos/Dennis")]
    assert asked.count("repos/Dennis-Otto/app") == 1
    assert "repos/no name" not in asked

    # A later run with problems replaces them.
    log.write_text(log_line(40, "Only this") + "\n", encoding="utf-8")
    number = github.add_issue(RENOVATE, quiet=2)
    github.issues[1]["state"] = "closed"

    summary = renovate_report(api, REPO, [log], RUN)

    assert summary.endswith(f"\nUpdated #{number}.\n")
    assert github.state_of(number) == {"key": RENOVATE, "quiet": 0}
    assert "`Only this`" in github.issues[number]["body"]


def test_the_issue_of_renovate_closes_after_quiet_runs(
    github: FakeGitHub, tmp_path: Path
) -> None:
    api = api_of(github)
    log = tmp_path / "problems.json"
    log.write_text("", encoding="utf-8")
    number = github.add_issue(RENOVATE, quiet=0)
    text = github.issues[number]["body"].split("\n", 1)[1]

    for quiet in range(1, QUIET_RUNS):
        summary = renovate_report(api, REPO, [log], RUN)

        assert summary == (
            f"Renovate logged no problem; #{number} closes after "
            f"{QUIET_RUNS - quiet} more runs like this.\n"
        )
        assert github.state_of(number)["quiet"] == quiet
        assert github.issues[number]["body"].split("\n", 1)[1] == text

    summary = renovate_report(api, REPO, [log], RUN)

    assert summary == f"Renovate logged no problem: closed #{number}.\n"
    assert github.issues[number]["state"] == "closed"
    assert github.comments[number] == [
        f"Renovate logged no problem in {QUIET_RUNS} runs in a row, the latest "
        f"[this one]({RUN})."
    ]
    assert renovate_report(api, REPO, [log], RUN) == (
        "Renovate logged no warning and no error.\n"
    )


def test_a_run_that_missed_a_repository_is_not_a_quiet_one(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The repository with the problems may be the one that didn't finish.
    log = tmp_path / "problems.json"
    log.write_text("", encoding="utf-8")
    number = github.add_issue(RENOVATE, quiet=QUIET_RUNS - 1)

    summary = renovate_report(api_of(github), REPO, [log], RUN, complete=False)

    assert summary == (
        "Renovate logged no problem, but not every repository finished; "
        f"#{number} stays as it is.\n"
    )
    assert writes(github) == []
    assert github.issues[number]["state"] == "open"

    # The problems of the repositories that did finish still reach the issue.
    log.write_text(log_line(40, "Base branch is missing"), encoding="utf-8")
    renovate_report(api_of(github), REPO, [log], RUN, complete=False)
    assert "`Base branch is missing`" in github.issues[number]["body"]
    assert github.state_of(number)["quiet"] == 0


def test_without_a_log_the_issue_of_renovate_stays(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.add_issue(RENOVATE, quiet=0)

    summary = renovate_report(api_of(github), REPO, [tmp_path / "missing.json"], RUN)

    assert summary == "Renovate wrote no log of problems; the issue stays as it is.\n"
    assert writes(github) == []


def test_the_issue_of_renovate_lists_the_problems_of_every_repository(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The blueprint runs Renovate once for each repository, with a token for it alone,
    # and one issue still tells them all; a run that ended before Renovate wrote its
    # log, or wrote none, takes nothing from the others.
    first = tmp_path / "first.json"
    first.write_text(
        log_line(40, "Base branch is missing", repository="Dennis-Otto/app") + "\n",
        encoding="utf-8",
    )
    second = tmp_path / "second.json"
    second.write_text(
        log_line(50, "Repository has unknown error", repository="Dennis-Otto/other")
        + "\n"
        + log_line(40, "A rule of the bot", branch="renovate/x")
        + "\n",
        encoding="utf-8",
    )
    empty = tmp_path / "empty.json"
    empty.write_text("", encoding="utf-8")
    github.others = {
        "Dennis-Otto/app": {"private": False},
        "Dennis-Otto/other": {"private": False},
    }

    summary = renovate_report(
        api_of(github), REPO, [first, tmp_path / "missing.json", second, empty], RUN
    )

    assert "### Dennis-Otto/app\n" in summary
    assert "`Base branch is missing`" in summary
    assert "### Dennis-Otto/other\n" in summary
    assert "`Repository has unknown error`" in summary
    assert "### Renovate itself\n" in summary
    assert github.issues[1]["body"].split("\n", 1)[1] + "\nOpened #1.\n" == summary


def test_the_issue_of_renovate_lists_a_few_problems(
    github: FakeGitHub, tmp_path: Path
) -> None:
    log = tmp_path / "problems.json"
    log.write_text(
        "\n".join(log_line(40, f"Problem {n:03}") for n in range(MOST_PROBLEMS + 5)),
        encoding="utf-8",
    )

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert summary.count("| WARN |") == MOST_PROBLEMS
    assert "\nAnd 5 more in the log of the run.\n" in summary
    assert "private" not in summary
    assert "collision" not in summary


def test_the_issue_of_renovate_counts_the_updates_that_collided(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Two updates of one image met in one branch, and Renovate kept the new version,
    # which then waited for its release age, so neither came (#859). The rules of the
    # blueprint raise the line to a warning; the issue says which update it dropped,
    # how often, and what keeps them apart.
    collision = log_line(
        40,
        "Ignoring upgrade collision",
        repository="Dennis-Otto/app",
        branch="renovate/the-images",
        packageFile="demo/compose.yaml",
        depName="nextcloud",
        currentValue="33.0.9-apache",
        previousNewValue="33.0.10-apache",
        thisNewValue="33.0.9-apache",
    )
    log = tmp_path / "problems.json"
    log.write_text(f"{collision}\n{collision}\n", encoding="utf-8")
    github.others = {"Dennis-Otto/app": {"private": False}}

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert (
        "| WARN | `Ignoring upgrade collision` | `demo/compose.yaml` "
        "| `nextcloud 33.0.9-apache: kept 33.0.10-apache, dropped 33.0.9-apache` "
        "| 2 |\n"
    ) in summary
    assert (
        "\nAn upgrade collision: two updates of one dependency met in one branch, "
        "and Renovate committed only the one that it kept, or neither when that one "
        "waits, as for its release age. A rule that gives one of them a branch of its "
        "own keeps them apart, as the blueprint does with the digests of the images.\n"
    ) in summary


EMPTY_COMMIT = "Detected empty commit - aborting git push"
REFRESH = "renovate/pip-compile-refresh"
# The group of the blueprint's own refresh of requirements-dev.txt.
GROUPED = "renovate/lock-file-maintenance-the-tools-of-the-blueprint's-tests"
# The refreshes of npm and Composer, and the group of the blueprint's own refresh of
# .github/a11y and .github/prose, on which locks --refresh runs (decision 1399).
NPM_REFRESH = "renovate/lock-file-maintenance"
COMPOSER_REFRESH = "renovate/composer-lock-file-maintenance"
DOCUMENTS = "renovate/lock-file-maintenance-the-tools-of-the-documents"
BLUEPRINT = "Dennis-Otto/repo-blueprint"
APP = "Dennis-Otto/issue-assistant"
SITE = "Dennis-Otto/dennis-otto.github.io"
NEXTCLOUD_APP = "Dennis-Otto/paperless-sync"


def empty_commit(repository: str, branch: str) -> str:
    """Renovate's warning for an empty commit, with the fields that it carries."""
    return log_line(
        40,
        EMPTY_COMMIT,
        repository=repository,
        branch=branch,
        commitRes={"changes": 0, "insertions": 0, "deletions": 0},
    )


def open_pulls_of(repository: str, branch: str) -> str:
    """The request for the open pull requests of a branch, as GitHub's other paths."""
    owner = repository.split("/")[0]
    return f"{repository}/pulls?state=open&head={owner}:{urllib.parse.quote(branch)}"


def public(github: FakeGitHub, *repositories: str) -> None:
    """Public repositories without an open pull request of the branches of the test."""
    for repository in repositories:
        github.others[repository] = {"private": False}
        for branch in (
            REFRESH,
            GROUPED,
            NPM_REFRESH,
            COMPOSER_REFRESH,
            DOCUMENTS,
            "renovate/lock-file-maintenance-other",
        ):
            github.others[open_pulls_of(repository, branch)] = []


def test_renovate_leaves_out_the_empty_commit_of_a_refresh_with_nothing_to_bring(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # After the weekly refresh merged, Renovate builds it again in every run of that
    # Monday, and locks --refresh takes every version back to main's (#1127).
    public(github, APP, SITE, BLUEPRINT)
    log = tmp_path / "problems.json"
    lines = [
        empty_commit(APP, REFRESH),
        empty_commit(SITE, REFRESH),
        empty_commit(BLUEPRINT, GROUPED),
        empty_commit(BLUEPRINT, GROUPED),
    ]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert summary == (
        "Renovate logged 4 warnings that need nothing: an empty commit of "
        f"{REFRESH} in {SITE} and {APP}: the weekly refresh has no version a week old "
        "to bring, and no pull request of the branch is open; an empty commit of "
        f"{GROUPED} in {BLUEPRINT}: the weekly refresh has no version a week old to "
        "bring, and no pull request of the branch is open.\n\n"
        "Renovate logged no other warning and no error.\n"
    )
    assert writes(github) == []
    # One question for each branch of each repository.
    asked = [path for _, path in github.calls if "/pulls?" in path]
    assert len(asked) == len(set(asked)) == 3

    # With an open issue, the run counts as quiet.
    log.write_text(empty_commit(APP, REFRESH) + "\n", encoding="utf-8")
    number = github.add_issue(RENOVATE, quiet=1)

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert summary == (
        "Renovate logged 1 warning that needs nothing: an empty commit of "
        f"{REFRESH} in {APP}: the weekly refresh has no version a week old to bring, "
        "and no pull request of the branch is open.\n\n"
        f"Renovate logged no problem; #{number} closes after "
        f"{QUIET_RUNS - 2} more runs like this.\n"
    )
    assert github.state_of(number)["quiet"] == 2


def test_renovate_leaves_out_the_empty_commit_of_a_refresh_of_npm_or_composer(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # locks --refresh builds the lock files of npm and Composer again from those of
    # main (decision 1399): a weekly refresh with nothing left to bring is empty, as
    # that of pip-compile, also in the blueprint's group of npm.
    public(github, SITE, NEXTCLOUD_APP, BLUEPRINT)
    log = tmp_path / "problems.json"
    lines = [
        empty_commit(SITE, NPM_REFRESH),
        empty_commit(NEXTCLOUD_APP, COMPOSER_REFRESH),
        empty_commit(BLUEPRINT, DOCUMENTS),
        empty_commit(BLUEPRINT, NPM_REFRESH),
        empty_commit(BLUEPRINT, COMPOSER_REFRESH),
    ]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    week = "the weekly refresh has no version a week old to bring"
    closed = "and no pull request of the branch is open"
    assert summary == (
        "Renovate logged 5 warnings that need nothing: an empty commit of "
        f"{NPM_REFRESH} in {SITE} and {BLUEPRINT}: {week}, {closed}; an empty commit "
        f"of {COMPOSER_REFRESH} in {NEXTCLOUD_APP} and "
        f"{BLUEPRINT}: the weekly refresh has no new version to bring, {closed}; an "
        f"empty commit of {DOCUMENTS} in {BLUEPRINT}: {week}, {closed}.\n\n"
        "Renovate logged no other warning and no error.\n"
    )
    assert writes(github) == []


@pytest.mark.parametrize(
    ("repository", "branch"),
    [
        # A security update that can't land, as in #212 and #384.
        (APP, "renovate/pypi-pillow-vulnerability"),
        # A group that the list doesn't know, whose refresh may run no locks --refresh.
        (BLUEPRINT, "renovate/lock-file-maintenance-other"),
        # The groups of the blueprint's own refreshes, in another repository.
        (APP, GROUPED),
        (APP, DOCUMENTS),
        # A refresh that waits for the maintainer, where no locks --refresh runs.
        (APP, "renovate/review-lock-file-maintenance"),
        # Renovate itself, which names no repository.
        ("", REFRESH),
    ],
    ids=[
        "security update",
        "other group",
        "group elsewhere",
        "group of npm elsewhere",
        "refresh for review",
        "no repository",
    ],
)
def test_renovate_lists_the_empty_commit_of_any_other_branch(
    github: FakeGitHub, tmp_path: Path, repository: str, branch: str
) -> None:
    public(github, APP, BLUEPRINT)
    github.others[open_pulls_of(APP, branch)] = []
    log = tmp_path / "problems.json"
    log.write_text(empty_commit(repository, branch) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert f"| WARN | `{EMPTY_COMMIT}` | `{branch}` |  | 1 |" in summary
    assert "need nothing" not in summary
    assert summary.endswith("\nOpened #1.\n")


@pytest.mark.parametrize("branch", [REFRESH, NPM_REFRESH, COMPOSER_REFRESH])
def test_renovate_lists_the_empty_commit_of_a_refresh_whose_pull_request_is_open(
    github: FakeGitHub, tmp_path: Path, branch: str
) -> None:
    # Renovate couldn't commit to the branch of an open pull request.
    public(github, APP)
    github.others[open_pulls_of(APP, branch)] = [{"number": 445}]
    log = tmp_path / "problems.json"
    log.write_text(empty_commit(APP, branch) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert f"| WARN | `{EMPTY_COMMIT}` | `{branch}` |  | 1 |" in summary
    assert "need nothing" not in summary


@pytest.mark.parametrize(
    "other",
    [
        log_line(
            40,
            "artifactErrors",
            repository=APP,
            branch=REFRESH,
            packageFile="requirements-dev.in",
        ),
        log_line(
            40,
            "Branch not created because artifact update failed",
            repository=APP,
            branch=REFRESH,
        ),
    ],
    ids=["artifact errors", "branch not created"],
)
def test_renovate_lists_the_empty_commit_beside_another_problem_of_its_branch(
    github: FakeGitHub, tmp_path: Path, other: str
) -> None:
    # The other line names the lock file as its place, and still counts by its branch;
    # the other branch of the repository needs nothing.
    public(github, APP)
    log = tmp_path / "problems.json"
    log.write_text(
        f"{empty_commit(APP, REFRESH)}\n{other}\n{empty_commit(SITE, REFRESH)}\n",
        encoding="utf-8",
    )
    public(github, SITE)

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert f"| WARN | `{EMPTY_COMMIT}` | `{REFRESH}` |  | 1 |" in summary
    assert f"`{json.loads(other)['msg']}`" in summary
    assert summary.startswith(
        f"Renovate logged 1 warning that needs nothing: an empty commit of {REFRESH} "
        f"in {SITE}: "
    )
    assert f"in {APP}" not in summary.split("\n", 1)[0]


@pytest.mark.parametrize("answer", [502, 404], ids=["error", "not found"])
def test_renovate_lists_the_empty_commit_when_github_doesnt_answer_about_its_pull(
    github: FakeGitHub, tmp_path: Path, answer: int
) -> None:
    public(github, APP)
    github.others[open_pulls_of(APP, REFRESH)] = answer
    log = tmp_path / "problems.json"
    log.write_text(empty_commit(APP, REFRESH) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert f"| WARN | `{EMPTY_COMMIT}` | `{REFRESH}` |  | 1 |" in summary
    assert "need nothing" not in summary


def test_renovate_counts_the_empty_commit_of_a_private_repository(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The token of the job can't read the pull requests of a private repository of
    # another owner, nor the repository: its warning stays a problem, unnamed.
    log = tmp_path / "problems.json"
    log.write_text(empty_commit("someone/private", REFRESH) + "\n", encoding="utf-8")

    summary = renovate_report(api_of(github), REPO, [log], RUN)

    assert summary.endswith(
        "\n1 more in private repositories, which a public issue doesn't name.\n"
        "\nOpened #1.\n"
    )
    assert not [path for _, path in github.calls if "/pulls?" in path]


# ---------------------------------------------------------------- the command line


def test_the_bot_ends_with_a_notice_when_github_keeps_failing(
    github: FakeGitHub, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github.fail[("GET", f"repos/{REPO}/actions/runs/1")] = 500

    assert (
        cli.main(["--repo", REPO, "bot-health", "run", "1"], Api(github), tmp_path) == 0
    )

    out, err = capsys.readouterr()
    assert out == ""
    assert err == (
        "::notice title=GitHub is unavailable::GitHub kept failing (GitHub answered "
        "500: simulated failure), as in an outage of GitHub "
        "(https://www.githubstatus.com), so the bot did nothing this time; its next "
        "run catches up. Nothing to do for a person.\n"
    )

    # A refusal is no outage: it fails as before.
    github.fail[("GET", f"repos/{REPO}/actions/runs/1")] = 403
    assert (
        cli.main(["--repo", REPO, "bot-health", "run", "1"], Api(github), tmp_path) == 2
    )
    assert "blueprint.py: GitHub answered 403" in capsys.readouterr().err

    # The daily look passes too, with the table and one notice.
    github.workflows = [workflow(1, "First")]
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs"
            "?branch=main&exclude_pull_requests=true&per_page=50",
        )
    ] = 502
    assert cli.main(["--repo", REPO, "bot-health", "sweep"], Api(github), tmp_path) == 0
    out, err = capsys.readouterr()
    assert "| `First` | couldn't look: `GitHub answered 502" in out
    assert err.startswith("::notice title=GitHub is unavailable::GitHub kept failing")


@pytest.mark.parametrize(
    ("event", "code"), [("schedule", 0), ("workflow_dispatch", 1), (None, 1)]
)
def test_only_a_run_of_the_schedule_leaves_a_used_up_rate_limit_to_the_next_one(
    github: FakeGitHub,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    event: str | None,
    code: int,
) -> None:
    # The schedule starts the next look by itself, and nobody that of another event.
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    if event:
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    github.workflows = [workflow(1, "First")]
    github.refusal = "API rate limit exceeded for installation ID 1."
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs"
            "?branch=main&exclude_pull_requests=true&per_page=50",
        )
    ] = 403

    done = cli.main(["--repo", REPO, "bot-health", "sweep"], Api(github), tmp_path)

    out, err = capsys.readouterr()
    assert done == code
    assert "| `First` | couldn't look: `GitHub answered 403: API rate limit" in out
    assert err == (
        "::notice title=The rate limit is used up::GitHub takes no more requests of "
        "the bot for now (GitHub answered 403: API rate limit exceeded for "
        "installation ID 1.), so it did nothing more this time; its next run on the "
        "schedule catches up. Nothing to do for a person.\n"
        if event == "schedule"
        else ""
    )


def test_the_command_line_runs_a_bot_again_that_harden_runner_stopped(
    github: FakeGitHub, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github.runs[1] = run_of(1, name="Welcome", event="pull_request_target")
    github.jobs[(1, 1)] = [stopped_job(12, "welcome")]
    github.annotations[12] = [STOPPED_JOB]
    command = ["--repo", REPO, "bot-health", "stopped", "1"]

    assert cli.main(command, Api(github), tmp_path) == 0
    assert capsys.readouterr().out.endswith(", so its failed jobs run once more.\n")
    assert github.reruns == [1]

    # A second try that GitHub refuses fails the bot, as a refused write does.
    github.rerun_by_another = run_of(1, name="Welcome", event="pull_request_target")
    assert cli.main(command, Api(github), tmp_path) == 1
    assert capsys.readouterr().out.endswith(", and GitHub refused to run it again.\n")

    # And GitHub that keeps failing ends it with a notice, as every bot-health bot.
    github.fail[("GET", f"repos/{REPO}/actions/runs/1")] = 502
    assert cli.main(command, Api(github), tmp_path) == 0
    assert capsys.readouterr().err.startswith("::notice title=GitHub is unavailable::")


def test_the_command_line_tells_a_run_that_github_could_not_start(
    github: FakeGitHub, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github.runs[1] = run_of(1)
    github.jobs[(1, 1)] = []

    assert (
        cli.main(["--repo", REPO, "bot-health", "run", "1"], Api(github), tmp_path) == 0
    )

    out, err = capsys.readouterr()
    assert "GitHub couldn't start" in out
    assert err.startswith("::notice title=GitHub is unavailable::GitHub couldn't start")
    assert "::notice" not in out


def test_the_branch_bot_leaves_the_line_after_a_check_that_github_could_not_start(
    github: FakeGitHub, capsys: pytest.CaptureFixture[str]
) -> None:
    github.runs[5] = run_of(5, name="Lint", event="pull_request", attempt=2)
    github.jobs[(5, 2)] = [never_started(51, "lint")]
    command = ["--repo", REPO, "next-branch", "--after", "5", "--attempt", "2"]

    assert cli.main(command, Api(github)) == 0

    out, err = capsys.readouterr()
    assert out == "GitHub couldn't start the run 5, so the line stays as it is.\n\n"
    assert err.startswith(
        "::notice title=GitHub is unavailable::GitHub couldn't start the run 5,"
    )
    assert writes(github) == []


def test_the_branch_bot_reads_the_run_with_the_token_of_its_job(
    github: FakeGitHub,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The token of the release app may not read runs, which a private repository
    # refuses with 403; the token of the job may not read the annotations.
    job = FakeGitHub()
    job.runs[5] = run_of(5, name="Lint", event="pull_request", attempt=2)
    job.jobs[(5, 2)] = [never_started(51, "lint")]
    job.fail[("GET", f"repos/{REPO}/check-runs/51/annotations?per_page=50")] = 403
    github.fail[("GET", f"repos/{REPO}/actions/runs/5/attempts/2")] = 403
    github.fail[
        ("GET", f"repos/{REPO}/actions/runs/5/attempts/2/jobs?per_page=100")
    ] = 403
    monkeypatch.setenv("ACTIONS_TOKEN", "the-token-of-the-job")
    monkeypatch.setenv("BOT_ACCOUNT", "release-app[bot]")
    monkeypatch.setattr(branches, "run_gh_as", lambda token: job)
    command = ["--repo", REPO, "next-branch", "--after", "5", "--attempt", "2"]

    assert cli.main(command, Api(github)) == 0

    out, _ = capsys.readouterr()
    assert out == "GitHub couldn't start the run 5, so the line stays as it is.\n\n"
    assert ("GET", f"repos/{REPO}/check-runs/51/annotations?per_page=50") in (
        github.calls
    )
    assert writes(github) == writes(job) == []


@pytest.mark.parametrize(
    ("command", "waits"),
    [
        (["bot-health", "run", "1"], True),
        (["bot-health", "sweep"], True),
        (["next-branch"], True),
        (["coach", "report", "abc"], True),
        # A check must not pass because GitHub failed.
        (["coach", "signatures", "1", "--base", "main"], False),
        (["settings", "apply"], False),
    ],
)
def test_only_the_bots_wait_out_an_outage_of_github(
    command: list[str], waits: bool
) -> None:
    assert cli.waits_out_an_outage(cli.parser().parse_args(command)) is waits


def test_the_command_line_of_the_bot(
    github: FakeGitHub,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    github.runs[1] = run_of(1)
    arguments = ["--repo", REPO, "bot-health"]

    assert cli.main([*arguments, "run", "1"], Api(github), tmp_path) == 0
    assert capsys.readouterr().out == (
        "Release: failed: runs the failed jobs once more.\n"
    )

    github.workflows = [workflow(1, "Broken")]
    github.fail[
        (
            "GET",
            f"repos/{REPO}/actions/workflows/1/runs"
            "?branch=main&exclude_pull_requests=true&per_page=50",
        )
    ] = 403
    assert cli.main([*arguments, "sweep"], Api(github), tmp_path) == 1
    assert "| `Broken` | couldn't look:" in capsys.readouterr().out
    github.workflows = []
    assert cli.main([*arguments, "sweep"], Api(github), tmp_path) == 0
    assert capsys.readouterr().out.startswith("### Bot health\n")

    log = tmp_path / "log.json"
    log.write_text("", encoding="utf-8")
    command = [*arguments, "renovate", str(log), "--run", RUN]
    assert cli.main(command, Api(github), tmp_path) == 0
    assert capsys.readouterr().out == "Renovate logged no warning and no error.\n"
    # Every log of a run, as the job of the blueprint names them with a pattern, which
    # stays as it is without a file that matches.
    other = tmp_path / "other.json"
    other.write_text(log_line(40, "In the second log"), encoding="utf-8")
    command = [*arguments, "renovate", str(log), str(other), "--run", RUN]
    assert cli.main(command, Api(github), tmp_path) == 0
    assert "`In the second log`" in capsys.readouterr().out
    command = [*arguments, "renovate", str(tmp_path / "*/problems.json"), "--run", RUN]
    assert cli.main(command, Api(github), tmp_path) == 0
    assert capsys.readouterr().out.startswith("Renovate wrote no log of problems;")
    # How the runs ended decides whether a run counts as quiet.
    number = github.add_issue(RENOVATE, quiet=0)
    command = [*arguments, "renovate", str(log), "--run", RUN, "--result", "failure"]
    assert cli.main(command, Api(github), tmp_path) == 0
    assert "stays as it is" in capsys.readouterr().out
    assert github.state_of(number)["quiet"] == 0
    command = [*arguments, "renovate", str(log), "--run", RUN, "--result", "success"]
    assert cli.main(command, Api(github), tmp_path) == 0
    assert github.state_of(number)["quiet"] == 1
    capsys.readouterr()

    # An error of GitHub ends the command as every other one.
    github.known = False
    assert cli.main([*arguments, "run", "1"], Api(github), tmp_path) == 2
    assert "doesn't know the repository" in capsys.readouterr().err


# ---------------------------------------------------------------- Renovate's pull requests

# The account that Renovate runs as: the release app, in a Renovate workflow.
RENOVATE_BOT = "octo-release[bot]"
PULLS = f"repos/{REPO}/pulls?state=open&per_page=100"


def renovate_pull(
    number: int,
    *,
    branch: str = "renovate/lock-file-maintenance",
    box: str | None = " ",
    updated: datetime = NOW - timedelta(hours=3),
    head: str | None = REPO,
    sha: str = "f" * 40,
    labels: Sequence[str] = (),
) -> dict[str, Any]:
    """An open pull request of Renovate, with its box for a rebase unticked (" "),
    ticked ("x") or missing (None)."""
    ticks = (
        ""
        if box is None
        else f"\n - [{box}] <!-- rebase-check -->If you want to rebase/retry this PR, "
        "check this box\n"
    )
    return {
        "number": number,
        "user": {"login": RENOVATE_BOT},
        "head": {
            "ref": branch,
            "sha": sha,
            "repo": {"full_name": head} if head else None,
        },
        "base": {"ref": "main"},
        "labels": [{"name": label} for label in labels],
        "body": f"This PR refreshes the lock files.\n\n---\n{ticks}\n---\n",
        "updated_at": stamp(updated),
    }


def commit_of(
    sha: str,
    login: str | None = RENOVATE_BOT,
    *,
    merge: bool = False,
    when: datetime = NOW - timedelta(hours=5),
) -> dict[str, Any]:
    """A commit of the pull request: of an account, or of an address that GitHub links
    to none (None); a merge has two parents."""
    return {
        "sha": sha * 40,
        "author": {"login": login} if login else None,
        "parents": [{"sha": "0" * 40}] * (2 if merge else 1),
        "commit": {"committer": {"date": stamp(when)}},
    }


def edited_comment(
    login: str = RENOVATE_BOT, when: datetime = NOW - timedelta(hours=1)
) -> dict[str, Any]:
    return {
        "user": {"login": login},
        "body": "### Edited/Blocked Notification\n\nRenovate will not automatically "
        "rebase this PR, because it does not recognize the last commit author and "
        "assumes somebody else may have edited the PR.",
        "updated_at": stamp(when),
    }


def renovate_lines(summary: str) -> list[str]:
    lines = summary.splitlines()
    return lines[lines.index("#### Pull requests of Renovate") + 2 :]


def test_the_daily_look_ticks_the_box_of_renovate_after_a_merge_of_main_by_a_person(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # #746 of 9 November 2026: two merges of main with Update branch, in the name of
    # a person, and Renovate left the branch alone for good.
    github.pulls = [renovate_pull(746, branch="renovate/pip-compile-refresh")]
    github.pull_commits[746] = [
        commit_of("a"),
        commit_of("b", "Dennis-Otto", merge=True),
        commit_of("c", "Dennis-Otto", merge=True),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert "- [x] <!-- rebase-check -->" in github.pulls[0]["body"]
    assert "- [ ] <!-- rebase-check -->" not in github.pulls[0]["body"]
    assert renovate_lines(summary) == [
        "- #746 `renovate/pip-compile-refresh`: Renovate took its branch for edited "
        "after merges of the base or commits of bots, which a new branch makes again: "
        "ticked the box for a rebase, and Renovate builds the branch anew in its next "
        "run."
    ]
    assert github.issues == {}
    # Renovate's word was not needed: the commits of a person say it.
    assert ("GET", f"repos/{REPO}/issues/746/comments?per_page=100") not in (
        github.calls
    )


def test_the_daily_look_leaves_renovate_alone_on_its_automatic_path(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.pulls = [
        # Renovate's own commits, and one of the bots that Renovate ignores.
        renovate_pull(1),
        # No commit to look at.
        renovate_pull(2, branch="renovate/actions"),
        # A bot that Renovate didn't complain about, or long before its commit.
        renovate_pull(3, branch="renovate/python"),
        # Not Renovate's: another branch, and a fork's branch of the same name.
        renovate_pull(4, branch="feat/dark-mode"),
        renovate_pull(5, head="someone/demo"),
        renovate_pull(6, head=None),
    ]
    github.pull_commits[1] = [commit_of("a"), commit_of("b", "release[bot]")]
    github.pull_commits[3] = [commit_of("a"), commit_of("b", "github-actions[bot]")]
    github.pull_comments[3] = [
        edited_comment(when=NOW - timedelta(hours=6)),
        # Someone who quotes Renovate.
        edited_comment("Dennis-Otto"),
    ]
    for number in (4, 5, 6):
        github.pull_commits[number] = [commit_of("a", "Dennis-Otto")]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert "Renovate" not in summary
    assert writes(github) == []


def test_the_daily_look_ticks_the_box_after_renovate_named_a_bot_it_doesnt_ignore(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # The Mend Renovate app ignores the release app alone: a commit of another bot
    # parks the branch, which Renovate says in its comment.
    github.pulls = [renovate_pull(9)]
    github.pull_commits[9] = [commit_of("a"), commit_of("b", "github-actions[bot]")]
    github.pull_comments[9] = [edited_comment()]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert "- [x] <!-- rebase-check -->" in github.pulls[0]["body"]
    assert renovate_lines(summary)[0].startswith(
        "- #9 `renovate/lock-file-maintenance`: Renovate took its branch for edited"
    )


@pytest.mark.parametrize("login", ["Dennis-Otto", None])
def test_the_daily_look_reports_a_change_of_a_person_on_a_branch_of_renovate(
    github: FakeGitHub, tmp_path: Path, login: str | None
) -> None:
    # A new branch would drop it, so the look ticks nothing and asks a person.
    github.pulls = [renovate_pull(790, branch="renovate/vimeo-psalm-7.x")]
    github.pull_commits[790] = [
        commit_of("a"),
        commit_of("b", login),
        commit_of("c", "Dennis-Otto", merge=True),
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert "- [ ] <!-- rebase-check -->" in github.pulls[0]["body"]
    line = (
        "#790 `renovate/vimeo-psalm-7.x`: Renovate takes its branch for edited, and "
        "it carries changes of a person that aren't merges of the base (`bbbbbbb`), "
        "which a new branch would drop. Move what they change to a pull request of "
        "its own, then tick the box for a rebase in its description, or close it."
    )
    assert renovate_lines(summary) == [f"- {line}", "", "Opened #1."]
    issue = github.issues[1]
    assert issue["title"] == "Renovate leaves pull requests alone"
    assert issue["labels"] == [LABEL, "maintenance", "dependencies"]
    assert MARKER.search(issue["body"])
    assert f"\n- {line}\n" in issue["body"]

    # The next look finds the same: the issue stays as it is.
    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert renovate_lines(summary)[-1] == "Listed in #1."
    assert ("PATCH", f"repos/{REPO}/issues/1") not in github.calls

    # Another pull request joins it.
    github.pulls.append(renovate_pull(791, box=None))
    github.pull_commits[791] = [commit_of("a"), commit_of("d", "Dennis-Otto")]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert renovate_lines(summary)[-1] == "Updated #1."
    assert "#791" in github.issues[1]["body"]

    # The person moved the change and ticked the box; Renovate built both anew.
    github.pull_commits[790] = github.pull_commits[791] = [commit_of("e")]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert renovate_lines(summary) == ["Closed #1."]
    assert github.issues[1]["state"] == "closed"
    assert github.comments[1] == [
        "Renovate takes every one of its open pull requests up again."
    ]


def test_the_daily_look_reports_a_branch_of_renovate_without_a_box(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.pulls = [renovate_pull(5, box=None)]
    github.pull_commits[5] = [commit_of("a"), commit_of("b", "Dennis-Otto", merge=True)]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert renovate_lines(summary) == [
        "- #5 `renovate/lock-file-maintenance`: Renovate takes its branch for edited, "
        "and its description has no box for a rebase: add the label `rebase`, which "
        "asks Renovate the same.",
        "",
        "Opened #1.",
    ]


def test_the_daily_look_waits_a_day_for_renovate_after_the_box_was_ticked(
    github: FakeGitHub, tmp_path: Path
) -> None:
    github.pulls = [
        renovate_pull(7, box="x"),
        renovate_pull(8, box="x", updated=NOW - timedelta(days=1, minutes=1)),
        # The night before, by a run that started a few minutes later than this one.
        renovate_pull(9, box="x", updated=NOW - timedelta(hours=23, minutes=55)),
    ]
    for number in (7, 8, 9):
        github.pull_commits[number] = [
            commit_of("a"),
            commit_of("b", "Dennis-Otto", merge=True),
        ]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert renovate_lines(summary) == [
        "- #7 `renovate/lock-file-maintenance`: its box for a rebase is ticked, and "
        "Renovate builds the branch anew in its next run.",
        "- #8 `renovate/lock-file-maintenance`: its box for a rebase has been ticked "
        "since 2026-10-12 11:59 UTC, and Renovate hasn't built the branch anew: look "
        "at the log of Renovate's latest run.",
        "- #9 `renovate/lock-file-maintenance`: its box for a rebase has been ticked "
        "since 2026-10-12 12:05 UTC, and Renovate hasn't built the branch anew: look "
        "at the log of Renovate's latest run.",
        "",
        "Opened #1.",
    ]
    assert "#7" not in github.issues[1]["body"]
    assert ("PATCH", f"repos/{REPO}/pulls/7") not in github.calls


@pytest.mark.parametrize(("status", "healthy"), [(503, True), (403, False)])
def test_the_daily_look_at_renovate_waits_out_an_outage(
    github: FakeGitHub, tmp_path: Path, status: int, healthy: bool
) -> None:
    github.fail[("GET", PULLS)] = status
    notices: list[str] = []

    summary, looked = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    assert looked is healthy
    assert renovate_lines(summary) == [
        f"Couldn't look: `GitHub answered {status}: simulated failure`"
    ]
    assert len(notices) == int(healthy)
    # Without a list of notices, the summary alone says it.
    _, looked = sweep(api_of(github), REPO, tmp_path, NOW)
    assert looked is healthy


# The head of a refresh of the lock files that the check of its age holds, and the job
# of that check.
HELD = "f" * 40
AGE_JOB = 77


def check_run(
    number: int,
    name: str,
    conclusion: str | None = "success",
    status: str = "completed",
) -> dict[str, Any]:
    return {"id": number, "name": name, "status": status, "conclusion": conclusion}


def annotation_of(command: str) -> dict[str, str]:
    """The annotation that GitHub makes of a workflow command, such as the notice that
    `locks --age` writes."""
    match = re.fullmatch(r"::(notice|warning|error) title=([^:]*)::(.*)", command)
    assert match, command
    level = "failure" if match[1] == "error" else match[1]
    return {"annotation_level": level, "title": match[2], "message": match[3]}


def held_refresh(
    github: FakeGitHub,
    *,
    built: datetime = NOW - timedelta(hours=10),
    ready: datetime | None = NOW - timedelta(hours=1),
    runs: Sequence[dict[str, Any]] = (),
    steps: Sequence[tuple[str, str]] = (),
    **pull: Any,
) -> None:
    """The weekly refresh of the lock files in #23, which Renovate built at built and
    whose check dependency-review failed at its step of the age alone, with the notice
    that each version that holds it is a week old from ready, or without one (None),
    as for a file whose versions the check can't date."""
    github.pulls = [renovate_pull(23, **pull)]
    github.pull_commits[23] = [commit_of("f", when=built)]
    github.check_runs[HELD] = [
        check_run(70, "check (python)"),
        check_run(71, "osv-scanner", "skipped"),
        # A run that a newer one replaced, and one that a concurrency group cancelled.
        check_run(72, "conventional title", "failure"),
        check_run(73, "update branches", "cancelled"),
        check_run(AGE_JOB, AGE_CHECK, "failure"),
        check_run(78, "conventional title"),
        *runs,
    ]
    github.actions_jobs[AGE_JOB] = job_of_a_run(
        AGE_JOB,
        AGE_CHECK,
        "failure",
        [
            ("Set up job", "success"),
            ("Check dependency changes for known vulnerabilities", "success"),
            ("Leave the vulnerabilities to OSV-Scanner", "skipped"),
            (AGE_STEP, "failure"),
            ("Explain the failure", "success"),
            *steps,
        ],
    )
    github.annotations[AGE_JOB] = [
        failure(
            "failure",
            "Renovate's weekly refresh of the lock files adds a version released less "
            "than a week ago.",
            "PR coach: The age of what the refresh of the lock files brings (in "
            "dependency-review)",
        ),
        failure("failure", "Process completed with exit code 1."),
        *([] if ready is None else [annotation_of(lock_age.ready_note(ready))]),
    ]


def test_the_daily_look_ticks_the_box_of_a_refresh_once_each_version_it_held_is_old(
    github: FakeGitHub, tmp_path: Path
) -> None:
    # Dennis-Otto/repo-blueprint#1358 of December 2026: the check of the age held the
    # refresh for 157 hours, while Renovate builds it only on Mondays, until a person
    # ticked the box. Here Renovate built it 10 hours ago, and each version that the
    # check named has been a week old for an hour, to the minute after it.
    held_refresh(github, ready=NOW - timedelta(hours=1, seconds=30))

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert TICKED in github.pulls[0]["body"]
    assert UNTICKED not in github.pulls[0]["body"]
    assert renovate_lines(summary) == [
        "- #23 `renovate/lock-file-maintenance`: only the age of what it brings held "
        "it, and each version that held it has been a week old since 2026-10-13 "
        "11:00 UTC: ticked the box for a rebase, and Renovate builds it anew in its "
        "next run, whose check of the age judges it again."
    ]
    assert github.issues == {}
    # The versions are reason enough: main doesn't count.
    assert not [path for _, path in github.calls if "/compare/" in path]

    # Until Renovate builds it anew, the look ticks nothing more.
    github.calls.clear()
    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW + timedelta(days=1))

    assert renovate_lines(summary) == [
        "- #23 `renovate/lock-file-maintenance`: only the age of what it brings holds "
        "it, and Renovate builds it anew in its next run, as its box for a rebase or "
        "its label asks."
    ]
    assert writes(github) == []

    # The new branch passes the check of its age.
    github.pulls = [renovate_pull(23, sha="e" * 40)]
    github.pull_commits[23] = [commit_of("e", when=NOW + timedelta(hours=2))]
    github.check_runs["e" * 40] = [check_run(90, AGE_CHECK)]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW + timedelta(days=1))

    assert "Renovate" not in summary
    assert writes(github) == []


def test_the_daily_look_counts_a_version_from_the_minute_that_it_is_a_week_old(
    github: FakeGitHub, tmp_path: Path
) -> None:
    held_refresh(github, ready=NOW)

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert TICKED in github.pulls[0]["body"]
    assert "a week old since 2026-10-13 12:00 UTC: ticked" in summary


@pytest.mark.parametrize(
    "ready",
    [None, NOW + timedelta(days=2), NOW - timedelta(days=4)],
    ids=["a file that nothing dates", "a young version", "a version of main"],
)
@pytest.mark.parametrize(
    "built", [NOW - timedelta(hours=20), NOW - timedelta(days=3, hours=4)]
)
def test_the_daily_look_ticks_the_box_of_a_held_refresh_once_main_moved_on(
    github: FakeGitHub, tmp_path: Path, ready: datetime | None, built: datetime
) -> None:
    # promptline#23 waited 21 days: a new branch from main may bring other versions,
    # whatever the check named, once a day at most.
    held_refresh(github, built=built, ready=ready)
    github.ahead[(HELD, "main")] = 2

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert TICKED in github.pulls[0]["body"]
    assert renovate_lines(summary) == [
        "- #23 `renovate/lock-file-maintenance`: only the age of what it brings held "
        "it, and `main` has moved on since its build of "
        f"{built:%Y-%m-%d %H:%M} UTC: ticked the box for a rebase, and Renovate "
        "builds it anew in its next run, whose check of the age judges it again."
    ]


WAITS = (
    "- #23 `renovate/lock-file-maintenance`: only the age of what it brings holds it: "
    "the look ticks its box for a rebase once "
)


@pytest.mark.parametrize(
    ("change", "line"),
    [
        (
            # The next night counts.
            {"built": NOW - timedelta(hours=19, minutes=59), "ready": None},
            f"{WAITS}`main` has moved on since a build at least 20 hours old.",
        ),
        (
            {"built": NOW - timedelta(days=2), "ready": NOW + timedelta(days=2)},
            f"{WAITS}each version that holds it is a week old, from 2026-10-15 12:00 "
            "UTC, or once `main` has moved on since a build at least 20 hours old.",
        ),
        (
            # A version of main that the refresh takes back, and which was a week old
            # already when Renovate built the refresh: a new branch from the same
            # main takes it back again.
            {"built": NOW - timedelta(days=2), "ready": NOW - timedelta(days=3)},
            f"{WAITS}`main` has moved on since a build at least 20 hours old.",
        ),
        (
            # A week old at the minute of the build: the build had it already.
            {"built": NOW - timedelta(days=2), "ready": NOW - timedelta(days=2)},
            f"{WAITS}`main` has moved on since a build at least 20 hours old.",
        ),
        (
            {"box": "x"},
            "- #23 `renovate/lock-file-maintenance`: only the age of what it brings "
            "holds it, and Renovate builds it anew in its next run, as its box for a "
            "rebase or its label asks.",
        ),
        (
            {"labels": ["dependencies", "rebase"]},
            "- #23 `renovate/lock-file-maintenance`: only the age of what it brings "
            "holds it, and Renovate builds it anew in its next run, as its box for a "
            "rebase or its label asks.",
        ),
    ],
    ids=[
        "main within the day",
        "a young version",
        "an old version",
        "a version old at the build",
        "the box ticked",
        "the label rebase",
    ],
)
def test_the_daily_look_waits_with_a_held_refresh_until_its_reason_may_be_gone(
    github: FakeGitHub, tmp_path: Path, change: dict[str, Any], line: str
) -> None:
    held_refresh(github, **change)
    github.ahead[(HELD, "main")] = 2 if change.get("ready", 1) is None else 0

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert renovate_lines(summary) == [line]
    assert writes(github) == []


def head_beyond_the_commits(github: FakeGitHub) -> None:
    """More than 100 commits, of which GitHub lists the first 100 alone."""
    github.pull_commits[23] = [commit_of("a")]


def job_unknown(github: FakeGitHub) -> None:
    """A check of that name from another app than the Actions."""
    del github.actions_jobs[AGE_JOB]


@pytest.mark.parametrize(
    ("change", "then"),
    [
        ({"runs": [check_run(79, "zizmor", None, "in_progress")]}, None),
        ({"runs": [check_run(80, AGE_CHECK)]}, None),
        ({"box": None}, None),
        ({}, head_beyond_the_commits),
    ],
    ids=[
        "a check still runs",
        "the check of the age passed again",
        "no box",
        "the head beyond the commits",
    ],
)
def test_the_daily_look_leaves_a_refresh_alone_that_it_cannot_judge(
    github: FakeGitHub,
    tmp_path: Path,
    change: dict[str, Any],
    then: Callable[[FakeGitHub], None] | None,
) -> None:
    held_refresh(github, built=NOW - timedelta(days=2), **change)
    github.ahead[(HELD, "main")] = 2
    if then is not None:
        then(github)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert "Renovate" not in summary
    assert writes(github) == []


@pytest.mark.parametrize(
    ("change", "then", "names"),
    [
        (
            {"runs": [check_run(79, "check (node)", "failure")]},
            None,
            "`check (node)`, `dependency-review`",
        ),
        (
            {
                "runs": [
                    check_run(79, "codeql", "timed_out"),
                    check_run(80, "check (node)", "failure"),
                    check_run(81, "zizmor", "failure"),
                ]
            },
            None,
            "`check (node)`, `codeql`, `dependency-review` and 1 more",
        ),
        (
            {"steps": [("Allow the blueprint's own action", "failure")]},
            None,
            "`dependency-review`",
        ),
        ({"branch": "renovate/the-actions"}, None, "`dependency-review`"),
        ({}, job_unknown, "`dependency-review`"),
    ],
    ids=[
        "another check failed",
        "several checks failed",
        "another step failed",
        "another update",
        "a check of another app",
    ],
)
def test_the_daily_look_has_an_update_built_anew_that_failed_on_an_older_main(
    github: FakeGitHub,
    tmp_path: Path,
    change: dict[str, Any],
    then: Callable[[FakeGitHub], None] | None,
    names: str,
) -> None:
    # Renovate builds a branch anew only for a conflict or a new version, and the branch
    # bot brings no update up to date whose required check failed (decision 1466).
    held_refresh(github, built=NOW - timedelta(days=2), **change)
    github.ahead[(HELD, "main")] = 2
    if then is not None:
        then(github)
    branch = change.get("branch", "renovate/lock-file-maintenance")

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert TICKED in github.pulls[0]["body"]
    assert UNTICKED not in github.pulls[0]["body"]
    assert renovate_lines(summary) == [
        f"- #23 `{branch}`: {names} failed on its head of 2026-10-11 12:00 UTC, and "
        "`main` has moved on since: ticked the box for a rebase, and Renovate builds it "
        "anew in its next run."
    ]
    assert github.issues == {}


@pytest.mark.parametrize(
    ("change", "ahead"),
    [
        ({}, 0),
        ({"built": NOW - timedelta(hours=19)}, 2),
        ({"labels": ["rebase"]}, 2),
        ({"box": "x"}, 2),
        ({"fixed": True}, 2),
    ],
    ids=[
        "main hasn't moved",
        "built less than a day ago",
        "its label asks already",
        "its box is ticked",
        "a pull request with its fix is open",
    ],
)
def test_the_daily_look_asks_for_no_new_branch_that_would_show_the_same(
    github: FakeGitHub, tmp_path: Path, change: dict[str, Any], ahead: int
) -> None:
    fixed = change.pop("fixed", False)
    built = change.pop("built", NOW - timedelta(days=2))
    held_refresh(github, built=built, branch="renovate/the-actions", **change)
    github.ahead[(HELD, "main")] = ahead
    if fixed:
        fix = renovate_pull(24, branch=f"{FIX_BRANCH}the-actions")
        github.pulls.append(fix)
    body = github.pulls[0]["body"]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert github.pulls[0]["body"] == body
    assert writes(github) == []
    assert "Renovate" not in summary


def test_the_look_knows_the_branches_of_the_fixes_of_updates() -> None:
    assert FIX_BRANCH == renovate_fix.BRANCH


def test_the_look_knows_the_check_of_the_age_its_step_and_its_branches() -> None:
    job = workflow_steps.job("quick-checks.yml", "dependency-review")
    assert job["name"] == AGE_CHECK
    step = workflow_steps.step("quick-checks.yml", "dependency-review", AGE_STEP)
    assert "locks --age" in step["run"]
    condition = workflow_steps.condition_of(step)
    branches = re.findall(r"startsWith\(github\.head_ref, '([^']+)'\)", condition)
    assert sorted(branches) == sorted(REFRESH_BRANCHES)
    # The step writes the notice that the look reads.
    assert lock_age.ready_of(annotation_of(lock_age.ready_note(NOW))) == NOW


# ---------------------------------------------------------------- releases of the blueprint

BLUEPRINT_RELEASE = "Dennis-Otto/repo-blueprint/releases/latest"


def answers(version: str, source: str = "gh:Dennis-Otto/repo-blueprint") -> str:
    return f"_commit: {version}\n_src_path: {source}\nproject_type: generic\n"


def a_repository_of_the_blueprint(
    github: FakeGitHub, root: Path, version: str, latest: str | None = "v1.20.0"
) -> None:
    """A repository with the blueprint bot and the answers of version, whose blueprint
    has latest as its latest release."""
    (root / ".copier-answers.yml").write_text(answers(version), encoding="utf-8")
    github.workflows = [workflow(9, "Blueprint update", path=BLUEPRINT_BOT)]
    if latest is not None:
        github.others[BLUEPRINT_RELEASE] = {"tag_name": latest}


def blueprint_lines(summary: str) -> list[str]:
    heading = "#### Releases of the blueprint\n\n"
    return summary.split(heading, 1)[1].split("\n\n", 1)[0].splitlines()


def test_the_daily_look_starts_the_blueprint_bot_for_a_newer_release(
    github: FakeGitHub, tmp_path: Path
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0-2-gabc1234")
    # The branch of an update before, which brings an older release.
    github.answers["blueprint/update"] = answers("v1.18.0")

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert blueprint_lines(summary) == [
        "`v1.20.0` is out, and this repository has `v1.17.0-2-gabc1234`: started the"
        " blueprint bot."
    ]
    assert github.dispatched == [(9, {"ref": "main"})]


@pytest.mark.parametrize(
    ("version", "latest"),
    [
        ("v1.20.0", "v1.20.0"),
        # Past the latest release, or an older release that GitHub calls the latest.
        ("v1.20.0-3-gabc1234", "v1.20.0"),
        ("v1.21.0", "v1.20.0"),
    ],
)
def test_the_daily_look_leaves_the_blueprint_bot_alone_without_a_newer_release(
    github: FakeGitHub, tmp_path: Path, version: str, latest: str
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, version, latest)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert blueprint_lines(summary) == [
        f"This repository has `{version}`, and `{latest}` is the latest."
    ]
    assert github.dispatched == []
    # Without a question about the branch of the bot.
    assert not [path for _, path in github.calls if "/contents/" in path]


def test_the_daily_look_leaves_the_blueprint_bot_alone_while_its_pull_request_has_it(
    github: FakeGitHub, tmp_path: Path
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    github.answers["blueprint/update"] = answers("v1.20.0")

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert blueprint_lines(summary) == [
        "The pull request of the blueprint bot brings `v1.20.0`."
    ]
    assert github.dispatched == []


def test_the_daily_look_says_when_the_blueprint_has_no_release(
    github: FakeGitHub, tmp_path: Path
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0", latest=None)

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert blueprint_lines(summary) == [
        "`Dennis-Otto/repo-blueprint` has no published release."
    ]
    assert github.dispatched == []


def test_the_daily_look_starts_the_blueprint_bot_once_when_its_schedule_was_missed(
    github: FakeGitHub, tmp_path: Path
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    bot = tmp_path / BLUEPRINT_BOT
    bot.parent.mkdir(parents=True)
    bot.write_text(SCHEDULED, encoding="utf-8")

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    # The run of its missed schedule brings the release anyway.
    assert github.dispatched == [(9, {"ref": "main", "inputs": {}})]
    assert "#### Releases of the blueprint" not in summary


def test_the_daily_look_starts_the_blueprint_bot_in_a_later_look_after_a_few_starts(
    github: FakeGitHub, tmp_path: Path
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    for number in range(MOST_STARTS):
        write(tmp_path, number, SCHEDULED)
    github.workflows += [
        workflow(number, f"W{number}") for number in range(MOST_STARTS)
    ]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert len(github.dispatched) == MOST_STARTS
    assert 9 not in [number for number, _ in github.dispatched]
    assert blueprint_lines(summary) == [
        "`v1.20.0` is out, and this repository has `v1.17.0`: the blueprint bot starts"
        " in a later look."
    ]


@pytest.mark.parametrize(
    ("state", "has_answers", "source"),
    [
        # The bot switched off, the blueprint itself without answers, a blueprint
        # elsewhere than on GitHub.
        ("disabled_manually", True, "gh:Dennis-Otto/repo-blueprint"),
        ("active", False, "gh:Dennis-Otto/repo-blueprint"),
        ("active", True, "https://gitlab.com/someone/blueprint.git"),
        ("active", True, "/a/folder/of/the/blueprint"),
    ],
)
def test_the_daily_look_says_nothing_of_the_blueprint_without_its_bot_or_answers(
    github: FakeGitHub, tmp_path: Path, state: str, has_answers: bool, source: str
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    github.workflows[0]["state"] = state
    if has_answers:
        (tmp_path / ".copier-answers.yml").write_text(
            answers("v1.17.0", source), encoding="utf-8"
        )
    else:
        (tmp_path / ".copier-answers.yml").unlink()

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert "#### Releases of the blueprint" not in summary
    assert github.dispatched == []
    assert not [path for _, path in github.calls if "releases" in path]


@pytest.mark.parametrize(
    "source",
    [
        "gh:someone/fork",
        "https://github.com/someone/fork.git",
        "git@github.com:someone/fork.git",
    ],
)
def test_the_daily_look_asks_the_blueprint_that_the_answers_name(
    github: FakeGitHub, tmp_path: Path, source: str
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    (tmp_path / ".copier-answers.yml").write_text(
        answers("v1.17.0", source), encoding="utf-8"
    )
    github.others["someone/fork/releases/latest"] = {"tag_name": "v2.0.0"}

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    assert blueprint_lines(summary) == [
        "`v2.0.0` is out, and this repository has `v1.17.0`: started the blueprint bot."
    ]


@pytest.mark.parametrize(
    ("tag", "have", "newer"),
    [
        ("v1.20.0", "v1.19.3", True),
        ("v1.20.0", "v1.20.0-1-gabc1234", False),
        ("v1.20.0-beta.1", "v1.19.0", True),
        ("v1.20.0", "v1.20.0-beta.1", True),
        ("v1.19.0", "v1.20.0", False),
        # A version without a number: the blueprint bot decides.
        ("v1.20.0", "abc1234", True),
        ("v1.20.0", "", True),
        ("latest", "latest", False),
    ],
)
def test_a_newer_release_is_one_of_a_higher_version(
    tag: str, have: str, newer: bool
) -> None:
    assert newer_release(tag, have) is newer


@pytest.mark.parametrize(("status", "healthy"), [(503, True), (403, False)])
def test_the_daily_look_at_the_releases_of_the_blueprint_waits_out_an_outage(
    github: FakeGitHub, tmp_path: Path, status: int, healthy: bool
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    github.fail[("GET", f"repos/{BLUEPRINT_RELEASE}")] = status
    notices: list[str] = []

    summary, looked = sweep(api_of(github), REPO, tmp_path, NOW, notices=notices)

    assert looked is healthy
    assert blueprint_lines(summary) == [
        f"Couldn't look: `GitHub answered {status}: simulated failure`"
    ]
    assert len(notices) == int(healthy)
    assert github.dispatched == []
    _, looked = sweep(api_of(github), REPO, tmp_path, NOW)
    assert looked is healthy


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting"])
def test_the_daily_look_leaves_the_blueprint_bot_alone_while_it_runs(
    github: FakeGitHub, tmp_path: Path, status: str
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    # Started by the Rollout or its schedule, before it pushed its branch.
    github.workflow_runs[9] = [
        run_of(
            1,
            name="Blueprint update",
            path=BLUEPRINT_BOT,
            event="workflow_dispatch",
            status=status,
            conclusion=None,
            workflow=9,
        )
    ]

    summary, healthy = sweep(api_of(github), REPO, tmp_path, NOW)

    assert healthy
    assert blueprint_lines(summary) == [
        "`v1.20.0` is out, and this repository has `v1.17.0`: the blueprint bot is"
        " running already."
    ]
    assert github.dispatched == []


@pytest.mark.parametrize(
    ("ran", "started"),
    [
        # A failure since the release fails again: the weekly run takes it on.
        (NOW - timedelta(hours=3), False),
        # A failure before the release says nothing about the release.
        (NOW - timedelta(days=3), True),
    ],
)
def test_the_daily_look_starts_the_blueprint_bot_once_for_a_release_it_failed_on(
    github: FakeGitHub, tmp_path: Path, ran: datetime, started: bool
) -> None:
    a_repository_of_the_blueprint(github, tmp_path, "v1.17.0")
    github.others[BLUEPRINT_RELEASE] = {
        "tag_name": "v1.20.0",
        "published_at": stamp(NOW - timedelta(days=1)),
    }
    github.workflow_runs[9] = [
        run_of(
            1,
            name="Blueprint update",
            path=BLUEPRINT_BOT,
            event="workflow_dispatch",
            created=ran,
            workflow=9,
        )
    ]

    summary, _ = sweep(api_of(github), REPO, tmp_path, NOW)

    out = "`v1.20.0` is out, and this repository has `v1.17.0`: "
    assert blueprint_lines(summary) == [
        out
        + (
            "started the blueprint bot."
            if started
            else "the blueprint bot failed on it, so it waits for its weekly run."
        )
    ]
    assert ((9, {"ref": "main"}) in github.dispatched) is started
