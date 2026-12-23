"""Tests of the look whether what follows a release ran, blueprint/after_release.py,
against a simulated GitHub."""

from __future__ import annotations

import base64
import json
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from shared import ROOT

from blueprint import after_release, cli
from blueprint.after_release import KEY, look
from blueprint.bot_health import LABEL, MARKER, TOKEN
from blueprint.github import Api, GitHubError

REPO = "Dennis-Otto/demo"
TAG = "v1.37.0"
PUBLISHED = "2026-12-23T15:00:00Z"
NOW = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)
VERIFIED_AT = "2026-12-23T15:02:00Z"


def run(
    event: str = "repository_dispatch",
    conclusion: str | None = "success",
    actor: str = TOKEN,
    created: str = VERIFIED_AT,
) -> dict[str, Any]:
    return {
        "event": event,
        "conclusion": conclusion,
        "actor": {"login": actor},
        "created_at": created,
    }


class GitHub:
    """The last release of a repository, the runs of each workflow since and the issues of
    the bot."""

    def __init__(self, **runs: list[dict[str, Any]]) -> None:
        self.release: dict[str, Any] | None = {
            "tag_name": TAG,
            "published_at": PUBLISHED,
            "author": {"login": "demo-release[bot]"},
        }
        self.runs = {f"{name}.yml": found for name, found in runs.items()}
        self.verifies = "WORKFLOW: rollout.yml or publish-store.yml"
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: list[str] = []
        self.started: list[tuple[str, dict[str, str]]] = []
        self.refused = False

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        method, path = arguments[3], arguments[4].removeprefix(f"repos/{REPO}")
        status, data = self.answer(method, path, json.loads(body) if body else None)
        text = "" if data is None else json.dumps(data)
        return subprocess.CompletedProcess(
            arguments,
            int(status >= 400),
            f"HTTP/2.0 {status} X\r\nA: b\r\n\r\n{text}",
            "",
        )

    def answer(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        name = path.split("/")[3] if path.startswith("/actions/workflows/") else ""
        if name and method == "POST":
            if self.refused:
                return 403, {"message": "refused"}
            self.started.append((name, body["inputs"]))
            assert body["ref"] == "main"
            return 204, None
        if name:
            return 200, {"workflow_runs": self.runs.get(name, [])}
        if method == "GET":
            return self.read(path)
        if path == "/issues":
            self.issues[len(self.issues) + 1] = body
            return 201, {"number": len(self.issues)}
        number = int(path.split("/")[2])
        if path.endswith("/comments"):
            self.comments.append(body["body"])
        else:
            self.issues[number] |= body
        return 200, {}

    def read(self, path: str) -> tuple[int, Any]:
        if path == "/releases/latest":
            return (200, self.release) if self.release else (404, None)
        if path.startswith("/contents/.github/workflows/verify-release.yml"):
            assert path.endswith(f"?ref={TAG}")
            text = base64.b64encode(self.verifies.encode()).decode()
            return 200, {"content": text}
        if path.startswith("/issues?"):
            return 200, [
                {"number": number, **issue}
                for number, issue in self.issues.items()
                if issue.get("state") != "closed"
            ]
        return 200, {"default_branch": "main"}


def repository(tmp_path: Path, *workflows: str) -> Path:
    folder = tmp_path / ".github/workflows"
    folder.mkdir(parents=True, exist_ok=True)
    for name in workflows:
        (folder / name).write_text("on: push\n", encoding="utf-8")
    return tmp_path


def test_a_rollout_that_never_started_starts_and_gets_an_issue(tmp_path: Path) -> None:
    # v1.36.0 and v1.37.0: public and verified, and no Rollout, which nobody heard of.
    # The blueprint has the delivery to the store too, and only rolls out.
    root = repository(tmp_path, "rollout.yml", "publish-store.yml")
    github = GitHub(**{"verify-release": [run()]})

    said = look(Api(github), REPO, root, NOW)

    assert github.started == [("rollout.yml", {"tag": TAG})]
    assert said == (
        f"Rollout had no run after `{TAG}`, so the bot started it, and #1 says so."
    )
    [issue] = github.issues.values()
    assert issue["title"] == "What follows a release didn't start"
    assert LABEL in issue["labels"]
    assert f"The release `{TAG}` is public since 2026-12-23 15:00 UTC" in issue["body"]
    found = MARKER.search(issue["body"])
    assert found
    assert json.loads(found[1])["key"] == KEY

    # The bot starts it once: when it still has no run, a person has to look.
    said = look(Api(github), REPO, root, NOW)
    assert len(github.started) == 1
    assert said == (
        f"Rollout still has no run after `{TAG}`, though the bot started it: #1 is open."
    )

    # Once it ran, whatever became of it, the issue closes.
    github.runs["rollout.yml"] = [run("workflow_dispatch", "failure")]
    said = look(Api(github), REPO, root, NOW)
    assert said == f"Everything that follows `{TAG}` ran: closed #1."
    assert github.issues[1]["state"] == "closed"
    assert look(Api(github), REPO, root, NOW) == (
        f"Everything that follows `{TAG}` ran."
    )


@pytest.mark.parametrize(
    "verifications",
    [
        [],
        # The weekly one, one of a person and one of a release that somebody published
        # start nothing after them.
        [run("schedule", actor="someone")],
        [run("workflow_dispatch", actor="someone"), run("release", actor="someone")],
    ],
)
def test_a_release_that_nothing_verifies_gets_its_verification(
    tmp_path: Path, verifications: list[dict[str, Any]]
) -> None:
    github = GitHub(**{"verify-release": verifications})

    said = look(Api(github), REPO, repository(tmp_path), NOW)

    # As the release workflow starts it, so that everything after it starts too.
    assert github.started == [
        ("verify-release.yml", {"tag": TAG, "released": "release"})
    ]
    assert said.startswith("Release verification had no run")


def test_an_extension_reaches_the_store(tmp_path: Path) -> None:
    root = repository(tmp_path, "publish-store.yml")
    # A Rollout that its condition skipped is none.
    github = GitHub(
        **{
            "verify-release": [run()],
            "publish-store": [run("workflow_run", "skipped")],
        }
    )

    look(Api(github), REPO, root, NOW)

    assert github.started == [("publish-store.yml", {})]


@pytest.mark.parametrize("conclusion", ["failure", None])
def test_a_verification_that_failed_or_runs_is_no_broken_chain(
    tmp_path: Path, conclusion: str | None
) -> None:
    root = repository(tmp_path, "rollout.yml")
    github = GitHub(**{"verify-release": [run(conclusion=conclusion)]})

    said = look(Api(github), REPO, root, NOW)

    assert said == (
        f"Everything that follows `{TAG}` waits for its verification to pass."
    )
    assert (github.started, github.issues) == ([], {})


def test_a_repository_where_nothing_follows_the_verification(tmp_path: Path) -> None:
    github = GitHub(**{"verify-release": [run()]})

    said = look(Api(github), REPO, repository(tmp_path), NOW)

    assert said == f"Everything that follows `{TAG}` ran."
    assert github.started == []


@pytest.mark.parametrize(
    "change",
    [
        {"release": None},
        # A release that a person published starts its verification alone.
        {"release": {"tag_name": TAG, "published_at": PUBLISHED, "author": None}},
        # One of the last two hours may still wait for a runner, and one of the week
        # before is no news.
        {"now": datetime(2026, 12, 23, 16, 59, tzinfo=UTC)},
        {"now": datetime(2026, 12, 26, 15, 1, tzinfo=UTC)},
        # One of a blueprint up to 1.37.0, whose verification only named the store.
        {"verifies": "# publish-store.yml uploads this zip to the Chrome Web Store"},
    ],
)
def test_a_release_that_starts_nothing_by_itself_is_left_alone(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    github = GitHub()
    now = change.pop("now", NOW)
    for name, value in change.items():
        setattr(github, name, value)

    assert look(Api(github), REPO, repository(tmp_path, "rollout.yml"), now) == ""
    assert (github.started, github.issues) == ([], {})


def test_the_next_release_that_waits_in_vain_is_named_in_the_open_issue(
    tmp_path: Path,
) -> None:
    root = repository(tmp_path, "rollout.yml")
    github = GitHub(**{"verify-release": [run()]})
    look(Api(github), REPO, root, NOW)
    github.issues[1]["body"] = github.issues[1]["body"].replace(TAG, "v1.36.0")

    look(Api(github), REPO, root, NOW)

    assert len(github.started) == 2
    assert list(github.issues) == [1]
    assert TAG in github.issues[1]["body"]
    assert github.comments == [
        f"Rollout had no run after `{TAG}` either; the bot starts it."
    ]


def test_a_start_that_github_refuses_leaves_the_issue(tmp_path: Path) -> None:
    root = repository(tmp_path, "rollout.yml")
    github = GitHub(**{"verify-release": [run()]})
    github.refused = True
    assert github.release
    earlier = datetime.now(UTC) - timedelta(hours=3)
    github.release["published_at"] = f"{earlier:%Y-%m-%dT%H:%M:%SZ}"

    code = cli.main(
        ["--repo", REPO, "bot-health", "after-release"], api=Api(github), root=root
    )

    # The run turns red, and the issue is there already.
    assert code == 2
    assert list(github.issues) == [1]


def test_the_command_says_when_there_is_nothing_to_look_at(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github = GitHub()
    github.release = None

    code = cli.main(
        ["--repo", REPO, "bot-health", "after-release"],
        api=Api(github),
        root=repository(tmp_path),
    )

    assert code == 0
    assert capsys.readouterr().out == f"{cli.NO_RELEASE_TO_FOLLOW}\n"


@pytest.mark.parametrize(
    ("answer", "code", "said"),
    [
        (
            "Rollout had no run.",
            0,
            "#### What follows a release\n\nRollout had no run.\n",
        ),
        ("", 0, ""),
        (GitHubError(502, "Bad Gateway"), 0, "Couldn't look: "),
        (GitHubError(403, "refused"), 1, "Couldn't look: "),
    ],
)
def test_the_nightly_look_asks_too(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    answer: str | GitHubError,
    code: int,
    said: str,
) -> None:
    def looked(*_: object) -> str:
        if isinstance(answer, GitHubError):
            raise answer
        return answer

    monkeypatch.setattr(cli, "sweep", lambda *_, **__: ("### Bot health\n", True))
    monkeypatch.setattr(after_release, "look", looked)

    assert cli.main(["--repo", REPO, "bot-health", "sweep"], api=Api(GitHub())) == code

    out = capsys.readouterr().out
    assert out.startswith("### Bot health\n")
    assert ("#### What follows a release" in out) == bool(said)
    assert said in out


def test_the_verification_of_a_release_names_what_it_starts() -> None:
    # The look asks the file at the tag whether it starts what comes after it.
    text = (ROOT / ".github/workflows/verify-release.yml").read_text(encoding="utf-8")
    for follower in (after_release.ROLLOUT, after_release.STORE):
        assert follower.file in text
        assert (ROOT / ".github/workflows" / follower.file).is_file()
