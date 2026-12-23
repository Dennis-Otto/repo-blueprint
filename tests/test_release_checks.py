"""Tests of the decision whether the checks of the release pull request run now or wait
until the release is about to merge (decision 1472), against a simulated GitHub."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import workflow_steps
from shared import ROOT

from blueprint import cli
from blueprint.branches import NO_RUNS, checks_wait
from blueprint.github import Api
from blueprint.release_checks import (
    ALWAYS_REPORTED,
    CONTEXT,
    DOCS,
    NO_PULL,
    WHY,
    decide,
    explain,
)

REPO = "Dennis-Otto/demo"
APP = "demo-release[bot]"
PULLS = f"repos/{REPO}/pulls?state=open&per_page=100&page=1"
RULES = f"repos/{REPO}/rules/branches/main?per_page=100"
HEAD = "a1" * 20
COMMIT = f"repos/{REPO}/git/commits/{HEAD}"
REF = f"repos/{REPO}/git/ref/heads/release-please--branches--main"
STATUS = f"repos/{REPO}/commits/{HEAD}/status?per_page=100"
STATUSES = f"repos/{REPO}/statuses/{HEAD}"


def a_pull(**changes: Any) -> dict[str, Any]:
    head = {
        "ref": "release-please--branches--main",
        "sha": HEAD,
        "repo": {"full_name": REPO},
    }
    return {"number": 21, "head": head, "auto_merge": None} | changes


def rules(*checks: str) -> list[dict[str, Any]]:
    return [
        {"type": "deletion"},
        {
            "type": "required_status_checks",
            "parameters": {
                "required_status_checks": [{"context": name} for name in checks]
            },
        },
    ]


class FakeGitHub:
    """The answers by path: data, or a number for the status of an error."""

    def __init__(self, **changes: Any) -> None:
        self.answers: dict[str, Any] = {
            PULLS: [a_pull()],
            f"repos/{REPO}": {"default_branch": "main"},
            RULES: rules("check (python)", "conventional title"),
            COMMIT: {"message": f"chore: write the changelog of 1.1.0\n\n{NO_RUNS}"},
            REF: {"object": {"sha": HEAD}},
            STATUS: {"statuses": []},
            STATUSES: {},
            "graphql": {
                "data": {"repository": {"squashMergeCommitMessage": "PR_BODY"}}
            },
        } | changes
        self.posted: list[tuple[str, Any]] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        path = arguments[4]
        if body is not None and path != "graphql":
            self.posted.append((path, json.loads(body)))
        data = self.answers[path]
        code = data if isinstance(data, int) else 200
        shown = {"message": "simulated"} if isinstance(data, int) else data
        text = f"HTTP/2.0 {code} X\r\nA: b\r\n\r\n{json.dumps(shown)}"
        return subprocess.CompletedProcess(arguments, 0 if code < 400 else 1, text, "")


def runs(
    github: FakeGitHub,
    event: str = "push",
    actor: str = APP,
    merge: str = "",
    merges: bool = False,
    asked: bool = False,
) -> tuple[bool, str]:
    verdict = decide(Api(github), REPO, event, actor, merge, merges, asked)
    return verdict.run, verdict.text


def test_the_checks_wait_after_a_merge_into_main() -> None:
    # A person who merged a pull request started this run as well, but no release.
    for actor in (APP, "Dennis-Otto"):
        for merge in ("", "maintainer", "daily"):
            run, text = runs(FakeGitHub(), actor=actor, merge=merge)
            assert not run
            assert text.startswith("The checks of #21 wait until it is about to merge")


@pytest.mark.parametrize(
    ("options", "said"),
    [
        # A release of dependency updates, the daily one, or the fix of a vulnerability.
        ({"merges": True}, "as the release merges once they pass"),
        ({"event": "schedule", "merge": "daily", "merges": True}, "as the release"),
        # A person who starts the release bot wants to see the release now.
        ({"event": "workflow_dispatch", "actor": "Dennis-Otto"}, "as a person started"),
        (
            {"event": "workflow_dispatch", "actor": "Dennis-Otto", "merge": "daily"},
            "as a person started",
        ),
        # Where a person merges the release, the daily run shows them whether it may.
        ({"event": "schedule", "merge": "maintainer"}, "in the daily run"),
        ({"event": "schedule"}, "in the daily run"),
        # bot health starts a daily run that GitHub missed.
        ({"event": "workflow_dispatch"}, "in the daily run"),
    ],
)
def test_the_checks_run_when_the_release_may_merge(
    options: dict[str, Any], said: str
) -> None:
    run, text = runs(FakeGitHub(), **options)
    assert run
    assert said in text


def test_an_app_asks_for_the_checks_for_somebody_who_wants_the_release() -> None:
    """Such as the pager, whose app may start a workflow but write no pull request."""
    options: dict[str, Any] = {
        "event": "workflow_dispatch",
        "actor": "pager[bot]",
        "merge": "daily",
    }
    run, _ = runs(FakeGitHub(), **options)
    assert not run
    run, text = runs(FakeGitHub(), asked=True, **options)
    assert run
    assert text == (
        "The checks of #21 run now, as pager[bot] asked for them with this run, which"
        " merges nothing."
    )
    # The release bot has the input, and hands it on.
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "WANTED: ${{ inputs.wanted }}" in workflow
    assert '--wanted "$WANTED"' in workflow


def test_a_run_that_asks_for_the_checks_merges_nothing() -> None:
    """Whoever starts it: a run by hand of a person, or a bot's where RELEASE_MERGE is
    daily, merges the release, and somebody who holds it back again has to find it held."""
    bot = workflow_steps.job("release.yml", "release-please")
    decides = workflow_steps.step_in(bot, "Decide whether the release merges itself")
    assert workflow_steps.condition_of(decides).endswith(" && !inputs.wanted")
    # Without that decision, nothing turns auto-merge on, and the checks still run.
    merges = [step for step in bot["steps"] if "gh pr merge" in str(step.get("run"))]
    assert [workflow_steps.condition_of(step) for step in merges] == [
        "steps.app.outputs.token != '' && steps.merge.outputs.merge == 'true'"
    ]
    checks = workflow_steps.step_in(
        bot, "Decide whether the checks of the release pull request run"
    )
    assert "inputs" not in workflow_steps.condition_of(checks)
    inputs = workflow_steps.workflow("release.yml")["on"]["workflow_dispatch"]["inputs"]
    assert inputs["wanted"]["type"] == "boolean"
    assert inputs["wanted"]["default"] is False
    run, text = runs(FakeGitHub(), event="workflow_dispatch", actor="me", asked=True)
    assert run
    assert text.endswith("which merges nothing.")


def test_nobody_asks_for_the_checks_of_a_release_that_isnt_there() -> None:
    github = FakeGitHub(**{PULLS: []})
    assert runs(github, event="workflow_dispatch", asked=True) == (True, NO_PULL)


@pytest.mark.parametrize("event", ["push", "schedule", "workflow_dispatch"])
def test_auto_merge_starts_the_checks_in_every_run(event: str) -> None:
    github = FakeGitHub(**{PULLS: [a_pull(auto_merge={"merge_method": "squash"})]})
    run, text = runs(github, event=event, merge="daily")
    assert run
    assert "as auto-merge is on for it" in text


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_a_daily_run_that_leaves_the_release_to_the_next_day_starts_no_check(
    event: str,
) -> None:
    # A release went out on that day already, so this one merges in the next daily run.
    run, _ = runs(FakeGitHub(), event=event, merge="daily")
    assert not run


@pytest.mark.parametrize(
    "required",
    [
        [],
        rules(),
        # These report whatever the commit says, so they would let it merge.
        rules("conventional title"),
        rules(*ALWAYS_REPORTED),
    ],
)
def test_the_checks_run_at_once_where_no_rule_asks_for_them(
    required: list[dict[str, Any]],
) -> None:
    run, text = runs(FakeGitHub(**{RULES: required}))
    assert run
    assert "no rule of main would keep it from merging without them" in text


def test_the_checks_run_when_github_does_not_say_whether_they_are_required() -> None:
    # Such as a private repository without a plan with rulesets.
    run, text = runs(FakeGitHub(**{RULES: 403}))
    assert run
    assert "GitHub didn't say whether the rules of main require them" in text
    assert "simulated" in text


def test_the_words_that_start_no_run_must_not_reach_main() -> None:
    # They would start no workflow for the merge of the release, not even Release.
    setting = {"repository": {"squashMergeCommitMessage": "COMMIT_MESSAGES"}}
    github = FakeGitHub(graphql={"data": setting})
    for merges in (True, False):
        verdict = decide(Api(github), REPO, "push", APP, "", merges)
        assert verdict.run is merges
        assert "Set it to PR_BODY" in verdict.warning
    # Without an answer, the settings as code count, which set PR_BODY.
    for answer in ({"data": {"repository": None}}, 403):
        verdict = decide(Api(FakeGitHub(graphql=answer)), REPO, "push", APP, "", False)
        assert not verdict.run
        assert not verdict.warning
    assert not decide(Api(FakeGitHub()), REPO, "push", APP, "", False).warning


def test_only_the_pull_request_of_the_release_bot_counts() -> None:
    other = a_pull(head={"ref": "fix/x", "sha": HEAD, "repo": {"full_name": REPO}})
    fork = a_pull()
    fork["head"] = fork["head"] | {"repo": {"full_name": "someone/demo"}}
    gone = a_pull()
    gone["head"] = gone["head"] | {"repo": None}
    github = FakeGitHub(**{PULLS: [other, fork, gone]})
    assert runs(github) == (True, NO_PULL)
    assert explain(Api(github), REPO) == NO_PULL


def test_the_head_says_why_its_checks_wait_once() -> None:
    github = FakeGitHub()
    assert explain(Api(github), REPO).startswith("#21 says why its checks wait")
    assert github.posted == [
        (
            STATUSES,
            {
                "state": "pending",
                "context": CONTEXT,
                "description": WHY,
                "target_url": DOCS,
            },
        )
    ]
    github.answers[STATUS] = {"statuses": [{"context": "x"}, {"context": CONTEXT}]}
    assert "says already" in explain(Api(github), REPO)
    assert len(github.posted) == 1


def test_the_row_comes_on_the_commit_that_the_bot_pushed_a_moment_ago() -> None:
    # In the first release pull request under decision 1472, #1477, GitHub's list still
    # named the commit of release-please three seconds after that of the changelog.
    listed = a_pull()
    listed["head"] = listed["head"] | {"sha": "b2" * 20}
    github = FakeGitHub(**{PULLS: [listed]})
    explain(Api(github), REPO)
    assert [path for path, _ in github.posted] == [STATUSES]


def test_a_branch_that_github_does_not_know_leaves_the_row_to_the_list() -> None:
    github = FakeGitHub(**{REF: 404})
    explain(Api(github), REPO)
    assert [path for path, _ in github.posted] == [STATUSES]


@pytest.mark.parametrize("commit", [{"message": "chore: release 1.1.0"}, {}])
def test_a_head_whose_checks_run_gets_no_status(commit: dict[str, str]) -> None:
    github = FakeGitHub(**{COMMIT: commit})
    assert explain(Api(github), REPO) == "The checks of #21 don't wait."
    assert github.posted == []


def test_the_status_fits_what_github_takes_and_leads_to_the_documentation() -> None:
    assert len(WHY) <= 140
    page, _, anchor = DOCS.partition("#")
    assert page == "https://dennis-otto.github.io/repo-blueprint/features/releases/"
    text = (ROOT / "docs/features/releases.md").read_text(encoding="utf-8")
    headings = re.findall(r"^#+ (.+)$", text, re.M)
    slugs = [
        re.sub(r"[^\w -]", "", each).lower().replace(" ", "-") for each in headings
    ]
    assert anchor in slugs


def test_the_command_writes_the_answer_for_the_steps_after_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "output"
    output.write_text("before=1\n", encoding="utf-8")
    command = ["--repo", REPO, "release", "checks", "--event", "push"]
    command += ["--merges", "", "--output", str(output)]
    assert cli.main(command, Api(FakeGitHub()), tmp_path) == 0
    assert output.read_text(encoding="utf-8") == "before=1\nrun=false\n"
    assert capsys.readouterr().out.startswith("The checks of #21 wait")

    setting = {"repository": {"squashMergeCommitMessage": "COMMIT_MESSAGES"}}
    command[command.index("--merges") + 1] = "true"
    github = FakeGitHub(graphql={"data": setting})
    assert cli.main(command, Api(github), tmp_path) == 0
    assert output.read_text(encoding="utf-8") == "before=1\nrun=false\nrun=true\n"
    assert capsys.readouterr().out.startswith("::warning title=Release::The setting")

    assert cli.main(["--repo", REPO, "release", "waiting"], Api(github)) == 0
    assert "says why its checks wait" in capsys.readouterr().out


def test_the_checks_that_always_report_are_those_of_pull_request_target() -> None:
    # GitHub starts them whatever the commit says, so a rule that requires them alone
    # keeps nothing from merging; no other check may be in the list.
    names = set()
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        workflow = workflow_steps.workflow(path.name)
        if "pull_request_target" in (workflow.get("on") or {}):
            names |= {str(job.get("name")) for job in workflow["jobs"].values()}
    assert names >= ALWAYS_REPORTED
    required = re.search(
        r"^required_checks = \[(.*?)^\]",
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8"),
        re.M | re.S,
    )
    assert required
    listed = set(re.findall(r'^  "([^"]+)"', required[1], re.M))
    assert listed & names <= ALWAYS_REPORTED
    assert listed - ALWAYS_REPORTED


@pytest.mark.parametrize(
    "path", ["release-please-config.json", "template/release-please-config.json.jinja"]
)
def test_the_commit_of_release_please_starts_no_check(path: str) -> None:
    # The commit of the changelog follows it within seconds, and starts them or not. Its
    # sign-off is the one text of its message that the config sets beside the title,
    # which would bring the words to main with the squash commit.
    text = (ROOT / path).read_text(encoding="utf-8")
    [signoff] = re.findall(r'^  "signoff": "(.+)",$', text, re.M)
    assert checks_wait(f"chore: release 1.1.0\n\nSigned-off-by: {signoff}")
    # release-please takes a name and an address alone.
    assert re.fullmatch(r"[^<]+<[^>]+>", signoff)
    # No other text of the config has them: the title and the header of the pull request
    # become the message of the squash commit on main.
    assert text.count(NO_RUNS) == 1
