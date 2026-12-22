"""Tests of the bot that closes an issue whose every fix makes no release, against a
simulated GitHub (decision 1234)."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from blueprint import cli
from blueprint.github import Api
from blueprint.unreleased import (
    CONFIG,
    FIXED,
    PROJECT_CONFIG,
    PULLS,
    close_unreleased,
    doubts_the_fix,
    unreleased_type,
)

REPO = "Dennis-Otto/demo"
MERGED = "2026-11-30T10:00:00Z"
CLOSED = "2026-12-01T09:00:00Z"
REOPENED = "2026-12-01T10:00:00Z"
LATER = "2026-12-02T10:00:00Z"
OVERRIDE = "<!-- BEGIN_COMMIT_OVERRIDE\n{}\nEND_COMMIT_OVERRIDE -->"


def pull(
    number: int,
    message: str | None,
    *,
    state: str = "MERGED",
    merged: str | None = MERGED,
    base: str = "main",
    body: str = "Fixes #7",
    repo: str = REPO,
) -> dict[str, Any]:
    """A pull request that names the issue, as closedByPullRequestsReferences gives
    it; message is that of its merge commit, None without one."""
    return {
        "number": number,
        "state": state,
        "mergedAt": merged if state == "MERGED" else None,
        "baseRefName": base,
        "body": body,
        "repository": {"nameWithOwner": repo},
        "mergeCommit": None if message is None else {"message": message},
    }


def issue(
    pulls: Sequence[dict[str, Any]],
    *,
    state: str = "OPEN",
    reopened: str | None = None,
    closer: str | None = None,
    total: int | None = None,
) -> dict[str, Any]:
    """The answer of the query for one issue; reopened after a closing at CLOSED
    whose closer is of the type closer, None for one by a release or by hand."""
    events = (
        []
        if reopened is None
        else [
            {
                "__typename": "ClosedEvent",
                "createdAt": CLOSED,
                "closer": None if closer is None else {"__typename": closer},
            },
            {"__typename": "ReopenedEvent", "createdAt": reopened},
        ]
    )
    return {
        "repository": {
            "defaultBranchRef": {"name": "main"},
            "issue": {
                "state": state,
                "timelineItems": {"nodes": events},
                "closedByPullRequestsReferences": {
                    "totalCount": len(pulls) if total is None else total,
                    "nodes": list(pulls),
                },
            },
        }
    }


class FakeGitHub:
    """The parts of GitHub's API that the bot uses: the open issues with the label,
    the query of each, and the comment, the closing and the label of each."""

    def __init__(self, issues: dict[int, Any], listed: Sequence[Any] = ()) -> None:
        self.issues = issues
        self.listed = list(listed) or [{"number": number} for number in issues]
        self.changes: list[tuple[str, str, Any]] = []
        self.queries: list[str] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        if arguments[:2] == ["api", "graphql"]:
            query = arguments[3].removeprefix("query=")
            self.queries.append(query)
            found = re.search(r"issue\(number: (\d+)\)", query)
            assert found
            answer = self.issues[int(found[1])]
            if isinstance(answer, int):
                return subprocess.CompletedProcess(
                    arguments, 1, "", f"gh: Unprocessable (HTTP {answer})"
                )
            return subprocess.CompletedProcess(
                arguments, 0, json.dumps({"data": answer}), ""
            )
        if "--paginate" in arguments:
            assert arguments[-1] == (
                f"repos/{REPO}/issues?state=open&labels={FIXED}&per_page=100"
            )
            return subprocess.CompletedProcess(
                arguments, 0, json.dumps([self.listed]), ""
            )
        method, path = arguments[3], arguments[4]
        self.changes.append((method, path, json.loads(body) if body else None))
        return subprocess.CompletedProcess(
            arguments, 0, "HTTP/2.0 200 OK\r\n\r\n{}", ""
        )


def repository(root: Path, config: str = "true", project: str | None = None) -> Path:
    """A checkout whose issue assistant closes fixed issues with a release."""
    (root / CONFIG).parent.mkdir(parents=True)
    (root / CONFIG).write_text(
        f"[releases]\nclose_with_release = {config}\n", encoding="utf-8"
    )
    if project is not None:
        (root / PROJECT_CONFIG).write_text(project, encoding="utf-8")
    return root


def closing(number: int, line: str) -> list[tuple[str, str, Any]]:
    """What closes the issue: its line, the closing and the label taken off."""
    own = f"repos/{REPO}/issues/{number}"
    return [
        ("POST", f"{own}/comments", {"body": line}),
        ("PATCH", own, {"state": "closed", "state_reason": "completed"}),
        ("DELETE", f"{own}/labels/{FIXED}", None),
    ]


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("docs: the guide (#5)", "docs"),
        ("chore: tidy (#5)\n\nSigned-off-by: A <a@example.com>", "chore"),
        ("chore(deps): update ruff (#5)", "chore"),
        ("build: a newer image (#5)", "build"),
        ("build(deps-dev): bump vitest (#5)", "build"),
        ("test: the case of #7 (#5)", "test"),
        ("test(e2e): the case (#5)", "test"),
        ("ci: a faster job (#5)", "ci"),
        ("refactor: the parser (#5)", "refactor"),
        ("style: the quotes (#5)", "style"),
        # A line of the description, wrapped in the merge commit, that starts with
        # a word and a colon reads as a commit of a type that makes no release.
        (
            "build(deps-dev): Psalm 7.24 reads the arguments as strings (#5)\n\n"
            "the plugin stays on. No changelog\nfragment: no user sees a change.",
            "build",
        ),
        ("docs: the guide (#5)\n\nnote: x", "docs"),
        ("docs: the guide (#5)\n\nchore: tidy", "docs"),
    ],
)
def test_an_issue_whose_fix_makes_no_release_closes(
    tmp_path: Path, message: str, kind: str
) -> None:
    github = FakeGitHub({7: issue([pull(5, message)])})

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    line = (
        f"#5 is the whole fix and is on `main`. A `{kind}` change makes no release, "
        "so this issue closes now."
    )
    assert github.changes == closing(7, line)
    assert outcome.closed == [7]
    assert outcome.summary == [f"- Closed #7: {line}"]
    assert outcome.warnings == []


@pytest.mark.parametrize(
    ("pulls", "why"),
    [
        ([pull(5, "feat: a dark mode (#5)")], "waits for the release of #5"),
        ([pull(5, "fix: the crash (#5)")], "waits for the release of #5"),
        ([pull(5, "perf: faster (#5)")], "waits for the release of #5"),
        ([pull(5, "revert: the dark mode (#5)")], "waits for the release of #5"),
        ([pull(5, "docs!: the guide moves (#5)")], "waits for the release of #5"),
        (
            [pull(5, "chore: tidy (#5)\n\nBREAKING CHANGE: the old setting is gone")],
            "waits for the release of #5",
        ),
        (
            [pull(5, "chore: tidy (#5)\n\nRelease-As: 2.0.0")],
            "waits for the release of #5",
        ),
        (
            [
                pull(
                    5,
                    "docs: the guide (#5)",
                    body="Fixes #7\n\n" + OVERRIDE.format("fix: the crash"),
                )
            ],
            "waits for the release of #5",
        ),
        (
            [
                pull(
                    5,
                    "docs: the guide (#5)",
                    body="Fixes #7\n\n"
                    + OVERRIDE.format("docs: the guide\nfeat: more"),
                )
            ],
            "waits for the release of #5",
        ),
        (
            # A description that only names the mark has no override: the release bot
            # writes one with the title, which the message of the commit has.
            [
                pull(
                    5,
                    "fix: the crash (#5)",
                    body="Fixes #7\n\nIt reads the `BEGIN_COMMIT_OVERRIDE` block.",
                )
            ],
            "waits for the release of #5",
        ),
        (
            [pull(5, "docs: the guide (#5)\n\nfix: the crash")],
            "waits for the release of #5",
        ),
        (
            [pull(5, "docs: the guide (#5)\n\nfeat!: more")],
            "waits for the release of #5",
        ),
        ([pull(5, "Update the guide (#5)")], "waits for the release of #5"),
        ([pull(5, "Docs: the guide (#5)")], "waits for the release of #5"),
        ([pull(5, None)], "waits for the release of #5"),
        (
            [pull(5, "docs: the guide (#5)"), pull(6, "fix: the crash (#6)")],
            "waits for the release of #6",
        ),
        ([], "has no merged fix that still counts"),
        (
            [pull(5, "docs: the guide (#5)", repo="Dennis-Otto/other")],
            "has no merged fix that still counts",
        ),
        (
            [pull(5, "docs: the guide (#5)", base="beta")],
            "has no merged fix that still counts",
        ),
        (
            [pull(5, "docs: the guide (#5)", state="CLOSED")],
            "has no merged fix that still counts",
        ),
        (
            [pull(5, "docs: a part (#5)", body="This doesn't fix #7 yet.")],
            "is named by #5 after words that may deny the fix",
        ),
        (
            [pull(5, "docs: a part (#5)", body="Partly fixes Dennis-Otto/demo#7")],
            "is named by #5 after words that may deny the fix",
        ),
        (
            [pull(5, "docs: the guide (#5)"), pull(6, "docs: more (#6)", state="OPEN")],
            "waits for #6, which is open",
        ),
    ],
)
def test_an_issue_that_a_release_may_still_fix_waits(
    tmp_path: Path, pulls: list[dict[str, Any]], why: str
) -> None:
    github = FakeGitHub({7: issue(pulls)})

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    assert github.changes == []
    assert outcome.summary == [f"- #7 {why}."]
    assert outcome.closed == []


def test_only_the_fixes_since_the_last_reopening_count(tmp_path: Path) -> None:
    older = pull(5, "fix: the crash (#5)", merged=MERGED)
    newer = pull(6, "docs: the workaround (#6)", merged=LATER)
    github = FakeGitHub(
        {
            # An older releasable fix that didn't help, and no new one: it waits.
            7: issue([older], reopened=REOPENED),
            # The new fix after the reopening is a docs change: it closes.
            8: issue([older, newer], reopened=REOPENED),
        }
    )

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    line = (
        "#6 is the whole fix and is on `main`. A `docs` change makes no release, "
        "so this issue closes now."
    )
    assert github.changes == closing(8, line)
    assert outcome.summary == [
        "- #7 has no merged fix that still counts.",
        f"- Closed #8: {line}",
    ]


def test_a_reopening_after_github_closed_at_the_merge_keeps_the_fix(
    tmp_path: Path,
) -> None:
    fix = pull(5, "docs: the guide (#5)", merged=MERGED)
    github = FakeGitHub({7: issue([fix], reopened=REOPENED, closer="PullRequest")})

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    assert outcome.closed == [7]


def test_several_fixes_of_types_without_a_release_close_together(
    tmp_path: Path,
) -> None:
    github = FakeGitHub(
        {
            7: issue(
                [
                    pull(5, "docs: the guide (#5)"),
                    pull(6, "chore: tidy (#6)"),
                    pull(8, "docs: more (#8)"),
                ]
            )
        }
    )

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    assert outcome.summary == [
        "- Closed #7: #5 and #6 and #8 are the whole fix and are on `main`. `docs` "
        "and `chore` changes make no release, so this issue closes now."
    ]


def test_an_issue_with_more_fixes_than_one_query_reads_waits(tmp_path: Path) -> None:
    github = FakeGitHub({7: issue([pull(5, "docs: x (#5)")], total=PULLS + 1)})

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path))

    assert github.changes == []
    assert outcome.summary == [f"- #7 has more than {PULLS} fixing pull requests."]


def test_a_closed_issue_and_a_dry_run_write_nothing(tmp_path: Path) -> None:
    github = FakeGitHub(
        {
            # Closed between the list and its query.
            7: issue([pull(5, "docs: the guide (#5)")], state="CLOSED"),
            8: issue([pull(6, "docs: the guide (#6)")]),
        },
        # A pull request with the label is no issue.
        listed=[{"number": 9, "pull_request": {}}, {"number": 7}, {"number": 8}],
    )

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path), dry_run=True)

    assert github.changes == []
    assert outcome.summary == [
        "- #7 is no longer open.",
        "- Would close #8: #6 is the whole fix and is on `main`. A `docs` change "
        "makes no release, so this issue closes now.",
    ]
    assert outcome.closed == [8]


@pytest.mark.parametrize(
    ("config", "project"),
    [
        ("false", None),
        ("true", "[releases]\nclose_with_release = false\n"),
        ('"yes"', None),
    ],
)
def test_a_repository_whose_releases_close_nothing_sees_no_change(
    tmp_path: Path, config: str, project: str | None
) -> None:
    github = FakeGitHub({7: issue([pull(5, "docs: the guide (#5)")])})

    outcome = close_unreleased(Api(github), REPO, repository(tmp_path, config, project))

    assert github.changes == []
    assert github.queries == []
    assert outcome.summary == [
        "The issue assistant doesn't close fixed issues with a release here "
        f"(close_with_release of {CONFIG}): nothing waits for one."
    ]


def test_a_repository_without_the_issue_assistant_sees_no_change(
    tmp_path: Path,
) -> None:
    outcome = close_unreleased(Api(FakeGitHub({})), REPO, tmp_path)

    assert outcome.closed == []
    assert "close_with_release" in outcome.summary[0]


def test_the_project_config_without_the_setting_leaves_it_on(tmp_path: Path) -> None:
    root = repository(tmp_path, project='[links]\nhosts = ["example.com"]\n')
    github = FakeGitHub({7: issue([pull(5, "docs: the guide (#5)")])})

    assert close_unreleased(Api(github), REPO, root).closed == [7]


def test_the_blueprint_lets_every_fixed_issue_wait_for_its_release(
    tmp_path: Path,
) -> None:
    # A ci change of template/, such as #1036, reaches the other repositories only
    # with a release of the blueprint.
    root = repository(tmp_path)
    (root / "copier.yml").write_text("_subdirectory: template\n", encoding="utf-8")
    github = FakeGitHub({7: issue([pull(5, "ci: the workflows of template/ (#5)")])})

    outcome = close_unreleased(Api(github), REPO, root)

    assert github.changes == []
    assert github.queries == []
    assert outcome.summary == [
        "This repository is a Copier template: its changes reach other repositories "
        "only with a release, so every fixed issue waits for it."
    ]


def test_no_issue_with_the_label_is_said(tmp_path: Path) -> None:
    outcome = close_unreleased(Api(FakeGitHub({})), REPO, repository(tmp_path))

    assert outcome.summary == [f"No open issue has the label {FIXED}."]


def test_the_command_closes_and_a_failure_with_one_issue_lets_the_others_go_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github = FakeGitHub({7: 422, 8: issue([pull(6, "docs: the guide (#6)")])})

    code = cli.main(
        ["--repo", REPO, "unreleased-fixes"], api=Api(github), root=repository(tmp_path)
    )

    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith(
        "::warning title=An issue whose fix makes no release::#7: "
    )
    assert "- #7: GitHub failed: " in captured.out
    assert "- Closed #8: #6 is the whole fix" in captured.out
    assert [change[1] for change in github.changes] == [
        f"repos/{REPO}/issues/8/comments",
        f"repos/{REPO}/issues/8",
        f"repos/{REPO}/issues/8/labels/{FIXED}",
    ]
    # The query names the repository and the issue as GraphQL strings.
    assert 'repository(owner: "Dennis-Otto", name: "demo")' in github.queries[0]


def test_the_command_says_what_it_would_do(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    github = FakeGitHub({8: issue([pull(6, "docs: the guide (#6)")])})

    code = cli.main(
        ["--repo", REPO, "unreleased-fixes", "--dry-run"],
        api=Api(github),
        root=repository(tmp_path),
    )

    assert code == 0
    assert capsys.readouterr().out.startswith("- Would close #8:")
    assert github.changes == []


@pytest.mark.parametrize(
    ("text", "doubted"),
    [
        ("Fixes #7", False),
        ("Fixes #8. This doesn't fix #7 yet.", True),
        ("This doesn\u2019t fix #7", True),
        ("Not ready. Fixes #7", False),
        ("Without a doubt; fixes #7", False),
        ("Does not resolve https://github.com/Dennis-Otto/demo/issues/7", True),
        ("Does not close Dennis-Otto/other#7, but closes #7", False),
        ("Doesn't close #70, closes #7", False),
        ("A first part towards closing #7, which fixes #8", False),
        ("A first step towards: fixes #7", True),
    ],
)
def test_words_against_the_fix_are_a_doubt(text: str, doubted: bool) -> None:
    assert doubts_the_fix(text, REPO, 7) is doubted


@pytest.mark.parametrize(
    ("lines", "kind"),
    [
        ("chore: tidy", "docs"),
        ("note: x", "docs"),
        ("fix: the crash", None),
        ("feat!: more", None),
    ],
)
def test_a_line_of_an_override_keeps_the_fix_only_when_it_makes_a_release(
    lines: str, kind: str | None
) -> None:
    body = "Fixes #7\n" + OVERRIDE.format(f"docs: the guide\n\n{lines}")
    assert unreleased_type(pull(5, "fix: x (#5)", body=body)) == kind
