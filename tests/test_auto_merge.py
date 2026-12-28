"""Tests of the auto-merge that a bot turns on once for its own pull request."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from typing import Any

import pytest

from blueprint import cli
from blueprint.auto_merge import (
    BY_GITHUB,
    STOP_UPDATING,
    Switch,
    switch_of,
    turn_off,
    turn_on,
)
from blueprint.github import Api, GitHubError

REPO = "o/r"
ACCOUNT = "the-app[bot]"
ON = {
    "__typename": "AutoSquashEnabledEvent",
    "actor": {"__typename": "Bot", "login": "the-app"},
}
MERGES = "merges itself once every check passes"


def off(login: str | None, kind: str = "User", why: str = "manually_disabled") -> Any:
    """The event of an auto-merge that somebody turned off, as GitHub lists it."""
    return {
        "__typename": "AutoMergeDisabledEvent",
        "reasonCode": why,
        "actor": {"__typename": kind, "login": login} if login else None,
    }


def on_by(login: str, kind: str = "User") -> Any:
    """The event of an auto-merge that somebody turned on."""
    return {**ON, "actor": {"__typename": kind, "login": login}}


def labelled(login: str, name: str = STOP_UPDATING, kind: str = "User") -> Any:
    return {
        "__typename": "LabeledEvent",
        "actor": {"__typename": kind, "login": login},
        "label": {"name": name},
    }


class FakeGitHub:
    """A pull request with whether its auto-merge is on and its events."""

    def __init__(self, *events: Any, on: bool = False) -> None:
        self.events = events
        self.on = on
        self.found = True
        self.error = ""
        self.changes: list[str] = []

    def __call__(
        self, arguments: Sequence[str], body: str | None
    ) -> subprocess.CompletedProcess[str]:
        assert body is None
        if arguments[0] == "pr":
            self.changes.append(" ".join(arguments))
            return subprocess.CompletedProcess(
                arguments, 1 if self.error else 0, "", self.error
            )
        query = arguments[3]
        assert 'repository(owner: "o", name: "r") { pullRequest(number: 12)' in query
        # The newest events, of those that switch the auto-merge or give a label.
        assert "timelineItems(last: 100, itemTypes: [AUTO_MERGE_DISABLED_EVENT" in query
        pull = {
            "autoMergeRequest": {"enabledAt": "2026-12-23T01:02:53Z"}
            if self.on
            else None,
            "timelineItems": {"nodes": list(self.events)},
        }
        data = {"data": {"repository": {"pullRequest": pull if self.found else None}}}
        return subprocess.CompletedProcess(arguments, 0, json.dumps(data), "")


def asked(github: FakeGitHub) -> str:
    return turn_on(Api(github), REPO, 12, ACCOUNT)


def test_a_new_pull_request_gets_auto_merge() -> None:
    # Also one that a run left behind which failed before it turned it on.
    github = FakeGitHub()

    assert asked(github) == MERGES
    assert github.changes == [f"pr merge 12 --repo {REPO} --auto --squash"]


def test_auto_merge_that_is_on_stays_as_it_is() -> None:
    github = FakeGitHub(ON, on=True)

    assert asked(github) == MERGES
    assert github.changes == []


@pytest.mark.parametrize(
    ("login", "kind", "shown"),
    [
        ("Dennis-Otto", "User", "Dennis-Otto"),
        # An app that acts for a person is one of theirs, not the release app.
        ("a-pager", "Bot", "a-pager[bot]"),
        # GitHub names no actor once the account is gone.
        (None, "User", "ghost"),
        # An account may have the name of the app.
        ("the-app", "User", "the-app"),
    ],
)
def test_auto_merge_that_a_person_turned_off_stays_off(
    login: str | None, kind: str, shown: str
) -> None:
    # On 22 and 23 December 2026, the next update of a bot turned it on again 15 times.
    github = FakeGitHub(off(login, kind))

    assert asked(github) == (
        f"waits for a person: `{shown}` turned its auto-merge off, so the bot leaves "
        "it off"
    )
    assert github.changes == []


@pytest.mark.parametrize("bot", ["the-app", "renovate", "github-actions"])
def test_a_person_has_the_last_word_whatever_a_bot_did_since(bot: str) -> None:
    # Renovate turns it on again with each new commit, and the branch bot off again.
    since = [on_by(bot, "Bot"), off("the-app", "Bot")]
    github = FakeGitHub(off("Dennis-Otto"), *since)

    assert asked(github).startswith("waits for a person: `Dennis-Otto` turned")
    assert github.changes == []
    # Until a person turns it on again, themselves or with an app of theirs.
    for back in (on_by("Dennis-Otto"), on_by("a-pager", "Bot")):
        github = FakeGitHub(off("Dennis-Otto"), back, *since)
        assert asked(github).startswith("gives way to another pull request")


def test_the_events_say_who_decided_the_auto_merge() -> None:
    github = FakeGitHub(
        labelled("Dennis-Otto"),
        labelled("the-app", kind="Bot"),
        off("Dennis-Otto"),
        labelled("Dennis-Otto", "bug"),
        ON,
        on=True,
    )

    assert switch_of(Api(github), REPO, 12, ACCOUNT) == Switch(
        on=True, held_by="Dennis-Otto", stopped_by="the-app[bot]"
    )


def test_a_pull_request_that_a_person_made_a_draft_waits() -> None:
    github = FakeGitHub(off("Dennis-Otto", why="converted_to_draft"))

    assert asked(github).startswith("waits for a person")
    assert github.changes == []


def test_auto_merge_that_the_branch_bot_turned_off_is_for_the_branch_bot() -> None:
    github = FakeGitHub(off("the-app", "Bot"))

    assert asked(github) == (
        "gives way to another pull request: the branch bot turns its auto-merge on when "
        "its turn comes"
    )
    assert github.changes == []


@pytest.mark.parametrize("why", sorted(BY_GITHUB))
def test_auto_merge_that_github_turned_off_itself_comes_on_again(why: str) -> None:
    # GitHub names the one who had turned it on, or whose push it was.
    github = FakeGitHub(off("the-app", "Bot", why))

    assert asked(github) == MERGES
    assert github.changes == [f"pr merge 12 --repo {REPO} --auto --squash"]


def test_an_event_that_turned_it_on_says_of_nobody_that_they_turned_it_off() -> None:
    # On and then gone without an event of its own, as far as GitHub's answer goes.
    assert switch_of(Api(FakeGitHub(ON)), REPO, 12, ACCOUNT) == Switch(on=False)


def test_a_pull_request_that_github_doesnt_find_has_no_auto_merge() -> None:
    github = FakeGitHub(ON, on=True)
    github.found = False

    assert switch_of(Api(github), REPO, 12, ACCOUNT) == Switch(on=False)


def test_turning_it_off_is_one_call_whose_refusal_is_an_error() -> None:
    github = FakeGitHub(ON, on=True)
    turn_off(Api(github), REPO, 12)
    github.error = "GraphQL: Pull request is closed"

    with pytest.raises(GitHubError, match="is closed"):
        turn_off(Api(github), REPO, 12)
    assert github.changes == [f"pr merge 12 --repo {REPO} --disable-auto"] * 2


def test_the_command_says_how_the_pull_request_merges(
    capsys: pytest.CaptureFixture[str],
) -> None:
    arguments = ["--repo", REPO, "auto-merge", "12", "--app", "the-app"]

    assert cli.main(arguments, Api(FakeGitHub())) == 0
    assert capsys.readouterr().out == f"{MERGES}\n"
    assert cli.main(arguments, Api(FakeGitHub(off("the-app", "Bot")))) == 0
    assert capsys.readouterr().out.startswith("gives way to another pull request")
