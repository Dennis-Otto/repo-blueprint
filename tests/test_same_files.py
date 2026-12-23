"""Tests of the proof that a pull request passed a check for the very files of a commit
of main (decision 1472), against a simulated GitHub."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import ROOT
from workflow_steps import condition_of, job_in, step_in

from blueprint import cli
from blueprint.github import Api, GitHubError
from blueprint.same_files import CACHED, Proof, look, outputs

REPO = "Dennis-Otto/demo"
CHECK = "check (python)"
REF = f"{REPO}/.github/workflows/ci.yml@refs/heads/main"
NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)
MAIN, BEFORE, HEAD, TREE = "c" * 40, "b" * 40, "a" * 40, "7" * 40

COMMIT = f"repos/{REPO}/commits/{MAIN}"
MADE_BY = f"{COMMIT}/pulls?per_page=100"
LAST = f"repos/{REPO}/git/commits/{HEAD}"
COMPARED = f"repos/{REPO}/compare/{BEFORE}...{HEAD}?per_page=1"
OTHERS = f"repos/{REPO}/commits/{HEAD}/pulls?per_page=100"
EVENTS = f"repos/{REPO}/issues/7/events?per_page=100"
RUNS = (
    f"repos/{REPO}/actions/workflows/ci.yml/runs"
    f"?head_sha={HEAD}&event=pull_request&per_page=100"
)
JOBS = f"repos/{REPO}/actions/runs/52/jobs?filter=latest&per_page=100"
OF_MAIN = (
    f"repos/{REPO}/actions/workflows/ci.yml/runs"
    "?branch=main&status=completed&per_page=20&exclude_pull_requests=true"
)


def kept(run: int) -> str:
    return f"repos/{REPO}/actions/runs/{run}/artifacts?per_page=100"


def artifacts(*names: str, expired: bool = False) -> dict[str, Any]:
    return {"artifacts": [{"name": name, "expired": expired} for name in names]}


def a_pull(**changes: Any) -> dict[str, Any]:
    pull = {"number": 7, "merged_at": "2026-12-23T11:00:00Z", "merge_commit_sha": MAIN}
    return pull | {"head": {"sha": HEAD}} | changes


def a_job(name: str = CHECK, conclusion: str | None = "success") -> dict[str, Any]:
    ended = "2026-12-23T10:00:00Z"
    return {"name": name, "conclusion": conclusion, "completed_at": ended}


def files(*names: str) -> list[dict[str, str]]:
    return [{"filename": name} for name in names]


class FakeGitHub:
    """GitHub after the merge of a pull request that was up to date and whose check
    passed, by path: data, or a number for the status of an error."""

    def __init__(self, **changes: Any) -> None:
        self.answers: dict[str, Any] = {
            COMMIT: {
                "parents": [{"sha": BEFORE}],
                "commit": {"tree": {"sha": TREE}},
                "files": files("blueprint/cli.py"),
            },
            MADE_BY: [a_pull(), a_pull(number=3, merge_commit_sha="d" * 40)],
            LAST: {"tree": {"sha": TREE}},
            COMPARED: {"behind_by": 0},
            OTHERS: [a_pull(), a_pull(number=3, head={"sha": "e" * 40})],
            EVENTS: [{"event": "labeled"}],
            RUNS: {
                "workflow_runs": [
                    {"id": 51},
                    {
                        "id": 52,
                        "html_url": f"https://github.com/{REPO}/actions/runs/52",
                    },
                ]
            },
            JOBS: {"jobs": [a_job("same files", "skipped"), a_job()]},
            OF_MAIN: {
                "workflow_runs": [
                    {"id": 49, "event": "push", "conclusion": "cancelled"},
                    # A pull request from the main of a fork.
                    {"id": 48, "event": "pull_request", "conclusion": "failure"},
                    {"id": 47, "event": "push", "conclusion": "success"},
                ]
            },
            kept(52): artifacts("coverage", "fixes-check"),
            kept(47): artifacts("coverage"),
        } | changes
        self.asked: list[str] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        assert body is None, "the look only reads"
        path = arguments[-1] if "--slurp" in arguments else arguments[4]
        self.asked.append(path)
        data = self.answers[path]
        code = data if isinstance(data, int) else 200
        if code >= 400:
            text = f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n" + '{"message": "simulated"}'
            return subprocess.CompletedProcess(arguments, 1, text, "simulated")
        if "--slurp" in arguments:
            return subprocess.CompletedProcess(arguments, 0, json.dumps([data]), "")
        text = f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{json.dumps(data)}"
        return subprocess.CompletedProcess(arguments, 0, text, "")


def looked(
    github: FakeGitHub, *names: str, ref: str = REF, folder: Path = Path("kept")
) -> tuple[Proof, list[tuple[int, str, Path]]]:
    taken: list[tuple[int, str, Path]] = []

    def download(run: int, name: str, target: Path) -> None:
        taken.append((run, name, target))

    proof = look(
        Api(github), REPO, MAIN, ref, CHECK, "main", names, folder, download, NOW
    )
    return proof, taken


def test_a_merge_of_the_very_files_that_passed_repeats_nothing() -> None:
    proof, taken = looked(FakeGitHub(), "coverage")
    assert proof.passed
    assert proof.text == (
        "check (python) is not repeated: it passed for the very files of ccccccc in the "
        "run of #7, https://github.com/Dennis-Otto/demo/actions/runs/52"
    )
    assert taken == [(52, "coverage", Path("kept/coverage"))]
    assert outputs(proof) == "passed=true\ncoverage=true\n"


def with_commit(**changes: Any) -> dict[str, Any]:
    return {COMMIT: FakeGitHub().answers[COMMIT] | changes}


def with_runs_of_main(*runs: tuple[str, str]) -> dict[str, Any]:
    listed = [
        {"id": 40 + place, "event": event, "conclusion": conclusion}
        for place, (event, conclusion) in enumerate(runs)
    ]
    return {OF_MAIN: {"workflow_runs": listed}}


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        # A push of a person past the rules, and the first commit of a repository.
        ({MADE_BY: []}, "no single pull request made it"),
        ({MADE_BY: None}, "no single pull request made it"),
        ({MADE_BY: [a_pull(merged_at=None)]}, "no single pull request made it"),
        ({MADE_BY: [a_pull(), a_pull(number=8)]}, "no single pull request made it"),
        (with_commit(parents=[]), "it has no single parent"),
        (with_commit(parents=[{"sha": BEFORE}, {"sha": HEAD}]), "it has no single"),
        # Other files than those that the checks saw.
        ({LAST: {"tree": {"sha": "8" * 40}}}, "are not those of the last commit of #7"),
        ({LAST: {}}, "are not those of the last commit of #7"),
        ({COMPARED: {"behind_by": 1}}, "#7 was not up to date when it merged"),
        ({COMPARED: {}}, "#7 was not up to date when it merged"),
        (
            {OTHERS: [a_pull(), a_pull(number=8, merged_at=None)]},
            "another pull request has the last commit of #7 too",
        ),
        ({EVENTS: [{"event": "base_ref_changed"}]}, "#7 had another base before"),
        # The check of the pull request didn't pass.
        ({RUNS: {"workflow_runs": []}}, "has no run of this workflow"),
        ({JOBS: {"jobs": []}}, "check (python) of its pull request is not listed"),
        ({JOBS: {"jobs": [a_job(conclusion="failure")]}}, "pull request is failure"),
        ({JOBS: {"jobs": [a_job(conclusion="skipped")]}}, "pull request is skipped"),
        ({JOBS: {"jobs": [a_job(conclusion="cancelled")]}}, "request is cancelled"),
        ({JOBS: {"jobs": [a_job(conclusion=None)]}}, "pull request is None"),
        (
            {JOBS: {"jobs": [a_job() | {"completed_at": "2026-12-16T11:59:59Z"}]}},
            "check (python) of its pull request is older than 7 days",
        ),
        # The last run of main found something, such as a new rule of a tool.
        (
            with_runs_of_main(("push", "cancelled"), ("schedule", "failure")),
            "the last run of this workflow on main didn't pass",
        ),
        (with_runs_of_main(("push", "timed_out")), "on main didn't pass"),
        # A report that main had and that wouldn't come along.
        ({kept(52): artifacts()}, "its pull request has no artifact coverage any more"),
        (
            {kept(52): artifacts("coverage", expired=True)},
            "its pull request has no artifact coverage any more",
        ),
        # Answers that prove nothing.
        ({COMMIT: 502}, "GitHub gave no answer"),
        ({EVENTS: 404}, "GitHub gave no answer"),
        ({JOBS: {"jobs": [a_job() | {"completed_at": "?"}]}}, "GitHub gave no answer"),
        ({RUNS: {"workflow_runs": [{}]}}, "GitHub gave no answer"),
    ],
)
def test_in_any_doubt_the_check_runs(
    changes: dict[str, Any], why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("blueprint.github.sleep", lambda _: None)
    proof, taken = looked(FakeGitHub(**changes), "coverage")
    assert not proof.passed
    assert proof.text.startswith("check (python) runs for ccccccc")
    assert why in proof.text
    assert taken == []
    assert outputs(proof) == "passed=false\n"


def test_the_first_run_of_main_and_a_project_without_a_report_repeat_nothing() -> None:
    github = FakeGitHub(**with_runs_of_main(("push", "cancelled")))
    github.answers[kept(52)] = artifacts()
    proof, taken = looked(github, "coverage")
    assert proof.passed
    assert taken == []
    # Without artifacts to hand on, nobody asks for them.
    github = FakeGitHub()
    assert looked(github)[0].passed
    assert not [path for path in github.asked if "artifacts" in path]


@pytest.mark.parametrize(
    "name",
    [
        "requirements-dev.txt",
        "stacks/docs/requirements-docs.txt",
        "package-lock.json",
        "composer.lock",
        "uv.lock",
        ".python-version",
        ".nvmrc",
        ".php-cs-fixer.dist.php",
        ".github/workflows/ci.yml",
    ],
)
def test_a_change_of_what_a_cache_goes_by_runs_on_main(name: str) -> None:
    for each in ({"filename": name}, {"filename": "x", "previous_filename": name}):
        github = FakeGitHub(**with_commit(files=[*files("README.md"), each]))
        proof, _ = looked(github)
        assert not proof.passed
        assert f"it changes {name}, so this run fills the caches" in proof.text


def test_another_workflow_fills_no_cache_of_this_one() -> None:
    github = FakeGitHub(**with_commit(files=files(".github/workflows/lint.yml")))
    assert looked(github)[0].passed


def test_a_commit_with_more_files_than_github_lists_runs() -> None:
    many = files(*(f"docs/{number}.md" for number in range(300)))
    proof, _ = looked(FakeGitHub(**with_commit(files=many)))
    assert "it changes 300 files or more" in proof.text


@pytest.mark.parametrize("ref", ["", "o/r/.github/workflows/ci.yml"])
def test_a_run_that_names_no_workflow_proves_nothing(ref: str) -> None:
    github = FakeGitHub()
    proof, _ = looked(github, ref=ref)
    assert not proof.passed
    assert f"{ref or 'nothing'} names no workflow" in proof.text
    assert github.asked == []


def test_a_report_that_does_not_come_has_the_check_run() -> None:
    def fails(_run: int, _name: str, _target: Path) -> None:
        raise GitHubError(0, "no answer")

    proof = look(
        Api(FakeGitHub()),
        REPO,
        MAIN,
        REF,
        CHECK,
        "main",
        ["coverage"],
        Path("kept"),
        fails,
        NOW,
    )
    assert not proof.passed
    assert outputs(proof) == "passed=false\n"


def test_the_command_writes_the_answer_for_the_jobs_after_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "output"
    command = ["--repo", REPO, "same-files", "--sha", MAIN, "--branch", "main"]
    command += ["--workflow", REF, "--check", CHECK, "--artifacts", ""]
    command += ["--folder", str(tmp_path / "kept"), "--output", str(output)]
    # The check of the fake is of a day in December 2026.
    github = FakeGitHub()
    ended = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    github.answers[JOBS] = {"jobs": [a_job() | {"completed_at": ended}]}
    assert cli.main(command, Api(github), tmp_path) == 0
    assert output.read_text(encoding="utf-8") == "passed=true\n"
    assert "is not repeated" in capsys.readouterr().out


# The workflows.

CHECKS = [
    *sorted(path.name for path in (ROOT / ".github/workflows").glob("ci-*.yml")),
    "windows.yml",
]


@pytest.mark.parametrize("name", CHECKS)
def test_every_check_that_runs_on_main_looks_first(name: str) -> None:
    workflow = workflow_steps.workflow(name)
    found = job_in(workflow, "same-files")
    check = job_in(workflow, "check")
    # Only after a push: a pull request, the schedule and a run by hand always run.
    guard = " && github.repository != 'Dennis-Otto/repo-blueprint'"
    assert condition_of(found).removesuffix(guard) == "github.event_name == 'push'"
    assert found["uses"] == "./.github/workflows/same-files.yml"
    assert found["with"]["check"] == check["name"]
    # It reads, and writes nothing.
    assert set(found["permissions"].values()) == {"read"}
    assert "secrets" not in found
    # Whatever becomes of the look, only its yes leaves the check out: without
    # !cancelled(), a look that was skipped would skip the check as well.
    assert check["needs"] == "same-files"
    condition = condition_of(check).replace(guard, "")
    assert condition == (
        "${{ !cancelled() && needs.same-files.outputs.passed != 'true' }}"
    )
    # What the check keeps for others is what the look hands on.
    names = {
        step["with"]["name"]
        for step in check["steps"]
        if "actions/upload-artifact@" in str(step.get("uses"))
    }
    handed_on = set(str(found["with"].get("artifacts", "")).split())
    assert handed_on == names - {"fixes-check"}
    # Every cache goes by a file whose change runs the check on main.
    keyed = re.findall(r"hashFiles\(([^)]*)\)", json.dumps(check["steps"]))
    patterns = {
        pattern
        for group in keyed
        if "requirements" in group or "lock" in group
        for pattern in re.findall(r"'([^']+)'", group)
    }
    for pattern in patterns:
        assert pattern.rpartition("/")[2] in CACHED, pattern


def test_the_look_hands_on_each_report_or_has_the_check_run() -> None:
    found = workflow_steps.job("same-files.yml", "look")
    steps = {
        str(step["with"]["name"]): step
        for step in found["steps"]
        if "actions/upload-artifact@" in str(step.get("uses"))
    }
    asked = {
        name
        for each in CHECKS
        for name in str(
            workflow_steps.job(each, "same-files")["with"].get("artifacts", "")
        ).split()
    }
    assert set(steps) == asked
    for name, step in steps.items():
        assert condition_of(step) == f"steps.look.outputs.{name} == 'true'"
        assert step["continue-on-error"] is True
        assert f"steps.{step['id']}.outcome != 'failure'" in found["outputs"]["passed"]
    assert set(found["permissions"].values()) == {"read"}


def test_the_look_runs_the_tool_with_what_the_run_is(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "same-files.yml",
        "look",
        "Find whether the pull request passed the very same files",
        env={
            "GH_TOKEN": "job-token",
            "CHECK": CHECK,
            "ARTIFACTS": "coverage psalm-taint",
            "GITHUB_SHA": MAIN,
            "GITHUB_REF_NAME": "main",
            "GITHUB_WORKFLOW_REF": REF,
        },
        stubs={"python3": workflow_steps.recording("python3", 'echo "The reason."')},
        files={".github/blueprint.py": ""},
    )
    assert done.returncode == 0, done.stderr
    [call] = done.stubbed
    assert f"same-files --sha {MAIN} --branch main --workflow {REF}" in call
    assert "--check check (python) --artifacts coverage psalm-taint" in call
    assert done.summary == "The reason.\n"


def test_the_taint_report_of_main_comes_from_either_run() -> None:
    report = workflow_steps.job("ci-php.yml", "taint-report")
    assert report["needs"] == ["same-files", "check"]
    assert (
        "(needs.check.outputs.taint == 'success' || "
        "needs.same-files.outputs.psalm-taint == 'true')" in condition_of(report)
    )
    step = step_in(report, "Take the report of the taint analysis")
    assert step["with"]["name"] == "psalm-taint"
