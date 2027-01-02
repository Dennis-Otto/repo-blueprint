"""Tests of the template: website."""

from __future__ import annotations

import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import workflow_steps
from PIL import Image
from shared import (
    load_yaml,
)
from shell import BASH, in_bash
from workflow_steps import (
    Answer,
    condition_of,
    exact,
    job_in,
    parse,
    step_in,
)

from blueprint import (
    diagrams,
)
from blueprint.pr_report import WEBSITE_ARTIFACT, WEBSITE_DAYS
from blueprint.site_check import check as check_site
from test_template.rendering import (
    KINDS,
    LOCK,
    ROOT,
    UV_PIP,
    WITH_JQ,
    after_the_checks_job,
    app_permissions,
    footer_of,
    job_with,
    names_of,
    renovate_rules,
    run_after_the_checks,
    script_of,
    step_named,
    steps_using,
    values_of,
    workflows,
)


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_check_docs_keeps_the_website_of_a_pull_request(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The artifact that the report of the PR coach links, by the name it looks for.
    root = ROOT if kind == "blueprint" else projects[kind]
    docs = (root / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    step = step_named(docs, "Keep the website of the pull request")
    # Pinned to the commit of a release, which Renovate moves on.
    assert re.fullmatch(r"actions/upload-artifact@[0-9a-f]{40}", step.pop("uses"))
    assert step == {
        "name": "Keep the website of the pull request",
        "if": "${{ !cancelled() && steps.build.outcome == 'success'"
        " && (github.event_name == 'pull_request'"
        " || steps.site.outputs.keep == 'true') }}",
        # A second try follows when GitHub's artifact service fails (#1095).
        "id": "website",
        "continue-on-error": True,
        "timeout-minutes": 5,
        "with": {
            "name": WEBSITE_ARTIFACT,
            "path": "site",
            "retention-days": WEBSITE_DAYS,
            "include-hidden-files": True,
        },
    }


def run_the_search_for_the_website(
    tmp_path: Path, root: Path, event: str, pages: str, fork: bool, private: bool
) -> tuple[str, str]:
    """The step of the check docs that looks for the website, in the checkout root, with
    the fake gh answering as GitHub Pages does: its build type, or 404 where it is off;
    returns what the step printed and its outputs, each on a line of its own."""
    found = "api repos/o/r/pages --jq .build_type"
    answer = (
        exact(found, f"{pages}\n")
        if pages
        else exact(found, code=1, err="gh: Not Found (HTTP 404)\n")
    )
    done = workflow_steps.run_step(
        tmp_path,
        "docs.yml",
        "docs",
        "Look for the website",
        answers=[answer],
        env={
            "EVENT": event,
            "FORK": str(fork).lower(),
            "PRIVATE": str(private).lower(),
            "GITHUB_REF": "refs/pull/1/merge"
            if event == "pull_request"
            else "refs/heads/main",
        },
        workspace=root,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout, "".join(
        f"{name}={value}\n" for name, value in done.outputs.items()
    )


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("failures", "private", "outputs"),
    [
        # A moment in which GitHub fails.
        (1, "false", {"build": "true", "publish": "true"}),
        # It never answers: the job that publishes the website tries it.
        (3, "false", {"build": "true", "publish": "true"}),
        # GitHub Pages seldom publishes a private repository: its run keeps what it
        # built.
        (3, "true", {"build": "true", "keep": "true"}),
    ],
)
def test_an_error_of_github_leaves_no_website_of_a_merge_behind(
    projects: Mapping[str, Path],
    tmp_path: Path,
    failures: int,
    private: str,
    outputs: dict[str, str],
) -> None:
    # Every error counted as a repository without GitHub Pages: the run was green, and
    # the website stayed as it was until the next merge.
    found = "api repos/o/r/pages --jq .build_type"
    done = workflow_steps.run_step(
        tmp_path,
        "docs.yml",
        "docs",
        "Look for the website",
        answers=[
            *[Answer(re.escape(found), page=502, once=True)] * failures,
            exact(found, "workflow\n"),
        ],
        env={
            "EVENT": "push",
            "FORK": "false",
            "PRIVATE": private,
            "GITHUB_REF": "refs/heads/main",
        },
        stubs={"sleep": workflow_steps.recording("sleep")},
        workspace=projects["generic"],
    )

    assert done.returncode == 0, done.stderr
    assert done.outputs == outputs
    assert done.stubbed == ["sleep 10", "sleep 20", "sleep 0"][:failures]
    assert "doesn't publish from GitHub Actions" not in done.stdout


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
@pytest.mark.parametrize(
    ("project", "event", "pages", "fork", "output", "notice", "private"),
    [
        # Every pull request builds the website as the check docs.
        ("generic", "pull_request", "workflow", False, "build=true\n", "", False),
        # GitHub Pages publishes a private repository only on a paid plan: main
        # keeps the website as its artifact until it does.
        (
            "generic",
            "push",
            "",
            False,
            "build=true\nkeep=true\n",
            "the run keeps the website as its artifact website",
            True,
        ),
        # A private repository whose plan has GitHub Pages publishes it.
        ("generic", "push", "workflow", False, "build=true\npublish=true\n", "", True),
        # main publishes what it built where GitHub Pages publishes from a workflow.
        ("generic", "push", "workflow", False, "build=true\npublish=true\n", "", False),
        (
            "generic",
            "push",
            "",
            False,
            "build=true\n",
            "doesn't publish from GitHub Actions",
            False,
        ),
        # A run by hand publishes it as well, and the weekly one only builds it.
        (
            "generic",
            "workflow_dispatch",
            "workflow",
            False,
            "build=true\npublish=true\n",
            "",
            False,
        ),
        ("generic", "schedule", "workflow", False, "build=true\n", "", False),
        # The blueprint's Dashboard publishes it with the dashboard; main only builds it.
        (
            "blueprint",
            "push",
            "workflow",
            False,
            "build=true\n",
            "dashboard.yml publishes",
            False,
        ),
        # A fork of the blueprint runs no Dashboard, so its Docs publishes the website.
        (
            "blueprint",
            "push",
            "workflow",
            True,
            "build=true\npublish=true\n",
            "",
            False,
        ),
        ("none", "push", "workflow", False, "", "No website here", False),
    ],
)
def test_the_docs_workflow_publishes_the_website_unless_another_workflow_does(
    projects: dict[str, Path],
    tmp_path: Path,
    project: str,
    event: str,
    pages: str,
    fork: bool,
    output: str,
    notice: str,
    private: bool,
) -> None:
    roots = {"blueprint": ROOT, "none": tmp_path}
    root = roots.get(project) or projects[project]

    printed, written = run_the_search_for_the_website(
        tmp_path, root, event, pages, fork, private
    )

    assert written == output
    assert (notice in printed) if notice else printed == ""


def test_the_search_for_the_website_knows_a_fork_and_a_private_repository() -> None:
    # The test above hands these values to the step itself.
    step = workflow_steps.step("docs.yml", "docs", "Look for the website")
    assert step["env"] == {
        "EVENT": "${{ github.event_name }}",
        "FORK": "${{ github.event.repository.fork }}",
        "PRIVATE": "${{ github.event.repository.private }}",
        "GH_TOKEN": "${{ github.token }}",
    }


# The variables that the settings bot sets to off where a private repository lacks
# GitHub Code Security (decision 0082).
WITH_CODE_SCANNING = "vars.CODE_SCANNING != 'off'"


WITHOUT_CODE_SCANNING = "vars.CODE_SCANNING == 'off'"


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_without_code_scanning_no_workflow_sends_its_findings_there(
    projects: Mapping[str, Path], kind: str
) -> None:
    # An upload to code scanning fails on a private repository without GitHub Code
    # Security, so each one waits for CODE_SCANNING, which a public repository never
    # sets: there every workflow uploads as before.
    root = ROOT if kind == "blueprint" else projects[kind]
    gated = set()
    for path in sorted((root / ".github/workflows").glob("*.yml")):
        jobs = parse(path.read_text(encoding="utf-8"))["jobs"]
        for job_id, job in jobs.items():
            uses = job.get("uses", "")
            if "/osv-scanner-reusable" in uses:
                assert job["with"]["upload-sarif"] == f"${{{{ {WITH_CODE_SCANNING} }}}}"
                gated.add(f"{path.name} {job_id}")
            for step in job.get("steps", []):
                action = step.get("uses", "")
                if action.startswith("github/codeql-action/upload-sarif@"):
                    assert WITH_CODE_SCANNING in condition_of(step), (path, step)
                    gated.add(f"{path.name} {step['name']}")
                # The audit of the Variants never uploads: each finding fails its leg.
                if action.startswith("zizmorcore/zizmor-action@") and (
                    step["with"].get("advanced-security") is not False
                ):
                    assert step["with"] == {
                        "advanced-security": f"${{{{ {WITH_CODE_SCANNING} }}}}",
                        "annotations": f"${{{{ {WITHOUT_CODE_SCANNING} }}}}",
                    }
                    gated.add(f"{path.name} {step['name']}")
                if action.startswith("actions/dependency-review-action@"):
                    assert condition_of(step) == "vars.DEPENDENCY_REVIEW != 'off'"
                    gated.add(f"{path.name} {step['name']}")
    expected = {
        "codeql.yml Upload the results",
        "quick-checks.yml Check dependency changes for known vulnerabilities",
        "osv-scanner.yml pull-request",
        "osv-scanner.yml repository",
        "scorecard.yml Upload results to code scanning",
        "zizmor.yml Check the workflows",
    }
    # The taint analysis of PHP, in the checks of the blueprint and of a Nextcloud app.
    php = {"blueprint": "ci-php.yml", "nextcloud-app": "ci.yml"}.get(kind)
    if php:
        expected.add(f"{php} Upload the paths to code scanning")
    assert gated == expected


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_scorecard_rates_a_private_repository_only_with_code_security(
    projects: Mapping[str, Path], kind: str
) -> None:
    # Its action supports no other private repository, where its run was red: the job
    # couldn't even check out the code, as its rights named no right to read it.
    root = ROOT if kind == "blueprint" else projects[kind]
    job = job_in(
        (root / ".github/workflows/scorecard.yml").read_text("utf-8"), "analysis"
    )
    assert condition_of(job) == (
        f"{WITH_CODE_SCANNING} || !github.event.repository.private"
    )
    # The published results allow a job no right to write but these two.
    assert job["permissions"] == {
        "contents": "read",
        "security-events": "write",
        "id-token": "write",
    }


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_without_code_scanning_codeql_does_not_analyze(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The terms of CodeQL allow it on private code only with GitHub Code Security or
    # Advanced Security: without it, the job passes and analyzes nothing.
    root = ROOT if kind == "blueprint" else projects[kind]
    job = job_in((root / ".github/workflows/codeql.yml").read_text("utf-8"), "codeql")
    names = names_of(job)
    skip = names.index("Skip the analysis without GitHub Code Security")
    assert names[skip + 1 : skip + 3] == [
        "Download the CodeQL of the action unless the runner has it",
        "Initialize the analysis",
    ]
    assert condition_of(job["steps"][skip]) == WITHOUT_CODE_SCANNING
    analysis = [
        step
        for step in job["steps"]
        if step.get("uses", "").startswith("github/codeql-action/")
        or step.get("name")
        in (
            "Download the CodeQL of the action unless the runner has it",
            "File the results of each language under its own category",
        )
    ]
    assert len(analysis) == 5
    for step in analysis:
        assert condition_of(step) == WITH_CODE_SCANNING, step


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_without_code_scanning_codeql_passes_with_a_notice(tmp_path: Path) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "codeql.yml",
        "codeql",
        "Skip the analysis without GitHub Code Security",
        workspace=ROOT,
    )

    assert done.returncode == 0, done.stderr
    assert "::notice::CodeQL doesn't analyze this repository" in done.stdout
    assert "GitHub Code Security or Advanced Security" in done.summary


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_without_the_dependency_review_osv_scanner_checks_the_lock_files(
    tmp_path: Path,
) -> None:
    done = workflow_steps.run_step(
        tmp_path,
        "quick-checks.yml",
        "dependency-review",
        "Leave the vulnerabilities to OSV-Scanner",
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("::notice title=Dependency review::GitHub doesn't")
    assert done.summary.startswith("### The dependency review\n\nGitHub doesn't")
    assert "osv-scanner (pull request)" in done.summary
    # The check that the step names is the job of the workflow OSV-Scanner.
    osv = parse((ROOT / ".github/workflows/osv-scanner.yml").read_text("utf-8"))
    assert osv["jobs"]["pull-request"]["name"] == "osv-scanner (pull request)"
    job = job_in(
        (ROOT / ".github/workflows/quick-checks.yml").read_text("utf-8"),
        "dependency-review",
    )
    fallback = step_in(job, "Leave the vulnerabilities to OSV-Scanner")
    assert condition_of(fallback) == "vars.DEPENDENCY_REVIEW == 'off'"


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_docs_workflow_builds_the_website_once_and_keeps_its_downloads_a_week(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    docs = (folder / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    # The check builds the website, and on main the same job hands it to GitHub Pages:
    # no job builds it a second time, and the required check keeps its name. The job
    # deploy publishes it, and the job website asks the published website.
    parsed = parse(docs)
    assert list(parsed["jobs"]) == ["docs", "deploy", "website"]
    job = job_in(parsed, "docs")
    assert job["name"] == "docs"
    assert job["outputs"]["publish"] == "${{ steps.site.outputs.publish }}"
    deploy = job_in(parsed, "deploy")
    assert deploy["needs"] == "docs"
    assert condition_of(deploy) == "needs.docs.outputs.publish == 'true'"
    # An artifact needs no permission: the job of the check still only reads.
    assert job["permissions"] == {"contents": "read", "pages": "read"}
    assert "      pages: read # whether GitHub Pages publishes" in docs
    names = names_of(job)
    build = names.index("Build the website")
    upload = step_in(job, "Hand the website to GitHub Pages")
    assert condition_of(upload) == "steps.site.outputs.publish == 'true'"
    assert upload["uses"].startswith("actions/upload-pages-artifact@")
    assert upload["with"]["path"] == "site"
    # Files and folders whose name starts with a dot, such as .well-known for
    # security.txt, reach the website; the action leaves them out otherwise.
    assert upload["with"]["include-hidden-files"] is True
    assert names.index(upload["name"]) > build

    # Material's cache of what its plugins download, as its documentation has it: one
    # for each ISO week and each configuration, which a run restores before the build,
    # or else the latest one of the same week, and which only a push saves, once.
    restore = step_in(job, "Restore the downloads of the website")
    save = step_in(job, "Keep the downloads of the website for the week")
    assert restore["uses"].startswith("actions/cache/restore@")
    assert save["uses"].startswith("actions/cache/save@")
    assert (
        names.index(restore["name"])
        < build
        < names.index(save["name"])
        < names.index(upload["name"])
    )
    # Badges and pictures show the state of now, so the build downloads them anew.
    fresh = step_in(job, "Download the badges and pictures anew")
    assert condition_of(fresh) == "steps.site.outputs.build == 'true'"
    assert names.index(restore["name"]) < names.index(fresh["name"]) < build
    installed = UV_PIP.search(values_of(job))
    assert installed
    lock = LOCK.search(installed[1])
    assert lock
    files = ("mkdocs.yml", ".github/mkdocs-blueprint.yml", lock[0])
    for name in files:
        assert (folder / name).is_file(), name
    week = "mkdocs-material-${{ steps.week.outputs.id }}-"
    hashed = ", ".join(f"'{name}'" for name in files)
    assert restore["with"]["key"] == f"{week}${{{{ hashFiles({hashed}) }}}}"
    assert restore["with"]["restore-keys"] == week
    assert save["with"]["key"] == "${{ steps.cache.outputs.cache-primary-key }}"
    assert condition_of(save) == (
        "steps.site.outputs.build == 'true' && github.event_name == 'push' &&"
        " steps.cache.outputs.cache-hit != 'true'"
    )
    # Where the plugins of Material keep their downloads, which no website moves, and
    # which git ignores.
    for step in (restore, save):
        assert step["with"]["path"] == ".cache"
    base = (folder / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert "cache_dir" not in base
    assert "/.cache/" in (folder / ".gitignore").read_text(encoding="utf-8").split("\n")


# What MkDocs wrote in the run 53343529416 of Dennis-Otto/homedarts-for-autodarts when a
# site gave no answer, before it ended with the error of a file that isn't there.
SLOW = (
    "WARNING -  Couldn't retrieve https://my.home-assistant.io/badges/blueprints.svg: "
    "HTTPSConnectionPool(host='my.home-assistant.io', port=443): Read timed out. "
    "(read timeout=5)\n"
)
CRASHED = (
    "FileNotFoundError: [Errno 2] No such file or directory: "
    "'.cache/plugin/privacy/assets/external/my.home-assistant.io/badges/blueprints.svg'\n"
)
BUSY = SLOW.partition(": HTTPS")[0] + ": 503 Server Error: Service Unavailable\n"
LIMITED = SLOW.partition(": HTTPS")[0] + ": 429 Client Error: Too Many Requests\n"
DOWN = SLOW.replace("Read timed out.", "Max retries exceeded with url: /badges")
REFUSED = SLOW.partition(": HTTPS")[0] + ": 404 Client Error: Not Found\n"
# The plugin never asks an address of the local network.
LOCAL = (
    "WARNING -  Couldn't retrieve http://10.0.0.1/x.svg: Destination is not allowed\n"
)
DEAD_LINK = "WARNING -  Doc file 'index.md' contains a link 'x.md', but the target is not found.\n"
# MkDocs, which writes the output of each call and ends with 1 while it has one.
MKDOCS = """printf 'mkdocs %s\\n' "$*" >> "$CALLS"
echo "INFO    -  Building documentation"
call="$(grep -c '^mkdocs' "$CALLS")"
[[ ! -f "$RUNNER_TEMP/build.$call" ]] || { cat "$RUNNER_TEMP/build.$call" >&2; exit 1; }
"""
SLEEP = """printf 'sleep %s\\n' "$*" >> "$CALLS"
"""


@pytest.mark.parametrize(
    ("builds", "code", "waits"),
    [
        ([], 0, []),
        ([SLOW + CRASHED], 0, ["sleep 10"]),
        ([BUSY, LIMITED], 0, ["sleep 10", "sleep 30"]),
        ([DOWN + BUSY], 0, ["sleep 10"]),
        # A site that stays away fails the build, as before.
        ([SLOW, SLOW, SLOW], 1, ["sleep 10", "sleep 30"]),
        # What a person has to fix fails at once, also beside a slow site.
        ([DEAD_LINK], 1, []),
        ([SLOW + DEAD_LINK], 1, []),
        ([REFUSED], 1, []),
        ([SLOW + REFUSED], 1, []),
        ([LOCAL], 1, []),
        ([CRASHED], 1, []),
        ([SLOW, DEAD_LINK], 1, ["sleep 10"]),
    ],
)
def test_the_website_builds_again_when_only_another_site_is_slow(
    tmp_path: Path, builds: list[str], code: int, waits: list[str]
) -> None:
    calls = tmp_path / "calls"
    calls.touch()
    done = workflow_steps.run_step(
        tmp_path,
        "docs.yml",
        "docs",
        "Build the website",
        env={"CALLS": calls.as_posix()},
        stubs={"mkdocs": MKDOCS, "sleep": SLEEP},
        files={
            f"$RUNNER_TEMP/build.{number}": text
            for number, text in enumerate(builds, start=1)
        },
    )

    assert done.returncode == code, done.stdout + done.stderr
    lines = calls.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("sleep")] == waits
    assert lines.count("mkdocs build --strict") == len(waits) + 1
    # The log has what each build said.
    assert all(text in done.stdout for text in builds)


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_check_docs_checks_the_website_that_it_built(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    docs = (folder / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    links = (folder / ".github/workflows/links.yml").read_text(encoding="utf-8")
    job = job_in(docs, "docs")
    build = step_in(job, "Build the website")
    assert build["id"] == "build"
    promises = step_in(job, "Check what the hooks of the website promise")
    address = step_in(job, "Lay out the address of the website")
    lychee = step_in(job, "Check the links and anchors of the website")
    website_map = step_in(job, "Check the links of the map of the website")
    project = step_in(job, "Check the website as this project does")
    [accessible] = steps_using(job, "actions/setup-node")
    publish = step_in(job, "Hand the website to GitHub Pages")
    steps = job["steps"]
    order = [
        steps.index(step)
        for step in (build, promises, address, lychee, website_map, project)
    ]
    assert order == sorted(order)
    assert order[-1] < steps.index(accessible) < steps.index(publish)
    # Each check of the built website runs once the build passed, also when the
    # check before it failed, so that one run names everything to fix.
    built = "!cancelled() && steps.build.outcome == 'success'"
    node = step_in(job, "Set up the accessibility check")
    a11y = step_in(job, "Check the accessibility of the website")
    for step in (promises, address, lychee, accessible, node, a11y):
        assert condition_of(step) == f"${{{{ {built} }}}}", step
    assert condition_of(project) == (
        f"${{{{ {built} && hashFiles('scripts/check-site.sh') != '' }}}}"
    )
    # What the hooks promise, with the languages for the job that publishes.
    assert promises["id"] == "promises"
    assert (
        'python3 "$script" site-check site --output "$GITHUB_OUTPUT"' in promises["run"]
    )
    assert job["outputs"]["languages"] == "${{ steps.promises.outputs.languages }}"
    assert address["env"] == {
        "ADDRESS": "${{ runner.temp }}/address",
        "ROOT": "${{ steps.promises.outputs.root }}",
    }
    # lychee of the Links workflow, from .github/lychee.sh, which downloads it through
    # the API, without the network and away from its rules; it fails on a broken link
    # and when it found none at all.
    script = '"$GITHUB_WORKSPACE/.github/lychee.sh"'
    assert 'bash .github/lychee.sh "${options[@]}" ' in script_of(
        links, "Check the links of the documentation"
    )
    assert lychee["working-directory"] == "site"
    assert lychee["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "ADDRESS": "${{ runner.temp }}/address",
    }
    assert lychee["run"] == (
        f'bash {script} "$RUNNER_TEMP/website-links.md" \\\n'
        "  --offline --include-fragments --root-dir \"$ADDRESS\" --no-progress '**/*.html'\n"
    )
    # llms.txt links full addresses, which lychee leaves out with --offline, so the
    # rule of site-check leads them to the files, unless the website has none.
    assert condition_of(website_map) == (
        f"${{{{ {built} && steps.promises.outputs.map != '' }}}}"
    )
    assert website_map["working-directory"] == "site"
    assert website_map["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "MAP": "${{ steps.promises.outputs.map }}",
    }
    assert website_map["run"] == (
        f'bash {script} "$RUNNER_TEMP/website-map-links.md" \\\n'
        '  --offline --no-progress --remap "$MAP" llms.txt\n'
    )
    # Each its own report, and neither leaves out a broken link.
    assert "--no-fail" not in lychee["run"] + website_map["run"]
    # The checks of the project alone, in a file that the blueprint never writes.
    assert project["run"] == "bash scripts/check-site.sh site"
    assert not (folder / "scripts/check-site.sh").exists()


@pytest.mark.parametrize("kind", ["blueprint", *KINDS])
def test_the_job_that_publishes_the_website_signs_and_asks_for_it(
    projects: dict[str, Path], kind: str
) -> None:
    folder = ROOT if kind == "blueprint" else projects[kind]
    for name, before in (("docs", "docs"), ("dashboard", "build")):
        path = folder / f".github/workflows/{name}.yml"
        if not path.exists():
            assert kind != "blueprint"
            continue
        text = path.read_text(encoding="utf-8")
        deploy = job_in(text, "deploy")
        assert deploy["permissions"] == {
            "attestations": "write",
            "id-token": "write",
            "pages": "write",
        }
        # Each permission says what it is for.
        assert (
            "      attestations: write # keeps the signed provenance of the website\n"
            "      id-token: write # proves to GitHub Pages and to Sigstore which"
            " workflow publishes\n"
            "      pages: write # publishes the website\n"
        ) in text
        steps = deploy["steps"]
        [published] = steps_using(deploy, "actions/deploy-pages")
        taken = next(
            step
            for step in steps
            if step.get("name", "").startswith("Take the website that GitHub Pages")
        )
        attested = step_in(deploy, "Attest the provenance of the website")
        waited = step_in(deploy, "Give Sigstore half a minute")
        again = step_in(deploy, "Attest the provenance of the website once more")
        said = step_in(deploy, "Say that Sigstore failed")
        # Nothing is published without its provenance: the website is taken, signed,
        # signed once more after a failure, and published only after a signature
        # (#1110).
        order = [taken, attested, waited, again, said, published]
        assert [steps.index(step) for step in order] == sorted(
            steps.index(step) for step in order
        )
        assert again["uses"] == attested["uses"]
        assert again["with"] == attested["with"]
        assert attested["id"] == "attest"
        assert again["id"] == "attest-again"
        assert condition_of(waited) == "steps.attest.outcome == 'failure'"
        assert condition_of(again) == "steps.attest.outcome == 'failure'"
        assert condition_of(said) == (
            "failure() && steps.attest-again.outcome == 'failure'"
        )
        assert "::error title=Sigstore failed::" in said["run"]
        # Only the first try may fail and let the job go on; a second failure fails
        # the job, so that GitHub Pages publishes nothing.
        assert [step for step in steps if "continue-on-error" in step] == [attested]
        assert attested["continue-on-error"] is True
        assert "if" not in published
        assert (attested["timeout-minutes"], again["timeout-minutes"]) == (3, 3)
        assert (waited["timeout-minutes"], published["timeout-minutes"]) == (1, 5)
        # The limits of the steps fit into that of the job, with two minutes for the
        # wait for Docker, which has none of its own.
        limits = [
            step["timeout-minutes"] for step in steps if "timeout-minutes" in step
        ]
        assert sum(limits) + 2 <= deploy["timeout-minutes"]
        # The job that holds the tokens for GitHub Pages and Sigstore reaches only
        # their hosts; one of its own, without a token, asks the published website,
        # on whatever domain it has.
        assert deploy["outputs"] == {
            "page_url": "${{ steps.deployment.outputs.page_url }}"
        }
        assert published["id"] == "deployment"
        website = job_in(text, "website")
        assert website["name"] == "ask the published website"
        assert website["needs"] == [before, "deploy"]
        assert website["permissions"] == {}
        asked = step_in(website, "Ask the published website for its pages")
        assert asked["env"]["PAGE_URL"] == "${{ needs.deploy.outputs.page_url }}"
        assert "Ask the published" not in " ".join(names_of(deploy))
        assert taken["uses"].startswith("actions/download-artifact@")
        # The check docs names the artifact of the try of its upload that kept it
        # (#1095).
        assert taken["with"]["name"] == (
            "${{ needs.docs.outputs.pages }}" if name == "docs" else "github-pages"
        )
        assert attested["uses"].startswith("actions/attest-build-provenance@")
        assert attested["with"]["subject-path"] == (
            "${{ runner.temp }}/pages/artifact.tar"
        )
        assert asked["env"]["LANGUAGES"] == (
            f"${{{{ needs.{before}.outputs.languages }}}}"
        )
    security = (folder / "SECURITY.md").read_text(encoding="utf-8")
    signer = "dashboard.yml" if kind == "blueprint" else "docs.yml"
    repository = "Dennis-Otto/" + (
        "repo-blueprint" if kind == "blueprint" else "demo-project"
    )
    assert "\n## Verify the website\n" in security
    assert (
        f"gh attestation verify artifact.tar --repo {repository} --signer-workflow"
        f" {repository}/.github/workflows/{signer}\n"
    ) in security


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_cache_of_the_website_belongs_to_the_iso_week(tmp_path: Path) -> None:
    docs = (ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    script = script_of(docs, "Name the cache of this week")
    output = tmp_path / "output"
    output.touch()
    assert BASH
    # The week of the ISO calendar, with its own year: 2026-W53 ends on 2027-01-03.
    before = datetime.datetime.now(datetime.UTC).isocalendar()
    subprocess.run(
        [BASH, "-c", script],
        env={**os.environ, "GITHUB_OUTPUT": str(output)},
        check=True,
    )
    after = datetime.datetime.now(datetime.UTC).isocalendar()

    weeks = {f"id={day.year}-{day.week:02d}\n" for day in (before, after)}
    assert output.read_text(encoding="utf-8") in weeks


@pytest.mark.skipif(BASH is None, reason="the step runs in bash, Git Bash on Windows")
def test_the_website_downloads_its_badges_anew_and_keeps_its_fonts(
    tmp_path: Path,
) -> None:
    docs = (ROOT / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    script = script_of(docs, "Download the badges and pictures anew")
    assert "find " in script
    assert BASH
    # Without a cache there is nothing to clean up, and the step still passes.
    subprocess.run([BASH, "-c", script], cwd=tmp_path, check=True)

    external = tmp_path / ".cache/plugin/privacy/assets/external"
    kept = [
        "fonts.gstatic.com/s/roboto/v51/a.woff2",
        "fonts.gstatic.com/s/roboto/v51/b.woff",
        "fonts.gstatic.com/s/roboto/v51/c.ttf",
        "fonts.googleapis.com/css.49ea35f2.css",
        "unpkg.com/mermaid@11/dist/mermaid.min.js",
    ]
    dropped = [
        "github.com/owner/name/actions/workflows/ci.yml/badge.svg",
        "api.scorecard.dev/projects/github.com/owner/name/badge.svg",
        "raw.githubusercontent.com/owner/name/main/_github/social-preview.png",
        "example.org/picture.jpg",
    ]
    for name in (*kept, *dropped):
        (external / name).parent.mkdir(parents=True, exist_ok=True)
        (external / name).write_text("x", encoding="utf-8")
    social = tmp_path / ".cache/plugin/social/card.png"
    social.parent.mkdir(parents=True)
    social.write_text("x", encoding="utf-8")

    subprocess.run([BASH, "-c", script], cwd=tmp_path, check=True)

    assert [name for name in kept if not (external / name).is_file()] == []
    assert [name for name in dropped if (external / name).exists()] == []
    assert social.is_file()


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_records_its_decisions(
    projects: dict[str, Path], kind: str
) -> None:
    decisions = projects[kind] / "docs/decisions"
    index = (decisions / "README.md").read_text(encoding="utf-8")
    for record in sorted(decisions.glob("0*.md")):
        if record.name != "0000-template.md":
            assert f"]({record.name})" in index, record.name
    assert (decisions / "0000-template.md").is_file()


def test_the_pr_coach_reads_every_coverage_report_of_the_checks() -> None:
    # The coach takes the report of the newest run of the tests, a workflow CI (...).
    step = script_of(
        after_the_checks_job("coach"),
        "Fetch the coverage reports of the head and of main",
    )
    assert 'startswith("CI (")' in step
    keep = set()
    for path in (ROOT / ".github/workflows").glob("ci-*.yml"):
        ci = path.read_text(encoding="utf-8")
        if "name: coverage\n" in ci:
            name = re.search(r"^name: (.+)$", ci, re.MULTILINE)
            assert name, path
            assert name[1].startswith("CI ("), name[1]
            keep.add(path.name)
    # Every kind of project with tests, the Node packages with the LCOV report of
    # their test runner, which the coach reads by its name.
    assert keep == {
        "ci-python.yml",
        "ci-github-action.yml",
        "ci-home-assistant.yml",
        "ci-php.yml",
        "ci-node.yml",
    }
    node = step_named(
        (ROOT / ".github/workflows/ci-node.yml").read_text(encoding="utf-8"),
        "Keep the coverage report",
    )
    assert condition_of(node) == "always() && hashFiles('lcov.info') != ''"
    assert node["with"]["path"] == "lcov.info"
    assert "--test-reporter-destination=lcov.info" in (
        ROOT / "template/[% if stack == 'node' %]package.json[% endif %].jinja"
    ).read_text(encoding="utf-8")
    # The job that kept a comment of its own is gone; the report holds the table.
    assert "\n  coverage:\n" not in (
        ROOT / ".github/workflows/after-checks.yml"
    ).read_text(encoding="utf-8")


# The runs of the head: the tests, which kept a report, after a run that was cancelled.
RUNS_OF_THE_HEAD = [
    {
        "databaseId": 8,
        "workflowDatabaseId": 2,
        "workflowName": "Docs",
        "conclusion": "success",
    },
    {
        "databaseId": 9,
        "workflowDatabaseId": 3,
        "workflowName": "CI (python)",
        "conclusion": "cancelled",
    },
    {
        "databaseId": 11,
        "workflowDatabaseId": 3,
        "workflowName": "CI (python)",
        "conclusion": "failure",
    },
]


@WITH_JQ
# The report of Cobertura, and that of the test runner of Node, which the coach
# reads as LCOV by its name.
@pytest.mark.parametrize("report", ["coverage.xml", "lcov.info"])
def test_the_pr_coach_fetches_the_coverage_of_the_head_and_of_main(
    tmp_path: Path, report: str
) -> None:
    runner = (tmp_path / "runner").as_posix()
    done = run_after_the_checks(
        tmp_path,
        "coach",
        "Fetch the coverage reports of the head and of main",
        {"run list": RUNS_OF_THE_HEAD, "run download": ""},
        # What the download of the head gives, which the fake gh doesn't write.
        files={f"$RUNNER_TEMP/head/{report}": ""},
    )

    assert done.returncode == 0, done.stderr
    calls = done.commands
    assert calls[0].startswith("run list --commit abc1234def --status completed ")
    assert calls[1] == f"run download 11 --name coverage --dir {runner}/head"
    # main: the newest run of the same workflow, as the fake answers with the runs.
    assert calls[2].startswith("run list --workflow 3 --branch main --event push ")
    assert calls[3] == f"run download 8 --name coverage --dir {runner}/base"
    assert done.outputs == {
        "head": f"{runner}/head/{report}",
        "base": f"{runner}/base/{report}",
    }
    assert not done.summary


@WITH_JQ
@pytest.mark.parametrize(
    "answers",
    [
        # The tests haven't ended, or ended without a result.
        {"run list": RUNS_OF_THE_HEAD[:2]},
        # Their run kept no report.
        {"run list": RUNS_OF_THE_HEAD, "run download.error": "no artifact"},
    ],
)
def test_the_pr_coach_reports_without_coverage_before_the_tests_kept_it(
    tmp_path: Path, answers: dict[str, object]
) -> None:
    done = run_after_the_checks(
        tmp_path,
        "coach",
        "Fetch the coverage reports of the head and of main",
        answers,
    )

    assert done.returncode == 0, done.stderr
    assert done.summary == (
        "No run of the tests of abc1234 kept a coverage report so far.\n"
    )
    assert done.outputs == {}
    assert not any("--branch main" in call for call in done.commands)


@WITH_JQ
@pytest.mark.parametrize(
    ("coverage", "expected"),
    [
        ("", "--coverage  --coverage-base "),
        (
            "/t/head/coverage.xml",
            "--coverage /t/head/coverage.xml --coverage-base /t/b",
        ),
    ],
)
def test_the_pr_coach_hands_the_coverage_to_its_report(
    tmp_path: Path, coverage: str, expected: str
) -> None:
    job = after_the_checks_job("coach")
    fetch = step_in(job, "Fetch the coverage reports of the head and of main")
    env = step_in(job, "Keep the one report of the PR coach up to date")["env"]
    assert env["COVERAGE"] == f"${{{{ steps.{fetch['id']}.outputs.head }}}}"
    assert env["COVERAGE_BASE"] == f"${{{{ steps.{fetch['id']}.outputs.base }}}}"
    done = run_after_the_checks(
        tmp_path,
        "coach",
        "Keep the one report of the PR coach up to date",
        {},
        {"python3": workflow_steps.recording("python3", "echo done")},
        NUMBER="7",
        COVERAGE=coverage,
        COVERAGE_BASE=coverage and "/t/b",
    )

    assert done.returncode == 0, done.stderr
    assert done.calls == []
    assert done.stubbed == [
        "python3 blueprint.py --repo o/r coach report abc1234def --pull 7 " + expected
    ]
    assert done.summary == "done\n"


def test_the_coverage_report_of_the_blueprint_names_every_file_by_its_path() -> None:
    # Each folder under source becomes a source of the report, relative to which it
    # names the files, such as cli.py for blueprint/cli.py; with several, the coverage
    # comment can't tell them apart. Packages and modules by name keep one, the root.
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    run = config["tool"]["coverage"]["run"]
    assert "source" not in run
    assert "blueprint" in run["source_pkgs"]


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_gives_a_heading_the_anchor_that_github_gives_it(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    # The extension of the anchors is the blueprint's, beside the hooks, and the
    # settings name it with the tag that puts its folder on the path of Python.
    name = ".github/github_anchors.py"
    assert (project / name).read_bytes() == (ROOT / name).read_bytes()
    owned = (project / ".github/blueprint/owned.txt").read_text(encoding="utf-8")
    assert name in owned.split("\n")
    base = (project / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert "\n  github_anchors: !!python/object/apply:site.addsitedir [.github]\n" in (
        base
    )
    # From the root of the project, where MkDocs and Zensical run, Python finds it by
    # the name that markdown_extensions gives it, and a French question loses the
    # no-break space before its question mark, as on GitHub.
    script = (
        "import site, sys, markdown, pymdownx.slugs; site.addsitedir('.github');"
        " slugify = pymdownx.slugs.slugify(case='lower');"
        " shown = markdown.markdown(sys.argv[1], extensions=['toc', 'github_anchors'],"
        " extension_configs={'toc': {'slugify': slugify}});"
        " print(shown.split('\"')[1])"
    )
    heading = "## De quoi ai-je besoin" + chr(0xA0) + "?"
    found = subprocess.run(
        [sys.executable, "-c", script, heading],
        cwd=project,
        capture_output=True,
        text=True,
        check=True,
    )
    assert found.stdout == "de-quoi-ai-je-besoin\n"


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_has_a_website(projects: dict[str, Path], kind: str) -> None:
    project = projects[kind]
    config = (project / "mkdocs.yml").read_text(encoding="utf-8")

    for line in (
        'site_name: "Demo Project"',
        f'site_description: "A {kind} of the tests, with \\"quotes\\" and Ümlauts."',
        "site_url: https://dennis-otto.github.io/demo-project/",
        "repo_url: https://github.com/Dennis-Otto/demo-project",
        "INHERIT: .github/mkdocs-blueprint.yml",
        "  - Home: index.md",
        # German pages follow the pattern of the comments.
        "#   i18n:",
        "#     enabled: true",
    ):
        assert f"\n{line}\n" in config, line
    # What every website shares is the blueprint's, which it keeps current; plugins
    # and Markdown extensions are mappings, so that those of a project merge with them.
    base = (project / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert base == (ROOT / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    for line in (
        "edit_uri: edit/main/docs/",
        "  name: material",
        "    - navigation.tabs",
        "  search: {}",
        # The script of Google's ads in the player of Zensical's theme is no download.
        "  privacy:\n    assets_exclude:\n      - imasdk.googleapis.com/*",
        # The cards need Cairo, which Windows lacks: only the CI, where GitHub's
        # runners set CI to true, makes them, and a preview builds without them.
        "  social:\n    enabled: !ENV [CI, false]",
        # A picture for one scheme alone is in the lightbox of that scheme.
        "  glightbox:\n    auto_themed: true",
        "  git-revision-date-localized:",
        "  - .github/mkdocs_blueprint.py",
        "    strict: false",
        "  admonition: {}",
    ):
        assert f"\n{line}\n" in base, line
    assert "\n  - " not in base.split("\nplugins:\n")[1].split("\n\n")[0]
    # The languages come before the dates, which fail the build otherwise, and are off
    # until a project names its own; instant loading would break the language switch.
    assert "\n  i18n:\n    enabled: false\n    docs_structure: suffix\n" in base
    assert base.index("\n  i18n:\n") < base.index("\n  git-revision-date-localized:\n")
    assert "navigation.instant" not in base
    assert "/.cache/" in (project / ".gitignore").read_text(encoding="utf-8").split(
        "\n"
    )
    assert (
        (project / "docs/index.md")
        .read_text(encoding="utf-8")
        .startswith("# Demo Project\n")
    )
    # The tools of the Docs workflow are the blueprint's, which it keeps current.
    tools = (project / ".github/docs-requirements.txt").read_text(encoding="utf-8")
    assert tools == (ROOT / "stacks/docs/requirements-docs.txt").read_text(
        encoding="utf-8"
    )
    assert "mkdocs-material==" in tools
    docs = workflows(project)["docs.yml"]
    assert (
        "uv pip install --system --require-hashes -r .github/docs-requirements.txt"
        in docs
    )
    assert "repo-blueprint" not in docs.replace(
        "https://github.com/Dennis-Otto/repo-blueprint", ""
    )
    # The Docs workflow publishes it; only the blueprint has another workflow for that,
    # its Dashboard.
    publishers = [
        name
        for name, text in workflows(project).items()
        if "uses: actions/deploy-pages@" in text
    ]
    assert publishers == ["docs.yml"]
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert settings["pages"] == {"build_type": "workflow"}
    assert "docs" in settings["branch"]["required_checks"]
    # A link out of docs/ leads nowhere on the website; such links go to GitHub. The
    # hooks write the page of the automation when they build the website.
    pages = (project / "docs").resolve()
    for page in pages.rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)\s#]+)", text):
            if "://" not in target:
                linked = (page.parent / target).resolve()
                assert linked.is_relative_to(pages), target
                assert linked.exists() or linked == pages / "automation.md", target


def website_hooks(project: Path) -> Any:
    """The hooks of the website of the project, as MkDocs loads them from its file."""
    spec = importlib.util.spec_from_file_location(
        "hooks_of_a_website", project / ".github/mkdocs_blueprint.py"
    )
    assert spec is not None
    assert spec.loader is not None
    hooks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hooks)
    return hooks


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_serves_a_map_of_its_pages(
    projects: dict[str, Path], tmp_path: Path, kind: str
) -> None:
    project = projects[kind]
    hooks = website_hooks(project)
    assert "\n  - .github/mkdocs_blueprint.py\n" in (
        project / ".github/mkdocs-blueprint.yml"
    ).read_text(encoding="utf-8")
    settings = load_yaml((project / "mkdocs.yml").read_text(encoding="utf-8"))
    address = settings["site_url"]
    site = tmp_path / "site"
    pages: list[str] = []

    def item(entry: str | dict[str, Any]) -> SimpleNamespace:
        """An item of the menu of the website, as MkDocs makes it of an entry of its
        nav, and the file that MkDocs builds for a page."""
        title, value = (
            next(iter(entry.items())) if isinstance(entry, dict) else ("", entry)
        )
        if isinstance(value, list):
            children = [item(child) for child in value]
            return SimpleNamespace(
                title=title, children=children, is_page=False, is_section=True
            )
        url = str(value).removesuffix(".md") + ".html"
        built = site / url
        built.parent.mkdir(parents=True, exist_ok=True)
        built.write_text(
            f'<html lang="en"><head><link rel="canonical" href="{address}{url}">'
            '<meta name="generator" content="mkdocs-1.6.1"></head></html>',
            encoding="utf-8",
        )
        pages.append(url)
        return SimpleNamespace(
            title=title or Path(url).stem,
            url=url,
            canonical_url=address + url,
            meta={},
            is_page=True,
            is_section=False,
        )

    config = SimpleNamespace(
        site_dir=str(site),
        site_url=address,
        site_name=settings["site_name"],
        site_description=settings["site_description"],
        plugins={},
    )
    nav = SimpleNamespace(items=[item(entry) for entry in settings["nav"]])

    hooks.on_nav(nav, config, [])
    hooks.on_post_build(config)

    written = (site / "llms.txt").read_text(encoding="utf-8")
    assert written.startswith(f"# {settings['site_name']}\n\n> ")
    assert set(pages) == {
        *(page for page in pages if f"]({address}{page})" in written),
        *(page for page in pages if page.startswith("decisions/")),
    }
    assert "decisions/" not in written
    assert [
        finding for finding in check_site(site).findings if finding.path == "llms.txt"
    ] == []


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_shows_the_automation_of_its_repository(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]
    hooks = website_hooks(project)
    address = "https://github.com/Dennis-Otto/demo-project"
    config = SimpleNamespace(
        config_file_path=str(project / "mkdocs.yml"),
        docs_dir=str(project / "docs"),
        site_name="Demo Project",
        repo_url=address,
        edit_uri=None,
        theme={"language": "en"},
        plugins={},
    )

    folder = hooks.automated(config)
    assert folder == project / ".github/workflows"
    page = hooks.automation_pages(folder, config)["automation.md"]

    # Every workflow, with the comment at its top, where it comes from and what
    # starts it: a repository runs each one of them.
    files = sorted(folder.glob("*.yml"))
    assert f"its {len(files)} workflows of GitHub Actions" in page
    for path in files:
        text = path.read_text(encoding="utf-8")
        data = load_yaml(text)
        anchor = re.sub(r"[^a-z0-9]+", "-", path.stem.lower())
        assert f"[{data['name']}](#{anchor}) | " in page, path.name
        first = re.search(r"^# (.+)$", text, re.M)
        assert first is not None, path.name
        assert first[1].split("`")[0].replace("&", "&amp;") in page, path.name
        source = f"{address}/blob/HEAD/.github/workflows/{path.name}"
        assert f"- **Source:** [`.github/workflows/{path.name}`]({source})" in page
    release = re.search(
        r'- cron: "(\d+) (\d+) \* \* \*"',
        (folder / "release.yml").read_text(encoding="utf-8"),
    )
    assert release
    at = f"{int(release[2]):02}:{int(release[1]):02}"
    assert (
        f"- **When:** every push to <code>main</code>, every day at {at} UTC, by hand"
        in page
    )
    # Every check that main requires, with the workflow that makes it.
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    for check in settings["branch"]["required_checks"]:
        assert f"\n- <code>{check}</code> of [" in page, check
    assert "- **Environments:** <code>release</code>" in page
    blueprint = "https://github.com/Dennis-Otto/repo-blueprint"
    assert f"from the [Repo Blueprint]({blueprint})" in page
    nav = (project / "mkdocs.yml").read_text(encoding="utf-8").split("\nnav:\n")[1]
    assert "\n  - automation.md\n" in nav
    # The diagrams of the blueprint's README, as their pictures, which every
    # repository gets beside the hook and its website serves: no Mermaid.
    pictures = project / ".github/mkdocs-blueprint-diagrams"
    for name in hooks.website.DIAGRAMS:
        for scheme in ("", ".dark", ".de", ".de.dark"):
            picture = f"{name}{scheme}.svg"
            assert (pictures / picture).read_bytes() == (
                ROOT / "docs/images/diagrams" / picture
            ).read_bytes(), picture
        assert f'  <img src="assets/images/automation/{name}.svg" alt="' in page
    assert sorted(path.name for path in hooks.BUILT.pictures) == sorted(
        f"{name}{scheme}.svg"
        for name in hooks.website.DIAGRAMS
        for scheme in ("", ".dark")
    )
    assert "\n```mermaid\n" not in page


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_leads_to_its_owner_and_asks_github_for_nothing(
    projects: dict[str, Path], kind: str
) -> None:
    project = projects[kind]

    # The profile of the owner, the website with all of their projects, and the
    # sponsor button of the repository.
    assert footer_of(project) == [
        "https://github.com/Dennis-Otto",
        "https://dennis-otto.github.io/",
        "https://github.com/sponsors/Dennis-Otto",
    ]
    settings = (project / ".github/mkdocs-blueprint.yml").read_text(encoding="utf-8")
    assert settings == (ROOT / ".github/mkdocs-blueprint.yml").read_text(
        encoding="utf-8"
    )
    # No list of links in the settings of the blueprint takes their place.
    assert "\n  social:" not in settings.partition("\nextra:\n")[2]
    # The link to the repository in the header loses the mark for which the script of
    # Material asks the API of GitHub for its numbers.
    link = (
        '<a href="https://github.com/Dennis-Otto/demo-project" class="md-source"{mark}>'
        '<div class="md-source__repository">demo-project</div></a>'
    )
    config = SimpleNamespace(site_url="https://dennis-otto.github.io/", plugins={})
    assert website_hooks(project).on_post_template(
        link.format(mark=' data-md-component="source"'), "404.html", config
    ) == link.format(mark="")


class WebsiteFile:
    """A file of MkDocs, by the arguments of mkdocs.structure.files.File that the
    hooks give it."""

    def __init__(
        self, path: str, src_dir: str, dest_dir: str, use_directory_urls: bool
    ) -> None:
        self.src_uri = self.dest_uri = path
        self.abs_src_path = str(Path(src_dir) / path)
        self.site = (dest_dir, use_directory_urls)


@pytest.mark.mutation_unsafe
def test_the_screenshot_bot_of_every_kind_corrects_the_sizes_on_its_pages(
    projects: Mapping[str, Path], tmp_path: Path
) -> None:
    # A picture of another size, on a page that names its width and height, as
    # paperless-unified-search#274 had it: in a checkout of the patterns of the job
    # with the release app, the tool of a project reads the pages of main, and the pull
    # request holds the new numbers. Every kind has the same tool, as
    # test_every_repository_gets_the_settings_tool compares them, and the same workflow,
    # so that one project stands for all of them.
    texts = {workflows(project)["screenshot-bot.yml"] for project in projects.values()}
    assert len(texts) == 1
    workflow = parse(texts.pop())
    patterns = next(
        step["with"]["sparse-checkout"]
        for step in steps_using(job_in(workflow, "pull-request"), "actions/checkout")
    )
    project = tmp_path / "project"
    shutil.copytree(projects["generic"], project)

    def picture(size: tuple[int, int]) -> bytes:
        out = io.BytesIO()
        Image.new("RGB", size, (82, 108, 254)).save(out, "PNG")
        return out.getvalue()

    (project / "docs/shot.png").write_bytes(picture((660, 788)))
    (project / "docs/shows.md").write_text(
        '![Shot](https://github.com/o/r/raw/main/docs/shot.png){ width="660" height="788" }\n',
        encoding="utf-8",
    )

    def run(*command: str, cwd: Path = project) -> str:
        return subprocess.run(
            command, cwd=cwd, capture_output=True, encoding="utf-8", check=True
        ).stdout

    run("git", "init", "--quiet")
    run(
        "git",
        "add",
        "--force",
        "docs/shot.png",
        "docs/shows.md",
        ".github/blueprint.py",
    )
    run("git", "add", "--force", ".github/blueprint")
    run(
        "git",
        "-c",
        "user.name=T",
        "-c",
        "user.email=t@e",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "Start",
    )
    (project / "docs/shot.png").write_bytes(picture((660, 878)))
    kept = tmp_path / "kept"
    tool = [sys.executable, ".github/blueprint.py", "--repo", "o/r", "screenshots"]
    run(*tool, "keep", str(kept))

    # A clone in a folder of its own, so that only the files of the patterns exist:
    # the tool can't lean on a file that the job doesn't check out.
    clone = tmp_path / "clone"
    run("git", "clone", "--quiet", "--no-checkout", str(project), str(clone))
    run("git", "sparse-checkout", "set", "--no-cone", *patterns.split(), cwd=clone)
    run("git", "checkout", "--quiet", cwd=clone)
    assert not (clone / "docs/shot.png").exists()
    assert (clone / "docs/shows.md").is_file()
    assert run(*tool, "parts", str(kept), cwd=clone) == "1\n"
    show = ("report", str(kept), "--sha", "a" * 40, "--run", "https://run")
    assert "| `docs/shows.md` | `docs/shot.png` | 660 x 788 | 660 x 878 |" in run(
        *tool, *show, cwd=clone
    )


@pytest.mark.parametrize("kind", KINDS)
def test_every_website_shows_a_new_screenshot_of_its_readme_from_the_checkout(
    projects: dict[str, Path], kind: str, tmp_path: Path
) -> None:
    # A pull request that adds a screenshot, which the README shows from main of
    # the repository that mkdocs.yml names: the website of the pull request shows
    # it from the checkout, as main doesn't have it yet.
    project = projects[kind]
    hooks = website_hooks(project)
    settings = (project / "mkdocs.yml").read_text(encoding="utf-8")
    repo_url = re.search(r"^repo_url: (\S+)$", settings, re.M)
    assert repo_url is not None
    (tmp_path / "screenshots").mkdir()
    (tmp_path / "screenshots/settings.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    for arguments in (["init", "--quiet"], ["add", "screenshots"]):
        subprocess.run(
            ["git", *arguments], cwd=tmp_path, check=True, capture_output=True
        )
    page = WebsiteFile("index.md", str(tmp_path / "docs"), "site", False)
    page.dest_uri = "index.html"
    config = SimpleNamespace(
        config_file_path=str(tmp_path / "mkdocs.yml"),
        docs_dir=str(tmp_path / "docs"),
        site_dir=str(tmp_path / "site"),
        use_directory_urls=False,
        repo_url=repo_url[1],
        plugins={},
    )
    files = [page]
    screenshot = f"{repo_url[1]}/raw/main/screenshots/settings.png"

    html = hooks.on_page_content(
        f'<img alt="Settings" src="{screenshot}">',
        page=SimpleNamespace(file=page, meta={}),
        config=config,
        files=files,
    )

    assert 'src="assets/images/repository/screenshots/settings.png"' in html
    assert [file.abs_src_path for file in files[1:]] == [
        str(tmp_path / "screenshots/settings.png")
    ]


@pytest.mark.parametrize("kind", [*KINDS, "blueprint"])
def test_every_website_is_checked_for_its_accessibility(
    projects: Mapping[str, Path], kind: str
) -> None:
    root = ROOT if kind == "blueprint" else projects[kind]
    # The check, its tools and the stylesheet and script of the hook are the
    # blueprint's, the same in every repository.
    for name in (
        ".github/a11y/check.mjs",
        ".github/a11y/package.json",
        ".github/a11y/package-lock.json",
        ".github/mkdocs-blueprint.css",
        ".github/mkdocs-blueprint-fonts.css",
        ".github/mkdocs-blueprint-pins.toml",
        ".github/mkdocs-blueprint.js",
    ):
        assert (root / name).read_bytes() == (ROOT / name).read_bytes(), name
    # Each tool by its exact version, locked with its hash.
    package = json.loads((root / ".github/a11y/package.json").read_text("utf-8"))
    lock = json.loads((root / ".github/a11y/package-lock.json").read_text("utf-8"))
    tools = package["devDependencies"]
    assert set(tools) == {"@axe-core/playwright", "playwright-core", "smol-toml"}
    assert lock["packages"][""]["devDependencies"] == tools
    for name, version in tools.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), name
        assert lock["packages"][f"node_modules/{name}"]["version"] == version
    for name, locked in lock["packages"].items():
        assert not name or locked["integrity"].startswith("sha512-"), name
    ignored = (root / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert "/.github/a11y/node_modules/" in ignored
    # A page that leads to another address is checked itself, not the page where it
    # leads, which may be of another website: CONTRIBUTING.md says so.
    contributing = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert (
        "A page that leads to another address, by its refresh or its script, such as a "
        "page of an old address, is checked as it shows before it leaves,"
    ) in contributing
    # The check docs runs it after the build and fails on what it finds: a pull request
    # on the pages that differ from the digest of main; a push to main on those that
    # differ from the digest of the commit before, as its pull request opened them
    # already, and on those that failed there; the weekly run and one by hand on every
    # page. Each run on main keeps a digest for the next ones.
    docs = (root / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    step = step_named(docs, "Check the accessibility of the website")
    assert "continue-on-error" not in step
    assert "REPORT_ONLY" not in docs
    # A timeout fails the check now, and every page took 437 seconds on homedarts, the
    # slowest website, at one width, and a second width opens each page twice as often,
    # so the limit is about twice that, and the job has room for it and for the build,
    # which may start twice more (10 minutes).
    assert step["timeout-minutes"] == 30
    assert job_with(docs, step["name"])["timeout-minutes"] == 40
    assert step["if"] == "${{ !cancelled() && steps.build.outcome == 'success' }}"
    assert step["env"] == {"EVENT": "${{ github.event_name }}"}
    assert step["run"] == (
        'case "$EVENT" in\n'
        "  pull_request) node .github/a11y/check.mjs site"
        " --changed-since site-digest.json ;;\n"
        "  push) node .github/a11y/check.mjs site --changed-since site-digest.json"
        " --write-digest site-digest.json ;;\n"
        "  *) node .github/a11y/check.mjs site --write-digest site-digest.json ;;\n"
        "esac\n"
    )
    steps = job_with(docs, "Check the accessibility of the website")["steps"]
    build = step_named(docs, "Build the website")
    assert "mkdocs build --strict" in build["run"]
    built = steps.index(build)
    install = step_named(docs, "Set up the accessibility check")
    assert "npm ci --prefix .github/a11y --ignore-scripts" in install["run"]
    tools = steps.index(install)
    digest = step_named(docs, "Restore the digest of the website of main")
    assert built < tools < steps.index(digest) < steps.index(step)
    assert (
        """contains(fromJSON('["pull_request", "push"]'), github.event_name)"""
        in digest["if"]
    )
    assert digest["with"]["path"] == "site-digest.json"
    assert digest["with"]["key"] == (
        "website-digest-${{ github.event.pull_request.base.sha || github.event.before"
        " }}-"
    )
    assert digest["with"]["restore-keys"] == "website-digest-"
    keep = step_named(docs, "Keep the digest of the website for the next runs")
    assert steps.index(step) < steps.index(keep)
    assert keep["uses"].startswith("actions/cache/save@")
    assert "github.event_name != 'pull_request'" in keep["if"]
    # Not the digest that the run restored, when the check never ran.
    assert "steps.a11y.outcome != 'skipped'" in keep["if"]
    assert "github.ref == 'refs/heads/main'" in keep["if"]
    assert keep["with"]["path"] == "site-digest.json"
    assert (
        keep["with"]["key"]
        == "website-digest-${{ github.sha }}-${{ github.run_id }}-${{ github.run_attempt }}"
    )
    assert "/site-digest.json" in ignored
    # Every page each week, which publishes nothing.
    on = load_yaml(docs)[True]
    assert "schedule" in on
    assert '"$EVENT" != schedule' in step_named(docs, "Look for the website")["run"]
    # The tests of the check are a step of scripts/check.sh, not of the check docs.
    assert not any(
        "check.test.mjs" in str(each.get("run")) + str(each.get("if")) for each in steps
    )
    assert (root / ".github/a11y/check.test.mjs").is_file() == (kind == "blueprint")
    setup = [each for each in steps[: steps.index(step)] if "uses" in each][-2]
    assert setup["uses"].startswith("actions/setup-node@")
    assert setup["with"]["node-version"] == 24
    if kind == "blueprint":
        # The website with the dashboard, which the Dashboard workflow publishes.
        dashboard = (root / ".github/workflows/dashboard.yml").read_text("utf-8")
        # The pages of the documentation are the check docs', the dashboard alone
        # is new.
        assert dashboard.index("python3 dashboard.py") < dashboard.index(
            "\n          node .github/a11y/check.mjs site dashboard/index.html\n"
        )
        for path in (".github/a11y/**", ".github/mkdocs-blueprint.css"):
            assert f"\n      - {path}\n" in dashboard, path


@pytest.mark.parametrize("kind", KINDS)
def test_a_project_accepts_what_its_website_has_once_through_the_update(
    projects: Mapping[str, Path], kind: str
) -> None:
    # The file is the project's: the update brings it once, with the line that makes
    # the first run of every page on main write what the website has there, and passes.
    root = projects[kind]
    questions = load_yaml((ROOT / "copier.yml").read_text(encoding="utf-8"))
    assert ".github/a11y-accepted.toml" in questions["_skip_if_exists"]
    accepted = tomllib.loads(
        (root / ".github/a11y-accepted.toml").read_text(encoding="utf-8")
    )
    assert accepted == {"baseline": True}
    docs = (root / ".github/workflows/docs.yml").read_text(encoding="utf-8")
    keep = step_named(docs, "Keep the violations that this run accepted")
    assert "steps.a11y.outputs.written == 'true'" in keep["if"]
    assert "github.event_name == 'push'" in keep["if"]
    assert keep["run"].endswith(
        'python3 "$script" fix keep "$RUNNER_TEMP/fixes" >> "$GITHUB_STEP_SUMMARY"\n'
    )
    artifact = step_named(docs, "Keep the fixes for the fix bot")
    assert artifact["with"]["name"] == "fixes-docs"
    assert artifact["with"]["include-hidden-files"] is True
    # The fix bot looks at Docs on main alone, and the bot's commit needs the file.
    after = (root / ".github/workflows/after-checks.yml").read_text(encoding="utf-8")
    assert ("(github.event.workflow_run.name == 'Docs' || !contains(fromJSON(") in after


def test_the_blueprint_accepts_no_violation_and_tests_its_check_with_coverage() -> None:
    accepted = (ROOT / ".github/a11y-accepted.toml").read_text(encoding="utf-8")
    assert tomllib.loads(accepted) == {}
    check = (ROOT / "scripts/check.sh").read_text(encoding="utf-8")
    assert '  step "Accessibility check"\n' in check
    assert "--test-coverage-lines=100 --test-coverage-branches=100" in check
    # Where the tests are: a repository made from the blueprint has none to run.
    assert "if [[ -f .github/a11y/check.test.mjs ]]; then\n" in check
    # The check of the CI that runs scripts/check.sh has the Node of those limits.
    ci = (ROOT / ".github/workflows/ci-python.yml").read_text(encoding="utf-8")
    setup = next(
        each
        for each in job_with(ci, "Run the checks")["steps"]
        if str(each.get("uses")).startswith("actions/setup-node@")
    )
    assert setup["if"] == "hashFiles('.github/a11y/check.test.mjs') != ''"
    assert setup["with"]["node-version"] == 24


@pytest.mark.parametrize("kind", KINDS)
def test_every_project_draws_its_diagrams_as_pictures(
    projects: dict[str, Path], kind: str
) -> None:
    # The GitHub app and the stores show a ```mermaid block as code; a diagram is a
    # source in docs/diagrams/ and pictures of it, which the blueprint's script draws.
    project = projects[kind]
    script = (project / "scripts/diagrams.sh").read_text(encoding="utf-8")
    assert script == (ROOT / "scripts/diagrams.sh").read_text(encoding="utf-8")
    # The image, by its digest, where the rules of Renovate find it.
    assert re.search(
        r'^image="minlag/mermaid-cli:[^"@]+@sha256:[0-9a-f]{64}"$', script, re.M
    )
    # The check of check.sh needs neither Docker nor Python, right after the text files.
    check = (project / "scripts/check.sh").read_text(encoding="utf-8")
    step = check.index('\nstep "Diagrams"\n')
    version = check.index('\nstep "Version"\n')
    assert check.index('\nstep "Text files"\n') < step < version
    assert "\nbash scripts/diagrams.sh --check\n" in check[step:version]
    # The check that draws them anew, which every pull request must pass.
    settings = tomllib.loads(
        (project / ".github/repository.toml").read_text(encoding="utf-8")
    )
    assert "diagrams" in settings["branch"]["required_checks"]
    job = job_in(workflows(project)["lint.yml"], "diagrams")
    assert job["needs"] == "lint"
    scripts = "\n".join(step.get("run", "") for step in job["steps"])
    assert "\n  bash scripts/diagrams.sh --extract\n" in scripts
    assert "\n  git checkout --quiet --detach HEAD^2\n" in scripts
    assert any(step.get("with", {}).get("name") == "diagrams" for step in job["steps"])
    # The diagram bot commits what the check drew, onto a branch of the repository
    # alone, as the release app, with the tool of main; it never checks out a pull
    # request.
    bot = job_in(workflows(project)["after-checks.yml"], "diagrams")
    condition = condition_of(bot)
    for part in (
        "!github.event.repository.fork",
        "github.event.workflow_run.name == 'Lint'",
        "github.event.workflow_run.event == 'pull_request'",
        "github.event.workflow_run.conclusion == 'failure'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        # A commit that a newer push replaced starts no job.
        "contains(github.event.workflow_run.pull_requests.*.head.sha,"
        " github.event.workflow_run.head_sha)",
    ):
        assert part in condition, part
    assert bot["environment"]["name"] == "release"
    [checkout] = steps_using(bot, "actions/checkout")
    assert "ref" not in checkout["with"]
    assert checkout["with"]["sparse-checkout"] == ".github/blueprint\nblueprint\n"
    scripts = "\n".join(step.get("run", "") for step in bot["steps"])
    assert ' diagrams commit "$kept" --branch "$BRANCH" \\\n' in scripts
    assert '--head "$SHA"' in scripts
    # Its commit lands on top of the branch and never needs to change a workflow.
    assert "workflows" not in app_permissions(bot)
    assert "Say on the pull request that the bot failed" in names_of(bot)
    # No expression in a script, where the name of a branch could run as code.
    assert "${{" not in scripts
    # The diagram bot of main keeps one pull request from bot/diagrams, which merges
    # itself; only the job that draws nothing has the release app.
    main = parse(workflows(project)["diagrams.yml"])
    assert main["on"]["push"]["branches"] == ["main"]
    assert "schedule" in main["on"]
    assert main["env"]["BRANCH"] == "bot/diagrams"
    draw = job_in(main, "draw")
    assert any(
        "\nbash scripts/diagrams.sh --extract\n" in f"\n{step.get('run', '')}"
        for step in draw["steps"]
    )
    assert "secrets." not in values_of(draw)
    assert "environment" not in draw
    opener = job_in(main, "pull-request")
    assert opener["environment"]["name"] == "release"
    assert "bash scripts/diagrams.sh" not in values_of(opener)
    # Its branch moves from an older main to the newest, across changes of workflows.
    assert app_permissions(opener)["workflows"] == "write"
    scripts = "\n".join(step.get("run", "") for step in opener["steps"])
    # Auto-merge goes on by the tool alone, which leaves it off after a person turned it
    # off (decision 1476).
    assert 'python3 "$tool" --repo "$GH_REPO" auto-merge "$open"' in scripts
    assert "gh pr merge" not in scripts
    assert "${{" not in scripts
    # The website shows the pictures, and GitHub folds them in diffs.
    hooks = (project / ".github/mkdocs_blueprint.py").read_text(encoding="utf-8")
    assert "def on_page_content(" in hooks
    assert "live_diagrams" not in hooks
    attributes = (project / ".gitattributes").read_text(encoding="utf-8")
    assert "\ndocs/images/diagrams/*.svg linguist-generated=true\n" in attributes
    assert (
        "\n.github/mkdocs-blueprint-diagrams/*.svg linguist-generated=true\n"
        in attributes
    )
    contributing = (project / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "`bash scripts/diagrams.sh`" in contributing
    assert "`docs/diagrams/" in contributing
    # The colors of the blueprint's diagrams, the same in every repository.
    for color in ("`#526cfe`", "`#f59e0b`", "`#16a34a`"):
        assert color in contributing, color


# In the copy of the mutation tests, scripts/diagrams.sh starts the tool of the project,
# which is the code with the mutants and finds no configuration of mutmut in the
# process that the script starts.
@pytest.mark.mutation_unsafe
@pytest.mark.skipif(BASH is None, reason="the script runs in bash, Git Bash on Windows")
def test_a_project_warns_of_a_diagram_changed_without_its_pictures(
    projects: dict[str, Path], tmp_path: Path
) -> None:
    # The check of scripts/check.sh names a source that the branch changed without its
    # pictures, so that its author draws them before the push, and fails nothing.
    project = shutil.copytree(projects["generic"], tmp_path / "repository")
    source = (
        "flowchart TB\n    accTitle: How a change ships\n"
        "    accDescr: A pull request merges.\n\n    pr --> main\n"
    )
    files = {
        "docs/diagrams/steps.mmd": source,
        "docs/images/diagrams/steps.svg": "<svg>\n",
        "docs/images/diagrams/steps.dark.svg": "<svg dark>\n",
        "docs/steps.md": "# Steps\n\n"
        + diagrams.picture("steps", Path("docs/steps.md"), diagrams.alt_text(source)),
    }
    for name, text in files.items():
        (project / name).parent.mkdir(parents=True, exist_ok=True)
        (project / name).write_text(text, encoding="utf-8", newline="\n")
    git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.com"]
    for arguments in (
        ["init", "--quiet", "--initial-branch", "main"],
        ["config", "core.autocrlf", "false"],
        ["add", "--all"],
        ["commit", "--quiet", "--no-gpg-sign", "-m", "Main"],
        ["update-ref", "refs/remotes/origin/main", "HEAD"],
        ["switch", "--quiet", "-c", "feature"],
    ):
        subprocess.run([*git, *arguments], cwd=project, check=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    environment = {**os.environ, "STUBS": stubs.as_posix(), "PYTHONIOENCODING": "utf-8"}

    def check() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            in_bash("scripts/diagrams.sh", "--check"),
            cwd=project,
            env=environment,
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    (project / "docs/diagrams/steps.mmd").write_text(
        source.replace("--> main", "--> release"), encoding="utf-8", newline="\n"
    )
    alone = check()
    for picture in ("steps.svg", "steps.dark.svg"):
        (project / "docs/images/diagrams" / picture).write_text(
            "<svg anew>\n", encoding="utf-8", newline="\n"
        )
    drawn = check()

    assert alone.returncode == 0, alone.stdout + alone.stderr
    assert alone.stdout.startswith(
        "docs/diagrams/steps.mmd: changed on this branch, but its pictures in"
        " docs/images/diagrams/ are not\nA warning: "
    )
    assert drawn.returncode == 0, drawn.stdout + drawn.stderr
    assert (
        drawn.stdout == "Each of the 1 diagram(s) in docs/diagrams/ has its pictures.\n"
    )


def test_renovate_keeps_the_renderer_of_the_diagrams_current() -> None:
    # A new version of mermaid-cli may draw the pictures otherwise: Renovate updates
    # its image on a branch of the repository, where the check draws them anew and
    # the diagram bot commits them.
    rules = renovate_rules(
        (ROOT / ".github/renovate-blueprint.json5").read_text(encoding="utf-8")
    )
    script = (ROOT / "scripts/diagrams.sh").read_text(encoding="utf-8")
    image = re.search(
        r'^image="([^:"]+):([^@"]+)@(sha256:[0-9a-f]{64})"$', script, re.M
    )
    assert image
    found = []
    for manager in rules["customManagers"]:
        files = [re.compile(name.strip("/")) for name in manager["managerFilePatterns"]]
        if not any(name.search("scripts/diagrams.sh") for name in files):
            continue
        for pattern in manager["matchStrings"]:
            for match in re.finditer(pattern.replace("(?<", "(?P<"), script):
                found.append(
                    (match["depName"], match["currentValue"], match["currentDigest"])
                )
    assert found == [image.groups()]
