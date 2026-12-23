"""Tests of the upstream bot of a Nextcloud app, upstream.yml, which raises max-version
to a new major version of Nextcloud: its step runs in bash, as GitHub runs it, with the
one fake gh, tests/fake_gh.py. Its dry run has its test in tests/test_template/, next to
the project that it changes there."""

from __future__ import annotations

import base64
import json
import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from shell import BASH
from workflow_steps import Answer, StepResult, exact, recording, run_step

pytestmark = [
    pytest.mark.skipif(
        BASH is None, reason="the step runs in bash, Git Bash on Windows"
    ),
    # It writes its commit with jq, and the fake gh filters its answers with it.
    pytest.mark.skipif(shutil.which("jq") is None, reason="needs jq"),
]

BRANCH = "upstream/nextcloud-34"
MAIN = "a" * 40
INFO = """\
<?xml version="1.0"?>
<info>
\t<id>demo</id>
\t<dependencies>
\t\t<php min-version="8.2" max-version="8.5"/>
\t\t<nextcloud min-version="31" max-version="33"/>
\t</dependencies>
</info>
"""
PULLS = (
    rf"pr list --head {re.escape(BRANCH)} --state all --json"
    r" number,state,autoMergeRequest,isCrossRepository,author --jq (?s:.*)"
)
LATEST = "api repos/nextcloud/server/releases/latest --jq .tag_name"
REF = f"api repos/o/r/git/ref/heads/{BRANCH}"
MERGE = f"pr merge {BRANCH} --auto --squash"


def pull(number: int = 7, state: str = "OPEN", **changes: Any) -> dict[str, Any]:
    """A pull request of the bot, as gh pr list gives it."""
    return {
        "number": number,
        "state": state,
        "autoMergeRequest": {"mergeMethod": "SQUASH"},
        "isCrossRepository": False,
        "author": {"login": "app/release-app"},
        **changes,
    }


def upstream(
    tmp_path: Path,
    *pulls: dict[str, Any],
    newest: str = "v34.0.1",
    info: str = INFO,
    automerge: str = "",
    dry_run: bool = False,
    branch: bool = False,
    answers: Sequence[Answer] = (),
) -> StepResult:
    """Runs the bot for an app that supports Nextcloud up to 33, with the pull requests
    of the branch, and with the branch itself where branch says so."""
    return run_step(
        tmp_path,
        "upstream.yml",
        "nextcloud",
        "Raise max-version to the newest major version of Nextcloud",
        answers=[
            *answers,
            Answer(re.escape(LATEST), json={"tag_name": newest}),
            Answer(PULLS, json=list(pulls)),
            exact(REF, "{}", code=0 if branch else 1),
            Answer(r"api --method (PATCH|POST) repos/o/r/git/refs\S* .*"),
            Answer(
                r"api graphql --input - --jq .*",
                json={"data": {"createCommitOnBranch": {"commit": {"oid": "b" * 40}}}},
            ),
            Answer(r"pr create (?s:.*)", "https://github.com/o/r/pull/7\n"),
            Answer(r"pr merge \S+ --auto --squash"),
        ],
        env={
            "APP_SLUG": "release-app",
            "AUTOMERGE": automerge,
            "DRY_RUN": "true" if dry_run else "false",
        },
        stubs={
            # The tool of the repository, which tests/test_auto_merge.py tests.
            "python3": 'if [[ "$1" == .github/blueprint.py ]]; then\n'
            + recording("python3", 'echo "merges as it says"')
            + 'else exec "$FAKE_GH_PYTHON" "$@"; fi\n',
            "git": recording("git", f'[[ "$1" != rev-parse ]] || echo {MAIN}'),
        },
        files={"appinfo/info.xml": info},
    )


def changed(done: StepResult) -> list[str]:
    """The calls of gh that change something."""
    return [
        call
        for call in done.commands
        if re.match(r"api --method|api graphql|pr (create|merge)", call)
    ]


def test_a_new_major_version_gets_its_pull_request(tmp_path: Path) -> None:
    done = upstream(tmp_path)

    assert done.returncode == 0, done.stdout + done.stderr
    assert changed(done)[0] == (
        f"api --method POST repos/o/r/git/refs -f ref=refs/heads/{BRANCH} -f sha={MAIN}"
    )
    assert changed(done)[-1] == MERGE
    # One commit on top of main, which GitHub signs: the version and its entry.
    [query] = done.read_by("api graphql", "--input")
    commit = json.loads(query)["variables"]["input"]
    assert commit["expectedHeadOid"] == MAIN
    assert commit["branch"] == {
        "repositoryNameWithOwner": "o/r",
        "branchName": BRANCH,
    }
    assert commit["message"] == {"headline": "feat: support Nextcloud 34"}
    written = {
        addition["path"]: base64.b64decode(addition["contents"]).decode()
        for addition in commit["fileChanges"]["additions"]
    }
    # Only the version of Nextcloud, not that of PHP beside it.
    assert written == {
        "appinfo/info.xml": INFO.replace('max-version="33"', 'max-version="34"'),
        "changelog.d/nextcloud-34.md": "### Changed\n\n- Supports Nextcloud 34.\n",
    }
    [created] = done.called("pr create")
    assert f"--base main --head {BRANCH} --title feat: support Nextcloud 34" in created
    assert "from 33 to 34" in created


def test_a_branch_that_a_failed_run_left_starts_anew(tmp_path: Path) -> None:
    done = upstream(tmp_path, branch=True)

    assert done.returncode == 0, done.stdout + done.stderr
    assert changed(done)[0] == (
        f"api --method PATCH repos/o/r/git/refs/heads/{BRANCH} -f sha={MAIN}"
        " -F force=true"
    )


def test_the_pull_request_waits_where_the_repository_says_so(tmp_path: Path) -> None:
    done = upstream(tmp_path, automerge="off")

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.called("pr create")
    assert not done.called("pr merge")


@pytest.mark.parametrize("newest", ["v33.0.9", "v32.0.12"])
def test_a_version_that_the_app_supports_changes_nothing(
    tmp_path: Path, newest: str
) -> None:
    done = upstream(tmp_path, newest=newest)

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.commands == [LATEST]


def test_an_open_pull_request_stays_as_it_is(tmp_path: Path) -> None:
    done = upstream(tmp_path, pull())

    assert done.returncode == 0, done.stdout + done.stderr
    assert "The pull request for Nextcloud 34 is open already: #7.\n" in done.stdout
    assert changed(done) == []


@pytest.mark.parametrize(
    ("change", "merges"),
    [
        # A run that failed between the pull request and its auto-merge.
        ({}, True),
        ({"automerge": "off"}, False),
        ({"dry_run": True}, False),
    ],
)
def test_an_open_pull_request_that_waits_without_auto_merge_gets_it_once(
    tmp_path: Path, change: dict[str, Any], merges: bool
) -> None:
    done = upstream(tmp_path, pull(autoMergeRequest=None), **change)

    assert done.returncode == 0, done.stdout + done.stderr
    # Every week, the bot turned it on again after a person had turned it off.
    assert changed(done) == []
    asked = [call for call in done.stubbed if " auto-merge " in call]
    if merges:
        assert asked == [
            "python3 .github/blueprint.py --repo o/r auto-merge 7 --app release-app"
        ]
        assert "#7 merges as it says.\n" in done.stdout
    else:
        assert asked == []


def test_the_pull_request_of_a_person_gets_no_auto_merge(tmp_path: Path) -> None:
    done = upstream(tmp_path, pull(autoMergeRequest=None, author={"login": "octocat"}))

    assert done.returncode == 0, done.stdout + done.stderr
    assert "is open already: #7." in done.stdout
    assert changed(done) == []


@pytest.mark.parametrize("state", ["CLOSED", "MERGED"])
def test_a_pull_request_that_a_person_closed_comes_back_no_more(
    tmp_path: Path, state: str
) -> None:
    done = upstream(tmp_path, pull(5, "CLOSED"), pull(9, state))

    assert done.returncode == 0, done.stdout + done.stderr
    assert (
        f"::notice::The pull request for Nextcloud 34, #9, is {state.lower()}, and the"
        " app still supports up to 33"
    ) in done.stdout
    assert changed(done) == []


def test_a_pull_request_of_a_fork_is_none_of_the_bot(tmp_path: Path) -> None:
    done = upstream(
        tmp_path,
        pull(isCrossRepository=True, autoMergeRequest=None),
        pull(8, "CLOSED", isCrossRepository=True),
    )

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.called("pr create")
    assert not done.called("pr merge 7 ")


@pytest.mark.parametrize(
    "nextcloud",
    [
        "<nextcloud min-version='31' max-version='33'/>",
        '<nextcloud min-version="31"\n\t\t\tmax-version="33"/>',
    ],
)
def test_a_version_that_the_bot_cant_write_fails_before_the_pull_request(
    tmp_path: Path, nextcloud: str
) -> None:
    info = INFO.replace('<nextcloud min-version="31" max-version="33"/>', nextcloud)

    done = upstream(tmp_path, info=info)

    assert done.returncode == 1, done.stdout + done.stderr
    assert "::error::max-version in appinfo/info.xml stays 33: " in done.stdout
    assert changed(done) == []


@pytest.mark.parametrize("newest", ["vnext", "v", "v3a.0.0"])
def test_a_tag_without_a_version_stops_the_bot(tmp_path: Path, newest: str) -> None:
    done = upstream(tmp_path, newest=newest)

    assert done.returncode != 0
    assert "::error::The newest release of Nextcloud has the tag" in done.stdout
    assert changed(done) == []
