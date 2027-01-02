"""Tests of the template: the validations of HACS and of hassfest, which try again only
what couldn't reach something."""

from __future__ import annotations

from pathlib import Path

import pytest
import workflow_steps
from shell import BASH

from blueprint.outage import CHECK_UNAVAILABLE
from blueprint.renovate_fix import OUTSIDE, Annotation, judge
from test_template.rendering import (
    HACS,
    HACS_503,
    HACS_RESET,
    HASSFEST,
    REGISTRY_TIMEOUT,
    WITH_JQ,
    command,
    logged_by_the_runner,
    validated,
)

pytestmark = pytest.mark.skipif(
    BASH is None, reason="the steps run in bash, Git Bash on Windows"
)

PASSED = "::INFO:: <Integration o/r> All (10) checks passed\n"
# A rule of HACS that the repository breaks, and one of hassfest that the manifest does.
NO_TOPICS = (
    "::ERROR:: <Validation topics> failed:  The repository has no valid topics (More"
    " info: https://hacs.xyz/docs/publish/include#check-repository )\n"
    "::ERROR:: <Integration o/r> 1/10 checks failed\n"
)
NO_VERSION = "* [ERROR] [MANIFEST] No 'version' key in the manifest file.\n"
# HACS downloads hacs.json without a word about a failure.
INVALID_HACS_JSON = (
    "::ERROR:: <Validation hacsjson> failed:  The repository has an invalid 'hacs.json'"
    " file (More info: https://hacs.xyz/docs/publish/include#check-hacs-manifest )\n"
    "::ERROR:: <Integration o/r> 1/10 checks failed\n"
)


def calls(done: workflow_steps.StepResult) -> list[str]:
    """What the step called, without the arguments of docker."""
    return [
        "docker" if call.startswith("docker run --rm ") else call
        for call in done.stubbed
    ]


def errors(done: workflow_steps.StepResult) -> list[str]:
    """The errors of the step that the runner shows."""
    return [
        line.removeprefix("##[error]")
        for line in logged_by_the_runner(done.stdout)
        if line.startswith("##[error]")
    ]


@pytest.mark.parametrize(
    ("step", "code", "output"),
    [
        (HACS, 1, HACS_503),
        (HACS, 1, HACS_RESET),
        (HACS, 125, REGISTRY_TIMEOUT),
        (HACS, 124, ""),
        (HACS, 137, "::INFO:: Category: integration\n"),
        (HASSFEST, 125, REGISTRY_TIMEOUT),
        (HASSFEST, 124, ""),
        *(
            (HACS, 1, f"{said}\n")
            for said in (
                "::ERROR:: Download failed - Got status code 429 when trying to"
                " download https://raw.githubusercontent.com/o/r/main/hacs.json",
                "::ERROR:: <Integration o/r> GitHub returned 502 for"
                " https://api.github.com/repos/o/r",
                "aiohttp.client_exceptions.ContentTypeError: 503, message='Attempt to"
                " decode JSON with unexpected mimetype: text/html',"
                " url='https://brands.home-assistant.io/domains.json'",
                "aiogithubapi.exceptions.GitHubException: No server is currently"
                " available to service your request. Sorry about that.",
                "aiogithubapi.exceptions.GitHubRatelimitException: API rate limit"
                " exceeded for installation.",
                "aiogithubapi.exceptions.GitHubConnectionException: Timeout of 20"
                " reached while waiting for https://api.github.com/repos/o/r",
                "aiohttp.client_exceptions.ServerDisconnectedError: Server disconnected",
            )
        ),
    ],
)
def test_a_validation_that_could_not_reach_something_runs_again(
    tmp_path: Path, step: str, code: int, output: str
) -> None:
    # raw.githubusercontent.com failed the job home-assistant of
    # Dennis-Otto/homedarts-for-autodarts three times on 26 December 2026, though
    # nothing was wrong with the project.
    done = validated(tmp_path, step, (code, output), (code, output), (0, PASSED))

    assert done.returncode == 0, done.stdout
    assert calls(done) == ["docker", "sleep 30", "docker", "sleep 90", "docker"]
    # The output of each try is in the log, and a check that passed shows no error.
    assert done.stdout.count(output) >= 2
    assert done.stdout.endswith(PASSED)
    assert errors(done) == []


@pytest.mark.parametrize(
    ("step", "code", "output"),
    [
        (HACS, 1, NO_TOPICS),
        (HASSFEST, 1, NO_VERSION),
        (
            HACS,
            125,
            "docker: Error response from daemon: manifest for ghcr.io/hacs/action:main"
            " not found: manifest unknown: manifest unknown\n",
        ),
        # A file that is gone, which HACS downloads as any other.
        (
            HACS,
            1,
            "::ERROR:: Download failed - Got status code 404 when trying to download"
            " https://raw.githubusercontent.com/o/r/main/README.md\n",
        ),
        # hassfest reaches nothing, so no word of its output means that it couldn't.
        (HASSFEST, 1, "* [ERROR] [CONFIG_FLOW] Cannot connect to host o.example:443\n"),
    ],
)
def test_a_fault_of_the_project_fails_at_once_with_its_message(
    tmp_path: Path, step: str, code: int, output: str
) -> None:
    done = validated(tmp_path, step, (code, output), (0, PASSED))

    assert done.returncode == code
    assert calls(done) == ["docker"]
    assert done.stdout.endswith(output)
    assert errors(done) == [
        line.removeprefix("::ERROR::")
        for line in output.splitlines()
        if line.startswith("::ERROR::")
    ]


def test_a_fault_of_the_project_fails_as_soon_as_everything_is_reached(
    tmp_path: Path,
) -> None:
    done = validated(tmp_path, HACS, (1, HACS_503), (1, NO_TOPICS), (0, PASSED))

    assert done.returncode == 1
    assert calls(done) == ["docker", "sleep 30", "docker"]
    assert [error.split(" failed: ")[0] for error in errors(done)] == [
        " <Validation topics>",
        " <Integration o/r> 1/10 checks failed",
    ]


@WITH_JQ
@pytest.mark.parametrize(
    ("files", "tries"),
    [
        ({"hacs.json": '{"name": "Demo"}'}, 3),
        # The file may be the project's fault: empty, or no JSON object.
        ({"hacs.json": ""}, 1),
        ({"hacs.json": "null"}, 1),
        # The checkout failed.
        ({}, 1),
    ],
)
def test_a_hacs_json_that_did_not_arrive_is_no_fault_of_the_project(
    tmp_path: Path, files: dict[str, str], tries: int
) -> None:
    done = validated(
        tmp_path, HACS, *[(1, INVALID_HACS_JSON)] * 2, (0, PASSED), files=files
    )

    assert calls(done).count("docker") == tries
    assert done.returncode == (0 if tries == 3 else 1)


@pytest.mark.parametrize(
    ("step", "code", "output", "who", "why"),
    [
        (
            HACS,
            1,
            HACS_503,
            "HACS",
            "Got status code 503 when trying to download https://raw.githubusercontent.com"
            "/spdx/license-list-data/31ba1a5/json/licenses.json",
        ),
        (
            HACS,
            1,
            HACS_RESET,
            "HACS",
            "Cannot connect to host raw.githubusercontent.com:443 ssl:default"
            " [Connection reset by peer]",
        ),
        (
            HASSFEST,
            125,
            REGISTRY_TIMEOUT,
            "hassfest",
            'docker: Error response from daemon: Get "https://ghcr.io/v2/": context'
            " deadline exceeded",
        ),
        (HASSFEST, 125, "", "hassfest", "Docker started no container"),
        (HASSFEST, 124, "", "hassfest", "no answer within two minutes"),
    ],
)
def test_a_validation_that_never_reaches_something_fails_as_an_outage(
    tmp_path: Path, step: str, code: int, output: str, who: str, why: str
) -> None:
    done = validated(tmp_path, step, *[(code, output)] * 3)

    # It never passes without a try that did, and says so in one error, which the
    # flaky-test bot and the bot that fixes what an update of Renovate breaks read as
    # a failure outside the code.
    assert done.returncode == code
    assert calls(done) == ["docker", "sleep 30", "docker", "sleep 90", "docker"]
    said = (
        f"{who} couldn't check the integration in three tries ({why}),"
        f" {CHECK_UNAVAILABLE}, and not a problem of this change. Run the job again."
    )
    assert errors(done) == [said]
    exited = f"Process completed with exit code {code}."
    log = command('eval "$AGAIN"', printed=logged_by_the_runner(done.stdout))
    verdict = judge(
        "failure",
        [Annotation("failure", "", ".github", text) for text in (said, exited)],
        "\n".join([*log, f"##[error]{exited}"]),
        "o/r",
        (step,),
    )
    assert verdict.side == OUTSIDE


def test_a_reason_with_a_percent_sign_stays_as_it_is(tmp_path: Path) -> None:
    # The runner takes %0A in the text of an error for the end of a line.
    said = "Cannot connect to host o.example:443 ssl:default [50%0A]"
    done = validated(tmp_path, HACS, *[(1, f"::ERROR:: {said}\n")] * 3)

    (error,) = errors(done)
    assert f"({said.replace('%', '%25')})" in error


def test_each_try_of_a_validation_ends_within_its_step() -> None:
    job = workflow_steps.job("ci-home-assistant.yml", "home-assistant")
    limits = []
    assert "timeout --kill-after=10 120 " in job["env"]["AGAIN"]
    for name in (HACS, HASSFEST):
        step = workflow_steps.step_in(job, name)
        # Three tries of 130 seconds at most, and the waits of 30 and 90 between them.
        assert step["timeout-minutes"] * 60 > 3 * 130 + 120
        assert "docker run" in step["run"].partition("again ")[2]
        limits.append(step["timeout-minutes"])
    oldest = workflow_steps.step_in(
        job, "Load the integration on the oldest Home Assistant"
    )
    assert sum(limits) + oldest["timeout-minutes"] < job["timeout-minutes"]
