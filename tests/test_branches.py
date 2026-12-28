"""Tests of the branch bot against a simulated GitHub."""

from __future__ import annotations

import json
import re
import subprocess
import urllib.parse
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from blueprint import branches, cli
from blueprint.adopt import LABELS
from blueprint.auto_merge import STOP_UPDATING
from blueprint.branches import (
    CONFLICT_COMMENT,
    FIELDS,
    LIMIT,
    MARKER,
    NO_TIME,
    WORKFLOWS_MARKER,
    Job,
    Pull,
    State,
    decides_what_runs,
    job_from,
    latest_checks,
    next_branch,
    state_of,
    waiting,
)
from blueprint.github import API_VERSION_HEADER, Api, GitHubError, run_gh_as
from blueprint.update import LABEL

REPO = "Dennis-Otto/demo"
REQUIRED = ("check (python)", "lint")
EARLY = "2026-10-17T08:00:00Z"
LATER = "2026-10-17T09:00:00Z"
LATEST = "2026-10-17T10:00:00Z"
NOW = datetime(2026, 10, 17, 12, tzinfo=UTC)
# The account of the release app, a contributor, and commits of a pull request from a
# fork: its parent and the newest commit of the contributor, and one of main.
ACCOUNT = "demo-release[bot]"
# The last commit of main.
MAIN = "6a" * 20
CONTRIBUTOR = "a-contributor"
PARENT = f"{0x60:040x}"
OWN = f"{0x70:040x}"
MAIN = f"{0xAA:040x}"


def run(
    name: str,
    conclusion: str | None = "SUCCESS",
    *,
    status: str = "COMPLETED",
    started: str = EARLY,
    workflow: str = "CI",
) -> dict[str, Any]:
    """A check run as the rollup of gh pr list shows it; one of code scanning has no
    workflow."""
    return {
        "__typename": "CheckRun",
        "name": name,
        "status": status,
        "conclusion": conclusion or "",
        "startedAt": started,
        "workflowName": workflow,
    }


def status(context: str, state: str) -> dict[str, Any]:
    """A commit status as the rollup of gh pr list shows it."""
    return {
        "__typename": "StatusContext",
        "context": context,
        "state": state,
        "startedAt": EARLY,
    }


def passed() -> list[dict[str, Any]]:
    return [run(name) for name in REQUIRED]


def pull(
    number: int,
    *,
    enabled: str | None = EARLY,
    branch: str | None = None,
    mergeable: str = "MERGEABLE",
    labels: Sequence[str] = (),
    checks: list[dict[str, Any]] | None = None,
    cross: bool = False,
    editable: bool = False,
    review: str | None = None,
    author: str = CONTRIBUTOR,
    body: str = "",
    created: str = EARLY,
    enabler: str = "Dennis-Otto",
) -> dict[str, Any]:
    """An open pull request as gh pr list shows it."""
    return {
        "number": number,
        "headRefName": branch or f"feat/change-{number}",
        "headRefOid": f"{number:040x}",
        "autoMergeRequest": None
        if enabled is None
        else {
            "enabledAt": enabled,
            "enabledBy": {"login": enabler},
            "mergeMethod": "SQUASH",
        },
        "isCrossRepository": cross,
        "maintainerCanModify": editable,
        "mergeable": mergeable,
        "labels": [{"name": name} for name in labels],
        "reviewDecision": review,
        "statusCheckRollup": passed() if checks is None else checks,
        "author": {"login": author},
        "body": body,
        "createdAt": created,
    }


def sha_of(number: int) -> str:
    return f"{number:040x}"


def head_of(number: int) -> str:
    """The head of a pull request of pull()."""
    return sha_of(number)


def a_commit(
    sha: str,
    *below: str,
    author: str | None = CONTRIBUTOR,
    committer: str | None = CONTRIBUTOR,
    signed: bool = True,
) -> dict[str, Any]:
    """A commit as a comparison of GitHub lists it."""
    return {
        "sha": sha,
        "parents": [{"sha": parent} for parent in below],
        "author": {"login": author} if author else None,
        "committer": {"login": committer} if committer else None,
        "commit": {
            "verification": {
                "verified": signed,
                "reason": "valid" if signed else "unsigned",
            }
        },
    }


def merge_of_the_bot(
    sha: str,
    first: str,
    *,
    second: str = MAIN,
    author: str = ACCOUNT,
    committer: str = "web-flow",
    signed: bool = True,
) -> dict[str, Any]:
    """The merge of base that GitHub makes when the bot updates a branch."""
    return a_commit(
        sha, first, second, author=author, committer=committer, signed=signed
    )


def a_run(
    identifier: int,
    sha: str,
    *,
    conclusion: str | None = "action_required",
    status: str = "completed",
    attempt: int = 1,
    event: str = "pull_request",
    name: str = "CI",
    started: str = LATER,
) -> dict[str, Any]:
    """A workflow run as GitHub lists it, with the start of its latest attempt."""
    return {
        "id": identifier,
        "name": name,
        "head_sha": sha,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "run_attempt": attempt,
        "run_started_at": started,
        "html_url": f"https://github.com/{REPO}/actions/runs/{identifier}",
    }


def switched_off(actor: dict[str, str] | None) -> dict[str, Any]:
    """The event of an auto-merge that somebody turned off, as GitHub lists it."""
    return {
        "__typename": "AutoMergeDisabledEvent",
        "reasonCode": "manually_disabled",
        "actor": actor,
    }


def switched_on(actor: dict[str, str]) -> dict[str, Any]:
    return {"__typename": "AutoSquashEnabledEvent", "actor": actor}


def stopped(actor: dict[str, str]) -> dict[str, Any]:
    """The event of the label at which Renovate leaves a pull request alone."""
    return {
        "__typename": "LabeledEvent",
        "actor": actor,
        "label": {"name": STOP_UPDATING},
    }


class FakeGitHub:
    """The parts of GitHub that the branch bot uses, kept in memory."""

    def __init__(self, *pulls: dict[str, Any]) -> None:
        self.pulls = list(pulls)
        self.required: list[str] = list(REQUIRED)
        # The commits of main that the head of each pull request lacks.
        self.behind: dict[int, int] = {}
        self.comments: dict[int, list[str]] = {}
        # Who wrote each comment, by its pull request and place, if not the release app;
        # and the comments that were edited, by their id.
        self.commenters: dict[tuple[int, int], str] = {}
        self.edited: list[int] = []
        # What GitHub answers when asked for one pull request again.
        self.mergeable: dict[int, bool | None] = {}
        self.updated: list[tuple[int, Any]] = []
        self.merged: list[tuple[int, Any]] = []
        self.added: list[int] = []
        self.removed: list[int] = []
        # A status that answers a request instead of the simulation.
        self.fail: dict[tuple[str, str], int] = {}
        self.messages: dict[tuple[str, str], str] = {}
        self.listed: list[Sequence[str]] = []
        self.list_error = ""
        self.calls: list[tuple[str, str]] = []
        # Whether the rules want every conversation resolved, and the conversations of
        # each pull request: resolved or not.
        self.thread_rule = False
        self.threads: dict[int, list[bool]] = {}
        self.queried: list[int] = []
        self.graphql_error = ""
        # Whether the rules want every commit signed, and what a comparison of the head
        # of each pull request lists.
        self.signature_rule = False
        self.commits: dict[int, list[dict[str, Any]]] = {}
        self.files: dict[int, list[dict[str, Any]]] = {}
        self.total: dict[int, int] = {}
        # The commits on main, and the workflow runs of each commit: GitHub would filter
        # them, but the bot has to rely on nothing but what it checks itself.
        self.on_main = {MAIN}
        self.runs: dict[str, list[dict[str, Any]]] = {}
        # The artifacts of each workflow run, by its id.
        self.artifacts: dict[int, list[dict[str, Any]]] = {}
        self.approved: list[int] = []
        self.dispatched: list[Any] = []
        # The workflows of other bots that the bot started, with what it sent.
        self.started: list[tuple[str, Any]] = []
        # When the last commit of main merged, and how many runs of the release bot
        # GitHub has for it, or None in a repository without the workflow.
        self.merged_at = "2026-10-17T07:00:00Z"
        self.runs_of_main: int | None = 1
        # The heads whose message says that no check runs for them.
        self.waiting: set[str] = set()
        # The runs of the release bot, each with the time that GitHub created it.
        self.release_runs: list[dict[str, Any]] = []
        # How often GitHub still shows the old head after it took an update.
        self.looks_until_moved: dict[int, int] = {}
        # What switched the auto-merge of each pull request on and off, what GitHub says
        # instead, the last one who turned it off and the state of a pull request.
        self.switched: list[tuple[int, str]] = []
        self.switch_error = ""
        self.off_by: dict[int, dict[str, str]] = {}
        # The events of its auto-merge and labels, where more than the last one counts.
        self.events: dict[int, list[dict[str, Any]]] = {}
        # What happened to the label at which Renovate leaves a pull request alone.
        self.stops: list[tuple[str, int]] = []
        # Whether the repository has that label, and how the bot made it.
        self.has_the_label = True
        self.labels_made: list[Any] = []
        self.state = "open"
        # The token of the job may read the runs, and so may a person. The token of the
        # release app may not.
        self.by_job = False
        self.person = False

    def as_job(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.by_job = True
        try:
            return self(arguments, body)
        finally:
            self.by_job = False

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if arguments[:2] == ("pr", "merge"):
            return self.switch(arguments)
        if arguments[0] == "pr":
            self.listed.append(arguments)
            if self.list_error:
                return subprocess.CompletedProcess(arguments, 1, "", self.list_error)
            return subprocess.CompletedProcess(arguments, 0, json.dumps(self.pulls), "")
        if arguments[1] == "graphql":
            return self.graphql(arguments)
        method, path = arguments[3], arguments[4]
        self.calls.append((method, path))
        payload = json.loads(body) if body else None
        code = self.fail.get((method, path), 0)
        message = self.messages.get((method, path), "simulated failure")
        data: Any = {"message": message} if code else None
        if not code:
            code, data = self.route(method, path, payload)
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments,
            0 if code < 400 else 1,
            f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{text}",
            "",
        )

    def switch(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Auto-merge turned on or off by the release app, never by the token of the
        job, whose merge would start no workflow."""
        assert not self.by_job
        assert arguments[3:5] == ("--repo", REPO)
        self.switched.append((int(arguments[2]), " ".join(arguments[5:])))
        if self.switch_error:
            return subprocess.CompletedProcess(arguments, 1, "", self.switch_error)
        return subprocess.CompletedProcess(arguments, 0, "", "")

    def switches(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        """Who switched the auto-merge of a pull request last."""
        found = re.search(r"pullRequest\(number: (\d+)\)", arguments[3])
        assert found
        if self.graphql_error:
            return subprocess.CompletedProcess(arguments, 1, "", self.graphql_error)
        number = int(found[1])
        actor = self.off_by.get(number)
        events = self.events.get(number, [switched_off(actor)] if actor else [])
        [on] = [each for each in self.pulls if each["number"] == number]
        pull = {
            "autoMergeRequest": on["autoMergeRequest"],
            "timelineItems": {"nodes": events},
        }
        data = {"data": {"repository": {"pullRequest": pull}}}
        return subprocess.CompletedProcess(arguments, 0, json.dumps(data), "")

    def graphql(self, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
        query = arguments[3]
        if "timelineItems" in query:
            return self.switches(arguments)
        found = re.search(
            r'repository\(owner: "Dennis-Otto", name: "demo"\) \{ pullRequest\(number: (\d+)\)',
            query,
        )
        assert found, query
        assert "reviewThreads(first: 100) { nodes { isResolved } }" in query
        number = int(found[1])
        self.queried.append(number)
        if self.graphql_error:
            return subprocess.CompletedProcess(arguments, 1, "", self.graphql_error)
        nodes = [{"isResolved": done} for done in self.threads.get(number, [])]
        data = {
            "data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": nodes}}}}
        }
        return subprocess.CompletedProcess(arguments, 0, json.dumps(data), "")

    def head_after_update(self, number: int) -> str:
        """The head of a pull request when asked again: GitHub makes the merge of an
        update some looks later, or never."""
        if not any(updated == number for updated, _ in self.updated):
            return head_of(number)
        looks = self.looks_until_moved.get(number, 0)
        if looks:
            self.looks_until_moved[number] = looks - 1
            return head_of(number)
        return sha_of(0xFEED)

    def actions(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        own = f"repos/{REPO}"
        if not self.by_job and not self.person:
            return 403, {"message": "Resource not accessible by integration"}
        found = re.fullmatch(
            rf"{own}/actions/runs\?head_sha=([0-9a-f]{{40}})"
            r"(?:&status=action_required|&event=pull_request)?&per_page=100",
            path,
        )
        if method == "GET" and found:
            runs = self.runs.get(found[1], [])
            return 200, {"total_count": len(runs), "workflow_runs": runs}
        found = re.fullmatch(rf"{own}/actions/runs/(\d+)/artifacts\?per_page=100", path)
        if method == "GET" and found:
            kept = self.artifacts.get(int(found[1]), [])
            return 200, {"total_count": len(kept), "artifacts": kept}
        found = re.fullmatch(
            rf"{own}/actions/workflows/release\.yml/runs\?created=([^&]+)&per_page=100",
            path,
        )
        if method == "GET" and found:
            since = urllib.parse.unquote(found[1])
            assert since.startswith(">="), since
            since = since.removeprefix(">=")
            runs = [run for run in self.release_runs if run["created_at"] >= since]
            return 200, {"total_count": len(runs), "workflow_runs": runs}
        if (method, path) == (
            "GET",
            f"{own}/actions/workflows/release.yml/runs?head_sha={MAIN}&per_page=1",
        ):
            if self.runs_of_main is None:
                return 404, {"message": "Not Found"}
            return 200, {"total_count": self.runs_of_main}
        found = re.fullmatch(rf"{own}/actions/runs/(\d+)/approve", path)
        if method == "POST" and found:
            assert self.by_job
            self.approved.append(int(found[1]))
            return 201, {}
        if (method, path) == (
            "POST",
            f"{own}/actions/workflows/update-branches.yml/dispatches",
        ):
            assert self.by_job
            self.dispatched.append(body)
            return 204, None
        found = re.fullmatch(rf"{own}/actions/workflows/([\w.-]+)/dispatches", path)
        if method == "POST" and found:
            assert self.by_job
            self.started.append((found[1], body))
            return 204, None
        raise AssertionError(f"unexpected request {method} {path}")

    def route(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        own = f"repos/{REPO}"
        if path.startswith(f"{own}/actions/"):
            return self.actions(method, path, body)
        if (method, path) == ("GET", own):
            return 200, {"default_branch": "main"}
        if (method, path) == ("GET", f"{own}/commits/main"):
            committer = {"date": self.merged_at}
            return 200, {"sha": MAIN, "commit": {"committer": committer}}
        found = re.fullmatch(rf"{own}/git/commits/([0-9a-f]{{40}})", path)
        if method == "GET" and found:
            waits = found[1] in self.waiting
            message = "chore: write the changelog of 1.1.0"
            return 200, {
                "message": f"{message}\n\nLater. [skip ci]" if waits else message
            }
        if (method, path) == ("GET", f"{own}/rules/branches/main?per_page=100"):
            signatures = (
                [{"type": "required_signatures"}] if self.signature_rule else []
            )
            return 200, [
                *signatures,
                {
                    "type": "pull_request",
                    "parameters": {
                        "required_review_thread_resolution": self.thread_rule
                    },
                },
                {
                    "type": "required_status_checks",
                    "parameters": {
                        "required_status_checks": [
                            {"context": name, "integration_id": 15368}
                            for name in self.required
                        ]
                    },
                },
            ]
        found = re.fullmatch(rf"{own}/compare/main\.\.\.([0-9a-f]{{40}})", path)
        if method == "GET" and found:
            if found[1] in self.on_main:
                return 200, {"behind_by": 3, "ahead_by": 0}
            number = int(found[1], 16)
            if number not in self.behind:
                return 404, None
            commits = self.commits.get(number, [])
            return 200, {
                "behind_by": self.behind[number],
                "ahead_by": 1,
                "total_commits": self.total.get(number, len(commits)),
                "commits": commits,
                "files": self.files.get(number, []),
            }
        found = re.fullmatch(rf"{own}/pulls/(\d+)/update-branch", path)
        if method == "PUT" and found:
            self.updated.append((int(found[1]), body))
            return 202, {"message": "Updating pull request branch."}
        found = re.fullmatch(rf"{own}/pulls/(\d+)", path)
        if method == "GET" and found:
            number = int(found[1])
            return 200, {
                "mergeable": self.mergeable.get(number),
                "state": self.state,
                "head": {"sha": self.head_after_update(number)},
                "title": f"fix(deps): update {number}",
                "body": f"The update {number}.",
            }
        found = re.fullmatch(rf"{own}/pulls/(\d+)/merge", path)
        if method == "PUT" and found:
            self.merged.append((int(found[1]), body))
            return 200, {"merged": True}
        if (method, path) == ("GET", f"{own}/labels/{STOP_UPDATING}"):
            return (200, {"name": STOP_UPDATING}) if self.has_the_label else (404, None)
        if (method, path) == ("POST", f"{own}/labels"):
            self.labels_made.append(body)
            return 201, body
        found = re.fullmatch(rf"{own}/issues/(\d+)/labels", path)
        if method == "POST" and found and body == {"labels": [STOP_UPDATING]}:
            self.stops.append(("on", int(found[1])))
            return 200, [{"name": STOP_UPDATING}]
        if method == "POST" and found:
            assert body == {"labels": [LABEL]}
            self.added.append(int(found[1]))
            return 200, [{"name": LABEL}]
        found = re.fullmatch(rf"{own}/issues/(\d+)/labels/{LABEL}", path)
        if method == "DELETE" and found:
            self.removed.append(int(found[1]))
            return 200, []
        found = re.fullmatch(rf"{own}/issues/(\d+)/labels/{STOP_UPDATING}", path)
        if method == "DELETE" and found:
            self.stops.append(("off", int(found[1])))
            return 200, []
        found = re.fullmatch(rf"{own}/issues/(\d+)/comments(\?.*)?", path)
        if found and method == "GET":
            assert found[2] == "?per_page=100&page=1"
            number = int(found[1])
            bodies = self.comments.get(number, [])
            return 200, [
                {
                    "id": number * 1000 + place,
                    "body": text,
                    "user": {"login": self.commenters.get((number, place), ACCOUNT)},
                }
                for place, text in enumerate(bodies)
            ]
        if found and method == "POST":
            self.comments.setdefault(int(found[1]), []).append(body["body"])
            return 201, {"id": 1}
        found = re.fullmatch(rf"{own}/issues/comments/(\d+)", path)
        if found and method == "PATCH":
            number, place = divmod(int(found[1]), 1000)
            self.comments[number][place] = body["body"]
            self.edited.append(int(found[1]))
            return 200, {"id": int(found[1])}
        raise AssertionError(f"unexpected request {method} {path}")


def bot(github: FakeGitHub) -> tuple[str, list[str]]:
    outcome = next_branch(Api(github), REPO, now=NOW)
    return outcome.summary, [*outcome.warnings, *outcome.notices]


def with_job(github: FakeGitHub) -> tuple[str, list[str]]:
    """A run of the bot in the workflow, with the token of its job."""
    outcome = next_branch(Api(github), REPO, Job(Api(github.as_job), ACCOUNT), now=NOW)
    return outcome.summary, [*outcome.warnings, *outcome.notices]


def forked() -> FakeGitHub:
    """A pull request from a fork that the bot may approve, and one behind it in the
    line: the head is a merge of the bot, on top of a commit of the contributor that a
    person approved, and it changes nothing that decides what a workflow runs."""
    github = FakeGitHub(
        pull(7, cross=True, editable=True, checks=[]),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 0, 8: 1}
    github.commits[7] = [a_commit(OWN, PARENT), merge_of_the_bot(head_of(7), OWN)]
    github.files[7] = [{"filename": "src/app.py"}]
    github.runs[OWN] = [a_run(1, OWN, conclusion="success", attempt=2)]
    github.runs[head_of(7)] = [a_run(2, head_of(7)), a_run(3, head_of(7))]
    return github


def notes(summary: str) -> dict[int, str]:
    """What the summary says about each pull request."""
    return {
        int(found[1]): found[2]
        for found in re.finditer(r"^- #(\d+) `[^`]*`: (.*)$", summary, re.M)
    }


# --------------------------------------------------------------------------- the line


def test_only_the_pull_request_whose_auto_merge_came_first_is_brought_up_to_date() -> (
    None
):
    # The order is that of auto-merge, not of the numbers.
    github = FakeGitHub(
        pull(3, enabled=LATER),
        pull(5, enabled=EARLY),
        pull(4, enabled=LATEST),
    )
    github.behind = {3: 2, 4: 1, 5: 3}

    summary, warnings = bot(github)

    assert github.updated == [(5, {"expected_head_sha": f"{5:040x}"})]
    assert warnings == []
    said = notes(summary)
    assert list(said) == [5, 3, 4]
    assert (
        said[5]
        == "was 3 commits behind `main`: brought up to date, its checks run now."
    )
    assert said[3] == said[4] == "waits in line."
    assert summary.startswith("### Branch bot\n\n`main` takes a pull request only when")
    # Only the pull requests that wait for auto-merge are listed, into main.
    assert list(github.listed[0]) == [
        "pr",
        "list",
        "--repo",
        REPO,
        "--state",
        "open",
        "--base",
        "main",
        "--limit",
        str(LIMIT),
        "--json",
        FIELDS,
    ]


def test_one_commit_behind_is_said_in_the_singular() -> None:
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}

    summary, _ = bot(github)

    assert notes(summary)[1].startswith("was 1 commit behind `main`:")


def test_while_the_checks_of_the_first_run_up_to_date_nothing_else_is_updated() -> None:
    # 7 was brought up to date before, and its checks run: it merges next, and its
    # merge starts the next run of the bot.
    github = FakeGitHub(
        pull(6, enabled=EARLY, checks=passed()),
        pull(
            7,
            enabled=LATER,
            checks=[run("lint"), run("check (python)", None, status="IN_PROGRESS")],
        ),
        pull(8, enabled=LATEST),
    )
    github.behind = {6: 1, 7: 0, 8: 4}

    summary, warnings = bot(github)

    assert github.updated == []
    assert warnings == []
    said = notes(summary)
    assert said[7] == "up to date with `main`, and its checks run: it merges next."
    # Even one that came first waits: its turn comes after the merge.
    assert said[6] == said[8] == "waits in line."


def test_a_head_without_any_check_yet_is_in_flight() -> None:
    # Right after the bot updated it, GitHub hasn't started its checks yet.
    github = FakeGitHub(pull(1, checks=[]), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}

    summary, _ = bot(github)

    assert github.updated == []
    assert notes(summary)[1].endswith("it merges next.")


@pytest.mark.parametrize("status", ["in_progress", "queued"])
def test_a_gate_that_hasnt_reported_yet_keeps_a_pull_request_in_flight(
    status: str,
) -> None:
    # GitHub lists the check of a job only once the jobs that it needs ended: the gate
    # behind the matrix of the Variants was missing for 39 minutes after every other
    # required check of repo-blueprint#1441, and the bot took such a pull request for
    # done and brought the next one up to date, whose checks its merge threw away.
    github = FakeGitHub(pull(1, checks=[run("lint")]), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}
    github.runs[head_of(1)] = [
        a_run(10, head_of(1), conclusion="success", name="Lint"),
        a_run(11, head_of(1), conclusion=None, status=status),
    ]

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.updated == []
    said = notes(summary)
    assert said[1] == "up to date with `main`, and its checks run: it merges next."
    assert said[2] == "waits in line."


@pytest.mark.parametrize(
    ("missing", "said"),
    [
        (["variants"], "the required check `variants` never reported"),
        (["variants", "gate"], "the required checks `gate`, `variants` never reported"),
    ],
)
def test_a_required_check_that_never_reported_is_named_and_the_next_one_moves_up(
    missing: list[str], said: str
) -> None:
    # Such as one whose job got another name: no run of its head is left to bring it.
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.required += missing
    github.behind = {1: 0, 2: 1}
    github.runs[head_of(1)] = [a_run(10, head_of(1), conclusion="success")]

    summary, warnings = with_job(github)

    assert warnings == []
    assert [number for number, _ in github.updated] == [2]
    note = notes(summary)[1]
    assert note.startswith("up to date with `main`, and its workflows ended, but ")
    assert said in note
    assert note.endswith("and the next one takes its place.")


def test_a_pull_request_whose_required_checks_all_passed_asks_nothing_about_runs() -> (
    None
):
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}

    with_job(github)

    assert [number for number, _ in github.updated] == [2]
    assert not any("/actions/" in path and MAIN not in path for _, path in github.calls)


def test_a_pull_request_whose_checks_run_while_it_is_behind_is_brought_up_to_date() -> (
    None
):
    # Its checks test a merge with an older main, whose result the rules don't take.
    github = FakeGitHub(
        pull(1, checks=[run("lint", None, status="QUEUED"), run("check (python)")])
    )
    github.behind = {1: 2}

    bot(github)

    assert [number for number, _ in github.updated] == [1]
    # GitHub is asked once how far behind it is.
    compares = [call for call in github.calls if "/compare/" in call[1]]
    assert len(compares) == 1


def test_a_pull_request_whose_required_check_failed_leaves_its_place() -> None:
    github = FakeGitHub(
        pull(1, checks=[run("lint", "FAILURE"), run("check (python)")]),
        pull(
            2,
            enabled=LATER,
            checks=[
                run("lint", "TIMED_OUT"),
                run("check (python)", None, status="IN_PROGRESS"),
            ],
        ),
        pull(3, enabled=LATEST),
    )
    github.behind = {1: 1, 2: 0, 3: 1}

    summary, warnings = bot(github)

    # 2 is up to date and still runs a check, but one failed: it can't merge.
    assert [number for number, _ in github.updated] == [3]
    assert warnings == []
    said = notes(summary)
    assert said[1] == (
        "the required check `lint` failed: it waits for a fix, and the next one takes "
        "its place."
    )
    assert said[2].startswith("the required check `lint` failed")


def test_two_required_checks_that_failed_are_named_together() -> None:
    github = FakeGitHub(
        pull(1, checks=[run("lint", "FAILURE"), run("check (python)", "TIMED_OUT")])
    )
    github.behind = {1: 1}

    summary, _ = bot(github)

    assert notes(summary)[1].startswith(
        "the required checks `check (python)`, `lint` failed: it waits for a fix"
    )


def test_a_check_that_isnt_required_doesnt_hold_up_the_line() -> None:
    checks = [*passed(), run("links", "FAILURE"), run("fuzz", None, status="QUEUED")]
    github = FakeGitHub(pull(1, checks=checks), pull(2, enabled=LATER))
    github.behind = {1: 3, 2: 1}

    bot(github)

    assert [number for number, _ in github.updated] == [1]


def test_without_required_checks_every_check_counts() -> None:
    github = FakeGitHub(
        pull(1, checks=[run("links", "FAILURE")]), pull(2, enabled=LATER)
    )
    github.required = []
    github.behind = {1: 1, 2: 1}

    summary, _ = bot(github)

    assert [number for number, _ in github.updated] == [2]
    assert "`links` failed" in notes(summary)[1]


def test_a_pull_request_that_is_up_to_date_and_done_waits_for_something_else() -> None:
    # Its checks passed and it is up to date, yet it hasn't merged: a conversation to
    # resolve, a cancelled check or the seconds before auto-merge merges it.
    github = FakeGitHub(
        pull(1, checks=[run("lint", "CANCELLED"), run("check (python)")]),
        pull(2, enabled=LATER),
    )
    github.behind = {1: 0, 2: 1}

    summary, _ = bot(github)

    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        "up to date with `main`, and its checks ended: auto-merge merges it once "
        "nothing else holds it up, such as a conversation to resolve or a check that "
        "was cancelled."
    )


def test_only_pull_requests_that_wait_for_auto_merge_count() -> None:
    github = FakeGitHub(
        pull(1, enabled=None),
        pull(2, cross=True, enabled=None),
        pull(3, branch="release-please--branches--main", enabled=None),
        pull(4, enabled=LATEST),
    )
    github.behind = {1: 1, 2: 1, 3: 1, 4: 1}

    summary, _ = bot(github)

    assert [number for number, _ in github.updated] == [4]
    assert list(notes(summary)) == [4]


def test_without_a_pull_request_that_waits_the_bot_says_so() -> None:
    github = FakeGitHub(pull(1, enabled=None))

    summary, warnings = bot(github)

    assert summary == "### Branch bot\n\nNo pull request waits for auto-merge.\n"
    assert warnings == []
    # The rules and the line, nothing else.
    assert github.calls == [
        ("GET", f"repos/{REPO}"),
        ("GET", f"repos/{REPO}/rules/branches/main?per_page=100"),
    ]


def test_branch_names_are_only_code_in_the_summary() -> None:
    github = FakeGitHub(pull(1, branch="feat/`x`|<b>@all"))
    github.behind = {1: 1}

    summary, _ = bot(github)

    assert "- #1 `feat/'x'\\|<b>@all`: was 1 commit behind" in summary


# --------------------------------------------------------------------------- conflicts


def test_a_conflict_gets_the_label_and_one_comment_and_the_next_one_moves_up() -> None:
    github = FakeGitHub(pull(1, mergeable="CONFLICTING"), pull(2, enabled=LATER))
    github.behind = {1: 5, 2: 1}

    summary, warnings = bot(github)

    assert github.added == [1]
    assert github.comments[1] == [f"{MARKER}\n{CONFLICT_COMMENT.format(base='main')}"]
    assert "Merge `main` into the branch" in github.comments[1][0]
    assert [number for number, _ in github.updated] == [2]
    assert warnings == []
    assert notes(summary)[1] == (
        "conflicts with `main`: it has the label merge-conflict and waits for a person "
        "to merge `main` into it."
    )


def test_a_later_conflict_brings_back_only_the_label() -> None:
    github = FakeGitHub(pull(1, mergeable="CONFLICTING"))
    github.comments[1] = ["Thanks!", f"{MARKER}\nThis pull request conflicts."]

    bot(github)

    assert github.added == [1]
    assert len(github.comments[1]) == 2


def test_a_labelled_conflict_is_left_as_it_is() -> None:
    github = FakeGitHub(pull(1, mergeable="CONFLICTING", labels=[LABEL]))

    summary, _ = bot(github)

    assert github.added == []
    assert github.comments == {}
    assert "it has the label merge-conflict" in notes(summary)[1]


def test_renovate_builds_a_branch_that_conflicts_anew() -> None:
    github = FakeGitHub(
        pull(1, branch="renovate/ruff-0.x", mergeable="CONFLICTING"),
        pull(2, enabled=LATER),
    )
    github.behind = {2: 1}

    summary, _ = bot(github)

    assert github.added == []
    assert github.comments == {}
    assert (
        notes(summary)[1] == "conflicts with `main`; Renovate builds its branch anew."
    )
    assert [number for number, _ in github.updated] == [2]


@pytest.mark.parametrize(("branch", "workflow"), sorted(branches.REBUILT_BY.items()))
def test_a_conflict_starts_the_bot_that_builds_its_branch_anew(
    branch: str, workflow: str
) -> None:
    # The screenshot bot's #316 of paperless-unified-search waited a week for the
    # schedule of its bot: the branch bot starts the bot's workflow instead.
    github = FakeGitHub(
        pull(1, branch=branch, mergeable="CONFLICTING"), pull(2, enabled=LATER)
    )
    github.behind = {1: 3, 2: 1}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == [(workflow, {"ref": "main"})]
    assert github.dispatched == []
    # The label says that the bot started it, and no comment asks a person to act.
    assert github.added == [1]
    assert github.comments == {}
    assert notes(summary)[1] == (
        f"conflicts with `main`: the bot started `{workflow}`, which builds its branch"
        " anew from `main`; it has the label merge-conflict until then."
    )
    assert [number for number, _ in github.updated] == [2]


def test_a_conflict_starts_the_bot_once() -> None:
    # The label goes once the new branch no longer conflicts, and a new conflict
    # starts the bot again.
    github = FakeGitHub(
        pull(1, branch="bot/screenshots", mergeable="CONFLICTING", labels=[LABEL])
    )

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == []
    assert github.added == []
    assert notes(summary)[1] == (
        "conflicts with `main`: `screenshot-bot.yml` builds its branch anew from "
        "`main`."
    )


def test_a_person_starts_the_bot_that_builds_its_branch_anew() -> None:
    # Without the token of a job, the bot starts nothing and leaves the label to the
    # run that does.
    github = FakeGitHub(pull(1, branch="bot/pictures", mergeable="CONFLICTING"))

    summary, _ = bot(github)

    assert github.started == []
    assert github.added == []
    assert github.comments == {}
    assert notes(summary)[1] == (
        "conflicts with `main`: start `docs-pictures.yml` on `main`, which builds its "
        "branch anew."
    )


def test_a_refused_start_of_a_bot_leaves_the_conflict_for_the_next_run() -> None:
    github = FakeGitHub(pull(1, branch="bot/screenshots", mergeable="CONFLICTING"))
    github.fail[
        ("POST", f"repos/{REPO}/actions/workflows/screenshot-bot.yml/dispatches")
    ] = 403

    summary, warnings = with_job(github)

    # Without the label, the next run of the bot starts it again.
    assert github.added == []
    assert len(warnings) == 1
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #1: ")
    assert "GitHub refused a request" in notes(summary)[1]


def test_a_fork_whose_branch_has_the_name_of_a_bot_waits_for_a_person() -> None:
    github = FakeGitHub(
        pull(
            1,
            branch="bot/screenshots",
            mergeable="CONFLICTING",
            cross=True,
            editable=True,
        )
    )

    summary, _ = with_job(github)

    assert github.started == []
    assert github.added == [1]
    assert "waits for a person" in notes(summary)[1]


# --------------------------------------------------------------- the release pull request

RELEASE = "release-please--branches--main"


def a_release_run(created: str, status: str = "in_progress") -> dict[str, Any]:
    """A run of the release bot as GitHub lists it."""
    return {"id": 99, "created_at": created, "status": status, "event": "push"}


def test_turning_auto_merge_on_for_a_release_behind_main_starts_the_release_bot() -> (
    None
):
    # A docs or chore merge left the release pull request behind main, and its notes as
    # they were: turning auto-merge on is when it has to be rebuilt (decision 0175).
    github = FakeGitHub(
        pull(3, branch=RELEASE, enabled=LATEST, author="app/demo-release"),
        pull(4, enabled=EARLY),
    )
    github.behind = {3: 2, 4: 1}
    # The run of the push before auto-merge may have passed its marker already.
    github.release_runs = [a_release_run(EARLY)]

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == [("release.yml", {"ref": "main"})]
    # The bot never updates the branch of the release pull request, and brings no other
    # one up to date meanwhile, which would merge first and have it built once more.
    assert github.updated == []
    assert github.added == []
    assert notes(summary)[4] == "waits in line."
    assert notes(summary)[3] == (
        "2 commits behind `main`: the bot started `release.yml`, which builds it anew "
        "on `main`, and its checks run then."
    )


@pytest.mark.parametrize(
    "runs",
    [
        pytest.param([a_release_run(LATEST)], id="the run of a later merge runs"),
        pytest.param([a_release_run(LATER, "queued")], id="a later run is queued"),
    ],
)
def test_a_run_of_the_release_bot_since_auto_merge_rebuilds_it_alone(
    runs: list[dict[str, Any]],
) -> None:
    # Once auto-merge is on, every run of the release bot rebuilds its pull request, as
    # the one of a merge into main that started the branch bot too.
    github = FakeGitHub(pull(3, branch=RELEASE, enabled=LATER))
    github.behind = {3: 1}
    github.release_runs = runs

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == []
    assert github.updated == []
    assert notes(summary)[3] == (
        "1 commit behind `main`: the run of `release.yml` that started since auto-merge "
        "was turned on builds it anew on `main`."
    )


def test_a_run_of_the_release_bot_that_ended_leaves_the_start_to_the_bot() -> None:
    # A run that ended and left it behind main failed, or a merge came after it.
    github = FakeGitHub(pull(3, branch=RELEASE, enabled=LATER))
    github.behind = {3: 1}
    github.release_runs = [a_release_run(LATEST, "completed")]

    with_job(github)

    assert github.started == [("release.yml", {"ref": "main"})]


def test_a_dependency_release_that_the_release_bot_set_to_merge_is_up_to_date() -> None:
    # Decision 0087: the daily run, or the push of a fix of a vulnerability, rebuilds the
    # release of dependency updates before it turns auto-merge on as the release app,
    # which starts the branch bot: that release merges once its checks pass, without a
    # second run of the release bot.
    github = FakeGitHub(
        pull(3, branch=RELEASE, enabled=LATER, author="app/demo-release")
    )
    github.behind = {3: 0}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == []
    assert github.updated == []
    assert notes(summary)[3] == (
        "up to date with `main`, and the release bot keeps it so: auto-merge merges it "
        "once its checks pass."
    )
    # Nothing about the runs of the release bot needs asking.
    assert not any("/actions/" in path and MAIN not in path for _, path in github.calls)


@pytest.mark.parametrize("behind", [0, 2])
def test_turning_auto_merge_on_starts_the_checks_that_waited_for_it(
    behind: int,
) -> None:
    # The release bot leaves the checks of its pull request out until it is about to
    # merge (decision 1472): up to date, it has nothing to build anew, and without a new
    # commit no check would ever start.
    github = FakeGitHub(
        pull(3, branch=RELEASE, enabled=LATEST, checks=[]), pull(4, enabled=EARLY)
    )
    github.behind = {3: behind, 4: 1}
    github.waiting = {head_of(3)}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == [("release.yml", {"ref": "main"})]
    # Its checks run in a moment, so it is the next one to merge.
    assert github.updated == []
    said = notes(summary)[3]
    if behind:
        assert said.endswith("builds it anew on `main`, and its checks run then.")
    else:
        assert said == (
            "its checks waited for auto-merge: the bot started `release.yml`, which "
            "starts them."
        )


def test_a_run_since_auto_merge_starts_the_checks_that_waited_alone() -> None:
    github = FakeGitHub(pull(3, branch=RELEASE, enabled=LATER, checks=[]))
    github.behind = {3: 0}
    github.waiting = {head_of(3)}
    github.release_runs = [a_release_run(LATEST)]

    summary, _ = with_job(github)

    assert github.started == []
    assert notes(summary)[3] == (
        "its checks waited for auto-merge: the run of `release.yml` that started since "
        "auto-merge was turned on starts them."
    )


def test_a_person_starts_the_checks_of_a_release_that_wait() -> None:
    github = FakeGitHub(pull(3, branch=RELEASE, checks=[]))
    github.behind = {3: 0}
    github.waiting = {head_of(3)}

    summary, _ = bot(github)

    assert notes(summary)[3] == (
        "its checks waited for auto-merge: start `release.yml` on `main`, which starts "
        "them."
    )


def test_a_release_whose_checks_run_on_the_current_main_is_the_one_in_flight() -> None:
    # The bot brought the next one up to date three times while the checks of the release
    # homedarts-for-autodarts#943 ran: whichever merged first threw the checks of the
    # other away, and the release was built three times.
    running = [run("lint"), run("check (python)", None, status="IN_PROGRESS")]
    github = FakeGitHub(
        pull(3, branch=RELEASE, enabled=LATEST, checks=running),
        pull(4, enabled=EARLY),
    )
    github.behind = {3: 0, 4: 1}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.updated == []
    assert github.started == []
    said = notes(summary)
    assert said[3].startswith("up to date with `main`, and the release bot keeps it so")
    assert said[4] == "waits in line."


@pytest.mark.parametrize(
    ("checks", "enabled"),
    [
        pytest.param([run("lint", "FAILURE"), run("check (python)")], LATEST, id="red"),
        # Three hours after its auto-merge was turned on, as when GitHub's queue is long.
        pytest.param(
            [run("lint"), run("check (python)", None, status="IN_PROGRESS")],
            LATER,
            id="late",
        ),
    ],
)
def test_a_release_that_is_red_or_late_holds_up_nothing(
    checks: list[dict[str, Any]], enabled: str
) -> None:
    github = FakeGitHub(
        pull(3, branch=RELEASE, enabled=enabled, checks=checks), pull(4, enabled=EARLY)
    )
    github.behind = {3: 0, 4: 1}

    with_job(github)

    assert [number for number, _ in github.updated] == [4]


def test_a_release_that_passed_goes_first_until_github_merged_it() -> None:
    # GitHub merges it a moment after its last check: a run of the bot in between turned
    # the auto-merge of a green update on again, which merged first.
    update = an_update(1, enabled=None, labels=[STOP_UPDATING], checks=passed())
    github = FakeGitHub(update, pull(4), a_release(checks=passed()))
    github.behind = {1: 0, 3: 0, 4: 1}
    github.events = {1: [stopped(THE_APP), switched_off(THE_APP)]}

    summary, warnings = with_job(github)

    assert warnings == []
    assert (github.stops, github.switched, github.updated) == ([], [], [])
    assert notes(summary)[1] == f"{WAITS}."
    assert notes(summary)[4] == "waits in line."


@pytest.mark.parametrize(
    "checks",
    [
        pytest.param([run("lint", "CANCELLED"), run("check (python)")], id="cancelled"),
        # Every run of its head ended, and one check that the rules want never came.
        pytest.param([run("lint")], id="never reported"),
    ],
)
def test_a_release_whose_checks_ended_without_passing_holds_up_nothing(
    checks: list[dict[str, Any]],
) -> None:
    # Nothing starts the bot for a cancelled check, so everything waited for three hours
    # and the next run of the schedule.
    github = FakeGitHub(pull(4), a_release(checks=checks))
    github.behind = {3: 0, 4: 1}

    with_job(github)

    assert [number for number, _ in github.updated] == [4]


@pytest.mark.parametrize("behind", [0, 2], ids=["it passed", "it is built anew"])
def test_a_release_that_waits_for_a_review_holds_up_nothing(behind: int) -> None:
    # The bot merges what the bots made past the review, but never the release, which
    # waits for a person then (decision 0157).
    github = of_the_bots(3, branch=RELEASE, enabled=LATEST, checks=passed())
    github.pulls.append(pull(4))
    github.behind = {3: behind, 4: 1}

    outcome = next_branch(
        Api(github), REPO, Job(Api(github.as_job), ACCOUNT, True), now=NOW
    )

    assert outcome.warnings == []
    assert [number for number, _ in github.updated] == [4]


def test_a_release_with_a_conversation_to_resolve_holds_up_nothing() -> None:
    github = FakeGitHub(pull(4), a_release())
    github.behind = {3: 0, 4: 1}
    github.thread_rule = True
    github.threads = {3: [False]}

    with_job(github)

    assert [number for number, _ in github.updated] == [4]


DENNIS = {"__typename": "User", "login": "Dennis-Otto"}
THE_APP = {"__typename": "Bot", "login": "demo-release"}
WAITS = (
    "waits for the release #3, whose merge it would delay by a round of every check, "
    "until the first run of the bot that finds it merged, closed or held up, or its "
    "auto-merge on for 3 hours"
)
HELD = (
    "`Dennis-Otto` turned its auto-merge off, so it stays out of the line until a person "
    "turns it on again, and the label `stop-updating` keeps Renovate from merging it."
)


def an_update(number: int, **options: Any) -> dict[str, Any]:
    """An update of Renovate, which turned its auto-merge on, and whose checks run."""
    settings: dict[str, Any] = {
        "branch": f"renovate/update-{number}",
        "author": "app/demo-release",
        "enabler": "app/demo-release",
        "body": ENABLED,
        "checks": [run(REQUIRED[0], None, status="IN_PROGRESS")],
        **options,
    }
    return pull(number, **settings)


def a_release(**options: Any) -> dict[str, Any]:
    """The release pull request, whose auto-merge is on for two hours."""
    settings: dict[str, Any] = {
        "branch": RELEASE,
        "enabled": LATEST,
        "author": "app/demo-release",
        "checks": [run(REQUIRED[0], None, status="IN_PROGRESS")],
        **options,
    }
    return pull(3, **settings)


def test_an_update_waits_while_the_release_is_built_anew() -> None:
    # The run that started the release bot for homedarts-for-autodarts#1180 brought an
    # update up to date as well, which merged first: the release was built once more, and
    # every check of it ran again.
    github = FakeGitHub(an_update(1), a_release())
    github.behind = {1: 1, 3: 2}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.started == [("release.yml", {"ref": "main"})]
    assert github.updated == []
    # Behind main, it can't merge, so its auto-merge stays on.
    assert github.switched == []
    assert github.stops == []
    assert notes(summary)[1] == f"{WAITS}."


@pytest.mark.parametrize("behind", [0, 2], ids=["its checks run", "built anew"])
def test_an_update_that_could_overtake_the_release_gives_way(behind: int) -> None:
    # Renovate builds a branch for a new version on the current main, whatever runs.
    github = FakeGitHub(an_update(1), a_release())
    github.behind = {1: 0, 3: behind}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.stops == [("on", 1)]
    assert github.switched == [(1, "--disable-auto")]
    assert notes(summary)[1] == (
        f"{WAITS}: the bot turned its auto-merge off until its turn comes."
    )


def test_an_update_that_gave_way_keeps_waiting_without_another_call() -> None:
    update = an_update(1, enabled=None, labels=[STOP_UPDATING])
    github = FakeGitHub(update, a_release())
    github.behind = {1: 0, 3: 0}
    github.events = {1: [stopped(THE_APP), switched_off(THE_APP)]}

    summary, _ = with_job(github)

    assert (github.stops, github.switched, github.merged) == ([], [], [])
    assert notes(summary)[1] == f"{WAITS}."


@pytest.mark.parametrize(
    "release",
    [
        None,
        a_release(checks=[run(REQUIRED[0], "FAILURE")]),
        # Three hours after its auto-merge, whatever became of it.
        a_release(enabled=LATER),
    ],
    ids=["merged or closed", "red", "stuck"],
)
def test_an_update_goes_on_after_the_release(release: dict[str, Any] | None) -> None:
    update = an_update(1, enabled=None, labels=[STOP_UPDATING])
    github = FakeGitHub(update, *([release] if release else []))
    # The stuck one is behind main, as after a rebuild that failed.
    failed = bool(release and release["statusCheckRollup"][0]["conclusion"])
    github.behind = {1: 1, 3: 0 if failed else 2}
    github.events = {1: [stopped(THE_APP), switched_off(THE_APP)]}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.stops == [("off", 1)]
    assert github.switched == [(1, "--auto --squash")]
    assert [number for number, _ in github.updated] == [1]
    assert notes(summary)[1] == (
        f"{ON_AGAIN} was 1 commit behind `main`: brought up to date, its checks run now."
    )


def test_the_fix_of_a_vulnerability_doesnt_wait_for_a_release_that_is_built() -> None:
    fix = an_update(1) | {"title": "fix(deps): update x to v2 [security]"}
    github = FakeGitHub(fix, a_release())
    github.behind = {1: 1, 3: 2}

    with_job(github)

    assert [number for number, _ in github.updated] == [1]
    assert (github.stops, github.switched) == ([], [])


PAGER = {"__typename": "Bot", "login": "a-pager"}


@pytest.mark.parametrize("person", [DENNIS, PAGER], ids=["a person", "the app of one"])
def test_an_update_that_a_person_turned_on_after_the_release_goes_before_it(
    person: dict[str, str],
) -> None:
    by = person["login"]
    enabler = by if person is DENNIS else f"app/{by}"
    update = an_update(1, enabler=enabler, enabled="2026-10-17T10:30:00Z")
    github = FakeGitHub(update, a_release())
    github.behind = {1: 0, 3: 0}
    github.events = {1: [switched_on(person)]}

    summary, _ = with_job(github)

    assert (github.stops, github.switched) == ([], [])
    assert notes(summary)[1] == FLIES


def test_an_update_that_a_person_turned_on_before_the_release_gives_way() -> None:
    # Or whoever ends a hold would let the update overtake each later release.
    github = FakeGitHub(an_update(1, enabler="Dennis-Otto", enabled=LATER), a_release())
    github.behind = {1: 0, 3: 0}
    github.events = {1: [switched_off(DENNIS), switched_on(DENNIS)]}

    with_job(github)

    assert github.stops == [("on", 1)]
    assert github.switched == [(1, "--disable-auto")]


@pytest.mark.parametrize("missing", [True, False])
def test_the_bot_makes_the_label_that_the_repository_lacks_once(missing: bool) -> None:
    github = FakeGitHub(an_update(1), an_update(2), a_release())
    github.behind = {1: 0, 2: 0, 3: 0}
    github.has_the_label = not missing

    _, warnings = with_job(github)

    assert warnings == []
    assert github.stops == [("on", 1), ("on", 2)]
    [label] = [each for each in LABELS if each["name"] == STOP_UPDATING]
    # GitHub knows no group.
    wanted = {key: value for key, value in label.items() if key != "group"}
    assert github.labels_made == [wanted] * missing
    asked = ("GET", f"repos/{REPO}/labels/{STOP_UPDATING}")
    assert github.calls.count(asked) == 1


DISABLED = "**Automerge**: Disabled by config. Please merge this manually once ready."


def test_an_update_whose_rule_no_longer_merges_it_isnt_left_behind() -> None:
    # The bot took its auto-merge, and gives it back whatever Renovate says since: an app
    # may have turned it on in the place of a person.
    update = an_update(1, enabled=None, labels=[STOP_UPDATING], body=DISABLED)
    github = FakeGitHub(update)
    github.behind = {1: 1}
    github.events = {1: [switched_on(PAGER), stopped(THE_APP), switched_off(THE_APP)]}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.switched == [(1, "--auto --squash")]
    assert github.stops == [("off", 1)]
    assert [number for number, _ in github.updated] == [1]
    assert notes(summary)[1].startswith(ON_AGAIN)


def test_an_update_that_had_only_the_label_goes_back_to_a_person() -> None:
    # Renovate merged it itself when it gave way, and its rule no longer says so.
    update = an_update(1, enabled=None, labels=[STOP_UPDATING], body=DISABLED)
    github = FakeGitHub(update)
    github.behind = {1: 1}
    github.events = {1: [stopped(THE_APP)]}

    summary, _ = with_job(github)

    assert (github.stops, github.switched, github.updated) == ([("off", 1)], [], [])
    assert (
        notes(summary)[1] == "no longer gives way, and waits for a person to merge it."
    )


def test_a_refused_auto_merge_leaves_the_label_for_the_next_run() -> None:
    # Without both, nothing would tell the next run that the bot had turned it off.
    github = FakeGitHub(an_update(1, enabled=None, labels=[STOP_UPDATING]))
    github.behind = {1: 1}
    github.events = {1: [stopped(THE_APP), switched_off(THE_APP)]}
    github.switch_error = "GraphQL: Something is wrong"

    _, warnings = with_job(github)

    assert "couldn't handle #1" in warnings[0]
    assert github.stops == []


def test_an_update_that_is_next_goes_back_to_renovate_first() -> None:
    # The release was closed, so main hasn't moved: with the label on, the end of its
    # checks would start no run of the bot, which merges it.
    update = an_update(1, enabled=None, labels=[STOP_UPDATING])
    github = FakeGitHub(update)
    github.behind = {1: 0}
    github.events = {1: [stopped(THE_APP)]}

    summary, _ = with_job(github)

    assert github.stops == [("off", 1)]
    assert notes(summary)[1] == FLIES


def test_a_refused_label_of_the_next_update_is_a_warning() -> None:
    github = FakeGitHub(an_update(1, enabled=None, labels=[STOP_UPDATING]))
    github.behind = {1: 0}
    github.events = {1: [stopped(THE_APP)]}
    github.fail[("DELETE", f"repos/{REPO}/issues/1/labels/{STOP_UPDATING}")] = 403

    summary, warnings = with_job(github)

    assert "couldn't handle #1" in warnings[0]
    assert FLIES not in notes(summary)[1]


def test_an_update_with_the_label_of_a_person_gives_way_and_gets_its_auto_merge_back() -> (
    None
):
    github = FakeGitHub(an_update(1, labels=[STOP_UPDATING]), a_release())
    github.behind = {1: 0, 3: 0}
    github.events = {1: [switched_on(THE_APP), stopped(DENNIS)]}
    with_job(github)
    assert github.switched == [(1, "--disable-auto")]

    github.pulls = [an_update(1, enabled=None, labels=[STOP_UPDATING])]
    github.events[1].append(switched_off(THE_APP))
    with_job(github)

    assert github.switched == [(1, "--disable-auto"), (1, "--auto --squash")]
    # The label stays the person's.
    assert github.stops == []


def test_an_update_with_the_label_of_a_person_merges_by_nobody() -> None:
    # Renovate would leave it alone, so the bot doesn't merge it in its place.
    github = merged_by_itself(1, labels=[STOP_UPDATING])
    github.events = {1: [stopped(DENNIS)]}

    summary, _ = with_job(github)

    assert (github.merged, github.stops, github.switched) == ([], [], [])
    assert notes(summary)[1] == (
        "has the label `stop-updating` from a person, at which Renovate leaves it alone, "
        "so it stays out of the line until they take it off."
    )


def test_outside_of_a_job_an_update_with_the_label_stays_as_it_is() -> None:
    # Whoever runs the bot on a computer let an update go that a person held.
    github = FakeGitHub(an_update(1, labels=[STOP_UPDATING]), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    github.events = {1: [switched_off(DENNIS), stopped(THE_APP), switched_on(THE_APP)]}

    summary, _ = bot(github)

    assert (github.stops, github.switched) == ([], [])
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        "has the label `stop-updating`, and only a run of the bot's workflow knows whom "
        "it waits for: it stays as it is."
    )


def test_what_renovate_merges_itself_waits_for_the_release_by_the_label_alone() -> None:
    # GitHub's auto-merge is off by its rule, and stays so in its turn.
    github = merged_by_itself(1)
    github.pulls.append(a_release())
    github.behind[3] = 0

    summary, _ = with_job(github)

    assert github.merged == []
    assert github.stops == [("on", 1)]
    assert notes(summary)[1] == (
        f"{WAITS}: the label `stop-updating` keeps Renovate from merging it until its "
        "turn comes."
    )

    github.pulls = [of_renovate(1, labels=[STOP_UPDATING])]
    github.events = {1: [stopped(THE_APP)]}
    with_job(github)

    assert github.stops == [("on", 1), ("off", 1)]
    assert [number for number, _ in github.merged] == [1]
    assert github.switched == []


def test_outside_of_a_job_no_update_gives_way() -> None:
    github = FakeGitHub(an_update(1), a_release())
    github.behind = {1: 0, 3: 0}

    summary, _ = bot(github)

    assert (github.stops, github.switched) == ([], [])
    assert notes(summary)[1] == f"{WAITS}."


def test_a_release_whose_conversations_github_refuses_holds_up_nothing() -> None:
    github = FakeGitHub(a_release())
    github.behind = {3: 0}
    github.thread_rule = True
    github.graphql_error = "GraphQL: Something is wrong"

    _, warnings = with_job(github)

    assert "couldn't handle #3" in warnings[0]


def test_an_auto_merge_that_a_person_turned_off_stays_off_whatever_renovate_does() -> (
    None
):
    # Renovate turned it on again with the next version of homedarts-for-autodarts#1166.
    github = FakeGitHub(an_update(1), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}
    github.events = {1: [switched_off(DENNIS), switched_on(THE_APP)]}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.stops == [("on", 1)]
    assert github.switched == [(1, "--disable-auto")]
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == HELD


def test_an_update_that_a_person_holds_merges_by_nobody() -> None:
    # Renovate merged homedarts-for-autodarts#1162 itself two hours after a person had
    # turned its auto-merge off, and the bot would have, as every check had passed.
    github = merged_by_itself(1)
    github.events = {1: [switched_on(THE_APP), switched_off(DENNIS)]}

    summary, _ = with_job(github)

    assert github.merged == []
    assert github.stops == [("on", 1)]
    assert github.switched == []
    assert notes(summary)[1] == HELD
    # The next run finds the label of the bot, and has nothing to do.
    github.pulls = [of_renovate(1, labels=[STOP_UPDATING])]
    github.events[1].append(stopped(THE_APP))
    summary, _ = with_job(github)
    assert github.stops == [("on", 1)]
    assert notes(summary)[1] == HELD


@pytest.mark.parametrize(
    ("actor", "stops"),
    [(THE_APP, [("off", 1)]), (DENNIS, [])],
    ids=["the bot", "a person"],
)
def test_an_update_goes_on_once_a_person_turns_its_auto_merge_on(
    actor: dict[str, str], stops: list[tuple[str, int]]
) -> None:
    # The bot takes only its own label off.
    github = FakeGitHub(
        an_update(1, enabler="Dennis-Otto", labels=[STOP_UPDATING], checks=passed())
    )
    github.behind = {1: 1}
    github.events = {1: [switched_off(DENNIS), stopped(actor), switched_on(DENNIS)]}

    with_job(github)

    assert github.stops == stops
    assert github.switched == []
    assert [number for number, _ in github.updated] == [1]


def test_an_update_that_gave_way_and_conflicts_goes_back_to_renovate() -> None:
    # Which builds its branch anew only without the label, and turns auto-merge on then.
    github = FakeGitHub(
        an_update(1, enabled=None, labels=[STOP_UPDATING], mergeable="CONFLICTING"),
        a_release(),
    )
    github.behind = {1: 1, 3: 0}
    github.events = {1: [stopped(THE_APP), switched_off(THE_APP)]}

    summary, _ = with_job(github)

    assert github.stops == [("off", 1)]
    assert github.switched == []
    assert notes(summary)[1] == (
        "conflicts with `main`; Renovate builds its branch anew."
    )


@pytest.mark.parametrize("state", ["closed", "open"])
def test_an_update_that_merged_before_the_bot_held_it_is_no_warning(state: str) -> None:
    github = FakeGitHub(an_update(1))
    github.events = {1: [switched_off(DENNIS), switched_on(THE_APP)]}
    github.switch_error = "GraphQL: Can't disable auto-merge"
    github.state = state

    summary, warnings = with_job(github)

    assert bool(warnings) is (state == "open")
    if state == "closed":
        assert notes(summary)[1] == "merged or closed since the list."


MERGED = "2026-12-23T11:52:33Z"


def after_a_merge(minutes: int, runs: int | None) -> tuple[FakeGitHub, str]:
    """The branch bot some minutes after the merge of a release for whose commit GitHub
    has so many runs of Release, or no such workflow."""
    github = FakeGitHub()
    github.merged_at, github.runs_of_main = MERGED, runs
    now = datetime.fromisoformat(MERGED) + timedelta(minutes=minutes)
    job = Job(Api(github.as_job), ACCOUNT)
    outcome = next_branch(Api(github), REPO, job, now=now)
    assert [*outcome.warnings, *outcome.notices] == []
    return github, outcome.summary


def test_a_merge_for_which_github_started_nothing_gets_its_release() -> None:
    # #1477, the release 1.36.0: no workflow ran for its merge, so nothing published it.
    github, summary = after_a_merge(14, 0)
    assert github.started == [("release.yml", {"ref": "main"})]
    assert "GitHub started no run of `release.yml` for the last commit" in summary
    # Its own start is a run of that commit, so no later run of the bot starts another.
    github, summary = after_a_merge(30, 1)
    assert github.started == []
    assert "started no run" not in summary


@pytest.mark.parametrize(("minutes", "runs"), [(9, 0), (30, None)])
def test_a_fresh_merge_and_a_repository_without_a_release_bot_start_nothing(
    minutes: int, runs: int | None
) -> None:
    github, _ = after_a_merge(minutes, runs)
    assert github.started == []


def test_a_look_for_a_missed_release_that_github_refuses_is_a_notice() -> None:
    github = FakeGitHub()
    github.fail[("GET", f"repos/{REPO}/commits/main")] = 403
    _, said = with_job(github)
    assert len(said) == 1
    assert said[0].startswith("No look for a release that was missed")


def test_a_release_that_conflicts_is_rebuilt_and_gets_no_label() -> None:
    github = FakeGitHub(pull(3, branch=RELEASE, mergeable="CONFLICTING"))
    github.behind = {3: 4}

    summary, _ = with_job(github)

    assert github.started == [("release.yml", {"ref": "main"})]
    assert github.added == []
    assert github.comments == {}
    assert "the bot started `release.yml`" in notes(summary)[3]


def test_a_person_starts_the_release_bot_for_a_release_behind_main() -> None:
    github = FakeGitHub(pull(3, branch=RELEASE))
    github.behind = {3: 1}

    summary, warnings = bot(github)

    assert warnings == []
    assert github.started == []
    assert github.updated == []
    assert notes(summary)[3] == (
        "1 commit behind `main`: start `release.yml` on `main`, which builds it anew on "
        "`main`."
    )


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_a_refused_request_about_the_release_is_a_warning(method: str) -> None:
    github = FakeGitHub(pull(3, branch=RELEASE, enabled=LATER), pull(4, enabled=LATEST))
    github.behind = {3: 1, 4: 1}
    path = (
        f"repos/{REPO}/actions/workflows/release.yml/runs"
        f"?created=%3E%3D{urllib.parse.quote(LATER)}&per_page=100"
        if method == "GET"
        else f"repos/{REPO}/actions/workflows/release.yml/dispatches"
    )
    github.fail[(method, path)] = 403

    summary, warnings = with_job(github)

    assert len(warnings) == 1
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #3: ")
    assert "GitHub refused a request" in notes(summary)[3]
    assert github.started == []
    # The next one of the line moves on all the same.
    assert [number for number, _ in github.updated] == [4]


def test_the_label_goes_once_github_finds_no_conflict() -> None:
    github = FakeGitHub(
        pull(1, labels=[LABEL]),
        # GitHub hasn't computed it yet: the label stays until it knows.
        pull(2, enabled=LATER, mergeable="UNKNOWN", labels=[LABEL]),
    )
    github.behind = {1: 0, 2: 1}

    bot(github)

    assert github.removed == [1]
    assert [number for number, _ in github.updated] == [2]


def test_a_conflict_that_the_list_didnt_know_yet_is_a_conflict() -> None:
    # Right after a merge into main, GitHub's list doesn't know yet whether a pull
    # request conflicts; the update then fails, and GitHub knows.
    github = FakeGitHub(pull(1, mergeable="UNKNOWN"), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 422
    github.mergeable[1] = False

    summary, warnings = bot(github)

    assert warnings == []
    assert github.added == [1]
    assert "it has the label merge-conflict" in notes(summary)[1]
    assert [number for number, _ in github.updated] == [2]


@pytest.mark.parametrize(
    ("review", "reason"),
    [
        ("CHANGES_REQUESTED", "changes were requested in a review"),
        ("REVIEW_REQUIRED", "it waits for an approving review"),
    ],
)
def test_a_pull_request_that_waits_for_a_review_is_not_brought_up_to_date(
    review: str, reason: str
) -> None:
    # Its checks would pass and it still wouldn't merge, after every merge again.
    github = FakeGitHub(pull(1, review=review), pull(2, enabled=LATER))
    github.behind = {1: 2, 2: 1}

    summary, warnings = bot(github)

    assert warnings == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        f"{reason}, so it can't merge yet: the bot leaves it as it is, and the next "
        "one takes its place."
    )
    assert github.queried == []


def test_an_approved_pull_request_is_brought_up_to_date() -> None:
    github = FakeGitHub(pull(1, review="APPROVED"))
    github.behind = {1: 1}

    bot(github)

    assert [number for number, _ in github.updated] == [1]


# --------------------------------------------------------------------------- reviews


def with_reviews(github: FakeGitHub) -> tuple[str, list[str]]:
    """A run of the bot in the workflow where the settings made Reviews of main."""
    outcome = next_branch(Api(github), REPO, Job(Api(github.as_job), ACCOUNT, True))
    return outcome.summary, [*outcome.warnings, *outcome.notices]


def of_the_bots(number: int, **options: Any) -> FakeGitHub:
    """A pull request of the release app that waits only for the review that the rules
    want: up to date, its required checks passed, and every commit of the bots."""
    github = FakeGitHub(
        pull(number, author="app/demo-release", review="REVIEW_REQUIRED", **options)
    )
    github.behind = {number: 0}
    github.commits[number] = [
        a_commit(OWN, MAIN, author=ACCOUNT, committer="web-flow"),
        merge_of_the_bot(head_of(number), OWN),
    ]
    return github


def test_a_pull_request_of_the_bots_merges_past_the_review_that_the_rules_want() -> (
    None
):
    github = of_the_bots(1)

    summary, warnings = with_reviews(github)

    assert warnings == []
    assert github.merged == [
        (
            1,
            {
                "merge_method": "squash",
                "sha": head_of(1),
                "commit_title": "fix(deps): update 1 (#1)",
                "commit_message": "The update 1.",
            },
        )
    ]
    assert notes(summary)[1] == (
        "up to date with `main`, and its required checks passed: the bots made it, "
        "so the bot merged it past the review that the rules want."
    )


def test_a_pull_request_of_dependabot_merges_past_the_review_as_well() -> None:
    github = of_the_bots(1)
    github.pulls[0]["author"] = {"login": "app/dependabot"}
    github.commits[1][0] = a_commit(
        OWN, MAIN, author="dependabot[bot]", committer="web-flow"
    )

    with_reviews(github)

    assert [number for number, _ in github.merged] == [1]


def test_a_pull_request_of_renovate_of_mend_merges_past_the_review_as_well() -> None:
    github = of_the_bots(1)
    github.pulls[0]["author"] = {"login": "app/renovate"}
    github.commits[1][0] = a_commit(
        OWN, MAIN, author="renovate[bot]", committer="renovate[bot]"
    )

    with_reviews(github)

    assert [number for number, _ in github.merged] == [1]


def test_a_review_that_the_settings_dont_make_binds_the_bots_too() -> None:
    # Such as a ruleset of the organization: the release app can't pass it, so the
    # bot neither merges nor brings up to date what waits for that review.
    github = of_the_bots(1)
    github.behind = {1: 2}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.updated == []
    assert github.merged == []
    assert notes(summary)[1].startswith("it waits for an approving review")


def test_a_pull_request_of_the_bots_merges_while_another_one_is_in_flight() -> None:
    github = of_the_bots(2, enabled=LATER)
    github.pulls.insert(0, pull(1, checks=[run("lint", None, status="IN_PROGRESS")]))
    github.behind[1] = 0

    summary, _ = with_reviews(github)

    assert [number for number, _ in github.merged] == [2]
    assert notes(summary)[1].endswith("its checks run: it merges next.")


def test_a_pull_request_of_the_bots_without_a_body_merges_with_an_empty_message() -> (
    None
):
    github = of_the_bots(1)
    original = github.route

    def route(method: str, path: str, body: Any) -> tuple[int, Any]:
        if (method, path) == ("GET", f"repos/{REPO}/pulls/1"):
            return 200, {"title": None, "body": None}
        return original(method, path, body)

    github.route = route  # type: ignore[method-assign]

    with_reviews(github)

    assert github.merged[0][1]["commit_title"] == " (#1)"
    assert github.merged[0][1]["commit_message"] == ""


@pytest.mark.parametrize(
    "change",
    [
        # Outside of a job, which names the release app: a person runs the bot.
        "no job",
        # A person opened it, or committed to it, or a commit isn't signed.
        "a person's pull request",
        "a person's commit",
        "an unsigned commit",
        # A person signed a commit under the name of the bot as its author.
        "a person's commit as the bot",
        # GitHub lists no commit of it.
        "no commits",
        # A check that was cancelled hasn't passed.
        "a cancelled check",
        # A required check that never reported hasn't passed either.
        "a missing check",
    ],
)
def test_any_doubt_leaves_a_pull_request_to_the_review(change: str) -> None:
    github = of_the_bots(1)
    if change == "a person's pull request":
        github.pulls[0]["author"] = {"login": CONTRIBUTOR}
    elif change == "a person's commit":
        github.commits[1][0] = a_commit(OWN, MAIN)
    elif change == "a person's commit as the bot":
        github.commits[1][0] = a_commit(OWN, MAIN, author=ACCOUNT)
    elif change == "an unsigned commit":
        github.commits[1][0] = a_commit(OWN, MAIN, author=ACCOUNT, signed=False)
    elif change == "no commits":
        github.commits[1] = []
    elif change == "a cancelled check":
        github.pulls[0]["statusCheckRollup"] = [
            run("lint", "CANCELLED"),
            run("check (python)"),
        ]
    elif change == "a missing check":
        github.pulls[0]["statusCheckRollup"] = [run("lint")]

    summary, warnings = bot(github) if change == "no job" else with_reviews(github)

    assert warnings == []
    assert github.merged == []
    assert github.updated == []
    assert "merged" not in notes(summary)[1]


@pytest.mark.parametrize("status", [405, 409, 422])
def test_a_merge_past_the_review_that_github_refuses_waits_for_a_person(
    status: int,
) -> None:
    # Such as where the release app may not merge past the ruleset of the reviews.
    github = of_the_bots(1)
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1
    merge = ("PUT", f"repos/{REPO}/pulls/1/merge")
    github.fail[merge] = status
    github.messages[merge] = "At least 1 approving review is required."

    summary, warnings = with_reviews(github)

    assert warnings == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        "it waits for an approving review, and GitHub didn't merge it as the release "
        "app: `At least 1 approving review is required.`, so it can't merge yet: the "
        "bot leaves it as it is, and the next one takes its place."
    )


@pytest.mark.parametrize(("status", "kind"), [(403, "::warning::"), (502, "::notice")])
def test_another_refusal_of_a_merge_past_the_review_is_reported(
    status: int, kind: str
) -> None:
    github = of_the_bots(1)
    github.fail[("PUT", f"repos/{REPO}/pulls/1/merge")] = status

    _, warnings = with_reviews(github)

    assert len(warnings) == 1
    assert warnings[0].startswith(kind)


def test_a_comparison_refused_for_the_review_is_reported() -> None:
    github = of_the_bots(1)
    github.fail[("GET", f"repos/{REPO}/compare/main...{head_of(1)}")] = 403

    _, warnings = with_reviews(github)

    assert github.merged == []
    assert len(warnings) == 1


def test_a_pull_request_of_the_bots_that_waits_for_a_review_is_brought_up_to_date() -> (
    None
):
    # The bot merges it once its checks pass, so it takes its place in the line.
    github = of_the_bots(1)
    github.behind = {1: 2}

    summary, warnings = with_reviews(github)

    assert warnings == []
    assert [number for number, _ in github.updated] == [1]
    assert github.merged == []
    assert notes(summary)[1].startswith("was 2 commits behind `main`")


def test_a_pull_request_of_the_bots_that_waits_for_a_review_is_in_flight() -> None:
    github = of_the_bots(1, checks=[run("lint", None, status="IN_PROGRESS")])
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1

    summary, _ = with_reviews(github)

    assert github.updated == []
    assert github.merged == []
    assert notes(summary)[1] == (
        "up to date with `main`, and its checks run: it merges next."
    )


def test_changes_requested_hold_a_pull_request_of_the_bots_back() -> None:
    github = of_the_bots(1)
    github.pulls[0]["reviewDecision"] = "CHANGES_REQUESTED"
    github.behind = {1: 1}

    summary, _ = with_job(github)

    assert github.updated == []
    assert github.merged == []
    assert notes(summary)[1].startswith("changes were requested in a review")


# ------------------------------------------------------- what Renovate merges itself

# The end of the description of a pull request of Renovate: the notes of the releases,
# then the part about its configuration.
CONFIGURATION = (
    "\n\n---\n\n### Configuration\n\n📅 **Schedule**: (in timezone Europe/Berlin)\n\n"
    "🚦 **Automerge**: {automerge}\n\n♻ **Rebasing**: Whenever PR is behind base "
    "branch, or you tick the rebase/retry checkbox.\n\n---\n\n - [ ] <!-- rebase-check "
    "-->If you want to rebase/retry this PR, check this box\n"
)
ENABLED = "This PR contains the following updates:" + CONFIGURATION.format(
    automerge="Enabled."
)
DISABLED = "This PR contains the following updates:" + CONFIGURATION.format(
    automerge="Disabled by config. Please merge this manually once you are satisfied."
)


def of_renovate(number: int, **options: Any) -> dict[str, Any]:
    """A pull request of Renovate that it merges itself, as a rule with
    platformAutomerge: false leaves it: GitHub's auto-merge is off, and every check of
    its head passed, one that no rule requires too."""
    settings: dict[str, Any] = {
        "enabled": None,
        "branch": f"renovate/update-{number}",
        "author": "app/demo-release",
        "body": ENABLED,
        "checks": [*passed(), run("demo")],
        **options,
    }
    return pull(number, **settings)


def merged_by_itself(number: int, **options: Any) -> FakeGitHub:
    """One pull request that Renovate merges itself, up to date with main, every
    commit of it the bots', and every run of its head ended."""
    github = FakeGitHub(of_renovate(number, **options))
    github.behind = {number: 0}
    github.commits[number] = [
        a_commit(OWN, MAIN, author=ACCOUNT, committer="web-flow"),
        merge_of_the_bot(head_of(number), OWN),
    ]
    github.runs[head_of(number)] = [
        a_run(10, head_of(number), conclusion="success"),
        a_run(11, head_of(number), conclusion="success", name="Demo"),
        a_run(12, head_of(number), conclusion="skipped", event="pull_request_target"),
    ]
    return github


def test_the_bot_merges_what_renovate_merges_itself_once_every_check_passed() -> None:
    # Such as the image of the demo, whose check no rule requires: GitHub's auto-merge
    # would merge it on the required checks alone, so Renovate merges it itself, but
    # only once a run of it finds it up to date as well.
    github = merged_by_itself(1)

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.merged == [
        (
            1,
            {
                "merge_method": "squash",
                "sha": head_of(1),
                "commit_title": "fix(deps): update 1 (#1)",
                "commit_message": "The update 1.",
            },
        )
    ]
    assert notes(summary)[1] == (
        "up to date with `main`, and every check of its head passed, also those that "
        "no rule requires: Renovate merges it itself, rather than GitHub's auto-merge, "
        "so the bot merged it."
    )
    # It looked at every run of its head and at what each one kept.
    assert ("GET", f"repos/{REPO}/actions/runs/11/artifacts?per_page=100") in [
        *github.calls
    ]


def test_a_check_that_no_rule_requires_holds_up_what_renovate_merges_itself() -> None:
    github = merged_by_itself(1, checks=[*passed(), run("demo", "FAILURE")])
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.merged == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        "the check `demo` failed: it waits for a fix, and the next one takes its place."
    )


def test_a_check_of_the_same_name_hides_no_failure_of_what_renovate_merges_itself() -> (
    None
):
    # Every pull request has two checks zizmor: the job of Workflow security, and the
    # check of code scanning, which comes last.
    checks = [
        *passed(),
        run("zizmor", "FAILURE", workflow="Workflow security"),
        run("zizmor", "SUCCESS", workflow="", started=LATER),
    ]
    github = merged_by_itself(1, checks=checks)

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.merged == []
    assert notes(summary)[1].startswith("the check `zizmor` failed: ")


def test_what_renovate_merges_itself_takes_its_place_from_when_it_was_opened() -> None:
    # It has no auto-merge: the time when it was opened decides its place.
    github = FakeGitHub(
        pull(1, enabled=LATER),
        of_renovate(2, created=EARLY),
        of_renovate(3, created=LATEST),
    )
    github.behind = {1: 1, 2: 2, 3: 1}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.updated == [(2, {"expected_head_sha": head_of(2)})]
    assert github.merged == []
    said = notes(summary)
    assert list(said) == [2, 1, 3]
    assert said[2] == (
        "was 2 commits behind `main`: brought up to date, its checks run now."
    )
    assert said[1] == said[3] == "waits in line."
    assert "or in which one that Renovate merges itself was opened:" in summary


def test_a_check_that_no_rule_requires_keeps_what_renovate_merges_itself_in_flight() -> (
    None
):
    github = merged_by_itself(
        1, checks=[*passed(), run("demo", None, status="IN_PROGRESS")]
    )
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1

    summary, _ = with_job(github)

    assert github.merged == []
    assert github.updated == []
    assert notes(summary)[1] == (
        "up to date with `main`, and its checks run: it merges next."
    )
    assert notes(summary)[2] == "waits in line."


def test_a_workflow_of_its_head_that_still_runs_keeps_it_in_flight() -> None:
    # Every check that reported passed, but a workflow of its head hasn't ended: a job
    # that waits for another one hasn't reported its check yet.
    github = merged_by_itself(1)
    github.runs[head_of(1)][1] = a_run(
        11, head_of(1), conclusion=None, status="in_progress", name="Demo"
    )
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1

    summary, _ = with_job(github)

    assert github.merged == []
    assert github.updated == []
    assert notes(summary)[1].endswith("its checks run: it merges next.")


def test_what_renovate_merges_itself_waits_in_line_behind_the_one_in_flight() -> None:
    github = FakeGitHub(
        pull(1, checks=[run("lint", None, status="IN_PROGRESS")]),
        of_renovate(2, created=LATER, checks=[run("lint", None, status="QUEUED")]),
        of_renovate(3, created=LATEST),
    )
    github.behind = {1: 0, 2: 0, 3: 0}
    github.runs[head_of(3)] = [
        a_run(13, head_of(3), conclusion=None, status="queued", name="Demo")
    ]

    summary, _ = with_job(github)

    assert github.merged == []
    assert github.updated == []
    said = notes(summary)
    assert said[2] == said[3] == "waits in line."


def test_what_renovate_merges_itself_merges_while_another_one_is_in_flight() -> None:
    github = merged_by_itself(2, created=LATER)
    github.pulls.insert(0, pull(1, checks=[run("lint", None, status="IN_PROGRESS")]))
    github.behind[1] = 0

    summary, _ = with_job(github)

    assert [number for number, _ in github.merged] == [2]
    assert notes(summary)[1].endswith("its checks run: it merges next.")


@pytest.mark.parametrize(
    ("created", "expired", "merges"),
    [
        # In the latest attempt of the run: the fixture bot commits them.
        (LATEST, False, False),
        # In an attempt before, which failed: no bot commits them.
        (EARLY, False, True),
        # Gone: no bot can take them.
        (LATEST, True, True),
    ],
)
def test_fixes_that_a_run_of_its_head_kept_hold_its_merge(
    created: str, expired: bool, merges: bool
) -> None:
    # The contract tests of Paperless-ngx passed with new answers, and the fixture bot
    # of the project commits them onto the branch, so that the unit tests read them:
    # what merges is the commit of the bot, once its checks passed.
    github = merged_by_itself(1)
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1
    github.artifacts[11] = [
        {"name": "coverage", "expired": False, "created_at": LATEST},
        {"name": "fixes-paperless-ngx-3", "expired": expired, "created_at": created},
    ]

    summary, warnings = with_job(github)

    assert warnings == []
    assert bool(github.merged) == merges
    if not merges:
        assert [number for number, _ in github.updated] == [2]
        assert notes(summary)[1] == (
            "up to date with `main`, and every check of its head passed, but a run of "
            "it kept `fixes-paperless-ngx-3`, fixes that a bot commits onto its branch: "
            "the bot merges it once the checks of that commit passed, and the next one "
            "takes its place."
        )


@pytest.mark.parametrize(
    "change",
    [
        # A check that was cancelled hasn't passed, and a required check that never
        # reported hasn't either.
        "a cancelled check",
        "a missing check",
        # A person committed to it, or a commit isn't signed: Renovate merges no branch
        # that someone else changed.
        "a person's commit",
        "an unsigned commit",
        # GitHub lists only 250 commits, and those after them may be of anyone.
        "more commits than GitHub lists",
        "a person's pull request",
    ],
)
def test_any_doubt_leaves_what_renovate_merges_itself_unmerged(change: str) -> None:
    github = merged_by_itself(1)
    github.pulls.append(pull(2, enabled=LATER))
    github.behind[2] = 1
    if change == "a cancelled check":
        github.pulls[0]["statusCheckRollup"] = [*passed(), run("demo", "CANCELLED")]
    elif change == "a missing check":
        github.pulls[0]["statusCheckRollup"] = [run("lint"), run("demo")]
    elif change == "a person's commit":
        github.commits[1][0] = a_commit(OWN, MAIN)
    elif change == "an unsigned commit":
        github.commits[1][0] = a_commit(OWN, MAIN, author=ACCOUNT, signed=False)
    elif change == "more commits than GitHub lists":
        github.total[1] = len(github.commits[1]) + 1
    else:
        github.pulls[0]["author"] = {"login": CONTRIBUTOR}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.merged == []
    # It leaves its place to the next one.
    assert [number for number, _ in github.updated] == [2]
    said = notes(summary)[1]
    assert said.startswith("up to date with `main`, and ")
    assert said.endswith("and the next one takes its place.")
    if change.startswith("a cancelled") or change.startswith("a missing"):
        assert "but not every one passed" in said
    else:
        assert "not every commit of it is a signed commit of the bots" in said


def test_outside_of_a_job_the_bot_merges_nothing_that_renovate_merges_itself() -> None:
    github = merged_by_itself(1)
    github.person = True

    summary, warnings = bot(github)

    assert warnings == []
    assert github.merged == []
    assert notes(summary)[1] == (
        "up to date with `main`, and every check of its head passed: Renovate merges "
        "it itself, or the next run of the workflow of the bot."
    )


def test_a_review_holds_up_what_renovate_merges_itself_unless_the_bots_pass_it() -> (
    None
):
    github = merged_by_itself(1, review="REVIEW_REQUIRED")

    summary, _ = with_job(github)

    assert github.merged == []
    assert notes(summary)[1].startswith("it waits for an approving review")

    # Where the settings made Reviews of main, the release app passes it, but only once
    # every check of its head passed and nothing of it still runs.
    github = merged_by_itself(1, review="REVIEW_REQUIRED")
    github.runs[head_of(1)][0] = a_run(10, head_of(1), conclusion=None, status="queued")

    with_reviews(github)

    assert github.merged == []
    github.runs[head_of(1)][0] = a_run(10, head_of(1), conclusion="success")

    with_reviews(github)

    assert [number for number, _ in github.merged] == [1]


@pytest.mark.parametrize("status", [405, 409, 422])
def test_a_merge_of_what_renovate_merges_itself_that_github_refuses_waits(
    status: int,
) -> None:
    # Such as a rule of main that is no check, or a head that moved since the list.
    github = merged_by_itself(1)
    merge = ("PUT", f"repos/{REPO}/pulls/1/merge")
    github.fail[merge] = status
    github.messages[merge] = "Repository rule violations found"

    summary, warnings = with_job(github)

    assert warnings == []
    assert notes(summary)[1] == (
        "GitHub didn't merge it: `Repository rule violations found`, so it can't merge "
        "yet: the bot leaves it as it is, and the next one takes its place."
    )


@pytest.mark.parametrize(
    "path",
    [
        f"repos/{REPO}/actions/runs?head_sha={head_of(1)}&per_page=100",
        f"repos/{REPO}/actions/runs/11/artifacts?per_page=100",
        f"repos/{REPO}/pulls/1/merge",
    ],
)
def test_a_refused_request_about_what_renovate_merges_itself_is_a_warning(
    path: str,
) -> None:
    github = merged_by_itself(1)
    method = "PUT" if path.endswith("/merge") else "GET"
    github.fail[(method, path)] = 403

    _, warnings = with_job(github)

    assert github.merged == []
    assert len(warnings) == 1
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #1:")


@pytest.mark.parametrize(
    ("change", "merges"),
    [
        ("nothing", True),
        # Its auto-merge is on: GitHub merges it on the required checks.
        ("auto-merge", False),
        # A fork whose branch is named as Renovate's.
        ("fork", False),
        ("another branch", False),
        # The rule of Renovate leaves it to the maintainer.
        ("disabled", False),
        # The notes of a release say so, but the configuration doesn't.
        ("notes", False),
        ("no description", False),
    ],
)
def test_what_renovate_merges_itself(change: str, merges: bool) -> None:
    data = of_renovate(1)
    if change == "auto-merge":
        data["autoMergeRequest"] = {"enabledAt": EARLY}
    elif change == "fork":
        data["isCrossRepository"] = True
    elif change == "another branch":
        data["headRefName"] = "feat/renovate"
    elif change == "disabled":
        data["body"] = DISABLED
    elif change == "notes":
        data["body"] = "🚦 **Automerge**: Enabled.\n" + DISABLED
    elif change == "no description":
        data["body"] = None

    assert branches.renovate_merges(data) is merges
    assert Pull.of(data, NOW).every_check is merges


# ------------------------------------------------------------------ pull requests with pictures

WAY = (
    "brings only new pictures, so it gives way to #{ahead}, whose merge it would delay by"
    " a round of every check, for a day at most"
)
OFF = ": the bot turned its auto-merge off until its turn comes."
ON_AGAIN = "no longer gives way, so the bot turned its auto-merge on again:"
FLIES = "up to date with `main`, and its checks run: it merges next."


def with_pictures(number: int, **options: Any) -> dict[str, Any]:
    """The pull request of the screenshot bot, whose auto-merge that bot turned on."""
    settings: dict[str, Any] = {
        "branch": "bot/screenshots",
        "author": "app/demo-release",
        "enabler": "app/demo-release",
        "checks": [run(REQUIRED[0], None, status="IN_PROGRESS")],
        **options,
    }
    return pull(number, **settings)


def running(number: int, **options: Any) -> dict[str, Any]:
    """Another pull request whose checks run."""
    checks = [run(REQUIRED[0], None, status="IN_PROGRESS")]
    return pull(number, **{"checks": checks, "enabled": LATER, **options})


@pytest.mark.parametrize(
    ("change", "first"),
    [
        ({}, True),
        # Only the word of Renovate counts, not a title that anyone may write.
        ({"title": "fix(deps): update x"}, False),
        ({"title": "fix [security] of x"}, False),
        ({"author": CONTRIBUTOR}, False),
        ({"branch": "feat/x"}, False),
        ({"cross": True}, False),
    ],
)
def test_the_fix_of_a_vulnerability_goes_to_the_front_of_the_line(
    change: dict[str, Any], first: bool
) -> None:
    # The line goes by the time of auto-merge, so such a fix waited behind every chore
    # of the hours before.
    fix = pull(
        2,
        **{
            "enabled": LATER,
            "branch": "renovate/npm-x-vulnerability",
            "author": "app/demo-release",
            **{key: value for key, value in change.items() if key != "title"},
        },
    ) | {"title": change.get("title", "fix(deps): update x to v2 [security]")}
    github = FakeGitHub(with_pictures(3), pull(1), fix)

    line = branches.waiting(Api(github), REPO, "main", NOW)

    assert [each.number for each in line] == ([2, 1, 3] if first else [1, 2, 3])


@pytest.mark.parametrize("branch", sorted(branches.PICTURES))
def test_pictures_give_way_to_a_pull_request_whose_checks_run(branch: str) -> None:
    # Both are up to date, and the pictures, first in the line, would merge first: the
    # other one had to run every check again.
    github = FakeGitHub(with_pictures(1, branch=branch), running(2))
    github.behind = {1: 0, 2: 0}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.switched == [(1, "--disable-auto")]
    assert github.updated == []
    assert notes(summary) == {2: FLIES, 1: WAY.format(ahead=2) + OFF}


def test_pictures_give_way_to_a_release_whose_checks_run() -> None:
    release = running(3, branch=RELEASE, author="app/demo-release")
    github = FakeGitHub(with_pictures(1), release)
    github.behind = {1: 0, 3: 0}

    summary, _ = with_job(github)

    assert github.switched == [(1, "--disable-auto")]
    assert notes(summary)[1] == WAY.format(ahead=3) + OFF


@pytest.mark.parametrize("starts", [True, False])
def test_pictures_give_way_to_a_release_that_is_built_anew(starts: bool) -> None:
    # It is behind main and no other one is in flight, but its checks run in a moment.
    release = pull(3, branch=RELEASE, enabled=LATER, author="app/demo-release")
    github = FakeGitHub(with_pictures(1), release)
    github.behind = {1: 0, 3: 2}
    if not starts:
        github.release_runs = [a_release_run(LATEST)]

    summary, _ = with_job(github)

    assert bool(github.started) is starts
    assert github.switched == [(1, "--disable-auto")]
    assert notes(summary)[1] == WAY.format(ahead=3) + OFF


def test_pictures_that_are_behind_wait_at_the_end_with_their_auto_merge() -> None:
    # They can't merge before the bot brings them up to date, so nothing is turned off.
    github = FakeGitHub(with_pictures(1), pull(2, enabled=LATER))
    github.behind = {1: 3, 2: 1}

    summary, _ = with_job(github)

    assert github.switched == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == WAY.format(ahead=2) + "."


def test_pictures_that_gave_way_keep_waiting_without_another_call() -> None:
    github = FakeGitHub(with_pictures(1, enabled=None), running(2))
    github.behind = {1: 0, 2: 0}
    github.off_by = {1: THE_APP}

    summary, _ = with_job(github)

    assert github.switched == []
    assert notes(summary)[1] == WAY.format(ahead=2) + "."


def test_pictures_take_their_turn_once_nothing_else_is_about_to_merge() -> None:
    # The one that they gave way to merged, which left them behind; the other one waits
    # for a fix.
    github = FakeGitHub(
        with_pictures(1, enabled=None, checks=passed()),
        pull(2, enabled=LATER, checks=[run(REQUIRED[0], "FAILURE")]),
    )
    github.behind = {1: 1, 2: 1}
    github.off_by = {1: THE_APP}

    summary, warnings = with_job(github)

    assert warnings == []
    assert github.switched == [(1, "--auto --squash")]
    assert [number for number, _ in github.updated] == [1]
    assert notes(summary)[1] == (
        f"{ON_AGAIN} was 1 commit behind `main`: brought up to date, its checks run now."
    )


def test_pictures_whose_checks_still_run_are_in_flight_in_their_turn() -> None:
    github = FakeGitHub(with_pictures(1, enabled=None))
    github.behind = {1: 0}
    github.off_by = {1: THE_APP}

    summary, _ = with_job(github)

    assert github.switched == [(1, "--auto --squash")]
    assert github.updated == []
    assert notes(summary)[1] == f"{ON_AGAIN} {FLIES}"


def test_pictures_in_flight_go_first_when_every_other_one_is_behind() -> None:
    # Their checks run already, so the merge costs the others nothing.
    github = FakeGitHub(with_pictures(1), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}

    summary, _ = with_job(github)

    assert github.switched == []
    assert github.updated == []
    assert notes(summary) == {2: "waits in line.", 1: FLIES}


def test_pictures_give_way_for_a_day_at_most() -> None:
    # A day after they came, they take their place by that time, before the others.
    long_ago = (NOW - timedelta(days=1)).isoformat().replace("+00:00", "Z")
    github = FakeGitHub(
        with_pictures(1, enabled=None, created=long_ago, checks=passed()),
        pull(2, enabled=EARLY),
    )
    github.behind = {1: 4, 2: 1}
    github.off_by = {1: THE_APP}

    summary, _ = with_job(github)

    assert github.switched == [(1, "--auto --squash")]
    assert [number for number, _ in github.updated] == [1]
    assert notes(summary)[2] == "waits in line."
    # A minute earlier, they still gave way.
    github = FakeGitHub(*github.pulls)
    github.behind = {1: 4, 2: 1}
    github.off_by = {1: THE_APP}
    next_branch(
        Api(github),
        REPO,
        Job(Api(github.as_job), ACCOUNT),
        now=NOW - timedelta(minutes=1),
    )
    assert github.switched == []
    assert [number for number, _ in github.updated] == [2]


def test_pictures_whose_auto_merge_a_person_turned_on_dont_give_way() -> None:
    github = FakeGitHub(with_pictures(1, enabler="Dennis-Otto"), running(2))
    github.behind = {1: 0, 2: 0}

    summary, _ = with_job(github)

    assert github.switched == []
    assert notes(summary) == {1: FLIES, 2: "waits in line."}


@pytest.mark.parametrize(
    "off_by",
    [{"__typename": "User", "login": "Dennis-Otto"}, None],
    ids=["by a person", "never on"],
)
def test_pictures_whose_auto_merge_the_bot_didnt_turn_off_stay_out_of_the_line(
    off_by: dict[str, str] | None,
) -> None:
    github = FakeGitHub(with_pictures(1, enabled=None), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    github.off_by = {1: off_by} if off_by else {}

    summary, _ = with_job(github)

    assert github.switched == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1] == (
        "its auto-merge is off, so it stays out of the line until it is on again."
    )


def test_pictures_that_a_person_turned_off_before_the_bot_did_stay_off() -> None:
    github = FakeGitHub(with_pictures(1, enabled=None))
    github.behind = {1: 1}
    github.events = {
        1: [switched_off(DENNIS), switched_on(THE_APP), switched_off(THE_APP)]
    }

    summary, _ = with_job(github)

    assert github.switched == []
    assert notes(summary)[1].startswith("its auto-merge is off")


@pytest.mark.parametrize("enabled", [EARLY, None])
def test_outside_of_a_job_the_bot_switches_no_auto_merge(enabled: str | None) -> None:
    # The next run would take the account of a person for one that turned it off.
    github = FakeGitHub(with_pictures(1, enabled=enabled), running(2))
    github.behind = {1: 0, 2: 0}
    github.off_by = {1: THE_APP}

    summary, _ = bot(github)

    assert github.switched == []
    assert notes(summary)[1] == (
        WAY.format(ahead=2) + "."
        if enabled
        else "its auto-merge is off, so it stays out of the line until it is on again."
    )


@pytest.mark.parametrize("state", ["closed", "open"])
def test_pictures_that_merged_meanwhile_are_no_warning(state: str) -> None:
    github = FakeGitHub(with_pictures(1), running(2))
    github.behind = {1: 0, 2: 0}
    github.switch_error = "GraphQL: Can't disable auto-merge"
    github.state = state

    summary, warnings = with_job(github)

    assert github.switched == [(1, "--disable-auto")]
    if state == "closed":
        assert warnings == []
        assert notes(summary)[1] == "merged or closed since the list."
    else:
        assert len(warnings) == 1
        assert "Can't disable auto-merge" in warnings[0]


def test_an_auto_merge_that_github_refuses_leaves_the_turn_to_the_next_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("blueprint.github.sleep", lambda _seconds: None)
    github = FakeGitHub(with_pictures(1, enabled=None))
    github.behind = {1: 1}
    github.off_by = {1: THE_APP}
    github.switch_error = "GraphQL: Auto-merge is not allowed for this repository"

    _, warnings = with_job(github)

    assert github.updated == []
    assert len(warnings) == 1
    assert "Auto-merge is not allowed" in warnings[0]


def test_pictures_whose_required_check_failed_wait_for_a_fix() -> None:
    github = FakeGitHub(
        with_pictures(1, checks=[run(REQUIRED[0], "FAILURE")]), running(2)
    )
    github.behind = {1: 0, 2: 0}

    summary, _ = with_job(github)

    assert github.switched == []
    assert "failed: it waits for a fix" in notes(summary)[1]


@pytest.mark.parametrize(
    ("change", "pictures"),
    [
        ({}, True),
        ({"enabled": None}, True),
        # The branch of a fork may have any name, and so may that of a person.
        ({"cross": True}, False),
        ({"author": "Dennis-Otto"}, False),
        ({"enabler": "Dennis-Otto"}, False),
        # These change more than pictures.
        ({"branch": "bot/diagrams"}, False),
        ({"branch": "bot/issue-assistant"}, False),
    ],
)
def test_what_only_brings_pictures(change: dict[str, Any], pictures: bool) -> None:
    data = with_pictures(1, **change)

    assert branches.only_pictures(data) is pictures
    assert Pull.of(data, NOW).gives_way is pictures


def test_a_conversation_to_resolve_holds_a_pull_request_back_where_the_rules_say_so() -> (
    None
):
    github = FakeGitHub(pull(1), pull(2, enabled=LATER), pull(3, enabled=LATEST))
    github.behind = {1: 1, 2: 1, 3: 1}
    github.thread_rule = True
    github.threads = {1: [True, False], 2: [True]}

    summary, warnings = bot(github)

    assert warnings == []
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1].startswith("it has a conversation to resolve, so it can't")
    # None is asked about after the one that moves.
    assert github.queried == [1, 2]


def test_conversations_dont_count_where_the_rules_dont_want_them_resolved() -> None:
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}
    github.threads = {1: [False]}

    bot(github)

    assert [number for number, _ in github.updated] == [1]
    assert github.queried == []


def test_an_up_to_date_pull_request_with_a_conversation_to_resolve_is_not_in_flight() -> (
    None
):
    # Its checks run, but it can't merge after them, and their end starts no run of
    # the bot: the next one moves up instead of waiting behind it.
    pending = [run("lint", None, status="IN_PROGRESS"), run("check (python)")]
    github = FakeGitHub(pull(1, checks=pending), pull(2, enabled=LATER))
    github.behind = {1: 0, 2: 1}
    github.thread_rule = True
    github.threads = {1: [False]}

    summary, _ = bot(github)

    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[1].startswith("it has a conversation to resolve, so it can't")
    assert notes(summary)[2].startswith("was 1 commit behind")
    # GitHub is asked once about each.
    assert github.queried == [1, 2]


def test_conversations_that_github_doesnt_list_are_a_warning() -> None:
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    github.thread_rule = True
    github.graphql_error = "HTTP 502: Bad Gateway"

    summary, warnings = bot(github)

    assert github.updated == []
    assert len(warnings) == 2
    assert "Bad Gateway" in notes(summary)[1]


def test_a_conflict_that_the_update_reports_is_a_conflict() -> None:
    # The list didn't know yet, and neither does GitHub, asked again; the answer to the
    # update does.
    github = FakeGitHub(pull(1, mergeable="UNKNOWN"), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    update = ("PUT", f"repos/{REPO}/pulls/1/update-branch")
    github.fail[update] = 422
    github.messages[update] = "merge conflict between base and head"
    github.mergeable[1] = None

    summary, warnings = bot(github)

    assert warnings == []
    assert github.added == [1]
    assert "it has the label merge-conflict" in notes(summary)[1]
    assert [number for number, _ in github.updated] == [2]


def test_a_pull_request_that_got_a_commit_since_the_list_is_in_flight() -> None:
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}
    update = ("PUT", f"repos/{REPO}/pulls/1/update-branch")
    github.fail[update] = 422
    github.messages[update] = "expected head sha didn't match current head ref."

    summary, warnings = bot(github)

    assert warnings == []
    assert github.updated == []
    assert notes(summary)[1] == (
        "got a new commit since the list, so its checks run now: it merges next."
    )
    assert notes(summary)[2] == "waits in line."


# --------------------------------------------------------------------------- errors


def test_a_failed_update_of_a_mergeable_pull_request_is_a_warning() -> None:
    github = FakeGitHub(pull(1), pull(2, enabled=LATER), pull(3, enabled=LATEST))
    github.behind = {1: 1, 2: 1, 3: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 422

    summary, warnings = bot(github)

    # No label and no comment: it doesn't conflict.
    assert github.added == []
    assert github.comments == {}
    assert warnings == [
        "::warning::The branch bot couldn't handle #1: GitHub answered 422: "
        "simulated failure"
    ]
    assert notes(summary)[1] == (
        "GitHub refused a request: `GitHub answered 422: simulated failure`."
    )
    # The next one moves up, and the one after it waits.
    assert [number for number, _ in github.updated] == [2]
    assert notes(summary)[3] == "waits in line."


def test_an_update_that_github_still_finds_no_conflict_for_is_a_warning() -> None:
    github = FakeGitHub(pull(1, mergeable="UNKNOWN"))
    github.behind = {1: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 502
    github.mergeable[1] = None

    _, warnings = bot(github)

    assert github.added == []
    assert len(warnings) == 1
    assert "GitHub answered 502" in warnings[0]


def test_a_pull_request_that_is_gone_is_a_warning() -> None:
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 404

    _, warnings = bot(github)

    assert warnings == [
        "::warning::The branch bot couldn't handle #1: GitHub answered 404: no pull "
        "request #1 to update"
    ]


def test_a_comparison_that_github_refuses_is_a_warning_and_the_next_one_moves_up() -> (
    None
):
    pending = [run("lint", None, status="IN_PROGRESS"), run("check (python)")]
    github = FakeGitHub(
        pull(1, checks=pending), pull(2, enabled=LATER), pull(3, enabled=LATEST)
    )
    # GitHub knows no comparison for 1, and refuses that of 2.
    github.behind = {3: 1}
    github.fail[("GET", f"repos/{REPO}/compare/main...{2:040x}")] = 500

    summary, warnings = bot(github)

    assert len(warnings) == 2
    assert "no comparison of" in warnings[0]
    assert "GitHub answered 500" in warnings[1]
    assert notes(summary)[1].startswith("GitHub refused a request")
    assert [number for number, _ in github.updated] == [3]


def test_a_label_that_github_refuses_stops_no_other_pull_request() -> None:
    github = FakeGitHub(
        pull(1, mergeable="CONFLICTING"),
        pull(2, enabled=LATER, labels=[LABEL]),
        pull(3, enabled=LATEST),
    )
    github.behind = {2: 1, 3: 1}
    github.fail[("POST", f"repos/{REPO}/issues/1/labels")] = 403
    github.fail[("DELETE", f"repos/{REPO}/issues/2/labels/{LABEL}")] = 500

    summary, warnings = bot(github)

    assert len(warnings) == 2
    assert github.comments == {}
    assert [number for number, _ in github.updated] == [3]
    assert set(notes(summary)) == {1, 2, 3}


# --------------------------------------------------------------------------- checks


@pytest.mark.parametrize(
    ("entry", "state"),
    [
        (run("a"), State.PASSED),
        (run("a", "NEUTRAL"), State.PASSED),
        (run("a", "SKIPPED"), State.PASSED),
        (run("a", None, status="QUEUED"), State.PENDING),
        (run("a", None, status="WAITING"), State.PENDING),
        (run("a", "FAILURE"), State.FAILED),
        (run("a", "TIMED_OUT"), State.FAILED),
        (run("a", "STARTUP_FAILURE"), State.FAILED),
        (run("a", "ACTION_REQUIRED"), State.FAILED),
        (run("a", "CANCELLED"), State.STOPPED),
        (run("a", "STALE"), State.STOPPED),
        (run("a", "SOMETHING_NEW"), State.STOPPED),
        (status("a", "SUCCESS"), State.PASSED),
        (status("a", "PENDING"), State.PENDING),
        (status("a", "EXPECTED"), State.PENDING),
        (status("a", "FAILURE"), State.FAILED),
        (status("a", "ERROR"), State.FAILED),
        (status("a", "SOMETHING_NEW"), State.STOPPED),
    ],
)
def test_the_state_of_a_check(entry: dict[str, Any], state: State) -> None:
    assert state_of(entry) is state


def test_the_latest_run_of_a_check_decides() -> None:
    checks = latest_checks(
        [
            run("title", "SUCCESS", started=LATER),
            run("title", "CANCELLED", started=EARLY),
            run("changelog", "FAILURE", started=EARLY),
            run("changelog", None, status="QUEUED", started=NO_TIME),
            run("lint", "FAILURE", started=EARLY),
            run("lint", "SUCCESS", started=EARLY),
            status("dco", "SUCCESS"),
            {"__typename": "CheckRun", "name": "new", "status": "QUEUED"},
        ]
    )

    assert checks == {
        "title": State.PASSED,
        # A run that hasn't started is the newest of all.
        "changelog": State.PENDING,
        # Of two at the same time, the later in the list.
        "lint": State.PASSED,
        "dco": State.PASSED,
        "new": State.PENDING,
    }


@pytest.mark.parametrize(
    ("job", "scan", "state"),
    [
        (run("zizmor", "FAILURE"), run("zizmor", workflow=""), State.FAILED),
        (run("zizmor"), run("zizmor", "FAILURE", workflow=""), State.FAILED),
        (
            run("zizmor", None, status="QUEUED"),
            run("zizmor", workflow=""),
            State.PENDING,
        ),
        (run("zizmor", "CANCELLED"), run("zizmor", workflow=""), State.STOPPED),
        (run("zizmor"), run("zizmor", workflow=""), State.PASSED),
    ],
)
def test_of_two_checks_of_one_name_the_worse_counts(
    job: dict[str, Any], scan: dict[str, Any], state: State
) -> None:
    assert latest_checks([job, scan]) == {"zizmor": state}
    assert latest_checks([scan, job]) == {"zizmor": state}


def test_a_pull_request_takes_what_gh_lists() -> None:
    data = pull(9, labels=["bug", LABEL], mergeable="")
    data["autoMergeRequest"] = {}
    data["statusCheckRollup"] = None

    found = Pull.of(data, NOW)

    assert found == Pull(
        9,
        "feat/change-9",
        f"{9:040x}",
        EARLY,
        "UNKNOWN",
        True,
        author=CONTRIBUTOR,
    )
    required = frozenset(REQUIRED)
    assert found.pending(required)
    assert found.failed(required) == []


def test_the_line_needs_the_list_of_github() -> None:
    github = FakeGitHub()
    github.list_error = "HTTP 502: Bad Gateway"

    with pytest.raises(GitHubError, match="Bad Gateway"):
        waiting(Api(github), REPO, "main", NOW)


# --------------------------------------------------------------------------- forks


def test_a_pull_request_from_a_fork_takes_its_place_in_the_line() -> None:
    github = FakeGitHub(
        pull(7, cross=True, editable=True),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 2, 8: 1}

    summary, warnings = with_job(github)

    # The expected head keeps a push of the contributor from racing the update.
    assert github.updated == [(7, {"expected_head_sha": head_of(7)})]
    assert warnings == []
    said = notes(summary)
    assert said[7] == (
        "was 2 commits behind `main`: brought up to date. GitHub may hold its runs for "
        "an approval, which the next run of the bot looks at."
    )
    assert said[8] == "waits in line."
    # No event tells the bot of the runs of the new head, so it starts its next run.
    assert github.dispatched == [{"ref": "main"}]


def test_the_name_of_a_forks_branch_makes_it_no_bot_of_this_repository() -> None:
    github = FakeGitHub(
        pull(
            7,
            cross=True,
            editable=True,
            branch="release-please--branches--main",
        ),
        pull(
            8, cross=True, editable=True, branch="renovate/x", mergeable="CONFLICTING"
        ),
    )
    github.behind = {7: 1}

    summary, _ = with_job(github)

    assert [number for number, _ in github.updated] == [7]
    assert github.started == []
    # A conflict of a fork is one for its author, whatever its branch is called.
    assert github.added == [8]
    assert "it has the label" in notes(summary)[8]


def test_a_fork_without_edits_by_maintainers_stays_out_of_the_line_and_says_so() -> (
    None
):
    github = FakeGitHub(
        pull(7, cross=True, editable=False, mergeable="CONFLICTING"),
        pull(8, enabled=LATER),
    )
    github.behind = {8: 1}

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert warnings == []
    assert github.added == []
    assert notes(summary)[7] == (
        "its author doesn't allow edits by maintainers, so the bot can't bring it up to "
        "date: it stays out of the line until they do, and the next one takes its place."
    )
    # Nothing is asked about it.
    assert not any(head_of(7) in path for _, path in github.calls)


def test_github_refusing_the_update_of_a_fork_is_a_warning_and_the_next_one_moves_up() -> (
    None
):
    github = FakeGitHub(
        pull(7, cross=True, editable=True),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 1, 8: 1}
    path = ("PUT", f"repos/{REPO}/pulls/7/update-branch")
    github.fail[path] = 403
    github.messages[path] = "Resource not accessible by integration"

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert warnings == [
        "::warning::The branch bot couldn't handle #7: GitHub answered 403: "
        "Resource not accessible by integration"
    ]
    assert "GitHub refused a request" in notes(summary)[7]
    # The update didn't happen, so no new head has runs to look at.
    assert github.dispatched == []


REFUSED_WORKFLOW = (
    "refusing to allow a GitHub App to create or update workflow "
    "`.github/workflows/ci.yml` without `workflows` permission"
)


def refusing_workflows(
    *, cross: bool = True, message: str = REFUSED_WORKFLOW
) -> FakeGitHub:
    """A pull request whose update GitHub refuses to the app, since main changed a
    workflow, and one behind it in the line."""
    github = FakeGitHub(
        pull(7, cross=cross, editable=True),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 2, 8: 1}
    path = ("PUT", f"repos/{REPO}/pulls/7/update-branch")
    github.fail[path] = 403
    github.messages[path] = message
    return github


def workflows_comment(
    head: str, after: str, workflow: str = "`.github/workflows/ci.yml`"
) -> str:
    return (
        f"{WORKFLOWS_MARKER}\nThe branch bot can't bring this pull request up to date "
        f"with `main`: the update would bring a change of {workflow} from `main` into "
        "its branch, and GitHub doesn't let the app of the bot write a workflow there. "
        "A maintainer brings it up to date with the button *Update branch* or with "
        f"`gh pr update-branch 7`;{after}\n\n<sub>Head `{head[:7]}`.</sub>"
    )


FORK_AFTER = " as for every new head of a fork, its runs then wait for an approval."


def test_an_update_that_would_change_a_workflow_of_a_fork_asks_a_maintainer_on_the_pull_request() -> (
    None
):
    github = refusing_workflows()

    summary, warnings = with_job(github)

    # The warning stays, and the next one takes the place.
    assert warnings == [
        f"::warning::The branch bot couldn't handle #7: GitHub answered 403: {REFUSED_WORKFLOW}"
    ]
    assert [number for number, _ in github.updated] == [8]
    assert github.comments[7] == [workflows_comment(head_of(7), FORK_AFTER)]
    assert github.edited == []
    assert notes(summary)[7].endswith(
        "The comment on it says that a maintainer brings it up to date, which GitHub "
        "takes from a person's token that may change workflows."
    )

    # The next run for the same head says nothing new.
    summary, _ = with_job(github)

    assert github.comments[7] == [workflows_comment(head_of(7), FORK_AFTER)]
    assert github.edited == []
    assert "The comment on it already says" in notes(summary)[7]


def test_the_comment_about_a_workflow_follows_a_new_head_and_leaves_a_persons_alone() -> (
    None
):
    github = refusing_workflows()
    quoted_by_a_person = f"{WORKFLOWS_MARKER}\nquoted"
    github.comments[7] = [
        quoted_by_a_person,
        workflows_comment("f" * 40, FORK_AFTER),
    ]
    github.commenters[(7, 0)] = CONTRIBUTOR

    summary, _ = with_job(github)

    assert github.comments[7] == [
        quoted_by_a_person,
        workflows_comment(head_of(7), FORK_AFTER),
    ]
    assert github.edited == [7001]
    assert "The comment on it now says for its new head" in notes(summary)[7]


def test_a_branch_of_the_repository_that_github_refuses_for_a_workflow_gets_the_comment_too() -> (
    None
):
    github = refusing_workflows(
        cross=False, message="refusing to update it without `workflows` permission"
    )
    github.person = True

    summary, warnings = bot(github)

    assert warnings == [
        "::warning::The branch bot couldn't handle #7: GitHub answered 403: refusing "
        "to update it without `workflows` permission"
    ]
    assert github.comments[7] == [
        workflows_comment(
            head_of(7),
            " its checks then run, and auto-merge merges it once they pass.",
            "a workflow",
        )
    ]
    assert "The comment on it says" in notes(summary)[7]


def test_a_comment_about_a_workflow_that_github_refuses_is_one_more_warning() -> None:
    github = refusing_workflows()
    github.fail[("POST", f"repos/{REPO}/issues/7/comments")] = 403

    summary, warnings = with_job(github)

    assert warnings == [
        f"::warning::The branch bot couldn't handle #7: GitHub answered 403: {REFUSED_WORKFLOW}",
        "::warning::The branch bot couldn't handle #7: GitHub answered 403: "
        "simulated failure",
    ]
    assert "The comment on it" not in notes(summary)[7]
    assert [number for number, _ in github.updated] == [8]


def test_another_refusal_of_403_gets_no_comment() -> None:
    github = refusing_workflows(message="workflow `x.yml` is protected")

    with_job(github)

    assert github.comments == {}


def test_a_push_of_the_contributor_during_the_update_leaves_the_place_to_the_next_one() -> (
    None
):
    github = FakeGitHub(
        pull(7, cross=True, editable=True),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 1, 8: 1}
    path = ("PUT", f"repos/{REPO}/pulls/7/update-branch")
    github.fail[path] = 422
    github.messages[path] = "expected head sha didn't match current head ref."

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert warnings == []
    # The runs of its new commit wait for a person, so it isn't in flight.
    assert notes(summary)[7] == (
        "got a new commit since the list, so the bot leaves it as it is, and the next "
        "one takes its place."
    )
    assert github.dispatched == []


@pytest.mark.parametrize(
    ("behind", "checks"),
    [(0, []), (2, []), (0, [run("pull request title", started=LATER)])],
)
def test_a_fork_whose_runs_wait_for_a_person_doesnt_stop_the_line(
    behind: int, checks: list[dict[str, Any]]
) -> None:
    # Its head is the contributor's own commit, which nobody approved. An empty rollup
    # isn't in flight, as it is for one that the bot has just brought up to date, and
    # it isn't brought up to date again: every merge would start its runs for nothing.
    github = FakeGitHub(
        pull(7, cross=True, editable=True, checks=checks),
        pull(8, enabled=LATER),
    )
    github.behind = {7: behind, 8: 1}
    github.commits[7] = [a_commit(head_of(7), PARENT)]
    github.files[7] = [{"filename": "src/app.py"}]
    github.runs[head_of(7)] = [a_run(2, head_of(7))]

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert github.approved == []
    assert warnings == []
    assert notes(summary)[7] == (
        "1 run of its head waits for a person to approve, since its head isn't a merge "
        "that the bot made: the bot doesn't bring it up to date until then, and the "
        "next one takes its place."
    )


def test_a_fork_that_someone_approved_is_in_flight_again() -> None:
    github = FakeGitHub(
        pull(
            7,
            cross=True,
            editable=True,
            checks=[run(name, None, status="IN_PROGRESS") for name in REQUIRED],
        ),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 0, 8: 1}
    github.runs[head_of(7)] = [
        a_run(2, head_of(7), conclusion=None, status="in_progress", attempt=2)
    ]

    summary, warnings = with_job(github)

    assert github.updated == []
    assert github.approved == []
    assert warnings == []
    said = notes(summary)
    assert said[7] == "up to date with `main`, and its checks run: it merges next."
    assert said[8] == "waits in line."


def test_a_fork_whose_required_check_failed_leaves_its_place_like_any_other() -> None:
    github = FakeGitHub(
        pull(7, cross=True, editable=True, checks=[run("lint", "FAILURE")]),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 1, 8: 1}

    summary, _ = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert "the required check `lint` failed" in notes(summary)[7]


@pytest.mark.parametrize(
    ("unverified", "said"),
    [
        (1, "1 commit of it, such as `0000000`, has no verified signature"),
        (2, "2 commits of it, such as `0000000`, have no verified signature"),
    ],
)
def test_a_fork_with_an_unverified_commit_waits_outside_the_line(
    unverified: int, said: str
) -> None:
    github = FakeGitHub(
        pull(7, cross=True, editable=True),
        pull(8, enabled=LATER),
    )
    github.signature_rule = True
    github.behind = {7: 1, 8: 1}
    github.commits[7] = [
        a_commit(f"{index:040x}", PARENT, signed=False) for index in range(unverified)
    ] + [a_commit(head_of(7), PARENT)]

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [8]
    assert warnings == []
    assert notes(summary)[7] == (
        f"{said}, which the rules of `main` require: it can't merge, so it stays out of "
        "the line until they are signed."
    )
    # One request tells that, and it doesn't ask for the runs of what can't merge.
    assert [path for _, path in github.calls if head_of(7) in path] == [
        f"repos/{REPO}/compare/main...{head_of(7)}"
    ]


def test_without_the_rule_an_unverified_commit_holds_nothing_up() -> None:
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    github.commits[7] = [a_commit(head_of(7), PARENT, signed=False)]

    with_job(github)

    assert [number for number, _ in github.updated] == [7]


def test_a_fork_is_compared_once_in_a_run() -> None:
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.signature_rule = True
    github.behind = {7: 1}
    github.commits[7] = [a_commit(head_of(7), PARENT)]

    with_job(github)

    compared = f"repos/{REPO}/compare/main...{head_of(7)}"
    assert github.calls.count(("GET", compared)) == 1


def test_a_failed_request_about_a_fork_leaves_it_out_of_the_line() -> None:
    # Without the token of the job, GitHub answers the release app that it may not read
    # the runs: no update, whatever they say.
    github = FakeGitHub(
        pull(7, cross=True, editable=True),
        pull(8, enabled=LATER),
    )
    github.behind = {7: 1, 8: 1}

    summary, warnings = bot(github)

    assert [number for number, _ in github.updated] == [8]
    assert len(warnings) == 1
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #7:")
    assert "GitHub refused a request" in notes(summary)[7]


def test_a_pull_request_of_this_repository_asks_nothing_about_runs() -> None:
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.signature_rule = True
    github.behind = {1: 3, 2: 1}

    summary, warnings = with_job(github)

    assert notes(summary)[1] == (
        "was 3 commits behind `main`: brought up to date, its checks run now."
    )
    assert warnings == []
    assert github.dispatched == []
    assert [path for _, path in github.calls] == [
        f"repos/{REPO}",
        f"repos/{REPO}/rules/branches/main?per_page=100",
        f"repos/{REPO}/compare/main...{head_of(1)}",
        f"repos/{REPO}/pulls/1/update-branch",
        # Whether the last merge of main had a run of the release bot.
        f"repos/{REPO}/commits/main",
        f"repos/{REPO}/actions/workflows/release.yml/runs?head_sha={MAIN}&per_page=1",
    ]


# ------------------------------------------------------------------- approvals of forks


def test_the_bot_approves_the_runs_of_a_head_that_it_made_itself() -> None:
    github = forked()

    summary, warnings = with_job(github)

    assert github.approved == [2, 3]
    assert github.updated == []
    assert warnings == []
    said = notes(summary)
    # Each approval is in the summary, with the pull request and the run.
    assert said[7] == (
        f"approved [run 2](https://github.com/{REPO}/actions/runs/2) of its head. "
        f"approved [run 3](https://github.com/{REPO}/actions/runs/3) of its head. "
        "Its head is a merge of the bot on top of commits that a person approved, so "
        "nothing new from the fork runs: its checks run now, and it merges next."
    )
    # It is in flight now.
    assert said[8] == "waits in line."


def test_an_update_of_a_fork_that_github_took_starts_the_next_run_once_the_head_moved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pauses: list[float] = []
    monkeypatch.setattr("blueprint.branches.time.sleep", pauses.append)
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    github.looks_until_moved[7] = 2

    summary, warnings = with_job(github)

    assert len(pauses) == 2
    assert warnings == []
    assert "which the next run of the bot looks at" in notes(summary)[7]
    assert github.dispatched == [{"ref": "main"}]


def test_an_update_of_a_fork_whose_head_stays_starts_no_further_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Otherwise the next run would find it behind again, and update it, without end.
    monkeypatch.setattr("blueprint.branches.time.sleep", lambda _: None)
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    github.looks_until_moved[7] = 1000

    summary, warnings = with_job(github)

    assert github.dispatched == []
    assert "Its head hasn't moved yet" in notes(summary)[7]
    assert warnings == [
        "::warning::GitHub took the update of #7, but its head hasn't moved, so the "
        "bot starts no further run for it."
    ]


def test_a_failed_look_at_the_head_of_a_fork_starts_no_further_run() -> None:
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    github.fail[("GET", f"repos/{REPO}/pulls/7")] = 403

    summary, warnings = with_job(github)

    assert github.dispatched == []
    assert "GitHub refused a request" in notes(summary)[7]
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #7:")


def test_an_approval_starts_one_more_run_for_the_runs_that_came_late() -> None:
    github = forked()

    with_job(github)

    assert github.approved == [2, 3]
    assert github.dispatched == [{"ref": "main"}]

    # GitHub made one more run of that head, which the next run approves as well.
    github.runs[head_of(7)] = [a_run(5, head_of(7))]
    with_job(github)
    assert github.approved == [2, 3, 5]
    assert github.dispatched == [{"ref": "main"}, {"ref": "main"}]

    # With nothing left to approve, it ends.
    github.runs[head_of(7)] = []
    with_job(github)
    assert github.approved == [2, 3, 5]
    assert len(github.dispatched) == 2


def test_the_runs_of_a_new_head_are_for_the_next_run_of_the_bot_to_find() -> None:
    # The first run looks before GitHub made them, the next run needs no memory of it.
    github = forked()
    runs = github.runs.pop(head_of(7))

    with_job(github)
    assert github.approved == []

    github.runs[head_of(7)] = runs
    with_job(github)
    assert github.approved == [2, 3]


def test_a_head_on_top_of_an_approved_merge_of_the_bot_counts_as_well() -> None:
    # The contributor's commit lost its runs to time. Below the head there is a merge of
    # the bot that has the same newest commit of the contributor and that ran.
    github = forked()
    older = sha_of(0x71)
    github.commits[7] = [
        a_commit(OWN, PARENT),
        merge_of_the_bot(older, OWN),
        merge_of_the_bot(head_of(7), older),
    ]
    github.runs[OWN] = []
    github.runs[older] = [a_run(4, older, conclusion="failure", attempt=2)]

    with_job(github)

    assert github.approved == [2, 3]


def test_the_merges_of_the_bot_lead_down_to_the_commit_that_ran() -> None:
    github = forked()
    older = sha_of(0x71)
    github.commits[7] = [
        a_commit(OWN, PARENT),
        merge_of_the_bot(older, OWN),
        merge_of_the_bot(head_of(7), older),
    ]
    # A run that a person approved and that still runs shows it as well.
    github.runs[OWN] = [a_run(4, OWN, conclusion=None, status="in_progress", attempt=2)]

    with_job(github)

    assert github.approved == [2, 3]


def unknown_commit(github: FakeGitHub) -> None:
    github.commits[7] = [merge_of_the_bot(head_of(7), OWN)]


def pressed_update_branch(github: FakeGitHub) -> None:
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, author=CONTRIBUTOR)


def a_person_pressed_update_branch(github: FakeGitHub) -> None:
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, author="Dennis-Otto")


def pushed_a_merge(github: FakeGitHub) -> None:
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, committer=CONTRIBUTOR)


def named_the_bot_without_a_signature(github: FakeGitHub) -> None:
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, signed=False)


def no_merge(github: FakeGitHub) -> None:
    commit = merge_of_the_bot(head_of(7), OWN)
    commit["parents"] = commit["parents"][:1]
    github.commits[7][-1] = commit


def merged_something_else(github: FakeGitHub) -> None:
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, second=sha_of(0x99))


def merged_a_commit_that_base_lacks(github: FakeGitHub) -> None:
    other = sha_of(0x99)
    github.commits[7][-1] = merge_of_the_bot(head_of(7), OWN, second=other)
    github.behind[0x99] = 0


def head_not_listed(github: FakeGitHub) -> None:
    del github.commits[7][-1]


def nobody_approved_the_commit(github: FakeGitHub) -> None:
    github.runs[OWN] = [a_run(4, OWN)]


def it_ran_without_a_wait(github: FakeGitHub) -> None:
    github.runs[OWN] = [a_run(4, OWN, conclusion="success")]


def it_was_cancelled(github: FakeGitHub) -> None:
    github.runs[OWN] = [a_run(4, OWN, conclusion="cancelled", attempt=2)]


def it_is_only_queued(github: FakeGitHub) -> None:
    github.runs[OWN] = [a_run(4, OWN, conclusion=None, status="queued", attempt=2)]


def only_a_run_of_the_base_ran(github: FakeGitHub) -> None:
    github.runs[OWN] = [
        a_run(4, OWN, conclusion="success", attempt=2, event="pull_request_target")
    ]


def a_run_of_another_commit(github: FakeGitHub) -> None:
    github.runs[OWN] = [a_run(4, sha_of(0x99), conclusion="success", attempt=2)]


def a_new_commit_below_the_head(github: FakeGitHub) -> None:
    # The contributor pushed after a person approved, and something brought it up to
    # date: the merge is the bot's, but the commit below it never ran.
    new = sha_of(0x72)
    github.commits[7] = [
        a_commit(OWN, PARENT),
        a_commit(new, OWN),
        merge_of_the_bot(head_of(7), new),
    ]


def a_new_commit_on_the_head(github: FakeGitHub) -> None:
    merged = sha_of(0x72)
    github.commits[7] = [
        a_commit(OWN, PARENT),
        merge_of_the_bot(merged, OWN),
        a_commit(head_of(7), merged),
    ]


def a_merge_below_that_isnt_the_bots(github: FakeGitHub) -> None:
    older = sha_of(0x71)
    github.commits[7] = [
        a_commit(OWN, PARENT),
        merge_of_the_bot(older, OWN, author=CONTRIBUTOR),
        merge_of_the_bot(head_of(7), older),
    ]


def more_commits_than_listed(github: FakeGitHub) -> None:
    github.total[7] = 300


def a_changed_workflow(github: FakeGitHub) -> None:
    github.files[7] = [{"filename": ".github/workflows/ci.yml"}]


def a_workflow_renamed_away(github: FakeGitHub) -> None:
    github.files[7] = [
        {"filename": "docs/ci.yml", "previous_filename": ".github/workflows/ci.yml"}
    ]


def a_changed_script(github: FakeGitHub) -> None:
    github.files[7] = [{"filename": "src/app.py"}, {"filename": "scripts/check.sh"}]


def no_files(github: FakeGitHub) -> None:
    github.files[7] = []


def more_files_than_listed(github: FakeGitHub) -> None:
    github.files[7] = [{"filename": f"src/{index}.py"} for index in range(300)]


def another_event_waits(github: FakeGitHub) -> None:
    github.runs[head_of(7)].append(
        a_run(5, head_of(7), event="pull_request_review"),
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (unknown_commit, "GitHub doesn't show a commit of it below a merge of the bot"),
        (pressed_update_branch, "its head isn't a merge that the bot made"),
        (a_person_pressed_update_branch, "its head isn't a merge that the bot made"),
        (pushed_a_merge, "its head isn't a merge that the bot made"),
        (named_the_bot_without_a_signature, "its head isn't a merge that the bot made"),
        (no_merge, "its head isn't a merge that the bot made"),
        (merged_something_else, "its head isn't a merge that the bot made"),
        (merged_a_commit_that_base_lacks, "its head isn't a merge that the bot made"),
        (head_not_listed, "its head isn't a merge that the bot made"),
        (a_new_commit_on_the_head, "its head isn't a merge that the bot made"),
        (nobody_approved_the_commit, "nobody has approved its newest commit yet"),
        (it_ran_without_a_wait, "nobody has approved its newest commit yet"),
        (it_was_cancelled, "nobody has approved its newest commit yet"),
        (it_is_only_queued, "nobody has approved its newest commit yet"),
        (only_a_run_of_the_base_ran, "nobody has approved its newest commit yet"),
        (a_run_of_another_commit, "nobody has approved its newest commit yet"),
        (a_new_commit_below_the_head, "nobody has approved its newest commit yet"),
        (a_merge_below_that_isnt_the_bots, "nobody has approved its newest commit yet"),
        (more_commits_than_listed, "GitHub doesn't list all of its commits"),
        (
            a_changed_workflow,
            "it changes `.github/workflows/ci.yml`, which decides what a workflow runs",
        ),
        (
            a_workflow_renamed_away,
            "it changes `.github/workflows/ci.yml`, which decides what a workflow runs",
        ),
        (
            a_changed_script,
            "it changes `scripts/check.sh`, which decides what a workflow runs",
        ),
        (no_files, "GitHub doesn't list all of its files"),
        (more_files_than_listed, "GitHub doesn't list all of its files"),
        (
            another_event_waits,
            "a run of another event than a pull request waits as well",
        ),
    ],
)
def test_the_bot_doesnt_approve_what_a_person_has_to_approve(
    change: Callable[[FakeGitHub], None], reason: str
) -> None:
    github = forked()
    change(github)

    summary, warnings = with_job(github)

    assert github.approved == []
    assert warnings == []
    # It waits for a person, isn't updated, and the next one moves up.
    assert [number for number, _ in github.updated] == [8]
    said = notes(summary)[7]
    assert f"for a person to approve, since {reason}:" in said
    assert "the next one takes its place." in said


def test_only_runs_of_exactly_this_head_that_wait_are_approved() -> None:
    github = forked()
    other = a_run(4, sha_of(0x99))
    done = a_run(5, head_of(7), conclusion="success")
    github.runs[head_of(7)] += [other, done]

    with_job(github)

    assert github.approved == [2, 3]


@pytest.mark.parametrize(
    "path",
    [
        f"repos/{REPO}/compare/main...{head_of(7)}",
        f"repos/{REPO}/compare/main...{MAIN}",
        f"repos/{REPO}/actions/runs?head_sha={head_of(7)}"
        "&status=action_required&per_page=100",
        f"repos/{REPO}/actions/runs?head_sha={OWN}&event=pull_request&per_page=100",
    ],
)
def test_any_failed_request_means_no_approval(path: str) -> None:
    github = forked()
    github.fail[("GET", path)] = 403

    summary, warnings = with_job(github)

    assert github.approved == []
    assert [number for number, _ in github.updated] == [8]
    assert len(warnings) == 1
    assert warnings[0].startswith("::warning::The branch bot couldn't handle #7:")
    assert "GitHub refused a request" in notes(summary)[7]


def test_an_approval_that_github_refuses_is_a_warning_and_the_next_one_moves_up() -> (
    None
):
    github = forked()
    path = ("POST", f"repos/{REPO}/actions/runs/3/approve")
    github.fail[path] = 403
    github.messages[path] = "Resource not accessible by integration"

    summary, warnings = with_job(github)

    # What GitHub did approve is in the summary all the same.
    assert github.approved == [2]
    assert [number for number, _ in github.updated] == [8]
    assert warnings == [
        "::warning::The branch bot couldn't handle #7: GitHub answered 403: "
        "Resource not accessible by integration"
    ]
    said = notes(summary)[7]
    assert said.startswith("approved [run 2]")
    assert "GitHub refused a request" in said


def test_outside_of_a_job_the_bot_approves_nothing_and_starts_no_run() -> None:
    # A person who runs the command: their account reads the runs, and that is all.
    github = forked()
    github.person = True

    summary, warnings = bot(github)

    assert github.approved == []
    assert warnings == []
    assert "since only a run of the workflow may approve them:" in notes(summary)[7]
    # The update of a fork starts no further run either.
    assert github.dispatched == []


def test_the_bot_brings_a_head_up_to_date_rather_than_approve_what_cant_merge() -> None:
    github = forked()
    github.behind[7] = 1

    summary, _ = with_job(github)

    assert github.approved == []
    assert [number for number, _ in github.updated] == [7]
    assert "brought up to date" in notes(summary)[7]
    assert github.dispatched == [{"ref": "main"}]


def test_a_head_that_cant_merge_for_a_review_gets_no_approval() -> None:
    github = forked()
    github.pulls[0]["reviewDecision"] = "REVIEW_REQUIRED"

    summary, _ = with_job(github)

    assert github.approved == []
    assert [number for number, _ in github.updated] == [8]
    assert notes(summary)[7].startswith("it waits for an approving review")


def test_a_head_gets_no_approval_while_another_one_is_in_flight() -> None:
    github = forked()
    # One of the line that has been up to date before it, and whose checks run.
    github.pulls[1]["statusCheckRollup"] = [
        run(name, None, status="IN_PROGRESS") for name in REQUIRED
    ]
    github.behind[8] = 0

    summary, _ = with_job(github)

    assert github.approved == []
    assert github.updated == []
    said = notes(summary)
    assert said[7] == "waits in line."
    assert said[8] == "up to date with `main`, and its checks run: it merges next."


def test_a_head_whose_check_failed_gets_no_approval() -> None:
    # The title's check runs on pull_request_target, for which GitHub holds nothing.
    github = forked()
    github.pulls[0]["statusCheckRollup"] = [run("lint", "FAILURE")]

    summary, _ = with_job(github)

    assert github.approved == []
    assert "the required check `lint` failed" in notes(summary)[7]


def test_a_next_run_that_github_doesnt_start_is_a_warning() -> None:
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    github.fail[
        ("POST", f"repos/{REPO}/actions/workflows/update-branches.yml/dispatches")
    ] = 403

    summary, warnings = with_job(github)

    assert [number for number, _ in github.updated] == [7]
    assert "brought up to date" in notes(summary)[7]
    assert len(warnings) == 1
    assert warnings[0].startswith(
        "::warning::The branch bot couldn't start its next run"
    )


@pytest.mark.parametrize(
    ("path", "decides"),
    [
        (".github/workflows/ci.yml", True),
        (".github/blueprint.py", True),
        (".GitHub/actions/x/action.yml", True),
        ("template/.github/workflows/ci.yml.jinja", True),
        (".githooks/pre-push", True),
        ("scripts/check.sh", True),
        ("action.yml", True),
        ("actions/x/action.yaml", True),
        ("Dockerfile", True),
        ("docker/Dockerfile.e2e", True),
        ("Makefile", True),
        ("package.json", True),
        ("package-lock.json", True),
        ("pyproject.toml", True),
        ("requirements-dev.txt", True),
        ("uv.lock", True),
        ("mkdocs.yml", True),
        ("compose.yaml", True),
        # What a package manager reads before anything else, and the commands of the
        # build of a Nextcloud app, of an Electron app and of a Worker.
        (".npmrc", True),
        ("yarn.lock", True),
        ("krankerl.toml", True),
        ("electron-builder.yml", True),
        ("wrangler.jsonc", True),
        ("src/app.py", False),
        ("tests/test_app.py", False),
        ("docs/github.md", False),
        ("README.md", False),
        ("src/scripts.py", False),
    ],
)
def test_what_decides_what_a_workflow_runs(path: str, decides: bool) -> None:
    assert decides_what_runs(path) is decides


# --------------------------------------------------------------------------- command


def test_the_command_writes_the_summary_and_the_warnings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = FakeGitHub(pull(1), pull(2, enabled=LATER))
    github.behind = {1: 1, 2: 1}

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 0
    out, err = capsys.readouterr()
    assert out.startswith("### Branch bot\n")
    assert err == ""

    # One pull request that GitHub refuses: a warning for the run, which fails.
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 422
    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 1
    out, err = capsys.readouterr()
    assert "GitHub refused a request" in out
    assert err.startswith("::warning::The branch bot couldn't handle #1:")


def test_the_command_moves_the_line_after_a_check_that_failed_in_a_step(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[int, int]] = []

    def failed_unstarted(
        api: Api, repo: str, run: int, attempt: int, checks: Api | None = None
    ) -> bool:
        asked.append((run, attempt))
        return False

    monkeypatch.setattr(cli, "failed_unstarted", failed_unstarted)
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}
    command = ["--repo", REPO, "next-branch", "--after", "5", "--attempt", "2"]

    assert cli.main(command, api=Api(github)) == 0
    assert asked == [(5, 2)]
    assert capsys.readouterr().out.startswith("### Branch bot\n")


def test_the_command_passes_with_a_notice_when_github_fails(
    capsys: pytest.CaptureFixture[str], waits: list[float]
) -> None:
    # As in GitHub's outage of 9 November 2026: the next run tries again, and no
    # failed run mails anyone.
    github = FakeGitHub(pull(1))
    github.behind = {1: 1}
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 500

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 0
    out, err = capsys.readouterr()
    assert "GitHub failed: `GitHub answered 500" in notes(out)[1]
    assert "the next run tries again" in notes(out)[1]
    assert err.startswith(
        "::notice title=GitHub is unavailable::The branch bot couldn't handle #1, "
        "as GitHub failed: GitHub answered 500"
    )
    assert waits == [10, 20, 40]


@pytest.mark.parametrize(("event", "code"), [("schedule", 0), ("push", 2)])
def test_the_command_leaves_a_used_up_rate_limit_to_the_next_run_of_the_schedule(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    event: str,
    code: int,
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    github = FakeGitHub()
    github.list_error = "GraphQL: API rate limit already exceeded for user ID 1."

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == code

    err = capsys.readouterr().err
    assert err.startswith(
        "::notice title=The rate limit is used up::"
        if event == "schedule"
        else "blueprint.py: GitHub answered 0: GraphQL: API rate limit"
    )


def test_the_command_ends_with_a_notice_when_github_keeps_failing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = FakeGitHub()
    github.list_error = "gh: Internal server error (HTTP 500)"

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 0
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("::notice title=GitHub is unavailable::GitHub kept failing")
    assert "Nothing to do for a person." in err


def test_the_command_passes_when_github_refuses_something_about_a_fork(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # It can last as long as the fork waits, so it brings no failed run and no issue of
    # the bot health for every merge, and a pull request of the repository still does.
    github = FakeGitHub(pull(7, cross=True, editable=True), pull(1, enabled=LATER))
    github.behind = {7: 1, 1: 1}
    path = ("PUT", f"repos/{REPO}/pulls/7/update-branch")
    github.fail[path] = 403
    github.messages[path] = (
        "refusing to allow a GitHub App to create or update workflow"
    )

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 0
    out, err = capsys.readouterr()
    assert "GitHub refused a request" in notes(out)[7]
    assert err.startswith("::warning::The branch bot couldn't handle #7:")
    assert [number for number, _ in github.updated] == [1]

    # Refused for both, the one of the repository fails the run.
    github = FakeGitHub(pull(7, cross=True, editable=True), pull(1, enabled=LATER))
    github.behind = {7: 1, 1: 1}
    github.fail[path] = 403
    github.fail[("PUT", f"repos/{REPO}/pulls/1/update-branch")] = 403
    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 1
    _, err = capsys.readouterr()
    assert "#7" in err
    assert "#1" in err


def test_a_refused_start_of_the_next_run_fails_nothing() -> None:
    github = FakeGitHub(pull(7, cross=True, editable=True))
    github.behind = {7: 1}
    path = f"repos/{REPO}/actions/workflows/update-branches.yml/dispatches"
    github.fail[("POST", path)] = 403

    outcome = next_branch(Api(github), REPO, Job(Api(github.as_job), ACCOUNT))

    assert outcome.warnings == []
    assert outcome.notices[0].startswith(
        "::warning::The branch bot couldn't start its next run"
    )


def test_the_command_fails_when_github_lists_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    github = FakeGitHub()
    github.list_error = "HTTP 401: Bad credentials"

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 2
    assert "Bad credentials" in capsys.readouterr().err


def test_the_command_acts_with_the_token_and_the_account_of_its_job(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Without a list of the checks, the bot for replaced commits asks GitHub nothing;
    # tests/test_stale_runs.py tests it with the token of the job.
    monkeypatch.chdir(tmp_path)
    github = forked()
    monkeypatch.setenv("ACTIONS_TOKEN", "the-token-of-the-job")
    monkeypatch.setenv("BOT_ACCOUNT", ACCOUNT)
    tokens: list[str] = []

    def job_runner(token: str) -> Any:
        tokens.append(token)
        return github.as_job

    monkeypatch.setattr(branches, "run_gh_as", job_runner)

    assert cli.main(["--repo", REPO, "next-branch"], api=Api(github)) == 0

    assert tokens == ["the-token-of-the-job"]
    assert github.approved == [2, 3]
    assert "approved [run 2]" in capsys.readouterr().out


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {"ACTIONS_TOKEN": "a-token"},
        {"BOT_ACCOUNT": ACCOUNT},
        {"ACTIONS_TOKEN": "", "BOT_ACCOUNT": ACCOUNT},
    ],
)
def test_without_the_token_and_the_account_there_is_no_job(
    environment: dict[str, str],
) -> None:
    assert job_from(environment) is None


@pytest.mark.parametrize(
    ("value", "reviews"), [("on", True), ("off", False), ("", False)]
)
def test_the_job_knows_whether_the_settings_want_reviews(
    value: str, reviews: bool
) -> None:
    environment = {
        "ACTIONS_TOKEN": "a-token",
        "BOT_ACCOUNT": ACCOUNT,
        "REVIEWS_OF_MAIN": value,
    }

    job = job_from(environment)

    assert job is not None
    assert job.login == ACCOUNT
    assert job.reviews is reviews


def test_a_token_of_its_own_replaces_that_of_the_environment_for_the_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []

    def run(command: Sequence[str], **options: Any) -> Any:
        seen.append((command, options["env"]["GH_TOKEN"], options["input"]))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("GH_TOKEN", "the-token-of-the-app")

    run_gh_as("the-token-of-the-job")(["api", "x"], "a body")

    command = ["gh", "api", "x", "--header", API_VERSION_HEADER]
    assert seen == [(command, "the-token-of-the-job", "a body")]
