"""Tests of the template: rollout."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest
import workflow_steps
from shell import BASH
from workflow_steps import (
    Answer,
    condition_of,
    exact,
    job_in,
    parse,
)

from blueprint.checklist import (
    RELEASE_APP_PERMISSIONS,
)
from blueprint.settings import (
    PERMISSIONS,
)
from test_template.rendering import (
    KINDS,
    ROOT,
    app_permissions,
    names_of,
    steps_using,
    values_of,
    workflows,
)


def test_every_release_of_the_blueprint_rolls_out_one_repository_at_a_time(
    projects: dict[str, Path],
) -> None:
    rollout = (ROOT / ".github/workflows/rollout.yml").read_text(encoding="utf-8")
    parsed = parse(rollout)
    plan = job_in(parsed, "plan")
    job = job_in(parsed, "rollout")
    # By the verification of a release, once it passed, and by hand, only in the blueprint.
    # By no end of a run: GitHub makes no event for that of the verification, and 1.36.0
    # and 1.37.0 reached no repository (decision 1485).
    assert set(parsed["on"]) == {"workflow_dispatch"}
    assert condition_of(plan) == "github.repository == 'Dennis-Otto/repo-blueprint'"
    assert plan["permissions"] == {"contents": "read"}
    # The blueprint delivers its release nowhere else, so the job that publishes it sends
    # that event, and no start by hand takes its place.
    settings = tomllib.loads(
        (ROOT / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["variables"]["PUBLISH_TO"] == "none"
    # The release that the verification checked, by the tag that it names, not the one at
    # its commit.
    assert "HEAD_SHA" not in rollout
    find = workflow_steps.step_in(plan, "Find the release that the repositories get")
    assert find["env"]["VERIFIED"] == "${{ inputs.tag }}"
    # One repository after the other, every one of them, each with a token of its own
    # that can only start workflows and read; 15 looks at most before the next one.
    assert job["strategy"] == {
        "max-parallel": 1,
        "fail-fast": False,
        "matrix": {"repository": "${{ fromJSON(needs.plan.outputs.repositories) }}"},
    }
    [token] = steps_using(job, "actions/create-github-app-token")
    assert token["with"]["repositories"] == "${{ matrix.repository }}"
    assert app_permissions(plan) == {"metadata": "read"}
    assert app_permissions(job) == {
        "actions": "write",
        "checks": "read",
        "contents": "read",
        "pull-requests": "read",
        "statuses": "read",
    }
    assert "looks=15\n" in values_of(job)
    assert job["timeout-minutes"] == 25
    assert "gh workflow run blueprint-update.yml" in values_of(job)
    # One rollout at a time in each repository, never for the whole workflow: GitHub
    # starts a Rollout run after every run of Release verification, and a group of the
    # workflow would let one that rolls nothing out cancel the waiting rollout of a
    # release. The group is on the job that a run without a release skips.
    assert "concurrency" not in parsed
    assert [key for key, each in parsed["jobs"].items() if "concurrency" in each] == [
        "rollout"
    ]
    assert job["concurrency"] == {
        "group": "rollout-${{ matrix.repository }}",
        "cancel-in-progress": False,
    }
    assert condition_of(job) == "needs.plan.outputs.repositories != ''"
    # The bot it starts can be started by hand; a project has no rollout of its own.
    for project in projects.values():
        update = project / ".github/workflows/blueprint-update.yml"
        assert "workflow_dispatch" in parse(update.read_text(encoding="utf-8"))["on"]
        assert not (project / ".github/workflows/rollout.yml").exists()


def test_renovate_runs_one_release_everywhere() -> None:
    pins = {}
    for name in ("renovate.yml", "variants.yml"):
        text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
        # Every image of Renovate, so that one without its digest is a pin of its own.
        pins[name] = {
            *re.findall(r"ghcr\.io/renovatebot/renovate:\S+", text),
            *(
                f"ghcr.io/renovatebot/renovate:{version}"
                for version in re.findall(r"renovate-version: (\S+)", text)
            ),
        }
    assert all(pins.values()), pins
    [pin] = set().union(*pins.values())
    assert re.fullmatch(r"\S+/renovate:[\d.]+@sha256:[0-9a-f]{64}", pin), pin


def test_copier_updates_without_the_maintenance_of_git_in_the_background(
    projects: dict[str, Path],
) -> None:
    # Since Git 2.47, a commit starts git maintenance in the background, and copier
    # update deletes the repositories it commits to right away: the two collided now
    # and then, and the update failed with "Directory not empty".
    command = re.compile(r"^(?!\s*#).*\bcopier update\b", re.MULTILINE)
    settings = (
        'GIT_CONFIG_COUNT: "1"',
        "GIT_CONFIG_KEY_0: maintenance.auto",
        'GIT_CONFIG_VALUE_0: "false"',
    )
    steps = [
        (name, step)
        for root in (projects["generic"], ROOT)
        for name, text in workflows(root).items()
        for step in text.split("\n      - ")[1:]
        if command.search(step)
    ]

    # The blueprint bot of a project and of the blueprint itself, and Variants.
    assert sorted(name for name, _ in steps) == [
        "blueprint-update.yml",
        "blueprint-update.yml",
        "variants.yml",
    ]
    for name, step in steps:
        assert all(setting in step for setting in settings), name


# It starts the tool, which in the copy of the mutation tests is the code with the
# mutants, and the variables of mutmut switch them in that process too.
@pytest.mark.mutation_unsafe
@pytest.mark.parametrize("kind", KINDS)
def test_the_blueprint_bot_keeps_one_pull_request(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    text = (project / ".github/workflows/blueprint-update.yml").read_text(
        encoding="utf-8"
    )
    steps = text.split("\n      - ")
    release = next(step for step in steps if "gh release view" in step)
    update = next(step for step in steps if "copier update --" in step)
    commit = next(step for step in steps if "update-commit" in step)

    # Only to a published release: the Release workflow pushes the tag first.
    assert 'gh release view --repo "$source" --json tagName --jq .tagName' in release
    assert "TAG: ${{ steps.release.outputs.tag }}" in update
    assert "SOURCE: ${{ steps.release.outputs.source }}" in commit
    assert '--source "$SOURCE"' in commit
    assert 'copier update --defaults --conflict inline --vcs-ref "$TAG"' in update
    # The bot of main commits, copied before the update changes it, as the app whose
    # commits it may replace; the scratch branch of a commit without modes is per run.
    # The step of the update holds no token, and the commit comes in a step of its
    # own, after the list of the allowed actions has grown.
    assert (
        update.index("cp -R .github/blueprint.py .github/blueprint")
        < update.index("copier update --")
        < update.index("git add --all")
    )
    assert "GH_TOKEN" not in update
    # What the blueprint rendered for the version before, with the answers of the
    # repository, rendered before the update changes them: the bot tells from it the
    # changes of the repository that the update drops without a marker.
    recopy = update.index("copier recopy --defaults --overwrite --quiet")
    assert (
        update.index('cp .copier-answers.yml "$rendered/"')
        < recopy
        < update.index("copier update --")
    )
    assert (
        '--vcs-ref "$(sed -n \'s/^_commit: *//p\' .copier-answers.yml)" "$rendered"'
        in update
    )
    assert 'rendered="$RUNNER_TEMP/blueprint-rendered"' in update
    assert steps.index(update) < steps.index(commit)
    assert 'tool="$RUNNER_TEMP/blueprint-tool"' in commit
    assert "APP: ${{ steps.app.outputs.app-slug }}" in commit
    assert '--app "${APP}[bot]"' in commit
    assert '--run-id "$GITHUB_RUN_ID"' in commit
    assert '--rendered "$RUNNER_TEMP/blueprint-rendered"' in commit
    # The workflow no longer puts the branch back on main, which closed the pull
    # request, nor scans the whole repository for markers.
    for gone in ("force", "createCommitOnBranch", "git grep", "gh pr merge"):
        assert gone not in text, gone
    tool = (project / ".github/blueprint/update.py").read_text(encoding="utf-8")
    assert '"--disable-auto"' in tool
    assert 'f"{BRANCH}-{run_id}"' in tool
    assert 'BRANCH = "blueprint/update"' in tool
    result = subprocess.run(
        [sys.executable, ".github/blueprint.py", "update-commit", "--help"],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "--app APP" in result.stdout
    assert "--source SOURCE" in result.stdout
    assert "--rendered RENDERED" in result.stdout
    # Its description shows the written notes of every release that it brings, with
    # the changelog of the tool that every kind has, and references that still lead
    # to the issues of the blueprint.
    notes = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, '.github');"
            " from blueprint.update import curated;"
            " print(curated(sys.argv[1], 'Owner/blueprint'), end='')",
            "### Features\n\n- Dark mode (#7).\n\n"
            "## Every pull request of this release\n\n- dark mode\n",
        ],
        cwd=project,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert notes.returncode == 0, notes.stderr
    assert notes.stdout == "#### Features\n\n- Dark mode (Owner/blueprint#7)."


# The blueprints that GitHub knows, by their names as GitHub spells them, which it
# finds in any case, and the latest release of each.
BLUEPRINTS = {
    "Dennis-Otto/repo-blueprint": "v1.2.0",
    "Someone/blueprint": "v0.3.0",
    "Someone/new": "",
}


def run_the_release_step(
    tmp_path: Path, source: str, *first: Answer
) -> workflow_steps.StepResult:
    """The step of the blueprint bot that finds the release to update to, with the
    fake gh, which knows the releases of the blueprint and of a fork, and their names
    as GitHub spells them, and fails as gh does for a repository without a release;
    the answers first come before those."""
    answers = [
        answer
        for name, tag in BLUEPRINTS.items()
        for answer in (
            Answer(rf"(?i)api repos/{re.escape(name)} --jq \.full_name", f"{name}\n"),
            exact(
                f"release view --repo {name} --json tagName --jq .tagName",
                f"{tag}\n" if tag else "",
                err="" if tag else "release not found\n",
                code=0 if tag else 1,
            ),
        )
    ]
    not_found = Answer(
        r"api repos/\S+ --jq \.full_name",
        '{"message":"Not Found","status":"404"}\n',
        "gh: Not Found (HTTP 404)\n",
        1,
    )
    return workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        "Find the latest published release of the blueprint",
        answers=[*first, *answers, not_found],
        files={".copier-answers.yml": f"_commit: v1.0.0\n_src_path: {source}\n"},
        stubs={"sleep": workflow_steps.recording("sleep")},
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            "https://github.com/Dennis-Otto/repo-blueprint.git",
            "Dennis-Otto/repo-blueprint",
        ),
        # A repository made from a fork updates to the fork's releases, whose tags
        # the fork has.
        ("gh:Someone/blueprint", "Someone/blueprint"),
        ("https://github.com/Someone/blueprint", "Someone/blueprint"),
        ("git@github.com:Someone/blueprint.git", "Someone/blueprint"),
        # GitHub takes the name in any case, the signature of a tag only as GitHub
        # spells it.
        ("gh:someone/BLUEPRINT", "Someone/blueprint"),
    ],
)
def test_the_blueprint_bot_updates_to_the_release_of_its_source(
    tmp_path: Path, source: str, output: str
) -> None:
    done = run_the_release_step(tmp_path, source)

    assert done.returncode == 0, done.stdout + done.stderr
    assert done.outputs == {"source": output, "tag": BLUEPRINTS[output]}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    "source",
    [
        # A blueprint elsewhere, or in a folder: no release there can be verified,
        # and no other blueprint's release stands in for it.
        "https://gitlab.com/Someone/blueprint.git",
        "gl:Someone/blueprint",
        "/home/me/repo-blueprint",
    ],
)
def test_the_blueprint_bot_updates_only_from_a_blueprint_on_github(
    tmp_path: Path, source: str
) -> None:
    done = run_the_release_step(tmp_path, source)

    assert done.returncode == 1
    assert done.outputs == {}
    assert done.calls == []
    assert (
        f"::error::The blueprint {source} is not a repository on GitHub; the bot"
        " updates only to a release that it can verify there."
    ) in done.stdout.splitlines()


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_blueprint_bot_needs_a_published_release(tmp_path: Path) -> None:
    done = run_the_release_step(tmp_path, "gh:Someone/new")

    assert done.returncode == 1
    assert done.outputs == {}
    assert "::error::The blueprint Someone/new has no published release" in (
        done.stdout
    )
    assert done.stubbed == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_blueprint_bot_asks_for_the_release_again_when_github_fails(
    tmp_path: Path,
) -> None:
    # One 502 failed the weekly run, which mails the maintainer.
    done = run_the_release_step(
        tmp_path,
        "gh:Someone/blueprint",
        *(
            Answer(call, err="HTTP 502: Bad Gateway\n", code=1, once=True)
            for call in (
                r"api repos/Someone/blueprint .*",
                r"release view .*",
                r"release view .*",
            )
        ),
    )

    assert done.returncode == 0, done.stderr
    assert done.outputs == {"source": "Someone/blueprint", "tag": "v0.3.0"}
    assert done.stubbed == ["sleep 10", "sleep 10", "sleep 20"]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_blueprint_bot_fails_when_github_keeps_failing_the_release(
    tmp_path: Path,
) -> None:
    done = run_the_release_step(
        tmp_path,
        "gh:Someone/blueprint",
        Answer(r"release view .*", err="HTTP 502: Bad Gateway\n", code=1),
    )

    assert done.returncode == 1
    assert done.stderr.count("HTTP 502") == 3
    assert "no published release" not in done.stdout
    assert done.outputs == {}


@pytest.mark.parametrize("kind", KINDS)
def test_the_blueprint_bot_verifies_the_release_before_it_updates(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    text = (project / ".github/workflows/blueprint-update.yml").read_text(
        encoding="utf-8"
    )
    job = job_in(text, "update")
    steps = job["steps"]
    names = names_of(job)
    release = names.index("Find the latest published release of the blueprint")
    verify = names.index("Verify the release before updating to it")
    update = names.index("Update to the latest release of the blueprint")
    # Between finding the release and the update, and nothing renders before it.
    assert release < verify < update
    assert not any("copier update" in values_of(step) for step in steps[: verify + 1])
    step = steps[verify]
    # The job's own token reads the public blueprint; the step needs no secret.
    assert step["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "SOURCE": "${{ steps.release.outputs.source }}",
        "TAG": "${{ steps.release.outputs.tag }}",
    }
    script = step["run"]
    assert "secrets." not in script
    assert 'ask "repos/$SOURCE/releases/tags/$TAG" --jq .immutable' in script
    assert 'ask "repos/$SOURCE/compare/$commit...main" --jq .status' in script
    # Not a commit before the version that the repository has.
    assert "old=\"$(sed -n 's/^_commit: *//p' .copier-answers.yml)\"" in script
    assert 'since="$(ask "repos/$SOURCE/compare/$old...$commit" --jq .status)"' in (
        script
    )
    # The tag's signature, checked by the script that checks the release tags of the
    # repository itself, with gitsign pinned by version and checksum.
    assert (
        'bash .github/sign-tag.sh verify "$TAG" "$commit" "$SOURCE" || verified=$?'
        in script
    )
    assert (project / ".github/sign-tag.sh").read_text(encoding="utf-8") == (
        ROOT / ".github/sign-tag.sh"
    ).read_text(encoding="utf-8")
    # Copier updates to exactly the tag that was verified.
    assert (
        'copier update --defaults --conflict inline --vcs-ref "$TAG"'
        in steps[update]["run"]
    )


# The first question of the verification: whether the release is immutable.
IMMUTABLE = "api repos/Someone/blueprint/releases/tags/v1.2.0 --jq .immutable"


def run_the_verify_step(
    tmp_path: Path,
    immutable: str,
    status: str,
    signed: bool,
    failures: int = 0,
    unchecked: bool = False,
    since: str = "ahead",
    old: str = "v1.1.0",
    base: str = "v1.1.0",
) -> workflow_steps.StepResult:
    """The step of the blueprint bot that verifies the release, with the fake gh
    answering for a release of a fork of the blueprint, after failing the first
    `failures` calls as GitHub does now and then, and a sign-tag.sh that only records
    how it is called and fails where the tag isn't signed, or with 2 where it couldn't
    check it. The repository has the version `old` of the blueprint, which gh knows as
    `base` and compares with the release as `since`, or doesn't know where `since` is
    "missing"."""
    bad_gateway = Answer(
        ".*",
        # As gh does: the body of the error on stdout, even with --jq.
        '{"message":"Bad Gateway","status":"502"}\n',
        "gh: Bad Gateway (HTTP 502)\n",
        1,
        once=True,
    )
    compare = f"api repos/Someone/blueprint/compare/{base}...abc123 --jq .status"
    answers = [
        *[bad_gateway] * failures,
        exact(IMMUTABLE, f"{immutable}\n"),
        exact("api repos/Someone/blueprint/commits/v1.2.0 --jq .sha", "abc123\n"),
        exact(
            "api repos/Someone/blueprint/compare/abc123...main --jq .status",
            f"{status}\n",
        ),
        exact(
            compare,
            '{"message":"Not Found","status":"404"}\n',
            code=1,
            err="gh: Not Found (HTTP 404)\n",
        )
        if since == "missing"
        else exact(compare, f"{since}\n"),
    ]
    return workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        "Verify the release before updating to it",
        answers=answers,
        env={
            "SOURCE": "Someone/blueprint",
            "TAG": "v1.2.0",
            "SIGNED": "true" if signed else "false",
            "UNCHECKED": "true" if unchecked else "false",
        },
        # The step waits 10 and 20 seconds between its questions; the test doesn't.
        stubs={"sleep": workflow_steps.recording("sleep")},
        files={
            ".copier-answers.yml": (
                "# Changes here will be overwritten by Copier; NEVER EDIT MANUALLY\n"
                + (f"_commit: {old}\n" if old else "")
                + "_src_path: gh:Someone/blueprint\n"
            ),
            ".github/sign-tag.sh": 'echo "sign-tag.sh $*" >> "$STUB_CALLS"\n'
            '[[ "$UNCHECKED" == true ]] && exit 2\n'
            '[[ "$SIGNED" == true ]]\n',
        },
    )


def signed_by(result: workflow_steps.StepResult) -> list[str]:
    """The calls of sign-tag.sh of a step."""
    return [call for call in result.stubbed if call.startswith("sign-tag.sh ")]


def slept(result: workflow_steps.StepResult) -> list[str]:
    """The pauses of a step, which a stub of sleep only notes."""
    return [call for call in result.stubbed if call.startswith("sleep ")]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("status", "since", "old", "base"),
    [
        # main is at the release, or has moved on from it.
        ("identical", "ahead", "v1.1.0", "v1.1.0"),
        ("ahead", "ahead", "v1.1.0", "v1.1.0"),
        # The repository has the release already.
        ("ahead", "identical", "v1.2.0", "v1.2.0"),
        # A repository made from a commit past a tag, as git describe names it.
        ("ahead", "ahead", "v1.1.0-3-gdef4567", "def4567"),
    ],
)
def test_a_signed_immutable_release_on_main_passes(
    tmp_path: Path, status: str, since: str, old: str, base: str
) -> None:
    result = run_the_verify_step(
        tmp_path, "true", status, signed=True, since=since, old=old, base=base
    )

    assert result.returncode == 0, result.stdout + result.stderr
    # Compared with the version that the repository has.
    assert (
        f"api repos/Someone/blueprint/compare/{base}...abc123 --jq .status"
        in result.commands
    )
    # The signature of the tag, of the release workflow of the blueprint, at the commit
    # that is on its main.
    assert signed_by(result) == ["sign-tag.sh verify v1.2.0 abc123 Someone/blueprint"]
    assert (
        "The release v1.2.0 of Someone/blueprint is immutable, on its main, no older"
        f" than {base} and signed by its release workflow."
    ) in result.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("immutable", "status", "since", "signed", "error"),
    [
        (
            "false",
            "ahead",
            "ahead",
            True,
            "::error::The release v1.2.0 of Someone/blueprint is not immutable; the bot"
            " updates only to an immutable release.",
        ),
        # The tag of a commit that main never had, or one past main.
        (
            "true",
            "diverged",
            "ahead",
            True,
            "::error::The tag v1.2.0 of Someone/blueprint points at abc123, which is"
            " not on its main (diverged).",
        ),
        (
            "true",
            "behind",
            "ahead",
            True,
            "::error::The tag v1.2.0 of Someone/blueprint points at abc123, which is"
            " not on its main (behind).",
        ),
        # An older commit of main under a newer version, or one that the version of the
        # repository isn't part of: either would take the repository back.
        (
            "true",
            "ahead",
            "behind",
            True,
            "::error::The tag v1.2.0 of Someone/blueprint points at abc123, which"
            " doesn't come after v1.1.0, the version this repository has (behind).",
        ),
        (
            "true",
            "ahead",
            "diverged",
            True,
            "::error::The tag v1.2.0 of Someone/blueprint points at abc123, which"
            " doesn't come after v1.1.0, the version this repository has (diverged).",
        ),
        # A lightweight tag, one at another commit, or one that another workflow
        # signed: sign-tag.sh says which, in tests/test_sign_tag.py.
        (
            "true",
            "ahead",
            "ahead",
            False,
            "::error::The tag v1.2.0 of Someone/blueprint is not one that its release"
            " workflow signed at abc123.",
        ),
    ],
)
def test_any_other_release_stops_the_update(
    tmp_path: Path, immutable: str, status: str, since: str, signed: bool, error: str
) -> None:
    result = run_the_verify_step(tmp_path, immutable, status, signed, since=since)
    summary = result.summary

    assert result.returncode == 1
    assert error in result.stdout.splitlines()
    # The summary says why, what it means and what to do.
    assert summary.startswith(
        "### The blueprint bot refused the release v1.2.0 of Someone/blueprint\n\n"
        f"{error.removeprefix('::error::')}\n\n"
    )
    assert "Nothing has changed here." in summary
    assert (
        "(https://github.com/Someone/blueprint/blob/main/SECURITY.md#verify-a-release)"
        in summary
    )
    assert "is immutable, on its main, no older than" not in summary
    # The signature is checked last, only for an immutable release on main that
    # comes after the version of the repository.
    assert signed_by(result) == (
        ["sign-tag.sh verify v1.2.0 abc123 Someone/blueprint"] if not signed else []
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_verification_asks_github_again_after_a_failure(tmp_path: Path) -> None:
    result = run_the_verify_step(tmp_path, "true", "ahead", signed=True, failures=2)

    assert result.returncode == 0, result.stdout + result.stderr
    # The first question three times, the last of which GitHub answers, 10 and 20
    # seconds apart.
    assert result.commands[:4] == [IMMUTABLE] * 3 + [
        "api repos/Someone/blueprint/commits/v1.2.0 --jq .sha"
    ]
    assert result.stubbed == [
        "sleep 10",
        "sleep 20",
        "sign-tag.sh verify v1.2.0 abc123 Someone/blueprint",
    ]
    assert "is immutable, on its main, no older than v1.1.0 and signed" in (
        result.summary
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_every_question_gets_its_answer_after_a_failure(tmp_path: Path) -> None:
    # One failure before the first answer, whose body gh prints too.
    result = run_the_verify_step(tmp_path, "true", "ahead", signed=True, failures=1)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "::error::" not in result.stdout
    # The commit, not the body of the error before it, goes into the comparison.
    assert (
        "api repos/Someone/blueprint/compare/abc123...main --jq .status"
        in result.commands
    )
    assert signed_by(result) == ["sign-tag.sh verify v1.2.0 abc123 Someone/blueprint"]
    assert "is immutable, on its main, no older than v1.1.0 and signed" in (
        result.summary
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_signature_that_could_not_be_checked_fails_but_refuses_nothing(
    tmp_path: Path,
) -> None:
    result = run_the_verify_step(tmp_path, "true", "ahead", signed=True, unchecked=True)

    assert result.returncode == 1
    assert (
        "::error::The signature of the release v1.2.0 of Someone/blueprint could not"
        " be checked; nothing has changed, and the next run checks it again."
    ) in result.stdout.splitlines()
    assert signed_by(result) == ["sign-tag.sh verify v1.2.0 abc123 Someone/blueprint"]
    # Not a refusal: gitsign, GitHub or Sigstore didn't answer.
    assert result.summary == ""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_github_without_an_answer_fails_the_update_but_refuses_nothing(
    tmp_path: Path,
) -> None:
    result = run_the_verify_step(tmp_path, "true", "ahead", signed=True, failures=3)

    assert result.returncode == 1
    assert "Bad Gateway" in result.stderr
    assert "::error::" not in result.stdout
    # Three times the first question, which GitHub never answers.
    assert result.commands == [IMMUTABLE] * 3
    assert slept(result) == ["sleep 10", "sleep 20"]
    # Not a refusal: GitHub didn't answer, and the next run asks again.
    assert result.summary == ""
    assert signed_by(result) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_version_that_github_doesnt_know_fails_but_refuses_nothing(
    tmp_path: Path,
) -> None:
    # The version of the repository isn't in the blueprint, or GitHub doesn't answer.
    result = run_the_verify_step(
        tmp_path, "true", "ahead", signed=True, since="missing"
    )

    assert result.returncode == 1
    assert (
        "::error::GitHub could not compare v1.1.0, the version of Someone/blueprint"
        " that this repository has, with the tag v1.2.0; nothing has changed, and the"
        " next run asks again."
    ) in result.stdout.splitlines()
    assert "Not Found" in result.stderr
    # Asked three times, as every question.
    compare = "api repos/Someone/blueprint/compare/v1.1.0...abc123 --jq .status"
    assert result.commands.count(compare) == 3
    assert result.summary == ""
    assert signed_by(result) == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_answers_without_a_version_fail_but_refuse_nothing(tmp_path: Path) -> None:
    result = run_the_verify_step(tmp_path, "true", "ahead", signed=True, old="")

    assert result.returncode == 1
    assert (
        "::error::.copier-answers.yml doesn't name the version of the blueprint that"
        " this repository has, so the bot can't tell whether v1.2.0 comes after it;"
        " nothing has changed."
    ) in result.stdout.splitlines()
    assert not any("...abc123" in call for call in result.commands)
    assert result.summary == ""
    assert signed_by(result) == []


# The step before every token of the release app, in every workflow: the same script,
# with the bot, what it needs the app for and what happens without it in its variables.
RELEASE_APP_CHECK = "Check that the release app is set up"


NO_RELEASE_APP = "names no release app in the variable RELEASE_AUTOMATION_CLIENT_ID"


NO_PRIVATE_KEY = (
    "has no private key of its release app in the secret"
    " RELEASE_AUTOMATION_PRIVATE_KEY of the environment release"
)


# Each job that acts as the release app, its bot, and whether its run fails without the
# app: a bot whose work is what the app does fails, one that only helps a pull request
# along warns, and the pull request goes on without it. The settings bot warns after a
# push, as the first one of a new repository comes before its app, and fails otherwise.
NOT_AFTER_A_PUSH = "${{ github.event_name != 'push' }}"
RELEASE_APP_BOTS: dict[tuple[str, str], tuple[str, bool]] = {
    ("after-checks.yml", "diagrams"): ("the diagram bot", False),
    ("after-checks.yml", "fixes"): ("the fix bot", False),
    ("after-checks.yml", "own-branch"): ("the fix bot", False),
    ("blueprint-update.yml", "update"): ("the blueprint bot", True),
    ("commands.yml", "fix"): ("the fix bot", False),
    ("dependabot-automerge.yml", "auto-merge"): ("the merge bot of Dependabot", False),
    ("diagrams.yml", "pull-request"): ("the diagram bot", False),
    ("docs-pictures.yml", "pull-request"): ("the picture bot", False),
    ("release.yml", "dependabot"): ("the Dependabot alert bot", False),
    ("release.yml", "github-action"): ("the release bot", False),
    ("release.yml", "release-please"): ("the release bot", False),
    ("renovate-fix.yml", "apply"): ("the fix bot of Renovate updates", False),
    ("renovate.yml", "renovate"): ("Renovate", True),
    ("renovate.yml", "repositories"): ("Renovate", True),
    ("rollout.yml", "plan"): ("the Rollout", True),
    ("rollout.yml", "rollout"): ("the Rollout", True),
    ("screenshot-bot.yml", "pull-request"): ("the screenshot bot", False),
    ("settings.yml", "check"): ("the settings bot", True),
    ("sync-issue-assistant.yml", "pull-request"): (
        "the sync bot of the issue assistant",
        False,
    ),
    ("update-branches.yml", "update"): ("the branch bot", False),
    ("upstream.yml", "nextcloud"): ("the upstream bot", True),
}


def tokens_of_an_app(root: Path) -> Iterator[tuple[str, str, int]]:
    """The workflow, the job and the index of each step that asks for a token of an app."""
    for path in sorted((root / ".github/workflows").glob("*.yml")):
        jobs = workflow_steps.workflow(path.name, root).get("jobs") or {}
        for job_id, found in jobs.items():
            for index, step in enumerate(found.get("steps", [])):
                if "create-github-app-token" in step.get("uses", ""):
                    yield path.name, job_id, index


def tokens_of_the_release_app(root: Path) -> Iterator[tuple[str, str, int]]:
    """Each token of an app but those of the settings app."""
    for name, job_id, index in tokens_of_an_app(root):
        step = workflow_steps.job(name, job_id, root)["steps"][index]
        if step["with"]["client-id"] != SETTINGS_APP_CLIENT_ID:
            yield name, job_id, index


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_every_token_of_the_release_app_comes_after_its_check(
    projects: Mapping[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    script = workflow_steps.step("blueprint-update.yml", "update", RELEASE_APP_CHECK)[
        "run"
    ]
    checked = set()
    for name, job_id, index in tokens_of_the_release_app(root):
        steps = workflow_steps.job(name, job_id, root)["steps"]
        token = steps[index]
        where = f"{name}/{job_id}/{token['name']}"
        assert token["with"]["client-id"] == "${{ vars.RELEASE_AUTOMATION_CLIENT_ID }}"
        # One check in the job, before each of its tokens, which only a set-up app asks
        # for: a token without the app fails, and says only that its input is missing.
        checks = [
            i for i, found in enumerate(steps) if found.get("name") == RELEASE_APP_CHECK
        ]
        assert len(checks) == 1, where
        assert checks[0] < index, where
        assert "steps.release-app.outputs.ready == 'true'" in token["if"], where
        check = steps[checks[0]]
        assert check["id"] == "release-app"
        # The same script everywhere, so that every bot says it the same way.
        assert check["run"] == script, where
        env = check["env"]
        assert env["CLIENT_ID"] == "${{ vars.RELEASE_AUTOMATION_CLIENT_ID }}"
        assert env["KEY_SET"] == "${{ secrets.RELEASE_AUTOMATION_PRIVATE_KEY != '' }}"
        bot, required = RELEASE_APP_BOTS[name, job_id]
        fails = "true" if required else "false"
        if name == "settings.yml":
            fails = NOT_AFTER_A_PUSH
        assert (env["BOT"], env["REQUIRED"]) == (bot, fails)
        assert env["TASK"], where
        assert env["WITHOUT"], where
        checked.add((name, job_id))
        if required:
            continue
        # A run that goes on without the app uses its token only once there is one, or
        # takes the token of the job in its place.
        output = f"steps.{token['id']}.outputs.token"
        for later in steps[index + 1 :]:
            uses = str({key: value for key, value in later.items() if key != "if"})
            if output not in uses:
                continue
            instead = uses.count(f"{output} || ") == uses.count(output)
            assert instead or f"{output} != ''" in later.get("if", ""), (
                f"{where} → {later.get('name')}"
            )
    if project == "blueprint":
        assert checked == set(RELEASE_APP_BOTS)
    else:
        # Every kind has the bots that the blueprint hands on, a Nextcloud app the
        # upstream bot too; Renovate runs from the blueprint for its owner.
        handed_on = {
            ("after-checks.yml", "diagrams"),
            ("after-checks.yml", "fixes"),
            ("after-checks.yml", "own-branch"),
            ("blueprint-update.yml", "update"),
            ("commands.yml", "fix"),
            ("dependabot-automerge.yml", "auto-merge"),
            ("diagrams.yml", "pull-request"),
            ("release.yml", "dependabot"),
            ("release.yml", "github-action"),
            ("release.yml", "release-please"),
            ("renovate-fix.yml", "apply"),
            ("screenshot-bot.yml", "pull-request"),
            ("settings.yml", "check"),
            ("update-branches.yml", "update"),
        }
        if project == "nextcloud-app":
            handed_on.add(("upstream.yml", "nextcloud"))
        assert checked == handed_on


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_no_token_of_the_release_app_has_every_permission_of_the_app(
    projects: Mapping[str, Path], project: str
) -> None:
    """A token that asks for no permission gets every permission of the installation,
    the administration and the workflows too."""
    root = ROOT if project == "blueprint" else projects[project]
    # The tokens of the settings app too.
    for name, job_id, index in tokens_of_an_app(root):
        job = workflow_steps.job(name, job_id, root)
        token = {"steps": [job["steps"][index]]}
        assert app_permissions(token), f"{name}/{job_id}/{job['steps'][index]['name']}"


# The permissions of the token of the settings bot, by the names of the inputs of the
# token action: what settings apply writes, and what it only reads.
SETTINGS_TOKEN = {
    "administration": "write",
    "actions-variables": "write",
    "issues": "write",
    "pages": "write",
    # The environments and the branches that may use them.
    "actions": "read",
    # The files of the community standards.
    "contents": "read",
    # The names of the secrets of the environments.
    "environments": "read",
}


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_settings_bot_asks_for_a_token_with_only_what_it_needs(
    projects: Mapping[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("settings.yml", "check", root)

    assert app_permissions(job) == SETTINGS_TOKEN
    # The settings app, once it is set up, and the release app until then: each
    # token asks for the same, for this repository alone.
    tokens = steps_using(job, "actions/create-github-app-token")
    assert [token["id"] for token in tokens] == ["settings-token", "app"]
    for token in tokens:
        assert app_permissions({"steps": [token]}) == SETTINGS_TOKEN
        assert not {"owner", "repositories"} & set(token["with"])
    # The token may write what each part of the settings writes with.
    names = {name: key for name, key, _ in RELEASE_APP_PERMISSIONS}
    for part, needed in PERMISSIONS.items():
        for name in needed:
            key = names[name].replace("_", "-")
            assert SETTINGS_TOKEN[key] == "write", (part, name)
    # Its explanation names every permission that it asks for, as the settings page of
    # the app does.
    explanation = workflow_steps.step_in(job, "Explain a refused token")
    assert explanation["if"] == "failure() && steps.app.outcome == 'failure'"
    keys = {key.replace("_", "-"): name for name, key in names.items()}
    for key in SETTINGS_TOKEN:
        assert f"*{keys[key]}*" in explanation["run"], key


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_settings_bot_says_what_a_refused_token_lacks(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path, "settings.yml", "check", "Explain a refused token"
    )

    assert done.returncode == 0
    [error] = done.stdout.splitlines()
    assert error.startswith("::error::GitHub refused a token of the release app")
    assert "most often because the app lacks one of the permissions" in error
    assert done.summary.startswith(
        "### The release app refused the token of the settings bot\n\n"
    )
    assert "No setting has changed." in done.summary
    assert "under *Permissions & events*" in done.summary
    assert "run the workflow *Settings* again" in done.summary
    # Not every refusal is a missing permission: the other causes have their fixes.
    assert "Most often the app lacks one of them" in done.summary
    assert (
        "RELEASE_AUTOMATION_PRIVATE_KEY that doesn't belong to the app" in done.summary
    )
    assert "add the repository to its installation" in done.summary
    assert "an outage of GitHub (run the workflow again)" in done.summary
    assert done.calls == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id", "event"),
    [
        *((name, job_id, "schedule") for name, job_id in sorted(RELEASE_APP_BOTS)),
        ("settings.yml", "check", "push"),
    ],
    ids=lambda part: part,
)
def test_each_bot_says_that_it_needs_the_release_app(
    tmp_path: Path, name: str, job_id: str, event: str
) -> None:
    bot, required = RELEASE_APP_BOTS[name, job_id]
    env = workflow_steps.step(name, job_id, RELEASE_APP_CHECK)["env"]
    given = {"CLIENT_ID": "", "KEY_SET": "false"}
    if env["REQUIRED"] == NOT_AFTER_A_PUSH:
        required = event != "push"
        given["REQUIRED"] = str(required).lower()
    done = workflow_steps.run_step(tmp_path, name, job_id, RELEASE_APP_CHECK, env=given)

    level = "error" if required else "warning"
    sentence = (
        f"This repository {NO_RELEASE_APP}, which {bot} needs to {env['TASK']};"
        f" {env['WITHOUT']}."
    )
    assert done.stdout.splitlines() == [f"::{level}::{sentence}"]
    assert done.summary.startswith(
        f"### {bot[0].upper()}{bot[1:]} needs the release app of the owner\n\n"
        f"{sentence} The release app is a GitHub App of the owner, "
    )
    assert (
        "`python3 .github/blueprint.py app register` registers the app" in done.summary
    )
    assert done.summary.endswith(
        f" Once they are done, {bot} can {env['TASK']} in its next run.\n"
    )
    # A bot whose work is the app's fails; any other goes on, without the token.
    assert done.returncode == (1 if required else 0)
    assert done.outputs == {}
    assert done.calls == []


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id"),
    [("blueprint-update.yml", "update"), ("update-branches.yml", "update")],
)
def test_a_bot_says_that_its_release_app_lacks_the_private_key(
    tmp_path: Path, name: str, job_id: str
) -> None:
    bot, required = RELEASE_APP_BOTS[name, job_id]
    done = workflow_steps.run_step(
        tmp_path,
        name,
        job_id,
        RELEASE_APP_CHECK,
        env={"CLIENT_ID": "Iv23liOcto", "KEY_SET": "false"},
    )

    assert done.stdout.startswith(
        f"::{'error' if required else 'warning'}::This repository {NO_PRIVATE_KEY},"
        f" which {bot} needs to "
    )
    assert NO_PRIVATE_KEY in done.summary
    assert done.returncode == (1 if required else 0)
    assert done.outputs == {}


def test_the_release_bot_does_nothing_of_a_release_without_the_release_app() -> None:
    """The settings as code let no workflow open a pull request with the token of its
    job, so release-please without the app failed every push to a new repository."""
    steps = workflow_steps.job("release.yml", "release-please")["steps"]
    names = [found.get("name") for found in steps]
    first = names.index("Have the release pull request rebuilt on the current main")
    # What is left without the app needs no release pull request: a draft that waits,
    # and which of the later jobs have work.
    without = {
        "Take up a release that an earlier run left as a draft",
        "Say on the release pull request why its checks wait",
        "Look which jobs have work",
        "Wait until Harden-Runner has removed Docker",
    }
    for found in steps[first:]:
        needs_it = "steps.app.outputs.token != ''" in found.get("if", "")
        assert needs_it is (found["name"] not in without), found["name"]
    release = workflow_steps.step_in(
        {"steps": steps}, "Update the release pull request, or create the release"
    )
    assert release["with"]["token"] == "${{ steps.app.outputs.token }}"


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_blueprint_bot_says_what_its_release_app_lacks(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        RELEASE_APP_CHECK,
        env={"CLIENT_ID": "", "KEY_SET": "false"},
    )

    # In full, as the run of a bot that fails shows it.
    assert done.stdout.splitlines() == [
        f"::error::This repository {NO_RELEASE_APP}, which the blueprint bot needs to"
        " push an update and open its pull request; nothing has changed."
    ]
    assert done.summary == (
        "### The blueprint bot needs the release app of the owner\n\n"
        f"This repository {NO_RELEASE_APP}, which the blueprint bot needs to push an"
        " update and open its pull request; nothing has changed. The release app is a"
        " GitHub App of the owner, whose token may do what the token of a job can't:"
        " start the checks of a pull request, change a workflow and apply the"
        " settings.\n\n"
        "`python3 .github/blueprint.py app register` registers the app, sets its private"
        " key and opens the pull request that names it in `.github/repository.toml`;"
        " `python3 .github/blueprint.py checklist` shows what is left, such as its"
        " installation and the settings. Once they are done, the blueprint bot can push an update and"
        " open its pull request in its next run.\n"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id"),
    [("blueprint-update.yml", "update"), ("update-branches.yml", "update")],
)
def test_a_bot_goes_on_with_its_release_app(
    tmp_path: Path, name: str, job_id: str
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        name,
        job_id,
        RELEASE_APP_CHECK,
        env={"CLIENT_ID": "Iv23liOcto", "KEY_SET": "true"},
    )

    assert done.returncode == 0
    assert done.stdout == ""
    assert done.summary == ""
    assert done.outputs == {"ready": "true"}


# The optional settings app: a second GitHub App of the owner with only the permissions
# of the settings, which the settings bot and the blueprint bot take once the variable
# and the secret name it, so that the release app needs no Administration.
SETTINGS_APP_CHECK = "Check whether the settings app is set up"


SETTINGS_APP_CLIENT_ID = "${{ vars.SETTINGS_APP_CLIENT_ID }}"


SETTINGS_APP_KEY = "${{ secrets.SETTINGS_APP_PRIVATE_KEY }}"


SETTINGS_APP_BOTS = {
    ("blueprint-update.yml", "update"): "the blueprint bot",
    ("release.yml", "dependabot"): "the Dependabot alert bot",
    ("settings.yml", "check"): "the settings bot",
}


HALF_CLIENT = (
    "names a settings app in the variable SETTINGS_APP_CLIENT_ID, but has no private"
    " key of it in the secret SETTINGS_APP_PRIVATE_KEY of the environment release"
)


HALF_KEY = (
    "has a private key of a settings app in the secret SETTINGS_APP_PRIVATE_KEY of the"
    " environment release, but names no settings app in the variable"
    " SETTINGS_APP_CLIENT_ID"
)


WIDEN = "Let the actions of the update start"


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_only_the_settings_bot_and_the_blueprint_bot_take_the_settings_app(
    projects: Mapping[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    script = workflow_steps.step("settings.yml", "check", SETTINGS_APP_CHECK)["run"]
    found = set()
    for name, job_id, index in tokens_of_an_app(root):
        steps = workflow_steps.job(name, job_id, root)["steps"]
        token = steps[index]
        if token["with"]["client-id"] != SETTINGS_APP_CLIENT_ID:
            # Every other token is the release app's, with its key alone.
            assert "SETTINGS_APP" not in str(token), f"{name}/{job_id}"
            continue
        where = f"{name}/{job_id}/{token['name']}"
        found.add((name, job_id))
        assert token["id"] == "settings-token", where
        assert token["with"]["private-key"] == SETTINGS_APP_KEY, where
        # For the repository of the run alone.
        assert not {"owner", "repositories"} & set(token["with"]), where
        assert token["if"] == "steps.settings-app.outputs.ready == 'true'", where
        checks = [
            i for i, step in enumerate(steps) if step.get("name") == SETTINGS_APP_CHECK
        ]
        assert len(checks) == 1, where
        assert checks[0] < index, where
        check = steps[checks[0]]
        assert check["id"] == "settings-app", where
        # The same script in both bots, so that both say it the same way.
        assert check["run"] == script, where
        assert check["env"]["CLIENT_ID"] == SETTINGS_APP_CLIENT_ID
        assert check["env"]["KEY_SET"] == (
            "${{ secrets.SETTINGS_APP_PRIVATE_KEY != '' }}"
        )
        assert check["env"]["BOT"] == SETTINGS_APP_BOTS[name, job_id], where
        assert check["env"]["INSTEAD"], where
        # The key lives in the environment release, which only main may use.
        job = workflow_steps.job(name, job_id, root)
        assert job["environment"]["name"] == "release", where
    assert found == set(SETTINGS_APP_BOTS)


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_settings_bot_takes_the_settings_app_in_place_of_the_release_app(
    projects: Mapping[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("settings.yml", "check", root)
    names = names_of(job)
    steps = job["steps"]
    settings_check = names.index(SETTINGS_APP_CHECK)
    release_check = names.index(RELEASE_APP_CHECK)
    settings_token = names.index("Create a token of the settings app")
    release_token = names.index("Create a token of the release app")
    explain = names.index("Explain a refused token of the settings app")
    apply_step = names.index("Apply the settings as code")
    assert settings_check < release_check < settings_token < release_token
    assert release_token < explain < apply_step
    # Without the settings app, the release app as before; with it, the release app
    # is neither checked nor asked for a token.
    assert steps[release_check]["if"] == "steps.settings-app.outputs.ready != 'true'"
    assert steps[release_token]["if"] == "steps.release-app.outputs.ready == 'true'"
    assert steps[apply_step]["env"] == {
        "GH_TOKEN": "${{ steps.settings-token.outputs.token || steps.app.outputs.token }}"
    }
    # The settings app gets the request of the release app: only what the settings
    # need, which zizmor accepts as it is.
    token = steps[settings_token]
    assert app_permissions({"steps": [token]}) == app_permissions(
        {"steps": [steps[release_token]]}
    )
    text = (root / ".github/workflows/settings.yml").read_text(encoding="utf-8")
    assert "zizmor: ignore" not in text
    # A refused token says what the app needs, and nothing falls back on the
    # release app.
    assert steps[explain]["if"] == (
        "failure() && steps.settings-token.outcome == 'failure'"
    )
    assert "continue-on-error" not in token


@pytest.mark.parametrize("project", ["blueprint", *KINDS])
def test_the_blueprint_bot_widens_the_allowed_actions_only_with_the_settings_app(
    projects: Mapping[str, Path], project: str
) -> None:
    root = ROOT if project == "blueprint" else projects[project]
    job = workflow_steps.job("blueprint-update.yml", "update", root)
    names = names_of(job)
    steps = job["steps"]
    token = steps[names.index("Create a token of the settings app")]
    verify = names.index("Verify the release before updating to it")
    update = names.index("Update to the latest release of the blueprint")
    widen = names.index(WIDEN)
    commit = names.index("Commit the update and open its pull request")
    # After the verified release is rendered, before the push.
    assert verify < update < widen < commit
    # Only the Administration that the list of the allowed actions needs, and a token
    # that GitHub refuses leaves the update as it was without the settings app.
    assert token["with"] == {
        "client-id": SETTINGS_APP_CLIENT_ID,
        "private-key": SETTINGS_APP_KEY,
        "permission-administration": "write",
    }
    assert token["continue-on-error"] is True
    step = steps[widen]
    assert step["if"] == "steps.settings-app.outputs.ready == 'true'"
    assert step["env"] == {"GH_TOKEN": "${{ steps.settings-token.outputs.token }}"}
    # The bot of main, copied before the update, reads the settings of the update.
    assert (
        'python3 "$RUNNER_TEMP/blueprint-tool/blueprint.py" --repo'
        ' "$GITHUB_REPOSITORY" settings widen'
    ) in step["run"]
    # No other step sees the token of the settings app, and the release app's has
    # no Administration, as before.
    for other in steps:
        if other is not step:
            assert "steps.settings-token" not in str(other.get("env", {}))
    release = steps[names.index("Create a token of the release app")]
    assert "permission-administration" not in release["with"]
    # The step that renders the update holds no token at all.
    assert "env" not in steps[update] or not [
        value for value in steps[update]["env"].values() if "token" in str(value)
    ]


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id"), sorted(SETTINGS_APP_BOTS), ids=lambda part: part
)
def test_a_bot_takes_the_settings_app_once_both_halves_are_set(
    tmp_path: Path, name: str, job_id: str
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        name,
        job_id,
        SETTINGS_APP_CHECK,
        env={"CLIENT_ID": "Iv23liSettings", "KEY_SET": "true"},
    )

    assert done.returncode == 0
    assert done.stdout == ""
    assert done.summary == ""
    assert done.outputs == {"ready": "true"}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id"), sorted(SETTINGS_APP_BOTS), ids=lambda part: part
)
def test_a_bot_without_the_settings_app_says_nothing(
    tmp_path: Path, name: str, job_id: str
) -> None:
    # The settings app is optional: without it, every bot works as it did before.
    done = workflow_steps.run_step(
        tmp_path,
        name,
        job_id,
        SETTINGS_APP_CHECK,
        env={"CLIENT_ID": "", "KEY_SET": "false"},
    )

    assert done.returncode == 0
    assert done.stdout == ""
    assert done.summary == ""
    assert done.outputs == {}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("name", "job_id", "env", "missing"),
    [
        (*bot, env, missing)
        for bot in sorted(SETTINGS_APP_BOTS)
        for env, missing in (
            ({"CLIENT_ID": "Iv23liSettings", "KEY_SET": "false"}, HALF_CLIENT),
            ({"CLIENT_ID": "", "KEY_SET": "true"}, HALF_KEY),
        )
    ],
)
def test_a_bot_says_what_the_settings_app_lacks_and_goes_on(
    tmp_path: Path, name: str, job_id: str, env: dict[str, str], missing: str
) -> None:
    bot = SETTINGS_APP_BOTS[name, job_id]
    instead = workflow_steps.step(name, job_id, SETTINGS_APP_CHECK)["env"]["INSTEAD"]
    done = workflow_steps.run_step(tmp_path, name, job_id, SETTINGS_APP_CHECK, env=env)

    sentence = f"This repository {missing}, so {bot} goes on without it: {instead}."
    assert done.stdout.splitlines() == [f"::warning::{sentence}"]
    assert done.summary.startswith(
        f"### The settings app is set up only in part\n\n{sentence} The settings app"
        " is an optional second GitHub App of the owner"
    )
    assert "docs/own-account.md#8-the-settings-app-optional" in done.summary
    assert done.summary.endswith(
        f" Once both are set, {bot} takes the settings app in its next run.\n"
    )
    # A warning: the bot goes on with the release app.
    assert done.returncode == 0
    assert done.outputs == {}


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_blueprint_bot_widens_the_allowed_actions_before_the_push(
    tmp_path: Path,
) -> None:
    widened = "GitHub now lets Octo/repo start these patterns as well:\n- new/action@*"
    done = workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        WIDEN,
        env={"GH_TOKEN": "ghs_settings"},
        stubs={"python3": workflow_steps.recording("python3", f"echo '{widened}'")},
    )

    assert done.returncode == 0
    assert done.stubbed == [
        f"python3 {done.runner_temp.as_posix()}/blueprint-tool/blueprint.py --repo"
        f" {workflow_steps.REPOSITORY} settings widen"
    ]
    assert done.stdout == widened + "\n"
    assert done.summary == (
        f"### The allowed actions of the update\n```\n{widened}\n```\n"
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_list_that_cant_grow_leaves_the_update_as_it_was(tmp_path: Path) -> None:
    # Settings with the markers of a conflict, or an answer of GitHub that fails: the
    # update goes on, and its pull request waits as it did before.
    refused = "blueprint.py: Invalid statement (at line 1, column 1)"
    done = workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        WIDEN,
        env={"GH_TOKEN": "ghs_settings"},
        stubs={
            "python3": workflow_steps.recording(
                "python3", f"echo '{refused}' >&2; exit 2"
            )
        },
    )

    assert done.returncode == 0
    assert done.stdout.splitlines() == [
        refused,
        "::warning::The list of the allowed actions could not grow by the patterns of"
        " the update; its pull request may wait for settings apply from its branch.",
    ]
    assert refused in done.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_a_refused_token_of_the_settings_app_leaves_the_update_as_it_was(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "blueprint-update.yml",
        "update",
        WIDEN,
        env={"GH_TOKEN": ""},
        stubs={"python3": workflow_steps.recording("python3")},
    )

    assert done.returncode == 0
    assert done.stubbed == []
    assert done.stdout.startswith(
        "::warning::GitHub refused a token of the settings app, which may not be"
        " installed on this repository or may lack Administration;"
    )
    assert done.summary == ""


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_settings_bot_explains_a_refused_token_of_the_settings_app(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path, "settings.yml", "check", "Explain a refused token of the settings app"
    )

    assert done.returncode == 0
    assert done.stdout.startswith("::error::GitHub refused a token of the settings app")
    assert done.summary.startswith("### GitHub refused a token of the settings app\n")
    assert "No setting has changed." in done.summary
    assert "docs/own-account.md#8-the-settings-app-optional" in done.summary
