"""Tests of the look for work of the bots after the checks against a simulated GitHub."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from workflow_steps import condition_of, step_in

from blueprint import cli
from blueprint.after_checks import look, outputs, summary
from blueprint.github import Api

REPO = "Dennis-Otto/demo"
SHA = f"{0xA1:040x}"
RUNS = f"repos/{REPO}/actions/runs?head_sha={SHA}&event=pull_request&per_page=100"
ALERTS = f"repos/{REPO}/code-scanning/alerts?state=open&pr=7&per_page=1"
WORKFLOW = """on:
  workflow_run:
    # The workflows of the checks, and the release.
    workflows: [CI (python), Lint, Release]
    types: [completed]
"""


def a_run(number: int, name: str = "Lint", conclusion: str = "failure") -> Any:
    status = "completed" if conclusion else "in_progress"
    return {"id": number, "name": name, "status": status, "conclusion": conclusion}


def kept(number: int) -> str:
    return f"repos/{REPO}/actions/runs/{number}/artifacts?per_page=100"


class FakeGitHub:
    """The answers by path: data, or a number for the status of an error."""

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        path = arguments[4]
        self.asked.append(path)
        data = self.answers[path]
        code = data if isinstance(data, int) else 200
        shown = {"message": "simulated"} if isinstance(data, int) else data
        text = f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{json.dumps(shown)}"
        return subprocess.CompletedProcess(arguments, 0 if code < 400 else 1, text, "")


def the_runs(*runs: Any) -> dict[str, Any]:
    return {"workflow_runs": list(runs)}


def fixes(*names: str) -> dict[str, Any]:
    return {"artifacts": [{"name": name} for name in names]}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / ".github/workflows/after-checks.yml"
    path.parent.mkdir(parents=True)
    path.write_text(WORKFLOW, encoding="utf-8")
    return tmp_path


def test_a_round_whose_checks_pass_has_no_work_and_costs_two_requests(
    root: Path,
) -> None:
    github = FakeGitHub(
        {RUNS: the_runs(a_run(1, conclusion="success"), a_run(2)), ALERTS: []}
        | {kept(2): fixes("coverage")}
    )
    assert look(Api(github), REPO, SHA, 7, None, root) == (
        {"fixes": False, "alerts": False},
        [],
    )
    github.answers[RUNS] = the_runs(a_run(1, conclusion="success"))
    github.asked.clear()
    look(Api(github), REPO, SHA, 7, None, root)
    assert github.asked == [RUNS, ALERTS]


def test_the_look_finds_the_fix_of_any_check_that_failed_whichever_ended_last(
    root: Path,
) -> None:
    github = FakeGitHub(
        {
            RUNS: the_runs(a_run(1), a_run(2, "CI (python)", "success")),
            kept(1): fixes("fixes-lint"),
            ALERTS: [{"number": 3}],
        }
    )
    assert look(Api(github), REPO, SHA, 7, None, root)[0] == {
        "fixes": True,
        "alerts": True,
    }


def test_the_run_that_failed_counts_before_the_list_of_github_says_so(
    root: Path,
) -> None:
    github = FakeGitHub(
        {RUNS: the_runs(a_run(1, conclusion="")), kept(1): fixes("fixes-lint")}
    )
    # A pull request from a fork names no number, and no alert of it is dismissed.
    assert look(Api(github), REPO, SHA, None, 1, root) == ({"fixes": True}, [])
    assert look(Api(github), REPO, SHA, None, None, root) == ({"fixes": False}, [])


def test_what_the_look_cannot_tell_it_leaves_out(tmp_path: Path, root: Path) -> None:
    github = FakeGitHub({RUNS: 403, ALERTS: 403})
    found, unknown = look(Api(github), REPO, SHA, 7, None, root)
    assert found == {}
    assert len(unknown) == 2
    said = summary(unknown)
    assert "couldn't tell whether a check kept a fix (" in said
    assert ") and whether an alert is open (" in said
    assert said.endswith("so their jobs start and look themselves.\n")
    # A repository without code scanning has no list of alerts at all.
    github = FakeGitHub({RUNS: the_runs(), ALERTS: 404})
    assert look(Api(github), REPO, SHA, 7, None, root) == ({"fixes": False}, [])
    # Without a list of the workflows, no run counts, and the fix bot says so itself.
    empty = tmp_path / "empty/.github/workflows"
    empty.mkdir(parents=True)
    (empty / "after-checks.yml").write_text("on: push\n", encoding="utf-8")
    github = FakeGitHub({ALERTS: []})
    found, unknown = look(Api(github), REPO, SHA, 7, None, empty.parent.parent)
    assert found == {"alerts": False}
    assert len(unknown) == 1


def test_the_answers_are_outputs_of_the_job(
    root: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert outputs({"fixes": True, "alerts": False}) == "fixes=true\nalerts=false\n"
    output = tmp_path / "output"
    github = FakeGitHub({RUNS: the_runs(), kept(9): fixes("fixes-x"), ALERTS: []})
    command = ["--repo", REPO, "coach", "look", SHA, "--output", str(output)]
    assert (
        cli.main([*command, "--pull", "7", "--failed", "9"], Api(github), root=root)
        == 0
    )
    assert output.read_text(encoding="utf-8") == "fixes=true\nalerts=false\n"
    assert capsys.readouterr().out == ""
    # The commit comes from the event: only one that is whole reaches an address.
    assert cli.main(["--repo", REPO, "coach", "look", "HEAD"], Api(github)) == 2
    assert "40 hex digits" in capsys.readouterr().err


def test_the_coach_looks_before_its_report_and_its_job_answers_the_others() -> None:
    coach = workflow_steps.job("after-checks.yml", "coach")
    # It reads alerts, and dismisses none.
    assert coach["permissions"]["security-events"] == "read"
    assert coach["outputs"] == {
        "fixes": "${{ steps.look.outputs.fixes }}",
        "alerts": "${{ steps.look.outputs.alerts }}",
    }
    step = step_in(coach, "Look what the other bots have to do")
    assert step["id"] == "look"
    assert step["env"]["FAILED"] == (
        "${{ github.event.workflow_run.conclusion == 'failure' &&"
        " github.event.workflow_run.id || '' }}"
    )
    # An error of the report leaves the answers in place.
    names = [each.get("name") for each in coach["steps"]]
    assert names.index(step["name"]) < names.index(
        "Keep the one report of the PR coach up to date"
    )
    findings = workflow_steps.job("after-checks.yml", "findings")
    assert findings["needs"] == "coach"
    # Only the answer that no alert is open skips the job: without one, as when a newer
    # end took the place of the coach and GitHub cancelled it, it starts after each scan
    # as before.
    assert condition_of(findings).startswith(
        "always() && needs.coach.outputs.alerts != 'false' && "
    )
